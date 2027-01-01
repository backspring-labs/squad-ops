"""Static task plan generator for cycle execution pipeline.

Produces a deterministic task sequence for the standard squad roles
using pinned task_type values from SIP-0066 §5.4, with optional
build steps from SIP-Enhanced-Agent-Build-Capabilities and builder-aware
routing from SIP-0071.

Workload-type branching (SIP-0078): when ``run.workload_type`` is set,
the generator selects task steps based on workload type instead of
the legacy ``plan_tasks``/``build_tasks`` flags.

Part of SIP-0066 Phase 4 + build capabilities extension + SIP-0071 + SIP-0078.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from squadops.capabilities import skillsets
from squadops.capabilities.assembly_notes import RETIRED_HANDOFF_DOCUMENT
from squadops.capabilities.context_assembly import get_context_contract
from squadops.capabilities.handlers.build_profiles import (
    ROUTING_BUILDER_PRESENT,
    ROUTING_FALLBACK_NO_BUILDER,
)
from squadops.capabilities.operation_supply import OperationSupplyError, scenario_operation
from squadops.capabilities.reasoning_policy import REASONING_OVERRIDE_KEY
from squadops.cycles import pulse_verification
from squadops.cycles.acceptance_check_spec import (
    CHECK_ASSERTION_KINDS,
    CHECK_CLIENT_MOCK_SURFACE,
    CHECK_CONTRACT_ASSERTIONS,
    CHECK_DOM_ANCHOR_QUERIES,
    CHECK_FILL_SLOT_SIGNATURE,
    CHECK_HARNESS_BOUNDARY,
    CHECK_PAGE_LINKS,
    CHECK_SPECS,
    derived_check_names,
    is_check_applicable,
    parse_method_path,
)
from squadops.cycles.agent_config import resolve_agent_config, served_roles, serves_role
from squadops.cycles.bound_scaffold_record import _normalize
from squadops.cycles.failure_evidence import FailureLocus
from squadops.cycles.fill_slot_integrity import declared_route_signatures
from squadops.cycles.implementation_plan import (
    ImplementationPlan,
    TypedCheck,
    planner_build_task_types,
    resolve_contract_refs,
)
from squadops.cycles.manifest_authoring import (
    AUTHOR_MANIFEST_ROLE,
    AUTHOR_MANIFEST_TASK_TYPE,
    authors_interface_manifest,
)
from squadops.cycles.models import (
    REQUIRED_PLAN_ROLES,
    VALID_PLAN_AUTHORING_CONTRIBUTORS,
    WORKLOAD_REQUIRED_ROLES,
    Cycle,
    CycleError,
    Run,
    SquadProfile,
    WorkloadType,
)
from squadops.cycles.page_links import declared_page_paths
from squadops.cycles.profile_utils import validate_reasoning_override
from squadops.cycles.proposed_role_tasks import role_to_id
from squadops.remote_execution.scenario import canonical_text, scenario_digest
from squadops.stacks.app_invocation import JS_SUITE_SUFFIXES
from squadops.stacks.response_shape import declared_field_kinds
from squadops.stacks.scaffold import (
    InterfaceManifest,
    client_surface_for,
    client_surface_instructions,
    expand,
    fill_slot_paths,
    frozen_surface_index_lines,
    harness_entry_modules,
    is_qa_test_path_for_stack,
    is_scaffoldable_stack,
    names_entry_module,
    root_persisted_entities,
    scaffold_stack_for,
    testid_surface_instructions,
    verification_scaffold_for,
)
from squadops.stacks.verification_scaffold_emission import (
    emit_verification_scaffold,
    slot_element_kinds,
    slot_subject_surfaces,
)
from squadops.tasks.models import TaskEnvelope
from squadops.tasks.task_types import (
    TaskType,
    authors_qa_suite,
    authors_source,
    fails_without_correction,
    runs_an_operation,
)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from squadops.cycles.verification_contract import VerificationContract

# Pinned task_type → role mapping (SIP-0066 §5.4)
CYCLE_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.STRATEGY_ANALYZE_PRD, "strat"),
    (TaskType.DEVELOPMENT_DESIGN, "dev"),
    (TaskType.QA_VALIDATE, "qa"),
    (TaskType.DATA_REPORT, "data"),
    (TaskType.GOVERNANCE_REVIEW, "lead"),
]

# Build task steps (SIP-Enhanced-Agent-Build-Capabilities)
BUILD_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.DEVELOPMENT_DEVELOP, "dev"),
    (TaskType.QA_TEST, "qa"),
]

# Builder-aware build steps (SIP-0071)
BUILDER_ASSEMBLY_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.DEVELOPMENT_DEVELOP, "dev"),
    (TaskType.BUILDER_ASSEMBLE, "builder"),
    (TaskType.QA_TEST, "qa"),
]

# Framing task steps — pre-SIP-0093 backbone. The four upstream framing
# tasks (data → strategy → dev → qa) are stable. The post-framing tail
# changes after SIP-0093 PR 93.3 cutover: brief → proposers → merger →
# review_plan. The full sequence is built by ``build_planning_steps``
# below, which threads in the proposer steps per ``plan_authoring_contributors``.
PLANNING_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.DATA_RESEARCH_CONTEXT, "data"),
    (TaskType.STRATEGY_FRAME_OBJECTIVE, "strat"),
    (TaskType.DEVELOPMENT_DESIGN_PLAN, "dev"),
    (TaskType.QA_DEFINE_TEST_STRATEGY, "qa"),
    (TaskType.GOVERNANCE_PREPARE_PLAN_AUTHORING_BRIEF, "lead"),
    (TaskType.GOVERNANCE_MERGE_PLAN, "lead"),
    (TaskType.GOVERNANCE_REVIEW_PLAN, "lead"),
]


# Per SIP-0093 §5.3: role → (task_type, role_id) mapping for the proposer
# steps the framing sequence inserts between brief and merger when that
# role is in ``plan_authoring_contributors``. The role-id column is derived
# from ``proposed_role_tasks.role_to_id`` so it can't drift from the merger's
# dependency-key normalization (issue #189).
_PLAN_AUTHORING_PROPOSER_STEPS: dict[str, tuple[str, str]] = {
    "development": (TaskType.DEVELOPMENT_PROPOSE_PLAN_TASKS, role_to_id("development")),
    "qa": (TaskType.QA_PROPOSE_PLAN_TASKS, role_to_id("qa")),
    "strategy": (TaskType.STRATEGY_PROPOSE_PLAN_GUIDANCE, role_to_id("strategy")),
}


# Rev 1 contributor vocabulary. ``build`` is reserved for Rev 2 (SIP-0093
# §5.12 — builder-role proposer). Reject early so a typo or premature
# config doesn't silently drop a proposer.
def build_planning_steps(
    plan_authoring_contributors: list[str] | None,
    authors_manifest: bool = False,
    increment: bool = False,
) -> list[tuple[str, str]]:
    """Return the framing task sequence per SIP-0093 PR 93.3 cutover.

    The sequence is:
    1. Framing tail (data → strategy → dev → qa) — always.
    2. ``development.author_manifest`` — authored mode only (SIP-0103 §3.1).
    3. ``governance.prepare_plan_authoring_brief`` — always.
    4. Proposer steps for each role in ``plan_authoring_contributors``,
       in canonical order (development, qa, strategy). Sequential per
       Rev 1 (parallel fan-out deferred — see plan-doc amendment).
    5. ``governance.merge_plan`` — always.
    6. ``governance.review_plan`` (sign-off only) — always.

    Empty contributors list → no proposer steps; the merger runs in
    sole-author mode (``no_contributors_configured``).

    ``authors_manifest`` inserts the authoring stage after dev's technical
    design and BEFORE qa's test strategy (#791): dev is best-informed there,
    and qa then writes its strategy against the interface it will be held to
    — §5a's "QA reviews for verifiability" obtained without adding a second
    judgment gate over proofs M3 already makes mechanically.

    ``increment`` (SIP-0109 §7.3) skips research and objective framing: the approved change
    request is the framed objective. An increment authors no manifest either — its manifest is
    the accepted one plus the approved typed delta — so the two together are refused.

    Raises:
        CycleError: if any contributor in the list isn't in
            ``VALID_PLAN_AUTHORING_CONTRIBUTORS``. Rejecting at sequence-
            build time fails the cycle early rather than running a partial
            pipeline that drops the misconfigured proposer.
    """
    contributors = list(plan_authoring_contributors or [])
    unknown = set(contributors) - VALID_PLAN_AUTHORING_CONTRIBUTORS
    if unknown:
        raise CycleError(
            "plan_authoring_contributors contains unsupported roles: "
            f"{sorted(unknown)}. Rev 1 supports "
            f"{sorted(VALID_PLAN_AUTHORING_CONTRIBUTORS)}."
        )

    if increment and authors_manifest:
        raise CycleError(
            "an increment's framing authors no manifest: it binds to the accepted manifest "
            "plus the approved delta (SIP-0109 §7.3)"
        )
    steps: list[tuple[str, str]] = []
    if not increment:
        steps.extend(
            [
                (TaskType.DATA_RESEARCH_CONTEXT, "data"),
                (TaskType.STRATEGY_FRAME_OBJECTIVE, "strat"),
            ]
        )
    steps.append((TaskType.DEVELOPMENT_DESIGN_PLAN, "dev"))
    if authors_manifest:
        steps.append((AUTHOR_MANIFEST_TASK_TYPE, AUTHOR_MANIFEST_ROLE))
    steps.extend(
        [
            (TaskType.QA_DEFINE_TEST_STRATEGY, "qa"),
            (TaskType.GOVERNANCE_PREPARE_PLAN_AUTHORING_BRIEF, "lead"),
        ]
    )
    # Canonical order: development first (largest contribution surface),
    # then qa (gap-catching pen), then strategy (overlay).
    for role in ("development", "qa", "strategy"):
        if role in contributors:
            steps.append(_PLAN_AUTHORING_PROPOSER_STEPS[role])
    steps.extend(
        [
            (TaskType.GOVERNANCE_MERGE_PLAN, "lead"),
            (TaskType.GOVERNANCE_REVIEW_PLAN, "lead"),
        ]
    )
    return steps


# Refinement task steps (SIP-0078 §5.10)
REFINEMENT_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.GOVERNANCE_INCORPORATE_FEEDBACK, "lead"),
    (TaskType.QA_VALIDATE_REFINEMENT, "qa"),
]

# Implementation task steps (SIP-0079 §7.2): contract + build steps
IMPLEMENTATION_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.GOVERNANCE_DEFINE_DONE, "lead"),
    (TaskType.DEVELOPMENT_DEVELOP, "dev"),
    (TaskType.QA_TEST, "qa"),
]

# Correction protocol task steps (SIP-0079 §7.7), declared by the request profile since
# 1.8.1 (SIP-0108 §10i item 3) the way the task plan already is. One table, keyed by the name
# a profile declares — never a second list in code, and never an if/elif on a profile name.
#
# ``repair`` is declarable but is not an agent step here: it is the patch path's own dispatch
# (``correction_repair``), and a protocol that cannot repair is not a correction protocol, so
# it is required rather than optional.
CORRECTION_STEP_REPAIR = "repair"
CORRECTION_STEP_TASKS: dict[str, tuple[str, str]] = {
    "analyze": (TaskType.DATA_ANALYZE_FAILURE, "data"),
    "decide": (TaskType.GOVERNANCE_CORRECTION_DECISION, "lead"),
}
DECLARABLE_CORRECTION_STEPS: tuple[str, ...] = (
    *CORRECTION_STEP_TASKS,
    CORRECTION_STEP_REPAIR,
)


class UndeclaredCorrectionStepsError(ValueError):
    """A cycle whose request profile does not declare its correction protocol's steps."""


def declared_correction_steps(resolved_config: Mapping[str, Any]) -> tuple[str, ...]:
    """The correction steps this cycle's request profile declares, validated.

    Every cycle can enter correction — ``max_correction_attempts`` defaults rather than
    requiring opt-in — so every request profile declares what its protocol does. The
    declaration is the whole answer: there is no step the runner adds because a profile
    omitted it.

    Raises:
        UndeclaredCorrectionStepsError: the declaration is missing, empty, names a step
            outside the vocabulary, or omits ``repair``.
    """
    declared = tuple(resolved_config.get("correction_steps") or ())
    if not declared:
        raise UndeclaredCorrectionStepsError(
            "the request profile declares no `correction_steps`; every profile declares what "
            f"its correction protocol runs, from {list(DECLARABLE_CORRECTION_STEPS)} — the "
            "squad's is ['analyze', 'decide', 'repair']"
        )
    unknown = [s for s in declared if s not in DECLARABLE_CORRECTION_STEPS]
    if unknown:
        raise UndeclaredCorrectionStepsError(
            f"unknown correction step(s) {unknown}; the vocabulary is "
            f"{list(DECLARABLE_CORRECTION_STEPS)}"
        )
    if CORRECTION_STEP_REPAIR not in declared:
        raise UndeclaredCorrectionStepsError(
            f"`correction_steps` {list(declared)} omits {CORRECTION_STEP_REPAIR!r}; a protocol "
            "that cannot repair is not a correction protocol"
        )
    return declared


def correction_task_steps(resolved_config: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The dispatched agent steps of this cycle's correction protocol, in declared order."""
    return [
        CORRECTION_STEP_TASKS[name]
        for name in declared_correction_steps(resolved_config)
        if name in CORRECTION_STEP_TASKS
    ]


def decision_is_declared(resolved_config: Mapping[str, Any]) -> bool:
    """Whether a lead decides the correction path for this cycle.

    When it does not, the path is deterministic (``patch``) and the plan-defect terminal
    drops its structural-candidate conjunct, which only a decision can supply.
    """
    return "decide" in declared_correction_steps(resolved_config)


# Repair task steps (SIP-0079 §7.7).
# Issue #100: development.correction_repair (NOT development.repair) — the
# latter belongs to the SIP-0070 pulse-check chain in pulse_verification.py.
#
# Default sequence used when the failed task type has no specialized repair
# step registered below. Kept as a module constant for direct import in
# tests and for use as the fallback inside `repair_steps_for`.
#
# Issue #556: the `qa.validate_repair` step that used to follow each repair
# was removed — its verdict had no programmatic consumer; repair acceptance
# is decided deterministically by patch verification (#389) and the
# behavioral retest (#456). Any future LLM judgment on repairs belongs
# AFTER the retest, on the governance role, fail-closed (#557).
REPAIR_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.DEVELOPMENT_CORRECTION_REPAIR, "dev"),
]

# Specialized repair sequences keyed by the failed task's task_type. The
# correction loop dispatches the right sequence instead of always running
# the dev-flavored default — without this mapping a failed `builder.assemble`
# task gets repaired by the dev role (which has no useful context for
# packaging output) and the builder role is silently bypassed even though
# the failed work is the builder's.
_REPAIR_STEPS_BY_FAILED_TASK_TYPE: dict[str, list[tuple[str, str]]] = {
    TaskType.DEVELOPMENT_DEVELOP: REPAIR_TASK_STEPS,
    TaskType.BUILDER_ASSEMBLE: [
        (TaskType.BUILDER_ASSEMBLE_REPAIR, "builder"),
    ],
    # SIP-0117 R4.4: a remote operation authors nothing, so its failure is the application's,
    # and the dev repair is its route for every locus. Stated here rather than left to the
    # ``.get`` default below, which would give the same steps without saying why.
    TaskType.QA_RUN_REMOTE_OPERATION: REPAIR_TASK_STEPS,
}

# #568: repair sequences reachable ONLY when the failure locus is the failed
# task's OWN artifact (missing/unparseable/uncollectable emission) — the owning
# role re-produces its own artifact. Deliberately a separate table from the
# default above: a qa.test entry in the default table would route BEHAVIORAL
# failures (app failed the tests) to qa re-authoring, i.e. "fix the app by
# rewriting tests until green" — a manufactured false green. Locus is computed
# deterministically (failure_evidence.classify_failure_locus); ambiguity falls
# through to the default table.
QA_TEST_REPAIR_STEPS: list[tuple[str, str]] = [
    (TaskType.QA_TEST_REPAIR, "qa"),
]
_REPAIR_STEPS_BY_FAILED_TASK_TYPE_OWN_ARTIFACT: dict[str, list[tuple[str, str]]] = {
    TaskType.QA_TEST: QA_TEST_REPAIR_STEPS,
}


def repairs_revising(task_type: str) -> tuple[str, ...]:
    """The repair task types that revise ``task_type``'s own output (SIP-0110 Appendix A §3.7;
    #2178), read from the two tables above: its own-artifact repair, else its declared repair.
    None for a type with neither: the default chain repairs the application, not that type's
    output, so a task instruction for the type never reaches it.

    None for a type that runs an operation, too (#3030). It authors nothing, so no repair
    revises its output: its entry in the declared table says where its failure is routed
    (SIP-0117 R4.4), and the repair it names revises the application."""
    if runs_an_operation(task_type):
        return ()
    steps = _REPAIR_STEPS_BY_FAILED_TASK_TYPE_OWN_ARTIFACT.get(
        task_type
    ) or _REPAIR_STEPS_BY_FAILED_TASK_TYPE.get(task_type, [])
    return tuple(step for step, _ in steps)


def revised_task_type(task_type: str) -> str | None:
    """The task type whose own output a dispatch of ``task_type`` revises, when it is a repair:
    ``repairs_revising`` read the other way. ``None`` for a task type that is no such repair.

    SIP-0116 §7.1 loads a repair's skills by it: a repair revises the output of one step, and
    it is given that step's guidance. A repair type that revised two steps' outputs would
    have no one answer, so the tables are refused here if they ever say so."""
    revised = [t.value for t in TaskType if task_type in repairs_revising(t.value)]
    if len(revised) > 1:
        raise ValueError(
            f"{task_type} is declared as the repair of more than one task type's own output "
            f"({', '.join(revised)}); a repair revises one"
        )
    return revised[0] if revised else None


def own_artifact_role(failed_task_type: str) -> str | None:
    """The role that owns *failed_task_type*'s own artifacts, when declared (#884).

    Derived from the own-artifact repair table (never re-typed — the #559
    rule): the role registered to re-produce a task's own artifacts IS that
    task's producing role. ``None`` for task types without an entry — their
    default repair chain already runs under the producing role, so no
    ownership boundary needs enforcing.
    """
    steps = _REPAIR_STEPS_BY_FAILED_TASK_TYPE_OWN_ARTIFACT.get(failed_task_type)
    if not steps:
        return None
    return steps[0][1]


# pf-31 Fix E: every task type that produces repair-CANDIDATE emissions, derived
# from the dispatch tables above (never re-typed — #559). Candidates land in the
# artifact store for the correction loop's accumulation (RC3), but an ACCEPTED
# patch is re-stored under the repaired task's own type by the #389 accept path —
# so candidate-typed artifacts are, by construction, in-flight or rejected, and
# workspace views for fresh dispatches exclude them by this provenance.
REPAIR_TASK_TYPES: frozenset[str] = (
    frozenset(
        task_type for steps in _REPAIR_STEPS_BY_FAILED_TASK_TYPE.values() for task_type, _ in steps
    )
    | frozenset(
        task_type
        for steps in _REPAIR_STEPS_BY_FAILED_TASK_TYPE_OWN_ARTIFACT.values()
        for task_type, _ in steps
    )
    | frozenset(task_type for task_type, _ in REPAIR_TASK_STEPS)
)


def repair_steps_for(
    failed_task_type: str,
    failure_locus: str | None = None,
) -> list[tuple[str, str]]:
    """Return the repair (task_type, role) sequence for a failed task.

    Looked up by the failed task's `task_type`, which is authoritative —
    the LLM-emitted `affected_task_types` field on a PlanDelta is
    free-text and was previously the only routing signal, so a builder
    failure tagged `["QA Handoff"]` would mis-route to the dev repair
    handler. Falls back to `REPAIR_TASK_STEPS` (dev) for any task type
    without a specialized sequence.

    #568: when ``failure_locus`` is ``FailureLocus.OWN_ARTIFACT``, the
    own-artifact table takes precedence — the failed task's own role
    re-produces its own artifact. Any other locus (including ``None`` and
    ``UNKNOWN``) uses the default tables unchanged.
    """
    if failure_locus == FailureLocus.OWN_ARTIFACT:
        specialized = _REPAIR_STEPS_BY_FAILED_TASK_TYPE_OWN_ARTIFACT.get(failed_task_type)
        if specialized is not None:
            return specialized
    return _REPAIR_STEPS_BY_FAILED_TASK_TYPE.get(failed_task_type, REPAIR_TASK_STEPS)


# Wrap-up task steps (SIP-0080 §7.1)
WRAPUP_TASK_STEPS: list[tuple[str, str]] = [
    (TaskType.DATA_GATHER_EVIDENCE, "data"),
    (TaskType.QA_ASSESS_OUTCOMES, "qa"),
    (TaskType.DATA_CLASSIFY_UNRESOLVED, "data"),
    (TaskType.GOVERNANCE_CLOSEOUT_DECISION, "lead"),
    (TaskType.GOVERNANCE_PUBLISH_HANDOFF, "lead"),
]

# Well-known workload types that have dedicated step selection.
_KNOWN_WORKLOAD_TYPES = {
    WorkloadType.FRAMING,
    WorkloadType.IMPLEMENTATION,
    WorkloadType.REFINEMENT,
    WorkloadType.EVALUATION,
    WorkloadType.WRAPUP,
    WorkloadType.PROPOSAL,
}

#: SIP-0109 §7.3, §9.1: the proposal workload's one step, the only author of a change request.
PROPOSAL_TASK_STEPS: list[tuple[TaskType, str]] = [
    (TaskType.STRATEGY_PROPOSE_INCREMENT, "strat"),
]

# Task types that are build steps (for routing_reason metadata)
_BUILD_TASK_TYPES = {s[0] for s in BUILD_TASK_STEPS} | {s[0] for s in BUILDER_ASSEMBLY_TASK_STEPS}
# The builder role's own assembly tasks — the ones the build profile's handoff rule binds to.
_BUILDER_TASK_TYPES = {task for task, role in BUILDER_ASSEMBLY_TASK_STEPS if role == "builder"}

# Workload-invariant tail (#439): assembly and verification are workload-owned.
# Plan substitution may replace dev work but must never descope these — a
# dev-only manifest that dropped them completed green with no build subject
# (every required check `subject_missing` → blocked_unverified).
# Canonical execution order of the workload-invariant tail: assembly, then
# verification. Verification must be the last word on the deliverable (#458).
_WORKLOAD_INVARIANT_TAIL_ORDER = (TaskType.BUILDER_ASSEMBLE, TaskType.QA_TEST)
_WORKLOAD_INVARIANT_TASK_TYPES = frozenset(_WORKLOAD_INVARIANT_TAIL_ORDER)

# Builder-role (SIP-0071) capability namespace. A run is a *builder deliverable*
# run — subject to the profile-level ``required_files`` completeness gate
# (#291) — iff its plan contains a ``builder.*`` task. This is deliberately
# narrower than ``_BUILD_TASK_TYPES``: the generic ``development.develop`` /
# ``qa.test`` steps are shared by plain build-only runs that have no build
# profile and emit source, not a packaged deliverable.
BUILDER_TASK_TYPE_PREFIX = "builder."


def plan_has_builder_task(plan: list[TaskEnvelope]) -> bool:
    """True when the plan contains a builder-role assembly task (#291).

    Distinguishes a builder deliverable run (a build profile with
    ``required_files`` applies) from a plain develop+test build run, which
    reuses the ``development.develop`` / ``qa.test`` task types but produces
    no packaged deliverable to check for completeness.
    """
    return any(t.task_type.startswith(BUILDER_TASK_TYPE_PREFIX) for t in plan)


def _has_builder_role(profile: SquadProfile) -> bool:
    """Check if squad profile includes a builder role agent.

    V1: presence-only detection (any(...)). Multi-builder selection
    behavior is out of scope and not specified by this plan.
    """
    return serves_role(profile, "builder")


def _assembles_with_builder(profile: SquadProfile, *, source_backed: bool) -> bool:
    """A squad's builder assembles the deliverable, except for a source-backed cycle (SIP-0112
    E.4.3): the external product builds itself, by its own declared commands."""
    return _has_builder_role(profile) and not source_backed


def builder_assembles(
    profile: SquadProfile, config: Mapping[str, Any], *, source_backed: bool = False
) -> bool:
    """Whether a cycle of ``config`` on ``profile`` dispatches a builder task (#2437).

    The step selection's own reading, for the whole cycle: an ``implementation`` workload in
    ``workload_sequence`` (``_resolve_workload_steps``), or, with no sequence, the legacy
    ``build_tasks`` flag (``_resolve_legacy_steps``), on a squad serving the builder role. Each
    adds ``builder.assemble``, which the #392 check below refuses without a ``build_profile``.
    Cycle-create preflight asks it, so that cycle is refused before its framing runs.
    """
    if not _assembles_with_builder(profile, source_backed=source_backed):
        return False
    sequence = config.get("workload_sequence") or []
    if sequence:
        return any(
            (entry.get("type") if isinstance(entry, Mapping) else None)
            == WorkloadType.IMPLEMENTATION
            for entry in sequence
        )
    return bool(config.get("build_tasks"))


def _check_required_roles(
    profile_id: str, required: set[str], available: set[str], label: str = ""
) -> None:
    """Raise CycleError if required roles are missing from profile."""
    missing = required - available
    if missing:
        qualifier = f"{label} " if label else ""
        raise CycleError(
            f"Squad profile '{profile_id}' is missing required {qualifier}roles: "
            f"{', '.join(sorted(missing))}"
        )


def _resolve_workload_steps(
    workload_type: str,
    profile: SquadProfile,
    profile_roles: set[str],
    resolved_config: dict | None = None,
    *,
    source_backed: bool = False,
) -> tuple[list, bool]:
    """Select task steps and builder flag based on workload type (SIP-0078)."""
    if workload_type not in _KNOWN_WORKLOAD_TYPES:
        raise CycleError(
            f"Unknown workload_type '{workload_type}'. "
            f"Known types: {', '.join(sorted(_KNOWN_WORKLOAD_TYPES))}"
        )

    builder_used = False

    if workload_type == WorkloadType.FRAMING:
        _check_required_roles(
            profile.profile_id, WORKLOAD_REQUIRED_ROLES[workload_type], profile_roles
        )
        # SIP-0093 PR 93.3: framing sequence is dynamic per
        # plan_authoring_contributors config. Empty/missing contributors
        # → sole-author route through the merger.
        # deferred (cycle): campaigns.increment_tree loads this module
        from squadops.campaigns.increment_tree import is_increment

        contributors = (resolved_config or {}).get("plan_authoring_contributors")
        steps = build_planning_steps(
            contributors,
            authors_manifest=authors_interface_manifest(resolved_config),
            increment=is_increment(resolved_config),
        )
    elif workload_type == WorkloadType.REFINEMENT:
        _check_required_roles(
            profile.profile_id, WORKLOAD_REQUIRED_ROLES[workload_type], profile_roles, "refinement"
        )
        steps = list(REFINEMENT_TASK_STEPS)
    elif workload_type == WorkloadType.IMPLEMENTATION:
        builder_used = _assembles_with_builder(profile, source_backed=source_backed)
        if builder_used:
            steps = list(IMPLEMENTATION_TASK_STEPS[:1]) + list(BUILDER_ASSEMBLY_TASK_STEPS)
        else:
            steps = list(IMPLEMENTATION_TASK_STEPS)
    elif workload_type == WorkloadType.EVALUATION:
        _check_required_roles(
            profile.profile_id, WORKLOAD_REQUIRED_ROLES[workload_type], profile_roles
        )
        steps = list(CYCLE_TASK_STEPS)
    elif workload_type == WorkloadType.PROPOSAL:
        _check_required_roles(
            profile.profile_id, WORKLOAD_REQUIRED_ROLES[workload_type], profile_roles, "proposal"
        )
        steps = list(PROPOSAL_TASK_STEPS)
    elif workload_type == WorkloadType.WRAPUP:
        _check_required_roles(
            profile.profile_id, WORKLOAD_REQUIRED_ROLES[workload_type], profile_roles, "wrap-up"
        )
        steps = list(WRAPUP_TASK_STEPS)
    else:
        steps = []

    return steps, builder_used


def _resolve_legacy_steps(
    cycle: Cycle, profile: SquadProfile, profile_roles: set[str]
) -> tuple[list, bool]:
    """Select task steps from legacy plan_tasks/build_tasks flags."""
    include_plan = bool(cycle.resolved_config().get("plan_tasks", True))
    include_build = bool(cycle.resolved_config().get("build_tasks"))
    builder_used = include_build and _assembles_with_builder(
        profile, source_backed=cycle.source_context is not None
    )

    steps: list = []
    if include_plan:
        steps.extend(CYCLE_TASK_STEPS)
    if include_build:
        if builder_used:
            steps.extend(BUILDER_ASSEMBLY_TASK_STEPS)
        else:
            steps.extend(BUILD_TASK_STEPS)

    if include_plan:
        _check_required_roles(profile.profile_id, REQUIRED_PLAN_ROLES, profile_roles)

    return steps, builder_used


CHECK_REGEX_MATCH = "regex_match"


def _applicable_acceptance(plan_task: Any) -> list:
    """The task's authored acceptance criteria, minus the rows that are not the author's
    to write: checks the framework derives (#1254) and checks that can never evaluate.

    pf-47/pf-49: the author dresses non-Python files in Python-AST checks (pytest
    idioms on ``.jsx`` test files) because the vocabulary never told it which checks
    apply where. Such a check skips at every evaluation forever — and a QA task whose
    checks are ALL dead can never land a repair (zero executed blocking checks →
    unverifiable → fail closed): both rolls burned their full correction budgets
    rejecting repairs unheard. Stripped at dispatch, loudly; the vocabulary now
    teaches applicability so authored plans converge, and this is the deterministic
    backstop.
    """
    derived = derived_check_names()
    acceptance: list = []
    for criterion in plan_task.acceptance_criteria:
        if isinstance(criterion, TypedCheck):
            if str(criterion.params.get("file", "")).split("/")[
                -1
            ] == RETIRED_HANDOFF_DOCUMENT and RETIRED_HANDOFF_DOCUMENT not in {
                str(a).split("/")[-1] for a in plan_task.expected_artifacts
            }:
                # #1312: the handoff is retired — no profile requires it and no prompt
                # asks for it — so a criterion over a file THIS TASK does not declare
                # cannot be satisfied by any emission, and would evaluate
                # `file_not_found` and reject a correct roll. The planner is a language
                # model with a strong prior about this filename (213 of 213 builder
                # criteria in the last 40 stored plans named it), so the transition needs
                # a mechanical answer, not only a quieter prompt.
                #
                # Scoped to tasks that do NOT declare it, deliberately. A PRD may still
                # ask for a document by this name — the group_run corpus every verification
                # set runs on did, until #1427 finished SIP-0098 §6.7 and stopped it; a
                # caller's own PRD still can. Where the planner
                # routes it to a task's `expected_artifacts`, the file IS produced and the
                # criterion is satisfiable, so stripping it there would delete a real
                # check on a real deliverable. What is retired is the FRAMEWORK's
                # requirement, not the word.
                logger.warning(
                    "retired_artifact_criterion_stripped task=%s check=%s file=%s — "
                    "%s is retired; nothing produces it (#1312)",
                    plan_task.task_index,
                    criterion.check,
                    criterion.params.get("file", "-"),
                    RETIRED_HANDOFF_DOCUMENT,
                )
                continue
            if criterion.check in derived:
                # #1254: the framework binds this check itself, from declarations the
                # author never sees — the scaffold's entry modules, the bound contract's
                # assertions, the stack's anchor rules, the profile's own deliverables.
                # An authored row does not add coverage; it adds a SECOND row with the
                # same name over the same file, and the evidence double-counts. Both
                # 1.7.1 React shakeouts carried `harness_boundary` twice on
                # `backend/tests/test_runs.py` for exactly this reason. The rendered
                # vocabulary withholds these and the brief names them as already covered;
                # this is the deterministic backstop, and it logs what it drops.
                logger.warning(
                    "derived_check_stripped task=%s check=%s file=%s — the framework "
                    "binds this check from its own declarations; an authored row "
                    "duplicates the evidence (#1254)",
                    plan_task.task_index,
                    criterion.check,
                    criterion.params.get("file", "-"),
                )
                continue
            target = str(criterion.params.get("file", ""))
            if target and not is_check_applicable(criterion.check, target):
                logger.warning(
                    "inapplicable_check_stripped task=%s check=%s file=%s — the "
                    "evaluator cannot parse this file type; the check would skip "
                    "at every evaluation (pf-47/pf-49 deadlock class)",
                    plan_task.task_index,
                    criterion.check,
                    target,
                )
                continue
        acceptance.append(criterion)
    return acceptance


def _inject_increment_indexes(
    inputs: dict,
    footprint: tuple[str, ...] | None,
    criterion_files: tuple[Any, ...],
    frozen_files: tuple[tuple[str, str], ...] = (),
    scaffold_frozen: frozenset[str] = frozenset(),
    test_scope: Mapping[str, Any] | None = None,
) -> None:
    """SIP-0109: what an increment's plan authors are shown — data only; each rule's prose is
    its managed appendix (#448), and the plan gate enforces it.

    - §7.3 (#1705 d): the files the approved change touches. The rest is the accepted
      application. Of those, the scaffold-frozen ones (``scaffold_frozen``, the contract's
      frozen files — the set the gate refuses a claim on) are listed apart: the scaffold
      regenerates them from the approved manifest, and no task claims them (#1868: one list
      taught "plan tasks for these" while the frozen rule forbade claiming two of them).
    - §8.1: each new criterion's own test file, which a qa task must write.
    """
    if footprint:
        # deferred (cycle): campaigns.increment_tree loads this module
        from squadops.campaigns.change_request import is_scenario_path

        # #3044: a scenario criterion's declaration is the framework's, so it is offered to no
        # task: the plan gate refuses one that names it (``validate_increment_scenario_files``).
        claimable = [p for p in footprint if p not in scaffold_frozen and not is_scenario_path(p)]
        regenerated = [p for p in footprint if p in scaffold_frozen]
        if claimable:
            inputs["increment_footprint_index"] = "\n".join(f"- `{p}`" for p in claimable)
        if regenerated:
            inputs["increment_regenerated_index"] = "\n".join(f"- `{p}`" for p in regenerated)
    if criterion_files:
        inputs["increment_criterion_files_index"] = "\n".join(
            f"- {f.criterion_id} ({f.surface_kind} `{f.surface}`): `{f.path}`"
            for f in criterion_files
        )
    # §8.1: the earlier criteria's frozen verifiers, which no task writes.
    if frozen_files:
        inputs["increment_frozen_files_index"] = "\n".join(
            f"- {criterion_id}: `{path}`" for criterion_id, path in frozen_files
        )
    # #1884: what any test in this increment may assert, for every increment framing, a
    # ``refactor`` with no criteria included (#1886's rule rode the criteria appendix, which a
    # change without criteria never rendered).
    if test_scope is not None:
        # deferred (cycle): campaigns.increment_tree loads this module
        from squadops.campaigns.increment_tree import test_scope_lines

        inputs["increment_test_scope_index"] = test_scope_lines(test_scope)
        # #3081: the criteria a scenario checks, so the plan gives none of them a test.
        if test_scope.get("scenario_criteria"):
            # deferred (cycle): campaigns.increment_tree loads this module
            from squadops.campaigns.increment_tree import scenario_criteria_lines

            inputs["increment_scenario_criteria_index"] = scenario_criteria_lines(test_scope)
        # SIP-0109 §24cp: the pages the change adds and the anchor each view renders, so the plan
        # gives the view's task the anchor acceptance reads the page for.
        if test_scope.get("views"):
            # deferred (cycle): campaigns.increment_tree loads this module
            from squadops.campaigns.increment_tree import view_lines

            inputs["increment_views_index"] = view_lines(test_scope["views"])


def _increment_criterion_files(
    change_request: str | None, resolved_config: Mapping[str, Any]
) -> tuple[Any, ...]:
    """An increment framing's new criteria and their own test files (SIP-0109 §8.1), or ``()``
    for every other run."""
    if not change_request:
        return ()
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import increment_criterion_files, suite_criterion_files

    # #3044: a scenario's file is the framework's, run by its provider, so no qa task writes it.
    return suite_criterion_files(
        increment_criterion_files(change_request, scaffold_stack_for(resolved_config))
    )


#: The workloads of an increment cycle that are handed its approved change request.
_CHANGE_REQUEST_WORKLOADS = (WorkloadType.FRAMING, WorkloadType.IMPLEMENTATION)


def _require_change_request_for_increment(
    run: Run, resolved_config: Mapping[str, Any], change_request: str | None
) -> None:
    """An increment's framing frames its approved change request (SIP-0109 §7.3), and its
    implementation's evaluation judges the criteria the request names (§8); nothing else is
    handed one. Without it the framing would design the accepted application again from its
    PRD; given to another run, it would frame a cycle that never proposed it."""
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import is_increment

    in_an_increment = run.workload_type in _CHANGE_REQUEST_WORKLOADS and is_increment(
        resolved_config
    )
    if in_an_increment and not change_request:
        raise CycleError(
            f"run {run.run_id} ({run.workload_type}) of an increment has no approved change "
            "request (SIP-0109 §7.3)"
        )
    if change_request and not in_an_increment:
        raise CycleError(
            f"run {run.run_id} was given a change request, which only an increment's framing "
            "and implementation take (SIP-0109 §7.3)"
        )


@dataclass(frozen=True)
class _IncrementEvaluation:
    """An increment's implementation ends in its evaluation (SIP-0109 §8): the step, and the
    plan-time inputs the registry's ``increment_evaluation`` tasks are handed."""

    steps: tuple[tuple[str, str], ...] = ()
    inputs: Mapping[str, Any] = field(default_factory=dict)


def _increment_evaluation(
    run: Run,
    resolved_config: Mapping[str, Any],
    change_request: str | None,
    interface_manifest: InterfaceManifest | None,
) -> _IncrementEvaluation:
    steps = _increment_evaluation_steps(run.workload_type, resolved_config, change_request)
    if not steps:
        return _IncrementEvaluation()
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import increment_evaluation_inputs

    return _IncrementEvaluation(
        steps=steps,
        # No step is read without a change request.
        inputs=increment_evaluation_inputs(
            resolved_config, change_request or "", interface_manifest
        ),
    )


def _increment_evaluation_steps(
    workload_type: str | None, resolved_config: Mapping[str, Any], change_request: str | None
) -> tuple[tuple[str, str], ...]:
    """The evaluation step an increment's run ends in (SIP-0109 §8), or none: the plan's reading
    and :func:`dispatched_task_steps`'."""
    if workload_type != WorkloadType.IMPLEMENTATION or not change_request:
        return ()
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import increment_basis

    basis = increment_basis(resolved_config)
    if basis is not None and basis.evaluated_at_delivery:
        # SIP-0109 §24cd point 6: a repository-backed increment is judged at its delivery, on the
        # product's runner in the sandbox (``execution.product_acceptance``), never in a role's
        # container, which holds no product toolchain.
        return ()
    return ((TaskType.QA_EVALUATE_INCREMENT, "qa"),)


#: How a cycle dispatches a task type (:class:`DispatchedStep`).
DISPATCHED_BY_WORKLOAD = "workload"
DISPATCHED_BY_CORRECTION = "correction"
DISPATCHED_BY_REPAIR = "repair"
DISPATCHED_BY_PULSE = "pulse"


@dataclass(frozen=True)
class DispatchedStep:
    """A task type a cycle can dispatch (#2810, #2889): the role it is dispatched to, and how:
    ``workload``, a step of workload ``workload``'s plan; ``correction``, a step of every
    correction round; ``repair``, a repair the tables route a failure of ``repairs`` to; ``pulse``,
    the pulse-check repair chain."""

    role: str
    origin: str
    workload: str | None = None
    #: For a repair, the failed task types the tables route to it, in the order they were read.
    repairs: tuple[str, ...] = ()
    #: Whether its envelope names files: a build step's names its plan task's expected artifacts,
    #: and a repair's the failed task's.
    names_files: bool = False


def dispatched_task_steps(
    resolved_config: Mapping[str, Any], roster: SquadProfile, *, source_backed: bool
) -> dict[str, DispatchedStep]:
    """Every task type a cycle of ``resolved_config`` on ``roster`` can dispatch, read from the
    profile and the tables the executor dispatches by, never written down (#2810): each workload's
    steps, its plan's build task types, an increment's evaluation, the correction steps the
    profile declares, every repair the repair tables route a failure to, and the pulse-check
    repair chain where the profile declares pulse checks. The first way a type is reached names
    it. The size preflight renders each (#2889); the #2810 guard composes each."""
    found: dict[str, DispatchedStep] = {}

    def add(task_type: str, step: DispatchedStep) -> None:
        found.setdefault(str(task_type), step)

    for entry in resolved_config.get("workload_sequence") or []:
        workload = entry["type"]
        for task_type, role in _workload_task_steps(
            workload, resolved_config, roster, source_backed=source_backed
        ):
            names_files = task_type in _BUILD_TASK_TYPES
            add(
                task_type,
                DispatchedStep(role, DISPATCHED_BY_WORKLOAD, workload, names_files=names_files),
            )
    failing = [t for t in found if not fails_without_correction(t)]
    for task_type, role in correction_task_steps(resolved_config):
        add(task_type, DispatchedStep(role, DISPATCHED_BY_CORRECTION))
    routed: dict[str, tuple[str, list[str]]] = {}
    for failed_type in failing:
        for locus in (None, *_failure_loci()):
            for task_type, role in repair_steps_for(failed_type, locus):
                _role, sources = routed.setdefault(str(task_type), (role, []))
                if failed_type not in sources:
                    sources.append(failed_type)
    for task_type, (role, sources) in routed.items():
        add(
            task_type,
            DispatchedStep(role, DISPATCHED_BY_REPAIR, repairs=tuple(sources), names_files=True),
        )
    if resolved_config.get("pulse_checks"):
        for task_type, role in pulse_verification.REPAIR_TASK_STEPS:
            add(task_type, DispatchedStep(role, DISPATCHED_BY_PULSE))
    return found


def _workload_task_steps(
    workload: str, resolved_config: Mapping[str, Any], roster: SquadProfile, *, source_backed: bool
) -> list[tuple[str, str]]:
    """Workload ``workload``'s steps, each with its role: its own, any build task type its plan's
    author may be offered on this squad (SIP-0086), and an increment's evaluation (SIP-0109 §8)."""
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import is_increment

    steps, _builder = _resolve_workload_steps(
        workload, roster, set(served_roles(roster)), dict(resolved_config),
        source_backed=source_backed,
    )  # fmt: skip
    typed = [(str(t), role) for t, role in steps]
    if resolved_config.get("implementation_plan") and any(
        t in _BUILD_TASK_TYPES for t, _role in typed
    ):
        roles = dict(BUILD_TASK_STEPS) | dict(BUILDER_ASSEMBLY_TASK_STEPS)
        offered = planner_build_task_types(
            offer_builder=builder_assembles(roster, resolved_config, source_backed=source_backed)
        )
        typed += [(str(t), roles[t]) for t in sorted(offered)]
    in_increment = is_increment(resolved_config) and workload in _CHANGE_REQUEST_WORKLOADS
    # The evaluation reads only whether the run has a change request, which an increment's has.
    change = "an increment's change request" if in_increment else None
    typed += [
        (str(t), role) for t, role in _increment_evaluation_steps(workload, resolved_config, change)
    ]
    return typed


def _failure_loci() -> list[str]:
    """Every failure locus ``FailureLocus`` names, so a locus added there is routed here too."""
    return [v for k, v in vars(FailureLocus).items() if k.isupper() and isinstance(v, str)]


def _increment_inputs(
    run: Run,
    task_type: str,
    change_request: str | None,
    evaluation: _IncrementEvaluation,
    test_scope: Mapping[str, Any] | None = None,
    ruling_notes: str | None = None,
) -> dict[str, Any]:
    """What one envelope of an increment is handed (SIP-0109): every framing stage the approved
    change request, its framed objective (§7.3); each ``increment_evaluation`` task what its
    judgement needs (§8)."""
    if change_request is not None and run.workload_type == WorkloadType.FRAMING:
        # deferred (cycle): campaigns.change_request's package loads this module
        from squadops.campaigns.change_request import role_view

        # SIP-0113 §10t ruling 4: without the goals it means to move, which only its proposer and
        # the supervisor see.
        framed = {"increment_change_request": role_view(change_request)}
        # #2854: the reviewer's notes on the ruling that approved it, how it is to be built.
        if ruling_notes:
            framed["increment_ruling_notes"] = ruling_notes
        return framed
    if get_context_contract(task_type).increment_evaluation:
        return dict(evaluation.inputs)
    # #1884: the suite's author is handed what its tests may assert. WHO is the registry's
    # declaration; its repair inherits the key through REPAIR_PRESENCE_KEYS.
    if test_scope is not None and get_context_contract(task_type).increment_test_scope:
        return {"increment_test_scope": dict(test_scope)}
    # SIP-0109 §24cp: the view's author is handed the pages the change adds, with each anchor.
    # WHO is the registry's declaration (``increment_views``).
    if test_scope and test_scope.get("views") and get_context_contract(task_type).increment_views:
        return {"increment_views": [dict(v) for v in test_scope["views"]]}
    return {}


def _criterion_file_inputs(
    task_type: str, change_request: str | None, criterion_files: tuple[Any, ...]
) -> dict[str, Any]:
    """#2795 (SIP-0093 §15b): an increment's new criterion files, as data, for the merge, which
    gives a file a development task and a qa task both claim to the qa task. An increment with no
    new criterion carries an empty list, so the key's absence means no increment and the merge can
    require it. WHO is the registry's declaration (``increment_criterion_files``)."""
    if change_request is None or not get_context_contract(task_type).increment_criterion_files:
        return {}
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import criterion_file_rows

    return {"increment_criterion_files": criterion_file_rows(criterion_files)}


def _prior_cycle_inputs(resolved_config: Mapping[str, Any], task_type: str) -> dict[str, Any]:
    """#1692, SIP-0109 §10a: a retry's or a repair's authors are handed the failed cycle it
    continues — its brief, as its launch carried it. WHO is the registry's declaration
    (``prior_cycle_brief``); this composer owns only the derivation."""
    # deferred (pair): cycles and campaigns would import each other at load
    from squadops.campaigns.prior_cycle import brief_lines

    if not get_context_contract(task_type).prior_cycle_brief:
        return {}
    block = resolved_config.get("campaign_proposal")
    lines = brief_lines(block.get("prior_cycle")) if isinstance(block, Mapping) else ""
    return {"prior_cycle_brief": lines} if lines else {}


def _inject_rejection_context(
    inputs: dict[str, Any], rejection_context: Any, task_type: str
) -> None:
    """#669: thread the prior framing's rejection into plan-authoring inputs.

    A #522 framing re-roll previously granted fresh dice with zero context —
    the validator's teaching message was persisted in gate_decisions and read
    by nobody, so the re-roll was free to re-emit the exact rejected shape
    (fay-10 tripped the same ownership class on all three framings). Data-only
    keys; the authoring handlers render them through a managed appendix asset
    (CLAUDE.md #448). Non-re-roll runs carry no context and get no keys.

    #663 S3: WHO receives the context is the registry's declaration
    (``plan_rejection_context`` — the four authoring types, merger excluded);
    this composer owns only the derivation and injection mechanics.
    """
    if not isinstance(rejection_context, dict):
        return
    if not get_context_contract(task_type).plan_rejection_context:
        return
    reasons = [
        str(r).strip() for r in (rejection_context.get("rejection_reasons") or []) if str(r).strip()
    ]
    if not reasons:
        return
    inputs["rejection_reasons"] = reasons
    plan_yaml = str(rejection_context.get("rejected_plan_yaml") or "")
    if plan_yaml.strip():
        inputs["rejected_plan_yaml"] = plan_yaml
    # #811: an operator-requested revision carries the design being revised. Without it a
    # revision run re-authors from scratch with a note attached — the fay-6 new-dice failure
    # in disguise, and the thing §5c.6's "revise, don't re-roll" exists to forbid.
    manifest_yaml = str(rejection_context.get("prior_manifest_yaml") or "")
    if manifest_yaml.strip():
        inputs["prior_manifest_yaml"] = manifest_yaml


def inject_branch_increment_inputs(
    inputs: dict,
    task_type: str,
    footprint: tuple[str, ...] | None,
    criterion_files: tuple[Any, ...],
    frozen_files: tuple[tuple[str, str], ...],
    test_scope: Mapping[str, Any] | None,
) -> None:
    """SIP-0109 §24bv point 5 (§24cj): a repository-backed increment has no manifest, so no
    contract, and ``inject_contract_inputs`` gives it nothing. Its plan authors are still shown
    its footprint, criterion files, frozen files and test scope before the framing gate holds the
    plan to them (#686). WHO receives them is the same declaration (``bind_criteria_index``)."""
    if get_context_contract(task_type).bind_criteria_index:
        _inject_increment_indexes(
            inputs, footprint, criterion_files, frozen_files, frozenset(), test_scope
        )


def inject_contract_inputs(
    inputs: dict,
    contract: VerificationContract | None,
    task_type: str,
    interface_manifest: InterfaceManifest | None = None,
    footprint: tuple[str, ...] | None = None,
    criterion_files: tuple[Any, ...] = (),
    frozen_files: tuple[tuple[str, str], ...] = (),
    test_scope: Mapping[str, Any] | None = None,
) -> None:
    """Bind-mode envelope inputs derived from the contract (SIP-0098).

    Public because it has two callers at two moments (#796): plan generation, when the
    contract was seeded at cycle creation, and dispatch-time enrichment, when the squad
    authored the manifest mid-run and the contract could not have existed any earlier. One
    implementation of "who receives which contract surface" — a second copy is how the two
    modes would start disagreeing about what an author is told.

    98.3 (§6.3): dev/qa proposers receive the criteria index so they *bind*
    (list ``criteria_refs``) rather than author covered-file criteria; only the
    index data is injected here — the bind instruction prose lives in the
    proposer's managed prompt asset (CLAUDE.md #448). Strategy proposes
    guidance, not build tasks, so it is not indexed.

    98.5 (§6.4): qa.test carries the contract's behavioral probes (serialized
    ``Probe`` dicts — envelope inputs are JSON). The qa handler reconstructs and
    executes them against the built workspace, so probe evidence lands in
    live-cycle runs, not only the CI gate. Probe-less contracts inject no key.
    #688 adds the endpoint→fill-slot ownership map alongside them, so a repair
    born of a failing probe can be aimed at the slot that owns the endpoint.

    Author mode (``contract is None``) injects nothing — contract-less cycles
    stay byte-identical. A repository-backed increment, which has no contract, is given its
    increment's indexes by ``inject_branch_increment_inputs`` instead.

    #663 S3: WHO receives each bind-mode input class is the registry's
    declaration (``bind_criteria_index`` / ``bind_behavioral_surface``); this
    composer owns only the contract/manifest derivation mechanics.
    """
    if contract is None:
        return
    task_contract = get_context_contract(task_type)
    if task_contract.bind_criteria_index:
        inputs["contract_criteria_index"] = "\n".join(contract.criteria_index_lines())
        # pf-42: the criteria index covers the fill slots only — four files of
        # seventeen. The rest are frozen, and the proposer was never told they exist,
        # so a check it wanted on one was written against an invented interior
        # (``RunEvent.meeting_location`` for the declared ``location``). Same data-only
        # injection as the index above; the instruction prose is a managed asset (#448).
        frozen_index = frozen_surface_index_lines(interface_manifest)
        if frozen_index:
            inputs["frozen_surface_index"] = "\n".join(frozen_index)
        _inject_increment_indexes(
            inputs,
            footprint,
            criterion_files,
            frozen_files,
            frozenset(ff.path for ff in contract.frozen_files),
            test_scope,
        )
    if task_contract.bind_behavioral_surface:
        if contract.behavioral.probes:
            inputs["contract_probes"] = [p.to_dict() for p in contract.behavioral.probes]
            # #688: the endpoint→fill-slot ownership map, so a correction born of a
            # FAILING probe can aim the repair at the slot that owns the failing
            # endpoint. Threaded with the probes because it is only meaningful
            # alongside them — probe-less contracts inject neither key and stay
            # byte-identical. Data only; no prose (#448).
            endpoint_owners = contract.endpoint_owners()
            if endpoint_owners:
                inputs["contract_endpoint_owners"] = endpoint_owners
        # #822: the view slots, for the same reason and by the same route — a correction born
        # of a FAILING frontend build must reach the view that broke it. Threaded outside the
        # probe branch because a stack can have views and no probes; absent when the contract
        # bundler-checks nothing, which is the same condition under which no frontend_build
        # row can fail. Data only; no prose (#448).
        view_slots = contract.view_slots()
        if view_slots:
            inputs["contract_view_slots"] = list(view_slots)
        # #629 / pf-54: the contract's pinned statuses (probe expects + the
        # error-code→status map) never reached suite AUTHORING — five authored
        # suite versions asserted 200 where the probe pinned 201, an unwinnable
        # loop no source repair could satisfy. Data-only injection; the
        # "assertions must match" prose is a managed asset (#448).
        behavior_lines = contract.behavior_expectation_lines()
        if behavior_lines:
            inputs["api_behavior_contract"] = behavior_lines
        # #659: the DOM anchor inventory — the api_behavior_contract move
        # applied to the frontend. Suites that query manifest-pinned testids
        # assert a surface dev is told to preserve, instead of inventing
        # roles/text the view never promised (fay-6/fay-12 churn). Data only;
        # the query-only-these prose is a managed asset (#448).
        _thread_frontend_surfaces(inputs, interface_manifest)
        # SIP-0104 P3: the deterministic test scaffold — slot table + shell files —
        # so qa.test authors in fill mode. Re-derived from the manifest here rather
        # than threaded from the seed artifacts: Gate 1's byte-equivalence pin makes
        # the derivation exact within a process, and this composer's every other
        # surface already derives the same way. Presence-keyed: unopted stacks and
        # manifest-less calls inject nothing and stay byte-identical.
        if task_contract.bind_verification_scaffold and interface_manifest is not None:
            if verification_scaffold_for(interface_manifest.stack):
                emission = emit_verification_scaffold(interface_manifest)
                inputs["verification_scaffold"] = {
                    "manifest": emission.manifest.to_dict(),
                    "files": [dict(f) for f in emission.files],
                    # #1087: the tables the frozen store actually exports, so the fill
                    # merge can reject an assertion on a phantom one with the real
                    # tables named. Data from the one derivation the store renders.
                    "store_tables": list(root_persisted_entities(interface_manifest)),
                    # #1094: what each shell's frozen floor pins for its collection
                    # fields, so a fill asserting a contradicting element kind is
                    # rejected at merge rather than at a retest it then loses.
                    "slot_element_kinds": slot_element_kinds(interface_manifest),
                    # SIP-0104 §13f (#2664): what each shell's surfaces declare, so a revision
                    # dropping a failing assertion's subject is refused unless the declarations
                    # show the field absent there. Read from the manifest, never the app.
                    "subject_surfaces": slot_subject_surfaces(interface_manifest),
                }


def _contract_assertion_criteria(
    task_type: str,
    plan_task: Any,
    contract: VerificationContract | None,
    interface_manifest: InterfaceManifest | None,
) -> list[TypedCheck]:
    """#629 (1.5 A6/D2): contract-owned ``contract_assertions_match`` checks for a bound
    qa.test task — one per expected ``.py`` suite file in the stack's QA namespace, params
    carrying the contract's pinned statuses as self-contained data (``METHOD /path STATUS``
    tokens + the suite-wide allowed error statuses), so the evaluator needs no contract
    access. pf-54: five authored suite versions asserted 200 where the probe pinned 201 —
    the authoring injection (layer 1) states the pins; this check enforces them. Empty in
    author mode, non-qa tasks, and probe-less contracts (byte-identical plans there).

    #2297: with a manifest, the params also carry its declared routes (``METHOD /path``
    tokens, in declaration order), so the check can refuse a request that is a declared
    route with a required path segment left empty. Without one the key is absent and the
    check reads what it read before."""
    if not authors_qa_suite(task_type) or contract is None:
        return []
    pinned = contract.pinned_endpoint_statuses()
    if not pinned:
        return []
    endpoints = [
        f"{method} {path} {status}"
        for (method, path), statuses in sorted(pinned.items())
        for status in statuses
    ]
    params: dict[str, Any] = {"endpoints": endpoints}
    error_statuses = contract.allowed_error_statuses()
    if error_statuses:
        params["allowed_error_statuses"] = list(error_statuses)
    declared = _declared_route_tokens(interface_manifest)
    if declared:
        params["declared_routes"] = declared
    stack = contract.skeleton.expander
    return [
        TypedCheck(
            check=CHECK_CONTRACT_ASSERTIONS,
            params={"file": art, **params},
            id=f"contract-assertions:{art}",
        )
        for art in plan_task.expected_artifacts
        # #833: ask the check whether it can parse this artifact rather than asserting
        # `.py`. Same boundary, single-sourced at the seam `manifest_gates` and the
        # dispatch-time strip already use — and it adapts on its own if a non-Python
        # implementation of the check ever lands.
        if is_check_applicable(CHECK_CONTRACT_ASSERTIONS, art)
        and is_qa_test_path_for_stack(art, stack)
    ]


def _declared_route_tokens(interface_manifest: InterfaceManifest | None) -> list[str]:
    """The manifest's endpoints as ``METHOD /path`` tokens, in declaration order, each once
    — the grammar ``endpoint_defined`` and the contract read (``parse_method_path``)."""
    if interface_manifest is None:
        return []
    tokens: dict[str, None] = {}
    for ep in interface_manifest.api.endpoints:
        parsed = parse_method_path(f"{ep.method} {ep.path}")
        if parsed is not None:
            tokens.setdefault(f"{parsed[0]} {parsed[1]}")
    return list(tokens)


def _assertion_kind_criteria(
    task_type: str,
    plan_task: Any,
    contract: VerificationContract | None,
    interface_manifest: InterfaceManifest | None,
) -> list[TypedCheck]:
    """#1153: manifest-owned ``assertion_kinds_match`` checks for a bound qa.test task — one
    per expected suite file in the stack's QA namespace, params carrying the manifest's
    declared field kinds as self-contained data (names declared with one kind only), so the
    evaluator needs no manifest access. 1.6.6 React roll 3: a suite asserted a declared
    boolean equal to a name and a correct repair was rejected three rounds running; the
    #1094 fill gate already refuses this for fills, this is its free-authored counterpart.
    Empty in author mode, non-qa tasks, and manifests declaring no checkable kind."""
    if not authors_qa_suite(task_type) or contract is None or interface_manifest is None:
        return []
    kinds = declared_field_kinds(interface_manifest)
    if not kinds:
        return []
    stack = contract.skeleton.expander
    return [
        TypedCheck(
            check=CHECK_ASSERTION_KINDS,
            params={"file": art, "field_kinds": dict(kinds)},
            id=f"assertion-kinds:{art}",
        )
        for art in plan_task.expected_artifacts
        if is_check_applicable(CHECK_ASSERTION_KINDS, art) and is_qa_test_path_for_stack(art, stack)
    ]


def _thread_frontend_surfaces(
    inputs: dict[str, Any], interface_manifest: InterfaceManifest | None
) -> None:
    """The manifest-derived surfaces a frontend suite author is shown, presence-keyed:
    the DOM anchor inventory (#659) and, since #668, the frozen client's call surface —
    anchors say where the suite looks, the client says what its mock must honour. Data
    only; the prose for each lives in a managed appendix asset (#448)."""
    testid_lines = testid_surface_instructions(interface_manifest)
    if testid_lines:
        inputs["dom_testid_surface"] = testid_lines
    client_lines = client_surface_instructions(interface_manifest)
    if client_lines:
        inputs["frozen_client_surface"] = client_lines


def _dom_anchor_criteria(
    task_type: str,
    plan_task: Any,
    contract: VerificationContract | None,
    interface_manifest: InterfaceManifest | None,
) -> list[TypedCheck]:
    """#668: manifest-owned ``dom_anchor_queries`` checks for a bound qa.test task — one per
    expected frontend suite file in the stack's QA namespace, params carrying the manifest's
    anchor inventory (``{view: [data-testid, …]}``, root first) as self-contained data.
    fay-14's suite made zero anchor queries in every version while the views carried the
    anchors from first fill; the appendix that says "query only these" is guidance, this is
    the guarantee. Empty in author mode, non-qa tasks, and manifests declaring no anchors."""
    if not authors_qa_suite(task_type) or contract is None or interface_manifest is None:
        return []
    inventory = {r.view: list(r.testids) for r in interface_manifest.frontend.routes if r.testids}
    if not inventory:
        return []
    stack = contract.skeleton.expander
    return [
        TypedCheck(
            check=CHECK_DOM_ANCHOR_QUERIES,
            params={"file": art, "anchors": dict(inventory)},
            id=f"dom-anchors:{art}",
        )
        for art in plan_task.expected_artifacts
        if is_check_applicable(CHECK_DOM_ANCHOR_QUERIES, art)
        and is_qa_test_path_for_stack(art, stack)
    ]


def _page_link_criteria(
    plan_task: Any, interface_manifest: InterfaceManifest | None
) -> list[TypedCheck]:
    """#3935: manifest-owned ``page_links_declared`` checks for a task that writes a page or a
    component — one per expected JS/TS file that isn't a suite, params carrying the run's
    declared pages and endpoints as self-contained data. The same ``file`` value the injected
    row would use, so a file is judged by one row. Nothing without a manifest that declares
    pages: a repository-backed increment has none."""
    declared = declared_page_paths(interface_manifest)
    if not declared:
        return []
    return [
        TypedCheck(
            check=CHECK_PAGE_LINKS,
            params={"file": art, **declared},
            id=f"page-links:{art}",
        )
        for art in plan_task.expected_artifacts
        if is_check_applicable(CHECK_PAGE_LINKS, art) and not art.endswith(JS_SUITE_SUFFIXES)
    ]


def _client_mock_surface_criteria(
    task_type: str, plan_task: Any, contract: VerificationContract | None
) -> list[TypedCheck]:
    """#668, the data-fetch half: stack-owned ``client_mock_surface`` rows for a bound qa.test
    task — one per expected frontend suite file in the stack's QA namespace, params carrying
    the stack's declared client surface (``ClientSurface.as_params``) as self-contained
    data, at the spec's REPORTING-ONLY severity. fay-14's mock was shaped for a client the
    author imagined; the appendix that shows the real one is guidance, this is the record.
    Empty in author mode, non-qa tasks, and on a stack that declares no client (Next.js
    suites call route handlers directly) — never a row that can only skip."""
    if not authors_qa_suite(task_type) or contract is None:
        return []

    stack = contract.skeleton.expander
    surface = client_surface_for(stack)
    if surface is None:
        return []
    severity = CHECK_SPECS[CHECK_CLIENT_MOCK_SURFACE].blocking_default
    return [
        TypedCheck(
            check=CHECK_CLIENT_MOCK_SURFACE,
            params={"file": art, "client": surface.as_params()},
            severity=severity,
            id=f"client-mock:{art}",
        )
        for art in plan_task.expected_artifacts
        if is_check_applicable(CHECK_CLIENT_MOCK_SURFACE, art)
        and is_qa_test_path_for_stack(art, stack)
    ]


def _harness_boundary_criteria(
    task_type: str, plan_task: Any, contract: VerificationContract | None
) -> list[TypedCheck]:
    """SIP-0100 1.1: scaffold-owned ``harness_boundary`` checks for a bound qa.test task — one per
    Python test file in the stack's QA namespace, so a suite that re-derives the app boundary
    (pf-25/26: ``from app.main import app``) is rejected mechanically (the harness prompt is only
    guidance; this is the guarantee). Empty in author mode, non-qa tasks, or a stack with no
    declared boundary. Scoped to ``.py`` — ``harness_boundary`` is a Python-AST check; frontend
    ``.jsx`` tests carry their own boundary check (future)."""
    if not authors_qa_suite(task_type) or contract is None:
        return []
    stack = contract.skeleton.expander
    entry = list(harness_entry_modules(stack))
    if not entry:
        return []
    return [
        TypedCheck(
            check="harness_boundary",
            params={"file": art, "entry_modules": entry},
            id=f"scaffold-harness:{art}",
        )
        for art in plan_task.expected_artifacts
        if is_check_applicable(CHECK_HARNESS_BOUNDARY, art)
        and is_qa_test_path_for_stack(art, stack)
    ]


def _without_entry_module_imports(acceptance: list, harness: list[TypedCheck]) -> list:
    """#2572: ``acceptance`` without each authored ``import_present`` that requires importing an
    app entry module in a file ``harness`` binds the boundary onto.

    The boundary refuses that import, so no suite passes both rows: one that imports the module
    fails the boundary, and one that doesn't fails the authored row. ``cyc_898dc802e89b``'s qa
    suite added the import, disputed the boundary, and the analyzer confirmed the dispute, which
    ended the run (``contested_check``). The boundary is the row whose intent is right — the suite
    reaches the app through the scaffold's ``client`` fixture — so the authored row is dropped,
    loudly, as a derived row is (#1254). Only a row no suite can pass beside the boundary is
    dropped (``_boundary_refuses``)."""
    bound = {_normalize(c.params["file"]): c.params["entry_modules"] for c in harness}
    kept: list = []
    for criterion in acceptance:
        if isinstance(criterion, TypedCheck) and criterion.check == "import_present":
            target = _normalize(criterion.params.get("file", ""))
            module = criterion.params.get("module")
            if (
                target in bound
                and isinstance(module, str)
                and _boundary_refuses(module, criterion.params.get("symbol"), bound[target])
            ):
                logger.warning(
                    "entry_module_import_stripped file=%s module=%s — the harness boundary "
                    "bound on this file refuses importing the app entry module, so no suite "
                    "passes both rows (#2572)",
                    target,
                    module,
                )
                continue
        kept.append(criterion)
    return kept


def _boundary_refuses(module: str, symbol: Any, entry_modules: list[str]) -> bool:
    """Whether every import that satisfies ``import_present`` of ``module`` (and ``symbol``) is one
    the harness boundary refuses. The boundary reads a from-import's module without its relative
    dots, so ``from .main import x`` is ``main``. The one form it reads no module from is
    ``from . import main``, which satisfies a one-segment relative spec without a symbol (``.main``,
    ``..main``): that row can pass beside the boundary, and is kept."""
    name = module.lstrip(".")
    if module.startswith(".") and symbol is None and "." not in name:
        return False
    return names_entry_module(name, entry_modules)


def _fill_slot_signature_criteria(
    task_type: str,
    plan_task: Any,
    interface_manifest: InterfaceManifest | None,
) -> list[TypedCheck]:
    """#730 D1 / #504: scaffold-owned ``fill_slot_signature`` checks for a dev task
    authoring ``.py`` fill slots — the pf-40 report promoted to blocking. Params carry
    the seed's declared signature surface (handler name, parameter names,
    response_model), derived from the manifest via the same expander the bound record
    uses, so the evaluator needs no scaffold access. Empty for manifest-less cycles,
    non-scaffoldable stacks, non-dev tasks, and tasks that claim no ``.py`` fill slot
    (the ``.jsx`` slots are #668/D3's territory). status_code and the router
    assignment stay restore-owned (SIP-0100), deliberately outside this check."""
    if not authors_source(task_type) or interface_manifest is None:
        return []

    if not is_scaffoldable_stack(getattr(interface_manifest, "stack", "")):
        return []
    fill = {_normalize(p) for p in fill_slot_paths(interface_manifest)}
    claimed = [
        art
        for art in plan_task.expected_artifacts
        if is_check_applicable(CHECK_FILL_SLOT_SIGNATURE, art) and _normalize(art) in fill
    ]
    if not claimed:
        return []
    seeds = {_normalize(f["name"]): f["content"] for f in expand(interface_manifest)}
    checks: list[TypedCheck] = []
    for art in claimed:
        routes = declared_route_signatures(seeds.get(_normalize(art), ""))
        if routes:
            checks.append(
                TypedCheck(
                    check=CHECK_FILL_SLOT_SIGNATURE,
                    params={"file": art, "routes": routes},
                    id=f"fill-slot-signature:{art}",
                )
            )
    return checks


def _bind_plan_criteria(plan, contract):
    """#509: same deterministic binding the plan-validation gate applies —
    dispatch and validation must see one plan. Criterion linkage comes from
    the contract, never from the author's transcription."""
    if contract is None:
        return plan
    bound, notes = plan.with_contract_criteria_bound(contract)
    for note in notes:
        logger.info("criteria_auto_bound (dispatch): %s", note)
    return bound


def _apply_cycle_reasoning(
    agent_overrides: Mapping[str, Any], cycle_reasoning: str | None
) -> Mapping[str, Any]:
    """The agent's overrides with the cycle-level reasoning level layered on (#927).

    A cycle-level value WINS over the profile's. That is the point of the rung: an
    experiment says "run this cycle at this level" and should not be silently
    overruled by a profile written for ordinary use. With no cycle-level value the
    overrides are returned untouched, so the profile's own override still applies and
    a cycle that sets nothing sends nothing.
    """
    if cycle_reasoning is None:
        return agent_overrides
    return {**agent_overrides, REASONING_OVERRIDE_KEY: cycle_reasoning}


def _resolve_cycle_reasoning(cycle: Cycle) -> str | None:
    """The cycle-level reasoning level, validated, or None when unset (#927).

    #927's chain is model dial -> capability declaration -> agent override ->
    cycle/CRP override, precedence increasing left to right. This is the last rung:
    a level from the CRP's ``applied_defaults`` or the run's ``execution_overrides``,
    which lets an experiment say "run this cycle at this level" without editing the
    squad profile for every arm.

    Validated here rather than trusted. A misspelt level would otherwise reach the
    adapter and be sent as though it were real — the failure
    ``validate_reasoning_override`` already prevents for the profile-level knob — and
    it fails once at plan time rather than silently on every generation.

    Its own function because it is a property of the cycle, not of a step, and
    because inlining it pushed ``generate_task_plan`` past the complexity limit.
    """
    level = cycle.resolved_config().get(REASONING_OVERRIDE_KEY)
    if level is None:
        return None
    errors = validate_reasoning_override({REASONING_OVERRIDE_KEY: level})
    if errors:
        raise ValueError(f"cycle-level reasoning override is invalid: {errors[0]}")
    return level


@dataclass(frozen=True)
class ScenarioOperationStep:
    """#3044: a step the framework appends to run one scenario criterion. Its operation is the
    one the cycle's record offers a scenario (``operation_supply.scenario_operation``), and its
    scenario is the criterion's, frozen in the approved change request."""

    task_type: str
    role: str
    criterion_id: str
    operation: Mapping[str, str]
    operation_scenario: Mapping[str, Any]


def _scenario_operation_steps(
    cycle: Cycle, change_request: str | None
) -> tuple[ScenarioOperationStep, ...]:
    """One operation step per scenario criterion of the approved change request (#3044), in the
    request's order, appended after the plan's body has built the candidate; ``()`` for a
    request with none, or no request.

    The declaration was checked against the supplier's kept vocabulary when the proposal was
    validated, and the stored request is hash-checked on load, so its text is the frozen one.
    The provider checks it again before it runs anything. A cycle whose record offers no single
    supplier of a scenario's operation raises: the proposal's rails would have refused it."""
    if not change_request:
        return ()
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.change_request import (
        SurfaceKind,
        load_stored_change_request,
        scenario_criterion_path,
    )

    request = load_stored_change_request(change_request)
    criteria = [c for c in request.criteria if c.surface_kind is SurfaceKind.SCENARIO]
    if not criteria:
        return ()
    try:
        supplied = scenario_operation(cycle.skillset_record, skillsets.packaged_skillsets())
    except OperationSupplyError as e:
        raise CycleError(
            f"cycle {cycle.cycle_id}'s change request names scenario criteria "
            f"({', '.join(c.id for c in criteria)}), and none can be run: {e}"
        ) from e
    operation = {
        "contract": supplied.contract,
        "mode": supplied.mode,
        "role": supplied.role,
        "skillset": supplied.skillset,
        "skillset_digest": supplied.skillset_digest,
    }
    steps = []
    for c in criteria:
        assert c.scenario is not None  # the rails refuse a scenario criterion without one
        text = canonical_text(c.scenario)
        steps.append(
            ScenarioOperationStep(
                task_type=TaskType.QA_RUN_REMOTE_OPERATION,
                role=supplied.role,
                criterion_id=c.id,
                operation=operation,
                operation_scenario={
                    "scenario_id": c.scenario["scenario_id"],
                    "digest": scenario_digest(text),
                    "assertions": [a["id"] for a in c.scenario["assertions"]],
                    "named_assertion": c.scenario["named_assertion"],
                    "path": scenario_criterion_path(c.id),
                    # The framework lays it into the step's workspace at dispatch.
                    "document": text,
                },
            )
        )
    return tuple(steps)


def _scenario_step_inputs(
    step: Any, agent_id: str, implementation_artifacts: list[str]
) -> dict[str, Any]:
    """A scenario step's own inputs (SIP-0117 R4.4): what its handler runs, and the surface a
    failed assertion's repair is aimed at, as a plan task naming a contract carries them.
    ``{}`` for every other step."""
    if not isinstance(step, ScenarioOperationStep):
        return {}
    return {
        "operation": {**step.operation, "agent_id": agent_id},
        "operation_scenario": dict(step.operation_scenario),
        "implementation_artifacts": implementation_artifacts,
    }


@dataclass(frozen=True)
class _PlanFacts:
    """What every envelope of one run is built from, read once per run (#1994, the extraction
    map's §4e step 5a): the resolved config with a re-roll's rejection lifted out of it, and an
    increment's footprint, criterion files, frozen files, test scope and evaluation."""

    resolved_config: dict[str, Any]
    framing_rejection_context: Any
    footprint: tuple[str, ...] | None
    criterion_files: tuple[Any, ...]
    frozen_files: tuple[tuple[str, str], ...]
    test_scope: dict[str, list[dict[str, str]]] | None
    evaluation: _IncrementEvaluation
    #: SIP-0109 §24bv point 5: a repository-backed increment, on its campaign branch.
    on_branch: bool = False


def _plan_facts(
    cycle: Cycle,
    run: Run,
    interface_manifest: InterfaceManifest | None,
    change_request: str | None,
) -> _PlanFacts:
    # SIP-0093 PR 93.3: framing workload threads plan_authoring_contributors
    # through resolved_config so the proposer steps are added/skipped per
    # cycle config. Other workload types ignore the extra argument.
    resolved_config = cycle.resolved_config()
    # #669: a framing re-roll forwards the prior rejection on the §6.6 overrides
    # rail. It is authoring CONTEXT, not config — lift it out so resolved_config
    # stays config-shaped on every envelope, then inject it onto the
    # plan-authoring tasks only (below).
    framing_rejection_context = resolved_config.pop("framing_rejection_context", None)
    # SIP-0109 §7.3 (#1705 d): an increment cycle's footprint, for its plan authors.
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import increment_basis, plan_footprint

    # A repository-backed increment's is its approved change request's (§24bv point 5).
    footprint = plan_footprint(resolved_config, interface_manifest, change_request)
    basis = increment_basis(resolved_config)
    criterion_files = _increment_criterion_files(change_request, resolved_config)
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import increment_frozen_files

    frozen_files = increment_frozen_files(resolved_config, change_request)
    # deferred (cycle): campaigns.increment_tree loads this module
    from squadops.campaigns.increment_tree import increment_test_scope

    test_scope = increment_test_scope(resolved_config, change_request)
    _require_change_request_for_increment(run, resolved_config, change_request)
    evaluation = _increment_evaluation(run, resolved_config, change_request, interface_manifest)

    return _PlanFacts(
        resolved_config=resolved_config,
        framing_rejection_context=framing_rejection_context,
        footprint=footprint,
        criterion_files=criterion_files,
        frozen_files=frozen_files,
        test_scope=test_scope,
        evaluation=evaluation,
        on_branch=basis is not None and not basis.has_manifest,
    )


def _plan_task_acceptance(
    task_type: str,
    plan_task: Any,
    contract: VerificationContract | None,
    interface_manifest: InterfaceManifest | None,
) -> list[Any]:
    """A plan task's acceptance criteria: its own, then the eight families bound onto it, in
    order (#1994, the extraction map's §4e step 5b)."""
    # SIP-0100 1.1: scaffold-owned harness_boundary checks for bound qa.test slots, bound below.
    harness = _harness_boundary_criteria(task_type, plan_task, contract)
    acceptance = _without_entry_module_imports(_applicable_acceptance(plan_task), harness)
    # SIP-0098 98.3: in bind mode, resolve the task's criteria_refs into
    # TypedChecks (stamped with contract ids) and merge them in. The plan
    # binds by id, dispatch materializes — evaluation is unchanged. Author
    # mode (no contract / no refs) leaves acceptance_criteria as authored.
    if contract is not None and plan_task.criteria_refs:
        acceptance.extend(resolve_contract_refs(plan_task.criteria_refs, contract))
    acceptance.extend(harness)
    # #629 (A6/D2): bind contract-owned assertion-vs-contract checks onto
    # bound qa.test suite files — layer 1's authoring block is guidance,
    # this is the guarantee.
    acceptance.extend(
        _contract_assertion_criteria(task_type, plan_task, contract, interface_manifest)
    )
    # #1153: the manifest's declared field kinds, enforced on the suite's own
    # literal assertions — the free-authored counterpart of the fill kind gate.
    acceptance.extend(_assertion_kind_criteria(task_type, plan_task, contract, interface_manifest))
    # #668: the manifest's DOM anchors, enforced on the suite's own queries — the
    # anchor appendix is guidance, this is the guarantee.
    acceptance.extend(_dom_anchor_criteria(task_type, plan_task, contract, interface_manifest))
    # #668, the data-fetch half: the stack's frozen client surface, reported on the
    # suite's own mock of it — advisory this line, banked beside the verdict.
    acceptance.extend(_client_mock_surface_criteria(task_type, plan_task, contract))
    # #730 D1 / #504: scaffold-owned signature enforcement on .py fill
    # slots — the pf-40 report, promoted to blocking.
    acceptance.extend(_fill_slot_signature_criteria(task_type, plan_task, interface_manifest))
    # #3935: every link a page draws leads to a page the manifest declares.
    acceptance.extend(_page_link_criteria(plan_task, interface_manifest))
    return acceptance


def _operation_for(cycle: Cycle, plan_task: Any) -> dict[str, str]:
    """The contract a plan task names, with the skillset the cycle's record says supplies it
    and that skillset's digest as recorded (SIP-0116 §10).

    Raises when the record offers no such contract to the task's role, or holds no assignment
    for its supplier. The plan checks refuse that plan before dispatch, so reaching here
    without one is a defect to surface, never a supplier to guess.
    """
    record = cycle.skillset_record if isinstance(cycle.skillset_record, Mapping) else {}
    offer = next(
        (
            row
            for row in record.get("offered") or ()
            if (row.get("task_type"), row.get("contract"), row.get("mode") or "", row.get("role"))
            == (plan_task.task_type, plan_task.contract, plan_task.mode, plan_task.role)
        ),
        None,
    )
    assignment = next(
        (
            row
            for row in record.get("assignment") or ()
            if offer is not None
            and (row.get("role"), row.get("skillset")) == (offer.get("role"), offer.get("skillset"))
        ),
        None,
    )
    if offer is None or assignment is None or not assignment.get("digest"):
        raise CycleError(
            f"Task {plan_task.task_index} names contract `{plan_task.contract}`"
            + (f" in `{plan_task.mode}` mode" if plan_task.mode else "")
            + f" for `{plan_task.role}`, and cycle {cycle.cycle_id}'s skillset record "
            "holds no supplier for it"
        )
    return {
        "contract": plan_task.contract,
        "mode": plan_task.mode,
        "role": plan_task.role,
        "skillset": str(offer["skillset"]),
        "skillset_digest": str(assignment["digest"]),
        "agent_id": str(offer.get("agent_id") or ""),
    }


def _step_inputs(
    facts: _PlanFacts,
    *,
    cycle: Cycle,
    run: Run,
    task_type: str,
    plan_task: Any,
    agent_model: Any,
    agent_overrides: Any,
    profile_roles: Any,
    role_index: int,
    role_total: int,
    contract: VerificationContract | None,
    interface_manifest: InterfaceManifest | None,
    change_request: str | None,
    implementation_artifacts: list[Any],
    ruling_notes: str | None = None,
) -> dict:
    """One envelope's inputs, with their keys in the order an agent receives them (#1994, the
    extraction map's §4e step 5c)."""
    resolved_config, framing_rejection_context = (
        facts.resolved_config,
        facts.framing_rejection_context,
    )
    footprint, criterion_files = facts.footprint, facts.criterion_files
    frozen_files, test_scope, evaluation = facts.frozen_files, facts.test_scope, facts.evaluation
    inputs: dict = {
        "prd": cycle.prd_ref,
        "resolved_config": resolved_config,
        "config_hash": run.resolved_config_hash,
        "agent_model": agent_model,
        "agent_config_overrides": agent_overrides,
        # SIP-0086: expose active profile roles so planning handlers can
        # constrain plan role choices to what the squad actually has.
        "profile_roles": sorted(profile_roles),
    }

    inputs["role_index"] = role_index
    inputs["role_total"] = role_total

    # SIP-0086: populate subtask fields from plan
    if plan_task is not None:
        inputs["subtask_focus"] = plan_task.focus
        inputs["subtask_description"] = plan_task.description
        inputs["expected_artifacts"] = plan_task.expected_artifacts
        inputs["subtask_index"] = plan_task.task_index
        # RC2: only qa.test failures need the source-under-test surface — their
        # own artifacts are the test files, so a no-drift correction must reach
        # past them to the dev source. Dev tasks already own their source
        # artifact, so omitting the key keeps their corrections byte-identical.
        # SIP-0117 R4.4: an operation authors nothing, so a failed assertion is repaired in
        # the implementation it verified. The surface rides its envelope for the same reason.
        if authors_qa_suite(task_type) or runs_an_operation(task_type):
            inputs["implementation_artifacts"] = implementation_artifacts
        if plan_task.contract:
            # SIP-0116 §6.1: the contract and mode the task names, and who supplies them by
            # the cycle's record. The handler reads these; it never looks a supplier up.
            inputs["operation"] = _operation_for(cycle, plan_task)
        acceptance = _plan_task_acceptance(task_type, plan_task, contract, interface_manifest)
        inputs["acceptance_criteria"] = acceptance

    inject_contract_inputs(
        inputs,
        contract,
        task_type,
        interface_manifest,
        footprint,
        criterion_files,
        frozen_files,
        test_scope,
    )
    if facts.on_branch:
        inject_branch_increment_inputs(
            inputs, task_type, footprint, criterion_files, frozen_files, test_scope
        )
    _inject_rejection_context(inputs, framing_rejection_context, task_type)
    inputs.update(
        _increment_inputs(run, task_type, change_request, evaluation, test_scope, ruling_notes)
    )
    inputs.update(_criterion_file_inputs(task_type, change_request, criterion_files))
    inputs.update(_prior_cycle_inputs(resolved_config, task_type))
    return inputs


def generate_task_plan(
    cycle: Cycle,
    run: Run,
    profile: SquadProfile,
    plan: ImplementationPlan | None = None,
    contract: VerificationContract | None = None,
    interface_manifest: InterfaceManifest | None = None,
    change_request: str | None = None,
    ruling_notes: str | None = None,
) -> list[TaskEnvelope]:
    """Generate a task plan for a cycle run.

    When ``run.workload_type`` is set, selects task steps based on workload
    type (SIP-0078). Otherwise falls back to legacy ``plan_tasks`` /
    ``build_tasks`` flags from ``applied_defaults``.

    When a ``plan`` is provided (SIP-0086 / SIP-0092), the build-phase segment
    is materialized from the approved implementation plan instead of static
    ``BUILD_TASK_STEPS``. The approved plan is the build-phase contract;
    ``TaskEnvelope`` objects are its deterministic execution materialization.

    Args:
        cycle: The cycle containing experiment config.
        run: The run to generate tasks for.
        profile: The squad profile for agent resolution.
        plan: Optional approved implementation plan (SIP-0086 / SIP-0092).
        contract: Optional seeded verification contract (SIP-0098 98.3). When
            present the cycle is in bind mode: the plan is validated to *bind*
            the contract's criteria by id (net-a, raises), and each task's
            ``criteria_refs`` resolve into TypedChecks. Absent = author mode.
        change_request: An increment's approved change request, for its framing run
            (SIP-0109 §7.3) — the framed objective every framing task is shown. Required
            there, and refused anywhere else.
        ruling_notes: The notes on the ruling that approved an increment, shown to its
            framing beside its change request (#2854)

    Returns:
        Ordered list of TaskEnvelopes, one per pipeline step.
    """
    profile_roles = served_roles(profile)
    cycle_reasoning = _resolve_cycle_reasoning(cycle)

    facts = _plan_facts(cycle, run, interface_manifest, change_request)
    resolved_config, evaluation = facts.resolved_config, facts.evaluation

    if run.workload_type is not None:
        steps, builder_used = _resolve_workload_steps(
            run.workload_type,
            profile,
            profile_roles,
            resolved_config,
            source_backed=cycle.source_context is not None,
        )
    else:
        steps, builder_used = _resolve_legacy_steps(cycle, profile, profile_roles)

    # SIP-0086: replace static build steps with plan-derived steps.
    # Only applies when the step list actually contains build steps.
    has_build_steps = any(s[0] in _BUILD_TASK_TYPES for s in steps)
    _require_plan_for_instrumented_cycle(plan, has_build_steps, resolved_config)
    if plan is not None and has_build_steps:
        plan = _bind_plan_criteria(plan, contract)
        # SIP-0116 §9, SIP-0117 R4.4: the dispatch-time net for the two plan checks that read
        # the cycle's skillset record. The gates record a refusal first; this is the raising
        # backstop, so a plan that reached dispatch another way still can't name a contract
        # its squad doesn't supply.
        offered_errors = plan.validate_against_offered(cycle.skillset_record)
        offered_errors += plan.validate_operation_tasks()
        if offered_errors:
            raise CycleError(
                "Plan validation failed (skillset coverage): " + "; ".join(offered_errors)
            )
        # deferred (cycle): campaigns.increment_tree loads this module
        from squadops.campaigns.increment_tree import is_increment

        steps = _replace_build_steps_with_plan(
            steps, plan, profile, profile_roles, contract, increment=is_increment(resolved_config)
        )
        steps = list(steps) + list(_scenario_operation_steps(cycle, change_request))
    # SIP-0109 §8: after everything that builds the candidate, never before the plan's body.
    steps = list(steps) + list(evaluation.steps)

    # Shared lineage IDs for the entire plan
    correlation_id = uuid4().hex
    trace_id = uuid4().hex

    # Routing reason for build step metadata (D14)
    routing_reason = ROUTING_BUILDER_PRESENT if builder_used else ROUTING_FALLBACK_NO_BUILDER

    # RC-1 (SIP-0079): Deterministic task IDs for implementation runs.
    # RC-2 (SIP-0086): Manifest-derived IDs use -m{index}- namespace.
    # #811: FRAMING joins IMPLEMENTATION here. Replay's checkpoint translation rebinds the
    # run prefix of a deterministic id (``task-{run}-{index}-{type}``) and *raises* on
    # anything else, so a framing run whose ids were ``uuid4().hex`` could never be replayed
    # or resumed onto a new run — which is what made an operator-requested manifest revision
    # cost a full 58-minute re-execution. Ids stay unique within a run and now carry their
    # position and type, which is also what makes a checkpoint boundary selectable by task
    # type rather than by guesswork.
    #
    # #1934: every workload, not only those two. #1929's replay recognises a task a restarted
    # runtime re-dispatches by its id, so a proposal run's random ids made the re-attached
    # `strategy.propose_increment` a stranger to the agent that had already run it, and it ran
    # twice (rebuild 18, `cmp_c380058c647f`). Ids are unique within a run whatever the workload.

    envelopes: list[TaskEnvelope] = []
    prev_task_id: str | None = None

    # #94: resolve each step's agent once and count per-agent (≈ per-role, since
    # the squad maps one agent to one role) so the Prefect label can read
    # "{agent}[{n}/{total}]" — position within that agent's work, not a global
    # index. ``lane_seen`` advances in dispatch order to give the 1-based n.
    step_resolutions = [
        resolve_agent_config(s[1] if isinstance(s, tuple) else s.role, profile) for s in steps
    ]
    lane_totals = Counter(r.agent_id for r in step_resolutions)
    lane_seen: dict[str, int] = {}

    # RC2 (pf-24): the plan's implementation source surface — every
    # development.develop task's expected_artifacts. Threaded onto qa.test envelopes
    # (below) so a no-drift qa.test correction can retarget the source under test
    # (package-scoped in _resolve_repair_target) instead of only re-emitting the
    # test file, which orphaned the buggy source (missing /api prefix in main.py)
    # and exhausted the loop. A static plan fact, computed once.
    implementation_artifacts = [
        artifact
        for s in steps
        if not isinstance(s, tuple) and authors_source(getattr(s, "task_type", None))
        for artifact in (getattr(s, "expected_artifacts", None) or [])
    ]

    for step_index, step in enumerate(steps):
        # Steps are (task_type, role) tuples, PlanTask objects, or scenario steps (#3044)
        if isinstance(step, tuple):
            (task_type, role), plan_task = step, None
        else:
            task_type, role = step.task_type, step.role
            plan_task = None if isinstance(step, ScenarioOperationStep) else step

        # Determine task ID
        if plan_task is not None:
            # SIP-0086 RC-2: deterministic plan-task namespace
            task_id = f"task-{run.run_id[:12]}-m{plan_task.task_index:03d}-{task_type}"
        else:
            task_id = f"task-{run.run_id[:12]}-{step_index:03d}-{task_type}"

        pulse_id = uuid4().hex
        span_id = uuid4().hex
        causation_id = prev_task_id or correlation_id

        resolved = step_resolutions[step_index]
        agent_id = resolved.agent_id
        agent_model = resolved.model
        agent_overrides = _apply_cycle_reasoning(resolved.config_overrides, cycle_reasoning)

        metadata: dict = {
            "step_index": step_index,
            "role": role,
        }

        # Add routing_reason only on build step envelopes
        if task_type in _BUILD_TASK_TYPES:
            metadata["routing_reason"] = routing_reason

        # #94: per-agent position/total for the Prefect "{agent}[{n}/{total}]" label
        lane_seen[agent_id] = lane_seen.get(agent_id, 0) + 1
        inputs = _step_inputs(
            facts,
            cycle=cycle,
            run=run,
            task_type=task_type,
            plan_task=plan_task,
            agent_model=agent_model,
            agent_overrides=agent_overrides,
            profile_roles=profile_roles,
            role_index=lane_seen[agent_id],
            role_total=lane_totals[agent_id],
            contract=contract,
            interface_manifest=interface_manifest,
            change_request=change_request,
            implementation_artifacts=implementation_artifacts,
            ruling_notes=ruling_notes,
        )
        inputs.update(_scenario_step_inputs(step, agent_id, implementation_artifacts))

        envelope = TaskEnvelope(
            task_id=task_id,
            agent_id=agent_id,
            cycle_id=cycle.cycle_id,
            pulse_id=pulse_id,
            project_id=cycle.project_id,
            task_type=task_type,
            correlation_id=correlation_id,
            causation_id=causation_id,
            trace_id=trace_id,
            span_id=span_id,
            inputs=inputs,
            metadata=metadata,
        )
        envelopes.append(envelope)
        prev_task_id = task_id

    # #392: a builder deliverable needs an explicit build_profile — there is no
    # useful default (a builder must not assemble for an assumed stack, and the
    # #291 completeness gate would otherwise check the wrong profile's required
    # files). Reject at plan generation, the single point where builder-in-play
    # is known with config in hand — before any builder task is dispatched.
    if plan_has_builder_task(envelopes) and not resolved_config.get("build_profile"):
        raise CycleError(
            "build_profile is required when the plan includes a builder task, but none "
            "was configured. Set build_profile in the cycle request profile — there is "
            "no default (a builder must not assemble for an assumed stack)."
        )

    _attach_unbound_contract_criteria(envelopes, plan, contract)

    return envelopes


def _attach_unbound_contract_criteria(
    envelopes: list[TaskEnvelope],
    plan: ImplementationPlan | None,
    contract: VerificationContract | None,
) -> None:
    """Attach every contract criterion no plan task bound to the tail qa.test (#509).

    The bind nets key on exact string matches between LLM-authored plan fields
    (``expected_artifacts``, typed-check ``file`` params) and contract fill paths,
    so a plan that names a covered file differently binds nothing for it and
    sails through — criterion coverage then varies roll to roll with plan
    authoring (criteria_total went 3 → 1 → 1 across identical contracts in the
    night rolls). The contract, not the plan, is the last word on verification:
    the residue resolves into criterion-stamped TypedChecks on the final qa.test
    envelope, where the assembled workspace is complete — so every criterion
    produces an evidence row with its ``criterion_id`` on every roll. Bound
    criteria keep their item-level attachment (better repair locality); this is
    the deterministic floor, not a replacement for binding.
    """
    if contract is None:
        return
    bound: set[str] = set()
    if plan is not None:
        for task in plan.tasks:
            bound.update(task.criteria_refs)
    residue = [rid for rid in contract.criterion_index() if rid not in bound]
    if not residue:
        return
    tail_qa = next((e for e in reversed(envelopes) if authors_qa_suite(e.task_type)), None)
    if tail_qa is None:
        return
    existing = list(tail_qa.inputs.get("acceptance_criteria") or [])
    existing.extend(resolve_contract_refs(residue, contract))
    tail_qa.inputs["acceptance_criteria"] = existing


def _validate_plan_against_contract(plan: ImplementationPlan, contract: VerificationContract):
    """Bind-mode dispatch nets: every contract-gated plan validator, raising
    ``CycleError`` on the first failing category (same backstop contract as the
    contract-free nets in ``_replace_build_steps_with_plan``)."""
    ref_errors = plan.validate_criteria_refs(contract)
    if ref_errors:
        raise CycleError("Plan validation failed (contract binding): " + "; ".join(ref_errors))
    # pf-39: a qa.test task declaring scaffold-/dev-owned files as its expected
    # artifacts is unsatisfiable (write authorization refuses the emission) and
    # misdirects any repair scoped to it. Same referent as write authorization,
    # applied at authoring time.
    ownership_errors = plan.validate_qa_artifact_ownership(contract)
    if ownership_errors:
        raise CycleError(
            "Plan validation failed (qa artifact ownership): " + "; ".join(ownership_errors)
        )
    # #658: the same referent for every other role — frozen files are
    # claimable by nobody (fay-12's dev task on the frozen api.js slipped
    # between the qa net and the typed-criteria frozen rule).
    frozen_ownership_errors = plan.validate_frozen_artifact_ownership(contract)
    if frozen_ownership_errors:
        raise CycleError(
            "Plan validation failed (frozen artifact ownership): "
            + "; ".join(frozen_ownership_errors)
        )
    # #671: an import_present requiring a module the scaffold surface cannot
    # provide (fay-17's app.routes) is unwinnable by construction — the
    # surface is closed, so absence is provable at authoring time.
    module_errors = plan.validate_module_existence(contract)
    if module_errors:
        raise CycleError("Plan validation failed (module existence): " + "; ".join(module_errors))
    # pf-31 Fix A3: warning-only prose-vs-contract conflict lint, surfaced for
    # the gate reviewer (never a rejection — reverted-#552 lesson).
    for warning in plan.lint_prose_contract_conflicts(contract):
        logger.warning("Plan prose/contract conflict: %s", warning)


def _require_plan_for_instrumented_cycle(
    plan: ImplementationPlan | None, has_build_steps: bool, resolved_config: dict
) -> None:
    """#424: refuse the static-step fallback when the plan IS the instrument.

    For a profile with ``typed_acceptance``/``implementation_plan``, a missing
    plan must never degrade to static steps — the run would spend itself with
    its instrumentation contract silently absent, caught only by the SIP-0096
    required-check throttle at the very end (cyc_7d2f505e5e8f). Raising here is
    the dispatch backstop (the #291/#392 precedent, single point with config in
    hand); the workload-gate net records the graceful rejection first.
    """
    if plan is not None or not has_build_steps:
        return
    if not (resolved_config.get("implementation_plan") or resolved_config.get("typed_acceptance")):
        return
    raise CycleError(
        "implementation plan required but absent: this cycle's profile sets "
        "typed_acceptance/implementation_plan, so its instrumentation contract "
        "lives in the authored plan — plan authoring collapsed (or the plan "
        "artifact was not forwarded), and falling back to static task steps "
        "would run the cycle with that contract silently absent."
    )


def _replace_build_steps_with_plan(
    steps: list,
    plan: ImplementationPlan,
    profile: SquadProfile,
    profile_roles: set[str],
    contract: VerificationContract | None = None,
    *,
    increment: bool = False,
) -> list:
    """Replace static build steps with plan-derived PlanTask objects.

    Preserves planning steps; only the build-phase segment is replaced.
    Validates that all plan roles exist in the profile.

    ``increment`` (#3179): an increment's suites are its plan's. Each criterion with a test file
    has a plan task that authors it, which the plan gate requires
    (``validate_increment_criterion_files``), and each scenario criterion has the framework's
    play. So a plan that authors no suite has none to author, and the workload's own suite step
    isn't re-appended for it.
    """
    # Validate plan roles against profile
    errors = plan.validate_against_profile(profile)
    if errors:
        raise CycleError(
            f"Plan validation failed against profile '{profile.profile_id}': " + "; ".join(errors)
        )

    # #464 dispatch-time net: fires for every plan-driven run regardless of
    # gate shape — the gate-time checks only ever add an earlier rejection.
    scope_errors = plan.validate_criteria_scope()
    if scope_errors:
        raise CycleError("Plan validation failed (criteria scope): " + "; ".join(scope_errors))

    # #645 dispatch-time nets (contract-independent, same raising backstop
    # pattern): unexecutable command checks and directory-shaped expected
    # artifacts are both provable at authoring time and unwinnable at runtime.
    command_errors = plan.validate_command_checks()
    if command_errors:
        raise CycleError("Plan validation failed (command checks): " + "; ".join(command_errors))
    shape_errors = plan.validate_expected_artifact_shapes()
    if shape_errors:
        raise CycleError("Plan validation failed (expected artifacts): " + "; ".join(shape_errors))
    # #673: two tasks claiming the same expected artifact alias themselves onto
    # one file's fate — repairs mis-scope and last-wins ordering decides whose
    # emission ships (fay-18's dual-claimed test suite).
    duplicate_errors = plan.validate_unique_expected_artifacts()
    if duplicate_errors:
        raise CycleError(
            "Plan validation failed (duplicate expected artifacts): " + "; ".join(duplicate_errors)
        )
    # #1912: the raising backstop for a qa.test task that declares no suite.
    suiteless_errors = plan.validate_qa_tasks_author_a_suite()
    if suiteless_errors:
        raise CycleError(
            "Plan validation failed (qa task authors no suite): " + "; ".join(suiteless_errors)
        )

    # SIP-0098 98.3 bind-mode dispatch net: when a contract is seeded, the plan
    # must bind the contract's covered-file criteria by id rather than author
    # them. This is the raising backstop; the gate-time net records the graceful
    # #473 rejection first. Contract absent = author mode = no-op.
    if contract is not None:
        _validate_plan_against_contract(plan, contract)

    # Remove static build steps, keep everything else (planning steps)
    static_build_types = {s[0] for s in BUILD_TASK_STEPS} | {
        s[0] for s in BUILDER_ASSEMBLY_TASK_STEPS
    }
    non_build_steps = [s for s in steps if s[0] not in static_build_types]

    # Re-append the workload-invariant tail (#439): assembly/verification
    # steps survive substitution unless the plan authored its own task of
    # that type (which then stands in).
    #
    # Ordering is workload-owned, not plan-owned (#458): plan-authored
    # invariant tasks keep their titles/criteria but move to the tail in
    # canonical order, after every mutation-producing task — otherwise an
    # assembly (or assembly repair) can postdate all test evidence.
    plan_task_types = {t.task_type for t in plan.tasks}
    plan_body = [t for t in plan.tasks if t.task_type not in _WORKLOAD_INVARIANT_TASK_TYPES]

    invariant_tail: list = []
    for task_type in _WORKLOAD_INVARIANT_TAIL_ORDER:
        if task_type in plan_task_types:
            invariant_tail.extend(t for t in plan.tasks if t.task_type == task_type)
        elif increment and authors_qa_suite(task_type):
            # #3179: on a scenario-only increment the workload's step had no file to author and
            # no task to scope its prompt, which then showed every source file of the product
            # (570,726 tokens against a 65,536 window, ``run_178243ba831b``).
            continue
        else:
            invariant_tail.extend(s for s in steps if s[0] == task_type)

    # Append plan tasks (PlanTask objects, not tuples), then the tail
    return non_build_steps + plan_body + invariant_tail
