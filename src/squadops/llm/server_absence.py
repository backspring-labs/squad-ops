"""A cycle's model call goes on once its server is back (#3799, SIP-0111 §9zb).

A model server that restarts is away for some seconds: its container comes back by itself. A call
made in that time failed at once, and so did the retry and the correction behind it. The run ended
within a tenth of a second, on the record as the squad's own failure. Nobody waits on a cycle's
call, so it can wait.

Only the calls of a cycle's handlers ask through here, by ``_llm_call``, the one path they take. A
replay runs those handlers, so its authorings wait too, and one whose server stayed away ends the
replay. A person's chat turn doesn't ask through here, since the person waits. It is told at once.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from squadops.llm.exceptions import LLMCallCutError, LLMServerAwayError, LLMUnreachableError

logger = logging.getLogger(__name__)

#: How often a server that is away is asked again. The deploy's takes about 20 s to come back.
ASK_AGAIN_SECONDS = 5.0
#: How often the log says that a call still waits.
SAY_AGAIN_SECONDS = 60.0
#: How long one absence is waited out. A server that comes back by itself is back long before it, and
#: it is half of the time a task has on the deploy (``dispatch.task_timeout``), so a call says that it
#: gave up before its task's time runs out and is read as a slow model's (#995). A call whose task was
#: already past its middle can still be. The task's next attempt then waits for itself.
GIVE_UP_SECONDS = 900.0


async def asked_through_an_absence[T](
    ask: Callable[[], Awaitable[T]],
    *,
    failed: Callable[[float], None],
    who: str,
    patience: float,
) -> tuple[T, float]:
    """``ask``'s answer, and the milliseconds the call that got it took.

    - **Nothing answers at the server's address** (``LLMUnreachableError``). The server never had the
      call, so it is made again every ``ASK_AGAIN_SECONDS``. A server still away after ``patience``
      seconds raises :class:`LLMServerAwayError`.
    - **The server went away with the call in hand** (``LLMCallCutError``). It is made again, once. A
      prompt that brings its server down would do so each time.
    - **Anything else** is the call's own failure, and is raised.

    ``failed`` hears of each call that was made and failed, with its milliseconds (SIP-0108 §4.1). A
    wait is one such call, however often the server was asked in it.
    """
    cut = False
    away_since: float | None = None
    said_at = 0.0
    while True:
        started = time.perf_counter()
        try:
            answer = await ask()
        except LLMUnreachableError as exc:
            now = time.monotonic()
            if away_since is None:
                away_since = said_at = now
                failed(_ms_since(started))
                logger.warning("model_server_away %s: waiting for it (%s)", who, exc)
            waited = now - away_since
            if waited >= patience:
                logger.error("model_server_stayed_away %s after %.0f s", who, waited)
                raise LLMServerAwayError(str(exc), waited_seconds=waited) from exc
            if now - said_at >= SAY_AGAIN_SECONDS:
                said_at = now
                logger.warning("model_server_away %s: %.0f s so far (%s)", who, waited, exc)
            await asyncio.sleep(ASK_AGAIN_SECONDS)
        except BaseException as exc:
            failed(_ms_since(started))
            if cut or not isinstance(exc, LLMCallCutError):
                raise
            cut, away_since = True, None
            logger.warning("model_call_cut %s: asked again, once (%s)", who, exc)
        else:
            if away_since is not None:
                waited = time.monotonic() - away_since
                logger.warning("model_server_back %s after %.0f s", who, waited)
            return answer, _ms_since(started)


def _ms_since(started: float) -> float:
    return (time.perf_counter() - started) * 1000


__all__ = [
    "ASK_AGAIN_SECONDS",
    "GIVE_UP_SECONDS",
    "SAY_AGAIN_SECONDS",
    "asked_through_an_absence",
]
