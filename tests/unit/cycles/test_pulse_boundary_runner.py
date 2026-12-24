"""Tests for the SIP-0070 pulse-verification path, owned by
``PulseBoundaryRunner`` since SIP-0097 slice 4 (moved from
test_dispatched_flow_executor.py — assertions unchanged).

Covers milestone/cadence boundary evaluation, telemetry, record
persistence, and the SIP-0086 bounded repair loop. Most tests drive the
pulse path end-to-end through the executor (which composes the default
runner); ``TestPulseBoundaryRunnerStandalone`` constructs the collaborator
directly, without a ``DispatchedFlowExecutor`` instance (SIP-0097 §9).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.models import (
    AgentProfileEntry,
    Cycle,
    Run,
    RunStatus,
    SquadProfile,
    TaskFlowPolicy,
)
from squadops.cycles.pulse_models import CADENCE_BOUNDARY_ID, SuiteOutcome
from squadops.cycles.run_ledger import RunLedger
from squadops.events.types import EventType
from squadops.tasks.models import TaskEnvelope, TaskResult
from tests.unit.cycles.test_correction_repair_prefect_propagation import _HARNESS_PROFILE

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

pytestmark = [pytest.mark.domain_orchestration]


# ---------------------------------------------------------------------------
# Fixtures — mirrors of the executor test file's module fixtures (the pulse
# tests drive execute_run end-to-end; FakeReplyRouter + `reply_router` live
# in conftest.py)
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_registry():
    mock = AsyncMock()
    mock.get_run.return_value = Run(
        run_id="run_001",
        cycle_id="cyc_001",
        run_number=1,
        status="queued",
        initiated_by="api",
        resolved_config_hash="hash",
    )
    mock.update_run_status.side_effect = lambda run_id, status: Run(
        run_id=run_id,
        cycle_id="cyc_001",
        run_number=1,
        status=status.value,
        initiated_by="api",
        resolved_config_hash="hash",
    )
    mock.append_artifact_refs.return_value = mock.get_run.return_value
    mock.get_latest_checkpoint.return_value = None
    return mock


@pytest.fixture
def mock_vault():
    mock = AsyncMock()
    mock.store.side_effect = lambda ref, content: ref
    return mock


@pytest.fixture
def mock_queue(reply_router):
    """Mock QueuePort bound to the reply router: publishing a ``comms.task``
    auto-delivers the agent's reply (SIP-0094 cutover)."""
    mock = AsyncMock()
    mock.ack.return_value = None
    mock.invalidate_queue.return_value = None
    mock.consume.return_value = []
    return reply_router.bind(mock)


@pytest.fixture
def mock_squad_profile():
    mock = AsyncMock()
    profile = SquadProfile(
        profile_id="full",
        name="Full Squad",
        description="All",
        version=1,
        agents=(
            AgentProfileEntry(
                agent_id="nat", role="strat", model="gpt-4", enabled=True, serves_roles=("strat",)
            ),
            AgentProfileEntry(
                agent_id="neo", role="dev", model="gpt-4", enabled=True, serves_roles=("dev",)
            ),
            AgentProfileEntry(
                agent_id="eve", role="qa", model="gpt-4", enabled=True, serves_roles=("qa",)
            ),
            AgentProfileEntry(
                agent_id="data-agent",
                role="data",
                model="gpt-4",
                enabled=True,
                serves_roles=("data",),
            ),
            AgentProfileEntry(
                agent_id="max", role="lead", model="gpt-4", enabled=True, serves_roles=("lead",)
            ),
        ),
        created_at=NOW,
    )
    mock.resolve_snapshot.return_value = (profile, "sha256:abc")
    return mock


@pytest.fixture
def cycle():
    return Cycle(
        cycle_id="cyc_001",
        project_id="hello_squad",
        created_at=NOW,
        created_by="system",
        prd_ref="prd_ref_123",
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
    )


@pytest.fixture
def run():
    return Run(
        run_id="run_001",
        cycle_id="cyc_001",
        run_number=1,
        status="queued",
        initiated_by="api",
        resolved_config_hash="hash",
    )


@pytest.fixture
def executor(mock_registry, mock_vault, mock_queue, mock_squad_profile, reply_router, cycle, run):
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    mock_registry.get_cycle.return_value = cycle
    mock_registry.get_run.return_value = run
    return DispatchedFlowExecutor(
        cycle_registry=mock_registry,
        artifact_vault=mock_vault,
        queue=mock_queue,
        squad_profile=mock_squad_profile,
        task_timeout=5.0,  # Short timeout for tests
        reply_router=reply_router,
        project_registry=None,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )


# ---------------------------------------------------------------------------
# SIP-0070: Pulse verification integration
# ---------------------------------------------------------------------------


def _cycle_with_pulse_checks(
    pulse_checks: list[dict],
    cadence_policy: dict | None = None,
) -> Cycle:
    """Create a Cycle with pulse_checks in applied_defaults."""
    defaults: dict = {"pulse_checks": pulse_checks}
    if cadence_policy:
        defaults["cadence_policy"] = cadence_policy
    return Cycle(
        cycle_id="cyc_001",
        project_id="hello_squad",
        created_at=NOW,
        created_by="system",
        prd_ref="prd_ref_123",
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        applied_defaults=defaults,
    )


class TestPulseVerificationBackwardCompat:
    """No pulse_checks = unchanged behavior."""

    async def test_no_pulse_checks_completes_normally(self, executor, mock_queue, mock_registry):
        """Run with no pulse_checks in applied_defaults completes as before."""

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert statuses[-1] == RunStatus.COMPLETED


class TestPulseVerificationMilestone:
    """Milestone-bound suites fire at correct plan indices."""

    @staticmethod
    def _make_executor_with_pulse(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    async def test_milestone_pass_continues(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """Milestone-bound suite PASS: run completes normally."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        # Mock the engine to return PASS
        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert statuses[-1] == RunStatus.COMPLETED

    async def test_milestone_fail_stops_run(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """Milestone-bound suite FAIL: run transitions to FAILED."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.FAIL,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert RunStatus.FAILED in statuses


class TestPulseVerificationCadence:
    """Cadence-bound suites fire based on task count."""

    @staticmethod
    def _make_executor_with_pulse(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    async def test_cadence_close_by_task_count(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """Cadence suite runs when max_tasks_per_pulse reached."""
        cycle = _cycle_with_pulse_checks(
            pulse_checks=[
                {
                    "suite_id": "heartbeat",
                    "boundary_id": CADENCE_BOUNDARY_ID,
                    "binding_mode": "cadence",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ],
            cadence_policy={"max_tasks_per_pulse": 2, "max_pulse_seconds": 9999},
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="heartbeat",
                    boundary_id=CADENCE_BOUNDARY_ID,
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # With 5 tasks and max_tasks_per_pulse=2:
        # cadence closes at index 1 (count=2), 3 (count=2), 4 (last task)
        # So run_pulse_verification should be called 3 times for cadence
        assert mock_run_pv.call_count == 3

    async def test_cadence_fail_stops_run(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """Cadence suite FAIL: run transitions to FAILED."""
        cycle = _cycle_with_pulse_checks(
            pulse_checks=[
                {
                    "suite_id": "heartbeat",
                    "boundary_id": CADENCE_BOUNDARY_ID,
                    "binding_mode": "cadence",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ],
            cadence_policy={"max_tasks_per_pulse": 2, "max_pulse_seconds": 9999},
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="heartbeat",
                    boundary_id=CADENCE_BOUNDARY_ID,
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.FAIL,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert RunStatus.FAILED in statuses

    async def test_cadence_close_by_wall_clock_time(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """Cadence suite runs when max_pulse_seconds elapsed (non-preemptive).

        Mocks the dispatcher's dispatch_task directly to avoid time.monotonic interference
        with the dispatch timeout loop, then mocks time.monotonic to
        simulate wall-clock advancement beyond max_pulse_seconds.
        """
        cycle = _cycle_with_pulse_checks(
            pulse_checks=[
                {
                    "suite_id": "heartbeat",
                    "boundary_id": CADENCE_BOUNDARY_ID,
                    "binding_mode": "cadence",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ],
            # High task count so only wall-clock triggers cadence close
            cadence_policy={"max_tasks_per_pulse": 999, "max_pulse_seconds": 10},
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        # Mock dispatch_task to return success instantly (bypasses time.monotonic
        # in the dispatch polling loop)
        async def fake_dispatch(envelope, run_id, **kwargs):
            return TaskResult(
                task_id=envelope.task_id,
                status="SUCCEEDED",
                outputs={"summary": "ok", "artifacts": []},
            )

        executor._task_dispatcher.dispatch_task = fake_dispatch

        # Simulate time advancing 15s between each monotonic() call.
        # cadence tracking calls monotonic() twice per task iteration:
        #   1. cadence_start_time = time.monotonic() (at reset)
        #   2. elapsed = time.monotonic() - cadence_start_time (in loop)
        # With 15s jumps and max_pulse_seconds=10, elapsed is always > 10.
        mono_counter = [0.0]

        def fake_monotonic():
            val = mono_counter[0]
            mono_counter[0] += 15.0
            return val

        with (
            # Both modules read the clock: the executor resets
            # cadence_start_time; the runner computes elapsed (SIP-0097
            # slice 4) — patch monotonic in both to the same fake.
            patch(
                "squadops.execution.dispatched_flow_executor.time.monotonic",
                side_effect=fake_monotonic,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.time.monotonic",
                side_effect=fake_monotonic,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="heartbeat",
                    boundary_id=CADENCE_BOUNDARY_ID,
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # With 5 tasks and simulated 15s between monotonic() calls
        # (> 10s max_pulse_seconds), every task triggers cadence close.
        assert mock_run_pv.call_count == 5

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert statuses[-1] == RunStatus.COMPLETED


class TestPulseVerificationTelemetry:
    """Telemetry events emitted for pulse check boundaries."""

    @staticmethod
    def _make_executor_with_obs(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value
        obs = MagicMock()
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            llm_observability=obs,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        ), obs

    async def test_boundary_decision_event_emitted(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """pulse_check.boundary_decision event emitted at milestone boundary."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Find pulse_check.boundary_decision events
        event_names = []
        for call in obs.record_event.call_args_list:
            event = call.args[1]
            event_names.append(event.name)

        assert "pulse_check.boundary_decision" in event_names

    async def test_suite_started_and_passed_events(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """suite_started and suite_passed events emitted per suite."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        event_names = [call.args[1].name for call in obs.record_event.call_args_list]
        assert "pulse_check.suite_started" in event_names
        assert "pulse_check.suite_passed" in event_names

    async def test_suite_failed_event(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """suite_failed event emitted when suite outcome is FAIL."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.FAIL,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        event_names = [call.args[1].name for call in obs.record_event.call_args_list]
        assert "pulse_check.suite_failed" in event_names

    async def test_binding_skipped_event_for_unmatched(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """pulse_check.binding_skipped emitted for unmatched milestone suites."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_deploy_check",
                    "boundary_id": "post_deploy",
                    "after_task_types": ["deploy"],  # no task matches this
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with patch(
            "squadops.execution.dispatched_flow_executor.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        event_names = [call.args[1].name for call in obs.record_event.call_args_list]
        assert "pulse_check.binding_skipped" in event_names


class TestPulseVerificationCombined:
    """Both cadence and milestone suites at the same dispatch point."""

    @staticmethod
    def _make_executor_with_pulse(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    async def test_both_cadence_and_milestone_fire(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """When milestone and cadence close coincide, both run with separate boundary_ids."""
        cycle = _cycle_with_pulse_checks(
            pulse_checks=[
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
                {
                    "suite_id": "heartbeat",
                    "boundary_id": CADENCE_BOUNDARY_ID,
                    "binding_mode": "cadence",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ],
            cadence_policy={"max_tasks_per_pulse": 2, "max_pulse_seconds": 9999},
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="any",
                    boundary_id="any",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Verify both milestone and cadence boundary_ids appear in calls
        boundary_ids_seen = set()
        for call in mock_run_pv.call_args_list:
            boundary_ids_seen.add(
                call.kwargs.get("boundary_id", call.args[3] if len(call.args) > 3 else None)
            )

        assert "post_dev" in boundary_ids_seen
        assert CADENCE_BOUNDARY_ID in boundary_ids_seen


class TestPulseVerificationRecordPersistence:
    """Registry.record_pulse_verification called for each suite record."""

    @staticmethod
    def _make_executor_with_pulse(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    async def test_records_persisted_via_registry(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """record_pulse_verification called for each suite at boundary."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [
                        {"check_type": "file_exists", "target": "output.md"},
                    ],
                },
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep",
                new_callable=AsyncMock,
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            ) as mock_run_pv,
        ):
            from squadops.cycles.pulse_models import PulseVerificationRecord

            mock_run_pv.return_value = [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=1,
                    run_id="run_001",
                    suite_outcome=SuiteOutcome.PASS,
                ),
            ]
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_registry.record_pulse_verification.call_count >= 1
        record_arg = mock_registry.record_pulse_verification.call_args_list[0].args[1]
        assert record_arg.suite_id == "post_dev_check"
        assert record_arg.boundary_id == "post_dev"


# ==========================================================================
# Phase 3: Repair Loop
# ==========================================================================


@pytest.mark.domain_pulse_checks
class TestPulseRepairLoop:
    """FAIL triggers bounded repair loop; PASS after repair resumes; EXHAUSTED stops."""

    @staticmethod
    def _make_executor_with_pulse(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    async def test_fail_repair_pass_continues(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """FAIL → repair chain dispatched → rerun PASS → run COMPLETED."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        # First call: FAIL; second call (after repair): PASS
        call_count = {"n": 0}

        from squadops.cycles.pulse_models import PulseVerificationRecord

        def run_pv_side_effect(*args, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=run_pv_side_effect,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert statuses[-1] == RunStatus.COMPLETED

        # 2 plan tasks (strat + dev) before milestone, 4 repair, then 3 remaining = 9
        assert mock_queue.publish.call_count == 9

    async def test_fail_repair_fail_exhausted(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """FAIL → repair → still FAIL → repair → still FAIL → EXHAUSTED → FAILED."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        def always_fail(*args, **kwargs):
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=SuiteOutcome.FAIL,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=always_fail,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert RunStatus.FAILED in statuses

        # 2 plan tasks (strat + dev) + 4 repair × 2 attempts = 10 publishes
        # (milestone fires after dev, before qa/data/lead)
        assert mock_queue.publish.call_count == 10

    async def test_a_repair_whose_model_server_stayed_away_ends_the_run_as_infrastructure(
        self, mock_registry, mock_vault, mock_queue, mock_squad_profile
    ):
        """#3799. Bug caught: the rest of the repairs sent to the same absent server, and the run
        ended on the suites they never mended."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry, mock_vault, mock_queue, mock_squad_profile, cycle
        )
        reply = mock_queue.reply_router.responder

        def away_from_the_third_task(env):
            if mock_queue.publish.call_count < 3:
                return reply(env)
            return TaskResult(
                task_id=env["task_id"],
                status="FAILED",
                error="away",
                outputs={
                    "infrastructure_block": {"reason": "model_server_away", "message": "away"}
                },
            )

        mock_queue.reply_router.responder = away_from_the_third_task
        from squadops.cycles.pulse_models import PulseVerificationRecord

        failed = PulseVerificationRecord(
            suite_id="post_dev_check",
            boundary_id="post_dev",
            cadence_interval_id=1,
            run_id="run_001",
            suite_outcome=SuiteOutcome.FAIL,
        )
        with patch(
            "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            return_value=[failed],
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        assert mock_queue.publish.call_count == 3
        _, summary = mock_registry.record_run_loop_summary.await_args.args
        assert summary.terminal.kind == TerminalKind.INFRASTRUCTURE_FAILED

    async def test_exhausted_error_message_contains_verification_exhausted(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """Error message on EXHAUSTED should contain VERIFICATION_EXHAUSTED."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        def always_fail(*args, **kwargs):
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=SuiteOutcome.FAIL,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=always_fail,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert RunStatus.FAILED in statuses

    async def test_repair_only_reruns_failed_suites(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """When one of two suites passes, only the failed one is rerun."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "s1_passes",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "a.md"}],
                },
                {
                    "suite_id": "s2_fails",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "b.md"}],
                },
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def mixed_pv(*args, **kwargs):
            call_count["n"] += 1
            suites = kwargs.get("suites") or args[0] if args else []
            records = []
            for suite in suites:
                if suite.suite_id == "s1_passes":
                    outcome = SuiteOutcome.PASS
                elif call_count["n"] <= 1:
                    outcome = SuiteOutcome.FAIL
                else:
                    outcome = SuiteOutcome.PASS
                records.append(
                    PulseVerificationRecord(
                        suite_id=suite.suite_id,
                        boundary_id="post_dev",
                        cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                        run_id=kwargs.get("run_id", "run_001"),
                        suite_outcome=outcome,
                    )
                )
            return records

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=mixed_pv,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert statuses[-1] == RunStatus.COMPLETED

    async def test_max_repair_attempts_configurable(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """max_repair_attempts from applied_defaults controls exhaustion threshold."""
        cycle = _cycle_with_pulse_checks(
            pulse_checks=[
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ],
        )
        # Override max_repair_attempts to 1
        import dataclasses

        cycle = dataclasses.replace(
            cycle,
            applied_defaults={**cycle.applied_defaults, "max_repair_attempts": 1},
        )
        mock_registry.get_cycle.return_value = cycle

        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        def always_fail(*args, **kwargs):
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=SuiteOutcome.FAIL,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=always_fail,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # 2 plan tasks + 4 repair × 1 attempt = 6 publishes (exhausted after 1 attempt)
        assert mock_queue.publish.call_count == 6

    async def test_cadence_fail_repair_pass(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """Cadence-bound FAIL triggers repair, then PASS → run COMPLETED."""
        cycle = _cycle_with_pulse_checks(
            pulse_checks=[
                {
                    "suite_id": "cadence_check",
                    "boundary_id": CADENCE_BOUNDARY_ID,
                    "binding_mode": "cadence",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ],
            cadence_policy={"max_tasks_per_pulse": 2},
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side_effect(*args, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="cadence_check",
                    boundary_id=CADENCE_BOUNDARY_ID,
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side_effect,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        statuses = [c.args[1] for c in mock_registry.update_run_status.call_args_list]
        assert statuses[-1] == RunStatus.COMPLETED

    async def test_repair_dispatches_four_task_types(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """Repair chain dispatches data.analyze_verification → ... → development.repair."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*args, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Extract repair task types from published messages
        published_types = []
        for call in mock_queue.publish.call_args_list:
            msg_data = json.loads(call.args[1])
            published_types.append(msg_data["payload"]["task_type"])

        expected_repair_types = [
            "data.analyze_verification",
            "governance.root_cause_analysis",
            "strategy.corrective_plan",
            "development.repair",
        ]
        # Repair tasks appear after the 2 plan tasks
        repair_types = published_types[2:6]
        assert repair_types == expected_repair_types

    async def test_verification_context_injected_into_repair_inputs(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """Repair envelopes contain verification_context in their inputs."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*args, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Check that the first repair task (index 2) has verification_context in inputs
        repair_call = mock_queue.publish.call_args_list[2]
        msg_data = json.loads(repair_call.args[1])
        inputs = msg_data["payload"]["inputs"]
        assert "prior_outputs" in inputs
        assert "verification_context" in inputs["prior_outputs"]
        assert "post_dev" in inputs["prior_outputs"]["verification_context"]

    async def test_repair_envelopes_carry_boundary_metadata(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """Repair envelopes include boundary_id and cadence_interval_id in metadata."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor = self._make_executor_with_pulse(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*args, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Check metadata on a repair task envelope (index 2 is first repair task)
        repair_call = mock_queue.publish.call_args_list[2]
        msg_data = json.loads(repair_call.args[1])
        metadata = msg_data["payload"]["metadata"]
        assert metadata["boundary_id"] == "post_dev"
        assert metadata["repair_chain"] is True
        assert metadata["failed_suite_ids"] == ["post_dev_check"]


@pytest.mark.domain_pulse_checks
class TestPulseRepairTelemetry:
    """Telemetry events emitted during repair loop."""

    @staticmethod
    def _make_executor_with_obs(
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
        cycle,
    ):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        mock_registry.get_cycle.return_value = cycle
        mock_registry.record_pulse_verification.return_value = mock_registry.get_run.return_value

        obs = MagicMock()
        return DispatchedFlowExecutor(
            cycle_registry=mock_registry,
            artifact_vault=mock_vault,
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            squad_profile=mock_squad_profile,
            task_timeout=5.0,
            llm_observability=obs,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        ), obs

    async def test_repair_started_event(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """pulse_check.repair_started emitted when repair begins."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*, suites, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        events = [call.args[1].name for call in obs.record_event.call_args_list]
        assert "pulse_check.repair_started" in events

    async def test_exhausted_event_emitted(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """pulse_check.boundary_decision with EXHAUSTED emitted on exhaustion."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        def always_fail(*, suites, **kwargs):
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=SuiteOutcome.FAIL,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=always_fail,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Check for EXHAUSTED decision event
        decision_events = [
            call.args[1]
            for call in obs.record_event.call_args_list
            if call.args[1].name == "pulse_check.boundary_decision"
        ]
        decisions = []
        for evt in decision_events:
            for key, val in evt.attributes:
                if key == "decision":
                    decisions.append(val)
        assert "exhausted" in decisions

    async def test_repair_started_carries_attempt_number(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """repair_started event carries repair_attempt number in attributes."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        def always_fail(*, suites, **kwargs):
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=SuiteOutcome.FAIL,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=always_fail,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Find repair_started events and check repair_attempt attrs
        repair_events = [
            call.args[1]
            for call in obs.record_event.call_args_list
            if call.args[1].name == "pulse_check.repair_started"
        ]
        assert len(repair_events) == 2  # 2 attempts
        attempts = []
        for evt in repair_events:
            for key, val in evt.attributes:
                if key == "repair_attempt":
                    attempts.append(val)
        assert attempts == [1, 2]

    async def test_repair_started_carries_failed_suite_ids(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """repair_started event carries failed_suite_ids in attributes."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*, suites, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        repair_events = [
            call.args[1]
            for call in obs.record_event.call_args_list
            if call.args[1].name == "pulse_check.repair_started"
        ]
        assert len(repair_events) >= 1
        # Check failed_suite_ids is in the event attributes
        found_suite_ids = None
        for key, val in repair_events[0].attributes:
            if key == "failed_suite_ids":
                found_suite_ids = val
        assert found_suite_ids == ["post_dev_check"]

    async def test_boundary_decision_pass_after_repair(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """boundary_decision PASS emitted after successful repair."""
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*, suites, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # After repair succeeds, boundary_decision with PASS should be emitted
        decision_events = [
            call.args[1]
            for call in obs.record_event.call_args_list
            if call.args[1].name == "pulse_check.boundary_decision"
        ]
        decisions = []
        for evt in decision_events:
            for key, val in evt.attributes:
                if key == "decision":
                    decisions.append(val)
        assert "pass" in decisions

    async def test_repair_tasks_dispatched_to_agent_name_queues(
        self,
        mock_registry,
        mock_vault,
        mock_queue,
        mock_squad_profile,
    ):
        """Repair tasks dispatch to agent-name queues (max_comms, nat_comms), not role queues.

        Verifies the agent_resolver is correctly passed from the profile so that
        repair tasks for role='lead' go to queue='max_comms' (not 'lead_comms'),
        role='strat' goes to 'nat_comms' (not 'strat_comms'), etc.
        """
        cycle = _cycle_with_pulse_checks(
            [
                {
                    "suite_id": "post_dev_check",
                    "boundary_id": "post_dev",
                    "after_task_types": ["development"],
                    "binding_mode": "milestone",
                    "checks": [{"check_type": "file_exists", "target": "output.md"}],
                }
            ]
        )
        executor, obs = self._make_executor_with_obs(
            mock_registry,
            mock_vault,
            mock_queue,
            mock_squad_profile,
            cycle,
        )

        from squadops.cycles.pulse_models import PulseVerificationRecord

        call_count = {"n": 0}

        def pv_side(*, suites, **kwargs):
            call_count["n"] += 1
            outcome = SuiteOutcome.FAIL if call_count["n"] == 1 else SuiteOutcome.PASS
            return [
                PulseVerificationRecord(
                    suite_id="post_dev_check",
                    boundary_id="post_dev",
                    cadence_interval_id=kwargs.get("cadence_interval_id", 1),
                    run_id=kwargs.get("run_id", "run_001"),
                    suite_outcome=outcome,
                )
            ]

        with (
            patch(
                "squadops.execution.dispatched_flow_executor.asyncio.sleep", new_callable=AsyncMock
            ),
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=pv_side,
            ),
        ):
            await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

        # Collect all queue names that publish was called with
        published_queues = [call.args[0] for call in mock_queue.publish.call_args_list]

        # Repair tasks should go to agent-name queues, NOT role queues
        assert "lead_comms" not in published_queues, "Should use 'max_comms' not 'lead_comms'"
        assert "strat_comms" not in published_queues, "Should use 'nat_comms' not 'strat_comms'"
        assert "dev_comms" not in published_queues, "Should use 'neo_comms' not 'dev_comms'"

        # Agent-name queues should be present (repair dispatches to max, nat, neo, data-agent)
        assert "max_comms" in published_queues, "Lead repair task should go to max_comms"
        assert "nat_comms" in published_queues, "Strategy repair task should go to nat_comms"
        assert "neo_comms" in published_queues, "Dev repair task should go to neo_comms"
        assert "data-agent_comms" in published_queues, (
            "Data repair task should go to data-agent_comms"
        )


# ---------------------------------------------------------------------------
# Standalone construction (SIP-0097 §9): the collaborator is instantiable and
# testable without a DispatchedFlowExecutor instance
# ---------------------------------------------------------------------------


class TestPulseBoundaryRunnerStandalone:
    """Drive the pulse path on a directly-constructed PulseBoundaryRunner
    with scripted callables — no executor anywhere."""

    def _make_runner(self, registry=None, bus=None):
        from squadops.execution.pulse_boundary_runner import PulseBoundaryRunner

        registry = registry or AsyncMock()
        bus = bus or MagicMock()

        class _PassthroughDispatcher:
            """Minimal TaskDispatcher stand-in: dispatches always succeed,
            no Prefect task_runs are created (SIP-0097 slice 5 — the runner
            takes the dispatcher itself, not callables)."""

            async def dispatch_task(self, envelope, run_id, **_kwargs):
                return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

            async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
                return None

        async def store_artifact(*_args, **_kwargs):
            raise AssertionError("no artifacts expected in these tests")

        runner = PulseBoundaryRunner(
            cycle_registry=registry,
            event_bus=bus,
            llm_observability=None,
            task_dispatcher=_PassthroughDispatcher(),
            store_artifact=store_artifact,
            failure_recall=NoOpFailurePatternRecall(),
        )
        return runner, registry, bus

    def _envelope(self):
        return TaskEnvelope(
            task_id="task_1",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p",
            project_id="hello_squad",
            task_type="development.implement",
            correlation_id="corr",
            causation_id=None,
            trace_id="t",
            span_id="s",
            inputs={},
            metadata={"role": "dev"},
        )

    async def test_boundary_verification_persists_records_and_ledgers(self, cycle):
        """A passing boundary persists every record via the registry, appends
        one ledger entry with the decision and per-suite outcomes, and emits
        the boundary-reached/suite-evaluated/boundary-decided events."""
        from squadops.cycles.pulse_models import PulseVerificationRecord

        runner, registry, bus = self._make_runner()
        ledger = RunLedger()
        suite = MagicMock(suite_id="suite_a")

        records = [
            PulseVerificationRecord(
                suite_id="suite_a",
                boundary_id="post_dev",
                cadence_interval_id=1,
                run_id="run_001",
                suite_outcome=SuiteOutcome.PASS,
            )
        ]
        with patch(
            "squadops.execution.pulse_boundary_runner.run_pulse_verification",
            return_value=records,
        ):
            decision, out_records = await runner._run_boundary_verification(
                suites=[suite],
                boundary_id="post_dev",
                cadence_interval_id=1,
                run_id="run_001",
                cycle=cycle,
                obs_ctx=None,
                engine=MagicMock(),
                context=MagicMock(),
                ledger=ledger,
            )

        assert decision.value == "pass"
        assert out_records == records
        registry.record_pulse_verification.assert_awaited_once_with("run_001", records[0])
        assert len(ledger.pulse_entries) == 1
        entry = ledger.pulse_entries[0]
        assert entry["boundary_id"] == "post_dev"
        assert entry["decision"] == "pass"
        assert entry["suites"] == [{"suite_id": "suite_a", "outcome": "pass"}]
        emitted = [c.args[0] for c in bus.emit.call_args_list]
        assert emitted == [
            EventType.PULSE_BOUNDARY_REACHED,
            EventType.PULSE_SUITE_EVALUATED,
            EventType.PULSE_BOUNDARY_DECIDED,
        ]

    async def test_exhaustion_raises_execution_error_after_max_repairs(self, cycle):
        """Error path: suites that keep failing exhaust the repair budget —
        PULSE_REPAIR_EXHAUSTED is emitted and the same _ExecutionError the
        run loop converts to FAILED is raised, naming the boundary."""
        from squadops.cycles.pulse_models import PulseVerificationRecord
        from squadops.execution.execution_errors import _ExecutionError

        runner, _registry, bus = self._make_runner()

        def failing_records(*, suites, boundary_id, cadence_interval_id, run_id, **_kw):
            return [
                PulseVerificationRecord(
                    suite_id=s.suite_id,
                    boundary_id=boundary_id,
                    cadence_interval_id=cadence_interval_id,
                    run_id=run_id,
                    suite_outcome=SuiteOutcome.FAIL,
                )
                for s in suites
            ]

        async def fake_run_pv(**kwargs):
            return failing_records(**kwargs)

        suite = MagicMock(suite_id="suite_a")
        with (
            patch(
                "squadops.execution.pulse_boundary_runner.run_pulse_verification",
                side_effect=fake_run_pv,
            ),
            pytest.raises(_ExecutionError, match="VERIFICATION_EXHAUSTED.*boundary_x"),
        ):
            await runner._verify_with_repair(
                suites=[suite],
                boundary_id="boundary_x",
                cadence_interval_id=0,
                run_id="run_001",
                cycle=cycle,
                obs_ctx=None,
                engine=MagicMock(),
                context=MagicMock(),
                envelope=self._envelope(),
                prior_outputs={},
                stored_artifacts=[],
                all_artifact_refs=[],
                max_repair_attempts=1,
                profile=_HARNESS_PROFILE,
                ledger=RunLedger(),
            )

        emitted = [c.args[0] for c in bus.emit.call_args_list]
        assert EventType.PULSE_REPAIR_STARTED in emitted
        assert EventType.PULSE_REPAIR_EXHAUSTED in emitted

    def test_last_task_always_closes_cadence_boundary(self):
        """evaluate_pulse_boundaries: the final plan task closes the boundary
        even when task-count and time budgets are untouched (off-by-one here
        silently drops the run's final cadence evaluation)."""
        from squadops.cycles.pulse_models import CadencePolicy

        runner, _registry, _bus = self._make_runner()
        plan = [MagicMock(), MagicMock(), MagicMock()]
        cadence = CadencePolicy(max_pulse_seconds=9999, max_tasks_per_pulse=100)

        import time as _time

        now = _time.monotonic()
        assert not runner.evaluate_pulse_boundaries(
            task_idx=1, plan=plan, cadence_task_count=1, cadence_start_time=now, cadence=cadence
        )
        assert runner.evaluate_pulse_boundaries(
            task_idx=2, plan=plan, cadence_task_count=1, cadence_start_time=now, cadence=cadence
        )


async def test_the_pulse_repair_chain_runs_on_the_profiles_models_and_its_repair_is_supplied(cycle):
    """#2128 and SIP-0110 §0.9, entered at ``_verify_with_repair`` on a failing boundary. Bugs
    caught: a chain step dispatched without its role's profile model and overrides, so it runs on
    the agent container's instance default (#110's shape); and the chain's repair composed without
    asking for its lessons, or the analysis steps, which author no output, handed them."""
    import dataclasses

    from adapters.memory.cross_cycle import InMemoryCrossCycleMemoryStore
    from adapters.memory.recall import SnapshotRecall
    from squadops.cycles.pulse_models import PulseVerificationRecord
    from squadops.execution.pulse_boundary_runner import PulseBoundaryRunner
    from squadops.memory.lessons import (
        ANY_STACK,
        Applicability,
        Approval,
        PatternRevision,
        UnitKind,
        pattern_id_for,
    )
    from squadops.memory.pinning import pin_unit
    from squadops.memory.recall import LESSONS_INPUT

    where = Applicability(
        "hello_squad", ("development.repair",), ("dev",), (ANY_STACK,), ("qwen3.8",)
    )
    lesson = PatternRevision(
        pattern_id=pattern_id_for("hello_squad", "b", "development.repair"),
        revision=1,
        target_behavior="b",
        text="Repair the suite the boundary named, not its neighbours.",
        applicability=where,
        template_id="lesson.t",
        template_version="1",
        drafter_model="auditor",
        drafter_version="1",
        cited_observations=("correction_round:x",),
        created_at=NOW,
    )
    store = InMemoryCrossCycleMemoryStore()
    await store.record_revision(lesson)
    await store.record_approval(Approval("apr_p", lesson.revision_id, where, "owner", NOW))
    await pin_unit(
        store,
        unit_kind=UnitKind.CYCLE,
        unit_id=cycle.cycle_id,
        project_id="hello_squad",
        pinned_at=NOW + timedelta(hours=1),
        disabled=False,
    )
    models = {
        "data": "qwen2.5:32b",
        "lead": "llama3:70b",
        "strat": "qwen3.6:27b",
        "dev": "qwen3.8:27b",
    }
    profile = dataclasses.replace(
        _HARNESS_PROFILE,
        agents=tuple(
            dataclasses.replace(
                a, model=models.get(a.role, a.model), config_overrides={"temperature": 0.1}
            )
            for a in _HARNESS_PROFILE.agents
        ),
    )
    dispatched: list[TaskEnvelope] = []

    class _Recording:
        async def dispatch_task(self, envelope, run_id, **_kwargs):
            dispatched.append(envelope)
            return TaskResult(task_id=envelope.task_id, status="SUCCEEDED", outputs={})

        async def create_task_run_if_enabled(self, _flow_run_id, _envelope):
            return None

    runner = PulseBoundaryRunner(
        cycle_registry=AsyncMock(),
        event_bus=MagicMock(),
        task_dispatcher=_Recording(),
        store_artifact=AsyncMock(),
        failure_recall=SnapshotRecall(store),
    )

    async def failing(*, suites, boundary_id, cadence_interval_id, run_id, **_kw):
        return [
            PulseVerificationRecord(
                suite_id=s.suite_id,
                boundary_id=boundary_id,
                cadence_interval_id=cadence_interval_id,
                run_id=run_id,
                suite_outcome=SuiteOutcome.FAIL,
            )
            for s in suites
        ]

    with (
        patch(
            "squadops.execution.pulse_boundary_runner.run_pulse_verification", side_effect=failing
        ),
        pytest.raises(Exception, match="VERIFICATION_EXHAUSTED"),
    ):
        await runner._verify_with_repair(
            suites=[MagicMock(suite_id="suite_a")],
            boundary_id="boundary_x",
            cadence_interval_id=0,
            run_id="run_001",
            cycle=cycle,
            obs_ctx=None,
            engine=MagicMock(),
            context=MagicMock(),
            envelope=TaskEnvelope(
                task_id="task_1",
                agent_id="neo",
                cycle_id="cyc_001",
                pulse_id="p",
                project_id="hello_squad",
                task_type="development.develop",
                correlation_id="corr",
                causation_id=None,
                trace_id="t",
                span_id="s",
                inputs={},
                metadata={"role": "dev"},
            ),
            prior_outputs={},
            stored_artifacts=[],
            all_artifact_refs=[],
            max_repair_attempts=1,
            profile=profile,
            ledger=RunLedger(),
        )

    by_role = {e.metadata["role"]: e for e in dispatched}
    assert {r: e.inputs["agent_model"] for r, e in by_role.items()} == models
    assert {str(e.inputs["agent_config_overrides"]) for e in dispatched} == {"{'temperature': 0.1}"}
    assert [x["text"] for x in by_role["dev"].inputs[LESSONS_INPUT]["lessons"]] == [lesson.text]
    assert [r for r, e in by_role.items() if LESSONS_INPUT in e.inputs] == ["dev"]
    [exposure] = await store.list_exposures("run_001")
    assert (exposure.query.task_type, exposure.disposition) == ("development.repair", "supplied")
