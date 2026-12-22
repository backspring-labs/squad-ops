"""A deploy stops at step 2 unless Prefect is shown to run the checkout's credential check (#3642).

What bugs would these catch?
- the runtime API, the console and the agents started after the check failed, or after Prefect didn't
  become ready: the script set a flag and went on, and failed only at its end (the outside review of
  #3650, 2026-12-22);
- a stopped deploy recorded: this checkout doesn't run, and a service that is down would be left out;
- a stop that doesn't say why, or that copies the password out of Redis's own log.

The real script and the real file check run here, in a checkout of their own, against a ``docker``
that writes down what it is asked and answers as the box would. The box's Docker is never reached.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[3]
CHECK = "infra/prefect/require_credential.py"
REAL = (
    "scripts/dev/ops/rebuild_and_deploy.sh",
    "scripts/dev/ops/mounted_file.py",
    "scripts/dev/ops/secrets.sh",
    CHECK,
    "console/Caddyfile",
)
#: The deploy's other steps. Each only writes down that it ran.
STAND_INS = (
    "scripts/dev/ops/deploy_credentials.py",
    "scripts/dev/ops/keycloak_realm_sync.py",
    "scripts/dev/ops/backup_db.sh",
    "scripts/dev/ops/ensure_test_database.sh",
    "scripts/dev/gen_console_env.sh",
    "scripts/dev/build_agent.py",
)
RECORD = """#!/usr/bin/env bash
echo "record_deploy.sh $*" >> "$BOX/calls"
if [ "$1" = --check ]; then printf '%s\\n' "a line of compose's own" "$RECORD" ""; fi
[ "$1" != --check ] || [ "$RECORD" = "dep_1 describes what runs" ]
"""
DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$BOX/calls"
case "$*" in
  "inspect "*) exit 1 ;;
  "compose config --services")
    printf '%s\\n' postgres rabbitmq redis prefect-server squadops-keycloak runtime-api squadops-console max neo ;;
  "compose config --format json")
    echo '{"services": {"redis": {}, "max": {"build": {"dockerfile": "agents/Dockerfile"}},
           "neo": {"build": {"dockerfile": "agents/Dockerfile"}}}}' ;;
  "exec squadops-prefect-server cat "*) cat "$BOX/prefect-reads" ;;
  "exec squadops-caddy cat "*) cat "$BOX/checkout/console/Caddyfile" ;;
  "restart squadops-prefect-server")
    [ "$RESTART" != remounts ] || cp "$BOX/checkout/infra/prefect/require_credential.py" "$BOX/prefect-reads"
    [ "$RESTART" != fails ] ;;
  "compose up -d --wait rabbitmq postgres redis prefect-server") [ "$FAILS" != infrastructure ] ;;
  "compose up -d --wait prefect-server") [ "$FAILS" != readiness ] ;;
  "compose ps --all "*) [ "${!#}" = "$DOWN" ] && echo "restarting unhealthy" || echo "running healthy" ;;
  "compose logs "*"redis") echo ">>> 'requirepass two words'" ;;
  "compose logs "*) echo "the last line of ${!#}" ;;
esac
"""

CREDENTIALS = "deploy_credentials.py ensure"
INFRASTRUCTURE = "docker compose up -d --wait rabbitmq postgres redis prefect-server"
RESTART = "docker restart squadops-prefect-server"
READY = "docker compose up -d --wait prefect-server"
RECORD_CHECK = "record_deploy.sh --check"
#: What asks and changes nothing.
READS = (
    "docker inspect",
    "docker exec",
    "docker compose config",
    "docker compose ps",
    "docker compose logs",
)


class Deploy(NamedTuple):
    returncode: int
    said: str
    calls: list[str]

    @property
    def changes(self) -> list[str]:
        """Everything the deploy did, in order, but its reads."""
        return [call for call in self.calls if not call.startswith(READS)]

    def first(self, call: str) -> int:
        return next(i for i, made in enumerate(self.calls) if made.startswith(call))


def _program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _deploy(
    box: Path,
    *,
    prefect_reads: str | None = "the checkout's",
    restart: str = "remounts",
    fails: str = "",
    down: str = "",
    record: str = "dep_1 describes what runs",
) -> Deploy:
    """``rebuild_and_deploy.sh all``. ``prefect_reads`` is the check the running server has: the
    checkout's, an older one, or None when it can't be read."""
    checkout = box / "checkout"
    for name in REAL:
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, checkout / name)
    for name in STAND_INS:
        said = Path(name).name
        python = f'import os, sys\nopen(os.environ["BOX"] + "/calls", "a").write("{said} " + " ".join(sys.argv[1:]) + "\\n")\n'
        shell = f'#!/usr/bin/env bash\necho "{said} $*" >> "$BOX/calls"\n'
        _program(checkout / name, python if name.endswith(".py") else shell)
    _program(checkout / "scripts/dev/ops/source_hash.sh", "#!/usr/bin/env bash\necho abc1234\n")
    _program(checkout / "scripts/dev/ops/record_deploy.sh", RECORD)
    _program(box / "bin/docker", DOCKER)
    _program(box / "bin/curl", "#!/usr/bin/env bash\nexit 0\n")
    if prefect_reads is not None:
        held = (ROOT / CHECK).read_text() if prefect_reads == "the checkout's" else prefect_reads
        (box / "prefect-reads").write_text(held)
    done = subprocess.run(
        ["bash", str(checkout / REAL[0]), "all"],
        env={
            **os.environ,
            "PATH": f"{box / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "BOX": str(box),
            "RESTART": restart,
            "FAILS": fails,
            "DOWN": down,
            "RECORD": record,
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    calls = [line.strip() for line in (box / "calls").read_text().splitlines()]
    return Deploy(done.returncode, done.stdout + done.stderr, calls)


@pytest.mark.parametrize(
    ("prefect_reads", "restarts"),
    [("the checkout's", False), ("an older check", True)],
    ids=["the checkout's check", "an older one that a restart replaces"],
)
def test_a_deploy_goes_on_once_prefect_runs_the_check_and_is_ready(
    tmp_path, prefect_reads, restarts
):
    """The control. Without it, a script that died early would pass every test below."""
    deploy = _deploy(tmp_path, prefect_reads=prefect_reads)

    assert deploy.returncode == 0, deploy.said
    assert (RESTART in deploy.calls) is restarts
    shown = deploy.first(
        "docker exec squadops-prefect-server cat /opt/squadops/require_credential.py"
    )
    callers = [
        deploy.first(f"docker compose up -d --wait {name}")
        for name in ("runtime-api", "squadops-console", "max", "neo")
    ]
    assert deploy.first(INFRASTRUCTURE) < shown < deploy.first(READY) < min(callers)
    assert deploy.changes[-1] == "record_deploy.sh rebuild_and_deploy.sh all"
    assert RECORD_CHECK not in deploy.calls


@pytest.mark.parametrize(
    ("box", "steps", "reason"),
    [
        ({"prefect_reads": None}, [], "isn't shown to run"),
        ({"prefect_reads": "older", "restart": "fails"}, [RESTART], "isn't shown to run"),
        ({"prefect_reads": "older", "restart": "changes nothing"}, [RESTART], "isn't shown to run"),
        ({"fails": "readiness"}, [READY], "didn't become ready"),
        ({"prefect_reads": "older", "fails": "readiness"}, [RESTART, READY], "didn't become ready"),
        ({"fails": "infrastructure"}, [], "didn't all become healthy"),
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
    deploy = _deploy(tmp_path, **box)

    assert deploy.changes == [CREDENTIALS, INFRASTRUCTURE, *steps, RECORD_CHECK]
    assert deploy.returncode == 1
    assert reason in deploy.said
    assert "Deploy STOPPED at step 2" in deploy.said
    assert "Rebuild and deploy complete!" not in deploy.said


@pytest.mark.parametrize(
    "record",
    ["dep_1 describes what runs", "dep_1 does not describe what runs: redis runs another image"],
    ids=["the latest record holds", "step 2 changed an image"],
)
def test_a_stopped_deploy_writes_no_record_and_says_whether_the_latest_one_holds(tmp_path, record):
    """A new cycle references the latest record (#1720), so one that is wrong is named where the
    operator reads why the deploy stopped, whatever the check itself exits with."""
    deploy = _deploy(tmp_path, prefect_reads=None, record=record)

    assert [c for c in deploy.calls if c.startswith("record_deploy.sh")] == [RECORD_CHECK]
    assert f"   {record}\n" in deploy.said
    assert "a line of compose's own" not in deploy.said
    assert deploy.returncode == 1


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
    deploy = _deploy(tmp_path, fails="infrastructure", down=down)

    assert f"{down}: restarting unhealthy" in deploy.said
    assert shown in deploy.said
    assert hidden not in deploy.said
