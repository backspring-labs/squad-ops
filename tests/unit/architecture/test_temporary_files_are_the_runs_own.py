"""A test run writes its temporary files into its own folder (``tests/conftest.py``), and a passed
test's are removed (``pyproject.toml``)."""

import subprocess
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]


def test_neither_this_process_nor_a_program_it_starts_writes_to_the_shared_folder(tmp_path_factory):
    """Bug caught: the setup lost. The executor's tests then write to ``/tmp/squadops/runs``, which the
    first account to run them on a host owns, and 154 tests fail for every other account there. CI
    and a machine with one account never show it.

    ``tests/integration/test_temporary_files_are_the_runs_own.py`` runs this for its own tests."""
    asked = [sys.executable, "-c", "import tempfile; print(tempfile.gettempdir())"]
    started = subprocess.run(asked, capture_output=True, text=True, check=True).stdout.strip()

    own = tmp_path_factory.getbasetemp()
    assert [Path(f).is_relative_to(own) for f in (tempfile.gettempdir(), started)] == [True, True]


def test_a_passed_tests_folder_is_removed_and_a_failed_ones_stays(tmp_path):
    """Bug caught: the repository's setting lost, and with it every test's files kept for three runs
    (#3881); or set to keep nothing, and a failed test's files gone before anybody read them."""
    (tmp_path / "test_two.py").write_text(
        "def test_passes(tmp_path):\n    (tmp_path / 'x').write_text('x')\n\n"
        "def test_fails(tmp_path):\n    (tmp_path / 'x').write_text('x')\n    assert False\n"
    )
    base = tmp_path / "base"
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-c", str(_ROOT / "pyproject.toml"), "-q", "--color=no"]
        + ["-p", "no:cacheprovider", f"--basetemp={base}", str(tmp_path / "test_two.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "1 failed, 1 passed" in ran.stdout, ran.stdout + ran.stderr
    assert sorted(str(f.relative_to(base)) for f in base.rglob("x")) == ["test_fails0/x"]
