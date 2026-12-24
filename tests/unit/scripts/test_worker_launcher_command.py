"""``scripts/dev/worker_launcher.py``: naming a revision, and an install with its way back
(SIP-0117 R5.64; #3533 part 3).

The machine here is the test's: what an install would run as root is recorded and done under
``tmp_path``, and launchd is a list of what is loaded. The build itself (the interpreter, its
libraries, the signing) is macOS's own tools' work and is run on the Mac, recorded in the
amendment.

What bugs would these catch?
- An install that leaves the Mac with no launcher, or with one that never came to serve.
- Anything of this repository run as root.
- An install begun on a commit that isn't main's, or beside the worker's own service.
"""

from __future__ import annotations

import importlib.util
import json
import os
import plistlib
import shutil
import signal
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from squadops.remote_execution.host_service import LABEL, LauncherFiles, ServicePaths

REPO = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "worker_launcher_command", REPO / "scripts/dev/worker_launcher.py"
)
command = importlib.util.module_from_spec(spec)
spec.loader.exec_module(command)

FIRST, SECOND = "a" * 40, "b" * 40
_SETTINGS = """SQUADOPS__WORKER__WORKER_ID=macbook
SQUADOPS__WORKER__RUNTIME_API_URL=http://r
SQUADOPS__WORKER__TOKEN_ENDPOINT=http://t
SQUADOPS__WORKER__CLIENT_ID=c
SQUADOPS__WORKER__CLIENT_SECRET=secret://s
SQUADOPS__WORKER__PROVIDER=fixture
SQUADOPS__WORKER__STATUS_FILE=/s
SQUADOPS__SECRETS__PROVIDER=file
"""
#: The only programs an install may run as root.
SYSTEM_TOOLS = {
    "/bin/mkdir", "/usr/bin/ditto", "/usr/sbin/chown", "/bin/chmod", "/bin/mv",
    "/usr/bin/install", "/bin/rm",
}  # fmt: skip


class _Machine(command.Machine):
    """Files that belong to root, as the test's own, and what launchd has loaded."""

    def __init__(self) -> None:
        self.clock = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)
        self.ran: list[tuple[str, ...]] = []
        self.running: str | None = None
        self.history: list[str] = []
        self.refuses_to_load: set[str] = set()
        self.password_lasts = True
        self.on_sleep = lambda: None

    def as_root(self, *words: str) -> None:
        if not self.password_lasts:
            raise OSError(f"sudo {' '.join(words[:2])} ended with 1")
        self.ran.append(words)
        if words[0] == "/bin/mkdir":
            Path(words[-1]).mkdir(parents=True, exist_ok=True)
        elif words[0] == "/usr/bin/ditto":
            shutil.copytree(words[1], words[2])
        elif words[0] == "/bin/mv":
            Path(words[1]).rename(words[2])
        elif words[0] == "/usr/bin/install":
            Path(words[-1]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(words[-2], words[-1])
        elif words[0] == "/bin/rm":
            Path(words[-1]).unlink(missing_ok=True)

    def loaded(self) -> bool:
        return self.running is not None

    def load(self, agent: Path) -> None:
        commit = plistlib.loads(agent.read_bytes())["EnvironmentVariables"]["SQUADOPS_GIT_SHA"]
        if commit in self.refuses_to_load:
            raise OSError("launchctl refused it: Input/output error")
        self.running = commit
        self.history.append(f"load {commit[0]}")

    def unload(self) -> None:
        if self.running:
            self.history.append(f"unload {self.running[0]}")
        self.running = None

    def now(self) -> datetime:
        return self.clock

    def sleep(self, seconds: float) -> None:
        self.clock += timedelta(seconds=seconds)
        self.on_sleep()


class _Mac:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.paths = ServicePaths(tmp_path / "home", tmp_path / "Library")
        self.files = LauncherFiles(self.paths.launcher_state)
        self.status = tmp_path / "status.json"
        self.machine = _Machine()

    def replace(self, commit: str) -> None:
        staged = self.files.state / "build" / commit
        staged.mkdir(parents=True)
        (staged / "whose").write_text(commit)
        agent = staged.parent / "agent.plist"
        document = command.launcher_document(
            program=self.paths.launcher_programs / commit, commit=commit,
            env_file=self.tmp_path / "worker.env", repository="r", user="u", paths=self.paths,
        )  # fmt: skip
        agent.write_bytes(plistlib.dumps(document))
        command.replace_launcher(
            staged, commit, agent, self.paths, self.machine,
            lambda start: command.serves(commit, self.files, self.status, start),
            say=lambda _: None,
        )  # fmt: skip

    def says(self, commit: str, *, serving: str | None = None, heartbeat: bool = False) -> None:
        """What the launcher of ``commit`` and its worker record now."""
        now = self.machine.clock
        self.files.state.mkdir(parents=True, exist_ok=True)
        self.files.doing.write_text(
            json.dumps({"at": now.isoformat(), "launcher": {"revision": commit},
                        "serving": serving})
        )  # fmt: skip
        answered = now + timedelta(seconds=1) if heartbeat else now
        self.status.write_text(
            json.dumps({"registered_at": now.isoformat(), "last_answer_at": answered.isoformat()})
        )

    @property
    def installed(self) -> str:
        return command.installed_launcher(self.paths).commit


@pytest.fixture
def mac(tmp_path):
    return _Mac(tmp_path)


def test_an_install_is_done_when_the_new_launchers_worker_is_heard(mac):
    """Bugs caught: the old launcher's reading, or its worker's status, taken for the new one's;
    a launcher that only started taken for one that serves."""
    mac.machine.on_sleep = lambda: mac.says(FIRST)
    mac.replace(FIRST)  # the first ever, with nothing named: the launcher's own word
    mac.files.named.write_text("{}")
    mac.says(FIRST, serving=SECOND, heartbeat=True)
    waits = []

    def later() -> None:
        waits.append(1)
        if len(waits) == 3:
            mac.says(SECOND, serving=SECOND)
        if len(waits) == 6:
            mac.says(SECOND, serving=SECOND, heartbeat=True)

    mac.machine.on_sleep = later
    mac.replace(SECOND)

    assert len(waits) == 6
    assert mac.machine.history == ["load a", "unload a", "load b"]
    assert (mac.installed, mac.machine.running) == (SECOND, SECOND)
    assert (mac.paths.launcher_programs / SECOND / "whose").read_text() == SECOND
    assert (mac.paths.launcher_programs / FIRST / "whose").exists(), "the one before it is kept"


@pytest.mark.parametrize(
    "how", ["never heard", "can't be loaded", "interrupted", "no password at the end"]
)
def test_a_launcher_that_doesnt_come_to_serve_is_replaced_by_the_one_that_was_there(mac, how):
    """§2.1. Bug caught: the Mac left with no worker, or with a launcher that can't start one,
    because the step that would have put the old one back was the owner's to remember, or asked
    for a password a quarter of an hour after they had left the terminal."""
    mac.machine.on_sleep = lambda: mac.says(FIRST)
    mac.replace(FIRST)
    mac.files.named.write_text("{}")
    if how == "can't be loaded":
        mac.machine.refuses_to_load = {SECOND}
    if how == "interrupted":

        def interrupt():
            raise KeyboardInterrupt

        mac.machine.on_sleep = interrupt
    if how == "never heard":
        mac.machine.on_sleep = lambda: setattr(mac.machine, "password_lasts", False)
    if how == "no password at the end":

        def heard() -> None:
            mac.says(SECOND, serving=SECOND, heartbeat=True)
            mac.machine.password_lasts = False

        mac.machine.on_sleep = heard

    with pytest.raises(command.PutBack, match="The launcher that was there is loaded again"):
        mac.replace(SECOND)

    assert (mac.installed, mac.machine.running) == (FIRST, FIRST)
    assert mac.machine.history[-1] == "load a"


def test_a_terminal_that_closes_twice_doesnt_stop_the_way_back(mac, monkeypatch, capsys):
    """Entered at the install, with real signals: a shell that closes can send two, and the second
    arrives while launchd still waits for the new launcher to end. Bug caught: that one raised out
    of the way back, and the Mac left with nothing loaded and a traceback."""
    mac.machine.on_sleep = lambda: mac.says(FIRST)
    mac.replace(FIRST)
    mac.files.named.write_text("{}")
    env_file = mac.tmp_path / "worker.env"
    env_file.write_text(_SETTINGS)
    monkeypatch.setattr(command, "_must", lambda *words, **_: "")
    monkeypatch.setattr(
        command, "_run", lambda *words, **_: subprocess.CompletedProcess(words, 0, "", "")
    )
    monkeypatch.setattr(command, "build", lambda commit, staged, **_: staged.mkdir(parents=True))
    before = {ends: signal.getsignal(ends) for ends in command.ENDS}
    unload = mac.machine.unload

    def closes() -> None:
        os.kill(os.getpid(), signal.SIGHUP)

    def unload_as_it_closes() -> None:
        if mac.machine.running == SECOND:
            closes()
        unload()

    mac.machine.on_sleep = closes
    mac.machine.unload = unload_as_it_closes
    try:
        with pytest.raises(command.PutBack, match="interrupted. The launcher that was there is"):
            command.install(_options(SECOND, env_file), mac.paths, mac.files, mac.machine)
    except KeyboardInterrupt:
        pytest.fail("the second signal stopped the way back")
    finally:
        for ends, handler in before.items():
            signal.signal(ends, handler)

    assert (mac.installed, mac.machine.running) == (FIRST, FIRST)


def test_a_way_back_that_fails_too_says_that_no_worker_may_run(mac):
    """Bug caught: an owner told the old launcher is back when launchd refused it."""
    mac.machine.on_sleep = lambda: mac.says(FIRST)
    mac.replace(FIRST)
    mac.files.named.write_text("{}")
    mac.machine.refuses_to_load = {FIRST, SECOND}

    with pytest.raises(command.PutBack, match="couldn't be loaded .*no worker may run"):
        mac.replace(SECOND)

    assert (mac.machine.running, mac.installed) == (None, FIRST)


def test_a_first_launcher_that_doesnt_come_to_serve_leaves_none(mac):
    """Bug caught: an agent left in the machine's library, which starts it at each login."""
    with pytest.raises(command.PutBack, match="no launcher before it"):
        mac.replace(FIRST)

    assert not mac.paths.launcher_agent.exists()
    assert mac.machine.running is None


def test_only_the_systems_own_tools_run_as_root_and_what_they_leave_is_roots(mac):
    """Decision 2. Bugs caught: this repository's code run with the owner's password; a program
    copied and left writable, or this user's, so any revision can rewrite the rule."""
    mac.machine.on_sleep = lambda: mac.says(FIRST)
    mac.replace(FIRST)

    programs = str(mac.paths.launcher_programs / FIRST)
    assert {words[0] for words in mac.machine.ran} <= SYSTEM_TOOLS
    order = [words for words in mac.machine.ran if words[0] != "/bin/mkdir"]
    assert order[1:4] == [
        ("/usr/sbin/chown", "-R", "root:wheel", f"{programs}.partial"),
        ("/bin/chmod", "-R", "go-w", f"{programs}.partial"),
        ("/bin/mv", f"{programs}.partial", programs),
    ], "it reaches its place only once it is root's"
    agents = [f"{programs}/agent.plist", str(mac.paths.launcher_agent)]
    assert [(words[:7], words[-1]) for words in order[4:]] == [
        (("/usr/bin/install", "-o", "root", "-g", "wheel", "-m", "644"), agent) for agent in agents
    ]


def _options(commit: str, env_file: Path):
    import argparse

    return argparse.Namespace(commit=commit, env_file=env_file, repository="r", dry_run=False)


@pytest.mark.parametrize(
    ("commit", "beside", "root", "says"),
    [
        ("main", False, False, "isn't a full commit id"),
        (FIRST, True, False, "the worker's own service is installed"),
        (FIRST, False, True, "run this as yourself"),
        (FIRST, False, False, "isn't on origin's main"),
    ],
    ids=["a-branch", "beside-the-workers-own", "as-root", "off-main"],
)
def test_an_install_that_cant_be_right_changes_nothing(
    mac, monkeypatch, commit, beside, root, says
):
    """Bugs caught: root asked for before the refusal; two services with one label."""
    env_file = mac.tmp_path / "worker.env"
    env_file.write_text(_SETTINGS)
    if beside:
        mac.paths.agent.parent.mkdir(parents=True)
        mac.paths.agent.write_text("")
    monkeypatch.setattr(command.os, "geteuid", lambda: 0 if root else 501)
    monkeypatch.setattr(command, "_must", lambda *words, **_: "")
    monkeypatch.setattr(
        command, "_run", lambda *words, **_: subprocess.CompletedProcess(words, 1, "", "")
    )

    with pytest.raises(command.Refused, match=says):
        command.install(_options(commit, env_file), mac.paths, mac.files, mac.machine)

    assert (mac.machine.ran, mac.machine.history) == ([], [])


def test_naming_the_same_revision_twice_is_two_namings_and_a_short_id_is_none(mac):
    """Bug caught: a second try of a refused revision that the launcher takes for the first."""
    first = command.name(FIRST, mac.files)
    second = command.name(FIRST, mac.files)
    named = json.loads(mac.files.named.read_text())

    assert first != second
    assert (named["naming_id"], named["commit"]) == (second, FIRST)
    with pytest.raises(command.Refused, match="40 lowercase hexadecimal characters"):
        command.name(FIRST[:9], mac.files)
    assert json.loads(mac.files.named.read_text()) == named


def test_uninstall_unloads_it_and_removes_the_agent_alone(mac):
    mac.machine.on_sleep = lambda: mac.says(FIRST)
    mac.replace(FIRST)
    mac.machine.ran.clear()

    command.uninstall(mac.paths, mac.machine)

    assert mac.machine.running is None
    assert mac.machine.ran == [("/bin/rm", "-f", str(mac.paths.launcher_agent))]
    assert LABEL in str(mac.paths.launcher_agent)
    with pytest.raises(command.Refused, match="no launcher is installed"):
        command.uninstall(mac.paths, mac.machine)
