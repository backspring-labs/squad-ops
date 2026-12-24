"""Retry on a transient database error (#1976): work Postgres rolled back, or a connection that was
never made. The retry lives inside the adapter, so its callers never see one.

It happens in two places, because they differ in what is safe to run again:
- **Taking a connection** (``acquire``): a connection that could not be made, or taken from the
  pool, ran nothing, so taking it is tried again. For a caller nobody waits on it is tried until
  the server answers (``waits``, #3795): a restart outlasts the quick tries, and a cycle that gave
  up at its gate had nobody on it afterwards.
- **A transaction** (``transaction``): Postgres rolls a serialization failure or a deadlock back
  whole (SQLSTATE 40001, 40P01), so the transaction runs again from its first statement.

What is never retried:
- **A connection lost after a statement was sent,** because a write may have committed and running
  it again could apply it twice.
- **A whole method,** because one that wrote and then failed reading back would write again.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

import asyncpg

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: #3218: a connection slower than this to come from the pool is logged. Beside the runtime's
#: event loop watchdog it says whether a slow request waited on the pool or on a held loop.
SLOW_ACQUIRE_S = 1.0


def _log_if_slow_acquire(waited_s: float) -> None:
    if waited_s > SLOW_ACQUIRE_S:
        logger.warning("slow_pool_acquire waited_s=%.2f", waited_s)


#: Taking a connection failed before anything ran on it: refused or unreachable (``OSError``), the
#: server starting or stopping (57P03), or out of connections (53300).
CONNECT_FAILURES: tuple[type[BaseException], ...] = (
    OSError,
    asyncpg.CannotConnectNowError,
    asyncpg.TooManyConnectionsError,
    asyncpg.ConnectionFailureError,
)

#: The pauses of a caller that waits for the server (``waits``), after the quick tries. The last one
#: repeats.
WAIT_PAUSES_S = (0.5, 1.0, 2.0, 5.0)

#: Postgres rolled the transaction back whole.
ROLLED_BACK: tuple[type[BaseException], ...] = (
    asyncpg.SerializationError,
    asyncpg.DeadlockDetectedError,
)


@dataclass(frozen=True)
class TransientRetry:
    """How often a transient failure is tried (``attempts``, the first included), and the first
    pause between tries, which doubles each time (``backoff_seconds``). With ``waits``, taking a
    connection is tried for as long as the server is away; ``attempts`` still bounds a
    transaction's."""

    attempts: int
    backoff_seconds: float
    waits: bool = False

    @classmethod
    def of(cls, config: Any, *, waits: bool = False) -> TransientRetry:
        """From a ``db.retry`` config section (``squadops.config.schema.DBRetryConfig``): the one
        way a policy is built, so its defaults live in the config alone."""
        return cls(config.attempts, config.backoff_seconds, waits)

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError(f"attempts must be at least 1, got {self.attempts}")
        if self.backoff_seconds < 0:
            raise ValueError(f"backoff_seconds must not be negative, got {self.backoff_seconds}")

    async def _pause(self, attempt: int, error: BaseException, where: str) -> None:
        logger.warning(
            "db_transient_retry",
            extra={"where": where, "attempt": attempt, "error": type(error).__name__},
        )
        await asyncio.sleep(self.backoff_seconds * 2 ** (attempt - 1))

    async def _wait(self, attempt: int, error: BaseException) -> None:
        """The pause of a caller that waits, said in the log about once a minute."""
        waited = attempt - self.attempts
        if waited % 12 == 0:
            logger.warning("db_away: waiting for the server to answer (%s)", type(error).__name__)
        await asyncio.sleep(WAIT_PAUSES_S[min(waited, len(WAIT_PAUSES_S) - 1)])

    @contextlib.asynccontextmanager
    async def acquire(self, pool: Any) -> AsyncIterator[Any]:
        """A connection from ``pool``, taking it again when it could not be made."""
        async with contextlib.AsyncExitStack() as stack:
            for attempt in itertools.count(1):
                started = time.monotonic()
                try:
                    conn = await stack.enter_async_context(pool.acquire())
                    _log_if_slow_acquire(time.monotonic() - started)
                    break
                except CONNECT_FAILURES as error:
                    if attempt < self.attempts:
                        await self._pause(attempt, error, "acquire")
                    elif self.waits:
                        await self._wait(attempt, error)
                    else:
                        raise
            yield conn

    async def transaction(
        self,
        pool: Any,
        work: Callable[[Any], Awaitable[T]],
        *,
        isolation: str | None = None,
        lost_race: tuple[type[BaseException], ...] = (),
    ) -> T:
        """``work(conn)`` inside one transaction, run again from its start when Postgres rolled it
        back. ``work`` must do nothing outside the connection it is handed. ``lost_race`` names the
        caller's own errors that mean the same: the transaction lost a race and rolled back, so
        running it again on a fresh snapshot can succeed."""
        options = {"isolation": isolation} if isolation else {}
        retried = ROLLED_BACK + lost_race
        for attempt in range(1, self.attempts + 1):
            try:
                async with self.acquire(pool) as conn, conn.transaction(**options):
                    return await work(conn)
            except retried as error:
                if attempt == self.attempts:
                    raise
                await self._pause(attempt, error, "transaction")
        raise AssertionError("unreachable: the last attempt returns or raises")
