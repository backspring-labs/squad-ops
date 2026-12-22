"""``/api/v1/scenario-suites``: Outcome Evaluation's held-out scenario suites (SIP-0113 §4.1, §4.7;
#2413).

- **read** (``scenarios:read``): a suite's goals, surfaces and state, never its steps or checks;
- **draft** (``scenarios:draft``): the supervisor drafts a suite (the 2.4 plan's D2). The same
  content again is the same suite, so a retry replays;
- **approve** (``scenarios:approve``, the owner alone): approve a suite before any campaign pins
  it, and purge the evidence evaluations kept;
- **review** (``scenarios:review``, the reviewing role and the owner): read a suite's full content,
  steps included, and an evaluation's evidence (§10ah). A reviewer that also implements, or that
  acted in the evaluation's Campaign, is refused (``scenarios.separation``), and every reviewing
  act is audited.

No squad agent's role holds any of these scopes, and nothing here supplies a squad task. A
campaign pins its suite at creation (``campaigns.create_campaign``).
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.runtime.deps import (
    get_audit_port,
    get_campaign_registry,
    get_cycle_registry,
    get_scenario_store,
)
from squadops.api.scenario_schemas import (
    EvidencePurgeRequest,
    EvidencePurgeResponse,
    ScenarioEvidenceResponse,
    ScenarioSummaryDTO,
    SuiteContentResponse,
    SuiteDraftRequest,
    SuiteSummaryResponse,
    SurfaceDTO,
)
from squadops.auth.models import AuditEvent, Identity, Scope
from squadops.ports.scenarios import ScenarioStorePort
from squadops.scenarios.models import ScenarioInvalid, SuiteRecord, parse_suite
from squadops.scenarios.separation import (
    ReviewRefused,
    refuse_a_campaigns_actor,
    refuse_an_implementing_role,
)
from squadops.scenarios.suites import SuiteRefused, approve_suite, draft_suite

router = APIRouter(prefix="/api/v1/scenario-suites", tags=["scenarios"])
#: SIP-0113 §10p ruling 8 (#2564): what an evaluation kept of its page scenarios, the owner's alone.
evaluations_router = APIRouter(prefix="/api/v1/scenario-evaluations", tags=["scenarios"])

_STATUS = {"SUITE_NOT_FOUND": 404, "SUITE_INVALID": 422}


def _actor(identity: Identity | None) -> str:
    return identity.user_id if identity is not None else "system"


def _store(request: Request) -> ScenarioStorePort:
    store = get_scenario_store(request)
    if store is None:
        raise http_error(503, "SCENARIO_STORE_UNAVAILABLE", "the scenario store is not configured")
    return store


def _audit_review(
    request: Request,
    identity: Identity | None,
    resource: tuple[str, str],
    refused: ReviewRefused | None = None,
) -> None:
    """A reviewing act or its refusal, to the security audit: who, what and which rule, and never
    anything held out. Fail-open, as the port's contract says."""
    audit = get_audit_port(request)
    if audit is None:
        return
    try:
        audit.record(
            AuditEvent(
                action="scenarios.review",
                actor_id=identity.user_id if identity is not None else "anonymous",
                actor_type=identity.identity_type if identity is not None else "unknown",
                resource_type=resource[0],
                resource_id=resource[1],
                result="denied" if refused else "success",
                denial_reason=refused.code if refused else None,
                request_id=request.headers.get("X-Request-ID"),
            )
        )
    except Exception:  # noqa: BLE001 — fail-open, as the port's contract says
        pass


async def _admit_reviewer(
    request: Request,
    identity: Identity | None,
    resource: tuple[str, str],
    campaign_id: str | None = None,
) -> None:
    """Hold the separation on a reviewing act (§10ah), and audit it either way."""
    try:
        refuse_an_implementing_role(identity)
        if campaign_id is not None:
            await refuse_a_campaigns_actor(
                identity, campaign_id, get_campaign_registry(request), get_cycle_registry(request)
            )
    except ReviewRefused as e:
        _audit_review(request, identity, resource, e)
        raise http_error(403, e.code, str(e)) from e
    _audit_review(request, identity, resource)


def _summary(record: SuiteRecord) -> SuiteSummaryResponse:
    return SuiteSummaryResponse(
        digest=record.digest,
        name=record.suite.name,
        state=record.state.value,
        drafted_by=record.drafted_by,
        drafted_at=record.drafted_at,
        approved_by=record.approved_by,
        approved_at=record.approved_at,
        scenarios=[
            ScenarioSummaryDTO(
                scenario_id=s.scenario_id,
                version=s.version,
                goal=s.goal,
                surfaces=[SurfaceDTO(**surface.as_dict()) for surface in s.surfaces],
            )
            for s in record.suite.scenarios
        ],
    )


@router.post("", status_code=201)
async def draft(
    request: Request,
    body: SuiteDraftRequest,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_DRAFT)),
) -> SuiteSummaryResponse:
    try:
        suite = parse_suite(body.model_dump())
        record = await draft_suite(
            _store(request), suite, actor=_actor(identity), at=datetime.now(UTC)
        )
    except ScenarioInvalid as e:
        raise http_error(422, "SUITE_INVALID", str(e)) from e
    except SuiteRefused as e:
        raise http_error(_STATUS.get(e.code, 409), e.code, str(e)) from e
    return _summary(record)


@router.get("")
async def list_suites(
    request: Request,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_READ)),
) -> list[SuiteSummaryResponse]:
    return [_summary(r) for r in await _store(request).list_suites()]


@router.get("/{digest}")
async def get_suite(
    request: Request,
    digest: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_READ)),
) -> SuiteSummaryResponse:
    record = await _store(request).get_suite(digest)
    if record is None:
        raise http_error(404, "SUITE_NOT_FOUND", f"no suite {digest}")
    return _summary(record)


@router.get("/{digest}/content")
async def get_suite_content(
    request: Request,
    digest: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> SuiteContentResponse:
    """The full suite, held-out steps included: the owner reads what they approve (D2), and the
    reviewing role what it evaluates with (§10ah)."""
    await _admit_reviewer(request, identity, ("scenario_suite", digest))
    record = await _store(request).get_suite(digest)
    if record is None:
        raise http_error(404, "SUITE_NOT_FOUND", f"no suite {digest}")
    return SuiteContentResponse(
        digest=record.digest, state=record.state.value, content=record.suite.content()
    )


@router.post("/{digest}/approval")
async def approve(
    request: Request,
    digest: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_APPROVE)),
) -> SuiteSummaryResponse:
    try:
        record = await approve_suite(
            _store(request), digest, actor=_actor(identity), at=datetime.now(UTC)
        )
    except SuiteRefused as e:
        raise http_error(_STATUS.get(e.code, 409), e.code, str(e)) from e
    return _summary(record)


@evaluations_router.get("/{evaluation_id}/evidence")
async def get_evidence(
    request: Request,
    evaluation_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_REVIEW)),
) -> list[ScenarioEvidenceResponse]:
    """Each failed or blocked page scenario's evidence for the evaluation: a screenshot, the
    target role's nodes, the page's errors and failed requests, and what was withheld and why.
    ``scenarios:review`` alone, as the steps it shows are: never the supervisor's seat or an
    agent's, nor a reviewer that acted in the evaluation's Campaign."""
    store = _store(request)
    evaluation = await store.get_evaluation(evaluation_id)
    await _admit_reviewer(
        request,
        identity,
        ("scenario_evaluation", evaluation_id),
        evaluation.campaign_id if evaluation is not None else None,
    )
    if evaluation is None:
        raise http_error(404, "EVALUATION_NOT_FOUND", f"no evaluation {evaluation_id}")
    return [
        ScenarioEvidenceResponse(
            scenario_id=item.scenario_id, sha256=item.sha256, size=item.size, **item.to_wire()
        )
        for item in await store.evidence_for(evaluation_id)
    ]


@evaluations_router.post("/evidence/purge")
async def purge_evidence(
    request: Request,
    body: EvidencePurgeRequest,
    identity: Identity | None = Depends(require_scopes(Scope.SCENARIOS_APPROVE)),
) -> EvidencePurgeResponse:
    """The line's cut purges the page evidence its evaluations kept (§10p ruling 8, cut step 8):
    every evaluation made before ``before``. The count goes into the release's housekeeping record
    (``worktree_hygiene.py --evidence-purged``). The owner's alone, as reading it is."""
    purged = await _store(request).purge_evidence(body.before)
    return EvidencePurgeResponse(before=body.before, purged=purged)
