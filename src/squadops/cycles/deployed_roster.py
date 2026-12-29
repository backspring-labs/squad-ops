"""The deployed-agent roster a squad profile's enabled members must come from (SIP-0075 AC-10).

The roster is the enabled set of ``config.agent.instances_file`` as the deployed revision
carries it: a declaration of what is deployed, not a heartbeat reading. The reading is strict.
A file that can't be read, or doesn't say exactly which agents are enabled, raises; it never
becomes an empty or default roster (#3693).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from squadops.cycles.models import DeployedRosterError


def read_enabled_agent_ids(instances_file: Path) -> frozenset[str]:
    """The ids of the agents the instances file declares enabled.

    Raises:
        DeployedRosterError: the file is missing or unreadable, isn't YAML, or has an entry
            that doesn't name its ``id`` and say ``enabled: true`` or ``false``, or names an
            ``id`` a second time.
    """

    def refuse(problem: str) -> DeployedRosterError:
        return DeployedRosterError(f"the deployed-agent roster {instances_file} {problem}")

    try:
        document = yaml.safe_load(instances_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise refuse(f"can't be read: {type(exc).__name__}") from exc
    except yaml.YAMLError as exc:
        raise refuse("is not valid YAML") from exc

    instances = document.get("instances") if isinstance(document, dict) else None
    if not isinstance(instances, list):
        raise refuse("has no 'instances' list")

    enabled_by_id: dict[str, bool] = {}
    for position, entry in enumerate(instances, start=1):
        agent_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise refuse(f"has no 'id' in entry {position}")
        if not isinstance(entry.get("enabled"), bool):
            raise refuse(f"does not say 'enabled: true' or 'false' for {agent_id!r}")
        if agent_id in enabled_by_id:
            raise refuse(f"declares {agent_id!r} twice")
        enabled_by_id[agent_id] = entry["enabled"]

    return frozenset(agent_id for agent_id, enabled in enabled_by_id.items() if enabled)
