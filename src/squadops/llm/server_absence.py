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

from collections.abc import Awaitable, Callable

from squadops.core import absence
from squadops.core.absence import GIVE_UP_SECONDS
from squadops.llm.exceptions import LLMCallCutError, LLMServerAwayError, LLMUnreachableError

MODEL_SERVER = absence.Service(
    name="model_server",
    unreachable=LLMUnreachableError,
    cut=LLMCallCutError,
    stayed_away=lambda said, waited: LLMServerAwayError(said, waited_seconds=waited),
)


async def asked_through_an_absence[T](
    ask: Callable[[], Awaitable[T]],
    *,
    failed: Callable[[float], None],
    who: str,
    patience: float,
) -> tuple[T, float]:
    """``ask``'s answer, and the milliseconds the call that got it took, by the rule every service a
    cycle calls has (:func:`squadops.core.absence.asked_through_an_absence`). A server that stayed
    away raises :class:`LLMServerAwayError`, and each failed call is one of the task's (SIP-0108
    §4.1)."""
    return await absence.asked_through_an_absence(
        ask, MODEL_SERVER, failed=failed, who=who, patience=patience
    )


__all__ = ["GIVE_UP_SECONDS", "MODEL_SERVER", "asked_through_an_absence"]
