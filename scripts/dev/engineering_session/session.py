"""The running session: one process that owns the machine, answers the builders and keeps the end (SIP-0120 §3.5).

It runs as ``squadops-test-vm`` under ``squadops-test-session.service``. Root wrote who has the session and
until when, and this process can't change that. It ends on a close, at the end of the time, when the
machine stops, and when systemd stops it. Then it takes the evidence out, for two minutes at most.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import tarfile
import time
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from pathlib import Path
from typing import IO, Any

import machine
from layout import (
    ALL_BYTES,
    BUILDERS,
    COMMIT,
    CONTROL,
    EVIDENCE,
    EXPECTED,
    FACTS,
    FILE_BYTES,
    FILES,
    IMAGE,
    MACHINE,
    OPEN,
    WAY_IN_PORT,
    Config,
    Refused,
    builders,
    now,
)

EVIDENCE_SECONDS = 120
#: From the machine's start until it answers, a slow first start included.
START_SECONDS = 600
#: What systemd waits for a sign of life is 60 seconds (the unit's WatchdogSec).
ALIVE_SECONDS = 15
REQUEST_BYTES = 4096
BUNDLE_BYTES = 512 * 2**20
SAID_BYTES = 4000
#: Commands that are written down one by one. Later ones are counted, so the record can't be filled up.
COMMANDS = 2000
#: For a commit on its way. A second one is refused meanwhile, so that what is on the disk is known.
SEND_SECONDS = 600
#: Connections to the machine at a time. Builders share what the host gives to all who sign in.
WAYS_IN = 32

#: In the machine: what it says of itself. Its tries' steps, and what runs there by the builder's hand.
ASK_MACHINE = (
    'cd squad-ops && echo "checked out: $(git rev-parse HEAD)"; '
    "last=$(ls -t var/test_copy/*/progress.json 2>/dev/null | head -1); "
    '[ -z "$last" ] || { echo "last try: $last"; tail -c 1500 "$last"; }; '
    "systemctl --user list-units --no-legend --plain 'try*' | head -20"
)


class Limited:
    """A stream that ends with an error once ``limit`` bytes were read from it."""

    def __init__(self, source: IO[bytes], limit: int) -> None:
        self._source, self._left = source, limit

    def read(self, size: int = -1) -> bytes:
        got = self._source.read(min(size, self._left + 1) if size >= 0 else self._left + 1)
        self._left -= len(got)
        if self._left < 0:
            raise Refused(f"the machine sent more than {ALL_BYTES // 2**20} MB")
        return got


def take_out(stream: IO[bytes], into: Path, files: int, size: int) -> dict[str, Any]:
    """The expected files of a tar stream that the machine wrote, as plain files under ``into``: ``files`` of
    them and ``size`` bytes at most. The code under test had every right in there, so a link, a file with holes
    (small in the stream and big on the disk), another name or too much of anything is left and named."""
    taken, written, left = 0, 0, []
    try:
        with tarfile.open(fileobj=Limited(stream, ALL_BYTES), mode="r|") as tar:
            for member in tar:
                if member.isdir():
                    continue
                fits = (
                    member.isreg()
                    and member.sparse is None
                    and 0 <= member.size <= min(FILE_BYTES, size - written)
                    and taken < files
                )
                source = (
                    tar.extractfile(member) if fits and EXPECTED.fullmatch(member.name) else None
                )
                if source is None:
                    if len(left) < 10:
                        left.append(ascii(member.name[:120])[:120])
                    continue
                target = into / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with target.open("xb") as f:
                        shutil.copyfileobj(source, f)
                except BaseException:
                    target.unlink(
                        missing_ok=True
                    )  # a part of a file isn't counted, so it isn't kept
                    raise
                taken, written = taken + 1, written + member.size
    except (tarfile.TarError, OSError, Refused, ValueError) as e:
        return {"files": taken, "bytes": written, "left": left, "broke_off": str(e)[:300]}
    return {"files": taken, "bytes": written, "left": left}


class Session:
    def __init__(self, config: Config, opened: dict[str, Any], tell_systemd: Callable[[str], None]):
        self.config = config
        self.id: str = opened["session_id"]
        self.holder: str = opened["builder"]
        self.opened_at: str = opened["opened_at"]
        self.ends_at = datetime.fromisoformat(opened["ends_at"])
        self.tell_systemd = tell_systemd
        self.machines = 0
        self.commands = 0
        self.sending = False
        self.evidence_room = (FILES, ALL_BYTES)
        self.machine_is = "clean"
        self.sent: list[dict[str, str]] = []
        self.last: dict[str, Any] | None = None
        self.console: collections.deque[bytes] = collections.deque(maxlen=200)
        self.qemu: asyncio.subprocess.Process | None = None
        self.watching: asyncio.Task[None] | None = None
        self.ways_in: dict[asyncio.Task[Any], str] = {}
        self.ending: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self.changing = asyncio.Lock()
        self.key = MACHINE / "host_side"
        self.host_key = MACHINE / "ssh_host_key"
        self.known = MACHINE / "known_hosts"

    def fact(self, what: str, **more: Any) -> None:
        with FACTS.open("a") as f:
            f.write(json.dumps({"at": now().isoformat(), "what": what, **more}) + "\n")

    def end(self, why: str) -> None:
        if not self.ending.done():
            self.ending.set_result(why)

    # The machine.

    async def start_machine(self) -> None:
        """A clean machine, and the wait until it answers."""
        disk = MACHINE / "disk.qcow2"
        disk.unlink(missing_ok=True)
        await asyncio.to_thread(machine.make_disk, IMAGE, disk, self.config.disk_gb)
        keys = [machine.make_key(self.key, "the session's own side"), *builders(BUILDERS).values()]
        seed = await asyncio.to_thread(machine.make_seed, MACHINE, keys, self.host_key)
        self.console.clear()
        began = time.monotonic()
        qemu = self.qemu = await asyncio.create_subprocess_exec(
            *machine.qemu_command(self.config, disk, seed),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.machines += 1
        self.watching = asyncio.create_task(self._watch(qemu))
        while True:
            code, _ = await self.in_machine("cloud-init status --wait >/dev/null; true", seconds=60)
            if code == 0:
                break
            if qemu.returncode is not None or time.monotonic() - began > START_SECONDS:
                raise Refused(f"the machine didn't start: {self._console_tail()}")
            await asyncio.sleep(1)
        self.machine_is = "clean"
        self.fact("machine_started", number=self.machines, seconds=round(time.monotonic() - began))

    async def _watch(self, qemu: asyncio.subprocess.Process) -> None:
        """Reads the console, keeping its end, and ends the session when the machine stops by itself."""
        assert qemu.stdout is not None
        while part := await qemu.stdout.read(4096):
            self.console.append(part)
        code = await qemu.wait()
        if self.qemu is qemu:
            self.fact("machine_stopped", code=code, console=self._console_tail())
            self.end("the machine stopped by itself")

    def _console_tail(self) -> str:
        return b"".join(self.console)[-800:].decode("ascii", "replace")

    async def stop_machine(self) -> None:
        """Nothing of it is kept, so it is switched off rather than shut down."""
        qemu, self.qemu = self.qemu, None
        if qemu is not None and qemu.returncode is None:
            qemu.kill()
            await qemu.wait()
        disk = MACHINE / "disk.qcow2"
        if disk.exists():
            self.fact("disk_deleted", number=self.machines, bytes=disk.stat().st_blocks * 512)
            disk.unlink()

    async def in_machine(
        self, command: str, seconds: float, stdin: Path | None = None
    ) -> tuple[int, str]:
        """``command``'s exit code in the machine, and the end of what it printed. 255 when it can't be asked."""
        with (stdin or Path(os.devnull)).open("rb") as source:
            asked = await asyncio.create_subprocess_exec(
                *machine.guest_command(self.key, self.known, command),
                stdin=source,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            assert asked.stdout is not None
            said = b""
            try:
                async with asyncio.timeout(seconds):
                    while part := await asked.stdout.read(4096):
                        said = (said + part)[-SAID_BYTES:]
                    await asked.wait()
            except TimeoutError:
                asked.kill()
                await asked.wait()
                return 255, f"no answer within {seconds:.0f} s"
        return asked.returncode or 0, said.decode("utf-8", "replace")

    async def take_evidence(self, last: bool = True) -> None:
        """What the machine recorded, for two minutes at most. It may not answer, and then there is none. The
        session has one limit for all its machines, and each but the last gets half of what is left, so that
        many resets can't fill the host's disk and the last try's evidence still has room."""
        files, size = self.evidence_room if last else (n // 2 for n in self.evidence_room)
        into = EVIDENCE / f"machine-{self.machines}"
        into.mkdir(parents=True)
        command = "mkdir -p squad-ops/var/test_copy && tar -C squad-ops/var/test_copy -cf - ."
        process = subprocess.Popen(
            machine.guest_command(self.key, self.known, command),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        assert process.stdout is not None
        too_late = asyncio.get_running_loop().call_later(EVIDENCE_SECONDS, process.kill)
        try:
            seen = await asyncio.to_thread(take_out, process.stdout, into, files, size)
        finally:
            too_late.cancel()
            process.kill()
            code = await asyncio.to_thread(process.wait)
        self.evidence_room = (
            self.evidence_room[0] - seen["files"],
            self.evidence_room[1] - seen["bytes"],
        )
        self.fact("evidence_taken", number=self.machines, ssh_code=code, **seen)

    # The commands.

    def _holds(self, builder: str) -> None:
        if builder != self.holder:
            raise Refused(f"{self.holder} has this session, until {self.ends_at.isoformat()}")

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One request of the gate's: a line of JSON, and one back."""
        builder, what, done = "", "", None
        try:
            asked = json.loads(await reader.readline())
            builder, what = asked["builder"], asked["do"]
            if what == "connect":
                await self._way_in(builder, reader, writer)
                return
            done = {"do": what, "by": builder, "began": now().isoformat(), "ended": None}
            done |= {k: asked[k] for k in ("commit", "to") if asked.get(k)}
            if what != "status":
                self.last = done
            if what == "send":
                said = await self.send(builder, asked["commit"], reader, writer)
            else:
                said = await self._do(what, builder, asked)
        except Refused as e:
            said = {"refused": str(e)}
        except (ValueError, KeyError, ConnectionError, OSError) as e:
            said = {"refused": f"not done: {type(e).__name__}: {e}"}
        if done is not None:
            done["ended"] = now().isoformat()
            done["refused"] = said.get("refused")
            if what != "status":
                self.commands += 1
                if self.commands <= COMMANDS:
                    self.fact("command", **done)
        with contextlib.suppress(ConnectionError, OSError):
            writer.write(json.dumps(said).encode() + b"\n")
            await writer.drain()
        writer.close()

    async def _do(self, what: str, builder: str, asked: dict) -> dict:
        do = {
            "status": self.status,
            "reset": self.reset,
            "hand-over": self.hand_over,
            "close": self.close,
        }[what]
        return await do(builder, asked)

    async def _way_in(
        self, builder: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """A builder's connection to the machine, carried here so that a hand-over can end it."""
        try:
            self._holds(builder)
            if len(self.ways_in) >= WAYS_IN:
                raise Refused(f"{WAYS_IN} connections to the machine are open already")
            guest_reader, guest_writer = await asyncio.open_connection("127.0.0.1", WAY_IN_PORT)
        except (Refused, OSError) as e:
            writer.write(json.dumps({"refused": str(e)}).encode() + b"\n")
            writer.close()
            return
        writer.write(b"{}\n")
        here = asyncio.current_task()
        assert here is not None
        self.ways_in[here] = builder
        try:
            async with asyncio.TaskGroup() as both:
                both.create_task(_carry(reader, guest_writer))
                both.create_task(_carry(guest_reader, writer))
        except* (ConnectionError, OSError):
            pass
        finally:
            del self.ways_in[here]
            guest_writer.close()
            writer.close()

    async def _shut_out(self, everybody: bool = False) -> None:
        gone = [t for t, who in self.ways_in.items() if everybody or who != self.holder]
        for way in gone:
            way.cancel()
        await asyncio.gather(*gone, return_exceptions=True)

    async def status(self, builder: str, asked: dict) -> dict:
        said = {
            "session_id": self.id,
            "machine_runs": self.qemu is not None and self.qemu.returncode is None,
            "held_by": self.holder,
            "opened_at": self.opened_at,
            "ends_at": self.ends_at.isoformat(),
            "machine": {"number": self.machines, "is": self.machine_is},
            "sent": self.sent,
            "last_command": self.last,
            "ending": self.ending.result() if self.ending.done() else None,
        }
        if builder == self.holder:
            said |= self.way_in()
            if said["machine_runs"]:
                code, words = await self.in_machine(ASK_MACHINE, seconds=10)
                said["the_machine_says"] = words if code == 0 else f"nothing ({words.strip()})"
        return said

    def way_in(self) -> dict[str, str]:
        public = self.host_key.with_name(self.host_key.name + ".pub").read_text().split()
        return {"host_key": " ".join(public[:2])}

    async def send(
        self, builder: str, commit: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> dict:
        """A commit, as a git bundle that follows once this has said yes. The host reads the bundle's own list of
        what it holds, so the record of what was sent is the host's."""
        self._holds(builder)
        if not COMMIT.fullmatch(commit):
            raise Refused("a commit is named by its 40 characters")
        if self.sending:
            raise Refused("another commit is being sent")
        self.sending = True
        try:
            writer.write(b"{}\n")
            return await self._take_commit(builder, commit, reader)
        finally:
            self.sending = False

    async def _take_commit(self, builder: str, commit: str, reader: asyncio.StreamReader) -> dict:
        bundle, size = MACHINE / "sent.bundle", 0
        try:
            with bundle.open("wb") as f:
                try:
                    async with asyncio.timeout(SEND_SECONDS):
                        while part := await reader.read(2**16):
                            size += len(part)
                            if size > BUNDLE_BYTES:
                                raise Refused(f"the bundle is over {BUNDLE_BYTES // 2**20} MB")
                            f.write(part)
                except TimeoutError:
                    raise Refused(f"it didn't arrive within {SEND_SECONDS} seconds") from None
            self._holds(builder)  # it may have been handed over meanwhile
            ref = f"refs/test-session/{commit}"
            if f"{commit} {ref}" not in bundle_refs(bundle):
                raise Refused(f"the bundle doesn't hold {commit}")
            code, words = await self.in_machine(
                "cat > /tmp/sent.bundle && cd squad-ops && { git fetch -q origin || true; } && "
                f"git fetch -q /tmp/sent.bundle +{ref}:refs/heads/sent/{commit[:12]} && rm /tmp/sent.bundle",
                seconds=300,
                stdin=bundle,
            )
        finally:
            bundle.unlink(missing_ok=True)
        if code != 0:
            raise Refused(f"the machine didn't take it: {words.strip()[-600:]}")
        self.sent.append({"commit": commit, "by": builder, "at": now().isoformat()})
        return {"sent": commit, "branch": f"sent/{commit[:12]}", "bytes": size}

    async def reset(self, builder: str, asked: dict) -> dict:
        self._holds(builder)
        if self.changing.locked():
            raise Refused("a reset is under way")
        async with self.changing:
            await self.take_evidence(last=False)
            await self._shut_out(everybody=True)
            await self.stop_machine()
            self.sent = []
            try:
                await self.start_machine()
            except Refused as e:
                self.end(str(e))
                raise
        return {"machine": self.machines, "ends_at": self.ends_at.isoformat(), **self.way_in()}

    async def hand_over(self, builder: str, asked: dict) -> dict:
        self._holds(builder)
        if asked["to"] not in builders(BUILDERS):
            raise Refused(f"no builder is called {asked['to']}")
        self.holder = asked["to"]
        self.machine_is = f"handed over by {builder}, not clean"
        await self._shut_out()
        return {"held_by": self.holder}

    async def close(self, builder: str, asked: dict) -> dict:
        self._holds(builder)
        self.end(f"closed by {builder}")
        return {"closing": self.id}

    # Its life.

    async def run(self) -> None:
        shutil.rmtree(MACHINE, ignore_errors=True)
        MACHINE.mkdir(parents=True)
        machine.make_key(self.host_key, "test-copy")
        public = self.host_key.with_name(self.host_key.name + ".pub").read_text()
        self.known.write_text(f"test-copy {public}")
        asyncio.get_running_loop().add_signal_handler(
            signal.SIGTERM, self.end, "stopped from outside"
        )
        alive = asyncio.create_task(self._stay_alive())
        await self.start_machine()
        server = await asyncio.start_unix_server(self.answer, CONTROL)
        CONTROL.chmod(0o660)  # its group is the account that builders sign in to
        self.tell_systemd("READY=1")
        left = (self.ends_at - now()).total_seconds()
        try:
            async with asyncio.timeout(max(left, 0)):
                why = await asyncio.shield(self.ending)
        except TimeoutError:
            self.end("its time was over")
            why = self.ending.result()
        self.fact("ending", why=why, commands=self.commands)
        self.tell_systemd("STOPPING=1")
        await self._shut_out(everybody=True)
        if self.qemu is not None and not self.changing.locked():
            await self.take_evidence()
        await self.stop_machine()
        server.close()
        alive.cancel()

    async def _stay_alive(self) -> None:
        """The sign of life that systemd waits for, until the end and the evidence's time have passed."""
        last = self.ends_at.timestamp() + EVIDENCE_SECONDS + 30
        while time.time() < last:
            self.tell_systemd("WATCHDOG=1")
            await asyncio.sleep(ALIVE_SECONDS)


async def _carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    async for part in _parts(reader):
        writer.write(part)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()


async def _parts(reader: asyncio.StreamReader) -> AsyncIterator[bytes]:
    while part := await reader.read(2**16):
        yield part


def bundle_refs(bundle: Path) -> set[str]:
    """What a git bundle says it holds: the ``<commit> <ref>`` lines at its head."""
    with bundle.open("rb") as f:
        if not f.readline(64).startswith(b"# v"):
            raise Refused("that isn't a git bundle")
        found = set()
        for _ in range(10_000):
            line = f.readline(1024).rstrip(b"\n")
            if not line:
                return found
            if line[:1] not in (b"-", b"@"):
                found.add(line.decode("ascii", "replace"))
    raise Refused("the bundle's head has no end")


def tell_systemd(words: str) -> None:
    where = os.environ.get("NOTIFY_SOCKET")
    if where:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + where[1:] if where[0] == "@" else where)
            s.sendall(words.encode())


def main() -> int:
    opened = json.loads(OPEN.read_text())

    async def go() -> None:
        session = Session(Config.read(), opened, tell_systemd)
        try:
            await session.run()
        except Refused as e:
            session.fact("ending", why=str(e))
            await session.stop_machine()
            raise

    try:
        asyncio.run(go())
    except Refused as e:
        print(f"refused: {e}")
        return 1
    return 0
