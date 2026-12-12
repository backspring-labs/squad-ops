"""Task-type identifiers — strings at the boundary, constants at the core (#559).

Every dispatched task type, single-sourced. The convention this module exists to hold
the codebase to:

1. **Strings at the boundary.** ``task_type`` stays a plain string on the wire — RabbitMQ
   envelopes, Postgres rows, Prefect task names, YAML profiles and contract manifests.
   ``TaskType`` is a ``StrEnum``, so a member *is* its wire string: no serialization
   change, and ``"qa.test" == TaskType.QA_TEST`` holds wherever a boundary hands one in.
2. **Constants at the core.** Core-side comparisons and table keys use the member. A typo
   is an ``AttributeError`` at import; a rename is one line here.
3. **Properties over identity.** When orchestration treats some steps differently, the
   distinguishing property is declared here, next to the member, and the loop consults it.
   ``if task_type == TaskType.X`` in orchestration code is the review smell; the property
   (or a dispatch-table row) is the fix — an identity check names one instance, a property
   names the kind, and the next task type of that kind is covered without knowing about the
   special case.
4. **Tables over chains.** Type-keyed dispatch goes through a declarative mapping consulted
   at one point (``task_plan.repair_steps_for``'s shape), never an ``if``/``elif`` chain.

Guarded by ``tests/unit/architecture/test_task_type_literals_live_at_the_boundary.py``: a
task-type literal in ``src/`` or ``adapters/`` outside this module fails CI.
"""

from __future__ import annotations

from enum import StrEnum


class TaskType(StrEnum):
    """Every task type the framework dispatches, by the string that names it on the wire."""

    # --- strategy (strat) ---
    STRATEGY_ANALYZE_PRD = "strategy.analyze_prd"
    STRATEGY_FRAME_OBJECTIVE = "strategy.frame_objective"
    STRATEGY_PROPOSE_PLAN_GUIDANCE = "strategy.propose_plan_guidance"
    STRATEGY_CORRECTIVE_PLAN = "strategy.corrective_plan"
    # SIP-0109 §9.1: the proposal run's one task — the only one that authors a change request.
    STRATEGY_PROPOSE_INCREMENT = "strategy.propose_increment"

    # --- development (dev) ---
    DEVELOPMENT_DESIGN = "development.design"
    DEVELOPMENT_DESIGN_PLAN = "development.design_plan"
    DEVELOPMENT_AUTHOR_MANIFEST = "development.author_manifest"
    DEVELOPMENT_PROPOSE_PLAN_TASKS = "development.propose_plan_tasks"
    DEVELOPMENT_DEVELOP = "development.develop"
    DEVELOPMENT_REPAIR = "development.repair"
    DEVELOPMENT_CORRECTION_REPAIR = "development.correction_repair"

    # --- qa ---
    QA_DEFINE_TEST_STRATEGY = "qa.define_test_strategy"
    QA_PROPOSE_PLAN_TASKS = "qa.propose_plan_tasks"
    QA_TEST = "qa.test"
    QA_TEST_REPAIR = "qa.test_repair"
    QA_VALIDATE = "qa.validate"
    QA_VALIDATE_REFINEMENT = "qa.validate_refinement"
    QA_ASSESS_OUTCOMES = "qa.assess_outcomes"
    #: SIP-0109 §8: an increment's acceptance, run on the stack's runner — deterministic, no model.
    QA_EVALUATE_INCREMENT = "qa.evaluate_increment"
    #: SIP-0117 R4.4: a verification run by an operation behind the remote-execution port,
    #: named in a plan by its capability contract and mode. Engine-neutral: the operation is a
    #: provider's, behind an adapter. Plannable, and outside the base set.
    QA_RUN_REMOTE_OPERATION = "qa.run_remote_operation"

    # --- builder ---
    BUILDER_ASSEMBLE = "builder.assemble"
    BUILDER_ASSEMBLE_REPAIR = "builder.assemble_repair"

    # --- governance (lead) ---
    GOVERNANCE_PREPARE_PLAN_AUTHORING_BRIEF = "governance.prepare_plan_authoring_brief"
    GOVERNANCE_MERGE_PLAN = "governance.merge_plan"
    GOVERNANCE_REVIEW_PLAN = "governance.review_plan"
    GOVERNANCE_INCORPORATE_FEEDBACK = "governance.incorporate_feedback"
    GOVERNANCE_DEFINE_DONE = "governance.define_done"
    GOVERNANCE_REVIEW = "governance.review"
    GOVERNANCE_CORRECTION_DECISION = "governance.correction_decision"
    GOVERNANCE_ROOT_CAUSE_ANALYSIS = "governance.root_cause_analysis"
    GOVERNANCE_CLOSEOUT_DECISION = "governance.closeout_decision"
    GOVERNANCE_PUBLISH_HANDOFF = "governance.publish_handoff"

    # --- data (analytics) ---
    DATA_RESEARCH_CONTEXT = "data.research_context"
    DATA_ANALYZE_FAILURE = "data.analyze_failure"
    DATA_ANALYZE_VERIFICATION = "data.analyze_verification"
    DATA_GATHER_EVIDENCE = "data.gather_evidence"
    DATA_CLASSIFY_UNRESOLVED = "data.classify_unresolved"
    DATA_REPORT = "data.report"
    # SIP-0058 reference workloads — contract manifests without a handler class.
    DATA_COLLECT_CYCLE_SNAPSHOT = "data.collect_cycle_snapshot"
    DATA_PROFILE_CYCLE_METRICS = "data.profile_cycle_metrics"
    DATA_COMPOSE_CYCLE_SUMMARY = "data.compose_cycle_summary"

    # --- memory ---
    # SIP-0110 §5av (#3205): an authoring replay, run on the agent of the envelopes' role. Sent
    # by the runtime's replay service and never planned: no step list holds it.
    MEMORY_REPLAY_AUTHORING = "memory.replay_authoring"

    # --- properties: the kind of step, declared once beside the members (rule 3) ---

    @property
    def plannable(self) -> bool:
        """A planner may put a task of this type in an implementation plan (SIP-0116 §6.3).

        Being plannable makes a type *eligible*, never offered: a cycle's planner is offered
        the base set's types, plus those its requirements name through a capability contract
        that its routed agent supplies. A new plannable type is its own proposal, with its
        handler, expected artifacts, footprint rules, correction mapping and verifier seams."""
        return self in _PLANNABLE

    @property
    def authors_qa_suite(self) -> bool:
        """The step whose emission IS the qa suite — the one the typed suite checks bind to,
        whose expected artifacts must match the test-file patterns, and whose corrections
        must reach past its own files to the dev source."""
        return self is TaskType.QA_TEST

    @property
    def first_call_keeps_reasoning_short(self) -> bool:
        """The steps whose first call is told to keep its reasoning short, as the cut-off re-ask
        is (the 2.5 plan's D12, #2253): the qa suite's author and its repair, the two whose p95
        output was the cap. The note was measured on the first call only, so it goes there only."""
        return self in (TaskType.QA_TEST, TaskType.QA_TEST_REPAIR)

    @property
    def authors_source(self) -> bool:
        """The step whose emission is the application source under test."""
        return self is TaskType.DEVELOPMENT_DEVELOP

    @property
    def authors_plan(self) -> bool:
        """The steps whose emission is the implementation plan, or a part of it: the dev and qa
        proposers and the merger, which authors it alone when no proposer runs (#846)."""
        return self in (
            TaskType.DEVELOPMENT_PROPOSE_PLAN_TASKS,
            TaskType.QA_PROPOSE_PLAN_TASKS,
            TaskType.GOVERNANCE_MERGE_PLAN,
        )

    @property
    def fails_without_correction(self) -> bool:
        """A failure here aborts the run rather than entering the correction loop.

        - **The definition of done** (D9): it is the thing correction would be judged against.
        - **The increment's proposal** (SIP-0109 §9.1, #2212): its output is a change request the
          proposal rails judge. A repair is a developer's edit to source, so it cannot satisfy the
          rails, and nothing re-runs them. A refused proposal is a failed proposal run: the
          campaign proposes again, and the failure past ``max_proposal_run_retries`` in a row
          pauses it for the owner (SIP-0109 §24bn).
        """
        return self in (TaskType.GOVERNANCE_DEFINE_DONE, TaskType.STRATEGY_PROPOSE_INCREMENT)

    @property
    def corrects_only_executed_failures(self) -> bool:
        """A failure here enters the correction loop only when a check executed and failed
        (SIP-0117 R4.4, R5.1).

        A remote operation is repaired by changing the application it verified. That is a
        remedy for one thing: an assertion that ran and was wrong. An operation that didn't
        run, a supplier the deployment can't vouch for, or a provider that raised has no
        application defect to repair, so that failure ends the run, named, and never becomes
        a developer's edit.
        """
        return self is TaskType.QA_RUN_REMOTE_OPERATION

    @property
    def runs_an_operation(self) -> bool:
        """The step runs a provider's operation and authors nothing (SIP-0117 R4.4): its
        artifacts are the operation's evidence, named by the handler, so a plan task of this
        type declares no expected artifacts and claims no file."""
        return self is TaskType.QA_RUN_REMOTE_OPERATION

    @property
    def repairs_qa_suite(self) -> bool:
        """The repair that revises a qa suite. Its prompt alone is shown the failing cases with
        their frames and the code the suite calls, so the handler renders those sections for
        this kind and the prompt budget counts them for it and for no other repair (#3489)."""
        return self is TaskType.QA_TEST_REPAIR

    @property
    def shown_outcome_evidence(self) -> bool:
        """The one step shown its campaign's outcome evidence: the increment's proposal, which
        chooses the gap the next increment closes (SIP-0113 §4.5). No other role is shown a goal
        (§10t ruling 1)."""
        return self is TaskType.STRATEGY_PROPOSE_INCREMENT

    @property
    def authors_change_request(self) -> bool:
        """The one step that authors a campaign increment's change request (SIP-0109 §3: only
        the strategy role proposes). On a repository-backed Project it alone is given the
        proposal's input: the head, the derived profile, the previous verification and the
        requirements source (§24bv point 5)."""
        return self is TaskType.STRATEGY_PROPOSE_INCREMENT

    @property
    def deletion_grant(self) -> DeletionGrant | None:
        """What this step may remove from a source-backed run's product (#2612, SIP-0112 H.23):
        ``PRODUCT`` for the steps that author its source, ``TESTS`` for the steps that author its
        suite alone, ``None`` for every other step, whose deletion form is refused by name."""
        return _DELETION_GRANTS.get(self)

    @property
    def domain(self) -> str:
        """The dotted prefix — the role family that owns the step."""
        return self.value.split(".", 1)[0]

    @property
    def emits_required_files(self) -> bool:
        """The steps whose emission carries the framework's ``required_files`` spine row —
        the builder's assembly and its repair (#291, #399). The row is theirs by contract,
        not by whether a given attempt got far enough to write it: a contentless attempt
        writes no rows, and the accepted patch still owes the row on the patched set
        (#1364)."""
        return self.domain == "builder"


#: The plannable task types: the base set's three, and SIP-0117's ``qa.run_remote_operation``,
#: which no base set holds. A cycle is offered it only through a capability contract its
#: requirements name (SIP-0116 §6.3).
_PLANNABLE: frozenset[TaskType] = frozenset(
    {
        TaskType.DEVELOPMENT_DEVELOP,
        TaskType.QA_TEST,
        TaskType.BUILDER_ASSEMBLE,
        TaskType.QA_RUN_REMOTE_OPERATION,
    }
)


class DeletionGrant(StrEnum):
    """The files a step's deletion form may remove (#2612)."""

    #: Any text file of the product's tree the task's view lists.
    PRODUCT = "product_file"
    #: Only a file one of the product's own test runners holds as a test.
    TESTS = "product_test"


_DELETION_GRANTS: dict[TaskType, DeletionGrant] = {
    TaskType.DEVELOPMENT_DEVELOP: DeletionGrant.PRODUCT,
    TaskType.DEVELOPMENT_CORRECTION_REPAIR: DeletionGrant.PRODUCT,
    TaskType.QA_TEST: DeletionGrant.TESTS,
    TaskType.QA_TEST_REPAIR: DeletionGrant.TESTS,
}


def deletion_grant(task_type: object) -> DeletionGrant | None:
    """``TaskType.deletion_grant`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return member.deletion_grant if member else None


def _member_or_none(value: object) -> TaskType | None:
    try:
        return TaskType(str(value))
    except ValueError:
        return None


def corrects_only_executed_failures(task_type: object) -> bool:
    """``TaskType.corrects_only_executed_failures`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.corrects_only_executed_failures)


def runs_an_operation(task_type: object) -> bool:
    """``TaskType.runs_an_operation`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.runs_an_operation)


def plannable(task_type: object) -> bool:
    """``TaskType.plannable`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.plannable)


def authors_qa_suite(task_type: object) -> bool:
    """``TaskType.authors_qa_suite`` for a value that may be a raw string; an unknown
    type is not the qa suite author rather than an error, since plan task types arrive
    from the planner and the caller's question is about the kind, not validity."""
    member = _member_or_none(task_type)
    return bool(member and member.authors_qa_suite)


def first_call_keeps_reasoning_short(task_type: object) -> bool:
    """``TaskType.first_call_keeps_reasoning_short`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.first_call_keeps_reasoning_short)


def authors_source(task_type: object) -> bool:
    """``TaskType.authors_source`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.authors_source)


def authors_plan(task_type: object) -> bool:
    """``TaskType.authors_plan`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.authors_plan)


def fails_without_correction(task_type: object) -> bool:
    """``TaskType.fails_without_correction`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.fails_without_correction)


def repairs_qa_suite(task_type: object) -> bool:
    """``TaskType.repairs_qa_suite`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.repairs_qa_suite)


def shown_outcome_evidence(task_type: object) -> bool:
    """``TaskType.shown_outcome_evidence`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.shown_outcome_evidence)


def authors_change_request(task_type: object) -> bool:
    """``TaskType.authors_change_request`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.authors_change_request)


def emits_required_files(task_type: object) -> bool:
    """``TaskType.emits_required_files`` for a value that may be a raw string."""
    member = _member_or_none(task_type)
    return bool(member and member.emits_required_files)


def task_type_of(value: str) -> TaskType:
    """The member for a wire string, or ``ValueError`` naming the unknown type.

    The boundary's one translation point: a string arriving from a profile, an envelope
    or a row becomes a member here, and an unknown one is refused rather than carried."""
    return TaskType(value)
