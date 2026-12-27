"""Host systemd units: what they may remove, that they render, and that they run (#1465, #2288).

These guard two things a code review cannot reliably catch by eye, on files that run
UNATTENDED AS ROOT'S NEIGHBOUR on a box holding the only copy of the evidence base.

Bug classes guarded:

- **a reclaim script growing a flag that destroys data.** `docker system prune -a` evicts
  every tagged image (the agents, runtime-api, the pinned sandbox env) and
  `docker volume prune` removes the volume `squadops-postgres` keeps its data in — which
  is how a database is lost on a box whose backups were installed the same day. Both are
  one word away from what the script legitimately does, and both would look like a
  reasonable "reclaim more" edit in a diff;
- **a unit template that cannot render.** The installer substitutes exactly `__USER__` and
  `__REPO_ROOT__` and refuses anything with a `__` left; a template introducing a third
  placeholder installs nothing and is only discovered by a human running it with sudo;
- **a unit that never runs.** A scheduled unit needs its timer, and a long-running one (the memory
  watchdog) must be wanted at boot and restarted when it stops, or it reads as protection it is not.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit]

_REPO = Path(__file__).resolve().parents[3]
_SYSTEMD = _REPO / "infra" / "systemd"
_PRUNE = _REPO / "scripts" / "dev" / "ops" / "prune_docker.sh"
_INSTALLER = _REPO / "scripts" / "dev" / "ops" / "install_host_unit.sh"

#: What the installer's sed actually replaces. A template may use these and nothing else.
SUBSTITUTED = ("__USER__", "__REPO_ROOT__")


def _units() -> list[Path]:
    return sorted(_SYSTEMD.glob("*.service"))


def _timers() -> list[Path]:
    return sorted(_SYSTEMD.glob("*.timer"))


def _executable_lines(path: Path) -> str:
    """The script with comments and blank lines stripped.

    Scanning the raw file would fail on the script's own documentation — prune_docker.sh
    explains at length that it never uses ``-a`` or ``volume prune``, and a test that reads
    those sentences as usage pressures the next author to DELETE the explanation to get
    green. The guard is about what runs, so it reads what runs.
    """
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        out.append(line.split(" #", 1)[0])
    return "\n".join(out)


def test_there_are_units_to_check():
    """A glob that matched nothing would make every test below vacuously pass."""
    assert _units(), f"no *.service templates under {_SYSTEMD}"


@pytest.mark.parametrize(
    "forbidden",
    ["system prune", "volume prune", "prune -a", "prune --all", "-a --volumes", "--volumes"],
)
def test_the_reclaim_script_never_grows_a_destructive_flag(forbidden):
    """`-a` takes the tagged images; `--volumes` takes the database. Neither is a bigger
    version of what this script does — they are different operations that happen to live
    under the same verb, and on this box one of them is unrecoverable."""
    assert forbidden not in _executable_lines(_PRUNE), (
        f"prune_docker.sh contains {forbidden!r} — it may remove dangling images and capped "
        "build cache, never tagged images, containers or volumes"
    )


def test_the_reclaim_script_caps_the_cache_rather_than_emptying_it():
    """A bare `builder prune -f` empties the cache, making the next build cold for no disk
    the cap does not already free. The cap is the whole difference between a weekly reclaim
    and a weekly penalty."""
    body = _executable_lines(_PRUNE)

    assert "--max-used-space" in body
    assert not re.search(r"builder prune -f\s*(?:>|$|\n)", body), (
        "an uncapped `builder prune -f` empties the whole cache"
    )


@pytest.mark.parametrize("unit", _units(), ids=lambda p: p.name)
def test_every_unit_template_uses_only_placeholders_the_installer_substitutes(unit):
    """The installer refuses any `__` it did not replace, so an unknown placeholder is not a
    wrong path — it is a unit that never installs, discovered by a human running sudo."""
    found = set(re.findall(r"__[A-Z_]+__", unit.read_text(encoding="utf-8")))

    assert found <= set(SUBSTITUTED), (
        f"{unit.name} uses {sorted(found - set(SUBSTITUTED))}, which "
        f"{_INSTALLER.name} does not substitute — it would refuse to install this unit"
    )


def _long_running() -> list[Path]:
    return [u for u in _units() if not u.with_suffix(".timer").exists()]


def test_the_long_running_units_are_these():
    """The list below is the units with no timer; an empty one would pass vacuously."""
    assert [u.name for u in _long_running()] == [
        "squadops-campaign-logs.service",
        "squadops-deployer.service",
        "squadops-memory-watchdog.service",
    ]


def test_the_deploy_services_unit_starts_what_its_settings_example_configures(monkeypatch):
    """Bugs caught: a setting renamed in the schema and not on the page a person installs from; an
    entrypoint moved from under the unit; or a service that could change the deploy, listening to
    the network."""
    from squadops.deploy.main import deploy_config_from_env

    for line in (_SYSTEMD / "deployer.env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            monkeypatch.setenv(*line.split("=", 1))
    config = deploy_config_from_env()
    assert config.clone_dir != config.deploy_dir
    assert not config.state_dir.is_relative_to(config.deploy_dir)

    unit = _executable_lines(_SYSTEMD / "squadops-deployer.service")
    assert "uvicorn --factory squadops.deploy.main:build_app --host 127.0.0.1 " in unit
    assert "EnvironmentFile=__REPO_ROOT__/.env.deployer" in unit


def test_stopping_the_deploy_service_never_signals_its_step_first():
    """Bug caught (#3863): under ``control-group`` systemd signals the step's script with the service,
    which then writes the dead script down as a failed deploy. The record has to stay unfinished, so
    that the next start reads it as interrupted (SIP-0119 §3.6). ``process`` and ``none`` would
    leave the script deploying with nobody writing down what it does."""
    unit = _executable_lines(_SYSTEMD / "squadops-deployer.service")

    assert re.findall(r"^\s*KillMode=(\S+)", unit, re.M) == ["mixed"]


def test_the_log_archives_unit_can_write_its_own_directory_and_nothing_else():
    """It runs as the deploy's account, beside every checkout and key that account holds, and all it
    does is copy logs (#3536). Bug caught: an edit that gives it the run of the disk."""
    body = _SYSTEMD.joinpath("squadops-campaign-logs.service").read_text(encoding="utf-8")

    assert re.findall(r"^(ProtectSystem|ReadWritePaths|NoNewPrivileges)=(.*)$", body, re.M) == [
        ("NoNewPrivileges", "yes"),
        ("ProtectSystem", "strict"),
        ("ReadWritePaths", "__REPO_ROOT__/var/campaign_logs"),
    ]


@pytest.mark.parametrize("unit", _long_running(), ids=lambda p: p.name)
def test_a_service_without_a_timer_runs_always(unit):
    """A .service with no .timer never fires, unless it is wanted at boot and restarted
    whenever it stops. The failure mode is silence, which is the one nobody notices: a watchdog
    that died at the last reboot reads as installed."""
    body = unit.read_text(encoding="utf-8")

    assert re.search(r"^WantedBy=multi-user\.target$", body, re.MULTILINE), (
        f"{unit.name} has no .timer and is not wanted at boot"
    )
    assert re.search(r"^Restart=always$", body, re.MULTILINE), (
        f"{unit.name} has no .timer and is not restarted when it stops"
    )


def test_every_timer_has_its_service():
    """A timer activates the service of its name; one without it fires into nothing."""
    orphans = [t.name for t in _timers() if not t.with_suffix(".service").exists()]
    assert not orphans, f"timers with no .service: {orphans}"


@pytest.mark.parametrize("timer", _timers(), ids=lambda p: p.name)
def test_every_timer_survives_a_missed_window(timer):
    """The Spark has hard-halted five times. Without Persistent=true a timer whose window
    passed while the box was down simply skips that run, silently."""
    assert "Persistent=true" in timer.read_text(encoding="utf-8"), (
        f"{timer.name} would skip a missed window"
    )


def test_the_scheduled_timers_do_not_fire_at_the_same_minute():
    """Two unattended jobs at one OnCalendar compete for the box, and the pairing that
    matters is the reclaim slowing the backup — the one job whose failure costs evidence."""
    times = {}
    for timer in _timers():
        body = timer.read_text(encoding="utf-8")
        for match in re.findall(r"^OnCalendar=(.+)$", body, re.MULTILINE):
            times.setdefault(match.strip(), []).append(timer.stem)

    collisions = {when: names for when, names in times.items() if len(names) > 1}
    assert not collisions, f"timers share an OnCalendar: {collisions}"


@pytest.mark.parametrize("code", [0, 3], ids=["running", "stopped"])
def test_a_units_last_runs_are_shown_whatever_its_status_says(tmp_path, code):
    """Bug caught (#3734): `--status` ended before the last runs when the status was longer than the
    twelve lines it shows, and for every unit that had stopped, which is when they are wanted."""
    for name, says in {
        "systemctl": f'for n in $(seq 1 5000); do echo "status $n"; done; exit {code}',
        "journalctl": "echo 'the last run'",
    }.items():
        (tmp_path / name).write_text(f"#!/usr/bin/env bash\n{says}\n")
        (tmp_path / name).chmod(0o755)

    shown = subprocess.run(
        ["bash", str(_INSTALLER), "squadops-memory-watchdog", "--status"],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        check=True,
    ).stdout.splitlines()

    assert shown[11:] == ["status 12", "--- last runs ---", "the last run"]
