"""A deploy is complete only when everything it rebuilt is healthy at its end (#3653).

What bugs would these catch?
- a rebuilt runtime API or console that never became healthy, under "Rebuild and deploy complete!" and
  exit 0: it was started and never read, and a failure before the rebuild was set back to 0;
- a service that passed its first health check and crashed after it, healthy again by the end or not;
- the console blamed when it is the runtime API that is down;
- a deploy failed for a service it didn't rebuild, or for one its rebuild repaired;
- a password in an address, copied from a service's log into the deploy's.

The real script runs, in a box of its own (``deploy_in_a_box``).
"""

from __future__ import annotations

import pytest

from tests.unit.scripts.deploy_in_a_box import deploy

#: How the deploy starts each service on its new image.
STARTS = {
    "runtime-api": "docker compose up -d --wait --no-deps runtime-api",
    "squadops-console": "docker compose up -d --wait --no-deps squadops-console",
    "max": "docker compose up -d --wait max",
    "sandbox-service": "docker compose --profile sandbox up -d --wait sandbox-service",
}
COMPLETE = "Rebuild and deploy complete!"
UNHEALTHY = "Crashed or unhealthy by the end of this deploy (#3653):"


@pytest.mark.parametrize("service", STARTS)
@pytest.mark.parametrize(
    ("passes_its_wait", "state", "crashes", "shown"),
    [
        (False, "running unhealthy", False, "the last line of"),
        (True, "restarting ", False, "the last line of"),
        (True, "", False, "the last line of"),
        (True, "running healthy", True, "why"),
    ],
    ids=["never healthy", "down by the end", "stopped by the end", "crashed, and healthy again"],
)
def test_a_deploy_fails_when_what_it_started_crashed_or_isnt_healthy_at_its_end(
    tmp_path, service, passes_its_wait, state, crashes, shown
):
    """It goes on to the rest and records what runs, as it does after a failed build (#370)."""
    done = deploy(
        tmp_path,
        fails=[] if passes_its_wait else [STARTS[service]],
        states={service: state},
        crashes=[service] if crashes else [],
        sandbox=True,
    )

    assert done.returncode == 1
    assert COMPLETE not in done.said
    assert f"{UNHEALTHY} {service}\n" in done.said.replace("\x1b[0m", "")
    restarted = ", and it restarted after this deploy started it" if crashes else ""
    assert f"   {service}: {state.strip() or 'not running'}{restarted}\n" in done.said
    assert f"      {shown} {service}" in done.said
    assert set(STARTS.values()) <= set(done.calls)
    assert done.changes[-1] == "record_deploy.sh rebuild_and_deploy.sh all"


def test_a_deploy_whose_services_are_all_healthy_is_complete(tmp_path):
    """The control. Each service it started is read, and shown."""
    done = deploy(tmp_path, sandbox=True)

    assert done.returncode == 0, done.said
    assert COMPLETE in done.said
    assert UNHEALTHY not in done.said
    shown = done.said[done.said.index("What this deploy started:") :].splitlines()[1:6]
    assert shown == [
        f"   {service}: running healthy"
        for service in ("runtime-api", "squadops-console", "max", "neo", "sandbox-service")
    ]


@pytest.mark.parametrize("service", ["runtime-api", "squadops-console"])
def test_a_service_its_rebuild_repairs_doesnt_fail_the_deploy(tmp_path, service):
    done = deploy(tmp_path, fails=[f"docker compose up -d --wait {service}"])

    assert "isn't healthy before its rebuild" in done.said
    assert done.returncode == 0, done.said
    assert COMPLETE in done.said


def test_an_unhealthy_runtime_api_isnt_reported_as_the_consoles(tmp_path):
    """A wait covers what a service depends on, and the console depends on the runtime API."""
    done = deploy(
        tmp_path, fails=[STARTS["runtime-api"]], states={"runtime-api": "running unhealthy"}
    )

    assert "runtime-api didn't become healthy on its new image" in done.said
    assert "squadops-console rebuilt and healthy" in done.said
    assert f"{UNHEALTHY} runtime-api\n" in done.said.replace("\x1b[0m", "")


@pytest.mark.parametrize(
    ("targets", "down"),
    [(["console"], "max"), (["agents", "max"], "neo"), (["runtime-api"], "squadops-console")],
)
def test_a_deploy_answers_only_for_what_it_rebuilt(tmp_path, targets, down):
    done = deploy(tmp_path, *targets, states={down: "running unhealthy"})

    assert done.returncode == 0, done.said
    assert COMPLETE in done.said


@pytest.mark.parametrize(
    ("service", "build", "says"),
    [
        ("runtime-api", "runtime-api", "runtime-api build failed"),
        (
            "squadops-console",
            "--build-arg SOURCE_HASH=abc1234 squadops-console",
            "Console build failed",
        ),
    ],
)
def test_a_failed_build_fails_the_deploy_while_the_old_image_runs_on(
    tmp_path, service, build, says
):
    """The service it couldn't rebuild is healthy, on the image it had."""
    done = deploy(tmp_path, fails=[f"docker compose build {build}"])

    assert done.returncode == 1
    assert says in done.said
    assert COMPLETE not in done.said
    assert UNHEALTHY not in done.said
    assert STARTS[service] not in done.calls


def test_the_log_lines_it_shows_hold_no_password(tmp_path):
    """A service can print an address it can't use, whole or cut short, and the deploy copies its
    output into ``rebuild_deploy.log``."""
    done = deploy(tmp_path, states={"runtime-api": "restarting "})

    assert (
        "input_value='(not shown)@redis:6379/0', and {'auth': (not shown)@redis:6379/0'}"
        in done.said
    )
    assert "a-whole-one" not in done.said and "ts-end" not in done.said
