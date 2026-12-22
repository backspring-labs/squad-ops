"""A reviewer's held-out plays of a played product, beside the suites' evaluations under
``/api/v1/scenario-evaluations`` (SIP-0113 §10ak; #3535).

- **ask** (``scenarios:review``): the scenarios of a registered set, whole, on an increment a
  Campaign accepted, or on a commit for a set nobody has approved. A repeat is the owner's to ask.
- **read** (``scenarios:review``): the state and outcomes, with no step or value in them; and the
  evidence, which holds both. While its Campaign runs, only the owner reads what an evaluation
  found.

Every act, and every refusal, is audited.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.reviewing import admit_reviewer, audit_review, scenario_store
from squadops.api.runtime.deps import get_campaign_registry, get_held_out_evaluations
from squadops.api.scenario_schemas import (
    HeldOutEvidenceResponse,
    PlayEvaluationRequest,
    PlayEvaluationResponse,
)
from squadops.auth.models import Identity, Scope
from squadops.scenarios.held_out import PlayEvaluation
from squadops.scenarios.held_out_evaluations import EvaluationRequest, outcomes_withheld
from squadops.scenarios.play_sets import PlaySetRefused
from squadops.scenarios.separation import is_the_owner

router = APIRouter(prefix="/api/v1/scenario-evaluations", tags=["scenarios"])

_RESOURCE = "held_out_evaluation"
_STATUS = {
    "PLAY_SET_NOT_FOUND": 404,
    "PLAY_APPROVAL_NOT_FOUND": 404,
    "PLAY_SET_INVALID": 422,
    "EVALUATION_INVALID": 422,
    "NOT_THE_PLAY_SET": 422,
    "SCENARIO_UNREADABLE": 422,
    "COMMIT_NOT_HELD": 422,
    "REPEAT_IS_THE_OWNERS": 403,
    "SOURCE_UNAVAILABLE": 503,
}


def _owner(identity: Identity | None) -> bool:
    return identity is None or is_the_owner(identity)


async def _response(
    request: Request, identity: Identity | None, evaluation: PlayEvaluation
) -> PlayEvaluationResponse:
    withheld = not _owner(identity) and await outcomes_withheld(
        get_campaign_registry(request), evaluation
    )
    counting = [
        e
        for e in await scenario_store(request).play_evaluations(evaluation.project_id)
        if e.campaign_id == evaluation.campaign_id
    ]
    return PlayEvaluationResponse.of(evaluation, counting, withheld=withheld)


async def _held(request: Request, identity: Identity | None, evaluation_id: str) -> PlayEvaluation:
    evaluation = await scenario_store(request).get_play_evaluation(evaluation_id)
    await admit_reviewer(
        request,
        identity,
        (_RESOURCE, evaluation_id),
        evaluation.campaign_id if evaluation is not None else None,
    )
    if evaluation is None:
        raise http_error(404, "EVALUATION_NOT_FOUND", f"no held-out evaluation {evaluation_id}")
    return evaluation


@router.post("", status_code=201)
async def ask(
    request: Request,
    body: PlayEvaluationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> PlayEvaluationResponse:
    """Ask for the set's plays. Answers once they are admitted; they are played after."""
    resource = (_RESOURCE, body.set_digest)
    await admit_reviewer(request, identity, resource, body.campaign_id)
    service = get_held_out_evaluations(request)
    if service is None:
        raise http_error(
            503, "HELD_OUT_EVALUATIONS_UNAVAILABLE", "held-out evaluations are not configured"
        )
    try:
        if body.retry_of is not None and not _owner(identity):
            raise PlaySetRefused(
                "REPEAT_IS_THE_OWNERS",
                "only the owner has read what a first play found, so only the owner asks for a "
                "repeat",
            )
        evaluation = await service.start(
            EvaluationRequest(
                project_id=body.project_id,
                set_digest=body.set_digest,
                scenarios=body.scenarios,
                requested_by=identity.user_id if identity is not None else "system",
                commit=body.commit,
                campaign_id=body.campaign_id,
                increment_id=body.increment_id,
                retry_of=body.retry_of,
                reason=body.reason,
            )
        )
    except PlaySetRefused as e:
        audit_review(request, identity, resource, e)
        raise http_error(_STATUS.get(e.code, 409), e.code, str(e)) from e
    audit_review(request, identity, (_RESOURCE, evaluation.evaluation_id))
    return await _response(request, identity, evaluation)


@router.get("")
async def list_evaluations(
    request: Request,
    project_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> list[PlayEvaluationResponse]:
    """A Project's held-out evaluations, the earliest first, as each one alone is read."""
    held = await scenario_store(request).play_evaluations(project_id)
    campaigns: list[str | None] = [*sorted({e.campaign_id for e in held if e.campaign_id})]
    for campaign_id in campaigns or [None]:
        await admit_reviewer(request, identity, (_RESOURCE, project_id), campaign_id)
    return [await _response(request, identity, e) for e in held]


@router.get("/{evaluation_id}")
async def get_evaluation(
    request: Request,
    evaluation_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> PlayEvaluationResponse:
    return await _response(request, identity, await _held(request, identity, evaluation_id))


@router.get("/{evaluation_id}/plays")
async def get_held_out_evidence(
    request: Request,
    evaluation_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> HeldOutEvidenceResponse:
    """What each play recorded and what it ran on, by scenario. Held out, as the scenarios are."""
    evaluation = await _held(request, identity, evaluation_id)
    if not _owner(identity) and await outcomes_withheld(get_campaign_registry(request), evaluation):
        return HeldOutEvidenceResponse(evaluation_id=evaluation_id, withheld=True, plays={})
    return HeldOutEvidenceResponse(
        evaluation_id=evaluation_id,
        withheld=False,
        plays=await scenario_store(request).held_out_evidence(evaluation_id),
    )
