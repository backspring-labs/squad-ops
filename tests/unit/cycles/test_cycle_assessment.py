"""SIP-0108 §4.1 (a) — the cycle assessment, a pure projection over the durable record.

Each test names what it catches: an unaskable indicator written as a zero, an observed value
citing nothing, an attribution chosen from evidence that does not support it, or an identity that
moves when nothing about the evidence did.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from squadops.cycles.cycle_assessment import (
    ASSESSMENT_VERSION,
    UNRECORDED_CHECK_LOCUS,
    UNRECORDED_PROOFS,
    UNRECORDED_ROUND_FAILURE_EVENTS,
    ArtifactRecord,
    AssessorIdentity,
    CycleEvidence,
    EvidenceRef,
    GateDecisionRecord,
    IndicatorState,
    RefKind,
    RejectionRecord,
    RunRecord,
    TerminationRecord,
    assess,
    attribution_from_events,
    failure_events,
)
from squadops.cycles.failure_attribution import (
    ATTRIBUTION_REGISTRY_VERSION,
    AttributionClass,
    TerminalKind,
)
from squadops.cycles.failure_evidence import FailureEvidenceCategory
from squadops.cycles.llm_usage import RunUsage, UsageTotals
from squadops.cycles.run_loop_summary import (
    AbsentEmission,
    MovementRecord,
    RefundedRound,
    RunLoopSummary,
)
from squadops.cycles.run_loop_summary import RunTerminalDecision as Decision
from squadops.cycles.task_outcome import CorrectionTerminationReason
from squadops.cycles.task_times import TaskTimes
from squadops.cycles.verification_integrity import (
    CycleOutcome,
    NotExecutedReason,
    RunVerdict,
    UnverifiedCheck,
)

pytestmark = [pytest.mark.domain_orchestration]

T0 = datetime(2026, 9, 14, 12, 0, tzinfo=UTC)
ASSESSOR = AssessorIdentity(framework_version="1.7.5", git_sha="d1e52082")


def _run(run_id, number, workload, status="completed", seconds=600, gates=()):
    return RunRecord(
        run_id=run_id,
        run_number=number,
        workload_type=workload,
        status=status,
        started_at=T0,
        finished_at=T0 + timedelta(seconds=seconds) if seconds is not None else None,
        gate_decisions=tuple(gates),
    )


def _summary(
    calls=4,
    prompt=100,
    terminal=None,
    refunds=(),
    movements=(),
    unreported=(),
    round_failures=(),
    absent_emissions=(),
):
    return RunLoopSummary(
        run_id="",
        usage=RunUsage(
            by_task_type={"qa.test": UsageTotals(calls=calls, prompt_tokens=prompt)},
            tasks_reported=1,
            tasks_unreported=tuple(unreported),
        ),
        refunded_rounds=tuple(refunds),
        movements=tuple(movements),
        terminal=terminal,
        round_failures=round_failures,
        absent_emissions=absent_emissions,
    )


def _outcome(verdict=RunVerdict.ACCEPTED, failed=(), unverified=(), runs=2, criteria=(3, 3)):
    return CycleOutcome(
        verdict=verdict,
        verified=("tests_pass",),
        failed=tuple(failed),
        unverified=tuple(unverified),
        run_count=runs,
        criteria_verified=tuple(f"c{i}" for i in range(criteria[0])),
        criteria_total=tuple(f"c{i}" for i in range(criteria[1])),
    )


def _accepted_cycle() -> tuple[CycleOutcome, CycleEvidence]:
    evidence = CycleEvidence(
        cycle_id="cyc_1",
        runs=(_run("run_f1", 1, "framing"), _run("run_i1", 2, "implementation", seconds=1800)),
        verification_summary_runs=("run_f1", "run_i1"),
        loop_summaries={
            "run_f1": _summary(calls=3, prompt=50),
            "run_i1": _summary(
                calls=9,
                prompt=900,
                terminal=Decision(kind=TerminalKind.COMPLETED),
                refunds=(RefundedRound("t-qa", 0, "empty_repair_emission", ("empty",)),),
                movements=(MovementRecord("t-qa", 0, "new"),),
            ),
        },
        artifacts=(
            ArtifactRecord("art_dec", "run_i1", "document", "governance.correction_decision"),
            ArtifactRecord("art_src", "run_i1", "source", "development.develop"),
        ),
    )
    return _outcome(), evidence


def _assessed_with(framing: TaskTimes | None, build: TaskTimes | None, drop: bool = False):
    """The accepted cycle, its framing run's row and its build run's holding these task times;
    ``drop`` takes the framing run's row away altogether."""
    outcome, evidence = _accepted_cycle()
    rows = {
        run_id: replace(evidence.loop_summaries[run_id], task_times=times)
        for run_id, times in (("run_f1", framing), ("run_i1", build))
        if not (drop and run_id == "run_f1")
    }
    return assess(outcome, replace(evidence, loop_summaries=rows), assessor=ASSESSOR)


class TestFourDimensions:
    def test_calls_that_used_their_output_budget_are_named_by_task_type(self):
        """#3494, #3499. Bugs caught: the count left on the wire and never read at a cycle's
        close, so 18 of 24 is read from a container's log again; a task type with none listed
        as noise; or two runs' counts for one task type not summed."""
        outcome, evidence = _accepted_cycle()
        spent = UsageTotals(calls=6, ended_at_budget=4, wrote_nothing=3)
        summaries = dict(evidence.loop_summaries)
        for run_id in summaries:
            usage = summaries[run_id].usage
            summaries[run_id] = replace(
                summaries[run_id],
                usage=replace(
                    usage, by_task_type={**usage.by_task_type, "strategy.propose_increment": spent}
                ),
            )

        assessment = assess(outcome, replace(evidence, loop_summaries=summaries), assessor=ASSESSOR)

        assert assessment.indicator("llm_calls").value == {
            "calls": 24,
            "failed_calls": 0,
            "tasks_unreported": [],
            "output_budget_by_task_type": {
                "strategy.propose_increment": {
                    "calls": 12,
                    "ended_at_budget": 8,
                    "wrote_nothing": 6,
                }
            },
        }

    def test_each_runs_task_time_is_read_beside_its_wall_clock(self):
        """#3356. Bugs caught: the times kept on the row and read nowhere, or two runs' times
        added into one, where the chain of one can't follow the chain of the other."""
        framing, build = TaskTimes(2, 500.0, 500.0), TaskTimes(9, 1500.0, 1100.5)

        assessment = _assessed_with(framing, build)

        read = assessment.indicator("task_seconds_by_run")
        assert read.value == {
            "run_f1": {"tasks": 2, "summed_seconds": 500.0, "critical_path_seconds": 500.0},
            "run_i1": {"tasks": 9, "summed_seconds": 1500.0, "critical_path_seconds": 1100.5},
        }
        assert read.refs == (
            EvidenceRef(RefKind.RUN_SUMMARY, "run_f1"),
            EvidenceRef(RefKind.RUN_SUMMARY, "run_i1"),
        )

    def test_a_cycle_whose_runs_were_never_timed_is_assessed_as_it_was(self):
        """Bug caught: every stored cycle's assessment gaining a line that says it has no line."""
        outcome, evidence = _accepted_cycle()

        assessment = assess(outcome, evidence, assessor=ASSESSOR)

        assert "task_seconds_by_run" not in {i.name for i in assessment.efficiency}

    @pytest.mark.parametrize(
        ("drop_the_other_row", "reason"),
        [
            (False, "run_summary_predates_capture: run_f1"),
            (True, "no_run_summary: run_f1"),
        ],
        ids=["the-other-predates", "the-other-has-no-row"],
    )
    def test_a_cycle_timed_in_part_is_not_given_one_runs_time_as_its_own(
        self, drop_the_other_row, reason
    ):
        """Bug caught: a cycle across a deploy, one run timed and one not, read as the one."""
        assessment = _assessed_with(None, TaskTimes(9, 1500.0, 1100.5), drop=drop_the_other_row)

        read = assessment.indicator("task_seconds_by_run")
        assert (read.state, read.value) == (IndicatorState.UNASKABLE, None)
        assert read.reason == reason

    def test_every_observed_indicator_cites_the_record_it_read(self):
        """Bug caught: a value with no reference — nothing a reader could resolve it against."""
        assessment = assess(*_accepted_cycle(), assessor=ASSESSOR)

        for group in (
            assessment.outcome,
            assessment.quality,
            assessment.coordination,
            assessment.efficiency,
        ):
            for ind in group:
                if ind.state == IndicatorState.OBSERVED:
                    assert ind.refs, ind.name
        assert assessment.indicator("verdict").value == "accepted"
        assert assessment.indicator("criteria_coverage").value == {"verified": 3, "total": 3}
        assert assessment.indicator("correction_rounds").value == 1
        assert assessment.indicator("correction_rounds").refs == (
            EvidenceRef(RefKind.ARTIFACT, "art_dec"),
        )
        assert assessment.indicator("wall_clock_seconds").value == 2400
        assert assessment.indicator("llm_calls").value == {
            "calls": 12,
            "failed_calls": 0,
            "tasks_unreported": [],
        }
        assert assessment.indicator("tokens_by_run").value["run_i1"]["prompt"] == 900
        assert assessment.indicator("refunded_rounds").refs == (
            EvidenceRef(RefKind.RUN_SUMMARY, "run_i1"),
        )
        assert assessment.indicator("verified_functional").state == IndicatorState.UNASKABLE
        assert (assessment.assessment_version, assessment.attribution_registry_version) == (
            ASSESSMENT_VERSION,
            ATTRIBUTION_REGISTRY_VERSION,
        )
        assert assessment.assessor == ASSESSOR

    def test_a_run_without_a_run_summary_makes_its_loop_facts_unaskable_never_zero(self):
        """Bug caught: a historical cycle — finalized before the run summary existed — reading
        zero tokens and zero refunds, which a comparison would take as the cheaper arm."""
        outcome, evidence = _accepted_cycle()
        historical = CycleEvidence(**{**evidence.__dict__, "loop_summaries": {}})

        assessment = assess(outcome, historical, assessor=ASSESSOR)

        for name in ("refunded_rounds", "correction_movements", "tokens_by_run", "llm_calls"):
            ind = assessment.indicator(name)
            assert ind.state == IndicatorState.UNASKABLE, name
            assert ind.value is None, name
            assert ind.reason == "no_run_summary: run_f1, run_i1", name
        # What the run rows and the vault hold still reads.
        assert assessment.indicator("correction_rounds").value == 1
        assert assessment.indicator("wall_clock_seconds").value == 2400

    @pytest.mark.parametrize(
        ("banked", "expected"),
        [
            (
                (
                    ArtifactRecord("a1", "run_i1", "document", "qa.test", "t-qa", "failed", 1),
                    ArtifactRecord("a2", "run_i1", "document", "qa.test", "t-qa", "failed", 1),
                    ArtifactRecord("a3", "run_i1", "document", "qa.test", "t-qa", "failed", 2),
                ),
                (IndicatorState.OBSERVED, 2),
            ),
            (
                (ArtifactRecord("a1", "run_i1", "document", "qa.test", "t-qa", "failed", None),),
                (IndicatorState.UNASKABLE, None),
            ),
            ((), (IndicatorState.ASKED_NONE, 0)),
            # #2949: a hand-off the product's runner passed is not a failed attempt.
            (
                (
                    ArtifactRecord("a1", "run_i1", "document", "qa.test", "t-qa", "failed", 1),
                    ArtifactRecord("a2", "run_i1", "test", "qa.test", "t-qb", "handed_off", 1),
                    ArtifactRecord("a3", "run_i1", "document", "qa.test", "t-qb", "handed_off", 1),
                ),
                (IndicatorState.OBSERVED, 1),
            ),
            (
                (ArtifactRecord("a1", "run_i1", "test", "qa.test", "t-qa", "handed_off", 1),),
                (IndicatorState.ASKED_NONE, 0),
            ),
        ],
        ids=["stamped", "pre-1.7.5 stamp", "none banked", "beside a hand-off", "only a hand-off"],
    )
    def test_failed_emissions_count_attempts_by_stamp_or_are_unaskable(self, banked, expected):
        """Bug caught: two artifacts of one attempt counted as two emissions, an unstamped bank
        read as a number (#1436), or a hand-off counted as a failed attempt (#2949)."""
        outcome, evidence = _accepted_cycle()
        evidence = CycleEvidence(**{**evidence.__dict__, "artifacts": banked})

        assessment = assess(outcome, evidence, assessor=ASSESSOR)
        ind = assessment.indicator("failed_emissions")

        assert (ind.state, ind.value) == expected
        # The artifact count reads the same failures, and cites only them.
        failed = [a.artifact_id for a in banked if a.emission_status == "failed"]
        artifacts = assessment.indicator("failed_emission_artifacts")
        assert artifacts.value == len(failed)
        assert [r.id for r in artifacts.refs] == failed

    def test_framing_rerolls_and_plan_defect_terminations_cite_their_runs_and_artifacts(self):
        outcome, evidence = _accepted_cycle()
        evidence = CycleEvidence(
            **{
                **evidence.__dict__,
                "runs": (
                    _run("run_f1", 1, "framing", status="cancelled"),
                    _run("run_f2", 2, "framing"),
                    _run("run_i1", 3, "implementation"),
                ),
                "loop_summaries": {},
                "terminations": (
                    TerminationRecord(
                        "term_1", "run_i1", CorrectionTerminationReason.PLAN_DEFECT, "t"
                    ),
                ),
            }
        )

        assessment = assess(outcome, evidence, assessor=ASSESSOR)

        assert assessment.indicator("framing_rerolls").value == 1
        assert assessment.indicator("framing_rerolls").refs == (EvidenceRef(RefKind.RUN, "run_f2"),)
        assert assessment.indicator("plan_defect_terminations").refs == (
            EvidenceRef(RefKind.ARTIFACT, "term_1"),
        )

    def test_a_cycle_with_no_verification_summary_reads_its_outcome_unaskable(self):
        """Bug caught: a cycle that never verified anything reading ``accepted`` with 0/0."""
        _, evidence = _accepted_cycle()
        evidence = CycleEvidence(**{**evidence.__dict__, "verification_summary_runs": ()})

        assessment = assess(_outcome(runs=0, criteria=(0, 0)), evidence, assessor=ASSESSOR)

        for ind in (*assessment.outcome, assessment.indicator("failed_checks")):
            assert ind.state == IndicatorState.UNASKABLE
        assert assessment.attribution.state == IndicatorState.UNASKABLE


def _failed_impl(decision, movements=(), round_failures=()):
    evidence = CycleEvidence(
        cycle_id="cyc_1",
        runs=(_run("run_f1", 1, "framing"), _run("run_i1", 2, "implementation", status="failed")),
        verification_summary_runs=("run_f1", "run_i1"),
        loop_summaries={
            "run_f1": _summary(),
            "run_i1": _summary(
                terminal=decision, movements=movements, round_failures=round_failures
            ),
        },
    )
    return _outcome(verdict=RunVerdict.BLOCKED_UNVERIFIED), evidence


def _gate_refused(record):
    gate = GateDecisionRecord("progress_plan_review", "rejected", "system:plan_validation")
    evidence = CycleEvidence(
        cycle_id="cyc_1",
        runs=(_run("run_f1", 1, "framing", gates=(gate,)),),
        verification_summary_runs=("run_f1",),
        rejection_records=(record,) if record else (),
    )
    return _outcome(runs=1), evidence


class TestAttribution:
    @pytest.mark.parametrize(
        ("classes", "proofs", "primary", "unrecorded"),
        [
            ({"validate_criteria_scope": 1}, {}, AttributionClass.PLAN_GATE_FAILURE, ()),
            ({}, {"lint": 2}, AttributionClass.CRITERIA_OR_CONTRACT_FAILURE, ()),
            ({"validate_criteria_scope": 1}, {"lint": 1}, AttributionClass.UNATTRIBUTED, ()),
            (
                {"validate_criteria_scope": 1},
                None,
                AttributionClass.PLAN_GATE_FAILURE,
                (UNRECORDED_PROOFS,),
            ),
            ({}, None, AttributionClass.UNATTRIBUTED, (UNRECORDED_PROOFS,)),
        ],
        ids=["validators", "proofs", "both", "pre-4.2 with validators", "pre-4.2 empty"],
    )
    def test_a_gate_refusal_reads_its_record_not_its_note(
        self, classes, proofs, primary, unrecorded
    ):
        """Bug caught: a refusal attributed from prose, or a pre-§4.2 record with nothing
        classified chosen as a plan-gate failure when it may have been the manifest."""
        record = RejectionRecord("art_rej", "run_f1", "progress_plan_review", classes, proofs)

        reading = assess(*_gate_refused(record), assessor=ASSESSOR).attribution

        assert reading.state == IndicatorState.OBSERVED
        assert reading.attribution.primary == primary
        assert reading.unrecorded == unrecorded
        assert EvidenceRef(RefKind.ARTIFACT, "art_rej") in reading.refs

    def test_a_gate_refusal_without_its_record_is_unaskable(self):
        reading = assess(*_gate_refused(None), assessor=ASSESSOR).attribution
        assert (reading.state, reading.reason) == (
            IndicatorState.UNASKABLE,
            "no_rejection_record: run_f1",
        )

    def test_an_exhausted_budget_contributes_every_rounds_failure_composed(self):
        """§4.2's correction-terminated row, on recorded rounds (§10d). Bug caught: the primary
        read from ``failure_reason`` prose, or a round's category and locus not composed into
        the contributors."""
        from squadops.cycles.run_loop_summary import RoundFailure

        decision = Decision(
            kind=TerminalKind.CORRECTION_TERMINATED,
            termination_reason=CorrectionTerminationReason.EXHAUSTED,
            task_id="t-qa",
        )
        outcome, evidence = _failed_impl(
            decision,
            movements=(MovementRecord("t-qa", 0, "new"), MovementRecord("t-qa", 1, "repeat")),
            round_failures=(
                RoundFailure("t-qa", 0, "executed_and_failed", "subject"),
                RoundFailure("t-qa", 1, "emission_absent", "own_artifact", "cap_exhausted"),
            ),
        )

        reading = assess(outcome, evidence, assessor=ASSESSOR).attribution

        assert reading.terminal_kind == TerminalKind.CORRECTION_TERMINATED
        assert reading.attribution.primary == AttributionClass.BUDGET_EXHAUSTION
        # Ordered by run, round, task, then source (§4.2's determinism rule).
        assert [
            (c.round_index, c.value, c.attribution) for c in reading.attribution.contributing
        ] == [
            (0, "executed_and_failed", AttributionClass.PRODUCER_OUTPUT_FAILURE),
            (1, "repeat", AttributionClass.HANDOFF_OR_CONVERGENCE_FAILURE),
            (1, "emission_absent", AttributionClass.BUDGET_EXHAUSTION),
        ]
        assert reading.unrecorded == ()
        assert EvidenceRef(RefKind.RUN_SUMMARY, "run_i1") in reading.refs

    def test_a_run_summary_older_than_its_round_failures_names_them_unrecorded(self):
        """Bug caught: a pre-capture row's missing rounds read as a run with no failed rounds —
        a correction-terminated cycle whose contributors are silently only its movements."""
        decision = Decision(
            kind=TerminalKind.CORRECTION_TERMINATED,
            termination_reason=CorrectionTerminationReason.EXHAUSTED,
            task_id="t-qa",
        )
        outcome, evidence = _failed_impl(decision, round_failures=None)

        reading = assess(outcome, evidence, assessor=ASSESSOR).attribution

        assert reading.attribution.primary == AttributionClass.BUDGET_EXHAUSTION
        assert reading.unrecorded == (UNRECORDED_ROUND_FAILURE_EVENTS,)

    @pytest.mark.parametrize(
        ("absent", "expected"),
        [
            (
                (
                    ("run_i1", AbsentEmission("t-build", ("empty",), attempt=1)),
                    ("run_i1", AbsentEmission("t-qa", ("cap_exhausted",), round_index=0)),
                ),
                (IndicatorState.OBSERVED, {"task_attempts": 1, "repair_rounds": 1}),
            ),
            ((), (IndicatorState.ASKED_NONE, {"task_attempts": 0, "repair_rounds": 0})),
            (None, (IndicatorState.UNASKABLE, None)),
        ],
        ids=["recorded", "none", "row predates the capture"],
    )
    def test_contentless_emissions_are_read_from_the_run_summary(self, absent, expected):
        """Bug caught: the indicator unaskable on every run although the row carries it, or a
        pre-capture row read as zero contentless emissions."""
        outcome, evidence = _accepted_cycle()
        summaries = dict(evidence.loop_summaries)
        if absent is None:
            summaries["run_i1"] = _summary(absent_emissions=None)
        else:
            summaries["run_i1"] = _summary(absent_emissions=tuple(a for _, a in absent))
        evidence = CycleEvidence(**{**evidence.__dict__, "loop_summaries": summaries})

        ind = assess(outcome, evidence, assessor=ASSESSOR).indicator("contentless_emissions")

        assert (ind.state, ind.value) == expected
        if ind.state == IndicatorState.OBSERVED:
            assert ind.refs == (EvidenceRef(RefKind.RUN_SUMMARY, "run_i1"),)

    def test_a_failed_run_with_no_terminal_decision_is_unaskable(self):
        outcome, evidence = _failed_impl(None)
        reading = assess(outcome, evidence, assessor=ASSESSOR).attribution
        assert (reading.state, reading.reason) == (
            IndicatorState.UNASKABLE,
            "no_terminal_decision: run_i1",
        )

    def test_a_cycle_still_running_has_no_attribution_yet(self):
        outcome, evidence = _accepted_cycle()
        evidence = CycleEvidence(
            **{
                **evidence.__dict__,
                "runs": (_run("run_i1", 1, "implementation", status="running", seconds=None),),
            }
        )
        reading = assess(outcome, evidence, assessor=ASSESSOR).attribution
        assert (reading.state, reading.reason) == (
            IndicatorState.UNASKABLE,
            "cycle_not_terminal: running",
        )

    @pytest.mark.parametrize(
        ("outcome", "primary", "unrecorded"),
        [
            (_outcome(), None, ()),
            (
                _outcome(verdict=RunVerdict.REJECTED, failed=("tests_pass",)),
                AttributionClass.UNATTRIBUTED,
                (UNRECORDED_CHECK_LOCUS,),
            ),
            (
                _outcome(
                    verdict=RunVerdict.BLOCKED_UNVERIFIED,
                    unverified=(
                        UnverifiedCheck("tests_pass", NotExecutedReason.MISSING_TOOLING, True),
                    ),
                ),
                AttributionClass.ENVIRONMENT_OR_INFRASTRUCTURE_FAILURE,
                (),
            ),
        ],
        ids=["accepted", "rejected", "blocked"],
    )
    def test_a_completed_cycle_is_read_from_its_verdict(self, outcome, primary, unrecorded):
        """Bug caught: a rejected completion given a class its evidence cannot support — the
        failed check's locus is not stored, so it reads unattributed and says why."""
        _, evidence = _accepted_cycle()

        reading = assess(outcome, evidence, assessor=ASSESSOR).attribution

        assert reading.attribution.primary == primary
        assert reading.unrecorded == unrecorded


class TestFailureEvents:
    """SIP-0109 §14 (#1710): ``failure_events`` is the one producer, and the attribution is
    computed from exactly what it returns."""

    def test_a_completed_cycle_yields_its_failed_checks_then_its_required_unverified_ones(self):
        """Bug caught: an optional check's non-execution recorded as a failure, or the order
        moving between runs of the producer (persisted records must be reproducible)."""
        outcome = _outcome(
            verdict=RunVerdict.REJECTED,
            failed=("tests_pass", "lint"),
            unverified=(
                UnverifiedCheck("typecheck", NotExecutedReason.MISSING_TOOLING, True),
                UnverifiedCheck("a11y", NotExecutedReason.MISSING_TOOLING, False),
            ),
        )
        _, evidence = _accepted_cycle()

        events = failure_events(outcome, evidence)

        assert [(e.check_id, e.category, e.not_executed_reason) for e in events] == [
            ("lint", FailureEvidenceCategory.EXECUTED_AND_FAILED, None),
            ("tests_pass", FailureEvidenceCategory.EXECUTED_AND_FAILED, None),
            ("typecheck", None, NotExecutedReason.MISSING_TOOLING),
        ]
        assert {e.run_id for e in events} == {"run_i1"}

    @pytest.mark.parametrize(
        ("kind", "round_failures", "expected"),
        [
            (TerminalKind.CORRECTION_TERMINATED, "recorded", [(0, "executed_and_failed")]),
            (TerminalKind.RUN_TIME_BUDGET_EXCEEDED, "recorded", [(0, "executed_and_failed")]),
            (TerminalKind.CORRECTION_TERMINATED, None, []),
            (TerminalKind.COMPLIANCE_BUDGET_EXCEEDED, "recorded", []),
        ],
        ids=["correction-terminated", "time-budget", "predates-recording", "compliance-budget"],
    )
    def test_a_failed_run_yields_its_round_failures_only_where_its_terminal_reads_them(
        self, kind, round_failures, expected
    ):
        from squadops.cycles.run_loop_summary import RoundFailure

        rounds = (RoundFailure("t-qa", 0, "executed_and_failed", "subject"),)
        decision = Decision(kind=kind, task_id="t-qa")
        outcome, evidence = _failed_impl(
            decision, round_failures=rounds if round_failures else None
        )

        events = failure_events(outcome, evidence)

        assert [(e.round_index, e.category) for e in events] == expected

    def test_no_events_where_the_attribution_reads_none(self):
        record = RejectionRecord("art_rej", "run_f1", "progress_plan_review", {"v": 1}, {})
        outcome, running = _accepted_cycle()
        running = CycleEvidence(
            **{
                **running.__dict__,
                "runs": (_run("run_i1", 1, "implementation", status="running", seconds=None),),
            }
        )
        assert failure_events(*_gate_refused(record)) == ()
        assert failure_events(outcome, running) == ()
        assert failure_events(outcome, CycleEvidence(cycle_id="cyc_1", runs=())) == ()

    def test_the_attribution_is_computed_from_the_events_it_is_given(self):
        """Bug caught: the attribution re-deriving its failures from the outcome, so persisted
        events would be decorative and a recomputation from them could silently disagree."""
        _, evidence = _accepted_cycle()
        rejected = _outcome(verdict=RunVerdict.REJECTED, failed=("tests_pass",))
        blocked = _outcome(
            verdict=RunVerdict.BLOCKED_UNVERIFIED,
            unverified=(UnverifiedCheck("tests_pass", NotExecutedReason.MISSING_TOOLING, True),),
        )

        def read(outcome, events):
            return attribution_from_events(outcome, evidence, events)

        assert read(rejected, failure_events(rejected, evidence)).unrecorded == (
            UNRECORDED_CHECK_LOCUS,
        )
        assert read(rejected, ()).unrecorded == ()
        assert read(blocked, failure_events(blocked, evidence)).attribution.primary == (
            AttributionClass.ENVIRONMENT_OR_INFRASTRUCTURE_FAILURE
        )
        assert read(blocked, ()).attribution.primary == AttributionClass.UNATTRIBUTED

    def test_a_run_ended_by_an_input_refusal_reads_input_contract_failure(self):
        """#2553. Bug caught: the refused run's persisted ending read as another kind on its way
        to the assessment, so a framework composition fault is scored ``unattributed``, or is
        asked for round failures it never had."""
        from squadops.cycles.run_loop_summary import RunLoopSummary

        outcome, evidence = _failed_impl(Decision(kind=TerminalKind.INPUT_REFUSED, task_id="t-dev"))
        stored = evidence.loop_summaries["run_i1"]
        evidence = CycleEvidence(
            **{
                **evidence.__dict__,
                "loop_summaries": {
                    **evidence.loop_summaries,
                    "run_i1": RunLoopSummary.from_dict(stored.to_dict()),
                },
            }
        )

        reading = assess(outcome, evidence, assessor=ASSESSOR).attribution

        assert reading.attribution.primary == AttributionClass.INPUT_CONTRACT_FAILURE
        assert reading.attribution.contributing == ()
        assert reading.unrecorded == ()

    @pytest.mark.parametrize(
        "scenario",
        ["accepted", "rejected", "blocked", "correction-terminated", "gate-refused"],
    )
    def test_assess_reads_the_attribution_through_the_producer(self, scenario):
        """Wiring: ``assess()`` is what the assessment route calls (``assess_cycle``). Its
        attribution is the one computed from ``failure_events``, on every terminal shape."""
        from squadops.cycles.run_loop_summary import RoundFailure

        _, accepted = _accepted_cycle()
        cases = {
            "accepted": (_outcome(), accepted),
            "rejected": (_outcome(verdict=RunVerdict.REJECTED, failed=("tests_pass",)), accepted),
            "blocked": (
                _outcome(
                    verdict=RunVerdict.BLOCKED_UNVERIFIED,
                    unverified=(
                        UnverifiedCheck("tests_pass", NotExecutedReason.MISSING_TOOLING, True),
                    ),
                ),
                accepted,
            ),
            "correction-terminated": _failed_impl(
                Decision(kind=TerminalKind.CORRECTION_TERMINATED, task_id="t-qa"),
                round_failures=(RoundFailure("t-qa", 0, "executed_and_failed", "subject"),),
            ),
            "gate-refused": _gate_refused(
                RejectionRecord("art_rej", "run_f1", "progress_plan_review", {"v": 1}, {})
            ),
        }
        outcome, evidence = cases[scenario]

        assert assess(outcome, evidence, assessor=ASSESSOR).attribution == (
            attribution_from_events(outcome, evidence, failure_events(outcome, evidence))
        )


class TestIdentity:
    def test_the_same_evidence_in_any_order_has_one_identity_and_a_change_moves_it(self):
        """Bug caught: an identity keyed on the order the adapter happened to read rows in —
        a cache that never hits — or one that ignores a changed value, which serves a stale
        assessment for new evidence."""
        outcome, evidence = _accepted_cycle()
        reordered = CycleEvidence(
            **{
                **evidence.__dict__,
                "runs": tuple(reversed(evidence.runs)),
                "artifacts": tuple(reversed(evidence.artifacts)),
                "loop_summaries": dict(reversed(list(evidence.loop_summaries.items()))),
            }
        )
        changed = CycleEvidence(
            **{
                **evidence.__dict__,
                "runs": (evidence.runs[0], _run("run_i1", 2, "implementation", seconds=1801)),
            }
        )

        base = assess(outcome, evidence, assessor=ASSESSOR).evidence_identity
        assert assess(outcome, reordered, assessor=ASSESSOR).evidence_identity == base
        assert assess(outcome, changed, assessor=ASSESSOR).evidence_identity != base
        other_assessor = AssessorIdentity("1.8.0", None)
        assert assess(outcome, evidence, assessor=other_assessor).evidence_identity == base
