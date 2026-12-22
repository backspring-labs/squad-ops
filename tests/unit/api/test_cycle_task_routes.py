"""A cycle's tasks, as a reader is served them (#3536), entered at the HTTP route. The rows' order
and page are the store's, proved over Postgres in ``tests/integration/runtime``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles import cycle_tasks_router
from squadops.auth.models import Role
from squadops.cycles.models import CycleNotFoundError
from squadops.runtime.models import RuntimeActivity
from tests.unit.api.worker_world import identity

T0 = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)


def _activity(n: int, state: str, task_type: str, cycle_id: str = "cyc_1") -> RuntimeActivity:
    started = T0 + timedelta(minutes=n)
    return RuntimeActivity(
        runtime_activity_id=f"act_{n}",
        agent_id="neo",
        mode="cycle",
        activity_type=task_type,
        goal=f"{task_type} ({cycle_id})",
        priority=0,
        state=state,
        source_kind="cycle_task",
        source_ref=f"task_{n}",
        cycle_id=cycle_id,
        workload_id=None,
        task_id=f"task_{n}",
        can_pause=False,
        can_resume=False,
        can_abort=True,
        started_at=started,
        ended_at=None if state == "running" else started + timedelta(seconds=30),
    )


class _Activities:
    def __init__(self, rows) -> None:
        self._rows = rows

    async def list_cycle_activities(self, cycle_id, *, limit, offset):
        mine = [a for a in self._rows if a.cycle_id == cycle_id]
        mine.sort(key=lambda a: a.started_at, reverse=True)
        return tuple(mine[offset : offset + limit])


class _Cycles:
    async def get_cycle(self, cycle_id):
        if not cycle_id.startswith("cyc_"):
            raise CycleNotFoundError(f"Cycle not found: {cycle_id}")
        return SimpleNamespace(cycle_id=cycle_id, project_id="prj_1")


def _client(role: str, rows=(), *, recorded: bool = True) -> TestClient:
    app = FastAPI()

    class Inject(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.identity = identity(role)
            return await call_next(request)

    app.add_middleware(Inject)
    app.include_router(cycle_tasks_router)
    register_domain_error_handlers(app)
    app.state.cycle_registry = _Cycles()
    app.state.activity_port = _Activities(rows) if recorded else None
    app.state.authz_port = KeycloakAuthzAdapter()
    return TestClient(app)


TASKS = "/api/v1/projects/prj_1/cycles/{}/tasks"


def test_the_task_running_now_is_first_with_when_it_started():
    """Row 6 of the commissioning matrix: "the current task isn't exposed". Bug caught: only
    finished tasks served, or a running one shown with an end."""
    rows = [
        _activity(1, "completed", "development.develop"),
        _activity(2, "failed", "qa.test"),
        _activity(3, "running", "data.analyze_failure"),
        _activity(4, "running", "qa.test", cycle_id="cyc_2"),
    ]
    client = _client(Role.CAMPAIGN_TRIAGE, rows)

    tasks = client.get(TASKS.format("cyc_1")).json()
    [second] = client.get(TASKS.format("cyc_1"), params={"limit": 1, "offset": 1}).json()

    assert [(t["task_type"], t["state"]) for t in tasks] == [
        ("data.analyze_failure", "running"),
        ("qa.test", "failed"),
        ("development.develop", "completed"),
    ]
    now = tasks[0]
    assert (now["task_id"], now["ended_at"]) == ("task_3", None)
    assert datetime.fromisoformat(now["started_at"]) == T0 + timedelta(minutes=3)
    assert second == tasks[1]


@pytest.mark.parametrize(
    ("path", "recorded", "status", "code"),
    [
        (TASKS.format("nothing"), True, 404, "CYCLE_NOT_FOUND"),
        ("/api/v1/projects/another/cycles/cyc_1/tasks", True, 404, "CYCLE_NOT_FOUND"),
        (TASKS.format("cyc_1"), False, 503, "TASK_RECORD_UNAVAILABLE"),
    ],
)
def test_no_answer_is_never_an_empty_list(path, recorded, status, code):
    """Bug caught: a cycle of another Project, or a runtime that keeps no record, read as a cycle
    that ran nothing."""
    reply = _client(Role.CAMPAIGN_TRIAGE, recorded=recorded).get(path)

    body = reply.json()
    assert (reply.status_code, body.get("detail", body)["error"]["code"]) == (status, code)


def test_a_role_that_cannot_read_cycles_cannot_read_their_tasks():
    assert _client(Role.WORKER).get(TASKS.format("cyc_1")).status_code == 403
