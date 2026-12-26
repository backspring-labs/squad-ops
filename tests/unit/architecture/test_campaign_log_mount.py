"""What the runtime API may see of the host's logs: one directory, read-only (#3536).

The owner allowed a read-only mount of the Campaigns' logs, and neither the Docker socket nor the
host's own logs (2026-12-22). The archive script takes other work's lines and credentials out before
it writes there, so a wider mount would serve what it left out.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

_REPO = Path(__file__).resolve().parents[3]
_SOURCE, _TARGET = "./var/campaign_logs", "/app/data/campaign_logs"
#: Every file a deploy may add to the first (``COMPOSE_FILE``).
_COMPOSE = sorted(_REPO.glob("docker-compose*.yml"))
#: What holds a container's log on a host, or a Campaign's other records.
_WIDER = re.compile(
    r"docker\.sock|^/var/(?:log|lib/docker|run)\b|^\.?/?(?:\./)?var/?(?:$|campaigns\b)|^\.?/?$"
)


class _Loader(yaml.SafeLoader):
    """Compose's own tags (``!override``, ``!reset``) read as what they mark."""


def _marked(loader, _suffix, node):
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    return loader.construct_scalar(node)


_Loader.add_multi_constructor("!", _marked)


def _mounts() -> list[tuple[str, str, str]]:
    """``(file, service, mount as written)`` for every service of every compose file."""
    return [
        (path.name, name, mount if isinstance(mount, str) else yaml.safe_dump(mount))
        for path in _COMPOSE
        for name, service in (yaml.load(path.read_text(), _Loader).get("services") or {}).items()  # noqa: S506
        for mount in (service or {}).get("volumes") or []
    ]


def test_one_service_reads_the_archive_and_none_can_write_it():
    """Bug caught: the mount made writable, so a request that finds a way to write could plant what
    a reviewer reads; or an agent given it, which would read its own judge's evidence."""
    assert [m for m in _mounts() if "campaign_logs" in m[2]] == [
        ("docker-compose.yml", "runtime-api", f"{_SOURCE}:{_TARGET}:ro")
    ]


def test_the_runtime_reads_the_directory_that_is_mounted():
    compose = yaml.load((_REPO / "docker-compose.yml").read_text(), _Loader)  # noqa: S506
    environment = compose["services"]["runtime-api"]["environment"]

    assert environment["SQUADOPS__CYCLES__CAMPAIGN_LOGS_DIR"] == _TARGET


def test_the_runtime_api_mounts_no_wider_view_of_the_hosts_logs():
    """Bug caught: the socket or the host's log directory mounted "for the logs", either of which
    hands the runtime every container on the box."""
    wider = [m for m in _mounts() if m[1] == "runtime-api" and _WIDER.search(m[2].split(":")[0])]

    assert wider == []


@pytest.mark.parametrize(
    ("source", "wide"),
    [
        ("/var/run/docker.sock", True),
        ("/var/lib/docker/containers", True),
        ("/var/log", True),
        ("./var", True),
        ("./var/campaigns", True),
        (".", True),
        (_SOURCE, False),
        ("./data/artifacts", False),
    ],
)
def test_a_wider_mount_is_recognised(source, wide):
    """The guard above reads nothing today, so this is what shows that it can."""
    assert bool(_WIDER.search(source)) is wide


@pytest.mark.parametrize(
    "script", ["scripts/dev/ops/rebuild_and_deploy.sh", "scripts/bootstrap/lib/docker_setup.sh"]
)
def test_the_directory_is_there_before_compose_can_make_it_as_root(script):
    """Docker makes a missing mount's directory as root. Bug caught: a new machine's first start
    does, and the host's archive can never write to it."""
    lines = [
        line.split(" #")[0].strip()
        for line in (_REPO / script).read_text().splitlines()
        if not line.strip().startswith("#")
    ]
    made = lines.index("mkdir -p var/campaign_logs")
    starts_the_runtime = re.compile(
        r"^docker compose up -d$|docker compose up -d --wait runtime-api"
    )

    first = next(i for i, line in enumerate(lines) if starts_the_runtime.search(line))
    assert made < first
