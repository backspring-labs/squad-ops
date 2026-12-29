"""
Tests for SIP-0064 run API routes.
"""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles.runs import router
from squadops.cycles.models import (
    Cycle,
    GateAlreadyDecidedError,
    GateDecision,
    Run,
    RunNotFoundError,
    RunStatus,
    RunTerminalError,
    TaskFlowPolicy,
)
from squadops.remote_execution.models import OperationStatus
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.workers import Enqueued
from squadops.runtime import reasons
from squadops.runtime.models import FocusLease
from tests.unit.remote_execution.registry_contract import Clock, owned, request

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

_CYCLE = Cycle(
    cycle_id="cyc_001",
    project_id="hello_squad",
    created_at=NOW,
    created_by="system",
    prd_ref=None,
    squad_profile_id="full",
    squad_profile_snapshot_ref="sha256:abc",
    task_flow_policy=TaskFlowPolicy(mode="sequential"),
    build_strategy="fresh",
)

_RUN = Run(
    run_id="run_001",
    cycle_id="cyc_001",
    run_number=1,
    status="queued",
    initiated_by="api",
    resolved_config_hash="hash123",
)


def _focus_lease(agent_id: str, owner_ref: str) -> FocusLease:
    return FocusLease(
        lease_id=f"lease-{agent_id}",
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


@pytest.fixture
def mock_cycle_registry():
    mock = AsyncMock()
    # #3201: the cycle route reads the latest recorded ending; none recorded here.
    mock.get_cycle_end.return_value = None
    mock.get_cycle_ends.return_value = {}
    mock.get_cycle.return_value = _CYCLE
    mock.list_runs.return_value = [_RUN]
    mock.create_run.side_effect = lambda r: r
    mock.get_run.return_value = _RUN
    mock.cancel_run.return_value = None
    return mock


@pytest.fixture
def mock_artifact_vault():
    mock = AsyncMock()
    mock.list_artifacts.return_value = []
    return mock


@pytest.fixture
def mock_flow_executor():
    return AsyncMock()


@pytest.fixture
def client(mock_cycle_registry, mock_artifact_vault, mock_flow_executor, monkeypatch):
    app = FastAPI()
    app.include_router(router)
    register_domain_error_handlers(app)  # as the runtime does (#576)

    app.state.cycle_registry = mock_cycle_registry
    app.state.artifact_vault = mock_artifact_vault
    app.state.flow_executor = mock_flow_executor
    return TestClient(app)


class TestCreateRun:
    def test_creates_retry_run(self, client):
        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs")
        assert resp.status_code == 201
        body = resp.json()
        assert body["run_number"] == 2
        assert body["initiated_by"] == "retry"
        assert body["status"] == "queued"

    def test_retry_run_is_dispatched_for_execution(self, client, mock_flow_executor):
        """#133: a retry must actually run — the route enqueues execute_cycle for
        the new run (not just create a queued record that never executes).
        TestClient runs background tasks after the response."""
        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs")
        assert resp.status_code == 201
        new_run_id = resp.json()["run_id"]

        mock_flow_executor.execute_cycle.assert_awaited_once_with("cyc_001", new_run_id, "full")


class TestListRuns:
    def test_returns_list(self, client):
        resp = client.get("/api/v1/projects/hello_squad/cycles/cyc_001/runs")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["run_id"] == "run_001"


class TestGetRun:
    def test_returns_run(self, client):
        resp = client.get("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001")
        assert resp.status_code == 200
        assert resp.json()["run_id"] == "run_001"

    @pytest.mark.parametrize(
        ("status", "decided", "state"),
        [("completed", False, "pending"), ("completed", True, "decided"), ("running", False, None)],
        ids=["waiting-at-the-gate", "decided", "framing-still-running"],
    )
    def test_a_runs_gates_are_served_for_the_gate_card(
        self, client, mock_cycle_registry, mock_artifact_vault, status, decided, state
    ):
        """#3621, entered at the run route. The console's gate card reads a run's ``gates``,
        which the API never served, so no card rendered. Bugs caught: a framing run waiting at the
        plan gate with no pending gate to decide; a decided gate shown as still pending; a gate
        offered while its workload still runs; the plan gate's review packet and its operator
        warnings (#950) not named, or another run's packet named."""
        import dataclasses

        from squadops.cycles.models import ArtifactRef, GateDecision

        mock_cycle_registry.get_cycle.return_value = dataclasses.replace(
            _CYCLE,
            applied_defaults={
                "workload_sequence": [
                    {"type": "framing", "gate": "progress_plan_review"},
                    {"type": "implementation"},
                ]
            },
        )
        decisions = (
            (GateDecision("progress_plan_review", "approved", "human:owner", NOW),)
            if decided
            else ()
        )
        mock_cycle_registry.get_run.return_value = dataclasses.replace(
            _RUN, status=status, workload_type="framing", gate_decisions=decisions
        )

        def packet(artifact_id: str, run_id: str, warnings: list[str]) -> ArtifactRef:
            return ArtifactRef(
                artifact_id=artifact_id, project_id="hello_squad",
                artifact_type="plan_review_packet", filename="plan_review_packet.md",
                content_hash="h", size_bytes=1, media_type="text/markdown", created_at=NOW,
                cycle_id="cyc_001",
                metadata={"run_id": run_id, "gate_name": "progress_plan_review",
                          "operator_warnings": warnings},
            )  # fmt: skip

        mock_artifact_vault.list_artifacts.return_value = [
            packet("art_other", "run_000", []),
            packet("art_pkt", "run_001", ["Every role's proposal failed"]),
        ]

        resp = client.get("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001")

        assert resp.status_code == 200
        gates = resp.json()["gates"]
        if state is None:
            assert gates == []
            return
        [gate] = gates
        assert (gate["gate_name"], gate["state"], gate["review_packet"]) == (
            "progress_plan_review",
            state,
            "art_pkt",
        )
        assert gate["operator_warnings"] == ["Every role's proposal failed"]
        assert gate["decision"] == ("approved" if decided else None)
        mock_artifact_vault.list_artifacts.assert_awaited_with(
            cycle_id="cyc_001", artifact_type="plan_review_packet"
        )

    def test_not_found(self, client, mock_cycle_registry):
        mock_cycle_registry.get_run.side_effect = RunNotFoundError("Not found")
        resp = client.get("/api/v1/projects/hello_squad/cycles/cyc_001/runs/nonexistent")
        assert resp.status_code == 404


class TestCancelRun:
    def test_cancel_success(self, client):
        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")
        assert resp.status_code == 200
        assert resp.json()["status"] == "cancelled"

    def test_cancel_stops_the_cycles_remote_operations_and_leaves_the_cycle_open(self, client):
        """SIP-0117 R5.30 (#3236), entered at the run's cancel route. Bug caught: a cancelled
        run's play left with the worker. And the opposite: the run's cancel shutting its cycle
        to the plays of the run that follows it."""
        registry = WorkerRegistry(MemoryWorkerRegistryStore(), clock=Clock())
        client.app.state.worker_registry = registry
        mine = asyncio.run(owned(registry, "cyc_001"))

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        stopped = asyncio.run(registry.operation(mine.operation_id))
        next_runs = asyncio.run(
            registry.enqueue(
                request(), {"cycle_id": "cyc_001"}, max_attempts=1, only_with_worker=False
            )
        )
        assert (resp.status_code, resp.json()["remote_operations_cancelled"]) == (200, 1)
        assert (stopped.result.status, stopped.result.reason) == (
            OperationStatus.NOT_EXECUTED,
            "cancelled before a worker claimed it: run run_001 of cycle cyc_001 was cancelled",
        )
        assert isinstance(next_runs, Enqueued)

    def test_a_run_that_ended_is_not_cancelled_and_nothing_is_torn_down(self, client):
        """#3767, over a registry that holds the rule. Bug caught: a cancel of a completed run
        accepted, which rewrites how the run ended and ends the work of the cycle's next one."""
        registry = client.app.state.cycle_registry = MemoryCycleRegistry()
        client.app.state.workflow_tracker = tracker = AsyncMock()

        async def completed():
            await registry.create_cycle(_CYCLE)
            await registry.create_run(_RUN)
            await registry.update_run_status("run_001", RunStatus.RUNNING)
            await registry.update_run_status("run_001", RunStatus.COMPLETED)

        asyncio.run(completed())

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert (resp.status_code, resp.json()["detail"]["error"]["message"]) == (
            409,
            "Cannot transition Run from 'completed' to 'cancelled'",
        )
        assert asyncio.run(registry.get_run("run_001")).status == RunStatus.COMPLETED
        assert tracker.mock_calls == []

    def test_a_persons_cancel_says_that_no_successor_is_owed(self, client):
        """#3875, entered at the run's cancel route. Bug caught: the route cancels without saying
        why, so the startup sweep reads a person's cancel as a re-roll that died and prints the
        command that starts the run again."""
        registry = client.app.state.cycle_registry = MemoryCycleRegistry()

        async def running():
            await registry.create_cycle(_CYCLE)
            await registry.create_run(_RUN)
            await registry.update_run_status("run_001", RunStatus.RUNNING)

        asyncio.run(running())

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        run = asyncio.run(registry.get_run("run_001"))
        assert (run.status, run.failure_reason) == ("cancelled", "cancelled_without_successor")

    def test_cancel_propagates_to_prefect(self, client, monkeypatch):
        """#77: cancelling a single run transitions its still-running Prefect
        flow run to CANCELLED."""

        fake_tracker = AsyncMock()
        fake_tracker.find_active_flow_run_ids.return_value = ["flowrun-abc"]
        client.app.state.workflow_tracker = fake_tracker

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["prefect_flow_runs_cancelled"] == 1
        fake_tracker.find_active_flow_run_ids.assert_awaited_once_with(
            ["hello_squad/cyc_001/run_001"]
        )
        fake_tracker.set_flow_run_state.assert_awaited_once_with("flowrun-abc", RunStatus.CANCELLED)

    def test_cancel_releases_the_runs_focus_leases(self, client, monkeypatch):
        """#529: cancellation bypasses the executor's finalize path, so without
        this sweep the run's cycle leases stay held and the next cycle recruiting
        any of those agents deadlocks on focus_lease_conflict."""

        held = _focus_lease("data", "run_001")
        lease_port = AsyncMock()
        lease_port.list_active_leases.return_value = (held,)
        lease_port.get_current_lease.return_value = None  # the transition cleared it
        coordinator = AsyncMock()
        client.app.state.focus_lease_port = lease_port
        client.app.state.runtime_coordinator = coordinator

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["focus_leases_released"] == 1
        # Scoped to the cancelled run's own leases, and the agent goes back to
        # ambient — releasing the lease alone would leave it pinned in `cycle`.
        lease_port.list_active_leases.assert_awaited_once_with(owner_ref="run_001")
        agent_id, target_mode = coordinator.request_transition.await_args.args[:2]
        assert (agent_id, target_mode) == ("data", "ambient")

    def test_cancel_survives_a_lease_sweep_failure(self, client, monkeypatch):
        """Registry cancellation is the source of truth (the #77 contract): a
        lease-release failure must not turn a cancel into a 500."""

        lease_port = AsyncMock()
        lease_port.list_active_leases.side_effect = RuntimeError("db down")
        client.app.state.focus_lease_port = lease_port
        client.app.state.runtime_coordinator = AsyncMock()

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["status"] == "cancelled"
        assert resp.json()["focus_leases_released"] == 0

    def test_cancel_without_lease_wiring_still_succeeds(self, client, monkeypatch):
        """A pool-less deployment has no leases to release; cancel must not 500."""

        client.app.state.focus_lease_port = None
        client.app.state.runtime_coordinator = None

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["focus_leases_released"] == 0

    def test_cancel_ends_the_cycles_open_activities(self, client, monkeypatch):
        """#561: cancel bypasses `RunCompletion.finalize`, so each recruited
        agent kept an active row that trips the one-active-per-agent index on
        every later dispatch — silently ending that agent's activity tracking."""

        open_row = SimpleNamespace(
            runtime_activity_id="act-1",
            agent_id="neo",
            cycle_id="cyc_001",
            activity_type="development.develop",
        )
        activity_port = AsyncMock()
        activity_port.list_active_activities.return_value = (open_row,)
        activity_port.abort_activity.return_value = open_row
        client.app.state.activity_port = activity_port

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["activities_ended"] == 1
        activity_port.list_active_activities.assert_awaited_once_with(cycle_id="cyc_001")
        activity_port.abort_activity.assert_awaited_once_with(
            "act-1", reasons.ACTIVITY_STRANDED_AT_CANCEL
        )

    def test_cancel_survives_an_activity_teardown_failure(self, client, monkeypatch):

        activity_port = AsyncMock()
        activity_port.list_active_activities.side_effect = RuntimeError("db down")
        client.app.state.activity_port = activity_port

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["status"] == "cancelled"
        assert resp.json()["activities_ended"] == 0


class TestGateDecision:
    def test_approve_gate(self, client, mock_cycle_registry):
        updated_run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="paused",
            initiated_by="api",
            resolved_config_hash="hash123",
            gate_decisions=(
                GateDecision(
                    gate_name="qa_review",
                    decision="approved",
                    decided_by="system",
                    decided_at=NOW,
                ),
            ),
        )
        mock_cycle_registry.record_gate_decision.return_value = updated_run

        resp = client.post(
            "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/gates/qa_review",
            json={"decision": "approved"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["gate_decisions"]) == 1
        assert body["gate_decisions"][0]["decision"] == "approved"

    def test_double_approve_idempotent(self, client, mock_cycle_registry):
        updated_run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="paused",
            initiated_by="api",
            resolved_config_hash="hash123",
            gate_decisions=(
                GateDecision(
                    gate_name="qa_review",
                    decision="approved",
                    decided_by="system",
                    decided_at=NOW,
                ),
            ),
        )
        mock_cycle_registry.record_gate_decision.return_value = updated_run

        resp = client.post(
            "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/gates/qa_review",
            json={"decision": "approved"},
        )
        assert resp.status_code == 200

    def test_conflicting_decision(self, client, mock_cycle_registry):
        mock_cycle_registry.record_gate_decision.side_effect = GateAlreadyDecidedError(
            "Already decided"
        )
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/gates/qa_review",
            json={"decision": "rejected"},
        )
        assert resp.status_code == 409
        assert resp.json()["detail"]["error"]["code"] == "GATE_ALREADY_DECIDED"

    def test_terminal_run(self, client, mock_cycle_registry):
        mock_cycle_registry.record_gate_decision.side_effect = RunTerminalError("Terminal")
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/gates/qa_review",
            json={"decision": "approved"},
        )
        assert resp.status_code == 409
        assert resp.json()["detail"]["error"]["code"] == "RUN_TERMINAL"

    def test_approve_promotes_working_artifacts(
        self, client, mock_cycle_registry, mock_artifact_vault
    ):
        """SIP-0086: approved gate promotes all working artifacts for the run."""
        from squadops.cycles.models import ArtifactRef

        working_doc = ArtifactRef(
            artifact_id="art_doc",
            project_id="hello_squad",
            artifact_type="document",
            filename="plan.md",
            content_hash="h1",
            size_bytes=10,
            media_type="text/markdown",
            created_at=NOW,
            cycle_id="cyc_001",
            run_id="run_001",
            promotion_status="working",
        )
        working_manifest = ArtifactRef(
            artifact_id="art_manifest",
            project_id="hello_squad",
            artifact_type="control_implementation_plan",
            filename="implementation_plan.yaml",
            content_hash="h2",
            size_bytes=20,
            media_type="text/yaml",
            created_at=NOW,
            cycle_id="cyc_001",
            run_id="run_001",
            promotion_status="working",
        )
        already = ArtifactRef(
            artifact_id="art_already",
            project_id="hello_squad",
            artifact_type="document",
            filename="x.md",
            content_hash="h3",
            size_bytes=5,
            media_type="text/markdown",
            created_at=NOW,
            cycle_id="cyc_001",
            run_id="run_001",
            promotion_status="promoted",
        )
        mock_artifact_vault.list_artifacts.return_value = [
            working_doc,
            working_manifest,
            already,
        ]
        updated_run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="paused",
            initiated_by="api",
            resolved_config_hash="hash123",
            gate_decisions=(
                GateDecision(
                    gate_name="progress_plan_review",
                    decision="approved",
                    decided_by="system",
                    decided_at=NOW,
                ),
            ),
        )
        mock_cycle_registry.record_gate_decision.return_value = updated_run

        resp = client.post(
            "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/gates/progress_plan_review",
            json={"decision": "approved"},
        )

        assert resp.status_code == 200
        promoted_ids = [
            call.args[0] for call in mock_artifact_vault.promote_artifact.await_args_list
        ]
        assert promoted_ids == ["art_doc", "art_manifest"]

    def test_reject_does_not_promote(self, client, mock_cycle_registry, mock_artifact_vault):
        """Only approved decisions trigger promotion."""
        updated_run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="paused",
            initiated_by="api",
            resolved_config_hash="hash123",
            gate_decisions=(
                GateDecision(
                    gate_name="progress_plan_review",
                    decision="rejected",
                    decided_by="system",
                    decided_at=NOW,
                ),
            ),
        )
        mock_cycle_registry.record_gate_decision.return_value = updated_run

        resp = client.post(
            "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/gates/progress_plan_review",
            json={"decision": "rejected"},
        )

        assert resp.status_code == 200
        mock_artifact_vault.promote_artifact.assert_not_awaited()


class TestACancelReachesTheAgentsHoldingTheRunsTasks:
    """#1648 (1.8.2 item 10): cancel stopped the flow run, the leases and the activity rows, and
    the agent that had consumed the run's task ran it to completion on the GPU anyway."""

    def test_the_agents_are_told_before_the_rows_that_name_them_are_cleared(
        self, client, monkeypatch
    ):
        """Wiring, entered at the cancel route. Bug this catches: the notice sent after the
        activities are ended and the leases released, when nothing names the agents any more,
        so nobody is told."""
        import json

        events: list[str] = []
        open_row = SimpleNamespace(runtime_activity_id="act-1", agent_id="neo", cycle_id="cyc_001")
        activity_port = AsyncMock()
        activity_port.list_active_activities.side_effect = lambda **_: (
            [] if "abort" in events else [open_row]
        )
        activity_port.abort_activity.side_effect = lambda *a: events.append("abort") or open_row
        lease_port = AsyncMock()
        lease_port.list_active_leases.side_effect = lambda **_: (
            [] if "release" in events else [_focus_lease("data", "run_001")]
        )
        queue = AsyncMock()
        queue.publish.side_effect = lambda name, body: events.append(f"publish:{name}")
        coordinator = AsyncMock()
        client.app.state.activity_port = activity_port
        client.app.state.focus_lease_port = lease_port
        client.app.state.runtime_coordinator = coordinator
        client.app.state.cancel_queue_port = queue
        monkeypatch.setattr(
            "squadops.runtime.focus_reaper._return_to_ambient",
            AsyncMock(side_effect=lambda *a: events.append("release") or True),
        )

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["agents_notified"] == 2
        assert events[:2] == ["publish:data_control", "publish:neo_control"]
        assert json.loads(queue.publish.await_args_list[0].args[1]) == {
            "action": "comms.run_cancelled",
            "payload": {"cycle_id": "cyc_001", "run_ids": ["run_001"]},
        }

    @pytest.mark.parametrize("fault", ["refused", "RabbitMQ is away"])
    async def test_a_notice_that_fails_or_waits_never_holds_the_cancel_up(
        self, client, monkeypatch, fault
    ):
        """Bugs caught: a cancel that fails with its notice; one that keeps a person waiting while
        a send waits for RabbitMQ to come back (#3788), or that waits for each agent in turn; and a
        late notice that is cut off, so the agent works on."""
        monkeypatch.setattr("squadops.api.routes.cycles.cancellation._NOTICES_WITHIN", 0.05)
        back, asked, asked_together, sent = asyncio.Event(), [], [], []
        activity_port = AsyncMock()
        activity_port.list_active_activities.return_value = [
            SimpleNamespace(runtime_activity_id="a", agent_id="neo", cycle_id="cyc_001"),
            SimpleNamespace(runtime_activity_id="b", agent_id="eve", cycle_id="cyc_001"),
        ]
        activity_port.abort_activity.return_value = None

        async def _publish(name, body):
            asked.append(name)
            await asyncio.sleep(0.01)
            asked_together.append(len(asked))
            if name == "eve_control" and fault == "refused":
                raise RuntimeError("broker down")
            if name == "eve_control":
                await back.wait()
            sent.append(name)

        queue = AsyncMock()
        queue.publish.side_effect = _publish
        client.app.state.activity_port = activity_port
        client.app.state.cancel_queue_port = queue

        runtime = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=runtime, base_url="http://runtime") as person:
            # The faulted send never ends by itself, so any bound finds the bug. This one outlasts a
            # runner that stands still for some seconds.
            resp = await asyncio.wait_for(
                person.post("/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/cancel"), 60
            )
        back.set()
        await asyncio.sleep(0.01)

        assert resp.status_code == 200
        assert resp.json()["status"] == "cancelled"
        assert resp.json()["agents_notified"] == 1
        assert asked_together == [2, 2]
        assert sent == ["neo_control"] + ["eve_control"] * (fault != "refused")
