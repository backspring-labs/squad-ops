"""What root does before a session's process starts and after it ended, outside the machine and its account
(SIP-0120 §3.4 to §3.6).

``before`` lets a session open or refuses it, and sets its end. ``after`` runs however the session ended:
it keeps the record and the evidence, deletes the machine, looks whether anything is left, and gives the
runtime's record of the box back.
"""

from __future__ import annotations

import contextlib
import getpass
import hashlib
import json
import os
import pwd
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from layout import (
    ACCOUNT,
    BUILDER_NAME,
    CONTROL,
    EVIDENCE,
    FACTS,
    HOME,
    IMAGE_FACTS,
    MACHINE,
    NETWORK_RULES,
    OPEN,
    RECORDS,
    REFUSED,
    REQUEST,
    RUNTIME_CLIENT,
    UNIT,
    UNTOLD,
    WAY_IN_PORT,
    WORK,
    Config,
    Refused,
    builders,
    now,
    read_plain,
    write_json,
)
from secret_patterns import PATTERNS

GIB = 2**30
#: A request is answered at once, so an old one is somebody else's.
REQUEST_SECONDS = 60
#: What is kept of one session's evidence. The session's own process has the same limits.
KEPT_BYTES, KEPT_FILES = 300 * 2**20, 1000
CONTROL_GROUP = Path("/sys/fs/cgroup/system.slice") / UNIT


# -- the runtime's record of the box ---------------------------------------------------------------


def sign_in(client: dict[str, str]) -> str:
    form = {
        "grant_type": "client_credentials",
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
    }
    with urllib.request.urlopen(
        client["token_url"], urllib.parse.urlencode(form).encode(), timeout=20
    ) as answer:
        return json.load(answer)["access_token"]


def store_runtime_client(client_id: str, issuer: str) -> int:
    """Keeps where SquadOps answers and the client's secret, once the secret has signed in."""
    client = {
        "url": "http://127.0.0.1:8001",
        "token_url": issuer.rstrip("/") + "/protocol/openid-connect/token",
        "client_id": client_id,
        "client_secret": getpass.getpass(f"The secret of {client_id}: "),
    }
    try:
        sign_in(client)
    except (OSError, ValueError, KeyError) as e:
        print(f"not stored: {client_id} can't sign in at {issuer} ({e})", file=sys.stderr)
        return 1
    write_json(RUNTIME_CLIENT, client, mode=0o600)
    print(f"stored in {RUNTIME_CLIENT}, which only root can read")
    return 0


def ask_runtime(path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """The runtime's answer to ``body``, signed in as the host of engineering sessions. Its status, and
    0 with the reason when it didn't answer."""
    try:
        client = json.loads(RUNTIME_CLIENT.read_text())
        request = urllib.request.Request(
            client["url"].rstrip("/") + path,
            json.dumps(body).encode(),
            {"Authorization": f"Bearer {sign_in(client)}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=20) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as e:
        with contextlib.suppress(ValueError, OSError):
            return e.code, json.load(e)
        return e.code, {}
    except (OSError, ValueError, KeyError) as e:
        return 0, {"reason": f"{type(e).__name__}: {e}"}


def said_by(answer: dict[str, Any]) -> str:
    error = answer.get("error")
    words = error.get("message") if isinstance(error, dict) else answer.get("reason")
    return str(words or "no reason given")[:600]


def tell_open(opened: dict[str, Any]) -> None:
    """The session in the runtime's record. Without the runtime's yes nobody knows whether a Campaign
    needs the box to itself, so a runtime that doesn't answer is a refusal too."""
    status, answer = ask_runtime(
        "/api/v1/box/engineering-session",
        {
            "session_id": opened["session_id"],
            "holder": opened["builder"],
            "ends_at": opened["ends_at"],
            "reason": "an engineering session in a throwaway machine",
            "idempotency_key": f"{opened['session_id']}:open",
        },
    )
    if status == 0:
        raise Refused(f"SquadOps didn't answer, and it says who has the box ({said_by(answer)})")
    if status >= 300:
        OPEN.unlink()  # nothing was opened, so there is nothing to settle
        raise Refused(f"SquadOps refused it ({status}): {said_by(answer)}")


def tell_closed(session_id: str, why: str) -> str:
    """Gives the record back. What can't be told now is told before the next session opens, and the
    runtime counts a session as over at its end whatever it was told."""
    status, answer = ask_runtime(
        "/api/v1/box/engineering-session/close",
        {
            "session_id": session_id,
            "reason": why[:200],
            "idempotency_key": f"{session_id}:close",
        },
    )
    # 409: the runtime has another session open, or none. Either way this one is over there.
    if status in (200, 201, 409):
        (UNTOLD / session_id).unlink(missing_ok=True)
        return "told" if status != 409 else f"told, and it knew: {said_by(answer)}"
    UNTOLD.mkdir(exist_ok=True)
    (UNTOLD / session_id).touch()
    return f"not told ({status or said_by(answer)})"


# -- before ---------------------------------------------------------------------------------------


def available_gib(meminfo: str) -> float:
    for line in meminfo.splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024 / GIB
    raise Refused("the host doesn't say how much memory is available")


def host_has_room(config: Config) -> None:
    memory = available_gib(Path("/proc/meminfo").read_text())
    if memory < config.memory_available_gib:
        raise Refused(
            f"{memory:.0f} GiB of memory is available, and a session needs {config.memory_available_gib}"
        )
    free = shutil.disk_usage(HOME).free / 1e9
    if free < config.disk_free_gb:
        raise Refused(
            f"{free:.0f} GB of disk is free, and a session needs {config.disk_free_gb}: the box's floor "
            "and its own share"
        )


def read_request(config: Config, account: int) -> dict[str, Any]:
    """What the builder asked for. The account wrote it, so each part is checked. It is used once."""
    try:
        raw = json.loads(read_plain(REQUEST, 4096, owner=account))
        builder, hours = raw["builder"], float(raw["hours"])
        asked_at = datetime.fromisoformat(raw["asked_at"])
        age = (now() - asked_at).total_seconds()
    except FileNotFoundError:
        raise Refused("nobody asked for a session: `open` starts one") from None
    except (ValueError, KeyError, TypeError) as e:
        raise Refused(f"the request can't be read: {e}") from None
    finally:
        REQUEST.unlink(missing_ok=True)
    if (
        not isinstance(builder, str)
        or not BUILDER_NAME.fullmatch(builder)
        or builder not in builders()
    ):
        raise Refused("no such builder")
    if not 0 < hours <= config.longest_hours:
        raise Refused(f"a session is at most {config.longest_hours} hours")
    if not -5 <= age <= REQUEST_SECONDS:
        raise Refused("the request is an old one")
    return {"builder": builder, "hours": hours}


def before() -> int:
    os.umask(0o022)  # the unit's own is the account's: what root keeps, a builder may read
    account = pwd.getpwnam(ACCOUNT).pw_uid
    REFUSED.unlink(missing_ok=True)
    try:
        config = Config.read()
        if OPEN.exists():
            finish("the host went down, or the session's own end didn't run", None)
        clear_work()
        for session_id in sorted(p.name for p in UNTOLD.glob("ses_*")):
            tell_closed(session_id, "told late: SquadOps didn't answer at the session's end")
        asked = read_request(config, account)
        host_has_room(config)
        subprocess.run(["/usr/sbin/nft", "-f", NETWORK_RULES], check=True)
        opened_at = now()
        opened = {
            "session_id": f"ses_{secrets.token_hex(6)}",
            "builder": asked["builder"],
            "opened_at": opened_at.isoformat(),
            "ends_at": (opened_at + timedelta(hours=asked["hours"])).isoformat(),
            "image": json.loads(IMAGE_FACTS.read_text()),
        }
        # Written before the runtime is asked, so whatever happens next is settled by `after`.
        write_json(OPEN, opened)
        tell_open(opened)
    except (Refused, OSError, subprocess.CalledProcessError, ValueError, KeyError) as e:
        why = str(e) if isinstance(e, Refused) else f"{type(e).__name__}: {e}"
        write_json(REFUSED, {"at": now().isoformat(), "why": why})
        print(f"refused: {why}", file=sys.stderr)
        return 1
    print(f"{opened['session_id']} for {opened['builder']} until {opened['ends_at']}")
    return 0


# -- after ----------------------------------------------------------------------------------------


def end_processes() -> None:
    """What still runs in the session's own control group, but for this step itself. When the session's process
    is killed, systemd runs this step first and would end the machine after it."""
    with contextlib.suppress(OSError):
        for pid in (CONTROL_GROUP / "cgroup.procs").read_text().split():
            if int(pid) != os.getpid():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(int(pid), signal.SIGKILL)
    until = time.monotonic() + 10
    while the_machines_processes() and time.monotonic() < until:
        time.sleep(0.2)


def the_machines_processes() -> list[str]:
    account, found = pwd.getpwnam(ACCOUNT).pw_uid, []
    for process in Path("/proc").glob("[0-9]*/comm"):
        with contextlib.suppress(OSError):
            if os.stat(process.parent).st_uid == account:
                if process.read_text().startswith("qemu-system"):
                    found.append(process.parent.name)
    return found


def clear_work() -> None:
    """Everything the account kept. The folder itself stays, and stays the account's."""
    for entry in WORK.iterdir():
        if entry == REQUEST or entry.name == "open.lock":
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()


def keep_evidence(into: Path) -> list[dict[str, Any]]:
    """The evidence in root's own folder, a plain file at a time, with each one's checksum and what in
    it looks like a credential."""
    account = pwd.getpwnam(ACCOUNT).pw_uid
    kept: list[dict[str, Any]] = []
    left = KEPT_BYTES
    for folder, _, names in os.walk(EVIDENCE, followlinks=False):
        for name in sorted(names):
            source = Path(folder) / name
            where = source.relative_to(EVIDENCE)
            row: dict[str, Any] = {"file": str(where)}
            kept.append(row)
            try:
                if len(kept) > KEPT_FILES:
                    raise Refused(f"over {KEPT_FILES} files")
                content = read_plain(source, left, owner=account)
            except (OSError, Refused) as e:
                row["left_out"] = str(e)
                continue
            left -= len(content)
            (into / where).parent.mkdir(parents=True, exist_ok=True)
            (into / where).write_bytes(content)
            text = content.decode("utf-8", "replace")
            row["sha256"] = hashlib.sha256(content).hexdigest()
            row["looks_like_a_credential"] = [k for k, rx in PATTERNS.items() if rx.search(text)]
    return kept


def facts_said() -> list[dict[str, Any]]:
    try:
        text = read_plain(FACTS, 5 * 2**20, owner=pwd.getpwnam(ACCOUNT).pw_uid).decode()
    except (OSError, Refused, ValueError) as e:
        return [{"what": "no_facts", "why": str(e)}]
    said = []
    for line in text.splitlines():
        with contextlib.suppress(
            ValueError
        ):  # the last line, cut short when the process was killed
            said.append(json.loads(line))
    return said


def whats_left() -> list[str]:
    """Whatever of the session still exists. It should be nothing."""
    left = [f"the machine's process {pid}" for pid in the_machines_processes()]
    left += [f"{p}" for p in (MACHINE, EVIDENCE, FACTS) if os.path.lexists(p)]
    if CONTROL.exists() and answers(CONTROL):
        left.append("the session's socket answers")
    with contextlib.suppress(OSError), socket.socket() as s:
        # Bound, not connected to: the network rules refuse everybody else's connection.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", WAY_IN_PORT))
        except OSError:
            left.append(f"something listens on the way in, 127.0.0.1:{WAY_IN_PORT}")
    return left


def answers(path: Path) -> bool:
    with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as s:
        s.connect(str(path))
        return True
    return False


def unit_memory_peak() -> float | None:
    with contextlib.suppress(OSError, ValueError):
        peak = (CONTROL_GROUP / "memory.peak").read_text()
        return round(int(peak) / GIB, 1)
    return None


def biggest_disk(facts: list[dict[str, Any]]) -> float:
    sizes = [f["bytes"] for f in facts if f.get("what") == "disk_deleted"]
    with contextlib.suppress(OSError):
        seen = os.lstat(MACHINE / "disk.qcow2")
        if stat.S_ISREG(seen.st_mode):
            sizes.append(seen.st_blocks * 512)
    return round(max(sizes, default=0) / 1e9, 1)


def finish(otherwise: str, memory_peak: float | None) -> dict[str, Any]:
    """Settles the session that root's record says is open, and writes its record. ``otherwise`` says why it
    ended, when the session's own process didn't get to say so."""
    opened = json.loads(OPEN.read_text())
    folder = RECORDS / opened["session_id"]
    folder.mkdir(exist_ok=True)
    end_processes()
    facts = facts_said()
    ended = next((f["why"] for f in reversed(facts) if f.get("what") == "ending"), otherwise)
    disk = biggest_disk(facts)
    kept = keep_evidence(folder / "evidence")
    clear_work()
    record = {
        "schema": "squadops.engineering-session/v1",
        **opened,
        "ended_at": now().isoformat(),
        "ended_because": ended,
        "memory_peak_gib": memory_peak,
        "disk_peak_gb": disk,
        "left_behind": whats_left(),
        "runtime": tell_closed(opened["session_id"], ended),
        "evidence": kept,
        "facts": facts,
    }
    write_json(folder / "record.json", record)
    OPEN.unlink()
    return record


def after() -> int:
    os.umask(0o022)
    if not OPEN.exists():
        return 0  # refused before anything was opened
    result = os.environ.get("SERVICE_RESULT", "unknown")
    because = {
        "watchdog": "its process hung, and systemd ended it",
        "oom-kill": "it used up its memory",
        "signal": "it was killed from outside",
        "timeout": "it didn't start or stop in time",
    }.get(result, f"its process ended ({result})")
    if REFUSED.exists():
        because = "refused: " + json.loads(REFUSED.read_text())["why"]
    record = finish(because, unit_memory_peak())
    print(f"{record['session_id']} ended: {record['ended_because']}")
    return 1 if record["left_behind"] else 0
