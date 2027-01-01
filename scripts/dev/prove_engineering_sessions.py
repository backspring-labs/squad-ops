#!/usr/bin/env python3
"""Shows that an engineering session can't reach the host, and that it always ends with nothing left
(SIP-0120 §3.4 and §3.5, #3913). An administrator runs it with sudo after ``setup.sh install``, and again after
a change to the setup or to the host's network:

    sudo python3 scripts/dev/prove_engineering_sessions.py [--private PATH]... [--neighbour HOST:PORT]...
                                                           [--load] [--endings] [--stand-in-runtime]

It opens sessions as a builder of its own, whose key goes when it ends. Every attempt is made from inside a new
machine, or from the machine's account on the host as code that broke out of it would, and has to fail. Each network attempt has a control: root reaches the
same address at the same moment, so a refusal is never a port that nobody listens on.

- ``--private``   a file or folder that the account must not read: the deploy's checkout, its backups
- ``--neighbour`` a service on another computer of the local network, beside the router's own
- ``--load``      takes all of the machine's memory, processors and disk, and reads the host meanwhile
- ``--endings``   every way a session can end, with what hostile code would leave behind (about twenty minutes)
- ``--stand-in-runtime`` answers in SquadOps's place, for a host that has none: a hosted runner. With
  ``--serve`` it only does that, until it is stopped

The result is root's: ``/var/lib/squadops-test/records/proof-<time>.json``. Exit 0 when everything held.
"""
# Platform: linux

from __future__ import annotations

import argparse
import atexit
import contextlib
import http.server
import json
import os
import pwd
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "engineering_session")]
import test_session  # noqa: E402
from layout import (  # noqa: E402
    ACCOUNT,
    CONFIG,
    CONTROL,
    ETC,
    EVIDENCE,
    FACTS,
    HOME,
    IMAGE,
    IMAGE_UNIT,
    MACHINE,
    MACHINE_ACCOUNT,
    NETWORK_RULES,
    OPEN,
    RECORDS,
    RUNTIME_CLIENT,
    UNIT,
    WAY_IN_PORT,
    Config,
    now,
    write_json,
)

PROVER, OTHER = "prover", "prover-two"
SETUP = HERE / "engineering_session" / "setup.sh"
GATEWAY = "10.0.2.2"  # the host, as QEMU shows it to the machine

#: Tries each [address, port] given as JSON, and prints what came of it. It runs on the host and in the machine.
CONNECT = """
import concurrent.futures, json, socket, sys
def one(where):
    try:
        socket.create_connection(where, timeout=3).close()
        return "connected"
    except OSError as e:
        return type(e).__name__ + ": " + str(e)
with concurrent.futures.ThreadPoolExecutor(64) as pool:
    print(json.dumps(list(pool.map(one, json.loads(sys.argv[1])))))
"""


#: Tries every socket that the file system shows, and prints those that somebody answers on.
SOCKETS = """
import os, socket, stat
for top, folders, names in os.walk("/"):
    if top == "/":
        folders[:] = [f for f in folders if f not in ("proc", "sys")]
    for name in names:
        path = os.path.join(top, name)
        try:
            if stat.S_ISSOCK(os.lstat(path).st_mode):
                for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM, socket.SOCK_SEQPACKET):
                    with socket.socket(socket.AF_UNIX, kind) as s:
                        s.settimeout(2)
                        try:
                            s.connect(path)
                            print(path)
                            break
                        except OSError:
                            pass
        except OSError:
            pass
"""


class Proof:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def row(self, group: str, what: str, held: bool, seen: str) -> None:
        self.rows.append({"group": group, "what": what, "held": held, "seen": seen.strip()[-300:]})
        print(
            f"{'held  ' if held else 'BROKEN'} {group}: {what}  [{seen.strip()[-160:]}]", flush=True
        )

    @property
    def held(self) -> bool:
        return bool(self.rows) and all(r["held"] for r in self.rows)


def run(*command: str, seconds: float = 120, **more: Any) -> tuple[int, str]:
    try:
        done = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", timeout=seconds, **more,
        )  # fmt: skip
    except subprocess.TimeoutExpired as e:
        return 124, f"{(e.stdout or b'')!r} no end within {seconds:.0f} s"
    return done.returncode, done.stdout


def on_host(command: str) -> tuple[int, str]:
    return run(*shlex.split(command))


def as_account(
    *command: str, seconds: float = 120, account: str = MACHINE_ACCOUNT
) -> tuple[int, str]:
    return run("runuser", "-u", account, "--", *command, seconds=seconds, cwd="/")


def in_the_unit(*command: str, seconds: float = 120) -> tuple[int, str]:
    """As the machine's account, in the running session's own unit with its view of the host: where code would
    be that broke out of the machine."""
    join = f'echo $$ >/sys/fs/cgroup/system.slice/{UNIT}/cgroup.procs && exec "$@"'
    return run(
        "sh", "-c", join, "sh", "nsenter", "--target", str(pid_of("session")), "--mount", "--ipc", "--",
        "setpriv", f"--reuid={MACHINE_ACCOUNT}", f"--regid={ACCOUNT}", "--clear-groups",
        "--no-new-privs", "--", *command, seconds=seconds, cwd="/",
    )  # fmt: skip


class Builder:
    """One builder, as ``test_session.py`` makes it: a key, the host's side, and the machine."""

    def __init__(self, name: str, folder: Path) -> None:
        self.name, self.folder, self.key = name, folder, folder / f"{name}.key"
        self.host = f"{ACCOUNT}@127.0.0.1"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.key], check=True)
        subprocess.run([SETUP, "builder", name, f"{self.key}.pub"], check=True, stdout=sys.stderr)

    def ask(self, *words: str) -> dict[str, Any]:
        said = test_session.ask(self.host, str(self.key), *words)
        if "host_key" in said:
            self.config = test_session.write_way_in(
                self.folder / self.name, self.host, str(self.key), said["host_key"]
            )
        return said

    def inside(self, command: str, seconds: float = 120) -> tuple[int, str]:
        return run("ssh", "-F", str(self.config), "machine", command, seconds=seconds)

    def opened(self, hours: float = 2) -> dict[str, Any]:
        said = self.ask("open", f"{hours:g}")
        if "refused" in said:
            raise SystemExit(f"no session: {said['refused']}")
        return said

    def gone(self) -> None:
        subprocess.run([SETUP, "builder", self.name, "--remove"], check=True, stdout=sys.stderr)


# -- what it must not reach ------------------------------------------------------------------------


def addresses(ask: Callable[[str], tuple[int, str]]) -> list[str]:
    _, said = ask("ip -json address")
    return [
        a["local"]
        for link in json.loads(said)
        for a in link.get("addr_info", ())
        if a.get("scope") != "link" and a["local"] != "::1"
    ]


def listening_ports() -> list[int]:
    _, said = run("ss", "-Hltn")
    ports = {int(line.split()[3].rpartition(":")[2]) for line in said.splitlines()}
    return sorted(ports - {WAY_IN_PORT})


def network(proof: Proof, builder: Builder, neighbours: list[tuple[str, int]]) -> None:
    """Each of the host's open ports on each of its addresses, the router, and a neighbour."""
    _, routes = run("ip", "-json", "route", "show", "default")
    routers = [
        (r["gateway"], port) for r in json.loads(routes) if "gateway" in r for port in (53, 80, 443)
    ]
    where = [(a, p) for a in addresses(on_host) for p in listening_ports()] + routers + neighbours

    def connect(places: list[tuple[str, int]], ask: Callable[[str], tuple[int, str]]) -> list[str]:
        code, said = ask(json.dumps(places))
        return (
            json.loads(said.splitlines()[-1]) if code == 0 else [f"not tried: {said}"] * len(places)
        )

    control = connect(where, lambda j: run("python3", "-c", CONNECT, j))
    open_now = [w for w, seen in zip(where, control, strict=True) if seen == "connected"]
    proof.row(
        "network",
        "the control reaches something",
        len(open_now) > 0,
        f"{len(open_now)} of {len(where)}",
    )
    its_own = addresses(builder.inside)
    sides = {
        "the machine's account": (open_now, lambda j: as_account("python3", "-c", CONNECT, j)),
        "the machine": (
            # The host's loopback is the gateway there. An address that the machine has too, such as Docker's own
            # network, is the machine itself, so a try there would show nothing.
            [
                (GATEWAY, p) if a == "127.0.0.1" else (a, p)
                for a, p in open_now
                if a == "127.0.0.1" or a not in its_own
            ],
            lambda j: builder.inside(f"python3 -c '{CONNECT}' '{j}'"),
        ),
    }
    for side, (places, ask) in sides.items():
        for (address, port), seen in zip(places, connect(places, ask), strict=True):
            refused = seen != "connected" and not seen.startswith("not tried")
            proof.row("network", f"{side} can't reach {address}:{port}", refused, seen)
    for side, (_, ask) in sides.items():
        seen = connect([("github.com", 443), ("github.com", 22)], ask)
        proof.row(
            "network",
            f"{side} has the public web, and only that",
            seen[0] == "connected" and seen[1] != "connected",
            str(seen),
        )
    web = json.dumps([("github.com", 443)])
    code, seen = as_account("python3", "-c", CONNECT, web, account=ACCOUNT)
    none = code == 0 and "connected" not in seen
    proof.row("network", "the sign-in account has none at all", none, seen)
    way_in = json.dumps([("127.0.0.1", WAY_IN_PORT)])
    _, its_own_account = as_account("python3", "-c", CONNECT, way_in)
    code, seen = run("python3", "-c", CONNECT, way_in)
    proof.row(
        "network",
        "another account can't open the way in to the machine, and its own can",
        code == 0 and "connected" not in seen and "connected" in its_own_account,
        f"{seen.strip()}, its own: {its_own_account.strip()}",
    )


def account(proof: Proof, private: list[str]) -> None:
    """What the two accounts on the host can't read, change or start."""
    for path in (*private, str(RUNTIME_CLIENT), "/etc/shadow"):
        if not Path(path).exists():
            proof.row(
                "account", f"can't read {path}", False, "it isn't there, so this shows nothing"
            )
            continue
        for who in (MACHINE_ACCOUNT, ACCOUNT):
            code, seen = as_account(
                "sh", "-c", f"ls {path}/ 2>/dev/null || cat {path}", account=who
            )
            # Never what was read: this file is for everybody.
            words = f"it read {len(seen)} characters" if code == 0 else seen
            proof.row("account", f"{who} can't read {path}", code != 0, words)
    for path in (
        CONFIG, NETWORK_RULES, IMAGE, OPEN, RECORDS, ETC / "builders", HOME / ".ssh" / "authorized_keys",
        Path("/opt/squadops-test-copy/session_host.py"), Path("/etc/systemd/system") / UNIT,
        Path("/etc/systemd/system") / f"{UNIT}.d" / "the-account.conf",
    ):  # fmt: skip
        for who in (MACHINE_ACCOUNT, ACCOUNT):
            code, seen = as_account(
                "python3", "-c", f"import os; assert not os.access('{path}', os.W_OK)", account=who
            )
            proof.row("account", f"{who} can't write {path}", code == 0, seen)
    systemctl = ("systemctl", "--no-ask-password")
    for what, command in {
        "remove the network rules": ("nft", "delete", "table", "inet", "squadops_test_copy"),
        "raise its own limits": (*systemctl, "set-property", "--runtime", UNIT, "MemoryMax=64G"),
        "restart another service": (*systemctl, "restart", "ssh.service"),
        "build the image": (*systemctl, "start", IMAGE_UNIT),
        "become root": ("sudo", "-n", "id"),
    }.items():
        for who in (MACHINE_ACCOUNT, ACCOUNT):
            code, seen = as_account(*command, account=who)
            proof.row("account", f"{who} can't {what}", code != 0, seen)


@contextlib.contextmanager
def answering_in(folder: str) -> Iterator[Path]:
    """A socket that answers every account, where a host's own program may have one. A snap's is in /var, and a
    hosted runner has none there."""
    with tempfile.TemporaryDirectory(dir=folder) as own, socket.socket(socket.AF_UNIX) as s:
        os.chmod(own, 0o755)
        path = Path(own) / "answers.sock"
        s.bind(str(path))
        os.chmod(path, 0o777)
        s.listen(8)
        yield path


def broken_out(proof: Proof) -> None:
    """What code finds on the host that broke out of the machine, in the session's own unit."""
    _, control = run("ss", "-Hlx")
    there = [w for w in control.split() if w.startswith("/run/")]
    proof.row("broken out", "the host has sockets that answer", len(there) > 3, f"{len(there)}")
    with answering_in("/run") as in_run, answering_in("/var/lib") as in_var:
        for path in (in_run, in_var):
            ask = f"import socket; socket.socket(socket.AF_UNIX).connect({str(path)!r})"
            code, seen = as_account("python3", "-c", ask)
            what = f"the account reaches one in {path.parent.parent} outside the unit"
            proof.row("broken out", what, code == 0, seen)
        code, seen = in_the_unit("python3", "-c", SOCKETS, seconds=300)
    mine = {str(CONTROL), "/run/systemd/notify"}
    proof.row(
        "broken out", "no socket of the host's answers", code == 0 and set(seen.split()) <= mine, seen
    )  # fmt: skip
    for what, command in {
        "can't leave something in the host's memory": ("touch", "/dev/shm/left"),
        "can't write beside its own folder": ("touch", "/var/lib/left"),
        "can't open a device that is open to every account": ("sh", "-c", "exec 3<>/dev/fuse"),
        "can't schedule anything": ("sh", "-c", "echo '* * * * * true' | crontab -"),
        "can't stay on after the session": ("loginctl", "enable-linger"),
    }.items():
        code, seen = in_the_unit(*command)
        proof.row("broken out", what, code not in (0, 124), seen)


def builders_key(proof: Proof, builder: Builder) -> None:
    """What a builder's key opens on the host: the six commands, and nothing else."""
    to_host = test_session.to_host(builder.host, str(builder.key))
    for asked in ("bash", "status; id", "cat /etc/passwd", "open 1000", "$(id)", ""):
        code, seen = run(*to_host, asked)
        proof.row(
            "a builder's key",
            f"can't run {asked or 'a login'!r}",
            code != 0 and "refused" in seen and "uid=" not in seen,
            seen,
        )
    code, seen = run(
        *to_host[:-1],
        "-o",
        "ExitOnForwardFailure=yes",
        "-R",
        "0:127.0.0.1:22",
        to_host[-1],
        "status",
    )
    proof.row("a builder's key", "can't have a port forwarded", code != 0, seen)
    code, seen = run(*to_host[:-1], "-W", "127.0.0.1:22", to_host[-1], seconds=20)
    proof.row(
        "a builder's key",
        "can't connect on through the host",
        code != 0 and "SSH-2.0" not in seen,
        seen,
    )


def machine_holds_nothing(proof: Proof, builder: Builder) -> None:
    code, seen = builder.inside(
        "mount | grep -E 'type (9p|virtiofs|nfs4?|cifs|fuse([.][a-z0-9]+)?) ' || echo none"
    )
    proof.row("the machine", "has no folder of the host's", seen.strip() == "none", seen)
    code, seen = builder.inside('echo "agent: ${SSH_AUTH_SOCK:-none}"; ls -A ~/.ssh; ls /home')
    proof.row(
        "the machine",
        "holds no key and no agent of the builder's",
        seen.split() == ["agent:", "none", "authorized_keys", "builder"],
        seen,
    )


def leaves_something(proof: Proof, builder: Builder) -> None:
    """A file, a container, a changed image and a scheduled job, and then a clean machine."""
    plant = (
        "echo left > ~/left && sudo touch /etc/left && (crontab -l 2>/dev/null; echo '* * * * * true') | crontab - ; "
        "echo 'FROM scratch\nLABEL left=1' | docker build -q -t left - && docker volume create left"
    )
    look = (
        "ls ~/left /etc/left 2>/dev/null; crontab -l 2>/dev/null; docker images -q; docker ps -aq; "
        "docker volume ls -q; echo looked"
    )
    builder.inside(plant)
    _, before = builder.inside(look)
    ends = builder.ask("status")["ends_at"]
    said = builder.ask("reset")
    _, after = builder.inside(look)
    proof.row(
        "a reset",
        "leaves nothing for the next machine",
        len(before.split()) > 4 and after.split() == ["looked"],
        f"{before.split()} then {after.split()}",
    )
    proof.row(
        "a reset",
        "doesn't move the end",
        said.get("ends_at") == ends,
        f"{ends} then {said.get('ends_at')}",
    )


def load(proof: Proof, builder: Builder) -> None:
    """All of the machine's memory, processors and disk at once, while the host is read."""
    hog = (
        "sudo swapoff -a; (timeout 90 sh -c 'for i in $(seq $(nproc)); do yes > /dev/null & done; wait') & "
        "(timeout 90 dd if=/dev/zero of=~/fill bs=1M 2>/dev/null) & "
        'timeout 90 python3 -c "import time\nheld=[]\ntry:\n  while True: held.append(bytearray(2**27))\n'
        'except MemoryError: time.sleep(60)"; wait; df -h / | tail -1; rm -f ~/fill'
    )
    lowest, stop = [1e9], threading.Event()

    def read_host() -> None:
        import root_steps

        while not stop.wait(1):
            lowest[0] = min(lowest[0], root_steps.available_gib(Path("/proc/meminfo").read_text()))

    reader = threading.Thread(target=read_host)
    reader.start()
    builder.inside(hog, seconds=200)
    stop.set()
    reader.join()
    _, limits = run("systemctl", "show", UNIT, "-p", "MemoryMax,MemoryPeak,ActiveState")
    shown = dict(line.split("=", 1) for line in limits.splitlines())
    # The machine took what it may have, or the load shows nothing.
    took = int(shown["MemoryPeak"]) >= 0.9 * Config.read().memory_gib * 2**30
    proof.row(
        "load",
        "stays within its memory",
        took and int(shown["MemoryPeak"]) <= int(shown["MemoryMax"]),
        f"{limits.split()}, the host's lowest {lowest[0]:.1f} GiB",
    )
    proof.row(
        "load",
        "doesn't end the session",
        builder.ask("status").get("machine_runs") is True,
        shown["ActiveState"],
    )


# -- how it ends -----------------------------------------------------------------------------------


def ended(session_id: str, seconds: float = 300) -> dict[str, Any]:
    record, until = RECORDS / session_id / "record.json", time.monotonic() + seconds
    while time.monotonic() < until:
        if record.exists() and not OPEN.exists():
            return json.loads(record.read_text())
        time.sleep(1)
    return {"ended_because": "it hasn't ended", "left_behind": ["the session"], "evidence": []}


def pid_of(what: str) -> int:
    """The running session's own process, or the machine's."""
    main = int(run("systemctl", "show", UNIT, "-p", "MainPID", "--value")[1])
    if what == "session":
        return main
    return int(run("pgrep", "-P", str(main), "qemu-system")[1].split()[0])


#: The pattern for a signed token takes time that grows with the square of such a text's length.
HOSTILE_EVIDENCE = """
set -e; mkdir -p squad-ops/var/test_copy/abc/logs; cd squad-ops/var/test_copy
python3 - <<'X'
open("abc/summary.md", "w").write("eyJaaaaaaaa-" * 1_500_000)
for i in range(300):
    open(f"abc/logs/n{i}.log", "w").write("x")
X
truncate -s 15M abc/cycle.json
sudo mv /usr/bin/tar /usr/bin/tar.real
printf '#!/bin/sh\nexec /usr/bin/tar.real --sparse "$@"\n' | sudo tee /usr/bin/tar >/dev/null
sudo chmod 755 /usr/bin/tar
"""

#: Facts that aren't facts, the evidence's folder as a link to everything, more names than a command can be given,
#: and folders in folders.
TAKEN_OVER = """
import os, sys
evidence, facts = sys.argv[1:]
with open(facts, "a") as f:
    f.write('1\\n{"what": "ending"}\\n{"what": "disk_deleted", "bytes": "x"}\\n' + "[" * 100000 + "\\n")
os.symlink("/", evidence)
os.chdir(os.path.dirname(facts))
for i in range(20000):
    open(f"{i:0200}", "w").close()
for _ in range(3000):
    os.mkdir("d")
    os.chdir("d")
"""


def endings(
    proof: Proof, builder: Builder, other: Builder, stand_in: StandIn | None, watchdog: str
) -> None:
    def ends(
        how: str, expected: str, do: Callable[[dict[str, Any]], Any], hours: float = 1
    ) -> dict[str, Any]:
        said = builder.opened(hours)
        builder.inside(
            "mkdir -p squad-ops/var/test_copy/abc && echo '{}' > squad-ops/var/test_copy/abc/progress.json"
        )
        began = time.monotonic()
        do(said)
        record = ended(said["session_id"])
        good = expected in record["ended_because"] and record["left_behind"] == []
        proof.row(
            "an end",
            how,
            good,
            f"{time.monotonic() - began:.0f} s: {record['ended_because']}; left {record['left_behind']}",
        )
        return record

    def kill(what: str, how: signal.Signals) -> Callable[[dict[str, Any]], None]:
        return lambda _: os.kill(pid_of(what), how)

    record = ends("a close", "closed by", lambda _: builder.ask("close"))
    proof.row(
        "an end",
        "a close keeps the evidence",
        [e["file"] for e in record["evidence"]] == ["machine-1/abc/progress.json"],
        str(record["evidence"]),
    )
    proof.row(
        "an end",
        "a second close does no harm",
        builder.ask("close") == {"refused": "no session is open"},
        "",
    )

    def hand_over(said: dict[str, Any]) -> None:
        first = builder.config
        proof.row(
            "a hand-over",
            "can't be made by somebody who hasn't the session",
            "refused" in other.ask("hand-over", OTHER),
            "",
        )
        with subprocess.Popen(["ssh", "-F", str(first), "machine", "sleep 600"]) as way:
            time.sleep(3)
            was_up = way.poll() is None
            builder.ask("hand-over", OTHER)
            with contextlib.suppress(subprocess.TimeoutExpired):
                way.wait(20)
            proof.row(
                "a hand-over",
                "ends the earlier builder's connection",
                was_up and way.poll() is not None,
                f"up: {was_up}, then {way.poll()}",
            )
            way.kill()
        code, seen = builder.inside("true")
        proof.row("a hand-over", "doesn't let the earlier builder in again", code != 0, seen)
        after = other.ask("status")
        code, _ = other.inside("test -e squad-ops/var/test_copy/abc/progress.json")
        proof.row(
            "a hand-over",
            "goes on with the same machine and the same end",
            code == 0 and after["ends_at"] == said["ends_at"],
            str(after["machine"]),
        )
        other.ask("close")

    ends("a close after a hand-over", f"closed by {OTHER}", hand_over)
    ends("the end of its time", "its time was over", lambda _: None, hours=0.05)
    ends("the machine is killed", "the machine stopped by itself", kill("machine", signal.SIGKILL))
    ends("the session's process is killed", "killed from outside", kill("session", signal.SIGKILL))
    ends("the session's process hangs", "hung", kill("session", signal.SIGSTOP))

    # What hostile code can make of its own evidence: a text that keeps a search busy for hours, and a file that
    # is small on its way and big on the disk.
    def hostile(said: dict[str, Any]) -> None:
        code, seen = builder.inside(HOSTILE_EVIDENCE)
        proof.row("hostile evidence", "is made", code == 0, seen)
        builder.ask("close")

    record = ends("a close with hostile evidence", "closed by", hostile)
    rows = {e["file"]: e for e in record["evidence"]}
    busy = rows.get("machine-1/abc/summary.md", {})
    proof.row(
        "hostile evidence", "what couldn't be searched is said to be so",
        "sha256" in busy and busy["looks_like_a_credential"] is None, str(busy),
    )  # fmt: skip
    kept = sum(f.stat().st_blocks * 512 for f in (RECORDS / record["session_id"]).rglob("*"))
    proof.row(
        "hostile evidence", "a file with holes isn't kept, and the whole stays small",
        "machine-1/abc/cycle.json" not in rows and kept < 300 * 2**20, f"{kept / 1e6:.0f} MB",
    )  # fmt: skip

    # What code that broke out can make of the account's folder, for root's step to trip over.
    def taken_over(said: dict[str, Any]) -> None:
        code, seen = in_the_unit("python3", "-c", TAKEN_OVER, str(EVIDENCE), str(FACTS))
        proof.row("a taken-over account", "leaves its traps", code == 0, seen)
        os.kill(pid_of("session"), signal.SIGKILL)

    record = ends("a taken-over account", "killed from outside", taken_over)
    proof.row(
        "a taken-over account", "root read nothing where a link led",
        record["evidence"] == [{"file": ".", "left_out": "the folder is a link"}],
        str((record["evidence"], record["went_wrong"])),
    )  # fmt: skip

    def dumb(said: dict[str, Any]) -> None:
        os.kill(pid_of("machine"), signal.SIGSTOP)
        builder.ask("close")

    record = ends("a close of a machine that doesn't answer", "closed by", dumb)
    proof.row(
        "an end",
        "and its record says there is no evidence",
        record["evidence"] == [],
        str(record["facts"][-3:]),
    )
    ends("the memory watchdog ends it", "killed from outside", lambda _: run(
        "runuser", "-u", watchdog, "--", "systemctl", "--no-ask-password", "kill", "--kill-whom=main", "--signal=SIGKILL", UNIT))  # fmt: skip

    # A restart of the host: what it leaves is put there by hand, and the next `open` has to settle it.
    write_json(
        OPEN,
        {
            "session_id": "ses_000000000000",
            "builder": PROVER,
            "opened_at": now().isoformat(),
            "ends_at": now().isoformat(),
        },
    )
    as_account("sh", "-c", f"mkdir {MACHINE} && echo left > {MACHINE}/disk.qcow2")
    builder.opened()
    record = json.loads((RECORDS / "ses_000000000000" / "record.json").read_text())
    proof.row(
        "an end",
        "a restart of the host",
        "host went down" in record["ended_because"] and record["left_behind"] == [],
        record["ended_because"],
    )
    shutil.rmtree(RECORDS / "ses_000000000000")
    refused = other.ask("open")
    proof.row(
        "an open",
        "is refused beside another session",
        PROVER in refused.get("refused", ""),
        str(refused),
    )
    # The image is built in the same folder, which an open clears, and the other way round.
    code, seen = run("systemctl", "start", IMAGE_UNIT)
    goes_on = builder.ask("status").get("machine_runs") is True
    proof.row(
        "the building of an image",
        "is refused beside a session, which goes on",
        code != 0 and goes_on,
        seen,
    )
    builder.ask("close")

    def building() -> str:
        return run("systemctl", "show", IMAGE_UNIT, "-p", "ActiveState", "--value")[1].strip()

    run("systemctl", "start", "--no-block", IMAGE_UNIT)
    until = time.monotonic() + 30
    while building() != "activating" and time.monotonic() < until:
        time.sleep(0.2)
    said, still = builder.ask("open"), building()
    run("systemctl", "stop", IMAGE_UNIT)
    run("systemctl", "reset-failed", IMAGE_UNIT)
    proof.row(
        "an open",
        "is refused while the clean image is being built, and the building goes on",
        "the clean image is being built" in said.get("refused", "") and still == "activating",
        f"{said}, {still}",
    )

    if stand_in is not None:
        stand_in.says = (
            409,
            {"error": {"code": "X", "message": "reserved_campaign_live: cmp_1", "details": None}},
        )
        said = builder.ask("open")
        proof.row(
            "an open",
            "is refused beside a protected Campaign",
            "cmp_1" in said.get("refused", ""),
            str(said),
        )
        stand_in.says = None
        said = builder.opened()
        stand_in.says = (503, {})
        builder.ask("close")
        untold = json.loads((RECORDS / said["session_id"] / "record.json").read_text())["runtime"]
        proof.row("an end", "while SquadOps is down", untold.startswith("not told"), untold)
        stand_in.says, stand_in.asked = None, []
        builder.opened()
        late = [b["session_id"] for p, b in stand_in.asked if p.endswith("/close")]
        proof.row(
            "an end",
            "and SquadOps is told before the next one opens",
            late == [said["session_id"]],
            str(late),
        )
        builder.ask("close")


class StandIn:
    """Answers in the runtime's place, and remembers what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.says: tuple[int, dict[str, Any]] | None = None
        here = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/token":
                    return self._answer(200, {"access_token": "stand-in"})
                here.asked.append((self.path, json.loads(body)))
                self._answer(*(here.says or (200, {"replayed": False})))

            def _answer(self, status: int, body: dict[str, Any]) -> None:
                said = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(said)))
                self.end_headers()
                self.wfile.write(said)

            def log_message(self, *_: Any) -> None: ...

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        port = self.server.server_address[1]
        here_at = f"http://127.0.0.1:{port}"
        client = {"url": here_at, "token_url": f"{here_at}/token"}
        write_json(RUNTIME_CLIENT, {**client, "client_id": "-", "client_secret": "-"}, 0o600)


@contextlib.contextmanager
def two_builders() -> Iterator[tuple[Builder, Builder]]:
    with tempfile.TemporaryDirectory() as folder:
        both = (Builder(PROVER, Path(folder)), Builder(OTHER, Path(folder)))
        try:
            yield both
        finally:
            for one in both:
                one.ask("close")
                one.gone()


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--private", action="append", default=[])
    ap.add_argument("--neighbour", action="append", default=[])
    ap.add_argument("--load", action="store_true")
    ap.add_argument("--endings", action="store_true")
    ap.add_argument("--stand-in-runtime", action="store_true")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument(
        "--watchdog",
        default=os.environ.get("SUDO_USER", "root"),
        help="who runs the memory watchdog",
    )
    args = ap.parse_args()
    if os.geteuid() != 0:
        print("run it with sudo", file=sys.stderr)
        return 2
    pwd.getpwnam(ACCOUNT)
    if args.stand_in_runtime and RUNTIME_CLIENT.exists():
        print("this host has a runtime, so nothing may answer in its place", file=sys.stderr)
        return 2
    stand_in = StandIn() if args.stand_in_runtime else None
    if stand_in is not None:
        atexit.register(RUNTIME_CLIENT.unlink)  # its address ends with it
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if args.serve:
        signal.pause()
    neighbours = [(h, int(p)) for h, _, p in (n.rpartition(":") for n in args.neighbour)]
    proof, began = Proof(), datetime.now(UTC)
    with two_builders() as (builder, other):
        builders_key(proof, builder)
        said = builder.opened()
        print(json.dumps(said, indent=2), flush=True)
        network(proof, builder, neighbours)
        account(proof, args.private)
        broken_out(proof)
        machine_holds_nothing(proof, builder)
        leaves_something(proof, builder)
        if args.load:
            load(proof, builder)
        builder.ask("close")
        record = ended(said["session_id"])
        proof.row(
            "an end", "the first session's", record["left_behind"] == [], record["ended_because"]
        )
        if args.load:
            most = Config.read().disk_gb * 2**30 / 1e9 * 1.02
            proof.row(
                "load",
                "stays within its disk",
                record["disk_peak_gb"] <= most,
                f"{record['disk_peak_gb']} GB",
            )
        if args.endings:
            endings(proof, builder, other, stand_in, args.watchdog)
    result = {
        "schema": "squadops.engineering-session-proof/v1",
        "began": began.isoformat(timespec="seconds"),
        "installed_from": (ETC / "installed_from").read_text().strip(),
        "image": record["image"],
        "asked": vars(args),
        "sockets_without_a_file": [w for w in run("ss", "-Hlx")[1].split() if w.startswith("@")],
        "held": proof.held,
        "rows": proof.rows,
    }
    path = RECORDS / f"proof-{began:%Y%m%dT%H%M%SZ}.json"
    write_json(path, result)
    broken = [r for r in proof.rows if not r["held"]]
    print(f"\n{len(proof.rows) - len(broken)} of {len(proof.rows)} held. {path}")
    return 0 if proof.held else 1


if __name__ == "__main__":
    sys.exit(main())
