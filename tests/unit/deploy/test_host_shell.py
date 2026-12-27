"""Running a host's programs for the deploy service (SIP-0119 §3.5)."""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest

from adapters.deploy.shell import Shell
from squadops.ports.deploy import DeployHostError

SECRET = "s3cret-value-of-the-deploy"


@pytest.fixture
def shell():
    return Shell(lambda: {SECRET})


def test_a_secret_a_program_printed_is_in_no_error_and_no_record(shell, tmp_path):
    says = f"import sys; print('at {SECRET}'); sys.exit('no login for {SECRET}')"
    with pytest.raises(DeployHostError) as raised:
        shell.run([sys.executable, "-c", says], what="signing in")
    assert str(raised.value) == "signing in: exit 1: no login for (not shown)"

    end = shell.script("dep-1", [sys.executable, "-c", says], cwd=tmp_path, log=tmp_path / "x.log")
    assert (end.ok, end.code) == (False, 1)
    assert sorted(end.tail) == ["at (not shown)", "no login for (not shown)"]
    assert (tmp_path / "x.log").stat().st_mode & 0o777 == 0o600


def test_a_program_that_hangs_or_isnt_there_is_an_error_and_not_a_wait(shell):
    with pytest.raises(DeployHostError, match="asking: no answer within 0 s"):
        shell.run([sys.executable, "-c", "import time; time.sleep(30)"], what="asking", timeout=0.2)
    with pytest.raises(DeployHostError, match="asking: No such file"):
        shell.run(["/no/such/program"], what="asking")


def test_a_script_sees_none_of_the_services_own_settings(shell, tmp_path, monkeypatch):
    monkeypatch.setenv("SQUADOPS__DEPLOY__STATE_DIR", "/the/services/own")
    monkeypatch.setenv("VIRTUAL_ENV", "/the/services/venv")
    end = shell.script(
        "dep-1",
        [sys.executable, "-c", "import os; print(*sorted(os.environ))"],
        cwd=tmp_path,
        log=tmp_path / "x.log",
        env={"SOURCE_HASH": "abc"},
    )
    seen = end.tail[-1].split()
    assert {"PATH", "SOURCE_HASH", "SQUADOPS_DEPLOY_RECORD"} <= set(seen)
    assert not {"SQUADOPS__DEPLOY__STATE_DIR", "VIRTUAL_ENV"} & set(seen)


def test_a_script_makes_files_that_a_container_can_read_and_its_log_stays_private(shell, tmp_path):
    """The service runs under its unit's own mask, which keeps what it makes from everybody else."""
    makes = "from pathlib import Path; Path('config').mkdir(); Path('config/x.yml').write_text('a')"
    before = os.umask(0o077)
    try:
        shell.script(
            "dep-1", [sys.executable, "-c", makes], cwd=tmp_path, log=tmp_path / "logs" / "x.log"
        )
    finally:
        os.umask(before)
    modes = {
        name: (tmp_path / name).stat().st_mode & 0o777
        for name in ("config", "config/x.yml", "logs", "logs/x.log")
    }
    assert modes == {"config": 0o755, "config/x.yml": 0o644, "logs": 0o700, "logs/x.log": 0o600}


@pytest.mark.skipif(sys.platform != "linux", reason="the mark is read from /proc")
def test_what_a_record_left_running_is_found_and_ended_and_nothing_else_is(shell, tmp_path):
    """The script's own child, in a session of its own, outlives it. Another record's does too."""
    leaves = (
        "import subprocess, sys; subprocess.Popen([sys.executable, '-c', "
        "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_DFL); time.sleep(60)'],"
        " start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"
    )
    for record in ("dep-1", "dep-2"):
        shell.script(record, [sys.executable, "-c", leaves], cwd=tmp_path, log=tmp_path / record)
    try:
        assert len(shell.marked("dep-1")) == len(shell.marked("dep-2")) == 1
        # A child is reaped by whoever adopts it, which takes a moment.
        ending = threading.Thread(target=shell.end_marked, args=("dep-1",))
        ending.start()
        ending.join(30)
        assert shell.marked("dep-1") == {}
        assert len(shell.marked("dep-2")) == 1
        # An id that starts another's is not that one.
        assert shell.marked("dep-") == {}
    finally:
        shell.end_marked("dep-2")
        time.sleep(0)
