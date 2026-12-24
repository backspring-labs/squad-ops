"""#3817: a run whose Prefect is away for a while. The run doesn't wait for it, and its view is whole
again once Prefect answers.

The wiring tests enter at ``execute_run`` with the real dispatcher and the real tracker, against a
Prefect that refuses an id that is no UUID, as the deploy's 2.14 does.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from adapters.cycles import prefect_workflow_tracker as adapter
from adapters.cycles.prefect_workflow_tracker import PrefectWorkflowTracker
from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.core import absence
from squadops.cycles.models import (
    AgentProfileEntry,
    Cycle,
    Run,
    RunStatus,
    SquadProfile,
    TaskFlowPolicy,
)

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 12, 24, 20, 0, 0, tzinfo=UTC)
_PROBE = "/flows/filter"
_LATE = httpx.ReadTimeout("late")


class _Prefect:
    """The part of Prefect's API that the tracker uses. ``away`` is what a request meets."""

    def __init__(self) -> None:
        self.away: Exception | int | None = None
        self.met: list[str] = []
        self.states: dict[str, list[str]] = {}
        self.refused: list[str] = []
        self.at: dict[str, int] = {}

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        import json

        path = request.url.path.removeprefix("/api")
        self.at[path] = self.at.get(path, 0) + 1
        self.on_request(path)
        if self.away is not None:
            self.met.append(path)
            if isinstance(self.away, Exception):
                raise self.away
            return httpx.Response(self.away)
        body = json.loads(request.content)
        named = path.split("/")[2] if path.endswith("/set_state") else body.get("flow_run_id")
        if named is not None and named not in self.states:
            self.refused.append(path)
            return httpx.Response(422)
        if path.endswith("/set_state"):
            self.states[named].append(body["state"]["type"])
            return httpx.Response(201, json={})
        if path in ("/flow_runs/", "/task_runs/"):
            made = str(uuid.uuid4())
            self.states[made] = []
            return httpx.Response(201, json={"id": made})
        return httpx.Response(200, json=[{"id": "flow"}] if path == _PROBE else [])

    def on_request(self, path: str) -> None:
        """A test's hook: the moment Prefect goes away or comes back."""


@pytest.fixture
def prefect(monkeypatch):
    monkeypatch.setattr(absence, "ASK_AGAIN_SECONDS", 0.001)
    return _Prefect()


@pytest.fixture
async def tracker(prefect):
    made = PrefectWorkflowTracker("http://prefect/api", headers={}, timeout=1)
    made._client = httpx.AsyncClient(transport=httpx.MockTransport(prefect))
    yield made
    await made.close()


@pytest.fixture
def executor(tracker, reply_router):
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    run = Run(
        run_id="run_001", cycle_id="cyc_001", run_number=1, status="queued",
        initiated_by="api", resolved_config_hash="h",
    )  # fmt: skip
    roles = ("strat", "dev", "qa", "data", "lead")
    agents = tuple(
        AgentProfileEntry(agent_id=r, role=r, model="m", enabled=True, serves_roles=(r,))
        for r in roles
    )
    profile = SquadProfile(
        profile_id="full", name="f", description="", version=1, agents=agents, created_at=NOW
    )
    registry = AsyncMock()
    registry.get_run.return_value = registry.append_artifact_refs.return_value = run
    registry.update_run_status.return_value = run
    registry.get_latest_checkpoint.return_value = None
    registry.get_cycle.return_value = Cycle(
        cycle_id="cyc_001", project_id="hello_squad", created_at=NOW, created_by="s", prd_ref="p",
        squad_profile_id="full", squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"), build_strategy="fresh",
    )  # fmt: skip
    queue = AsyncMock()
    reply_router.bind(queue)
    built = DispatchedFlowExecutor(
        cycle_registry=registry,
        artifact_vault=AsyncMock(),
        queue=queue,
        squad_profile=AsyncMock(
            resolve_snapshot=AsyncMock(return_value=(profile, "sha256:abc")),
        ),
        task_timeout=5.0,
        llm_observability=MagicMock(),
        workflow_tracker=tracker,
        reply_router=reply_router,
        project_registry=None,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )
    built.ended = lambda: registry.update_run_status.await_args_list[-1].args[1]
    return built


async def _caught_up(tracker: PrefectWorkflowTracker) -> None:
    async with asyncio.timeout(5):
        while tracker._away_since is not None:
            await asyncio.sleep(0.001)


@pytest.mark.parametrize("away", [_LATE, httpx.ConnectError("refused"), 503], ids=repr)
async def test_a_run_meets_an_absence_once_and_its_view_is_whole_afterwards(
    executor, tracker, prefect, away
):
    """Prefect goes away as the second task's own line is created, and is back after the run. Bugs
    caught: each later state and creation waiting its whole time limit (four waits a task, ten
    seconds each); and the run and its tasks reading ``RUNNING`` in Prefect for good."""

    def goes(path: str) -> None:
        if path == "/task_runs/" and prefect.at[path] == 2:
            prefect.away = away

    prefect.on_request = goes
    await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

    assert executor.ended() is RunStatus.COMPLETED
    waited = [path for path in prefect.met if path != _PROBE]
    assert waited == ["/task_runs/"]
    flow_run, first_task = list(prefect.states)
    assert prefect.states[flow_run][-1] == "RUNNING"

    prefect.away = None
    await _caught_up(tracker)

    assert prefect.states[flow_run][-1] == "COMPLETED"
    assert set(prefect.states[first_task][:-1]) == {"RUNNING"}
    assert prefect.states[first_task][-1] == "COMPLETED"
    assert prefect.refused == []


async def test_a_state_owed_is_never_sent_after_a_later_one(tracker, prefect):
    """Bug caught: a beginning sent again after the ending written since, so an ended run reads
    ``RUNNING``."""
    flow_run = await tracker.create_flow_run("flow", "run")
    prefect.away = _LATE
    await tracker.set_flow_run_state(flow_run, RunStatus.RUNNING)

    def back_and_written_meanwhile(path: str) -> None:
        if path.endswith("/set_state") and prefect.at[path] == 2:
            tracker._owed.append((path, {"state": {"type": "COMPLETED"}}))

    prefect.on_request = back_and_written_meanwhile
    prefect.away = None
    await tracker.set_flow_run_state(flow_run, RunStatus.PAUSED)
    await _caught_up(tracker)

    assert prefect.states[flow_run] == ["RUNNING", "PAUSED", "COMPLETED"]


async def test_a_run_that_starts_while_prefect_restarts_has_its_view(executor, tracker, prefect):
    """Bug caught: a made-up flow run id for a run that started in the second Prefect was away.
    Prefect refuses everything sent under it, so none of the run's tasks is ever seen."""

    def back_at_the_third_question(path: str) -> None:
        prefect.away = httpx.ConnectError("refused") if sum(prefect.at.values()) < 4 else None

    prefect.on_request = back_at_the_third_question
    await executor.execute_run(cycle_id="cyc_001", run_id="run_001")
    await _caught_up(tracker)

    assert prefect.at["/task_runs/"] == 5
    assert [states[-1] for states in prefect.states.values()] == ["COMPLETED"] * 6
    assert prefect.refused == []


async def test_a_run_without_a_view_sends_nothing_under_a_made_up_id(
    executor, tracker, prefect, monkeypatch
):
    """Prefect stays away past what a run's start waits. The run goes on, and what it sends the
    agents carries no flow run and no task run, since one false id costs a whole batch of lines."""
    monkeypatch.setattr(adapter, "OPEN_WITHIN_SECONDS", 0.01)
    prefect.away = httpx.ConnectError("refused")

    await executor.execute_run(cycle_id="cyc_001", run_id="run_001")

    assert executor.ended() is RunStatus.COMPLETED
    assert set(prefect.met) == {"/flow_runs/filter", _PROBE}
    assert tracker._owed == type(tracker._owed)()
    assert await tracker.create_flow_run("flow", "the next run") is None
    assert "/flow_runs/" not in prefect.at, "a known absence was waited for again"


async def test_a_state_prefect_refuses_holds_up_no_other(tracker, prefect):
    """Bug caught: a state of a flow run that Prefect no longer has, asked for ever at the head of
    what is owed, with every later ending behind it."""
    flow_run = await tracker.create_flow_run("flow", "run")
    prefect.away = _LATE
    await tracker.set_task_run_state("gone", "COMPLETED", "Completed")
    await tracker.set_flow_run_state(flow_run, RunStatus.COMPLETED)
    prefect.away = None
    await _caught_up(tracker)

    assert prefect.refused == ["/task_runs/gone/set_state"]
    assert prefect.states[flow_run] == ["COMPLETED"]


async def test_what_is_still_owed_at_the_end_is_said(tracker, prefect, caplog):
    prefect.away = _LATE
    await tracker.set_task_run_state("t", "COMPLETED", "Completed")
    await tracker.close()

    assert "prefect_states_not_sent count=1" in caplog.text
    await asyncio.sleep(0)
    assert tracker._catching_up.cancelled()
