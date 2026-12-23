"""How long a run's tasks took, added up and end to end (#3356): the arithmetic, the one seam every
dispatch goes through, and the row it is kept in."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from squadops.cycles.llm_usage import RunUsageAccumulator
from squadops.cycles.run_loop_summary import RunLoopSummary
from squadops.cycles.task_times import TaskTimes
from squadops.tasks.models import TaskResult
from tests.unit.cycles.test_llm_usage import _envelope


@pytest.mark.parametrize(
    ("spans", "expected"),
    [
        ([], TaskTimes(0, 0.0, 0.0)),
        # One after another, with a gap: the gap is in neither figure.
        ([(0, 10), (15, 25)], TaskTimes(2, 20.0, 20.0)),
        # One begins the moment another ends: it follows it.
        ([(0, 10), (10, 12)], TaskTimes(2, 12.0, 12.0)),
        # Side by side: a minute each, a minute end to end.
        ([(0, 60), (0, 60)], TaskTimes(2, 120.0, 60.0)),
        # The longest chain is (5, 20) then (20, 30), not the one with the most tasks in it.
        ([(0, 10), (5, 20), (10, 12), (20, 30)], TaskTimes(4, 37.0, 25.0)),
        # One long task that others ran beside is the whole chain, though another ended last.
        ([(0, 10), (12, 20), (1, 90), (85, 95)], TaskTimes(4, 117.0, 89.0)),
    ],
    ids=["none", "in-turn", "back-to-back", "side-by-side", "longest-chain", "one-long-task"],
)
def test_the_critical_path_is_the_longest_chain_of_tasks_that_ran_in_turn(spans, expected):
    """Bugs caught: the elapsed time from first to last given as the path (it holds the gaps), a
    chain through two tasks that overlapped, or a figure that depends on the order the replies
    came back in."""
    assert TaskTimes.of(spans) == expected
    assert TaskTimes.of(reversed(spans)) == expected


@pytest.fixture
def timed(reply_router, monkeypatch):
    """The dispatcher on a clock that a task's wait for its reply moves: ``takes`` is the seconds
    each task's reply takes, and an exception is raised once they have passed."""
    from squadops.execution import task_dispatcher

    clock = SimpleNamespace(now=100.0, time=lambda: 0.0)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(task_dispatcher, "time", clock)
    dispatcher = task_dispatcher.TaskDispatcher(
        queue=reply_router.bind(AsyncMock()), reply_router=reply_router, task_timeout=5.0
    )
    takes: dict[str, tuple[float, Exception | None]] = {}

    async def reply(envelope, run_id):
        seconds, error = takes[envelope.task_id]
        clock.now += seconds
        if error is not None:
            raise error
        return TaskResult(task_id=envelope.task_id, status="SUCCEEDED")

    monkeypatch.setattr(dispatcher, "_publish_and_await", reply)
    return dispatcher, takes, clock


async def test_every_dispatch_of_a_run_is_timed_a_failed_one_too_and_taken_once(timed):
    """Entry point: ``TaskDispatcher.dispatch_task``, the one path every dispatch takes. Bugs
    caught: the time of a task that timed out left out (it is often the run's longest), the time
    between two dispatches counted as a task's, another run's tasks counted in, or the times never
    released and so carried into the next run of that id."""
    dispatcher, takes, clock = timed
    takes.update({"t-1": (30, None), "t-2": (400, TimeoutError("no reply")), "t-other": (7, None)})

    await dispatcher.dispatch_task(_envelope("t-1"), "run_a")
    clock.now += 1000
    with pytest.raises(TimeoutError):
        await dispatcher.dispatch_task(_envelope("t-2"), "run_a")
    await dispatcher.dispatch_task(_envelope("t-other"), "run_b")

    assert dispatcher.take_run_facts("run_a").task_times == TaskTimes(2, 430.0, 430.0)
    assert dispatcher.take_run_facts("run_a").task_times == TaskTimes(0, 0.0, 0.0)
    assert dispatcher.take_run_facts("run_b").task_times == TaskTimes(1, 7.0, 7.0)


def test_a_row_from_before_the_times_reads_back_as_it_was_written():
    """An assessment's identity is computed over the row. Bugs caught: the field written as null
    into every old row's canonical form, which moves each recorded identity; an old row read as a
    run whose tasks took no time; or the field lost on the way back from the store."""
    old = RunLoopSummary(run_id="r", usage=RunUsageAccumulator().summary()).to_dict()
    times = TaskTimes(3, 107.0, 89.0)

    assert "task_times" not in old
    assert RunLoopSummary.from_dict(old).task_times is None
    assert RunLoopSummary.from_dict(old).to_dict() == old
    assert RunLoopSummary.from_dict({**old, "task_times": times.to_dict()}).task_times == times
