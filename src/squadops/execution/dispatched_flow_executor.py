"""
Dispatched flow executor adapter.

Dispatches cycle tasks to agent containers via RabbitMQ instead of
executing them in-process.  Each agent handles its own task using
its own LLM model and PromptService.

Tasks travel as a publish→consume request/reply over the ``{agent_id}_comms`` queue (SIP-0066).
It is the one ``FlowExecutionPort``: the in-process executor it was first modelled on, which no
composition root built, was deleted (#1984).
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import logging
import os
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from squadops.campaigns.increment_tree import (
    accepted_tree_contents,
    frozen_bundle_contents,
    increment_seed,
)
from squadops.campaigns.runner_acceptance import CandidateNotDelivered
from squadops.capabilities.assembly_notes import ASSEMBLY_NOTES_DOCUMENT
from squadops.capabilities.context_assembly import (
    ACCEPTANCE_WORKSPACE_FILTER,
    ARTIFACT_CONTENTS_LIMIT_BYTES,
    INCREMENT_CANDIDATE_FILTER,
    LANDING_PRIOR_OUTPUTS,
    PRIOR_SLOT_FAILURES_KEY,
    RETAKE_CURRENT_FILES_KEY,
    ArtifactFilter,
    ContentsOverLimit,
    ContentsUnavailable,
    dispatch_artifact_filter_spec,
    get_context_contract,
    manifest_surface_fragments,
    prior_slot_failures,
    retake_suite_files,
    wrapup_evidence_applies,
)
from squadops.capabilities.handlers.build_profiles import get_profile
from squadops.capabilities.lesson_supply import supply_the_dispatch
from squadops.capabilities.operation_supply import OperationSupplyError, tool_request
from squadops.capabilities.skill_stops import describe_stop
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.capabilities.tool_checks import AgentReport, unavailable
from squadops.capabilities.verification_scaffold_fill import SLOT_SUBJECT_DROPPED_KEY
from squadops.cycles.build_completeness import compute_missing_required_files
from squadops.cycles.checkpoint import RunCheckpoint
from squadops.cycles.contract_derivation import (
    CONTRACT_ARTIFACT_TYPE,
    SEEDED_MANIFEST_FILENAME,
    derive_and_store_contract,
    find_interface_manifest,
    is_interface_manifest,
    load_recorded_manifest_content,
)
from squadops.cycles.correction_signature import (
    REPAIR_DROPPED_MARKER,
    REPAIR_EMPTY_MARKER,
    REPAIR_REMOVAL_REFUSED_MARKER,
    REPAIR_STEP_FAILED_MARKER,
    REPAIR_SUBJECT_DROPPED_MARKER,
    REPAIR_SUITE_PASSES_ON_HEAD_MARKER,
)
from squadops.cycles.cycle_end import STOP_REASON_FOR_UNCOMPLETED_RUN, CycleStopReason
from squadops.cycles.cycle_outcome import resolve_cycle_outcome
from squadops.cycles.deletions import DELETIONS_KEY, deleted_paths, deletion_record
from squadops.cycles.emission_integrity import EMISSION_FAILURE_KEY, EmissionStatus, banked_as
from squadops.cycles.failure_attribution import (
    CONTENTS_OVER_LIMIT,
    WORKER_UNAVAILABLE,
    TerminalKind,
)
from squadops.cycles.failure_evidence import failing_cases_from_evidence
from squadops.cycles.flow_runs import end_open_flow_runs
from squadops.cycles.gate_decisions import record_gate_decision
from squadops.cycles.implementation_plan import ImplementationPlan
from squadops.cycles.manifest_authoring import (
    GATE_DECIDED_BY_NO_QUESTIONS,
    MANIFEST_ARTIFACT_TYPE,
    REVISION_RESTART_TASK_TYPE,
    open_questions,
)
from squadops.cycles.models import (
    APPROVING_DECISIONS,
    ArtifactRef,
    Cycle,
    DerivedProfileNotFoundError,
    DevelopmentConfigurationNotFoundError,
    FlowMode,
    GateDecision,
    GateDecisionValue,
    IllegalStateTransitionError,
    InheritedBaselineNotFoundError,
    Run,
    RunStatus,
    WorkloadType,
)
from squadops.cycles.naming import flow_run_name, flow_run_tags
from squadops.cycles.patch_verification import (
    retake_identity_mismatch,
    storage_altered_accepted_patch,
)
from squadops.cycles.rejection_baseline import (
    RejectionClassifier,
)
from squadops.cycles.replay import parse_replay_declaration, translate_checkpoint_for_replay
from squadops.cycles.run_ledger import RunLedger
from squadops.cycles.run_loop_summary import (
    REFUND_EMPTY_REPAIR_EMISSION,
    AbsentEmission,
    RefundedRound,
    RunTerminalDecision,
)
from squadops.cycles.scaffold_enforcement import (
    bound_record_or_none,
    enforce_frozen_ownership,
    named_producer,
)
from squadops.cycles.scaffold_integrity_evidence import (
    STAGE_ARTIFACT_STORAGE,
    STAGE_FAILED_EMISSION,
    emit_enforcement,
)
from squadops.cycles.task_outcome import (
    ContractComplianceViolation,
    CorrectionTerminationReason,
    FailureClassification,
    TaskOutcome,
)
from squadops.cycles.task_plan import REPAIR_TASK_TYPES, inject_contract_inputs
from squadops.cycles.vault_reads import (
    ArtifactUnavailable,
    retrieve_recorded,
    unavailable_kind,
)
from squadops.cycles.verification_contract import VerificationContract
from squadops.cycles.verification_normalize import has_blocking_failure, normalize_task_checks
from squadops.cycles.wrapup_models import verification_evidence_summary
from squadops.events.types import EventType
from squadops.execution.binding_holds import BindingFill, BindingHolds
from squadops.execution.correction_repair import CorrectionRepair, describe_failed_steps
from squadops.execution.correction_runner import CorrectionProtocolResult, CorrectionRunner
from squadops.execution.criterion_head_check import (
    check_criteria_on_head,
    refusal_entry,
    refused_on_head,
    store_head_check,
)
from squadops.execution.cycle_completion import CycleCompletion
from squadops.execution.execution_errors import (
    _CancellationError,
    _ExecutionError,
    _PausedError,
)
from squadops.execution.framing_gate_check import FramingGateCheck
from squadops.execution.patch_acceptance import (
    KEEP_PROGRESS,
    KEPT_ARTIFACTS_KEY,
    KEPT_NEXT_FAILURE_KEY,
    KEPT_OUTPUTS_KEY,
    PatchAcceptance,
    _record_repair_rejection,
)
from squadops.execution.product_acceptance import (
    ProductAcceptanceRefused,
    evaluate_product_increment,
    evaluated_at_delivery,
)
from squadops.execution.product_suite import judge_on_product_runner, left_to_the_product_runner
from squadops.execution.pulse_boundary_runner import PulseBoundaryRunner
from squadops.execution.run_admission import RunAdmission
from squadops.execution.run_completion import RunCompletion, resolve_terminal_outcome
from squadops.execution.run_provisioning import RunInProgress, RunProvisioning
from squadops.execution.scenario_baseline import (
    baseline_ending,
    judge_scenario_baselines,
    scenario_criteria_of,
)
from squadops.execution.setup_failure_correction import (
    attributed_setup_failure,
    screen_setup_failure,
    unrepaired_reading,
)
from squadops.execution.skill_supply import SkillSupply
from squadops.execution.source_checkout import (
    pinned_place,
    seed_checkout_artifacts,
    task_source_repository,
)
from squadops.execution.source_delivery import (
    SourceDelivery,
    SourceDeliveryRefused,
    deliver_source_change,
    regression_failure,
    regression_subject,
)
from squadops.execution.task_dispatcher import HandOff, TaskDispatcher
from squadops.execution.task_naming import build_task_name
from squadops.execution.workload_gate import GateOutcome, WorkloadGate, stored_change_request
from squadops.memory.emergency import EMERGENCY_RESTART_OVERRIDE, restart_checkpoint
from squadops.ports.comms.queue import QueueError
from squadops.ports.cycles.flow_execution import FlowExecutionPort
from squadops.ports.events.noop import NoOpCycleEventBus
from squadops.projects.models import SourceUnavailable
from squadops.projects.source_context import ProjectSourceContext
from squadops.projects.verification import REGRESSED as VERIFICATION_REGRESSED
from squadops.projects.verification import RepairOf
from squadops.projects.workspaces import SandboxUnavailable
from squadops.sandbox.models import RevisionOrigin, WorkspaceRevision
from squadops.stacks.scaffold import (
    InterfaceManifest,
    expand,
    is_scaffoldable_stack,
    verification_scaffold_for,
)
from squadops.stacks.verification_scaffold_emission import (
    VERIFICATION_SCAFFOLD_MANIFEST_ARTIFACT_TYPE,
    VERIFICATION_SCAFFOLD_MANIFEST_FILENAME,
    emit_verification_scaffold,
)
from squadops.stacks.verification_scaffold_gate import validate_execution_readiness
from squadops.tasks.models import (
    INPUT_REFUSAL_EVIDENCE,
    SKILL_STOP_EVIDENCE,
    TaskEnvelope,
    TaskResult,
    TaskResultStatus,
)
from squadops.tasks.task_types import (
    TaskType,
    authors_qa_suite,
    authors_source,
    corrects_only_executed_failures,
    fails_without_correction,
    runs_an_operation,
)
from squadops.telemetry.context import use_correlation_context
from squadops.telemetry.models import CorrelationContext, StructuredEvent

if TYPE_CHECKING:
    from squadops.campaigns.launcher import BoxVerdict
    from squadops.campaigns.product_routes import RouteRenderer
    from squadops.campaigns.progress import CampaignProgress
    from squadops.cycles.models import SquadProfile
    from squadops.execution.reply_router import ReplyRouter
    from squadops.ports.comms.queue import QueuePort
    from squadops.ports.cycles.artifact_vault import ArtifactVaultPort
    from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
    from squadops.ports.cycles.cycle_registry import CycleRegistryPort
    from squadops.ports.cycles.project_registry import ProjectRegistryPort
    from squadops.ports.cycles.squad_profile import SquadProfilePort
    from squadops.ports.cycles.workflow_tracker import WorkflowTrackerPort
    from squadops.ports.events.cycle_event_bus import CycleEventBusPort
    from squadops.ports.memory.recall import FailurePatternRecallPort
    from squadops.ports.outcomes import ProposalEvidencePort
    from squadops.ports.projects.goal_sets import GoalSetRegistryPort
    from squadops.ports.projects.source_repository import SourceRepositoryPort
    from squadops.ports.remote_execution import RemoteExecutionPort
    from squadops.ports.runtime.activity import RuntimeActivityPort
    from squadops.ports.runtime.assignments import AssignmentPort
    from squadops.ports.runtime.focus_lease import FocusLeasePort
    from squadops.ports.sandbox import ExecutionSandboxPort
    from squadops.ports.telemetry.llm_observability import LLMObservabilityPort
    from squadops.runtime.coordinator import RuntimeCoordinator

logger = logging.getLogger(__name__)

#: #870: per-entry and per-task bounds on the rejected-repair record — evidence for a
#: prompt block, not a transcript. Three entries covers every correction attempt any
#: profile currently budgets; 500 chars keeps a verbose check reason from bloating it.


#: The route's answer for a played task whose correction round left its tree as it was
#: (#3309): the task is not dispatched again. A step that runs an operation authors nothing,
#: so its re-dispatch reads the tree it has already read. Only an accepted or kept repair
#: changes that tree, and each of those comes with its own re-run. ``_TaskOutcomeRouter.route``
#: takes it from there, and the dispatcher never sees this token.
NOT_REPLAYED = "not_replayed"


def refund_empty_emission_attempt(
    correction_counter: dict[str, int], max_corrections: int, attempt: int
) -> bool:
    """Hand back a correction attempt whose repair emitted nothing (#1053).

    Mutates ``correction_counter`` in place and returns whether the refund was granted.
    Pure arithmetic on the shared counter, extracted so the executor and its test drive
    the SAME rule — a test that re-implements this would keep passing while the rule
    drifted, which is the failure mode this repo has paid for in other places.

    The allowance is its own key, deliberately: taking it from the correction pool the
    empty emission is failing to consume would be unbounded by construction. Once spent,
    an empty round is billed like any other, so a producer that never emits terminates.
    """
    refunds = correction_counter.get("empty_refunds", 0)
    if refunds >= max_corrections:
        return False
    correction_counter["empty_refunds"] = refunds + 1
    correction_counter["n"] = attempt
    return True


def record_absent_emission(ledger: RunLedger, task_result: Any, envelope: TaskEnvelope) -> None:
    """Record a task attempt whose response yielded no file (#566's marker; SIP-0108 §4.1).

    The attempt is #1304's ``prior_attempts`` stamp plus one — the same reading the failed-
    emission bank takes (#1436), so an absent emission and a banked one of one task agree on
    which attempt they were.
    """
    marker = (getattr(task_result, "outputs", None) or {}).get(EMISSION_FAILURE_KEY)
    if not isinstance(marker, dict):
        return
    signature = marker.get("signature")
    ledger.record_absent_emission(
        AbsentEmission(
            task_id=envelope.task_id,
            signatures=(str(signature),) if signature else (),
            attempt=int((envelope.inputs or {}).get("prior_attempts") or 0) + 1,
        )
    )


def _what_the_empty_round_was(protocol: CorrectionProtocolResult) -> str:
    """What a refunded round produced, for its log line (#998, #3020): a repair step that failed
    with no classification saying a retry repeats it, named with its error, or an emission with no
    content, named by its signatures. Never the second for the first."""
    if protocol.repair_failed_refundable:
        return (
            f"{REPAIR_STEP_FAILED_MARKER} ({describe_failed_steps(protocol.repair_failed_refundable)})"
            " with no classification saying a retry repeats it"
        )
    signatures = ", ".join(protocol.empty_emission_signatures) or "signature unreported"
    return f"the repair emitted no content ({signatures})"


def _what_ended_the_run(protocol: CorrectionProtocolResult, attempt: int, max_attempts: int) -> str:
    """The rest of a rewind's or an abort's failure reason (#3020): the round it was decided on,
    the attempts it leaves unspent, the classification it acted on, the first sentence of its
    rationale, and the plan delta that records it. Both paths end the run, and the bare path said
    none of this. A round that banked no delta says so."""
    unspent = max(max_attempts - attempt, 0)
    clause = (
        f": the correction decision ended the run at round {attempt} of {max_attempts}, "
        f"leaving {unspent} attempt{'' if unspent == 1 else 's'} unspent"
    )
    record = protocol.decision_record
    if not record:
        return clause + "; no plan delta recorded the decision"
    rationale = str(record.get("rationale") or "").strip()
    first = rationale.split(". ")[0].rstrip(".") if rationale else ""
    clause += f"; classification {record.get('classification') or 'unrecorded'}"
    if first:
        clause += f'; "{first}"'
    return clause + f" (see {record.get('artifact_id')})"


def _carry_retake_suite(
    result: TaskResult, envelope: TaskEnvelope, enriched_envelope: TaskEnvelope | None
) -> None:
    """SIP-0086 §12a change 3 (1.8.2 plan §3.3): a qa suite whose round's repair was refunded is
    re-taken as an edit request on the suite it already wrote, not a re-emission — the failed
    result's suite files ride the re-dispatch. A task that authors no qa suite has no handler to
    read them, so none is set."""
    if not authors_qa_suite(envelope.task_type):
        return
    suite = retake_suite_files(result.outputs)
    if not suite:
        return
    for env in (envelope, enriched_envelope):
        if env is not None:
            env.inputs[RETAKE_CURRENT_FILES_KEY] = dict(suite)
    logger.info(
        "retake_current_files: %d suite file(s) from %s ride the re-take as an edit request "
        "(SIP-0086 §12a): %s",
        len(suite),
        envelope.task_id,
        ", ".join(sorted(suite)),
    )


def _subject_dropped_summary(entries: Any) -> str:
    """``slot_subject_dropped: <slot>: <subject>; …`` — the refused slots a carry entry names
    (#2664). Each entry is a ``SlotSubjectVerdict.to_dict()`` the qa merge stamped."""
    return "slot_subject_dropped: " + "; ".join(
        f"{e.get('slot_id')}: {e.get('described') or e.get('failing_target')}"
        for e in entries or ()
        if isinstance(e, dict)
    )


def _carry_prior_slot_failures(
    result: TaskResult, envelope: TaskEnvelope, enriched_envelope: TaskEnvelope | None
) -> None:
    """SIP-0104 §13f (#2664): a fill-mode qa.test that failed in a slot is re-dispatched to
    re-fill that slot, which is a slot revision like a repair's. Its in-slot failures and the
    shells they were observed on ride the re-dispatch, so its merge is gated too.

    A result that ran no suite leaves the earlier carry standing: the last observation of
    those slots is still the one before it."""
    scaffold_input = (envelope.inputs or {}).get("verification_scaffold")
    if not isinstance(scaffold_input, dict):
        return
    carried = prior_slot_failures(result.outputs, scaffold_input)
    if carried is None:
        return
    for env in (envelope, enriched_envelope):
        if env is None:
            continue
        if carried:
            env.inputs[PRIOR_SLOT_FAILURES_KEY] = carried
        else:
            env.inputs.pop(PRIOR_SLOT_FAILURES_KEY, None)


def record_task_evidence(ledger: RunLedger, task_result, task_id: str) -> None:
    """Normalize a task's verification outputs into the run ledger.

    The end-of-run aggregation choke point reads this ledger, and every result is stamped
    with the producing task id (#379) so a repaired-and-re-run check resolves to its final
    state per ``(check_id, subject)``. Self-filtering: a transport retry carries no
    ``validation_result``/``test_result``, so nothing is recorded.

    Best-effort by design — a normalizer defect must never break task execution; the
    report path is guarded the same way.

    **One function, three callers (#1148).** This was a closure inside the sequential
    loop, so the fan-out path had no way to reach it and recorded nothing: a
    ``fan_out_fan_in`` run produced a verdict over an empty ledger, and under SIP-0096's
    "only executed-and-passed credits" rule that reads as `blocked_unverified` at best and
    as a silently thinner ledger at worst.
    """
    if task_result is None or not getattr(task_result, "outputs", None):
        return
    try:
        for check_result in normalize_task_checks(task_result.outputs, subject=task_id):
            ledger.record_check_result(check_result)
    except Exception:
        logger.warning("Verification-evidence recording failed", exc_info=True)


#: #1312: who is given the builder's assembly notes. The test author, and only the test
#: author — the qa repair renders no such appendix, and threading an input no handler
#: reads is how the old handoff got its shape (required, produced, consumed by nothing).
#: A set rather than a branch, so adding the repair later is a row here plus its renderer
#: (CLAUDE.md: tables over chains).
_ASSEMBLY_NOTES_READERS: frozenset[str] = frozenset({TaskType.QA_TEST})

#: #1522: the inputs ``_enrich_envelope`` derives from the run's stored artifacts. When a repair
#: is kept mid-loop (#1522), these are re-derived onto the envelope the retry loop
#: re-dispatches, so the re-run sees the kept set. Every other input rides unchanged: the
#: attempt carry (``_carry_facts_to_the_next_attempt``) lives on the same dict.
_STORE_DERIVED_INPUTS: tuple[str, ...] = (
    "artifact_refs",
    "artifact_contents",
    "assembly_notes",
    "acceptance_workspace_files",
    "workspace_revision_id",
)


@dataclasses.dataclass(frozen=True)
class _CorrectionRound:
    """What one correction round is, once its protocol has answered (map §4 step 3).

    ``max_attempts`` rides along because the refund in block 4 is bounded against the
    same number block 3 checked the budget against — reading the config twice would let
    the two disagree if a resolved value ever became per-round.
    """

    protocol: Any
    attempt: int
    max_attempts: int
    #: #1697: the run's round sequence. Unlike ``attempt``, a refund never resets it, so the
    #: round's task ids stay unique (src/squadops/execution/correction_ids.py).
    round_seq: int = 0


#: The run's own mutable execution state, named (1.7.5 recovery extraction map §4 step 6).
#:
#: `_execute_sequential` opened with sixteen bare locals, and every collaborator it called
#: took the six or ten of them it happened to need as positional arguments. The cost was
#: not length: it was that "what a run is, while it runs" existed only as the intersection
#: of a dozen parameter lists, so a new holder was another argument on another signature
#: and nothing said where it belonged.
#:
#: Three rules keep this from becoming a bag of everything, and they are the reason it is
#: substructures rather than one flat namespace:
#:
#: * **Only run-lived mutable execution state.** Ports and services are the executor's,
#:   bound at construction, and are not here. Task-local values are `_execute_task`'s
#:   parameters and locals, and are not here either.
#: * **Every field carries its owner and the issue that introduced it.** A field whose
#:   provenance nobody can state is a field nobody can retire.
#: * **A method takes the substructure it reads**, never the whole object — so no
#:   collaborator gains access to all run state merely because the object exists.


@dataclasses.dataclass
class _Produced:
    """What the run has emitted so far, in the three shapes its consumers read."""

    #: Role-keyed summaries threaded into every later task's prompt context.
    prior_outputs: dict[str, Any] = dataclasses.field(default_factory=dict)
    #: Every stored artifact id, in store order.
    all_artifact_refs: list[str] = dataclasses.field(default_factory=list)
    #: (id, ref) pairs — the build pre-resolution surface; appended last-wins on filename.
    stored_artifacts: list[tuple[str, ArtifactRef]] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class _CheckpointProgress:
    """SIP-0079 checkpoint/resume state: what is done, and what a resume may skip."""

    completed_task_ids: list[str] = dataclasses.field(default_factory=list)
    plan_delta_refs: list[str] = dataclasses.field(default_factory=list)
    skip_task_ids: set[str] = dataclasses.field(default_factory=set)


@dataclasses.dataclass
class _Routing:
    """SIP-0079 Phase 3 outcome-routing state."""

    #: Per-task attempt count — the D5 fallback table's input.
    task_attempt_counts: dict[str, int] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class _Correction:
    """The correction chain's run-lived state.

    Grouped because they are read together and by the same collaborators: the counter
    bounds the chain, the signature state decides whether it is progressing, the carry
    tells the next round why the last repair was refused, and the accepted ids stop a
    rewind discarding known-good state.
    """

    #: #374: run-level correction count, a holder because a `patch` re-runs the failed
    #: check inside dispatch_with_retry and must bump on each inner-loop correction.
    counter: dict[str, int] = dataclasses.field(default_factory=lambda: {"n": 0})
    #: #435 (1.5 A4): chain signature state keyed by failed task id — an exact adjacent
    #: repeat with structural candidates both times terminates as `plan_defect`.
    signature_state: dict[str, Any] = dataclasses.field(default_factory=dict)
    #: #870: what happened to each task's PREVIOUS repair, so the next round is told
    #: rather than re-deriving the failure blind.
    rejection_carry: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    #: SIP-0096 §17a: the checks each task's PREVIOUS repair disputed — its next round's
    #: analyzer runs before its repair, so a repair's dispute is read there or nowhere.
    dispute_carry: dict[str, list[dict[str, Any]]] = dataclasses.field(default_factory=dict)
    #: #994: task ids whose repair was accepted and stored this run — a rewind after one
    #: discards known-good state, so the correction policy is told.
    accepted_repair_task_ids: set[str] = dataclasses.field(default_factory=set)
    #: SIP-0109 §24do (#2933): qa task ids whose emission has had its one refusal for a criterion
    #: passing on the head. Kept here, not read from the carry, which keeps its last three entries.
    refused_on_head: set[str] = dataclasses.field(default_factory=set)
    #: §24do: the head's reading of the emission about to be accepted, by task id, taken before
    #: its acceptance and recorded after its collection (``_fail_if_criteria_pass_on_head``).
    head_readings: dict[str, Any] = dataclasses.field(default_factory=dict)
    #: SIP-0117 R5.32 (#3200): the played tasks that have had their one correction for a setup
    #: failure attributed to the candidate.
    setup_failure_repaired: set[str] = dataclasses.field(default_factory=set)


@dataclasses.dataclass
class _Ownership:
    """SIP-0100 scaffold-ownership state: what is frozen, what was rejected, what it cost.

    Grouped for the same reason: the bound record decides an enforcement, the carry tells
    the next attempt its edit was rejected instead of letting it fight the restore
    silently, and the counter is the only thing bounding a producer that keeps writing
    another producer's slot.
    """

    #: SIP-0100 2.4: frozen paths + bytes, bound once per run. None on unbound/legacy runs.
    bound_record: Any = None
    #: SIP-0100 3.4b (restore+signal): instructions from prior attempts' frozen-path
    #: restores, surfaced in the next correction attempt's failure_evidence.
    enforcement_carry: list[str] = dataclasses.field(default_factory=list)
    #: SIP-0100 3.4a: contract-compliance circuit breaker, SEPARATE from the convergence
    #: counter — cross-lane emissions are dropped, so they fail no task on their own.
    compliance_counter: dict[str, int] = dataclasses.field(default_factory=lambda: {"n": 0})


@dataclasses.dataclass
class _Cadence:
    """SIP-0070 cadence tracking — how far into the current interval the run is.

    Run-lived and mutable, so it belongs in ``RunState``; it is not in the map's list of
    holders only because it is declared after ``setup_pulse_context`` rather than at the
    top with the others. The pulse *configuration* beside it (``_PulseContext``) is
    derived once and never changes, so by the same rule it is NOT here.
    """

    task_count: int = 0
    started: float = 0.0
    interval_id: int = 1


@dataclasses.dataclass(frozen=True)
class _PulseContext:
    """SIP-0070 pulse configuration, derived once per run from applied_defaults.

    Frozen and outside ``RunState`` deliberately: it is run-*invariant*, and the rule for
    what goes in the state object is mutable execution state. A reader can tell the two
    apart by which class it came from, which is the point of keeping them separate.
    """

    milestone_bindings: Any
    cadence_suites: Any
    has_checks: bool
    cadence: Any
    engine: Any


@dataclasses.dataclass
class _Budget:
    """SIP-0079 RC-8 / #511: the run's time contract and when it started."""

    seconds: float | None
    started: float


@dataclasses.dataclass
class RunState:
    """Everything mutable that belongs to the run rather than to a task."""

    budget: _Budget
    produced: _Produced = dataclasses.field(default_factory=_Produced)
    checkpoint: _CheckpointProgress = dataclasses.field(default_factory=_CheckpointProgress)
    routing: _Routing = dataclasses.field(default_factory=_Routing)
    correction: _Correction = dataclasses.field(default_factory=_Correction)
    ownership: _Ownership = dataclasses.field(default_factory=_Ownership)
    cadence: _Cadence = dataclasses.field(default_factory=_Cadence)
    #: #796: in authored mode the contract comes into being mid-run, the moment the
    #: authoring stage lands a manifest; every task dispatched after that binds to it.
    #: Empty for seeded runs, whose contract was pinned at creation.
    authored: tuple[Any, Any] = (None, None)


#: Where a router keeps a hand-off's admission between its verdict and its routing (#3000).
_ADMITTED = "admitted_hand_off"


@dataclasses.dataclass
class _RunnerReading:
    """The product runner's reading of one failed attempt (#2818), taken while it is admitted."""

    #: The runner's pass, accepted as the task's verdict.
    accepted: TaskResult | None = None
    #: Otherwise the runner's reading in place of the image's (#2877), or the head's refusal of
    #: its pass (§24do); ``None`` when the runner read nothing, and the agent's result stands.
    judged: TaskResult | None = None


@dataclasses.dataclass(frozen=True)
class _TaskOutcomeRouter:
    """One task's routing of its failed attempts, built once per task by ``_execute_task``.

    These were three closures inside ``_execute_task`` (#1994, the extraction map's §4c step 3a).
    Routing stays the executor's (§6.1): the dispatcher receives ``route`` as its
    ``handle_task_outcome`` and only acts on the action token it returns. The values the
    closures captured are fields here, fixed when the router is built, exactly as the closures'
    defaults were fixed at definition time. Each method's first lines unpack them into the
    names the closures used, so the bodies are the closures' own lines.
    """

    executor: DispatchedFlowExecutor
    state: RunState
    envelope: TaskEnvelope
    enriched: TaskEnvelope
    cycle: Cycle
    run_id: str
    flow_run_id: str | None
    profile: SquadProfile | None
    interface_manifest: Any
    budget_guard: Callable[[], None]
    ledger: RunLedger
    #: SIP-0096 §6.4 (Phase 2): holds the latest failed result so the abort path — where the
    #: correction protocol raises from *inside* dispatch_with_retry before it can return — can still
    #: record the failing task's verification evidence. The #276-class evidence (a failed/not-executed
    #: qa.test that triggers the abort) is exactly what must survive, or a failed run reads as
    #: "0 verified" instead of red. ``_handle_task_outcome`` writes a verified patch into the same dict
    #: (``patched_result_holder``), and ``settle`` takes it from here.
    held: dict[str, Any] = dataclasses.field(default_factory=dict)

    async def next_action(self, result, _envelope, _enriched, _holder):
        executor, state, cycle, run_id = self.executor, self.state, self.cycle, self.run_id
        profile, flow_run_id, ledger = self.profile, self.flow_run_id, self.ledger
        interface_manifest, budget_guard = self.interface_manifest, self.budget_guard
        return await executor._handle_task_outcome(
            result=result,
            envelope=_envelope,
            enriched_envelope=_enriched,
            cycle=cycle,
            run_id=run_id,
            task_attempt_counts=state.routing.task_attempt_counts,
            correction_counter=state.correction.counter,
            correction_signature_state=state.correction.signature_state,
            scaffold_enforcement_carry=state.ownership.enforcement_carry,
            prior_outputs=state.produced.prior_outputs,
            all_artifact_refs=state.produced.all_artifact_refs,
            stored_artifacts=state.produced.stored_artifacts,
            completed_task_ids=state.checkpoint.completed_task_ids,
            plan_delta_refs=state.checkpoint.plan_delta_refs,
            profile=profile,
            flow_run_id=flow_run_id,
            patched_result_holder=_holder,
            interface_manifest=interface_manifest,
            budget_guard=budget_guard,
            repair_rejection_carry=state.correction.rejection_carry,
            repair_dispute_carry=state.correction.dispute_carry,
            bound_record=state.ownership.bound_record,
            compliance_counter=state.ownership.compliance_counter,
            accepted_repair_task_ids=state.correction.accepted_repair_task_ids,
            ledger=ledger,
        )

    async def admit(self, result) -> tuple[TaskResult, _RunnerReading]:
        """One failed attempt, admitted and read on the product's runner: the first step of its
        routing. Returns the admitted result and the runner's reading of it."""
        # #1323: authorize BEFORE holding. The held result is the base the repair
        # overlay is built from (``_try_accept_patch``) and the source the triage
        # bank stores (#971) — both must see the same authorized set, or a path
        # the producer may not write is admitted here and the repair that fixes
        # it is refused at storage for touching it.
        # #2949: the product runner reads the admitted result before it is banked, so the bank's
        # marker says what the attempt was: handed off when the runner's pass is accepted.
        reading = _RunnerReading()
        admitted = await self.executor._admit_failed_emission(
            result,
            self.envelope,
            self.cycle,
            self.run_id,
            self.state.produced.all_artifact_refs,
            bound_record=self.state.ownership.bound_record,
            compliance_counter=self.state.ownership.compliance_counter,
            read_hand_off=lambda taken: self.read_on_product_runner(taken, reading),
        )
        return admitted, reading

    async def hand_off_accepted(self, result) -> bool:
        """The dispatcher's ``HandOff.accepted`` (#3000): whether the product's runner passed the
        suite the qa image left to it, and the pass was accepted on the head.

        The dispatcher asks before it routes the attempt, so the task's signals end on this
        verdict. The admission and the reading are the routing's own first step: they are kept
        for ``route``, which is called next with the same reply and takes them from here, so
        nothing is admitted or run twice."""
        admitted = await self.admit(result)
        self.held[_ADMITTED] = (result, admitted)
        return admitted[1].accepted is not None

    async def route(self, result):
        """The dispatcher's ``handle_task_outcome``: route one failed attempt."""
        _envelope, _enriched, _holder = self.envelope, self.enriched, self.held
        _next_action, _record_task_evidence = self.next_action, self.record_evidence
        executor, state, cycle, run_id = self.executor, self.state, self.cycle, self.run_id
        interface_manifest, ledger = self.interface_manifest, self.ledger
        kept = _holder.pop(_ADMITTED, None)
        if kept is not None and kept[0] is result:
            # #3000: a hand-off's verdict was read before routing (``hand_off_accepted``).
            result, reading = kept[1]
        else:
            result, reading = await self.admit(result)
        _holder["result"] = result
        if ledger is not None:
            record_absent_emission(ledger, result, _envelope)
        if reading.accepted is not None:
            _record_task_evidence(result)
            _holder["patched_result"] = reading.accepted
            state.correction.accepted_repair_task_ids.add(_envelope.task_id)
            return "accept_patch"
        judged = reading.judged
        if judged is not None:
            # #2877: the qa image couldn't run the suite; the correction loop reads the product
            # runner's reading of it, not the image's "not run".
            result = judged
            _holder["result"] = result
        action = await _next_action(result, _envelope, _enriched, _holder)
        while action in (KEEP_PROGRESS, NOT_REPLAYED):
            if action == NOT_REPLAYED:
                # #3309: the round's repair wrote no file, or was refused, so the candidate's
                # tree is the one this play read. Playing it again reads the same thing (the
                # 2.9 window's case 1: two repairs that wrote nothing, two replays). The
                # reading in hand is routed as the replay's would have been, and the attempt
                # is recorded as a re-dispatched one is (#379).
                _record_task_evidence(result)
                if attributed_setup_failure(result.outputs):
                    # R5.32 spends one correction on a setup failure, and this was it. The
                    # play is given back unverified, and its kept attribution says what
                    # became of the repair. No repair was accepted, so the task is not
                    # recorded as holding one (#994).
                    told = state.correction.rejection_carry.get(_envelope.task_id) or [""]
                    _holder["patched_result"] = unrepaired_reading(result, told[-1])
                    return "accept_patch"
                # An executed failure stands, and is the next round's: the budget ends it.
                action = await _next_action(result, _envelope, _enriched, _holder)
                continue
            # #1522: the repair made progress and broke nothing (``retest_reduction``). It
            # becomes accepted state, and the retest's failure (the task run on the kept
            # tree) is routed as the next round's: nothing is re-dispatched. Every round
            # draws on the correction budget, so this ends when a round accepts, discards,
            # or the budget is spent. The round's failed attempt is recorded first, as a
            # re-dispatched one is below (#379).
            _record_task_evidence(result)
            result = await executor._store_kept_progress(
                _holder,
                _envelope,
                _enriched,
                cycle,
                run_id,
                state,
                interface_manifest=interface_manifest,
            )
            _holder["result"] = result
            action = await _next_action(result, _envelope, _enriched, _holder)
        if action == "continue":
            # SIP-0110 §0.2 (#2162): the re-dispatch is another authoring invocation. It asks
            # its unit's snapshot again and records its own exposure under its attempt;
            # before, it rode the first attempt's envelope and had none.
            # §3.6: a re-dispatch whose binding sections are incomplete holds the run here, at
            # the task's boundary, until re-supply completes it (#2178).
            # SIP-0116 §7: and it is handed its skills again, from the kept copy.
            await executor._skill_supply.hand(cycle, _envelope, _enriched)
            await executor._binding_holds.supplied(
                run_id,
                cycle,
                lambda: supply_the_dispatch(
                    (_envelope, _enriched),
                    recall=executor._failure_recall,
                    cycle=cycle,
                    run_id=run_id,
                    now=datetime.now(UTC),
                ),
            )
        if action == "accept_patch":
            # #994: remember that THIS task now has accepted, stored repaired
            # state. A later round's rewind re-authors from the checkpoint and
            # cannot preserve it, so the guard needs the fact and this loop is
            # the only place that holds it.
            state.correction.accepted_repair_task_ids.add(_envelope.task_id)
        if action in ("continue", "accept_patch"):
            # #379: this attempt failed — re-dispatched ("continue") or
            # superseded by a verified patch ("accept_patch", #389). Record
            # its evidence now so the ledger honestly holds the
            # failed→passed history; aggregation supersedes it to the final
            # state per (check_id, subject). Self-filtering: a transport retry
            # carries no validation_result/test_result → nothing is recorded.
            _record_task_evidence(result)
        return action

    async def read_on_product_runner(
        self, result: TaskResult, reading: _RunnerReading
    ) -> EmissionStatus:
        """#2818: a product's suite failing only ``tests_pass`` in the qa image is run again on the
        product's own runner, after its configured setup; a pass there judges the task. #2877: a
        suite the image couldn't run is read there whatever else failed. SIP-0109 §24do: the
        runner's pass is the emission's, read on the head before it is accepted, as an emission
        the agent reported succeeded is.

        The reading goes into ``reading``. The return is what the bank marks the emission
        (#2949): handed off when the qa image left the suite to the product's runner and the
        runner's pass is accepted, so the hand-off never reads as a failure the runner then
        passed. Failed otherwise, as before: the runner failed the suite or couldn't run it, the
        pass was refused on the head, or the image ran the suite and failed it (#2818's missing
        dependency), which is a failed attempt the runner overruled, not a hand-off."""
        # Read off the image's own row before the runner's reading is laid over it.
        handed_off = left_to_the_product_runner(result)
        judged = await self.executor._judged_on_product_runner(
            result, self.envelope, self.enriched, self.cycle, self.run_id
        )
        if judged is not None and judged.status == TaskResultStatus.SUCCEEDED:
            screened = await self.screen(judged)
            if screened.status == TaskResultStatus.SUCCEEDED:
                reading.accepted = judged
                return EmissionStatus.HANDED_OFF if handed_off else EmissionStatus.FAILED
            judged = screened
        reading.judged = judged
        return EmissionStatus.FAILED

    async def screen(self, result: TaskResult) -> TaskResult:
        """The dispatcher's ``screen_success``, and the router's for a pass on the product's
        runner: ``result`` before it is accepted, or the failure it is refused as (§24do)."""
        executor, state, cycle = self.executor, self.state, self.cycle
        screened = await executor._screen_on_head(
            result, self.envelope, self.enriched, cycle, self.run_id, state
        )
        if screened.status != TaskResultStatus.SUCCEEDED or not runs_an_operation(
            str(self.envelope.task_type)
        ):
            return screened
        # SIP-0117 R5.32 (#3200): a played scenario whose setup failed, read for whether the
        # failure is the candidate's own before its play is accepted as unverified.
        budget = cycle.resolved_config().get("max_correction_attempts", 2)
        return await screen_setup_failure(
            screened,
            self.envelope,
            self.enriched,
            cycle,
            vault=executor._artifact_vault,
            repository=executor._source_repository,
            registry=executor._project_registry,
            spent=state.correction.setup_failure_repaired,
            correction_left=state.correction.counter["n"] < budget,
        )

    def record_evidence(self, task_result) -> None:
        # The body is shared with the fan-out path (#1148) — see ``record_task_evidence``.
        ledger, _envelope = self.ledger, self.envelope
        record_task_evidence(ledger, task_result, _envelope.task_id)

    def settle(self, result: TaskResult) -> TaskResult:
        """After the dispatch: swap in a verified patch and record the final result (#1994, the
        extraction map's §4c step 3b)."""
        _last_failed_result, _record_task_evidence = self.held, self.record_evidence
        # #389: a verified patch supersedes the failed result — swap before
        # recording/collection so the ledger and artifact store see the
        # corrected outputs (repaired artifacts + executed-passed checks).
        patched = _last_failed_result.pop("patched_result", None)
        if patched is not None:
            result = patched

        # Every non-abort completion — success AND corrected-failure
        # (break_correction) — records its final result here; the abort path
        # above is the only other producer, so no task is double-recorded.
        _record_task_evidence(result)
        return result


def _flow_run_tags_for(cycle: Cycle) -> list[str]:
    """#1722, #1728: the cycle's Prefect tags, from what the cycle already holds. A replay
    declaration is validated at create; one that no longer parses is left untagged rather than
    failing the flow run's creation."""

    try:
        replay = parse_replay_declaration(cycle.execution_overrides or {})
    except ValueError:
        replay = None
    return flow_run_tags(
        project_id=cycle.project_id,
        framework_git_sha=cycle.framework_git_sha,
        deploy_id=cycle.deploy_id,
        campaign_id=cycle.campaign_id,
        increment_id=cycle.increment_id,
        kind=cycle.kind,
        replay_of=replay.source_run_id if replay else None,
    )


def _contents_unavailable(envelope: TaskEnvelope, missing: ContentsUnavailable) -> _ExecutionError:
    """#3120: the run ends ``infrastructure_failed``, a fault outside the work, when a file of a
    task's tree can't be read from the vault, classified by how the retrieval failed."""
    return _ExecutionError(
        f"task {envelope.task_id} ({envelope.task_type}) can't be handed its tree: {missing}",
        terminal=RunTerminalDecision(
            kind=TerminalKind.INFRASTRUCTURE_FAILED,
            termination_reason=str(missing),
            failure_classification=missing.kind,
            task_id=envelope.task_id,
        ),
    )


def _contents_refused(envelope: TaskEnvelope, refused: ContentsOverLimit) -> _ExecutionError:
    """#3118: the run ends ``input_refused`` when a task's tree is past its resolution's limit,
    classified ``contents_over_limit``. Its envelope would be the same at every dispatch."""
    return _ExecutionError(
        f"task {envelope.task_id} ({envelope.task_type}) can't be handed its tree: {refused}",
        terminal=RunTerminalDecision(
            kind=TerminalKind.INPUT_REFUSED,
            termination_reason=str(refused),
            failure_classification=CONTENTS_OVER_LIMIT,
            task_id=envelope.task_id,
        ),
    )


class DispatchedFlowExecutor(FlowExecutionPort):
    """Flow executor that dispatches tasks to agent containers via RabbitMQ.

    Uses a request/reply pattern: publishes a ``comms.task`` message to
    ``{agent_id}_comms``, then awaits the ``TaskResult`` via the
    :class:`ReplyRouter`, which holds a long-lived subscription on the agent's
    per-agent reply queue (``{agent_id}_replies``) and resolves a future keyed
    by ``task_id`` (SIP-0094).
    """

    def __init__(
        self,
        *,
        # #1987: every dependency the executor reads, or whose absence turns a check off, is
        # required with no default. A misspelled keyword is then a TypeError at construction,
        # never a dependency silently ``None``. ``None`` is still accepted where its meaning is
        # defined at the reader (no box read, a campaign ending logged unheard, a ruling gate
        # refused), but only when the caller writes it.
        cycle_registry: CycleRegistryPort | None,
        artifact_vault: ArtifactVaultPort | None,
        queue: QueuePort | None,
        squad_profile: SquadProfilePort | None,
        project_registry: ProjectRegistryPort | None,
        campaign_registry: CampaignRegistryPort | None,
        campaign_progress: CampaignProgress | None,
        box_verdict: BoxVerdict | None,
        # #1964: Cross-Cycle Memory's recall, asked before a plan's authoring tasks are built.
        # Required with no ``None`` meaning: 2.1's roots inject the inert recall that answers
        # empty, so the call site is live and nothing is handed until 2.2's adapter.
        failure_recall: FailurePatternRecallPort,
        # SIP-0113 §4.5 (§10t ruling 1): what a campaign's proposal task is shown of its accepted
        # tree, read when the run's plan is composed. Required with no ``None`` meaning: a root
        # with no evaluation store injects the evidence that has nothing to show.
        proposal_evidence: ProposalEvidencePort,
        # 1.8.2 item 15: the per-task wait is declared by the composition root, never
        # defaulted here — a default is the hung-agent detector nobody chose.
        task_timeout: float,
        # #2178: the launcher's fill of a campaign cycle's own bindings, which a run held on them
        # calls before it composes again (§5ad). Required at the factory, which is the roots'
        # seam. ``None``: no launcher runs here, so a held campaign cycle's missing binding
        # waits on the sweep's fill (``reconcile_bindings``).
        binding_fill: BindingFill | None = None,
        llm_observability: LLMObservabilityPort | None = None,
        workflow_tracker: WorkflowTrackerPort | None = None,
        event_bus: CycleEventBusPort | None = None,
        reply_router: ReplyRouter | None = None,
        assignment_port: AssignmentPort | None = None,
        activity_port: RuntimeActivityPort | None = None,
        coordinator: RuntimeCoordinator | None = None,
        focus_lease_port: FocusLeasePort | None = None,
        source_repository: SourceRepositoryPort | None = None,
        sandbox: ExecutionSandboxPort | None = None,
        route_renderer: RouteRenderer | None = None,
        # SIP-0117 (#3053, #3044): how the runtime itself reaches a worker. ``None``: no remote
        # execution is bound here, and a scenario's reading is not executed.
        remote_execution: RemoteExecutionPort | None = None,
        # SIP-0116 §8 (#3036): read at dispatch for an operation task's tool. Required at the
        # factory; ``None``: no worker tool is available, and such a task's run ends, naming it.
        worker_registry: Any | None = None,
        # #3235: each agent's own report of the remote execution it binds, read at dispatch for
        # the agent an operation task goes to. Required at the factory; ``None``: no worker
        # tool is available, and such a task's run ends, naming it.
        agent_report: AgentReport | None = None,
        # SIP-0115 §5.2: the goal sets a goal-set Campaign's proposal reads. Required at the
        # factory, the roots' seam. ``None``: such a proposal's run fails, naming it.
        goal_set_registry: GoalSetRegistryPort | None = None,
        run_completion: RunCompletion | None = None,
        correction_runner: CorrectionRunner | None = None,
        pulse_boundary_runner: PulseBoundaryRunner | None = None,
        task_dispatcher: TaskDispatcher | None = None,
        patch_acceptance: PatchAcceptance | None = None,
        correction_repair: CorrectionRepair | None = None,
    ) -> None:
        self._cycle_registry = cycle_registry
        self._failure_recall = failure_recall
        self._proposal_evidence = proposal_evidence
        # SIP-0109 §9.2: the campaign a cycle belongs to hears its increment gate open. A
        # campaign cycle run by an executor without one fails at that gate, loudly.
        self._campaign_registry = campaign_registry
        self._goal_set_registry = goal_set_registry
        # SIP-0109 §10: what a campaign does when one of its cycles ends (CycleCompletion).
        self._campaign_progress = campaign_progress
        # SIP-0109 §9.3 (#1802, #1928): whether a launch is allowed now, which a run start
        # also waits on. ``None`` reads no box.
        self._box_verdict = box_verdict
        self._binding_fill = binding_fill
        # #1929: set when the process begins to stop. A run interrupted from then on is left
        # as it was, for the startup re-attach (SIP-0109 §24am), never recorded as ended.
        self._stopping = False
        self._artifact_vault = artifact_vault
        # SIP-0116 §7: each dispatch is handed its skills from its cycle's kept copy.
        self._skill_supply = SkillSupply(artifact_vault)
        self._queue = queue
        self._reply_router = reply_router
        self._squad_profile = squad_profile
        self._project_registry = project_registry
        self._task_timeout = task_timeout
        self._llm_observability = llm_observability
        self._workflow_tracker = workflow_tracker
        # SIP-0089 §2.5: reserve-buffer guard dependency. Opt-in — when None,
        # the guard is skipped entirely (safe no-op until an AssignmentPort is
        # wired in the composition root).
        self._assignment_port = assignment_port
        # SIP-0089 §4.4 (executor-side instrumentation): opt-in RuntimeActivityPort.
        # When wired, each dispatched task opens a RuntimeActivity (start on
        # dispatch, complete/fail on reply) so an agent's current task is
        # observable. Best-effort — never breaks dispatch; None disables it.
        self._activity_port = activity_port
        # SIP-0089 §3.5 (#233): opt-in RuntimeCoordinator. When wired, recruitment
        # routes each participant ambient→cycle through the coordinator (acquiring
        # the cycle FocusLease) after the §2.5 guard passes, and releases them on
        # finalize. When None (memory registry / lite local cycles), recruitment
        # falls back to §2.5-only — a cycle never hard-fails for missing runtime
        # infra.
        self._coordinator = coordinator
        # #373: opt-in FocusLeasePort for the finalize-time stranded-lease sweep.
        # `release_participants` below clears the leases *this call* recorded;
        # this clears the ones the *run* holds — the difference is a recruitment
        # replay (#288 idempotent-skip, e.g. a resumed run), whose leases are
        # owned by this run but were never returned in `recruited_agent_ids`.
        self._focus_lease_port = focus_lease_port
        # SIP-0112 E.4.3: the managed clones a source-backed run starts from and is captured to,
        # and the sandbox its candidate is verified in.
        self._source_repository = source_repository
        self._sandbox = sandbox
        # SIP-0109 §24co: what renders a repository-backed increment's client routes, on the product
        # started from its declaration by the sandbox's scenario runner. The root builds it: this
        # module never imports the held-out scenarios' package (SIP-0113 §4.1). ``None``: none, so
        # each route a profile names is read ``blocked_unverified``.
        self._route_renderer = route_renderer
        # SIP-0117 (#3053, #3044): the runtime's own way to a worker, straight into the registry
        # the worker routes serve. A scenario criterion's baseline is read on it before
        # development, and its readings at an increment's delivery.
        self._remote_execution = remote_execution
        self._worker_registry = worker_registry
        self._agent_report = agent_report
        self._cancelled: set[str] = set()
        # SIP-0097 §6.4: run-completion collaborator (terminal path). Plain
        # injected collaborator with a default composed from this executor's
        # own deps — not a port.
        self._run_completion = run_completion or RunCompletion(
            cycle_registry=cycle_registry,
            artifact_vault=artifact_vault,
            llm_observability=llm_observability,
            workflow_tracker=workflow_tracker,
            activity_port=activity_port,
        )

        # SIP-0077: Cycle event bus (defaults to NoOp if not provided)
        if event_bus is None:
            event_bus = NoOpCycleEventBus()
        self._cycle_event_bus = event_bus
        # SIP-0097 §6.1: task-dispatch collaborator (request/reply transport +
        # per-task observability). Composed first — the correction and pulse
        # runners below depend on it (the §6 final dependency graph; the
        # slice-3/4 interim dispatch callables are retired per AC#9).
        self._task_dispatcher = task_dispatcher or TaskDispatcher(
            queue=queue,
            reply_router=reply_router,
            workflow_tracker=workflow_tracker,
            activity_port=activity_port,
            event_bus=event_bus,
            task_timeout=task_timeout,
            # §6.1 cancellation probe (#586). Wired on the single dispatcher
            # instance the correction and pulse runners below share, so cancel
            # reaches every dispatch path, not just the sequential loop top.
            is_cancelled=lambda run_id: self._is_cancelled(run_id),
            # SIP-0110 §0.11 (#2105): each authoring seam's envelope, recorded as it arrives.
            record_authoring_envelope=self._record_authoring_envelope,
        )
        # SIP-0097 §6.3: correction-protocol collaborator. store_artifact stays
        # an executor-supplied late-bound callable (artifact plumbing is §6.7
        # executor residual, residual-but-watched).
        # 1.7.5 recovery extraction map §4 step 5: the repair half, composed here beside
        # the runner that drives it and handed in, with its own injectable override. It
        # borrows the runner's `_dispatch_protocol_step` — the one seam that creates task
        # runs and emits the SIP-0087 task events, so correction repairs stay visible in
        # the Prefect UI. The lambda defers the lookup until the runner below exists.
        self._correction_repair = correction_repair or CorrectionRepair(
            dispatch_step=lambda *args, **kw: self._correction_runner._dispatch_protocol_step(
                *args, **kw
            ),
            failure_recall=failure_recall,
            hold=lambda *args, **kw: self._binding_holds.supplied(*args, **kw),
            skills=self._skill_supply,
        )
        self._correction_runner = correction_runner or CorrectionRunner(
            cycle_registry=cycle_registry,
            artifact_vault=artifact_vault,
            event_bus=event_bus,
            task_dispatcher=self._task_dispatcher,
            store_artifact=lambda *args, **kw: self._store_artifact(*args, **kw),
            failure_recall=failure_recall,
            correction_repair=self._correction_repair,
            judge_suite=lambda result, envelope, cycle, run_id: self._judged_on_product_runner(
                result, envelope, envelope, cycle, run_id
            ),
        )
        # 1.7.5 recovery extraction map §4 step 2: the accepted-patch collaborator, built
        # where CorrectionRunner is and with the same injectable override. It holds no
        # ports — the three SIP-0100 enforcement helpers and the retest are late-bound
        # callables, so this creates no second dependency-construction path (map's opening
        # constraint) and no third copy of `_emit_scaffold_integrity_evidence`.
        self._patch_acceptance = patch_acceptance or PatchAcceptance(
            reexecute_repaired_suite=(
                lambda *args, **kw: self._correction_runner.reexecute_repaired_suite(*args, **kw)
            ),
            reexecute_operation=(
                lambda *args, **kw: self._correction_runner.reexecute_operation(*args, **kw)
            ),
            enforce_frozen_ownership=lambda *args, **kw: self._enforce_frozen_ownership(
                *args, **kw
            ),
            emit_integrity_evidence=lambda *args, **kw: self._emit_scaffold_integrity_evidence(
                *args, **kw
            ),
            enforce_compliance_budget=lambda *args, **kw: self._enforce_compliance_budget(
                *args, **kw
            ),
            read_repaired_suite_on_head=lambda *args: self._read_repaired_suite_on_head(*args),
        )
        # SIP-0097 §6.2: pulse-boundary collaborator (boundary verification +
        # bounded repair loop). LLM observability is event-emission-only per
        # the observability ownership rule.
        self._pulse_boundary_runner = pulse_boundary_runner or PulseBoundaryRunner(
            cycle_registry=cycle_registry,
            event_bus=event_bus,
            llm_observability=llm_observability,
            task_dispatcher=self._task_dispatcher,
            store_artifact=lambda *args, **kw: self._store_artifact(*args, **kw),
            failure_recall=failure_recall,
            hold=lambda *args, **kw: self._binding_holds.supplied(*args, **kw),
            skills=self._skill_supply,
        )
        # SIP-0097 §6.6: per-run pulse summaries live on the RunLedger created
        # in execute_run() and passed explicitly; multi-workload forwarding
        # overrides are threaded execute_cycle() → execute_run() as a
        # parameter. The executor carries no per-run/per-cycle mutable
        # instance state (self._cancelled is the one cross-run exception).

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def execute_run(
        self,
        cycle_id: str,
        run_id: str,
        profile_id: str | None = None,
        *,
        forwarding_overrides: dict | None = None,
    ) -> None:
        """Execute a run by dispatching tasks to agent containers via RabbitMQ.

        ``forwarding_overrides`` is an adapter-internal keyword extension
        (SIP-0083 multi-workload forwarding, threaded from execute_cycle();
        SIP-0097 §6.6 — an immutable cycle-scoped value, never stored on the
        executor). Port callers use the positional FlowExecutionPort signature.
        """
        obs_ctx = None
        flow_run_id = None
        run_status = RunStatus.COMPLETED
        # SIP-0108 §4.1: a run that reaches the end of this block completed; the except block
        # replaces this with the decision the raise site declared.
        terminal = RunTerminalDecision(kind=TerminalKind.COMPLETED)
        ledger = RunLedger()
        # #1507 step 2: what the finally reads, recorded by provisioning and admission the moment
        # each is known, so a run that fails partway finalizes with exactly the state it reached.
        # recruited_agent_ids (SIP-0089 §3.5, #233) stays empty when recruitment defers or no
        # coordinator is wired.
        state = RunInProgress()
        # #1929: what failed was the process stopping (its pool closing, its reply waits
        # failed), not the run. The finally then leaves the run exactly as it was.
        interrupted = False

        try:
            # SIP-0109 §9.3 (#1802, #1928): no run starts when a launch would be refused.
            await self._run_admission.await_box(run_id, cycle_id)
            provisioned = await self._run_provisioning.prepare(
                state, cycle_id, run_id, profile_id, forwarding_overrides=forwarding_overrides
            )
            await self._run_admission.admit(state, provisioned.participating_agent_ids, run_id)
            seed_artifact_refs, interface_manifest = await self._run_provisioning.seed(
                state, provisioned, run_id
            )
            cycle, plan = state.cycle, state.plan
            profile, run_root = provisioned.profile, provisioned.run_root

            # LangFuse + Prefect observability setup
            obs_ctx, flow_run_id = await self._init_run_observability(
                cycle_id,
                run_id,
                cycle,
                plan,
            )

            # SIP-0087 B4: enter flow-level correlation scope so orchestrator
            # logs emitted between dispatches (workload progression, gate
            # decisions, executor lifecycle) carry flow_run_id (and no
            # task_run_id) and land in the flow-run pane in the Prefect UI.
            # TaskDispatcher.dispatch_task nests its own per-task scope inside this one.
            flow_ctx = CorrelationContext(cycle_id=cycle_id, flow_run_id=flow_run_id)
            with use_correlation_context(flow_ctx):
                logger.info(
                    "Executing run %s for cycle %s (%d tasks, mode=%s, dispatch=dispatched)",
                    run_id,
                    cycle_id,
                    len(plan),
                    cycle.task_flow_policy.mode,
                )

                # Dispatch based on policy mode
                mode = cycle.task_flow_policy.mode
                if mode == FlowMode.SEQUENTIAL:
                    await self._execute_sequential(
                        plan,
                        run_id,
                        cycle,
                        flow_run_id,
                        seed_artifact_refs,
                        obs_ctx=obs_ctx,
                        profile=profile,
                        run_root=run_root,
                        ledger=ledger,
                        interface_manifest=interface_manifest,
                    )
                elif mode == FlowMode.FAN_OUT_FAN_IN:
                    await self._execute_fan_out(plan, run_id, cycle, flow_run_id, ledger=ledger)
                elif mode == FlowMode.FAN_OUT_SOFT_GATES:
                    await self._execute_sequential(
                        plan,
                        run_id,
                        cycle,
                        flow_run_id,
                        seed_artifact_refs,
                        obs_ctx=obs_ctx,
                        profile=profile,
                        run_root=run_root,
                        ledger=ledger,
                        interface_manifest=interface_manifest,
                    )
                else:
                    await self._execute_sequential(
                        plan,
                        run_id,
                        cycle,
                        flow_run_id,
                        seed_artifact_refs,
                        obs_ctx=obs_ctx,
                        run_root=run_root,
                        ledger=ledger,
                        interface_manifest=interface_manifest,
                    )

                await self._require_proposal_output(run_id)

                # Success -> completed
                await self._cycle_registry.update_run_status(run_id, RunStatus.COMPLETED)
                self._cycle_event_bus.emit(
                    EventType.RUN_COMPLETED,
                    entity_type="run",
                    entity_id=run_id,
                    context={
                        "cycle_id": cycle_id,
                        "run_id": run_id,
                        "project_id": cycle.project_id,
                    },
                )
                logger.info("Run %s completed successfully", run_id)

        except asyncio.CancelledError:
            interrupted = self._stopping
            raise
        except Exception as exc:
            if self._stopping:
                # #1929: the shutdown's own failure, read as the run's, recorded a restart as a
                # run failure whenever the write reached an open pool, and the re-attach then
                # skipped the run. Raised as a cancellation, so the cycle loop records no end.
                interrupted = True
                logger.warning(
                    "run_left_for_reattach run=%s: the process is stopping (%s: %s); the run is "
                    "left as it was, for the startup re-attach (#1929, SIP-0109 §24am)",
                    run_id,
                    type(exc).__name__,
                    exc,
                )
                raise asyncio.CancelledError(f"process stopping: {exc}") from exc
            # SIP-0097 §6.4: the exception→status mapping is owned by the
            # run-completion module; this block persists, emits, and logs
            # what the mapping decides (behavior-preserving collapse of the
            # former per-class handlers).
            outcome = resolve_terminal_outcome(exc, run_id)
            run_status = outcome.run_status
            terminal = outcome.terminal
            await self._safe_transition(
                run_id, outcome.run_status, failure_reason=outcome.failure_reason
            )
            self._cycle_event_bus.emit(
                outcome.event_type,
                entity_type="run",
                entity_id=run_id,
                context={"cycle_id": cycle_id, "run_id": run_id},
                payload=outcome.event_payload,
            )
            if outcome.log_kind == "exception":
                logger.exception(outcome.log_message)
            elif outcome.log_kind == "error":
                logger.error(outcome.log_message)
            else:
                logger.info(outcome.log_message)

        finally:
            # #1929: an interrupted run is left exactly as it was. Its recruits' leases are the
            # startup reaper's, and its finalization the run's own, once the re-attach ends it.
            if not interrupted:
                await self._run_admission.release(run_id, state.recruited_agent_ids)
                await self._run_completion.finalize(
                    cycle_id,
                    run_id,
                    run_status,
                    obs_ctx,
                    flow_run_id,
                    cycle=state.cycle,
                    plan=state.plan,
                    ledger=ledger,
                    contract=state.verification_contract,
                    usage=self._task_dispatcher.take_run_usage(run_id),
                    revision_forms=self._task_dispatcher.take_run_revision_forms(run_id),
                    lint_findings=self._task_dispatcher.take_run_lint_findings(run_id),
                    terminal=terminal,
                )

    async def _require_proposal_output(self, run_id: str) -> None:
        """#2213: a proposal run completes only with the change request it exists to write
        (SIP-0109 §9.1). Without one it fails here, with that as its reason, and the cycle ends
        ``proposal_failed`` under the campaign's ``max_proposal_run_retries``. It used to complete,
        and the increment gate then raised where nothing heard it."""
        if self._cycle_registry is None:
            raise RuntimeError(
                "a run's outputs are read through the cycle registry, and none was given"
            )
        run = await self._cycle_registry.get_run(run_id)
        if getattr(run, "workload_type", None) != WorkloadType.PROPOSAL:
            return
        if await stored_change_request(self._artifact_vault, run) is None:
            raise _ExecutionError(f"proposal run {run_id} stored no change request (#2213)")

    def begin_shutdown(self) -> None:
        """The process is stopping (#1929). A run interrupted from here on is left as it was,
        for the startup re-attach, never recorded as failed by its own shutdown."""
        self._stopping = True
        logger.info("flow_executor_stopping: runs interrupted from here are left for re-attach")

    async def cancel_run(self, run_id: str) -> None:
        """Cancel an in-progress run."""
        self._cancelled.add(run_id)
        try:
            await self._cycle_registry.cancel_run(run_id)
        except Exception:
            logger.warning("cancel_run: registry cancel failed for %s", run_id, exc_info=True)

    # ------------------------------------------------------------------
    # Multi-workload orchestration (SIP-0083)
    # ------------------------------------------------------------------

    async def execute_cycle(
        self,
        cycle_id: str,
        first_run_id: str,
        profile_id: str | None = None,
        *,
        reentry: bool = False,
    ) -> None:
        """Execute a full cycle (``_execute_workloads``), and end it when its execution raises
        outside a run.

        #2931: ``execute_run`` maps every failure inside a run to a terminal status, but the loop
        around the runs (re-entry's position lookup, the forwarding rebuild, a gate's reading)
        had no handler. An exception there escaped to the campaign launcher, which only logged it,
        so a re-attached run stayed ``running`` with no owner and its campaign waited with no row.
        Now the cycle's latest run, when still live, is failed with the escape named, and the cycle
        ends ``run_failed`` through the completion boundary, so its campaign hears it and acts as
        on any failed run. The exception is raised on, so it is still logged where it was. A
        cancellation, and a failure while the process is stopping (#1929, left for the re-attach),
        are left as they were."""
        try:
            await self._execute_workloads(cycle_id, first_run_id, profile_id, reentry=reentry)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._stopping:
                await self._end_escaped_cycle(cycle_id, exc)
            raise

    async def _end_escaped_cycle(self, cycle_id: str, exc: Exception) -> None:
        """Fail the cycle's live run and end the cycle ``run_failed`` (#2931). Never raises: a
        failure here is logged beside the escape it was ending."""
        registry = self._cycle_registry
        if registry is None:
            return
        try:
            if await registry.get_cycle_end(cycle_id) is not None:
                return  # it ended before the escape: nothing is left to end
            runs = [
                r
                for r in await registry.list_runs(cycle_id)
                if r.status != RunStatus.CANCELLED.value
            ]
            if not runs:
                return
            latest = max(runs, key=lambda r: r.run_number)
            if latest.status in (RunStatus.RUNNING.value, RunStatus.QUEUED.value):
                await self._safe_transition(
                    latest.run_id,
                    RunStatus.FAILED,
                    failure_reason=(
                        f"the cycle's execution raised outside a run: {type(exc).__name__}: {exc}"
                    ),
                )
            ended = await registry.get_run(latest.run_id)
            await self._cycle_completion.end(cycle_id, ended, CycleStopReason.RUN_FAILED)
            logger.error(
                "cycle_execution_escaped_and_ended",
                extra={"cycle_id": cycle_id, "run_id": latest.run_id, "error": type(exc).__name__},
            )
        except Exception:
            logger.exception("cycle_execution_escape_not_ended", extra={"cycle_id": cycle_id})

    async def _execute_workloads(
        self,
        cycle_id: str,
        first_run_id: str,
        profile_id: str | None = None,
        *,
        reentry: bool = False,
    ) -> None:
        """Execute a full cycle by iterating over workload_sequence.

        ``reentry`` is an adapter-internal keyword extension, as ``execute_run``'s
        ``forwarding_overrides`` is (port callers use the positional signature). Only the
        campaign's startup re-attach passes it (#1922): ``first_run_id`` is the run the cycle
        stopped at when the process died, and a completed one is taken from its gate (or the
        cycle's end), never run again.

        execute_run() returns once the run has ended or been deferred: completed, failed,
        cancelled, or paused (#1754). Only a completed run advances the sequence; any other
        status stops it, with the reason ``STOP_REASON_FOR_UNCOMPLETED_RUN`` names. Decision
        semantics for inter-workload gates are interpreted here, not in the polling helper.
        """
        cycle = await self._cycle_registry.get_cycle(cycle_id)
        workload_sequence = cycle.resolved_config().get("workload_sequence", [])

        # Single-workload fast path (D7)
        if len(workload_sequence) <= 1:
            run_id, overrides = first_run_id, None
            while True:
                if overrides is None:
                    await self.execute_run(cycle_id, run_id, profile_id)
                else:  # an emergency withdrawal's restart (T13)
                    await self.execute_run(
                        cycle_id, run_id, profile_id, forwarding_overrides=overrides
                    )
                ended = await self._cycle_registry.get_run(run_id)
                entry = workload_sequence[0] if workload_sequence else {"type": ended.workload_type}
                restart = await self._emergency_restart(cycle, ended, entry, overrides)
                if restart is None:
                    break
                run_id, overrides = restart
            await self._cycle_completion.end(cycle_id, ended, CycleStopReason.SINGLE_WORKLOAD_ENDED)
            return

        # #257: support resuming mid-sequence. first_run_id may be a later
        # workload's run (a resumed/deferred run), not the position-0 run. Start
        # the loop at that run's workload index so earlier, already-completed
        # workloads aren't re-run and the resumed run isn't double-executed.
        # Cycle-create passes the first run, which resolves to index 0.
        start_index = await self._starting_workload_index(cycle_id, first_run_id)
        entered_completed = (
            reentry
            and (await self._cycle_registry.get_run(first_run_id)).status
            == RunStatus.COMPLETED.value
        )
        current_run_id = first_run_id
        # SIP-0097 §6.6: forwarding overrides are a cycle-scoped value threaded
        # into each run invocation, not executor state. Built at the end of
        # workload i, consumed by workload i+1's execute_run.
        forwarding_overrides: dict | None = None
        if start_index > 0:
            # #434: a mid-sequence entry (post-crash retry, #257 resume) has no
            # threaded value — rebuild it from durable state so the resumed
            # path forwards exactly what the uninterrupted loop would have.
            forwarding_overrides = await self._rebuild_forwarding_overrides_on_entry(
                cycle, cycle_id, start_index
            )
        # #522: framing re-rolls on a system plan-validation rejection. `while`
        # (not `for`) so a re-roll can re-process the SAME workload index — the
        # re-roll path `continue`s without the tail `i += 1`.
        #
        # #1030: the default is 2, matching `manifest_max_attempts`'s posture — a
        # system rejection is a stochastic authoring fault that gets bounded
        # retries BY DEFAULT. It shipped as 0, which no profile overrode, so the
        # whole #522/#669 machinery (including rejection-context threading into
        # the re-authoring prompts) was dead code until the first live #1013
        # rejection dead-ended cyc_9bb225e19448 after a CORRECT refusal. The
        # knob stays config-overridable; 0 still disables deliberately.
        framing_rerolls = 0
        max_framing_rerolls = int(cycle.resolved_config().get("framing_max_rerolls", 2))
        # #811: operator-requested revisions are counted SEPARATELY from system re-rolls and
        # bounded by ``manifest_max_attempts`` (§5c.6), not ``framing_max_rerolls``. The
        # latter defaults to 0 and the validated profiles do not set it, so sharing it would
        # ship this switched off — and it conflates a stochastic framing fault the system
        # retries with a deliberate instruction from a human.
        framing_revisions = 0
        max_framing_revisions = int(cycle.resolved_config().get("manifest_max_attempts", 2))
        i = start_index
        # #1507 step 3: every way the loop ends names why, and meets CycleCompletion after it.
        run = None
        stopped_because = CycleStopReason.SEQUENCE_COMPLETED
        ending_detail: str | None = None
        while i < len(workload_sequence):
            workload_entry = workload_sequence[i]
            # #1922: the first gate of a re-entry reads the decision already recorded on it.
            reentered_at_gate = entered_completed
            if entered_completed:
                entered_completed = False
            else:
                await self.execute_run(
                    cycle_id,
                    current_run_id,
                    profile_id,
                    forwarding_overrides=forwarding_overrides,
                )

            # Check terminal status (compare persisted string values). #1754: anything but a
            # completed run stops the sequence. A paused run read as completed was gated, its
            # empty plan rejected, and each framing re-roll cancelled it.
            run = await self._cycle_registry.get_run(current_run_id)
            # T13 (#2178): a run halted by an emergency withdrawal restarts in its own place.
            restart = await self._emergency_restart(
                cycle, run, workload_entry, forwarding_overrides
            )
            if restart is not None:
                current_run_id, forwarding_overrides = restart
                continue  # same index: the restart runs this workload again
            if run.status != RunStatus.COMPLETED.value:
                self._cycle_event_bus.emit(
                    EventType.WORKLOAD_COMPLETED,
                    entity_type="workload",
                    entity_id=current_run_id,
                    context={"cycle_id": cycle_id, "run_id": current_run_id},
                    payload={
                        "workload_type": workload_entry.get("type"),
                        "terminal_status": run.status,
                    },
                )
                stopped_because = STOP_REASON_FOR_UNCOMPLETED_RUN[RunStatus(run.status)]
                break

            self._cycle_event_bus.emit(
                EventType.WORKLOAD_COMPLETED,
                entity_type="workload",
                entity_id=current_run_id,
                context={"cycle_id": cycle_id, "run_id": current_run_id},
                payload={
                    "workload_type": workload_entry.get("type"),
                    "terminal_status": RunStatus.COMPLETED.value,
                },
            )

            # Last workload — done
            if i >= len(workload_sequence) - 1:
                stopped_because = CycleStopReason.SEQUENCE_COMPLETED
                break

            # Inter-workload gate
            gate_name = workload_entry.get("gate")
            if gate_name and gate_name != "auto":
                try:
                    gate = await self._workload_gate.decide(
                        cycle=cycle,
                        cycle_id=cycle_id,
                        run=run,
                        workload_entry=workload_entry,
                        gate_name=gate_name,
                        current_run_id=current_run_id,
                        forwarding_overrides=forwarding_overrides,
                        framing_rerolls=framing_rerolls,
                        framing_revisions=framing_revisions,
                        max_framing_rerolls=max_framing_rerolls,
                        max_framing_revisions=max_framing_revisions,
                        reentry=reentered_at_gate,
                    )
                except _CancellationError:
                    # #2301: the run was cancelled while its gate waited. An expired escalation
                    # parks it there (SIP-0109 §24bj). That is an ending, not a gate defect. The
                    # run completed before the gate waited, so this copy of it reads ``completed``:
                    # the ending is told the run as stored, or the campaign never hears the park.
                    # mypy: the registry is wired for every cycle this runs; it read the cycle above.
                    logger.info(
                        "inter_workload_gate_run_cancelled",
                        extra={"cycle_id": cycle_id, "run_id": run.run_id, "gate": gate_name},
                    )
                    run = await self._cycle_registry.get_run(run.run_id)  # type: ignore[union-attr]
                    stopped_because = CycleStopReason.RUN_CANCELLED
                    break
                except ArtifactUnavailable as unread:
                    # #3128 (SIP-0109 §24ei): the gate couldn't read an artifact the run's record
                    # names. That is the vault's fault and says nothing about the plan, so the
                    # cycle ends as the environment's, naming the artifact, and never as a plan
                    # rejected for want of what was never read.
                    logger.error(
                        "inter_workload_gate_input_unavailable",
                        extra={
                            "cycle_id": cycle_id,
                            "run_id": current_run_id,
                            "gate": gate_name,
                            "artifact_id": unread.artifact_id,
                            "kind": unread.kind,
                        },
                    )
                    stopped_because = CycleStopReason.GATE_INPUT_UNAVAILABLE
                    ending_detail = str(unread)
                    break
                except Exception:
                    # #2213: every raise in the gate is a defect, and one here used to escape a
                    # task nothing awaits, leaving the campaign waiting with no row. The cycle
                    # ends through the completion boundary instead, which records why and tells
                    # the campaign.
                    logger.exception(
                        "inter_workload_gate_failed",
                        extra={"cycle_id": cycle_id, "run_id": current_run_id, "gate": gate_name},
                    )
                    stopped_because = CycleStopReason.GATE_FAILED
                    break
                current_run_id, forwarding_overrides = (
                    gate.current_run_id,
                    gate.forwarding_overrides,
                )
                framing_rerolls, framing_revisions = gate.framing_rerolls, gate.framing_revisions
                if gate.outcome is GateOutcome.RE_EXECUTE:
                    continue  # same index — re-execute framing
                if gate.outcome is GateOutcome.STOP:
                    stopped_because = gate.stopped_because
                    break

            # Positional duplicate guard (D14).
            # Assumes runs are created in sequence order by this orchestration
            # loop and no out-of-band run creation targets the same position.
            next_workload = workload_sequence[i + 1]
            all_runs = await self._cycle_registry.list_runs(cycle_id)
            non_cancelled = sorted(
                [r for r in all_runs if r.status != RunStatus.CANCELLED.value],
                key=lambda r: r.run_number,
            )

            # Build forwarding overrides for the next workload's execute_run()
            forwarding_overrides = await self._build_forwarding_overrides(
                cycle,
                run,
            )

            if len(non_cancelled) > i + 1:
                current_run_id = non_cancelled[i + 1].run_id
            else:
                next_run = await self._create_next_workload_run(
                    cycle,
                    run,
                    next_workload,
                    config_hash=run.resolved_config_hash,
                )
                current_run_id = next_run.run_id

            self._cycle_event_bus.emit(
                EventType.WORKLOAD_ADVANCED,
                entity_type="workload",
                entity_id=current_run_id,
                context={"cycle_id": cycle_id, "run_id": current_run_id},
                payload={"workload_type": next_workload.get("type")},
            )
            i += 1

        # #1507 step 3: the completion boundary — one CycleEnd for every way the cycle ended.
        if run is not None:
            await self._cycle_completion.end(cycle_id, run, stopped_because, detail=ending_detail)

    @staticmethod
    def _typed_workload_position(run, workload_sequence, non_cancelled) -> int | None:
        """#880: a run's own ``workload_type`` is authoritative for its position.

        The purely positional map (D14) counts FAILED runs, so a failed
        implementation occupies its slot forever and a retry run indexes past
        the sequence end — sitting ``queued`` with no error, no log, no
        terminal state (roll 14, `run_ae48ceb8d12d`). The run record has
        carried its workload_type since #433; resolving from it makes a
        retry-after-failure map to the SAME position as the run it retries.

        Repeated types are disambiguated by ordinal (this run's rank among
        non-cancelled runs of its type), clamped to the type's last occurrence
        — which is exactly the retry case: two implementation runs, one
        sequence slot, both map to it. ``None`` = no typed answer (legacy run
        or no sequence); the caller falls back to the positional map.
        """
        wt = getattr(run, "workload_type", None)
        if not wt or not isinstance(workload_sequence, list) or not workload_sequence:
            return None
        occurrences = [
            i
            for i, entry in enumerate(workload_sequence)
            if isinstance(entry, dict) and entry.get("type") == wt
        ]
        if not occurrences:
            return None
        ordinal = sum(
            1
            for r in non_cancelled
            if getattr(r, "workload_type", None) == wt and r.run_number <= run.run_number
        )
        return occurrences[min(max(ordinal, 1), len(occurrences)) - 1]

    async def _starting_workload_index(self, cycle_id: str, first_run_id: str) -> int:
        """Workload-sequence index that ``first_run_id`` occupies (#257, #880).

        Typed resolution first: the run's own ``workload_type`` selects its
        sequence position (see ``_typed_workload_position`` — the #880 fix, so
        a failed predecessor no longer displaces a retry past the sequence
        end). Legacy runs without a type keep the positional map — one run per
        position among non-cancelled runs sorted by run_number (D14). Returns
        0 when the run is the first/only one (the cycle-create entry) or is
        not found.
        """
        all_runs = await self._cycle_registry.list_runs(cycle_id)
        non_cancelled = sorted(
            (r for r in all_runs if r.status != RunStatus.CANCELLED.value),
            key=lambda r: r.run_number,
        )
        target = next((r for r in non_cancelled if r.run_id == first_run_id), None)
        if target is not None and getattr(target, "workload_type", None):
            try:
                cycle = await self._cycle_registry.get_cycle(cycle_id)
                sequence = cycle.resolved_config().get("workload_sequence", [])
            except Exception:
                sequence = []
            typed = self._typed_workload_position(target, sequence, non_cancelled)
            if typed is not None:
                return typed
        for index, run in enumerate(non_cancelled):
            if run.run_id == first_run_id:
                return index
        return 0

    async def _poll_inter_workload_gate(
        self, run_id: str, cycle: Cycle, gate_name: str
    ) -> GateDecision:
        """Poll for and return the inter-workload gate decision on a completed run.

        Decision semantics (approved, rejected, etc.) are interpreted by
        execute_cycle(), not here. This helper only waits for any decision
        to appear on the named gate.
        """
        poll_interval = 2.0
        while True:
            if await self._is_cancelled(run_id):
                raise _CancellationError(run_id)
            run = await self._cycle_registry.get_run(run_id)
            for decision in run.gate_decisions:
                if decision.gate_name == gate_name:
                    return decision
            await asyncio.sleep(poll_interval)

    async def _rebuild_forwarding_overrides_on_entry(
        self,
        cycle: Cycle,
        cycle_id: str,
        start_index: int,
    ) -> dict | None:
        """Reconstruct forwarding for a mid-sequence entry (#434).

        Forwarding overrides live only in the memory of the running loop
        (SIP-0097 §6.6), so they died with the orchestrating process — a
        post-crash retry or #257 mid-sequence resume started workload N
        without workload N-1's promoted outputs (including the gate-approved
        implementation plan) and silently fell back to static task steps
        (RC-4). Every input is durable (vault promotions, run records), and
        the live transition builds fresh from them at each hop — there is no
        cross-workload accumulation — so rebuilding from the completed run at
        ``start_index - 1`` yields exactly the value the uninterrupted loop
        would have threaded. A missing or non-completed prior run degrades to
        no forwarding (logged), matching pre-#434 behavior.
        """
        all_runs = await self._cycle_registry.list_runs(cycle_id)
        non_cancelled = sorted(
            (r for r in all_runs if r.status != RunStatus.CANCELLED.value),
            key=lambda r: r.run_number,
        )
        prior_position = start_index - 1
        # #880: prior = the last COMPLETED run AT the preceding position, resolved
        # the same way run positions are (typed first, positional for legacy).
        # The bare positional pick chose whatever run sat at index start_index-1 —
        # on the retry-after-failure shape that was the FAILED implementation, so
        # forwarding degraded and the retry entered without the framing's promoted
        # plan (the #796/RC-4 shape, runtime-api log 2026-08-13 00:01:11).
        sequence = cycle.resolved_config().get("workload_sequence", [])
        candidates = []
        for idx, r in enumerate(non_cancelled):
            typed = self._typed_workload_position(r, sequence, non_cancelled)
            position = typed if typed is not None else idx
            if position == prior_position and r.status == RunStatus.COMPLETED.value:
                candidates.append(r)
        if not candidates:
            logger.warning(
                "Cannot rebuild forwarding for cycle %s: no completed run at workload position %d",
                cycle_id,
                prior_position,
            )
            return None
        prior_run = max(candidates, key=lambda r: r.run_number)
        return await self._build_forwarding_overrides(cycle, prior_run)

    async def _build_forwarding_overrides(
        self,
        cycle: Cycle,
        completed_run: Run,
    ) -> dict:
        """Build execution_overrides with artifact refs from the completed run.

        Forwarded artifact lists are sorted by creation time for deterministic
        ordering.  Operator-supplied overrides in cycle.execution_overrides
        always take precedence.

        Merge semantics:
        - List keys (plan_artifact_refs, prior_workload_artifact_refs):
          merge with existing values, deduplicate.
        - Scalar keys (impl_run_id): only write when no explicit override exists.
        """
        overrides = dict(cycle.execution_overrides)

        # promoted artifacts only — empty list if nothing promoted (D9, §5.6 rule 6)
        promoted = await self._artifact_vault.list_artifacts(
            run_id=completed_run.run_id,
            promotion_status="promoted",
        )
        promoted_refs = [a.artifact_id for a in sorted(promoted, key=lambda a: a.created_at)]
        if "prior_workload_artifact_refs" in overrides:
            existing = overrides["prior_workload_artifact_refs"]
            seen = set(existing)
            merged = list(existing) + [r for r in promoted_refs if r not in seen]
            overrides["prior_workload_artifact_refs"] = merged
        else:
            overrides["prior_workload_artifact_refs"] = promoted_refs

        # SIP-0109 §7.3 (#1705 a): an approved increment's seed — the candidate manifest, its
        # contract and the change request — binds every workload after the proposal, as a seed
        # from cycle creation binds every workload (#779). It outranks anything a workload
        # derives: an increment authors no manifest.

        seed = await increment_seed(
            self._artifact_vault, self._cycle_registry, cycle, completed_run
        )
        if seed is not None:
            existing = list(overrides.get("plan_artifact_refs") or ())
            overrides["plan_artifact_refs"] = existing + [
                r for r in seed.plan_refs if r not in existing
            ]
            if seed.contract_ref and not overrides.get("contract_ref"):
                overrides["contract_ref"] = seed.contract_ref

        # workload-type-specific keys
        wt = completed_run.workload_type
        if wt == "framing":
            # SIP-0086 / SIP-0092: include control_implementation_plan
            # alongside documents so the implementation_plan.yaml reaches the
            # implementation workload.
            #
            # #791: and interface_manifest, without which an AUTHORED manifest is
            # promoted and then dropped here — `_load_interface_manifest_for_run` reads
            # this list, finds nothing, and the implementation runs unscaffolded while
            # framing believed it had designed a skeleton. Dormant since 99.2 shipped
            # because a seeded manifest rides `plan_artifact_refs` from cycle creation
            # (#496) and never travels this seam.
            plan_types = {"document", "control_implementation_plan", MANIFEST_ARTIFACT_TYPE}
            plan_candidates = [a for a in promoted if a.artifact_type in plan_types]
            plan_refs = [a.artifact_id for a in sorted(plan_candidates, key=lambda a: a.created_at)]
            if "plan_artifact_refs" in overrides:
                existing = overrides["plan_artifact_refs"]
                seen = set(existing)
                merged = list(existing) + [r for r in plan_refs if r not in seen]
                overrides["plan_artifact_refs"] = merged
            else:
                overrides["plan_artifact_refs"] = plan_refs
            # #796: a contract the framing run derived from its own authored manifest
            # becomes the next workload's contract_ref, exactly as a seeded one would be.
            # An operator-supplied ref always wins — the merge rule for every other key.
            if not overrides.get("contract_ref"):
                derived = [a for a in promoted if a.artifact_type == CONTRACT_ARTIFACT_TYPE]
                if derived:
                    overrides["contract_ref"] = max(derived, key=lambda a: a.created_at).artifact_id
        elif wt == "implementation":
            if "impl_run_id" not in overrides:
                overrides["impl_run_id"] = completed_run.run_id

        return overrides

    async def _emergency_restart(
        self, cycle: Cycle, run: Run, workload_entry: dict, forwarding_overrides: dict | None
    ) -> tuple[str, dict] | None:
        """SIP-0110 §A.3.8 (T13, #2178): a run halted by a task instruction's emergency withdrawal
        restarts as a new run in its place, from the first of its tasks that received the
        instruction: the run takes the halted run's checkpoint before that task
        (``_resolve_restart_checkpoint``) and reads its bindings again, so the instruction is
        absent. ``None`` for any other run, a halt with nothing to restart, one restarted
        already (the halt records its restart once), or a cycle cancelled since: an abort or a
        cycle cancel ends it, and nothing runs after it (SIP-0109 §12a)."""
        halt = run.halt
        registry = self._cycle_registry
        assert registry is not None  # the run was just read from it
        if (
            run.status != RunStatus.CANCELLED.value
            or halt is None
            or halt.restart_from_task_id is None
            or halt.restart_run_id is not None
            or (await registry.get_cycle(cycle.cycle_id)).cancelled
        ):
            return None
        try:
            restart = await self._create_next_workload_run(
                cycle, run, workload_entry, config_hash=run.resolved_config_hash
            )
        except IllegalStateTransitionError:
            return None  # cancelled since the read: the registry refuses a run on it
        if not await registry.record_restart(run.run_id, restart.run_id):
            await self._cancel_unstarted(restart.run_id)
            return None
        # A cycle's cancel sets its flag before it lists the runs to cancel, so one that listed
        # them before this restart existed is read here, and the restart never starts.
        if (await registry.get_cycle(cycle.cycle_id)).cancelled:
            await self._cancel_unstarted(restart.run_id)
            return None
        self._cycle_event_bus.emit(
            EventType.WORKLOAD_ADVANCED,
            entity_type="workload",
            entity_id=restart.run_id,
            context={"cycle_id": cycle.cycle_id, "run_id": restart.run_id},
            payload={
                "workload_type": workload_entry.get("type"),
                "reason": "emergency_withdrawal_restart",
                "halted_run_id": run.run_id,
                "record_id": halt.record_id,
                "restart_from_task_id": halt.restart_from_task_id,
            },
        )
        logger.warning(
            "run_restarted_after_emergency_withdrawal cycle=%s halted=%s restart=%s from=%s",
            cycle.cycle_id,
            run.run_id,
            restart.run_id,
            halt.restart_from_task_id,
        )
        return restart.run_id, {
            **(forwarding_overrides or {}),
            EMERGENCY_RESTART_OVERRIDE: {
                "source_run_id": run.run_id,
                "before_task_id": halt.restart_from_task_id,
            },
        }

    async def _cancel_unstarted(self, run_id: str) -> None:
        """Cancel a restart that never started; one a cycle's cancel already reached stays so."""
        registry = self._cycle_registry
        assert registry is not None  # it created the run
        try:
            await registry.cancel_run(run_id)
        except IllegalStateTransitionError:
            logger.info("emergency_restart_already_cancelled run=%s", run_id)

    async def _resolve_restart_checkpoint(self, cycle: Cycle, run_id: str) -> RunCheckpoint | None:
        """T13 (#2178): the halted run's accepted work before the first task that received the
        withdrawn instruction, translated onto its restart. Degrades, as a framing revision's
        does (#811): a checkpoint that can't be read or translated runs the whole workload again,
        which is the slower correct answer, never one that keeps work built on the instruction."""
        restart = (cycle.execution_overrides or {}).get(EMERGENCY_RESTART_OVERRIDE)
        if not restart:
            return None
        source = restart["source_run_id"]
        registry = self._cycle_registry
        assert registry is not None  # it created this run
        try:
            boundary = restart_checkpoint(
                await registry.list_checkpoints(source), restart["before_task_id"]
            )
            return translate_checkpoint_for_replay(boundary, run_id) if boundary else None
        except Exception:  # noqa: BLE001 — the full re-run is correct, only slower
            logger.warning(
                "emergency_restart_checkpoint_unused run=%s source=%s: re-running the workload",
                run_id,
                source,
                exc_info=True,
            )
            return None

    async def _create_next_workload_run(
        self,
        cycle: Cycle,
        completed_run: Run,
        workload_entry: dict,
        config_hash: str,
    ) -> Run:
        """Create the next workload Run."""
        all_runs = await self._cycle_registry.list_runs(cycle.cycle_id)
        next_number = max(r.run_number for r in all_runs) + 1

        next_run = Run(
            run_id=f"run_{uuid4().hex[:12]}",
            cycle_id=cycle.cycle_id,
            run_number=next_number,
            status=RunStatus.QUEUED.value,
            initiated_by="system",
            resolved_config_hash=config_hash,
            workload_type=workload_entry.get("type"),
        )
        return await self._cycle_registry.create_run(next_run)

    async def _load_run_plan_yaml(self, run: Run) -> str | None:
        """The run's implementation_plan.yaml content, or None: a rejected run's for the re-roll's
        context (#669), and the plan the plan-review tier reads its footprint from (§24bj).

        Same match rule as the gate-net loader — cancellation only flips run
        status, so the rejected run's artifact refs stay readable. Best-effort:
        an unreadable artifact degrades the re-roll context to reasons-only,
        never blocks the re-roll.
        """
        return await self._run_artifact_text(
            run,
            lambda ref: (
                ref.filename == "implementation_plan.yaml"
                or getattr(ref, "artifact_type", None) == "control_implementation_plan"
            ),
        )

    async def _load_run_merge_decisions(self, run: Run) -> str | None:
        """The run's ``merge_decisions.yaml`` content, or None when it wrote none: what the
        plan-review tier reads a proposer's escalated brief conflict from (SIP-0109 §24ee)."""
        return await self._run_artifact_text(
            run, lambda ref: ref.filename == "merge_decisions.yaml"
        )

    async def _run_artifact_text(self, run: Run, matches: Callable[[Any], bool]) -> str | None:
        """The text of the first of ``run``'s artifacts ``matches`` holds for, or None."""
        for ref_id in tuple(run.artifact_refs or ()):
            # #3128: a ref the vault can't return is never read as "not the one asked for".
            ref, content_bytes = await retrieve_recorded(
                self._artifact_vault, ref_id, what="an artifact of the run its gate reads"
            )
            if matches(ref):
                return content_bytes.decode(errors="replace")
        return None

    # ------------------------------------------------------------------
    # Execution strategies
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Build task artifact filter (D3, §2.2)
    # ------------------------------------------------------------------

    # #663: per-task-type context opinions (artifact selection, seam surfaces,
    # workspace composition, wrap-up evidence flags) live in the capability-
    # owned registry — squadops.capabilities.context_assembly. The executor
    # keeps the composition MECHANICS (the I/O and the merge point) with zero
    # task-type opinions of its own; adding a per-task input is a registry
    # edit beside the capability code, never an executor diff.

    async def _contents_within_limit(
        self, envelope: TaskEnvelope, stored_artifacts: list[tuple[str, ArtifactRef]]
    ) -> dict[str, str]:
        """The correction loop's re-resolution (RC3), ending the run by name past the limit."""
        try:
            return await self._resolve_artifact_contents(envelope.task_type, stored_artifacts)
        except ContentsOverLimit as e:
            raise _contents_refused(envelope, e) from e
        except ContentsUnavailable as e:
            raise _contents_unavailable(envelope, e) from e

    async def _resolve_artifact_contents(
        self,
        task_type: str,
        stored_artifacts: list[tuple[str, ArtifactRef]],
        *,
        include_repair_candidates: bool = True,
        filter_spec: dict[str, list[str]] | None = None,
    ) -> dict[str, str]:
        """Pre-resolve artifact content for build tasks (D3) and planning context (#657).

        Args:
            task_type: The build task type being dispatched.
            stored_artifacts: List of (artifact_id, ArtifactRef) from prior tasks.
            include_repair_candidates: pf-31 Fix E — repair-typed emissions are
                CANDIDATES: an accepted patch is re-stored under the repaired
                task's own type (#389 swap), so candidate-typed artifacts are
                in-flight or rejected. The correction loop keeps them (RC3
                accumulation needs every attempt's content); fresh task
                dispatches exclude them, so a rejected candidate can never
                supersede the accepted state in a later task's workspace —
                the pf-31 endpoint_defined final-verification regression.
            filter_spec: explicit selection override (#643 — the acceptance
                workspace uses the full-tree spec regardless of task type).
                Defaults to the task type's registry-declared build-lane filter
                (#663) — the same default the correction loop's RC3
                re-resolution relies on.

        Returns:
            Dict of filename → content string. Empty if task_type not a build task.
        """
        filter_spec = filter_spec or dispatch_artifact_filter_spec(task_type)
        if not filter_spec:
            return {}

        # #971: a banked emission is never workspace input, for any caller. Unlike the
        # repair-candidate exclusion below this one is unconditional and takes no flag —
        # a candidate is merely unaccepted (the correction loop legitimately reads its
        # own accumulation), whereas an emission that failed its checks is known-bad.
        # Storing it is a triage instrument (#971); letting it compose a workspace would
        # feed known-bad bytes to the next task and, on the acceptance workspace, into
        # the assembled deliverable. A handed-off one (#2949) is the qa image's copy of a
        # suite whose accepted copy is stored as the task's own.
        stored_artifacts = [
            (art_id, ref)
            for art_id, ref in stored_artifacts
            if banked_as(ref.metadata.get("emission_status")) is None
        ]

        if not include_repair_candidates:
            stored_artifacts = [
                (art_id, ref)
                for art_id, ref in stored_artifacts
                if ref.metadata.get("producing_task_type", "") not in REPAIR_TASK_TYPES
            ]

        # The selection rule is the filter's own (``ArtifactFilter.selects``), which the size
        # preflight reads too (#2889). Fallback types reach artifacts with no provenance
        # (e.g., injected plan refs).
        selection = ArtifactFilter.from_spec(filter_spec)
        selected_ids = [
            art_id
            for art_id, ref in stored_artifacts
            if selection.selects(ref.metadata.get("producing_task_type", ""), ref.artifact_type)
        ]

        # Resolve content (D3). Per filename, later-in-order wins
        # (RC3: the latest correction attempt supersedes earlier ones) with ONE
        # exception (#881): a scaffold-seeded artifact never shadows produced
        # content. The run's artifact list is a log, not a manifest — a resumed
        # run's checkpoint can carry a re-seeded stub set AFTER the dev fills,
        # and stubs throw by design, so order alone would hand every fill slot
        # back to the skeleton. Frozen files exist only as seeded artifacts and
        # are unaffected; among seeded versions the latest still wins.
        contents: dict[str, str] = {}
        sizes: dict[str, int] = {}
        seeded_holder: set[str] = set()

        selected_refs = dict(stored_artifacts)
        for art_id in selected_ids:
            try:
                ref, content_bytes = await self._artifact_vault.retrieve(art_id)
            except Exception as e:  # noqa: BLE001 - every way it failed is named, never skipped
                # #3120: a task handed the tree without this file reads the rest as the whole.
                raise ContentsUnavailable(
                    task_type,
                    art_id,
                    getattr(selected_refs.get(art_id), "filename", "an unnamed file"),
                    unavailable_kind(e),
                    e,
                ) from e
            is_seeded = bool(ref.metadata.get("scaffold_seeded"))
            if is_seeded and ref.filename in contents and ref.filename not in seeded_holder:
                continue
            contents[ref.filename] = content_bytes.decode(errors="replace")
            sizes[ref.filename] = len(content_bytes)
            if is_seeded:
                seeded_holder.add(ref.filename)
            else:
                seeded_holder.discard(ref.filename)

        # #2612: a path whose latest accepted entry is a removal holds no file in the workspace,
        # whichever filter selected an earlier copy of it (the checkout's seed, a prior write).
        for path in deleted_paths(stored_artifacts):
            contents.pop(path, None)
            sizes.pop(path, None)
        # #3118: the tree as the task is handed it, each file once. A task handed part of a tree
        # reads it as the whole, so a tree past the limit is refused, never cut short.
        if sum(sizes.values()) > ARTIFACT_CONTENTS_LIMIT_BYTES:
            raise ContentsOverLimit(task_type, sum(sizes.values()), len(sizes))
        return contents

    async def _resolve_assembly_notes(
        self, stored_artifacts: list[tuple[str, Any]]
    ) -> dict[str, str] | None:
        """The builder's `assembly_notes.md`, with the id of the artifact it came from.

        #1312 replaced a required document nobody read with an optional one the test
        author is given. H2 is what makes that safe to rely on, and it is a correctness
        invariant rather than something counted rolls assure: **the notes the qa prompt
        carries are the current builder's, or there are none.**

        Three rules, all of them the reason this does not simply read
        ``artifact_contents``:

        * A **banked** emission is never notes (#971) — the same unconditional rule the
          workspace composer applies. A builder attempt that failed its checks may still
          have written a notes file; rendering it would hand the test author a fact from
          an emission the framework rejected.
        * A **repair candidate** is not notes either: it is unaccepted by construction.
        * **The latest accepted emission wins**, so a re-take supersedes what it replaced.
          A stale notes file from an earlier attempt is the one shape that would be worse
          than no notes at all — the test author cannot tell that it is stale, and the
          appendix names an artifact id precisely so a reader of the record can.

        Returns ``None`` when the builder emitted none, which is the expected case: the
        file is optional and silence is a complete answer.
        """

        latest: tuple[str, Any] | None = None
        for art_id, ref in stored_artifacts:
            if PurePosixPath(str(ref.filename)).name != ASSEMBLY_NOTES_DOCUMENT:
                continue
            if banked_as(ref.metadata.get("emission_status")) is not None:
                continue
            if ref.metadata.get("producing_task_type", "") in REPAIR_TASK_TYPES:
                continue
            latest = (art_id, ref)
        if latest is None:
            return None
        art_id, ref = latest
        # #3128: optional means the builder may write none, which the record above settles.
        # Notes it did write and the vault can't return are a fault outside the work: the test
        # author is never handed "there were none" for notes that exist.
        _ref, content_bytes = await retrieve_recorded(
            self._artifact_vault, art_id, what=f"the builder's {ASSEMBLY_NOTES_DOCUMENT}"
        )
        text = content_bytes.decode(errors="replace").strip()
        if not text:
            # An empty file is not context. Rendering the heading over nothing would tell
            # the test author a fact exists and then show none.
            return None
        logger.info(
            "assembly_notes threaded artifact=%s filename=%s chars=%d",
            art_id,
            ref.filename,
            len(text),
        )
        return {"content": text, "artifact_id": art_id}

    async def _execute_sequential(
        self,
        plan: list[TaskEnvelope],
        run_id: str,
        cycle: Cycle,
        flow_run_id: str | None = None,
        seed_artifact_refs: list[str] | None = None,
        obs_ctx: Any = None,
        profile: SquadProfile | None = None,
        run_root: str = "",
        *,
        ledger: RunLedger,
        interface_manifest: Any = None,
    ) -> None:
        """Sequential: dispatch one task at a time, fail-fast.

        SIP-0070: evaluates pulse verification at cadence closes and
        milestone boundaries.  Phase 2: FAIL = run FAILED (no repair).
        """
        # #1152 step 6: the run's own mutable state, constructed once and passed down.
        # Sixteen bare locals lived here, and "what a run is, while it runs" existed only
        # as the intersection of a dozen parameter lists — see ``RunState`` above for the
        # three rules that keep it from becoming a bag of everything.
        state = RunState(
            budget=_Budget(
                seconds=cycle.resolved_config().get("time_budget_seconds"),
                started=time.monotonic(),
            ),
            ownership=_Ownership(
                bound_record=self._build_bound_record_for_run(
                    interface_manifest, run_id, cycle.resolved_config()
                )
            ),
        )

        # #511: the budget gates EVERY dispatch lane. The main task loop checks
        # it in _check_task_preconditions, but correction-chain dispatches
        # (analyze / decision / repair / retest) previously bypassed it — a run
        # in late-stage correction churn could overrun its contract
        # indefinitely (run_57807c247bb4: a whole chain dispatched after the
        # 7200s mark; shk-4: round 2 ran 39 minutes past a 3h budget). This
        # guard is handed to the CorrectionRunner and raised at its single
        # dispatch choke point. In-flight work still completes — the semantic
        # is "no NEW dispatch past expiry", identical to the main loop's.
        def _budget_guard() -> None:
            if (
                state.budget.seconds is not None
                and (time.monotonic() - state.budget.started) >= state.budget.seconds
            ):
                raise _ExecutionError(
                    f"Time budget exhausted ({state.budget.seconds}s) at correction-chain dispatch "
                    f"after {len(state.checkpoint.completed_task_ids)} tasks",
                    terminal=RunTerminalDecision(kind=TerminalKind.RUN_TIME_BUDGET_EXCEEDED),
                )

        # SIP-0079: Resume from checkpoint — restore prior state. Self-resume
        # wins over replay: a replayed run that checkpointed and crashed resumes
        # its OWN progress (which already contains the translated prefix).
        checkpoint = await self._cycle_registry.get_latest_checkpoint(run_id)
        if checkpoint is None:
            # SIP-0101 Slice 3: a replay-mode cycle's matching run restores the
            # SOURCE run's boundary checkpoint instead (translated into this
            # run's task-id namespace); None for normal cycles.
            checkpoint = await self._resolve_replay_checkpoint(cycle, run_id)
        if checkpoint is None:
            # #811: an operator-requested revision restores the framing prefix its note
            # does not invalidate. Distinct from replay above: replay fails closed, a
            # revision degrades to the full re-run it used to do.
            checkpoint = await self._resolve_revision_checkpoint(cycle, run_id)
        if checkpoint is None:
            # T13 (#2178): an emergency withdrawal's restart keeps the halted run's work before
            # the first task that received the instruction.
            checkpoint = await self._resolve_restart_checkpoint(cycle, run_id)
        if checkpoint:
            await self._restore_checkpoint_state(
                checkpoint,
                run_id,
                cycle,
                state.checkpoint.skip_task_ids,
                state.produced.prior_outputs,
                state.checkpoint.completed_task_ids,
                state.checkpoint.plan_delta_refs,
                state.produced.all_artifact_refs,
                state.produced.stored_artifacts,
            )

        # #3044 2b: each scenario the plan plays is read on the accepted baseline before any
        # work starts. A resumed run read it before it stopped.
        if not checkpoint:
            await self._judge_scenario_baselines(cycle, run_id, plan)

        # #683 (SIP-0096 §14): wrap-up tasks consume the CycleOutcome — inject
        # the structured evidence ONCE per wrap-up run into state.produced.prior_outputs, so
        # every wrap-up prompt shows the basis (summary) and the closeout
        # handler enforces the ceiling (raw dict). Data only; best-effort — a
        # failed derivation is disclosed by absence and the handler fails
        # closed to an inconclusive ceiling.
        await self._inject_wrapup_evidence(plan, cycle, state.produced.prior_outputs)

        # Seed from prior plan artifacts for build-only runs (§2.3)
        if seed_artifact_refs:
            await self._seed_prior_artifacts(
                seed_artifact_refs,
                state.produced.stored_artifacts,
                state.produced.all_artifact_refs,
            )

        # ------------------------------------------------------------------
        # SIP-0070: Parse pulse checks + cadence policy from applied_defaults
        # ------------------------------------------------------------------
        pulse_ctx = self._pulse_boundary_runner.setup_pulse_context(cycle, plan, obs_ctx)
        pulse = _PulseContext(
            milestone_bindings=pulse_ctx["milestone_bindings"],
            cadence_suites=pulse_ctx["cadence_suites"],
            has_checks=pulse_ctx["has_pulse_checks"],
            cadence=pulse_ctx["cadence"],
            engine=pulse_ctx["engine"],
        )
        state.cadence.started = time.monotonic()

        for task_idx, envelope in enumerate(plan):
            await self._execute_task(
                state,
                envelope,
                task_idx=task_idx,
                plan=plan,
                cycle=cycle,
                run_id=run_id,
                flow_run_id=flow_run_id,
                profile=profile,
                run_root=run_root,
                obs_ctx=obs_ctx,
                ledger=ledger,
                interface_manifest=interface_manifest,
                pulse=pulse,
                budget_guard=_budget_guard,
            )

        # #291: deliverable-completeness gate. The per-task builder validator
        # (#107) only enforces the *active* task's required files; a required
        # file that framing spread across tasks — or that no single task owns —
        # is never checked, so a run can ship green without the Dockerfile its
        # own profile mandates (#276). The loop is done, so state.produced.stored_artifacts now
        # holds the complete emitted set — the only point where the deliverable
        # is fully known. Missing → fail the run (FAILED, via _ExecutionError →
        # resolve_terminal_outcome). The per-task required_files *evidence* the
        # roll-up reads is emitted at the builder task itself (#399), so an
        # in-loop builder failure is disclosed even though this gate is only
        # reached when every task succeeded.
        resolved_config = cycle.resolved_config()
        deficiency = compute_missing_required_files(
            plan, state.produced.stored_artifacts, resolved_config
        )
        if deficiency is not None:
            profile_name, missing = deficiency
            raise _ExecutionError(
                f"Build deliverable incomplete: build profile {profile_name!r} requires files "
                f"the run never emitted. Missing required files: {missing}."
            )
        # SIP-0112 E.4.3: a source-backed run's change is known here too, so its candidate is
        # verified by the product's own checks and, when accepted, captured to Git. Only a run
        # that authors the product does: a framing run changes nothing by design.
        if cycle.source_context is not None and any(
            authors_source(e.task_type) or authors_qa_suite(e.task_type) for e in plan
        ):
            await self._deliver_source_change(
                cycle,
                run_id,
                state,
                plan=plan,
                profile=profile,
                flow_run_id=flow_run_id,
                interface_manifest=interface_manifest,
                budget_guard=_budget_guard,
                ledger=ledger,
            )

    async def _execute_task(
        self,
        state: RunState,
        envelope: TaskEnvelope,
        *,
        task_idx: int,
        plan: list[TaskEnvelope],
        cycle: Cycle,
        run_id: str,
        flow_run_id: str | None,
        profile: SquadProfile | None,
        run_root: str,
        obs_ctx: Any,
        ledger: RunLedger,
        interface_manifest: Any,
        pulse: _PulseContext,
        budget_guard: Callable[[], None],
    ) -> None:
        """One task of the plan: preconditions, enrich, dispatch-with-retry, route the
        outcome, collect, bind, evaluate pulse boundaries, check the gate.

        Everything mutable it touches is on ``state``; everything else is run-invariant
        and arrives as a parameter. That split is the point of the step — a reader can
        tell what survives this task from what merely configures it by which side of the
        signature it came from (1.7.5 recovery extraction map §4 step 6).
        """
        if await self._check_task_preconditions(
            run_id,
            envelope,
            state.checkpoint.skip_task_ids,
            state.budget.seconds,
            state.budget.started,
            state.checkpoint.completed_task_ids,
        ):
            # A precondition declined this task (skipped on resume, cancelled, or past
            # the time budget). In the loop this was `continue`; as a method it is the
            # same statement — this task is done, the run moves on.
            return
        await self._require_tool_available(envelope)

        # Enrich envelope with chain context and dispatch
        authored_contract, authored_manifest = state.authored
        enriched = await self._enrich_envelope(
            envelope,
            state.produced.prior_outputs,
            state.produced.all_artifact_refs,
            state.produced.stored_artifacts,
            interface_manifest=interface_manifest or authored_manifest,
            run_derived_contract=authored_contract,
        )

        await self._supply_the_dispatch(envelope, enriched, cycle, run_id)
        task_run_id = await self._announce_dispatch(envelope, cycle, run_id, flow_run_id)

        # Dispatch + retry loop for retryable failures (SIP-0079). The routing of a failed
        # attempt is the router's (``_TaskOutcomeRouter``), built here with this task's values.
        router = _TaskOutcomeRouter(
            executor=self,
            state=state,
            envelope=envelope,
            enriched=enriched,
            cycle=cycle,
            run_id=run_id,
            flow_run_id=flow_run_id,
            profile=profile,
            interface_manifest=interface_manifest,
            budget_guard=budget_guard,
            ledger=ledger,
        )

        try:
            task_succeeded, result = await self._task_dispatcher.dispatch_with_retry(
                enriched,
                envelope,
                cycle,
                run_id,
                flow_run_id=flow_run_id,
                task_run_id=task_run_id,
                handle_task_outcome=router.route,
                hand_off=HandOff(
                    left=left_to_the_product_runner, accepted=router.hand_off_accepted
                ),
                screen_success=router.screen,
            )
        except Exception:
            # Correction aborted (raised inside dispatch_with_retry). Record the
            # final failed result before the run unwinds, then re-raise — recording
            # is additive and never alters the abort's control flow.
            router.record_evidence(router.held.get("result"))
            raise

        result = router.settle(result)

        if not task_succeeded:
            # Correction "continue"/"patch" handled — this task is done for now, and the
            # run moves on. (Was `continue` when this was a loop body.)
            return

        await self._after_task_success(
            state,
            envelope,
            enriched,
            result,
            task_idx=task_idx,
            plan=plan,
            cycle=cycle,
            run_id=run_id,
            flow_run_id=flow_run_id,
            profile=profile,
            run_root=run_root,
            obs_ctx=obs_ctx,
            ledger=ledger,
            pulse=pulse,
        )

    async def _supply_the_dispatch(
        self, envelope: TaskEnvelope, enriched: TaskEnvelope, cycle: Cycle, run_id: str
    ) -> None:
        """SIP-0110 §0.9, §3.6 (#2681): memory's sections composed for this dispatch, on the envelope
        as it goes out (``enriched``), and disclosed as its exposure. One that can't be read, bound
        or fitted holds the run here, at the task's boundary, until re-supply completes it.

        SIP-0116 §7: its skills are handed first, from its cycle's kept copy, so the prompt
        memory measures already carries them and lessons are given what they leave."""
        await self._skill_supply.hand(cycle, envelope, enriched)
        await self._binding_holds.supplied(
            run_id,
            cycle,
            lambda: supply_the_dispatch(
                (envelope, enriched),
                recall=self._failure_recall,
                cycle=cycle,
                run_id=run_id,
                now=datetime.now(UTC),
            ),
        )

    async def _announce_dispatch(
        self, envelope: TaskEnvelope, cycle: Cycle, run_id: str, flow_run_id: str | None
    ) -> str | None:
        """Create the task's Prefect task run and emit ``task.dispatched``; return the task-run id
        (#1994, the extraction map's §4c step 3d)."""
        # SIP-0087: executor owns Prefect task-run creation so task_run_id
        # is available for contextvar scoping + heartbeat before the
        # agent starts emitting logs.
        task_run_id = await self._task_dispatcher.create_task_run_if_enabled(flow_run_id, envelope)

        # SIP-0077: task.dispatched event (bridge now only reads terminal
        # state from context; creation already happened above).
        self._cycle_event_bus.emit(
            EventType.TASK_DISPATCHED,
            entity_type="task",
            entity_id=envelope.task_id,
            context={
                "cycle_id": cycle.cycle_id,
                "run_id": run_id,
                "flow_run_id": flow_run_id or "",
                "task_run_id": task_run_id or "",
            },
            payload={
                "task_type": envelope.task_type,
                "task_name": build_task_name(envelope),
            },
        )
        return task_run_id

    async def _after_task_success(
        self,
        state: RunState,
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        result: TaskResult,
        *,
        task_idx: int,
        plan: list[TaskEnvelope],
        cycle: Cycle,
        run_id: str,
        flow_run_id: str | None,
        profile: SquadProfile | None,
        run_root: str,
        obs_ctx: Any,
        ledger: RunLedger,
        pulse: _PulseContext,
    ) -> None:
        """A successful task's tail: collect and checkpoint, bind an authored manifest, evaluate
        pulse boundaries, check the gate (#1994, the extraction map's §4c step 3c)."""
        # Collect artifacts + checkpoint after successful task; a checkpoint
        # that closes a role phase is a replay boundary and survives pruning
        # (SIP-0101 Slice 2)
        await self._collect_artifacts_and_checkpoint(
            result=result,
            envelope=envelope,
            cycle=cycle,
            run_id=run_id,
            prior_outputs=state.produced.prior_outputs,
            all_artifact_refs=state.produced.all_artifact_refs,
            stored_artifacts=state.produced.stored_artifacts,
            completed_task_ids=state.checkpoint.completed_task_ids,
            plan_delta_refs=state.checkpoint.plan_delta_refs,
            bound_record=state.ownership.bound_record,
            compliance_counter=state.ownership.compliance_counter,
            retain_checkpoint=self._is_phase_boundary(plan, task_idx),
        )

        # #796: the authoring stage may have just stored a manifest. Derive here — after
        # collection, before the next dispatch — so the very next task binds.
        state.authored = await self._bind_authored_manifest(
            cycle, run_id, state.produced.stored_artifacts, state.authored
        )

        # #2890 (SIP-0109 §24cz), §24do: a repository-backed increment's criterion files, now
        # stored, as read on the campaign branch's head before the run goes on to deliver. The
        # reading is recorded; a file that passes there fails the run (an emission's first pass
        # was refused before it was accepted, so this is the pass after it, or one nothing read).
        await self._fail_if_criteria_pass_on_head(envelope, enriched, cycle, run_id, state)

        # ----------------------------------------------------------
        # SIP-0070: Pulse boundary evaluation (after task, before gate)
        # ----------------------------------------------------------
        if pulse.has_checks and pulse.engine is not None:
            state.cadence.task_count += 1
            cadence_closed = self._pulse_boundary_runner.evaluate_pulse_boundaries(
                task_idx=task_idx,
                plan=plan,
                cadence_task_count=state.cadence.task_count,
                cadence_start_time=state.cadence.started,
                cadence=pulse.cadence,
            )
            await self._pulse_boundary_runner.run_pulse_evaluations(
                task_idx=task_idx,
                milestone_bindings=pulse.milestone_bindings,
                cadence_suites=pulse.cadence_suites,
                cadence_closed=cadence_closed,
                cadence_interval_id=state.cadence.interval_id,
                run_id=run_id,
                cycle=cycle,
                obs_ctx=obs_ctx,
                engine=pulse.engine,
                envelope=envelope,
                prior_outputs=state.produced.prior_outputs,
                stored_artifacts=state.produced.stored_artifacts,
                all_artifact_refs=state.produced.all_artifact_refs,
                flow_run_id=flow_run_id,
                profile=profile,
                run_root=run_root,
                ledger=ledger,
            )

            if cadence_closed:
                state.cadence.interval_id += 1
                state.cadence.task_count = 0
                state.cadence.started = time.monotonic()

        # Post-task gate check (runs after verification)
        if self._is_gate_boundary(cycle, envelope.task_type):
            await self._handle_gate(
                run_id,
                cycle,
                envelope.task_type,
                stored_artifacts=state.produced.stored_artifacts,
                profile=profile,
            )

    # ------------------------------------------------------------------
    # SIP-0086: Manifest loading for implementation workloads
    # ------------------------------------------------------------------

    async def _load_plan_for_run(
        self,
        cycle: Any,
        run: Any,
    ) -> Any:
        """Load implementation plan for an implementation workload run.

        Searches forwarded plan_artifact_refs for a control_implementation_plan
        artifact. Called before generate_task_plan() so the plan is fully
        materialized before task dispatch begins — no mid-loop mutation.

        Returns ImplementationPlan or None (RC-4 graceful fallback).
        """

        # Only load the plan when implementation_plan is enabled in resolved config
        if not cycle.resolved_config().get("implementation_plan", False):
            return None

        # Search forwarded planning artifacts for the plan
        plan_refs = cycle.execution_overrides.get("plan_artifact_refs", [])
        if not plan_refs:
            return None

        for ref_id in plan_refs:
            # #3128: a forwarded ref the vault can't return ends the run by name. Read as
            # "not the plan", the run would go on to static task steps without it.
            ref, content_bytes = await retrieve_recorded(
                self._artifact_vault, ref_id, what="a planning artifact forwarded to the run"
            )
            try:
                if ref.filename == "implementation_plan.yaml" or (
                    hasattr(ref, "artifact_type")
                    and ref.artifact_type == "control_implementation_plan"
                ):
                    yaml_content = content_bytes.decode(errors="replace")
                    manifest = ImplementationPlan.from_yaml(yaml_content)
                    logger.info(
                        "Loaded implementation plan with %d subtasks for run %s",
                        len(manifest.tasks),
                        run.run_id,
                    )
                    return manifest
            except Exception:
                logger.warning(
                    "Failed to load manifest from artifact %s, falling back to static task steps",
                    ref_id,
                    exc_info=True,
                )
                return None

        return None

    async def _load_interface_manifest_for_run(
        self,
        cycle: Any,
        run: Any,
    ) -> Any:
        """Load the framing-emitted interface manifest for a run (SIP-0099 99.3).

        Mirrors ``_load_plan_for_run``: searches the forwarded ``plan_artifact_refs``
        for the ``interface_manifest.yaml`` a scaffolded framing run authored (#791) and
        parses it. Returns ``InterfaceManifest`` or ``None`` — a missing or unparseable
        manifest leaves the run on today's non-scaffolded path (graceful, data-driven).

        Never loads for a framing run (#496): an operator-seeded manifest sits in
        ``plan_artifact_refs`` from cycle creation, visible to EVERY workload — but the
        skeleton is the implementation substrate. A framing run authors the plan and
        must not expand or carry skeleton files. (Pre-#496 this was unreachable:
        forwarding only populated ``plan_artifact_refs`` after framing completed.)
        """

        if getattr(run, "workload_type", None) == "framing":
            return None

        plan_refs = cycle.execution_overrides.get("plan_artifact_refs", [])
        if not plan_refs:
            return None

        for ref_id in plan_refs:
            # #3128: as the plan's loader. Read as "no manifest", the run would skip its skeleton.
            ref, content_bytes = await retrieve_recorded(
                self._artifact_vault, ref_id, what="a planning artifact forwarded to the run"
            )
            try:
                if ref.filename == SEEDED_MANIFEST_FILENAME or (
                    getattr(ref, "artifact_type", None) == MANIFEST_ARTIFACT_TYPE
                ):
                    manifest = InterfaceManifest.from_yaml(content_bytes.decode(errors="replace"))
                    logger.info(
                        "Loaded interface manifest (stack=%s, %d entities) for run %s",
                        manifest.stack,
                        len(manifest.entities),
                        run.run_id,
                    )
                    return manifest
            except Exception:
                logger.warning(
                    "Failed to load interface manifest from artifact %s; skipping scaffold",
                    ref_id,
                    exc_info=True,
                )
                return None

        return None

    async def _seed_skeleton_artifacts(
        self,
        manifest: Any,
        cycle: Cycle,
        run_id: str,
    ) -> list[str]:
        """Expand the interface manifest into a walking skeleton and store each file in
        the vault, returning the stored artifact ids to seed into the run (SIP-0099 99.3).

        Reuses the 99.1 profile seam (``BuildProfile.expand`` -> the pure ``scaffold``
        module). Never crashes the run: an unscaffoldable stack or an expander failure
        yields ``[]`` and the run proceeds on today's non-scaffolded path.
        """

        if not is_scaffoldable_stack(manifest.stack):
            return []

        # #838: a REGISTRATION failure and an EXPANSION failure are different defects with
        # different diagnoses, and one broad `except` conflated them. `is_scaffoldable_stack`
        # has already passed, so the stack is in `_STACKS`; if it is absent from
        # `BUILD_PROFILES` those two registries disagree, and swallowing that produced the
        # inversion VS found — a *correct* `nextjs_ts` manifest would have been silently
        # unscaffolded, leaving the wrong manifest as the only one that worked. An
        # unscaffolded cycle has no contract, no fill slots and no frozen files: it is not a
        # degraded run, it is a run whose entire verification story is absent. Loud.
        try:
            profile = get_profile(manifest.stack)
        except ValueError:
            logger.error(
                "stack %s is registered as scaffoldable but has no build profile — the two "
                "registries disagree, and proceeding would produce an unscaffolded cycle with "
                "no contract, no fill slots and no frozen files",
                manifest.stack,
            )
            raise

        try:
            files = profile.expand(manifest)
        except Exception:
            # An expansion failure on a properly registered stack stays tolerant: the run
            # proceeds on the non-scaffolded path, which is the pre-SIP-0099 behavior this
            # helper was written to fall back to.
            logger.warning(
                "Failed to expand interface manifest (stack=%s); skipping scaffold seed",
                manifest.stack,
                exc_info=True,
            )
            return []

        seeded_ids: list[str] = []
        for f in files:
            content = f["content"].encode("utf-8")
            ref = ArtifactRef(
                artifact_id=f"art_{uuid4().hex[:12]}",
                project_id=cycle.project_id,
                cycle_id=cycle.cycle_id,
                run_id=run_id,
                artifact_type="source",
                filename=f["name"],
                content_hash=sha256(content).hexdigest(),
                size_bytes=len(content),
                media_type="text/plain",
                created_at=datetime.now(UTC),
                metadata={"producing_task_type": "scaffold.expand", "scaffold_seeded": True},
            )
            await self._artifact_vault.store(ref, content)
            seeded_ids.append(ref.artifact_id)

        logger.info(
            "Seeded %d walking-skeleton files (stack=%s) for run %s",
            len(seeded_ids),
            manifest.stack,
            run_id,
        )
        return seeded_ids

    async def _seed_checkout_artifacts(self, cycle: Cycle, run_id: str) -> list[str]:
        """SIP-0112 E.4.3: a source-backed run starts from its product's tree at the pinned
        commit, seeded as an increment's accepted tree is (``source_checkout``)."""
        return await seed_checkout_artifacts(
            cycle,
            run_id,
            vault=self._artifact_vault,
            repository=self._source_repository,
            registry=self._project_registry,
        )

    async def _deliver_source_change(
        self,
        cycle: Cycle,
        run_id: str,
        state: RunState,
        *,
        plan: list[TaskEnvelope],
        profile: SquadProfile | None,
        flow_run_id: str | None,
        interface_manifest: Any,
        budget_guard: Callable[[], None],
        ledger: RunLedger,
    ) -> None:
        """Verify the run's change against the inherited baseline and capture it when accepted
        (``source_delivery``). Its evidence is the run's whether or not it is accepted. A
        candidate that regressed gets one repair round from the run's correction budget, and is
        delivered again (#2613); one that regressed after it, or that nothing verified, fails the
        run with it."""
        produced = state.produced
        delivery = await self._verify_source_change(cycle, run_id, produced)
        if delivery.verification.verdict == VERIFICATION_REGRESSED:
            delivery = await self._repair_source_regression(
                delivery,
                cycle,
                run_id,
                state,
                plan=plan,
                profile=profile,
                flow_run_id=flow_run_id,
                interface_manifest=interface_manifest,
                budget_guard=budget_guard,
                ledger=ledger,
            )
        if delivery.captured_commit is None:
            raise _ExecutionError(
                f"source delivery: the product's own checks: {delivery.verification.summary()}"
            )
        # SIP-0109 §24cd point 6: a repository-backed increment's acceptance, on the product's
        # runner in the sandbox, in place of the qa.evaluate_increment its plan doesn't carry.
        if evaluated_at_delivery(cycle):
            try:
                evaluation = await evaluate_product_increment(
                    cycle,
                    run_id,
                    delivery,
                    vault=self._artifact_vault,
                    projects=self._project_registry,
                    sandbox=self._sandbox,
                    route_renderer=self._route_renderer,
                    read_profile=self._derived_profile_for,
                    remote_execution=self._remote_execution,
                )
            except (
                ProductAcceptanceRefused,
                CandidateNotDelivered,
                SandboxUnavailable,
            ) as e:
                raise _ExecutionError(f"increment acceptance: {e}") from e
            produced.all_artifact_refs.append(evaluation)
            if self._cycle_registry is not None:
                await self._cycle_registry.append_artifact_refs(run_id, (evaluation,))

    async def _verify_source_change(
        self, cycle: Cycle, run_id: str, produced: Any, *, repair_of: RepairOf | None = None
    ) -> SourceDelivery:
        """One delivery of the run's candidate, its evidence appended to the run's."""
        try:
            delivery = await deliver_source_change(
                cycle,
                run_id,
                produced.stored_artifacts,
                vault=self._artifact_vault,
                registry=self._project_registry,
                repository=self._source_repository,
                sandbox=self._sandbox,
                repair_of=repair_of,
            )
        except (
            SourceDeliveryRefused,
            SourceUnavailable,
            SandboxUnavailable,
            InheritedBaselineNotFoundError,
        ) as e:
            raise _ExecutionError(f"source delivery: {e}") from e
        produced.all_artifact_refs.extend(delivery.artifact_ids)
        if self._cycle_registry is not None:
            await self._cycle_registry.append_artifact_refs(run_id, delivery.artifact_ids)
        return delivery

    async def _repair_source_regression(
        self,
        delivery: SourceDelivery,
        cycle: Cycle,
        run_id: str,
        state: RunState,
        *,
        plan: list[TaskEnvelope],
        profile: SquadProfile | None,
        flow_run_id: str | None,
        interface_manifest: Any,
        budget_guard: Callable[[], None],
        ledger: RunLedger,
    ) -> SourceDelivery:
        """#2613 (SIP-0112 H.20): one repair round for a regressed candidate, then its delivery.

        The round is the plan's own correction chain, entered where an in-plan failure enters it
        (``_dispatch_correction_protocol``): the same budget check, the same counter, the same
        analyze, decide and repair. Its failed result is the regression as the product's runner
        read it (``regression_failure``), on the plan's last source author. A ``patch`` whose
        repair wrote files is stored as that task's own, and the candidate built from it is
        delivered again: verified, and captured when accepted. That verification is the round's
        verdict, so the in-plan verifier (``_try_accept_patch``) doesn't run here.

        Raises:
            _ExecutionError: The budget is spent; the round decided anything but a patch, or its
                repair wrote nothing. Each names the regressed verification's checks. A
                repaired candidate that regresses again, or that can't run a check it owes
                (``RepairOf``), is returned uncaptured, and fails the run there.
        """
        verification = delivery.verification
        regressed = f"source delivery: the product's own checks: {verification.summary()}"
        subject = regression_subject(plan)
        max_corrections = cycle.resolved_config().get("max_correction_attempts", 2)
        counter = state.correction.counter
        if subject is None or counter["n"] >= max_corrections:
            raise _ExecutionError(
                f"{regressed}; no repair round: the run's correction budget "
                f"({max_corrections}) is spent"
            )
        produced = state.produced
        authored_contract, authored_manifest = state.authored
        enriched = await self._enrich_envelope(
            subject,
            produced.prior_outputs,
            produced.all_artifact_refs,
            produced.stored_artifacts,
            interface_manifest=interface_manifest or authored_manifest,
            run_derived_contract=authored_contract,
        )
        # Not recorded on the ledger as a task's rows: the verification records are the evidence,
        # and a passing re-verification writes no row that would supersede them.
        failure = regression_failure(subject.task_id, verification)
        round_ = await self._dispatch_correction_protocol(
            failure,
            subject,
            cycle,
            run_id,
            correction_counter=counter,
            correction_signature_state=state.correction.signature_state,
            scaffold_enforcement_carry=state.ownership.enforcement_carry,
            prior_outputs=produced.prior_outputs,
            all_artifact_refs=produced.all_artifact_refs,
            stored_artifacts=produced.stored_artifacts,
            completed_task_ids=state.checkpoint.completed_task_ids,
            plan_delta_refs=state.checkpoint.plan_delta_refs,
            profile=profile,
            flow_run_id=flow_run_id,
            enriched_envelope=enriched,
            interface_manifest=interface_manifest,
            budget_guard=budget_guard,
            repair_rejection_carry=state.correction.rejection_carry,
            repair_dispute_carry=state.correction.dispute_carry,
            accepted_repair_task_ids=state.correction.accepted_repair_task_ids,
            ledger=ledger,
        )
        protocol = round_.protocol
        if protocol.correction_path != "patch":
            raise _ExecutionError(
                f"{regressed}; the repair round decided {protocol.correction_path!r}"
            )
        if protocol.repair_dropped:
            raise _ExecutionError(
                f"{regressed}; the repair round's writes were refused: "
                + "; ".join(f"{d['path']}: {d['reason']}" for d in protocol.repair_dropped)
            )
        if protocol.emission_empty or not (protocol.repair_artifacts or protocol.repair_deletions):
            raise _ExecutionError(f"{regressed}; the repair round wrote no file of the product")
        # #2612: a removal the repair makes is stored with its files, and the next delivery
        # judges the candidate without the file: its verification names it in changed_paths.
        await self._store_accepted_artifacts(
            protocol.repair_artifacts,
            None,
            subject,
            cycle,
            run_id,
            produced.all_artifact_refs,
            produced.stored_artifacts,
            bound_record=state.ownership.bound_record,
            compliance_counter=state.ownership.compliance_counter,
            deletions=protocol.repair_deletions,
        )
        logger.info(
            "source regression repaired in correction round %d of %d (task %s): delivering the "
            "repaired candidate again (#2613)",
            round_.attempt + 1,
            max_corrections,
            subject.task_id,
        )
        return await self._verify_source_change(
            cycle,
            run_id,
            produced,
            repair_of=RepairOf(delivery.artifact_ids[0], tuple(verification.blocking)),
        )

    async def _seed_verification_scaffold_artifacts(
        self,
        manifest: Any,
        cycle: Cycle,
        run_id: str,
    ) -> list[str]:
        """Emit, validate, and persist the deterministic test scaffold (SIP-0104 P1).

        The lifecycle is explicit — expand → emit → **validate** → persist → expose —
        and ``emit_verification_scaffold`` refuses before persistence, so an unvalidated
        scaffold never becomes part of the run's artifact set and nothing downstream
        needs an invalid-scaffold special case.

        Opt-in gated (SIP-0104 §8): a stack declaring no ``verification_scaffold``
        seeds nothing and qa authors the whole suite — today's path, silently. Once a
        stack HAS opted in, an emission failure fails run setup **loudly** (the #845
        doctrine, same branch as the registry-disagreement raise above): a run whose
        deterministic verification story cannot be validly emitted is not a degraded
        run, and it must never consume an LLM correction round (SIP-0104 §4.4).

        Returns the seeded shell artifact ids (workspace files). The scaffold manifest
        record is stored as its own artifact but deliberately NOT returned: seed refs
        become workspace files, and the record is evidence for enforcement/diagnosis
        (P4), not a file the app tree should carry. It is reachable by run id +
        artifact type.
        """

        if not verification_scaffold_for(manifest.stack):
            return []

        try:
            # One tree for emission AND the readiness gate, so the two cannot check
            # against different expansions. The gate re-reads the EMITTED BYTES (P2):
            # emission's own validation proves record/output agreement; this proves the
            # output's mechanical claims hold against the tree and contract.
            tree = expand(manifest)
            emission = emit_verification_scaffold(manifest, expanded=tree)
            validate_execution_readiness(emission, tree, manifest)
        except Exception:
            logger.error(
                "test-scaffold emission failed for opted-in stack %s (run %s) — failing "
                "run setup: an invalid scaffold must never become the run's qa artifact "
                "or consume an LLM round (SIP-0104 §4.4)",
                manifest.stack,
                run_id,
            )
            raise

        seeded_ids: list[str] = []
        for f in emission.files:
            content = f["content"].encode("utf-8")
            ref = ArtifactRef(
                artifact_id=f"art_{uuid4().hex[:12]}",
                project_id=cycle.project_id,
                cycle_id=cycle.cycle_id,
                run_id=run_id,
                artifact_type="source",
                filename=f["name"],
                content_hash=sha256(content).hexdigest(),
                size_bytes=len(content),
                media_type="text/plain",
                created_at=datetime.now(UTC),
                metadata={
                    "producing_task_type": "scaffold.test_emit",
                    "scaffold_seeded": True,
                    "verification_scaffold": True,
                },
            )
            await self._artifact_vault.store(ref, content)
            seeded_ids.append(ref.artifact_id)

        record_bytes = emission.manifest_yaml.encode("utf-8")
        record_ref = ArtifactRef(
            artifact_id=f"art_{uuid4().hex[:12]}",
            project_id=cycle.project_id,
            cycle_id=cycle.cycle_id,
            run_id=run_id,
            artifact_type=VERIFICATION_SCAFFOLD_MANIFEST_ARTIFACT_TYPE,
            filename=VERIFICATION_SCAFFOLD_MANIFEST_FILENAME,
            content_hash=sha256(record_bytes).hexdigest(),
            size_bytes=len(record_bytes),
            media_type="application/yaml",
            created_at=datetime.now(UTC),
            metadata={
                "derived_from": "interface_manifest",
                "derivation": "verification_scaffold_emission",
                "generator_version": emission.manifest.generator_version,
                "aggregate_spine_hash": emission.manifest.aggregate_spine_hash(),
                "scaffold_hash": emission.manifest.scaffold_hash(),
            },
        )
        await self._artifact_vault.store(record_ref, record_bytes)

        logger.info(
            "Seeded %d test-scaffold shells + manifest record (stack=%s, generator v%d, "
            "spine %s) for run %s",
            len(emission.files),
            manifest.stack,
            emission.manifest.generator_version,
            emission.manifest.aggregate_spine_hash()[:12],
            run_id,
        )
        return seeded_ids

    @staticmethod
    def _is_bind_mode(cycle: Any) -> bool:
        """True when a verification contract is seeded (SIP-0098 §6.3 P9).

        Bind mode is data-driven and keyed strictly on a ``contract_ref`` in
        ``execution_overrides`` — no feature flag (house rule). Absence is
        author mode = today's behavior exactly."""
        return bool(cycle.execution_overrides.get("contract_ref"))

    async def _design_questions_for_gate(self, run: Any, cycle: Any) -> tuple[str, ...] | None:
        """The design questions this run's manifest declined to answer (#807, M4).

        Three-valued, and the third value is the point:

        - ``None`` — **the cycle has no manifest at all.** A plan-only or non-scaffolded
          cycle has no design artifact, so its gate is a plan review and keeps today's
          behavior. Narrowing to design-bearing cycles keeps M4 from silently removing a
          human checkpoint from cycles it never claimed to be about.
        - ``()`` — a design that asks nothing. The deterministic gates are its approval.
        - non-empty — the author declared the PRD does not determine something and refused to
          guess. That is the one input a human uniquely holds.

        **Both rails are read, and that is Guard 1a.** A manifest this run authored lives on
        the run's refs; an operator-seeded one lives on the cycle's ``plan_artifact_refs``.
        Reading only the first would make seeded cycles keep a mandatory review while
        authored ones lost it — behavior correlated with authoring mode, which the release's
        first guard exists to forbid. The question is a property of the design, not of who
        supplied it.
        """

        content = await self._run_manifest_content(run, cycle)
        return None if content is None else open_questions(content)

    async def _run_manifest_content(self, run: Any, cycle: Any) -> str | None:
        """The interface manifest governing this run, from either rail, or ``None``.

        One lookup, two readers (#807's question-gate and #811's revision context). Both
        rails are read — the manifest this run authored lives on the run's own refs, an
        operator-seeded one on the cycle's ``plan_artifact_refs`` — because behavior keyed on
        *who supplied the design* is the authoring-mode branch Guard 1a forbids.
        """

        # The completed run the caller already fetched — re-reading it here would add a
        # registry round-trip per gate for a value the loop is holding.
        for ref_id in tuple(run.artifact_refs or ()):
            # #3128: as ``_run_artifact_text``. Read as absent, an unreadable manifest sent the
            # reader to the seeded one, or to "no manifest".
            ref, content_bytes = await retrieve_recorded(
                self._artifact_vault, ref_id, what="an artifact of the run its gate reads"
            )
            if is_interface_manifest(ref):
                return content_bytes.decode(errors="replace")

        return await load_recorded_manifest_content(
            self._artifact_vault, cycle.execution_overrides.get("plan_artifact_refs")
        )

    async def _approve_gate_without_questions(
        self, project_id: str, run_id: str, cycle_id: str, gate_name: str
    ) -> GateDecision:
        """Record the pass-through as a decision and return it.

        **Recorded, not implied.** The argument for question-gating is that a rubber stamp
        cannot be told from a considered approval; a machine pass-through leaving no row
        would reproduce exactly that, one level down. ``decided_by`` distinguishes the two
        for `runs show` and for anyone reading the history later.

        Returned rather than acted on, so the caller runs it through the same exhaustive
        decision dispatch a human's answer takes — a pass-through cannot reach a path an
        approval would not.
        """
        decision = GateDecision(
            gate_name=gate_name,
            decision=GateDecisionValue.APPROVED.value,
            decided_by=GATE_DECIDED_BY_NO_QUESTIONS,
            decided_at=datetime.now(UTC),
            notes=(
                "The manifest declares no unresolved decision, so the design asked nothing "
                "a human uniquely answers. Schema and winnability gates are the approval; "
                "plan validation passed at this gate."
            ),
        )
        # #854: an approval promotes the run's artifacts whoever approved it; this path once
        # recorded an approval and forwarded nothing. #1986: the one recorder does all three
        # (row, promotion, event), so a decider cannot drop a step.

        if self._cycle_registry is None:
            raise RuntimeError(
                "a gate decision is recorded through the cycle registry, and none was given"
            )
        await record_gate_decision(
            self._cycle_registry,
            self._artifact_vault,
            self._cycle_event_bus,
            project_id=project_id,
            cycle_id=cycle_id,
            run_id=run_id,
            decision=decision,
        )
        logger.info(
            "Gate %r on run %s auto-approved: the design declares no open question",
            gate_name,
            run_id,
        )
        return decision

    async def _bind_authored_manifest(
        self,
        cycle: Any,
        run_id: str,
        stored_artifacts: list[tuple[str, ArtifactRef]],
        current: tuple[Any, Any],
    ) -> tuple[Any, Any]:
        """Derive and pin the contract the moment this run has authored a manifest (#796).

        The instant the design exists it is fixed, so the cycle stops being author mode and
        becomes exactly what a seeded cycle is: a manifest, and the contract derived from
        it. Everything downstream is then the machinery 1.4/1.5 hardened, unchanged —
        SIP-0103 §3.5's "authored mode is a mode of manifest provenance, not a second
        pipeline", made true rather than asserted.

        Without it, authored mode ran with every contract-gated net switched off. V4 roll 1
        measured the cost: the proposers, told nothing about the skeleton their own squad
        had just designed, put **zero of nine** expected artifacts on a fill slot — four
        claimed scaffold-frozen files and five named paths the skeleton does not contain.

        Derives ONCE per run. A re-rolled authoring stage produces a new run, so "the design
        is fixed" needs no mid-run invalidation rule — and a second derivation inside one run
        would be a moving target, which is the #494 stale-binding class by construction.

        A manifest that cannot derive is already a winnability finding, so the gate rejects it
        with the deriver's own reason (``contract_derives``, attributed to infrastructure by M6)
        rather than this seam inventing a second verdict. It raises for one thing only (#3128):
        the manifest, or the contract just stored, can't be read from the vault. That says
        nothing about the manifest, and the run ends by name.
        """

        contract, _manifest = current
        if contract is not None or self._is_bind_mode(cycle):
            # Already derived, or seeded at creation — the seeded path is untouched.
            return current

        manifest_id = find_interface_manifest(stored_artifacts)
        if manifest_id is None:
            return current

        try:
            _, manifest_bytes = await retrieve_recorded(
                self._artifact_vault, manifest_id, what="the interface manifest the run authored"
            )
            manifest_content = manifest_bytes.decode(errors="replace")
            contract_ref = await derive_and_store_contract(
                self._artifact_vault,
                cycle.project_id,
                manifest_content,
                cycle_id=cycle.cycle_id,
                run_id=run_id,
            )
            _, contract_bytes = await retrieve_recorded(
                self._artifact_vault,
                contract_ref,
                what="the contract derived from the run's manifest",
            )
            derived = VerificationContract.from_yaml(contract_bytes.decode(errors="replace"))
            manifest = InterfaceManifest.from_yaml(manifest_content)
            # On the run's own ref list, like any other output: it is then visible in
            # `artifacts list`, seen by the gate's plan-validation net, promoted with the
            # rest of the framing output on approval, and forwarded to the implementation
            # workload. A contract only this loop knew about would bind the plan and then
            # vanish at the gate.
            await self._cycle_registry.append_artifact_refs(run_id, (contract_ref,))
        except ArtifactUnavailable:
            # #3128: the vault's fault is no finding about the manifest. The gate's "cannot
            # derive" would send the squad to re-roll a design that was never read.
            raise
        except Exception:
            logger.warning(
                "Could not derive a contract from the manifest authored by run %s; the "
                "framing gate will reject it with the deriver's own reason",
                run_id,
                exc_info=True,
            )
            return current

        logger.info(
            "Derived contract %s from the manifest authored by run %s "
            "(manifest_hash=%s, %d fill files) — the run binds from here",
            contract_ref,
            run_id,
            manifest.content_hash()[:12],
            len(derived.fill_files),
        )
        return derived, manifest

    async def _load_contract_for_run(self, cycle: Any, run: Any, ref: str | None = None) -> Any:
        """Load the verification contract governing a run (SIP-0098 98.3).

        Reads the ``contract_ref`` artifact id from ``execution_overrides`` (a bare
        id or a single-element list) and parses it into a ``VerificationContract``.
        ``ref`` overrides that lookup with a contract the run itself derived from an
        authored manifest (#796) — the same artifact, arriving on a different rail.
        Returns the contract, or ``None`` when no ref is seeded (author mode) or the
        seeded ref doesn't parse. A seeded-but-broken ref is NOT silently
        treated as author mode — ``_is_bind_mode`` stays true, so the plan-validation
        net records a rejection rather than letting the run fall through unverified
        (the stale-binding class, SIP §10)."""

        ref = ref or cycle.execution_overrides.get("contract_ref")
        if not ref:
            return None
        ref_id = ref[0] if isinstance(ref, (list, tuple)) and ref else ref
        if not isinstance(ref_id, str):
            return None
        # #3128: a contract the vault can't return is the vault's fault and ends the run, or the
        # gate's cycle, by name. One that is read and doesn't parse is still rejected by
        # bind-mode validation.
        _, content_bytes = await retrieve_recorded(
            self._artifact_vault, ref_id, what="the verification contract the cycle is bound to"
        )
        try:
            contract = VerificationContract.from_yaml(content_bytes.decode(errors="replace"))
        except Exception:
            logger.warning(
                "Failed to load verification contract from contract_ref %r for run %s; "
                "bind-mode validation will reject the run",
                ref_id,
                run.run_id,
                exc_info=True,
            )
            return None
        logger.info(
            "Loaded verification contract (expander=%s, %d criteria) for run %s [bind mode]",
            contract.skeleton.expander,
            len(contract.criterion_ids()),
            run.run_id,
        )
        return contract

    _validate_contract_binding = staticmethod(FramingGateCheck._validate_contract_binding)

    # ------------------------------------------------------------------
    # Extracted helpers for _execute_sequential
    # ------------------------------------------------------------------

    async def _check_task_preconditions(
        self,
        run_id: str,
        envelope: TaskEnvelope,
        skip_task_ids: set[str],
        time_budget: float | None,
        run_start_time: float,
        completed_task_ids: list[str],
    ) -> bool:
        """Check whether a task should proceed, be skipped, or abort the run.

        Returns True if the task should be skipped (caller should ``continue``).
        Raises _CancellationError or _ExecutionError for terminal conditions.
        """
        if await self._is_cancelled(run_id):
            raise _CancellationError(run_id)

        if envelope.task_id in skip_task_ids:
            logger.info(
                "Skipping completed task %s (%s) from checkpoint",
                envelope.task_id,
                envelope.task_type,
            )
            return True

        if time_budget is not None and (time.monotonic() - run_start_time) >= time_budget:
            raise _ExecutionError(
                f"Time budget exhausted ({time_budget}s) after {len(completed_task_ids)} tasks",
                terminal=RunTerminalDecision(kind=TerminalKind.RUN_TIME_BUDGET_EXCEEDED),
            )

        return False

    async def _require_tool_available(self, envelope: TaskEnvelope) -> None:
        """SIP-0116 §8 (#3036): an operation task's tool is read available again as it is
        dispatched, since a worker can go offline after the cycle was created. One that isn't
        ends the run ``infrastructure_failed``, classified ``worker_unavailable`` and naming the
        tool, rather than running to an unverified verdict. Every other task is not asked.

        #3235: the agent the task goes to is read again too, by its own report. An agent that
        was recreated without the provider after the cycle was created binds no port, and its
        task ends here as the environment's, never as an unverified check the candidate carries."""
        operation = envelope.inputs.get("operation")
        if not runs_an_operation(str(envelope.task_type)) or not isinstance(operation, Mapping):
            return
        try:
            tool = tool_request(packaged_skillsets(), operation)
        except OperationSupplyError:
            # The handler refuses the task with this reason, as a supplier it can't vouch for.
            return
        why = await unavailable(
            tool,
            agent_id=envelope.agent_id,
            worker_registry=self._worker_registry,
            sandbox_client=self._sandbox,
            remote_execution=self._remote_execution,
            agent_report=self._agent_report,
            # The agent has just finished a task or is about to take this one. A heartbeat it
            # is late with says nothing of its port, so what it last said decides.
            agent_heard_from_now=False,
            # #3475: and a worker holding the place the cycle's pinned configuration names.
            place=await self._pinned_place(envelope.cycle_id),
        )
        if why is not None:
            raise _ExecutionError(
                f"task {envelope.task_id} runs tool {tool.id} ({tool.provider}, at "
                f"{tool.location}), and no provider can run it now: {why}",
                terminal=RunTerminalDecision(
                    kind=TerminalKind.INFRASTRUCTURE_FAILED,
                    termination_reason=f"tool {tool.id} at {tool.location}: {why}",
                    failure_classification=WORKER_UNAVAILABLE,
                    task_id=envelope.task_id,
                ),
            )

    async def _inject_wrapup_evidence(
        self, plan: list[TaskEnvelope], cycle: Cycle, prior_outputs: dict[str, Any]
    ) -> None:
        """#683: thread the cycle's CycleOutcome into wrap-up task inputs.

        Which task types constitute the wrap-up pipeline is a registry
        declaration (#663 — ``wrapup_evidence`` on the context contract); the
        run-level injection mechanics stay here.
        """
        if not wrapup_evidence_applies(e.task_type for e in plan):
            return
        try:
            outcome = await resolve_cycle_outcome(self._cycle_registry, cycle.cycle_id)
            outcome_dict = outcome.to_dict()
            prior_outputs["verification_evidence"] = {
                "summary": verification_evidence_summary(outcome_dict),
                "outcome": outcome_dict,
            }
        except Exception:
            logger.warning(
                "wrapup verification-evidence injection failed for %s",
                cycle.cycle_id,
                exc_info=True,
            )

    async def _pinned_place(self, cycle_id: str) -> str:
        """The place ``cycle_id``'s pinned Development Configuration names (#3475), or empty for
        a cycle on no repository-backed product or a Project that pins none. A revision that
        can't be read ends the run as infrastructure, naming it: an operation is never asked
        with no place for want of reading one, and the work isn't at fault."""
        if self._cycle_registry is None or self._project_registry is None:
            return ""
        cycle = await self._cycle_registry.get_cycle(cycle_id)
        try:
            return await pinned_place(
                self._project_registry, cycle.project_id, cycle.source_context
            )
        except DevelopmentConfigurationNotFoundError as e:
            raise _ExecutionError(
                f"cycle {cycle_id}'s Development Configuration can't be read for the place its "
                f"operations play on: {e}",
                terminal=RunTerminalDecision(kind=TerminalKind.INFRASTRUCTURE_FAILED),
            ) from e

    async def _enrich_envelope(
        self,
        envelope: TaskEnvelope,
        prior_outputs: dict[str, Any],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        interface_manifest: Any = None,
        run_derived_contract: Any = None,
    ) -> TaskEnvelope:
        """:meth:`_enriched_envelope`, with a tree past its resolution's limit ending the run by
        name (#3118): it would be past it at every dispatch, and is never cut short."""
        try:
            return await self._enriched_envelope(
                envelope,
                prior_outputs,
                all_artifact_refs,
                stored_artifacts,
                interface_manifest=interface_manifest,
                run_derived_contract=run_derived_contract,
            )
        except ContentsOverLimit as e:
            raise _contents_refused(envelope, e) from e
        except ContentsUnavailable as e:
            raise _contents_unavailable(envelope, e) from e

    async def _enriched_envelope(
        self,
        envelope: TaskEnvelope,
        prior_outputs: dict[str, Any],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        interface_manifest: Any = None,
        run_derived_contract: Any = None,
    ) -> TaskEnvelope:
        """Build chain context inputs and return an enriched envelope.

        #663: the SINGLE composition point. Every per-task-type opinion comes
        from the capability-owned ``ContextAssemblyContract``; this method owns
        only the deterministic mechanics — fragment order, the artifact I/O,
        and the merge (dispatch keys shadow plan-time keys of the same name).

        ``run_derived_contract`` is #796's authored-mode path: a seeded contract exists
        when the plan is generated and its inputs are injected there, but an authored one
        does not exist yet, so its injection has to happen here — which is exactly what the
        shadowing rule above was built for. Passed only when the contract was derived during
        THIS run, so a seeded run is byte-identical.
        """
        contract = get_context_contract(envelope.task_type)

        extra_inputs: dict[str, Any] = {
            "prior_outputs": prior_outputs,
            "artifact_refs": list(all_artifact_refs),
        }

        # The same injector the plan-generation path calls, keyed by the same registry —
        # one implementation of "who receives the contract's surfaces", two moments it can
        # run. The two are mutually exclusive by construction: plan-time gets the contract
        # when it is seeded, this gets it when it is authored.
        if run_derived_contract is not None:
            inject_contract_inputs(
                extra_inputs, run_derived_contract, envelope.task_type, interface_manifest
            )

        # Manifest seam surfaces (#588/pf-45/#659): presence-keyed instruction
        # sets (error contract, model surface, testid inventory) for task types
        # that author into scaffold fill slots. Data only; prose lives in
        # managed prompt assets.
        extra_inputs.update(manifest_surface_fragments(contract, interface_manifest))

        if contract.artifact_filter is not None:
            if contract.artifact_landing == LANDING_PRIOR_OUTPUTS:
                # #657: planning-chain tasks get upstream documents on an
                # ENVELOPE-LOCAL prior_outputs copy — the loop-level dict is
                # checkpointed per task (RC-4) and must stay lean.
                planning_contents = await self._resolve_artifact_contents(
                    envelope.task_type,
                    stored_artifacts,
                    filter_spec=contract.artifact_filter.to_spec(),
                )
                if planning_contents:
                    extra_inputs["prior_outputs"] = {
                        **prior_outputs,
                        "artifact_contents": planning_contents,
                    }
            else:
                # Build tasks (D3). Fresh dispatches see the ACCEPTED state only
                # (pf-31 Fix E): rejected repair candidates stay out; the
                # correction loop's own RC3 re-resolution keeps them.
                artifact_contents = await self._resolve_artifact_contents(
                    envelope.task_type,
                    stored_artifacts,
                    include_repair_candidates=False,
                    filter_spec=contract.artifact_filter.to_spec(),
                )
                if artifact_contents:
                    extra_inputs["artifact_contents"] = artifact_contents

        # #1312 / H2: the builder's optional notes reach the test author here, paired with
        # the producing artifact's id, and only through the presence-keyed appendix — the
        # curated `artifact_contents` above never carried the old handoff to qa either.
        # SIP-0112 E.4.3: a source-backed run's task sees the product's repository through a
        # bounded view: the map, its instruction files, and the current content of the files the
        # task names. Never the whole tree, and never a truncated one.
        repository = await task_source_repository(
            self._artifact_vault,
            stored_artifacts,
            envelope.inputs.get("expected_artifacts") or (),
        )
        if repository is not None:
            extra_inputs["source_repository"] = repository

        if envelope.task_type in _ASSEMBLY_NOTES_READERS:
            notes = await self._resolve_assembly_notes(stored_artifacts)
            if notes:
                extra_inputs["assembly_notes"] = notes

        if contract.increment_evaluation:
            resolved = envelope.inputs.get("resolved_config")
            extra_inputs["accepted_tree_files"] = await accepted_tree_contents(
                self._artifact_vault, resolved
            )
            extra_inputs["frozen_bundles"] = await frozen_bundle_contents(
                self._artifact_vault, resolved
            )

        if contract.acceptance_workspace:
            # #643: the typed-acceptance workspace rides separately from the
            # curated prompt context — evaluation needs the full accepted tree
            # (scaffold siblings included) or runtime-level checks false-fail
            # correct fill files on their own contract-mandated imports.
            # SIP-0109 §8 (#1880): an increment's evaluation judges the candidate with its qa
            # suites, whose criterion files it freezes and runs; every other task, the tree
            # its typed acceptance reads.
            workspace_filter = (
                INCREMENT_CANDIDATE_FILTER
                if contract.increment_evaluation
                else ACCEPTANCE_WORKSPACE_FILTER
            )
            workspace_files = await self._resolve_artifact_contents(
                envelope.task_type,
                stored_artifacts,
                include_repair_candidates=False,
                filter_spec=workspace_filter.to_spec(),
            )
            scenario = envelope.inputs.get("operation_scenario")
            if runs_an_operation(envelope.task_type) and isinstance(scenario, Mapping):
                # #3044: a scenario's declaration is the framework's file, laid into the tree its
                # operation stages as the approved change request froze it. That tree is staged
                # for the play and is never the delivered candidate (§24es, #3468).
                workspace_files = {
                    **(workspace_files or {}),
                    scenario["path"]: scenario["document"],
                }
                # #3475: the place the cycle's pinned configuration names, which the operation's
                # request pins and a worker holding another refuses.
                extra_inputs["operation_place"] = await self._pinned_place(envelope.cycle_id)
                # #3049: the tree the operation stages, the scenario's file in it, is what the
                # port carries, so it is held to the same limit here and never refused there.
                staged = sum(len(str(text).encode()) for text in workspace_files.values())
                if staged > ARTIFACT_CONTENTS_LIMIT_BYTES:
                    raise ContentsOverLimit(envelope.task_type, staged, len(workspace_files))
            if workspace_files:
                extra_inputs["acceptance_workspace_files"] = workspace_files
            # #734 Slice A: cut a revision from the EXACT post-filter mapping
            # attached above (never from store state) so every acceptance
            # verdict names the tree it ran against. An empty context is a
            # nameable state — evaluation still runs with the task's own
            # artifacts overlaid, so the id is stamped unconditionally.

            extra_inputs["workspace_revision_id"] = WorkspaceRevision.cut(
                cycle_id=envelope.cycle_id,
                origin=RevisionOrigin.ACCEPTANCE_ASSEMBLY,
                files=workspace_files or {},
            ).revision_id

        return dataclasses.replace(
            envelope,
            inputs={
                **envelope.inputs,
                **extra_inputs,
            },
        )

    async def _resolve_replay_checkpoint(self, cycle: Cycle, run_id: str) -> RunCheckpoint | None:
        """SIP-0101 Slice 3.2/3.3: the source boundary checkpoint for a replay run.

        ``None`` unless the cycle declares replay AND this run's workload matches
        the source run's (other runs in a replay cycle's sequence execute
        normally). Fails closed — a declared boundary that cannot be resolved or
        translated raises ``_ExecutionError`` rather than silently executing the
        full plan as if earned.
        """

        try:
            replay_req = parse_replay_declaration(cycle.execution_overrides or {})
        except ValueError as e:
            # Validated at create — reaching here means the declaration mutated
            # or predates validation; never guess.
            raise _ExecutionError(f"replay declaration invalid at execution: {e}") from e
        if replay_req is None:
            return None

        source_run = await self._cycle_registry.get_run(replay_req.source_run_id)
        run = await self._cycle_registry.get_run(run_id)
        if run.workload_type != source_run.workload_type:
            return None

        source_cps = await self._cycle_registry.list_checkpoints(replay_req.source_run_id)
        source_cp = next(
            (c for c in source_cps if c.checkpoint_index == replay_req.boundary_index), None
        )
        if source_cp is None:
            raise _ExecutionError(
                f"replay boundary {replay_req.boundary_index} not found on "
                f"{replay_req.source_run_id} — pruned since create-time validation?"
            )
        try:
            return translate_checkpoint_for_replay(source_cp, run_id)
        except ValueError as e:
            raise _ExecutionError(str(e)) from e

    async def _resolve_revision_checkpoint(self, cycle: Cycle, run_id: str) -> RunCheckpoint | None:
        """#811: the framing prefix an operator-requested revision does not need to redo.

        A revision changes the design, so everything from the technical design onward is
        stale and re-runs. Everything *before* it — the context research and the objective
        frame — is upstream of the design and unaffected by a note about it, so the
        superseded run's boundary checkpoint is restored instead of re-earned.

        This is SIP-0101's replay mechanism pointed at a different source. It only became
        possible when framing task ids turned deterministic in the same change:
        ``translate_checkpoint_for_replay`` rebinds a run prefix and raises on anything else,
        so ``uuid4().hex`` framing ids could never be translated onto a new run.

        **Degrades, never fails closed.** Replay fails closed because a replay that silently
        executed the full plan would claim a saved prefix it did not earn. A revision claims
        nothing — the full re-execution is simply the slower correct answer, and it is what
        this did before the optimisation existed. So an unresolvable boundary logs and
        returns ``None``.
        """

        source_run_id = (cycle.execution_overrides or {}).get("framing_revision_source")
        if not source_run_id:
            return None

        try:
            checkpoints = await self._cycle_registry.list_checkpoints(source_run_id)
        except Exception:
            logger.warning(
                "Revision run %s could not read checkpoints from %s; re-running the whole "
                "framing workload instead",
                run_id,
                source_run_id,
                exc_info=True,
            )
            return None

        # The latest boundary that has NOT yet done the work a revision invalidates.
        usable = [
            c
            for c in checkpoints
            if not any(tid.endswith(REVISION_RESTART_TASK_TYPE) for tid in c.completed_task_ids)
        ]
        if not usable:
            logger.info(
                "Revision run %s found no checkpoint before %s on %s (pruned, or the source "
                "predates deterministic framing ids); re-running the whole framing workload",
                run_id,
                REVISION_RESTART_TASK_TYPE,
                source_run_id,
            )
            return None

        boundary = max(usable, key=lambda c: c.checkpoint_index)
        try:
            translated = translate_checkpoint_for_replay(boundary, run_id)
        except ValueError as exc:
            logger.info(
                "Revision run %s could not translate boundary %d from %s (%s); re-running "
                "the whole framing workload",
                run_id,
                boundary.checkpoint_index,
                source_run_id,
                exc,
            )
            return None

        logger.info(
            "Revision run %s restores %d task(s) from %s boundary %d — re-running from %s",
            run_id,
            len(translated.completed_task_ids),
            source_run_id,
            boundary.checkpoint_index,
            REVISION_RESTART_TASK_TYPE,
        )
        return translated

    async def _restore_checkpoint_state(
        self,
        checkpoint: RunCheckpoint,
        run_id: str,
        cycle: Cycle,
        skip_task_ids: set[str],
        prior_outputs: dict[str, Any],
        completed_task_ids: list[str],
        plan_delta_refs: list[str],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
    ) -> None:
        """Restore execution state from a checkpoint (SIP-0079 resume)."""
        skip_task_ids.update(checkpoint.completed_task_ids)
        prior_outputs.update(checkpoint.prior_outputs)
        completed_task_ids.extend(checkpoint.completed_task_ids)
        plan_delta_refs.extend(checkpoint.plan_delta_refs)
        # Restore artifact refs from checkpoint
        for art_id in checkpoint.artifact_refs:
            if art_id not in all_artifact_refs:
                all_artifact_refs.append(art_id)
            # #3128: a resumed run that drops one of its checkpoint's files hands later tasks
            # a tree without it, which they read as the whole.
            ref, _ = await retrieve_recorded(
                self._artifact_vault, art_id, what="an artifact the run's checkpoint names"
            )
            stored_artifacts.append((art_id, ref))
        self._cycle_event_bus.emit(
            EventType.CHECKPOINT_RESTORED,
            entity_type="run",
            entity_id=run_id,
            context={"cycle_id": cycle.cycle_id, "run_id": run_id},
            payload={
                "checkpoint_index": checkpoint.checkpoint_index,
                "completed_task_count": len(skip_task_ids),
            },
        )
        logger.info(
            "Resumed run %s from checkpoint %d (%d tasks completed)",
            run_id,
            checkpoint.checkpoint_index,
            len(skip_task_ids),
        )

    async def _seed_prior_artifacts(
        self,
        seed_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        all_artifact_refs: list[str],
    ) -> None:
        """Load seed artifacts for build-only runs (section 2.3).

        #881: ids already restored from a checkpoint are skipped — plan refs are
        id-stable across resume, and re-appending them after the restored state
        would let a seed-era version win last-writer-wins over later produced
        versions of the same filename.
        """
        for art_id in seed_artifact_refs:
            if art_id in all_artifact_refs:
                continue
            # #3128: a seed the vault can't return is never left out of the run's tree.
            ref, _ = await retrieve_recorded(
                self._artifact_vault, art_id, what="an artifact the run is seeded with"
            )
            stored_artifacts.append((art_id, ref))
            all_artifact_refs.append(art_id)

    async def _handle_task_outcome(
        self,
        result: TaskResult,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        task_attempt_counts: dict[str, int],
        correction_counter: dict[str, int],
        correction_signature_state: dict[str, Any],
        scaffold_enforcement_carry: list[str],
        prior_outputs: dict[str, Any],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        completed_task_ids: list[str],
        plan_delta_refs: list[str],
        # Required since 1.8.1 (#1610): every role resolved under this call reads the
        # declared role → agent map, and a missing profile used to be postponed to dispatch
        # as a queue named after the role. `execute_run` resolves the snapshot once and
        # threads it; only test harnesses took the default.
        profile: Any,
        flow_run_id: str | None = None,
        patched_result_holder: dict[str, Any] | None = None,
        enriched_envelope: TaskEnvelope | None = None,
        interface_manifest: Any = None,
        budget_guard: Callable[[], None] | None = None,
        repair_rejection_carry: dict[str, list[str]] | None = None,
        repair_dispute_carry: dict[str, list[dict[str, Any]]] | None = None,
        bound_record: Any = None,
        compliance_counter: dict[str, int] | None = None,
        accepted_repair_task_ids: set[str] | None = None,
        ledger: RunLedger | None = None,
    ) -> str:
        """Route a failed task outcome. Returns an action string.

        ``ledger`` receives the loop facts the run summary persists (SIP-0108 §4.1): each
        refunded round, and each round's movement class, recorded where they are decided.

        ``budget_guard`` (#511) raises when the run's time budget is spent; it
        is forwarded to every correction-chain dispatch so no lane can start
        new work past expiry.

        ``enriched_envelope`` is the dispatch-time envelope carrying the
        materialized workspace (``artifact_contents``) — the base ``envelope``
        never has it (#456 retest plumbing; the 3.11 instant-fail).

        Returns:
            "continue" — re-dispatch the same task (caller's while loop retries it):
                a retryable failure, OR (#374) a ``patch`` correction whose repair is
                verified behaviorally by re-running the failed check itself.
            "accept_patch" — (#389) a ``patch`` correction whose repaired artifacts
                behaviorally pass the failed task's typed acceptance criteria; the
                corrected result is placed in ``patched_result_holder`` and the task
                advances without re-dispatch (re-dispatching a generative task
                re-rolls its artifacts and clobbers the repair).
            "break_correction" — correction handled without re-run (governance
                "continue": advance without repair), advance to next task.
            ``NOT_REPLAYED`` — (#3309) a correction round that left the tree of a task that
                runs an operation as it was. ``_TaskOutcomeRouter.route`` gives a setup failure's
                play back unverified and routes an executed failure as the next round's, so the
                dispatcher never sees this token and the candidate is not played again.
            ``KEEP_PROGRESS`` — (#1522) a ``patch`` correction whose retest made progress
                and broke nothing (``retest_reduction``, #2306); ``_route_outcome`` stores the kept
                repair and routes the retest's failure as the next round's, so the
                dispatcher never sees this token.

        Raises:
            _PausedError — task is blocked
            _ExecutionError — unrecoverable failure (incl. max_correction_attempts
                exhausted, so a repair that never converges fails the run)
        """
        # #2553: a handler that refused its inputs refuses the same envelope every time, and
        # neither a retry nor a repair changes what this executor composes. Fail the run here,
        # naming the refusal, rather than spend correction rounds on it.
        refused = (result.execution_evidence or {}).get(INPUT_REFUSAL_EVIDENCE)
        if refused:
            raise _ExecutionError(
                f"Task {envelope.task_id} ({envelope.task_type}) refused its inputs: "
                + "; ".join(str(e) for e in refused),
                terminal=RunTerminalDecision(
                    kind=TerminalKind.INPUT_REFUSED, task_id=envelope.task_id
                ),
            )
        # SIP-0116 §17o: the task's model answered with a stop one of its skills declares. A
        # retry asks for the refused thing again and a repair has no defect to mend, so the
        # run ends here, carrying the stop for whoever continues from it.
        stopped = (result.execution_evidence or {}).get(SKILL_STOP_EVIDENCE)
        if stopped:
            raise _ExecutionError(
                f"Task {envelope.task_id} ({envelope.task_type}) was {describe_stop(stopped)}",
                terminal=RunTerminalDecision(
                    kind=TerminalKind.SKILL_STOPPED,
                    task_id=envelope.task_id,
                    skill_stop=dict(stopped),
                ),
            )
        outcome = (result.outputs or {}).get("outcome_class") if result.outputs else None

        # The four steps this router has always run, in order — the blocks its own comment
        # headers already named, each now a method taking what it consumes and returning
        # what it produces (1.7.5 recovery extraction map §4 step 3). No condition is
        # reordered and no block's decision moved.
        #
        # The parameter lists stay long on purpose. Most of what blocks 3 and 4 need is
        # run-lived state — the stored artifacts, the artifact refs, the completed ids,
        # the plan deltas — and `RunState` (map §4 step 6) is what gives that a shape.
        # Inventing a second carrier for it here would put the same values in two shapes
        # and make the tail a merge rather than a move.
        self._carry_facts_to_the_next_attempt(result, envelope, enriched_envelope)

        action = self._classify_unhandled_outcome(
            outcome,
            result,
            envelope,
            cycle,
            task_attempt_counts,
            enriched_envelope=enriched_envelope,
        )
        if action is not None:
            return action

        round_ = await self._dispatch_correction_protocol(
            result,
            envelope,
            cycle,
            run_id,
            correction_counter=correction_counter,
            correction_signature_state=correction_signature_state,
            scaffold_enforcement_carry=scaffold_enforcement_carry,
            prior_outputs=prior_outputs,
            all_artifact_refs=all_artifact_refs,
            stored_artifacts=stored_artifacts,
            completed_task_ids=completed_task_ids,
            plan_delta_refs=plan_delta_refs,
            profile=profile,
            flow_run_id=flow_run_id,
            enriched_envelope=enriched_envelope,
            interface_manifest=interface_manifest,
            budget_guard=budget_guard,
            repair_rejection_carry=repair_rejection_carry,
            repair_dispute_carry=repair_dispute_carry,
            accepted_repair_task_ids=accepted_repair_task_ids,
            ledger=ledger,
        )

        action = await self._route_correction_path(
            round_,
            result,
            envelope,
            run_id,
            cycle=cycle,
            correction_counter=correction_counter,
            patched_result_holder=patched_result_holder,
            prior_outputs=prior_outputs,
            all_artifact_refs=all_artifact_refs,
            stored_artifacts=stored_artifacts,
            completed_task_ids=completed_task_ids,
            plan_delta_refs=plan_delta_refs,
            profile=profile,
            flow_run_id=flow_run_id,
            enriched_envelope=enriched_envelope,
            budget_guard=budget_guard,
            interface_manifest=interface_manifest,
            repair_rejection_carry=repair_rejection_carry,
            bound_record=bound_record,
            compliance_counter=compliance_counter,
            ledger=ledger,
        )
        if action == "continue" and runs_an_operation(envelope.task_type):
            # #3309: every "continue" a correction round answers means its repair is not in
            # the tree. For a step that authors nothing, a re-dispatch would read that tree
            # again.
            return NOT_REPLAYED
        return action

    def _carry_facts_to_the_next_attempt(
        self,
        result: TaskResult,
        envelope: TaskEnvelope,
        enriched_envelope: TaskEnvelope | None,
    ) -> None:
        """Block 1 — stamp the attempt and thread what this one exposed onto the next.

        Mutates the envelopes and returns nothing: the carry IS the output. Both are
        stamped because the retry loop re-dispatches the enriched one and the base one
        carries the evidence parity.
        """

        # #1260: whatever happens next — a retry, or a re-dispatch after a refused patch —
        # the attempt that follows must still cover the cases this one exposed. A
        # re-dispatched `qa.test` is a fresh emission with no memory: the Next.js shakeout
        # `cyc_9c379355b5e8` found a real defect (a route that drops a numeric `capacity`),
        # had its correct fix refused for an unrelated reason, re-authored the suite WITHOUT
        # the case, and shipped the defect green — the suite that shipped was not the suite
        # that found it. #1123 already carries this fact to a qa REPAIR; the re-dispatch
        # carried nothing.
        #
        # Same fact, same shape, threaded onto the envelope the retry loop re-dispatches —
        # exactly as #566's emission feedback is.
        # #1304: every task whose outcome is handled has, by definition, made an attempt.
        # Stamp it so the attempt that follows can be told apart from the first, whatever
        # caused the re-run. The fault injector reads this (`PRIOR_ATTEMPTS_KEY`); before
        # it existed, a re-dispatch from the CORRECTION loop carried no marker at all, so
        # an injected fault re-broke every repaired emission and the loop could never be
        # observed recovering.
        _prior = int(envelope.inputs.get("prior_attempts") or 0) + 1
        envelope.inputs["prior_attempts"] = _prior
        if enriched_envelope is not None:
            enriched_envelope.inputs["prior_attempts"] = _prior

        # The emission-retry marker (#566) rides exactly ONE dispatch — the retry it aims.
        # It was set on the envelope and never cleared, so every later dispatch of the same
        # envelope from the correction loop still carried it: the handler appended stale
        # format feedback to a repair-driven re-take, and the fault injector, which reads
        # the marker as "this is an emission retry", re-applied an all-emission-attempts
        # fault to the recovery the diagnostic exists to observe (deploy-A absent-suite
        # diagnostic cyc_1b3b225e593e: the fault bit on all three correction re-dispatches
        # and the run exhausted its budget). Cleared here; the RETRYABLE branch below sets
        # it again for a genuine emission retry.
        envelope.inputs.pop("emission_retry_feedback", None)
        if enriched_envelope is not None:
            enriched_envelope.inputs.pop("emission_retry_feedback", None)
        # SIP-0086 §12a change 3: the re-take's shown suite rides the one dispatch it was set
        # for, never a later one.
        envelope.inputs.pop(RETAKE_CURRENT_FILES_KEY, None)
        if enriched_envelope is not None:
            enriched_envelope.inputs.pop(RETAKE_CURRENT_FILES_KEY, None)

        _carry_prior_slot_failures(result, envelope, enriched_envelope)

        retained = failing_cases_from_evidence(result.outputs or {})
        if retained:
            envelope.inputs["prior_failing_cases"] = retained
            if enriched_envelope is not None:
                enriched_envelope.inputs["prior_failing_cases"] = retained
            logger.info(
                "prior_failing_cases: %d case(s) from %s ride the next attempt (#1260): %s",
                len(retained),
                envelope.task_id,
                ", ".join(str(c.get("name") or c.get("title") or "?") for c in retained),
            )

    def _classify_unhandled_outcome(
        self,
        outcome: Any,
        result: TaskResult,
        envelope: TaskEnvelope,
        cycle: Cycle,
        task_attempt_counts: dict[str, int],
        *,
        enriched_envelope: TaskEnvelope | None,
    ) -> str | None:
        """Block 2 — the D5 fallback table, BLOCKED, the aimed retry, and D9.

        Returns ``"continue"`` when the caller must re-dispatch, or ``None`` when the
        outcome goes on to correction. Raises ``_PausedError`` (BLOCKED is a pause, not
        an outcome) and ``_ExecutionError`` (D9: correcting the statement of what "done"
        means is how a cycle talks itself into a lower bar; #2212: a repair cannot satisfy the
        rails that refused a proposal).
        """
        # D5 fallback table: classify unclassified failures
        if outcome is None:
            task_attempt_counts[envelope.task_id] = task_attempt_counts.get(envelope.task_id, 0) + 1
            max_retries = cycle.resolved_config().get("max_task_retries", 2)
            if task_attempt_counts[envelope.task_id] >= max_retries:
                outcome = TaskOutcome.SEMANTIC_FAILURE
            else:
                outcome = TaskOutcome.RETRYABLE_FAILURE

        if outcome == TaskOutcome.BLOCKED:
            raise _PausedError(f"Task {envelope.task_id} ({envelope.task_type}) blocked")

        if outcome == TaskOutcome.RETRYABLE_FAILURE:
            # #566: a zero-extraction failure carries a machine marker — thread
            # it into the retry envelope so the handler appends the aimed
            # format-feedback appendix instead of re-rolling blind. The retry
            # loop re-dispatches the ENRICHED envelope, so the marker must land
            # there (the base envelope is mutated too for evidence parity).
            emission_failure = (result.outputs or {}).get("emission_failure")
            if isinstance(emission_failure, dict):
                feedback = {
                    **emission_failure,
                    "attempt": task_attempt_counts.get(envelope.task_id, 1),
                }
                envelope.inputs["emission_retry_feedback"] = feedback
                if enriched_envelope is not None:
                    enriched_envelope.inputs["emission_retry_feedback"] = feedback
            # #1110: echo the #998 signature and the token facts the aimed retry is
            # built from. Without them the record could say only that a retry happened —
            # the 1.6.4 set had to write "whether the aimed-retry prompt rendered the
            # signature line is unobservable from stored state", because LangFuse truncates
            # generation input at 10,000 chars and the retry prompt runs past it.
            marker = envelope.inputs.get("emission_retry_feedback") or {}
            logger.info(
                "Retryable failure for %s (attempt %d), retrying — signature=%s "
                "response_chars=%s completion_tokens=%s completion_cap=%s",
                envelope.task_id,
                task_attempt_counts.get(envelope.task_id, 1),
                marker.get("signature") or "none",
                marker.get("response_chars"),
                marker.get("completion_tokens"),
                marker.get("completion_cap"),
            )
            return "continue"

        # SEMANTIC_FAILURE / NEEDS_REPAIR / NEEDS_REPLAN → correction

        # D9 and #2212: a task the correction loop cannot repair (the definition of done, an
        # increment's proposal) → immediate abort, no correction
        if fails_without_correction(envelope.task_type):
            raise _ExecutionError(
                f"{envelope.task_type} task {envelope.task_id} failed (no correction): "
                f"{result.error}"
            )
        # SIP-0117 R5.1: a remote operation is corrected by repairing the application, which
        # is a remedy only for an assertion that executed and failed. Without one there is
        # nothing a developer's edit could fix.
        # R5.32 (#3200) adds one case: a setup failure the six conditions attribute to the
        # candidate, which the screen refused with its attribution on the result.
        if (
            corrects_only_executed_failures(envelope.task_type)
            and not has_blocking_failure(result.outputs)
            and not attributed_setup_failure(result.outputs)
        ):
            raise _ExecutionError(
                f"{envelope.task_type} task {envelope.task_id} failed with no executed "
                f"failure to repair (no correction): {result.error}"
            )
        return None

    async def _dispatch_correction_protocol(
        self,
        result: TaskResult,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        *,
        correction_counter: dict[str, int],
        correction_signature_state: dict[str, Any],
        scaffold_enforcement_carry: list[str],
        prior_outputs: dict[str, Any],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        completed_task_ids: list[str],
        plan_delta_refs: list[str],
        profile: Any,
        flow_run_id: str | None,
        enriched_envelope: TaskEnvelope | None,
        interface_manifest: Any,
        budget_guard: Callable[[], None] | None,
        repair_rejection_carry: dict[str, list[str]] | None,
        accepted_repair_task_ids: set[str] | None,
        ledger: RunLedger | None = None,
        repair_dispute_carry: dict[str, list[dict[str, Any]]] | None = None,
    ) -> _CorrectionRound:
        """Block 3 — the budget, then the protocol.

        Raises ``_ExecutionError`` when the run's correction budget is exhausted, so a
        repair that never converges fails the run rather than looping.
        """
        # Trigger correction protocol
        max_corrections = cycle.resolved_config().get("max_correction_attempts", 2)

        if correction_counter["n"] >= max_corrections:
            raise _ExecutionError(
                f"Max correction attempts ({max_corrections}) exhausted",
                terminal=RunTerminalDecision(
                    kind=TerminalKind.CORRECTION_TERMINATED,
                    termination_reason=CorrectionTerminationReason.EXHAUSTED,
                    task_id=envelope.task_id,
                ),
            )

        # #374: bump the shared run-level count on THIS correction (before dispatch) so a
        # patch that re-runs the check (below) is bounded, and each re-run gets a fresh
        # corr-/plan_delta- id. The pre-increment value keys those deterministic ids.
        attempt = correction_counter["n"]
        correction_counter["n"] = attempt + 1
        # #1697: the round sequence advances on EVERY round, refunded or not, so two rounds that
        # share ``attempt`` (a refund re-takes the index, #1053) never share a task id.
        round_seq = correction_counter.get("round_seq", 0)
        correction_counter["round_seq"] = round_seq + 1

        # #2664: a re-dispatched qa.test whose own merge refused a slot revision kept the
        # accepted assertion; this round is told which subject that emission tried to drop.
        refused_here = (result.outputs or {}).get(SLOT_SUBJECT_DROPPED_KEY)
        if refused_here:
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"{envelope.task_type} attempt {envelope.inputs.get('prior_attempts') or 1}: "
                f"its re-authored fill dropped a failing slot assertion's subject "
                f"({_subject_dropped_summary(refused_here)}) — the declarations show each field "
                "present on that surface, so the accepted assertion was kept",
            )

        # The DISPATCHED envelope, as the retest hand-off below already passes: the
        # correction runner forwards the failed task's typed-acceptance workspace to the
        # repair from `envelope.inputs` (#1229, rule B), and only the enriched envelope
        # carries it (`acceptance_workspace_files`, cut at dispatch — #643). Handed the
        # base envelope, the repair evaluated its patch in a patch-only tree, its
        # frontend build skipped for want of a frontend, and the verdict came back
        # `unverifiable / no_executed_blocking_checks` — the 1.7.0 shape, on the deploy
        # built to end it (1.7.1 Next.js shakeout cyc_3ac86805439f, 2026-09-02).
        protocol = await self._correction_runner.run_correction_protocol(
            run_id=run_id,
            cycle=cycle,
            envelope=enriched_envelope if enriched_envelope is not None else envelope,
            result=result,
            correction_attempts=attempt,
            correction_budget=max_corrections,
            round_seq=round_seq,
            prior_outputs=prior_outputs,
            all_artifact_refs=all_artifact_refs,
            stored_artifacts=stored_artifacts,
            completed_task_ids=completed_task_ids,
            plan_delta_refs=plan_delta_refs,
            profile=profile,
            flow_run_id=flow_run_id,
            interface_manifest=interface_manifest,
            budget_guard=budget_guard,
            signature_state=correction_signature_state,
            ledger=ledger,
            # 3.4b: run-lived restore+signal carry (created beside correction_counter).
            scaffold_enforcement_carry=scaffold_enforcement_carry,
            # #870: what happened to this task's PREVIOUS repair, so analysis and the
            # next repair are told instead of re-deriving the failure blind.
            repair_rejections=(repair_rejection_carry or {}).get(envelope.task_id),
            # #994: whether an earlier round of this task already had a repair accepted
            # and stored — the fact the rewind guard needs and only this loop holds.
            has_accepted_repair=envelope.task_id in (accepted_repair_task_ids or set()),
            # SIP-0096 §17a: read by the runner into this round's evidence, and replaced by
            # this round's repair's disputes (run-lived, like `signature_state`).
            dispute_carry=repair_dispute_carry,
            # RC3 (pf-23): re-resolve the workspace from the LIVE stored_artifacts
            # instead of the enriched envelope's copy captured once at the original
            # dispatch. stored_artifacts accumulates each attempt's repair outputs
            # (appended last → last-wins on filename), so re-resolving hands the
            # drift detector + repair analysis the ACCUMULATED patches. Reading the
            # stale enriched copy made the deterministic drift detector re-report
            # already-fixed drift every attempt, so the loop re-targeted the fixed
            # file and never converged. Fall back to the enriched copy for task
            # types with no build-artifact filter (non-build corrections unchanged).
            artifact_contents=(
                await self._contents_within_limit(envelope, stored_artifacts)
                or ((enriched_envelope.inputs if enriched_envelope is not None else {}) or {}).get(
                    "artifact_contents"
                )
            ),
        )
        return _CorrectionRound(
            protocol=protocol, attempt=attempt, max_attempts=max_corrections, round_seq=round_seq
        )

    async def _route_correction_path(
        self,
        round_: _CorrectionRound,
        result: TaskResult,
        envelope: TaskEnvelope,
        run_id: str,
        *,
        cycle: Cycle,
        correction_counter: dict[str, int],
        patched_result_holder: dict[str, Any] | None,
        prior_outputs: dict[str, Any],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        completed_task_ids: list[str],
        plan_delta_refs: list[str],
        profile: Any,
        flow_run_id: str | None,
        enriched_envelope: TaskEnvelope | None,
        budget_guard: Callable[[], None] | None,
        interface_manifest: Any,
        repair_rejection_carry: dict[str, list[str]] | None,
        bound_record: Any,
        compliance_counter: dict[str, int] | None,
        ledger: RunLedger | None = None,
    ) -> str:
        """Block 4 — refund an empty emission, then act on the protocol's answer.

        The four-way dispatch keeps its ``if``/``elif``: it is keyed on the protocol's
        *answer*, not on a task type, so "tables over chains" (which is about type-keyed
        dispatch) does not apply and a table would add a lookup between the decision and
        the action it names.
        """
        protocol = round_.protocol
        attempt = round_.attempt
        round_seq = round_.round_seq
        max_corrections = round_.max_attempts
        correction_path = protocol.correction_path
        # #1053: an emission containing nothing is not an attempt at the fix. Arm B of
        # the 2026-08-23 pair banked `repair_output.md` at ZERO bytes on two of three
        # rounds while its diagnosis stayed correct and stable, and each was billed as a
        # spent attempt — so the run reported an exhausted budget after one real try.
        # Refund the pre-incremented attempt so the round is re-taken.
        #
        # BOUNDED, and separately from the correction budget: a producer that emits
        # nothing every time must still terminate, and refunding out of the same pool it
        # is failing to consume would be unbounded by construction. One refund per
        # correction the budget allows is enough to absorb a transient empty emission
        # without letting a broken emitter run forever.
        if protocol.emission_empty:
            # SIP-0108 §4.1: the empty repair is recorded whether or not its round is refunded.
            if ledger is not None:
                ledger.record_absent_emission(
                    AbsentEmission(
                        task_id=envelope.task_id,
                        signatures=tuple(protocol.empty_emission_signatures),
                        round_index=attempt,
                        offered_scoped=protocol.empty_emission_offered_scoped,
                    )
                )
            if refund_empty_emission_attempt(correction_counter, max_corrections, attempt):
                if ledger is not None:
                    ledger.record_refunded_round(
                        RefundedRound(
                            task_id=envelope.task_id,
                            round_index=attempt,
                            reason=REFUND_EMPTY_REPAIR_EMISSION,
                            signatures=tuple(protocol.empty_emission_signatures),
                        )
                    )
                logger.warning(
                    "correction attempt %d refunded (round s%02d): %s, so the round is re-taken "
                    "rather than spent (refund %d of %d, #1053/#998/#3020)",
                    attempt,
                    round_seq,
                    _what_the_empty_round_was(protocol),
                    correction_counter["empty_refunds"],
                    max_corrections,
                )
            else:
                logger.warning(
                    "correction attempt %d emitted no content and the refund allowance is "
                    "spent (%d) — counting it, so a producer that never emits terminates "
                    "(#1053)",
                    attempt,
                    max_corrections,
                )

        if protocol.emission_empty and correction_path == "patch":
            # #1589: an emission containing nothing has nothing to verify — the refund
            # above said so, then fell through to `_try_accept_patch` with an empty
            # artifact list. The unchanged tree passed the failed task's typed rows, the
            # unrepaired suite was retested (and failed, as it must), and the record
            # carried a PASSED verification for a round that produced nothing (1.8.0
            # own-frame diagnostic, cyc_eee9b62e6a4f). The round's outcome was the same
            # "continue" a failed retest yields, so say it with control flow. The next
            # attempt is told what happened (#870) instead of "the repaired suite still
            # fails", which described a suite nobody repaired.
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                (
                    f"correction attempt {attempt}: {REPAIR_STEP_FAILED_MARKER} ("
                    + describe_failed_steps(protocol.repair_failed_refundable)
                    + ") — nothing was applied, verified or retested"
                )
                if protocol.repair_failed_refundable
                else f"correction attempt {attempt}: {REPAIR_EMPTY_MARKER} "
                f"({', '.join(protocol.empty_emission_signatures) or 'signature unreported'})"
                " — nothing was applied, verified or retested",
            )
            _carry_retake_suite(result, envelope, enriched_envelope)
            return "continue"
        if protocol.repair_failed_spent and correction_path == "patch":
            # #3020: a repair step failed in a way a retry repeats (a missing scripted answer, for
            # one). It is a repair that failed, not an absent one, so the round is spent, as a
            # refused patch's is, and the next one is told the step and its error.
            logger.warning(
                "correction attempt %d spent (round s%02d): %s (%s), and a retry repeats it (#3020)",
                attempt,
                round_seq,
                REPAIR_STEP_FAILED_MARKER,
                describe_failed_steps(protocol.repair_failed_spent),
            )
            # A mixed round: another step emitted files. The round was one attempt at the failure,
            # so they are not applied either (#2664's reading of a refusal beside an emission),
            # and the entry says which.
            discarded = sorted(
                str(a.get("name")) for a in protocol.repair_artifacts if isinstance(a, dict)
            )
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {attempt}: {REPAIR_STEP_FAILED_MARKER} ("
                + describe_failed_steps(protocol.repair_failed_spent)
                + ") — nothing was applied, verified or retested, and a retry repeats it"
                + (
                    "; the files the round's other steps emitted were not applied either ("
                    + ", ".join(discarded)
                    + "): the round was one attempt at the failure"
                    if discarded
                    else ""
                ),
            )
            _carry_retake_suite(result, envelope, enriched_envelope)
            return "continue"
        if protocol.repair_failed_refundable and not protocol.emission_empty:
            # #3020: a mixed round. A step failed with no classification saying a retry repeats
            # it, and another step emitted files, which go on to verification as the round's
            # repair. The failed step is named in the log and told to the next round. The entry
            # does not open with the marker: these files may be applied, so the plan_defect rule
            # must not read the round as unapplied (``repair_not_applied_in_round``).
            logger.warning(
                "correction attempt %d (round s%02d): beside the files its other steps emitted, "
                "%s (%s); those files are verified as the round's repair (#3020)",
                attempt,
                round_seq,
                REPAIR_STEP_FAILED_MARKER,
                describe_failed_steps(protocol.repair_failed_refundable),
            )
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {attempt}: beside the files its other steps emitted, "
                f"{REPAIR_STEP_FAILED_MARKER} ("
                + describe_failed_steps(protocol.repair_failed_refundable)
                + ") — those files are verified as the round's repair, without that step's part",
            )
        if protocol.repair_dropped and correction_path == "patch":
            # #2521: every file the repair emitted was one its grant excludes, so nothing reached
            # the tree. The round is spent — it was not refunded above, since the repair emitted
            # files — and the next one is told which paths and whose grant, where a refund had it
            # re-taken unchanged and analysed as "emitted no content" (cyc_0df8d7215ef2).
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {attempt}: {REPAIR_DROPPED_MARKER} ("
                + "; ".join(
                    f"{d['path']}: outside the {d['producer_task_type']} grant, {d['reason']}"
                    for d in protocol.repair_dropped
                )
                + ") — nothing was applied, verified or retested; the fix belongs in files the "
                "repair may write, or the plan's grant is wrong",
            )
            return "continue"
        if protocol.repair_deletions and correction_path == "patch":
            # #2612 (SIP-0112 H.23): the verifier and the retest judge the workspace overlaid with
            # the repair's files, which can't hold a removal, so accepting one would store a tree
            # no verdict was about (SIP-0107 §20). Spent, as a dropped patch is, and named.
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {attempt}: {REPAIR_REMOVAL_REFUSED_MARKER} ("
                + ", ".join(protocol.repair_deletions)
                + ") — nothing was applied, verified or retested; inside the plan a repair "
                "changes files, and a removal belongs in the task's own emission",
            )
            return "continue"
        if protocol.repair_subject_dropped and correction_path == "patch":
            # #2664 (SIP-0104 §13f): the qa repair kept no assertion on its failing assertion's
            # subject, and the declarations show that field there. The round is spent, as a
            # dropped patch's is, and the next one is told the slot and the subject.
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {attempt}: {REPAIR_SUBJECT_DROPPED_MARKER} ("
                + _subject_dropped_summary(protocol.repair_subject_dropped)
                + ") — the declarations show each field present on that surface; nothing was "
                "applied, verified or retested. A repair keeps an assertion on that field, and an "
                "app that does not meet it is dev's to fix",
            )
            return "continue"
        if correction_path == "abort":
            raise _ExecutionError(
                f"Correction protocol decided to abort after {envelope.task_type} failure"
                + _what_ended_the_run(protocol, attempt, max_corrections)
            )
        elif correction_path == "rewind":
            raise _ExecutionError(
                f"Rewinding to checkpoint after {envelope.task_type} failure"
                + _what_ended_the_run(protocol, attempt, max_corrections)
            )
        elif correction_path == "patch":
            # #374/#389 (pure-behavioral): the verdict is the re-executed check,
            # never an LLM judgment (the validate_repair step was removed, #556).
            # First re-run the failed
            # task's typed acceptance criteria against the REPAIRED artifacts
            # (#389) — a pass accepts the patch outright, because re-dispatching
            # a generative task re-rolls its artifacts and discards the repair
            # (the cyc_6841d75f167c oscillation). Anything short of a verified
            # pass falls back to "continue": re-dispatch, re-enter correction
            # until max_correction_attempts exhausts (guard above) →
            # _ExecutionError → the run fails honestly instead of false-completing.
            action = await self._try_accept_patch(
                envelope,
                result,
                protocol.repair_artifacts,
                patched_result_holder,
                run_id=run_id,
                cycle=cycle,
                correction_attempts=attempt,
                round_seq=round_seq,
                enriched_envelope=enriched_envelope,
                prior_outputs=prior_outputs,
                all_artifact_refs=all_artifact_refs,
                stored_artifacts=stored_artifacts,
                completed_task_ids=completed_task_ids,
                plan_delta_refs=plan_delta_refs,
                profile=profile,
                flow_run_id=flow_run_id,
                budget_guard=budget_guard,
                interface_manifest=interface_manifest,
                repair_rejection_carry=repair_rejection_carry,
                repair_typed_checks=protocol.repair_typed_checks,
                bound_record=bound_record,
                compliance_counter=compliance_counter,
            )
            return action
        elif correction_path == "continue":
            # Governance chose to advance without repair (accept-and-move-on).
            return "break_correction"
        else:
            raise _ExecutionError(f"Unknown correction path: {correction_path}")

    async def _try_accept_patch(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        repair_artifacts: list[dict[str, Any]],
        patched_result_holder: dict[str, Any] | None,
        **kwargs: Any,
    ) -> str:
        """Delegate to the ``PatchAcceptance`` collaborator (map §4 step 2).

        Kept as a method rather than inlined at the one call site: the outcome router
        reads as ``patch → _try_accept_patch`` and every executor test enters here, so
        the delegation is the seam that made moving 511 lines out a non-event.
        """
        return await self._patch_acceptance.accept(
            envelope, result, repair_artifacts, patched_result_holder, **kwargs
        )

    def _build_bound_record_for_run(
        self, interface_manifest: Any, run_id: str, resolved_config: Any
    ) -> Any:
        """SIP-0100 2.4: build the bound scaffold record (frozen paths + bytes) for a scaffold-bound
        run, or None for unbound/legacy runs (no manifest / non-scaffoldable stack → no enforcement,
        plan §10). Best-effort: a build failure disables enforcement rather than failing the run."""

        return bound_record_or_none(interface_manifest, run_id, resolved_config)

    def _enforce_frozen_ownership(
        self,
        artifacts: list[dict],
        bound_record: Any,
        envelope: TaskEnvelope,
        *,
        stage: str | None = None,
    ) -> tuple[list[dict], list[Any]]:
        """SIP-0100 2.4: a producer must not overwrite a scaffold-frozen file. Any emitted artifact
        whose normalized path is frozen has its content RESTORED to the bound record's bytes (D2
        restoration authority — never re-derive), so the producer cannot clobber the scaffold
        (pf-26). The attempt is recorded (not silent). Non-frozen artifacts pass through unchanged.

        Restore (not response-atomic reject) is the deliberate first enforcement: the current squad
        still re-emits frozen files, so a reject would break every bind-mode build; restore is
        non-breaking and correct. The stricter reject + targeted correction is gated on fill-only
        (plan §4.6 / 3.4).

        SIP-0100 3.3: each enforcement produces a structured ``ScaffoldIntegrityEvidence`` record
        (returned alongside the artifacts). Pure — the caller emits it as an
        ``artifact.ownership_enforced`` event + structured log — so enforcement stays testable and
        3.4 can drive the compliance counter off the returned records.

        SIP-0100 3.1: a **QA** producer is additionally scoped to its own namespace. A QA emission
        of a path writable in principle but owned by another producer's slot (e.g. dev's
        ``routes.py``) is **dropped** — the owning producer's version stays; QA cannot rewrite the
        source under test to agree with its own test (the pf-26 class, one step past ``main.py``).
        QA emissions in its namespace, and undeclared paths (deliverables like ``test_report.md``),
        pass through. Non-QA producers are unaffected here (frozen-restore only)."""

        return enforce_frozen_ownership(
            artifacts, bound_record, envelope, stage=stage or STAGE_ARTIFACT_STORAGE
        )

    def _emit_scaffold_integrity_evidence(self, record: Any, envelope: TaskEnvelope) -> None:
        """SIP-0100 3.3: one enforcement event and log line (``emit_enforcement``, #1990)."""
        emit_enforcement(self._cycle_event_bus, record, envelope.cycle_id)

    def _enforce_compliance_budget(
        self,
        evidence: list[Any],
        cycle: Cycle,
        envelope: TaskEnvelope,
        compliance_counter: dict[str, int],
    ) -> None:
        """SIP-0100 3.4a — bounded contract-compliance circuit-breaker (Option A, D6).

        Counts only ``unauthorized_slot_emission`` (a producer writing another producer's slot,
        3.1). These are dropped, so they never fail the task through the convergence loop — this
        bounded counter is the only thing that stops a producer chronically overstepping its lane.
        Frozen re-emission (``frozen_path_emission``) is deliberately NOT counted: it is the
        tolerated 2.4 baseline (restored, and already bounded by ``max_correction_attempts``), so
        counting it would risk false-terminating a normal run.

        Separate from the convergence counter (D6): compliance violations don't consume the
        correction budget, but they aren't free — past ``contract_compliance_attempts`` the run
        terminates with a CONTRACT_COMPLIANCE failure (honest terminal state, not a silent green).
        (Option B — an active targeted correction that re-dispatches the producer with slot
        guidance — is deferred.)"""

        unauthorized = sum(
            1
            for e in evidence
            if e.violation_code == ContractComplianceViolation.UNAUTHORIZED_SLOT_EMISSION
        )
        if unauthorized == 0:
            return
        compliance_counter["n"] += unauthorized
        bound = cycle.resolved_config().get("contract_compliance_attempts", 3)
        if compliance_counter["n"] > bound:
            raise _ExecutionError(
                f"Contract-compliance budget ({bound}) exceeded: {compliance_counter['n']} "
                f"unauthorized cross-slot emissions across the run "
                f"(latest: task {envelope.task_id} / {envelope.task_type}) — "
                f"{FailureClassification.CONTRACT_COMPLIANCE}",
                terminal=RunTerminalDecision(
                    kind=TerminalKind.COMPLIANCE_BUDGET_EXCEEDED,
                    failure_classification=FailureClassification.CONTRACT_COMPLIANCE,
                    task_id=envelope.task_id,
                ),
            )

    @staticmethod
    def _is_phase_boundary(plan: list[TaskEnvelope], task_idx: int) -> bool:
        """True when the task at ``task_idx`` closes a role phase (SIP-0101 Slice 2).

        The last task of the plan, or a task whose successor runs under a
        different role, ends a phase — its checkpoint is the boundary a replay
        would restore from, and gets ``retain=True`` so ``max_keep`` pruning
        cannot destroy it mid-run.
        """
        if task_idx + 1 >= len(plan):
            return True
        current_role = plan[task_idx].metadata.get("role")
        next_role = plan[task_idx + 1].metadata.get("role")
        return current_role != next_role

    async def _collect_artifacts_and_checkpoint(
        self,
        result: TaskResult,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        prior_outputs: dict[str, Any],
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        completed_task_ids: list[str],
        plan_delta_refs: list[str],
        bound_record: Any = None,
        compliance_counter: dict[str, int] | None = None,
        retain_checkpoint: bool = False,
    ) -> None:
        """Collect artifacts from a successful task and save a checkpoint."""
        await self._store_accepted_artifacts(
            (result.outputs or {}).get("artifacts", []),
            result.outputs,
            envelope,
            cycle,
            run_id,
            all_artifact_refs,
            stored_artifacts,
            bound_record=bound_record,
            compliance_counter=compliance_counter,
            deletions=(result.outputs or {}).get(DELETIONS_KEY) or (),
        )

        # Chain outputs by role
        role = envelope.metadata.get("role", "unknown")
        prior_outputs[role] = {k: v for k, v in (result.outputs or {}).items() if k != "artifacts"}

        # SIP-0079: Checkpoint after successful task (RC-4)
        completed_task_ids.append(envelope.task_id)
        checkpoint_index = len(completed_task_ids)
        new_checkpoint = RunCheckpoint(
            run_id=run_id,
            checkpoint_index=checkpoint_index,
            completed_task_ids=tuple(completed_task_ids),
            prior_outputs=dict(prior_outputs),
            artifact_refs=tuple(all_artifact_refs),
            plan_delta_refs=tuple(plan_delta_refs),
            created_at=datetime.now(UTC),
        )
        await self._cycle_registry.save_checkpoint(new_checkpoint, retain=retain_checkpoint)
        self._cycle_event_bus.emit(
            EventType.CHECKPOINT_CREATED,
            entity_type="run",
            entity_id=run_id,
            context={"cycle_id": cycle.cycle_id, "run_id": run_id},
            payload={
                "checkpoint_index": checkpoint_index,
                "completed_task_id": envelope.task_id,
            },
        )

    async def _store_accepted_artifacts(
        self,
        artifacts: list[dict],
        outputs: dict[str, Any] | None,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        all_artifact_refs: list[str],
        stored_artifacts: list[tuple[str, ArtifactRef]],
        *,
        bound_record: Any = None,
        compliance_counter: dict[str, int] | None = None,
        deletions: Iterable[str] = (),
    ) -> None:
        """Store a task's artifacts as the run's accepted state (producing_task_type metadata).

        Two callers: a task that succeeded (``_collect_artifacts_and_checkpoint``), and a repair
        kept mid-loop (#1522), which stores without completing the task or
        checkpointing. ``outputs`` is what the §5.5 guard reads: a set carrying
        ``persisted_revision_id`` is a verified candidate, and enforcement may not change it.

        ``deletions`` (#2612) are the product paths the task removed, each judged by its handler
        against its view and grant. Each is recorded after the files, as a removal of that path
        under the task (``cycles.deletions``).
        """
        # SIP-0100 2.4: on a scaffold-bound run, a producer's emission of a scaffold-frozen path
        # has its content restored to the bound scaffold bytes (D2 authority) — the producer
        # cannot overwrite a frozen file (pf-26). Recorded, not silent; no-op when unbound.
        # 3.3: enforcement returns structured evidence; emit it (event + log) before storage.
        if bound_record is not None and artifacts:
            enforced, integrity_evidence = self._enforce_frozen_ownership(
                artifacts, bound_record, envelope
            )
            for record in integrity_evidence:
                self._emit_scaffold_integrity_evidence(record, envelope)
            # SIP-0107 §5.5: an accepted patch is stored as the candidate it was verified as.
            altered = storage_altered_accepted_patch(outputs, artifacts, enforced)
            if altered is not None:
                raise _ExecutionError(
                    f"artifact storage task={envelope.task_id}: ownership enforcement changed an "
                    f"accepted patch's set (before={altered[0]}, after={altered[1]}) — the stored "
                    "state would not be the verified candidate (SIP-0107 §5.5)"
                )
            artifacts = enforced
            # 3.4a: circuit-breaker — raises CONTRACT_COMPLIANCE past the bound (before storage).
            if compliance_counter is not None:
                self._enforce_compliance_budget(
                    integrity_evidence, cycle, envelope, compliance_counter
                )
        # SIP-0107 §20 on the qa re-take path (#1727): the set stored is the set the re-take
        # evaluated. A mismatch is a framework integrity failure whatever its tests said, as on
        # the patch path: a verdict about one tree cannot accept another.
        mismatch = retake_identity_mismatch(outputs, artifacts)
        if mismatch is not None:
            raise _ExecutionError(
                f"artifact storage task={envelope.task_id}: the re-take's stored set is not the "
                f"set it evaluated (evaluated={mismatch[0]}, stored={mismatch[1]}) — SIP-0107 §20"
            )
        new_refs: list[str] = []
        for art in [*artifacts, *(deletion_record(path) for path in dict.fromkeys(deletions))]:
            ref = await self._store_artifact(
                art,
                cycle,
                run_id,
                envelope,
                producing_task_type=envelope.task_type,
            )
            new_refs.append(ref.artifact_id)
            all_artifact_refs.append(ref.artifact_id)
            stored_artifacts.append((ref.artifact_id, ref))

        if new_refs:
            await self._cycle_registry.append_artifact_refs(run_id, tuple(new_refs))

    async def _store_kept_progress(
        self,
        holder: dict[str, Any],
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        state: RunState,
        *,
        interface_manifest: Any,
    ) -> TaskResult:
        """#1522: store a kept repair as accepted state; return the next round's failure.

        The next round's failure is the kept repair's own retest, the task run on the kept tree.
        The task's envelope was enriched before its first attempt, and the next round verifies
        and retests against that envelope's workspace, so the inputs derived from the stored
        artifacts are re-derived here. Without that, the next repair would be verified against
        the tree this one improved on. If the task is later re-dispatched (a retry, or a
        decision to re-run it), the same refresh is what it sees.
        The task is not completed and no checkpoint is written: it still fails until a run of
        it passes. The kept set is recorded for #994's rewind guard, as an accepted patch is,
        since a rewind re-authors from the checkpoint and cannot preserve it.
        """
        kept_outputs = holder.pop(KEPT_OUTPUTS_KEY)
        await self._store_accepted_artifacts(
            holder.pop(KEPT_ARTIFACTS_KEY),
            kept_outputs,
            envelope,
            cycle,
            run_id,
            state.produced.all_artifact_refs,
            state.produced.stored_artifacts,
            bound_record=state.ownership.bound_record,
            compliance_counter=state.ownership.compliance_counter,
            # #2612: the failed task's removals are part of the candidate kept; its retest's
            # result, which the next round starts from, carries none.
            deletions=(kept_outputs or {}).get(DELETIONS_KEY) or (),
        )
        state.correction.accepted_repair_task_ids.add(envelope.task_id)
        authored_contract, authored_manifest = state.authored
        fresh = await self._enrich_envelope(
            envelope,
            state.produced.prior_outputs,
            state.produced.all_artifact_refs,
            state.produced.stored_artifacts,
            interface_manifest=interface_manifest or authored_manifest,
            run_derived_contract=authored_contract,
        )
        for key in _STORE_DERIVED_INPUTS:
            if key in fresh.inputs:
                enriched.inputs[key] = fresh.inputs[key]
            else:
                enriched.inputs.pop(key, None)
        logger.info(
            "progress_kept task=%s kept as accepted state; the next round starts from its "
            "retest on workspace_revision_id=%s (#1522)",
            envelope.task_id,
            enriched.inputs.get("workspace_revision_id", "-"),
        )
        return holder.pop(KEPT_NEXT_FAILURE_KEY)

    # ------------------------------------------------------------------
    # Extracted helpers for execute_run
    # ------------------------------------------------------------------

    async def _prepare_cycle_for_run(
        self,
        cycle_id: str,
        run_id: str,
        forwarding_overrides: dict | None = None,
    ) -> tuple[Cycle, str]:
        """Load cycle, merge forwarding overrides, resolve PRD, materialize run root.

        Returns (cycle, run_root).
        """
        import dataclasses as _dc

        # SIP-0083: merge forwarding overrides from multi-workload orchestration
        # (threaded per-run from execute_cycle, SIP-0097 §6.6 — not executor state)
        cycle = (await self._cycle_registry.get_cycle(cycle_id)).with_overrides(
            forwarding_overrides
        )

        # Resolve PRD content — if prd_ref is an artifact ID, fetch the
        # actual content so handlers receive the PRD text, not just the ID.
        prd_content = cycle.prd_ref
        if prd_content and prd_content.startswith("art_"):
            # #3128: handlers were handed the artifact's id as the PRD's text when this failed.
            _, raw = await retrieve_recorded(
                self._artifact_vault, prd_content, what="the cycle's PRD"
            )
            prd_content = raw.decode("utf-8", errors="replace")
        if not prd_content:
            prd_content = await self._resolve_prd_from_project(cycle.project_id)
        if prd_content and prd_content != cycle.prd_ref:
            cycle = _dc.replace(cycle, prd_ref=prd_content)

        # Materialize run_root directory with seed files (PRD)
        run_root = await self._materialize_run_root(cycle, run_id)
        return cycle, run_root

    async def _init_run_observability(
        self,
        cycle_id: str,
        run_id: str,
        cycle: Cycle,
        plan: list[TaskEnvelope],
    ) -> tuple[Any, str | None]:
        """Set up LangFuse trace and Prefect flow run.

        Returns (obs_ctx, flow_run_id). Either may be None.
        """
        obs_ctx = None
        flow_run_id = None

        # LangFuse: open cycle trace keyed by shared trace_id
        trace_id = plan[0].trace_id if plan else None
        if self._llm_observability:
            obs_ctx = CorrelationContext(cycle_id=cycle_id, trace_id=trace_id)
            self._llm_observability.start_cycle_trace(obs_ctx)
            self._llm_observability.record_event(
                obs_ctx,
                StructuredEvent(
                    name="cycle.started",
                    message=f"Cycle {cycle_id} started ({len(plan)} tasks, dispatched)",
                ),
            )

        # Prefect: create flow run
        if self._workflow_tracker:
            # #2007: an open flow run with this run's name belongs to a process that died (a
            # restart, then this re-attach). Ended first, so the run shows one live flow run.

            left = await end_open_flow_runs(
                self._workflow_tracker, [flow_run_name(cycle.project_id, cycle_id, run_id)]
            )
            if left:
                logger.warning(
                    "flow_runs_left_open_ended run=%s count=%d: a previous process opened them "
                    "and died (#2007)",
                    run_id,
                    len(left),
                )
            try:
                flow_id = await self._workflow_tracker.ensure_flow()
                flow_run_id = await self._workflow_tracker.create_flow_run(
                    flow_id,
                    run_name=flow_run_name(cycle.project_id, cycle_id, run_id),
                    parameters={
                        "cycle_id": cycle_id,
                        "run_id": run_id,
                        "project_id": cycle.project_id,
                    },
                    tags=_flow_run_tags_for(cycle),
                )
                await self._workflow_tracker.set_flow_run_state(flow_run_id, RunStatus.RUNNING)
            except Exception:
                logger.warning("Prefect flow run creation failed", exc_info=True)

        return obs_ctx, flow_run_id

    async def _execute_fan_out(
        self,
        plan: list[TaskEnvelope],
        run_id: str,
        cycle: Cycle,
        flow_run_id: str | None = None,
        *,
        ledger: RunLedger | None = None,
    ) -> None:
        """Fan-out/fan-in: dispatch all tasks concurrently, await all.

        ``ledger`` is keyword-only and optional so existing callers and tests that do not
        care about evidence keep working; when supplied, every task's verification
        outputs are recorded exactly as the sequential path records them (#1148).
        """

        if await self._is_cancelled(run_id):
            raise _CancellationError(run_id)

        tasks = []
        task_run_ids: list[str | None] = []
        for envelope in plan:
            # SIP-0087: create Prefect task_run here so task_run_id is in the
            # TASK_DISPATCHED context and visible to the contextvar scope.
            task_run_id = await self._task_dispatcher.create_task_run_if_enabled(
                flow_run_id, envelope
            )
            task_run_ids.append(task_run_id)

            self._cycle_event_bus.emit(
                EventType.TASK_DISPATCHED,
                entity_type="task",
                entity_id=envelope.task_id,
                context={
                    "cycle_id": cycle.cycle_id,
                    "run_id": run_id,
                    "flow_run_id": flow_run_id or "",
                    "task_run_id": task_run_id or "",
                },
                payload={
                    "task_type": envelope.task_type,
                    "task_name": build_task_name(envelope),
                },
            )
            enriched = dataclasses.replace(
                envelope,
                inputs={**envelope.inputs, "prior_outputs": {}, "artifact_refs": []},
            )
            tasks.append(
                self._task_dispatcher.dispatch_task(
                    enriched,
                    run_id,
                    flow_run_id=flow_run_id,
                    task_run_id=task_run_id,
                )
            )

        results = await asyncio.gather(*tasks, return_exceptions=True)

        # #1148: the SIP-0096 Phase 2 slice-1 gap, closed. This path recorded NO
        # verification evidence while the sequential path recorded it at the
        # dispatch-with-retry seam, so a FAN_OUT_FAN_IN cycle produced a verdict over an
        # empty ledger. It was harmless only because no shipped profile declares
        # `required_checks` and the production profile runs sequential — which is exactly
        # why it had to close before anyone reaches for parallelism rather than after.
        all_artifact_refs: list[str] = []
        for i, result in enumerate(results):
            task_context = {
                "cycle_id": cycle.cycle_id,
                "run_id": run_id,
                "task_run_id": task_run_ids[i] or "",
            }
            if isinstance(result, Exception):
                self._cycle_event_bus.emit(
                    EventType.TASK_FAILED,
                    entity_type="task",
                    entity_id=plan[i].task_id,
                    context=task_context,
                    payload={"task_type": plan[i].task_type, "error": str(result)},
                )
                raise _ExecutionError(
                    f"Task {plan[i].task_id} raised exception: {result}",
                    # #1824: the queue refused the dispatch, a fault outside the work.
                    terminal=RunTerminalDecision(kind=TerminalKind.INFRASTRUCTURE_FAILED)
                    if isinstance(result, QueueError)
                    else None,
                )
            # #1148: recorded for every awaited result, success or failure — a failed
            # task's rows are evidence too, and the sequential path records them at the
            # same point.
            if ledger is not None:
                record_task_evidence(ledger, result, plan[i].task_id)
            if result.status == TaskResultStatus.SUCCEEDED:
                self._cycle_event_bus.emit(
                    EventType.TASK_SUCCEEDED,
                    entity_type="task",
                    entity_id=plan[i].task_id,
                    context=task_context,
                    payload=TaskResult.success_payload(plan[i].task_type, result),
                )
            else:
                self._cycle_event_bus.emit(
                    EventType.TASK_FAILED,
                    entity_type="task",
                    entity_id=plan[i].task_id,
                    context=task_context,
                    payload={"task_type": plan[i].task_type, "error": result.error or ""},
                )
            if result.status != TaskResultStatus.SUCCEEDED:
                if ledger is not None:
                    record_absent_emission(ledger, result, plan[i])
                raise _ExecutionError(f"Task {plan[i].task_id} failed: {result.error}")
            for art in (result.outputs or {}).get("artifacts", []):
                ref = await self._store_artifact(art, cycle, run_id, plan[i])
                all_artifact_refs.append(ref.artifact_id)

        if all_artifact_refs:
            await self._cycle_registry.append_artifact_refs(run_id, tuple(all_artifact_refs))

    # ------------------------------------------------------------------
    # Gate handling
    # ------------------------------------------------------------------

    def _is_gate_boundary(self, cycle: Cycle, task_type: str) -> bool:
        """Check if completed task_type triggers a gate."""
        for gate in cycle.task_flow_policy.gates:
            if task_type in gate.after_task_types:
                return True
        return False

    async def _handle_gate(
        self,
        run_id: str,
        cycle: Cycle,
        task_type: str,
        *,
        stored_artifacts: list[tuple[str, ArtifactRef]] | None = None,
        # Required since 1.8.1 (#1610): every role resolved under this call reads the
        # declared role → agent map, and a missing profile used to be postponed to dispatch
        # as a queue named after the role. `execute_run` resolves the snapshot once and
        # threads it; only test harnesses took the default.
        profile: Any,
    ) -> None:
        """Pause, poll for decision, resume or reject.

        #295 (SIP-0097 slice 6): before pausing for review, a materialized
        implementation plan naming a role the squad can't satisfy is rejected
        here — the operator is never asked to approve an unsatisfiable plan,
        and the failure lands at the gate instead of mid-implementation
        dispatch. The dispatch-time check in generate_task_plan remains the
        final net.
        """
        gate_names = [
            g.name for g in cycle.task_flow_policy.gates if task_type in g.after_task_types
        ]
        if stored_artifacts and profile is not None:
            await self._reject_unsatisfiable_plan_at_gate(
                stored_artifacts, profile, gate_names, cycle
            )
        logger.info("Run %s paused at gate(s): %s", run_id, gate_names)
        await self._cycle_registry.update_run_status(run_id, RunStatus.PAUSED)
        self._cycle_event_bus.emit(
            EventType.RUN_PAUSED,
            entity_type="run",
            entity_id=run_id,
            context={"cycle_id": cycle.cycle_id, "run_id": run_id},
            payload={"gate_names": gate_names},
        )

        poll_interval = 2.0
        while True:
            if await self._is_cancelled(run_id):
                raise _CancellationError(run_id)

            run = await self._cycle_registry.get_run(run_id)
            for gate_name in gate_names:
                for decision in run.gate_decisions:
                    if decision.gate_name == gate_name:
                        if decision.decision in APPROVING_DECISIONS:
                            await self._cycle_registry.update_run_status(run_id, RunStatus.RUNNING)
                            self._cycle_event_bus.emit(
                                EventType.RUN_RESUMED,
                                entity_type="run",
                                entity_id=run_id,
                                context={"cycle_id": cycle.cycle_id, "run_id": run_id},
                                payload={"gate_name": gate_name},
                            )
                            logger.info(
                                "Gate %r %s, resuming run %s",
                                gate_name,
                                decision.decision,
                                run_id,
                            )
                            return
                        elif decision.decision == GateDecisionValue.REJECTED:
                            raise _ExecutionError(f"Gate {gate_name!r} rejected: {decision.notes}")
                        elif decision.decision == GateDecisionValue.RETURNED_FOR_REVISION:
                            raise _ExecutionError(
                                f"Gate {gate_name!r} returned_for_revision: "
                                "returned_for_revision requires manual retry-run "
                                "creation; automatic retry-in-same-phase is not "
                                "implemented in this version."
                            )

            await asyncio.sleep(poll_interval)

    @functools.cached_property
    def _binding_holds(self) -> BindingHolds:
        """#2178: a run held on a task's binding sections, and its release. Built on first use,
        as the collaborators below are, and reading the executor late."""
        return BindingHolds(
            cycle_registry=self._cycle_registry,
            campaign_registry=self._campaign_registry,
            event_bus=self._cycle_event_bus,
            is_cancelled=lambda run_id: self._is_cancelled(run_id),
            await_box=lambda run_id, cycle_id: self._run_admission.await_box(run_id, cycle_id),
            fill=self._binding_fill,
        )

    @functools.cached_property
    def _run_provisioning(self) -> RunProvisioning:
        """#1507 step 2: what a run does before dispatch, bar admission. Built on first use, as
        ``_framing_gate_check`` is, and borrowing late (§38)."""
        return RunProvisioning(executor=lambda: self)

    @functools.cached_property
    def _run_admission(self) -> RunAdmission:
        """#1507 step 2: the run's admission and its release (§38, as above)."""
        return RunAdmission(executor=lambda: self)

    @functools.cached_property
    def _workload_gate(self) -> WorkloadGate:
        """#1507 step 3: the inter-workload gate. Built on first use, borrowing late (§38)."""
        return WorkloadGate(executor=lambda: self)

    @functools.cached_property
    def _cycle_completion(self) -> CycleCompletion:
        """#1507 step 3: the one place a cycle ends (the completion boundary)."""
        return CycleCompletion(executor=lambda: self)

    @functools.cached_property
    def _framing_gate_check(self) -> FramingGateCheck:
        """#1507 step 1: the framing gate's plan check. Built on first use rather than in
        ``__init__``, so an executor assembled without it (the unit suites' bare executors)
        gets the same collaborator. It borrows late either way (defended-bespoke-decisions §38):
        the vault and the three loaders it shares with ``execute_run`` stay here."""
        return FramingGateCheck(
            artifact_vault=lambda: self._artifact_vault,
            is_bind_mode=lambda *args, **kw: self._is_bind_mode(*args, **kw),
            load_seeded_manifest_content=lambda *args, **kw: self._load_seeded_manifest_content(
                *args, **kw
            ),
            load_contract_for_run=lambda *args, **kw: self._load_contract_for_run(*args, **kw),
            derived_profile=lambda cycle: self._derived_profile_for(cycle),
        )

    async def _judged_on_product_runner(
        self,
        result: TaskResult,
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        cycle: Any,
        run_id: str,
    ) -> TaskResult | None:
        """#2818: ``result`` judged passed on the product's runner, or ``None`` when it stands
        (``product_suite.judge_on_product_runner``). The dispatched inputs are the enriched
        envelope's, the tree the agent ran."""
        return await judge_on_product_runner(
            result,
            task_type=envelope.task_type,
            task_id=envelope.task_id,
            inputs=(enriched or envelope).inputs,
            cycle=cycle,
            run_id=run_id,
            sandbox=self._sandbox,
            projects=self._project_registry,
            repository=self._source_repository,
            read_profile=self._derived_profile_for,
        )

    async def _screen_on_head(
        self,
        result: TaskResult,
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        cycle: Any,
        run_id: str,
        state: RunState,
    ) -> TaskResult:
        """SIP-0109 §24do (#2933): an emission the qa task reported succeeded, its criterion files
        read on the campaign branch's head before it is accepted (§24cz's check, moved ahead of the
        acceptance). A pass there says the test can't tell this run's work from its absence, never
        that the head meets the criterion, so the first is refused to the suite's author: the
        emission becomes the failure the correction loop routes to ``qa.test_repair`` (the locus
        reads the head's reading), spending a repair round, and the next round is told which files
        passed on which head, as §24dh's is.

        The allowance is one refusal per task. Once it's spent, here or by §24dh refusing a repair
        of the task, the emission goes on unread, and ``_fail_if_criteria_pass_on_head`` reads it
        once it's stored. A check that doesn't apply or can't run refuses nothing (§24cz), and
        nothing here writes the record."""
        task_id = envelope.task_id
        if self._head_refusal_spent(task_id, state):
            return result
        emitted = {
            str(a.get("name")): str(a.get("content") or "")
            for a in (result.outputs or {}).get("artifacts") or ()
            if isinstance(a, dict) and a.get("name")
        }
        check = await self._read_criteria_on_head(
            envelope, enriched, cycle, run_id, state.produced.stored_artifacts, repaired=emitted
        )
        if check is None or not check.already_met:
            # The reading, or that none could be taken, for the step after the collection.
            state.correction.head_readings[task_id] = check
            return result
        state.correction.refused_on_head.add(task_id)
        attempt = int(envelope.inputs.get("prior_attempts") or 0) + 1
        _record_repair_rejection(
            state.correction.rejection_carry,
            task_id,
            refusal_entry(envelope.task_type, attempt, check),
        )
        logger.warning(
            "criterion head check %s: refused to the suite's author: %s pass on the head %s "
            "(SIP-0109 §24do)",
            task_id,
            check.passing_files(),
            check.head_commit[:12],
        )
        return refused_on_head(result, check)

    @staticmethod
    def _head_refusal_spent(task_id: str, state: RunState) -> bool:
        """Whether the task has had its one refusal for passing on the head: its emission's
        (§24do), or a repair of it (§24dh, read from the carry)."""
        return task_id in state.correction.refused_on_head or any(
            REPAIR_SUITE_PASSES_ON_HEAD_MARKER in str(e)
            for e in state.correction.rejection_carry.get(task_id) or ()
        )

    async def _fail_if_criteria_pass_on_head(
        self,
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        cycle: Any,
        run_id: str,
        state: RunState,
    ) -> None:
        """#2890 (SIP-0109 §24cz), §24do: the qa task's criterion files on the campaign branch's
        head, once its emission is stored. The screen's reading of that emission is used where it
        took one, so the head runs once. Otherwise it is read now: the allowance was spent, or the
        emission was accepted through a repair, which no screen sees.

        A reading in which nothing passed is recorded (``criterion_head_check``). A pass fails the
        run with no terminal kind: the campaign reads an ordinary failure, repairs it and counts
        it, and no record tells the next proposal the head meets the criterion (§24dh's backstop,
        now every path's). A check that doesn't apply or can't run leaves the run to proceed."""
        task_id = envelope.task_id
        if task_id in state.correction.head_readings:
            check = state.correction.head_readings.pop(task_id)
        else:
            check = await self._read_criteria_on_head(
                envelope, enriched, cycle, run_id, state.produced.stored_artifacts
            )
        if check is None:
            return
        if not check.already_met:
            await store_head_check(cycle, run_id, check, self._artifact_vault)
            return
        passing = ", ".join(check.already_met)
        head = check.head_commit[:12]
        if self._head_refusal_spent(task_id, state):
            raise _ExecutionError(
                f"{passing}: after the suite was refused for passing on the head, it still passes "
                f"on {head}, so it can't tell this run's work from its absence, and nothing shows "
                "the head meets it (SIP-0109 §24dh, §24do)"
            )
        raise _ExecutionError(
            f"{passing}: the suite, accepted through a repair the head check didn't read, passes "
            f"on the campaign branch's head {head} without this run's work, so it can't tell the "
            "work from its absence, and nothing shows the head meets it (SIP-0109 §24do)"
        )

    async def _read_repaired_suite_on_head(
        self,
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        cycle: Any,
        run_id: str,
        stored_artifacts: list[tuple[str, ArtifactRef]],
        repaired: Mapping[str, str],
    ) -> Any:
        """#2933 (SIP-0109 §24dh): a repair's criterion files on the head, before it's accepted."""
        return await self._read_criteria_on_head(
            envelope, enriched, cycle, run_id, stored_artifacts, repaired=repaired
        )

    async def _read_criteria_on_head(
        self,
        envelope: TaskEnvelope,
        enriched: TaskEnvelope,
        cycle: Any,
        run_id: str,
        stored_artifacts: list[tuple[str, ArtifactRef]],
        *,
        repaired: Mapping[str, str] | None = None,
    ) -> Any:
        return await check_criteria_on_head(
            task_type=envelope.task_type,
            task_id=envelope.task_id,
            inputs=enriched.inputs,
            cycle=cycle,
            run_id=run_id,
            stored_artifacts=stored_artifacts,
            vault=self._artifact_vault,
            sandbox=self._sandbox,
            projects=self._project_registry,
            repository=self._source_repository,
            read_profile=self._derived_profile_for,
            repaired=repaired,
        )

    async def _judge_scenario_baselines(
        self, cycle: Cycle, run_id: str, plan: list[TaskEnvelope]
    ) -> None:
        """#3044 2b: the baseline step (``scenario_baseline``). Ends the run when a scenario is
        refused on the baseline or can't be read there; returns for a plan that plays none."""
        criteria = scenario_criteria_of(plan)
        if not criteria:
            return
        # #3160: a run cancelled while it was preparing asks no provider for anything. The task
        # loop reads the run's status before each task, and this step comes before the loop.
        if await self._is_cancelled(run_id):
            raise _CancellationError(run_id)
        try:
            judgements = await judge_scenario_baselines(
                cycle,
                run_id,
                criteria,
                vault=self._artifact_vault,
                remote_execution=self._remote_execution,
                repository=self._source_repository,
                registry=self._project_registry,
                read_profile=self._derived_profile_for,
            )
        except (ValueError, SourceUnavailable) as e:
            raise _ExecutionError(
                f"the scenarios {', '.join(criteria)} can't be read on the accepted baseline: {e}",
                terminal=RunTerminalDecision(kind=TerminalKind.INFRASTRUCTURE_FAILED),
            ) from e
        for judgement in judgements:
            logger.info(
                "scenario_baseline_read cycle=%s criterion=%s verdict=%s: %s",
                cycle.cycle_id, judgement.criterion_id, judgement.verdict.value, judgement.why,
            )  # fmt: skip
        ending = baseline_ending(judgements)
        if ending is not None:
            raise ending

    async def _derived_profile_for(self, cycle: Any) -> Any:
        """SIP-0112 H.4: the derived profile recorded at the source a cycle pinned, or ``None``
        for a cycle with no source, a registry that can't say, or a capture with no profile."""
        context = getattr(cycle, "source_context", None)
        if not isinstance(context, ProjectSourceContext) or self._project_registry is None:
            return None

        try:
            return await self._project_registry.get_derived_profile(
                context.project_id,
                at=(
                    context.development_baseline_commit,
                    context.development_configuration_revision,
                ),
            )
        except DerivedProfileNotFoundError:
            return None

    async def _reject_invalid_plan_before_workload_gate(
        self,
        run: Any,
        cycle: Cycle,
        gate_name: str,
    ) -> list[str]:
        """#464: the inter-workload gate's plan check — returns its errors, never raises (#473).

        #1507 step 1: the check lives in ``FramingGateCheck``; this delegate keeps the call site
        and the separate-nets ownership (#663 D5, defended-bespoke-decisions §48) where both nets
        are pinned by ``tests/unit/cycles/test_plan_gate_seams.py``.
        """
        return await self._framing_gate_check.reject_invalid_plan_before_workload_gate(
            run, cycle, gate_name
        )

    async def _load_seeded_manifest_content(self, cycle: Cycle) -> str | None:
        """Raw content of an operator-seeded interface manifest, or ``None`` (#496).

        Searches ``execution_overrides.plan_artifact_refs`` — the exact rail
        ``_load_interface_manifest_for_run`` reads at the implementation run — so the
        manifest the gate hash-checks against the contract is the same one the
        skeleton will expand from. Unreadable refs are skipped, not fatal: an absent
        seeded manifest is reported by the caller as the #494/#496 rejection.

        The selection rule itself lives in ``cycles.contract_derivation`` (#779) so the
        create path, which derives a contract from this same artifact, cannot disagree
        with the executor about which ref is the manifest. The executor's read fails closed
        (#3128): a seeded ref the vault can't return raises, where the create path's reads it
        as absent and rejects."""

        return await load_recorded_manifest_content(
            self._artifact_vault, cycle.execution_overrides.get("plan_artifact_refs")
        )

    async def _seeded_manifest_for_authoring(self, cycle: Cycle) -> Any:
        """The seeded manifest parsed, for describing the frozen surface to a proposer.

        Distinct from ``_load_interface_manifest_for_run`` on purpose: that one refuses
        framing runs (#496) because a framing run must not expand or carry skeleton
        files, and framing is precisely when the plan is authored. Nothing is
        materialized here — the manifest is read only to render an index of what the
        frozen files declare into the authoring prompt (pf-42).

        Returns ``InterfaceManifest`` or ``None``; unreadable/unparseable is not fatal,
        the prompt simply falls back to today's shape.
        """

        content = await self._load_seeded_manifest_content(cycle)
        if content is None:
            return None
        try:
            return InterfaceManifest.from_yaml(content)
        except Exception:
            logger.warning("seeded interface manifest did not parse; frozen surface omitted")
            return None

    _validate_interface_manifest = staticmethod(FramingGateCheck._validate_interface_manifest)

    async def _reject_unsatisfiable_plan_at_gate(
        self,
        stored_artifacts: list[tuple[str, ArtifactRef]],
        profile: Any,
        gate_names: list[str],
        cycle: Cycle,
    ) -> None:
        """#295: fail fast when the materialized plan can't be satisfied.

        Looks for the run's authored ``implementation_plan.yaml`` /
        ``control_implementation_plan`` artifact (same detection as
        ``_load_plan_for_run``) and validates its roles against the squad
        profile. Keyed on plan presence, not the gate's name, so it holds
        across the ``progress_plan_review`` / ``plan-review`` naming variants.
        An absent or unreadable plan defers to the dispatch-time net —
        this check only ever *adds* an earlier rejection, never a pass.

        OWNERSHIP (#663 D5): this seam and
        ``_reject_invalid_plan_before_workload_gate`` are deliberately SEPARATE
        nets with different error channels — they are plan VALIDATION, not
        context assembly, and merging them would conflate #473's
        returns-vs-raises semantics. This one owns in-run dispatch admission:
        errors RAISE ``_ExecutionError`` and the run fails at the gate. The
        other owns the inter-workload promotion decision (returns errors for a
        recorded system REJECTED + free framing re-roll — the path
        multi-workload cycles actually traverse). A new plan-validation rule
        must pick its net by WHERE the reject must land — landing a rule on
        only one seam when both apply is the #718/#719 scar. Both call sites
        are pinned by ``tests/unit/cycles/test_plan_gate_seams.py``.
        """
        if not cycle.resolved_config().get("implementation_plan", False):
            return

        plan = None
        for artifact_id, ref in stored_artifacts:
            if ref.filename == "implementation_plan.yaml" or (
                hasattr(ref, "artifact_type") and ref.artifact_type == "control_implementation_plan"
            ):
                # #3128: a plan the vault can't return is never a gate passed unread.
                _, content_bytes = await retrieve_recorded(
                    self._artifact_vault, artifact_id, what="the run's implementation plan"
                )
                try:
                    plan = ImplementationPlan.from_yaml(content_bytes.decode(errors="replace"))
                except Exception:
                    logger.warning(
                        "Plan artifact %s doesn't parse at gate(s) %s — deferring to the "
                        "dispatch-time validation net",
                        artifact_id,
                        gate_names,
                        exc_info=True,
                    )
                    return
                break
        if plan is None:
            return

        # SIP-0108 §4.1: which validators refused, named where each is called (the
        # inter-workload net's #809 classifier), so the run's terminal decision carries values.
        classifier = RejectionClassifier()
        errors = classifier.collect(
            "validate_against_profile", plan.validate_against_profile(profile)
        )
        # #464: criteria-scope validation rides the same fail-fast seam — a
        # style-lottery regex costs seconds at the gate, not an hour of
        # correction budget mid-implementation.
        errors += classifier.collect("validate_criteria_scope", plan.validate_criteria_scope())
        # #426: same seam again — a builder task without a build_profile is
        # refused by generate_task_plan anyway, but only after the gate
        # approved the plan and the implementation run was admitted.
        errors += classifier.collect(
            "validate_build_config", plan.validate_build_config(cycle.resolved_config())
        )
        # SIP-0116 §9: a task outside the base set is a contract the cycle's requirements
        # name, supplied by its routed agent. Both seams, per the #718/#719 rule.
        errors += classifier.collect(
            "validate_against_offered", plan.validate_against_offered(cycle.skillset_record)
        )
        # SIP-0117 R4.4: an operation task authors nothing. Both seams.
        errors += classifier.collect("validate_operation_tasks", plan.validate_operation_tasks())
        # Roll 15: builder floor coverage — both seams per the #718/#719 rule.
        errors += classifier.collect(
            "validate_builder_floor", plan.validate_builder_floor(cycle.resolved_config())
        )
        # #715: qa.test artifacts that required tests_pass can never judge.
        errors += classifier.collect(
            "validate_check_applicability",
            plan.validate_check_applicability(cycle.resolved_config()),
        )
        errors += classifier.collect(
            "validate_qa_suite_namespace",
            plan.validate_qa_suite_namespace(cycle.resolved_config()),
        )
        # #1912: a qa.test task that declares no suite fails whatever it returns.
        errors += classifier.collect(
            "validate_qa_tasks_author_a_suite", plan.validate_qa_tasks_author_a_suite()
        )
        # SIP-0112 H.4 (H.8): as at the promotion seam, no task writes where a blocking gap stops
        # the work.
        derived = await self._derived_profile_for(cycle)
        errors += classifier.collect("validate_blocking_gaps", plan.validate_blocking_gaps(derived))
        # SIP-0112 H.35 (#3155): nor a path the product's owner reserves from a cycle's change.
        errors += classifier.collect(
            "validate_reserved_paths", plan.validate_reserved_paths(derived)
        )
        # SIP-0112 H.4 point 3 (#3182): nor names a qa.test file no runner of the product collects.
        errors += classifier.collect(
            "validate_qa_suite_collected", plan.validate_qa_suite_collected(derived)
        )
        if errors:
            raise _ExecutionError(
                f"Plan rejected at gate(s) {gate_names}: the materialized implementation "
                f"plan fails gate validation against squad profile {profile.profile_id!r} — "
                + "; ".join(errors)
                + ". Fix the plan: roles must exist in the profile, regex criteria "
                "may only target document artifacts, and builder tasks need a "
                "configured build_profile.",
                terminal=RunTerminalDecision(
                    kind=TerminalKind.PLAN_GATE_REFUSED,
                    refused_validators=tuple(sorted(classifier.classes)),
                ),
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _record_authoring_envelope(self, run_id: str, envelope: dict[str, Any]) -> None:
        """Record one authoring seam's replay envelope through the cycle registry (SIP-0110
        §0.11). The dispatcher calls it as each reply arrives and logs a failure."""
        if self._cycle_registry is None:
            raise RuntimeError("no cycle registry to record the authoring envelope in")
        await self._cycle_registry.record_authoring_envelope(run_id, envelope)

    async def _is_cancelled(self, run_id: str) -> bool:
        """Check local fast-path set AND registry state."""
        if run_id in self._cancelled:
            return True
        run = await self._cycle_registry.get_run(run_id)
        if run.status == RunStatus.CANCELLED.value:
            self._cancelled.add(run_id)
            return True
        return False

    async def _store_artifact(
        self,
        art_dict: dict[str, Any],
        cycle: Cycle,
        run_id: str,
        envelope: TaskEnvelope,
        producing_task_type: str | None = None,
        emission_status: str | None = None,
        attempt: int | None = None,
    ) -> ArtifactRef:
        """Store a task output artifact in the vault.

        ``attempt`` (#1436) is the 1-based attempt of the task that produced this
        artifact — stamped by the banking seam so two failed attempts of one task are
        never read as one attempt that banked two files (the ``task_id`` alone cannot
        tell them apart, and a timestamp cluster is a heuristic in an evidence
        instrument).

        ``emission_status`` (#971) marks a banked emission (``EmissionStatus``): one that did
        NOT pass, or one the qa image handed to the product's runner (#2949). It is
        provenance, not a type: ``producing_task_type`` stays truthful, because a
        failed ``qa.test`` emission really was produced by ``qa.test`` and every
        post-hoc reader — triage, the analyzer audit, the replay harness — wants to
        know that. What the marker buys is exclusion: a failed emission must never
        reach a workspace view or the assembled deliverable, and the readers that
        enforce that (``_resolve_artifact_contents`` here, ``_pull_run_artifacts`` in
        the audit script) key on this one field.

        ``task_id``, ``role`` and ``producing_task_type`` name the task whose output this is:
        the slot the workspace, the delivered tree and the audits read. A repair's accepted
        bytes are stored under the task they repaired, and the repairing step can be another
        role's (a dev repair of a qa failure). Relabelling the slot would drop the file, since
        those readers leave a repair type's candidates out. So the step that wrote the bytes
        is named beside it, as ``written_by_*``, whenever it is not the envelope's task (#2206).
        """

        content = art_dict.get("content", "").encode("utf-8")
        metadata: dict[str, Any] = {
            "task_id": envelope.task_id,
            "role": envelope.metadata.get("role"),
        }
        if producing_task_type:
            metadata["producing_task_type"] = producing_task_type
        writer = named_producer(art_dict)
        if writer is not None and writer.task_id != envelope.task_id:
            metadata["written_by_task_id"] = writer.task_id
            metadata["written_by_task_type"] = writer.task_type
            metadata["written_by_role"] = writer.role
        if emission_status:
            # A plain string on the record: the vocabulary is the core's (``EmissionStatus``).
            metadata["emission_status"] = str(emission_status)
        if attempt is not None:
            metadata["attempt"] = attempt
        ref = ArtifactRef(
            artifact_id=f"art_{uuid4().hex[:12]}",
            project_id=cycle.project_id,
            artifact_type=art_dict.get("type", "document"),
            filename=art_dict["name"],
            content_hash=sha256(content).hexdigest(),
            size_bytes=len(content),
            media_type=art_dict.get("media_type", "text/markdown"),
            created_at=datetime.now(UTC),
            cycle_id=cycle.cycle_id,
            run_id=run_id,
            metadata=metadata,
        )
        return await self._artifact_vault.store(ref, content)

    async def _admit_failed_emission(
        self,
        result: Any,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        all_artifact_refs: list[str],
        *,
        bound_record: Any = None,
        compliance_counter: dict[str, int] | None = None,
        read_hand_off: Callable[[Any], Awaitable[EmissionStatus]] | None = None,
    ) -> Any:
        """Authorize a failed attempt's emission, bank what survives, return it (#1323).

        ``read_hand_off`` (#2949) reads the authorized result before it is banked and returns
        what the bank marks it. It is the router's reading on the product's runner, so a suite
        the qa image handed to that runner, which passed it, is banked handed off, never failed.
        An emission that wrote where it may not is banked failed whatever the runner read.

        The failed result is used twice downstream: ``_try_accept_patch`` overlays the
        repair on ITS artifacts to build the tree the verifier sees, and
        ``_store_failed_emission`` banks them for triage. Neither applied the producer's
        write grants, while the success path (``_collect_artifacts_and_checkpoint``) does.
        So a builder that failed *because of* a net-new source file it may not author had
        that file admitted into the overlay, the repair that fixed it verified against
        that overlay and passed, and the fix was then dropped at storage as unauthorized —
        1.7.2 React roll 1, ``docker/serve.py`` (#1323). Enforcement at the point of
        creation, with the same grants and the same evidence record, ``stage`` named.

        Returns the result the caller must hold: the same object when nothing was
        dropped, otherwise a copy whose artifacts are the authorized set.
        """
        artifacts = (getattr(result, "outputs", None) or {}).get("artifacts") or []
        dropped: list[Any] = []
        if (
            bound_record is not None
            and artifacts
            and getattr(result, "status", None) != TaskResultStatus.SUCCEEDED
        ):
            enforced, dropped = self._enforce_frozen_ownership(
                artifacts, bound_record, envelope, stage=STAGE_FAILED_EMISSION
            )
            for record in dropped:
                self._emit_scaffold_integrity_evidence(record, envelope)
            if dropped:
                logger.warning(
                    "failed-emission authorization task=%s: %d path(s) dropped, %d retained "
                    "— %s (#1323)",
                    envelope.task_id,
                    len(dropped),
                    len(enforced),
                    ", ".join(str(r.normalized_path) for r in dropped),
                )
                result = dataclasses.replace(
                    result, outputs={**(result.outputs or {}), "artifacts": enforced}
                )
        status = EmissionStatus.FAILED
        try:
            if read_hand_off is not None:
                read = await read_hand_off(result)
                status = EmissionStatus.FAILED if dropped else read
        finally:
            # The bank runs whatever the reading did: evidence never waits on it.
            await self._store_failed_emission(
                result, envelope, cycle, run_id, all_artifact_refs, emission_status=status
            )
        if dropped and compliance_counter is not None:
            # After the bank, so the budget's terminal failure never costs the evidence.
            self._enforce_compliance_budget(dropped, cycle, envelope, compliance_counter)
        return result

    async def _store_failed_emission(
        self,
        result: Any,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        all_artifact_refs: list[str],
        *,
        emission_status: EmissionStatus = EmissionStatus.FAILED,
    ) -> None:
        """Bank a failed attempt's emission so the failure can be READ afterwards (#971).

        Before this, a task that failed lost everything it emitted: the sequential
        path raises or ``continue``s before ``_collect_artifacts_and_checkpoint``, so
        the only surviving copy of a file was whatever a later repair produced. The
        artifact that CAUSED a failure was the one artifact guaranteed absent — and
        13 of the 17 rejected implementation runs in the 08-14→08-23 census are
        unreadable for exactly this reason.

        **Triage only.** The emission is recorded and never used: marked with its
        ``emission_status`` (``failed``, or ``handed_off`` for a suite the product's runner
        passed, #2949), kept out of the run's ``stored_artifacts``
        list, and filtered unconditionally by ``_resolve_artifact_contents``. Two
        independent guarantees, because the failure mode is feeding known-bad bytes
        to the next task or into the assembled deliverable. ``audit_delivered_app``
        carries the third — it reads the vault directly, latest-per-filename, and
        would otherwise audit a failed emission whenever nothing re-emits that file.

        Best-effort by construction: banking evidence must never alter the control
        flow of the failure it is recording. #1017 made the same call for the failed
        retest's ``test_report``.
        """
        if getattr(result, "status", None) == TaskResultStatus.SUCCEEDED:
            return
        artifacts = (getattr(result, "outputs", None) or {}).get("artifacts") or []
        if not artifacts:
            return
        # #1436: the attempt this emission belongs to. ``prior_attempts`` is #1304's stamp —
        # every handled outcome increments it AFTER the bank runs (``_route_outcome`` admits
        # and banks, then ``_handle_task_outcome`` stamps) — so at banking time it counts the
        # attempts already handled and this one is the next. Read off the envelope rather
        # than re-derived from timestamps or artifact counts: round 2 of the 1.7.4 line had
        # three artifacts 42 ms apart that were one emission and two artifacts 6.3 s apart
        # that were two attempts, and no clustering rule tells those apart on a slow write.
        attempt = int((getattr(envelope, "inputs", None) or {}).get("prior_attempts") or 0) + 1
        new_refs: list[str] = []
        try:
            for art in artifacts:
                ref = await self._store_artifact(
                    art,
                    cycle,
                    run_id,
                    envelope,
                    producing_task_type=envelope.task_type,
                    emission_status=emission_status,
                    attempt=attempt,
                )
                new_refs.append(ref.artifact_id)
            if new_refs:
                all_artifact_refs.extend(new_refs)
                await self._cycle_registry.append_artifact_refs(run_id, tuple(new_refs))
        except Exception:
            logger.warning(
                "Failed-emission capture did not complete for task %s",
                envelope.task_id,
                exc_info=True,
            )

    async def _materialize_run_root(self, cycle: Cycle, run_id: str) -> str:
        """Create a run_root directory and write seed files (e.g. PRD).

        Returns the absolute path to the run_root directory.
        """
        import tempfile
        from pathlib import Path

        base_dir = os.environ.get("SQUADOPS_RUN_ROOT")
        if base_dir:
            run_root = Path(base_dir) / run_id
        else:
            run_root = Path(tempfile.gettempdir()) / "squadops" / "runs" / run_id
        run_root.mkdir(parents=True, exist_ok=True)

        # Write PRD to disk if available
        prd_ref = cycle.prd_ref
        if prd_ref:
            prd_path = run_root / "prd.md"
            if prd_ref.startswith("art_"):
                # Artifact ID — fetch content from vault. #3128: a failure ends the run by
                # name, never a run root without its PRD (or with the id written as its text).
                _, content = await retrieve_recorded(
                    self._artifact_vault, prd_ref, what="the cycle's PRD"
                )
                prd_path.write_bytes(content)
                logger.info("Materialized PRD %s to %s", prd_ref, prd_path)
            else:
                # Inline PRD content
                prd_path.write_text(prd_ref, encoding="utf-8")
                logger.info("Wrote inline PRD to %s", prd_path)

        return str(run_root)

    async def _resolve_prd_from_project(self, project_id: str) -> str | None:
        """Load PRD content from project's prd_path if configured."""
        if not self._project_registry:
            return None
        try:
            from pathlib import Path

            project = await self._project_registry.get_project(project_id)
            if not project.prd_path:
                return None
            prd_file = Path(project.prd_path)
            if not prd_file.exists():
                logger.warning("PRD file not found: %s", prd_file)
                return None
            return prd_file.read_text(encoding="utf-8")
        except Exception:
            logger.warning("Failed to resolve PRD for project %s", project_id, exc_info=True)
            return None

    async def _safe_transition(
        self, run_id: str, status: RunStatus, *, failure_reason: str | None = None
    ) -> None:
        """Attempt status transition, logging but not raising on failure.

        #1701: a run already in ``status`` is left as it is. The cancel route marks the run
        cancelled before the executor's own cancellation path ends it, and the registry refuses
        the same-state write — which logged "Failed to transition" on every API cancel, a
        warning that meant nothing on the path where #1699's real one was. An unreadable status
        falls through to the write, as before.
        """
        try:
            current = (await self._cycle_registry.get_run(run_id)).status
        except Exception:
            current = None
        if isinstance(current, str) and current == status:
            logger.debug("Run %s is already %s; no transition needed", run_id, status.value)
            return
        try:
            await self._cycle_registry.update_run_status(
                run_id, status, failure_reason=failure_reason
            )
        except Exception:
            logger.warning(
                "Failed to transition run %s to %s",
                run_id,
                status.value,
                exc_info=True,
            )
