"""Tests for the composition root's startup hygiene sweeps (#373, #710, #672).

`startup_reaps` owns the three things `main.py` used to inline: the wiring gate
and the "is the owner finished?" predicate. Both are where the silent-no-op bugs
live, so both are tested here rather than through the domain reapers.

Bug classes guarded:
- a pool-less deployment raising (or the reap running against None ports) at
  startup — runtime-api that will not boot is worse than one that boots with
  residue;
- the run-terminal predicate answering "terminal" for a *live* run, which would
  release the focus leases of an executing cycle;
- a missing owner row read as live, so the rows most certainly stranded (their
  run/cycle is gone) are the only ones never reaped;
- a registry failure propagating out and aborting startup.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from squadops.api.runtime.startup_reaps import (
    detect_stranded_cycles,
    reap_stranded_activities,
    reap_stranded_leases,
    reap_stranded_modes,
)
from squadops.cycles.models import (
    CycleNotFoundError,
    GateDecision,
    Run,
    RunHalt,
    RunNotFoundError,
    RunStatus,
)
from squadops.runtime.models import FocusLease, RuntimeActivity

pytestmark = [pytest.mark.domain_api]

NOW = datetime(2026, 8, 4, tzinfo=UTC)


def _lease(agent_id="max", owner_ref="run_1") -> FocusLease:
    return FocusLease(
        lease_id="lease-1",
        agent_id=agent_id,
        owner_type="cycle",
        owner_ref=owner_ref,
        acquired_at=NOW,
        expires_at=None,
        renewal_policy="ttl",
        interruptibility="high",
        recall_policy="graceful",
        released_at=None,
        idempotency_key=f"cycle:{owner_ref}:{agent_id}",
    )


def _activity(cycle_id="cyc_1") -> RuntimeActivity:
    return RuntimeActivity(
        runtime_activity_id="act-1",
        agent_id="max",
        mode="cycle",
        activity_type="development.develop",
        goal="Fill the slot",
        priority=0,
        state="running",
        source_kind="cycle_task",
        source_ref="t1",
        cycle_id=cycle_id,
        workload_id=None,
        task_id="t1",
        can_pause=False,
        can_resume=False,
        can_abort=True,
    )


def _run(status: str) -> Run:
    return Run(
        run_id="run_1",
        cycle_id="cyc_1",
        run_number=1,
        status=status,
        initiated_by="api",
        resolved_config_hash="x",
    )


def _lease_ports(*, cleared: bool):
    """A lease port holding one lease; `cleared` decides what the re-read sees."""
    port = AsyncMock()
    port.list_active_leases.return_value = (_lease(),)
    port.get_current_lease.return_value = None if cleared else _lease()
    return port, AsyncMock()


# ---------------------------------------------------------------------------
# reap_stranded_leases (#373)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("coordinator", "focus_lease"),
    [(None, AsyncMock()), (AsyncMock(), None), (None, None)],
    ids=["no-coordinator", "no-lease-port", "neither"],
)
async def test_lease_reap_is_a_noop_without_wiring(coordinator, focus_lease):
    registry = AsyncMock()

    assert await reap_stranded_leases(registry, coordinator, focus_lease) == 0
    registry.get_run.assert_not_awaited()


@pytest.mark.parametrize(
    "status",
    [
        RunStatus.RUNNING.value,
        RunStatus.QUEUED.value,
        RunStatus.PAUSED.value,
        RunStatus.COMPLETED.value,
        RunStatus.FAILED.value,
        RunStatus.CANCELLED.value,
    ],
)
async def test_every_held_lease_is_released_whatever_the_run_status(status):
    """#373's own evidence is a lease under a run still marked `running`: a
    SIGKILL leaves that status forever. Sparing non-terminal owners would leave
    exactly the reported case needing manual SQL — and nothing can be executing
    in a process that has not started serving yet."""
    port, coordinator = _lease_ports(cleared=True)
    registry = AsyncMock()
    registry.get_run.return_value = _run(status)

    assert await reap_stranded_leases(registry, coordinator, port) == 1
    assert coordinator.request_transition.await_count == 1


async def test_a_non_terminal_owner_is_logged_as_a_dead_executor(caplog):
    """The silent-hang complaint in #373: releasing a lease under a `running` run
    means the previous process died mid-run, and an operator has to be able to
    see that rather than infer it."""
    port, coordinator = _lease_ports(cleared=True)
    registry = AsyncMock()
    registry.get_run.return_value = _run(RunStatus.RUNNING.value)

    with caplog.at_level("WARNING"):
        await reap_stranded_leases(registry, coordinator, port)

    assert "run_1" in caplog.text
    assert "exited without finalizing" in caplog.text


async def test_missing_run_row_still_releases_the_lease():
    """A lease whose owning run is gone is the most certainly stranded row there
    is — a lookup failure must not exempt it."""
    port, coordinator = _lease_ports(cleared=True)
    registry = AsyncMock()
    registry.get_run.side_effect = RunNotFoundError("gone")

    assert await reap_stranded_leases(registry, coordinator, port) == 1


async def test_lease_reap_failure_never_blocks_startup():
    port, coordinator = _lease_ports(cleared=True)
    port.list_active_leases.side_effect = RuntimeError("db down")
    registry = AsyncMock()

    assert await reap_stranded_leases(registry, coordinator, port) == 0


# ---------------------------------------------------------------------------
# reap_stranded_modes (#710)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("coordinator", "state_port"),
    [(None, AsyncMock()), (AsyncMock(), None), (None, None)],
    ids=["no-coordinator", "no-state-port", "neither"],
)
async def test_mode_reap_is_a_noop_without_wiring(coordinator, state_port):
    assert await reap_stranded_modes(coordinator, state_port) == 0


async def test_mode_reap_asks_only_for_cycle_agents():
    """Narrowed in SQL, not in Python: `duty` must never be enumerated by a sweep
    that unconditionally sends everything it finds to ambient."""
    coordinator = AsyncMock()
    state_port = AsyncMock()
    state_port.list_states.return_value = ()

    await reap_stranded_modes(coordinator, state_port)

    state_port.list_states.assert_awaited_once_with(mode="cycle")


async def test_mode_reap_failure_never_blocks_startup():
    coordinator = AsyncMock()
    state_port = AsyncMock()
    state_port.list_states.side_effect = RuntimeError("db down")

    assert await reap_stranded_modes(coordinator, state_port) == 0


# ---------------------------------------------------------------------------
# reap_stranded_activities (#672 — relocated from main.py, behavior unchanged)
# ---------------------------------------------------------------------------


async def test_activity_reap_is_a_noop_without_a_port():
    registry = AsyncMock()

    assert await reap_stranded_activities(registry, None) == 0
    registry.get_cycle.assert_not_awaited()


async def test_missing_cycle_row_is_treated_as_terminal():
    activity_port = AsyncMock()
    activity_port.list_active_activities.return_value = (_activity(),)
    activity_port.abort_activity.return_value = _activity()
    registry = AsyncMock()
    registry.get_cycle.side_effect = CycleNotFoundError("gone")

    assert await reap_stranded_activities(registry, activity_port) == 1


async def test_an_activity_of_a_still_active_cycle_is_ended_and_logged(caplog):
    """#561's live evidence: a cycle whose runs were killed derives as ACTIVE
    forever, so gating on a terminal cycle spared exactly the rows a crash
    strands — two agents sat dead for three days. Nothing dispatches at startup,
    so the row is residue whatever the derived status says."""
    activity_port = AsyncMock()
    activity_port.list_active_activities.return_value = (_activity(),)
    activity_port.abort_activity.return_value = _activity()
    registry = AsyncMock()
    # The predicate reads only `cancelled` off the cycle; the run list carries
    # the rest of the derivation.
    registry.get_cycle.return_value = SimpleNamespace(cancelled=False)
    registry.list_runs.return_value = [_run(RunStatus.RUNNING.value)]

    with caplog.at_level("WARNING"):
        assert await reap_stranded_activities(registry, activity_port) == 1

    assert "cyc_1" in caplog.text
    assert "died mid-task" in caplog.text


async def test_an_activity_with_no_owning_cycle_is_ended():
    """The residue #672 left unreachable: no cycle to consult meant no sweep
    could ever clear the row."""
    activity_port = AsyncMock()
    activity_port.list_active_activities.return_value = (_activity(cycle_id=None),)
    activity_port.abort_activity.return_value = _activity(cycle_id=None)
    registry = AsyncMock()

    assert await reap_stranded_activities(registry, activity_port) == 1
    registry.get_cycle.assert_not_awaited()  # nothing to ask


async def test_activity_reap_failure_never_blocks_startup():
    activity_port = AsyncMock()
    activity_port.list_active_activities.side_effect = RuntimeError("db down")

    assert await reap_stranded_activities(AsyncMock(), activity_port) == 0


# =============================================================================
# detect_stranded_cycles (#481)
# =============================================================================


def _seq_run(run_number: int, status: str, decisions: tuple = ()) -> Run:
    return Run(
        run_id=f"run_{run_number:03d}",
        cycle_id="cyc_stranded",
        run_number=run_number,
        status=status,
        initiated_by="api",
        resolved_config_hash="h",
        gate_decisions=decisions,
    )


def _stranded_fixture(decisions: tuple):
    """A two-workload cycle whose framing run completed at position 0."""
    sequence = [{"type": "framing", "gate": "plan-review"}, {"type": "implementation"}]
    cycle = SimpleNamespace(
        cycle_id="cyc_stranded",
        cancelled=False,
        resolved_config=lambda: {"workload_sequence": sequence},
    )
    project_registry = AsyncMock()
    project_registry.list_projects.return_value = [SimpleNamespace(project_id="proj")]
    cycle_registry = AsyncMock()
    cycle_registry.list_cycles.return_value = [cycle]
    cycle_registry.list_runs.return_value = [_seq_run(1, "completed", decisions)]
    cycle_registry.get_cycle_end.return_value = None  # no ending recorded after this run
    return cycle_registry, project_registry


_APPROVAL = (
    GateDecision(gate_name="plan-review", decision="approved", decided_by="op", decided_at=NOW),
)


class TestDetectStrandedCycles:
    """Bug classes guarded: the sweep acting on (or miscounting) states the
    operator owns; a registry failure aborting boot; and the sweep silently
    doing nothing when unwired."""

    async def test_stranded_cycle_is_counted_and_names_its_recovery(self, caplog):
        cycle_registry, project_registry = _stranded_fixture(_APPROVAL)

        with caplog.at_level("WARNING"):
            count = await detect_stranded_cycles(cycle_registry, project_registry)

        assert count == 1
        stranded_lines = [r.message for r in caplog.records if "STRANDED" in r.message]
        assert any("squadops runs retry proj cyc_stranded" in m for m in stranded_lines), (
            "the warning must name the exact recovery command — detection that "
            "does not say what to do re-creates the manual-inspection incident"
        )

    async def test_pending_gate_is_visibility_not_count(self, caplog):
        cycle_registry, project_registry = _stranded_fixture(())

        with caplog.at_level("INFO"):
            count = await detect_stranded_cycles(cycle_registry, project_registry)

        assert count == 0
        assert any("awaits gate" in r.message for r in caplog.records), (
            "an undecided gate whose poller died must still be surfaced — approval "
            "alone will not resume it"
        )

    async def test_sweep_is_read_only(self):
        cycle_registry, project_registry = _stranded_fixture(_APPROVAL)

        await detect_stranded_cycles(cycle_registry, project_registry)

        called = {c[0] for c in cycle_registry.mock_calls}
        assert called <= {"list_cycles", "list_runs", "get_cycle_end"}, (
            f"read-only sweep touched mutating registry surface: {called}"
        )

    @pytest.mark.parametrize("recorded", [True, False], ids=["ended-at-the-boundary", "died"])
    async def test_a_rejection_the_cycle_ended_on_is_not_told_as_a_crash(self, caplog, recorded):
        """#1872: shakeout 2's increment spent its framing re-rolls and ended ``plan_rejected``
        through the completion boundary, and every restart narrated it as a rejection that
        "landed as the process died". Bug caught: a normal ending told as a crash; or a real one
        (no ending recorded after the run) no longer surfaced."""
        from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd

        rejected = (
            GateDecision(
                gate_name="plan-review",
                decision="rejected",
                decided_by="system:plan_validation",
                decided_at=NOW,
            ),
        )
        cycle_registry, project_registry = _stranded_fixture(rejected)
        if recorded:
            cycle_registry.get_cycle_end.return_value = RecordedEnd(
                "cyc_stranded", "run_001", CycleStopReason.PLAN_REJECTED
            )

        with caplog.at_level("INFO"):
            count = await detect_stranded_cycles(cycle_registry, project_registry)

        assert count == 0
        told = any("landed as the process died" in r.message for r in caplog.records)
        assert told is (not recorded)

    async def test_registry_failure_never_blocks_boot(self):
        project_registry = AsyncMock()
        project_registry.list_projects.side_effect = RuntimeError("db down")

        assert await detect_stranded_cycles(AsyncMock(), project_registry) == 0

    async def test_unwired_project_registry_is_a_noop(self):
        assert await detect_stranded_cycles(AsyncMock(), None) == 0

    async def test_terminal_and_sequenceless_cycles_are_silent(self, caplog):
        sequence = [{"type": "framing", "gate": "plan-review"}, {"type": "implementation"}]
        exhausted = SimpleNamespace(
            cycle_id="cyc_done",
            cancelled=False,
            resolved_config=lambda: {"workload_sequence": sequence},
        )
        legacy = SimpleNamespace(cycle_id="cyc_legacy", cancelled=False, resolved_config=lambda: {})
        project_registry = AsyncMock()
        project_registry.list_projects.return_value = [SimpleNamespace(project_id="proj")]
        cycle_registry = AsyncMock()
        cycle_registry.list_cycles.return_value = [exhausted, legacy]
        cycle_registry.list_runs.return_value = [
            _seq_run(1, "completed", _APPROVAL),
            _seq_run(2, "completed"),
        ]

        with caplog.at_level("INFO"):
            count = await detect_stranded_cycles(cycle_registry, project_registry)

        assert count == 0
        assert not caplog.records


def _returned(by: str = "op") -> tuple:
    return (
        GateDecision(
            gate_name="plan-review",
            decision="returned_for_revision",
            decided_by=by,
            decided_at=NOW,
        ),
    )


def _cancelled(run_number: int, reason=None, decisions: tuple = (), halt=None) -> Run:
    return dataclasses.replace(
        _seq_run(run_number, "cancelled", decisions), failure_reason=reason, halt=halt
    )


async def _sweep_with_successor(successor: Run, caplog, *, cycle_cancelled: bool = False):
    cycle_registry, project_registry = _stranded_fixture(_APPROVAL)
    (cycle,) = cycle_registry.list_cycles.return_value
    cycle.cancelled = cycle_cancelled
    cycle_registry.list_runs.return_value = [_seq_run(1, "completed", _APPROVAL), successor]
    with caplog.at_level("INFO"):
        count = await detect_stranded_cycles(cycle_registry, project_registry)
    return count, "\n".join(r.getMessage() for r in caplog.records)


class TestACancelledSuccessor:
    """#3875: the sweep told an operator to retry a run they had just cancelled, and said the
    successor was never created."""

    @pytest.mark.parametrize(
        "reason", ["cancelled_without_successor", "escalation_expired", "binding_hold_expired"]
    )
    async def test_a_recorded_terminal_detail_owes_no_replacement(self, caplog, reason):
        count, told = await _sweep_with_successor(_cancelled(2, reason), caplog)

        assert count == 0
        assert f"run_002, was cancelled ({reason})" in told
        assert "runs retry" not in told and "STRANDED" not in told

    @pytest.mark.parametrize("reason", [None, "cancelled_without_successor", "escalation_expired"])
    @pytest.mark.parametrize("decided", ["returned", "machine_rejected"])
    async def test_a_superseding_decision_outranks_the_detail(self, caplog, reason, decided):
        """A re-roll that died before its replacement still owes one."""
        rejected = GateDecision(
            gate_name="plan-review",
            decision="rejected",
            decided_by="system:plan_validation",
            decided_at=NOW,
        )
        decisions = _returned() if decided == "returned" else (rejected,)

        count, told = await _sweep_with_successor(_cancelled(2, reason, decisions), caplog)

        assert count == 1
        assert "squadops runs retry proj cyc_stranded" in told

    async def test_an_instruction_halt_keeps_its_recovery(self, caplog):
        halt = RunHalt(
            record_id="rec_1",
            requested_by="ada",
            why="wrong target",
            requested_at=NOW,
            restart_from_task_id="task_1",
        )

        count, told = await _sweep_with_successor(_cancelled(2, halt=halt), caplog)

        assert count == 1
        assert "squadops runs retry proj cyc_stranded" in told

    async def test_a_cancelled_cycle_is_silent(self, caplog):
        count, told = await _sweep_with_successor(_cancelled(2), caplog, cycle_cancelled=True)

        assert count == 0
        assert "run_002" not in told and "runs retry" not in told

    async def test_a_run_cancelled_before_reasons_were_kept_is_told_as_unknown(self, caplog):
        count, told = await _sweep_with_successor(_cancelled(2), caplog)

        assert count == 0
        assert "run_002, was cancelled with unknown cause" in told
        assert "creating the successor" not in told and "runs retry" not in told

    async def test_the_latest_cancelled_successor_decides(self, caplog):
        """A re-rolled run whose replacement a person then cancelled owes nothing more."""
        cycle_registry, project_registry = _stranded_fixture(_APPROVAL)
        cycle_registry.list_runs.return_value = [
            _seq_run(1, "completed", _APPROVAL),
            _cancelled(3, "cancelled_without_successor"),
            _cancelled(2, decisions=_returned()),
        ]

        with caplog.at_level("INFO"):
            count = await detect_stranded_cycles(cycle_registry, project_registry)

        assert count == 0
