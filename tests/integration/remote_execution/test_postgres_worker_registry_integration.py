"""The worker registry against real Postgres (SIP-0117 R3.3, R5.4): migration 2300's tables.

The unit tests run the contract over the memory store. Only this proves the same contract over
the adapter's columns, the JSONB round trip of a request and a result, the advisory lock that
keeps two claims apart, a failed transaction's rollback, and the table's own constraints. And
that a session a later revision wrote is still read after a deploy's way back (R5.62).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from adapters.persistence.pool import create_pool
from adapters.remote_execution.factory import create_worker_registry_store
from squadops.remote_execution.registry import WorkerRegistry
from tests.integration.at_once import at_once
from tests.integration.conftest import integration_postgres_dsn
from tests.unit.remote_execution.registry_contract import (
    Clock,
    WorkerRegistryContract,
    as_served,
    passing,
    queue,
    registration,
    request,
)

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

MIGRATIONS = Path(__file__).parents[3] / "infra" / "migrations"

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


@pytest_asyncio.fixture
async def pool():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=6)
    await apply_migrations(pool, MIGRATIONS)
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE TABLE remote_operation_refusals, remote_operation_attempts, "
            "remote_operations, remote_worker_sessions, remote_operation_cancelled_owners"
        )
    yield pool
    await pool.close()


class TestWorkerRegistryInPostgres(WorkerRegistryContract):
    @pytest.fixture
    def store(self, pool):
        return create_worker_registry_store("postgres", pool=pool)


async def test_a_lease_outlives_the_runtime_that_granted_it(pool):
    """R3.3: "a durable token of its own, because a lease outlives a runtime restart". Bug
    caught: the fence kept in the registry object, so after a restart the worker's result for
    the work it finished is refused, or any result at all is accepted."""
    clock = Clock()
    before = WorkerRegistry(create_worker_registry_store("postgres", pool=pool), clock=clock)
    queued = await queue(before, request(), max_attempts=1)
    session = await before.register(registration())
    claim = await before.claim(session.session_id)

    restarted = WorkerRegistry(create_worker_registry_store("postgres", pool=pool), clock=clock)
    reading = await restarted.heartbeat(session.session_id, "online", claim.fence)
    accepted = await restarted.submit_result(claim.fence, passing())

    assert (reading.refusal, accepted.refusal) == (None, None)
    # #3200: who served it is the registry's word, written at acceptance.
    assert (await restarted.operation(queued.operation_id)).result == as_served(passing())


async def test_two_workers_asking_at_once_never_claim_one_operation(pool):
    """#3767. Bug caught: both read it as queued, so one scenario is played on two machines and
    the later claim's result is refused as stale."""
    registry = WorkerRegistry(create_worker_registry_store("postgres", pool=pool))
    asked = await queue(registry, request(), max_attempts=2)
    sessions = [await registry.register(registration(worker)) for worker in ("mac-a", "mac-b")]

    claimed, nothing = await at_once(
        pool,
        "remote_worker_sessions, remote_operations, remote_operation_attempts",
        *(registry.claim(session.session_id) for session in sessions),
    )

    assert (claimed.fence.operation_id, nothing) == (asked.operation_id, None)
    assert claimed.fence.session_id == sessions[0].session_id


async def test_the_table_itself_refuses_a_second_open_claim_for_a_worker(pool):
    """The index under the rule. Bug caught: a path that writes an attempt without going
    through the registry, leaving a worker holding two operations."""
    registry = WorkerRegistry(create_worker_registry_store("postgres", pool=pool))
    first = await queue(registry, request(), max_attempts=1)
    second = await queue(registry, request(), max_attempts=1)
    session = await registry.register(registration())
    await registry.claim(session.session_id)
    assert (await registry.operation(first.operation_id)).attempt == 1

    with pytest.raises(asyncpg.UniqueViolationError):
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO remote_operation_attempts "
                "(operation_id, attempt, session_id, worker_id, lease_id, claimed_at) "
                "VALUES ($1, 1, $2, 'macbook', 'lease-by-hand', now())",
                second.operation_id,
                session.session_id,
            )


async def test_a_runtime_rolled_back_still_reads_the_session_a_later_revision_wrote(pool):
    """R5.62's way back. A later part adds to what a worker says, and its migration widens the
    lists the table holds. A deploy's rollback then leaves that database under this code.

    Bug caught: the session read through this version's lists. Every call to the registry
    reads the live sessions, so one word from one worker stops every registration, claim and
    reading, and nothing but a hand repair of the row ends it: the worker's own return is a
    registration."""
    clock = Clock()
    registry = WorkerRegistry(create_worker_registry_store("postgres", pool=pool), clock=clock)
    session = await registry.register(registration())
    queued = await queue(registry, request(), max_attempts=1)
    try:
        async with pool.acquire() as conn:
            # What a later part's migration and its worker leave behind.
            await conn.execute(
                "ALTER TABLE remote_worker_sessions "
                "DROP CONSTRAINT remote_worker_sessions_status_reason_check, "
                "DROP CONSTRAINT remote_worker_sessions_stopping_check, "
                "DROP CONSTRAINT remote_worker_sessions_refused_revision_reason_check"
            )
            await conn.execute(
                "UPDATE remote_worker_sessions SET status_reason = 'a_later_reason', "
                "stopping = 'a_later_stop', stopping_reported_at = last_heartbeat_at, "
                "last_gap_reported_at = last_heartbeat_at, last_gap = $2, declared_window = $3, "
                "refused_revision_reported_at = last_heartbeat_at, refused_revision = $4 "
                "WHERE session_id = $1",
                session.session_id,
                {
                    "first_failure_at": "2026-11-10T14:58:00+00:00",
                    "last_failure_at": "2026-11-10T14:59:00+00:00",
                    "failures": 2,
                    "last_error": "a_later_kind",
                    "a_later_key": 1,
                },
                {
                    "start": None,
                    "end": None,
                    "daily": None,
                    "idle_threshold_s": None,
                    "applied": "a_later_refusal",
                    "a_later_key": True,
                },
                {
                    "commit": "b" * 40,
                    "reason": "older_without_rollback",
                    "step": None,
                    "refused_at": "2026-11-10T14:58:00+00:00",
                },
            )

        [reading] = await registry.readings()
        nobody = await registry.no_worker_for("fixture-editor", "play_scenario")
        back = await registry.register(registration())
        claim = await registry.claim(back.session_id)
    finally:
        async with pool.acquire() as conn:
            await conn.execute(
                "TRUNCATE TABLE remote_operation_refusals, remote_operation_attempts, "
                "remote_operations, remote_worker_sessions, remote_operation_cancelled_owners"
            )
            # The table as this version's migration declares it, for the tests that follow.
            for migration in ("2304_remote_worker_reports", "2305_remote_worker_launcher"):
                await conn.execute((MIGRATIONS / f"{migration}.sql").read_text())

    said = reading.session
    assert (said.status_reason, said.stopping, reading.health) == (
        "a_later_reason",
        "a_later_stop",
        "offline",
    )
    assert (said.last_gap.last_error, said.last_gap.failures) == ("a_later_kind", 2)
    assert said.window.applied == "a_later_refusal"
    assert said.refused_revision.reason == "older_without_rollback"
    assert nobody.reason.endswith("; macbook said it was stopping: a_later_stop)")
    assert claim.fence.operation_id == queued.operation_id
