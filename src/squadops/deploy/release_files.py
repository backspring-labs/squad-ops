"""A release's records file, scanned for the deploy's secrets where the secrets are (#3547;
SIP-0119 §6.5).

A release's records are published, so nothing in them may be a credential of the deploy. The values
to look for are on the deploy's box, and whoever prepares a release has no shell there. So the
file comes to the values: this service reads it in memory, answers each finding by file, line and
kind, and never gives a value.

**What is kept is what was scanned.** The file is taken apart into named texts, each is scanned, and
the kept file is written again from those same texts. A name in an archive's header, a comment or
bytes after its end reach nobody. Everything after the scan names the kept file's sha256.

**What can't be read as text is a finding,** since it can't be scanned.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
import tarfile
import threading
import zlib
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from urllib.parse import quote, quote_plus

from squadops.deploy.models import (
    Caller,
    Finding,
    ReleaseFile,
    ReleaseFileRefused,
    Scanned,
    Secret,
)
from squadops.ports.deploy import ReleaseFilesPort

#: What a file may hold, unpacked. The records of a release whose Campaigns are public are far under
#: it: a Campaign's evidence package is a few MB.
LONGEST_FILE_BYTES = 64 * 1024 * 1024
#: The kept files. One more puts the oldest out: it can be scanned again, and is then the same file.
KEPT = 20
#: A shorter value would be found in ordinary text. It is named as not scanned.
SHORTEST_SECRET = 6

#: A credential whatever its value: the shapes that a key or a token has.
SHAPES: Mapping[str, re.Pattern[str]] = {
    "a Langfuse key": re.compile(r"\b[ps]k-lf-[0-9A-Za-z-]{8,}"),
    "an API key (sk-)": re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    "a GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "a token (JWT)": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "a private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}

_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*(?:/[A-Za-z0-9_][A-Za-z0-9._-]*)*\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class _Bounded(io.RawIOBase):
    """What is unpacked, up to the bound: a small file can unpack to any size."""

    def __init__(self, unpacked: gzip.GzipFile, bound: int) -> None:
        self._from, self._left = unpacked, bound

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        got = self._from.read(self._left + 1 if size < 0 else min(size, self._left + 1))
        self._left -= len(got)
        if self._left < 0:
            raise ReleaseFileRefused(
                f"the file unpacks to more than {LONGEST_FILE_BYTES // 2**20} MB"
            )
        return got


def unpack(packed: bytes) -> dict[str, bytes]:
    """The archive's files by name. Refused when it isn't one, or holds anything but plain files
    with plain names, each once."""
    found: dict[str, bytes] = {}
    try:
        with (
            gzip.GzipFile(fileobj=io.BytesIO(packed)) as unpacked,
            tarfile.open(fileobj=_Bounded(unpacked, LONGEST_FILE_BYTES), mode="r|") as tar,
        ):
            for member in tar:
                if not member.isreg() or not _NAME.match(member.name) or member.name in found:
                    raise ReleaseFileRefused(
                        "the archive holds something other than plain files, each named once with "
                        "letters, digits, dots, dashes and slashes"
                    )
                held = tar.extractfile(member)
                found[member.name] = held.read() if held else b""
    except (OSError, EOFError, tarfile.TarError, zlib.error, ValueError, OverflowError) as e:
        raise ReleaseFileRefused(
            f"the file isn't a gzipped tar archive ({type(e).__name__})"
        ) from None
    if not found:
        raise ReleaseFileRefused("the archive holds no file")
    return found


def pack(files: Mapping[str, bytes]) -> bytes:
    """One archive for the same files, whoever packs them and whenever: names in order, and no
    time, owner or machine in it."""
    out = io.BytesIO()
    with (
        gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar,
    ):
        for name in sorted(files):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(files[name]), 0o644
            tar.addfile(info, io.BytesIO(files[name]))
    return out.getvalue()


def _forms(value: str) -> set[str]:
    """The value as text holds it: as it is, in a JSON string, and in an address."""
    return {value, json.dumps(value)[1:-1], quote(value, safe=""), quote_plus(value)}


def scan(files: Mapping[str, bytes], secrets: Sequence[Secret]) -> list[Finding]:
    """Each finding, by file, line and kind. A name is scanned as line 0."""
    looked_for = [(s.source, _forms(s.value)) for s in secrets]
    findings: list[Finding] = []

    def look(name: str, number: int, line: str) -> None:
        for source, forms in looked_for:
            if any(form in line for form in forms):
                findings.append(Finding(name, number, f"the value of {source}"))
        findings.extend(
            Finding(name, number, k) for k, shape in SHAPES.items() if shape.search(line)
        )

    for name in sorted(files):
        look(name, 0, name)
        try:
            text = files[name].decode("utf-8")
        except UnicodeDecodeError:
            findings.append(Finding(name, 0, "not text, so it can't be scanned"))
            continue
        for number, line in enumerate(text.split("\n"), start=1):
            look(name, number, line)
        findings.extend(
            Finding(name, 0, f"the value of {s.source}, over several lines")
            for s in secrets
            if "\n" in s.value and s.value in text
        )
    return findings


class ReleaseFiles:
    def __init__(self, port: ReleaseFilesPort) -> None:
        self._port = port
        # One at a time: a scan holds the whole file in memory.
        self._one = threading.Lock()

    def submit(self, caller: Caller, packed: bytes) -> tuple[ReleaseFile, bool]:
        """Scan the file and keep it. The second value says whether it was kept already. Raises
        :class:`ReleaseFileRefused` for a file with a finding, or one that can't be read."""
        with self._one:
            files = unpack(packed)
            secrets = self._port.secrets()
            short = {s.source: "too short to tell from text" for s in secrets if _short(s)}
            public = self._port.public([s for s in secrets if not _short(s)])
            left_out = {
                **short,
                **{source: f"already public: {path} holds it" for source, path in public.items()},
            }
            looked_for = [s for s in secrets if s.source not in left_out]
            if findings := scan(files, looked_for):
                raise ReleaseFileRefused(
                    f"{len(findings)} finding(s), so the file isn't kept", tuple(findings)
                )
            kept = pack(files)
            digest = hashlib.sha256(kept).hexdigest()
            if (already := self._port.kept(digest)) is not None:
                return already, True
            record = ReleaseFile(
                sha256=digest,
                bytes=len(kept),
                files=tuple(sorted(files)),
                scanned=Scanned(len(looked_for), tuple(SHAPES), left_out),
                by=caller,
                at=datetime.now(UTC),
            )
            self._port.keep(record, kept, at_most=KEPT)
            return record, False

    def kept(self, sha256: str) -> ReleaseFile | None:
        return self._port.kept(sha256) if SHA256.match(sha256) else None

    def content(self, sha256: str) -> bytes | None:
        """The kept file, read again against its name."""
        if self.kept(sha256) is None:
            return None
        content = self._port.content(sha256)
        return content if hashlib.sha256(content).hexdigest() == sha256 else None


def _short(secret: Secret) -> bool:
    return len(secret.value) < SHORTEST_SECRET
