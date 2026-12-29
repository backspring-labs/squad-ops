"""
Tests for SIP-0064 cycle API routes.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from adapters.cycles.memory_deploy_registry import MemoryDeployRegistry
from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles.cycles import router
from squadops.cycles.deploy_record import DeployRecord, ModelWeights, ServiceImage
from squadops.cycles.models import (
    AgentProfileEntry,
    Cycle,
    CycleNotFoundError,
    ProjectNotFoundError,
    Run,
    RunStatus,
    SquadProfile,
    TaskFlowPolicy,
)
from squadops.remote_execution.models import OperationStatus
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.workers import OperationState, OwnerCancelled
from tests.unit.campaigns.builders import QuietBox
from tests.unit.remote_execution.registry_contract import Clock, owned, request

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def mock_project_registry():
    from squadops.cycles.models import Project

    mock = AsyncMock()
    mock.get_project.return_value = Project(
        project_id="hello_squad",
        name="Hello Squad",
        description="Test",
        created_at=NOW,
    )
    return mock


@pytest.fixture
def mock_cycle_registry():
    mock = AsyncMock()
    # #3201: the cycle route reads the latest recorded ending; none recorded here.
    mock.get_cycle_end.return_value = None
    mock.get_cycle_ends.return_value = {}
    mock.create_cycle.side_effect = lambda c: c
    mock.create_run.side_effect = lambda r: r
    mock.list_cycles.return_value = []
    mock.list_runs.return_value = []
    mock.list_runs_for_cycles.side_effect = lambda ids, **_: {i: [] for i in ids}
    return mock


def _full_plan_profile():
    """A squad carrying every role the default (plan) workload requires (SIP-0095),
    so the create-time preflight passes. Models are unverifiable in these tests (no
    LLM port wired → warn-and-allow), so only roles gate here."""
    roles = [("max", "lead"), ("nat", "strat"), ("neo", "dev"), ("eve", "qa"), ("data", "data")]
    return SquadProfile(
        profile_id="full",
        name="Full Squad",
        description="All agents",
        version=1,
        agents=tuple(
            AgentProfileEntry(
                agent_id=aid, role=role, model="gpt-4", enabled=True, serves_roles=(role,)
            )
            for aid, role in roles
        ),
        created_at=NOW,
    )


@pytest.fixture
def mock_squad_profile():
    mock = AsyncMock()
    mock.resolve_snapshot.return_value = (_full_plan_profile(), "sha256:abc123")
    return mock


@pytest.fixture
def mock_flow_executor():
    mock = AsyncMock()
    return mock


@pytest.fixture
def client(
    mock_project_registry,
    mock_cycle_registry,
    mock_squad_profile,
    mock_flow_executor,
    monkeypatch,
):
    app = FastAPI()
    app.include_router(router)
    register_domain_error_handlers(app)  # as the runtime does (#576)

    app.state.project_registry = mock_project_registry
    app.state.cycle_registry = mock_cycle_registry
    app.state.deploy_registry = MemoryDeployRegistry()  # #1720: no deploy recorded yet
    app.state.squad_profile = mock_squad_profile
    app.state.flow_executor = mock_flow_executor
    app.state.box_reader = QuietBox()  # SIP-0109 §9.3: every create reads the box
    # #1568: the create-time sandbox preflight reads the provider from the process env, and
    # the provider is required; compose sets it on the runtime API.
    monkeypatch.setenv("SQUADOPS__SANDBOX__PROVIDER", "noop")
    return TestClient(app)


class TestCreateCycle:
    def test_creates_cycle_and_run(self, client):
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={
                "squad_profile_id": "full",
                "task_flow_policy": {"mode": "sequential"},
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["project_id"] == "hello_squad"
        assert body["run_number"] == 1
        assert body["status"] == "queued"
        assert body["squad_profile_id"] == "full"
        assert "cycle_id" in body
        assert "run_id" in body

    def test_create_cycle_prd_ref_none(self, client):
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={
                "prd_ref": None,
                "squad_profile_id": "full",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["prd_ref"] is None

    def test_create_cycle_unknown_project(self, client, mock_project_registry):
        mock_project_registry.get_project.side_effect = ProjectNotFoundError("Not found")
        resp = client.post(
            "/api/v1/projects/unknown/cycles",
            json={"squad_profile_id": "full"},
        )
        assert resp.status_code == 404

    def test_workload_type_from_workload_sequence(self, client, mock_cycle_registry):
        """When applied_defaults has workload_sequence, run gets workload_type from first entry."""
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={
                "squad_profile_id": "full",
                "applied_defaults": {
                    "workload_sequence": [
                        {"type": "framing", "gate": "progress_plan_review"},
                        {"type": "implementation", "gate": None},
                    ],
                },
            },
        )
        assert resp.status_code == 201
        run = mock_cycle_registry.create_run.call_args[0][0]
        assert run.workload_type == "framing"

    def test_workload_type_none_without_workload_sequence(self, client, mock_cycle_registry):
        """Without workload_sequence, run.workload_type stays None (legacy path)."""
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={"squad_profile_id": "full"},
        )
        assert resp.status_code == 201
        run = mock_cycle_registry.create_run.call_args[0][0]
        assert run.workload_type is None

    def test_create_cycle_extra_fields_rejected(self, client):
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={
                "squad_profile_id": "full",
                "bogus_field": "bad",
            },
        )
        assert resp.status_code == 422


class TestCreateCycleCodeLineage:
    """#80: which code created a cycle, stamped at the create route and read back.

    Enters at ``POST /api/v1/projects/{project}/cycles``, the route ``squadops cycles create``
    calls, and asserts what reaches the registry. Bug caught: the fields existing on the
    model and in the table while the route never sets them, so every record reads unknown and
    the scorecard's benchmark registry has no code lineage to slice by."""

    def _create(self, client) -> None:
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={"squad_profile_id": "full", "request_profile": "selftest"},
        )
        assert resp.status_code == 201, resp.text

    def test_the_route_stamps_the_version_and_the_image_commit(
        self, client, mock_cycle_registry, monkeypatch
    ):
        import squadops

        monkeypatch.setenv("SQUADOPS_GIT_SHA", "072672ef")
        self._create(client)

        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        assert cycle.framework_version == squadops.__version__
        assert cycle.framework_git_sha == "072672ef"
        assert cycle.request_profile == "selftest"

    @pytest.mark.parametrize("image_value", [None, "unknown"], ids=["unset", "build-default"])
    def test_an_image_without_a_commit_records_none(
        self, client, mock_cycle_registry, monkeypatch, image_value
    ):
        if image_value is None:
            monkeypatch.delenv("SQUADOPS_GIT_SHA", raising=False)
        else:
            monkeypatch.setenv("SQUADOPS_GIT_SHA", image_value)
        self._create(client)

        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        assert cycle.framework_git_sha is None

    def test_the_detail_response_carries_the_lineage(self, client, mock_cycle_registry):
        """``request_profile`` was stored since migration 007 and never returned, so no
        reader of the API could see which profile a cycle ran."""
        mock_cycle_registry.get_cycle.return_value = Cycle(
            cycle_id="cyc_001",
            project_id="hello_squad",
            created_at=NOW,
            created_by="system",
            prd_ref=None,
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            request_profile="selftest",
            framework_version="1.7.5",
            framework_git_sha="072672ef-dirty",
        )
        mock_cycle_registry.list_runs.return_value = []

        body = client.get("/api/v1/projects/hello_squad/cycles/cyc_001").json()

        assert (body["request_profile"], body["framework_version"], body["framework_git_sha"]) == (
            "selftest",
            "1.7.5",
            "072672ef-dirty",
        )


class TestCycleReadsItsRecordedEnding:
    """#3201, entered at the cycle routes the CLI's ``cycles show`` and ``cycles list`` read."""

    @staticmethod
    def _ended_at_gate():
        from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd

        cycle = Cycle(
            cycle_id="cyc_001",
            project_id="hello_squad",
            created_at=NOW,
            created_by="campaign",
            prd_ref=None,
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={
                "workload_sequence": [
                    {"type": "proposal", "gate": "progress_increment_ruling"},
                    {"type": "framing", "gate": "progress_plan_review"},
                    {"type": "implementation"},
                ]
            },
        )
        runs = [
            Run(
                run_id=f"run_{n}",
                cycle_id="cyc_001",
                run_number=n,
                status=status,
                initiated_by="campaign",
                resolved_config_hash="h",
                workload_type="proposal",
            )
            for n, status in ((1, "cancelled"), (2, "cancelled"), (3, "completed"))
        ]
        end = RecordedEnd("cyc_001", "run_3", CycleStopReason.REVISION_UNAVAILABLE)
        return cycle, runs, end

    def test_the_detail_route_reads_a_cycle_ended_at_the_gate_as_ended(
        self, client, mock_cycle_registry
    ):
        """Bug caught: rehearsal 3's cycle read ``active`` here for 40 minutes after the
        Campaign ended it, because its later workloads were still pending."""
        cycle, runs, end = self._ended_at_gate()
        mock_cycle_registry.get_cycle.return_value = cycle
        mock_cycle_registry.list_runs.return_value = runs
        mock_cycle_registry.get_cycle_end.return_value = end

        body = client.get("/api/v1/projects/hello_squad/cycles/cyc_001").json()

        assert (body["status"], body["recorded_ending"], body["status_conflict"]) == (
            "failed",
            "revision_unavailable",
            None,
        )

    def test_the_list_route_reads_the_same_ending_from_one_batch_read(
        self, client, mock_cycle_registry
    ):
        """Bug caught: the list and the detail disagreeing on one cycle, or the list reading
        its endings with a query per cycle (#1976's cost)."""
        cycle, runs, end = self._ended_at_gate()
        mock_cycle_registry.list_cycles.return_value = [cycle]
        mock_cycle_registry.list_runs_for_cycles.side_effect = None
        mock_cycle_registry.list_runs_for_cycles.return_value = {"cyc_001": runs}
        mock_cycle_registry.get_cycle_ends.return_value = {"cyc_001": end}

        [body] = client.get("/api/v1/projects/hello_squad/cycles").json()

        assert (body["status"], body["recorded_ending"]) == ("failed", "revision_unavailable")
        mock_cycle_registry.get_cycle_ends.assert_awaited_once_with(["cyc_001"])
        mock_cycle_registry.get_cycle_end.assert_not_awaited()


class TestCreateCycleDeployLineage:
    """#1720: the deploy a cycle was created on, referenced at the create route.

    Enters at ``POST /api/v1/projects/{project}/cycles`` with the deploy registry holding what the
    deploy step wrote, and asserts what reaches the cycle registry and what the detail returns.
    Bug caught: the record written at every deploy while the route never references it, so a
    cycle still names only the runtime's commit — deploy A′'s case, where the agents ran another
    commit's images."""

    @staticmethod
    def _record(deploy_id: str, hours: int, neo_revision: str | None) -> DeployRecord:
        return DeployRecord(
            deploy_id=deploy_id,
            recorded_at=NOW + timedelta(hours=hours),
            recorded_by="rebuild_and_deploy.sh all",
            source_revision="7acc2bc1",
            services=(
                ServiceImage("neo", "sha256:neo", neo_revision),
                ServiceImage("runtime-api", "sha256:api", "7acc2bc1"),
            ),
            models=(ModelWeights("qwen3.8:27b", "22130167c4c2"),),
        )

    async def test_the_cycle_references_the_latest_deploy(self, client, mock_cycle_registry):
        deploys = client.app.state.deploy_registry
        await deploys.record(self._record("dep_earlier", 0, "ccc9475d"))
        await deploys.record(self._record("dep_latest", 2, "7acc2bc1"))

        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={"squad_profile_id": "full", "request_profile": "selftest"},
        )

        assert resp.status_code == 201, resp.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        assert cycle.deploy_id == "dep_latest"
        record = await deploys.get(cycle.deploy_id)
        assert record.service("neo").revision == "7acc2bc1"

    def test_with_no_deploy_recorded_the_cycle_says_unknown(self, client, mock_cycle_registry):
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={"squad_profile_id": "full", "request_profile": "selftest"},
        )

        assert resp.status_code == 201, resp.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        assert cycle.deploy_id is None

    def test_the_detail_response_carries_the_deploy(self, client, mock_cycle_registry):
        mock_cycle_registry.get_cycle.return_value = Cycle(
            cycle_id="cyc_001",
            project_id="hello_squad",
            created_at=NOW,
            created_by="system",
            prd_ref=None,
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            deploy_id="dep_latest",
        )
        mock_cycle_registry.list_runs.return_value = []

        body = client.get("/api/v1/projects/hello_squad/cycles/cyc_001").json()

        assert body["deploy_id"] == "dep_latest"


class TestListCycles:
    def test_returns_list(self, client):
        resp = client.get("/api/v1/projects/hello_squad/cycles")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_filter_by_status(self, client):
        resp = client.get("/api/v1/projects/hello_squad/cycles?status=completed")
        assert resp.status_code == 200

    def test_a_pages_runs_are_read_together_and_each_cycle_carries_its_own(
        self, client, mock_cycle_registry
    ):
        """#1976. Bug caught: the list read each cycle's runs with its own query, so a page of
        500 cycles cost 501 queries; and a batched read must not hand one cycle another's runs."""
        cycles = [
            Cycle(
                cycle_id=cycle_id,
                project_id="hello_squad",
                created_at=NOW,
                created_by="system",
                prd_ref=None,
                squad_profile_id="full",
                squad_profile_snapshot_ref="sha256:abc",
                task_flow_policy=TaskFlowPolicy(mode="sequential"),
                build_strategy="fresh",
            )
            for cycle_id in ("cyc_new", "cyc_old")
        ]
        run = Run(
            run_id="run_1",
            cycle_id="cyc_new",
            run_number=1,
            status="completed",
            initiated_by="api",
            resolved_config_hash="h",
        )
        mock_cycle_registry.list_cycles.return_value = cycles
        mock_cycle_registry.list_runs_for_cycles.side_effect = None
        mock_cycle_registry.list_runs_for_cycles.return_value = {"cyc_new": [run], "cyc_old": []}

        resp = client.get("/api/v1/projects/hello_squad/cycles")

        assert resp.status_code == 200
        assert [(c["cycle_id"], [r["run_id"] for r in c["runs"]]) for c in resp.json()] == [
            ("cyc_new", ["run_1"]),
            ("cyc_old", []),
        ]
        mock_cycle_registry.list_runs_for_cycles.assert_awaited_once_with(["cyc_new", "cyc_old"])
        mock_cycle_registry.list_runs.assert_not_awaited()


class TestGetCycle:
    def test_returns_cycle(self, client, mock_cycle_registry):
        cycle = Cycle(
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
        mock_cycle_registry.get_cycle.return_value = cycle
        mock_cycle_registry.list_runs.return_value = []

        resp = client.get("/api/v1/projects/hello_squad/cycles/cyc_001")
        assert resp.status_code == 200
        body = resp.json()
        assert body["cycle_id"] == "cyc_001"
        assert body["status"] == "created"

    def test_not_found(self, client, mock_cycle_registry):
        mock_cycle_registry.get_cycle.side_effect = CycleNotFoundError("Not found")
        resp = client.get("/api/v1/projects/hello_squad/cycles/nonexistent")
        assert resp.status_code == 404


class TestCancelCycle:
    def test_cancel_stops_the_cycles_remote_operations_and_shuts_it_to_new_ones(
        self, client, mock_cycle_registry
    ):
        """SIP-0117 R5.30 (#3236), entered at the cycle's cancel route, which a Campaign's abort
        calls too. Bug caught (2026-11-19): the cancel ended the cycle's flag, its flow runs,
        its leases and its activities, and left its play with the worker: it ran to its end,
        and its result was accepted."""
        registry = WorkerRegistry(MemoryWorkerRegistryStore(), clock=Clock())
        client.app.state.worker_registry = registry
        mock_cycle_registry.cancel_cycle.return_value = None
        mine = asyncio.run(owned(registry, "cyc_001"))
        another_cycles = asyncio.run(owned(registry, "cyc_other"))

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        stopped = asyncio.run(registry.operation(mine.operation_id))
        asked_after = asyncio.run(
            registry.enqueue(
                request(), {"cycle_id": "cyc_001"}, max_attempts=1, only_with_worker=False
            )
        )
        assert (resp.status_code, resp.json()["remote_operations_cancelled"]) == (200, 1)
        assert (stopped.state, stopped.result.status, stopped.result.reason) == (
            OperationState.SETTLED,
            OperationStatus.NOT_EXECUTED,
            "cancelled before a worker claimed it: cycle cyc_001 was cancelled",
        )
        assert asyncio.run(registry.operation(another_cycles.operation_id)).state is (
            OperationState.QUEUED
        )
        assert isinstance(asked_after, OwnerCancelled)

    def test_cancel_with_no_worker_registry_reports_none_stopped(self, client, mock_cycle_registry):
        """A deploy that runs no remote execution has no registry. Bug caught: the cancel
        failing, or its other teardown skipped, because there was nothing to ask."""
        mock_cycle_registry.cancel_cycle.return_value = None

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        body = resp.json()
        assert resp.status_code == 200
        assert (
            body["remote_operations_cancelled"],
            body["remote_operations_cancel_failure"],
        ) == (0, None)

    def test_cancel_goes_through_and_says_so_when_its_operations_couldnt_be_asked(
        self, client, mock_cycle_registry
    ):
        """The MacBook lane's review finding on #3256. Bug caught: a registry that can't be
        asked answered as "none were out". The play stays with its worker, runs to its end and
        is taken as any result, which is the 2026-11-19 defect, and the answer hides it."""

        class Unreachable:
            async def cancel_owned(self, *args, **kwargs):
                raise ConnectionError("the pool is closed")

        client.app.state.worker_registry = Unreachable()
        mock_cycle_registry.cancel_cycle.return_value = None

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        body = resp.json()
        assert (resp.status_code, body["status"]) == (200, "cancelled")
        assert body["remote_operations_cancelled"] is None
        assert body["remote_operations_cancel_failure"] == (
            "the worker registry couldn't be asked (ConnectionError): see the log"
        )
        # The rest of the cancel still ran: its flag, and the teardown the answer counts.
        mock_cycle_registry.cancel_cycle.assert_awaited_once_with("cyc_001", by="unattributed")
        assert body["activities_ended"] == 0

    def test_cancel_success(self, client, mock_cycle_registry):
        mock_cycle_registry.cancel_cycle.return_value = None
        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")
        assert resp.status_code == 200
        assert resp.json()["status"] == "cancelled"

    def test_cancel_propagates_to_prefect(self, client, mock_cycle_registry, monkeypatch):
        """#77: cancelling a cycle transitions its still-running Prefect flow
        run(s) to CANCELLED so workers stop executing the orphaned cycle."""
        from squadops.cycles.models import Run

        mock_cycle_registry.cancel_cycle.return_value = None
        mock_cycle_registry.list_runs.return_value = [
            Run(
                run_id="run_001",
                cycle_id="cyc_001",
                run_number=1,
                status="running",
                initiated_by="api",
                resolved_config_hash="x",
            ),
        ]
        fake_tracker = AsyncMock()
        fake_tracker.find_active_flow_run_ids.return_value = ["flowrun-xyz"]
        client.app.state.workflow_tracker = fake_tracker

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["prefect_flow_runs_cancelled"] == 1
        # Found by the reconstructed flow-run name (single-sourced with the executor)
        # and transitioned to CANCELLED.
        fake_tracker.find_active_flow_run_ids.assert_awaited_once_with(
            ["hello_squad/cyc_001/run_001"]
        )
        fake_tracker.set_flow_run_state.assert_awaited_once_with("flowrun-xyz", RunStatus.CANCELLED)

    def test_cancel_survives_prefect_failure(self, client, mock_cycle_registry, monkeypatch):
        """Registry cancellation is the source of truth: if Prefect propagation
        fails, the cycle is still reported cancelled (best-effort, #77)."""
        from squadops.cycles.models import Run

        mock_cycle_registry.cancel_cycle.return_value = None
        mock_cycle_registry.list_runs.return_value = [
            Run(
                run_id="run_001",
                cycle_id="cyc_001",
                run_number=1,
                status="running",
                initiated_by="api",
                resolved_config_hash="x",
            ),
        ]
        fake_tracker = AsyncMock()
        fake_tracker.find_active_flow_run_ids.side_effect = RuntimeError("prefect down")
        client.app.state.workflow_tracker = fake_tracker

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["status"] == "cancelled"
        assert resp.json()["prefect_flow_runs_cancelled"] == 0

    def test_cancel_transitions_the_in_flight_run(self, client, mock_cycle_registry):
        """#529: `cancel_cycle` writes only the cycle's `cancelled` flag, so an
        in-flight run stayed `running` forever — a stale status that also makes
        the run look live to the startup lease reaper."""
        from squadops.cycles.models import Run

        mock_cycle_registry.cancel_cycle.return_value = None
        mock_cycle_registry.list_runs.return_value = [
            Run(
                run_id="run_001",
                cycle_id="cyc_001",
                run_number=1,
                status="running",
                initiated_by="api",
                resolved_config_hash="x",
            ),
            Run(
                run_id="run_000",
                cycle_id="cyc_001",
                run_number=0,
                status="completed",
                initiated_by="api",
                resolved_config_hash="x",
            ),
        ]

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert resp.status_code == 200
        # Only the non-terminal run is transitioned — cancelling a finished run
        # would rewrite what happened (the #522 edge is for the orchestrator).
        mock_cycle_registry.cancel_run.assert_awaited_once_with(
            "run_001"
        )  # no direct-cancel reason

    def test_a_run_that_completes_while_its_cycle_is_cancelled_stays_completed(self, client):
        """#3767, over a registry that holds the rule: the run completes after the route listed
        it. Bug caught: the listed run cancelled anyway, so a completed run reads cancelled."""
        from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry

        registry = client.app.state.cycle_registry = MemoryCycleRegistry()
        client.app.state.workflow_tracker = tracker = AsyncMock()

        async def running():
            await registry.create_cycle(
                Cycle(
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
            )
            await registry.create_run(
                Run("run_001", "cyc_001", 1, "queued", "api", resolved_config_hash="x")
            )
            await registry.update_run_status("run_001", RunStatus.RUNNING)

        async def completes(_names):
            await registry.update_run_status("run_001", RunStatus.COMPLETED)
            return []

        asyncio.run(running())
        tracker.find_active_flow_run_ids.side_effect = completes

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert (resp.status_code, resp.json()["status"]) == (200, "cancelled")
        assert asyncio.run(registry.get_cycle("cyc_001")).cancelled
        assert asyncio.run(registry.get_run("run_001")).status == RunStatus.COMPLETED

    @pytest.mark.parametrize(
        ("statuses", "end", "recorded"),
        [
            (["completed"], None, True),
            (["completed", "paused"], "run_paused", True),
            (["completed"], "run_not_terminal", True),
            (["completed", "running"], None, False),
            (["completed"], "gate_rejected", False),
            ([], None, False),
        ],
        ids=[
            "between workloads",
            "a paused run, its loop ended",
            "an ending that wasn't one",
            "a run still running owes its own",
            "an ending recorded before the cancel stands",
            "never started",
        ],
    )
    def test_a_cycle_cancelled_between_workloads_records_its_ending(
        self, client, mock_cycle_registry, statuses, end, recorded
    ):
        """#3265, entered at the cancel route (a Campaign's abort calls the same path). Bugs
        caught: a cycle cancelled while no run ran left with no ending (17 such cycles on the
        Spark's deploy, 2026-11-26), or one recorded over a running run's own ending or over an
        ending the cycle reached before the cancel (#3201)."""
        from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd
        from squadops.cycles.models import Run

        mock_cycle_registry.list_runs.return_value = [
            Run(
                run_id=f"run_00{n}",
                cycle_id="cyc_001",
                run_number=n,
                status=status,
                initiated_by="api",
                resolved_config_hash="x",
            )
            for n, status in enumerate(statuses)
        ]
        mock_cycle_registry.get_cycle_end.return_value = (
            RecordedEnd("cyc_001", "run_000", CycleStopReason(end)) if end else None
        )

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert resp.status_code == 200
        if not recorded:
            mock_cycle_registry.record_cycle_end.assert_not_awaited()
            return
        (written,), _ = mock_cycle_registry.record_cycle_end.await_args
        last = f"run_00{len(statuses) - 1}"
        assert written == RecordedEnd(
            "cyc_001",
            last,
            CycleStopReason.CYCLE_CANCELLED,
            f"cancelled by unattributed after run {last} ended {statuses[-1]}",
        )

    def test_cancel_releases_leases_across_every_run(
        self, client, mock_cycle_registry, monkeypatch
    ):
        """#373/#529: a lease stranded under an *already-terminal* run blocks
        recruitment just as hard as one under the run being cancelled, so the
        sweep covers the cycle's whole run list."""
        from squadops.cycles.models import Run
        from squadops.runtime.models import FocusLease

        mock_cycle_registry.cancel_cycle.return_value = None
        mock_cycle_registry.list_runs.return_value = [
            Run(
                run_id=rid,
                cycle_id="cyc_001",
                run_number=n,
                status=status,
                initiated_by="api",
                resolved_config_hash="x",
            )
            for n, (rid, status) in enumerate([("run_000", "failed"), ("run_001", "running")])
        ]

        def _lease(agent_id, owner_ref):
            return FocusLease(
                lease_id=f"lease-{agent_id}",
                agent_id=agent_id,
                owner_type="cycle",
                owner_ref=owner_ref,
                acquired_at=datetime(2026, 8, 4, tzinfo=UTC),
                expires_at=None,
                renewal_policy="ttl",
                interruptibility="high",
                recall_policy="graceful",
                released_at=None,
                idempotency_key=f"cycle:{owner_ref}:{agent_id}",
            )

        by_owner = {"run_000": (_lease("nat", "run_000"),), "run_001": (_lease("max", "run_001"),)}
        lease_port = AsyncMock()
        lease_port.list_active_leases.side_effect = lambda *, owner_ref=None, conn=None: by_owner[
            owner_ref
        ]
        lease_port.get_current_lease.return_value = None
        client.app.state.focus_lease_port = lease_port
        client.app.state.runtime_coordinator = AsyncMock()

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["focus_leases_released"] == 2

    def test_cancel_ends_the_cycles_open_activities(self, client, mock_cycle_registry, monkeypatch):
        """#561: cancel bypasses `RunCompletion.finalize`, leaving one active row
        per recruited agent to trip the one-active-per-agent index forever."""
        from squadops.runtime import reasons

        mock_cycle_registry.cancel_cycle.return_value = None
        mock_cycle_registry.list_runs.return_value = []
        rows = tuple(
            SimpleNamespace(
                runtime_activity_id=f"act-{agent}",
                agent_id=agent,
                cycle_id="cyc_001",
                activity_type="development.develop",
            )
            for agent in ("eve", "neo")
        )
        activity_port = AsyncMock()
        activity_port.list_active_activities.return_value = rows
        activity_port.abort_activity.side_effect = list(rows)
        client.app.state.activity_port = activity_port

        resp = client.post("/api/v1/projects/hello_squad/cycles/cyc_001/cancel")

        assert resp.status_code == 200
        assert resp.json()["activities_ended"] == 2
        assert [c.args[1] for c in activity_port.abort_activity.await_args_list] == [
            reasons.ACTIVITY_STRANDED_AT_CANCEL
        ] * 2


class TestCycleRouteScopeEnforcement:
    """#150: with auth enabled, cycle routes enforce cycles:read/write.

    Proves the require_scopes guards are actually wired onto the real routes
    (not merely that require_scopes works in isolation) — a request with an
    insufficient scope is rejected before the handler runs."""

    def _auth_app(self, identity):
        from datetime import timedelta

        from squadops.api.middleware.auth import AuthMiddleware, RequestIDMiddleware
        from squadops.auth.models import TokenClaims

        now = datetime.now(tz=UTC)
        claims = TokenClaims(
            subject=identity.user_id,
            issuer="http://kc/realms/squadops",
            audience="squadops-runtime",
            expires_at=now + timedelta(hours=1),
            issued_at=now,
            roles=identity.roles,
            scopes=identity.scopes,
        )
        auth_port = AsyncMock()
        auth_port.validate_token = AsyncMock(return_value=claims)
        auth_port.resolve_identity = AsyncMock(return_value=identity)

        app = FastAPI()
        app.add_middleware(
            AuthMiddleware, auth_port=auth_port, provider="keycloak", expose_docs=False
        )
        app.add_middleware(RequestIDMiddleware)
        app.include_router(router)
        return app

    def test_write_route_forbidden_without_write_scope(self):
        """A read-only identity hitting a write route (cancel) gets 403."""
        from unittest.mock import patch

        from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
        from squadops.auth.models import Identity, Role, Scope

        identity = Identity(
            user_id="reader",
            display_name="Reader",
            roles=(Role.VIEWER,),
            scopes=(Scope.CYCLES_READ,),
        )
        app = self._auth_app(identity)
        with patch(
            "squadops.api.middleware.auth.get_authz_port", return_value=KeycloakAuthzAdapter()
        ):
            client = TestClient(app)
            resp = client.post(
                "/api/v1/projects/hello_squad/cycles/cyc_001/cancel",
                headers={"Authorization": "Bearer t"},
            )
        assert resp.status_code == 403

    def test_read_route_requires_authentication_when_auth_on(self):
        """Auth enabled but no token → 401 even on a read route."""
        from unittest.mock import patch

        from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
        from squadops.auth.models import Identity, Role, Scope

        identity = Identity(
            user_id="x", display_name="x", roles=(Role.VIEWER,), scopes=(Scope.CYCLES_READ,)
        )
        app = self._auth_app(identity)
        with patch(
            "squadops.api.middleware.auth.get_authz_port", return_value=KeycloakAuthzAdapter()
        ):
            client = TestClient(app)
            resp = client.get("/api/v1/projects/hello_squad/cycles", headers={})
        assert resp.status_code == 401


class TestCreateCyclePreflight:
    """SIP-0095 Phase 3: the create-time preflight fails fast (422) before persist."""

    _REQUEST = {"squad_profile_id": "full", "task_flow_policy": {"mode": "sequential"}}

    def test_full_squad_with_unverifiable_models_is_allowed(self, client):
        """Roles satisfied + LLM backend unreachable (None) → warn-and-allow → 200."""
        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)
        assert resp.status_code == 201

    def test_an_agent_whose_own_llm_lacks_its_model_refuses_the_create_before_persist(
        self, client, mock_cycle_registry
    ):
        """#3261, entered at the create route with the runtime's health checker wired as the
        runtime wires it. Bug caught: the per-agent check written and never asked by creation,
        so an agent left on another engine passes on the runtime's port and fails at its first
        generation."""
        from squadops.cycles.agent_llm import AgentLLMReport

        said = {
            aid: AgentLLMReport(
                "tensorfold", "http://tensorfold:8080", models, None, "3f2a91c", NOW, True
            )
            for aid, models in [
                ("max", ("gpt-4",)), ("nat", ("gpt-4",)), ("neo", ("gpt-4",)),
                ("eve", ("qwen3.6:27b",)), ("data", ("gpt-4",)),
            ]
        }  # fmt: skip

        async def agent_llm(agent_id):
            return said.get(agent_id)

        client.app.state.health_checker = SimpleNamespace(
            agent_llm=agent_llm, agent_remote_execution=AsyncMock(return_value=None)
        )

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)

        assert resp.status_code == 422
        err = resp.json()["detail"]["error"]
        assert err["code"] == "PREFLIGHT_REJECTED"
        assert "gives agent eve model `gpt-4`" in err["message"]
        assert "lists `qwen3.6:27b`" in err["message"]
        mock_cycle_registry.create_cycle.assert_not_called()

    def test_an_unnamed_sandbox_provider_refuses_the_create_before_persist(
        self, client, mock_cycle_registry, monkeypatch
    ):
        """#1568 at the runtime's own seam. Bug caught: a runtime API with no sandbox provider
        treated as dormant — the default the schema no longer has — rather than refusing."""
        monkeypatch.delenv("SQUADOPS__SANDBOX__PROVIDER")

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)

        assert resp.status_code == 422
        err = resp.json()["detail"]["error"]
        assert err["code"] == "PREFLIGHT_REJECTED" and "provider" in err["message"]
        mock_cycle_registry.create_cycle.assert_not_called()

    def test_blocks_when_squad_cannot_satisfy_required_roles(
        self, client, mock_squad_profile, mock_cycle_registry
    ):
        lean = SquadProfile(
            profile_id="lite",
            name="Lean",
            description="",
            version=1,
            agents=(
                AgentProfileEntry(
                    agent_id="max", role="lead", model="gpt-4", enabled=True, serves_roles=("lead",)
                ),
            ),
            created_at=NOW,
        )
        mock_squad_profile.resolve_snapshot.return_value = (lean, "sha256:x")

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)

        assert resp.status_code == 422
        err = resp.json()["detail"]["error"]
        assert err["code"] == "PREFLIGHT_REJECTED"
        assert "role" in err["message"]  # names the missing role
        mock_cycle_registry.create_cycle.assert_not_called()  # fail-fast: nothing persisted
        mock_cycle_registry.create_run.assert_not_called()

    @pytest.mark.parametrize(
        ("overrides", "status"),
        [({}, 422), ({"build_profile": "python_cli_builder"}, 201)],
        ids=["no-build-profile", "build-profile-set"],
    )
    def test_a_builder_squad_with_no_build_profile_is_refused_before_persist(
        self, client, mock_squad_profile, mock_cycle_registry, overrides, status
    ):
        """#2437, at the create route with the `build` request profile's defaults (a framing
        then an implementation workload, no build_profile) on a squad with a builder. Bug
        caught: the decision written and never asked by the create path, so the cycle runs a
        whole framing workload and fails when implementation starts (cyc_68e254dcf2b7)."""
        roles = ("strat", "dev", "qa", "data", "lead", "builder")
        builder_squad = SquadProfile(
            profile_id="lite-14b",
            name="Lite",
            description="",
            version=1,
            agents=tuple(
                AgentProfileEntry(
                    agent_id=f"a-{r}", role=r, model="gpt-4", enabled=True, serves_roles=(r,)
                )
                for r in roles
            ),
            created_at=NOW,
        )
        mock_squad_profile.resolve_snapshot.return_value = (builder_squad, "sha256:x")
        request = {
            **self._REQUEST,
            "squad_profile_id": "lite-14b",
            "request_profile": "build",
            "applied_defaults": {
                "workload_sequence": [
                    {"type": "framing", "gate": "progress_plan_review"},
                    {"type": "implementation", "gate": None},
                ],
                "build_tasks": True,
            },
            "execution_overrides": overrides,
        }

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=request)

        assert resp.status_code == status
        if status == 422:
            err = resp.json()["detail"]["error"]
            assert err["code"] == "PREFLIGHT_REJECTED"
            assert "`build_profile`" in err["message"] and "`lite-14b`" in err["message"]
            mock_cycle_registry.create_cycle.assert_not_called()

    def test_blocks_when_a_required_model_is_not_pulled(self, client, mock_cycle_registry):
        # backend reachable but empty → the profile's `gpt-4` is definitively absent
        with patch(
            "squadops.api.routes.cycles.cycles._pulled_model_names",
            new=AsyncMock(return_value=[]),
        ):
            resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)

        assert resp.status_code == 422
        err = resp.json()["detail"]["error"]
        assert err["code"] == "PREFLIGHT_REJECTED"
        assert "gpt-4" in err["message"]
        mock_cycle_registry.create_cycle.assert_not_called()

    def test_allows_when_required_model_is_pulled(self, client):
        # tagless `gpt-4` matches the canonical `gpt-4:latest` (no family inference)
        with patch(
            "squadops.api.routes.cycles.cycles._pulled_model_names",
            new=AsyncMock(return_value=["gpt-4:latest"]),
        ):
            resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)
        assert resp.status_code == 201

    def test_warn_and_allow_surfaces_the_warning_on_the_response(self, client):
        """Phase 4: an unreachable backend (None) → created, but the response carries a
        `model_unverifiable` warning so the operator isn't left in the dark."""
        # no LLM port is wired in this test → _pulled_model_names() returns None
        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)
        assert resp.status_code == 201
        warnings = resp.json()["warnings"]
        # Availability is this test's subject. #1145 added a second, independent check
        # (model_unregistered), and `gpt-4` is a stand-in with no MODEL_SPECS entry, so
        # it fires here too. Asserting the whole list would make this test fail whenever
        # an unrelated check is added — it is scoped to the code under test instead.
        availability = [w for w in warnings if w["code"] != "model_unregistered"]
        assert [w["code"] for w in availability] == ["model_unverifiable"]
        assert "unreachable" in availability[0]["message"]  # actionable operator text

    def test_no_warnings_when_models_are_verified(self, client):
        with patch(
            "squadops.api.routes.cycles.cycles._pulled_model_names",
            new=AsyncMock(return_value=["gpt-4:latest"]),
        ):
            resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)
        assert resp.status_code == 201
        # Scoped to availability for the reason above: `gpt-4` is pulled here but has no
        # MODEL_SPECS entry, which #1145's check reports separately and correctly.
        assert [w for w in resp.json()["warnings"] if w["code"] != "model_unregistered"] == []


class TestCreateReadsTheBox:
    """SIP-0109 §9.3 (#1802), entering at the create route with the runtime's own box reader:
    the lease from the campaign registry, the declared models from the active deploy record,
    and the resident models from a real Ollama adapter's ``/api/ps``. Bug caught: a CLI or
    driver launch beside an operator model, or while the supervisor holds the box, or a refusal that
    leaves no audit event."""

    _REQUEST = {"squad_profile_id": "full", "task_flow_policy": {"mode": "sequential"}}
    _DECLARED = "22130167c4c20e20c7b71454612966ca8e8171e9b3cc8ab6ce8aa6cbfec79643"

    @staticmethod
    async def _reader(resident: str, digest: str, *, supervisor_holds: bool):
        import httpx

        from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
        from adapters.llm.ollama import OllamaAdapter
        from squadops.campaigns.box_reading import BoxReader
        from squadops.campaigns.models import CampaignState, CampaignTransition, ControlOperation
        from squadops.cycles.deploy_record import DeployRecord, ModelWeights
        from tests.unit.campaigns.builders import campaign, move

        campaigns = MemoryCampaignRegistry()
        if supervisor_holds:
            await campaigns.create_campaign(
                campaign("cmp_c"), actor="o", actor_role="o", reason="r", idempotency_key="c"
            )
            for i, s in enumerate(("calibrating", "at_proposal", "awaiting_ruling")):
                await campaigns.transition("cmp_c", move(CampaignState(s), f"k{i}"))
            await campaigns.change_box_lease(
                "cmp_c",
                CampaignTransition(
                    operation=ControlOperation.LEASE_ACQUIRE,
                    actor="operator",
                    actor_role="campaign-supervisor",
                    reason="gate",
                    idempotency_key="lease",
                    next_state=None,
                    binding={"held_by": "operator", "expires_in_s": 600},
                ),
                runs_in_flight=(),
            )
        deploys = MemoryDeployRegistry()
        await deploys.record(
            DeployRecord(
                deploy_id="dep_x",
                recorded_at=datetime(2026, 10, 3, tzinfo=UTC),
                recorded_by="rebuild",
                source_revision="abc",
                services=(),
                models=(ModelWeights("qwen3.8:27b", TestCreateReadsTheBox._DECLARED),),
            )
        )
        ollama = OllamaAdapter(base_url="http://ollama:11434", default_model="qwen3.8:27b")
        ollama._client = httpx.AsyncClient(
            base_url="http://ollama:11434",
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200, json={"models": [{"name": resident, "digest": digest}]}
                )
            ),
        )
        return BoxReader(
            campaigns=campaigns,
            deploy_registry=deploys,
            engines={"ollama": ollama},
            cycle_registry=None,
        )

    @pytest.mark.parametrize(
        ("state", "status"),
        [("calibrating", 409), ("launch_blocked", 409), ("paused", 201), ("draft", 201)],
    )
    async def test_a_cycle_started_by_hand_is_refused_while_a_campaign_asks_for_the_engine(
        self, client, state, status
    ):
        """SIP-0109 §24fv (#3541). Bugs caught: a cycle started by hand beside a counted Campaign,
        possible until now; one let in while the Campaign still waits, which would keep it waiting;
        and one refused by a Campaign that isn't running."""
        from squadops.campaigns.models import CampaignState
        from tests.unit.campaigns.builders import campaign, move, policy

        audit = SimpleNamespace(events=[])
        audit.record = audit.events.append
        client.app.state.audit_port = audit
        reader = await self._reader("qwen3.8:27b", self._DECLARED, supervisor_holds=False)
        client.app.state.box_reader = reader
        await reader._campaigns.create_campaign(
            campaign("cmp_counted", policy=policy(engine_reserved=True)),
            actor="o", actor_role="o", reason="r", idempotency_key="counted",
        )  # fmt: skip
        if state != "draft":
            await reader._campaigns.transition("cmp_counted", move(CampaignState.CALIBRATING, "1"))
        if state in ("launch_blocked", "paused"):
            await reader._campaigns.transition("cmp_counted", move(CampaignState(state), "2"))

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)

        assert resp.status_code == status
        if status == 409:
            error = resp.json()["detail"]["error"]
            assert error["details"] == {
                "refusal": "engine_reserved",
                "reasons": ["the engine is reserved for campaign cmp_counted"],
            }
            assert len(audit.events) == 1

    @pytest.mark.parametrize(
        ("resident", "digest", "holds", "status", "refusal"),
        [
            ("qwen3.8:27b", _DECLARED, True, 409, "supervisor_holds_the_box"),
            ("qwen2.5:3b-instruct", "9" * 64, False, 409, "box_not_quiet"),
            ("qwen3.8:27b", _DECLARED, False, 201, None),
        ],
        ids=["the-supervisor-holds-it", "a-operator-model-is-resident", "quiet"],
    )
    async def test_a_create_is_refused_on_a_held_or_loud_box_and_audited(
        self, client, mock_cycle_registry, resident, digest, holds, status, refusal
    ):
        audit = SimpleNamespace(events=[])
        audit.record = audit.events.append
        client.app.state.audit_port = audit
        client.app.state.box_reader = await self._reader(resident, digest, supervisor_holds=holds)

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=self._REQUEST)

        assert resp.status_code == status
        if refusal is None:
            assert audit.events == []
            return
        error = resp.json()["detail"]["error"]
        assert (error["code"], error["details"]["refusal"]) == ("BOX_REFUSED", refusal)
        assert mock_cycle_registry.create_cycle.await_count == 0
        [event] = audit.events
        assert (event.action, event.result, event.denial_reason) == (
            "cycle.launch_refused",
            "denied",
            refusal,
        )
        if refusal == "box_not_quiet":
            assert "qwen2.5:3b-instruct" in error["message"]


class TestListCyclesPages:
    """#1891: the list returned the newest 50 cycles with no way to ask for more, and
    ``?status=`` filtered within them. Entered at the HTTP route over a real memory registry."""

    @pytest.fixture
    async def paged(self, mock_project_registry, mock_squad_profile, mock_flow_executor):
        from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
        from squadops.cycles.models import RunStatus

        registry = MemoryCycleRegistry()
        start = datetime(2026, 9, 1, tzinfo=UTC)
        for i in range(60):
            await registry.create_cycle(
                Cycle(
                    cycle_id=f"cyc_{i:03d}",
                    project_id="hello_squad",
                    created_at=start + timedelta(hours=i),
                    created_by="t",
                    prd_ref=None,
                    squad_profile_id="full",
                    squad_profile_snapshot_ref="sha256:abc",
                    task_flow_policy=TaskFlowPolicy(mode="sequential"),
                    build_strategy="fresh",
                )
            )
            run = await registry.create_run(
                Run(
                    run_id=f"run_{i:03d}",
                    cycle_id=f"cyc_{i:03d}",
                    run_number=1,
                    status="queued",
                    initiated_by="api",
                    resolved_config_hash="h",
                )
            )
            await registry.update_run_status(run.run_id, RunStatus.RUNNING)
            # every tenth cycle failed: cyc_000 is the only one older than the newest 50
            failed = i % 10 == 0
            await registry.update_run_status(
                run.run_id, RunStatus.FAILED if failed else RunStatus.COMPLETED
            )
        app = FastAPI()
        app.include_router(router)
        register_domain_error_handlers(app)
        app.state.project_registry = mock_project_registry
        app.state.cycle_registry = registry
        app.state.squad_profile = mock_squad_profile
        app.state.flow_executor = mock_flow_executor
        app.state.box_reader = QuietBox()  # SIP-0109 §9.3: every create reads the box
        return TestClient(app)

    def _ids(self, client, query: str = "") -> list[str]:
        resp = client.get(f"/api/v1/projects/hello_squad/cycles{query}")
        assert resp.status_code == 200, resp.text
        return [c["cycle_id"] for c in resp.json()]

    async def test_a_page_and_the_next_reach_the_whole_history(self, paged):
        """Bug caught: no way to reach cycle 51, so the oldest history was unreadable."""
        first = self._ids(paged)
        older = self._ids(paged, "?limit=50&offset=50")

        assert (len(first), first[0], first[-1]) == (50, "cyc_059", "cyc_010")
        assert older == [f"cyc_{i:03d}" for i in range(9, -1, -1)]

    async def test_a_status_filter_reads_past_the_newest_page(self, paged):
        """Bug caught: ``?status=failed`` answering "which of the newest 50 failed", so the
        failed cycle older than them was never listed."""
        assert self._ids(paged, "?status=failed") == [
            f"cyc_{i:03d}" for i in (50, 40, 30, 20, 10, 0)
        ]
        assert self._ids(paged, "?status=failed&limit=2&offset=5") == ["cyc_000"]

    @pytest.mark.parametrize("query", ["?limit=0", "?limit=501", "?offset=-1"])
    async def test_a_page_outside_the_bounds_is_refused(self, paged, query):
        assert paged.get(f"/api/v1/projects/hello_squad/cycles{query}").status_code == 422


_TWO_WORKLOADS = {"workload_sequence": [{"type": "framing", "gate": "plan"}, {"type": "implementation"}]}  # fmt: skip


class TestTheStatusFilterAgreesWithEachCyclesOwnRow:
    """#3224 and #3244 (the 2.9 plan's item 3). Entered at the HTTP list route over a real memory
    registry: every cycle is listed under the status its own row reads, and under no other.

    Bugs caught:
    - the filter reading the latest run alone, so a cycle its gate ended is listed as
      ``completed`` while its row reads ``failed``, and one waiting between workloads is listed
      as ``completed`` while its row reads ``active``;
    - a one-workload cycle's row naming no ending, or reading ``created`` for a cancelled run.
    """

    #: Each cycle, and what its own row must read: its status and the ending it names.
    EXPECTED = {
        "cyc_completed": ("completed", None),
        "cyc_failed": ("failed", None),
        "cyc_cancelled": ("cancelled", None),
        "cyc_active": ("active", None),
        "cyc_waiting_at_its_gate": ("paused", None),
        "cyc_between_workloads": ("active", None),
        "cyc_ended_at_its_gate": ("failed", "plan_rejected"),
        "cyc_cancelled_after_it_ended": ("completed", "sequence_completed"),
        "cyc_repair_completed": ("completed", "single_workload_ended"),
        "cyc_repair_cancelled": ("cancelled", "single_workload_ended"),
    }

    @pytest.fixture
    async def listing(self, mock_project_registry, mock_squad_profile, mock_flow_executor):
        from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
        from squadops.cycles.cycle_end import CycleStopReason, RecordedEnd

        registry = MemoryCycleRegistry()
        start = datetime(2026, 11, 26, tzinfo=UTC)

        async def cycle(cycle_id, *run_statuses, defaults=None, end=None, cancel=False):
            await registry.create_cycle(
                Cycle(
                    cycle_id=cycle_id,
                    project_id="hello_squad",
                    created_at=start + timedelta(minutes=len(registry._cycles)),
                    created_by="t",
                    prd_ref=None,
                    squad_profile_id="full",
                    squad_profile_snapshot_ref="sha256:abc",
                    task_flow_policy=TaskFlowPolicy(mode="sequential"),
                    build_strategy="fresh",
                    applied_defaults=defaults or {},
                )
            )
            for n, status in enumerate(run_statuses, start=1):
                await registry.create_run(
                    Run(
                        run_id=f"run_{cycle_id}_{n}",
                        cycle_id=cycle_id,
                        run_number=n,
                        status=status,
                        initiated_by="api",
                        resolved_config_hash="h",
                    )
                )
            if end is not None:
                last = f"run_{cycle_id}_{len(run_statuses)}"
                await registry.record_cycle_end(RecordedEnd(cycle_id, last, end))
            if cancel:
                await registry.cancel_cycle(cycle_id, by="human:op")

        await cycle("cyc_completed", "completed")
        await cycle("cyc_failed", "failed")
        await cycle("cyc_cancelled", "cancelled", cancel=True)
        await cycle("cyc_active", "running")
        # Its framing run is paused at the gate: the latest run alone reads this one ``active``.
        await cycle("cyc_waiting_at_its_gate", "paused", defaults=_TWO_WORKLOADS)
        await cycle("cyc_between_workloads", "completed", defaults=_TWO_WORKLOADS)
        await cycle(
            "cyc_ended_at_its_gate",
            "completed",
            defaults=_TWO_WORKLOADS,
            end=CycleStopReason.PLAN_REJECTED,
        )
        await cycle(
            "cyc_cancelled_after_it_ended",
            "completed",
            end=CycleStopReason.SEQUENCE_COMPLETED,
            cancel=True,
        )
        await cycle("cyc_repair_completed", "completed", end=CycleStopReason.SINGLE_WORKLOAD_ENDED)
        await cycle("cyc_repair_cancelled", "cancelled", end=CycleStopReason.SINGLE_WORKLOAD_ENDED)
        app = FastAPI()
        app.include_router(router)
        register_domain_error_handlers(app)
        app.state.project_registry = mock_project_registry
        app.state.cycle_registry = registry
        app.state.squad_profile = mock_squad_profile
        app.state.flow_executor = mock_flow_executor
        app.state.box_reader = QuietBox()
        return TestClient(app)

    def _rows(self, client, query: str = "") -> dict[str, tuple]:
        resp = client.get(f"/api/v1/projects/hello_squad/cycles{query}")
        assert resp.status_code == 200, resp.text
        return {c["cycle_id"]: (c["status"], c["recorded_ending"]) for c in resp.json()}

    async def test_each_cycles_row_reads_its_status_and_names_its_ending(self, listing):
        assert self._rows(listing) == self.EXPECTED

    @pytest.mark.parametrize("status", sorted({s for s, _ in EXPECTED.values()} | {"created"}))
    async def test_a_status_lists_exactly_the_cycles_whose_row_reads_it(self, listing, status):
        listed = self._rows(listing, f"?status={status}")

        assert listed == {c: row for c, row in self.EXPECTED.items() if row[0] == status}

    async def test_the_cancelled_after_ending_conflict_is_named_on_the_row(self, listing):
        """The ending came first and stands; the row says the cycle was cancelled afterwards."""
        resp = listing.get("/api/v1/projects/hello_squad/cycles?status=completed")
        row = next(c for c in resp.json() if c["cycle_id"] == "cyc_cancelled_after_it_ended")

        assert row["status_conflict"] == "cancelled_after_ending"


class TestCreatePinsTheMemorySnapshot:
    """SIP-0110 §0.7, entered at the create route the CLI and the verification-set driver call: a
    standalone cycle pins its snapshot when it is created, and its declaration decides whether the
    snapshot carries anything (D12)."""

    _URL = "/api/v1/projects/hello_squad/cycles"
    _REQUEST = {"squad_profile_id": "full", "task_flow_policy": {"mode": "sequential"}}

    @pytest.fixture
    def store(self, client):
        from adapters.memory.cross_cycle import InMemoryCrossCycleMemoryStore

        store = InMemoryCrossCycleMemoryStore()
        client.app.state.memory_store = store
        return store

    @pytest.mark.parametrize(
        "declared, disabled",
        [
            ({}, False),
            ({"execution_overrides": {"memory": "disabled"}}, True),
            ({"applied_defaults": {"memory": "disabled"}}, True),
            (
                {
                    "applied_defaults": {"memory": "disabled"},
                    "execution_overrides": {"memory": "enabled"},
                },
                False,
            ),
        ],
    )
    async def test_a_cycle_pins_at_create_and_its_declaration_decides_what_it_carries(
        self, client, store, declared, disabled
    ):
        """Bugs caught: a standalone cycle that pins nothing, so every seam records recall as
        failed; a declaration read from the overrides alone, so a request profile that declares
        memory disabled still hands a counted roll its lessons (D12); or an override that cannot
        win over a default, which every other key's merge allows (#426)."""
        import dataclasses

        from squadops.memory.lessons import UnitKind
        from tests.unit.memory.test_lessons import WHERE, _approve, _revision

        here = dataclasses.replace(WHERE, project_id="hello_squad")
        lesson = _revision("criterion_already_satisfied", where=here)
        await store.record_revision(lesson)
        await store.record_approval(_approve(lesson, at=NOW, where=here))

        resp = client.post(self._URL, json={**self._REQUEST, **declared})

        snapshot = await store.get_snapshot(UnitKind.CYCLE, resp.json()["cycle_id"])
        assert resp.status_code == 201
        assert snapshot.disabled is disabled
        carried = [e.revision.revision_id for e in snapshot.entries]
        assert carried == ([] if disabled else [lesson.revision_id])

    async def test_the_create_route_binds_an_instructions_current_reference_at_the_pin(
        self, client, store
    ):
        """#2179 T16, wired (the second read): the route hands the pin its resolvers. Bug caught:
        the kwarg dropped, so with ``resolvers or {}`` every required ``@current`` reference
        holds its tasks, while every unit test of the pin itself passes."""
        from adapters.memory.records import InMemoryMemoryRecords
        from squadops.memory.lessons import UnitKind
        from squadops.memory.records import (
            InstructionApplicability,
            Reference,
            Revision,
            Source,
            new_record,
        )
        from tests.unit.memory.test_reference_binding import _Resolver

        records, resolver = InMemoryMemoryRecords(), _Resolver()
        client.app.state.memory_records = records
        client.app.state.reference_resolvers = {"fake": resolver}
        await records.create(new_record(
            record_id="mrec_wired", kind="instruction", scope="project", project_id="hello_squad",
            owner_id="ada",
            revision=Revision(
                number=1, body="Read the spec.", author="ada", created_at=NOW,
                source=Source("api_call"), confirmed_by="ada",
                applicability=InstructionApplicability(("*",), ("*",), ("*",)),
                references=(Reference("fake:doc:spec@current", True),),
            ),
        ))  # fmt: skip

        resp = client.post(self._URL, json=self._REQUEST)

        snapshot = await store.get_snapshot(UnitKind.CYCLE, resp.json()["cycle_id"])
        assert resp.status_code == 201
        assert [r.ref for r in snapshot.instructions[0].references] == ["fake:doc:spec@r1"]

    def test_an_unknown_declaration_is_refused_before_the_cycle_exists(
        self, client, store, mock_cycle_registry
    ):
        """Bug caught: ``memory: off`` read as enabled, handing a counted roll its lessons, or as
        disabled, leaving a memory arm without memory."""
        resp = client.post(
            self._URL, json={**self._REQUEST, "execution_overrides": {"memory": "off"}}
        )

        err = resp.json()["detail"]["error"]
        assert resp.status_code == 422 and err["code"] == "PREFLIGHT_REJECTED"
        assert "memory must be 'disabled' or 'enabled', not 'off'" in err["message"]
        mock_cycle_registry.create_cycle.assert_not_called()

    def test_a_pin_that_fails_never_stops_the_cycle(self, client, mock_cycle_registry, caplog):
        """Memory is beside execution (§0.3). Bug caught: a store outage refusing every cycle
        create, so a fault in memory stops the squad it only advises."""
        from adapters.memory.cross_cycle import InMemoryCrossCycleMemoryStore

        class _Down(InMemoryCrossCycleMemoryStore):
            async def get_snapshot(self, unit_kind, unit_id):
                raise ConnectionError("the store is down")

        client.app.state.memory_store = _Down()

        resp = client.post(self._URL, json=self._REQUEST)

        assert resp.status_code == 201
        mock_cycle_registry.create_run.assert_called_once()
        assert "memory_snapshot_not_pinned" in caplog.text

    async def test_the_pin_carries_the_project_instructions_in_force_at_create(self, client, store):
        """Wiring, entered at the create route (#2179). Bug caught: the route pinning the unit's
        lessons and not the records' store, so a confirmed project instruction reaches no cycle."""
        from datetime import UTC, datetime

        from adapters.memory.records import InMemoryMemoryRecords
        from squadops.memory.lessons import UnitKind
        from squadops.memory.records import InstructionApplicability, Revision, Source, new_record

        records = InMemoryMemoryRecords()
        client.app.state.memory_records = records
        await records.create(
            new_record(
                record_id="mrec_p", kind="instruction", scope="project", project_id="hello_squad",
                owner_id="ada",
                revision=Revision(
                    number=1, body="Name each run by its route.", author="ada",
                    created_at=datetime(2026, 10, 19, tzinfo=UTC), source=Source("api_call"),
                    confirmed_by="ada",
                    applicability=InstructionApplicability(("qa.test",), ("*",), ("*",)),
                ),
            )
        )  # fmt: skip

        resp = client.post(self._URL, json=self._REQUEST)

        snapshot = await store.get_snapshot(UnitKind.CYCLE, resp.json()["cycle_id"])
        assert [(i.record_id, i.revision) for i in snapshot.instructions] == [("mrec_p", 1)]


class TestCreateRefusesAProjectThatIsNotReady:
    """SIP-0112 contract 1 (#2408): ``prepare_cycle()`` with the shared fixture's Project, entered
    at the create route. Bugs caught: a Project still registering (or archived, or failed) given
    a Cycle; the refusal read as a 404, so a caller treats a registered Project as unknown; or a
    refused create persisting its cycle anyway."""

    @pytest.fixture
    def fixture_project(self, mock_project_registry):
        from squadops.cycles.models import Project
        from tests.fixtures.shared_contract.repository import recorded

        project_id = recorded("project_source_context", "valid")["project_id"]

        def project(status):
            return Project(
                project_id=project_id,
                name="Tally",
                description="the shared fixture",
                created_at=NOW,
                lifecycle_status=status,
            )

        return project_id, project

    @pytest.mark.parametrize("status", ["REGISTERING", "ARCHIVED", "FAILED_REGISTRATION"])
    def test_a_project_that_accepts_no_cycle_is_refused_as_not_ready(
        self, client, mock_project_registry, mock_cycle_registry, fixture_project, status
    ):
        from squadops.projects.models import ProjectLifecycleStatus

        project_id, project = fixture_project
        mock_project_registry.get_project.return_value = project(ProjectLifecycleStatus(status))

        resp = client.post(
            f"/api/v1/projects/{project_id}/cycles", json={"squad_profile_id": "full"}
        )

        error = resp.json()["detail"]["error"]
        assert (resp.status_code, error["code"]) == (409, "PROJECT_NOT_READY")
        assert status in error["message"]
        mock_cycle_registry.create_cycle.assert_not_called()

    def test_a_ready_project_is_created_as_before(
        self, client, mock_project_registry, mock_cycle_registry, fixture_project
    ):
        from squadops.projects.models import ProjectLifecycleStatus

        project_id, project = fixture_project
        mock_project_registry.get_project.return_value = project(ProjectLifecycleStatus.READY)

        resp = client.post(
            f"/api/v1/projects/{project_id}/cycles", json={"squad_profile_id": "full"}
        )

        assert resp.status_code == 201
        assert resp.json()["project_id"] == project_id
        mock_cycle_registry.create_cycle.assert_called_once()


class TestCreateCycleTaskInstructions:
    """SIP-0110 Appendix A §3.5 (#2178): the instructions a cycle is created with are stored as its
    task instructions before its run is enqueued, and refused, before the cycle exists, when no
    authoring task would receive them."""

    _URL = "/api/v1/projects/hello_squad/cycles"
    _REQUEST = {"squad_profile_id": "full", "task_flow_policy": {"mode": "sequential"}}

    @pytest.fixture
    def records(self, client):
        from adapters.memory.records import InMemoryMemoryRecords

        records = InMemoryMemoryRecords()
        client.app.state.memory_records = records
        return records

    async def test_an_instruction_is_stored_for_the_cycle_it_was_given_with(self, client, records):
        """Bug caught: an instruction accepted with the request and stored for no cycle, or for
        the project, so it binds tasks its creator never named."""
        instruction = {"text": "Cover capacity 1.", "task_types": ["qa.test"]}

        resp = client.post(self._URL, json={**self._REQUEST, "task_instructions": [instruction]})

        assert resp.status_code == 201, resp.text
        [record] = await records.list_project("hello_squad")
        assert (record.kind, record.scope, record.current.body) == (
            "instruction",
            "task",
            "Cover capacity 1.",
        )
        assert record.current.target.cycle_id == resp.json()["cycle_id"]
        assert record.current.target.task_types == ("qa.test",)
        assert record.current.confirmed_by == record.owner_id

    @pytest.mark.parametrize(
        "instruction",
        [
            {"text": "say so", "task_types": ["data.report"]},
            {"text": "x", "task_types": ["qa.test"], "references": [{"ref": "manifest:decision:j@3", "content": "x"}]},
            {"text": "", "task_types": ["qa.test"]},
        ],
        ids=["a-task-that-authors-nothing", "a-reference-carrying-a-copy", "an-empty-instruction"],
    )  # fmt: skip
    async def test_a_refused_instruction_leaves_no_cycle(
        self, client, records, mock_cycle_registry, instruction
    ):
        """Bug caught: the cycle created and run without the instruction its creator gave, or
        with one stored that reaches nothing."""
        resp = client.post(self._URL, json={**self._REQUEST, "task_instructions": [instruction]})

        assert resp.status_code == 422, resp.text
        mock_cycle_registry.create_cycle.assert_not_called()
        assert await records.list_project("hello_squad") == []

    async def test_a_current_reference_is_bound_with_the_cycle_it_was_given_with(
        self, client, records
    ):
        """SIP-0110 §3.7, T16's task part (#2178). Bugs caught: ``@current`` stored as written, so
        the cycle's tasks read whatever is current at each dispatch; the binding made for some
        unit other than the cycle the instruction targets; what was written lost, so a
        continuation can't bind it again."""
        from tests.unit.memory.test_reference_binding import _Resolver

        resolver = _Resolver()
        client.app.state.reference_resolvers = {"fake": resolver}
        instruction = {"text": "Follow the spec.", "task_types": ["qa.test"],
                       "references": [{"ref": "fake:doc:spec@current", "required": True}]}  # fmt: skip

        resp = client.post(self._URL, json={**self._REQUEST, "task_instructions": [instruction]})

        assert resp.status_code == 201, resp.text
        [record] = await records.list_project("hello_squad")
        [reference] = record.current.references
        assert (reference.ref, reference.digest, reference.written) == (
            "fake:doc:spec@r1", "sha256:r1", "fake:doc:spec@current",
        )  # fmt: skip
        [ctx] = resolver.seen
        assert (ctx.unit_kind, ctx.unit_id) == ("cycle", resp.json()["cycle_id"])

    @pytest.mark.parametrize(
        ("families", "required"),
        [((), True), (("fake",), True), (("fake",), False)],
        ids=["no-resolver-for-the-family", "a-required-one-the-resolver-refuses",
             "an-optional-one-the-resolver-refuses"],
    )  # fmt: skip
    async def test_a_reference_that_wont_bind_leaves_no_cycle(
        self, client, records, mock_cycle_registry, families, required
    ):
        """§3.6. Bugs caught: the cycle created with an instruction whose reference binds nothing,
        so its task is held at dispatch for a reason its creator could have fixed at create; an
        optional one dropped silently, so the creator believes the task reads it."""
        from tests.unit.memory.test_reference_binding import _Resolver

        resolver = _Resolver()
        resolver.refuse = "no such document"
        client.app.state.reference_resolvers = {f: resolver for f in families}
        instruction = {"text": "Follow the spec.", "task_types": ["qa.test"],
                       "references": [{"ref": "fake:doc:spec@current", "required": required}]}  # fmt: skip

        resp = client.post(self._URL, json={**self._REQUEST, "task_instructions": [instruction]})

        assert resp.status_code == 422, resp.text
        assert "fake:doc:spec@current" in resp.json()["detail"]["error"]["message"]
        mock_cycle_registry.create_cycle.assert_not_called()
        assert await records.list_project("hello_squad") == []


class TestTheConsolesResolvedRequestCreatesTheCLIsCycle:
    """#2520, entered as the console creates a cycle: the request-profile route resolves the body,
    and the create route takes it as it came."""

    def test_a_resolved_request_creates_the_cycle_the_cli_would(self, client, mock_cycle_registry):
        """Bug caught: the console's cycle differing from the CLI's for the same request: a stack's
        request defaults missing, the profile's provenance (``request_profile``) dropped, or a config
        hash that never matches the CLI's because the client's body carried keys the CLI's doesn't
        (the old modal put ``project_id`` and ``squad_profile_id`` into ``applied_defaults``)."""
        from squadops.api.routes.cycles.cycle_request_profiles import router as profiles_router
        from squadops.contracts.cycle_request_profiles import cycle_request_body
        from squadops.cycles.lifecycle import compute_config_hash

        client.app.include_router(profiles_router)
        values = {"build_profile": "nextjs_ts"}
        resolved = client.post(
            "/api/v1/cycle-request-profiles/validate/resolve",
            json={"squad_profile_id": "full", "values": values, "prd_ref": "art_prd"},
        ).json()

        created = client.post("/api/v1/projects/hello_squad/cycles", json=resolved)

        cli = cycle_request_body(
            "validate", squad_profile_id="full", user_values=values, prd_ref="art_prd"
        )
        assert created.status_code == 201, created.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        assert (cycle.request_profile, cycle.prd_ref) == ("validate", "art_prd")
        assert compute_config_hash(
            cycle.applied_defaults, cycle.execution_overrides
        ) == compute_config_hash(cli["applied_defaults"], cli["execution_overrides"])
        assert cycle.resolved_config()["build_profile"] == "nextjs_ts"


class TestCreateCycleRefusesAnUnknownDevelopmentProfile:
    """Enters at the create route. Bug caught: a development profile nothing resolves being
    accepted and recorded as if it were known, or surfacing as a server error, where the
    operator needs the name and the list to choose from."""

    def test_an_unknown_profile_is_a_named_refusal_and_nothing_is_stored(
        self, client, mock_cycle_registry
    ):
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles",
            json={
                "squad_profile_id": "full",
                "execution_overrides": {"development_profile": "python_clii"},
            },
        )

        assert resp.status_code == 422, resp.text
        assert "`development_profile` is `python_clii`, which this deployment doesn't hold" in (
            resp.text
        )
        assert "`python_cli`" in resp.text
        mock_cycle_registry.create_cycle.assert_not_called()


class TestCreateCycleSkillsetRecord:
    """SIP-0116 §10, phase 1: the record a cycle is created with.

    Enters at ``POST /api/v1/projects/{project}/cycles`` and asserts what reaches the
    registry. Bug caught: the record's builder and column existing while the create path
    never writes one, so every cycle reads ``None`` and a Campaign has nothing to pin."""

    def _created(self, client, mock_cycle_registry, **body):
        resp = client.post(
            "/api/v1/projects/hello_squad/cycles", json={"squad_profile_id": "full", **body}
        )
        assert resp.status_code == 201, resp.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        return cycle

    def test_an_ordinary_cycle_records_the_base_set_and_no_requirements(
        self, client, mock_cycle_registry
    ):
        from squadops.cycles.skillset_record import skillset_record_digest
        from squadops.stacks.development_profiles import development_profile_fingerprint

        record = self._created(client, mock_cycle_registry).skillset_record

        digest = record.pop("digest")
        assert record == {
            "schema": "squadops.skillset-record/v1",
            "base_set": {
                "version": "base@1",
                "plannable": ["builder.assemble", "development.develop", "qa.test"],
            },
            "squad": {"profile_id": "full", "roster_hash": "sha256:abc123"},
            "development_profile": {
                "name": "python_cli",
                "origin": "default",
                "fingerprint": development_profile_fingerprint("python_cli"),
                "platform": None,
            },
            "requirements": [],
            "assignment": [],
            "offered": [],
            "content": [],
        }
        assert digest == skillset_record_digest(record)

    @pytest.mark.parametrize(
        ("body", "name", "origin"),
        [
            (
                {"execution_overrides": {"development_profile": "python_api"}},
                "python_api",
                "operator",
            ),
            (
                {"applied_defaults": {"build_profile": "fullstack_fastapi_react"}},
                "fullstack_fastapi_react",
                "stack",
            ),
        ],
    )
    def test_the_record_names_the_profile_dispatch_will_run_and_how_it_was_selected(
        self, client, mock_cycle_registry, body, name, origin
    ):
        record = self._created(client, mock_cycle_registry, **body).skillset_record

        assert (record["development_profile"]["name"], record["development_profile"]["origin"]) == (
            name,
            origin,
        )


class TestCreateCycleSkillsetCoverage:
    """SIP-0116 §9, phase 2: coverage at cycle creation, on the routed agent.

    Enters at ``POST /api/v1/projects/{project}/cycles`` with a fixture profile that requires a
    skillset (none is registered). Bug caught: the coverage check existing as a function the
    create path never calls, so a squad that can't do the work is admitted and fails at
    dispatch, after framing."""

    @pytest.fixture
    def requiring_stack(self, monkeypatch):
        import dataclasses

        from squadops.api.routes.cycles import cycles as cycles_route
        from squadops.capabilities.skillsets import Skillset, SkillsetCapability
        from squadops.stacks import development_profiles
        from squadops.stacks.requirements import (
            ContractNeed,
            PlatformTarget,
            ResponsibilityRequirement,
            SkillsetRequirement,
        )

        requires = (
            ResponsibilityRequirement(
                "qa", (SkillsetRequirement("fixture-qa", ">=2", (ContractNeed("qa.test"),)),)
            ),
        )
        profile = dataclasses.replace(
            development_profiles.DEVELOPMENT_PROFILES["python_cli"],
            name="fixture_stack",
            platform=PlatformTarget("fixture", "local"),
            requires=requires,
        )
        monkeypatch.setitem(development_profiles.DEVELOPMENT_PROFILES, "fixture_stack", profile)
        catalog = {
            "fixture-qa": Skillset(
                id="fixture-qa",
                version=2,
                description="fixture",
                roles=("qa",),
                platform_id="fixture",
                platform_variants=("local",),
                prerequisites=(),
                capabilities=(SkillsetCapability("qa.test"),),
                skill_digests={},
                digest="digest-of-fixture-qa",
            )
        }
        monkeypatch.setattr(cycles_route, "packaged_skillsets", lambda: catalog)
        return {
            "squad_profile_id": "full",
            "execution_overrides": {"development_profile": "fixture_stack"},
        }

    def _equip(self, mock_squad_profile, agent_id, *skillsets):
        import dataclasses

        profile = _full_plan_profile()
        mock_squad_profile.resolve_snapshot.return_value = (
            dataclasses.replace(
                profile,
                agents=tuple(
                    dataclasses.replace(a, skillsets=skillsets) if a.agent_id == agent_id else a
                    for a in profile.agents
                ),
            ),
            "sha256:equipped",
        )

    def test_a_squad_whose_routed_agent_lacks_the_skillset_is_refused_before_anything_is_stored(
        self, client, mock_cycle_registry, mock_squad_profile, requiring_stack
    ):
        # Neo carries it, and qa routes to Eve: an agent elsewhere doesn't help.
        self._equip(mock_squad_profile, "neo", "fixture-qa")

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=requiring_stack)

        assert resp.status_code == 422, resp.text
        assert (
            "Squad skillset requirements not met. Selected squad: `full`. Missing: "
            "`fixture-qa` for `qa` (agent `eve`)." in resp.text
        )
        mock_cycle_registry.create_cycle.assert_not_called()

    def test_an_equipped_squad_is_admitted_and_its_record_names_who_supplied_what(
        self, client, mock_cycle_registry, mock_squad_profile, requiring_stack
    ):
        self._equip(mock_squad_profile, "eve", "fixture-qa")

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=requiring_stack)

        assert resp.status_code == 201, resp.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        record = cycle.skillset_record
        assert record["assignment"] == [
            {
                "role": "qa",
                "agent_id": "eve",
                "skillset": "fixture-qa",
                "version": 2,
                "digest": "digest-of-fixture-qa",
            }
        ]
        assert record["offered"] == [
            {
                "contract": "qa.test",
                "mode": "",
                "task_type": "qa.test",
                "role": "qa",
                "agent_id": "eve",
                "skillset": "fixture-qa",
            }
        ]
        assert record["development_profile"]["platform"] == {"id": "fixture", "variant": "local"}

    def test_a_cycle_whose_skillset_loads_skills_keeps_a_copy_its_tasks_can_load(
        self,
        client,
        mock_cycle_registry,
        mock_squad_profile,
        requiring_stack,
        monkeypatch,
        tmp_path,
    ):
        """SIP-0116 §10, phase 3, entered at the create route. Bug caught: the record naming
        skills no copy was kept of (the route builds the record and never stores the copy), a
        copy stored under another cycle's id, or one the cycle's own record refuses."""
        import asyncio
        import dataclasses

        from adapters.cycles.filesystem_artifact_vault import FilesystemArtifactVault
        from squadops.api.routes.cycles import cycles as cycles_route
        from squadops.capabilities.skillsets import SkillsetCapability, skill_files_digest
        from squadops.cycles.skillset_content import kept_document_of, skills_for

        files = {"SKILL.md": "---\nname: suite\n---\nWrite the suite first.\n"}
        catalog = cycles_route.packaged_skillsets()
        catalog["fixture-qa"] = dataclasses.replace(
            catalog["fixture-qa"],
            capabilities=(SkillsetCapability("qa.test", (), ("suite",)),),
            skill_digests={"suite": skill_files_digest(files)},
            skill_files={"suite": files},
        )
        vault = FilesystemArtifactVault(tmp_path)
        client.app.state.artifact_vault = vault
        self._equip(mock_squad_profile, "eve", "fixture-qa")

        resp = client.post("/api/v1/projects/hello_squad/cycles", json=requiring_stack)

        assert resp.status_code == 201, resp.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        record = cycle.skillset_record
        assert [(e["skillset"], e["skill"], e["digest"]) for e in record["content"]] == [
            ("fixture-qa", "suite", skill_files_digest(files))
        ]
        kept = asyncio.run(kept_document_of(vault, cycle_id=cycle.cycle_id, record=record))
        (suite,) = skills_for(kept, record, task_type="qa.test", agent_id="eve")
        assert suite.files == files
        assert skills_for(kept, record, task_type="qa.test", agent_id="neo") == ()

    def test_a_cycle_whose_skills_cant_be_kept_is_not_created(
        self, client, mock_cycle_registry, mock_squad_profile, requiring_stack
    ):
        """Bug caught: a cycle stored with a record that names skills and no copy of them, so
        its first task has nothing to load. This deployment has no vault."""
        import dataclasses

        from squadops.api.routes.cycles import cycles as cycles_route
        from squadops.capabilities.skillsets import SkillsetCapability, skill_files_digest
        from squadops.cycles.skillset_content import SkillsetContentError

        files = {"SKILL.md": "---\nname: suite\n---\nWrite the suite first.\n"}
        catalog = cycles_route.packaged_skillsets()
        catalog["fixture-qa"] = dataclasses.replace(
            catalog["fixture-qa"],
            capabilities=(SkillsetCapability("qa.test", (), ("suite",)),),
            skill_digests={"suite": skill_files_digest(files)},
            skill_files={"suite": files},
        )
        self._equip(mock_squad_profile, "eve", "fixture-qa")

        with pytest.raises(SkillsetContentError, match="no artifact vault is configured to keep"):
            client.post("/api/v1/projects/hello_squad/cycles", json=requiring_stack)

        mock_cycle_registry.create_cycle.assert_not_called()

    def test_an_ordinary_cycle_on_an_equipped_squad_is_unaffected(
        self, client, mock_cycle_registry, mock_squad_profile, requiring_stack
    ):
        """A squad may carry skillsets for stacks this cycle isn't on. Bug caught: equipment
        the work doesn't require entering the record or the planner's offer."""
        self._equip(mock_squad_profile, "eve", "fixture-qa")

        resp = client.post("/api/v1/projects/hello_squad/cycles", json={"squad_profile_id": "full"})

        assert resp.status_code == 201, resp.text
        (cycle,) = mock_cycle_registry.create_cycle.call_args[0]
        assert (cycle.skillset_record["assignment"], cycle.skillset_record["offered"]) == ([], [])
