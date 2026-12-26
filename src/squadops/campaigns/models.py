"""Campaign domain models (SIP-0109 §15, §17).

Frozen dataclasses beside ``Cycle`` and ``Run``. This module holds the shapes that step 1 (#1799)
gives behaviour: the campaign, its objective and policy, its lifecycle states, the control-log
entry and the launch intent. The shapes later steps give behaviour (the change request, the
increment ruling, the box lease, the proposal ledger, the frozen criterion, the failure record, the
continuation decision, the verifier bundle) arrive with those steps, so none of them is a shape
without a consumer.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from enum import StrEnum
from typing import Any

from squadops.cycles.models import GateDecisionValue
from squadops.stacks.development_profiles import DEVELOPMENT_PROFILES
from squadops.stacks.scaffold import hosts_campaign_increments

#: A commit id, as the managed clone names one (SIP-0112 E.4.2).
_COMMIT = re.compile(r"[0-9a-f]{40}")

# =============================================================================
# Enums
# =============================================================================


class CampaignState(StrEnum):
    """The campaign's lifecycle state (§17). The legal moves between them are in ``lifecycle``."""

    DRAFT = "draft"
    CALIBRATING = "calibrating"
    AT_PROPOSAL = "at_proposal"
    AWAITING_RULING = "awaiting_ruling"
    BUILDING = "building"
    EVALUATING = "evaluating"
    PROMOTING = "promoting"
    REPAIRING = "repairing"
    RETRYING = "retrying"
    LAUNCH_BLOCKED = "launch_blocked"
    PAUSED = "paused"
    ESCALATED = "escalated"
    COMPLETED = "completed"


class CampaignOutcome(StrEnum):
    """How a completed campaign ended (§17: ``completed (success | failure | aborted | exhausted)``)."""

    SUCCESS = "success"
    FAILURE = "failure"
    ABORTED = "aborted"
    EXHAUSTED = "exhausted"


class CycleKind(StrEnum):
    """Why a campaign launched a cycle: ``cycles.kind`` (§16). A cycle no campaign launched has none."""

    CALIBRATION = "calibration"
    INCREMENT = "increment"
    REPAIR = "repair"
    RETRY = "retry"


class PlanGate(StrEnum):
    """Who decides a campaign cycle's plan gate (§24bj). Declared by the campaign, never defaulted."""

    #: Today's behaviour: #807's pass-through, and a person for any question (§24ae, §24aj).
    SUPERVISED = "supervised"
    #: The plan-review tier: it approves when every §24bj condition holds, and escalates otherwise.
    TIER = "tier"


class ControlOperation(StrEnum):
    """A control operation, each one a control-log row (§13).

    Every member is an operation the SIP names: the supervision surface's create, pause, resume
    and abort (§13), the owner's start (draft → calibrating, launching the calibration cycle), a proposal submitted to the increment gate and the ruling on it (§9.2), the
    continuation decision (§10), the promotion transition (§10), and the launcher marking an
    intent launched (§12b), the box lease's acquisition and release, a launch the box
    refused and its retry (§9.3, #1802), and a launch the cycle-create path refused (#1971).
    """

    CREATE = "create"
    START = "start"
    PAUSE = "pause"
    RESUME = "resume"
    ABORT = "abort"
    SUBMIT = "submit"
    RULE = "rule"
    DECIDE = "decide"
    PROMOTE = "promote"
    MARK_LAUNCHED = "mark_launched"
    #: The supervisor's classification of what went wrong with a proposal (§9.4). A record.
    CLASSIFY = "classify"
    #: The increment gate has waited past a seat's ruling bound (§9.2, §9.5; §24ae). The campaign
    #: stays ``awaiting_ruling``, which is the bound's pause; nothing proceeds unapproved.
    RULING_OVERDUE = "ruling_overdue"
    #: The supervisor takes the box at the increment gate, or gives it back (§9.3; #1802). A
    #: record of the lease's change, committed with it; the campaign's state does not move.
    LEASE_ACQUIRE = "lease_acquire"
    LEASE_RELEASE = "lease_release"
    #: The box refused a launch: the campaign waits in ``launch_blocked``, re-attempted at the
    #: policy's interval, and escalates after its count (§9.3). The unblock returns it to the
    #: state its launch was written from, and the launcher launches the held intent.
    LAUNCH_BLOCKED = "launch_blocked"
    LAUNCH_UNBLOCKED = "launch_unblocked"
    #: The cycle-create path refused a launch's cycle (its preflight, or a request it cannot
    #: build): the campaign escalates with the intent still pending, since re-draining the same
    #: intent refuses it again. The owner fixes what it names and resumes, or aborts (§24e item 5,
    #: §24ba; #1971).
    LAUNCH_REFUSED = "launch_refused"
    #: The plan-review tier could not approve a plan gate, so it escalated (§24bj): one row per
    #: escalation, keyed by its identity. A record: the campaign holds at the gate it was in.
    ESCALATION_OPENED = "escalation_opened"
    #: An escalation ended, as resolved, expired, superseded or cancelled (§24bj, §24bk). Every
    #: ending of one escalation shares one key, so it ends exactly once. A record.
    ESCALATION_CLOSED = "escalation_closed"
    #: A late answer to an expired or cancelled escalation (§24bj, §24bl). A record, accepted on a
    #: completed campaign; it never reopens one, and a later plan gate reads it by decision id.
    ESCALATION_ANSWERED = "escalation_answered"
    #: The campaign's snapshot was re-bound (SIP-0110 Appendix A §3.7; #2179): a project
    #: instruction's revision it bound was replaced. A record, and an intervention: its
    #: measurements are set apart from the re-binding.
    REBIND = "rebind"
    #: A task instruction was added to, revised on or withdrawn from one of the campaign's cycles
    #: after its admission (SIP-0110 Appendix A §3.5; #2178). A record, and an intervention.
    INSTRUCT = "instruct"
    #: A repository-backed campaign's branch rebased onto the commit its Project reconciled
    #: (§24bv point 4, §24cd point 2): the accepted tree's base and head move, with the rebased
    #: head's verification. A pending repair or retry built on the old head is superseded in the
    #: same transaction, its increment abandoned as ``upstream_moved``.
    BRANCH_REBASED = "branch_rebased"
    #: The supervisor pushed the Campaign's review request to the product (§24ci (b)): the branch,
    #: the commit, and the lease it was pushed under. A record, accepted on a completed campaign,
    #: since the push is made at the Campaign's close.
    REVIEW_PUSHED = "review_pushed"
    #: A supervisor's attempt to open a closed Campaign's contribution failed (§24dc, #2861): why,
    #: as the contribution path refused it or the product or forge answered. A record, accepted
    #: on a completed campaign. The contribution stays due for the supervisor's next request.
    CONTRIBUTION_FAILED = "contribution_failed"
    #: The owner delegated this Campaign's goal-set curation to the operator (SIP-0115 Q41, §10c;
    #: SIP-0109 §24dd): what lets the operator promote, drop or split within it. A record of a grant
    #: for the Campaign's life, so a live Campaign alone takes one (``needs_a_live_campaign``).
    GOAL_DELEGATION_GRANTED = "goal_delegation_granted"
    #: The owner declared a closed, unmerged contribution won't land (§24dg, #2926): who, why, and
    #: the commit and review request it names. A record, accepted on a completed campaign, since a
    #: contribution exists only after the close. It clears the unintegrated set's row.
    CONTRIBUTION_DISMISSED = "contribution_dismissed"
    #: The equipment of the Campaign's first launched cycle, pinned (SIP-0116 §10, phase 5;
    #: #3037): the base set, requirements, assignment, offered contracts and skill digests its
    #: later launches are held to. A record.
    EQUIPMENT_PINNED = "equipment_pinned"
    #: A launch whose cycle's equipment differs from the pin, refused with each changed part
    #: named (phase 5). A record; the refusal's own ``launch_refused`` row escalates.
    EQUIPMENT_CHANGED = "equipment_changed"
    #: The owner's recorded transition to the equipment a refused launch found, by its digest,
    #: with why (phase 5; SIP-0110's rebind is the precedent). A record: earlier evidence, frozen
    #: verifier content and the lesson snapshot are untouched.
    EQUIPMENT_TRANSITION = "equipment_transition"
    #: The engine's counts, read for a Campaign that has it to itself (§24fv, #3541): at a launch, a
    #: cycle's end, a restart of the engine, and when it is given back or taken again. A record,
    #: accepted on a completed campaign, since the engine is given back after the end.
    ENGINE_READING = "engine_reading"

    @property
    def records_only(self) -> bool:
        """An operation that records a fact without moving the campaign's state.

        It is the one kind accepted on a completed campaign: a launch the launcher had already
        made before an abort committed is still a cycle that exists, and its record must say so;
        a proposal's classification is read the morning after, when the campaign may have ended.
        A record that grants something for the Campaign's life is the exception
        (``needs_a_live_campaign``): on a completed one there is no life left to grant it for.
        """
        return self in (
            ControlOperation.MARK_LAUNCHED,
            ControlOperation.CLASSIFY,
            ControlOperation.LEASE_ACQUIRE,
            ControlOperation.LEASE_RELEASE,
            ControlOperation.ESCALATION_OPENED,
            ControlOperation.ESCALATION_CLOSED,
            ControlOperation.ESCALATION_ANSWERED,
            ControlOperation.REBIND,
            ControlOperation.INSTRUCT,
            ControlOperation.REVIEW_PUSHED,
            ControlOperation.CONTRIBUTION_FAILED,
            ControlOperation.GOAL_DELEGATION_GRANTED,
            ControlOperation.CONTRIBUTION_DISMISSED,
            ControlOperation.EQUIPMENT_PINNED,
            ControlOperation.EQUIPMENT_CHANGED,
            ControlOperation.EQUIPMENT_TRANSITION,
            ControlOperation.ENGINE_READING,
        )

    @property
    def needs_a_live_campaign(self) -> bool:
        """A record-only operation a completed campaign refuses, as it refuses a move."""
        return self in (
            ControlOperation.GOAL_DELEGATION_GRANTED,
            # A transition re-pins equipment for launches a completed campaign has none of.
            ControlOperation.EQUIPMENT_TRANSITION,
        )

    @property
    def changes_the_lease(self) -> bool:
        """An operation committed with the box lease's change, by ``change_box_lease`` alone."""
        return self in (ControlOperation.LEASE_ACQUIRE, ControlOperation.LEASE_RELEASE)


class ProposalClassification(StrEnum):
    """What went wrong with a proposal, in the supervisor's reading (§9.4)."""

    SCOPE_TOO_LARGE = "scope_too_large"
    CRITERIA_NOT_CHECKABLE = "criteria_not_checkable"
    CONFLICTS_WITH_AN_EARLIER_INCREMENT = "conflicts_with_an_earlier_increment"
    AMBIGUOUS_MANIFEST_DELTA = "ambiguous_manifest_delta"
    #: A sound proposal implemented badly: not a feature-writing defect (§9.4).
    SOUND_PROPOSAL_BUILT_BADLY = "sound_proposal_built_badly"


class ResumableClass(StrEnum):
    """An escalation class a Campaign may delegate to the operator's supervisor principal (§24da; the
    2.6 plan's D6, ruled 2026-11-03). Declared in ``policy.unattended_resume``; a class absent
    from this table is never declarable: an upstream conflict, a limit's pause, a security
    finding and the owner's pause stay the owner's."""

    #: A plan gate the plan-review tier escalated (§24bj, §24bk): resumed by answering the gate.
    PLAN_GATE = "plan_gate"
    #: A cycle's own failure the decision escalated (§10 rows 9, 11 and 14): resumed by a repair
    #: or a retry, within the policy's per-increment limits.
    IN_CYCLE_FAILURE = "in_cycle_failure"
    #: A launch the box kept refusing past ``launch_blocked_attempts`` (§9.3): resumed by the
    #: relaunch, once the box is quiet.
    LAUNCH_BLOCKED = "launch_blocked"

    @property
    def covers(self) -> str:
        """The escalation this class covers, in words."""
        return _COVERS[self]


_COVERS: dict[ResumableClass, str] = {
    ResumableClass.PLAN_GATE: "a plan gate the plan-review tier escalated, answered at the gate",
    ResumableClass.IN_CYCLE_FAILURE: (
        "a repair or retry after a cycle's own failure, within the per-increment limits"
    ),
    ResumableClass.LAUNCH_BLOCKED: "the relaunch after the box refused past the policy's count",
}


class ControlOutcome(StrEnum):
    """Whether a control operation took effect. A refused operation is recorded too (§12a)."""

    APPLIED = "applied"
    REFUSED = "refused"


class RefusalReason(StrEnum):
    """Why a control operation was refused. Each refusal is a control-log row naming one."""

    #: The idempotency key was already used by an applied operation with different content.
    CONFLICTING_IDEMPOTENCY_KEY = "conflicting_idempotency_key"
    #: The caller acted on a state the campaign is no longer in.
    STALE_STATE = "stale_state"
    #: The lifecycle has no such move from the current state (§17).
    ILLEGAL_TRANSITION = "illegal_transition"
    #: The campaign has completed: nothing but a record-only operation follows (§12a, abort).
    CAMPAIGN_COMPLETED = "campaign_completed"
    #: A ruling bound to a proposal or an accepted tree that is no longer current (§9.2): an old
    #: approval cannot authorize changed scope.
    STALE_BINDING = "stale_binding"
    #: A ruling the increment gate does not take: ``approved_with_refinements`` would make the
    #: supervisor an author (§9.2).
    ILLEGAL_RULING = "illegal_ruling"
    #: The box lease (§9.3; #1802). The supervisor takes it only at the increment gate, while no
    #: run is in flight on the box, and only when no other supervisor holds it; only its holder
    #: gives it back.
    GATE_NOT_OPEN = "gate_not_open"
    RUN_IN_FLIGHT = "run_in_flight"
    BOX_HELD = "box_held"
    NOT_LEASE_HOLDER = "not_lease_holder"
    #: The operator's supervisor principal asked to resume an escalation the campaign did not delegate
    #: to it (§24da): a class outside ``policy.unattended_resume``, a never-class, a move the class
    #: doesn't permit or past its limit, or a campaign the owner holds. The route decides it and
    #: records it; the row's binding says which.
    RESUME_NOT_DELEGATED = "resume_not_delegated"


class LaunchIntentState(StrEnum):
    """A launch intent's state (§15): written ``pending``, marked ``launched`` with its cycle."""

    PENDING = "pending"
    LAUNCHED = "launched"
    #: A repair or retry a campaign branch's rebase left nothing to continue (§24cd point 2): its
    #: candidate was built on the head the rebase replaced. Never launched, and never drained.
    SUPERSEDED = "superseded"


# =============================================================================
# Exceptions
# =============================================================================


class CampaignError(Exception):
    """Base exception for campaign domain errors."""


class CampaignNotFoundError(CampaignError):
    """Raised when a campaign_id cannot be found."""


class CampaignExistsError(CampaignError):
    """Raised when a campaign is created under an id another creation already holds."""


class LaunchIntentNotFoundError(CampaignError):
    """Raised when a launch_id cannot be found."""


class ResumeReservedToOwner(CampaignError):
    """A resume only the owner may make (#1940, SIP-0109 §24az): the campaign is escalated, or
    paused by a limit or by the owner. Refused before anything is written."""

    def __init__(self, campaign_id: str, held: str) -> None:
        self.held = held
        super().__init__(
            f"campaign {campaign_id} is {held}: resuming it is the owner's (campaigns:control)"
        )


class ControlOperationRefused(CampaignError):
    """A control operation the registry refused, and recorded. ``entry`` is the refusal's row."""

    def __init__(self, entry: ControlLogEntry) -> None:
        self.entry = entry
        super().__init__(
            f"{entry.operation} on campaign {entry.campaign_id} refused: {entry.refusal}"
        )


class ResumeNotDelegated(ControlOperationRefused):
    """A resume the operator's supervisor principal asked for that the campaign did not delegate to
    it (§24da), refused and recorded: ``entry`` is the ``resume_not_delegated`` row, and its
    binding's ``why`` is the message."""

    def __init__(self, entry: ControlLogEntry) -> None:
        self.entry = entry
        CampaignError.__init__(self, str(entry.binding.get("why") or entry.refusal))


# =============================================================================
# The campaign
# =============================================================================


def _require_text(owner: str, **values: str | None) -> None:
    for name, value in values.items():
        if not value or not value.strip():
            raise ValueError(f"{owner}.{name} is required")


@dataclass(frozen=True)
class CampaignDefinition:
    """The file a campaign was created from (#1954): its path as the operator gave it, and the
    sha256 of its bytes. Recorded on the creation row, so a stored campaign names the file that
    made it, rather than leaving it to a reconciliation that cannot tell identical files apart."""

    path: str
    sha256: str

    def __post_init__(self) -> None:
        if not self.path or not self.path.strip():
            raise ValueError("definition.path is required")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("definition.sha256 is the file's sha256: 64 lowercase hex characters")

    @classmethod
    def from_binding(cls, binding: Mapping[str, Any]) -> CampaignDefinition | None:
        """The definition a creation row's binding records, or ``None`` for a campaign created
        before #1954 or without a file."""
        recorded = binding.get("definition")
        return cls(**recorded) if recorded else None


class PrdTier:
    """The PRD tier an objective reaches for (SIP-0113 §4.6, the owner's ruling of 2026-10-18):
    the PRD's core, or one of its expansion tiers. Constants, not an enum: ``core`` and the tiers
    are words other vocabularies use too (#380)."""

    CORE = "core"
    TIER_1 = "tier-1"
    TIER_2 = "tier-2"
    TIER_3 = "tier-3"
    ALL = frozenset({CORE, TIER_1, TIER_2, TIER_3})


class Attendance:
    """Whether the campaign runs with a person attending its gates, as declared."""

    ATTENDED = "attended"
    UNATTENDED = "unattended"
    ALL = frozenset({ATTENDED, UNATTENDED})


@dataclass(frozen=True)
class WorkClass:
    """The class a campaign's work belongs to (SIP-0113 §4.6; D2; ruled 2026-10-18), declared in
    its objective and never inferred, so two campaigns compare only when they declared the same.
    With the objective's ``target_accepted_increments`` (the increment count), it is what AOR and
    the AWE group campaigns by. Nothing that decides a campaign reads it."""

    prd_tier: str
    attendance: str

    def __post_init__(self) -> None:
        if self.prd_tier not in PrdTier.ALL:
            raise ValueError(
                f"WorkClass.prd_tier must be one of {sorted(PrdTier.ALL)}, got {self.prd_tier!r}"
            )
        if self.attendance not in Attendance.ALL:
            raise ValueError(
                f"WorkClass.attendance must be one of {sorted(Attendance.ALL)}, "
                f"got {self.attendance!r}"
            )

    @classmethod
    def from_stored(cls, stored: Mapping[str, Any] | None) -> WorkClass | None:
        return cls(**stored) if stored else None


#: §24bv point 5: a file in the product's tree, bound at each increment's head as SIP-0110 §5ad
#: binds an instruction's (the repository family's one kind, SIP-0112 contract 6).
_REQUIREMENTS_FILE = re.compile(r"^repo:file:(?P<path>[^@\s]+)@current$")
#: Or a stored artifact, by its id.
_REQUIREMENTS_ARTIFACT = re.compile(r"^art_[0-9a-f]+$")


@dataclass(frozen=True)
class RequirementsSource:
    """A repository-backed Campaign's requirements source (§24bv point 5): exactly one of a path
    in the product (``repo:file:<path>@current``) and a stored artifact's id."""

    path: str | None = None
    artifact_id: str | None = None


def parse_requirements_source(text: str) -> RequirementsSource:
    """``objective.requirements`` read. Raises ``ValueError`` naming the field for anything else:
    a reference to another family, a fixed revision (a PRD an increment changed would be read as
    it was), a path leaving the product, or no reference at all."""
    if not isinstance(text, str):
        raise ValueError("objective.requirements is text")
    file = _REQUIREMENTS_FILE.match(text.strip())
    if file is not None:
        path = file["path"]
        if path.startswith("/") or ".." in path.split("/"):
            raise ValueError(f"objective.requirements: {path!r} leaves the product's repository")
        return RequirementsSource(path=path)
    if _REQUIREMENTS_ARTIFACT.match(text.strip()):
        return RequirementsSource(artifact_id=text.strip())
    raise ValueError(
        f"objective.requirements {text!r} is neither repo:file:<path>@current, a file in the "
        "product bound at each increment's head, nor a stored artifact's id (art_…)"
    )


#: SIP-0115 §5.5: a Campaign that reads its goal set's latest revision at each proposal and each
#: continuation decision, rather than one revision for its life.
GOALS_CURRENT = "current"


@dataclass(frozen=True)
class CampaignGoals:
    """``objective.goals`` (SIP-0115 §5.1; SIP-0109 §24cy): the goal set a repository-backed
    Campaign works through, one backlog item per increment, in place of a requirements source.

    ``goal_set`` names the Project whose goal set it is. A Project has one (Q44), so it is the
    Project's id, required and checked against the Campaign's at creation: a definition copied
    to another Project is refused rather than read against that Project's goals. ``revision`` is
    a revision number, pinned for the Campaign's life, or ``current``: the latest at each read
    (§5.5)."""

    goal_set: str
    revision: int | str

    def __post_init__(self) -> None:
        if not isinstance(self.goal_set, str) or not self.goal_set.strip():
            raise ValueError(
                "objective.goals.goal_set is required: the Project whose goal set it is"
            )
        revision = self.revision
        if revision == GOALS_CURRENT:
            return
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError(
                f"objective.goals.revision is a revision number (1 or more), or "
                f"{GOALS_CURRENT!r} for the latest at each read, not {revision!r}"
            )

    @property
    def pinned(self) -> int | None:
        """The revision pinned for the Campaign's life, or ``None`` when it reads the latest."""
        return None if self.revision == GOALS_CURRENT else int(self.revision)

    @classmethod
    def from_stored(cls, stored: Mapping[str, Any] | None) -> CampaignGoals | None:
        return cls(**stored) if stored else None


class StopWhen:
    """What else stops a Campaign in success at §10 row 3, beside ``target_accepted_increments``
    (SIP-0115 §5.6). Constants, not an enum, as ``PrdTier``'s are."""

    #: Every item of the goal set's revision, read at the decision, is accepted in this Campaign
    #: or removed (SIP-0115 §5.5a).
    BACKLOG_DONE = "backlog_done"
    ALL = frozenset({BACKLOG_DONE})


@dataclass(frozen=True)
class CampaignObjective:
    """What the campaign is for (§15): the statement, the scope it may touch, how success reads.

    ``measurement`` is the success criterion in words; ``target_accepted_increments`` is its one
    machine reading: the accepted increments that meet it, read by §10 row 3 (§24ah). It is
    required of every new campaign; ``None`` only on a campaign stored before it existed, whose
    measurement has no reader and so never stops in success.
    """

    statement: str
    allowed_scope: tuple[str, ...]
    measurement: str
    target_accepted_increments: int | None
    #: SIP-0113 §4.6: required of every new campaign, as the target is; ``None`` only on a
    #: campaign stored before it existed, which AOR then groups with no class.
    work_class: WorkClass | None
    #: §24bv point 5 (D10 point 3): a repository-backed Project's requirements source, which such
    #: a Project has in place of a PRD: ``repo:file:<path>@current``, bound at each increment's
    #: head, or a stored artifact's id. Required at creation for one, refused for a sample
    #: application (``requirements_source_refusal``); ``None`` on every other campaign.
    requirements: str | None = None
    #: SIP-0115 §5.1 (§24cy): a repository-backed Project's goal set, named in place of its
    #: requirements source, never beside it. ``None`` on every other campaign.
    goals: CampaignGoals | None = None
    #: SIP-0115 §5.6 (§24cy): ``backlog_done``, read at §10 row 3 beside the target. Only with
    #: ``goals``.
    stop_when: str | None = None

    def __post_init__(self) -> None:
        _require_text("CampaignObjective", statement=self.statement, measurement=self.measurement)
        if self.requirements is not None:
            parse_requirements_source(self.requirements)
        if self.requirements is not None and self.goals is not None:
            raise ValueError(
                "objective names goals or requirements, never both: the goal set is the "
                "Campaign's requirements (SIP-0115 §5.1)"
            )
        if self.stop_when is not None:
            if self.stop_when not in StopWhen.ALL:
                raise ValueError(
                    f"objective.stop_when must be one of {sorted(StopWhen.ALL)}, "
                    f"got {self.stop_when!r}"
                )
            if self.goals is None:
                raise ValueError(
                    f"objective.stop_when {self.stop_when!r} reads a goal set's backlog, and the "
                    "objective names no goals"
                )
        target = self.target_accepted_increments
        if target is not None and (isinstance(target, bool) or not isinstance(target, int)):
            raise ValueError(
                f"CampaignObjective.target_accepted_increments must be an integer, got {target!r}"
            )
        if target is not None and target < 1:
            raise ValueError(
                f"CampaignObjective.target_accepted_increments must be >= 1, got {target}"
            )


#: Policy fields that must be at least 1: a campaign with no cycles, a zero ruling bound or a zero
#: interval cannot run, and a count the decision reads as reached at its value (§10) would be
#: reached before the first cycle. The others are counts a campaign may set to zero (no repair
#: cycles, say).
_POSITIVE_POLICY_FIELDS = frozenset(
    {
        "max_cycles",
        "max_elapsed_s",
        "budget_tokens",
        "max_rejected_proposals_in_row",
        "max_unaccepted_increments",
        "ruling_bound_s",
        "lease_expiry_s",
        "launch_blocked_interval_s",
        "launch_blocked_attempts",
    }
)


#: A stored policy's two seat bounds, from before §24al: the supervisor seat's and the owner's.
_SEAT_BOUND = "_ruling_bound_s"
_OWNER_BOUND = "owner_ruling_bound_s"


@dataclass(frozen=True)
class CampaignPolicy:
    """The campaign's limits and bounds (§9.5, §15). Every limit is required: a limit is set from
    its basis and recorded, never defaulted (the 2.0 plan's limits ruling). The stack is not a
    limit, and its absence is declared, not defaulted: it is the campaign profiles' own (§24bs)."""

    # §9.5's limits
    max_cycles: int
    max_elapsed_s: int
    budget_tokens: int
    max_repair_cycles_per_increment: int
    max_retry_cycles_per_increment: int
    #: Failed proposal cycles the campaign retries in a row; the next failure pauses it (§24bn).
    max_proposal_run_retries: int
    max_proposal_revisions: int
    max_rejected_proposals_in_row: int
    max_unaccepted_increments: int
    # §9.2's ruling bound: one supervisor's, whoever holds the seat (the owner's ruling of
    # 2026-10-03, §24al). The owner's own powers (create, resume, abort, an escalation's word)
    # are authority, not supervision, and have no bound here.
    ruling_bound_s: int
    # §9.3's lease and launch-blocked handling
    lease_expiry_s: int
    launch_blocked_interval_s: int
    launch_blocked_attempts: int
    # The request profiles the calibration cycle and the proposal run use, and the squad that
    # runs every cycle the campaign launches
    calibration_profile: str
    proposal_profile: str
    squad_profile: str
    # §24bj: who decides the plan gates of the cycles this campaign launches
    plan_gate: PlanGate
    # §24bs (#2443): the stack every cycle the campaign launches builds on, passed to each launch
    # as its ``build_profile`` and ``development_profile``. ``None`` is the campaign profiles' own
    # stack, as a cycle that overrides none runs its profile's; a policy stored before it was
    # declarable reads as that.
    stack: str | None = None
    # §24da (the 2.6 plan's D6): the escalation classes the operator's supervisor principal may
    # resume on its own, fixed at creation and part of the creation hash when set. Empty, nothing
    # is delegated: every escalation waits for the owner, as before; a policy stored before it
    # was declarable reads as that.
    unattended_resume: tuple[ResumableClass, ...] = ()
    # §24dt (#2892): a scripted Campaign's scripts, one ``<name>@<version>`` per cycle it
    # launches, in launch order: its first launch is answered from the first, its second from the
    # second. Empty, no cycle is given a script by the campaign, as before; a policy stored before
    # it was declarable reads as that. A launch past the last is refused by name, never answered
    # from another script or by a model (``launch_requests.scripted_launch``).
    llm_scripts: tuple[str, ...] = ()
    # §24ed (#3157): the development profile an operator names for a repository-backed Project's
    # product, passed to each launch as its ``development_profile`` alone, so the cycle pins it
    # as the operator's and nothing is seeded. ``None``, each cycle derives its profile from the
    # product, as before; a policy stored before it was declarable reads as that. A stack sets a
    # cycle's development profile itself (§24bs), so the two are never declared together.
    development_profile: str | None = None
    # §24fv (#3541): the inference engine is this campaign's own while it is live. It answers the
    # squad and the campaign's supervisor and refuses everybody else, and no other cycle is
    # launched beside it. ``False``, a busy engine blocks no launch, as before (§24cu); a policy
    # stored before it was declarable reads as that.
    engine_reserved: bool = False

    @classmethod
    def from_stored(cls, data: Mapping[str, Any]) -> CampaignPolicy:
        """A stored policy, as written. One stored before §24al carries two seat bounds, a supervisor's
        and an owner's; its supervisor's bound is the first of them. One stored before
        §24bj declares no plan gate, and ran supervised. A terminal row needs no migration, and its
        record keeps the values it ran under."""
        values = dict(data)
        if "ruling_bound_s" not in values:
            seat = next((k for k in values if k.endswith(_SEAT_BOUND) and k != _OWNER_BOUND), None)
            if seat is not None:
                values["ruling_bound_s"] = values.pop(seat)
                values.pop(_OWNER_BOUND, None)
        values.setdefault("plan_gate", PlanGate.SUPERVISED)
        return cls(**values)

    def to_stored(self) -> dict[str, Any]:
        """The policy as it is written. ``engine_reserved`` is left out unless it is declared
        (§24fv): the revision before it refuses a field it doesn't know, so writing it on every
        campaign would leave a rollback with campaigns it can't read."""
        values = asdict(self)
        if not self.engine_reserved:
            del values["engine_reserved"]
        return values

    def __post_init__(self) -> None:
        for f in fields(self):
            if (
                f.type != "int"
            ):  # annotations are strings under `from __future__ import annotations`
                continue
            value = getattr(self, f.name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"CampaignPolicy.{f.name} must be an integer, got {value!r}")
            floor = 1 if f.name in _POSITIVE_POLICY_FIELDS else 0
            if value < floor:
                raise ValueError(f"CampaignPolicy.{f.name} must be >= {floor}, got {value}")
        try:
            object.__setattr__(self, "plan_gate", PlanGate(self.plan_gate))
        except ValueError:
            raise ValueError(
                f"CampaignPolicy.plan_gate must be one of {[g.value for g in PlanGate]}, "
                f"got {self.plan_gate!r}"
            ) from None
        _require_text(
            "CampaignPolicy",
            calibration_profile=self.calibration_profile,
            proposal_profile=self.proposal_profile,
            squad_profile=self.squad_profile,
        )
        if not isinstance(self.engine_reserved, bool):
            raise ValueError(
                f"CampaignPolicy.engine_reserved is true or false, got {self.engine_reserved!r}"
            )
        if self.stack is not None and not hosts_campaign_increments(self.stack):
            raise ValueError(
                f"CampaignPolicy.stack {self.stack!r} is not a stack a campaign can run on: it "
                "needs a scaffold that declares where a criterion's test file lives (§8.1)"
            )
        if self.development_profile is not None:
            if self.stack is not None:
                raise ValueError(
                    f"CampaignPolicy declares both stack {self.stack!r} and development_profile "
                    f"{self.development_profile!r}: a stack sets a cycle's development profile "
                    "itself (§24bs), so a campaign declares one of them (§24ed)"
                )
            if self.development_profile not in DEVELOPMENT_PROFILES:
                raise ValueError(
                    f"CampaignPolicy.development_profile {self.development_profile!r} is not a "
                    "development profile this deployment holds; the profiles are "
                    f"{sorted(DEVELOPMENT_PROFILES)}"
                )
        object.__setattr__(self, "unattended_resume", _resumable_classes(self.unattended_resume))
        object.__setattr__(self, "llm_scripts", _script_references(self.llm_scripts))


def _resumable_classes(declared: Any) -> tuple[ResumableClass, ...]:
    """``policy.unattended_resume`` read (§24da): each entry a resumable class, named once. A
    class outside the table is refused by name, with the table; a never-class is just such a
    name, since it is not in the table."""
    if isinstance(declared, str) or not isinstance(declared, (list, tuple)):
        raise ValueError(
            "CampaignPolicy.unattended_resume is a list of escalation classes, one of "
            f"{[c.value for c in ResumableClass]}, got {declared!r}"
        )
    classes: list[ResumableClass] = []
    for entry in declared:
        try:
            cls = ResumableClass(entry)
        except ValueError:
            raise ValueError(
                f"CampaignPolicy.unattended_resume: {entry!r} is not an escalation class the "
                f"operator's supervisor may resume; the classes are {[c.value for c in ResumableClass]}"
            ) from None
        if cls in classes:
            raise ValueError(f"CampaignPolicy.unattended_resume names {cls.value!r} twice")
        classes.append(cls)
    return tuple(classes)


def _script_references(declared: Any) -> tuple[str, ...]:
    """``policy.llm_scripts`` read (§24dt): each entry a pinned ``<name>@<version>``, so the record
    of every cycle says which answers it ran on. Only the shape is read here: the model is a pure
    decision's input and imports no library (``test_pure_decisions_do_no_io``). Whether the deploy
    holds each script, at that version, is the creation's check and the cycle-create
    preflight's, which read the deploy's library (``squadops.llm.script.ScriptReference``)."""
    if isinstance(declared, str) or not isinstance(declared, (list, tuple)):
        raise ValueError(
            "CampaignPolicy.llm_scripts is a list of pinned scripts, one '<name>@<version>' per "
            f"cycle the campaign launches, got {declared!r}"
        )
    for position, entry in enumerate(declared, start=1):
        name, at, version = entry.partition("@") if isinstance(entry, str) else ("", "", "")
        if not (name and at and version) or "@" in version:
            raise ValueError(
                f"CampaignPolicy.llm_scripts entry {position}: llm_script must be "
                f"'<name>@<version>', not {entry!r}"
            )
    return tuple(declared)


@dataclass(frozen=True)
class AcceptedTree:
    """The campaign's accepted tree (§7.1, §7.4): its verified identity and what it is the tree
    of. Every increment is proposed against it and every ruling binds to it; it changes only by a
    promotion (§12a).

    It names exactly one of two things (§24cc): the cycle whose candidate it is, or, on a
    repository-backed Project, the calibration record whose commit it is (§24bv point 1). A reader
    that needs a cycle reads ``cycle_id`` and refuses a record by name; it never passes ``None``
    on as if it were a cycle.

    On a repository-backed Project it is the head of the campaign's branch (§24bv point 2), and
    ``commit`` is that head: the record's commit, or an increment's captured one. A sample
    application's tree is the vault's, and names no commit."""

    identity: str
    cycle_id: str | None = None
    calibration_record_id: str | None = None
    commit: str | None = None

    def __post_init__(self) -> None:
        _require_text("AcceptedTree", identity=self.identity)
        if (self.cycle_id is None) == (self.calibration_record_id is None):
            raise ValueError(
                "AcceptedTree names exactly one of cycle_id and calibration_record_id, got "
                f"cycle_id={self.cycle_id!r}, calibration_record_id={self.calibration_record_id!r}"
            )
        for name in ("cycle_id", "calibration_record_id"):
            value = getattr(self, name)
            if value is not None and not value.strip():
                raise ValueError(f"AcceptedTree.{name} is required")
        if self.commit is not None and not _COMMIT.fullmatch(self.commit):
            raise ValueError(
                f"AcceptedTree.commit is a 40-character commit id, not {self.commit!r}"
            )


@dataclass(frozen=True)
class ProposalBinding:
    """What a ruling binds to (§9.2): the proposal's identity and the tree it was proposed
    against. A ruling whose binding is not the campaign's current one is refused as stale."""

    proposal_id: str
    version: int
    content_hash: str
    baseline_tree: str

    def __post_init__(self) -> None:
        _require_text(
            "ProposalBinding",
            proposal_id=self.proposal_id,
            content_hash=self.content_hash,
            baseline_tree=self.baseline_tree,
        )


@dataclass(frozen=True)
class SubmittedProposal:
    """The proposal at the increment gate: its binding, and the run that produced it."""

    binding: ProposalBinding
    cycle_id: str
    run_id: str
    #: SIP-0109 §24ek (#3335): the ids of the coverage gaps the proposal declares, each of which
    #: an approval must accept by name.
    gaps: tuple[str, ...] = ()


#: The rulings the increment gate takes, and the state each moves the campaign to (§9.2, §17).
#: ``approved_with_refinements`` is absent: refining would make the supervisor an author.
RULING_MOVES: dict[GateDecisionValue, CampaignState] = {
    GateDecisionValue.APPROVED: CampaignState.BUILDING,
    GateDecisionValue.RETURNED_FOR_REVISION: CampaignState.AT_PROPOSAL,
    GateDecisionValue.REJECTED: CampaignState.AT_PROPOSAL,
}


@dataclass(frozen=True)
class IncrementRuling:
    """A ruling at the increment gate: the gate decision, the binding it was made on, and the
    run whose gate it decides (the submitted proposal's)."""

    decision: GateDecisionValue
    binding: ProposalBinding
    run_id: str


@dataclass(frozen=True)
class Campaign:
    """A campaign (§15). Its ``state`` is always its last applied control-log row's next state:
    both are written in one transaction, so on restart the row read is the state (§12a)."""

    campaign_id: str
    project_id: str
    objective: CampaignObjective
    policy: CampaignPolicy
    state: CampaignState
    created_at: datetime
    created_by: str
    updated_at: datetime
    outcome: CampaignOutcome | None = None
    #: ``None`` until the calibration cycle's tree is promoted.
    accepted: AcceptedTree | None = None
    #: The proposal last submitted to the increment gate: the one a ruling binds to, and the
    #: one a repair or retry re-checks (§10a).
    proposal: SubmittedProposal | None = None

    def __post_init__(self) -> None:
        if (self.state is CampaignState.COMPLETED) != (self.outcome is not None):
            raise ValueError(
                f"campaign {self.campaign_id}: an outcome is set exactly when it is completed "
                f"(state {self.state}, outcome {self.outcome})"
            )


# =============================================================================
# The control log and launch intents
# =============================================================================


@dataclass(frozen=True)
class ControlLogEntry:
    """One control-log row (§13): written in the transaction of the state change it records.

    A refused operation is a row too, with ``outcome = refused``, its ``refusal``, and the state
    unchanged. ``seq`` orders a campaign's rows; ``launch_id`` names the intent this row wrote or
    marked, when it did.
    """

    entry_id: str
    campaign_id: str
    seq: int
    operation: ControlOperation
    actor: str
    actor_role: str
    reason: str
    target: str | None
    idempotency_key: str
    request_hash: str
    binding: dict
    outcome: ControlOutcome
    refusal: RefusalReason | None
    prior_state: CampaignState | None
    next_state: CampaignState
    committed_at: datetime
    launch_id: str | None = None


@dataclass(frozen=True)
class LaunchRequest:
    """The cycle a decision launches (§12b): its kind and the inputs it is created from."""

    cycle_kind: CycleKind
    cycle_request: dict = field(default_factory=dict)


@dataclass(frozen=True)
class LaunchIntent:
    """An outbox row (§12b, §15): written with its decision, drained by the launcher.

    ``launch_id`` is derived from the deciding row's id. The launcher creates the cycle with
    ``source_launch_id = launch_id``, then marks the intent ``launched`` with that cycle's id in a
    control-log transition of its own.
    """

    launch_id: str
    campaign_id: str
    decision_entry_id: str
    cycle_kind: CycleKind
    cycle_request: dict
    state: LaunchIntentState
    created_at: datetime
    cycle_id: str | None = None
    launched_at: datetime | None = None


@dataclass(frozen=True)
class CampaignTransition:
    """A control operation as its caller asks for it.

    ``next_state`` is ``None`` exactly for a record-only operation. ``expected_state`` is the
    state the caller acted on; when the campaign has moved since, the operation is refused as
    stale. ``launch`` writes a launch intent in the same transaction (§12b). ``accepted`` is the
    tree a promotion makes the campaign's accepted tree, and only a promotion carries one.
    ``submitted`` is the proposal a submission puts at the increment gate, and ``ruling`` the
    ruling on it; each operation, and only it, carries its own.

    A branch's rebase (§24cd point 2) names the tree it makes the accepted one, as a promotion
    does, and ``supersedes`` is the pending repair's or retry's launch id it marks superseded in
    the same transaction, when there is one. Only a rebase supersedes.
    """

    operation: ControlOperation
    actor: str
    actor_role: str
    reason: str
    idempotency_key: str
    next_state: CampaignState | None
    outcome: CampaignOutcome | None = None
    target: str | None = None
    binding: dict = field(default_factory=dict)
    expected_state: CampaignState | None = None
    launch: LaunchRequest | None = None
    accepted: AcceptedTree | None = None
    submitted: SubmittedProposal | None = None
    ruling: IncrementRuling | None = None
    supersedes: str | None = None
    #: A closing row's ask (§24dc): the registry derives what the row records of the Campaign's
    #: contribution, under its lock. ``True`` or ``False`` says whether the caller read the Project
    #: as repository-backed, and a Campaign with a branch is one whatever it read. ``None`` derives
    #: nothing. Never the caller's content: it is left out of the request's hash.
    repository_backed: bool | None = None
    #: The last control-log row the caller had read when it judged this operation (§24fo). A move
    #: after it (``lifecycle.last_move``) refuses the operation as stale, under the registry's
    #: lock. Never the caller's content: it is left out of the request's hash.
    judged_through: int | None = None

    def __post_init__(self) -> None:
        if self.repository_backed is not None and self.next_state is not CampaignState.COMPLETED:
            raise ValueError("only a row that completes the campaign records its contribution")
        _require_text(
            "CampaignTransition",
            actor=self.actor,
            actor_role=self.actor_role,
            reason=self.reason,
            idempotency_key=self.idempotency_key,
        )
        if self.operation is ControlOperation.CREATE:
            raise ValueError("a campaign is created by create_campaign, not by a transition")
        if self.operation.records_only != (self.next_state is None):
            raise ValueError(
                f"{self.operation}: a record-only operation, and only one, leaves next_state unset"
            )
        if (self.next_state is CampaignState.COMPLETED) != (self.outcome is not None):
            raise ValueError(
                "an outcome is given exactly when the transition completes the campaign"
            )
        if self.launch is not None and self.operation.records_only:
            raise ValueError(f"{self.operation} records a fact; it cannot launch")
        moves_the_tree = self.operation in (
            ControlOperation.PROMOTE,
            ControlOperation.BRANCH_REBASED,
        )
        if moves_the_tree != (self.accepted is not None):
            raise ValueError(
                "a promotion or a branch's rebase, and only those, names the tree it accepts"
            )
        if self.supersedes is not None and self.operation is not ControlOperation.BRANCH_REBASED:
            raise ValueError("only a branch's rebase supersedes a pending launch (§24cd point 2)")
        if (self.operation is ControlOperation.SUBMIT) != (self.submitted is not None):
            raise ValueError("a submission, and only a submission, names the proposal it submits")
        if (self.operation is ControlOperation.RULE) != (self.ruling is not None):
            raise ValueError("a ruling, and only a ruling, carries its decision and binding")


@dataclass(frozen=True)
class TransitionResult:
    """What an applied (or replayed) control operation left: its row, the campaign after it, and
    the launch intent it wrote or marked. ``replayed`` is true when the idempotency key had
    already been applied with the same content, and nothing new happened."""

    entry: ControlLogEntry
    campaign: Campaign
    intent: LaunchIntent | None
    replayed: bool
