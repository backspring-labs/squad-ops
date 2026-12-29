"""
Cycle execution domain models (SIP-0064 Section 8).

Frozen dataclasses for Projects, Cycles, Runs, Squad Profiles, Task Flow Policy,
Gate Decisions, and Artifact Refs. Enums, constants, and exceptions are co-located.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from squadops.projects.models import ProjectLifecycleStatus, ProjectOwnership, ProjectSource
from squadops.projects.source_context import ProjectSourceContext

# =============================================================================
# Enums (str, Enum) — following config/schema.py SSLMode pattern
# =============================================================================


class CycleStatus(StrEnum):
    """Cycle lifecycle status (derived from latest Run). SIP-0064 §6.1."""

    CREATED = "created"
    ACTIVE = "active"
    PAUSED = "paused"  # SIP-0083 D16: waiting for human input at inter-workload gate
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    """Run lifecycle status. SIP-0064 §6.2."""

    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FlowMode(StrEnum):
    """Task flow orchestration mode. SIP-0064 §5.6."""

    SEQUENTIAL = "sequential"
    FAN_OUT_FAN_IN = "fan_out_fan_in"
    FAN_OUT_SOFT_GATES = "fan_out_soft_gates"


class BuildStrategy(StrEnum):
    """Build strategy for cycle execution."""

    FRESH = "fresh"
    INCREMENTAL = "incremental"


class GateDecisionValue(StrEnum):
    """Gate decision values (SIP-0076 §10.2)."""

    APPROVED = "approved"
    APPROVED_WITH_REFINEMENTS = "approved_with_refinements"
    RETURNED_FOR_REVISION = "returned_for_revision"
    REJECTED = "rejected"


# The decisions a gate proceeds on, and so the ones that promote the run's artifacts to the
# next workload (#1986). One set for every reader: the workload gate's dispatch, the executor's
# mid-run gate (`_handle_gate`), the stranding read (`lifecycle.py`) and the recorder's promotion. A refinement approval proceeds, so it promotes too; before #1986 it
# was recorded over HTTP, proceeded, and forwarded nothing. Anything outside the set,
# including an unknown value, never acts as an approval (#466).
APPROVING_DECISIONS: frozenset[str] = frozenset(
    {GateDecisionValue.APPROVED.value, GateDecisionValue.APPROVED_WITH_REFINEMENTS.value}
)


# =============================================================================
# Constants classes — following auth/models.py Role pattern
# =============================================================================


class ArtifactType:
    """Well-known artifact type constants."""

    PRD = "prd"
    CODE = "code"
    TEST_REPORT = "test_report"
    BUILD_PLAN = "build_plan"
    CONFIG_SNAPSHOT = "config_snapshot"
    #: Historical. The builder's required handoff document, retired by #1312 — no code
    #: produces it any more, and the constant stays so rows banked before 1.7.4 keep the
    #: label they were written with rather than being rewritten to a type that did not
    #: exist when they were stored.
    QA_HANDOFF = "qa_handoff"
    #: #1312: the builder's OPTIONAL notes to the test author — assembly facts the stack's
    #: deterministic contracts do not already supply.
    ASSEMBLY_NOTES = "assembly_notes"
    CONTROL_IMPLEMENTATION_PLAN = "control_implementation_plan"
    #: #2612: one removal of a product file by a source-backed run's step (``cycles.deletions``).
    DELETION = "deletion"
    #: #1884: the qa author's proposal outlet (``campaigns.proposed_behaviours``).
    QA_PROPOSED_BEHAVIOURS = "qa_proposed_behaviours"
    #: SIP-0118 R5.19: a test of a product's client code, written for the framework's own
    #: runner (``cycles.luau_client_spec``). The product has no runner for it.
    CLIENT_SPEC = "client_spec"
    #: #950: the plan gate's review packet (``cycles.plan_review_packet``), for the reviewer. Stored
    #: for the cycle and never on a run's artifacts, so no task's tree or prompt is handed it.
    PLAN_REVIEW_PACKET = "plan_review_packet"


#: Stored for the run and never a file of any tree: not a workspace, a candidate, a tree a suite
#: or a check runs on, or a Campaign's branch. One set, read by every path that lays artifacts
#: into a tree (``tests/unit/architecture/test_stored_only_artifacts_reach_no_tree.py`` holds
#: the paths to it). A task's evidence about its own run is kept out of trees by
#: ``patch_verification.EVIDENCE_ARTIFACT_TYPES``, which is superseded by a re-run; these are
#: kept as written.
NEVER_IN_A_TREE_ARTIFACT_TYPES: frozenset[str] = frozenset(
    {ArtifactType.QA_PROPOSED_BEHAVIOURS, ArtifactType.CLIENT_SPEC}
)


class RunInitiator:
    """Run initiation source constants."""

    API = "api"
    CLI = "cli"
    RETRY = "retry"
    SYSTEM = "system"


class WorkloadType:
    """Well-known workload type constants.

    workload_type on Run is free-form str | None. These constants
    document the standard vocabulary. Custom values are permitted.
    """

    FRAMING = "framing"
    IMPLEMENTATION = "implementation"
    EVALUATION = "evaluation"
    REFINEMENT = "refinement"
    WRAPUP = "wrapup"
    #: SIP-0109 §7.3: an increment cycle's first workload — the strategy role proposes.
    PROPOSAL = "proposal"


#: The workloads whose gate judges the implementation plan (#1864): the run that authored it, and
#: the run built under it, which is seeded with it (``implementation.yaml``'s
#: ``progress_implement``). A proposal run authors a change request, validated by its own handler,
#: and carries no plan: before SIP-0109 no gate followed any other workload with the plan on, so
#: the check never had to ask what it was judging.
PLAN_JUDGED_WORKLOADS = frozenset({WorkloadType.FRAMING, WorkloadType.IMPLEMENTATION})


class PromotionStatus:
    """Well-known artifact promotion status constants."""

    WORKING = "working"
    PROMOTED = "promoted"


# =============================================================================
# Exceptions — following auth/models.py pattern
# =============================================================================


class CycleError(Exception):
    """Base exception for cycle domain errors."""


class CycleNotFoundError(CycleError):
    """Raised when a cycle_id cannot be found."""


class RunNotFoundError(CycleError):
    """Raised when a run_id cannot be found."""


class IllegalStateTransitionError(CycleError):
    """Raised when a Run status transition is not legal. ``current`` is the status the run was
    found in, when the transition table is what refused."""

    def __init__(self, message: str = "", *, current: RunStatus | None = None) -> None:
        super().__init__(message)
        self.current = current


class GateAlreadyDecidedError(CycleError):
    """Raised when a conflicting gate decision is attempted."""


class RunTerminalError(CycleError):
    """Raised when an action is attempted on a Run in terminal state."""


class ProjectNotFoundError(CycleError):
    """Raised when a project_id cannot be found."""


class ProjectNotReadyError(CycleError):
    """Raised when a Cycle is prepared for a Project whose lifecycle accepts none (SIP-0112
    contract 1): registering, archived or failed. A typed refusal, never a 404."""


class StaleSourcePreconditionError(CycleError):
    """Raised when a Cycle's stated source precondition names a commit or Development
    Configuration revision the Project has moved past (SIP-0112 FR-09, §D.3), or the Project's
    upstream has, with drift in evidence the Cycle would rely on (FR-21, #2608): refused, never
    silently re-pinned."""


class ProjectRegistryReadOnlyError(CycleError):
    """Raised when a Project is written through a registry that refuses writes (SIP-0112
    FR-03, R3): the config file, or the writable registry with its write gate closed."""


class ProjectStateConflictError(CycleError):
    """Raised when a lifecycle operation meets a Project in a state it doesn't apply to: a
    sample application has no external source to validate, and a READY one is not validated
    again here (re-validation against drift is E.4.4's)."""


class ProjectBaselineMovedError(ProjectStateConflictError):
    """Raised when a validation would adopt a commit over a development baseline that moved after
    its caller read it (SIP-0112 H.30, #2862): another validation adopted ``held`` in between.
    Nothing is written. The caller reads the Project again, and validates again if it still must.
    """

    def __init__(self, message: str, *, held: str | None) -> None:
        super().__init__(message)
        self.held = held


class ProjectHasActiveWorkError(ProjectStateConflictError):
    """Raised when a Project is archived while it has work under way (SIP-0112 E.4.5, the SIP's
    "it must not implicitly abort or erase an active Cycle"): a Cycle not yet ended, or a Campaign
    started and not completed, between its Cycles included. The work is named; nothing is
    written, and nothing is aborted."""


class StaleProjectVersionError(CycleError):
    """Raised when a version-preconditioned Project write names a record version that is no
    longer the current one (SIP-0112 E.4.5; §API's "expected-version"): another change was
    recorded first. Nothing is written. ``current`` is the version the record is at, and its
    history says what changed (``GET /projects/{id}/history``)."""

    def __init__(self, message: str, *, current: int) -> None:
        super().__init__(message)
        self.current = current


class DevelopmentConfigurationNotFoundError(CycleError):
    """Raised when a Project has no Development Configuration, or not the revision asked for."""


class InheritedBaselineNotFoundError(CycleError):
    """Raised when a Project has no inherited baseline captured yet (SIP-0112 FR-20)."""


class DerivedProfileNotFoundError(CycleError):
    """Raised when a Project's latest baseline capture has no derived profile: none is captured,
    or it was captured before profiles were derived (SIP-0112 H.4, contract 8)."""


class StaleConfigurationRevisionError(CycleError):
    """Raised when a Development Configuration is recorded against a revision that is no longer
    the current one: another revision was recorded first (§D.2's version precondition)."""


class GoalSetNotFoundError(CycleError):
    """Raised when a Project has no goal set yet, or not the revision asked for (SIP-0115 §4)."""


class StaleGoalSetRevisionError(CycleError):
    """Raised when a goal-set revision is written against one that is no longer the latest:
    another revision was written first (SIP-0115 §4, as a Development Configuration's is)."""


class ProjectIdTakenError(CycleError):
    """Raised when a registration names a Project ID the registry already holds."""


class RegistrationKeyConflictError(CycleError):
    """Raised when an idempotency key that already registered a Project arrives with different
    content: a replay must repeat its request exactly."""


class ArtifactNotFoundError(CycleError):
    """Raised when an artifact_id cannot be found."""


class ArtifactUnreadableError(CycleError):
    """An artifact's record exists but can't be read whole (#2931): its metadata doesn't parse, or
    its content is missing or doesn't match the size and hash its metadata records. Never a
    subclass of ``ArtifactNotFoundError``: a reader that treats a missing artifact as absent must
    not read a damaged one as absent too."""


class BaselineNotAllowedError(CycleError):
    """Raised when baseline promotion is attempted on a fresh build strategy."""


class ValidationError(CycleError):
    """Raised for domain validation failures (e.g., unknown gate name)."""


class ProfileNotFoundError(CycleError):
    """Raised when a squad profile_id cannot be found."""


class ActiveProfileDeletionError(CycleError):
    """Raised when attempting to delete the active profile."""


class ProfileValidationError(CycleError):
    """Raised for squad profile validation failures (bad ID, unknown override keys)."""


class DeployedRosterError(CycleError):
    """The configured deployed-agent roster can't be read: the service's fault, not the request's."""


class PreflightRejectedError(CycleError):
    """Raised when the create-time preflight blocks a cycle (SIP-0095).

    Carries the joined blocking-finding messages: the requested workloads' roles the
    squad can't satisfy and/or models definitively not pulled. Maps to HTTP 422 —
    fail fast before the cycle is persisted or dispatched.

    ``codes`` are the blocking findings' codes, where the raise has them (the create
    preflight's decision): what a caller reads to tell one kind of refusal from another, never
    the message (#3045: a Campaign's launch refused only because no worker is available now
    waits for one).
    """

    def __init__(self, message: str = "", *, codes: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.codes = codes


# Allowed keys in AgentProfileEntry.config_overrides (SIP-0075 §5.5.1).
# Unknown keys are rejected with 422, not silently ignored.
ALLOWED_CONFIG_OVERRIDE_KEYS = frozenset(
    {
        "temperature",
        # #901: temperature's documented pair. Qwen-family model cards publish the two
        # together; permitting one and rejecting the other with a 422 meant an operator
        # tuning a squad could only reach a configuration the model was never tuned for.
        "top_p",
        "max_completion_tokens",
        "timeout_seconds",
        "reasoning",  # a ReasoningLevel, overriding the capability's declaration (#927)
    }
)

# Required roles that must be present in a squad profile for plan generation.
# Missing required roles are a hard error, not a silent fallback. (SIP-0075)
REQUIRED_PLAN_ROLES = frozenset({"strat", "dev", "qa", "data", "lead"})

# Required roles for refinement workloads. Refinement is lead + QA only. (SIP-0078 §5.10)
REQUIRED_REFINEMENT_ROLES = frozenset({"lead", "qa"})

# Required roles for wrap-up workloads. Wrap-up is data + QA + lead. (SIP-0080 §7.1)
REQUIRED_WRAPUP_ROLES = frozenset({"data", "qa", "lead"})

# Static role requirement per workload type — the single source of truth shared by
# dispatch-time step resolution (task_plan._resolve_workload_steps) and the create-time
# preflight (cycles.preflight.required_roles_decision), so the two never drift (SIP-0095 §2,
# R3). IMPLEMENTATION carries NO static role requirement: a builder-less squad gracefully runs
# the non-builder build path by design — the builder/materialized-plan mismatch is a
# dispatch/gate concern (#295), not a create-time check.
WORKLOAD_REQUIRED_ROLES: dict[str, frozenset[str]] = {
    WorkloadType.FRAMING: REQUIRED_PLAN_ROLES,
    WorkloadType.REFINEMENT: REQUIRED_REFINEMENT_ROLES,
    WorkloadType.EVALUATION: REQUIRED_PLAN_ROLES,
    WorkloadType.WRAPUP: REQUIRED_WRAPUP_ROLES,
    WorkloadType.IMPLEMENTATION: frozenset(),
    WorkloadType.PROPOSAL: frozenset({"strat"}),
}

# Roles that may appear in ``plan_authoring_contributors`` (SIP-0093 Rev 1). Homed
# here for the same reason as WORKLOAD_REQUIRED_ROLES above: two readers key off it —
# dispatch-time sequence construction (task_plan.build_planning_steps) and the
# create-time preflight (cycles.preflight.bind_mode_authoring_decision, #762) — and a
# duplicated literal is how those two drift.
VALID_PLAN_AUTHORING_CONTRIBUTORS = frozenset({"development", "qa", "strategy"})


# =============================================================================
# Validation helpers
# =============================================================================


def validate_workload_type(value: str | None) -> str | None:
    """Validate and normalize a workload_type value.

    Rules (SIP-0076 §9.8):
    - None is valid (legacy/unclassified run).
    - Leading/trailing whitespace is trimmed.
    - Empty string after trim is rejected (ValidationError).
    - Supplied value is preserved exactly after trim (no case normalization).
    """
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        raise ValidationError("workload_type must be a non-empty string or null")
    return trimmed


def resolve_config(applied_defaults: dict, execution_overrides: dict) -> dict:
    """The #426 single merge definition: overrides win over defaults.

    Module-level so pre-persist surfaces (the create route's preflight, which
    runs before a ``Cycle`` exists) evaluate the SAME effective config the
    runtime reads via ``Cycle.resolved_config()`` (#724 — two readers keying
    off different sources of truth is exactly the class this kills).
    """
    return {**applied_defaults, **execution_overrides}


# =============================================================================
# Frozen dataclasses — SIP-0064 §8
# =============================================================================


@dataclass(frozen=True)
class Project:
    """A registered Project. SIP-0064 §8.1, extended by SIP-0112's Project Record (E.4.1).

    The fields after ``prd_path`` are the record's. A Project the config registry reads is a
    sample application shipped in the image: ``READY`` at version 1, with no external source.
    """

    project_id: str
    name: str
    description: str
    created_at: datetime
    tags: tuple[str, ...] = ()
    prd_path: str | None = None
    lifecycle_status: ProjectLifecycleStatus = ProjectLifecycleStatus.READY
    record_version: int = 1
    source: ProjectSource | None = None
    ownership: ProjectOwnership | None = None
    development_configuration_revision: int | None = None
    #: SIP-0112 E.4.2: what the base ref named when the source was last reached (contract 1),
    #: and why a validation failed, while the Project is FAILED_REGISTRATION.
    development_baseline_commit: str | None = None
    integrated_upstream_commit: str | None = None
    validation_diagnostic: str | None = None


@dataclass(frozen=True)
class Gate:
    """Named decision point in a task flow. SIP-0064 §8.3."""

    name: str
    description: str
    after_task_types: tuple[str, ...]


@dataclass(frozen=True)
class TaskFlowPolicy:
    """Declared orchestration intent. SIP-0064 §8.3."""

    mode: str  # FlowMode value
    gates: tuple[Gate, ...] = ()


@dataclass(frozen=True)
class GateDecision:
    """Recorded gate decision on a Run. SIP-0064 §8.4.

    ``waived_checks``/``waiver_reason`` (SIP-0096 §6.5, #682): an explicit
    accept-with-waiver records the waived check ids and reason ON the decision
    — above the evidence, never mutating it. Empty/None on ordinary decisions
    and on all pre-#682 historical rows.
    """

    gate_name: str
    decision: str  # GateDecisionValue value
    decided_by: str
    decided_at: datetime
    notes: str | None = None
    waived_checks: tuple[str, ...] = ()
    waiver_reason: str | None = None


def validate_waiver_request(
    decision: str,
    waived_checks: Sequence[str],
    waiver_reason: str | None,
    unverified_ids: Collection[str] | None,
) -> str | None:
    """Validate an accept-with-waiver request (§6.5/AC#12) — error text or None.

    A waiver is never implicit and never mutates evidence: it requires an
    explicit approval, a non-empty reason, and check ids that are actually in
    the run's unverified disclosure (``unverified_ids``; ``None`` means no
    summary was ever persisted — then there is nothing to waive against).
    """
    if not waived_checks:
        if waiver_reason:
            return "waiver_reason requires waived_checks — a waiver names its checks"
        return None
    if decision != GateDecisionValue.APPROVED.value:
        return "a waiver is accept-with-waiver: only valid on an 'approved' decision"
    if not (waiver_reason or "").strip():
        return "a waiver requires a non-empty reason (§6.5: never implicit)"
    if unverified_ids is None:
        return "no verification summary recorded for this run — nothing to waive against"
    unknown = sorted(set(waived_checks) - set(unverified_ids))
    if unknown:
        return "waived checks are not in the run's unverified disclosure: " + ", ".join(unknown)
    return None


@dataclass(frozen=True)
class Cycle:
    """Experiment record — captures intent and configuration snapshot. SIP-0064 §8.2.

    A Cycle is created once and may have multiple Runs. All experiment parameters
    are immutable per Cycle (T5: applied_defaults and execution_overrides set once).
    """

    cycle_id: str
    project_id: str
    created_at: datetime
    created_by: str

    # Core experiment dimensions
    prd_ref: str | None
    squad_profile_id: str
    squad_profile_snapshot_ref: str
    task_flow_policy: TaskFlowPolicy

    # Execution mechanics
    build_strategy: str  # BuildStrategy value
    applied_defaults: dict = field(default_factory=dict)
    execution_overrides: dict = field(default_factory=dict)
    expected_artifact_types: tuple[str, ...] = ()

    # Extensible experiment context
    experiment_context: dict = field(default_factory=dict)

    # Cycle-request-profile name this cycle was created from — cycle-level config
    # provenance (SIP-0096). All runs of the cycle share it; None for cycles created
    # before this field existed.
    request_profile: str | None = None

    # Code lineage (#80): the framework version and the commit of the runtime-api that
    # created the cycle, stamped once at creation. The request profile above says which
    # configuration; these say which code. None for cycles created before the fields
    # existed, and for a commit the image did not record — unknown, never a guess.
    framework_version: str | None = None
    framework_git_sha: str | None = None
    # #1720: the deploy record current when the cycle was created — every service's image and
    # the models' weights, where framework_git_sha names only the runtime API's. None when no
    # deploy had been recorded.
    deploy_id: str | None = None
    # SIP-0109 (#1799): the campaign that launched the cycle, and why (a ``CycleKind`` value:
    # calibration, increment, repair or retry). None on a cycle no campaign launched, which is
    # otherwise unchanged (§19).
    campaign_id: str | None = None
    kind: str | None = None
    #: #2578 part 2: the increment the cycle belongs to, its proposal's id, set by the campaign's
    #: launcher from the launch's own binding: a repair or retry carries its increment's, a
    #: re-proposal a new one. None for a calibration and a cycle no campaign launched. A
    #: projection of the control log, which stays the campaign's source of truth.
    increment_id: str | None = None
    #: SIP-0112 contract 1 (E.4.3): an external Project's source, pinned before dispatch and
    #: never changed for this Cycle. None for a sample application.
    source_context: ProjectSourceContext | None = None
    #: What the cycle's work required and what the squad's agents supplied (SIP-0116 §10):
    #: the base set, the squad, the development profile, its requirements, the assignment and
    #: the content, with a digest. Written once, at creation, beside the roster hash above.
    #: ``None`` for a cycle created before the record existed: unknown, never reconstructed.
    skillset_record: dict | None = None

    notes: str | None = None

    # Operator cancellation flag. When True, derived status is CANCELLED
    # regardless of run state.
    cancelled: bool = False
    #: #3568: who cancelled it, as a gate decision names who decided it (``gate_attribution``).
    #: ``None`` on a cycle nobody cancelled, and on one cancelled before this was recorded.
    cancelled_by: str | None = None

    def with_overrides(self, extra: dict | None) -> Cycle:
        """The cycle as one of its runs sees it: ``extra``, a multi-workload run's forwarded
        overrides (SIP-0083), merged over its own. The persisted cycle carries none of them,
        so a reader of what a run was seeded with reads this, never the stored row (#1905: an
        increment's plan gate looked for its seeded manifest on the stored row, found none,
        and asked a human)."""
        if not extra:
            return self
        import dataclasses as _dc

        return _dc.replace(self, execution_overrides={**self.execution_overrides, **extra})

    def resolved_config(self) -> dict:
        """The cycle's effective execution config: overrides win over defaults.

        The single definition of the merge (#426): plan generation, the plan
        authoring prompt, and the gate-time validation net must all answer
        "what is configured?" from the same dict, or they drift into offering
        work one of them will refuse.
        """
        return resolve_config(self.applied_defaults, self.execution_overrides)


class HoldCause(StrEnum):
    """Why a binding hold was released (SIP-0110 §A.3.6, #2178)."""

    STORE_ANSWERED = "store_answered"
    INSTRUCTION_CHANGED = "instruction_changed"
    REBOUND = "rebound"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class HoldKind(StrEnum):
    """Why one record of a binding hold couldn't be bound: the store didn't answer, or an
    operator's input can't be bound (a required reference at the cycle's commit, an instruction
    over its budget, or one withdrawn or narrowed to nothing). A Campaign's hold ends by it."""

    STORE = "store"
    INPUT = "input"


@dataclass(frozen=True)
class BindingHold:
    """A run held on its task's binding sections (SIP-0110 §A.3.6, #2178): its task, each record
    it couldn't bind as ``(ref, reason, kind)``, and when and why the hold was released. The run is
    held while its last hold has no ``released_at`` and it is PAUSED."""

    hold_id: str
    task_id: str
    task_type: str
    unresolved: tuple[tuple[str, str, str], ...]
    held_at: datetime
    released_at: datetime | None = None
    cause: str | None = None
    #: The binding sections that held (``task_instructions``, ``project_instructions``), which
    #: say what an operator's change to release it was: none for a dispatch turn not given.
    sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunHalt:
    """A run halted by a task instruction's emergency withdrawal (SIP-0110 §A.3.8, T13; #2178):
    the instruction, who withdrew it and why, and the task the restart runs again from. ``None``
    there means the run only built on work that received it, in an earlier run of its cycle, so
    nothing in it restarts. ``restart_run_id`` is the run its cycle restarted it as."""

    record_id: str
    requested_by: str
    why: str
    requested_at: datetime
    restart_from_task_id: str | None = None
    restart_run_id: str | None = None


@dataclass(frozen=True)
class Run:
    """Single execution attempt of a Cycle. SIP-0064 §8.4."""

    run_id: str
    cycle_id: str
    run_number: int
    status: str  # RunStatus value
    initiated_by: str  # RunInitiator value
    resolved_config_hash: str
    resolved_config_ref: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    gate_decisions: tuple[GateDecision, ...] = ()
    artifact_refs: tuple[str, ...] = ()
    workload_type: str | None = None
    # #427: why the run reached FAILED, written once at finalize alongside the
    # terminal transition. None for non-failed runs and pre-1.4.4 history.
    failure_reason: str | None = None
    #: #2178: each time the run was held on a task's bindings, oldest first.
    binding_holds: tuple[BindingHold, ...] = ()
    #: #2178 (T13): the emergency withdrawal that halted it, if one did.
    halt: RunHalt | None = None

    @property
    def open_hold(self) -> BindingHold | None:
        """The hold the run waits on, if its last one has no release."""
        last = self.binding_holds[-1] if self.binding_holds else None
        return last if last is not None and last.released_at is None else None


@dataclass(frozen=True)
class ArtifactRef:
    """Immutable artifact metadata. SIP-0064 §8.5."""

    artifact_id: str
    project_id: str
    artifact_type: str
    filename: str
    content_hash: str
    size_bytes: int
    media_type: str
    created_at: datetime
    cycle_id: str | None = None
    run_id: str | None = None
    metadata: dict = field(default_factory=dict)
    vault_uri: str | None = None
    promotion_status: str = "working"

    # Prompt provenance — Stage 1: system prompt assembly (SIP-0084 §10)
    system_prompt_bundle_hash: str | None = None
    system_fragment_ids: tuple[str, ...] | None = None
    system_fragment_versions: tuple[str, ...] | None = None

    # Prompt provenance — Stage 2: request template rendering (SIP-0084 §10)
    request_template_id: str | None = None
    request_template_version: str | None = None
    request_render_hash: str | None = None

    # Prompt provenance — Stage 3: runtime invocation composition (SIP-0084 §10)
    capability_supplement_ids: tuple[str, ...] | None = None
    full_invocation_bundle_hash: str | None = None

    # Prompt provenance — environment (SIP-0084 §10)
    prompt_environment: str | None = None


@dataclass(frozen=True)
class AgentProfileEntry:
    """Agent configuration within a squad profile. SIP-0064 §8.6."""

    agent_id: str
    role: str
    model: str
    enabled: bool
    config_overrides: dict = field(default_factory=dict)
    #: The step roles this agent serves in this profile (SIP-0108 §10i item 1) — the
    #: role → agent map, declared and never inferred from a role name. ``role`` is what the
    #: agent IS (``generalist`` for the Solo arm's Han); this is what it DOES here, and for
    #: today's squads the two coincide and are both stated.
    #:
    #: **Empty is invalid, not "the agent's own role".** Every boundary that authors a
    #: profile refuses an enabled agent without one; the default exists so a value can be
    #: constructed and rejected, never so one can be interpreted.
    serves_roles: tuple[str, ...] = ()
    #: The ids of the skillsets this agent carries (SIP-0116 §5.2). Ids, never versions: an
    #: agent carries the version the deployment holds, and a requirement's constraint decides
    #: whether that version is compatible. Empty means the agent carries none, which is every
    #: agent before a stack declares requirements.
    skillsets: tuple[str, ...] = ()


@dataclass(frozen=True)
class SquadProfile:
    """Saved, versioned squad configuration. SIP-0064 §8.6."""

    profile_id: str
    name: str
    description: str
    version: int
    agents: tuple[AgentProfileEntry, ...]
    created_at: datetime
    #: When the registry last changed it. ``None`` for a profile that was never in one: the
    #: file's, or one not stored yet. No part of its snapshot identity.
    updated_at: datetime | None = None
