"""Archiving and restoring a Project (SIP-0112 §B.6, FR-13, FR-14, FR-16; E.4.5, #2709).

**Archive** takes a READY Project out of new work: ``prepare_cycle`` refuses a Cycle on it, which a
Campaign's launch goes through too, and a Campaign isn't created on it. Its record, its
Development Configuration revisions, its baselines and its history stay. It is refused while work
is under way on it (the SIP: archiving "must not implicitly abort or erase an active Cycle"): a
Cycle not yet ended, or a Campaign started and not completed, between its Cycles included. The
caller sees what to end first.

**Restore** returns it to READY only through validation (FR-16): its source is reached at the base
ref, and the sandbox must be able to carry the tree. A source that can't be reached is reported
and nothing is written, so the Project stays archived. A commit the source moved to while it was
archived becomes its development baseline, as a re-validation's does (E.4.4).

Both are version-preconditioned (``expected_version``, the record's version the caller read) and
idempotent under a caller's key, and each is an event of the Project's history with its actor.
Both require ``admin:write``, the scope every Project administration act requires (FR-13's class
is the route and the event's actor; SIP-0112's amendment for E.4.5).
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from squadops.projects.models import SourceUnavailable

if TYPE_CHECKING:
    from collections.abc import Mapping

    from squadops.cycles.models import Project
    from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
    from squadops.ports.cycles.cycle_registry import CycleRegistryPort
    from squadops.ports.cycles.project_registry import ProjectRegistryPort
    from squadops.ports.projects.source_repository import SourceRepositoryPort

#: The Cycle states that are work under way: started or waiting, and not ended.
_CYCLE_UNDER_WAY = ("created", "active", "paused")
#: How many of each kind of work a refusal names.
_NAMED = 5


def request_hash(operation: str, project_id: str, **fields: object) -> str:
    """What an archive or a restore stood for, so a retry under its key replays and other content
    under the key is refused."""
    payload = json.dumps({"op": operation, "project_id": project_id, **fields}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


async def work_under_way(
    project_id: str, *, cycles: CycleRegistryPort, campaigns: CampaignRegistryPort
) -> list[str]:
    """The Project's Cycles not yet ended and its Campaigns started and not completed, by id."""
    # deferred (cycle): squadops.campaigns imports squadops.projects
    from squadops.campaigns.models import CampaignState

    # deferred (pair): squadops.cycles imports this package at load
    from squadops.cycles.models import CycleStatus

    found: list[str] = []
    for value in _CYCLE_UNDER_WAY:
        status = CycleStatus(value)
        found += [
            f"cycle {c.cycle_id} ({status.value})"
            for c in await cycles.list_cycles(project_id, status=status, limit=_NAMED)
        ]
    found += [
        f"campaign {c.campaign_id} ({c.state.value})"
        for c in await campaigns.list_campaigns(project_id)
        if c.state not in (CampaignState.DRAFT, CampaignState.COMPLETED)
    ]
    return found


async def archive_project(
    project_id: str,
    *,
    registry: ProjectRegistryPort,
    cycles: CycleRegistryPort,
    campaigns: CampaignRegistryPort,
    expected_version: int,
    actor: str,
    reason: str,
    idempotency_key: str,
) -> tuple[Project, bool]:
    """Archive the Project, or refuse naming the work under way on it."""
    # deferred (pair): squadops.cycles imports this package at load
    from squadops.cycles.models import ProjectHasActiveWorkError

    under_way = await work_under_way(project_id, cycles=cycles, campaigns=campaigns)
    if under_way:
        raise ProjectHasActiveWorkError(
            f"Project {project_id} has work under way, which archiving would neither end nor "
            f"keep from finishing: {', '.join(under_way[: _NAMED * 2])}. End it first."
        )
    return await registry.record_archive(
        project_id,
        expected_version=expected_version,
        actor=actor,
        reason=reason,
        idempotency_key=idempotency_key,
        request_hash=request_hash(
            "archive", project_id, expected_version=expected_version, reason=reason
        ),
    )


async def restore_project(
    project_id: str,
    *,
    registry: ProjectRegistryPort,
    repository: SourceRepositoryPort,
    expected_version: int,
    actor: str,
    idempotency_key: str,
    tokens: Mapping[str, str] | None = None,
) -> tuple[Project, bool]:
    """Validate the archived Project's source, then return it to READY at the commit reached.
    A source that can't be reached, or a tree the sandbox can't carry, raises
    ``SourceUnavailable`` and writes nothing: the Project stays archived."""
    # deferred (pair): squadops.cycles imports this package at load
    from squadops.cycles.models import ProjectStateConflictError

    project = await registry.get_project(project_id)
    if project.source is None:
        raise ProjectStateConflictError(
            f"Project {project_id} is a sample application in the image: it has no source to "
            "validate, and isn't archived or restored"
        )
    resolved = await repository.sync(
        project_id,
        project.source.repo_uri,
        project.source.base_ref,
        token=(tokens or {}).get(project_id),
    )
    gaps = (await repository.tree_at(project_id, resolved)).capability_gaps
    if gaps:
        raise SourceUnavailable(
            "capability gap: the sandbox cannot carry " + "; ".join(gaps), reason="capability_gap"
        )
    return await registry.record_restore(
        project_id,
        commit=resolved,
        expected_version=expected_version,
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=request_hash("restore", project_id, expected_version=expected_version),
    )
