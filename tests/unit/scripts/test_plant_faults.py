"""``scripts/dev/plant_faults.py`` (#3881): what it says of a fault, and what it leaves behind.

Each run here is the real command on a small project of its own. Its environment holds that project's
``src`` on ``PYTHONPATH``, as an editable install of the checkout would.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "plant_faults.py"
_spec = importlib.util.spec_from_file_location("plant_faults_script", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = script
_spec.loader.exec_module(script)

CALC = "def add(a, b):\n    return a + b\n\n\ndef half(n):\n    return n // 2\n"
TEST_ADD = "from calc import add\nfrom expected import SUM\n\n\ndef test_add():\n    assert add(2, 3) == SUM\n"

ADDS_WRONG = ("src/calc.py", "a + b", "a - b")
NOBODY_LOOKS = ("src/calc.py", "n // 2", "n // 3")


class Project:
    """A committed project whose tests pass only with its uncommitted work: a corrected file and a
    new one."""

    def __init__(self, folder: Path, test: str = TEST_ADD):
        self.root, self.tmp = folder / "project", folder / "tmp"
        self.spec = folder / "faults.yaml"
        self.tmp.mkdir()
        for name, text in {
            "pyproject.toml": "[tool.pytest.ini_options]\n",
            ".gitignore": "ignored/\n__pycache__/\n",
            "data.txt": "as it was\n",
            "src/calc.py": CALC.replace("a + b", "a * b"),
            "tests/test_calc.py": test,
        }.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        me = ["-c", "user.name=t", "-c", "user.email=t@localhost"]
        for args in (["init", "-q"], ["add", "-A"], [*me, "commit", "-qm", "first"]):
            subprocess.run(["git", "-C", str(self.root), *args], check=True)
        (self.root / "src/calc.py").write_text(CALC)
        (self.root / "tests/expected.py").write_text("SUM = 5\n")
        (self.root / "link").symlink_to("nowhere")

    def start(self, faults, *options, tests=("tests",), **env) -> subprocess.Popen:
        keys = ("path", "find", "replace")
        listed = [{"name": n, **dict(zip(keys, f, strict=True))} for n, f in faults.items()]
        self.spec.write_text(yaml.safe_dump({"tests": list(tests), "faults": listed}))
        given = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
        paths = {"TMPDIR": str(self.tmp), "PYTHONPATH": f"{self.root}/src:{self.root}"}
        return subprocess.Popen(
            [sys.executable, str(_SCRIPT), str(self.spec), *options],
            cwd=self.root,
            env=given | paths | env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def run(self, faults, *options, **more) -> tuple[int, list[str]]:
        proc = self.start(faults, *options, **more)
        said, _ = proc.communicate(timeout=120)
        return proc.returncode, said.splitlines()

    @property
    def left(self) -> list[Path]:
        return sorted((self.tmp / "squadops-faults").glob("*"))


def alive(pid: int) -> bool:
    shown = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(shown.stdout.strip()) and not shown.stdout.startswith("Z")


def wait_for(what) -> None:
    until = time.monotonic() + 60
    while not what():
        assert time.monotonic() < until, "it never came"
        time.sleep(0.05)


# --- what it says ----------------------------------------------------------------------------

KINDS = {
    "a difference for a sum": (ADDS_WRONG, "caught: {} | tests.test_calc::test_add"),
    "a product for a sum": (
        ("src/calc.py", "a + b", "a * b"),
        "caught: {} | tests.test_calc::test_add",
    ),
    # Third, so that each of the two copies still has the report of a caught fault.
    "the end of pytest": (
        ("src/calc.py", "a + b", "__import__('os')._exit(3)"),
        "NOTHING RAN: {} | pytest ended with 3:",
    ),
    "nobody looks": (NOBODY_LOOKS, "NOT CAUGHT: {} | 1 passed"),
    "twice": (
        ("src/calc.py", "return", "yield"),
        "NOT APPLIED: {} | its text occurs 2 times in src/calc.py",
    ),
    "nowhere": (
        ("src/calc.py", "a % b", "a"),
        "NOT APPLIED: {} | its text occurs 0 times in src/calc.py",
    ),
    "no change": (("src/calc.py", "a + b", "a + b"), "NOT APPLIED: {} | it changes nothing"),
    "no file": (("src/none.py", "a", "b"), "NOT APPLIED: {} | there is no file src/none.py"),
    "no program": (
        ("src/calc.py", "def add(a, b):", "def add(a, b:"),
        "NOTHING RAN: {} | ERROR tests/test_calc.py",
    ),
}


@pytest.fixture(scope="module")
def one_of_each(tmp_path_factory) -> tuple[int, list[str]]:
    project = Project(tmp_path_factory.mktemp("kinds"))
    return project.run({name: fault for name, (fault, _) in KINDS.items()}, "--workers", "2")


@pytest.mark.parametrize("name", KINDS)
def test_a_fault_gets_the_result_that_is_true_of_it(one_of_each, name):
    """Bugs caught: a fault that was never planted, or that no test ran on, read as a caught one or
    as one that nobody caught."""
    expected = KINDS[name][1].format(name)
    [line] = [s for s in one_of_each[1] if f": {name} |" in s]
    assert line[: len(expected)] == expected


def test_one_fault_that_wasnt_caught_makes_the_exit_code_1(one_of_each):
    assert (one_of_each[0], one_of_each[1][-1]) == (1, f"2 of {len(KINDS)} caught")


@pytest.mark.parametrize(
    ("test", "tests", "reason"),
    [
        (TEST_ADD.replace("SUM\n\n", "SUM\n\nSUM = 6\n"), "tests", "tests.test_calc::test_add"),
        (TEST_ADD, "tests/test_gone.py", "ERROR: file or directory not found: tests/test_gone.py"),
        (
            "import pytest\n\n\n@pytest.mark.skip\ndef test_add():\n    pass\n",
            "tests",
            "pytest ended with 0: 1 skipped",
        ),
        (
            TEST_ADD + "\n\ndef test_b():\n    raise KeyboardInterrupt\n",
            "tests",
            "pytest ended with 2:",
        ),
    ],
    ids=["a-failing-test", "no-such-test", "only-a-skipped-test", "cut-short-after-one-test"],
)
def test_a_failing_control_ends_the_run(tmp_path, test, tests, reason):
    """Bug caught: every fault counted as caught by a test that fails without any."""
    project = Project(tmp_path, test)
    code, said = project.run({"a difference for a sum": ADDS_WRONG}, tests=[tests])
    assert (code, project.left) == (1, [])
    assert said[-1].startswith(f"THE CONTROL FAILS, so no fault was planted: {reason}")


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        ({"tests": ["tests"], "faults": []}, "with one fault at least"),
        ({"tests": [], "faults": [{}]}, "`tests` is a list of pytest paths"),
        ({"tests": ["tests"], "faults": [{"name": "n", "path": "p", "find": "f"}]}, "fault 1 has"),
        ({"tests": ["/other/tests"], "faults": [{}]}, "isn't relative to the project"),
        ({"tests": ["../other/tests::test_x"], "faults": [{}]}, "isn't relative to the project"),
        (["tests"], "`tests` is a list of pytest paths"),
    ],
    ids=["no-faults", "no-tests", "no-replace", "an-absolute-test", "a-test-outside", "a-list"],
)
def test_an_input_that_would_prove_nothing_is_refused(tmp_path, spec, said):
    """Bugs caught: exit code 0 for no fault at all; the original's tests run in place of the copy's."""
    file = tmp_path / "faults.yaml"
    file.write_text(yaml.safe_dump(spec))
    with pytest.raises(SystemExit, match=said):
        script.read(file)


# --- the copies ------------------------------------------------------------------------------


def test_the_copy_is_the_checkout_as_it_stands(tmp_path, capsys):
    """Bugs caught: uncommitted work isn't tested, or a deleted file ends the run; what is ignored, a
    ``.env`` with it, is copied; a script or a link comes out as a plain file."""
    root = Project(tmp_path).root
    (root / "data.txt").unlink()
    (root / "ignored").mkdir()
    (root / "ignored/.env").touch()
    subprocess.run(["git", "init", "-q", str(root / "other")], check=True)
    (root / "other/file").touch()
    (root / "run.sh").touch(mode=0o755)

    copy = tmp_path / "copy"
    script.copy_checkout(root, copy)
    copied = {str(p.relative_to(copy)) for p in copy.rglob("*") if not p.is_dir() or p.is_symlink()}
    expected = {".gitignore", "pyproject.toml", "src/calc.py", "tests/test_calc.py"}
    assert {name for name in copied if not name.startswith(".git/")} == (
        expected | {"tests/expected.py", "run.sh", "link"}
    )
    assert (copy / "src/calc.py").read_text() == CALC
    assert os.access(copy / "run.sh", os.X_OK) and (copy / "link").readlink() == Path("nowhere")
    assert capsys.readouterr().out == "left out, a repository of its own: other/\n"


def test_every_fault_caught_is_exit_code_0_and_the_checkout_is_as_it_was(tmp_path):
    """Bugs caught: a fault written to the checkout itself; and, called from a git hook, whose variables
    name the hook's repository, the checkout reset or its index written over."""
    project = Project(tmp_path)

    def seen():
        files = (p for p in project.root.rglob("*") if p.is_file())
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}

    before = seen()
    hooks = {
        "GIT_DIR": f"{project.root}/.git",
        "GIT_WORK_TREE": str(project.root),
        "GIT_INDEX_FILE": f"{project.root}/.git/index",
    }
    faults = {"a difference": ADDS_WRONG, "a product": ("src/calc.py", "a + b", "a * b")}
    code, said = project.run(faults, **hooks)
    assert (code, said[-1]) == (0, "2 of 2 caught")
    assert project.left == []
    assert seen() == before


@pytest.mark.parametrize("path", ["{root}/src/calc.py", "../outside.py", "linked/calc.py"])
def test_a_fault_outside_the_project_is_never_written(tmp_path, path):
    """Bug caught: an absolute path, a path with .. or a link in the project leads out of the copy, and
    the file that it names is changed for good."""
    copy, original = tmp_path / "copy", tmp_path / "original"
    (original / "src").mkdir(parents=True)
    copy.mkdir()
    for file in (original / "src/calc.py", tmp_path / "outside.py"):
        file.write_text(CALC)
    (copy / "linked").symlink_to(original / "src")

    fault = script.Fault("out", path.format(root=original), "a + b", "a - b")
    assert script.plant(copy, fault).endswith("is outside the project")
    assert {(original / "src/calc.py").read_text(), (tmp_path / "outside.py").read_text()} == {CALC}


def test_the_tests_import_the_copy(tmp_path):
    """Bug caught: with the environment's editable install first, the tests import the checkout, where no
    fault is, and each one reads as NOT CAUGHT. The temporary folder is the run's own too."""
    saw = tmp_path / "saw"
    says = (
        "import calc, os, tempfile\n\n\ndef test_where():\n"
        "    with open(os.environ['SAW'], 'a') as f:\n"
        "        print(calc.__file__, tempfile.gettempdir(), sep='\\n', file=f)\n"
    )
    project = Project(tmp_path, says)
    project.run({"nobody looks": NOBODY_LOOKS}, SAW=str(saw))
    [folder] = {Path(line).relative_to(project.tmp).parts[:2] for line in saw.read_text().split()}
    assert folder[0] == "squadops-faults"


WRITES = """
import os, subprocess, tempfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
MADE = [ROOT / "new.txt", ROOT / "ignored", ROOT / "repository"]


def test_nothing_is_left_of_an_earlier_run():
    assert (ROOT / "data.txt").read_text() == "as it was\\n"
    assert [p.name for p in MADE if p.exists()] + os.listdir(tempfile.gettempdir()) == []
    (ROOT / "data.txt").write_text("changed")
    MADE[0].write_text("new")
    MADE[1].mkdir()
    (MADE[1] / "file").write_text("new")
    subprocess.run(["git", "init", "-q", str(MADE[2])], check=True)
    subprocess.run(["git", "commit", "-qam", "a test's"], cwd=ROOT, check=True, env=os.environ | {
        f"GIT_{who}_{what}": "t" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")})
    closed = Path(tempfile.mkdtemp())
    (closed / "file").write_text("new")
    closed.chmod(0o500)
"""


def test_a_copy_is_put_back_for_the_next_fault(tmp_path):
    """Bugs caught: a fault, or what a test wrote, still there for the next fault, which is then caught by
    what isn't its own doing. A test may commit, make a repository, or close a folder to writing."""
    project = Project(tmp_path, WRITES + "\n\n" + TEST_ADD)
    faults = {"a difference for a sum": ADDS_WRONG, "nobody looks": NOBODY_LOOKS}
    code, said = project.run(faults, "--workers", "1")
    assert said[-3:] == [
        "caught: a difference for a sum | tests.test_calc::test_add",
        "NOT CAUGHT: nobody looks | 2 passed",
        "1 of 2 caught",
    ]
    assert (code, project.left) == (1, [])


# --- the end of a run ------------------------------------------------------------------------


def test_an_error_in_the_middle_leaves_nothing(tmp_path):
    """Bug caught: a folder removed only where the run reaches its last line. This project's test takes
    away the repository that its copy is put back from."""
    test = "import shutil\n\n\ndef test_it():\n    shutil.rmtree('.git')\n"
    project = Project(tmp_path, test)
    code, said = project.run({"nobody looks": NOBODY_LOOKS})
    assert (code, project.left) == (1, [])
    assert "not a git repository" in said[-1]


#: Its test says who it is, starts a program, and waits where it is told to.
WAITS = """
import os, subprocess, time
from calc import add


def test_it():
    program = subprocess.Popen(["sleep", "60"])
    with open(os.environ["PIDS"], "a") as f:
        print(os.getpid(), program.pid, file=f)
    if os.environ.get("WAIT") or add(2, 3) != 5:
        time.sleep(60)
"""


@pytest.fixture
def waiting(tmp_path):
    """The project of ``WAITS``, and the processes that its tests started, two for each run."""
    project = Project(tmp_path, WAITS)
    file = tmp_path / "pids"
    file.touch()
    yield project, lambda: [int(pid) for pid in file.read_text().split()]
    for pid in map(int, file.read_text().split()):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_a_run_past_its_limit_ends_with_every_process_it_started(waiting, tmp_path):
    """Bugs caught: a fault that makes the code hang holds the run up for good; and only pytest is ended,
    so that what it started goes on in a copy that is the next fault's."""
    project, pids = waiting
    code, said = project.run(
        {"a difference for a sum": ADDS_WRONG}, "--timeout", "10", PIDS=str(tmp_path / "pids")
    )
    assert "caught by a timeout: a difference for a sum | still going after 10 s" in said
    assert (code, project.left) == (0, [])
    assert [alive(pid) for pid in pids()] == [False] * 4


def started(waiting, tmp_path) -> subprocess.Popen:
    project, pids = waiting
    proc = project.start({"nobody looks": NOBODY_LOOKS}, WAIT="1", PIDS=str(tmp_path / "pids"))
    wait_for(pids)
    return proc


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_a_signal_ends_the_tests_and_leaves_nothing(waiting, tmp_path, signum):
    """Bugs caught: SIGTERM ends Python with no cleanup; a run that is told to stop goes on to the end."""
    project, pids = waiting
    proc = started(waiting, tmp_path)
    os.killpg(proc.pid, signum)  # as a terminal does: to the whole group
    said, _ = proc.communicate(timeout=30)
    assert (proc.returncode, project.left) == (128 + signum, []), said
    assert [alive(pid) for pid in pids()] == [False, False]


# --- what a dead run left --------------------------------------------------------------------


def test_a_dead_runs_folder_stays_while_its_tests_still_run(waiting, tmp_path):
    """Bug caught: the wrapper's death taken as proof that nobody uses the folder. The tests that it
    started outlive it, and their files would go from under them."""
    project, pids = waiting
    proc = started(waiting, tmp_path)
    proc.kill()
    proc.communicate()
    [folder] = project.left
    assert alive(pids()[0])

    _, said = project.run({"nobody looks": NOBODY_LOOKS}, PIDS=str(tmp_path / "pids"))
    assert f"kept, in use: {folder}" in said
    assert (folder / "0/src/calc.py").read_text() == CALC


def test_a_dead_runs_folder_is_removed_by_the_next_run(waiting, tmp_path):
    """Bug caught: 130 GB that nobody ever removes."""
    project, pids = waiting
    proc = started(waiting, tmp_path)
    proc.kill()
    proc.communicate()
    [folder] = project.left
    os.killpg(pids()[0], signal.SIGKILL)
    wait_for(lambda: not alive(pids()[0]))

    _, said = project.run({"nobody looks": NOBODY_LOOKS}, PIDS=str(tmp_path / "pids"))
    assert f"removed, a dead run's: {folder}" in said
    assert project.left == []


@pytest.fixture
def outside(tmp_path) -> Path:
    """Somebody's folder, with all that would make it look like a dead run's."""
    folder = tmp_path / "outside"
    (folder / "inner").mkdir(parents=True)
    (folder / "inner").chmod(0o755)
    (folder / "lock").touch()
    (folder / "inner/work").write_text("the only copy")
    return folder


def unharmed(outside: Path) -> bool:
    inner = outside / "inner"
    return (inner / "work").exists() and inner.stat().st_mode & 0o777 == 0o755


def test_only_a_folder_with_a_free_lock_is_removed_and_no_link_is_followed(
    tmp_path, outside, capsys
):
    """Bugs caught: a folder removed though nothing says whose it is; a link followed, by the look at the
    folders or by the removal, to files that no run made."""
    root = tmp_path / "root"
    for name in ("dead", "no-lock"):
        (root / name / "closed").mkdir(parents=True)
        (root / name / "closed/file").touch()
        (root / name / "closed").chmod(0o500)
        (root / name / "link").symlink_to(outside / "inner")
    (root / "dead/lock").touch()
    (root / "linked").symlink_to(outside)
    (root / "locked-by-link").mkdir()
    (root / "locked-by-link/lock").symlink_to(outside / "lock")
    (root / "file").touch()

    script.sweep(root)
    said = capsys.readouterr().out.splitlines()
    assert [s.split(":")[0] for s in said] == [
        "removed, a dead run's",
        "kept, not a folder",
        "kept, not a folder",
        "kept, its lock file can't be read (Too many levels of symbolic links)",
        "kept, its lock file can't be read (No such file or directory)",
    ]
    assert sorted(p.name for p in root.iterdir()) == ["file", "linked", "locked-by-link", "no-lock"]
    assert unharmed(outside)
    (root / "no-lock/closed").chmod(0o700)


def test_a_shared_folder_that_is_a_link_is_refused(tmp_path, monkeypatch, outside):
    """Bug caught: every folder at the other end of the link is taken for a run's."""
    (tmp_path / "tmp").mkdir()
    (tmp_path / "tmp/squadops-faults").symlink_to(outside.parent)
    monkeypatch.setattr(script.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    with pytest.raises(SystemExit, match="is a link"):
        script.shared_folder()


def test_a_run_that_is_just_starting_isnt_taken_for_a_dead_one(tmp_path, monkeypatch):
    """Bug caught: the lock file is there before it is locked, and another run that looks at that moment
    takes the lock and the folder."""
    real, answers = fcntl.flock, []

    def flock(lock, how):
        if how == fcntl.LOCK_EX:
            [folder] = tmp_path.iterdir()
            answers.append(script.remove_a_dead_runs(folder))
        real(lock, how)

    monkeypatch.setattr(script.fcntl, "flock", flock)
    with script.own_folder(tmp_path) as (folder, _lock):
        assert answers == ["its lock file can't be read (No such file or directory)"]
        assert script.remove_a_dead_runs(folder) == "in use"
    assert list(tmp_path.iterdir()) == []


def test_a_removal_that_was_cut_short_is_finished_by_the_next_run(tmp_path, monkeypatch):
    """Bug caught: the lock file goes with the first files, and what is left can never be judged again."""
    folder = tmp_path / "run"
    (folder / "0").mkdir(parents=True)
    (folder / "lock").touch()
    with monkeypatch.context() as patch:
        patch.setattr(script.shutil, "rmtree", lambda _path: (_ for _ in ()).throw(OSError("cut")))
        assert script.remove_a_dead_runs(folder) == "it can't be removed (cut)"
    assert (script.remove_a_dead_runs(folder), folder.exists()) == ("", False)
