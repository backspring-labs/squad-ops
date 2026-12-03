"""A replay kept by the Postgres memory store (SIP-0110 §5au; #3205's second slice): migration
``1795``'s table, one row per replay.

What bugs would these catch? A manifest or a record that loses a key on its way through JSON; a
late settlement overwriting the first, so an interrupted replay reads as completed; a settlement
of a replay the store never held passing silently; the sweep's listing returning settled rows, or
missing a running one in another project.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from adapters.memory.cross_cycle import PostgresCrossCycleMemoryStore
from adapters.persistence.pool import create_pool
from squadops.memory.replay_runs import ReplayState, begin, settle
from tests.integration.conftest import integration_postgres_dsn

pytestmark = [pytest.mark.docker, pytest.mark.domain_memory]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB

asyncpg = pytest.importorskip("asyncpg")


def _pg_available() -> bool:
    import socket

    try:
        with socket.create_connection(("localhost", 5432), timeout=2):
            return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip("Postgres not reachable on localhost:5432", allow_module_level=True)

T0 = datetime(2026, 12, 3, 14, 0, tzinfo=UTC)
MANIFEST = {
    "experiment_id": "lesson-check-1",
    "cases": [{"envelope_id": "env_a", "swaps": [{"path": ["b", "a"], "value": "z"}]}],
    "arms": ["baseline", "scoped_memory"],
    "zeta": 1,
    "alpha": 2,
}
RECORDS = [
    {"record": "validity", "envelope_id": "env_a", "valid": True},
    {"record": "authoring", "envelope_id": "env_a", "arm": "baseline", "calls": [{"reply": "…"}]},
]


@pytest_asyncio.fixture
async def pool():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=4)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE memory_replays")
    yield pool
    await pool.close()


def _begun(replay_id, project_id="group_run", at=T0):
    return begin(
        project_id=project_id,
        requested_by="campaign-supervisor",
        requested_at=at,
        manifest=MANIFEST,
        replay_id=replay_id,
    )


async def test_a_replay_is_kept_whole_and_its_first_settlement_stands(pool):
    store = PostgresCrossCycleMemoryStore(pool=pool)
    run = _begun("rpl_1")
    at = T0 + timedelta(minutes=3)
    stopped = settle(run, ReplayState.INTERRUPTED, at=at, reason="the runtime restarted")
    late = settle(run, ReplayState.COMPLETED, at=at + timedelta(minutes=5), records=RECORDS)

    assert await store.record_replay(run) is True
    assert await store.record_replay(_begun("rpl_1", at=T0 + timedelta(hours=1))) is False
    assert await store.get_replay("rpl_1") == run
    assert list((await store.get_replay("rpl_1")).manifest) == list(MANIFEST)  # keys as written

    assert await store.record_replay_settled(stopped) is True
    assert await store.record_replay_settled(late) is False
    assert await store.get_replay("rpl_1") == stopped
    assert await store.get_replay("rpl_none") is None
    with pytest.raises(KeyError):
        await store.record_replay_settled(
            settle(_begun("rpl_unknown"), ReplayState.FAILED, at=at, reason="refused")
        )


async def test_a_completed_replays_records_come_back_as_written(pool):
    store = PostgresCrossCycleMemoryStore(pool=pool)
    run = _begun("rpl_2")
    done = settle(run, ReplayState.COMPLETED, at=T0 + timedelta(minutes=9), records=RECORDS)
    await store.record_replay(run)

    assert await store.record_replay_settled(done) is True

    held = await store.get_replay("rpl_2")
    assert held == done and held.records == tuple(RECORDS)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT state, settled_at FROM memory_replays WHERE replay_id = 'rpl_2'"
        )
    assert (row["state"], row["settled_at"]) == ("completed", T0 + timedelta(minutes=9))


async def test_a_projects_replays_are_listed_in_order_and_the_sweep_reads_only_the_running(pool):
    store = PostgresCrossCycleMemoryStore(pool=pool)
    first = _begun("rpl_b", at=T0)
    second = _begun("rpl_a", at=T0 + timedelta(minutes=1))
    other = _begun("rpl_c", project_id="other_project", at=T0 + timedelta(minutes=2))
    for run in (second, other, first):
        await store.record_replay(run)
    await store.record_replay_settled(
        settle(second, ReplayState.COMPLETED, at=T0 + timedelta(minutes=9), records=RECORDS)
    )

    assert [r.replay_id for r in await store.list_replays("group_run")] == ["rpl_b", "rpl_a"]
    assert await store.list_replays("no_such_project") == []
    assert [r.replay_id for r in await store.list_running_replays()] == ["rpl_b", "rpl_c"]
