"""The way in for builders: what one builder's key may do on the host, and nothing else (SIP-0120 §3.5).

Each builder's key in the account's ``authorized_keys`` runs this with the builder's name, whatever was
asked for over SSH. The file is root's, so the name is the host's word, and the words that follow are the
builder's. Every answer is one JSON object, but for ``connect``, which is the connection itself.

    open [HOURS] | send COMMIT (a git bundle follows) | status | reset | hand-over BUILDER | close | connect
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import selectors
import shlex
import signal
import socket
import subprocess
import sys
import time
from typing import Any

from layout import (
    ASKED,
    BUILDER_NAME,
    COMMIT,
    CONTROL,
    OPEN,
    RECORDS,
    REFUSED,
    REQUEST,
    UNIT,
    Refused,
    now,
    write_json,
)

USAGE = "open [HOURS] | send COMMIT | status | reset | hand-over BUILDER | close | connect"
DEFAULT_HOURS = "4"
#: How long `close` waits for the evidence, the deletion and the record.
CLOSE_SECONDS = 360
#: The most that a command takes, but for `connect`, which lasts as long as the builder's connection.
SECONDS = {"open": 1200, "send": 1000, "close": 400, "reset": 1000, "hand-over": 60, "status": 60}


class NoSession(Refused):
    """Nobody has a session now."""


def parse(words: str) -> tuple[str, str | None]:
    """The command and its one argument, or a refusal that says what there is."""
    try:
        asked = shlex.split(words)
    except ValueError:
        asked = []
    match asked:
        case ["status" | "reset" | "close" | "connect" as what]:
            return what, None
        case ["open"]:
            return "open", None
        case ["open", hours] if (
            hours.replace(".", "", 1).isascii() and hours.replace(".", "", 1).isdigit()
        ):
            return "open", hours
        case ["send", commit] if COMMIT.fullmatch(commit):
            return "send", commit
        case ["hand-over", builder] if BUILDER_NAME.fullmatch(builder):
            return "hand-over", builder
    raise Refused(f"there is: {USAGE}")


def ask(request: dict[str, Any], stream: bool = False) -> dict[str, Any]:
    """The running session's answer. With ``stream`` this program's input follows, once the session said yes."""
    with _session() as s:
        s.sendall(json.dumps(request).encode() + b"\n")
        if stream:
            if "refused" in (first := _first_line(s)):
                return first
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                while part := sys.stdin.buffer.read1(2**16):
                    s.sendall(part)
        with contextlib.suppress(OSError):
            s.shutdown(socket.SHUT_WR)
        answer = b"".join(iter(lambda: s.recv(2**16), b""))
    if not answer:
        raise Refused("the session ended meanwhile")
    return json.loads(answer)


def _first_line(s: socket.socket) -> dict[str, Any]:
    said = b""
    while not said.endswith(b"\n"):
        part = s.recv(1)
        if not part:
            raise Refused("the session ended meanwhile")
        said += part
    return json.loads(said)


def _session() -> socket.socket:
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(str(CONTROL))
    except OSError:
        s.close()
        raise NoSession("no session is open") from None
    return s


def open_session(builder: str, hours: str | None) -> dict[str, Any]:
    """Asks root's side for a session and waits until the machine answers."""
    with (ASKED / "open.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("a session is being opened now") from None
        with contextlib.suppress(NoSession):
            held = ask({"builder": builder, "do": "status"})
            raise Refused(f"{held['held_by']} has a session, until {held['ends_at']}")
        request = {
            "builder": builder,
            "hours": hours or DEFAULT_HOURS,
            "asked_at": now().isoformat(),
        }
        write_json(REQUEST, request, mode=0o600)
        # A session that is still ending is waited for: systemd does one after the other.
        started = subprocess.run(
            ["systemctl", "--no-ask-password", "start", UNIT], capture_output=True, text=True
        )
        if started.returncode != 0:
            raise Refused(_why_not(started.stderr))
    return ask({"builder": builder, "do": "status"})


def _why_not(said: str) -> str:
    """Root's reason when it refused, and the last session's when the machine didn't start."""
    with contextlib.suppress(OSError, ValueError, KeyError):
        return json.loads(REFUSED.read_text())["why"]
    with contextlib.suppress(OSError, ValueError, KeyError, IndexError):
        last = max(RECORDS.glob("ses_*/record.json"), key=lambda p: p.stat().st_mtime)
        return json.loads(last.read_text())["ended_because"]
    return said.strip()[-400:] or "it didn't start"


def close_session(builder: str) -> dict[str, Any]:
    try:
        session_id = json.loads(OPEN.read_text())["session_id"]
    except FileNotFoundError:
        raise NoSession("no session is open") from None
    said = ask({"builder": builder, "do": "close"})
    if "refused" in said:
        return said
    # Root's record says which session it is. The running one's answer doesn't choose what is read here.
    record, until = RECORDS / session_id / "record.json", time.monotonic() + CLOSE_SECONDS
    while not record.exists():
        if time.monotonic() > until:
            raise Refused("it is still closing. Its record will be in " + str(record.parent))
        time.sleep(1)
    written = json.loads(record.read_text())
    brief = ("session_id", "ended_because", "left_behind", "memory_peak_gib", "disk_peak_gb")
    return {
        **{k: written[k] for k in brief},
        "evidence": [e["file"] for e in written["evidence"] if "sha256" in e],
        "record": str(record),
    }


def connect(builder: str) -> int:
    """This program's input and output, carried to the machine and back."""
    with _session() as s:
        s.sendall(json.dumps({"builder": builder, "do": "connect"}).encode() + b"\n")
        if refused := _first_line(s).get("refused"):
            raise Refused(refused)
        with selectors.DefaultSelector() as either:
            either.register(0, selectors.EVENT_READ)
            either.register(s, selectors.EVENT_READ)
            while True:
                for ready, _ in either.select():
                    if ready.fileobj == 0:
                        if part := os.read(0, 2**16):
                            s.sendall(part)
                        else:
                            either.unregister(0)
                            s.shutdown(socket.SHUT_WR)
                    else:
                        if not (part := s.recv(2**16)):
                            return 0
                        sys.stdout.buffer.write(part)
                        sys.stdout.buffer.flush()


def _too_long(*_: Any) -> None:
    raise Refused("it took too long, so this stopped waiting. `status` says where it is")


def main(builder: str) -> int:
    what = ""
    try:
        what, argument = parse(os.environ.get("SSH_ORIGINAL_COMMAND", ""))
        if what == "connect":
            return connect(builder)
        signal.signal(signal.SIGALRM, _too_long)
        signal.alarm(SECONDS[what])
        if what == "open":
            said = open_session(builder, argument)
        elif what == "close":
            said = close_session(builder)
        else:
            request = {"builder": builder, "do": what, "commit": argument, "to": argument}
            said = ask(request, stream=what == "send")
    except NoSession as e:
        said = {"session_id": None, "machine_runs": False}
        if what != "status":
            said = {"refused": str(e)}
    except Refused as e:
        said = {"refused": str(e)}
    except (ConnectionError, BrokenPipeError):
        said = {"refused": "the session ended meanwhile"}
    # `connect` has the machine's own words on its output, so a refusal goes beside them.
    print(json.dumps(said, indent=2), file=sys.stderr if what == "connect" else sys.stdout)
    return 1 if "refused" in said else 0
