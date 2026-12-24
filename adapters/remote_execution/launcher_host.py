"""The worker launcher's machine: its files, git, environments and processes (SIP-0117 R5.64).

# Platform: dev-mac (caffeinate; the worker's machine is a Mac)

``squadops.remote_execution.launcher`` holds the rules, and this does what they decide.

**A revision runs from its own directory and environment** under the launcher's state:

- **the source** is an export of exactly the named commit, read from the launcher's own copy of
  the repository, which it fetches itself. No checkout a person or a lane works in is used;
- **the environment** is built on the launcher's own interpreter from that commit's
  ``requirements/base.lock``, wheels only, and holds the exported source on its path;
- **it counts as prepared** once its worker imports there and accepts the settings on this
  machine. A marker written last says so, with the interpreter it was built on. Without that
  marker, or on another interpreter, the directory is built again.

**What a step printed stays in this machine's log.** The runtime is told the step alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from squadops.ports.remote_execution import WorkerMachinePort
from squadops.remote_execution.host_service import (
    WORKER_MODULE,
    LauncherFiles,
    parse_env_file,
    refused_revision_from,
    worker_config,
    worker_environment,
    worker_pids_in,
    write_whole,
)
from squadops.remote_execution.launcher import (
    LauncherHost,
    Memory,
    Naming,
    RevisionRefused,
    SettingsUnreadable,
    StartReading,
    WorkerSettings,
)
from squadops.remote_execution.workers import RevisionRefusal, is_full_commit

logger = logging.getLogger(__name__)

GIT = "/usr/bin/git"
TAR = "/usr/bin/tar"
CAFFEINATE = "/usr/bin/caffeinate"
#: The first commit of main whose worker drains on SIGUSR1 (SIP-0117 R5.62). An earlier worker
#: has no handler for the signal and would end with the play it holds.
DRAINS_FROM = "a7210b61ee3fcafc6a76ffbea9794588f068893b"
#: How long one step of preparing may take.
STEP_SECONDS = 900.0
#: How much of what a step or a worker printed is logged.
TAIL_LINES = 20
#: What the launcher is doing is written when it changes, and at least this often: its age says
#: whether the launcher is alive.
SHOWN_EVERY = timedelta(seconds=60)
#: What a prepared revision has to import: all the worker's process loads for any provider.
IMPORTS = (
    f"import {WORKER_MODULE}, squadops.bootstrap.secrets, adapters.remote_execution.factory as f, "
    "adapters.remote_execution.http_worker_api; f._provider_packages('worker')"
)
#: The revision's own reading of the settings on this machine.
READS_SETTINGS = f"from {WORKER_MODULE} import worker_config_from_env as read; read()"


def _tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:]) or "(it printed nothing)"


def said_of_settings(error: Exception) -> str:
    """What is wrong with the worker's settings, by field, and never a field's value."""
    if isinstance(error, ValidationError):
        return "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'the settings'}: {e['msg']}" for e in error.errors()
        )
    return str(error)


def read_naming(path: Path) -> Naming | None:
    """The last naming, or ``None`` when nothing was named. Raises ``ValueError``."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    try:
        naming = Naming(
            document["naming_id"], document["commit"], datetime.fromisoformat(document["named_at"])
        )
    except (KeyError, TypeError) as e:
        raise ValueError(f"{path} isn't a naming: {document!r}") from e
    if not (isinstance(naming.naming_id, str) and is_full_commit(naming.commit)):
        raise ValueError(f"{path} isn't a naming of a full commit: {document!r}")
    return naming


def read_memory(path: Path) -> Memory:
    """What the launcher kept, or an empty memory at its first start. A file it can't read is
    raised: guessed, it could run a revision nobody named."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Memory()
    keys = {"serving", "previous", "decided", "refused"}
    if not isinstance(document, dict) or set(document) != keys:
        raise ValueError(f"{path} holds {document!r}, and the launcher's memory is {sorted(keys)}")
    for name in ("serving", "previous"):
        if document[name] is not None and not is_full_commit(document[name]):
            raise ValueError(f"{path}: {name} isn't a full commit: {document[name]!r}")
    refused = document["refused"]
    return Memory(
        serving=document["serving"],
        previous=document["previous"],
        decided=document["decided"],
        refused=refused_revision_from(refused) if refused is not None else None,
    )


@contextmanager
def _files_of(step: str) -> Iterator[None]:
    """A file of this step that can't be written or isn't there refuses the revision at it, and
    ends neither the launcher nor its worker."""
    try:
        yield
    except (OSError, ValueError) as e:
        raise RevisionRefused(RevisionRefusal.FAILED_TO_PREPARE, step, str(e)) from e


def _end_with_what_it_started(pid: int) -> None:
    """End a process and every process under it. They stay in the launcher's own group, so that
    launchd ends them too when the launcher ends in any other way."""
    listed = subprocess.run(
        ["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=False
    ).stdout
    under: dict[int, list[int]] = {}
    for line in listed.splitlines():
        child, parent = map(int, line.split())
        under.setdefault(parent, []).append(child)
    ending = [pid]
    for found in ending:
        ending += under.get(found, [])
    for found in ending:
        with suppress(ProcessLookupError):
            os.kill(found, signal.SIGKILL)


class MacLauncherHost(LauncherHost):
    def __init__(
        self,
        files: LauncherFiles,
        *,
        env_file: Path,
        repository: str,
        worker_log: Path,
        home: Path,
        machine: Callable[[str, Mapping[str, str]], WorkerMachinePort],
        revision: str | None = None,
        python: Path = Path(sys.base_prefix) / "bin" / "python3",
        drains_from: str = DRAINS_FROM,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``repository`` is where main is fetched from. ``revision`` is the launcher's own, and
        ``python`` the interpreter it was installed with."""
        self._files = files
        self._env_file = env_file
        self._repository = repository
        self._worker_log = worker_log
        self._home = home
        self._machine = machine
        self._revision = revision
        self._python = python.resolve()
        self._drains_from = drains_from
        self._clock = clock
        self._worker: subprocess.Popen[bytes] | None = None
        self._logged_from = 0
        self._awake: subprocess.Popen[bytes] | None = None
        self._memory = Memory()
        self._shown: tuple[dict[str, object], datetime] | None = None

    # ------------------------------------------------------------------ files

    def settings(self) -> WorkerSettings:
        try:
            values = parse_env_file(self._env_file.read_text(encoding="utf-8"), str(self._env_file))
            config = worker_config(values)
            machine = self._machine(config.provider, config.provider_settings())
        except (OSError, ValueError) as e:
            raise SettingsUnreadable(said_of_settings(e)) from e
        return WorkerSettings(values, Path(config.status_file).expanduser(), machine)

    def naming(self) -> Naming | None:
        return read_naming(self._files.named)

    def recall(self) -> Memory:
        return read_memory(self._files.memory)

    def remember(self, memory: Memory) -> None:
        refused = memory.refused.to_document() if memory.refused is not None else None
        write_whole(
            self._files.memory,
            {
                "serving": memory.serving,
                "previous": memory.previous,
                "decided": memory.decided,
                "refused": refused,
            },
        )
        if refused is not None:
            write_whole(self._files.refused, refused)
        else:
            self._files.refused.unlink(missing_ok=True)
        self._memory = memory

    def show(self, doing: str, commit: str | None, pid: int | None) -> None:
        memory = self._memory
        document: dict[str, object] = {
            "doing": doing,
            "running": {"commit": commit, "pid": pid} if commit is not None else None,
            "serving": memory.serving,
            "previous": memory.previous,
            "decided": memory.decided,
            "refused": memory.refused.to_document() if memory.refused is not None else None,
            "kept_awake": self._awake is not None,
            "launcher": {"revision": self._revision, "pid": os.getpid()},
        }
        now = self._clock()
        if self._shown is not None:
            shown, at = self._shown
            if shown == document and now < at + SHOWN_EVERY:
                return
        write_whole(self._files.doing, {"at": now.isoformat(timespec="seconds"), **document})
        self._shown = (document, now)

    # ------------------------------------------------------------------ a revision

    async def prepare(self, commit: str, settings: WorkerSettings) -> None:
        if self.is_prepared(commit):
            return
        with _files_of("fetch"):
            await self._read_main(commit)
        directory = self._files.revision(commit)
        source, python = directory / "source", directory / "venv" / "bin" / "python"
        with _files_of("source"):
            shutil.rmtree(directory, ignore_errors=True)
            source.mkdir(parents=True)
            archive = directory / "source.tar"
            await self._git("source", "archive", "--format=tar", "-o", str(archive), commit)
            await self._step("source", TAR, "-x", "-f", str(archive), "-C", str(source))
            archive.unlink()
        await self._step(
            "environment", str(self._python), "-I", "-m", "venv", str(directory / "venv")
        )
        await self._step(
            "environment", str(python), "-I", "-m", "pip", "--isolated", "install", "--quiet",
            "--disable-pip-version-check", "--no-input", "--only-binary", ":all:",
            "-r", str(source / "requirements" / "base.lock"),
        )  # fmt: skip
        with _files_of("environment"):
            [packages] = (directory / "venv" / "lib").glob("python3.*/site-packages")
            (packages / "squadops.pth").write_text(
                f"{source / 'src'}\n{source}\n", encoding="utf-8"
            )
        await self._step("environment", str(python), "-I", "-c", IMPORTS)
        await self._step(
            "settings", str(python), "-c", READS_SETTINGS,
            env=worker_environment(settings.values, commit, self._home), cwd=source,
        )  # fmt: skip
        with _files_of("environment"):
            write_whole(directory / "prepared.json", self._marker(commit))

    def is_prepared(self, commit: str) -> bool:
        directory = self._files.revision(commit)
        try:
            marker = json.loads((directory / "prepared.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return marker == self._marker(commit) and (directory / "venv/bin/python").exists()

    def _marker(self, commit: str) -> dict[str, object]:
        return {"commit": commit, "python": str(self._python), "version": sys.version}

    async def _read_main(self, commit: str) -> None:
        """Fetch main, and hold ``commit`` to being on it and to draining when asked."""
        repository = self._files.repository
        if not (repository / "HEAD").is_file():
            shutil.rmtree(repository, ignore_errors=True)
            repository.parent.mkdir(parents=True, exist_ok=True)
            await self._step("fetch", GIT, "init", "--quiet", "--bare", str(repository))
        await self._git(
            "fetch", "fetch", "--quiet", "--no-tags", self._repository,
            "+refs/heads/main:refs/heads/main",
        )  # fmt: skip
        if not await self._on(commit, "refs/heads/main"):
            raise RevisionRefused(RevisionRefusal.NOT_ON_MAIN, None, "it isn't on main")
        if not await self._on(self._drains_from, commit):
            raise RevisionRefused(
                RevisionRefusal.FAILED_TO_PREPARE,
                "drain_unknown",
                f"it is from before {self._drains_from}, the first whose worker drains",
            )

    async def _on(self, older: str, newer: str) -> bool:
        """Whether ``older`` is an ancestor of ``newer``. A commit the repository doesn't hold
        is on nothing: main was fetched whole."""
        for commit in (older, newer):
            code, _ = await self._run(
                GIT, *self._in_repository("cat-file", "-e", f"{commit}^{{commit}}")
            )
            if code != 0:
                return False
        code, said = await self._run(
            GIT, *self._in_repository("merge-base", "--is-ancestor", older, newer)
        )
        if code not in (0, 1):
            raise RevisionRefused(RevisionRefusal.FAILED_TO_PREPARE, "fetch", _tail(said))
        return code == 0

    def _in_repository(self, *args: str) -> tuple[str, ...]:
        return ("--git-dir", str(self._files.repository), *args)

    async def _git(self, step: str, *args: str) -> None:
        await self._step(step, GIT, *self._in_repository(*args))

    async def _step(
        self,
        step: str,
        *command: str,
        env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
    ) -> None:
        code, said = await self._run(*command, env=env, cwd=cwd)
        if code != 0:
            raise RevisionRefused(
                RevisionRefusal.FAILED_TO_PREPARE,
                step,
                f"{Path(command[0]).name} ended with {code}:\n{_tail(said)}",
            )

    async def _run(
        self, *command: str, env: Mapping[str, str] | None = None, cwd: Path | None = None
    ) -> tuple[int, str]:
        """Run ``command`` and return its exit code and output. One that can't be started, or
        that takes longer than a step may, is reported as a failure of its own.

        Its output goes to a file: a pipe is held open by whatever the command started, and
        waiting for its end would wait for that too (git's connection to a silent server)."""
        # Neither the user's git settings nor a prompt has a part in what is fetched.
        environment = env or {
            "HOME": str(self._home),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
        with tempfile.TemporaryFile() as said:
            try:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    env=dict(environment),
                    cwd=cwd,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=said,
                    stderr=asyncio.subprocess.STDOUT,
                )
            except OSError as e:
                return 127, f"it can't be started: {e}"
            try:
                code = await asyncio.wait_for(process.wait(), STEP_SECONDS)
            except TimeoutError:
                return 124, f"it was ended after {STEP_SECONDS:g} s"
            finally:
                if process.returncode is None:
                    _end_with_what_it_started(process.pid)
                    await process.wait()
            said.seek(0)
            return code, said.read().decode("utf-8", errors="replace")

    def keep_only(self, commits: set[str]) -> None:
        revisions = self._files.revision("x").parent
        for directory in revisions.iterdir() if revisions.is_dir() else ():
            if is_full_commit(directory.name) and directory.name not in commits:
                shutil.rmtree(directory, ignore_errors=True)
                logger.info("removed %s, which serves no more", directory.name)

    # ------------------------------------------------------------------ processes

    def workers(self) -> list[int]:
        done = subprocess.run(
            ["/bin/ps", "-axwwo", "pid=,uid=,command="], capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            raise OSError(f"ps failed: {done.stderr.strip() or done.returncode}")
        return worker_pids_in(done.stdout, os.getuid())

    def start(self, commit: str, settings: WorkerSettings) -> int:
        directory = self._files.revision(commit)
        self._worker_log.parent.mkdir(parents=True, exist_ok=True)
        with self._worker_log.open("ab") as log:
            self._logged_from = log.tell()
            # In the launcher's process group: launchd ends the group when the launcher ends, so
            # no worker outlives it.
            self._worker = subprocess.Popen(
                [str(directory / "venv" / "bin" / "python"), "-m", WORKER_MODULE],
                cwd=directory / "source",
                env=worker_environment(settings.values, commit, self._home, self._files.refused),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        return self._worker.pid

    def exit_code(self, pid: int) -> int | None:
        if self._worker is None or self._worker.pid != pid:
            raise ValueError(f"process {pid} isn't the worker this launcher started")
        return self._worker.poll()

    def signal(self, pid: int, signum: signal.Signals) -> None:
        if self._worker is None or self._worker.pid != pid:
            raise ValueError(f"process {pid} isn't the worker this launcher started")
        self._worker.send_signal(signum)  # does nothing once it has ended

    def last_lines(self) -> str:
        try:
            with self._worker_log.open("rb") as log:
                log.seek(self._logged_from)
                return _tail(log.read().decode("utf-8", errors="replace"))
        except OSError as e:
            return f"(its log can't be read: {e})"

    def start_reading(self, status_file: Path) -> StartReading | None:
        try:
            status = json.loads(status_file.read_text(encoding="utf-8"))
            return StartReading(
                *(
                    datetime.fromisoformat(status[name]) if status[name] is not None else None
                    for name in ("registered_at", "last_answer_at")
                )
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None  # not written yet, or being written by a worker of another version

    def keep_awake(self, held: bool) -> bool:
        running = self._awake is not None and self._awake.poll() is None
        if held == running:
            if not held:
                self._awake = None
            return False
        if held:
            # -w: the assertion ends with the launcher, however the launcher ends.
            self._awake = subprocess.Popen(
                [CAFFEINATE, "-d", "-i", "-w", str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        elif self._awake is not None:
            self._awake.terminate()
            self._awake.wait()
            self._awake = None
        return True
