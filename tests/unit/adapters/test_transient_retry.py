"""Retry on a transient database error (#1976): what is run again, and what never is.

What bugs would these catch? A transaction Postgres rolled back left failed when running it again
would have succeeded; a retry that never ends; and the dangerous one, a statement re-sent after
its connection was lost, when the write may already have committed.
"""

from __future__ import annotations

import asyncpg
import pytest

from adapters.persistence.transient import TransientRetry

NO_PAUSE = TransientRetry(attempts=3, backoff_seconds=0.0)
#: The policy of a caller nobody waits on (#3795): the executor's.
WAITS = TransientRetry(attempts=3, backoff_seconds=0.05, waits=True)


class _Transaction:
    def __init__(self, conn: _Conn) -> None:
        self._conn = conn

    async def __aenter__(self) -> None:
        self._conn.transactions += 1

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _Conn:
    def __init__(self) -> None:
        self.transactions = 0

    def transaction(self, **_options: object) -> _Transaction:
        return _Transaction(self)


class _Acquire:
    def __init__(self, pool: _Pool) -> None:
        self._pool = pool

    async def __aenter__(self) -> _Conn:
        self._pool.takes += 1
        if self._pool.refusals:
            raise self._pool.refusals.pop(0)
        return self._pool.conn

    async def __aexit__(self, *exc: object) -> bool:
        self._pool.released += 1
        return False


class _Pool:
    """asyncpg's shape: ``acquire()`` is an async context manager, not a coroutine."""

    def __init__(self, *refusals: BaseException) -> None:
        self.conn = _Conn()
        self.refusals = list(refusals)
        self.takes = 0
        self.released = 0

    def acquire(self) -> _Acquire:
        return _Acquire(self)


def _failing(*errors: BaseException, then: object = "done"):
    calls: list[int] = []

    async def work(conn: _Conn) -> object:
        calls.append(conn.transactions)
        if len(calls) <= len(errors):
            raise errors[len(calls) - 1]
        return then

    return work, calls


@pytest.mark.parametrize(
    "error",
    [asyncpg.SerializationError("40001"), asyncpg.DeadlockDetectedError("40P01")],
    ids=["serialization", "deadlock"],
)
async def test_a_transaction_postgres_rolled_back_runs_again_from_its_start(error):
    pool = _Pool()
    work, calls = _failing(error)

    assert await NO_PAUSE.transaction(pool, work) == "done"
    # Each try ran in its own transaction, on a connection taken and returned each time.
    assert (calls, pool.takes, pool.released) == ([1, 2], 2, 2)


async def test_a_rollback_on_every_try_raises_the_last_and_stops():
    work, calls = _failing(*(asyncpg.SerializationError(f"try {n}") for n in (1, 2, 3, 4)))

    with pytest.raises(asyncpg.SerializationError, match="try 3"):
        await NO_PAUSE.transaction(_Pool(), work)
    assert len(calls) == 3


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.ConnectionDoesNotExistError("connection was closed in the middle of operation"),
        asyncpg.UniqueViolationError("23505"),
        OSError("connection reset"),
    ],
    ids=["lost-mid-statement", "not-transient", "os-error-after-taking"],
)
async def test_an_error_after_the_connection_was_taken_is_never_retried(error):
    """A lost connection may have committed the write; a constraint is not transient. Neither is
    run again, even an ``OSError``, which is retried only when taking the connection."""
    pool = _Pool()
    work, calls = _failing(error)

    with pytest.raises(type(error)):
        await NO_PAUSE.transaction(pool, work)
    assert (len(calls), pool.takes) == (1, 1)


async def test_a_connection_that_could_not_be_made_is_taken_again_and_nothing_ran_twice():
    pool = _Pool(ConnectionRefusedError("refused"), asyncpg.CannotConnectNowError("57P03"))
    work, calls = _failing()

    assert await NO_PAUSE.transaction(pool, work) == "done"
    assert (pool.takes, len(calls), pool.released) == (3, 1, 1)


async def test_a_connection_never_made_raises_once_the_tries_are_spent():
    pool = _Pool(*(asyncpg.TooManyConnectionsError("53300") for _ in range(3)))

    with pytest.raises(asyncpg.TooManyConnectionsError):
        async with NO_PAUSE.acquire(pool):
            pytest.fail("no connection was made")
    assert pool.takes == 3


@pytest.fixture
def pauses(monkeypatch) -> list[float]:
    """Each pause the retry asks for, taken at once."""
    asked: list[float] = []

    async def sleep(seconds: float) -> None:
        asked.append(seconds)

    monkeypatch.setattr("adapters.persistence.transient.asyncio.sleep", sleep)
    return asked


async def test_a_caller_that_waits_gets_its_connection_when_the_server_is_back(pauses, caplog):
    """#3795: a restart of Postgres outlasts the quick tries. Bugs caught: a wait that ends while the
    server is still away; one that asks many times a second for as long as it lasts; and one that
    says nothing, so a person finds a run that stands still and no reason for it in the log."""
    pool = _Pool(*(ConnectionRefusedError("refused") for _ in range(20)))

    with caplog.at_level("WARNING"):
        async with WAITS.acquire(pool) as conn:
            assert conn is pool.conn

    assert pauses == [0.05, 0.1, 0.5, 1.0, 2.0, *[5.0] * 15]
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("db_away")]
    assert said == ["db_away: waiting for the server to answer (ConnectionRefusedError)"] * 2


async def test_a_caller_that_waits_stops_when_its_own_pool_is_closed(pauses):
    """Bug caught: a runtime that is stopping, held by a wait on the pool it has just closed."""
    away = [ConnectionRefusedError("refused")] * 5
    pool = _Pool(*away, asyncpg.InterfaceError("pool is closing"))

    with pytest.raises(asyncpg.InterfaceError, match="pool is closing"):
        async with WAITS.acquire(pool):
            pytest.fail("no connection was made")
    assert pool.takes == 6


async def test_waiting_is_for_a_connection_and_never_for_what_ran_on_it(pauses):
    """Bugs caught: a transaction that Postgres rolls back each time tried for good; and a statement
    whose connection was lost sent again, when the write may have committed."""
    rolled_back, tries = _failing(*(asyncpg.SerializationError(f"try {n}") for n in (1, 2, 3, 4)))
    lost, sent = _failing(asyncpg.ConnectionDoesNotExistError("closed in the middle of operation"))

    with pytest.raises(asyncpg.SerializationError, match="try 3"):
        await WAITS.transaction(_Pool(), rolled_back)
    with pytest.raises(asyncpg.ConnectionDoesNotExistError):
        await WAITS.transaction(_Pool(), lost)
    assert (len(tries), len(sent)) == (3, 1)


@pytest.mark.parametrize(
    ("attempts", "backoff"), [(0, 0.0), (3, -0.1)], ids=["no-attempts", "negative-pause"]
)
def test_a_retry_that_could_never_run_or_would_not_wait_is_refused(attempts, backoff):
    with pytest.raises(ValueError):
        TransientRetry(attempts=attempts, backoff_seconds=backoff)


def test_the_registry_factory_builds_the_retry_from_the_config_and_requires_it():
    """#1976, wiring: the runtime API hands the factory its ``db.retry`` section. Bugs caught: the
    configured attempts and pause dropped for a hardcoded policy, or a Postgres registry built with
    no retry at all."""
    from unittest.mock import MagicMock

    from adapters.cycles.factory import create_cycle_registry
    from squadops.config.schema import DBRetryConfig

    registry = create_cycle_registry(
        "postgres", pool=MagicMock(), retry=DBRetryConfig(attempts=4, backoff_seconds=0.2)
    )

    assert registry._retry == TransientRetry(attempts=4, backoff_seconds=0.2)
    with pytest.raises(ValueError, match="retry is required"):
        create_cycle_registry("postgres", pool=MagicMock())


class _SlowAcquire(_Acquire):
    async def __aenter__(self) -> _Conn:
        import asyncio

        await asyncio.sleep(self._pool.wait_s)
        return await super().__aenter__()


class _SlowPool(_Pool):
    """A pool whose ten connections are all out: ``acquire`` waits before it hands one over."""

    def __init__(self, wait_s: float) -> None:
        super().__init__()
        self.wait_s = wait_s

    def acquire(self) -> _Acquire:
        return _SlowAcquire(self)


@pytest.mark.parametrize(("wait_s", "logged"), [(0.15, True), (0.0, False)])
async def test_a_slow_pool_acquire_is_logged_and_a_quick_one_is_not(
    monkeypatch, caplog, wait_s, logged
):
    """#3218. Bug caught: a request that waited on a spent pool reading the same as one that
    waited on a held loop, so the stall after a gate entry can't be told apart."""
    import logging

    from adapters.persistence import transient

    monkeypatch.setattr(transient, "SLOW_ACQUIRE_S", 0.1)
    with caplog.at_level(logging.WARNING, logger="adapters.persistence.transient"):
        async with NO_PAUSE.acquire(_SlowPool(wait_s)):
            pass

    lines = [r.getMessage() for r in caplog.records if "slow_pool_acquire" in r.getMessage()]
    assert len(lines) == (1 if logged else 0)
