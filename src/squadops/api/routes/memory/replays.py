"""``/api/v1/projects/{project_id}/replays`` — a lesson's replay check, run by the runtime
(SIP-0110 §0.11, §5av, §5aw; #3205, the 2.10 plan's item 9).

- **start** (``memory:replay``): the cases by envelope id, the lessons by revision id, a held
  rubric and the generations. It answers at once with the replay's id and the manifest it was
  frozen with; the replay runs on the agents of its cases' roles.
- **read** (``memory:replay``): a replay's state and, once it has ended, its records.

A replay writes no lesson and promotes none. Beside the lessons it tests, since a replay belongs
to a project as a lesson does.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request

from squadops.api.errors import http_error
from squadops.api.memory_schemas import ReplayResponse, ReplayStartRequest, ReplaySummaryResponse
from squadops.api.middleware.auth import require_scopes
from squadops.api.runtime.deps import get_memory_store, get_replay_runner
from squadops.auth.models import Identity, Scope
from squadops.memory.replay_plan import ReplayPlanRefused, ReplayRequest
from squadops.memory.replay_runs import ReplayRun

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["memory"])
logger = logging.getLogger(__name__)


def _store(request: Request):
    store = get_memory_store(request)
    if store is None:
        raise http_error(
            503, "MEMORY_STORE_UNAVAILABLE", "Cross-Cycle Memory's store is not configured"
        )
    return store


def _replay(run: ReplayRun) -> ReplayResponse:
    return ReplayResponse.model_validate(run.to_dict())


@router.post("/replays", status_code=201)
async def start_replay(
    request: Request,
    project_id: str,
    body: ReplayStartRequest,
    identity: Identity | None = Depends(require_scopes(Scope.MEMORY_REPLAY)),
) -> ReplayResponse:
    """Plan the replay from the stores, record it as running and begin it. A request that
    can't be planned is refused with every defect, and nothing is recorded or sent."""
    if identity is None:
        raise http_error(401, "UNAUTHENTICATED", "a replay's record names who asked for it")
    runner = get_replay_runner(request)
    if runner is None:
        raise http_error(503, "REPLAYS_UNAVAILABLE", "this runtime runs no replays")
    asked = ReplayRequest(
        experiment_id=body.experiment_id,
        envelope_ids=tuple(body.envelope_ids),
        revision_ids=tuple(body.revision_ids),
        rubric=body.rubric,
        generations=body.generations,
        seed=body.seed,
    )
    try:
        run = await runner.start(project_id, identity.user_id, asked)
    except ReplayPlanRefused as refused:
        raise http_error(
            422, "VALIDATION_ERROR", str(refused), {"errors": list(refused.errors)}
        ) from refused
    return _replay(run)


@router.get("/replays")
async def list_replays(
    request: Request,
    project_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.MEMORY_REPLAY)),
) -> list[ReplaySummaryResponse]:
    """The project's replays, oldest first, each without its manifest or records."""
    return [
        ReplaySummaryResponse(
            replay_id=run.replay_id,
            experiment_id=str(run.manifest.get("experiment_id") or ""),
            requested_by=run.requested_by,
            requested_at=run.requested_at.isoformat(),
            state=run.state.value,
            settled_at=run.settled_at.isoformat() if run.settled_at else None,
            reason=run.reason,
        )
        for run in await _store(request).list_replays(project_id)
    ]


@router.get("/replays/{replay_id}")
async def get_replay(
    request: Request,
    project_id: str,
    replay_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.MEMORY_REPLAY)),
) -> ReplayResponse:
    """One replay: its manifest, its state and its records. Another project's replay is not
    found here."""
    run = await _store(request).get_replay(replay_id)
    if run is None or run.project_id != project_id:
        raise http_error(404, "NOT_FOUND", f"no replay {replay_id} in {project_id}")
    return _replay(run)
