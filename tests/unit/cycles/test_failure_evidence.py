"""Tests for squadops/cycles/failure_evidence.py.

Moved verbatim from test_dispatched_flow_executor.py in SIP-0097 slice 1
(the functions hoisted from DispatchedFlowExecutor staticmethods to the
domain module); only the call syntax changed — assertions are unmodified.
"""

from __future__ import annotations

import json

import pytest

from squadops.cycles.failure_evidence import (
    FailureLocus,
    build_failure_evidence,
    classify_failure_locus,
    compose_failure_trigger,
)
from squadops.tasks.models import TaskEnvelope, TaskResult

pytestmark = [pytest.mark.domain_orchestration]


class TestBuildFailureEvidence:
    """Issue #84 follow-up: the executor must hand data.analyze_failure
    a structured payload that surfaces validation_result, the failed
    handler's preliminary classification, and per-artifact content
    snippets — without these, downstream correction-decision picks
    rewind on patchable content failures (cyc_4178f25a0dff delta_2 →
    cyc_d1c1a259c983 delta_0 had to guess the failure shape)."""

    def _envelope(self, task_type: str) -> TaskEnvelope:
        return TaskEnvelope(
            task_id="t-7",
            agent_id="bob",
            cycle_id="cyc_x",
            pulse_id="pulse",
            project_id="proj",
            task_type=task_type,
            correlation_id="corr",
            causation_id=None,
            trace_id="trace",
            span_id="span",
            inputs={},
            metadata={},
        )

    def _result(self, error: str | None, outputs: dict) -> TaskResult:
        return TaskResult(
            task_id="t-7",
            status="FAILED" if error else "SUCCEEDED",
            outputs=outputs,
            error=error,
        )

    def test_includes_validation_result_when_present(self):
        envelope = self._envelope("builder.assemble")
        result = self._result(
            "validation failed",
            {
                "outcome_class": "semantic_failure",
                "failure_classification": "work_product",
                "validation_result": {
                    "passed": False,
                    "summary": "1 typed check failed",
                    "missing_components": ["qa_handoff.md::## How to run backend"],
                    "checks": [{"name": "regex:how to run backend", "status": "failed"}],
                },
                "artifacts": [],
            },
        )

        evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)

        assert evidence["validation_result"]["passed"] is False
        assert evidence["validation_result"]["missing_components"] == [
            "qa_handoff.md::## How to run backend"
        ]
        assert evidence["validation_result"]["checks"][0]["status"] == "failed"
        assert evidence["preliminary_failure_classification"] == "work_product"

    def test_truncates_artifact_content_snippets_to_1500_chars(self):
        envelope = self._envelope("development.develop")
        big = "x" * 5000
        result = self._result(
            "validation failed",
            {
                "artifacts": [
                    {"name": "huge.py", "type": "source", "content": big},
                    {"name": "small.py", "type": "source", "content": "ok"},
                ]
            },
        )

        evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=2)

        rejected = evidence["rejected_artifacts"]
        assert rejected[0]["name"] == "huge.py"
        assert rejected[0]["size"] == 5000  # original size preserved
        assert len(rejected[0]["content_snippet"]) == 1500  # snippet truncated
        assert rejected[1]["content_snippet"] == "ok"
        assert evidence["prior_plan_deltas_count"] == 2

    def test_handles_empty_outputs_without_crashing(self):
        # Failed handler that returned no outputs at all (e.g. crashed
        # before assembling anything) — analyze_failure must still get a
        # well-formed envelope, not a KeyError downstream.
        envelope = self._envelope("development.develop")
        result = TaskResult(task_id="t-7", status="FAILED", outputs=None, error="connection reset")

        evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)

        assert evidence["error"] == "connection reset"
        assert evidence["outcome_class"] == ""
        assert evidence["preliminary_failure_classification"] == ""
        assert evidence["validation_result"] == {
            "passed": None,
            "summary": "",
            "missing_components": [],
            "checks": [],
        }
        assert evidence["rejected_artifacts"] == []


class TestComposeFailureTrigger:
    """Issue #114: plan_delta `trigger` must identify the specific typed-
    check failure when one tripped, so the SIP-0092 gate evaluator can
    attribute corrections to specific checks instead of inferring from
    prose. Non-typed-check failures (LLM crash, RabbitMQ timeout) keep the
    legacy `task_failure:<task_type>` shape so consumers handle both."""

    @staticmethod
    def _envelope(task_type: str = "builder.assemble") -> TaskEnvelope:
        return TaskEnvelope(
            task_id="t-9",
            agent_id="bob",
            cycle_id="cyc_x",
            pulse_id="pulse",
            project_id="proj",
            task_type=task_type,
            correlation_id="corr",
            causation_id=None,
            trace_id="trace",
            span_id="span",
            inputs={},
            metadata={},
        )

    def _evidence(self, checks: list[dict]) -> dict:
        return {
            "validation_result": {
                "passed": False,
                "checks": checks,
            }
        }

    def test_typed_check_failure_emits_extended_trigger(self):
        evidence = self._evidence(
            [
                {
                    "check": "acceptance:regex_match",
                    "severity": "error",
                    "status": "failed",
                    "passed": False,
                    "task_index": 5,
                    "check_index": 2,
                },
            ]
        )
        trigger = compose_failure_trigger(self._envelope("builder.assemble"), evidence)
        assert trigger == "typed_check_failed:builder.assemble:5:2"

    def test_no_failed_checks_falls_back_to_legacy_shape(self):
        # All typed checks passed but task still failed — e.g. tests_pass
        # synthetic check tripped, or the task crashed after validation.
        # Trigger must fall through to the legacy shape; no malformed
        # extended trigger.
        evidence = self._evidence(
            [
                {
                    "check": "acceptance:regex_match",
                    "severity": "error",
                    "status": "passed",
                    "passed": True,
                    "task_index": 5,
                    "check_index": 0,
                },
            ]
        )
        trigger = compose_failure_trigger(self._envelope("development.develop"), evidence)
        assert trigger == "task_failure:development.develop"

    def test_non_typed_check_failure_uses_legacy_shape(self):
        # Validation_result.checks contains only non-acceptance entries
        # (e.g. tests_pass, stack_coverage_heuristic). These never gate
        # the extended trigger — only acceptance:* rows do.
        evidence = self._evidence(
            [
                {"check": "tests_pass", "passed": False},
                {"check": "stack_coverage_heuristic", "passed": False},
            ]
        )
        trigger = compose_failure_trigger(self._envelope("qa.test"), evidence)
        assert trigger == "task_failure:qa.test"

    def test_warning_severity_failure_uses_legacy_shape(self):
        # severity=warning is informational; even a status=failed warning
        # must not promote to typed_check_failed: trigger, because the
        # gate's C2 measures *blocking* typed-check trips.
        evidence = self._evidence(
            [
                {
                    "check": "acceptance:regex_match",
                    "severity": "warning",
                    "status": "failed",
                    "passed": True,  # severity=warning never gates; passed flag stays True
                    "task_index": 0,
                    "check_index": 0,
                },
            ]
        )
        trigger = compose_failure_trigger(self._envelope("builder.assemble"), evidence)
        assert trigger == "task_failure:builder.assemble"

    def test_first_failing_check_wins_when_multiple(self):
        evidence = self._evidence(
            [
                {
                    "check": "acceptance:endpoint_defined",
                    "severity": "error",
                    "status": "passed",
                    "passed": True,
                    "task_index": 1,
                    "check_index": 0,
                },
                {
                    "check": "acceptance:regex_match",
                    "severity": "error",
                    "status": "failed",
                    "passed": False,
                    "task_index": 1,
                    "check_index": 1,
                },
                {
                    "check": "acceptance:regex_match",
                    "severity": "error",
                    "status": "failed",
                    "passed": False,
                    "task_index": 1,
                    "check_index": 2,
                },
            ]
        )
        trigger = compose_failure_trigger(self._envelope("builder.assemble"), evidence)
        assert trigger == "typed_check_failed:builder.assemble:1:1"

    def test_missing_task_index_falls_back_to_legacy(self):
        # Legacy data without identity fields (pre-#114 cycle reruns
        # mid-rollout) — fall through to legacy rather than emit a
        # `typed_check_failed:...:None:None` string downstream consumers
        # would have to special-case.
        evidence = self._evidence(
            [
                {
                    "check": "acceptance:regex_match",
                    "severity": "error",
                    "status": "failed",
                    "passed": False,
                    # task_index/check_index intentionally absent
                },
            ]
        )
        trigger = compose_failure_trigger(self._envelope("builder.assemble"), evidence)
        assert trigger == "task_failure:builder.assemble"

    def test_empty_evidence_falls_back_to_legacy(self):
        trigger = compose_failure_trigger(self._envelope("development.develop"), {})
        assert trigger == "task_failure:development.develop"

    def test_malformed_check_row_skipped_safely(self):
        # Defensive: a row that's not a dict (corrupt validation_result)
        # must not crash the trigger composer. Fall through to legacy.
        evidence = self._evidence(["not a dict", None, 42])  # type: ignore[list-item]
        trigger = compose_failure_trigger(self._envelope("qa.test"), evidence)
        assert trigger == "task_failure:qa.test"


class TestClassifyFailureLocus:
    """#568: deterministic locus classification — the routing key that decides
    whether a failed task's own role re-authors its artifact or the default
    (dev) chain repairs the subject. Conservative: ambiguity → UNKNOWN."""

    def _evidence_with_check(self, row):
        return {"validation_result": {"passed": False, "checks": [row]}}

    def test_emission_failure_marker_is_own_artifact(self):
        evidence = {"emission_failure": {"reason": "no_fenced_blocks", "response_chars": 6203}}
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_missing_expected_artifacts_is_own_artifact(self):
        row = {
            "check": "expected_artifacts",
            "missing": ["backend/tests/test_runs.py"],
            "passed": False,
        }
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.OWN_ARTIFACT

    @pytest.mark.parametrize("exit_code", [2, 5])
    def test_suite_defect_exit_codes_are_own_artifact(self, exit_code):
        """pytest 2=collection error in the test files, 5=no tests collected:
        the suite itself cannot run as a suite — the test artifact is the defect
        (pf-31's truncated-test collection crash lands here)."""
        row = {"check": "tests_pass", "executed": True, "exit_code": exit_code, "passed": False}
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.OWN_ARTIFACT

    def test_exit_one_is_subject(self):
        """Tests ran and failed — the app is implicated, NEVER the qa re-author
        route (the test-gaming guard: rewriting tests to green a broken app)."""
        row = {"check": "tests_pass", "executed": True, "exit_code": 1, "passed": False}
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.SUBJECT

    @pytest.mark.parametrize("check", ["no_self_mocking_tests", "no_stub_fallback_tests"])
    def test_a_suite_that_never_invoked_the_app_is_own_artifact(self, check):
        """#988: exit 1 alone reads SUBJECT, and must not when the suite is
        self-referential.

        A suite that mocks the route module, or replaces the fetch seam and imports
        no route at all, produces a verdict about itself. Sending that to the dev
        chain spends the repair budget rewriting working code: the pre-V7 shakedown
        exhausted its attempts that way, and roll 6's delivered app passed a hand
        boot audit while the cycle rejected it. The offender row must outrank the
        tests_pass row it appears beside.
        """
        evidence = {
            "validation_result": {
                "passed": False,
                "checks": [
                    {"check": "tests_pass", "executed": True, "exit_code": 1, "passed": False},
                    {"check": check, "passed": False, "offenders": ["__tests__/runs.test.ts"]},
                ],
            }
        }
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_a_clean_authenticity_row_leaves_the_subject_route_intact(self):
        """The guard's other side: the row is now banked on a pass too (#986), so a
        passing one must not divert a genuine app failure away from the dev chain."""
        evidence = {
            "validation_result": {
                "passed": False,
                "checks": [
                    {"check": "tests_pass", "executed": True, "exit_code": 1, "passed": False},
                    {
                        "check": "no_self_mocking_tests",
                        "passed": True,
                        "inspected": ["__tests__/runs.test.ts"],
                    },
                ],
            }
        }
        assert classify_failure_locus(evidence) == FailureLocus.SUBJECT

    def test_pytest_internal_error_is_unknown(self):
        row = {"check": "tests_pass", "executed": True, "exit_code": 3, "passed": False}
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.UNKNOWN

    def test_exit_four_is_unknown_dev_chain(self):
        """pf-35 corr-01/02 regression: exit 4 (usage error) is AMBIGUOUS — a
        conftest/app-import failure (accepted routes.py importing names the
        frozen models.py never defined) surfaces as exit 4, and own-artifact
        classification sent the qa role to re-author a suite that could never
        fix the app's import. Ambiguity falls to the dev chain."""
        row = {"check": "tests_pass", "executed": True, "exit_code": 4, "passed": False}
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.UNKNOWN

    def test_not_executed_suite_is_unknown(self):
        """Runner/environment failures implicate neither artifact nor subject."""
        row = {"check": "tests_pass", "executed": False, "exit_code": None, "passed": False}
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.UNKNOWN

    def test_missing_suite_verdict_survives_the_executed_gate(self):
        """#665 (fay-13): a suite that never ran because it does not EXIST is
        the producing role's own artifact. The old executed gate skipped the
        runner's verdict for exactly that case — executed:false / exit -1
        classified UNKNOWN and five dev-chain repairs churned on files only
        the qa role could author."""
        row = {
            "check": "tests_pass",
            "executed": False,
            "exit_code": -1,
            "tests_passed": False,
            "passed": False,
            "runner": "",
            "suite_broken": True,
        }
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.OWN_ARTIFACT

    def test_not_executed_never_reads_subject_from_contradictory_verdict(self):
        """suite_broken False means the suite RAN and judged the subject — on a
        never-executed row that combination is contradictory, so it must stay
        ambiguous (dev chain), never implicate the app as SUBJECT."""
        row = {
            "check": "tests_pass",
            "executed": False,
            "exit_code": -1,
            "passed": False,
            "suite_broken": False,
        }
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.UNKNOWN

    def test_passed_rows_and_junk_are_unknown(self):
        assert classify_failure_locus(None) == FailureLocus.UNKNOWN
        assert classify_failure_locus({}) == FailureLocus.UNKNOWN
        row = {"check": "tests_pass", "executed": True, "exit_code": 1, "passed": True}
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.UNKNOWN


class TestFay13MissingSuiteReplay:
    """#665 deterministic replay of fay-13 (cyc_9a760526e420): eve's suite task
    emitted qa_handoff.md and zero test_*.py; the stored evidence row read
    executed:false / exit -1 with no suite-health verdict, classified UNKNOWN,
    and all five correction rounds dispatched dev repairs that could never
    author the missing suite. Both halves of the fix are required — the runner
    must emit the zero-suite verdict AND the classifier must read it before the
    executed gate — so the replay exercises the whole chain:
    runner → evidence row (as qa.test builds it) → locus → repair route."""

    @pytest.mark.parametrize(
        "test_files",
        [
            [],
            [{"path": "qa_handoff.md", "content": "# QA Handoff\n"}],
        ],
        ids=["extraction-dropped-the-doc", "doc-rode-as-only-candidate"],
    )
    async def test_zero_suite_routes_to_qa_test_repair(self, test_files):
        from squadops.capabilities.handlers.test_runner import run_generated_tests
        from squadops.cycles.task_plan import repair_steps_for

        result = await run_generated_tests(
            source_files=[{"path": "backend/routes.py", "content": "router = None\n"}],
            test_files=test_files,
        )
        assert result.executed is False
        assert result.exit_code == -1

        # The row exactly as qa.test builds it (#626 threading in qa_test.py).
        row = {
            "check": "tests_pass",
            "executed": result.executed,
            "exit_code": result.exit_code,
            "tests_passed": result.tests_passed,
            "passed": False,
            "runner": result.runner,
            "suite_broken": result.suite_broken,
        }
        evidence = {"validation_result": {"passed": False, "checks": [row]}}
        locus = classify_failure_locus(evidence)
        assert locus == FailureLocus.OWN_ARTIFACT
        assert repair_steps_for("qa.test", locus) == [("qa.test_repair", "qa")]


class TestEmissionFailurePassthrough:
    """#566/#568: the zero-extraction marker must travel into failure evidence
    so the analyzer and the locus classifier see a machine fact."""

    @staticmethod
    def _envelope() -> TaskEnvelope:
        return TaskEnvelope(
            task_id="t1",
            agent_id="eve",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="proj",
            task_type="qa.test",
            correlation_id="c",
            causation_id=None,
            trace_id="tr",
            span_id="sp",
            inputs={},
            metadata={"role": "qa"},
        )

    def test_marker_passes_through(self):
        result = TaskResult(
            task_id="t1",
            status="FAILED",
            error="No valid fenced code blocks found",
            outputs={"emission_failure": {"reason": "no_fenced_blocks", "response_chars": 42}},
        )
        evidence = build_failure_evidence(self._envelope(), result, prior_plan_deltas_count=0)
        assert evidence["emission_failure"] == {"reason": "no_fenced_blocks", "response_chars": 42}

    def test_absent_marker_stays_absent(self):
        result = TaskResult(task_id="t1", status="FAILED", error="x", outputs={})
        evidence = build_failure_evidence(self._envelope(), result, prior_plan_deltas_count=0)
        assert "emission_failure" not in evidence


class TestRunnerAwareLocus:
    """#626: the runner's own suite-health verdict outranks exit-code folklore.
    vitest reports everything as exit 1, so pytest semantics routed every
    frontend suite defect to the dev chain — pf-53's comment-stub test file
    ("No test suite found") burned dev repair attempts on the qa role's own
    artifact."""

    _evidence_with_check = TestClassifyFailureLocus._evidence_with_check

    def test_suite_broken_true_is_own_artifact_regardless_of_exit(self):
        # The pf-53 shape: vitest exit 1 + "No test suite found" → the test
        # file itself is the defect; the qa role re-authors it.
        row = {
            "check": "tests_pass",
            "executed": True,
            "exit_code": 1,
            "passed": False,
            "runner": "vitest",
            "suite_broken": True,
        }
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.OWN_ARTIFACT

    def test_suite_broken_false_is_subject_even_on_pytest_suite_codes(self):
        # An explicit ran-and-judged verdict outranks the exit table.
        row = {
            "check": "tests_pass",
            "executed": True,
            "exit_code": 2,
            "passed": False,
            "runner": "pytest",
            "suite_broken": False,
        }
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.SUBJECT

    def test_suite_broken_none_falls_back_to_exit_table(self):
        row = {
            "check": "tests_pass",
            "executed": True,
            "exit_code": 1,
            "passed": False,
            "runner": "vitest",
            "suite_broken": None,
        }
        assert classify_failure_locus(self._evidence_with_check(row)) == FailureLocus.SUBJECT


class TestAppTracebackHoist:
    """#687: the app-side stack trace must reach the analyzer as structured
    evidence — shk-2 burned two of five correction attempts on guessed causes
    while the NameError traceback sat unread in the sandbox spool."""

    def _envelope(self) -> TaskEnvelope:
        return TaskEnvelope(
            task_id="t-7",
            agent_id="eve",
            cycle_id="cyc_x",
            pulse_id="pulse",
            project_id="proj",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="trace",
            span_id="span",
            inputs={},
            metadata={},
        )

    def _result_with_checks(self, checks: list[dict]) -> TaskResult:
        return TaskResult(
            task_id="t-7",
            status="FAILED",
            outputs={"validation_result": {"passed": False, "checks": checks}},
            error="probe failure",
        )

    def test_tracebacks_hoisted_to_top_level(self):
        tb = "Traceback (most recent call last):\n  ...\nNameError: name 'respones' is not defined"
        checks = [
            {"check": "vc-probe-runs", "status": "failed", "app_traceback": tb},
            {"check": "vc-probe-health", "status": "passed"},
        ]
        evidence = build_failure_evidence(
            self._envelope(), self._result_with_checks(checks), prior_plan_deltas_count=0
        )
        assert evidence["app_tracebacks"] == [{"check": "vc-probe-runs", "traceback": tb}]
        assert evidence["failure_category"] == "app_error"

    def test_traceback_count_bounded(self):
        checks = [
            {"check": f"vc-{i}", "status": "failed", "app_traceback": f"Traceback {i}"}
            for i in range(5)
        ]
        evidence = build_failure_evidence(
            self._envelope(), self._result_with_checks(checks), prior_plan_deltas_count=0
        )
        assert len(evidence["app_tracebacks"]) == 3  # bounded, never a log dump

    def test_no_tracebacks_no_key(self):
        checks = [{"check": "vc-probe-runs", "status": "failed", "reason": "status 404 != 200"}]
        evidence = build_failure_evidence(
            self._envelope(), self._result_with_checks(checks), prior_plan_deltas_count=0
        )
        assert "app_tracebacks" not in evidence
        assert evidence["failure_category"] == "executed_and_failed"


class TestDeriveFailureCategory:
    """A3 taxonomy precedence: infrastructure/emission facts invalidate
    downstream product signals — the #431 lesson made deterministic."""

    def test_emission_absent_wins_over_everything(self):
        from squadops.cycles.failure_evidence import derive_failure_category

        evidence = {
            "emission_failure": {"kind": "no_fenced_blocks"},
            "app_tracebacks": [{"check": "x", "traceback": "Traceback ..."}],
            "validation_result": {"checks": [{"check": "c", "passed": False}]},
        }
        assert derive_failure_category(evidence) == "emission_absent"

    def test_boot_failure_is_sandbox_preexec(self):
        from squadops.cycles.failure_evidence import derive_failure_category

        evidence = {
            "validation_result": {
                "checks": [
                    {
                        "check": "vc-probe-runs",
                        "status": "skipped",
                        "reason": "subject did not boot (exited 1): ModuleNotFoundError",
                    }
                ]
            }
        }
        assert derive_failure_category(evidence) == "sandbox_preexec_failure"

    def test_empty_evidence_is_unavailable(self):
        from squadops.cycles.failure_evidence import derive_failure_category

        assert derive_failure_category({}) == "evidence_unavailable"


class TestExtractionLossSignal:
    """#431: a partial extraction loss must be diagnosable as an
    infrastructure fact — cyc_8830cfc78a1e burned three repair attempts
    regenerating ~7k-token documents into an ~800-byte parser loss that
    failure analysis called 'work_product'."""

    def _envelope(self) -> TaskEnvelope:
        return TaskEnvelope(
            task_id="t-7",
            agent_id="bob",
            cycle_id="cyc_x",
            pulse_id="pulse",
            project_id="proj",
            task_type="builder.assemble",
            correlation_id="corr",
            causation_id=None,
            trace_id="trace",
            span_id="span",
            inputs={},
            metadata={},
        )

    def _result(self, stats: dict) -> TaskResult:
        return TaskResult(
            task_id="t-7",
            status="FAILED",
            outputs={
                "emission_stats": stats,
                "validation_result": {
                    "passed": False,
                    "checks": [{"check": "expected_artifacts", "passed": False}],
                },
            },
            error="validation failed",
        )

    def test_gap_sets_flag_category_and_own_artifact_locus(self):
        # the production shape: ~28k generated chars, ~800 stored
        stats = {"response_chars": 28000, "extracted_chars": 800, "artifact_count": 1}
        evidence = build_failure_evidence(
            self._envelope(), self._result(stats), prior_plan_deltas_count=0
        )
        assert evidence["emission_stats"] == stats
        assert evidence["extraction_loss"] is True
        assert evidence["failure_category"] == "extraction_loss"
        # never behavioral repair: the emission never arrived whole
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_healthy_retention_stays_product_diagnosis(self):
        stats = {"response_chars": 28000, "extracted_chars": 21000, "artifact_count": 4}
        evidence = build_failure_evidence(
            self._envelope(), self._result(stats), prior_plan_deltas_count=0
        )
        assert "extraction_loss" not in evidence
        assert evidence["failure_category"] == "executed_and_failed"
        # expected_artifacts failed → own-artifact via the existing check rule,
        # NOT via the loss flag — the two signals stay independent
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_small_responses_never_trip_the_rule(self):
        # a one-line config fix wrapped in prose legitimately extracts small
        stats = {"response_chars": 600, "extracted_chars": 40, "artifact_count": 1}
        evidence = build_failure_evidence(
            self._envelope(), self._result(stats), prior_plan_deltas_count=0
        )
        assert "extraction_loss" not in evidence


class TestScaffoldClassificationLocus:
    """SIP-0104 P5: the scaffold classification row is consulted before tests_pass —
    it is finer-grained, and misreading it re-opens the exact misrouting (#626/pf-53
    shaped) the classification exists to end."""

    @staticmethod
    def _evidence(classes: dict, tests_pass_row: dict | None = None) -> dict:
        """The classification rides the evidence payload, NOT a check row — a
        diagnostic must never aggregate as a verification check (roll 1's finding)."""
        checks = [tests_pass_row] if tests_pass_row is not None else []
        return {
            "scaffold_evidence": {"failure_classes": classes},
            "validation_result": {"checks": checks},
        }

    def test_app_contract_routes_to_subject(self):
        evidence = self._evidence({"app_contract": 2, "fill": 1})
        assert classify_failure_locus(evidence) == FailureLocus.SUBJECT

    def test_all_fill_routes_to_own_artifact(self):
        evidence = self._evidence({"fill": 3})
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_scaffold_invalid_falls_through_not_an_llm_locus(self):
        """A generator surface is neither qa's nor dev's to repair — the class falls
        through to the legacy signals rather than inventing a repair target."""
        evidence = self._evidence(
            {"scaffold_invalid": 1},
            {"check": "tests_pass", "passed": False, "executed": True, "suite_broken": False},
        )
        assert classify_failure_locus(evidence) == FailureLocus.SUBJECT  # legacy row decides

    def test_infrastructure_with_fill_stays_conservative(self):
        evidence = self._evidence({"fill": 1, "test_infrastructure": 1})
        assert classify_failure_locus(evidence) == FailureLocus.UNKNOWN

    def test_an_empty_classification_changes_nothing(self):
        evidence = self._evidence({})
        assert classify_failure_locus(evidence) == FailureLocus.UNKNOWN


class TestQaOwnedSuiteDefectLocus:
    """#1130: a suite that raised in its own frame, in a file the stack says is the qa
    role's, is the qa role's own artifact — even though the run executed and pytest
    said exit 1. 1.6.5 roll 3 read as SUBJECT for three rounds on exactly that row."""

    _evidence_with_check = TestClassifyFailureLocus._evidence_with_check

    @staticmethod
    def _row(qa_owned: bool):
        return {
            "check": "tests_pass",
            "executed": True,
            "exit_code": 1,
            "passed": False,
            "runner": "pytest",
            "suite_broken": False,
            "failing_tests": ("backend/tests/test_runs.py::test_join_and_leave_run",),
            "suite_defects": [
                {
                    "file": "backend/tests/test_runs.py",
                    "title": "test_join_and_leave_run",
                    "line": 69,
                    "exception": "TypeError",
                    "message": "TypeError: TestClient.delete() got an unexpected keyword …",
                    "qa_owned": qa_owned,
                }
            ],
        }

    def test_a_qa_owned_own_frame_defect_outranks_the_executed_exit_1_verdict(self):
        evidence = self._evidence_with_check(self._row(qa_owned=True))
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_an_unowned_own_frame_defect_leaves_the_subject_verdict_alone(self):
        evidence = self._evidence_with_check(self._row(qa_owned=False))
        assert classify_failure_locus(evidence) == FailureLocus.SUBJECT

    def test_the_helper_returns_only_the_stamped_entries(self):
        from squadops.cycles.failure_evidence import qa_owned_suite_defects

        owned = self._row(qa_owned=True)
        unowned = self._row(qa_owned=False)
        unowned["suite_defects"][0]["file"] = "backend/other_test.py"
        evidence = {"validation_result": {"passed": False, "checks": [unowned, owned]}}

        assert [d["file"] for d in qa_owned_suite_defects(evidence)] == [
            "backend/tests/test_runs.py"
        ]
        assert qa_owned_suite_defects("not evidence") == []
        assert qa_owned_suite_defects({"validation_result": {"checks": [{"check": "x"}]}}) == []


class TestAdditiveContainmentLocus:
    """#1022: a failed `additive_containment` row is the suite's own defect — read off
    the suite's bytes against the stack's declaration, so it cannot be produced by an
    app defect and routes to the qa re-author, never the dev chain."""

    _evidence_with_check = TestClassifyFailureLocus._evidence_with_check

    #: The row's name as the typed-acceptance seam writes it (#1532). Until #1532 these
    #: tests used the bare check name, which no producer emits, so they passed while a
    #: live containment failure routed to the dev chain.
    _ROW_NAME = "acceptance:additive_containment"

    @pytest.mark.parametrize("tests_pass_also_failed", [False, True])
    def test_a_failed_containment_row_is_own_artifact(self, tests_pass_also_failed):
        rows = [
            {
                "check": self._ROW_NAME,
                "passed": False,
                "status": "failed",
                "params": {"file": "__tests__/api-runs.test.ts", "stack": "nextjs_ts"},
            },
        ]
        if tests_pass_also_failed:
            # Own-artifact rows are read before tests_pass, whatever the row order (#629 D4).
            rows.append({"check": "tests_pass", "executed": True, "exit_code": 1, "passed": False})
        evidence = {"validation_result": {"passed": False, "checks": rows}}
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_a_passed_containment_row_changes_nothing(self):
        row = {"check": self._ROW_NAME, "passed": True, "status": "passed"}
        tests_pass = {"check": "tests_pass", "executed": True, "exit_code": 1, "passed": False}
        evidence = {"validation_result": {"passed": False, "checks": [row, tests_pass]}}
        assert classify_failure_locus(evidence) == FailureLocus.SUBJECT

    async def test_a_containment_failure_from_the_qa_handler_reaches_the_qa_repair(self):
        """Wiring (#1532, anti-pattern 6a): the row comes from the handler's own typed-
        acceptance seam, not a hand-written name, and travels the path the correction loop
        takes — ``build_failure_evidence`` → ``_locus_and_repair_target`` →
        ``repair_steps_for``. The suite reaches the app only through its browser client,
        and it is the ONLY failing row: 1.8.0 deploy A's Next.js checkpoint
        (``cyc_79f70a0bbac1``) carried exactly that and sent the suite's defect to the dev
        role, which rewrote seven working files and could not touch the suite."""
        from squadops.capabilities.handlers.cycle.qa_test import QATestHandler
        from squadops.cycles.task_plan import repair_steps_for
        from squadops.execution.correction_repair import _locus_and_repair_target

        suite = "__tests__/runs-ui.test.ts"
        artifacts = [
            {
                "name": suite,
                "type": "test",
                "media_type": "text/typescript",
                "content": (
                    "import { expect, it } from 'vitest'\n"
                    "import { listRuns } from '@/lib/api'\n\n"
                    "it('lists runs', async () => {\n"
                    "  expect(Array.isArray(await listRuns())).toBe(true)\n"
                    "})\n"
                ),
            }
        ]
        checks: list[dict] = []
        await QATestHandler()._evaluate_typed_acceptance(
            {"acceptance_criteria": [], "resolved_config": {"build_profile": "nextjs_ts"}},
            artifacts,
            checks,
            [],
            {},
        )
        failed = [c for c in checks if c.get("passed") is False]
        assert [c["check"] for c in failed] == [self._ROW_NAME]

        envelope = TaskEnvelope(
            task_id="task-run_x-m005-qa.test",
            agent_id="eve",
            cycle_id="cyc_x",
            pulse_id="pulse",
            project_id="proj",
            task_type="qa.test",
            correlation_id="corr",
            causation_id=None,
            trace_id="trace",
            span_id="span",
            inputs={},
            metadata={},
        )
        result = TaskResult(
            task_id=envelope.task_id,
            status="FAILED",
            outputs={"validation_result": {"passed": False, "checks": checks}, "artifacts": []},
            error="validation failed",
        )
        evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)
        locus, target, _, _ = _locus_and_repair_target(
            "qa.test", evidence, {"expected_artifacts": [suite]}
        )

        assert locus == FailureLocus.OWN_ARTIFACT
        assert target == [suite]
        assert [role for _, role in repair_steps_for("qa.test", locus)] == ["qa"]


def test_a_failed_dom_anchor_row_is_the_suites_own_defect():
    """#668: the manifest's anchors are a declaration; a suite that ignores them is the
    qa role's to re-author, never the dev chain's — even when tests_pass also failed."""
    rows = [
        {"check": "acceptance:dom_anchor_queries", "passed": False, "status": "failed"},
        {"check": "tests_pass", "executed": True, "exit_code": 1, "passed": False},
    ]
    evidence = {"validation_result": {"passed": False, "checks": rows}}
    assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT


class TestAbsentAnchorCases:
    """#1123 (2): a failing case that asserted an anchor no view declares is the suite's
    defect; a declared anchor the view failed to render is the view's."""

    _ANCHOR_ROW = {
        "check": "acceptance:dom_anchor_queries",
        "passed": True,
        "status": "passed",
        "actual": {
            "unknown_anchors": ["invented-anchor"],
            "queried": ["run-list", "invented-anchor"],
        },
    }

    def _tests_pass(self, messages):
        return {
            "check": "tests_pass",
            "executed": True,
            "exit_code": 1,
            "passed": False,
            "runner": "vitest",
            "suite_broken": False,
            "failing_cases": [
                {
                    "file": "frontend/src/tests/runs.test.jsx",
                    "title": f"case {i}",
                    "line": None,
                    "message": m,
                }
                for i, m in enumerate(messages)
            ],
        }

    def test_an_undeclared_anchor_in_a_failing_case_is_own_artifact(self):
        from squadops.cycles.failure_evidence import absent_anchor_cases

        evidence = {
            "validation_result": {
                "passed": False,
                "checks": [
                    self._ANCHOR_ROW,
                    self._tests_pass(
                        [
                            'Unable to find an element by: [data-testid="invented-anchor"]',
                            "expected 200 to be 201",
                        ]
                    ),
                ],
            }
        }
        cases = absent_anchor_cases(evidence)
        assert [(c["title"], c["absent_anchors"]) for c in cases] == [
            ("case 0", ["invented-anchor"])
        ]
        assert classify_failure_locus(evidence) == FailureLocus.OWN_ARTIFACT

    def test_the_shakeouts_declared_anchor_failures_stay_the_views(self):
        """1.6.5 shakeout `cyc_3cde35fa5204`: four DOM failures, every anchor they name
        declared by the manifest — the views rendered duplicates or omitted one. Nothing
        here is the suite's, and the dev chain keeps them (the issue's stated coverage)."""
        from squadops.cycles.failure_evidence import absent_anchor_cases

        declared_only = {**self._ANCHOR_ROW, "actual": {"unknown_anchors": [], "queried": ["x"]}}
        evidence = {
            "validation_result": {
                "passed": False,
                "checks": [
                    declared_only,
                    self._tests_pass(
                        [
                            'Found multiple elements by: [data-testid="runs-view"]',
                            'Unable to find an element by: [data-testid="create-run-error"]',
                        ]
                    ),
                ],
            }
        }
        assert absent_anchor_cases(evidence) == []
        assert classify_failure_locus(evidence) == FailureLocus.SUBJECT

    def test_without_an_anchor_row_nothing_is_read_into_the_message(self):
        from squadops.cycles.failure_evidence import absent_anchor_cases

        evidence = {
            "validation_result": {
                "passed": False,
                "checks": [
                    self._tests_pass(
                        ['Unable to find an element by: [data-testid="invented-anchor"]']
                    )
                ],
            }
        }
        assert absent_anchor_cases(evidence) == []
        assert absent_anchor_cases("not evidence") == []


class TestATimeoutSaysWhatEndedTheTaskAndWhatItHadDone:
    """#995, V7 window roll 1 (`cyc_8b569ce34074` / `run_29b53b6e3d4b`).

    The final `development.develop` attempt produced two substantive emissions — 7,516
    completion tokens at 02:00 and 5,322 at 02:08, three path fences each, each rejected
    by `frontend_compiles` for a real defect — and was then killed by the 1800s task
    timeout, most plausibly mid-stream in a third self-eval call. The banked analysis
    said the model *"produced zero response characters … a complete generation drop … no
    output was emitted"* and classified it `execution`. Two rounds of real work were
    erased, and the named mechanism is one the logs disprove.

    The empty final read is not the task's behaviour. These are the two facts that say so.
    """

    def _envelope(self, task_id="task-run_29b53b6e-m002-development.develop"):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id=task_id,
            agent_id="neo",
            cycle_id="cyc_8b569ce34074",
            pulse_id="p",
            project_id="group_run",
            task_type="development.develop",
            correlation_id="c",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "dev"},
        )

    def _timed_out(self, task_id="task-run_29b53b6e-m002-development.develop"):
        from squadops.tasks.models import TaskResult

        return TaskResult(
            task_id=task_id,
            status="FAILED",
            error="Timed out waiting for agent neo after 1800.0s",
            outputs={
                "task_timeout": {
                    "seconds": 1800.0,
                    "agent_id": "neo",
                    "task_type": "development.develop",
                }
            },
        )

    def test_the_timeout_is_a_fact_in_the_evidence_not_only_a_sentence(self):
        from squadops.cycles.failure_evidence import build_failure_evidence

        evidence = build_failure_evidence(
            self._envelope(), self._timed_out(), prior_plan_deltas_count=0
        )
        assert evidence["task_timeout"]["seconds"] == 1800.0
        assert evidence["task_timeout"]["agent_id"] == "neo"

    def test_a_result_that_did_not_time_out_carries_no_such_key(self):
        """Presence-keyed: an ordinary failure must read exactly as it did, or every
        rejection starts claiming a clock it never hit."""
        from squadops.cycles.failure_evidence import build_failure_evidence
        from squadops.tasks.models import TaskResult

        evidence = build_failure_evidence(
            self._envelope(),
            TaskResult(task_id="t", status="FAILED", error="checks failed", outputs={}),
            prior_plan_deltas_count=0,
        )
        assert "task_timeout" not in evidence


class TestThePriorEmissionsAreRead:
    """The other half of #995: N rounds happened, and here is what they were."""

    def _ref(self, name, size, task_id, status="failed"):
        from datetime import UTC, datetime

        from squadops.cycles.models import ArtifactRef

        return ArtifactRef(
            artifact_id=f"art_{name}",
            project_id="group_run",
            artifact_type="code",
            filename=name,
            content_hash="h",
            size_bytes=size,
            media_type="text/plain",
            created_at=datetime.now(UTC),
            metadata={"producing_task_id": task_id, "emission_status": status},
        )

    def test_the_tasks_own_emissions_are_reported_newest_last(self):
        from squadops.cycles.failure_evidence import prior_emission_history

        history = prior_emission_history(
            "task_2",
            [
                ("a1", self._ref("app/page.tsx", 7516, "task_2")),
                ("a2", self._ref("app/page.tsx", 5322, "task_2")),
            ],
        )
        assert [h["size_bytes"] for h in history] == [7516, 5322]
        assert {h["emission_status"] for h in history} == {"failed"}

    def test_another_tasks_emissions_are_not_this_tasks_history(self):
        """The whole point is to describe THIS task. Attributing a neighbour's rounds to
        it would replace one wrong story with another."""
        from squadops.cycles.failure_evidence import prior_emission_history

        history = prior_emission_history(
            "task_2", [("a1", self._ref("backend/routes.py", 900, "task_7"))]
        )
        assert history == []

    def test_a_task_with_no_banked_emissions_reads_empty_not_absent(self):
        from squadops.cycles.failure_evidence import prior_emission_history

        assert prior_emission_history("task_2", []) == []


class TestTheDecisionCanDisputeASuiteSideRead:
    """#1054: arm A of the 2026-08-23 paired validation (`cyc_181c9572bef2`) exhausted its
    budget without the application ever being repaired.

    Round 0's decision was unambiguous — *"route handlers instantiating a local shadow
    store instead of importing the scaffold-provided global"*, with
    `affected_task_types: ["backend_route_implementation", "store_module_integration"]` —
    and all three repairs dispatched `qa.test_repair` against the same suite file. The
    route handlers were never emitted, the suite was rewritten three times, and the real,
    correctly diagnosed defect survived the whole arc. Arm B on the identical deploy
    dispatched a dev repair on round 0 and emitted seven route/page files.

    The field is model-authored, which is why #1015 part A was deferred on the #968/#788
    caveat. Unanimity is the whole safety argument: a decision that mentions the suite
    NOWHERE is the only shape that disputes a suite-side read.
    """

    def _dispute(self, labels):
        from squadops.cycles.failure_evidence import decision_disputes_own_artifact

        return decision_disputes_own_artifact({"affected_task_types": labels})

    def test_arm_as_own_labels_dispute_the_read(self):
        assert self._dispute(["backend_route_implementation", "store_module_integration"])

    def test_one_suite_side_label_is_enough_to_abstain(self):
        """The 1.7.4 React checkpoint's decision wrote exactly this for a genuine
        test-mock defect. A rule firing on "any non-suite label" would have misrouted it,
        which is the test-gaming hole the locus guard exists to keep shut."""
        assert not self._dispute(["frontend", "testing"])

    def test_the_tokens_match_the_vocabulary_the_lead_actually_writes(self):
        """`TaskType` values never appear in this field — the lead writes prose-ish
        labels — so the match is on substrings of what it does write."""
        for label in ("qa_test_authoring", "test_suite_isolation", "assertion_fixes", "mock_setup"):
            assert not self._dispute([label]), label

    def test_an_empty_or_absent_field_disputes_nothing(self):
        """Absence is not disagreement. A decision that named nothing must leave the
        conservative default exactly where it was."""
        from squadops.cycles.failure_evidence import decision_disputes_own_artifact

        assert not self._dispute([])
        assert not decision_disputes_own_artifact({})
        assert not decision_disputes_own_artifact(None)
        assert not decision_disputes_own_artifact("patch")


class TestSuiteFilesNamedUnanimously:
    """#1581: the mirror of #1054's dispute rule — two model readings that agree the failed qa
    task's own suite is the defect, and nothing else, route a failing assertion to its author."""

    def _named(self, implicated, labels, own=("tests/test_runs.py", "tests/conftest.py")):
        from squadops.cycles.failure_evidence import suite_files_named_unanimously

        return suite_files_named_unanimously(
            {"implicated_files": implicated}, {"affected_task_types": labels}, own
        )

    def test_the_deploy_c_round_names_the_suite(self):
        """The round as stored (cyc_24746bb1091e): analyzer `["tests/test_runs.py"]`, decision
        `["testing"]`. Bug caught: this read as UNKNOWN and the dev was sent to repair a file
        every party had agreed was correct."""
        assert self._named(["tests/test_runs.py"], ["testing"]) == ["tests/test_runs.py"]

    @pytest.mark.parametrize(
        ("implicated", "labels"),
        [
            (["tests/test_runs.py", "backend/routes.py"], ["testing"]),  # an app file too
            (["tests/test_runs.py"], ["testing", "backend_routes"]),  # a non-suite label too
            (["backend/routes.py"], ["testing"]),  # the analyzer named the app only
            (["tests/test_runs.py"], ["frontend"]),  # the lead named the app only
            ([], ["testing"]),  # the analyzer named nothing
            (["tests/test_runs.py"], []),  # the lead named nothing
            (["tests/other_test.py"], ["testing"]),  # not the failed task's own file
        ],
        ids=[
            "app file implicated",
            "non-suite label",
            "analyzer names the app",
            "lead names the app",
            "no implicated files",
            "no labels",
            "not an own file",
        ],
    )
    def test_anything_short_of_unanimity_abstains(self, implicated, labels):
        """The #568 test-gaming guard: one app file or one app-side label, and the
        conservative default stands — a qa re-author must never be able to "fix" an app bug
        by rewriting the tests on one model's say-so."""
        assert self._named(implicated, labels) == []

    def test_unparseable_input_abstains(self):
        from squadops.cycles.failure_evidence import suite_files_named_unanimously

        assert (
            suite_files_named_unanimously(None, {"affected_task_types": ["testing"]}, ["t.py"])
            == []
        )
        assert (
            suite_files_named_unanimously({"implicated_files": ["t.py"]}, "patch", ["t.py"]) == []
        )

    def test_a_bare_basename_names_the_one_own_file_it_belongs_to(self):
        """#1587: the analyzer wrote `test_runs.py` — pytest's rootdir-relative nodeid — for
        the own file `tests/test_runs.py`. Bug caught: the round abstained on a spelling
        difference and the suite's own defect went to the dev chain."""
        assert self._named(["test_runs.py"], ["testing"]) == ["tests/test_runs.py"]

    def test_a_basename_two_own_files_share_abstains(self):
        """Ambiguity keeps the conservative default: two own files with the same basename
        and a bare name cannot say which one the analyzer meant."""
        assert (
            self._named(
                ["test_runs.py"],
                ["testing"],
                own=("tests/test_runs.py", "backend/tests/test_runs.py"),
            )
            == []
        )

    def test_the_leads_verification_label_is_suite_side(self):
        """#1596: 1.8.0 React roll 6, round 0 as stored (cyc_767ad2dc59d2): analyzer
        `["backend/tests/test_runs.py"]`, decision `["test", "verification"]`. Bug caught:
        the branch abstained on `verification` and the dev was handed the suite's own
        isolation defect, which it refused in prose."""
        assert self._named(
            ["backend/tests/test_runs.py"],
            ["test", "verification"],
            own=("backend/tests/test_runs.py",),
        ) == ["backend/tests/test_runs.py"]
        # Round 1 of the same roll named the app beside the suite — still abstains.
        assert (
            self._named(
                ["backend/tests/test_runs.py"],
                ["testing", "backend"],
                own=("backend/tests/test_runs.py",),
            )
            == []
        )

    def test_the_target_is_the_own_files_named_in_their_own_spelling(self):
        """Only the files the analyzer named, spelled as the task declares them — a `./`
        prefix or a duplicate does not add a file."""
        assert self._named(["./tests/test_runs.py", "tests/test_runs.py"], ["test_assertions"]) == [
            "tests/test_runs.py"
        ]


def test_a_refusal_on_the_head_reaches_the_suites_author_for_the_passing_file_only():
    """SIP-0109 §24do (#2933), the path the correction loop takes: the refused result's
    ``build_failure_evidence`` → ``_locus_and_repair_target`` → ``repair_steps_for``. Bugs caught:
    the refusal routed to the dev chain (the suite passed with dev's work, so no app failure names
    the suite and the classifier's default is dev); or the qa repair re-authoring every file of
    the suite when one of them passed on the head."""
    from squadops.cycles.failure_evidence import CRITERIA_PASS_ON_HEAD_KEY
    from squadops.cycles.task_plan import repair_steps_for
    from squadops.execution.correction_repair import _locus_and_repair_target

    passing, sound = "test/criterion_T2.test.js", "test/criterion_T1.test.js"
    envelope = TaskEnvelope(
        task_id="task-run_x-m005-qa.test", agent_id="eve", cycle_id="cyc_x", pulse_id="pulse",
        project_id="proj", task_type="qa.test", correlation_id="corr", causation_id=None,
        trace_id="trace", span_id="span", inputs={}, metadata={},
    )  # fmt: skip
    result = TaskResult(
        task_id=envelope.task_id,
        status="FAILED",
        outputs={
            "validation_result": {"passed": True, "checks": []},
            "artifacts": [],
            CRITERIA_PASS_ON_HEAD_KEY: {
                "head_commit": "3cd2f452421c" + "0" * 28,
                "criteria": [{"criterion_id": "T2", "path": passing, "tests_passed": 3}],
            },
        },
        error="T2: the test passes on the campaign branch's head",
    )
    evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)

    locus, target, _, _ = _locus_and_repair_target(
        "qa.test", evidence, {"expected_artifacts": [sound, passing]}
    )

    assert locus == FailureLocus.OWN_ARTIFACT
    assert target == [passing]
    assert repair_steps_for("qa.test", locus) == [("qa.test_repair", "qa")]
    # Without the reading, the same passing suite is no own-artifact failure.
    del evidence[CRITERIA_PASS_ON_HEAD_KEY]
    assert classify_failure_locus(evidence) == FailureLocus.UNKNOWN


class TestAPlaysReadingAsADiagnosisIsShownIt:
    """#3515: a play's provenance is no part of what the failure analysis reads."""

    def test_what_a_diagnosis_reads_comes_first_and_the_rest_keeps_its_order(self):
        """Bug caught: the errors the scripts raised sorted past the 1500-character window, behind
        the contract, the provider and a block of digests."""
        from squadops.remote_execution.models import reading_for_diagnosis

        stored = json.dumps(
            {
                "assertions": [{"assertion_id": "opens", "outcome": "failed"}],
                "contract": "editor.play",
                "ran_with": {"window.raised": "false"},
                "reason": "",
                "script_errors": [{"path": "src/a.luau", "line": 4, "message": "nil"}],
                "status": "completed",
            },
            indent=2,
            sort_keys=True,
        )

        shown = json.loads(reading_for_diagnosis(stored))

        assert list(shown) == ["status", "reason", "script_errors", "assertions", "contract"]
        assert shown["script_errors"] == [{"path": "src/a.luau", "line": 4, "message": "nil"}]

    def test_a_script_error_is_inside_the_window_however_many_assertions_the_play_made(self):
        """Bug caught: a play with five assertions filling the analysis's 1500 characters before
        the one script error that explains all five is reached."""
        from squadops.remote_execution.models import ASSERTION_RECORDS_ARTIFACT_TYPE

        stored = json.dumps(
            {
                "assertions": [
                    {
                        "assertion_id": f"reads-{n}",
                        "context": "client",
                        "expected": "true",
                        "observed": "setup 3 (wait_until) wasn't met within its deadline " * 5,
                        "outcome": "setup_failed",
                    }
                    for n in range(5)
                ],
                "ran_with": {f"digest.{n}": "ab" * 32 for n in range(12)},
                "script_errors": [
                    {"path": "src/Server/Start.server.luau", "line": 49, "message": "call of nil"}
                ],
                "status": "completed",
            },
            indent=2,
            sort_keys=True,
        )
        envelope = TestBuildFailureEvidence()._envelope("qa.run_remote_operation")
        result = TestBuildFailureEvidence()._result(
            "1 failed",
            {
                "artifacts": [
                    {
                        "name": "operation_assertions.json",
                        "type": ASSERTION_RECORDS_ARTIFACT_TYPE,
                        "content": stored,
                    }
                ]
            },
        )

        (shown,) = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)[
            "rejected_artifacts"
        ]

        assert len(stored) > 1500 and len(shown["content_snippet"]) == 1500
        assert '"message":"call of nil"' in shown["content_snippet"]
        assert '"assertion_id":"reads-0"' in shown["content_snippet"]

    @pytest.mark.parametrize(
        "content",
        ["", "the tool wrote no document", "[1, 2]", '{"status": "comple'],
        ids=["empty", "prose", "a list", "cut short"],
    )
    def test_a_document_that_cant_be_read_is_shown_as_it_is(self, content):
        """Bug caught: an unreadable reading raising in the evidence builder, so a failed play
        gets no analysis at all."""
        from squadops.remote_execution.models import reading_for_diagnosis

        assert reading_for_diagnosis(content) == content

    def test_another_artifact_types_text_is_shown_as_stored(self):
        """Bug caught: the rendering applied by content, so a product file that happens to be
        JSON with a ``ran_with`` key is shown to the analysis reordered and cut."""
        content = json.dumps({"ran_with": {"x": "1"}, "status": "ok"})
        envelope = TestBuildFailureEvidence()._envelope("builder.assemble")
        result = TestBuildFailureEvidence()._result(
            "validation failed",
            {"artifacts": [{"name": "data/seed.json", "type": "source", "content": content}]},
        )

        evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)

        assert evidence["rejected_artifacts"][0]["content_snippet"] == content
