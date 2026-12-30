"""Every enabled roster id the runtime would dispatch is set by one of the compose files (#3897).

SIP-0075 reads the roster the deploy carries: a squad profile's enabled members must come from the
ids the compose files actually set in ``SQUADOPS__AGENT__ID``. The roster is a declaration, not a
heartbeat — and a declaration that names an agent no compose file deploys is a gap the runtime
notices only when a dispatch for it fails. So the check stands at commit time: parse every
``docker-compose*.yml`` at the repo root — the overlays use compose merge tags (``!override``), so a
plain ``yaml.safe_load`` stops where this must not — and hold the roster to what they deploy.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from squadops.cycles.deployed_roster import read_enabled_agent_ids
from tests.unit.config.compose_yaml import compose_services

REPO_ROOT = Path(__file__).resolve().parents[3]
ROSTER = REPO_ROOT / "agents" / "instances" / "instances.yaml"

pytestmark = [pytest.mark.domain_contracts]


def deployed_agent_ids(directory: Path = REPO_ROOT) -> dict[str, frozenset[str]]:
    """The ``SQUADOPS__AGENT__ID`` values of the services each compose file in *directory* declares.

    Every ``docker-compose*.yml`` in the directory is read — overlays too — and a commented-out
    service is absent from the parsed document, so it never counts as a deployment; an overlay
    that names no id contributes an empty set, which is what "this file deploys no agent" says.
    """
    by_file: dict[str, frozenset[str]] = {}
    for path in sorted(directory.glob("docker-compose*.yml")):
        ids: set[str] = set()
        for spec in compose_services(path).values():
            environment = spec.get("environment") or {}
            if isinstance(environment, dict):
                value = environment.get("SQUADOPS__AGENT__ID")
            else:
                value = next(
                    (
                        line.partition("=")[2]
                        for line in environment
                        if isinstance(line, str) and line.startswith("SQUADOPS__AGENT__ID=")
                    ),
                    None,
                )
            if isinstance(value, str) and value:
                ids.add(value)
        by_file[path.name] = frozenset(ids)
    return by_file


def undeployed_enabled(enabled: frozenset[str], by_file: dict[str, frozenset[str]]) -> list[str]:
    """The enabled ids no supported compose file deploys, named — the guard's failure says these."""
    return sorted(id for id in enabled if not any(id in ids for ids in by_file.values()))


def test_a_commented_out_service_is_not_a_deployment(tmp_path: Path):
    """The shape of the guard: every file is read, but a commented-out service counts for
    nothing — the failure names every enabled id it leaves behind, one for each."""
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n"
        "  live:\n"
        "    image: squadops\n"
        "    environment:\n"
        "      SQUADOPS__AGENT__ID: max\n"
        "  # retired:\n"
        "  #   image: squadops\n"
        "  #   environment:\n"
        "  #     SQUADOPS__AGENT__ID: quark\n"
    )
    enabled = frozenset({"max", "quark"})

    by_file = deployed_agent_ids(tmp_path)

    assert by_file == {"docker-compose.yml": frozenset({"max"})}
    assert undeployed_enabled(enabled, by_file) == ["quark"]


def test_a_padded_id_counts_only_as_written(tmp_path: Path):
    """#3932 review: the runtime takes ``SQUADOPS__AGENT__ID`` as written and matches the roster by
    exact equality, so a service that declares ``" max "`` does not deploy ``max`` — the guard
    counts the value exactly, without trimming, and the failure names what is missing."""
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n"
        "  padded_mapping:\n"
        "    image: squadops\n"
        "    environment:\n"
        '      SQUADOPS__AGENT__ID: " max "\n'
        "  padded_list:\n"
        "    image: squadops\n"
        "    environment:\n"
        '      - "SQUADOPS__AGENT__ID= nat "\n'
    )

    by_file = deployed_agent_ids(tmp_path)

    assert by_file == {"docker-compose.yml": frozenset({" max ", " nat "})}
    assert undeployed_enabled(frozenset({"max", "nat"}), by_file) == ["max", "nat"]


def test_an_id_only_some_files_deploy_is_deployed():
    """A deployment in any supported file counts: overlays switch clients, not agents, so most
    set the id in one file only."""
    by_file = {
        "docker-compose.yml": frozenset({"max", "joi"}),
        "docker-compose.tensorfold.yml": frozenset(),
    }
    enabled = frozenset({"max", "joi"})

    assert undeployed_enabled(enabled, by_file) == []


def test_the_shipped_roster_enables_only_ids_a_compose_file_deploys():
    """#3897: the entries nothing deploys stop being enabled, and the guard fails with the name of
    each enabled id no file deploys."""
    by_file = deployed_agent_ids()
    assert by_file, "no docker-compose*.yml at the repo root — the guard has nothing to hold"
    assert any(by_file.values()), (
        "no compose file sets SQUADOPS__AGENT__ID — nothing deploys an agent"
    )

    enabled = read_enabled_agent_ids(ROSTER)
    undeployed = undeployed_enabled(enabled, by_file)

    assert not undeployed, (
        "enabled roster ids no docker-compose*.yml deploys — set them enabled: false, or add a "
        "service: " + ", ".join(undeployed)
    )
