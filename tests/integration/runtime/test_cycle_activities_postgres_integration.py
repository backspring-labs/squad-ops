"""A cycle's tasks read from real Postgres (#3536): the order, the page and the cycle's own rows,
which only the table can prove."""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from adapters.persistence.pool import create_pool
from adapters.persistence.runtime.activity_postgres import PostgresRuntimeActivity
from tests.integration.conftest import integration_postgres_dsn

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB
CYCLES = ("cyc_3536_a", "cyc_3536_b")


def _pg_available() -> bool:
    import socket

    try:
        with socket.create_connection(("localhost", 5432), timeout=2):
            return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip("Postgres not reachable on localhost:5432", allow_module_level=True)


@pytest_asyncio.fixture
async def activities():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")

    async def clear():
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM runtime_activities WHERE cycle_id = ANY($1)", CYCLES)

    await clear()
    yield PostgresRuntimeActivity(pool)
    await clear()
    await pool.close()


async def _start(activities, agent: str, task: str, cycle: str):
    return await activities.start_activity(
        agent,
        mode="cycle",
        activity_type="qa.test",
        goal=task,
        source_kind="cycle_task",
        source_ref=task,
        cycle_id=cycle,
        task_id=task,
    )


async def test_a_cycles_tasks_are_its_own_in_every_state_newest_first(activities):
    """Bug caught: only active rows returned, as the sweep's query does; another cycle's task
    among them; or the page cut before the order, so the newest task is the one left out."""
    ours, theirs = CYCLES
    first = await _start(activities, "agent-3536-a", "t1", ours)
    await activities.complete_activity(first.runtime_activity_id)
    second = await _start(activities, "agent-3536-a", "t2", ours)
    await activities.fail_activity(second.runtime_activity_id, "it_failed")
    await _start(activities, "agent-3536-b", "t3", theirs)
    await _start(activities, "agent-3536-a", "t4", ours)

    tasks = await activities.list_cycle_activities(ours, limit=10, offset=0)
    page = await activities.list_cycle_activities(ours, limit=1, offset=1)

    assert [(t.task_id, t.state) for t in tasks] == [
        ("t4", "running"),
        ("t2", "failed"),
        ("t1", "completed"),
    ]
    assert [t.task_id for t in page] == ["t2"]
    assert await activities.list_cycle_activities("cyc_3536_none", limit=10, offset=0) == ()
