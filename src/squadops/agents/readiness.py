"""An agent's readiness, as its container's health check reads it (#1691).

The health check used to import ``squadops.agents.entrypoint`` and print "Agent healthy". A
module import passes whether or not the agent process started, so ``compose up --wait`` returned
on the first "healthy" while every agent restart-looped on the #352 startup guard, and the deploy
script reported step 5 healthy either way.

Now the running agent marks itself: ``clear()`` as ``start()`` begins, so a restarted process
never inherits its predecessor's mark, and ``mark()`` on each heartbeat-loop iteration that finds
the agent taking tasks (#3786). The check passes only for a mark fresher than three heartbeat
intervals, so an agent that stopped looping goes unhealthy too.

    python -m squadops.agents.readiness      # exit 0 ready, 1 not — the Dockerfile HEALTHCHECK
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # the health check runs this module every 30 seconds, so it loads nothing more
    from squadops.ports.comms.queue import QueuePort, SubscriptionHandle

logger = logging.getLogger(__name__)

#: Written inside the agent's own container; nothing outside it reads the file.
READY_FILE = Path("/tmp/squadops-agent-ready")

#: The heartbeat loop's period — a bare-env operational knob, like LOG_LEVEL (#333) — read here so
#: the loop and the check that ages its mark agree on it.
HEARTBEAT_INTERVAL_ENV = "HEARTBEAT_INTERVAL"
_DEFAULT_HEARTBEAT_SECONDS = 30
#: Heartbeats a mark may miss before the agent reads as not ready.
_MISSED_HEARTBEATS = 3
#: Seconds an agent's queue may be without its consumer before the agent says so (#3786). The client
#: tries to reconnect every five seconds, and it was back 15 seconds after a broker's restart began.
CUT_OFF_AFTER_S = 60.0


def heartbeat_interval_seconds() -> int:
    return int(os.getenv(HEARTBEAT_INTERVAL_ENV, str(_DEFAULT_HEARTBEAT_SECONDS)))


def clear() -> None:
    """Forget any mark a previous process in this container left."""
    READY_FILE.unlink(missing_ok=True)


def mark() -> None:
    """The agent is up and looping."""
    READY_FILE.touch()


def is_ready(now: float | None = None) -> bool:
    try:
        marked = READY_FILE.stat().st_mtime
    except OSError:
        return False
    age = (time.time() if now is None else now) - marked
    return age <= _MISSED_HEARTBEATS * heartbeat_interval_seconds()


class QueueWatch:
    """Whether the agent still takes tasks, by its own queue (#3786).

    An agent whose sign-in the broker refuses keeps its process, its loop and its heartbeats, and
    nothing takes its tasks. So the loop asks, at each turn, whether that queue has a consumer.
    """

    def __init__(self, queue: QueuePort, subscription: SubscriptionHandle) -> None:
        self._queue = queue
        self._subscription = subscription
        self._none_since: float | None = None

    async def _consumed(self) -> bool:
        # The broker can count a consumer that this process no longer serves (#3787).
        if not self._subscription.active:
            return False
        name = self._subscription.queue_name
        return await self._queue.has_consumer(name) is not False  # None: nothing to count

    async def takes_tasks(self) -> bool:
        """Whether the agent's queue has its consumer now."""
        name = self._subscription.queue_name
        if await self._consumed():
            if self._none_since is not None:
                logger.info("%s has its consumer", name)
            self._none_since = None
            return True
        if self._none_since is None:
            logger.warning("%s has no consumer: this agent takes no task", name)
            self._none_since = time.monotonic()
        return False

    @property
    def cut_off(self) -> bool:
        """Whether that queue has been without it for longer than a reconnect takes."""
        since = self._none_since
        return since is not None and time.monotonic() - since >= CUT_OFF_AFTER_S


def main() -> int:
    return 0 if is_ready() else 1


if __name__ == "__main__":
    sys.exit(main())
