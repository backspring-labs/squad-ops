"""Tests for execute_cycle() multi-workload orchestration (SIP-0083 Phases 2-3).

Covers the orchestration loop, gate polling, run creation, duplicate guard,
event emission, refinement artifact writing, and artifact forwarding.

Test strategy: mock _cycle_registry and _cycle_event_bus. Patch execute_run
on the executor instance to track calls without dispatching real tasks.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd
from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.models import (
    ArtifactRef,
    Cycle,
    GateDecision,
    GateDecisionValue,
    Run,
    RunStatus,
    TaskFlowPolicy,
)
from squadops.cycles.run_loop_summary import RunTerminalDecision
from squadops.events.types import EventType

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_cycle(
    workload_sequence: list[dict] | None = None,
    applied_defaults_extra: dict | None = None,
    **kwargs,
) -> Cycle:
    """Build a Cycle with optional workload_sequence in applied_defaults."""
    applied_defaults = dict(applied_defaults_extra or {})
    if workload_sequence is not None:
        applied_defaults["workload_sequence"] = workload_sequence
    return Cycle(
        cycle_id=kwargs.get("cycle_id", "cyc_001"),
        project_id="proj_001",
        created_at=NOW,
        created_by="system",
        prd_ref=None,
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        applied_defaults=applied_defaults,
        execution_overrides=kwargs.get("execution_overrides", {}),
    )


def _make_run(
    run_id: str = "run_001",
    run_number: int = 1,
    status: str = "completed",
    workload_type: str | None = None,
    gate_decisions: tuple = (),
) -> Run:
    return Run(
        run_id=run_id,
        cycle_id="cyc_001",
        run_number=run_number,
        status=status,
        initiated_by="api",
        resolved_config_hash="hash_abc",
        workload_type=workload_type,
        gate_decisions=gate_decisions,
    )


def _gate_decision(gate_name: str, decision: str, notes: str | None = None) -> GateDecision:
    return GateDecision(
        gate_name=gate_name,
        decision=decision,
        decided_by="user",
        decided_at=NOW,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_registry():
    return AsyncMock()


@pytest.fixture
def mock_event_bus():
    return MagicMock()


@pytest.fixture
def executor(mock_registry, mock_event_bus):
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    vault = AsyncMock()
    vault.list_artifacts.return_value = []  # Default: no promoted artifacts
    exec_ = DispatchedFlowExecutor(
        cycle_registry=mock_registry,
        artifact_vault=vault,
        queue=AsyncMock(),
        squad_profile=AsyncMock(),
        task_timeout=5.0,
        project_registry=None,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )
    exec_._cycle_event_bus = mock_event_bus
    # Patch execute_run to track calls without real dispatch
    exec_.execute_run = AsyncMock()
    # Default to the cycle-create entry (first run = position 0), without a read of the
    # registry these tests script call by call. ``_entered_from_the_registry`` puts it back.
    exec_._cycle_entry._runs = AsyncMock(return_value=[])
    return exec_


def _entered_from_the_registry(executor) -> None:
    """The entry reads the cycle's runs, as it does live."""
    del executor._cycle_entry._runs


def _emit_types(mock_event_bus: MagicMock) -> list[str]:
    """Extract event types from all emit() calls."""
    return [c[0][0] for c in mock_event_bus.emit.call_args_list]


# ---------------------------------------------------------------------------
# Single-workload fast path
# ---------------------------------------------------------------------------


class TestSingleWorkloadFastPath:
    """D7: single-workload or missing sequence delegates to execute_run()."""

    async def test_missing_workload_sequence_delegates(self, executor, mock_registry):
        """No workload_sequence key → delegates to execute_run()."""
        cycle = _make_cycle(workload_sequence=None)
        mock_registry.get_cycle.return_value = cycle

        await executor.execute_cycle("cyc_001", "run_001", "profile_1")

        executor.execute_run.assert_awaited_once_with("cyc_001", "run_001", "profile_1")

    async def test_empty_workload_sequence_delegates(self, executor, mock_registry):
        """Empty workload_sequence list → delegates to execute_run()."""
        cycle = _make_cycle(workload_sequence=[])
        mock_registry.get_cycle.return_value = cycle

        await executor.execute_cycle("cyc_001", "run_001")

        executor.execute_run.assert_awaited_once_with("cyc_001", "run_001", None)

    async def test_single_entry_delegates(self, executor, mock_registry):
        """Single-entry workload_sequence → delegates to execute_run()."""
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}])
        mock_registry.get_cycle.return_value = cycle

        await executor.execute_cycle("cyc_001", "run_001")

        executor.execute_run.assert_awaited_once_with("cyc_001", "run_001", None)


# ---------------------------------------------------------------------------
# Multi-workload orchestration
# ---------------------------------------------------------------------------


class TestMultiWorkloadOrchestration:
    """Multi-workload cycle creates Runs sequentially."""

    async def test_two_workloads_creates_second_run(self, executor, mock_registry, mock_event_bus):
        """2-entry sequence: first run completes, second run created and executed."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 2
        mock_registry.create_run.assert_called_once()
        created = mock_registry.create_run.call_args[0][0]
        assert created.workload_type == "implementation"
        assert created.run_number == 2
        assert created.status == RunStatus.QUEUED.value
        assert created.initiated_by == "system"

    async def test_three_workloads_creates_all_runs(self, executor, mock_registry, mock_event_bus):
        """3-entry sequence creates all Runs sequentially."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
                {"type": "wrapup"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")
        run3 = _make_run("run_003", 3, "completed", "wrapup")

        mock_registry.get_run.side_effect = [run1, run2, run3]
        # list_runs called twice per advancement: once in execute_cycle
        # duplicate guard, once inside _create_next_workload_run
        mock_registry.list_runs.side_effect = [
            [run1],  # duplicate guard after workload 0
            [run1],  # _create_next_workload_run for run2
            [run1, run2],  # duplicate guard after workload 1
            [run1, run2],  # _create_next_workload_run for run3
        ]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 3
        assert mock_registry.create_run.call_count == 2


# ---------------------------------------------------------------------------
# Mid-sequence resume (#257)
# ---------------------------------------------------------------------------


class TestStartingWorkloadIndex:
    """#257: the entry maps a run to its workload position so
    execute_cycle can resume mid-sequence instead of always starting at 0."""

    @staticmethod
    async def _index(executor, run_id: str) -> int:
        cycle = executor._cycle_registry.get_cycle.return_value
        cycle = cycle if isinstance(cycle, Cycle) else _make_cycle()
        executor._build_forwarding_overrides = AsyncMock(return_value=None)
        return (await executor._cycle_entry.at(cycle, run_id, reentry=False)).index

    def _bare_executor(self, registry):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        return DispatchedFlowExecutor(
            cycle_registry=registry,
            artifact_vault=AsyncMock(),
            queue=AsyncMock(),
            squad_profile=AsyncMock(),
            task_timeout=5.0,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    @pytest.mark.parametrize(
        ("run_id", "expected"),
        [("run_001", 0), ("run_002", 1), ("run_003", 2)],
    )
    async def test_index_matches_run_position(self, mock_registry, run_id, expected):
        """A run's index is its position among non-cancelled runs (run_number order)."""
        mock_registry.list_runs.return_value = [
            _make_run("run_001", 1, "completed", "framing"),
            _make_run("run_002", 2, "paused", "implementation"),
            _make_run("run_003", 3, "queued", "wrapup"),
        ]
        ex = self._bare_executor(mock_registry)
        assert await self._index(ex, run_id) == expected

    async def test_cancelled_runs_are_skipped(self, mock_registry):
        """A cancelled run occupies no workload position — later runs shift down."""
        mock_registry.list_runs.return_value = [
            _make_run("run_001", 1, "completed", "framing"),
            _make_run("run_cx", 2, "cancelled", "implementation"),
            _make_run("run_003", 3, "paused", "implementation"),
        ]
        ex = self._bare_executor(mock_registry)
        # run_003 is the 2nd non-cancelled run → index 1, not 2
        assert await self._index(ex, "run_003") == 1

    async def test_framing_reroll_preserves_positional_index(self, mock_registry):
        """#522 resume-safety: a re-rolled cycle has a CANCELLED rejected framing
        run plus the live one; the implementation run must still resolve to index
        1, not 2 — the invariant that lets the re-roll reuse _create_next_workload_run
        and the duplicate guard without corrupting resume."""
        mock_registry.list_runs.return_value = [
            _make_run("run_001", 1, "cancelled", "framing"),  # rejected attempt
            _make_run("run_002", 2, "completed", "framing"),  # the re-roll
            _make_run("run_003", 3, "running", "implementation"),
        ]
        ex = self._bare_executor(mock_registry)
        assert await self._index(ex, "run_002") == 0
        assert await self._index(ex, "run_003") == 1

    async def test_retry_after_failed_run_resolves_to_the_same_position(self, mock_registry):
        """#880 (roll 14, run_ae48ceb8d12d): a failed implementation occupied its
        slot, so the retry indexed past the 2-entry sequence and sat queued
        forever with no error. Typed resolution maps both runs to position 1."""
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle
        mock_registry.list_runs.return_value = [
            _make_run("run_001", 1, "completed", "framing"),
            _make_run("run_002", 2, "failed", "implementation"),
            _make_run("run_003", 3, "queued", "implementation"),  # the retry
        ]
        ex = self._bare_executor(mock_registry)
        assert await self._index(ex, "run_003") == 1
        assert await self._index(ex, "run_002") == 1
        assert await self._index(ex, "run_001") == 0

    async def test_untyped_runs_keep_the_positional_map(self, mock_registry):
        """Legacy runs without workload_type must resolve exactly as before —
        the typed path is additive, never a behavior change for old cycles."""
        mock_registry.list_runs.return_value = [
            _make_run("run_001", 1, "completed", None),
            _make_run("run_002", 2, "failed", None),
            _make_run("run_003", 3, "queued", None),
        ]
        ex = self._bare_executor(mock_registry)
        assert await self._index(ex, "run_003") == 2

    async def test_unknown_run_defaults_to_zero(self, mock_registry):
        """A run not among the cycle's runs falls back to the start (index 0)."""
        mock_registry.list_runs.return_value = [_make_run("run_001", 1, "completed")]
        ex = self._bare_executor(mock_registry)
        assert await self._index(ex, "ghost") == 0


class TestResumeMidSequence:
    """#257: resuming a later workload's run starts the loop at its position.

    The bug #256 made reachable (wiring resume → execute_cycle): with the old
    `enumerate` loop, resuming run_002 ran it as workload 0, double-executed it,
    and re-polled the framing→impl gate. The fix starts at the run's index.
    """

    async def test_resume_at_index_one_skips_completed_first_workload(
        self, executor, mock_registry, mock_event_bus
    ):
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
                {"type": "wrapup"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")
        run3 = _make_run("run_003", 3, "completed", "wrapup")

        # Resume the implementation run (position 1); run_003 already exists (reused).
        _entered_from_the_registry(executor)
        mock_registry.get_run.side_effect = [run2, run3]
        mock_registry.list_runs.return_value = [run1, run2, run3]

        await executor.execute_cycle("cyc_001", "run_002")

        # Only the resumed impl run and wrapup execute — framing (already done) is
        # NOT re-run, and the resumed run runs exactly once.
        executed = [c[0][1] for c in executor.execute_run.call_args_list]
        assert executed == ["run_002", "run_003"]
        assert "run_001" not in executed
        mock_registry.create_run.assert_not_called()
        # Workloads are labeled by their true position (no framing mislabel).
        completed_types = [
            c[1]["payload"]["workload_type"]
            for c in mock_event_bus.emit.call_args_list
            if c[0][0] == EventType.WORKLOAD_COMPLETED
        ]
        assert completed_types == ["implementation", "wrapup"]


class TestForwardingRebuildOnEntry:
    """#434: a mid-sequence entry rebuilds forwarding from durable state.

    Forwarding overrides used to exist only in the memory of the running
    execute_cycle loop — a post-crash retry started workload N with
    forwarding_overrides=None, so the implementation run never received the
    framing run's promoted artifacts (including the gate-approved plan) and
    silently fell back to static task steps.
    """

    @staticmethod
    def _forwarding_reads(executor) -> list:
        """The vault reads the forwarding rebuild makes, which are by prior run. The cycle's
        completion also reads the vault, by cycle, to write its failure records (SIP-0109 §14);
        that read is not forwarding, and these tests are about forwarding."""
        return [
            c.kwargs
            for c in executor._artifact_vault.list_artifacts.await_args_list
            if "run_id" in c.kwargs
        ]

    def _artifact(self, artifact_id: str, artifact_type: str, minute: int) -> ArtifactRef:
        return ArtifactRef(
            artifact_id=artifact_id,
            project_id="proj_001",
            artifact_type=artifact_type,
            filename=f"{artifact_id}.txt",
            content_hash="h",
            size_bytes=10,
            media_type="text/plain",
            created_at=datetime(2026, 1, 15, 12, minute, 0, tzinfo=UTC),
            promotion_status="promoted",
        )

    async def test_post_crash_retry_forwards_prior_workload_artifacts(
        self, executor, mock_registry
    ):
        # The incident shape (cyc_9d775e1aebeb): framing completed + promoted,
        # process died, bad retry cancelled, fresh retry at position 1.
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "cancelled", None)
        run3 = _make_run("run_003", 3, "completed", "implementation")
        _entered_from_the_registry(executor)
        mock_registry.list_runs.return_value = [run1, run2, run3]
        mock_registry.get_run.return_value = run3

        plan_artifact = self._artifact("art_plan", "control_implementation_plan", minute=0)
        code_artifact = self._artifact("art_code", "code", minute=1)
        executor._artifact_vault.list_artifacts.return_value = [plan_artifact, code_artifact]

        await executor.execute_cycle("cyc_001", "run_003")

        assert self._forwarding_reads(executor) == [
            {"run_id": "run_001", "promotion_status": "promoted"}
        ]
        forwarded = executor.execute_run.call_args_list[0][1]["forwarding_overrides"]
        assert forwarded["prior_workload_artifact_refs"] == ["art_plan", "art_code"]
        # framing → plan refs carry only document/plan types, not code
        assert forwarded["plan_artifact_refs"] == ["art_plan"]

    async def test_fresh_start_does_not_rebuild(self, executor, mock_registry):
        # Rebuild must never fire at position 0 — a fresh cycle has no prior
        # workload, and forwarding starts empty exactly as before #434.
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "failed", "framing")
        mock_registry.get_run.return_value = run1
        mock_registry.list_runs.return_value = [run1]

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.call_args_list[0][1]["forwarding_overrides"] is None
        assert self._forwarding_reads(executor) == []

    async def test_prior_run_not_completed_degrades_to_no_forwarding(self, executor, mock_registry):
        # A failed prior workload has nothing trustworthy to forward — the
        # resumed run executes without overrides instead of crashing or
        # forwarding a failed run's leftovers.
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "failed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")
        _entered_from_the_registry(executor)
        mock_registry.list_runs.return_value = [run1, run2]
        mock_registry.get_run.return_value = run2

        await executor.execute_cycle("cyc_001", "run_002")

        assert executor.execute_run.call_args_list[0][1]["forwarding_overrides"] is None
        assert self._forwarding_reads(executor) == []

    async def test_retry_forwarding_skips_the_failed_run_at_its_own_position(
        self, executor, mock_registry
    ):
        """#880 refusal 2: the bare positional prior pick landed on the FAILED
        implementation ("prior workload run … is 'failed', not completed" —
        runtime-api 2026-08-13 00:01:11) and forwarding degraded, so the retry
        entered without the framing's promoted plan. The prior is now the last
        COMPLETED run at the preceding POSITION — the framing, past the failed
        sibling."""
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        framing = _make_run("run_001", 1, "completed", "framing")
        failed_impl = _make_run("run_002", 2, "failed", "implementation")
        mock_registry.list_runs.return_value = [
            framing,
            failed_impl,
            _make_run("run_003", 3, "queued", "implementation"),
        ]
        executor._build_forwarding_overrides = AsyncMock(return_value={"k": "v"})

        _entered_from_the_registry(executor)

        entry = await executor._cycle_entry.at(cycle, "run_003", reentry=False)

        assert entry.forwarding_overrides == {"k": "v"}
        prior = executor._build_forwarding_overrides.await_args.args[1]
        assert prior.run_id == "run_001"  # the framing, not the failed impl

    async def test_missing_prior_run_degrades_to_no_forwarding(self, executor, mock_registry):
        # Defensive: an index pointing past the known runs (registry drift)
        # must degrade, not IndexError inside the orchestration loop. #880: the
        # prior is now "last COMPLETED run at the position" — a FAILED run at
        # the prior position is exactly the no-usable-prior case, so it also
        # pins that a failed prior never feeds forwarding (the RC-4 shape).
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle
        run2 = _make_run("run_002", 2, "failed", "implementation")
        _entered_from_the_registry(executor)
        executor._cycle_entry.starting_index = MagicMock(return_value=2)
        mock_registry.list_runs.return_value = [run2]
        mock_registry.get_run.return_value = run2

        await executor.execute_cycle("cyc_001", "run_002")

        # start_index 2 on a 2-entry sequence: loop body never runs, and the
        # rebuild finds no COMPLETED run at position 1 — degrade, no forwarding.
        assert self._forwarding_reads(executor) == []


# ---------------------------------------------------------------------------
# Failed/cancelled run stops orchestration
# ---------------------------------------------------------------------------


class TestOrchestrationStopping:
    """Failed or cancelled run stops the orchestration loop."""

    @pytest.mark.parametrize("terminal_status", ["failed", "cancelled"])
    async def test_terminal_run_stops_orchestration(
        self, executor, mock_registry, mock_event_bus, terminal_status
    ):
        """Failed or cancelled first run → no second run created."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, terminal_status, "framing")
        mock_registry.get_run.return_value = run1

        await executor.execute_cycle("cyc_001", "run_001")

        executor.execute_run.assert_awaited_once()
        mock_registry.create_run.assert_not_called()
        # WORKLOAD_COMPLETED emitted with correct terminal_status
        emit_call = mock_event_bus.emit.call_args
        assert emit_call[0][0] == EventType.WORKLOAD_COMPLETED
        payload = emit_call[1]["payload"]
        assert payload["terminal_status"] == terminal_status
        assert payload["workload_type"] == "framing"


# ---------------------------------------------------------------------------
# Inter-workload gates
# ---------------------------------------------------------------------------


class TestInterWorkloadGates:
    """Gate decisions control workload advancement."""

    async def test_approved_gate_advances_to_next_workload(
        self, executor, mock_registry, mock_event_bus
    ):
        """approved gate decision → next workload Run created and executed."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1_no_decision = _make_run("run_001", 1, "completed", "framing")
        run1_with_decision = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(_gate_decision("progress_plan_review", GateDecisionValue.APPROVED),),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        # get_run calls: status check, _is_cancelled inside poll, poll get_run,
        # then status check after second execute_run
        mock_registry.get_run.side_effect = [
            run1_no_decision,  # status check after execute_run
            run1_no_decision,  # _is_cancelled in _poll (not cancelled)
            run1_with_decision,  # _poll finds decision
            run2,  # status check after second execute_run
        ]
        # list_runs: duplicate guard + _create_next_workload_run
        mock_registry.list_runs.side_effect = [
            [run1_with_decision],
            [run1_with_decision],
        ]
        mock_registry.create_run.side_effect = lambda r: r

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 2
        mock_registry.create_run.assert_called_once()

    async def test_rejected_gate_stops_orchestration(self, executor, mock_registry, mock_event_bus):
        """rejected gate → no next workload Run created."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_with_rejection = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(_gate_decision("progress_plan_review", GateDecisionValue.REJECTED),),
        )

        # get_run: status check, _is_cancelled in poll, poll get_run
        mock_registry.get_run.side_effect = [
            run1,  # status check after execute_run
            run1,  # _is_cancelled in _poll (not cancelled)
            run1_with_rejection,  # _poll finds rejection
        ]

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        executor.execute_run.assert_awaited_once()
        mock_registry.create_run.assert_not_called()

    async def test_returned_for_revision_revises_framing_and_never_advances(
        self, executor, mock_registry, mock_event_bus
    ):
        """#466's guard, preserved through #811's change of mechanism.

        The defect #466 fixed was the 3.10 false-approve: revision advanced the sequence
        and spawned implementation with the un-revised plan. That must still be
        impossible. What changed is what happens *instead* — #811 re-executes framing
        with the reviewer's notes rather than stopping, so the assertion moves from "no
        run is created" to "the run created is a FRAMING revision, never implementation".
        """
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ],
            applied_defaults_extra={"manifest_max_attempts": 1},
        )
        mock_registry.get_cycle.return_value = cycle

        revision = _gate_decision(
            "progress_plan_review",
            GateDecisionValue.RETURNED_FOR_REVISION,
            notes="drop the pagination assumption and ask instead",
        )
        run1 = _make_run("run_001", 1, "completed", "framing", gate_decisions=(revision,))
        run2 = _make_run("run_002", 2, "completed", "framing", gate_decisions=(revision,))

        async def _get_run(run_id):
            return run1 if run_id == "run_001" else run2

        mock_registry.get_run.side_effect = _get_run
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        created = [c.args[0] for c in mock_registry.create_run.await_args_list]
        assert len(created) == 1, "budget is 1, so exactly one revision may be created"
        assert created[0].workload_type == "framing"
        assert not [r for r in created if r.workload_type == "implementation"], (
            "revision is not an approval — implementation must never start on the un-revised design"
        )
        # The superseded run is cancelled, or two non-cancelled runs occupy one
        # workload position (#257/D14).
        mock_registry.supersede_run.assert_awaited_once_with("run_001")

    async def test_revision_stops_once_its_budget_is_spent(
        self, executor, mock_registry, mock_event_bus
    ):
        """An unbounded revision loop would let a reviewer who keeps returning the design
        spin framing forever. The second request, with a budget of 1 already spent, stops
        the sequence instead of creating a third run."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ],
            applied_defaults_extra={"manifest_max_attempts": 1},
        )
        mock_registry.get_cycle.return_value = cycle

        revision = _gate_decision(
            "progress_plan_review", GateDecisionValue.RETURNED_FOR_REVISION, notes="again"
        )
        run1 = _make_run("run_001", 1, "completed", "framing", gate_decisions=(revision,))
        # The revision run's id is generated, so match on anything-but-the-first.
        run2 = _make_run("run_002", 2, "completed", "framing", gate_decisions=(revision,))

        async def _get_run(run_id):
            return run1 if run_id == "run_001" else run2

        mock_registry.get_run.side_effect = _get_run
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        assert mock_registry.create_run.await_count == 1, "the budget bounds the loop"

    async def test_unrecognized_decision_never_advances(
        self, executor, mock_registry, mock_event_bus
    ):
        """#466 exhaustive-dispatch guard: a decision value outside the known
        approval set must stop the sequence, not silently act as an approval."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_with_unknown = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(_gate_decision("progress_plan_review", "deferred"),),
        )

        mock_registry.get_run.side_effect = [
            run1,
            run1,
            run1_with_unknown,
        ]

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        executor.execute_run.assert_awaited_once()
        mock_registry.create_run.assert_not_called()

    async def test_a_gate_that_raises_ends_the_cycle_gate_failed(self, executor, mock_registry):
        """#2213: enters at ``execute_cycle`` with the real gate. A proposal run reaching the
        increment gate on a cycle that cannot submit it raises inside the gate. Bug caught: the
        raise escaped ``execute_cycle`` into a task nothing awaits, so the cycle never reached the
        completion boundary and its campaign waited at ``at_proposal`` with no row."""
        from squadops.cycles.cycle_end import CycleStopReason

        cycle = _make_cycle(
            workload_sequence=[
                {"type": "proposal", "gate": "progress_increment_ruling"},
                {"type": "framing"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle
        proposal = _make_run("run_001", 1, "completed", "proposal")
        mock_registry.get_run.return_value = proposal
        executor._cycle_completion.end = AsyncMock()

        await executor.execute_cycle("cyc_001", "run_001")

        executor._cycle_completion.end.assert_awaited_once_with(
            "cyc_001", proposal, CycleStopReason.GATE_FAILED, detail=None
        )
        mock_registry.create_run.assert_not_called()

    async def test_a_run_cancelled_at_its_gate_reaches_the_campaign_as_stored(
        self, executor, mock_registry, caplog
    ):
        """#2301: enters at ``execute_cycle`` with the real gate and the real completion boundary.
        A plan gate waits after its framing run completed, and an expired escalation cancels the
        run there (SIP-0109 §24bj). Bugs caught: the campaign told the run as the executor loaded
        it before the gate, still ``completed``, so ``cycle_ending`` never read the park and every
        expiry was decided as an unverified build (live: ``cmp_62e17d6d4773``); and the
        cancellation logged as a gate failure, with a traceback."""
        import dataclasses

        from squadops.campaigns.models import PlanGate
        from squadops.cycles.cycle_end import CycleStopReason

        cycle = dataclasses.replace(
            _make_cycle(
                workload_sequence=[
                    {"type": "framing", "gate": "progress_plan_review"},
                    {"type": "implementation"},
                ]
            ),
            campaign_id="cmp_001",
        )
        mock_registry.get_cycle.return_value = cycle
        completed = _make_run("run_001", 1, "completed", "framing")
        cancelled = _make_run("run_001", 1, "cancelled", "framing")
        mock_registry.get_run.side_effect = [
            completed,  # status check after the framing run
            cancelled,  # the gate's poll: the expiry cancelled it
            cancelled,  # the ending's read
        ]
        executor._campaign_progress = AsyncMock()
        # A supervised campaign's gate waits on the same poll a tier escalation waits on.
        executor._campaign_registry = AsyncMock()
        executor._campaign_registry.get_campaign.return_value = MagicMock(
            policy=MagicMock(plan_gate=PlanGate.SUPERVISED)
        )

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        heard = executor._campaign_progress.cycle_ended.await_args.args
        assert (heard[1].status, heard[2]) == ("cancelled", CycleStopReason.RUN_CANCELLED)
        assert not [r for r in caplog.records if r.levelname == "ERROR"]
        mock_registry.create_run.assert_not_called()

    async def test_a_gate_that_cant_read_a_recorded_artifact_ends_the_cycle_as_the_environments(
        self, executor, mock_registry, caplog
    ):
        """#3128 (SIP-0109 §24ei): enters at ``execute_cycle`` with the real gate and the real
        completion boundary. The framing run completed, and the gate's read of one of its
        artifacts fails. Bugs caught: the ref skipped, so the gate found "no plan" and rejected
        it for the squad to re-roll; the raise recorded as ``gate_failed``, which a Campaign
        reads as its plan stopped at the gate; and the artifact named only in a log line, so
        the ending the Campaign re-hears from can't say which one it was."""
        import dataclasses
        import logging

        from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd

        cycle = dataclasses.replace(
            _make_cycle(
                workload_sequence=[
                    {"type": "framing", "gate": "progress_plan_review"},
                    {"type": "implementation"},
                ]
            ),
            campaign_id="cmp_001",
        )
        mock_registry.get_cycle.return_value = cycle
        framing = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing"), artifact_refs=("art_lost",)
        )
        mock_registry.get_run.return_value = framing
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=ConnectionError("the vault didn't answer")
        )
        executor._campaign_progress = AsyncMock()

        with caplog.at_level(logging.ERROR):
            await executor.execute_cycle("cyc_001", "run_001")

        [recorded] = [c.args[0] for c in mock_registry.record_cycle_end.await_args_list]
        assert recorded == RecordedEnd(
            "cyc_001",
            "run_001",
            CycleStopReason.GATE_INPUT_UNAVAILABLE,
            "an artifact of the run its gate reads (artifact art_lost) couldn't be read from "
            "the vault (artifact_unretrieved): ConnectionError: the vault didn't answer. The "
            "run's record names it, so it is never treated as absent",
        )
        heard = executor._campaign_progress.cycle_ended.await_args.args
        assert (heard[1].run_id, heard[2]) == ("run_001", CycleStopReason.GATE_INPUT_UNAVAILABLE)
        messages = [r.getMessage() for r in caplog.records]
        assert "inter_workload_gate_input_unavailable" in messages
        assert "inter_workload_gate_failed" not in messages
        mock_registry.create_run.assert_not_called()

    async def test_no_gate_skips_polling(self, executor, mock_registry, mock_event_bus):
        """No gate on workload entry → advances without polling."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},  # No gate key
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 2
        # No GATE_AWAITING event emitted
        assert EventType.WORKLOAD_GATE_AWAITING not in _emit_types(mock_event_bus)

    async def test_auto_gate_skips_polling(self, executor, mock_registry, mock_event_bus):
        """gate: "auto" advances without polling — no GATE_AWAITING emitted."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "implementation", "gate": "auto"},
                {"type": "wrapup"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "implementation")
        run2 = _make_run("run_002", 2, "completed", "wrapup")

        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 2
        assert EventType.WORKLOAD_GATE_AWAITING not in _emit_types(mock_event_bus)

    async def test_mixed_named_and_auto_gates(self, executor, mock_registry, mock_event_bus):
        """Named gate polls, auto gate auto-progresses in same cycle."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_approval_required"},
                {"type": "implementation", "gate": "auto"},
                {"type": "wrapup"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(
                _gate_decision("progress_approval_required", GateDecisionValue.APPROVED),
            ),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")
        run3 = _make_run("run_003", 3, "completed", "wrapup")

        # get_run calls:
        # 1. status check after run1 execute_run
        # 2. _is_cancelled in poll
        # 3. poll finds decision
        # 4. status check after run2 execute_run
        # 5. status check after run3 execute_run
        mock_registry.get_run.side_effect = [
            run1,  # status check
            run1,  # _is_cancelled
            run1_decided,  # poll finds decision
            run2,  # status check
            run3,  # status check
        ]
        mock_registry.list_runs.side_effect = [
            [run1_decided],  # dup guard after workload 0
            [run1_decided],  # create run for workload 1
            [run1_decided, run2],  # dup guard after workload 1
            [run1_decided, run2],  # create run for workload 2
        ]
        mock_registry.create_run.side_effect = lambda r: r

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 3
        types = _emit_types(mock_event_bus)
        # Named gate emits GATE_AWAITING, auto gate does not
        assert types.count(EventType.WORKLOAD_GATE_AWAITING) == 1
        assert types.count(EventType.WORKLOAD_COMPLETED) == 3


# ---------------------------------------------------------------------------
# Positional duplicate guard
# ---------------------------------------------------------------------------


class TestDuplicateRunGuard:
    """D14: existing next run is reused, not re-created."""

    async def test_existing_next_run_reused(self, executor, mock_registry, mock_event_bus):
        """If a non-cancelled run already exists at position i+1, reuse it."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        existing_run2 = _make_run("run_existing", 2, "queued", "implementation")
        run2_completed = _make_run("run_existing", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run2_completed]
        # list_runs returns both runs — run2 already exists
        mock_registry.list_runs.return_value = [run1, existing_run2]

        await executor.execute_cycle("cyc_001", "run_001")

        # No new run created — existing one reused
        mock_registry.create_run.assert_not_called()
        # execute_run called with existing run's ID
        second_call = executor.execute_run.call_args_list[1]
        assert second_call[0][1] == "run_existing"


# ---------------------------------------------------------------------------
# Event emission
# ---------------------------------------------------------------------------


class TestEventEmission:
    """Correct events emitted at each orchestration point."""

    async def test_completed_workload_emits_workload_completed(
        self, executor, mock_registry, mock_event_bus
    ):
        """Each completed workload emits WORKLOAD_COMPLETED with terminal_status."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        types = _emit_types(mock_event_bus)
        assert types.count(EventType.WORKLOAD_COMPLETED) == 2
        # First WORKLOAD_COMPLETED payload
        first_completed = [
            c for c in mock_event_bus.emit.call_args_list if c[0][0] == EventType.WORKLOAD_COMPLETED
        ][0]
        assert first_completed[1]["payload"]["terminal_status"] == "completed"

    async def test_gate_emits_gate_awaiting(self, executor, mock_registry, mock_event_bus):
        """Gate polling emits WORKLOAD_GATE_AWAITING before polling."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(_gate_decision("progress_plan_review", GateDecisionValue.APPROVED),),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        # get_run: status check, _is_cancelled, poll finds decision, status check run2
        mock_registry.get_run.side_effect = [run1, run1, run1_decided, run2]
        mock_registry.list_runs.side_effect = [[run1_decided], [run1_decided]]
        mock_registry.create_run.side_effect = lambda r: r

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        types = _emit_types(mock_event_bus)
        assert EventType.WORKLOAD_GATE_AWAITING in types
        gate_call = [
            c
            for c in mock_event_bus.emit.call_args_list
            if c[0][0] == EventType.WORKLOAD_GATE_AWAITING
        ][0]
        assert gate_call[1]["payload"]["gate_name"] == "progress_plan_review"

    async def test_advancement_emits_workload_advanced(
        self, executor, mock_registry, mock_event_bus
    ):
        """Creating next run emits WORKLOAD_ADVANCED with next workload_type."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        types = _emit_types(mock_event_bus)
        assert EventType.WORKLOAD_ADVANCED in types
        advanced_call = [
            c for c in mock_event_bus.emit.call_args_list if c[0][0] == EventType.WORKLOAD_ADVANCED
        ][0]
        assert advanced_call[1]["payload"]["workload_type"] == "implementation"

    async def test_full_event_sequence_for_two_workloads(
        self, executor, mock_registry, mock_event_bus
    ):
        """2-workload no-gate cycle emits: COMPLETED, ADVANCED, COMPLETED."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        types = _emit_types(mock_event_bus)
        assert types == [
            EventType.WORKLOAD_COMPLETED,
            EventType.WORKLOAD_ADVANCED,
            EventType.WORKLOAD_COMPLETED,
        ]


# ---------------------------------------------------------------------------
# _poll_inter_workload_gate
# ---------------------------------------------------------------------------


class TestPollInterWorkloadGate:
    """_poll_inter_workload_gate polls until decision appears."""

    async def test_returns_decision_when_found(self, executor, mock_registry):
        """Returns the GateDecision when gate_name matches."""
        cycle = _make_cycle()
        mock_registry.get_cycle.return_value = cycle
        decision = _gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        run_with_decision = _make_run(
            gate_decisions=(decision,),
        )
        mock_registry.get_run.return_value = run_with_decision

        result = await executor._workload_gate._poll_inter_workload_gate(
            "run_001", cycle, "progress_plan_review"
        )

        assert result.gate_name == "progress_plan_review"
        assert result.decision == GateDecisionValue.APPROVED

    async def test_polls_until_decision_arrives(self, executor, mock_registry):
        """Polls repeatedly until a decision for the gate appears."""
        cycle = _make_cycle()
        mock_registry.get_cycle.return_value = cycle
        run_no_decision = _make_run(gate_decisions=())
        decision = _gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        run_with_decision = _make_run(gate_decisions=(decision,))

        # Each poll iteration: _is_cancelled→get_run, then explicit get_run
        # 2 iterations without decision, 1 iteration finds it = 6 get_run calls
        mock_registry.get_run.side_effect = [
            run_no_decision,  # _is_cancelled iter 1
            run_no_decision,  # poll get_run iter 1
            run_no_decision,  # _is_cancelled iter 2
            run_no_decision,  # poll get_run iter 2
            run_no_decision,  # _is_cancelled iter 3
            run_with_decision,  # poll get_run iter 3 — found
        ]

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            result = await executor._workload_gate._poll_inter_workload_gate(
                "run_001", cycle, "progress_plan_review"
            )

        assert result.decision == GateDecisionValue.APPROVED
        assert mock_registry.get_run.call_count == 6

    async def test_cancellation_during_poll_raises(self, executor, mock_registry):
        """Cancellation check during polling raises _CancellationError."""
        from squadops.execution.dispatched_flow_executor import _CancellationError

        cycle = _make_cycle()
        # _is_cancelled returns True
        executor._cancelled.add("run_001")

        with pytest.raises(_CancellationError):
            await executor._workload_gate._poll_inter_workload_gate(
                "run_001", cycle, "progress_plan_review"
            )

    async def test_a_decision_on_a_cancelled_cycle_is_never_returned(self, executor, mock_registry):
        """#3568: the run at the gate has completed, so the cycle's cancel leaves it as it was. The
        wait read the run alone, and carried on with whatever was decided there afterwards."""
        from squadops.execution.execution_errors import _CancellationError

        cycle = _make_cycle()
        mock_registry.get_cycle.return_value = dataclasses.replace(cycle, cancelled=True)
        approved = _gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        mock_registry.get_run.return_value = _make_run(gate_decisions=(approved,))

        with pytest.raises(_CancellationError):
            await executor._workload_gate._poll_inter_workload_gate(
                "run_001", cycle, "progress_plan_review"
            )


# ---------------------------------------------------------------------------
# _create_next_workload_run
# ---------------------------------------------------------------------------


class TestCreateNextWorkloadRun:
    """_create_next_workload_run creates a properly formed Run."""

    async def test_creates_run_with_correct_fields(self, executor, mock_registry):
        """New Run has correct run_number, status, workload_type, initiated_by."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "framing")
        mock_registry.list_runs.return_value = [completed]
        mock_registry.create_run.side_effect = lambda r: r

        result = await executor._create_next_workload_run(
            cycle, completed, {"type": "implementation"}, config_hash="hash_abc"
        )

        assert result.run_number == 2
        assert result.status == RunStatus.QUEUED.value
        assert result.workload_type == "implementation"
        assert result.initiated_by == "system"
        assert result.cycle_id == "cyc_001"
        assert result.resolved_config_hash == "hash_abc"
        assert result.run_id.startswith("run_")

    async def test_run_number_increments_from_max(self, executor, mock_registry):
        """run_number is max(existing) + 1, even with gaps."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed")
        run3 = _make_run("run_003", 3, "cancelled")  # Gap: no run 2
        mock_registry.list_runs.return_value = [completed, run3]
        mock_registry.create_run.side_effect = lambda r: r

        result = await executor._create_next_workload_run(
            cycle, completed, {"type": "implementation"}, config_hash="hash"
        )

        assert result.run_number == 4  # max(1,3) + 1


# ---------------------------------------------------------------------------
# Helpers for Phase 3 (artifact forwarding)
# ---------------------------------------------------------------------------

T1 = datetime(2026, 1, 15, 10, 0, 0, tzinfo=UTC)
T2 = datetime(2026, 1, 15, 11, 0, 0, tzinfo=UTC)
T3 = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def _make_artifact_ref(
    artifact_id: str,
    run_id: str = "run_001",
    artifact_type: str = "code",
    promotion_status: str = "promoted",
    created_at: datetime = T1,
) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=artifact_id,
        project_id="proj_001",
        artifact_type=artifact_type,
        filename=f"{artifact_id}.txt",
        content_hash="abc",
        size_bytes=100,
        media_type="text/plain",
        created_at=created_at,
        cycle_id="cyc_001",
        run_id=run_id,
        promotion_status=promotion_status,
    )


# ---------------------------------------------------------------------------
# Refinement artifact writing (Phase 3a)
# ---------------------------------------------------------------------------


class TestRefinementArtifactWriting:
    """approved_with_refinements writes refinement_notes.md artifact."""

    async def test_approved_with_refinements_writes_artifact(
        self, executor, mock_registry, mock_event_bus
    ):
        """approved_with_refinements with notes writes refinement_notes.md."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(
                _gate_decision(
                    "progress_plan_review",
                    GateDecisionValue.APPROVED_WITH_REFINEMENTS,
                    notes="Add error handling to the parser",
                ),
            ),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        # get_run: status check, _is_cancelled, poll finds decision, status check run2
        mock_registry.get_run.side_effect = [run1, run1, run1_decided, run2]
        mock_registry.list_runs.side_effect = [[run1_decided], [run1_decided]]
        mock_registry.create_run.side_effect = lambda r: r
        # Vault returns empty for forwarding overrides
        executor._artifact_vault.list_artifacts.return_value = []

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        # store() called with a refinement artifact, beside the plan gate's review packet (#950)
        vault = executor._artifact_vault
        [(stored_ref, stored_content)] = [
            c.args
            for c in vault.store.call_args_list
            if c.args[0].filename != "plan_review_packet.md"
        ]
        assert stored_ref.filename == "refinement_notes.md"
        assert stored_ref.artifact_type == "document"
        assert stored_ref.run_id == "run_001"
        assert stored_ref.media_type == "text/markdown"
        assert stored_ref.metadata == {"producing_task_type": "gate.refinement_notes"}
        assert b"Add error handling to the parser" in stored_content

        # append_artifact_refs called to register on run
        mock_registry.append_artifact_refs.assert_called_once()
        call_args = mock_registry.append_artifact_refs.call_args
        assert call_args[0][0] == "run_001"
        assert stored_ref.artifact_id in call_args[0][1]

    async def test_the_notes_are_promoted_and_forwarded_with_the_plan(
        self, executor, mock_registry, tmp_path
    ):
        """#2029: the decision promotes the run's artifacts when it is recorded, and the notes
        are written later, when the gate reads it. Bug caught: notes stored ``working``, which
        the next workload's forwarding (promoted artifacts only) never carries, so the record
        of what the operator asked for stops at the framing run. Entered at ``execute_cycle``
        with a real vault; the next workload's forwarding is read as ``execute_run`` gets it."""
        from adapters.cycles.filesystem_artifact_vault import FilesystemArtifactVault

        vault = FilesystemArtifactVault(tmp_path)
        executor._artifact_vault = vault
        mock_registry.get_cycle.return_value = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(
                _gate_decision(
                    "progress_plan_review",
                    GateDecisionValue.APPROVED_WITH_REFINEMENTS,
                    notes="Add error handling to the parser",
                ),
            ),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run1, run1_decided, run2]
        mock_registry.list_runs.side_effect = [[run1_decided], [run1_decided]]
        mock_registry.create_run.side_effect = lambda r: r

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        [notes] = await vault.list_artifacts(run_id="run_001", promotion_status="promoted")
        forwarded = executor.execute_run.await_args_list[-1].kwargs["forwarding_overrides"]
        assert notes.filename == "refinement_notes.md"
        assert forwarded["prior_workload_artifact_refs"] == [notes.artifact_id]

    @pytest.mark.parametrize("notes", [None, ""])
    async def test_empty_notes_does_not_write_artifact(
        self, executor, mock_registry, mock_event_bus, notes
    ):
        """approved_with_refinements with empty/None notes skips artifact."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(
                _gate_decision(
                    "progress_plan_review",
                    GateDecisionValue.APPROVED_WITH_REFINEMENTS,
                    notes=notes,
                ),
            ),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run1, run1_decided, run2]
        mock_registry.list_runs.side_effect = [[run1_decided], [run1_decided]]
        mock_registry.create_run.side_effect = lambda r: r
        executor._artifact_vault.list_artifacts.return_value = []

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        # No refinement artifact stored: only the plan gate's review packet (#950)
        assert [c.args[0].filename for c in executor._artifact_vault.store.call_args_list] == [
            "plan_review_packet.md"
        ]

    async def test_refinement_still_advances_to_next_workload(
        self, executor, mock_registry, mock_event_bus
    ):
        """approved_with_refinements proceeds to next workload (not blocked)."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(
                _gate_decision(
                    "progress_plan_review",
                    GateDecisionValue.APPROVED_WITH_REFINEMENTS,
                    notes="Minor fix needed",
                ),
            ),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [run1, run1, run1_decided, run2]
        mock_registry.list_runs.side_effect = [[run1_decided], [run1_decided]]
        mock_registry.create_run.side_effect = lambda r: r
        executor._artifact_vault.list_artifacts.return_value = []

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        # Both workloads executed
        assert executor.execute_run.await_count == 2
        mock_registry.create_run.assert_called_once()


class TestAnApprovalReadBeforeItsPromotion:
    """#3034: the decision's recorder writes the decision, then promotes the run's artifacts, and
    the gate reads the decision as soon as it is written. ``cyc_bdd75601c397`` read it in between:
    its implementation run was forwarded no plan and refused, with the plan in the framing run's
    artifacts. Each test enters at ``execute_cycle`` with a real vault holding the framing run's
    plan as the recorder has not yet promoted it, and reads the next workload's forwarding as
    ``execute_run`` gets it."""

    @staticmethod
    async def _a_framing_run_with_an_unpromoted_plan(executor, mock_registry, tmp_path, decision):
        from adapters.cycles.filesystem_artifact_vault import FilesystemArtifactVault

        vault = FilesystemArtifactVault(tmp_path)
        executor._artifact_vault = vault
        plan = _make_artifact_ref(
            "art_plan", artifact_type="control_implementation_plan", promotion_status="working"
        )
        await vault.store(plan, b"version: 1\n")
        mock_registry.get_cycle.return_value = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        run1 = _make_run("run_001", 1, "completed", "framing")
        run1_decided = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(_gate_decision("progress_plan_review", decision),),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run1, run1_decided, run2]
        mock_registry.list_runs.side_effect = [[run1_decided], [run1_decided]]
        mock_registry.create_run.side_effect = lambda r: r
        return vault

    @pytest.mark.parametrize(
        "decision",
        [GateDecisionValue.APPROVED, GateDecisionValue.APPROVED_WITH_REFINEMENTS],
    )
    async def test_the_next_workload_is_forwarded_the_plan(
        self, executor, mock_registry, tmp_path, decision
    ):
        """Bug caught: the forwarding listed the run's promoted artifacts before any was
        promoted, so ``plan_artifact_refs`` was empty and the implementation run refused."""
        vault = await self._a_framing_run_with_an_unpromoted_plan(
            executor, mock_registry, tmp_path, decision
        )

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        forwarded = executor.execute_run.await_args_list[-1].kwargs["forwarding_overrides"]
        assert forwarded["plan_artifact_refs"] == ["art_plan"]
        assert forwarded["prior_workload_artifact_refs"] == ["art_plan"]
        assert (await vault.get_metadata("art_plan")).promotion_status == "promoted"

    async def test_a_rejection_promotes_nothing_and_starts_no_run(
        self, executor, mock_registry, tmp_path
    ):
        """Bug caught: a gate that promoted on any decision would promote a rejected run's
        plan, which a later retry's forwarding would then carry."""
        vault = await self._a_framing_run_with_an_unpromoted_plan(
            executor, mock_registry, tmp_path, GateDecisionValue.REJECTED
        )

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        assert (await vault.get_metadata("art_plan")).promotion_status == "working"
        assert executor.execute_run.await_count == 1
        mock_registry.create_run.assert_not_called()


# ---------------------------------------------------------------------------
# Artifact forwarding (Phase 3b)
# ---------------------------------------------------------------------------


class TestBuildForwardingOverrides:
    """_build_forwarding_overrides builds correct overrides dict."""

    async def test_promoted_artifacts_forwarded_as_prior_workload_refs(self, executor):
        """Promoted artifacts become prior_workload_artifact_refs."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "implementation")
        art1 = _make_artifact_ref("art_001", created_at=T2)
        art2 = _make_artifact_ref("art_002", created_at=T1)

        executor._artifact_vault.list_artifacts.return_value = [art1, art2]

        result = await executor._build_forwarding_overrides(cycle, completed)

        # Sorted by created_at: art_002 (T1) before art_001 (T2)
        assert result["prior_workload_artifact_refs"] == ["art_002", "art_001"]

    async def test_no_promoted_artifacts_returns_empty_list(self, executor):
        """No promoted artifacts → empty prior_workload_artifact_refs."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "framing")

        executor._artifact_vault.list_artifacts.return_value = []

        result = await executor._build_forwarding_overrides(cycle, completed)

        assert result["prior_workload_artifact_refs"] == []

    async def test_planning_run_forwards_plan_artifact_refs(self, executor):
        """Planning workload forwards promoted documents + control_implementation_plans."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "framing")
        doc1 = _make_artifact_ref("art_plan_01", artifact_type="document", created_at=T2)
        doc2 = _make_artifact_ref("art_plan_02", artifact_type="document", created_at=T1)

        executor._artifact_vault.list_artifacts.return_value = [doc1, doc2]

        result = await executor._build_forwarding_overrides(cycle, completed)

        assert result["plan_artifact_refs"] == ["art_plan_02", "art_plan_01"]
        assert "impl_run_id" not in result

    async def test_planning_run_includes_control_implementation_plan(self, executor):
        """SIP-0086: control_implementation_plan artifacts are forwarded as plan_artifact_refs."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "framing")
        doc = _make_artifact_ref("art_doc", artifact_type="document", created_at=T1)
        manifest = _make_artifact_ref(
            "art_manifest", artifact_type="control_implementation_plan", created_at=T2
        )
        noise = _make_artifact_ref("art_report", artifact_type="run_report", created_at=T3)

        executor._artifact_vault.list_artifacts.return_value = [doc, manifest, noise]

        result = await executor._build_forwarding_overrides(cycle, completed)

        assert result["plan_artifact_refs"] == ["art_doc", "art_manifest"]
        assert "art_report" not in result["plan_artifact_refs"]

    async def test_implementation_run_forwards_impl_run_id(self, executor):
        """Implementation workload sets impl_run_id."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "implementation")

        executor._artifact_vault.list_artifacts.return_value = []

        result = await executor._build_forwarding_overrides(cycle, completed)

        assert result["impl_run_id"] == "run_001"
        assert "plan_artifact_refs" not in result

    async def test_scalar_override_not_overwritten(self, executor):
        """Operator override for impl_run_id takes precedence."""
        cycle = _make_cycle(execution_overrides={"impl_run_id": "run_operator"})
        completed = _make_run("run_001", 1, "completed", "implementation")

        executor._artifact_vault.list_artifacts.return_value = []

        result = await executor._build_forwarding_overrides(cycle, completed)

        assert result["impl_run_id"] == "run_operator"

    async def test_list_override_merged_and_deduped(self, executor):
        """Operator list overrides merge with forwarded refs, no duplicates."""
        cycle = _make_cycle(
            execution_overrides={"prior_workload_artifact_refs": ["art_existing", "art_001"]}
        )
        completed = _make_run("run_001", 1, "completed", "framing")
        art1 = _make_artifact_ref("art_001", created_at=T1)
        art2 = _make_artifact_ref("art_new", created_at=T2)

        executor._artifact_vault.list_artifacts.return_value = [art1, art2]

        result = await executor._build_forwarding_overrides(cycle, completed)

        refs = result["prior_workload_artifact_refs"]
        # Operator values first, then new ones (deduped: art_001 already present)
        assert refs == ["art_existing", "art_001", "art_new"]

    async def test_forwarded_refs_sorted_by_creation_time(self, executor):
        """Forwarded artifact refs are deterministically sorted by created_at."""
        cycle = _make_cycle()
        completed = _make_run("run_001", 1, "completed", "framing")
        # Out of order by creation time
        art_late = _make_artifact_ref("art_late", created_at=T3)
        art_early = _make_artifact_ref("art_early", created_at=T1)
        art_mid = _make_artifact_ref("art_mid", created_at=T2)

        executor._artifact_vault.list_artifacts.return_value = [art_late, art_early, art_mid]

        result = await executor._build_forwarding_overrides(cycle, completed)

        assert result["prior_workload_artifact_refs"] == ["art_early", "art_mid", "art_late"]


_PLAN_YAML_SOURCE_REGEX_WL = """\
version: 1
project_id: proj_001
cycle_id: cyc_001
prd_hash: abc123
summary:
  total_dev_tasks: 1
  total_qa_tasks: 0
  total_tasks: 1
tasks:
  - task_index: 0
    task_type: development.develop
    role: dev
    focus: Run detail view
    description: Fill the view stub
    expected_artifacts: ["frontend/src/views/RunDetailView.jsx"]
    acceptance_criteria:
      - {check: regex_match, file: frontend/src/views/RunDetailView.jsx, pattern: 'apiFetch\\(', count_min: 1}
"""


def _assert_gate_reached_without_rejection(mock_registry, mock_event_bus) -> None:
    """The run reached a gate decision, and that decision was not a rejection.

    What the #494/#496/#509 inverse guards are actually about: plan validation must not
    auto-reject a bound plan. They expressed it as "no decision recorded, and AWAITING was
    emitted" — both of which M4 (#807) changed without changing what they guard. A design
    that declares no open question now records a *system approval* and never emits AWAITING,
    because there is nothing for an operator to be asked. Asserting the decision instead of
    the wait keeps the guard pointed at the rejection it was written for.
    """
    decisions = [call.args[1] for call in mock_registry.record_gate_decision.await_args_list]
    rejected = [d for d in decisions if d.decision == GateDecisionValue.REJECTED.value]
    assert not rejected, f"plan validation auto-rejected: {[d.notes for d in rejected]}"

    reached = decisions or EventType.WORKLOAD_GATE_AWAITING in _emit_types(mock_event_bus)
    assert reached, "the run never reached its gate at all"


class TestInterWorkloadGatePlanValidation:
    """#464 at the seam cycles ACTUALLY traverse: multi-workload runs gate
    between workloads on a COMPLETED framing run — the mid-run gate check
    never fires there. The 3.10/3.11 lesson: a check wired to a path the live
    flow doesn't traverse is decoration. These tests drive execute_cycle
    itself, not the helper."""

    def _cycle_with_gate(self):
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        import dataclasses

        return dataclasses.replace(
            cycle,
            applied_defaults={
                **cycle.applied_defaults,
                "implementation_plan": True,
                # #1030: this class tests the rejection RECORD in isolation; the
                # re-roll (now on by default) has its own class — disable it here
                # so a rejection terminates and the record is the last word.
                "framing_max_rerolls": 0,
            },
        )

    def _plan_ref(self, yaml_text: str):
        ref = ArtifactRef(
            artifact_id="art_plan",
            project_id="proj_001",
            artifact_type="control_implementation_plan",
            filename="implementation_plan.yaml",
            content_hash="h",
            size_bytes=len(yaml_text),
            media_type="text/yaml",
            created_at=NOW,
            cycle_id="cyc_001",
            run_id="run_001",
        )
        return ref, yaml_text.encode()

    async def test_source_regex_plan_rejected_as_recorded_gate_decision(
        self, executor, mock_registry, mock_event_bus
    ):
        """The 3.10 shape through the REAL path, with #473 semantics: framing
        completes carrying a source-regex plan → a system REJECTED gate
        decision is recorded (visible state, not a silent orchestrator death
        — the 3.13 stall), the operator is never asked to review, no
        implementation run is created, and execute_cycle returns cleanly."""
        cycle = self._cycle_with_gate()
        mock_registry.get_cycle.return_value = cycle

        run1 = _make_run("run_001", 1, "completed", "framing")
        run1 = __import__("dataclasses").replace(run1, artifact_refs=("art_plan",))
        mock_registry.get_run.return_value = run1
        executor._artifact_vault.retrieve.return_value = self._plan_ref(_PLAN_YAML_SOURCE_REGEX_WL)

        await executor.execute_cycle("cyc_001", "run_001")  # must NOT raise

        mock_registry.record_gate_decision.assert_awaited_once()
        _, decision = mock_registry.record_gate_decision.await_args.args
        assert decision.decision == GateDecisionValue.REJECTED.value
        assert decision.decided_by == "system:plan_validation"
        assert "RunDetailView.jsx" in (decision.notes or "")
        assert "#464" in (decision.notes or "")
        mock_registry.create_run.assert_not_called()
        emit_types = _emit_types(mock_event_bus)
        assert EventType.WORKLOAD_GATE_AWAITING not in emit_types
        assert EventType.GATE_DECIDED in emit_types

    # SIP-0098 98.3: bind-mode contract validation rides the SAME #473 seam.
    _CONTRACT_YAML_BIND = (
        "contract_version: 1\n"
        "skeleton:\n"
        "  expander: fullstack_fastapi_react\n"
        f"  interface_manifest_hash: {'a' * 64}\n"
        "capabilities: [python]\n"
        "frozen: []\n"
        "fill_files:\n"
        "  backend/routes.py:\n"
        "    interface:\n"
        "      - {check: import_present, id: vc-routes-apierror, module: .errors, symbol: ApiError}\n"
        "    implementation: []\n"
        "behavioral: {build: [], suite: {checks: [], coverage_expectations: []}, probes: []}\n"
    )
    # A plan that PRODUCES the covered file but binds NONE of its criteria — a silent
    # descoping of verification that bind-mode validation must reject.
    _PLAN_YAML_UNBOUND = (
        "version: 1\n"
        "project_id: proj_001\n"
        "cycle_id: cyc_001\n"
        "prd_hash: h\n"
        "tasks:\n"
        "  - task_index: 0\n"
        "    task_type: development.develop\n"
        "    role: dev\n"
        "    focus: routes\n"
        "    description: fill routes\n"
        "    expected_artifacts: [backend/routes.py]\n"
        "    acceptance_criteria: []\n"
        "    criteria_refs: [vc-does-not-exist]\n"
        "summary: {total_dev_tasks: 1, total_qa_tasks: 0, total_tasks: 1}\n"
    )

    _PLAN_YAML_NO_REFS = (
        "version: 1\n"
        "project_id: proj_001\n"
        "cycle_id: cyc_001\n"
        "prd_hash: h\n"
        "tasks:\n"
        "  - task_index: 0\n"
        "    task_type: development.develop\n"
        "    role: dev\n"
        "    focus: routes\n"
        "    description: fill routes\n"
        "    expected_artifacts: [backend/routes.py]\n"
        "    acceptance_criteria: []\n"
        "summary: {total_dev_tasks: 1, total_qa_tasks: 0, total_tasks: 1}\n"
    )

    def _contract_ref(self):
        ref = ArtifactRef(
            artifact_id="art_c",
            project_id="proj_001",
            artifact_type="verification_contract",
            filename="verification_contract.yaml",
            content_hash="h",
            size_bytes=len(self._CONTRACT_YAML_BIND),
            media_type="text/yaml",
            created_at=NOW,
            cycle_id="cyc_001",
            run_id="run_001",
        )
        return ref, self._CONTRACT_YAML_BIND.encode()

    async def test_bind_mode_unresolvable_ref_rejected_as_recorded_gate_decision(
        self, executor, mock_registry, mock_event_bus
    ):
        """A seeded contract_ref puts the cycle in bind mode; a framing plan whose
        criteria_ref does not resolve against the contract is rejected at the same
        #473 seam (system REJECTED gate decision, no implementation run, clean
        return). Missing covered-file coverage no longer rejects — #509 binds it
        deterministically (see the refless auto-bind test)."""
        import dataclasses

        cycle = dataclasses.replace(
            self._cycle_with_gate(), execution_overrides={"contract_ref": "art_c"}
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing"), artifact_refs=("art_plan",)
        )
        mock_registry.get_run.return_value = run1

        store = {
            "art_plan": self._plan_ref(self._PLAN_YAML_UNBOUND),
            "art_c": self._contract_ref(),
        }

        async def _retrieve(ref_id):
            return store[ref_id]

        executor._artifact_vault.retrieve.side_effect = _retrieve

        await executor.execute_cycle("cyc_001", "run_001")  # must NOT raise

        mock_registry.record_gate_decision.assert_awaited_once()
        _, decision = mock_registry.record_gate_decision.await_args.args
        assert decision.decision == GateDecisionValue.REJECTED.value
        assert decision.decided_by == "system:plan_validation"
        assert "verification_contract" in (decision.notes or "")
        assert "does not resolve" in (decision.notes or "")
        mock_registry.create_run.assert_not_called()
        assert EventType.GATE_DECIDED in _emit_types(mock_event_bus)

    # #494: a plan that binds every covered-file criterion correctly — the shape
    # that would have FALSE-PASSED the net when no manifest exists.
    _PLAN_YAML_BOUND = (
        "version: 1\n"
        "project_id: proj_001\n"
        "cycle_id: cyc_001\n"
        "prd_hash: h\n"
        "tasks:\n"
        "  - task_index: 0\n"
        "    task_type: development.develop\n"
        "    role: dev\n"
        "    focus: routes\n"
        "    description: fill routes\n"
        "    expected_artifacts: [backend/routes.py]\n"
        "    acceptance_criteria: []\n"
        "    criteria_refs: [vc-routes-apierror]\n"
        "summary: {total_dev_tasks: 1, total_qa_tasks: 0, total_tasks: 1}\n"
    )

    async def test_bind_mode_without_manifest_rejected_even_when_plan_binds(
        self, executor, mock_registry, mock_event_bus
    ):
        """#494/#496 — the shakedown gap: bind mode, correctly bound plan, but NO
        interface manifest from either source (framing emitted none, nothing seeded
        in plan_artifact_refs). Pre-#494 this passed the net silently and the
        implementation would have run unscaffolded while claiming contract
        verification. Must record a system rejection naming the missing manifest."""
        import dataclasses

        cycle = dataclasses.replace(
            self._cycle_with_gate(), execution_overrides={"contract_ref": "art_c"}
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing"), artifact_refs=("art_plan",)
        )
        mock_registry.get_run.return_value = run1

        store = {
            "art_plan": self._plan_ref(self._PLAN_YAML_BOUND),
            "art_c": self._contract_ref(),
        }

        async def _retrieve(ref_id):
            return store[ref_id]

        executor._artifact_vault.retrieve.side_effect = _retrieve

        await executor.execute_cycle("cyc_001", "run_001")  # must NOT raise

        mock_registry.record_gate_decision.assert_awaited_once()
        _, decision = mock_registry.record_gate_decision.await_args.args
        assert decision.decision == GateDecisionValue.REJECTED.value
        assert decision.decided_by == "system:plan_validation"
        assert "bind mode requires an interface manifest" in (decision.notes or "")
        assert "#494" in (decision.notes or "")
        assert "#496" in (decision.notes or "")
        mock_registry.create_run.assert_not_called()
        assert EventType.WORKLOAD_GATE_AWAITING not in _emit_types(mock_event_bus)

    async def test_bind_mode_refless_plan_auto_binds_and_gates_normally(
        self, executor, mock_registry, mock_event_bus
    ):
        """#509: a plan with NO criteria_refs on a covered fill file used to be
        auto-rejected (a burned framing re-roll — pf-54 run 2 died there);
        binding is now derived from the contract before validation, so the
        same plan gates normally."""
        import dataclasses
        from pathlib import Path

        from squadops.stacks.scaffold import InterfaceManifest
        from squadops.stacks.scaffold_contract import emit_contract_yaml

        manifest_text = (
            Path(__file__).resolve().parents[3]
            / "examples"
            / "03_group_run"
            / "interface_manifest.yaml"
        ).read_text(encoding="utf-8")
        contract_text = emit_contract_yaml(InterfaceManifest.from_yaml(manifest_text))
        plan_text = self._PLAN_YAML_NO_REFS

        approved = _gate_decision("progress_plan_review", GateDecisionValue.APPROVED.value)
        cycle = dataclasses.replace(
            self._cycle_with_gate(), execution_overrides={"contract_ref": "art_c"}
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing", gate_decisions=(approved,)),
            artifact_refs=("art_plan", "art_manifest"),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        async def _get_run(run_id):
            return run1 if run_id == "run_001" else run2

        mock_registry.get_run.side_effect = _get_run
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        def _art(ref_id, artifact_type, filename, text):
            return (
                ArtifactRef(
                    artifact_id=ref_id,
                    project_id="proj_001",
                    artifact_type=artifact_type,
                    filename=filename,
                    content_hash="h",
                    size_bytes=len(text),
                    media_type="text/yaml",
                    created_at=NOW,
                    cycle_id="cyc_001",
                    run_id="run_001",
                ),
                text.encode(),
            )

        store = {
            "art_plan": self._plan_ref(plan_text),
            "art_manifest": _art(
                "art_manifest", "interface_manifest", "interface_manifest.yaml", manifest_text
            ),
            "art_c": _art(
                "art_c", "verification_contract", "verification_contract.yaml", contract_text
            ),
        }

        async def _retrieve(ref_id):
            return store[ref_id]

        executor._artifact_vault.retrieve.side_effect = _retrieve
        executor._artifact_vault.list_artifacts.return_value = []

        await executor.execute_cycle("cyc_001", "run_001")

        _assert_gate_reached_without_rejection(mock_registry, mock_event_bus)

    async def test_bind_mode_with_manifest_and_bound_plan_gates_normally(
        self, executor, mock_registry, mock_event_bus
    ):
        """#494 inverse guard: the new manifest requirement must be conditional on
        absence — a bind-mode run carrying a hash-matching manifest and a fully
        bound plan still reaches the gate (no always-on rejection)."""
        import dataclasses
        from pathlib import Path

        from squadops.stacks.scaffold import InterfaceManifest
        from squadops.stacks.scaffold_contract import emit_contract_yaml

        manifest_text = (
            Path(__file__).resolve().parents[3]
            / "examples"
            / "03_group_run"
            / "interface_manifest.yaml"
        ).read_text(encoding="utf-8")
        contract_text = emit_contract_yaml(InterfaceManifest.from_yaml(manifest_text))
        bound_refs = (
            "[vc-routes-endpoints, vc-routes-apierror, vc-routes-compiles, vc-routes-imports]"
        )
        plan_text = self._PLAN_YAML_BOUND.replace(
            "criteria_refs: [vc-routes-apierror]", f"criteria_refs: {bound_refs}"
        )

        approved = _gate_decision("progress_plan_review", GateDecisionValue.APPROVED.value)
        cycle = dataclasses.replace(
            self._cycle_with_gate(), execution_overrides={"contract_ref": "art_c"}
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing", gate_decisions=(approved,)),
            artifact_refs=("art_plan", "art_manifest"),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        async def _get_run(run_id):
            return run1 if run_id == "run_001" else run2

        mock_registry.get_run.side_effect = _get_run
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        def _art(ref_id, artifact_type, filename, text):
            return (
                ArtifactRef(
                    artifact_id=ref_id,
                    project_id="proj_001",
                    artifact_type=artifact_type,
                    filename=filename,
                    content_hash="h",
                    size_bytes=len(text),
                    media_type="text/yaml",
                    created_at=NOW,
                    cycle_id="cyc_001",
                    run_id="run_001",
                ),
                text.encode(),
            )

        store = {
            "art_plan": self._plan_ref(plan_text),
            "art_manifest": _art(
                "art_manifest", "interface_manifest", "interface_manifest.yaml", manifest_text
            ),
            "art_c": _art(
                "art_c", "verification_contract", "verification_contract.yaml", contract_text
            ),
        }

        async def _retrieve(ref_id):
            return store[ref_id]

        executor._artifact_vault.retrieve.side_effect = _retrieve
        executor._artifact_vault.list_artifacts.return_value = []

        await executor.execute_cycle("cyc_001", "run_001")

        _assert_gate_reached_without_rejection(mock_registry, mock_event_bus)

    async def test_bind_mode_with_seeded_manifest_gates_normally(
        self, executor, mock_registry, mock_event_bus
    ):
        """#496 through the real path: bind mode, framing emits NO manifest (the
        production shape once #496 gates the emission instruction off), but the
        canonical manifest is operator-seeded in plan_artifact_refs. The #494
        rejection must NOT fire — the seeded manifest is hash-checked against the
        contract and the bound plan reaches the gate."""
        import dataclasses
        from pathlib import Path

        from squadops.stacks.scaffold import InterfaceManifest
        from squadops.stacks.scaffold_contract import emit_contract_yaml

        manifest_text = (
            Path(__file__).resolve().parents[3]
            / "examples"
            / "03_group_run"
            / "interface_manifest.yaml"
        ).read_text(encoding="utf-8")
        contract_text = emit_contract_yaml(InterfaceManifest.from_yaml(manifest_text))
        bound_refs = (
            "[vc-routes-endpoints, vc-routes-apierror, vc-routes-compiles, vc-routes-imports]"
        )
        plan_text = self._PLAN_YAML_BOUND.replace(
            "criteria_refs: [vc-routes-apierror]", f"criteria_refs: {bound_refs}"
        )

        approved = _gate_decision("progress_plan_review", GateDecisionValue.APPROVED.value)
        cycle = dataclasses.replace(
            self._cycle_with_gate(),
            execution_overrides={
                "contract_ref": "art_c",
                "plan_artifact_refs": ["art_manifest"],
            },
        )
        mock_registry.get_cycle.return_value = cycle

        run1 = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing", gate_decisions=(approved,)),
            artifact_refs=("art_plan",),  # NO framing-emitted manifest
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        async def _get_run(run_id):
            return run1 if run_id == "run_001" else run2

        mock_registry.get_run.side_effect = _get_run
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        def _art(ref_id, artifact_type, filename, text):
            return (
                ArtifactRef(
                    artifact_id=ref_id,
                    project_id="proj_001",
                    artifact_type=artifact_type,
                    filename=filename,
                    content_hash="h",
                    size_bytes=len(text),
                    media_type="text/yaml",
                    created_at=NOW,
                    cycle_id="cyc_001",
                    run_id="run_001",
                ),
                text.encode(),
            )

        store = {
            "art_plan": self._plan_ref(plan_text),
            "art_manifest": _art(
                "art_manifest", "interface_manifest", "interface_manifest.yaml", manifest_text
            ),
            "art_c": _art(
                "art_c", "verification_contract", "verification_contract.yaml", contract_text
            ),
        }

        async def _retrieve(ref_id):
            return store[ref_id]

        executor._artifact_vault.retrieve.side_effect = _retrieve
        executor._artifact_vault.list_artifacts.return_value = []

        await executor.execute_cycle("cyc_001", "run_001")

        _assert_gate_reached_without_rejection(mock_registry, mock_event_bus)

    async def test_document_regex_plan_gates_normally(
        self, executor, mock_registry, mock_event_bus
    ):
        """The allowed shape must still reach the gate and advance on
        approval — the guard adds rejections, never blocks good plans."""
        cycle = self._cycle_with_gate()
        mock_registry.get_cycle.return_value = cycle

        doc_plan = _PLAN_YAML_SOURCE_REGEX_WL.replace(
            "file: frontend/src/views/RunDetailView.jsx, pattern: 'apiFetch\\('",
            "file: README.md, pattern: '## How to Test'",
        )
        import dataclasses

        run1 = dataclasses.replace(
            _make_run("run_001", 1, "completed", "framing"), artifact_refs=("art_plan",)
        )
        run1_approved = dataclasses.replace(
            run1,
            gate_decisions=(_gate_decision("progress_plan_review", GateDecisionValue.APPROVED),),
        )
        run2 = _make_run("run_002", 2, "completed", "implementation")

        mock_registry.get_run.side_effect = [
            run1,  # status check after execute_run
            run1,  # _is_cancelled in _poll
            run1_approved,  # _poll finds approval
            run2,  # status check after second execute_run
        ]
        mock_registry.list_runs.side_effect = [[run1_approved], [run1_approved]]
        mock_registry.create_run.side_effect = lambda r: r
        executor._artifact_vault.retrieve.return_value = self._plan_ref(doc_plan)

        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 2
        mock_registry.create_run.assert_called_once()


class TestFramingReroll:
    """#522 — a system plan-validation rejection re-rolls framing (bounded by
    framing_max_rerolls) instead of killing the cycle. Bug caught: 3 of 9 live
    rolls (pf-2/5/9) died at the gate on a stochastic framing fault the model's
    own prompt already forbids, with no retry and no implementation run."""

    def _seq(self):
        return [
            {"type": "framing", "gate": "progress_plan_review"},
            {"type": "implementation", "gate": None},
        ]

    async def test_system_rejection_rerolls_then_advances(
        self, executor, mock_registry, mock_event_bus
    ):
        cycle = _make_cycle(
            workload_sequence=self._seq(), applied_defaults_extra={"framing_max_rerolls": 1}
        )
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "framing")  # the re-roll
        run3 = _make_run("run_003", 3, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run2, run3]
        mock_registry.list_runs.return_value = [run1]
        # plan invalid on attempt 1, clean on attempt 2
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            side_effect=[["regex_match on source file 'x.py'"], []]
        )
        executor._create_next_workload_run = AsyncMock(side_effect=[run2, run3])
        executor._workload_gate._poll_inter_workload_gate = AsyncMock(
            return_value=_gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        )

        await executor.execute_cycle("cyc_001", "run_001")

        # framing ran twice, implementation once
        assert executor.execute_run.await_count == 3
        # the rejected framing run was CANCELLED to preserve the positional
        # run<->workload invariant (#257/D14): one non-cancelled run per position
        mock_registry.supersede_run.assert_awaited_once_with("run_001")
        # the re-roll created a fresh framing run before reaching implementation
        assert [c.args[2]["type"] for c in executor._create_next_workload_run.await_args_list] == [
            "framing",
            "implementation",
        ]

    async def test_reroll_is_reachable_under_default_config(
        self, executor, mock_registry, mock_event_bus
    ):
        """#1030: the re-roll branch must fire with NO profile override.

        Every test in this class passed `framing_max_rerolls: 1` explicitly, so
        the shipped default of 0 — which no profile overrode — left the whole
        #522/#669 machinery dead code, discovered when the first live #1013
        rejection dead-ended cyc_9bb225e19448 after a CORRECT refusal. This test
        pins the default itself: a system rejection under default resolved
        config re-rolls instead of killing the cycle."""
        cycle = _make_cycle(workload_sequence=self._seq())  # deliberately no reroll override
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "framing")
        run3 = _make_run("run_003", 3, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run2, run3]
        mock_registry.list_runs.return_value = [run1]
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            side_effect=[["manifest↔plan contradiction on POST /x"], []]
        )
        executor._create_next_workload_run = AsyncMock(side_effect=[run2, run3])
        executor._workload_gate._poll_inter_workload_gate = AsyncMock(
            return_value=_gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        )

        await executor.execute_cycle("cyc_001", "run_001")

        # The re-roll happened (framing created again), then implementation ran —
        # the cycle did NOT dead-end at the rejection.
        assert [c.args[2]["type"] for c in executor._create_next_workload_run.await_args_list] == [
            "framing",
            "implementation",
        ]
        mock_registry.supersede_run.assert_awaited_once_with("run_001")

    async def test_reroll_forwards_rejection_context(self, executor, mock_registry, mock_event_bus):
        """#669: the re-roll's execute_run must receive the prior rejection
        (reasons + rejected plan YAML) on the §6.6 forwarding rail — fay-10
        tripped the same ownership class on three blind framings. The
        implementation run's forwarding is rebuilt at the advance, so the
        context must NOT leak past framing."""
        import dataclasses as _dc
        from unittest.mock import MagicMock as _MM

        cycle = _make_cycle(
            workload_sequence=self._seq(), applied_defaults_extra={"framing_max_rerolls": 1}
        )
        mock_registry.get_cycle.return_value = cycle
        run1 = _dc.replace(
            _make_run("run_001", 1, "completed", "framing"), artifact_refs=("art_plan",)
        )
        run2 = _make_run("run_002", 2, "completed", "framing")
        run3 = _make_run("run_003", 3, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run2, run3]
        mock_registry.list_runs.return_value = [run1]
        rejection = [
            "Task 2 (Backend store): development.develop declares expected artifact "
            "'backend/store.py', which is frozen (scaffold-owned)"
        ]
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(side_effect=[rejection, []])
        executor._create_next_workload_run = AsyncMock(side_effect=[run2, run3])
        executor._workload_gate._poll_inter_workload_gate = AsyncMock(
            return_value=_gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        )
        plan_ref = _MM()
        plan_ref.filename = "implementation_plan.yaml"
        executor._artifact_vault.retrieve = AsyncMock(
            return_value=(plan_ref, b"version: 1\ntasks: []\n")
        )

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 3
        reroll_forwarding = executor.execute_run.await_args_list[1].kwargs["forwarding_overrides"]
        context = reroll_forwarding["framing_rejection_context"]
        assert context["rejection_reasons"] == [f"framing attempt 1: {rejection[0]}"]
        assert context["rejected_plan_yaml"] == "version: 1\ntasks: []\n"
        impl_forwarding = (
            executor.execute_run.await_args_list[2].kwargs.get("forwarding_overrides") or {}
        )
        assert "framing_rejection_context" not in impl_forwarding

    async def test_reroll_context_degrades_to_reasons_when_plan_unreadable(
        self, executor, mock_registry, mock_event_bus
    ):
        """Best-effort plan loading: a vault failure must not block the re-roll
        or drop the reasons — the context degrades to reasons-only."""
        cycle = _make_cycle(
            workload_sequence=self._seq(), applied_defaults_extra={"framing_max_rerolls": 1}
        )
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "framing")
        run3 = _make_run("run_003", 3, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run2, run3]
        mock_registry.list_runs.return_value = [run1]
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            side_effect=[["a teaching rejection"], []]
        )
        executor._create_next_workload_run = AsyncMock(side_effect=[run2, run3])
        executor._workload_gate._poll_inter_workload_gate = AsyncMock(
            return_value=_gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        )

        await executor.execute_cycle("cyc_001", "run_001")

        context = executor.execute_run.await_args_list[1].kwargs["forwarding_overrides"][
            "framing_rejection_context"
        ]
        assert context["rejection_reasons"] == ["framing attempt 1: a teaching rejection"]
        assert "rejected_plan_yaml" not in context

    async def test_a_second_reroll_is_shown_every_refusal_so_far_and_the_latest_plan(
        self, executor, mock_registry, mock_event_bus
    ):
        """#3514, entered at ``execute_cycle``. Bug caught: a second re-roll's context replacing
        the first's, so a fault the first refusal named comes back two runs later (the 2.10
        certification's second rehearsal: four framing runs, 54 minutes, for one plan)."""
        import dataclasses as _dc
        from unittest.mock import MagicMock as _MM

        cycle = _make_cycle(
            workload_sequence=self._seq(), applied_defaults_extra={"framing_max_rerolls": 2}
        )
        mock_registry.get_cycle.return_value = cycle
        runs = [
            _dc.replace(_make_run("run_001", 1, "completed", "framing"), artifact_refs=("plan_1",)),
            _dc.replace(_make_run("run_002", 2, "completed", "framing"), artifact_refs=("plan_2",)),
            _make_run("run_003", 3, "completed", "framing"),
            _make_run("run_004", 4, "completed", "implementation"),
        ]
        mock_registry.get_run.side_effect = runs
        mock_registry.list_runs.return_value = [runs[0]]
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            side_effect=[
                ["a test file outside the footprint"],
                ["a task depends on a later one"],
                [],
            ]
        )
        executor._create_next_workload_run = AsyncMock(side_effect=runs[1:])
        executor._workload_gate._poll_inter_workload_gate = AsyncMock(
            return_value=_gate_decision("progress_plan_review", GateDecisionValue.APPROVED)
        )
        plans = {"plan_1": b"plan: first\n", "plan_2": b"plan: second\n"}

        async def _retrieve(ref):
            meta = _MM()
            meta.filename = "implementation_plan.yaml"
            return meta, plans[ref]

        executor._artifact_vault.retrieve = AsyncMock(side_effect=_retrieve)

        await executor.execute_cycle("cyc_001", "run_001")

        context = executor.execute_run.await_args_list[2].kwargs["forwarding_overrides"][
            "framing_rejection_context"
        ]
        assert context["rejection_reasons"] == [
            "framing attempt 1: a test file outside the footprint",
            "framing attempt 2: a task depends on a later one",
        ]
        assert context["rejected_plan_yaml"] == "plan: second\n"

    async def test_budget_exhausted_kills_cycle_no_impl_run(
        self, executor, mock_registry, mock_event_bus
    ):
        cycle = _make_cycle(
            workload_sequence=self._seq(), applied_defaults_extra={"framing_max_rerolls": 1}
        )
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "framing")
        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        # plan invalid on every attempt
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            return_value=["regex_match on source file 'x.py'"]
        )
        executor._create_next_workload_run = AsyncMock(side_effect=[run2])
        executor._workload_gate._poll_inter_workload_gate = AsyncMock()

        await executor.execute_cycle("cyc_001", "run_001")

        # one re-roll (2 framing executions), then the cycle dies — no impl run
        assert executor.execute_run.await_count == 2
        mock_registry.supersede_run.assert_awaited_once_with("run_001")
        assert executor._create_next_workload_run.await_count == 1  # only the re-roll
        executor._workload_gate._poll_inter_workload_gate.assert_not_awaited()

    async def test_explicit_zero_disables_rerolls_deliberately(
        self, executor, mock_registry, mock_event_bus
    ):
        # #1030 flipped the default to 2 (the unset default silently disabled the
        # whole machinery). Zero remains the DELIBERATE off-switch: set
        # explicitly, the first rejection stops the cycle (no cancel, no re-roll).
        cycle = _make_cycle(
            workload_sequence=self._seq(), applied_defaults_extra={"framing_max_rerolls": 0}
        )
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "framing")
        mock_registry.get_run.side_effect = [run1]
        mock_registry.list_runs.return_value = [run1]
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            return_value=["regex_match on source file 'x.py'"]
        )
        executor._create_next_workload_run = AsyncMock()

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 1
        mock_registry.supersede_run.assert_not_awaited()
        executor._create_next_workload_run.assert_not_awaited()

    async def test_non_framing_workload_never_rerolls(
        self, executor, mock_registry, mock_event_bus
    ):
        # a system rejection on a non-framing gated workload must not re-roll even
        # with budget — the type guard is explicit
        seq = [
            {"type": "implementation", "gate": "impl_review"},
            {"type": "wrapup", "gate": None},
        ]
        cycle = _make_cycle(
            workload_sequence=seq, applied_defaults_extra={"framing_max_rerolls": 2}
        )
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1]
        mock_registry.list_runs.return_value = [run1]
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            return_value=["some plan error"]
        )
        executor._create_next_workload_run = AsyncMock()

        await executor.execute_cycle("cyc_001", "run_001")

        assert executor.execute_run.await_count == 1
        mock_registry.supersede_run.assert_not_awaited()


# ---------------------------------------------------------------------------
# #1507 step 3: the completion boundary
# ---------------------------------------------------------------------------


class TestEveryWayACycleEndsMeetsCycleCompletion:
    """The map's step-3 wiring test (CLAUDE.md, *A changed seam needs a wiring test*): entered at
    ``execute_cycle``, every way a cycle ends reaches ``CycleCompletion`` exactly once, with the
    reason named and the last run it ended on. Bug this catches: an exit path added or kept that
    bypasses the boundary — the seam 2.0's continuation enters — so a cycle ends and nothing
    downstream hears how."""

    _GATED = [{"type": "framing", "gate": "progress_plan_review"}, {"type": "implementation"}]
    _PLAIN = [{"type": "framing"}, {"type": "implementation"}]

    def _drive(self, executor, mock_registry, *, sequence, runs, defaults=None):
        mock_registry.get_cycle.return_value = _make_cycle(
            workload_sequence=sequence, applied_defaults_extra=defaults
        )
        mock_registry.get_run.side_effect = lambda run_id: runs[run_id]
        mock_registry.list_runs.return_value = [runs["run_001"]]
        mock_registry.get_run_loop_summary.return_value = MagicMock(terminal="the terminal")
        executor._create_next_workload_run = AsyncMock(return_value=runs.get("run_002"))
        executor._build_forwarding_overrides = AsyncMock(return_value={})
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(return_value=[])
        executor._design_questions_for_gate = AsyncMock(return_value=["which checkpoint?"])
        ends = []
        real_end = executor._cycle_completion.end

        async def recording_end(*args, **kwargs):
            end = await real_end(*args, **kwargs)
            ends.append(end)
            return end

        executor._cycle_completion.end = recording_end
        return ends

    @pytest.mark.parametrize(
        ("case", "reason", "last_run"),
        [
            ("single workload", "single_workload_ended", "run_001"),
            ("single workload, its run failed", "single_workload_ended", "run_001"),
            ("single workload, its run cancelled", "run_cancelled", "run_001"),
            ("sequence completed", "sequence_completed", "run_002"),
            ("run failed", "run_failed", "run_001"),
            ("run cancelled", "run_cancelled", "run_001"),
            ("plan rejected, no re-roll left", "plan_rejected", "run_001"),
            ("gate rejected", "gate_rejected", "run_001"),
            ("revision unavailable", "revision_unavailable", "run_001"),
            ("decision unrecognized", "gate_decision_unrecognized", "run_001"),
        ],
    )
    async def test_the_cycle_ends_once_at_the_boundary_with_its_reason(
        self, executor, mock_registry, case, reason, last_run
    ):
        ended = [s for s in ("failed", "cancelled") if case.endswith(f"run {s}")]
        status = ended[0] if ended else "completed"
        runs = {
            "run_001": _make_run("run_001", 1, status, "framing"),
            "run_002": _make_run("run_002", 2, "completed", "implementation"),
        }
        sequence = {"single workload": [{"type": "framing"}], "sequence completed": self._PLAIN}
        ends = self._drive(
            executor,
            mock_registry,
            sequence=sequence.get(case.partition(",")[0], self._GATED),
            runs=runs,
            defaults={"framing_max_rerolls": 0, "manifest_max_attempts": 0},
        )
        decision = {
            "gate rejected": "rejected",
            "revision unavailable": "returned_for_revision",
            "decision unrecognized": "deferred_by_a_future_policy",
        }.get(case)
        if decision:
            executor._workload_gate._poll_inter_workload_gate = AsyncMock(
                return_value=_gate_decision("progress_plan_review", decision)
            )
        if case == "plan rejected, no re-roll left":
            executor._reject_invalid_plan_before_workload_gate = AsyncMock(
                return_value=["the plan declares no qa suite"]
            )

        await executor.execute_cycle("cyc_001", "run_001")

        (end,) = ends
        assert (end.stopped_because, end.last_run_id) == (reason, last_run)
        assert end.last_run_status == runs[last_run].status
        assert end.last_run_terminal == "the terminal"

    @pytest.mark.parametrize(
        ("case", "reason"),
        [
            ("cancelled while the gate waits", "cycle_cancelled"),
            ("its decision refused", "cycle_cancelled"),
            ("its next run refused", "cycle_cancelled"),
            ("its run had failed", "run_failed"),
            ("its gate had rejected", "gate_rejected"),
        ],
    )
    @pytest.mark.parametrize("cancel_recorded", [False, True])
    async def test_a_cycle_its_cancel_stopped_ends_as_the_cancels(
        self, executor, mock_registry, case, reason, cancel_recorded
    ):
        """#3568, entered at ``execute_cycle`` with the cycle's cancel landing between two
        workloads. Bugs caught: the wait at the gate never ending; the refusal a cancelled cycle
        gives read as the gate's defect or a failed run, so the Campaign reads a failure where a
        person cancelled; the cancel's ending recorded twice, or naming nobody; or a cycle that
        had already ended read as cancelled (#3201), or its ending as one somebody cancelled."""
        from squadops.cycles.models import IllegalStateTransitionError, RunTerminalError

        status = "failed" if case == "its run had failed" else "completed"
        runs = {
            "run_001": _make_run("run_001", 1, status, "framing"),
            "run_002": _make_run("run_002", 2, "completed", "implementation"),
        }
        ends = self._drive(executor, mock_registry, sequence=self._GATED, runs=runs)
        live = mock_registry.get_cycle.return_value
        cancelled = dataclasses.replace(live, cancelled=True, cancelled_by="human:ops")
        ending = RecordedEnd("cyc_001", "run_001", CycleStopReason.CYCLE_CANCELLED)
        mock_registry.get_cycle_end.return_value = None

        async def cancel(*_args, raises=None, returns=None):
            mock_registry.get_cycle.return_value = cancelled
            if cancel_recorded:
                mock_registry.get_cycle_end.return_value = ending
            if raises is not None:
                raise raises
            return returns

        gate, approved = executor._workload_gate, _gate_decision("progress_plan_review", "approved")
        if case == "cancelled while the gate waits":
            asked = executor._design_questions_for_gate

            async def asks_as_it_is_cancelled(*args):
                await cancel()
                return await asked(*args)

            executor._design_questions_for_gate = asks_as_it_is_cancelled
        elif case == "its decision refused":
            executor._design_questions_for_gate = AsyncMock(return_value=[])

            async def refused(*_args):
                await cancel(raises=RunTerminalError("cycle cyc_001 was cancelled"))

            mock_registry.record_gate_decision.side_effect = refused
        elif case == "its next run refused":
            gate._poll_inter_workload_gate = AsyncMock(return_value=approved)
            executor._create_next_workload_run = lambda *a, **kw: cancel(
                raises=IllegalStateTransitionError("Cannot create run on cancelled cycle")
            )
        elif case == "its gate had rejected":
            rejected = _gate_decision("progress_plan_review", "rejected")
            gate._poll_inter_workload_gate = lambda *a: cancel(returns=rejected)
        else:
            await cancel()

        escapes = case == "its next run refused"
        with pytest.raises(IllegalStateTransitionError) if escapes else contextlib.nullcontext():
            # A wait that doesn't end is the first bug above: it fails here, never hangs the suite.
            await asyncio.wait_for(executor.execute_cycle("cyc_001", "run_001"), timeout=20)

        recorded = [c.args[0] for c in mock_registry.record_cycle_end.await_args_list]
        if cancel_recorded and escapes:
            assert ends == []  # the escape found the cycle ended: its Campaign is told by the sweep
        else:
            assert [e.stopped_because for e in ends] == [reason]
        if reason == "cycle_cancelled" and cancel_recorded:
            assert recorded == []
        else:
            # Who cancelled it is said by the cancel's own ending, and by no other.
            named = "cancelled by human:ops after run run_001 ended completed"
            assert [(e.stopped_because, e.last_run_id, e.detail) for e in recorded] == [
                (reason, "run_001", named if reason == "cycle_cancelled" else None)
            ]

    @pytest.mark.parametrize(
        ("kind", "reason"),
        [
            (TerminalKind.CRITERIA_NOT_CHECKABLE, "criteria_not_checkable"),
            (TerminalKind.SKILL_STOPPED, "skill_stopped"),
            (TerminalKind.OTHER, "single_workload_ended"),
        ],
    )
    async def test_a_single_workload_run_s_declared_ending_is_the_cycle_s(
        self, executor, mock_registry, kind, reason
    ):
        """#2946: a campaign's repair is a single-workload cycle. Its run declared the head already
        meets a criterion, the cycle recorded ``single_workload_ended``, and the campaign read a
        ``blocked_unverified`` assessment and escalated at row 9 instead of proposing at row 19."""
        runs = {"run_001": _make_run("run_001", 1, "failed", "implementation")}
        ends = self._drive(
            executor, mock_registry, sequence=[{"type": "implementation"}], runs=runs
        )
        mock_registry.get_run_loop_summary.return_value = MagicMock(
            terminal=RunTerminalDecision(kind=kind)
        )

        await executor.execute_cycle("cyc_001", "run_001")

        (end,) = ends
        assert end.stopped_because == reason
        recorded = mock_registry.record_cycle_end.await_args.args[0]
        assert recorded.stopped_because == reason

    @pytest.mark.parametrize(
        ("kind", "stop", "detail"),
        [
            (
                TerminalKind.SKILL_STOPPED,
                {
                    "skillset": "garden",
                    "skill": "pruning",
                    "opening": "no cut:",
                    "line": "no cut: the branch is bare",
                },
                "garden/pruning: no cut: the branch is bare",
            ),
            (
                TerminalKind.SKILL_STOPPED,
                {
                    "skillset": "garden",
                    "skill": "pruning",
                    "opening": "no cut:",
                    "line": "no cut: " + "x" * 500,
                },
                ("garden/pruning: no cut: " + "x" * 500)[:400],
            ),
            (TerminalKind.SKILL_STOPPED, None, None),
            (TerminalKind.CRITERIA_NOT_CHECKABLE, None, None),
        ],
        ids=[
            "the-skill-and-its-line",
            "a-long-line-is-bounded",
            "no-stop-carried",
            "another-ending",
        ],
    )
    async def test_a_stopped_run_s_ending_names_the_skill_and_its_line(
        self, executor, mock_registry, kind, stop, detail
    ):
        """SIP-0109 §24ew (#3496), entered at ``execute_cycle``. Bug caught: a Campaign paused on
        skill stops in a row whose decision row says only ``skill_stopped``, so the owner asked
        to resume can't tell which skill refused or what it said without reading a run's
        summary. And the detail invented for an ending that names nothing."""
        runs = {"run_001": _make_run("run_001", 1, "failed", "proposal")}
        self._drive(executor, mock_registry, sequence=[{"type": "proposal"}], runs=runs)
        mock_registry.get_run_loop_summary.return_value = MagicMock(
            terminal=RunTerminalDecision(kind=kind, skill_stop=stop)
        )

        await executor.execute_cycle("cyc_001", "run_001")

        recorded = mock_registry.record_cycle_end.await_args.args[0]
        assert recorded.detail == detail


class TestARunThatDidNotCompleteEndsTheSequence:
    """#1754: the loop stopped only on a failed or cancelled run. A run that ``execute_run``
    returned *paused* — admission deferred it (a duty window or a focus-lease conflict, SIP-0089
    §2.5), or a task's BLOCKED outcome paused it — was read as completed. It was announced
    ``completed`` and gated; its empty plan was rejected, and each framing re-roll cancelled it,
    so ``runs resume`` had nothing left to resume. Entered at ``execute_cycle``, with the gated
    two-workload sequence and the default re-rolls left."""

    _STOPPED_BECAUSE = {
        RunStatus.FAILED: "run_failed",
        RunStatus.CANCELLED: "run_cancelled",
        RunStatus.PAUSED: "run_paused",
        RunStatus.QUEUED: "run_not_terminal",
        RunStatus.RUNNING: "run_not_terminal",
    }

    @pytest.mark.parametrize(
        "status", [s for s in RunStatus if s is not RunStatus.COMPLETED], ids=str
    )
    async def test_it_stops_the_sequence_ungated_and_uncancelled(
        self, executor, mock_registry, mock_event_bus, status
    ):
        run = _make_run("run_001", 1, status.value, "framing")
        mock_registry.get_cycle.return_value = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_run.return_value = run
        mock_registry.list_runs.return_value = [run]
        mock_registry.get_run_loop_summary.return_value = None
        executor._reject_invalid_plan_before_workload_gate = AsyncMock(
            return_value=["plan_authoring_collapsed"]
        )
        ends = []
        real_end = executor._cycle_completion.end

        async def recording_end(*args, **kwargs):
            ends.append(await real_end(*args, **kwargs))
            return ends[-1]

        executor._cycle_completion.end = recording_end

        await executor.execute_cycle("cyc_001", "run_001")

        (end,) = ends
        assert (end.stopped_because, end.last_run_id) == (self._STOPPED_BECAUSE[status], "run_001")
        mock_registry.supersede_run.assert_not_awaited()
        executor._reject_invalid_plan_before_workload_gate.assert_not_awaited()
        assert executor.execute_run.await_count == 1
        completed = [
            c[1]["payload"]["terminal_status"]
            for c in mock_event_bus.emit.call_args_list
            if c[0][0] == EventType.WORKLOAD_COMPLETED
        ]
        assert completed == [status.value]
        assert EventType.WORKLOAD_ADVANCED not in _emit_types(mock_event_bus)


class TestReentryAfterARestart:
    """#1922: the campaign's startup re-attach re-enters a cycle at the run it stopped at. A
    completed run is taken from its gate, never run again, and a decision already recorded on
    the gate is not asked again."""

    async def test_a_completed_run_is_taken_from_its_recorded_approval_and_never_rerun(
        self, executor, mock_registry
    ):
        """Bugs caught: the framing run executed a second time (its completed status flipped
        back to running); or the gate asked again, a second system approval or a re-submitted
        proposal, instead of reading the approval that landed while the process was down."""
        cycle = _make_cycle(
            workload_sequence=[
                {"type": "framing", "gate": "progress_plan_review"},
                {"type": "implementation"},
            ]
        )
        mock_registry.get_cycle.return_value = cycle
        framing = _make_run(
            "run_001",
            1,
            "completed",
            "framing",
            gate_decisions=(_gate_decision("progress_plan_review", "approved"),),
        )
        implementation = _make_run("run_002", 2, "completed", "implementation")
        mock_registry.get_run.side_effect = [framing, framing, implementation]
        mock_registry.list_runs.return_value = [framing]
        _entered_from_the_registry(executor)
        mock_registry.create_run.side_effect = lambda r: r
        executor._workload_gate._poll_inter_workload_gate = AsyncMock(
            side_effect=AssertionError("asked again")
        )

        await executor.execute_cycle("cyc_001", "run_001", reentry=True)

        executed = [c.args[1] for c in executor.execute_run.await_args_list]
        [successor] = [c.args[0] for c in mock_registry.create_run.call_args_list]
        assert executed == [successor.run_id] and successor.workload_type == "implementation"
        assert mock_registry.record_gate_decision.await_count == 0

    async def test_without_reentry_a_run_is_executed_as_before(self, executor, mock_registry):
        """The control: the create and retry paths never skip their first run."""
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle
        run1 = _make_run("run_001", 1, "completed", "framing")
        run2 = _make_run("run_002", 2, "completed", "implementation")
        mock_registry.get_run.side_effect = [run1, run2]
        mock_registry.list_runs.return_value = [run1]
        mock_registry.create_run.side_effect = lambda r: r

        await executor.execute_cycle("cyc_001", "run_001")

        executed = [c.args[1] for c in executor.execute_run.await_args_list]
        assert executed[0] == "run_001" and len(executed) == 2


async def test_a_run_the_shutdown_interrupts_ends_no_cycle(executor, mock_registry):
    """#1929: a run interrupted by the process stopping leaves ``execute_run`` as a cancellation.
    The cycle loop must not read it as an uncompleted run and hand it to cycle completion, which
    a campaign hears as a decided ending. Bug caught: a restart turned into a cycle the campaign
    retried or escalated, with no decision anyone made."""
    import asyncio

    mock_registry.get_cycle.return_value = _make_cycle(
        workload_sequence=[{"type": "framing"}, {"type": "implementation"}]
    )
    mock_registry.get_run.return_value = _make_run("run_001", 1, "running", "framing")
    executor.execute_run = AsyncMock(side_effect=asyncio.CancelledError("process stopping"))
    executor._cycle_completion.end = AsyncMock()

    with pytest.raises(asyncio.CancelledError):
        await executor.execute_cycle("cyc_001", "run_001")

    executor._cycle_completion.end.assert_not_awaited()


# ---------------------------------------------------------------------------
# #2931: an execution that raises outside a run ends its cycle
# ---------------------------------------------------------------------------


class TestAnEscapeOutsideARunEndsTheCycle:
    """#2931. Entered at ``execute_cycle``, the call the campaign launcher's startup re-attach makes
    (``CampaignLaunch._execute``). Before, an exception in the loop around the runs escaped to the
    launcher, which only logged it: the re-attached run stayed ``running`` and its campaign waited."""

    def _escaping(self, executor, mock_registry, run_status: str = "running"):
        cycle = _make_cycle(workload_sequence=[{"type": "framing"}, {"type": "implementation"}])
        mock_registry.get_cycle.return_value = cycle
        mock_registry.get_cycle_end.return_value = None
        live = _make_run("run_002", 2, run_status, "implementation")
        mock_registry.list_runs.return_value = [
            _make_run("run_001", 1, "completed", "framing"),
            live,
        ]
        mock_registry.get_run.return_value = live
        executor._cycle_entry.at = AsyncMock(side_effect=ValueError("metadata doesn't parse"))
        executor._cycle_completion = MagicMock(end=AsyncMock())
        return live

    async def test_the_live_run_fails_naming_the_escape_and_the_cycle_ends_run_failed(
        self, executor, mock_registry
    ):
        """Bug caught: the run left ``running`` with no owner; the cycle never ended, so the
        campaign never heard it; or the escape swallowed, so the launcher logged nothing."""
        from squadops.cycles.cycle_end import CycleStopReason

        live = self._escaping(executor, mock_registry)

        with pytest.raises(ValueError, match="metadata doesn't parse"):
            await executor.execute_cycle("cyc_001", "run_002", reentry=True)

        mock_registry.update_run_status.assert_awaited_once_with(
            "run_002",
            RunStatus.FAILED,
            failure_reason="the cycle's execution raised outside a run: ValueError: metadata "
            "doesn't parse",
        )
        executor._cycle_completion.end.assert_awaited_once_with(
            "cyc_001", live, CycleStopReason.RUN_FAILED
        )

    async def test_a_completed_run_is_left_completed_and_the_cycle_still_ends(
        self, executor, mock_registry
    ):
        """A re-entry at a gate after a completed run. Bug caught: a completed run rewritten as
        failed, or a cycle left without an ending because its run was already terminal."""
        from squadops.cycles.cycle_end import CycleStopReason

        done = self._escaping(executor, mock_registry, run_status="completed")

        with pytest.raises(ValueError):
            await executor.execute_cycle("cyc_001", "run_002", reentry=True)

        mock_registry.update_run_status.assert_not_awaited()
        executor._cycle_completion.end.assert_awaited_once_with(
            "cyc_001", done, CycleStopReason.RUN_FAILED
        )

    @pytest.mark.parametrize("case", ["stopping", "already-ended", "cancelled"])
    async def test_nothing_is_ended_when_the_escape_isnt_the_cycles_failure(
        self, executor, mock_registry, case
    ):
        """Bug caught: a restart's own failure recorded as the run's (#1929: the re-attach then
        skips it); a second ending written over a recorded one; or a cancellation read as a
        failure."""
        self._escaping(executor, mock_registry)
        if case == "stopping":
            executor._stopping = True
        elif case == "already-ended":
            mock_registry.get_cycle_end.return_value = object()
        else:
            executor._cycle_entry.at = AsyncMock(side_effect=asyncio.CancelledError())

        with pytest.raises((ValueError, asyncio.CancelledError)):
            await executor.execute_cycle("cyc_001", "run_002", reentry=True)

        mock_registry.update_run_status.assert_not_awaited()
        executor._cycle_completion.end.assert_not_awaited()

    async def test_a_failure_while_ending_is_logged_and_the_escape_still_raises(
        self, executor, mock_registry, caplog
    ):
        """Bug caught: the ending's own failure replacing the escape, so the launcher logs the
        wrong error, or nothing."""
        self._escaping(executor, mock_registry)
        executor._cycle_completion.end.side_effect = RuntimeError("pool closed")

        with pytest.raises(ValueError, match="metadata doesn't parse"):
            await executor.execute_cycle("cyc_001", "run_002", reentry=True)

        assert any(r.getMessage() == "cycle_execution_escape_not_ended" for r in caplog.records)
