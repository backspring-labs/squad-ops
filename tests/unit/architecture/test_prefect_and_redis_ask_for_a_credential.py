"""Compose starts Prefect and Redis so that neither answers a caller with no credential (#3642).

Both answered anyone who reached them: the published port, the container's own address, and for
Prefect the console's ``/prefect/`` route. The commands here are run as the compose file has them,
over stand-ins for the images' programs, so what is tested is the command and not its wording.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.unit.architecture.test_services_mount_only_the_secrets_they_read import (
    ROOT,
    _environment,
    _services,
)
from tests.unit.config.compose_yaml import compose_services

pytestmark = [pytest.mark.domain_contracts]

SERVICES = _services()
MOUNTED = "/run/secrets/redis_password"
PASSWORD = "a-password-only-this-test-knows"


def _as_a_shell_reads_it(text: str, secret: Path) -> str:
    """Compose's own ``$$`` escape undone, and the mounted secret's path pointed at ``secret``."""
    assert MOUNTED in text
    return text.replace("$$", "$").replace(MOUNTED, str(secret))


def _run(argv: list[str], tmp_path: Path, name: str, program: str) -> subprocess.CompletedProcess:
    """``argv`` with ``name`` on the path being ``program`` in place of the image's own."""
    stand_in = tmp_path / name
    stand_in.write_text(f"#!/bin/sh\n{program}\n")
    stand_in.chmod(0o755)
    return subprocess.run(
        argv,
        env={"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=30,
    )


def _start_redis(tmp_path: Path, held: str | None) -> subprocess.CompletedProcess:
    secret = tmp_path / "secret"
    if held is not None:
        secret.write_text(held)
    shell, flags, script = SERVICES["redis"]["command"]
    return _run(
        [shell, flags, _as_a_shell_reads_it(script, secret)],
        tmp_path,
        "docker-entrypoint.sh",
        'echo "arguments: $*"; echo "configuration: $(cat)"; env | sed "s/^/environment: /"',
    )


@pytest.mark.parametrize("ending", ["", "\n"], ids=["as ensure writes it", "ends in a newline"])
def test_redis_is_given_its_password_where_no_other_account_reads_it(tmp_path, ending):
    """Bug caught: the password as an argument (``--requirepass``), which every account on the host
    can read, or one Redis never receives, which leaves it open."""
    said = _start_redis(tmp_path, PASSWORD + ending).stdout.splitlines()

    assert "arguments: redis-server -" in said
    assert f"configuration: requirepass {PASSWORD}" in said
    assert [line for line in said if PASSWORD in line] == [f"configuration: requirepass {PASSWORD}"]


@pytest.mark.parametrize("held", [None, "", "\n"], ids=["no file", "empty", "blank"])
def test_redis_doesnt_start_without_a_password(tmp_path, held):
    """Bug caught: ``requirepass`` with nothing after it, or an empty one, which is no password."""
    done = _start_redis(tmp_path, held)

    assert done.returncode != 0
    assert "arguments:" not in done.stdout


@pytest.mark.parametrize(
    ("answers", "healthy"),
    [("PONG", True), ("NOAUTH Authentication required.", False)],
    ids=["answered", "refused"],
)
def test_redis_is_healthy_only_when_it_answers_the_password(tmp_path, answers, healthy):
    """Bug caught: a check that reads ``redis-cli``'s exit code. It exits 0 on a refusal, so a
    Redis whose clients are all refused read as healthy."""
    secret = tmp_path / "secret"
    secret.write_text(PASSWORD)
    kind, check = SERVICES["redis"]["healthcheck"]["test"]
    program = f'[ "$REDISCLI_AUTH" = "{PASSWORD}" ] && echo "{answers}" || echo "WRONGPASS"'

    done = _run(["sh", "-c", _as_a_shell_reads_it(check, secret)], tmp_path, "redis-cli", program)

    assert kind == "CMD-SHELL"
    assert (done.returncode == 0) is healthy


def test_redis_is_published_on_the_box_itself_only():
    """Bug caught: ``6379:6379``, as its neighbours have it, which Docker publishes on every
    interface. Compose adds an overlay's ports to the base file's, so the overlays are read too."""
    ports = {
        path.name: (compose_services(path).get("redis") or {}).get("ports")
        for path in ROOT.glob("docker-compose*.yml")
    }

    assert ports.pop("docker-compose.yml") == ["127.0.0.1:6379:6379"]
    assert len(ports) >= 3
    assert {name: published for name, published in ports.items() if published} == {}


def test_prefect_is_served_behind_the_check_with_its_key_mounted():
    """Bug caught: the command put back to ``prefect server start``, which serves everyone, or a
    module or a key the container doesn't have."""
    prefect = SERVICES["prefect-server"]
    command = prefect["command"]
    module, _, factory = command[command.index("--factory") + 1].partition(":")
    folder = command[command.index("--app-dir") + 1]
    source = f"./infra/prefect/{module}.py"

    assert command[:3] == ["python", "-m", "uvicorn"]
    assert f"{source}:{folder}/{module}.py:ro" in prefect["volumes"]
    spec = importlib.util.spec_from_file_location(module, ROOT / source)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    assert callable(getattr(check, factory))
    assert [str(check.KEY_FILE)] == [f"/run/secrets/{name}" for name in prefect["secrets"]]


def _addresses_without_a_password(services: dict) -> set[str]:
    """The services holding a Redis address that carries no password."""
    return {
        name
        for name, service in services.items()
        for value in _environment(service).values()
        if value.startswith("redis://")
        and not re.match(r"redis://:(secret://redis_password|\$\{REDIS_PASSWORD:\?[^}]+\})@", value)
    }


def test_every_service_that_calls_redis_presents_the_password():
    """Bug caught: an agent added with a bare address. It can't read a task's delivery record, so
    it fails every redelivered task unrun, and only its log says why."""
    callers = {n for n, s in SERVICES.items() if "redis://" in " ".join(_environment(s).values())}

    assert {"runtime-api", "neo", "squadops-console"} <= callers
    assert _addresses_without_a_password(SERVICES) == set()
    bare = {"neo": {"environment": {"SQUADOPS__COMMS__REDIS__URL": "redis://redis:6379/0"}}}
    assert _addresses_without_a_password(bare) == {"neo"}


def test_every_service_that_calls_prefect_presents_the_key():
    """Bug caught: a service that loads the deploy's configuration without the key. Its reports to
    Prefect are refused, and a report is best-effort, so nothing fails: the page just stays empty."""
    callers = {
        name: _environment(service).get("SQUADOPS__PREFECT__API_KEY")
        for name, service in SERVICES.items()
        if _environment(service).get("SQUADOPS__SECRETS__PROVIDER") == "docker_secret"
    }

    assert len(callers) >= 9
    assert set(callers.values()) == {"secret://prefect_api_key"}
