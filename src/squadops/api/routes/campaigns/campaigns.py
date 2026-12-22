"""``/api/v1/campaigns`` — create, read, pause, resume, abort; the control log (SIP-0109 §13).

Each operation is a control-log transition through ``CampaignRegistryPort``, acknowledged only
after its row commits. The scopes are the owner's ruling of 2026-10-02:
- **read** (``campaigns:read``): the campaign and its control log;
- **supervise** (``campaigns:supervise``, the operator's supervisor): pause, classify, the box lease,
  and ruling at the increment gate;
- **manage** (``campaigns:manage``, the supervisor and the owner; #1940, SIP-0109 §24az, revising
  that ruling at the owner's request of 2026-10-03): create, start, abort, materialize the package,
  and resume a pause the supervisor made;
- **control** (``campaigns:control``, the owner alone): resume an escalation, a limit's pause or
  the owner's own pause. The resume route reads which one from the row that held the campaign.

The actor and role on every row come from the caller's verified token, never from the request
body. Each row is projected to ``AuditPort``, and each applied row to the cycle event bus as
``campaign.transitioned``. Both are best-effort, which is acceptable because the control log, not a
projection, carries completeness (§13).
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request

from squadops.api.campaign_schemas import (
    AcceptedTreeDTO,
    BacklogItemResponse,
    BacklogResponse,
    CampaignContributionRequest,
    CampaignCreateRequest,
    CampaignGoalsDTO,
    CampaignModelUseResponse,
    CampaignObjectiveDTO,
    CampaignPolicyDTO,
    CampaignResponse,
    ClassificationRequest,
    ContributionDismissalRequest,
    ControlLogEntryResponse,
    ControlRequest,
    ControlResultResponse,
    CycleModelUseResponse,
    EquipmentTransitionRequest,
    EscalationAnswerRequest,
    EscalationResponse,
    GateGoalEvidenceResponse,
    GoalDelegationRequest,
    LeaseRequest,
    LeaseResponse,
    LeaseResultResponse,
    LedgerEntryResponse,
    ModelUseDTO,
    PackageDigestResponse,
    PackageMaterializedResponse,
    ResumeRequest,
    ReviewPushRequest,
    ReviewPushResponse,
    WorkClassDTO,
)
from squadops.api.cycle_schemas import (
    CampaignAssessmentsResponse,
    ContributionResponse,
    ResultStandingResponse,
)
from squadops.api.errors import error_body, http_error
from squadops.api.middleware.auth import holds_scopes, require_scopes
from squadops.api.paging import Page, page
from squadops.api.routes.cycles.cancellation import (
    OwnedCancel,
    cancel_cycle_by_the_existing_path,
    cancel_owned_remote_operations,
)
from squadops.api.routes.cycles.goal_sets import assessment_response
from squadops.api.routes.cycles.mapping import read_status_of
from squadops.api.runtime.deps import (
    get_artifact_vault,
    get_audit_port,
    get_box_reader,
    get_campaign_contribution,
    get_campaign_launch,
    get_campaign_progress,
    get_campaign_registry,
    get_cycle_event_bus,
    get_cycle_registry,
    get_goal_set_registry,
    get_memory_records,
    get_memory_store,
    get_project_registry,
    get_reference_resolvers,
    get_review_requests,
    get_scenario_store,
    get_source_repository,
    get_squad_profile_port,
)
from squadops.auth.models import Identity, Role, Scope
from squadops.campaigns import lifecycle
from squadops.campaigns.backlog import campaign_backlog, gate_goal_evidence
from squadops.campaigns.calibration_record import (
    CalibrationRecord,
    record_for,
    recorded_calibration,
)
from squadops.campaigns.continuation import PendingAction
from squadops.campaigns.contribution_dismissal import dismissal_refusal, dismissal_transition
from squadops.campaigns.equipment import TransitionRefused, equipment_transition
from squadops.campaigns.escalation import (
    DelegatedMove,
    Escalation,
    answer_refusal,
    answer_transition,
    definition_hash,
    delegation_binding,
    delegation_verdict,
    escalating_row,
    escalations,
    pending_plan_gate_escalation,
    requested_move,
    spent_on_increment,
)
from squadops.campaigns.gate import increment_sequence_refusal
from squadops.campaigns.goal_delegation import goal_delegation_transition
from squadops.campaigns.launch_blocking import (
    escalated_by_a_blocked_launch,
    escalated_by_a_refused_launch,
)
from squadops.campaigns.launch_requests import start_transition
from squadops.campaigns.ledger import ledger
from squadops.campaigns.model_use import campaign_model_use, summed
from squadops.campaigns.models import (
    Campaign,
    CampaignDefinition,
    CampaignGoals,
    CampaignObjective,
    CampaignOutcome,
    CampaignPolicy,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    ControlOperation,
    ControlOperationRefused,
    ControlOutcome,
    ProposalClassification,
    RefusalReason,
    ResumeNotDelegated,
    ResumeReservedToOwner,
    StopWhen,
    TransitionResult,
    WorkClass,
)
from squadops.campaigns.progress import (
    EVIDENCE_ARTIFACT_TYPE,
    CannotLaunch,
    held_action,
    owner_held,
)
from squadops.campaigns.projection import project
from squadops.campaigns.repository_backed import creation_refusal
from squadops.campaigns.review_push import ReviewPushRefused, push_review
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.cycles.gate_attribution import compose_decided_by
from squadops.cycles.llm_usage import UsageTotals
from squadops.cycles.models import (
    CycleStatus,
    GoalSetNotFoundError,
    ProfileNotFoundError,
    ProjectNotFoundError,
    ProjectNotReadyError,
)
from squadops.cycles.preflight import skillset_coverage_decision
from squadops.execution.size_preflight import size_preflight
from squadops.llm.script import LLMScriptError, ScriptLibrary, ScriptReference
from squadops.memory.pinning import pin_campaign
from squadops.ports.projects.review_request import ReviewRequestFailed
from squadops.projects.contribution import ContributionRefused
from squadops.projects.goal_set import surface_document
from squadops.projects.goal_set_assessments import CampaignHasNoGoalSet, campaign_assessments
from squadops.projects.models import ProjectLifecycleStatus, SourceUnavailable
from squadops.remote_execution.leasing import owner_ended
from squadops.remote_execution.workers import ORIGIN_CAMPAIGN
from squadops.scenarios.suites import SuiteRefused, pin_campaign_suite, require_pinnable

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/campaigns", tags=["campaigns"])

#: The role a control-log row names, first match: the most authoritative the caller holds.
_ROLE_ORDER = (
    Role.ADMIN,
    Role.CAMPAIGN_SUPERVISOR,
    Role.CAMPAIGN_TRIAGE,
    Role.OPERATOR,
    Role.VIEWER,
)
_TERMINAL_CYCLE = frozenset({CycleStatus.COMPLETED, CycleStatus.FAILED, CycleStatus.CANCELLED})


def actor_from(identity: Identity | None) -> tuple[str, str]:
    """Who acted, from the verified token. With auth disabled there is no token, and the row
    says so rather than inventing a name."""
    if identity is None:
        return "anonymous", "unauthenticated"
    held = next((role for role in _ROLE_ORDER if role in identity.roles), "none")
    return identity.user_id, held


def _registry(request: Request):

    return get_campaign_registry(request)


def _ports(request: Request) -> tuple:
    """The audit port and the event bus, each ``None`` when unwired: a missing projection, not
    an error."""

    try:
        audit = get_audit_port(request)
    except Exception:  # noqa: BLE001
        audit = None
    try:
        events = get_cycle_event_bus(request)
    except Exception:  # noqa: BLE001
        events = None
    return audit, events


def _project_to_audit(request: Request, entry: ControlLogEntry, identity: Identity | None) -> None:
    """A refused row, to the security audit (§13): the route's own projection, with the
    caller's identity type and request id. Fail-open."""

    audit, _events = _ports(request)
    project(
        audit,
        None,
        entry=entry,
        result=None,
        actor_type=identity.identity_type if identity is not None else "unknown",
        request_id=request.headers.get("X-Request-ID"),
    )


def _project(request: Request, result: TransitionResult, identity: Identity | None) -> None:
    """An applied row, to the audit and the event bus (§13), by the one builder every writer
    uses (``squadops.campaigns.projection``). A replay projects nothing new."""

    if result.replayed:
        return
    audit, events = _ports(request)
    project(
        audit,
        events,
        entry=result.entry,
        result=result,
        actor_type=identity.identity_type if identity is not None else "unknown",
        request_id=request.headers.get("X-Request-ID"),
    )


async def apply_control(
    request: Request, campaign_id: str, transition: CampaignTransition, identity: Identity | None
) -> TransitionResult:
    try:
        result = await _registry(request).transition(campaign_id, transition)
    except ControlOperationRefused as refused:
        _project_to_audit(request, refused.entry, identity)
        raise
    _project(request, result, identity)
    return result


async def refuse_delegated_resume(
    request: Request, campaign_id: str, transition: CampaignTransition, identity: Identity | None
) -> NoReturn:
    """§24da: a resume the campaign did not delegate to the operator's supervisor principal. The
    refusal is recorded as ``transition``'s row (``resume_not_delegated``, its binding naming
    the principal's claim and why), projected to the audit, and raised as the 403."""
    entry = await _registry(request).refuse(
        campaign_id, transition, RefusalReason.RESUME_NOT_DELEGATED
    )
    _project_to_audit(request, entry, identity)
    raise ResumeNotDelegated(entry)


async def delegated_plan_gate_answer(
    request: Request,
    campaign_id: str,
    identity: Identity | None,
    *,
    run_id: str,
    gate_name: str,
    decidable: Callable[[], Awaitable[None]],
) -> None:
    """§24da, the ``plan_gate`` class, at the gate's answer path (#2837): a caller on
    ``campaigns:supervise`` without ``campaigns:control`` answers a plan gate the tier escalated
    only when the campaign declared ``plan_gate`` and the owner holds no pause. The answer is
    recorded as a ``resume`` row that moves nothing, before the gate decision; the refusal as a
    ``resume_not_delegated`` row, and the gate is not decided. A gate no escalation holds is the
    supervisor's as #2837 made it, and records nothing here.

    The caller has validated the request. ``decidable`` raises what the registry would refuse the
    decision with, and runs after the verdict, so a refused delegation is still recorded and an
    applied row is never written for an answer that can't happen."""
    if holds_scopes(request, Scope.CAMPAIGNS_CONTROL):
        return
    registry = _registry(request)
    campaign = await registry.get_campaign(campaign_id)
    log = await registry.control_log(campaign_id)
    escalating = pending_plan_gate_escalation(
        log, campaign.state, run_id=run_id, gate_name=gate_name
    )
    if escalating is None:
        return
    verdict = delegation_verdict(
        campaign,
        escalating,
        held=owner_held(campaign, log),
        move=DelegatedMove.GATE_ANSWER,
        spent={},
    )
    actor, role = actor_from(identity)
    escalation_id = str(escalating.binding.get("escalation_id"))
    transition = CampaignTransition(
        operation=ControlOperation.RESUME,
        actor=actor,
        actor_role=role,
        reason=f"the plan gate {gate_name} on {run_id} ({escalation_id}) answered by {actor} "
        "under the campaign's unattended_resume",
        idempotency_key=f"unattended:{escalation_id}",
        next_state=campaign.state,
        expected_state=campaign.state,
        target=run_id,
        binding=delegation_binding(verdict, definition_hash=definition_hash(log)),
    )
    if not verdict.allowed:
        await refuse_delegated_resume(request, campaign_id, transition, identity)
    await decidable()
    await apply_control(request, campaign_id, transition, identity)


def _with_delegation(transition: CampaignTransition, delegated: dict | None) -> CampaignTransition:
    """The resume's row carrying the delegation it was made under (§24da), when it was."""
    if delegated is None:
        return transition
    return dataclasses.replace(transition, binding={**transition.binding, **delegated})


async def _delegated_resume(
    request: Request,
    campaign: Campaign,
    log: list[ControlLogEntry],
    body: ResumeRequest,
    identity: Identity | None,
    *,
    held: str,
    action: PendingAction | None,
) -> dict:
    """§24da: the operator's supervisor principal, asking to resume what only the owner could. The
    verdict reads the row that escalated the campaign, its declared classes, the move asked for
    and the increment's spent repairs and retries. Allowed, the resume goes on by the owner's own
    path and its row carries the returned binding; refused, the refusal is recorded and raised."""
    registry = _registry(request)
    verdict = delegation_verdict(
        campaign,
        escalating_row(campaign, log),
        held=held,
        move=requested_move(action),
        spent=spent_on_increment(await registry.launch_intents(campaign.campaign_id)),
        asked=action.value if action is not None else None,
    )
    binding = delegation_binding(verdict, definition_hash=definition_hash(log))
    if verdict.allowed:
        return binding
    actor, role = actor_from(identity)
    await refuse_delegated_resume(
        request,
        campaign.campaign_id,
        CampaignTransition(
            operation=ControlOperation.RESUME,
            actor=actor,
            actor_role=role,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            next_state=campaign.state,
            expected_state=campaign.state,
            target=verdict.escalation.get("target"),
            binding=binding,
        ),
        identity,
    )


async def launch_pending(request: Request, result: TransitionResult) -> list[str]:
    """Drain the launch intents (§12b) when this row wrote one, and name the cycle this row's
    intent launched. A replay drains too: its intent may be pending still, if the first attempt
    died before launching. A launch the drain could not make names nothing, and stays pending."""
    if result.intent is None:
        return []

    await get_campaign_launch(request).drain()
    intent = await _registry(request).get_launch_intent(result.intent.launch_id)
    return [intent.cycle_id] if intent.cycle_id else []


# ---------------------------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------------------------


@router.post("", status_code=201)
async def create_campaign(
    request: Request,
    body: CampaignCreateRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> ControlResultResponse:
    actor, role = actor_from(identity)
    now = datetime.now(UTC)
    try:
        if body.objective.target_accepted_increments is None:
            # §24ah: a new campaign's measurement has a reader, or row 3 can never stop it in
            # success and it proposes past its objective until a limit stops it.
            raise ValueError(
                "objective.target_accepted_increments is required: the accepted increments "
                "that meet the objective (§10 row 3)"
            )
        if body.objective.work_class is None:
            # SIP-0113 §4.6: a campaign created without its class can never be grouped for AOR.
            raise ValueError(
                "objective.work_class is required: its prd_tier and its attendance, declared "
                "(SIP-0113 §4.6)"
            )
        campaign = Campaign(
            campaign_id=body.campaign_id or lifecycle.new_campaign_id(),
            project_id=body.project_id,
            objective=CampaignObjective(
                statement=body.objective.statement,
                allowed_scope=tuple(body.objective.allowed_scope),
                measurement=body.objective.measurement,
                target_accepted_increments=body.objective.target_accepted_increments,
                work_class=WorkClass(**body.objective.work_class.model_dump()),
                requirements=body.objective.requirements,
                goals=(
                    CampaignGoals(**body.objective.goals.model_dump())
                    if body.objective.goals
                    else None
                ),
                stop_when=body.objective.stop_when,
            ),
            policy=CampaignPolicy(**body.policy.model_dump()),
            state=CampaignState.DRAFT,
            created_at=now,
            created_by=actor,
            updated_at=now,
        )
        _require_profiles(campaign.policy)
        _require_scripts(campaign.policy, ScriptLibrary.packaged())
        await _require_skillsets(request, campaign.policy)
        await _require_project_rules(request, campaign)
        definition = CampaignDefinition(**body.definition.model_dump()) if body.definition else None
        scenarios = await _pinnable_scenario_store(request, body.scenario_suite)
        result = await _registry(request).create_campaign(
            campaign,
            actor=actor,
            actor_role=role,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            definition=definition,
        )
    except SuiteRefused as e:
        raise HTTPException(422, error_body(e.code, f"scenario_suite: {e}")) from e
    except ValueError as e:
        raise HTTPException(422, _validation(str(e))) from e
    # Projected before the pin, so a refused pin leaves the created campaign projected: a replay
    # projects nothing (#2448's review).
    _project(request, result, identity)
    if scenarios is not None and body.scenario_suite is not None:
        # SIP-0113 §4.7 (§24bt): pinned after the creation, by the campaign it names, so a
        # replayed creation replays its pin and a different suite for the same one is refused.
        try:
            await pin_campaign_suite(
                scenarios,
                result.campaign.campaign_id,
                body.scenario_suite,
                draft=result.campaign.state is CampaignState.DRAFT,
                actor=actor,
                at=now,
            )
        except SuiteRefused as e:
            raise HTTPException(409, error_body(e.code, str(e))) from e
    return _result(result)


async def _require_project_rules(request: Request, campaign: Campaign) -> None:
    """SIP-0109 §24bv point 5: what a Campaign must declare on its Project's kind, refused at
    creation (422), naming the field. A Project the registry doesn't hold is refused at the
    start, where its state is read (§24cc), and is not read here."""
    try:
        project = await get_project_registry(request).get_project(campaign.project_id)
    except ProjectNotFoundError:
        return
    if project.lifecycle_status == ProjectLifecycleStatus.ARCHIVED:
        # SIP-0112 FR-16 (E.4.5, #2709): an archived Project takes no new work, and a Campaign is
        # refused at its creation, not only at its first launch.
        raise ProjectNotReadyError(
            f"Project {campaign.project_id} is archived: restore it before a Campaign is created"
        )
    refusal = creation_refusal(
        campaign,
        repository_backed=project.source is not None,
        latest_goal_set_revision=(
            await _latest_goal_set_revision(request, campaign.project_id)
            if campaign.objective.goals is not None
            else None
        ),
    )
    if refusal:
        raise ValueError(refusal)


async def _latest_goal_set_revision(request: Request, project_id: str) -> int | None:
    """SIP-0115 §5.1: the Project's latest goal-set revision, or ``None`` when none is written."""
    try:
        return (await get_goal_set_registry(request).get_revision(project_id)).revision
    except GoalSetNotFoundError:
        return None


async def _pinnable_scenario_store(request: Request, digest: str | None):
    """The scenario store, when the creation names a suite that can be pinned: stored and
    approved (the 2.4 plan's D2). Checked before the campaign exists, so a refused suite creates
    nothing."""
    if digest is None:
        return None
    store = get_scenario_store(request)
    if store is None:
        raise ValueError("scenario_suite: the scenario store is not configured on this deploy")
    await require_pinnable(store, digest)
    return store


@router.get("")
async def list_campaigns(
    request: Request,
    project_id: str,
    page: Page = Depends(page),
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> list[CampaignResponse]:
    """A page of the project's campaigns, newest first (#1976)."""
    found = await _registry(request).list_campaigns(
        project_id, limit=page.limit, offset=page.offset
    )
    return [_campaign(c) for c in found]


@router.get("/{campaign_id}")
async def get_campaign(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> CampaignResponse:
    return _campaign(await _registry(request).get_campaign(campaign_id))


@router.get("/{campaign_id}/control-log")
async def get_control_log(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> list[ControlLogEntryResponse]:
    return [_entry(e) for e in await _registry(request).control_log(campaign_id)]


@router.post("/{campaign_id}/start")
async def start_campaign(
    request: Request,
    campaign_id: str,
    body: ControlRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> ControlResultResponse:
    """The start (§17), the owner's or the supervisor's (#1940): the draft moves to calibrating.
    A campaign that is not a draft refuses the start as stale, and the refusal is recorded.

    - **A sample application's:** its calibration cycle's launch intent is written in the same
      row (§12b), and the cycle is launched by the cycle-create path.
    - **A repository-backed Project's** (§24bv point 1, §24cc): a calibration record is written
      in the row instead, and nothing is launched. The record is then heard in this request: with
      a suite pinned, its commit is evaluated first (SIP-0113 §10l, its baseline reading, which
      builds and starts the product, so the start can take minutes); then its tree is promoted
      and row 5 decides. A pause or an abort applied during the reading holds: the start answers
      with nothing decided, and a resumed campaign is decided by the re-hearing.
      A start that can't write one is refused (409 ``CALIBRATION_REFUSED``, naming the cause), and
      nothing is written."""

    actor, role = actor_from(identity)
    campaign = await _registry(request).get_campaign(campaign_id)
    record = await _calibration_record(request, campaign)
    try:
        transition = start_transition(
            campaign,
            actor=actor,
            actor_role=role,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            record=record,
        )
    except FileNotFoundError as e:
        # The policy names a request profile that does not exist: nothing can launch.
        raise HTTPException(status_code=422, detail=_validation(str(e))) from e
    # SIP-0110 §0.7: the campaign pins its memory snapshot at admission, before its calibration
    # launches, so every proposal and cycle of it selects from one snapshot. #2545: the start's row
    # writes the calibration's launch intent, and any drain (the sweep's, another campaign's, a
    # route's) could launch it while the pin is still being taken. Every drain launches under this
    # lock (§5ad), so none does until the pin is stored. A refused start pins nothing, and a pin
    # that fails is logged and the campaign launches, as before.
    async with get_campaign_launch(request).launches_held():
        result = await apply_control(request, campaign_id, transition, identity)
        await _pin_memory(request, result.campaign)
    if record is None:
        return await _after_drain(request, result, await launch_pending(request, result))
    # §24bv point 1: the record is promoted and decided now, after the pin and outside the launch
    # lock, since the decision's own launch drains under it. A hearing that fails here is retried
    # by the sweep and at startup (``rehear_calibration_records``); a replayed start hears nothing.
    decided = await get_campaign_progress(request).calibration_recorded(campaign_id)
    if decided is None or decided.intent is None:
        return await _after_drain(request, result, [])
    intent = await _registry(request).get_launch_intent(decided.intent.launch_id)
    return await _after_drain(
        request,
        result,
        [intent.cycle_id] if intent.cycle_id else [],
        launch_id=intent.launch_id,
    )


async def _calibration_record(request: Request, campaign: Campaign) -> CalibrationRecord | None:
    """The calibration record a repository-backed Project's start writes (§24bv point 1), or
    ``None`` for a sample application's, whose start launches its calibration cycle (§11).

    A draft's is read from the Project's state now, refused with :class:`CalibrationRecordRefused`
    when it can't be written. A campaign past its draft can only replay its start or be refused
    as stale, so it is given the record its start wrote, if any: a replay then matches, and a
    Project that has moved on since doesn't turn a replay into a refusal."""
    project = await get_project_registry(request).get_project(campaign.project_id)
    if project.source is None:
        return None
    if campaign.state is not CampaignState.DRAFT:
        return recorded_calibration(await _registry(request).control_log(campaign.campaign_id))
    record = await record_for(
        get_project_registry(request), project, campaign_id=campaign.campaign_id
    )
    # #2889: every task the Campaign dispatches is rendered on the product's tree at the record's
    # commit, and one that can't fit its model's window refuses the start, before anything is
    # written, as a blocking gap does.
    await size_preflight(
        campaign,
        project,
        record,
        registry=get_project_registry(request),
        repository=get_source_repository(request),
        squad_profiles=get_squad_profile_port(request),
    )
    return record


async def _pin_memory(request: Request, campaign) -> None:
    """A pin that fails is logged and the campaign starts; its seams record recall as failed.
    Repeated (a replayed start, a restart), it returns the first pin."""
    from datetime import UTC, datetime

    store = get_memory_store(request)
    if store is None:
        return
    try:
        await pin_campaign(
            store,
            campaign,
            now=datetime.now(UTC),
            records=get_memory_records(request),
            resolvers=get_reference_resolvers(request),
        )
    except Exception:
        logger.warning(
            "memory_snapshot_not_pinned campaign=%s", campaign.campaign_id, exc_info=True
        )


@router.post("/{campaign_id}/classifications")
async def classify_proposal(
    request: Request,
    campaign_id: str,
    body: ClassificationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_SUPERVISE)),
) -> ControlResultResponse:
    """The supervisor's classification of what went wrong with a proposal version (§9.4): a
    record, accepted after the campaign has ended. A version never submitted to the gate cannot
    be classified."""

    try:
        classification = ProposalClassification(body.classification)
    except ValueError as e:
        raise HTTPException(
            422, _validation(f"unknown classification {body.classification!r}")
        ) from e
    log = await _registry(request).control_log(campaign_id)
    submitted = any(
        e.operation == ControlOperation.SUBMIT
        and e.outcome == ControlOutcome.APPLIED
        and (e.binding.get("proposal_id"), e.binding.get("version"))
        == (body.proposal_id, body.version)
        for e in log
    )
    if not submitted:
        raise HTTPException(
            422,
            _validation(f"{body.proposal_id} v{body.version} was never submitted to the gate"),
        )
    actor, role = actor_from(identity)
    transition = CampaignTransition(
        operation=ControlOperation.CLASSIFY,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        next_state=None,
        target=body.proposal_id,
        binding={
            "proposal_id": body.proposal_id,
            "version": body.version,
            "classification": classification.value,
        },
    )
    return _result(await apply_control(request, campaign_id, transition, identity))


@router.post("/{campaign_id}/review-pushes", status_code=201)
async def push_review_request(
    request: Request,
    campaign_id: str,
    body: ReviewPushRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> ReviewPushResponse:
    """Push a repository-backed Campaign's review request to the product (SIP-0109 §24ci (b)):
    the supervisor's act, at the Campaign's close or when the owner asks, with the supervisor's
    own token in the request and none the deploy holds. The first push opens the review request;
    one after a rebase is forced with a lease on the commit last pushed, so a branch someone else
    moved is refused (409 ``REVIEW_BRANCH_MOVED``), never overwritten. Each push is a
    ``review_pushed`` record, accepted on a completed Campaign."""
    actor, role = actor_from(identity)
    try:
        pushed = await push_review(
            campaign_id,
            campaigns=_registry(request),
            projects=get_project_registry(request),
            repository=get_source_repository(request),
            forge=get_review_requests(request),
            token=body.token.get_secret_value(),
            actor=actor,
            actor_role=role,
            idempotency_key=body.idempotency_key,
            record=lambda t: apply_control(request, campaign_id, t, identity),
        )
    except (ReviewPushRefused, ContributionRefused) as e:
        raise http_error(409, "REVIEW_PUSH_REFUSED", str(e)) from e
    except SourceUnavailable as e:
        if e.reason == "lease_refused":
            raise http_error(409, "REVIEW_BRANCH_MOVED", str(e)) from e
        raise http_error(502, "REVIEW_PUSH_FAILED", f"{e.reason}: {e}") from e
    except ReviewRequestFailed as e:
        raise http_error(502, "REVIEW_PUSH_FAILED", str(e)) from e
    return ReviewPushResponse(
        campaign_id=campaign_id,
        branch=pushed.branch,
        commit=pushed.commit,
        lease=pushed.lease,
        forced=pushed.forced,
        review_url=pushed.review_url,
        entry_id=pushed.entry_id,
        replayed=pushed.replayed,
    )


@router.post("/{campaign_id}/contributions", status_code=201)
async def open_campaign_contribution(
    request: Request,
    campaign_id: str,
    body: CampaignContributionRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> ContributionResponse:
    """Open a closed Campaign's contribution to the product (SIP-0109 §24dc): the supervisor's
    act, with its own token, when the Campaign's closing row says one is due. The close itself
    opens nothing. One per Campaign, recorded as the Project's contribution, pending; a Campaign
    already contributed is answered with it. Each failed attempt is a ``contribution_failed``
    row on the Campaign. Merging stays the owner's."""
    actor, role = actor_from(identity)
    try:
        contribution, replayed = await get_campaign_contribution(request).open(
            campaign_id,
            token=body.token.get_secret_value(),
            actor=actor,
            actor_role=role,
        )
    except ContributionRefused as e:
        raise http_error(409, "CONTRIBUTION_REFUSED", str(e)) from e
    except (SourceUnavailable, ReviewRequestFailed) as e:
        raise http_error(502, "CONTRIBUTION_FAILED", str(e)) from e
    return ContributionResponse(contribution=contribution.to_document(), replayed=replayed)


@router.post("/{campaign_id}/contribution-dismissal", status_code=201)
async def dismiss_campaign_contribution(
    request: Request,
    campaign_id: str,
    body: ContributionDismissalRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_CONTROL)),
) -> ControlResultResponse:
    """The owner declares a closed, unmerged contribution won't land (SIP-0109 §24dg, #2926): a
    ``contribution_dismissed`` row, which clears it from the Project's unintegrated increments so it
    stops blocking the operator's gate. ``campaigns:control``, the owner's alone: the operator opens a
    contribution, and must not be able to write off work the owner hasn't. The contribution's record
    stays ``closed``, and the row says who and why. Anything but a closed, unmerged contribution is
    409 ``CONTRIBUTION_NOT_DISMISSABLE``, nothing written. A retry with its key replays, whatever
    has happened to the contribution since. Re-opening is not built."""
    registry = _registry(request)
    campaign = await registry.get_campaign(campaign_id)
    log = await registry.control_log(campaign_id)
    held = await get_project_registry(request).contributions(campaign.project_id)
    contribution = next((c for c in held if c.campaign_id == campaign_id), None)
    replay = any(
        e.operation is ControlOperation.CONTRIBUTION_DISMISSED
        and e.outcome is ControlOutcome.APPLIED
        and e.idempotency_key == body.idempotency_key
        for e in log
    )
    if not replay:
        refusal = dismissal_refusal(campaign_id, contribution, log)
        if refusal is not None:
            raise http_error(409, "CONTRIBUTION_NOT_DISMISSABLE", refusal)
    assert contribution is not None  # a replay's row was written over one, and none is deleted
    actor, role = actor_from(identity)
    try:
        transition = dismissal_transition(
            contribution,
            actor=actor,
            actor_role=role,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            source_ref=body.source_ref,
        )
    except ValueError as e:
        raise HTTPException(422, _validation(str(e))) from e
    return _result(await apply_control(request, campaign_id, transition, identity))


@router.get("/{campaign_id}/escalations")
async def list_escalations(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> list[EscalationResponse]:
    """The plan-review tier's escalations (§24bj, §24bk), each in its state, with its late
    answer when one is recorded."""

    campaign = await _registry(request).get_campaign(campaign_id)
    return [
        _escalation(e)
        for e in escalations(await _registry(request).control_log(campaign_id), campaign.state)
    ]


@router.post("/{campaign_id}/escalations/{escalation_id}/answer")
async def answer_escalation(
    request: Request,
    campaign_id: str,
    escalation_id: str,
    body: EscalationAnswerRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_SUPERVISE)),
) -> ControlResultResponse:
    """A late answer to an expired or cancelled escalation (§24bj's ruling 4, §24bm): a record,
    accepted after the campaign ended, answering each decision it names by its id. It never reopens
    the campaign or resumes the parked cycle. A later tier campaign's proposal launch carries a
    compatible answer into its manifest, and its plan gate checks the plan still carries it.

    It is recorded by whom, as a gate decision is (``{kind}:{principal}``, #812), and on a closed
    campaign the stored package is materialized again, as the close did, so the digest stops
    asking for an answer that was given (#2305)."""

    campaign = await _registry(request).get_campaign(campaign_id)
    found = next(
        (
            e
            for e in escalations(await _registry(request).control_log(campaign_id), campaign.state)
            if e.escalation_id == escalation_id
        ),
        None,
    )
    refusal = answer_refusal(found, body.answers)
    if refusal is not None:
        raise HTTPException(422, _validation(refusal))
    assert found is not None
    _principal, role = actor_from(identity)
    transition = answer_transition(
        found,
        body.answers,
        actor=compose_decided_by(identity, body.answered_by_kind),
        actor_role=role,
        reason=body.reason,
    )
    result = await apply_control(request, campaign_id, transition, identity)
    if not result.replayed and campaign.state is CampaignState.COMPLETED:
        await _materialize_after_close(request, campaign_id)
    return _result(result)


@router.get("/{campaign_id}/ledger")
async def read_ledger(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> list[LedgerEntryResponse]:
    """The proposal ledger (§9.4), read from the control log and the launch outbox: per proposal
    version, its submission, its ruling, the cycles that carried it with their outcomes (#2578),
    and its classification.

    **It is what a gate's reviewer reads** (SIP-0115 §8.5). On a goal-set Campaign each version names
    its ``backlog_item`` and ``goals_revision``, and the one a gate can be open on, its item
    ``proposed`` or ``in_increment``, carries ``goal_evidence``: the goal, the item and the expected
    results it serves, as the revision it is bound to holds them (§5.5a). A requirements Campaign's
    rows carry none of the three."""
    import dataclasses

    registry = _registry(request)
    campaign = await registry.get_campaign(campaign_id)
    evidence: dict[tuple[str, int], GateGoalEvidenceResponse] = {}
    if campaign.objective.goals is not None:
        read = await gate_goal_evidence(
            campaign, goal_sets=get_goal_set_registry(request), campaigns=registry
        )
        evidence = {key: GateGoalEvidenceResponse(**doc) for key, doc in read.items()}
    return [
        LedgerEntryResponse(
            **dataclasses.asdict(e), goal_evidence=evidence.get((e.proposal_id, e.version))
        )
        for e in ledger(
            await registry.control_log(campaign_id), await registry.launch_intents(campaign_id)
        )
    ]


@router.get("/{campaign_id}/backlog")
async def read_backlog(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> BacklogResponse:
    """A goal-set Campaign's backlog (SIP-0115 §4): each item's status derived from the control
    log and the launch outbox at the revision the Campaign reads now, its pinned one or the
    latest. Read like the ledger it is derived beside (``campaigns:read``). A Campaign naming no
    goal set has none: 404 ``CAMPAIGN_HAS_NO_GOAL_SET``."""
    registry = _registry(request)
    campaign = await registry.get_campaign(campaign_id)
    goals = campaign.objective.goals
    if goals is None:
        raise http_error(
            404,
            "CAMPAIGN_HAS_NO_GOAL_SET",
            f"campaign {campaign_id} names no goal set (objective.goals), so it has no backlog",
        )
    view, _revisions = await campaign_backlog(
        campaign, goal_sets=get_goal_set_registry(request), campaigns=registry
    )
    following = view.next_item
    return BacklogResponse(
        campaign_id=campaign_id,
        project_id=campaign.project_id,
        revision=view.revision,
        reads="pinned" if goals.pinned is not None else "current",
        next_item=following.item_id if following else None,
        done=view.done,
        items=[
            BacklogItemResponse(
                item_id=i.item_id,
                title=i.title,
                serves=list(i.serves),
                status=i.status.value,
                label=i.label,
                position=i.position,
                proposal_id=i.proposal_id,
                version=i.version,
                cycle_id=i.cycle_id,
                revision=i.revision,
                row=i.row,
                reason=i.reason,
                removed_in=i.removed_in,
                results_changed_in=i.results_changed_in,
                split_into=list(i.split_into),
                stops=i.stops,
                stop_detail=i.stop_detail,
                stop_cycle_id=i.stop_cycle_id,
            )
            for i in view.items
        ],
    )


@router.get("/{campaign_id}/assessments")
async def read_assessments(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> CampaignAssessmentsResponse:
    """How each expected result of the revision the Campaign reads now stands (SIP-0115 §5.7): the
    latest assessment in this Campaign, or the ones that conflict, derived and never stored. Per
    Campaign, as the backlog is: what makes one stale is this Campaign's acceptances. A Campaign
    naming no goal set has none: 404 ``CAMPAIGN_HAS_NO_GOAL_SET``."""
    registry = _registry(request)
    campaign = await registry.get_campaign(campaign_id)
    try:
        read = await campaign_assessments(
            campaign, goal_sets=get_goal_set_registry(request), campaigns=registry
        )
    except CampaignHasNoGoalSet as e:
        raise http_error(404, "CAMPAIGN_HAS_NO_GOAL_SET", str(e)) from e
    return CampaignAssessmentsResponse(
        campaign_id=campaign_id,
        project_id=campaign.project_id,
        revision=read.revision,
        log_seq=read.log_seq,
        results=[
            ResultStandingResponse(
                expected_result=r.expected_result,
                statement=r.result.statement,
                surface=surface_document(r.result.surface),
                standing=r.standing.value,
                assessments=[assessment_response(a) for a in r.assessments],
            )
            for r in read.results
        ],
    )


@router.post("/{campaign_id}/goal-delegation", status_code=201)
async def grant_goal_delegation(
    request: Request,
    campaign_id: str,
    body: GoalDelegationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_CONTROL)),
) -> ControlResultResponse:
    """The owner grants the operator this Campaign's goal-set curation (SIP-0115 Q41, §10c; SIP-0109
    §24dd): the row the operator's promotion, drop and split within it read. ``campaigns:control``,
    which is the owner's alone: the supervisor can create a Campaign, and must not be able to
    authorize itself on one. It moves no state, lasts the Campaign's life, and a completed Campaign
    refuses it (409 ``CONTROL_OPERATION_REFUSED``, recorded); a retry with its key replays. A
    Campaign naming no goal set has nothing to delegate: 404 ``CAMPAIGN_HAS_NO_GOAL_SET``."""
    campaign = await _registry(request).get_campaign(campaign_id)
    if campaign.objective.goals is None:
        raise http_error(
            404,
            "CAMPAIGN_HAS_NO_GOAL_SET",
            f"campaign {campaign_id} names no goal set (objective.goals), so it has nothing to "
            "delegate",
        )
    actor, role = actor_from(identity)
    try:
        transition = goal_delegation_transition(
            campaign,
            actor=actor,
            actor_role=role,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            source_ref=body.source_ref,
            expected_state=CampaignState(body.expected_state) if body.expected_state else None,
        )
    except ValueError as e:
        raise HTTPException(422, _validation(str(e))) from e
    return _result(await apply_control(request, campaign_id, transition, identity))


@router.post("/{campaign_id}/equipment-transitions", status_code=201)
async def transition_campaign_equipment(
    request: Request,
    campaign_id: str,
    body: EquipmentTransitionRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_CONTROL)),
) -> ControlResultResponse:
    """The owner's recorded transition to the equipment a refused launch found (SIP-0116 §10,
    phase 5; #3037): an ``equipment_transition`` row naming the pin it replaces, the digest it
    accepts, the changed parts and why. ``campaigns:control``, the owner's alone. It moves no
    state, and launches are held while it is written, as a re-binding holds them. Earlier
    cycles' records, frozen verifier bundles and the lesson snapshot are untouched. The owner
    then resumes, which retries the refused launch. No launch found other equipment since the
    pin: 409 ``EQUIPMENT_NOT_CHANGED``; another digest than it found: 409
    ``EQUIPMENT_DIGEST_MISMATCH``; a completed campaign: 409 ``CONTROL_OPERATION_REFUSED``. A retry
    with its key replays."""
    registry = _registry(request)
    async with get_campaign_launch(request).launches_held():
        campaign = await registry.get_campaign(campaign_id)
        log = await registry.control_log(campaign_id)
        replay = next(
            (
                e
                for e in log
                if e.operation is ControlOperation.EQUIPMENT_TRANSITION
                and e.idempotency_key == body.idempotency_key
            ),
            None,
        )
        actor, role = actor_from(identity)
        if replay is not None:
            log = [e for e in log if e.seq < replay.seq]
        try:
            transition = equipment_transition(
                campaign,
                log,
                body.to_digest,
                actor=actor,
                actor_role=role,
                reason=body.reason,
                idempotency_key=body.idempotency_key,
            )
        except TransitionRefused as e:
            raise http_error(409, e.code, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, _validation(str(e))) from e
        return _result(await apply_control(request, campaign_id, transition, identity))


@router.post("/{campaign_id}/pause")
async def pause_campaign(
    request: Request,
    campaign_id: str,
    body: ControlRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_SUPERVISE)),
) -> ControlResultResponse:
    actor, role = actor_from(identity)
    transition = _transition(ControlOperation.PAUSE, CampaignState.PAUSED, body, actor, role)
    return _result(await apply_control(request, campaign_id, transition, identity))


@router.post("/{campaign_id}/resume")
async def resume_campaign(
    request: Request,
    campaign_id: str,
    body: ResumeRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> ControlResultResponse:
    """The owner's word (§10, §17), or the supervisor's on its own pause (#1940, §24az), or the
    operator's supervisor principal's on an escalation the campaign delegated to it (§24da).

    Who may resume is read from the row that held the campaign (``owner_held``): an escalation,
    a limit's pause and the owner's pause need ``campaigns:control``. A caller on
    ``campaigns:supervise`` without it asks for a delegated resume (``_delegated_resume``): the
    escalation's class must be in the campaign's ``unattended_resume``, the resume the move that
    class permits within its limit, and the owner must hold no pause; otherwise it is refused
    403 ``RESUME_NOT_DELEGATED``, and the refusal is a control-log row. Anyone else is refused
    403 before anything is written.

    - **Paused by a limit:** the action the decision held is executed as recorded, never
      recomputed, and a launch action's intent is written in this row.
    - **Paused by the supervisor:** the campaign returns to the state it was paused from.
    - **Escalated:** the action this ruling names is executed the same way. A delegated resume's
      row says so (``delegated``, the class, the escalation and the definition hash).

    Anything else refuses the resume as stale, and the refusal is recorded.
    """

    actor, role = actor_from(identity)
    registry = _registry(request)
    log = await registry.control_log(campaign_id)
    campaign = await registry.get_campaign(campaign_id)
    held = held_action(log) if campaign.state is CampaignState.PAUSED else None
    named = None
    if body.action is not None:
        try:
            named = PendingAction(body.action)
        except ValueError as e:
            raise HTTPException(422, _validation(f"unknown action {body.action!r}")) from e
    held_by_owner = owner_held(campaign, log)
    delegated: dict | None = None
    if held_by_owner is not None and not holds_scopes(request, Scope.CAMPAIGNS_CONTROL):
        if not holds_scopes(request, Scope.CAMPAIGNS_SUPERVISE):
            raise ResumeReservedToOwner(campaign_id, held_by_owner)
        delegated = await _delegated_resume(
            request, campaign, log, body, identity, held=held_by_owner, action=named
        )

    refused = escalated_by_a_refused_launch(campaign, log)
    if refused is not None:
        refused_from, launch_id = refused
        # #1971: the cycle-create path refused the launch, which is still pending. The owner's
        # word returns the campaign to the state it was written from, and the drain re-attempts
        # it: launched if what refused it is fixed, escalated again if not. An action would write
        # a second launch beside the pending one.
        if named is not None:
            raise HTTPException(
                422,
                _validation(
                    "the refused launch is still pending: resume without an action to retry it "
                    "once what refused it is fixed, or abort the campaign"
                ),
            )
        transition = _transition(
            ControlOperation.RESUME,
            refused_from,
            body,
            actor,
            role,
            expected_state=CampaignState.ESCALATED,
        )
        result = await apply_control(
            request, campaign_id, _with_delegation(transition, delegated), identity
        )
        launched = await _retry_launch(request, launch_id, result)
        return await _after_drain(request, result, launched, launch_id=launch_id)
    if campaign.state is CampaignState.ESCALATED and named is None:
        if escalated_by_a_blocked_launch(campaign, log):
            # §9.3 (#1802): the launch it escalated over is still pending. The owner's word
            # returns it to launch_blocked, re-attempted at once and counted afresh.
            transition = _transition(
                ControlOperation.RESUME,
                CampaignState.LAUNCH_BLOCKED,
                body,
                actor,
                role,
                expected_state=CampaignState.ESCALATED,
            )
            return _result(
                await apply_control(
                    request, campaign_id, _with_delegation(transition, delegated), identity
                )
            )
        raise HTTPException(422, _validation("an escalated campaign resumes on a named action"))
    if held is not None and named is not None and named is not held:
        raise HTTPException(
            422, _validation(f"the held action is {held}; a resume executes it as recorded")
        )
    action = held or (named if campaign.state is CampaignState.ESCALATED else None)
    if action is not None:
        try:
            transition = await get_campaign_progress(request).owner_action(
                campaign,
                action,
                held=held is not None,
                actor=actor,
                actor_role=role,
                reason=body.reason,
                idempotency_key=body.idempotency_key,
            )
        except CannotLaunch as e:
            raise HTTPException(422, _validation(str(e))) from e
        result = await apply_control(
            request, campaign_id, _with_delegation(transition, delegated), identity
        )
        return await _after_drain(request, result, await launch_pending(request, result))
    paused_from = _paused_from(log)
    target = (
        paused_from if campaign.state is CampaignState.PAUSED and paused_from else campaign.state
    )
    transition = _transition(
        ControlOperation.RESUME,
        target,
        body,
        actor,
        role,
        expected_state=CampaignState.PAUSED,
    )
    return _result(
        await apply_control(request, campaign_id, _with_delegation(transition, delegated), identity)
    )


@router.get("/{campaign_id}/lease")
async def get_lease(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> LeaseResponse | None:
    """The box's lease (§9.3; #1802), or ``null`` before any was recorded. The box is one, so
    every campaign reads the same lease; the campaign must exist."""
    await _registry(request).get_campaign(campaign_id)
    lease = await _registry(request).box_lease()
    return LeaseResponse.of(lease, datetime.now(UTC)) if lease is not None else None


@router.post("/{campaign_id}/lease")
async def acquire_lease(
    request: Request,
    campaign_id: str,
    body: LeaseRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_SUPERVISE)),
) -> LeaseResultResponse:
    """The supervisor takes the box for this campaign's increment gate (§9.3).

    Refused, and recorded, outside the gate (``gate_not_open``), while any run is in flight on
    the box (``run_in_flight``), or while another supervisor holds it (``box_held``). While it
    holds the box, every cycle launch is refused and every run start waits.
    """

    campaign = await _registry(request).get_campaign(campaign_id)
    if body.expires_in_s > campaign.policy.lease_expiry_s:
        raise HTTPException(
            422,
            _validation(
                f"expires_in_s {body.expires_in_s} exceeds the policy's lease_expiry_s "
                f"{campaign.policy.lease_expiry_s}"
            ),
        )
    actor, role = actor_from(identity)
    transition = _lease_transition(
        ControlOperation.LEASE_ACQUIRE,
        body,
        actor,
        role,
        {"held_by": actor, "expires_in_s": body.expires_in_s},
    )
    runs = await get_box_reader(request).runs_in_flight()
    return await _change_lease(request, campaign_id, transition, identity, runs)


@router.post("/{campaign_id}/lease/release")
async def release_lease(
    request: Request,
    campaign_id: str,
    body: ControlRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_SUPERVISE)),
) -> LeaseResultResponse:
    """The supervisor gives the box back, its models unloaded (§9.3). Only the holder of a live
    lease may; an expired lease holds nothing, and releasing it records the return."""
    actor, role = actor_from(identity)
    transition = _lease_transition(
        ControlOperation.LEASE_RELEASE, body, actor, role, {"held_by": actor}
    )
    return await _change_lease(request, campaign_id, transition, identity, ())


def _lease_transition(
    operation: ControlOperation, body: ControlRequest, actor: str, role: str, binding: dict
) -> CampaignTransition:
    return CampaignTransition(
        operation=operation,
        actor=actor,
        actor_role=role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        next_state=None,
        binding=binding,
    )


async def _change_lease(
    request: Request,
    campaign_id: str,
    transition: CampaignTransition,
    identity: Identity | None,
    runs_in_flight: tuple[str, ...],
) -> LeaseResultResponse:
    registry = _registry(request)
    try:
        result = await registry.change_box_lease(
            campaign_id, transition, runs_in_flight=runs_in_flight
        )
    except ControlOperationRefused as refused:
        _project_to_audit(request, refused.entry, identity)
        raise
    _project(request, result, identity)
    lease = await registry.box_lease()
    return LeaseResultResponse(
        entry=_entry(result.entry),
        replayed=result.replayed,
        lease=LeaseResponse.of(lease, datetime.now(UTC)),
    )


def _require_profiles(policy: CampaignPolicy) -> None:
    """Every request profile the policy names must exist, and the proposal profile must reach
    the increment ruling: a campaign whose launches could never be built, or whose increments
    could never be ruled, is refused at its creation, not discovered at its first launch."""
    # deferred (pair): api and contracts would import each other at load
    from squadops.contracts.cycle_request_profiles import load_profile

    profiles = {}
    for field in ("calibration_profile", "proposal_profile"):
        try:
            profiles[field] = load_profile(getattr(policy, field))
        except FileNotFoundError as e:
            raise ValueError(f"policy.{field}: {e}") from e
    # The increments are launched from the proposal profile: one that never reaches the ruling
    # would escalate every increment the campaign proposes.
    refusal = increment_sequence_refusal(profiles["proposal_profile"].defaults)
    if refusal:
        raise ValueError(f"policy.proposal_profile {policy.proposal_profile!r}: {refusal}")


def _require_scripts(policy: CampaignPolicy, library: ScriptLibrary) -> None:
    """§24dt: every script a scripted campaign names is one this deploy holds, at the version the
    campaign pins, so a campaign that could never answer a launch is refused at its creation and
    not at its first cycle. Which squad reads them is the cycle-create preflight's check, at each
    launch (``scripted_squad_decision``)."""
    for position, named in enumerate(policy.llm_scripts, start=1):
        try:
            library.resolve(ScriptReference.parse(named))
        except LLMScriptError as e:
            raise ValueError(f"policy.llm_scripts entry {position}: {e}") from e


async def _require_skillsets(request: Request, policy: CampaignPolicy) -> None:
    """§24ed: the squad a campaign names carries the skillsets its development profile requires
    (SIP-0116 §9), decided as each launch's own preflight decides it and refused in its words, so
    a campaign whose every launch would be refused is refused at its creation. A policy naming no
    development profile is left to its launches, as before."""
    if policy.development_profile is None:
        return
    try:
        squad = await get_squad_profile_port(request).get_profile(policy.squad_profile)
    except ProfileNotFoundError as e:
        raise ValueError(f"policy.squad_profile: {e}") from e
    decision = skillset_coverage_decision(
        squad, {"development_profile": policy.development_profile}, packaged_skillsets()
    )
    if decision.blocking:
        raise ValueError(
            f"policy.development_profile {policy.development_profile!r}: "
            + " ".join(finding.message for finding in decision.blocking)
        )


async def _materialize_after_close(request: Request, campaign_id: str) -> None:
    """A closed campaign's package (§14). The close is committed whatever happens here; a
    failure is logged loudly, and ``POST …/package`` materializes it later from the same
    records."""
    try:
        await get_campaign_progress(request).materialize_package(campaign_id)
    except Exception:
        logger.exception("campaign_package_not_materialized", extra={"campaign_id": campaign_id})


async def _retry_launch(request: Request, launch_id: str, result: TransitionResult) -> list[str]:
    """After the owner's resume of a refused launch (#1971): drain, so the pending intent is
    attempted again now, and name its cycle when it launched. When it was refused again it names
    none, and the drain's own row has escalated the campaign anew. A replay drains nothing."""

    if result.replayed:
        return []
    await get_campaign_launch(request).drain()
    intent = await _registry(request).get_launch_intent(launch_id)
    return [intent.cycle_id] if intent.cycle_id else []


def _escalation(e: Escalation) -> EscalationResponse:
    return EscalationResponse(
        escalation_id=e.escalation_id,
        cycle_id=e.cycle_id,
        run_id=e.run_id,
        gate_name=e.gate_name,
        state=str(e.state),
        opened_at=e.opened_at,
        failed=[{"condition": c, "reading": r} for c, r in e.failed],
        questions=list(e.questions),
        decision_ids=list(e.decision_ids),
        closed_by=e.closed_by,
        closed_at=e.closed_at,
        answers=dict(e.answers),
        answered_by=e.answered_by,
        answered_at=e.answered_at,
        kind=str(e.kind),
        hold_class=e.hold_class,
    )


def _validation(message: str) -> dict:
    return error_body("VALIDATION_ERROR", message)


@router.post("/{campaign_id}/abort")
async def abort_campaign(
    request: Request,
    campaign_id: str,
    body: ControlRequest,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> ControlResultResponse:
    """Abort: terminal (§12a). Every cycle the campaign launched that has not ended is
    cancelled by the existing cancel path, and no continuation follows. A repository-backed
    campaign's abort row records its contribution, as a terminal decision's does: derived under
    the Campaign's lock, from the log as the row commits on it. It opens nothing (§24dc)."""
    actor, role = actor_from(identity)
    transition = dataclasses.replace(
        _transition(
            ControlOperation.ABORT,
            CampaignState.COMPLETED,
            body,
            actor,
            role,
            outcome=CampaignOutcome.ABORTED,
        ),
        repository_backed=await _repository_backed(request, campaign_id),
    )
    result = await apply_control(request, campaign_id, transition, identity)
    cancelled = await _cancel_launched_cycles(request, campaign_id)
    # #3236 (SIP-0117 R5.30): and the Campaign's own remote operations, whatever cycle asked for
    # them. A cycle that had ended is cancelled by nothing above, and a play it left out ran on.
    operations_cancelled = await cancel_owned_remote_operations(
        request,
        ORIGIN_CAMPAIGN,
        campaign_id,
        because=owner_ended(ORIGIN_CAMPAIGN, campaign_id),
        final=True,
    )
    if not result.replayed:
        await _materialize_after_close(request, campaign_id)
    return _result(result, cancelled_cycles=cancelled, operations_cancelled=operations_cancelled)


async def _repository_backed(request: Request, campaign_id: str) -> bool:
    """Whether the abort's row says what is due (§24dc) though the Campaign has no branch yet: its
    Project has a repository. A Project that can't be found has no contribution to name, and never
    blocks the abort: a Campaign with a branch is read as repository-backed from its log."""
    campaign = await _registry(request).get_campaign(campaign_id)
    try:
        project = await get_project_registry(request).get_project(campaign.project_id)
    except ProjectNotFoundError:
        return False
    return project.source is not None


@router.get("/{campaign_id}/model-use")
async def read_model_use(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> CampaignModelUseResponse:
    """The calls and tokens the Campaign's cycles have used so far, as its budget counts them."""

    intents = await _registry(request).launch_intents(campaign_id)
    cycles = await campaign_model_use(intents, get_cycle_registry(request))
    by_type = summed(cycles)
    return CampaignModelUseResponse(
        campaign_id=campaign_id,
        total=_model_use(sum(by_type.values(), UsageTotals())),
        by_task_type={task_type: _model_use(by_type[task_type]) for task_type in sorted(by_type)},
        cycles=[
            CycleModelUseResponse(
                cycle_id=used.cycle_id,
                cycle_kind=used.kind.value,
                total=_model_use(used.total),
                runs_without_a_record=list(used.runs_without_a_record),
                tasks_unreported=used.tasks_unreported,
            )
            for used in cycles
        ],
    )


def _model_use(totals: UsageTotals) -> ModelUseDTO:
    return ModelUseDTO(**dataclasses.asdict(totals))


@router.post("/{campaign_id}/package")
async def materialize_package(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_MANAGE)),
) -> PackageMaterializedResponse:
    """Materialize the campaign's evidence package and digest now (§14, #1710): a projection
    of its records, idempotent by identity. A campaign's close materializes it on its own."""

    await _registry(request).get_campaign(campaign_id)  # 404 before anything is written
    pkg_identity, package_id, digest_id = await get_campaign_progress(request).materialize_package(
        campaign_id
    )
    return PackageMaterializedResponse(
        identity=pkg_identity, package_artifact_id=package_id, digest_artifact_id=digest_id
    )


@router.get("/{campaign_id}/package")
async def read_package(
    request: Request,
    campaign_id: str,
    identity: Identity | None = Depends(require_scopes(Scope.CAMPAIGNS_READ)),
) -> PackageDigestResponse:
    """The latest stored evidence package's identity and its digest (the morning read)."""

    campaign = await _registry(request).get_campaign(campaign_id)
    vault = get_artifact_vault(request)
    digests = sorted(
        (
            r
            for r in await vault.list_artifacts(
                project_id=campaign.project_id, artifact_type=EVIDENCE_ARTIFACT_TYPE
            )
            if r.metadata.get("campaign_id") == campaign_id and r.metadata.get("part") == "digest"
        ),
        key=lambda r: str(r.created_at),
    )
    if not digests:
        raise HTTPException(
            404,
            {
                "error": {
                    "code": "PACKAGE_NOT_FOUND",
                    "message": f"campaign {campaign_id} has no evidence package yet",
                    "details": None,
                }
            },
        )
    ref, content = await vault.retrieve(digests[-1].artifact_id)
    return PackageDigestResponse(
        identity=ref.metadata.get("identity"),
        digest_artifact_id=ref.artifact_id,
        digest=content.decode("utf-8"),
    )


# ---------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------


def _transition(
    operation: ControlOperation,
    next_state: CampaignState,
    body: ControlRequest,
    actor: str,
    role: str,
    *,
    expected_state: CampaignState | None = None,
    outcome: CampaignOutcome | None = None,
) -> CampaignTransition:
    stated = CampaignState(body.expected_state) if body.expected_state else None
    try:
        return CampaignTransition(
            operation=operation,
            actor=actor,
            actor_role=role,
            reason=body.reason,
            idempotency_key=body.idempotency_key,
            next_state=next_state,
            outcome=outcome,
            expected_state=stated or expected_state,
        )
    except ValueError as e:
        raise HTTPException(422, _validation(str(e))) from e


def _paused_from(log: list[ControlLogEntry]) -> CampaignState | None:
    """The state a resume returns the campaign to: the one the latest applied row into
    ``paused`` moved it out of, or ``awaiting_ruling`` when its proposal was submitted to the
    increment gate during the pause (the gate opened while the campaign held, §9.2)."""
    gate_opened = False
    for entry in reversed(log):
        if entry.outcome is not ControlOutcome.APPLIED:
            continue
        if entry.operation is ControlOperation.SUBMIT and entry.prior_state is CampaignState.PAUSED:
            gate_opened = True
        elif (
            entry.next_state is CampaignState.PAUSED
            and entry.prior_state is not CampaignState.PAUSED
        ):
            if gate_opened and entry.prior_state is CampaignState.AT_PROPOSAL:
                return CampaignState.AWAITING_RULING
            return entry.prior_state
    return None


async def _cancel_launched_cycles(request: Request, campaign_id: str) -> list[str]:
    """Cancel, by the existing path, each cycle the campaign launched that has not ended."""

    cycles = get_cycle_registry(request)
    cancelled: list[str] = []
    for intent in await _registry(request).launch_intents(campaign_id):
        if intent.cycle_id is None:
            continue
        cycle = await cycles.get_cycle(intent.cycle_id)
        # #2214: ended as the cycle route reads it, workloads included. The latest run alone
        # reads a cycle waiting between workloads (its proposal done, its framing pending) as
        # completed, and the abort left it active.
        # #3201: and its recorded ending, so a cycle the campaign ended at the gate, whose later
        # workloads are still pending, isn't read active and cancelled long after it ended.
        status = await read_status_of(cycles, cycle)
        if status in _TERMINAL_CYCLE:
            continue
        await cancel_cycle_by_the_existing_path(request, cycle.project_id, cycle.cycle_id)
        cancelled.append(cycle.cycle_id)
    return cancelled


def _campaign(c: Campaign) -> CampaignResponse:
    return CampaignResponse(
        campaign_id=c.campaign_id,
        project_id=c.project_id,
        objective=CampaignObjectiveDTO(
            statement=c.objective.statement,
            allowed_scope=list(c.objective.allowed_scope),
            measurement=c.objective.measurement,
            target_accepted_increments=c.objective.target_accepted_increments,
            work_class=(
                WorkClassDTO.model_validate(
                    {
                        "prd_tier": c.objective.work_class.prd_tier,
                        "attendance": c.objective.work_class.attendance,
                    }
                )
                if c.objective.work_class
                else None
            ),
            requirements=c.objective.requirements,
            goals=(
                CampaignGoalsDTO.model_validate(
                    {"goal_set": c.objective.goals.goal_set, "revision": c.objective.goals.revision}
                )
                if c.objective.goals
                else None
            ),
            stop_when="backlog_done" if c.objective.stop_when == StopWhen.BACKLOG_DONE else None,
        ),
        policy=CampaignPolicyDTO(
            **{f: getattr(c.policy, f) for f in CampaignPolicyDTO.model_fields}
        ),
        state=str(c.state),
        outcome=str(c.outcome) if c.outcome else None,
        created_at=c.created_at,
        created_by=c.created_by,
        updated_at=c.updated_at,
        accepted=(
            AcceptedTreeDTO(
                identity=c.accepted.identity,
                cycle_id=c.accepted.cycle_id,
                calibration_record_id=c.accepted.calibration_record_id,
                commit=c.accepted.commit,
            )
            if c.accepted
            else None
        ),
    )


def _entry(e: ControlLogEntry) -> ControlLogEntryResponse:
    return ControlLogEntryResponse(
        entry_id=e.entry_id,
        campaign_id=e.campaign_id,
        seq=e.seq,
        operation=str(e.operation),
        actor=e.actor,
        actor_role=e.actor_role,
        reason=e.reason,
        target=e.target,
        idempotency_key=e.idempotency_key,
        binding=dict(e.binding),
        outcome=str(e.outcome),
        refusal=str(e.refusal) if e.refusal else None,
        prior_state=str(e.prior_state) if e.prior_state else None,
        next_state=str(e.next_state),
        committed_at=e.committed_at,
        launch_id=e.launch_id,
    )


def _result(
    result: TransitionResult,
    cancelled_cycles: list[str] | None = None,
    launched_cycles: list[str] | None = None,
    operations_cancelled: OwnedCancel | None = None,
):
    operations_cancelled = operations_cancelled or OwnedCancel(0)
    return ControlResultResponse(
        campaign=_campaign(result.campaign),
        entry=_entry(result.entry),
        replayed=result.replayed,
        cancelled_cycles=cancelled_cycles or [],
        launched_cycles=launched_cycles or [],
        remote_operations_cancelled=operations_cancelled.reached,
        remote_operations_cancel_failure=operations_cancelled.failure,
    )


async def _after_drain(
    request: Request,
    result: TransitionResult,
    launched: list[str],
    *,
    launch_id: str | None = None,
) -> ControlResultResponse:
    """What an operation that launches left once its own drain ran (#2621). The drain may have
    refused the launch and escalated the campaign, so the campaign is read again, and that
    refusal's row is named beside the operation's own: the answer never reads as started while
    the campaign waits on the owner. ``launch_id`` is the launch retried, else the row's own."""
    registry = _registry(request)
    campaign = await registry.get_campaign(result.campaign.campaign_id)
    launch_id = launch_id or (result.intent.launch_id if result.intent is not None else None)
    refused = None
    if not launched and launch_id is not None:
        log = await registry.control_log(campaign.campaign_id)
        escalated = escalated_by_a_refused_launch(campaign, log)
        if escalated is not None and escalated[1] == launch_id:
            refused = [
                e
                for e in log
                if e.operation is ControlOperation.LAUNCH_REFUSED and e.target == launch_id
            ][-1]
    return ControlResultResponse(
        campaign=_campaign(campaign),
        entry=_entry(result.entry),
        replayed=result.replayed,
        launched_cycles=launched,
        refused_launch=_entry(refused) if refused is not None else None,
    )
