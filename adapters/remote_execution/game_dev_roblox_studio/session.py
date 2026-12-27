"""A session with Studio's own MCP server, ``StudioMCP``, over stdio (SIP-0117 R3.6, #3039).

JSON-RPC, one request per line. Every call has a deadline, and a tool outside the allow-list is
refused before it is sent (deny by default). Studio answers some errors as a successful result
(``isError`` false, text ``Error: …``), so an answer is an error whichever way it is marked.

``execute_luau`` is never on the allow-list. A session opened with ``harness=True`` reaches it
only through :meth:`StudioMcpSession.run_program`, which sends one of the harness's fixed programs
(``harness``) in the Edit datamodel (D5).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from adapters.remote_execution.game_dev_roblox_studio import harness as _harness

#: The read-only slice's allow-list (#3039): what the read side calls, and nothing else. Each must
#: be in the live ``tools/list`` and marked read-only there. ``http_get`` and ``search_asset`` are
#: marked read-only too, and reach outside Studio, so the allow-list is named, never derived.
READ_ONLY_TOOLS = frozenset(
    {
        "list_roblox_studios",
        "get_studio_state",
        "search_game_tree",
        "script_read",
        "get_console_output",
    }
)

#: The tool the harness's programs run through. Only :meth:`StudioMcpSession.run_program` sends it.
HARNESS_TOOL = "execute_luau"

#: Studio's own controls a harness session may call: starting and stopping play, and the play
#: session's input (#3040). None is marked read-only, so they are named here and allowed only to a
#: session opened for the harness.
CONTROL_TOOLS = frozenset(
    {"start_stop_play", "user_mouse_input", "user_keyboard_input", "character_navigation"}
)

#: SIP-0117 R5.43 (#3333): the screenshot tool, which only a harness session calls, and only
#: without its camera arguments, so the view never moves. Studio marks it read-only; it answers
#: an image of Studio's own view, never the Mac's desktop.
CAPTURE_TOOL = "screen_capture"

#: #3859 (R5.67): the view a screenshot is of, which Studio requires by name since 0.751. A play's
#: screenshots show what the player sees, so it is never ``Edit``, the editor's own viewport.
CAPTURE_DATAMODEL = "Client"

#: #3425: every tool the worker sends: what its proof's tool digest covers whole.
CALLED_TOOLS = frozenset({*READ_ONLY_TOOLS, HARNESS_TOOL, *CONTROL_TOOLS, CAPTURE_TOOL})

#: The MCP protocol version this session speaks.
PROTOCOL_VERSION = "2025-06-18"

#: A reply line can carry a whole script tree; asyncio's default line limit is 64 KiB.
_LINE_LIMIT = 32 * 1024 * 1024


class StudioSessionError(RuntimeError):
    """The session couldn't do what was asked: the server didn't answer in time, closed, or
    answered with something that isn't a reply."""


class ToolDenied(StudioSessionError):
    """A tool outside the allow-list was asked for. Nothing was sent."""


class StudioToolError(StudioSessionError):
    """A tool answered with an error, marked as one or not."""


@dataclass(frozen=True)
class ToolCheck:
    """The live ``tools/list``, as the worker registers it (R4.6): how many tools, and the digest
    of every tool's name and of the definitions of the tools it sends (#3425), so an operation can
    read ``not_executed`` when Studio changed under it. The
    names, sorted, let a re-qualification name the tools an update added or removed (#3048)."""

    count: int
    schema_digest: str
    names: tuple[str, ...]
    #: Each tool's own definition digest, ``(name, digest)`` sorted by name (#3230). The list's
    #: digest says that something changed; these say which tool, when its name stayed the same.
    digests: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ToolChanges:
    """How one tool list differs from another, by name (#3230): tools only the later one has,
    tools only the earlier one has, and tools in both whose definition differs."""

    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[str, ...]

    def named(self) -> str:
        parts = [
            f"{label} {', '.join(names)}"
            for label, names in (
                ("added", self.added),
                ("removed", self.removed),
                ("changed", self.changed),
            )
            if names
        ]
        return "; ".join(parts) or "no tool was added, removed or changed"


def tool_changes(before: Iterable[tuple[str, str]], now: Iterable[tuple[str, str]]) -> ToolChanges:
    """What changed from ``before`` to ``now``, each a tool list's ``(name, digest)`` pairs."""
    was, is_ = dict(before), dict(now)
    return ToolChanges(
        added=tuple(sorted(set(is_) - set(was))),
        removed=tuple(sorted(set(was) - set(is_))),
        changed=tuple(sorted(name for name in set(was) & set(is_) if was[name] != is_[name])),
    )


def tool_check(
    tools: Sequence[Mapping[str, Any]], allowed: frozenset[str], *, harness: bool = False
) -> ToolCheck:
    """The check of a live ``tools/list`` against ``allowed``, or :class:`StudioSessionError`
    naming every allowed tool that is missing or isn't marked read-only, and, for a session that
    runs the harness, :data:`HARNESS_TOOL` when it isn't offered."""
    by_name = {str(t.get("name")): t for t in tools}
    problems = [
        f"{name} is not offered" if name not in by_name else f"{name} is not marked read-only"
        for name in sorted(allowed)
        if name not in by_name
        or (by_name[name].get("annotations") or {}).get("readOnlyHint") is not True
    ]
    if harness:
        problems += [
            f"{name}, which the harness needs, is not offered"
            for name in sorted({HARNESS_TOOL, *CONTROL_TOOLS})
            if name not in by_name
        ]
    if problems:
        raise StudioSessionError("Studio's tool list fails the allow-list: " + "; ".join(problems))
    # #3425: the pin covers every tool's name, so one added or removed is caught, and the whole
    # definition only of the tools the worker sends. A Studio launch can change a tool it never
    # calls (``open_cloud_invoke`` and the ``generate_*`` tools moved between two launches of
    # 0.749 with nothing installed), and that must not unprove it. Each tool's own digest still
    # names any change.
    canonical = json.dumps(
        {
            "names": sorted(by_name),
            "called": [by_name[n] for n in sorted(CALLED_TOOLS) if n in by_name],
        },
        sort_keys=True,
    )
    return ToolCheck(
        len(tools),
        hashlib.sha256(canonical.encode()).hexdigest(),
        tuple(sorted(by_name)),
        tuple(
            (name, hashlib.sha256(json.dumps(tool, sort_keys=True).encode()).hexdigest())
            for name, tool in sorted(by_name.items())
        ),
    )


class StudioMcpSession:
    """One connection to ``StudioMCP``: started by :meth:`open`, ended by :meth:`close`."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        allowed: frozenset[str] = READ_ONLY_TOOLS,
        harness: bool = False,
        call_seconds: float = 60.0,
        start_seconds: float = 20.0,
    ) -> None:
        if not command:
            raise ValueError("the StudioMCP command is empty")
        if HARNESS_TOOL in allowed:
            raise ValueError(
                f"{HARNESS_TOOL} runs only the harness's programs, never a direct call"
            )
        # #3425: the worker's proof covers whole only the tools it can send, so a tool this
        # session could call outside them would go out under a pin that never read it.
        uncovered = sorted(allowed - CALLED_TOOLS)
        if uncovered:
            raise ValueError(
                f"{', '.join(uncovered)} would be sent under a proof that doesn't cover "
                "it: add it to CALLED_TOOLS first"
            )
        self._harness = harness
        self._command = tuple(command)
        self._allowed = allowed
        self._call_seconds = call_seconds
        self._start_seconds = start_seconds
        self._process: asyncio.subprocess.Process | None = None
        self._next_id = 1
        self.tools: ToolCheck | None = None

    async def open(self) -> ToolCheck:
        """Start the server, initialize, and check its live tool list."""
        self._process = await asyncio.create_subprocess_exec(
            *self._command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=_LINE_LIMIT,
        )
        await self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "squadops-worker", "version": "1"},
            },
            self._start_seconds,
        )
        await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        listed = await self._request("tools/list", {}, self._start_seconds)
        tools = listed.get("tools")
        if not isinstance(tools, list):
            raise StudioSessionError(f"tools/list answered no tool list: {listed!r:.200}")
        self.tools = tool_check(tools, self._allowed, harness=self._harness)
        return self.tools

    async def close(self) -> None:
        process, self._process = self._process, None
        if process is None or process.returncode is not None:
            return
        process.terminate()
        try:
            await asyncio.wait_for(process.wait(), 5)
        except TimeoutError:
            process.kill()
            await process.wait()

    async def call(self, tool: str, arguments: Mapping[str, Any]) -> str:
        """The text ``tool`` answered with, or :class:`StudioToolError`. A tool outside the
        allow-list raises :class:`ToolDenied` before anything is sent."""
        if tool not in self._allowed and not (self._harness and tool in CONTROL_TOOLS):
            raise ToolDenied(f"{tool} is not on the allow-list; it was not sent")
        result = await self._request(
            "tools/call", {"name": tool, "arguments": dict(arguments)}, self._call_seconds
        )
        return _text(tool, result)

    async def capture(self, studio_id: str, capture_id: str) -> bytes:
        """The player's view in a running play, as an image (R5.43): the bytes ``screen_capture``
        answers with. Only a harness session sends it, with no camera arguments. Raises
        :class:`ToolDenied` in any other session, and :class:`StudioToolError` when the answer
        holds no image."""
        if not self._harness:
            raise ToolDenied(f"this session doesn't run the harness; {CAPTURE_TOOL} was not sent")
        result = await self._request(
            "tools/call",
            {
                "name": CAPTURE_TOOL,
                "arguments": {
                    "studio_id": studio_id,
                    "capture_id": capture_id,
                    "datamodel_type": CAPTURE_DATAMODEL,
                },
            },
            self._call_seconds,
        )
        for item in (result or {}).get("content") or ():
            if item.get("type") == "image" and item.get("data"):
                try:
                    return base64.b64decode(item["data"], validate=True)
                except ValueError:
                    break
        raise StudioToolError(f"{CAPTURE_TOOL} answered no image: {str(result)[:200]}")

    async def run_program(
        self, name: str, studio_id: str, payload: Any = None, *, datamodel: str = "Edit"
    ) -> Any:
        """Run the harness's program ``name`` in ``datamodel`` (the edit place, or a play
        session's ``Server`` or ``Client``), with ``payload`` as its input, and return its answer
        decoded from JSON. A session not opened for the harness, or a program asked for in a
        datamodel it doesn't run in, raises :class:`ToolDenied` before anything is sent."""
        if not self._harness:
            raise ToolDenied(f"this session doesn't run the harness; {name} was not sent")
        if datamodel not in _harness.datamodels_of(name):
            raise ToolDenied(f"the {name} program doesn't run in {datamodel}; it was not sent")
        code = _harness.program(name).code(payload)
        result = await self._request(
            "tools/call",
            {
                "name": HARNESS_TOOL,
                "arguments": {"studio_id": studio_id, "datamodel_type": datamodel, "code": code},
            },
            self._call_seconds,
        )
        text = _text(HARNESS_TOOL, result)
        try:
            return json.loads(text)
        except ValueError:
            raise StudioToolError(f"the {name} program answered no JSON: {text!r:.300}") from None

    async def _send(self, message: Mapping[str, Any]) -> None:
        process = self._open_process()
        assert process.stdin is not None
        process.stdin.write((json.dumps(message) + "\n").encode())
        await process.stdin.drain()

    async def _request(self, method: str, params: Mapping[str, Any], seconds: float) -> dict:
        request_id, self._next_id = self._next_id, self._next_id + 1
        await self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        try:
            reply = await asyncio.wait_for(self._reply(request_id), seconds)
        except TimeoutError:
            raise StudioSessionError(f"{method} had no answer within {seconds:g}s") from None
        if "error" in reply:
            raise StudioSessionError(f"{method} was refused: {reply['error']!r:.300}")
        result = reply.get("result")
        if not isinstance(result, dict):
            raise StudioSessionError(f"{method} answered no result: {reply!r:.200}")
        return result

    async def _reply(self, request_id: int) -> dict:
        """The reply to ``request_id``. Notifications and other lines are passed over."""
        process = self._open_process()
        assert process.stdout is not None
        while True:
            line = await process.stdout.readline()
            if not line:
                raise StudioSessionError("StudioMCP closed its output")
            with contextlib.suppress(ValueError):
                message = json.loads(line)
                if isinstance(message, dict) and message.get("id") == request_id:
                    return message

    def _open_process(self) -> asyncio.subprocess.Process:
        if self._process is None:
            raise StudioSessionError("the session isn't open")
        return self._process


def _text(tool: str, result: Mapping[str, Any]) -> str:
    """A tool's answer as text, or :class:`StudioToolError` when it is an error, marked as one or
    not."""
    content = result.get("content")
    if not isinstance(content, list):
        raise StudioSessionError(f"{tool} answered no content: {result!r:.200}")
    text = "".join(str(c.get("text", "")) for c in content if c.get("type") == "text")
    if result.get("isError") is True or text.startswith("Error:"):
        raise StudioToolError(f"{tool}: {text}")
    return text
