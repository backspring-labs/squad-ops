"""``scripts/dev/restart_studio_worker.py``: the worker's restart by hand (SIP-0117 R5.63, #3533).

Entered at the script's ``main``, over a real git checkout of the test's own with an origin
behind it. The Mac is a stand-in: what it reads, which workers run, and what a started worker
writes. Nothing here signals a real process or starts one.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "restart_studio_worker.py"
_spec = importlib.util.spec_from_file_location("restart_studio_worker", _PATH)
script = importlib.util.module_from_spec(_spec)
sys.modules["restart_studio_worker"] = script
_spec.loader.exec_module(script)

STARTED_PID = 4242
T0 = datetime(2026, 12, 24, 18, 0, tzinfo=UTC)
FREE = script.Reading(locked=False, session_available=True, idle_seconds=600.0)


def _git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def _pyproject(*, version: str = "1.0", needs: str = "a==1", lint: str = "E") -> str:
    return (
        f'[project]\nname = "x"\nversion = "{version}"\ndependencies = ["{needs}"]\n'
        f'[tool.ruff]\nselect = "{lint}"\n'
    )


class World:
    """An origin whose main holds five commits, and the worker's checkout three behind it.

    ``base`` is from before a worker drained, ``drains`` is the first that does and where the
    checkout stands, and ``target`` is the commit asked for: it changes ``pyproject.toml``'s
    version and a tool's settings, which install nothing. ``deps`` changes a declared
    dependency, and ``lock`` a lock file. ``off_main`` is on another branch of the origin."""

    def __init__(self, tmp: Path) -> None:
        self.home = tmp / "home"
        origin = tmp / "origin.git"
        seed = tmp / "seed"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
        self.base = self._commit(seed, "app.txt", "1", also={"pyproject.toml": _pyproject()})
        (seed / "requirements").mkdir()
        self.drains = self._commit(seed, "app.txt", "2", also={"requirements/base.lock": "a==1"})
        self.target = self._commit(
            seed, "app.txt", "3", also={"pyproject.toml": _pyproject(version="1.1", lint="E,F")}
        )
        self.deps = self._commit(seed, "pyproject.toml", _pyproject(version="1.1", needs="a==2"))
        self.lock = self._commit(seed, "requirements/base.lock", "a==2")
        _git(seed, "checkout", "-q", "-b", "side", self.base)
        self.off_main = self._commit(seed, "side.txt", "x")
        _git(seed, "remote", "add", "origin", str(origin))
        _git(seed, "push", "-q", "origin", "main", "side")

        self.checkout = tmp / "checkout"
        subprocess.run(["git", "clone", "-q", str(origin), str(self.checkout)], check=True)
        _git(self.checkout, "reset", "-q", "--hard", self.drains)
        self.python = self.checkout / ".venv" / "bin" / "python"
        self.python.parent.mkdir(parents=True)
        self.python.write_text("")
        _git(self.checkout, "update-index", "--refresh")

        self.status_file = tmp / "status.json"
        self.settings = {
            "SQUADOPS__WORKER__WORKER_ID": "macbook",
            "SQUADOPS__WORKER__RUNTIME_API_URL": "http://spark.test:8001",
            "SQUADOPS__WORKER__TOKEN_ENDPOINT": "http://spark.test:8180/realms/r/token",
            "SQUADOPS__WORKER__CLIENT_ID": "squadops-worker",
            "SQUADOPS__WORKER__CLIENT_SECRET": "secret://worker_client_secret",
            "SQUADOPS__WORKER__STATUS_FILE": str(self.status_file),
            "SQUADOPS__WORKER__PROVIDER": "fixture",
            "SQUADOPS__SECRETS__PROVIDER": "file",
            "SQUADOPS__SECRETS__FILE_DIR": str(tmp / "secrets"),
        }
        self.env_file = tmp / "worker.env"
        self.write_settings()

    @staticmethod
    def _commit(repo: Path, name: str, text: str, also: dict[str, str] | None = None) -> str:
        for path, content in {name: text, **(also or {})}.items():
            (repo / path).write_text(content)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", f"{name} = {text}")
        return _git(repo, "rev-parse", "HEAD")

    def write_settings(self) -> None:
        self.env_file.write_text("".join(f"{k}={v}\n" for k, v in self.settings.items()))

    def head(self) -> str:
        return _git(self.checkout, "rev-parse", "HEAD")

    @property
    def record(self) -> Path:
        return self.home / "Library" / "Logs" / "squadops" / "worker-hand-start.json"

    @property
    def log(self) -> Path:
        return self.home / "Library" / "Logs" / "squadops" / "worker.log"

    def started_by_this_script(self, pid: int, commit: str) -> None:
        self.record.parent.mkdir(parents=True, exist_ok=True)
        self.record.write_text(json.dumps({"pid": pid, "commit": commit}))

    def main(self, mac: FakeMac, *argv: str) -> int:
        asked = ["--env-file", str(self.env_file), "--checkout", str(self.checkout), *argv]
        return script.main(asked, mac=mac, home=self.home, drains_from=self.drains)


class FakeMac:
    """The Mac as the restart reads it and acts on it. ``events`` is what it was asked to do,
    each with the checkout's head at that moment."""

    def __init__(self, world: World) -> None:
        self._world = world
        self.loaded = False
        #: One per reading; the last repeats.
        self.readings: list[object] = [FREE]
        self.running: list[int] = []
        #: How many more times a signalled worker is found alive before it is gone, by pid.
        #: A worker that isn't here never exits.
        self.exits_after: dict[int, int] = {}
        self._dying: dict[int, int] = {}
        self.events: list[tuple] = []
        self.clock = 0.0
        #: What the started worker writes to its status file, given its start, or ``None``.
        self.writes_status = lambda started: {
            "started_at": started.isoformat(),
            "registered_at": (started + timedelta(seconds=3)).isoformat(),
            "session_id": "ses_1",
        }
        self.started_stays_alive = True
        self.logs = ""
        self.on_sleep = lambda: None

    def service_loaded(self) -> bool:
        return self.loaded

    def reading(self):
        read = self.readings[0] if len(self.readings) == 1 else self.readings.pop(0)
        if isinstance(read, Exception):
            raise read
        return read

    def workers(self) -> list[int]:
        return sorted(self.running)

    def alive(self, pid: int) -> bool:
        if pid in self._dying:
            self._dying[pid] -= 1
            if self._dying[pid] < 0:
                self.running.remove(pid)
                del self._dying[pid]
        return pid in self.running

    def signal(self, pid: int, signum) -> None:
        self.events.append(("signal", pid, signum.name, self._world.head(), self.clock))
        if pid in self.exits_after:
            self._dying[pid] = self.exits_after[pid]

    def start(self, command, *, cwd, env, log) -> int:
        self.events.append(("start", command, Path(cwd), dict(env), self._world.head()))
        if self.started_stays_alive:
            self.running.append(STARTED_PID)
        if self.writes_status is not None:
            self._world.status_file.write_text(json.dumps(self.writes_status(self.now())))
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            f.write(self.logs)
        return STARTED_PID

    def sleep(self, seconds: float) -> None:
        self.clock += seconds
        self.on_sleep()

    def monotonic(self) -> float:
        return self.clock

    def now(self) -> datetime:
        return T0 + timedelta(seconds=self.clock)

    def did(self, kind: str) -> list[tuple]:
        return [e for e in self.events if e[0] == kind]


@pytest.fixture(autouse=True)
def git_of_the_tests_own(tmp_path, monkeypatch):
    """Git reads no configuration of the machine's, and commits as the test."""
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@example.test")


@pytest.fixture
def world(tmp_path, git_of_the_tests_own) -> World:
    return World(tmp_path)


@pytest.fixture
def mac(world) -> FakeMac:
    return FakeMac(world)


def test_a_drained_restart_stops_the_worker_before_the_checkout_moves_and_states_the_commit(
    world, mac, monkeypatch, capsys
):
    """The whole restart. Bugs caught: a checkout moved under a running worker, which imports
    as it goes and so would run two revisions; a worker started without its commit, which
    registers no revision; a worker that inherits the shell's settings, so a hand start isn't
    the service's; an untracked file read as a change."""
    monkeypatch.setenv("SQUADOPS__WORKER__WORKER_ID", "from-the-shell")
    monkeypatch.setenv("SQUADOPS__LLM__API_KEY", "from-the-shell")
    (world.checkout / "notes.txt").write_text("untracked, and the owner's")
    world.started_by_this_script(311, world.drains)
    mac.running = [311]
    mac.exits_after = {311: 2}

    code = world.main(mac, "--commit", world.target)

    assert code == 0, capsys.readouterr().err
    [stopped] = mac.did("signal")
    assert stopped[1:4] == (311, "SIGUSR1", world.drains)  # asked before the checkout moved
    [(_, command, cwd, env, head_at_start)] = mac.did("start")
    assert (head_at_start, world.head()) == (world.target, world.target)
    assert command == [str(world.python), "-m", "squadops.remote_execution.worker_main"]
    assert cwd == world.checkout.resolve()
    assert env["SQUADOPS_GIT_SHA"] == world.target
    assert env["SQUADOPS__WORKER__WORKER_ID"] == "macbook"
    assert "SQUADOPS__LLM__API_KEY" not in env
    assert (env["PATH"], env["HOME"]) == ("/usr/bin:/bin:/usr/sbin:/sbin", str(world.home))
    record = json.loads(world.record.read_text())
    assert (record["pid"], record["commit"]) == (STARTED_PID, world.target)
    said = capsys.readouterr().out
    assert f"runs {world.target} and registered as session ses_1" in said


def _short_commit(world, mac):
    return ["--commit", world.target[:12]]


def _service_loaded(world, mac):
    mac.loaded = True
    return ["--commit", world.target]


def _tracked_change(world, mac):
    (world.checkout / "app.txt").write_text("edited")
    return ["--commit", world.target]


def _off_main(world, mac):
    return ["--commit", world.off_main]


def _unknown_commit(world, mac):
    return ["--commit", "f" * 40]


def _checkout_ahead(world, mac):
    _git(world.checkout, "merge", "-q", "--ff-only", world.lock)
    return ["--commit", world.target]


def _another_branch(world, mac):
    _git(world.checkout, "checkout", "-q", "-b", "work")
    return ["--commit", world.target]


def _two_workers(world, mac):
    mac.running = [311, 312]
    return ["--commit", world.target, "--stop", "at-once"]


def _not_started_here(world, mac):
    mac.running = [311]
    return ["--commit", world.target]


def _another_workers_record(world, mac):
    world.started_by_this_script(999, world.drains)
    mac.running = [311]
    return ["--commit", world.target]


def _started_before_draining(world, mac):
    world.started_by_this_script(311, world.base)
    mac.running = [311]
    return ["--commit", world.target]


def _dependency_change(world, mac):
    return ["--commit", world.deps]


def _lock_file_change(world, mac):
    _git(world.checkout, "merge", "-q", "--ff-only", world.deps)
    return ["--commit", world.lock]


def _unreadable_mac(world, mac):
    mac.readings = [OSError("ioreg -n Root failed: 1")]
    return ["--commit", world.target]


def _never_free(world, mac):
    mac.readings = [script.Reading(locked=True, session_available=True, idle_seconds=900.0)]
    return ["--commit", world.target, "--wait-minutes", "1"]


def _in_use(world, mac):
    mac.readings = [script.Reading(locked=False, session_available=True, idle_seconds=4.0)]
    return ["--commit", world.target, "--wait-minutes", "1"]


def _no_console_session(world, mac):
    mac.readings = [script.Reading(locked=False, session_available=False, idle_seconds=900.0)]
    return ["--commit", world.target, "--wait-minutes", "1"]


def _unknown_setting(world, mac):
    world.settings["SQUADOPS__WORKER__NOT_A_SETTING"] = "1"
    world.write_settings()
    return ["--commit", world.target]


def _no_environment(world, mac):
    world.python.unlink()
    return ["--commit", world.target]


@pytest.mark.parametrize(
    ("arrange", "says"),
    [
        (_short_commit, "registers a full commit id"),
        (_service_loaded, "is loaded, and launchd restarts that worker itself"),
        (_tracked_change, r"has 1 tracked change\(s\) \(app.txt\)"),
        (_off_main, "isn't on origin/main"),
        (_unknown_commit, "isn't a commit"),
        (_checkout_ahead, "isn't behind .* forward only"),
        (_another_branch, "is on work, and the worker runs from a checkout on main"),
        (_two_workers, r"2 workers run \(pids 311, 312\)"),
        (_not_started_here, "worker 311 isn't known to drain: this script didn't start it"),
        (_another_workers_record, "worker 311 isn't known to drain: this script didn't start it"),
        (_started_before_draining, "from before a worker drained"),
        (
            _dependency_change,
            r"\(pyproject.toml's dependencies\), and this script installs nothing",
        ),
        (_lock_file_change, r"\(requirements/base.lock\), and this script installs nothing"),
        (_unreadable_mac, "can't be read, so it isn't taken: ioreg -n Root failed"),
        (_never_free, "wasn't free within 1 minutes: the screen is locked"),
        (_in_use, "wasn't free within 1 minutes: it was touched 4 s ago"),
        (_no_console_session, "wasn't free within 1 minutes: its session isn't on the console"),
        (_unknown_setting, "isn't a worker's settings: unknown"),
        (_no_environment, "isn't there: the worker runs on the checkout's environment"),
    ],
    ids=lambda case: case.__name__.strip("_") if callable(case) else None,
)
def test_what_is_refused_changes_nothing(world, mac, capsys, arrange, says):
    """Each is refused by name before a worker is signalled, the checkout moves or a worker
    starts. Bugs caught: a restart that stops the worker and then finds it can't go on, which
    leaves no worker; and a person's Mac taken while they use it, or while its state is
    unknown."""
    argv = arrange(world, mac)
    head, running = world.head(), list(mac.running)

    code = world.main(mac, *argv)

    said = capsys.readouterr().err
    assert code == 2
    assert said.startswith("refused, nothing changed: ")
    assert re.search(says, said), said
    assert (world.head(), mac.running, mac.events) == (head, running, [])


def test_the_restart_waits_until_the_mac_is_free(world, mac, capsys):
    """Bug caught: the worker stopped, and Studio opened, while the screen is locked or a
    person is at the Mac."""
    world.started_by_this_script(311, world.drains)
    mac.running = [311]
    mac.exits_after = {311: 0}
    mac.readings = [
        script.Reading(locked=True, session_available=True, idle_seconds=900.0),
        script.Reading(locked=False, session_available=True, idle_seconds=30.0),
        FREE,
    ]

    code = world.main(mac, "--commit", world.target)

    assert code == 0, capsys.readouterr().err
    [stopped] = mac.did("signal")
    assert stopped[4] == 2 * script.POLL_SECONDS  # two readings waited out before the stop
    said = capsys.readouterr().out
    assert "waiting for the Mac: the screen is locked" in said
    assert "waiting for the Mac: it was touched 30 s ago" in said


def test_a_worker_that_changed_while_the_mac_was_waited_for_is_refused(world, mac, capsys):
    """Bug caught: the stop decided an hour ago sent to whatever runs now, or a second worker
    started beside one that came up meanwhile."""
    world.started_by_this_script(311, world.drains)
    mac.running = [311]
    mac.readings = [script.Reading(locked=True, session_available=True, idle_seconds=0.0), FREE]
    mac.on_sleep = lambda: mac.running.__setitem__(slice(None), [400])

    code = world.main(mac, "--commit", world.target)

    assert code == 2
    assert "the workers running changed while the Mac was waited for" in capsys.readouterr().err
    assert (mac.events, world.head()) == ([], world.drains)


def test_a_checkout_edited_while_the_mac_was_waited_for_is_refused(world, mac, capsys):
    """Bug caught: the worker stopped for a checkout that can no longer move, read an hour
    before, which leaves no worker."""
    world.started_by_this_script(311, world.drains)
    mac.running = [311]
    mac.readings = [script.Reading(locked=True, session_available=True, idle_seconds=0.0), FREE]
    mac.on_sleep = lambda: (world.checkout / "app.txt").write_text("edited meanwhile")

    code = world.main(mac, "--commit", world.target)

    assert code == 2
    assert "has 1 tracked change(s) (app.txt)" in capsys.readouterr().err
    assert (mac.events, mac.running) == ([], [311])


def test_at_once_stops_a_worker_this_script_didnt_start(world, mac, capsys):
    """Bug caught: a worker started another way that no restart can ever replace."""
    mac.running = [311]
    mac.exits_after = {311: 1}

    code = world.main(mac, "--commit", world.target, "--stop", "at-once")

    assert code == 0, capsys.readouterr().err
    assert [e[1:4] for e in mac.did("signal")] == [(311, "SIGTERM", world.drains)]
    assert world.head() == world.target and len(mac.did("start")) == 1


@pytest.mark.parametrize(
    ("stop", "argv", "signal_sent", "says"),
    [
        ("drained", ["--drain-minutes", "1"], "SIGUSR1", "It takes no new play and exits when"),
        ("at-once", [], "SIGTERM", "It wasn't ended by force"),
    ],
)
def test_a_worker_that_outlasts_its_stop_is_left_and_nothing_else_changes(
    world, mac, capsys, stop, argv, signal_sent, says
):
    """Bugs caught: a second worker started beside one still finishing its play; the checkout
    moved under it; or the worker ended by force with its play."""
    world.started_by_this_script(311, world.drains)
    mac.running = [311]  # and it never exits

    code = world.main(mac, "--commit", world.target, "--stop", stop, *argv)

    assert code == 1
    said = capsys.readouterr().err
    assert says in said and "The checkout wasn't moved and no worker was started" in said
    assert [e[2] for e in mac.events] == [signal_sent]  # one signal, and no start
    assert (world.head(), mac.running) == (world.drains, [311])


def test_a_worker_that_exits_at_its_start_is_reported_with_its_last_lines(world, mac, capsys):
    """Bug caught: a start that failed reported as a restart, with the reason left in a log."""
    world.log.parent.mkdir(parents=True)
    world.log.write_text("a line of the worker before\n")
    mac.started_stays_alive = False
    mac.writes_status = None
    mac.logs = "Traceback (most recent call last):\nModuleNotFoundError: No module named 'x'\n"

    code = world.main(mac, "--commit", world.target)

    assert code == 1
    said = capsys.readouterr().err
    assert "exited before it registered. No worker runs now" in said
    assert "ModuleNotFoundError: No module named 'x'" in said
    assert "a line of the worker before" not in said


def _writes_nothing(world, mac):
    # The earlier worker's status is still in the file, registered.
    world.status_file.write_text(
        json.dumps(
            {
                "started_at": (T0 - timedelta(days=1)).isoformat(),
                "registered_at": (T0 - timedelta(days=1)).isoformat(),
                "session_id": "ses_old",
            }
        )
    )
    mac.writes_status = None
    return "nothing yet (it wrote no status)"


def _tool_not_ready(world, mac):
    mac.writes_status = lambda started: {
        "started_at": started.isoformat(),
        "registered_at": None,
        "tool_ready": False,
        "tool_note": "Studio didn't open the place",
        "last_unreachable": "",
    }
    return 'tool_ready=False, tool_note="Studio didn\'t open the place"'


@pytest.mark.parametrize("arrange", [_writes_nothing, _tool_not_ready])
def test_a_worker_that_doesnt_register_in_time_is_left_running_and_said(
    world, mac, capsys, arrange
):
    """Bugs caught: the earlier worker's status read as the new worker's registration; and a
    worker that is still opening Studio ended because the script stopped waiting."""
    says = arrange(world, mac)

    code = world.main(mac, "--commit", world.target, "--start-seconds", "10")

    assert code == 1
    said = capsys.readouterr().err
    assert f"(pid {STARTED_PID}) runs and hasn't registered after 10 s. It was left running" in said
    assert says in said
    assert mac.did("signal") == [] and mac.running == [STARTED_PID]


def test_a_dependency_change_runs_once_the_environment_is_said_installed(world, mac, capsys):
    """Bug caught: a commit that can never be run by hand because it changes a lock file."""
    code = world.main(mac, "--commit", world.deps, "--deps-installed")

    assert code == 0, capsys.readouterr().err
    assert world.head() == world.deps
    assert [e[0] for e in mac.events] == ["start"]  # no worker ran, so none was signalled


def test_a_checkout_already_at_the_commit_is_restarted_where_it_stands(world, mac, capsys):
    """The way back: a person puts the checkout at an earlier commit and names it. Bug caught:
    a restart that can only ever go forward, so a worker can't follow a runtime rolled back."""
    code = world.main(mac, "--commit", world.drains)

    assert code == 0, capsys.readouterr().err
    assert "moved to" not in capsys.readouterr().out
    [(_, _, _, env, head_at_start)] = mac.did("start")
    assert (head_at_start, env["SQUADOPS_GIT_SHA"]) == (world.drains, world.drains)


def test_a_dry_run_says_what_it_would_do_and_does_none_of_it(world, mac, capsys):
    world.started_by_this_script(311, world.drains)
    mac.running = [311]

    code = world.main(mac, "--commit", world.target, "--dry-run")

    assert code == 0
    assert (mac.events, world.head(), mac.running) == ([], world.drains, [311])
    said = capsys.readouterr().out
    assert "It would wait for the Mac, stop worker 311 (SIGUSR1), move the checkout" in said


def test_only_this_users_processes_that_run_the_workers_module_are_workers():
    """Bug caught: a search, a test run or an editor whose command names the module read as a
    second worker, which refuses every restart; or another user's worker signalled."""
    ps = "\n".join(
        [
            "  311   501 /repo/.venv/bin/python -m squadops.remote_execution.worker_main",
            "  312   502 /repo/.venv/bin/python -m squadops.remote_execution.worker_main",
            "  313   501 grep squadops.remote_execution.worker_main",
            "  314   501 /repo/.venv/bin/python -m pytest tests/unit/remote_execution -k worker_main",
            "  315   501 /repo/.venv/bin/python -m squadops.remote_execution.worker_main_old",
            "  316   501 vim src/squadops/remote_execution/worker_main.py",
            "   9    501 /usr/bin/python3 -I -m squadops.remote_execution.worker_main",
            "",
        ]
    )

    assert script.worker_pids_in(ps, 501) == [9, 311]
