"""The worker launcher on a real machine: git, environments, files and processes (SIP-0117 R5.64;
#3533 part 3).

The launcher that ``build_launcher`` wires runs here for real, over a repository the test made
whose worker is a few lines: it records its status as the real one does, drains on SIGUSR1, and
does what its revision says. Its lock file is empty, so nothing is downloaded.

What bugs would these catch?
- A revision run from anything but its own export and environment, or one that isn't on main.
- What a build printed, or a setting's value, leaving this machine or reaching a log.
- A half-built revision taken for a prepared one after a crash.
- A worker left running when its launcher is stopped.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from adapters.remote_execution import launcher_host
from adapters.remote_execution.launcher_host import MacLauncherHost, read_memory, read_naming
from squadops.ports.remote_execution import WorkerMachinePort
from squadops.remote_execution import launcher as rules
from squadops.remote_execution.host_service import (
    LauncherFiles,
    read_refused_revision,
    write_whole,
)
from squadops.remote_execution.launcher import (
    Launcher,
    Memory,
    RevisionRefused,
    SettingsUnreadable,
)
from squadops.remote_execution.workers import RefusedRevision, RevisionRefusal

pytestmark = pytest.mark.skipif(
    not (Path("/usr/bin/git").exists() and Path("/usr/bin/tar").exists()),
    reason="the launcher runs the system's own git and tar",
)

WORKER = """
import json, os, signal, sys, time
from datetime import UTC, datetime
from pathlib import Path

def worker_config_from_env():
    if os.environ["SQUADOPS__WORKER__WORKER_ID"] in {refuses!r}:
        raise ValueError("worker_id isn't one this revision takes")

if __name__ == "__main__":
    print("{says}", flush=True)
    if {exits}:
        sys.exit(3)
    stop = []
    signal.signal(signal.SIGUSR1, lambda *_: stop.append(1))
    now = lambda: datetime.now(UTC).isoformat()
    status = Path(os.environ["SQUADOPS__WORKER__STATUS_FILE"])
    registered = now()
    time.sleep(0.01)
    status.write_text(json.dumps({{"registered_at": registered, "last_answer_at": now()}}))
    Path(status.parent, "started.jsonl").open("a").write(json.dumps({{
        "commit": os.environ["SQUADOPS_GIT_SHA"], "from": __file__, "python": sys.prefix,
        "refused": os.environ["SQUADOPS_REFUSED_REVISION_FILE"],
        "leaked": os.environ.get("LAUNCHER_SECRET"),
    }}) + "\\n")
    while not stop:
        time.sleep(0.02)
"""


class _Machine(WorkerMachinePort):
    def lent(self, now):
        return False

    def in_use(self):
        return None


class _Origin:
    """A repository with a main, as GitHub's is to the launcher."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()
        self._git("init", "--quiet", "--initial-branch=main")
        for name in ("src/squadops/bootstrap", "src/squadops/remote_execution"):
            (root / name).mkdir(parents=True)
        for name in (
            "src/squadops/__init__.py",
            "src/squadops/bootstrap/__init__.py",
            "src/squadops/bootstrap/secrets.py",
            "src/squadops/remote_execution/__init__.py",
            "adapters/__init__.py",
            "adapters/remote_execution/__init__.py",
            "adapters/remote_execution/http_worker_api.py",
            "requirements/base.lock",
        ):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        (root / "adapters/remote_execution/factory.py").write_text(
            "def _provider_packages(module):\n    return []\n"
        )
        self.before_drains = self.revision(says="from before a worker drained")
        self.first = self.revision(says="the first")

    def _git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def revision(self, *, says: str, exits: bool = False, refuses=(), lock: str = "") -> str:
        text = WORKER.format(says=says, exits=exits, refuses=tuple(refuses))
        (self.root / "src/squadops/remote_execution/worker_main.py").write_text(text)
        (self.root / "requirements/base.lock").write_text(lock)
        self._git("add", "-A")
        self._git("commit", "--quiet", "-m", says)
        return self._git("rev-parse", "HEAD")

    def off_main(self) -> str:
        self._git("checkout", "--quiet", "-b", "elsewhere")
        commit = self.revision(says="never merged")
        self._git("checkout", "--quiet", "main")
        return commit


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "home"
    (home / "secrets").mkdir(parents=True)
    _write_settings(home)
    return home


def _write_settings(home: Path, **over: str) -> None:
    values = {
        "SQUADOPS__WORKER__WORKER_ID": "macbook",
        "SQUADOPS__WORKER__RUNTIME_API_URL": "http://runtime.test:8001",
        "SQUADOPS__WORKER__TOKEN_ENDPOINT": "http://idp.test/token",
        "SQUADOPS__WORKER__CLIENT_ID": "squadops-worker",
        "SQUADOPS__WORKER__CLIENT_SECRET": "secret://worker_client_secret",
        "SQUADOPS__WORKER__STATUS_FILE": str(home / "status.json"),
        "SQUADOPS__WORKER__PROVIDER": "fixture",
        "SQUADOPS__SECRETS__PROVIDER": "file",
        "SQUADOPS__SECRETS__FILE_DIR": str(home / "secrets"),
        **over,
    }
    (home / "worker.env").write_text("".join(f"{k}={v}\n" for k, v in values.items() if v))


@pytest.fixture
def origin(tmp_path):
    return _Origin(tmp_path / "origin")


def _host(home: Path, origin: _Origin, *, repository: str | None = None, **over) -> MacLauncherHost:
    return MacLauncherHost(
        LauncherFiles(home / "state"),
        env_file=home / "worker.env",
        repository=repository or str(origin.root),
        worker_log=home / "worker.log",
        home=home,
        machine=lambda provider, settings: _Machine(),
        revision="f" * 40,
        drains_from=origin.first,
        **over,
    )


def _name(home: Path, commit: str, naming_id: str) -> None:
    write_whole(
        LauncherFiles(home / "state").named,
        {"naming_id": naming_id, "commit": commit, "named_at": datetime.now(UTC).isoformat()},
    )


async def test_the_launcher_runs_each_revision_from_its_own_place_and_goes_back_from_a_bad_one(
    home, origin, monkeypatch
):
    """The live path on real processes: name, prepare, start, switch, refuse, put back, stop."""
    monkeypatch.setattr(rules, "POLL", timedelta(seconds=0.05))
    monkeypatch.setenv("LAUNCHER_SECRET", "the launcher's own environment")
    second = origin.revision(says="the second")
    bad = origin.revision(says="this one ends at once", exits=True)
    files = LauncherFiles(home / "state")
    running = asyncio.ensure_future(Launcher(_host(home, origin)).run())

    async def until(holds, what: str) -> None:
        for _ in range(1200):
            if running.done():
                running.result()
            if holds():
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"not reached: {what}: {files.doing.read_text()}")

    def memory() -> Memory:
        return read_memory(files.memory)

    def started() -> list[dict]:
        path = home / "started.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    try:
        _name(home, origin.first, "n-1")
        await until(lambda: memory().serving == origin.first, "the first serves")
        _name(home, second, "n-2")
        await until(lambda: memory().serving == second, "the second serves")
        _name(home, bad, "n-3")
        await until(lambda: len(started()) == 3, "the second is started again")
        await until(lambda: "running" in json.loads(files.doing.read_text())["doing"], "it runs")
        [worker] = {json.loads(files.doing.read_text())["running"]["pid"]}
        doing = json.loads(files.doing.read_text())
    finally:
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    assert [s["commit"] for s in started()] == [origin.first, second, second]
    for start in started():
        place = files.revision(start["commit"])
        assert start["from"] == str(place / "source/src/squadops/remote_execution/worker_main.py")
        assert Path(start["python"]) == place / "venv"
        assert (start["refused"], start["leaked"]) == (str(files.refused), None)
    refused = read_refused_revision(files.refused)
    assert (refused.commit, refused.reason, refused.step) == (bad, "failed_to_start", "exited")
    assert memory() == Memory(second, origin.first, "n-3", refused)
    assert (doing["serving"], doing["running"]["commit"], doing["launcher"]["revision"]) == (
        second,
        second,
        "f" * 40,
    )
    with pytest.raises(ProcessLookupError):
        os.kill(worker, 0)
    assert "this one ends at once" in (home / "worker.log").read_text()


@pytest.mark.parametrize(
    ("which", "reason", "step"),
    [
        ("off-main", "not_on_main", None),
        ("unknown", "not_on_main", None),
        ("before-drains", "failed_to_prepare", "drain_unknown"),
        ("no-such-package", "failed_to_prepare", "environment"),
        ("refuses-the-settings", "failed_to_prepare", "settings"),
        ("no-origin", "failed_to_prepare", "fetch"),
    ],
)
async def test_a_revision_that_cant_be_run_is_refused_at_its_step_and_never_counts_as_prepared(
    home, origin, which, reason, step
):
    """Design §2.2: on main, or not at all. Bugs caught: a branch's commit run on the owner's
    Mac; a worker with no handler for the drain cut with its play; a revision that can't read
    this Mac's settings found out only after the one that could was stopped."""
    commit = {
        "off-main": origin.off_main,
        "unknown": lambda: "1" * 40,
        "before-drains": lambda: origin.before_drains,
        "no-such-package": lambda: origin.revision(says="x", lock="file:///nowhere/a-1.whl\n"),
        "refuses-the-settings": lambda: origin.revision(says="x", refuses=["macbook"]),
        "no-origin": lambda: origin.first,
    }[which]()
    host = _host(home, origin)
    if which == "no-origin":
        shutil.rmtree(origin.root)

    with pytest.raises(RevisionRefused) as refused:
        await host.prepare(commit, host.settings())

    assert (refused.value.reason, refused.value.step) == (RevisionRefusal(reason), step)
    assert not host.is_prepared(commit)


async def test_a_build_cut_short_is_built_again_and_so_is_one_on_another_interpreter(home, origin):
    """Bugs caught: the directory's presence taken for a prepared revision, so a launcher that
    crashed while it built one starts half of it; an environment whose interpreter went with an
    earlier launcher taken for one that runs."""
    host = _host(home, origin)
    half = LauncherFiles(home / "state").revision(origin.first)
    (half / "source").mkdir(parents=True)
    (half / "source" / "left-over").write_text("")
    cut_short = host.is_prepared(origin.first)

    await host.prepare(origin.first, host.settings())
    built = (host.is_prepared(origin.first), (half / "source" / "left-over").exists())
    another = _host(home, origin, python=Path("/usr/bin/true"))
    # Prepared once, it needs nothing from outside this machine again.
    shutil.rmtree(origin.root)
    await host.prepare(origin.first, host.settings())

    assert (cut_short, built) == (False, (True, False))
    assert not another.is_prepared(origin.first)


async def test_a_cancelled_preparation_leaves_nothing_running(home, origin, monkeypatch):
    """Bug caught: a named-over revision's build going on beside its successor's."""
    host = _host(home, origin)
    monkeypatch.setattr(launcher_host, "IMPORTS", "import time; time.sleep(600)")
    preparing = asyncio.ensure_future(host.prepare(origin.first, host.settings()))
    python = str(LauncherFiles(home / "state").revision(origin.first) / "venv/bin/python")

    def building() -> bool:
        listed = subprocess.run(["ps", "-axwwo", "command="], capture_output=True, text=True).stdout
        return any(line.startswith(python) and "sleep(600)" in line for line in listed.splitlines())

    for _ in range(600):
        if building():
            break
        await asyncio.sleep(0.05)
    was_building = building()
    preparing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await preparing

    assert (was_building, building()) == (True, False)


@pytest.fixture
async def silent():
    """A server that takes a connection and never answers, as a network that hangs does."""
    held = []

    async def take(reader, writer):
        held.append(writer)
        await reader.read()

    server = await asyncio.start_server(take, "127.0.0.1", 0)
    yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/main.git", held
    for writer in held:
        writer.close()
    server.close()


def _fetching(url: str) -> bool:
    listed = subprocess.run(["ps", "-axwwo", "command="], capture_output=True, text=True).stdout
    return any(url in line for line in listed.splitlines())


@pytest.mark.parametrize("how", ["its time is up", "it is dropped"])
async def test_a_fetch_that_hangs_is_ended_with_what_it_started(
    home, origin, silent, monkeypatch, how
):
    """git leaves the connection to a process of its own. Bugs caught: the step's bound waiting
    for that process, which ends when the server likes, so nothing is ever decided and the
    launcher's loop stands still; or that process left behind."""
    url, held = silent
    host = _host(home, origin, repository=url)
    if how == "its time is up":
        monkeypatch.setattr(launcher_host, "STEP_SECONDS", 1.0)
    preparing = asyncio.ensure_future(host.prepare(origin.first, host.settings()))
    async with asyncio.timeout(20):
        while not held:
            await asyncio.sleep(0.02)
    was_fetching = _fetching(url)

    if how == "it is dropped":
        preparing.cancel()
    done, _ = await asyncio.wait({preparing}, timeout=10)

    assert (was_fetching, bool(done), _fetching(url)) == (True, True, False)
    if how == "its time is up":
        assert (preparing.exception().reason, preparing.exception().step) == (
            RevisionRefusal.FAILED_TO_PREPARE,
            "fetch",
        )
        assert "it was ended after 1 s" in str(preparing.exception())


async def test_a_file_that_cant_be_written_refuses_the_revision_at_its_step(
    home, origin, monkeypatch
):
    """Bug caught: a full disk raised out of the preparation, and the launcher ended by it."""
    host = _host(home, origin)

    def full(path, document):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(launcher_host, "write_whole", full)

    with pytest.raises(RevisionRefused, match="No space left") as refused:
        await host.prepare(origin.first, host.settings())

    assert (refused.value.reason, refused.value.step) == ("failed_to_prepare", "environment")
    assert not host.is_prepared(origin.first)


def test_only_the_revisions_that_may_serve_are_kept(home, origin):
    """Bug caught: a removal that takes what it doesn't know: the one to go back to, or a
    directory that is no revision."""
    host = _host(home, origin)
    revisions = LauncherFiles(home / "state").revision("x").parent
    for name in ("a" * 40, "b" * 40, "c" * 40, "notes"):
        (revisions / name).mkdir(parents=True)

    host.keep_only({"a" * 40, "b" * 40})

    assert sorted(p.name for p in revisions.iterdir()) == ["a" * 40, "b" * 40, "notes"]


@pytest.mark.parametrize(
    ("over", "says", "never"),
    [
        (
            {"SQUADOPS__WORKER__CLIENT_SECRET": "hunter2"},
            "must be a secret:// reference",
            "hunter2",
        ),
        ({"SQUADOPS__WORKER__WORKER_ID": ""}, "worker_id: Field required", "worker_client_secret"),
        ({"SQUADOPS__WORKER__PROVIDER": "hunter2"}, "provider: Input should be", "hunter2"),
        ({"SQUADOPS__WORKER__CLIENT_SECRETS": "hunter2"}, "client_secrets", "hunter2"),
    ],
    ids=["a secret written in", "a setting missing", "a value outside the list", "a misspelt name"],
)
def test_settings_that_cant_be_used_are_named_and_no_value_is_ever_said(
    home, origin, over, says, never
):
    """The message goes to a log. Bug caught: pydantic's own words, which quote the whole
    section when a field is missing, with whatever was written as the secret."""
    _write_settings(home, **over)

    with pytest.raises(SettingsUnreadable) as unreadable:
        _host(home, origin).settings()

    assert says in str(unreadable.value)
    assert never not in str(unreadable.value)


def test_what_the_launcher_remembers_is_read_back_and_what_it_cant_read_is_raised(home, origin):
    """Bugs caught: the refusal lost over the launcher's own restart; a damaged memory read as a
    first start, which forgets the revision that serves and runs nothing."""
    host = _host(home, origin)
    refused = RefusedRevision("b" * 40, "failed_to_start", "exited", datetime.now(UTC))
    memory = Memory("a" * 40, "c" * 40, "n-1", refused)
    files = LauncherFiles(home / "state")

    first = host.recall()
    host.remember(memory)
    kept, left_for_the_worker = host.recall(), read_refused_revision(files.refused)
    host.remember(Memory("a" * 40))
    cleared = read_refused_revision(files.refused)
    files.memory.write_text('{"serving": "main"}')

    assert (first, kept, left_for_the_worker, cleared) == (Memory(), memory, refused, None)
    with pytest.raises(ValueError, match="the launcher's memory is"):
        host.recall()


@pytest.mark.parametrize(
    "document",
    [
        {"naming_id": "n", "commit": "main", "named_at": "2026-12-24T10:00:00+00:00"},
        {"commit": "a" * 40, "named_at": "2026-12-24T10:00:00+00:00"},
        {"naming_id": "n", "commit": "a" * 40, "named_at": None},
        ["a" * 40],
    ],
    ids=["a branch's name", "no id", "no time", "not an object"],
)
def test_a_naming_that_isnt_one_full_commit_is_never_guessed_at(tmp_path, document):
    path = tmp_path / "named.json"
    path.write_text(json.dumps(document))

    with pytest.raises(ValueError, match="isn't a naming"):
        read_naming(path)
    assert read_naming(tmp_path / "nothing-named.json") is None


def _said(tmp_path: Path) -> bool:
    return (tmp_path / "asked").exists()


def test_the_assertion_is_held_let_go_and_taken_again_when_its_process_dies(
    home, origin, tmp_path, monkeypatch
):
    """Decision 8. Bugs caught: the assertion's process left behind when the window closes; one
    that died taken for one that holds; or one that outlives the launcher (it is told whose
    process to end with)."""
    stand_in = tmp_path / "caffeinate"
    stand_in.write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/asked\nexec sleep 600\n')
    stand_in.chmod(0o755)
    monkeypatch.setattr(launcher_host, "CAFFEINATE", str(stand_in))
    host = _host(home, origin)

    def asked(times: int) -> list[str]:
        for _ in range(200):
            lines = (tmp_path / "asked").read_text().splitlines() if _said(tmp_path) else []
            if len(lines) >= times:
                return lines
            time.sleep(0.02)
        raise AssertionError(f"asked {len(lines)} times, and {times} was waited for")

    held = [host.keep_awake(True), host.keep_awake(True)]
    first = host._awake
    asked(1)
    first.kill()
    first.wait()
    again = host.keep_awake(True)
    second = host._awake
    said = asked(2)
    let_go = [host.keep_awake(False), host.keep_awake(False)]

    assert (held, again, let_go) == ([True, False], True, [True, False])
    assert second.poll() is not None
    assert said == [f"-d -i -w {os.getpid()}"] * 2, "once for each process, and never twice"


def test_the_launchers_reading_is_written_when_it_changes_and_at_least_each_minute(home, origin):
    """``worker_launcher.py status`` reads its age. Bug caught: a file written once, so a
    launcher that hung reads as one that has nothing new to say."""
    now = [datetime(2026, 12, 24, 15, 0, tzinfo=UTC)]
    host = _host(home, origin, clock=lambda: now[0])
    path = LauncherFiles(home / "state").doing

    ages = []
    for seconds, doing in ((0, "running"), (30, "running"), (30, "running"), (5, "draining")):
        now[0] += timedelta(seconds=seconds)
        host.show(doing, "a" * 40, 7)
        ages.append(
            (json.loads(path.read_text())["at"][14:19], json.loads(path.read_text())["doing"])
        )

    assert ages == [("00:00", "running"), ("00:00", "running"), ("01:00", "running"), ("01:05", "draining")]  # fmt: skip


def test_the_interpreter_it_builds_on_is_its_own(home, origin):
    """Bug caught: the environment built on whichever ``python3`` the path finds."""
    assert _host(home, origin)._python == (Path(sys.base_prefix) / "bin/python3").resolve()
