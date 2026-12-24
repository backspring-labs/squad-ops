"""A cycle's model call while its server is away (#3799, SIP-0111 §9zb).

What bug would these catch? A wait that never ends or ends the run at once, a call that brings its
server down asked for ever, a failure that is the call's own waited on, and a task's usage that
counts each poll of an absent server as a model call.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from squadops.core import absence
from squadops.core.absence import ASK_AGAIN_SECONDS
from squadops.llm.exceptions import (
    LLMCallCutError,
    LLMConnectionError,
    LLMContextOverflowError,
    LLMServerAwayError,
    LLMTimeoutError,
    LLMUnreachableError,
)
from squadops.llm.server_absence import asked_through_an_absence

pytestmark = [pytest.mark.domain_capabilities]

_AWAY = LLMUnreachableError("nothing answers")
_CUT = LLMCallCutError("the stream ended")


class _Clock:
    """Time that passes only while a wait sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def perf_counter(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(absence, "time", clock)
    monkeypatch.setattr(absence, "asyncio", SimpleNamespace(sleep=clock.sleep))
    return clock


class _Server:
    """What each ask in turn meets: an error, or the answer."""

    def __init__(self, *meets) -> None:
        self.meets = list(meets)
        self.asked = 0
        self.failed: list[float] = []

    async def ask(self):
        self.asked += 1
        met = self.meets.pop(0) if len(self.meets) > 1 else self.meets[0]
        if isinstance(met, BaseException):
            raise met
        return met

    def call(self, patience: float = 900.0):
        return asked_through_an_absence(
            self.ask, failed=self.failed.append, who="design task=t1", patience=patience
        )


async def test_an_absent_server_is_asked_until_it_answers_and_counts_as_one_failed_call(clock):
    server = _Server(_AWAY, _AWAY, _AWAY, _AWAY, "the answer")

    answer, took_ms = await server.call()

    assert answer == "the answer"
    assert clock.slept == [ASK_AGAIN_SECONDS] * 4
    assert len(server.failed) == 1, "a poll of an absent server is no model call"
    assert took_ms == 0.0, "the wait isn't the answered call's time"


async def test_a_server_that_stays_away_is_given_up_with_how_long(clock):
    server = _Server(_AWAY)

    with pytest.raises(LLMServerAwayError, match="nothing answers, away for 60 s") as raised:
        await server.call(patience=60.0)

    assert raised.value.evidence() == {
        "reason": "model_server_away",
        "waited_seconds": 60,
        "message": "nothing answers, away for 60 s",
    }
    assert server.asked == 60 / ASK_AGAIN_SECONDS + 1
    assert len(server.failed) == 1


async def test_with_no_patience_an_absent_server_is_asked_once(clock):
    server = _Server(_AWAY, "too late")

    with pytest.raises(LLMServerAwayError):
        await server.call(patience=0.0)

    assert (server.asked, clock.slept) == (1, [])


async def test_a_call_cut_in_the_middle_is_asked_again_once_and_waits_for_the_server(clock):
    server = _Server(_CUT, _AWAY, _AWAY, "the answer")

    answer, _ = await server.call()

    assert answer == "the answer"
    assert len(server.failed) == 2, "the cut call, and the refused one"


async def test_a_call_that_is_cut_twice_fails(clock):
    """A prompt that brings its server down would do so for ever."""
    server = _Server(_CUT, _AWAY, _CUT, "never asked for")

    with pytest.raises(LLMCallCutError):
        await server.call()

    assert server.asked == 3


async def test_each_absence_has_its_own_patience(clock):
    """Bug caught: the second absence of one call given up on the first one's clock."""
    server = _Server(*[_AWAY] * 10, _CUT, *[_AWAY] * 10, "the answer")

    answer, _ = await server.call(patience=60.0)

    assert answer == "the answer"


@pytest.mark.parametrize(
    "error",
    [
        LLMTimeoutError("a silent server"),
        LLMConnectionError("refused the key"),
        LLMContextOverflowError("too long"),
        ValueError("no such control"),
    ],
    ids=lambda e: type(e).__name__,
)
async def test_any_other_failure_is_the_calls_own(clock, error):
    server = _Server(error, "never asked for")

    with pytest.raises(type(error)):
        await server.call()

    assert (server.asked, len(server.failed)) == (1, 1)


async def test_cancelling_the_task_ends_its_wait():
    """A cancelled run's task doesn't hold its agent while the server is away. On the real clock."""
    server = _Server(_AWAY)
    call = asyncio.create_task(server.call())
    await asyncio.sleep(0.05)
    call.cancel()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(call, timeout=2)
    assert len(server.failed) == 1


async def test_the_log_says_who_waits_and_that_it_ended(clock, caplog):
    """Once at the start, then about once a minute, then at the end: a wait of some minutes that
    says nothing reads as a hung agent, and one line per poll buries the rest of the log."""
    server = _Server(*[_AWAY] * 30, "the answer")

    with caplog.at_level(logging.WARNING, logger=absence.__name__):
        await server.call()

    said = [r.getMessage() for r in caplog.records]
    assert [m.split()[0] for m in said] == ["model_server_away"] * 3 + ["model_server_back"]
    assert all("design task=t1" in m for m in said)
    assert said[-1].endswith("after 150 s")
