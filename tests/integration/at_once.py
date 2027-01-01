"""Calls that reach Postgres at the same moment (#3767).

``asyncio.gather`` alone rarely makes two calls overlap: the first has usually written before the
second reads, so a test of a race passes without the lock that it is about.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any

#: The test database's backends that wait for a table, a row, or an advisory lock.
_WAITING = (
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
)


async def at_once(
    pool: Any, tables: str, *calls: Awaitable[Any], readable: bool = True
) -> list[Any]:
    """What each call returned or raised, when each had begun before any could write.

    ``tables`` can be read and not written until every call waits: for a table, or for what an
    earlier call holds. A call that waits for neither has ended by then. The calls reach their
    write in the order given. With ``readable=False`` they can't be read either, so a call that only
    reads is stopped at its reading, with what it had locked.
    """
    asked: list[asyncio.Task] = []
    async with asyncio.timeout(30), pool.acquire() as looks:
        async with pool.acquire() as holds, holds.transaction():
            mode = "SHARE" if readable else "ACCESS EXCLUSIVE"
            await holds.execute(f"LOCK TABLE {tables} IN {mode} MODE")
            for call in calls:
                asked.append(asyncio.ensure_future(call))
                while await looks.fetchval(_WAITING) < sum(not a.done() for a in asked):
                    await asyncio.sleep(0.005)
        return await asyncio.gather(*asked, return_exceptions=True)
