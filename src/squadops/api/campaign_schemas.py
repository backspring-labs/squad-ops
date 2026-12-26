"""Campaign API DTOs (SIP-0109 §13, #1799).

The wire shapes of ``/api/v1/campaigns``. Every policy field is required: a limit is set from
its basis and recorded, never defaulted (the 2.0 plan's limits ruling). The actor and role of a
control operation are never fields here — they come from the caller's verified token.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_serializer

from squadops.api.cycle_schemas import ProposalBindingDTO
from squadops.campaigns.models import PlanGate


class WorkClassDTO(BaseModel):
    """SIP-0113 §4.6 (the owner's ruling of 2026-10-18): the class the campaign's work belongs
    to, declared, never inferred. With the target (the increment count), what AOR groups by."""

    model_config = ConfigDict(extra="forbid")

    prd_tier: Literal["core", "tier-1", "tier-2", "tier-3"]
    attendance: Literal["attended", "unattended"]


class CampaignGoalsDTO(BaseModel):
    """SIP-0115 §5.1 (SIP-0109 §24cy): the goal set a repository-backed Campaign works through, in
    place of a requirements source. ``goal_set`` is the Campaign's Project's id (a Project has
    one, Q44); ``revision`` pins one revision for the Campaign's life, or reads ``current``."""

    model_config = ConfigDict(extra="forbid")

    goal_set: str
    revision: int | Literal["current"]


class CampaignObjectiveDTO(BaseModel):
    #: §24fj: an unknown field is refused here and in the policy, as in the request that holds them.
    #: A misspelled optional field was dropped, and the campaign created without it.
    model_config = ConfigDict(extra="forbid")

    statement: str
    allowed_scope: list[str] = Field(default_factory=list)
    measurement: str
    #: §24ah: the accepted increments that meet the objective, read by §10 row 3. Required of a
    #: new campaign; ``None`` reads back only for one stored before the field existed.
    target_accepted_increments: int | None
    #: SIP-0113 §4.6: required of a new campaign, as the target is; ``None`` reads back only for
    #: one stored before the field existed.
    work_class: WorkClassDTO | None = None
    #: SIP-0109 §24bv point 5 (D10 point 3): a repository-backed Project's requirements source,
    #: ``repo:file:<path>@current`` or a stored artifact's id. Required at creation for one, and
    #: refused for a sample application.
    requirements: str | None = None
    #: SIP-0115 §5.1: a repository-backed Project's goal set, named in place of ``requirements``
    #: and never beside it.
    goals: CampaignGoalsDTO | None = None
    #: SIP-0115 §5.6: ``backlog_done``, read at §10 row 3 beside the target. Only with ``goals``.
    stop_when: Literal["backlog_done"] | None = None


class CampaignPolicyDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_cycles: int
    max_elapsed_s: int
    budget_tokens: int
    max_repair_cycles_per_increment: int
    max_retry_cycles_per_increment: int
    max_proposal_run_retries: int
    max_proposal_revisions: int
    max_rejected_proposals_in_row: int
    max_unaccepted_increments: int
    ruling_bound_s: int
    lease_expiry_s: int
    launch_blocked_interval_s: int
    launch_blocked_attempts: int
    calibration_profile: str
    proposal_profile: str
    squad_profile: str
    #: §24bj: required, so a definition that does not declare it is refused at creation.
    plan_gate: PlanGate
    #: §24bs (#2443): the stack every cycle the campaign launches builds on. Omitted, it is the
    #: campaign profiles' own.
    stack: str | None = None
    #: §24da (the 2.6 plan's D6): the escalation classes the operator's supervisor principal may
    #: resume on its own (``plan_gate``, ``in_cycle_failure``, ``launch_blocked``). Omitted or
    #: empty, nothing is delegated. An unknown class is refused at creation.
    unattended_resume: list[str] = []
    #: §24dt (#2892): a scripted campaign's scripts, one ``<name>@<version>`` per cycle it
    #: launches, in launch order. Each must be a script this deploy holds at that version, or the
    #: creation is refused. Omitted or empty, the campaign names no script.
    llm_scripts: list[str] = []
    #: §24ed (#3157): the development profile a repository-backed Project's product is developed
    #: under, named by the operator and carried by every cycle the campaign launches. Omitted,
    #: each cycle derives it from the product. Refused with ``stack``, on a sample application,
    #: for a name this deploy doesn't hold, and on a squad that lacks a skillset it requires.
    development_profile: str | None = None
    #: §24fv (#3541): the inference engine is the campaign's own while it is live: it answers the
    #: squad and the campaign's supervisor alone, and no other cycle is launched beside it. Omitted,
    #: the engine is shared.
    engine_reserved: bool = False


class CampaignDefinitionDTO(BaseModel):
    """The file a campaign is created from (#1954): its path as given, and its bytes' sha256."""

    path: str
    sha256: str


class CampaignCreateRequest(BaseModel):
    """A new campaign, in ``draft``. Starting it (its calibration cycle) is a later operation."""

    #: Contract 2: an unknown field is refused, so a misspelled ``scenario_suit`` is not a
    #: campaign created with no suite pinned (#2448's review).
    model_config = ConfigDict(extra="forbid")

    project_id: str
    objective: CampaignObjectiveDTO
    policy: CampaignPolicyDTO
    reason: str
    #: The caller's retry key: the same key and content replays the creation.
    idempotency_key: str
    #: Optional: a caller that retries passes the id it minted, so a retry names the same campaign.
    campaign_id: str | None = None
    #: Optional (#1954): the definition file, recorded on the creation row. ``campaigns create
    #: --file`` always sends it; a caller with no file sends none.
    definition: CampaignDefinitionDTO | None = None
    #: SIP-0113 §4.7, phase 1 (#2413; SIP-0109 §24bt): the digest of an approved held-out scenario
    #: suite, pinned on the campaign in Outcome Evaluation's own record. No SIP-0109 decision reads
    #: it. Optional: a campaign created without one is evaluated by no suite.
    scenario_suite: str | None = None


class CampaignCheckResponse(BaseModel):
    """A definition the creation would take (§24fj, #3549), as SquadOps reads it: every field, the
    omitted ones at the value the campaign would have. No campaign exists."""

    project_id: str
    objective: CampaignObjectiveDTO
    policy: CampaignPolicyDTO


class ControlRequest(BaseModel):
    """A control operation's caller-supplied part: why, under which key, and on which state."""

    reason: str
    idempotency_key: str
    #: The state the caller acted on; a campaign that has moved since refuses the operation.
    expected_state: str | None = None


class ResumeRequest(ControlRequest):
    """The owner's word (§10). A paused campaign resumes into its held action, or where it was;
    an escalated one resumes on the action named here: ``propose``, ``abandon_and_propose``,
    ``repair`` or ``retry`` (stopping it is ``abort``)."""

    action: str | None = None


class LeaseRequest(ControlRequest):
    """The supervisor takes the box at the increment gate (§9.3; #1802). ``expires_in_s`` is
    how long it holds it, at most the campaign policy's ``lease_expiry_s``: a supervisor that
    crashes cannot hold the box forever. Asking again before it expires renews it."""

    expires_in_s: int = Field(gt=0)


class LeaseResponse(BaseModel):
    """The box's lease: who holds it, for which campaign, until when. A deploy's (§24fu) has no
    ``expires_at``: it ends when the deploy service gives it back."""

    holder: str
    held_by: str
    campaign_id: str | None
    acquired_at: datetime
    expires_at: datetime | None
    #: Whether the supervisor holds the box now (a supervisor's lease past its expiry does not).
    supervisor_holds: bool
    #: §24dw: whether the operator holds it now, outside every campaign.
    operator_holds: bool
    #: §24fu: whether a deploy holds it, and which: the deploy service's own record id.
    deploy_holds: bool
    deploy_id: str | None
    #: When the deploy is overdue, and whether it is now. The hold goes on past it.
    overdue_at: datetime | None
    overdue: bool
    #: When the runs were read again after the deploy took the box and none was left. ``null`` while
    #: the hold is provisional, and for every other holder.
    confirmed_at: datetime | None

    @classmethod
    def of(cls, lease: Any, now: datetime) -> LeaseResponse:
        return cls(
            holder=str(lease.holder),
            held_by=lease.held_by,
            campaign_id=lease.campaign_id,
            acquired_at=lease.acquired_at,
            expires_at=lease.expires_at,
            supervisor_holds=lease.supervisor_holds(now),
            operator_holds=lease.operator_holds(now),
            deploy_holds=lease.deploy_holds(),
            deploy_id=lease.deploy_id,
            overdue_at=lease.overdue_at,
            overdue=lease.overdue(now),
            confirmed_at=lease.confirmed_at,
        )


class LeaseResultResponse(BaseModel):
    """An applied (or replayed) lease change: its control-log row and the lease it left."""

    entry: ControlLogEntryResponse
    replayed: bool
    lease: LeaseResponse


class GoalDelegationRequest(ControlRequest):
    """The owner's grant of a Campaign's goal-set curation to the operator (SIP-0115 Q41, §10c):
    ``source_ref`` is where the decision came from, when a conversation (§6): a link, never its
    content."""

    model_config = ConfigDict(extra="forbid")

    source_ref: str | None = Field(default=None, min_length=1, max_length=2000)


class EquipmentTransitionRequest(BaseModel):
    """The owner's transition to the equipment a refused launch found (SIP-0116 phase 5): its
    digest, as the refusal named it, why, and under which key."""

    model_config = ConfigDict(extra="forbid")

    to_digest: str = Field(min_length=1)
    reason: str
    idempotency_key: str


class ContributionDismissalRequest(BaseModel):
    """The owner's "this work won't land" on a closed, unmerged contribution (SIP-0109 §24dg):
    why, under which key, and where the decision came from, when a conversation."""

    model_config = ConfigDict(extra="forbid")

    reason: str
    idempotency_key: str
    source_ref: str | None = Field(default=None, min_length=1, max_length=2000)


class ClassificationRequest(ControlRequest):
    """The supervisor's classification of what went wrong with one proposal version (§9.4)."""

    proposal_id: str
    version: int
    classification: str


class EscalationAnswerRequest(BaseModel):
    """A late answer to an expired or cancelled escalation (SIP-0109 §24bj, §24bm): one answer per
    decision it answers, by the decision's id, never one text for several. One record per
    escalation: its key is the escalation's own, so a retry of the same answers replays it and
    different ones are refused."""

    answers: dict[str, str] = Field(min_length=1)
    reason: str
    #: Who answered, as a gate decision records it (#812, #2305): an agent answering with a
    #: person's credentials is invisible to the token, so it says so. Omitted, the token's own
    #: identity type is recorded.
    answered_by_kind: Literal["human", "agent"] | None = None


class EscalationResponse(BaseModel):
    """One escalation, as the control log holds it (§24bj, §24bk): a plan gate the tier couldn't
    approve, or a cycle held on its instruction bindings (§24bw), whose unresolved records stand
    in ``failed`` (the reference as ``condition``, its reason as ``reading``)."""

    escalation_id: str
    cycle_id: str
    run_id: str
    gate_name: str
    state: str
    opened_at: datetime
    failed: list[dict[str, str]]
    questions: list[str]
    decision_ids: list[str]
    closed_by: str | None
    closed_at: datetime | None
    answers: dict[str, str]
    answered_by: str | None
    answered_at: datetime | None
    #: §24bw: ``plan_review`` or ``binding_hold``, and a hold's cause class (``store``, ``input``).
    kind: str = "plan_review"
    hold_class: str | None = None


class AcceptedTreeDTO(BaseModel):
    """The accepted tree's identity and the one thing it names (§24cc): the cycle whose candidate
    it is, or, on a repository-backed Project, the calibration record whose commit it is. On such
    a Project, ``commit`` is the head of the campaign's branch (§24bv point 2)."""

    identity: str
    cycle_id: str | None = None
    calibration_record_id: str | None = None
    commit: str | None = None


class SubmittedProposalDTO(BaseModel):
    """The proposal a Campaign last submitted to its increment gate (SIP-0109 §9.2, §24fm): what
    a ruling at that gate is checked against. A client sends ``binding`` back as the ruling's
    ``binding``, to the gate of ``run_id`` in ``cycle_id``, and an approval sends ``gaps`` back
    as its ``accepted_gaps`` (§24ek). It stays the Campaign's after its ruling, until the next
    proposal is submitted."""

    binding: ProposalBindingDTO
    cycle_id: str
    run_id: str
    #: The ids of the coverage gaps the proposal declares, in its own order. Empty when it
    #: declares none, and for a proposal submitted before gaps were declared (§24ek).
    gaps: list[str]


class CampaignResponse(BaseModel):
    campaign_id: str
    project_id: str
    objective: CampaignObjectiveDTO
    policy: CampaignPolicyDTO
    state: str
    outcome: str | None
    created_at: datetime
    created_by: str
    updated_at: datetime
    #: The accepted tree every increment is proposed against; ``None`` until the calibration
    #: cycle's tree is promoted.
    accepted: AcceptedTreeDTO | None = None
    #: §24fm: the proposal last submitted to the increment gate; ``None`` before the first. At
    #: the answer's top level, since a client compares ``objective`` and ``policy`` with the
    #: definition it launched.
    proposal: SubmittedProposalDTO | None = None


class ControlLogEntryResponse(BaseModel):
    entry_id: str
    campaign_id: str
    seq: int
    operation: str
    actor: str
    actor_role: str
    reason: str
    target: str | None
    idempotency_key: str
    binding: dict[str, Any]
    outcome: str
    refusal: str | None
    prior_state: str | None
    next_state: str
    committed_at: datetime
    launch_id: str | None


class GateGoalEvidenceResponse(BaseModel):
    """What a gate's reviewer judges a goal-set increment against (SIP-0115 §8.5): the goal, the
    backlog item and the expected results it serves, in the goal set's own document shape, as the
    revision the proposal is bound to holds them."""

    goal: str
    item: dict[str, Any]
    expected_results: list[dict[str, Any]]


#: A ledger row's fields only a goal-set Campaign has. Left out when unset, so a requirements
#: Campaign's rows, which a reviewer's bounded request carries whole, are as they were.
_GOAL_SET_ROW_FIELDS = ("backlog_item", "goals_revision", "goal_evidence")


class LedgerEntryResponse(BaseModel):
    """One proposal version in the ledger (§9.4): its submission, then its ruling, its cycle's
    outcome and its classification as each is recorded."""

    proposal_id: str
    version: int
    content_hash: str
    baseline_tree: str
    cycle_id: str
    run_id: str
    submitted_at: str
    ruling: dict[str, Any] | None = None
    outcome: dict[str, Any] | None = None
    classification: dict[str, Any] | None = None
    #: #2578 part 4: each cycle that carried the version, in launch order, with its deciding row.
    cycles: list[dict[str, Any]] = Field(default_factory=list)
    #: SIP-0115 §8.5, a goal-set Campaign only: the item this version serves and the revision it
    #: is bound to, on every row; ``goal_evidence`` while an open gate can be on it.
    backlog_item: str | None = None
    goals_revision: int | None = None
    goal_evidence: GateGoalEvidenceResponse | None = None

    @model_serializer(mode="wrap")
    def _without_unset_goal_fields(self, handler):
        return {
            k: v for k, v in handler(self).items() if k not in _GOAL_SET_ROW_FIELDS or v is not None
        }


class BacklogItemResponse(BaseModel):
    """One goal-set backlog item as the Campaign stands on it (SIP-0115 §4), derived from its
    control log, never stored."""

    item_id: str
    title: str
    serves: list[str]
    #: ``pending``, ``proposed``, ``in_increment``, ``accepted``, ``abandoned`` or ``removed``.
    status: str
    #: The status as SIP-0115 writes it: ``accepted (removed in r4)``, say.
    label: str
    #: Its place in the revision read's order, from 1; ``None`` when that revision dropped it.
    position: int | None
    proposal_id: str | None = None
    version: int | None = None
    cycle_id: str | None = None
    #: The goal-set revision the proposal that last named it was created under.
    revision: int | None = None
    row: int | None = None
    reason: str | None = None
    removed_in: int | None = None
    results_changed_in: int | None = None
    #: Dropped by a split (SIP-0115 §5.5a): the items that took its place; empty otherwise.
    split_into: list[str] = []
    #: SIP-0109 §24fc: the proposal runs in a row a skill stopped before any proposal for this
    #: item was submitted, what the last one stopped on, and its cycle. The item stays pending.
    stops: int = 0
    stop_detail: str | None = None
    stop_cycle_id: str | None = None


class BacklogResponse(BaseModel):
    """A goal-set Campaign's backlog (SIP-0115 §4, §8.1; SIP-0109 §24cy): the revision it reads
    now, each item's derived status, the next eligible item and whether the backlog is done."""

    campaign_id: str
    project_id: str
    revision: int
    #: ``current`` (the latest at each read) or ``pinned``.
    reads: Literal["current", "pinned"]
    next_item: str | None
    done: bool
    items: list[BacklogItemResponse]


class ModelUseDTO(BaseModel):
    """Calls and tokens over some set of model calls (``cycles.llm_usage.UsageTotals``)."""

    calls: int
    failed_calls: int
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    duration_ms: float
    #: Successful calls whose provider gave no figure for that kind of token.
    unreported_prompt: int
    unreported_completion: int
    unreported_reasoning: int
    #: Calls that used their whole output budget, and calls that wrote no text. A run recorded
    #: before 2.11 counts none, so a zero over old runs says "none recorded".
    ended_at_budget: int
    wrote_nothing: int


class CycleModelUseResponse(BaseModel):
    cycle_id: str
    cycle_kind: str
    total: ModelUseDTO
    #: Its runs with no record, a run still going among them: nothing of theirs is counted.
    runs_without_a_record: list[str]
    #: Tasks whose reply carried no usage.
    tasks_unreported: int


class CampaignModelUseResponse(BaseModel):
    """What the Campaign's cycles used of the model, by task type and by cycle (#3536)."""

    campaign_id: str
    total: ModelUseDTO
    by_task_type: dict[str, ModelUseDTO]
    cycles: list[CycleModelUseResponse]


class ArchivedLogResponse(BaseModel):
    """One container's log for one cycle's window, by its size and digest."""

    service: str
    bytes: int
    sha256: str
    #: How far into the window it goes. The rest is read at a later pass.
    read_to: datetime
    #: The container was recreated after the window opened. Of the lines from before, it holds at
    #: most what a pass had read by then.
    lost: bool
    #: Entries left out: they name other work, or name nothing and another cycle ran just then.
    left_out: int
    credentials_removed: int


class LogWindowResponse(BaseModel):
    cycle_id: str
    since: datetime
    until: datetime | None
    ended: bool
    #: Every container's log was read whole, to the window's end. Nothing in it changes any more.
    complete: bool
    archived_at: datetime
    #: The containers whose log the last pass couldn't read. One that is also in ``logs`` holds what
    #: an earlier pass had read.
    not_collected: list[str]
    logs: list[ArchivedLogResponse]


class CampaignLogsResponse(BaseModel):
    """The archived container logs of a Campaign's cycles (#3536), and the cycles with none."""

    campaign_id: str
    windows: list[LogWindowResponse]
    not_archived: list[str]
    #: Cycles whose window is there and isn't one the archive writes today.
    unreadable: list[str]


class PackageMaterializedResponse(BaseModel):
    """The evidence package and digest a materialization stored (§14, #1710)."""

    identity: str
    package_artifact_id: str
    digest_artifact_id: str


class PackageDigestResponse(BaseModel):
    """The latest stored evidence package's identity and its digest's text."""

    identity: str | None
    digest_artifact_id: str
    digest: str


class ReviewPushRequest(BaseModel):
    """Push the Campaign's review request (SIP-0109 §24ci (b)): the supervisor's act, with the
    supervisor's own forge token for it."""

    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(min_length=1, max_length=200)
    #: The supervisor's own forge token, for this one push: used in memory, never stored, logged or
    #: returned. Required: nothing in the deploy is stored for a Campaign's push.
    token: SecretStr = Field(min_length=1, max_length=512)


class ReviewPushResponse(BaseModel):
    """One push of the Campaign's review request, as its row records it."""

    campaign_id: str
    branch: str
    commit: str
    #: The commit the push was leased on: the last one pushed, or ``None`` for the first.
    lease: str | None
    #: Whether the push rewrote the branch: a rebase's head, after the commit last pushed.
    forced: bool
    review_url: str
    entry_id: str
    replayed: bool


class CampaignContributionRequest(BaseModel):
    """Open a closed Campaign's contribution (SIP-0109 §24dc): the supervisor's act, with the
    supervisor's own forge token. Once per Campaign: a Campaign already contributed is answered
    with its record."""

    model_config = ConfigDict(extra="forbid")

    #: The supervisor's own forge token, for this one attempt: used in memory, never stored,
    #: logged or returned. Required: nothing in the deploy is read for it (§24ci (b)).
    token: SecretStr = Field(min_length=1, max_length=512)


class ControlResultResponse(BaseModel):
    """What an applied (or replayed) control operation left."""

    campaign: CampaignResponse
    entry: ControlLogEntryResponse
    replayed: bool
    #: Cycles the operation cancelled through the existing cancel path (an abort's).
    cancelled_cycles: list[str] = Field(default_factory=list)
    #: Cycles the operation's launch intent started (a start's calibration cycle, §12b).
    launched_cycles: list[str] = Field(default_factory=list)
    #: The remote operations naming this Campaign that were still without a result after its
    #: cycles' cancels, each asked to stop by the abort (SIP-0117 R5.30, #3236). 0 says none were
    #: out. ``None`` says they couldn't be asked, and ``remote_operations_cancel_failure`` names
    #: why: the abort went through, and a play may still be with a worker.
    remote_operations_cancelled: int | None = 0
    remote_operations_cancel_failure: str | None = None
    #: #2621: the row of the launch this operation's own drain refused, which escalated the
    #: campaign. ``campaign`` is read after that drain, so it reads escalated with it. ``None``
    #: when nothing was refused.
    refused_launch: ControlLogEntryResponse | None = None
