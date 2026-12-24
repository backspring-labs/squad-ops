"""Tests for PrefectWorkflowTracker (adapters/cycles/prefect_workflow_tracker.py).

Covers ensure_flow (create + find existing), create_flow_run,
create_task_run, set_state methods, and what Prefect refuses.

Uses httpx mock transport to simulate Prefect REST API responses.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from adapters.cycles.prefect_workflow_tracker import PrefectWorkflowTracker
from squadops.cycles.models import RunStatus

pytestmark = [pytest.mark.domain_orchestration]


PREFECT_URL = "http://prefect-server:4200/api"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_response(status_code: int = 200, json_data: dict | list | None = None):
    """Build an httpx.Response."""
    return httpx.Response(
        status_code=status_code,
        json=json_data or {},
        request=httpx.Request("POST", PREFECT_URL),
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestEnsureFlow:
    async def test_creates_flow_when_none_exists(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)

        # First call: filter returns empty
        # Second call: create returns new flow
        reporter._client.post = AsyncMock(
            side_effect=[
                _mock_response(200, []),  # filter: no existing flows
                _mock_response(201, {"id": "flow-123"}),  # create
            ]
        )

        flow_id = await reporter.ensure_flow()

        assert flow_id == "flow-123"
        assert reporter._flow_id == "flow-123"
        assert reporter._client.post.call_count == 2

        # Verify filter call
        filter_call = reporter._client.post.call_args_list[0]
        assert "/flows/filter" in filter_call.args[0]

        # Verify create call
        create_call = reporter._client.post.call_args_list[1]
        assert "/flows/" in create_call.args[0]

    async def test_finds_existing_flow(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)

        reporter._client.post = AsyncMock(
            return_value=_mock_response(200, [{"id": "existing-flow-456"}])
        )

        flow_id = await reporter.ensure_flow()

        assert flow_id == "existing-flow-456"
        reporter._client.post.assert_called_once()  # Only filter, no create

    async def test_returns_cached_flow_id(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._flow_id = "cached-flow-789"
        reporter._client = AsyncMock(spec=httpx.AsyncClient)

        flow_id = await reporter.ensure_flow()

        assert flow_id == "cached-flow-789"
        reporter._client.post.assert_not_called()


class TestCreateFlowRun:
    async def test_creates_flow_run(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)
        reporter._client.post = AsyncMock(return_value=_mock_response(201, {"id": "run-abc"}))

        run_id = await reporter.create_flow_run(
            flow_id="flow-123",
            run_name="run-001",
            parameters={"cycle_id": "cyc_001"},
        )

        assert run_id == "run-abc"
        call_args = reporter._client.post.call_args
        assert "/flow_runs/" in call_args.args[0]
        body = call_args.kwargs["json"]
        assert body["flow_id"] == "flow-123"
        assert body["name"] == "run-001"

    @pytest.mark.parametrize(
        ("tags", "sent"),
        [
            (
                ("project:group_run", "framework:0739af1d"),
                ["project:group_run", "framework:0739af1d"],
            ),
            ((), []),
        ],
        ids=["tagged", "untagged"],
    )
    async def test_the_flow_runs_tags_are_posted(self, tags, sent):
        """#1722. Bug this catches: the adapter accepting tags and dropping them, so every flow
        run reads ``tags: []`` in Prefect as deploy A′'s did."""
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)
        reporter._client.post = AsyncMock(return_value=_mock_response(201, {"id": "run-abc"}))

        await reporter.create_flow_run("flow-123", "run-001", tags=tags)

        assert reporter._client.post.call_args.kwargs["json"]["tags"] == sent


class TestCreateTaskRun:
    async def test_creates_task_run(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)
        reporter._client.post = AsyncMock(return_value=_mock_response(201, {"id": "taskrun-xyz"}))

        task_run_id = await reporter.create_task_run(
            flow_run_id="run-abc",
            task_key="strategy.analyze_prd",
            task_name="strat: strategy.analyze_prd",
        )

        assert task_run_id == "taskrun-xyz"
        call_args = reporter._client.post.call_args
        assert "/task_runs/" in call_args.args[0]
        body = call_args.kwargs["json"]
        assert body["flow_run_id"] == "run-abc"
        assert body["task_key"] == "strategy.analyze_prd"


class TestSetStateMethods:
    async def test_set_flow_run_state(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)
        reporter._client.post = AsyncMock(return_value=_mock_response(200, {"status": "ok"}))

        await reporter.set_flow_run_state("run-abc", RunStatus.RUNNING)

        call_args = reporter._client.post.call_args
        assert "/flow_runs/run-abc/set_state" in call_args.args[0]
        body = call_args.kwargs["json"]
        assert body["state"]["type"] == "RUNNING"
        assert body["state"]["name"] == "Running"

    async def test_set_task_run_state(self):
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)
        reporter._client.post = AsyncMock(return_value=_mock_response(200, {"status": "ok"}))

        await reporter.set_task_run_state("taskrun-xyz", "COMPLETED", "Completed")

        call_args = reporter._client.post.call_args
        assert "/task_runs/taskrun-xyz/set_state" in call_args.args[0]
        body = call_args.kwargs["json"]
        assert body["state"]["type"] == "COMPLETED"


class TestRefused:
    """Prefect answers and refuses. What an absence does is in ``test_prefect_away_from_a_run.py``."""

    @pytest.mark.parametrize("status", [401, 422, 500])
    async def test_what_was_refused_has_no_id_and_a_state_isnt_asked_again(self, status):
        """Bug this catches: a made-up id for what Prefect never created, sent back to it with
        every state and log line."""
        reporter = PrefectWorkflowTracker(api_url=PREFECT_URL, headers={}, timeout=10)
        reporter._client = AsyncMock(spec=httpx.AsyncClient)
        reporter._client.post = AsyncMock(return_value=_mock_response(status, {"detail": "x"}))

        made = [
            await reporter.ensure_flow(),
            await reporter.create_flow_run("flow-1", "run-1"),
            await reporter.create_task_run("run-1", "key", "name"),
        ]
        await reporter.set_flow_run_state("run-1", RunStatus.RUNNING)

        assert made == [None, None, None]
        assert reporter._client.post.await_count == 4
        assert not reporter._owed


class TestTheAdapterOwnsThePrefectVocabulary:
    """#377: ``RunStatus`` is the only status vocabulary inward of this adapter. The
    ``.upper()`` coincidence held for the terminal subset and would have sent Prefect an
    invalid ``QUEUED`` the first time a non-terminal status reached the tracker."""

    def test_every_run_status_has_a_prefect_state(self):
        from adapters.cycles.prefect_workflow_tracker import prefect_flow_state
        from squadops.cycles.models import RunStatus

        for status in RunStatus:
            state_type, state_name = prefect_flow_state(status)
            assert state_type.isupper() and state_name.istitle(), (status, state_type, state_name)
        # The one that .upper() got wrong: Prefect has no QUEUED state.
        assert prefect_flow_state(RunStatus.QUEUED) == ("SCHEDULED", "Scheduled")

    def test_a_status_with_no_prefect_state_is_refused_loudly(self):
        from adapters.cycles.prefect_workflow_tracker import prefect_flow_state

        with pytest.raises(ValueError, match="no Prefect flow state"):
            prefect_flow_state("archived")  # type: ignore[arg-type]

    async def test_set_flow_run_state_posts_the_translated_pair(self):
        """Wiring: the domain member in, Prefect's type and name on the wire."""
        from unittest.mock import AsyncMock, MagicMock

        from adapters.cycles.prefect_workflow_tracker import PrefectWorkflowTracker
        from squadops.cycles.models import RunStatus

        tracker = PrefectWorkflowTracker(api_url="http://prefect:4200/api", headers={}, timeout=10)
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        tracker._client = MagicMock(post=AsyncMock(return_value=resp))
        await tracker.set_flow_run_state("fr_1", RunStatus.CANCELLED)
        body = tracker._client.post.await_args.kwargs["json"]
        assert body["state"]["type"] == "CANCELLED"
        assert body["state"]["name"] == "Cancelled"
