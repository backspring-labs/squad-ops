"""A deploy stops at step 2 unless Prefect is shown to run the checkout's credential check (#3642).

What bugs would these catch?
- the runtime API, the console and the agents started after the check failed, or after Prefect didn't
  become ready: the script set a flag and went on, and failed only at its end (the outside review of
  #3650, 2026-12-22);
- a stopped deploy recorded: this checkout doesn't run, and a service that is down would be left out;
- a stop that doesn't say why, or that copies the password out of Redis's own log.

The real script runs, in a box of its own (``deploy_in_a_box``).
"""

from __future__ import annotations

import pytest

from tests.unit.scripts.deploy_in_a_box import (
    CREDENTIALS,
    INFRASTRUCTURE,
    READY,
    RECORD_CHECK,
    RESTART,
    deploy,
)


@pytest.mark.parametrize(
    ("prefect_reads", "restarts"),
    [("the checkout's", False), ("an older check", True)],
    ids=["the checkout's check", "an older one that a restart replaces"],
)
def test_a_deploy_goes_on_once_prefect_runs_the_check_and_is_ready(
    tmp_path, prefect_reads, restarts
):
    """The control. Without it, a script that died early would pass every test below."""
    done = deploy(tmp_path, prefect_reads=prefect_reads)

    assert done.returncode == 0, done.said
    assert (RESTART in done.calls) is restarts
    shown = done.first(
        "docker exec squadops-prefect-server cat /opt/squadops/require_credential.py"
    )
    callers = [
        done.first(f"docker compose up -d --wait {name}")
        for name in ("runtime-api", "squadops-console", "max", "neo")
    ]
    assert done.first(INFRASTRUCTURE) < shown < done.first(READY) < min(callers)
    assert done.changes[-1] == "record_deploy.sh rebuild_and_deploy.sh all"
    assert RECORD_CHECK not in done.calls


@pytest.mark.parametrize(
    ("box", "steps", "reason"),
    [
        ({"prefect_reads": None}, [], "isn't shown to run"),
        ({"prefect_reads": "older", "fails": [RESTART]}, [RESTART], "isn't shown to run"),
        ({"prefect_reads": "older", "restart": "changes nothing"}, [RESTART], "isn't shown to run"),
        ({"fails": [READY]}, [READY], "didn't become ready"),
        ({"prefect_reads": "older", "fails": [READY]}, [RESTART, READY], "didn't become ready"),
        ({"fails": [INFRASTRUCTURE]}, [], "didn't all become healthy"),
    ],
    ids=[
        "the check can't be read",
        "an older check, and the restart fails",
        "an older check, still there after a restart",
        "Prefect isn't ready",
        "Prefect isn't ready after its restart",
        "the infrastructure doesn't start",
    ],
)
def test_a_deploy_that_cant_show_the_check_stops_before_anything_that_calls_prefect(
    tmp_path, box, steps, reason
):
    """Everything it did is compared, so a caller started, an image built or a database backed up
    after the failure is caught, whatever the script calls it."""
    done = deploy(tmp_path, **box)

    assert done.changes == [CREDENTIALS, INFRASTRUCTURE, *steps, RECORD_CHECK]
    assert done.returncode == 1
    assert reason in done.said
    assert "Deploy STOPPED at step 2" in done.said
    assert "Rebuild and deploy complete!" not in done.said


@pytest.mark.parametrize(
    "record",
    ["dep_1 describes what runs", "dep_1 does not describe what runs: redis runs another image"],
    ids=["the latest record holds", "step 2 changed an image"],
)
def test_a_stopped_deploy_writes_no_record_and_says_whether_the_latest_one_holds(tmp_path, record):
    """A new cycle references the latest record (#1720), so one that is wrong is named where the
    operator reads why the deploy stopped, whatever the check itself exits with."""
    done = deploy(tmp_path, prefect_reads=None, record=record)

    assert [c for c in done.calls if c.startswith("record_deploy.sh")] == [RECORD_CHECK]
    assert f"   {record}\n" in done.said
    assert "a line of compose's own" not in done.said
    assert done.returncode == 1


@pytest.mark.parametrize(
    ("down", "shown", "hidden"),
    [
        ("prefect-server", "the last line of prefect-server", "the last line of postgres"),
        ("redis", ">>> 'requirepass (not shown)", "two words"),
    ],
)
def test_a_stop_shows_the_last_lines_of_the_service_that_is_down_and_no_password(
    tmp_path, down, shown, hidden
):
    """Redis prints the configuration line it can't read, which holds its password, and the deploy
    copies its output into ``rebuild_deploy.log``."""
    done = deploy(tmp_path, fails=[INFRASTRUCTURE], states={down: "restarting unhealthy"})

    assert f"{down}: restarting unhealthy" in done.said
    assert shown in done.said
    assert hidden not in done.said
    assert "Deploy STOPPED at step 2" in done.said, "it ended at the service that is down"
