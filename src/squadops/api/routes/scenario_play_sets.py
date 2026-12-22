"""``/api/v1/scenario-play-sets``: the held-out play sets an exercise is evaluated with (SIP-0113
§10ai; #3535).

- **register and read** (``scenarios:review``): a reviewer registers a Project's scenarios by
  digest. No scenario is sent here, and none is held.
- **approve, and rule on the exercise** (``scenarios:approve``, the owner alone): a set is approved
  for one Campaign, and stays protected until the owner has ruled.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.reviewing import admit_reviewer, scenario_store
from squadops.api.runtime.deps import get_campaign_registry, get_project_registry
from squadops.api.scenario_schemas import (
    PlaySetApprovalRequest,
    PlaySetApprovalResponse,
    PlaySetRequest,
    PlaySetResponse,
)
from squadops.auth.models import Identity, Scope
from squadops.ports.scenarios import ScenarioStorePort
from squadops.scenarios.play_sets import (
    PlaySetRecord,
    PlaySetRefused,
    approve_play_set,
    play_set,
    register_play_set,
    rule_on_exercise,
)

router = APIRouter(prefix="/api/v1/scenario-play-sets", tags=["scenarios"])

_RESOURCE = "scenario_play_set"
_STATUS = {
    "PLAY_SET_INVALID": 422,
    "PLAY_SET_NOT_FOUND": 404,
    "PLAY_APPROVAL_NOT_FOUND": 404,
}


def _refused(e: PlaySetRefused):
    return http_error(_STATUS.get(e.code, 409), e.code, str(e))


def _actor(identity: Identity | None) -> str:
    return identity.user_id if identity is not None else "system"


async def _response(store: ScenarioStorePort, record: PlaySetRecord) -> PlaySetResponse:
    return PlaySetResponse.of(record, await store.play_approvals(record.play_set.project_id))


@router.post("", status_code=201)
async def register(
    request: Request,
    body: PlaySetRequest,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> PlaySetResponse:
    """Register a set. The same set again answers with the first one's record."""
    store = scenario_store(request)
    try:
        asked = play_set(body.project_id, body.scenarios)
    except PlaySetRefused as e:
        raise _refused(e) from e
    await admit_reviewer(request, identity, (_RESOURCE, asked.digest))
    await get_project_registry(request).get_project(body.project_id)
    record = await register_play_set(store, asked, actor=_actor(identity), at=datetime.now(UTC))
    return await _response(store, record)


@router.get("")
async def list_play_sets(
    request: Request,
    project_id: str | None = None,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> list[PlaySetResponse]:
    await admit_reviewer(request, identity, (_RESOURCE, project_id or "all"))
    store = scenario_store(request)
    return [await _response(store, r) for r in await store.list_play_sets(project_id)]


@router.get("/{digest}")
async def get_play_set(
    request: Request,
    digest: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> PlaySetResponse:
    await admit_reviewer(request, identity, (_RESOURCE, digest))
    store = scenario_store(request)
    record = await store.get_play_set(digest)
    if record is None:
        raise http_error(404, "PLAY_SET_NOT_FOUND", f"no play set {digest}")
    return await _response(store, record)


@router.post("/{digest}/approvals", status_code=201)
async def approve(
    request: Request,
    digest: str,
    body: PlaySetApprovalRequest,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_APPROVE)),
) -> PlaySetApprovalResponse:
    """The owner approves the set for one Campaign, which protects it."""
    campaign = await get_campaign_registry(request).get_campaign(body.campaign_id)
    try:
        approval = await approve_play_set(
            scenario_store(request),
            digest,
            campaign,
            exercise=body.exercise,
            actor=_actor(identity),
            at=datetime.now(UTC),
        )
    except PlaySetRefused as e:
        raise _refused(e) from e
    return PlaySetApprovalResponse.of(approval)


@router.post("/{digest}/approvals/{campaign_id}/ruling")
async def rule(
    request: Request,
    digest: str,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_APPROVE)),
) -> PlaySetApprovalResponse:
    """The owner has ruled on the exercise, which ends the set's protection. The ruling itself is
    the owner's record elsewhere."""
    campaign = await get_campaign_registry(request).get_campaign(campaign_id)
    try:
        approval = await rule_on_exercise(
            scenario_store(request),
            digest,
            campaign,
            actor=_actor(identity),
            at=datetime.now(UTC),
        )
    except PlaySetRefused as e:
        raise _refused(e) from e
    return PlaySetApprovalResponse.of(approval)
