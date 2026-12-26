"""The engine's clients, as each provider can tell them apart (SIP-0109 §24fv; #3541)."""

from __future__ import annotations

import os
import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

import httpx

from squadops.ports.llm.engine_clients import (
    EngineClient,
    EngineClientsError,
    EngineClientsPort,
    EngineCounts,
)

#: A label TensorFold takes (0.6.6, ``server/authentication.py``). One it doesn't closes the engine
#: to everybody.
_LABEL = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")

#: A line the runtime may switch: a space, a tab, then ``label: key``. TensorFold strips both. The
#: space is the byte that becomes ``#`` and back, and the tab is how a line switched off here is told
#: from one a person commented out, which is never switched on again.
_SWITCHABLE = re.compile(rb"([ #])\t([A-Za-z0-9_.-]{1,64}):[ \t]*(\S+)[ \t]*\Z")

_REPLIES = re.compile(r'^tensorfold:requests_total\{key="([^"]*)",status="(\d+)"\} (\d+)$', re.M)
_GENERATED = re.compile(r"^tensorfold:generation_tokens_total (\d+)$", re.M)
_IN_FLIGHT = re.compile(r"^tensorfold:requests_(?:running|waiting) (\d+)$", re.M)

#: The label TensorFold counts a request under when no key matched.
_NOBODY = "unauthenticated"

_ASK_TIMEOUT_S = 10.0


class UnreservableEngine(EngineClientsPort):
    """An engine this deploy can't keep to some of its clients, and why."""

    def __init__(self, why: str) -> None:
        self._why = why

    @property
    def unsupported(self) -> str | None:
        return self._why

    async def clients(self) -> tuple[EngineClient, ...]:
        raise EngineClientsError(self._why)

    async def answer_only(self, labels: Collection[str] | None) -> tuple[int, ...]:
        raise EngineClientsError(self._why)

    async def refused(self, line: int) -> bool:
        raise EngineClientsError(self._why)

    async def counts(self) -> EngineCounts:
        raise EngineClientsError(self._why)


@dataclass(frozen=True)
class _Line:
    client: EngineClient
    key: str
    #: Where in the file the byte is that switches it.
    at: int


class TensorFoldClients(EngineClientsPort):
    """TensorFold's key file, one ``label: key`` per line, which it reads again within about a second
    of a change and with no restart (0.6.6).

    **A line is switched by one byte, written in place.** TensorFold reads the file while it is
    written, so a file written again whole refuses the squad for the moment it is half there. One
    byte never does (tried on 2026-12-22: 139,750 switches, no refusal in 998,545 of the squad's
    requests). The file is never replaced either: the engine's container has this one file mounted,
    and would go on reading the old one."""

    def __init__(self, base_url: str, api_key: str, key_file: Path) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._file = key_file

    @property
    def unsupported(self) -> str | None:
        return None

    def _lines(self) -> list[_Line]:
        try:
            held = self._file.read_bytes()
        except OSError as e:
            raise EngineClientsError(f"the key file can't be read ({type(e).__name__})") from None
        found, at = [], 0
        for number, raw in enumerate(held.split(b"\n"), start=1):
            if line := self._line(number, raw, at):
                found.append(line)
            at += len(raw) + 1
        return found

    def _line(self, number: int, raw: bytes, at: int) -> _Line | None:
        if switchable := _SWITCHABLE.match(raw):
            mark, label, key = (part.decode("utf-8", "replace") for part in switchable.groups())
            own = key == self._api_key
            return _Line(EngineClient(number, label, own, mark == " ", True), key, at)
        text = raw.decode("utf-8", "replace").strip()
        if not text or text.startswith("#"):
            return None
        named, colon, key = text.partition(":")
        label = named.strip() if colon and _LABEL.match(named.strip()) else None
        key = key.strip() if colon else text
        return _Line(EngineClient(number, label, key == self._api_key, True, False), key, at)

    async def clients(self) -> tuple[EngineClient, ...]:
        return tuple(line.client for line in self._lines())

    async def answer_only(self, labels: Collection[str] | None) -> tuple[int, ...]:
        changed = []
        for line in self._lines():
            client = line.client
            on = client.own or labels is None or client.label in labels
            if client.switchable and client.on != on:
                self._write(line, b" " if on else b"#")
                changed.append(client.line)
        return tuple(changed)

    def _write(self, line: _Line, mark: bytes) -> None:
        """One byte, once the file is seen to hold that line where it was read: a person may have
        changed the file meanwhile, and the byte would then land in the middle of another line."""
        was = (b" " if line.client.on else b"#") + b"\t" + str(line.client.label).encode() + b":"
        try:
            fd = os.open(self._file, os.O_RDWR)
            try:
                begins = line.at == 0 or os.pread(fd, 1, line.at - 1) == b"\n"
                if not begins or os.pread(fd, len(was), line.at) != was:
                    raise EngineClientsError(
                        f"the key file changed while line {line.client.line} was being switched"
                    )
                os.pwrite(fd, mark, line.at)
            finally:
                os.close(fd)
        except OSError as e:
            raise EngineClientsError(
                f"the key file can't be written ({type(e).__name__})"
            ) from None

    async def refused(self, line: int) -> bool:
        key = next((entry.key for entry in self._lines() if entry.client.line == line), None)
        if key is None:
            raise EngineClientsError(f"the key file no longer has a client on line {line}")
        status = (await self._get("/v1/models", key)).status_code
        if status not in (200, 401):
            raise EngineClientsError(f"the engine answered {status} to the client on line {line}")
        return status == 401

    async def counts(self) -> EngineCounts:
        response = await self._get("/metrics", self._api_key)
        if response.status_code != 200:
            raise EngineClientsError(
                f"the engine answered {response.status_code} when asked for its counts"
            )
        page = response.text
        generated, in_flight = _GENERATED.search(page), _IN_FLIGHT.findall(page)
        if generated is None or len(in_flight) != 2:
            raise EngineClientsError("the engine's counters don't have the ones that are read")
        replies: dict[str, int] = {}
        refused = 0
        for label, status, count in _REPLIES.findall(page):
            if label != _NOBODY:
                replies[label] = replies.get(label, 0) + int(count)
            elif status == "401":
                refused += int(count)
            # Anything else nobody's key asked for is a route that needs none, such as /health.
        return EngineCounts(replies, refused, int(generated.group(1)), sum(map(int, in_flight)))

    async def _get(self, path: str, key: str) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=_ASK_TIMEOUT_S) as client:
                return await client.get(
                    f"{self._base_url}{path}", headers={"Authorization": f"Bearer {key}"}
                )
        except (httpx.HTTPError, UnicodeEncodeError) as e:
            raise EngineClientsError(f"the engine can't be reached ({type(e).__name__})") from None


def create_engine_clients(
    provider: str, *, base_url: str, api_key: str | None, key_file: Path | None
) -> EngineClientsPort:
    """The configured engine's clients. Only TensorFold takes a key per client."""
    if provider != "tensorfold":
        return UnreservableEngine(
            f"this deploy's engine ({provider}) can't answer some of its clients and refuse others"
        )
    if key_file is None or not api_key:
        return UnreservableEngine(
            "the runtime isn't given the engine's key file (SQUADOPS__LLM__CLIENTS_FILE)"
        )
    return TensorFoldClients(base_url, api_key, key_file)
