"""What root does before a session's process starts and after it ended, outside the machine and its account
(SIP-0120 §3.4 to §3.6).

``before`` lets a session open or refuses it, and sets its end. ``after`` runs however the session ended:
it keeps the record and the evidence, deletes the machine, looks whether anything is left, and gives the
runtime's record of the box back.

What ran in the machine may have broken out of it, and then its account on the host does what that code
wants. So root follows no name in the account's folder, believes nothing that is written there, and waits for
nothing without a limit. A step of ``after`` that goes wrong is written down, and the next one runs: whatever
was left there, the session ends.
"""

from __future__ import annotations

import contextlib
import getpass
import hashlib
import itertools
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
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any, TypeVar

from layout import (
    ACCOUNT,
    ALL_BYTES,
    BUILDER_NAME,
    CONTROL,
    EVIDENCE,
    FACTS,
    FILES,
    HOME,
    IMAGE,
    IMAGE_FACTS,
    IMAGE_UNIT,
    KEPT,
    MACHINE,
    MACHINE_ACCOUNT,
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
T = TypeVar("T")
#: A request is answered at once, so an old one is somebody else's.
REQUEST_SECONDS = 60
#: What each step of `after` may take. Together they stay under the unit's TimeoutStopSec.
HAND_OUT_SECONDS, LOOK_SECONDS, DELETE_SECONDS = 30, 20, 60
#: The clean image is about 3 GB.
COPY_SECONDS = 600
PROGRAMS = Path(__file__).resolve().parent
CONTROL_GROUP = Path("/sys/fs/cgroup/system.slice") / UNIT


# -- the runtime's record of the box ---------------------------------------------------------------


def only_roots(url: str) -> None:
    """Refuses an address of this host where another account listens: while SquadOps is down, anybody here could
    wait on its port for the secret."""
    port = urllib.parse.urlsplit(url).port or 80
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        for line in Path(table).read_text().splitlines()[1:]:
            part = line.split()
            listens = part[3] == "0A" and int(part[1].rpartition(":")[2], 16) == port
            if listens and part[7] != "0":
                raise PermissionError(f"what listens on port {port} isn't root's")


def sign_in(client: dict[str, str]) -> str:
    only_roots(client["token_url"])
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
        only_roots(client["url"])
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


def is_up(unit: str) -> bool:
    """A session and the building of the image use the same account and the same folder, and each clears them for
    itself. So each asks for the other first. A unit counts as starting before its first step, so of two that start
    together at least one sees the other.

    Raises:
        Refused: systemd gave no answer, which isn't a no.
    """
    asked = ["systemctl", "show", unit, "-p", "ActiveState", "--value"]
    said = subprocess.run(asked, capture_output=True, text=True, timeout=10)
    state = said.stdout.strip()
    if said.returncode or not state:
        raise Refused(f"systemd doesn't say whether {unit} runs: {said.stderr.strip()[-200:]}")
    return state in ("active", "activating", "deactivating")


def settle_an_earlier_session() -> None:
    if OPEN.exists():
        finish("the host went down, or the session's own end didn't run", None)
    clear_work()


def before_image() -> int:
    """The first step of the image's own unit: nothing of a session's is there, and the network rules are."""
    os.umask(0o022)
    if is_up(UNIT):
        print("refused: a session is open", file=sys.stderr)
        return 1
    settle_an_earlier_session()
    load_network_rules()
    return 0


def keep_image() -> int:
    """The new clean image in its place. The image's own unit runs this as its last step, so no session opens
    meanwhile. It is read as the account, so a link there leads to nothing that the account can't read, and it is
    copied, so the file in place was never the account's to change.

    The copying runs as the account with the host's own view of the files, and another process of the account's could
    look through it. So what the building left running is ended first."""
    os.umask(0o022)
    end_processes()
    if left := the_accounts_processes():
        print(f"not kept: {len(left)} processes of the building can't be ended", file=sys.stderr)
        return 1
    account = pwd.getpwnam(MACHINE_ACCOUNT)
    parts = {name: IMAGE.with_name(name) for name in (IMAGE.name, IMAGE_FACTS.name)}
    for name, place in parts.items():
        with place.with_name(name + ".new").open("wb") as f:
            subprocess.run(
                ["/usr/bin/cat", WORK / "image" / name], check=True, stdout=f, cwd="/",
                user=account.pw_uid, group=account.pw_gid, extra_groups=[], timeout=COPY_SECONDS,
            )  # fmt: skip
    for name, place in parts.items():
        place.with_name(name + ".new").replace(place)
    clear_work()
    return 0


def load_network_rules() -> None:
    subprocess.run(["/usr/sbin/nft", "-f", NETWORK_RULES], check=True)


def before() -> int:
    os.umask(0o022)  # the unit's own is the account's: what root keeps, a builder may read
    account = pwd.getpwnam(ACCOUNT).pw_uid
    REFUSED.unlink(missing_ok=True)
    opened: dict[str, Any] | None = None
    try:
        config = Config.read()
        if is_up(IMAGE_UNIT):
            raise Refused("the clean image is being built")
        settle_an_earlier_session()
        for session_id in sorted(p.name for p in UNTOLD.glob("ses_*")):
            tell_closed(session_id, "told late: SquadOps didn't answer at the session's end")
        asked = read_request(config, account)
        host_has_room(config)
        load_network_rules()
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
    except Exception as e:  # whatever it was, the builder reads why, and nothing opened
        why = str(e) if isinstance(e, Refused) else f"{type(e).__name__}: {e}"
        write_json(REFUSED, {"at": now().isoformat(), "why": why, "opened": opened is not None})
        print(f"refused: {why}", file=sys.stderr)
        return 1
    print(f"{opened['session_id']} for {opened['builder']} until {opened['ends_at']}")
    return 0


# -- after ----------------------------------------------------------------------------------------


def end_processes() -> None:
    """Whatever still runs as the machine's account. It runs nothing but a session. When the session's process
    is killed, systemd runs this step first and would end the machine after it."""
    until = time.monotonic() + 10
    while (running := the_accounts_processes()) and time.monotonic() < until:
        for pid in running:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        time.sleep(0.2)


def the_accounts_processes() -> list[int]:
    """Read from each process's own status: the folder's owner is root's for one that hides itself."""
    account, found = pwd.getpwnam(MACHINE_ACCOUNT).pw_uid, []
    for status in Path("/proc").glob("[0-9]*/status"):
        with contextlib.suppress(OSError):
            words = status.read_text(errors="replace")
            ids = next(line for line in words.splitlines() if line.startswith("Uid:")).split()[1:]
            if str(account) in ids and "\nState:\tZ" not in words:
                found.append(int(status.parent.name))
    return found


def clear_work() -> None:
    """Everything the account kept. The folder itself stays, because a unit that runs has it as a mount.
    `find` follows no link, and takes a tree of any depth and with any number of names."""
    done = subprocess.run(
        ["/usr/bin/find", WORK, "-xdev", "-mindepth", "1", "-delete"],
        timeout=DELETE_SECONDS, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd="/",
    )  # fmt: skip
    if done.returncode:
        raise OSError(done.stderr[-300:].decode("utf-8", "replace").strip())


@contextlib.contextmanager
def as_the_account(what: str, folder: Path, seconds: float) -> Iterator[IO[bytes]]:
    """``hand_out.py``'s words, which runs as the machine's account and is stopped after ``seconds``.

    Raises:
        Refused: it was stopped, or it failed, so there may be more than it said.
    """
    account = pwd.getpwnam(MACHINE_ACCOUNT)
    who: dict[str, Any] = {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": []}
    child = subprocess.Popen(
        [sys.executable, "-I", PROGRAMS / "session_host.py", what, folder],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd="/", env={},
        **(who if os.geteuid() == 0 else {}),
    )  # fmt: skip
    assert child.stdout is not None
    too_late = threading.Timer(seconds, child.kill)
    too_late.start()
    try:
        yield child.stdout
        if code := child.wait():
            raise Refused(f"`{what}` broke off ({code}), or it wasn't done within {seconds} s")
    finally:
        too_late.cancel()
        child.kill()
        child.wait()


def keep_evidence(into: Path, kept: list[dict[str, Any]]) -> None:
    """The evidence in root's own folder, with each file's checksum, a row each in ``kept``. Every name and size
    is checked here again, because whoever owns the files could say anything."""
    shutil.rmtree(into, ignore_errors=True)  # of an earlier try at this
    left = ALL_BYTES
    with as_the_account("hand-out", EVIDENCE, HAND_OUT_SECONDS) as out:
        while line := out.readline(4096):
            if len(kept) >= FILES:
                raise Refused(f"over {FILES} files")
            said = json.loads(line)
            if "left_out" in said:
                kept.append(
                    {"file": str(said["left_out"])[:300], "left_out": str(said["why"])[:300]}
                )
                continue
            name, size = said["file"], said["size"]
            if not KEPT.fullmatch(name) or not 0 <= size <= left:
                raise Refused(f"{ascii(name)[:300]} of {size} bytes isn't taken")
            left -= size
            content = out.read(size)
            if len(content) != size:
                raise Refused(f"{name} broke off")
            (into / name).parent.mkdir(parents=True, exist_ok=True)
            (into / name).write_bytes(content)
            kept.append({
                "file": name,
                "sha256": hashlib.sha256(content).hexdigest(),
                "looks_like_a_credential": None,  # until it was searched
            })  # fmt: skip


def look_for_credentials(folder: Path, kept: list[dict[str, Any]]) -> None:
    """Fills in what in each file looks like a credential. It stays ``None`` for one that wasn't searched in
    time, and its reader has to take it for one that may hold some."""
    rows = {row["file"]: row for row in kept if "sha256" in row}
    if not rows:
        return
    with as_the_account("look", folder, LOOK_SECONDS) as out:
        for line in out:
            said = json.loads(line)
            rows[said["file"]]["looks_like_a_credential"] = [
                k for k in PATTERNS if k in said["looks_like"]
            ]


def facts_said() -> list[dict[str, Any]]:
    """What the session wrote down, as far as it reads like it: a line each, with plain values."""
    if not os.path.lexists(FACTS):
        return []  # its process never ran
    said = []
    for line in read_plain(FACTS, 20 * 2**20).decode("utf-8", "replace").splitlines():
        # The last line is cut short when the process was killed.
        with contextlib.suppress(ValueError, RecursionError):
            fact = json.loads(line)
            if isinstance(fact, dict) and isinstance(fact.get("what"), str):
                said.append({k: v for k, v in fact.items() if _plain(v)})
    return said


def _plain(value: Any) -> bool:
    if isinstance(value, list):
        return all(v is None or isinstance(v, str | int | float) for v in value)
    return value is None or isinstance(value, str | int | float)


def whats_left() -> list[str]:
    """Whatever of the session still exists. It should be nothing."""
    left = [f"the account's process {pid}" for pid in the_accounts_processes()[:20]]
    left += [ascii(str(p))[:300] for p in itertools.islice(WORK.iterdir(), 20)]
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
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        try:
            s.connect(str(path))
        except (BlockingIOError, TimeoutError):
            return True  # somebody listens, and is busy
        except OSError:
            return False
    return True


def unit_memory_peak() -> float | None:
    with contextlib.suppress(OSError, ValueError):
        peak = (CONTROL_GROUP / "memory.peak").read_text()
        return round(int(peak) / GIB, 1)
    return None


def biggest_disk(facts: list[dict[str, Any]]) -> float:
    sizes = [f["bytes"] for f in facts if f["what"] == "disk_deleted" and _whole(f.get("bytes"))]
    with contextlib.suppress(OSError):
        seen = os.lstat(MACHINE / "disk.qcow2")
        if stat.S_ISREG(seen.st_mode):
            sizes.append(seen.st_blocks * 512)
    return round(max(sizes, default=0) / 1e9, 1)


def _whole(value: Any) -> bool:
    return isinstance(value, int) and 0 <= value < 2**50


def finish(otherwise: str, memory_peak: float | None) -> dict[str, Any]:
    """Settles the session that root's record says is open, and writes its record. ``otherwise`` says why it
    ended, as far as the host saw. The session's own word goes first, when it got to say so."""
    opened = json.loads(OPEN.read_text())
    folder = RECORDS / opened["session_id"]
    folder.mkdir(exist_ok=True)
    wrong: list[str] = []

    def step(what: str, do: Callable[[], T], without: T) -> T:
        try:
            return do()
        except Exception as e:  # nothing that was left there may stop the steps after it
            wrong.append(f"{what}: {type(e).__name__}: {e}"[:400])
            return without

    kept: list[dict[str, Any]] = []
    step("ending its processes", end_processes, None)
    facts = step("reading what it wrote down", facts_said, [])
    said = [f["why"] for f in facts if f["what"] == "ending" and isinstance(f.get("why"), str)]
    ended = said[-1][:400] if said else otherwise
    disk = step("measuring its disk", lambda: biggest_disk(facts), None)
    step("keeping its evidence", lambda: keep_evidence(folder / "evidence", kept), None)
    step("deleting it", clear_work, None)
    record = {
        "schema": "squadops.engineering-session/v1",
        **opened,
        "ended_at": now().isoformat(),
        "ended_because": ended,
        "the_host_saw": otherwise,
        "memory_peak_gib": memory_peak,
        "disk_peak_gb": disk,
        "left_behind": step("looking what is left", whats_left, ["nobody could look"]),
        "runtime": step(
            "telling SquadOps", lambda: tell_closed(opened["session_id"], ended), "not told"
        ),
        "evidence": kept,
        "facts": facts,
        "went_wrong": wrong,
    }
    step("looking for credentials", lambda: look_for_credentials(folder / "evidence", kept), None)
    write_json(folder / "record.json", record)
    OPEN.unlink()
    return record


def after() -> int:
    os.umask(0o022)
    refused = json.loads(REFUSED.read_text()) if REFUSED.exists() else None
    # Refused before anything was opened. An earlier session that isn't settled yet is the next one's to settle: the
    # clean image may be being built in its folder.
    if not OPEN.exists() or (refused and not refused["opened"]):
        return 0
    result = os.environ.get("SERVICE_RESULT", "unknown")
    because = {
        "watchdog": "its process hung, and systemd ended it",
        "oom-kill": "it used up its memory",
        "signal": "it was killed from outside",
        "timeout": "it didn't start or stop in time",
    }.get(result, f"its process ended ({result})")
    if refused:
        because = "refused: " + refused["why"]
    record = finish(because, unit_memory_peak())
    print(f"{record['session_id']} ended: {record['ended_because']}")
    for wrong in record["went_wrong"]:
        print(f"went wrong: {wrong}", file=sys.stderr)
    return 1 if record["left_behind"] else 0
