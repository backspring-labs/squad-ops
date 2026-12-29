"""
Behavioral contract tests for CycleRegistryPort (SIP-0064, D13).

These tests run ONLY against MemoryCycleRegistry and verify port-level
behavioral invariants that any correct CycleRegistryPort implementation
must satisfy.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from squadops.cycles.models import (
    Cycle,
    Gate,
    GateAlreadyDecidedError,
    GateDecision,
    IllegalStateTransitionError,
    Run,
    RunNotFoundError,
    RunStatus,
    RunTerminalError,
    TaskFlowPolicy,
)

pytestmark = [pytest.mark.domain_orchestration]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

_POLICY = TaskFlowPolicy(
    mode="sequential",
    gates=(
        Gate(
            name="qa_gate",
            description="QA check",
            after_task_types=("dev",),
        ),
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_cycle(cycle_id="cyc_001", project_id="proj_1"):
    return Cycle(
        cycle_id=cycle_id,
        project_id=project_id,
        created_at=NOW,
        created_by="admin",
        prd_ref=None,
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=_POLICY,
        build_strategy="fresh",
    )


def _make_run(run_id="run_001", cycle_id="cyc_001", run_number=1):
    return Run(
        run_id=run_id,
        cycle_id=cycle_id,
        run_number=run_number,
        status="queued",
        initiated_by="api",
        resolved_config_hash="hash123",
    )


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def registry():
    from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry

    return MemoryCycleRegistry()


# ---------------------------------------------------------------------------
# Contract tests
# ---------------------------------------------------------------------------


async def test_create_cycle_then_get(registry):
    """Create a cycle and retrieve it — all fields must round-trip."""
    cycle = _make_cycle()
    created = await registry.create_cycle(cycle)

    assert created.cycle_id == "cyc_001"
    assert created.project_id == "proj_1"

    fetched = await registry.get_cycle("cyc_001")
    assert fetched.cycle_id == cycle.cycle_id
    assert fetched.project_id == cycle.project_id
    assert fetched.created_at == cycle.created_at
    assert fetched.created_by == cycle.created_by
    assert fetched.prd_ref == cycle.prd_ref
    assert fetched.squad_profile_id == cycle.squad_profile_id
    assert fetched.squad_profile_snapshot_ref == cycle.squad_profile_snapshot_ref
    assert fetched.task_flow_policy.mode == cycle.task_flow_policy.mode
    assert len(fetched.task_flow_policy.gates) == 1
    assert fetched.task_flow_policy.gates[0].name == "qa_gate"
    assert fetched.build_strategy == cycle.build_strategy


async def test_create_run_then_update_status(registry):
    """Create a run, transition to running, and verify status update."""
    await registry.create_cycle(_make_cycle())
    await registry.create_run(_make_run())

    updated = await registry.update_run_status("run_001", RunStatus.RUNNING)
    assert updated.status == RunStatus.RUNNING.value

    fetched = await registry.get_run("run_001")
    assert fetched.status == RunStatus.RUNNING.value


async def test_illegal_transition_raises(registry):
    """Illegal transition running -> queued raises IllegalStateTransitionError."""
    await registry.create_cycle(_make_cycle())
    await registry.create_run(_make_run())
    await registry.update_run_status("run_001", RunStatus.RUNNING)

    with pytest.raises(IllegalStateTransitionError):
        await registry.update_run_status("run_001", RunStatus.QUEUED)


@pytest.mark.parametrize("ended", [RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED])
@pytest.mark.parametrize(
    ("act", "takes_completed"),
    [("cancel_run", False), ("supersede_run", True), ("park_run", True)],
)
async def test_a_run_that_ended_is_cancelled_only_at_its_gate_and_only_when_it_completed(
    registry, act, takes_completed, ended
):
    """#3767. Bugs caught: a cancel that comes after the completion rewriting how the run ended,
    by the edge that is there for a gate; and the gate's own two acts refused at it (#522)."""
    await registry.create_cycle(_make_cycle())
    await registry.create_run(_make_run())
    await registry.update_run_status("run_001", RunStatus.RUNNING)
    await registry.update_run_status("run_001", ended)
    asked = getattr(registry, act)("run_001", *(["expired"] if act == "park_run" else []))

    if takes_completed and ended is RunStatus.COMPLETED:
        await asked
        assert (await registry.get_run("run_001")).status == RunStatus.CANCELLED
        return
    with pytest.raises(IllegalStateTransitionError) as refused:
        await asked
    assert refused.value.current is ended
    assert (await registry.get_run("run_001")).status == ended


async def test_gate_decision_lifecycle(registry):
    """Gate decision: new -> idempotent repeat -> conflicting decision error."""
    await registry.create_cycle(_make_cycle())
    await registry.create_run(_make_run())
    # Transition to running so the run is not in a terminal state
    await registry.update_run_status("run_001", RunStatus.RUNNING)

    decision_approved = GateDecision(
        gate_name="qa_gate",
        decision="approved",
        decided_by="eve",
        decided_at=NOW,
        notes="looks good",
    )

    # First decision records successfully
    run = await registry.record_gate_decision("run_001", decision_approved)
    assert len(run.gate_decisions) == 1
    assert run.gate_decisions[0].gate_name == "qa_gate"
    assert run.gate_decisions[0].decision == "approved"

    # Idempotent repeat of the same decision — no error, same result
    run_again = await registry.record_gate_decision("run_001", decision_approved)
    assert len(run_again.gate_decisions) == 1

    # Conflicting decision raises GateAlreadyDecidedError
    decision_rejected = GateDecision(
        gate_name="qa_gate",
        decision="rejected",
        decided_by="max",
        decided_at=NOW,
        notes="needs rework",
    )
    with pytest.raises(GateAlreadyDecidedError):
        await registry.record_gate_decision("run_001", decision_rejected)


async def test_cancel_cycle_blocks_new_runs(registry):
    """Cancelling a cycle prevents creation of new runs."""
    await registry.create_cycle(_make_cycle())
    await registry.cancel_cycle("cyc_001", by="human:op")

    with pytest.raises(IllegalStateTransitionError):
        await registry.create_run(_make_run())


async def test_a_cancelled_cycle_keeps_who_cancelled_it_first(registry):
    """#3568: the Campaign's row and the owner's question name them. Bugs caught: a second cancel,
    an abort's say, taking the first one's act as its own; or a cycle nobody cancelled naming
    somebody."""
    await registry.create_cycle(_make_cycle())
    before = await registry.get_cycle("cyc_001")

    await registry.cancel_cycle("cyc_001", by="human:op")
    await registry.cancel_cycle("cyc_001", by="human:somebody-else")

    after = await registry.get_cycle("cyc_001")
    assert (before.cancelled, before.cancelled_by) == (False, None)
    assert (after.cancelled, after.cancelled_by) == (True, "human:op")


async def test_append_artifact_refs_dedup_and_order(registry):
    """Artifact refs are de-duplicated and maintain insertion order."""
    await registry.create_cycle(_make_cycle())
    await registry.create_run(_make_run())

    run = await registry.append_artifact_refs("run_001", ("a", "b"))
    assert run.artifact_refs == ("a", "b")

    run = await registry.append_artifact_refs("run_001", ("b", "c"))
    assert run.artifact_refs == ("a", "b", "c")


async def test_list_cycles_with_pagination(registry):
    """List cycles respects limit and offset for pagination."""
    for i in range(5):
        await registry.create_cycle(_make_cycle(cycle_id=f"cyc_{i:03d}"))

    page = await registry.list_cycles("proj_1", limit=2, offset=2)
    assert len(page) == 2
    # All returned cycles belong to the correct project
    for cycle in page:
        assert cycle.project_id == "proj_1"


async def test_list_cycles_orders_newest_first(registry):
    """Port ordering contract (#684): newest first, and `limit` pages the most
    recent cycles — the postgres adapter's ORDER BY created_at DESC. Bug caught:
    the memory adapter returned insertion order, so a bounded read handed the
    inert-detection history walk the OLDEST window instead of the newest."""
    import dataclasses
    from datetime import timedelta

    for i in range(4):
        cycle = dataclasses.replace(
            _make_cycle(cycle_id=f"cyc_{i:03d}"), created_at=NOW + timedelta(hours=i)
        )
        await registry.create_cycle(cycle)

    page = await registry.list_cycles("proj_1", limit=2)
    assert [c.cycle_id for c in page] == ["cyc_003", "cyc_002"]


async def test_list_runs_for_cycles_gives_each_cycle_its_own_runs_in_order(registry):
    """#1976: the batched read the cycle list uses. Every id asked for is a key, a cycle's runs
    come in run order, and ``limit_per_cycle`` caps each cycle, not the whole read."""
    for cycle_id in ("cyc_a", "cyc_b", "cyc_c"):
        await registry.create_cycle(_make_cycle(cycle_id=cycle_id))
    for n in (1, 2, 3):
        await registry.create_run(_make_run(run_id=f"run_a{n}", cycle_id="cyc_a", run_number=n))
    await registry.create_run(_make_run(run_id="run_b1", cycle_id="cyc_b", run_number=1))

    runs = await registry.list_runs_for_cycles(["cyc_a", "cyc_b", "cyc_c"], limit_per_cycle=2)

    assert {k: [r.run_id for r in v] for k, v in runs.items()} == {
        "cyc_a": ["run_a1", "run_a2"],
        "cyc_b": ["run_b1"],
        "cyc_c": [],
    }


# ---------------------------------------------------------------------------
# Pulse Verification contract tests (SIP-0070, Phase 1.9)
# ---------------------------------------------------------------------------


class TestRecordPulseVerification:
    """Contract tests for record_pulse_verification (D8)."""

    async def _setup_running_run(self, registry):
        await registry.create_cycle(_make_cycle())
        await registry.create_run(_make_run())
        await registry.update_run_status("run_001", RunStatus.RUNNING)

    async def test_record_pass(self, registry):
        """Record a PASS verification and get Run back."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        await self._setup_running_run(registry)
        record = PulseVerificationRecord(
            suite_id="smoke",
            boundary_id="post_dev",
            cadence_interval_id=1,
            run_id="run_001",
            suite_outcome=SuiteOutcome.PASS,
        )
        run = await registry.record_pulse_verification("run_001", record)
        assert run.run_id == "run_001"

    async def test_record_fail(self, registry):
        """Record a FAIL verification."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        await self._setup_running_run(registry)
        record = PulseVerificationRecord(
            suite_id="smoke",
            boundary_id="post_dev",
            cadence_interval_id=1,
            run_id="run_001",
            suite_outcome=SuiteOutcome.FAIL,
            check_results=({"check_type": "file_exists", "passed": False},),
        )
        run = await registry.record_pulse_verification("run_001", record)
        assert run.run_id == "run_001"

    async def test_multiple_suites_same_boundary(self, registry):
        """Multiple suites can be recorded for the same boundary."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        await self._setup_running_run(registry)
        for sid in ("suite_a", "suite_b"):
            record = PulseVerificationRecord(
                suite_id=sid,
                boundary_id="post_dev",
                cadence_interval_id=1,
                run_id="run_001",
                suite_outcome=SuiteOutcome.PASS,
            )
            await registry.record_pulse_verification("run_001", record)
        # Verify both were stored
        assert len(registry._pulse_verifications.get("run_001", [])) == 2

    async def test_multiple_repair_attempts(self, registry):
        """Records with different repair_attempt_number are distinct."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        await self._setup_running_run(registry)
        for attempt in (0, 1, 2):
            record = PulseVerificationRecord(
                suite_id="smoke",
                boundary_id="post_dev",
                cadence_interval_id=1,
                run_id="run_001",
                suite_outcome=SuiteOutcome.FAIL if attempt < 2 else SuiteOutcome.PASS,
                repair_attempt_number=attempt,
            )
            await registry.record_pulse_verification("run_001", record)
        assert len(registry._pulse_verifications.get("run_001", [])) == 3

    async def test_run_not_found_raises(self, registry):
        """RunNotFoundError for nonexistent run_id."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        record = PulseVerificationRecord(
            suite_id="s",
            boundary_id="b",
            cadence_interval_id=0,
            run_id="nonexistent",
            suite_outcome=SuiteOutcome.PASS,
        )
        with pytest.raises(RunNotFoundError):
            await registry.record_pulse_verification("nonexistent", record)

    async def test_terminal_run_raises(self, registry):
        """RunTerminalError when recording on a completed run."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        await self._setup_running_run(registry)
        await registry.update_run_status("run_001", RunStatus.COMPLETED)

        record = PulseVerificationRecord(
            suite_id="s",
            boundary_id="b",
            cadence_interval_id=0,
            run_id="run_001",
            suite_outcome=SuiteOutcome.PASS,
        )
        with pytest.raises(RunTerminalError):
            await registry.record_pulse_verification("run_001", record)

    async def test_record_with_repair_task_refs(self, registry):
        """Record with repair_task_refs populated."""
        from squadops.cycles.pulse_models import PulseVerificationRecord, SuiteOutcome

        await self._setup_running_run(registry)
        record = PulseVerificationRecord(
            suite_id="smoke",
            boundary_id="post_dev",
            cadence_interval_id=1,
            run_id="run_001",
            suite_outcome=SuiteOutcome.FAIL,
            repair_attempt_number=1,
            repair_task_refs=("task_repair_001", "task_repair_002"),
        )
        run = await registry.record_pulse_verification("run_001", record)
        assert run.run_id == "run_001"
        stored = registry._pulse_verifications["run_001"][-1]
        assert stored["repair_task_refs"] == ["task_repair_001", "task_repair_002"]


class TestRecordRunVerificationSummary:
    """Contract tests for record_run_verification_summary (SIP-0096 Phase 3 §10)."""

    async def _setup_terminal_run(self, registry):
        await registry.create_cycle(_make_cycle())
        await registry.create_run(_make_run())
        await registry.update_run_status("run_001", RunStatus.RUNNING)
        await registry.update_run_status("run_001", RunStatus.COMPLETED)

    async def test_records_summary_on_terminal_run(self, registry):
        """Written at finalize, so — unlike pulse — a TERMINAL run must be accepted,
        not rejected. The stored verdict is the SIP-0096 run verdict."""
        from squadops.cycles.verification_integrity import RunVerdict, aggregate_verification

        await self._setup_terminal_run(registry)
        await registry.record_run_verification_summary("run_001", aggregate_verification([]))
        assert registry._verification_summaries["run_001"].verdict is RunVerdict.ACCEPTED

    async def test_unknown_run_raises(self, registry):
        from squadops.cycles.verification_integrity import aggregate_verification

        with pytest.raises(RunNotFoundError):
            await registry.record_run_verification_summary("nope", aggregate_verification([]))

    async def test_refinalize_upserts_not_appends(self, registry):
        """A re-finalize supersedes the prior summary rather than erroring/appending —
        the final state wins (§6.5), not the union of attempts."""
        from squadops.cycles.verification_integrity import (
            CheckResult,
            RunVerdict,
            aggregate_verification,
        )

        await self._setup_terminal_run(registry)
        await registry.record_run_verification_summary("run_001", aggregate_verification([]))
        rejected = aggregate_verification([CheckResult(check_id="frontend_build", status="failed")])
        await registry.record_run_verification_summary("run_001", rejected)

        stored = registry._verification_summaries["run_001"]
        assert stored.verdict is RunVerdict.REJECTED
        assert stored.failed == ("frontend_build",)


class TestRunLoopSummary:
    """SIP-0108 §4.1: the run summary row — terminal-OK, an upsert, and absent for a run that
    was never given one."""

    async def _terminal_run(self, registry):
        await registry.create_cycle(_make_cycle())
        await registry.create_run(_make_run())
        await registry.update_run_status("run_001", RunStatus.RUNNING)
        await registry.update_run_status("run_001", RunStatus.COMPLETED)

    @staticmethod
    def _summary(calls: int):
        from squadops.cycles.llm_usage import RunUsage, UsageTotals
        from squadops.cycles.run_loop_summary import RunLoopSummary

        usage = RunUsage(
            by_task_type={"qa.test": UsageTotals(calls=calls)},
            tasks_reported=1,
            tasks_unreported=(),
        )
        return RunLoopSummary(run_id="run_001", usage=usage)

    async def test_a_terminal_run_records_and_a_refinalize_supersedes(self, registry):
        await self._terminal_run(registry)
        assert await registry.get_run_loop_summary("run_001") is None
        await registry.record_run_loop_summary("run_001", self._summary(3))
        await registry.record_run_loop_summary("run_001", self._summary(5))
        stored = await registry.get_run_loop_summary("run_001")
        assert stored.usage.total.calls == 5

    async def test_an_unknown_run_raises(self, registry):
        with pytest.raises(RunNotFoundError):
            await registry.record_run_loop_summary("nope", self._summary(1))


class TestListRunVerificationSummaries:
    """Contract tests for list_run_verification_summaries (SIP-0096 Phase 3 §10)."""

    async def test_returns_summaries_by_run_number_skipping_runless(self, registry):
        """One entry per run that recorded a summary, ordered by run_number; a run
        without one (e.g. still running) is omitted — not a None/gap."""
        from squadops.cycles.verification_integrity import (
            CheckResult,
            RunVerdict,
            aggregate_verification,
        )

        await registry.create_cycle(_make_cycle())
        for n in (1, 2, 3):
            await registry.create_run(_make_run(run_id=f"run_00{n}", run_number=n))
            await registry.update_run_status(f"run_00{n}", RunStatus.RUNNING)
            await registry.update_run_status(f"run_00{n}", RunStatus.COMPLETED)
        # run_002 deliberately records NO summary — it must be skipped, not surfaced.
        await registry.record_run_verification_summary("run_001", aggregate_verification([]))
        await registry.record_run_verification_summary(
            "run_003", aggregate_verification([CheckResult(check_id="x", status="failed")])
        )

        summaries = await registry.list_run_verification_summaries("cyc_001")
        assert [s.verdict for s in summaries] == [RunVerdict.ACCEPTED, RunVerdict.REJECTED]

    async def test_unknown_cycle_returns_empty(self, registry):
        assert await registry.list_run_verification_summaries("nope") == []


# ---------------------------------------------------------------------------
# #427: failure reason rides the terminal transition
# ---------------------------------------------------------------------------


async def test_failed_transition_persists_failure_reason(registry):
    """The reason written with FAILED must round-trip on get_run — a dropped
    write or unmapped read column would leave runs show blank again (#427)."""
    await registry.create_run(_make_run())
    await registry.update_run_status("run_001", RunStatus.RUNNING)

    updated = await registry.update_run_status(
        "run_001", RunStatus.FAILED, failure_reason="CycleError: build_profile is required"
    )
    assert updated.failure_reason == "CycleError: build_profile is required"

    fetched = await registry.get_run("run_001")
    assert fetched.failure_reason == "CycleError: build_profile is required"
    assert fetched.status == RunStatus.FAILED.value


async def test_non_terminal_transition_ignores_failure_reason(registry):
    """A reason passed on a non-terminal transition must not stick — otherwise
    a retried run would carry a stale reason while still RUNNING."""
    await registry.create_run(_make_run())
    updated = await registry.update_run_status(
        "run_001", RunStatus.RUNNING, failure_reason="should not persist"
    )
    assert updated.failure_reason is None


async def test_completed_run_has_no_failure_reason(registry):
    await registry.create_run(_make_run())
    await registry.update_run_status("run_001", RunStatus.RUNNING)
    updated = await registry.update_run_status("run_001", RunStatus.COMPLETED)
    assert updated.failure_reason is None


@pytest.mark.parametrize("later", ["update_run_status", "supersede_run", "cancel_run"])
async def test_a_direct_cancels_reason_is_kept_with_its_status(registry, later):
    """#3875. Bugs caught: the reason dropped on the way to the run; or a later reason-less attempt
    to end the run clearing it, after which the sweep cannot tell a person's cancel from a crash."""
    await registry.create_cycle(_make_cycle())
    await registry.create_run(_make_run())
    await registry.cancel_run("run_001", failure_reason="cancelled_without_successor")

    extra = [RunStatus.CANCELLED] if later == "update_run_status" else []
    with pytest.raises(IllegalStateTransitionError):
        await getattr(registry, later)("run_001", *extra)

    run = await registry.get_run("run_001")
    assert (run.status, run.failure_reason) == ("cancelled", "cancelled_without_successor")
