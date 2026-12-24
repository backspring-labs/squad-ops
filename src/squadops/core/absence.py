"""A call to a service that may be away for a while, made by something nobody is waiting on.

A service that restarts is away for some seconds. A cycle's call made in that time failed at once, and
the run ended as the squad's failure, for the model server (#3799) and for the sandbox (#3803). So the
call waits, and one that the service took with it is made again, once.

A person's request doesn't wait: it is refused at once, and says why.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: How often a service that is away is asked again. The deploy's model server, its slowest, takes
#: about 20 s to come back.
ASK_AGAIN_SECONDS = 5.0
#: How often the log says that a call still waits.
SAY_AGAIN_SECONDS = 60.0
#: How long one absence is waited out. A service that comes back by itself is back long before it, and
#: it is half of the time a task has on the deploy (``dispatch.task_timeout``), so a call says that it
#: gave up before its task's time runs out and is read as a slow model's (#995). A call whose task was
#: already past its middle can still be. The task's next attempt then waits for itself.
GIVE_UP_SECONDS = 900.0


@dataclass(frozen=True)
class Service:
    """A service, and what its adapter raises when it can't be asked."""

    #: How the log names it: ``<name>_away``, ``<name>_back``, ``<name>_stayed_away``, ``<name>_cut``.
    name: str
    #: Nothing answers at its address, so it never had the call.
    unreachable: type[Exception]
    #: It went away with the call in hand.
    cut: type[Exception]
    #: What a call that gave up raises, from the last failure's text and the seconds waited.
    stayed_away: Callable[[str, float], Exception]


async def asked_through_an_absence[T](
    ask: Callable[[], Awaitable[T]],
    service: Service,
    *,
    who: str,
    patience: float,
    again: bool = True,
    failed: Callable[[float], None] = lambda _ms: None,
) -> tuple[T, float]:
    """``ask``'s answer, and the milliseconds the call that got it took.

    - **Nothing answers at the service's address.** It never had the call, so the call is made again
      every ``ASK_AGAIN_SECONDS``. A service still away after ``patience`` seconds raises its
      ``stayed_away``.
    - **The service went away with the call in hand.** The call is made again, once: one that brings
      its service down would do so each time. ``again`` is false for a call that isn't safe to make
      twice, and then the cut is raised.
    - **Anything else** is the call's own failure, and is raised.

    ``failed`` hears of each call that was made and failed, with its milliseconds. A wait is one such
    call, however often the service was asked in it.
    """
    cut = not again
    away_since: float | None = None
    said_at = 0.0
    while True:
        started = time.perf_counter()
        try:
            answer = await ask()
        except service.unreachable as exc:
            now = time.monotonic()
            if away_since is None:
                away_since = said_at = now
                failed(_ms_since(started))
                logger.warning("%s_away %s: waiting for it (%s)", service.name, who, exc)
            waited = now - away_since
            if waited >= patience:
                logger.error("%s_stayed_away %s after %.0f s", service.name, who, waited)
                raise service.stayed_away(str(exc), waited) from exc
            if now - said_at >= SAY_AGAIN_SECONDS:
                said_at = now
                logger.warning("%s_away %s: %.0f s so far (%s)", service.name, who, waited, exc)
            await asyncio.sleep(ASK_AGAIN_SECONDS)
        except BaseException as exc:
            failed(_ms_since(started))
            if cut or not isinstance(exc, service.cut):
                raise
            cut, away_since = True, None
            logger.warning("%s_cut %s: asked again, once (%s)", service.name, who, exc)
        else:
            if away_since is not None:
                waited = time.monotonic() - away_since
                logger.warning("%s_back %s after %.0f s", service.name, who, waited)
            return answer, _ms_since(started)


def _ms_since(started: float) -> float:
    return (time.perf_counter() - started) * 1000


__all__ = [
    "ASK_AGAIN_SECONDS",
    "GIVE_UP_SECONDS",
    "SAY_AGAIN_SECONDS",
    "Service",
    "asked_through_an_absence",
]
