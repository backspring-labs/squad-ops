"""An agent's readiness mark, as its container's health check reads it (#1691).

What bug would these catch? The one #1691 found: a health check that passes whether or not the
agent started — ``compose up --wait`` returned on it while every agent restart-looped on the #352
startup guard, and the deploy reported healthy. So: a refused start must never read as ready,
not even from the mark its predecessor left; a running agent must read as ready; one that
stopped looping must stop reading as ready.

And #3786's: an agent whose queue the broker no longer hands it went on reading healthy and
``online``, so a cycle was sent tasks that nothing took. An agent reports itself only while it
takes tasks.
"""

from __future__ import annotations

import asyncio
import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI

from adapters.cycles.memory_deploy_registry import MemoryDeployRegistry
from adapters.observability.healthcheck_http import HealthCheckHttpReporter
from squadops.agents import readiness
from squadops.api.routes import agent_status
from squadops.api.runtime.health_checker import HealthChecker
from squadops.ports.comms.noop import NoOpQueuePort
from squadops.ports.comms.queue import SubscriptionHandle

pytestmark = [pytest.mark.domain_agents]


@pytest.fixture
def mark_file(tmp_path, monkeypatch):
    path = tmp_path / "ready"
    monkeypatch.setattr(readiness, "READY_FILE", path)
    return path


@pytest.mark.parametrize(
    ("age_seconds", "interval", "ready"),
    [
        (None, "30", False),
        (10, "30", True),
        (100, "30", False),
        (100, "60", True),
    ],
    ids=["never marked", "fresh", "stale: three heartbeats missed", "a longer interval ages later"],
)
def test_ready_is_a_mark_fresher_than_three_heartbeats(
    mark_file, monkeypatch, age_seconds, interval, ready
):
    monkeypatch.setenv(readiness.HEARTBEAT_INTERVAL_ENV, interval)
    if age_seconds is not None:
        readiness.mark()
        then = time.time() - age_seconds
        os.utime(mark_file, (then, then))

    assert readiness.is_ready() is ready
    assert readiness.main() == (0 if ready else 1)


def _runner():
    from squadops.agents.entrypoint import AgentRunner

    runner = AgentRunner.__new__(AgentRunner)
    runner.agent_id = "neo"
    runner._log_forwarder = None
    runner._service_token_client = None
    runner._shutdown_event = asyncio.Event()
    return runner


async def test_a_start_the_startup_guard_refuses_never_reads_as_ready(mark_file):
    """Wiring, entered at ``AgentRunner.start`` with a mark a previous process in the same
    container left. Bug this catches: the #1691 loop — the #352 guard refuses the start and the
    container still reads healthy, from its predecessor's mark or from nothing at all."""
    readiness.mark()
    runner = _runner()
    runner._create_log_forwarder = AsyncMock(return_value=MagicMock(aclose=AsyncMock()))
    runner._create_heartbeat_reporter = MagicMock()
    runner._create_system = AsyncMock(
        side_effect=RuntimeError(
            "Prompt registry unavailable: langfuse — 19 shipped prompt asset(s)"
        )
    )

    with (
        patch("squadops.agents.entrypoint.load_config", return_value=MagicMock()),
        pytest.raises(RuntimeError, match="Prompt registry unavailable"),
    ):
        await runner.start()

    assert readiness.is_ready() is False
    assert not mark_file.exists()


class _Queue(NoOpQueuePort):
    """An agent's broker: whether it opens the agent's queues, and whether it counts a consumer on
    the one that brings its tasks. It always counts the control queue's."""

    def __init__(self, consumed: bool | None = True) -> None:
        super().__init__()
        self.opens = asyncio.Event()
        self.opens.set()
        self.consumed = consumed

    async def ensure_queue(self, queue_name: str) -> None:
        await self.opens.wait()

    async def subscribe(self, queue_name, *, on_message, ack_policy) -> SubscriptionHandle:
        return SubscriptionHandle(asyncio.create_task(asyncio.Event().wait()), queue_name)

    async def has_consumer(self, queue_name: str) -> bool | None:
        return self.consumed if queue_name.endswith("_comms") else True

    async def close(self) -> None:
        """The agent closes its connection as it stops."""


async def _until(what, within: float = 5.0) -> None:
    async with asyncio.timeout(within):
        while not what():
            await asyncio.sleep(0.001)


async def test_an_agent_reports_itself_once_it_takes_tasks_and_not_before(mark_file):
    """Wiring, entered at ``_consume_tasks``, which ``start`` awaits once the system bootstrapped.
    Bugs this catches: the mark written somewhere a started agent never reaches, so every agent
    reads unhealthy and the deploy refuses a stack that works; and an agent that reads ready, and
    says ``READY``, while the broker hasn't opened its queue (#3786)."""
    runner, queue, sent = _runner(), _Queue(), []
    runner.role, runner._queue = "dev", queue
    queue.opens.clear()

    async def _heartbeat():
        sent.append(runner._lifecycle_state)

    runner._send_heartbeat = _heartbeat
    consuming = asyncio.create_task(runner._consume_tasks())
    await asyncio.sleep(0.05)
    before = (readiness.is_ready(), list(sent))
    queue.opens.set()
    await _until(lambda: sent)

    assert before == (False, [])
    assert (readiness.is_ready(), sent) == (True, ["READY"])

    runner._shutdown_event.set()
    await consuming


@pytest.mark.parametrize(
    ("turns", "cut_off"),
    [
        ([(0, True), (30, True)], [False, False]),
        ([(0, True), (30, False), (89, False), (90, False)], [False, False, False, True]),
        ([(0, False), (30, True), (60, False), (119, False), (120, False)], [0, 0, 0, 0, 1]),
        ([(0, False), (60, False), (90, True)], [False, True, False]),
        ([(0, None), (600, None)], [False, False]),
    ],
    ids=[
        "consumed",
        "without its consumer for a minute",
        "the minute starts again once it is back",
        "back after it was cut off",
        "a provider with nothing to count",
    ],
)
async def test_an_agent_is_cut_off_once_its_queue_had_no_consumer_for_a_minute(
    monkeypatch, turns, cut_off
):
    """Bugs this catches: a reconnect of a few seconds told as an outage; an outage told never,
    or for good once it is over."""
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(readiness, "time", SimpleNamespace(monotonic=lambda: clock.now))
    queue = _Queue()
    subscription = await queue.subscribe("neo_comms", on_message=None, ack_policy=None)
    watch = readiness.QueueWatch(queue, subscription)
    said = []
    for at, consumed in turns:
        clock.now, queue.consumed = float(at), consumed
        said.append(await watch.cut_off())
    await subscription.cancel()

    assert said == [bool(c) for c in cut_off]


async def test_a_consumer_this_process_no_longer_serves_is_none(monkeypatch):
    """#3787. Bug this catches: the broker's count taken alone. The client restored the consumer
    of a subscription that had ended, so the broker counted one and nothing took its tasks."""
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(readiness, "time", SimpleNamespace(monotonic=lambda: clock.now))
    queue = _Queue(consumed=True)
    subscription = await queue.subscribe("neo_comms", on_message=None, ack_policy=None)
    watch = readiness.QueueWatch(queue, subscription)
    await subscription.cancel()

    first = await watch.cut_off()
    clock.now = readiness.CUT_OFF_AFTER_S

    assert (first, await watch.cut_off()) == (False, True)


async def test_an_agent_cut_off_from_its_queue_is_stored_as_degraded(mark_file, monkeypatch):
    """Wiring, entered at ``_consume_tasks``: the real loop and reporter post into the real route,
    and the real health checker writes the runtime state that ``GET /health/agents``, the CLI and
    the console read. Bug this catches (#3786): the agent's container and its heartbeats both
    said that it was well while nothing took its tasks."""
    monkeypatch.setattr(readiness, "CUT_OFF_AFTER_S", 0.05)
    monkeypatch.setattr(readiness, "heartbeat_interval_seconds", lambda: 0.01)
    monkeypatch.setattr(readiness, "mark", lambda: mark_file.write_text("marked"))
    stored: list[str] = []
    state = MagicMock()
    state.update_heartbeat = AsyncMock(
        side_effect=lambda agent_id, *, runtime_status: stored.append(runtime_status)
    )
    conn = AsyncMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    checker = HealthChecker(
        pg_pool=MagicMock(acquire=MagicMock(return_value=conn)),
        config=MagicMock(),
        runtime_state=state,
        deploy_registry=MemoryDeployRegistry(),
    )
    app = FastAPI()
    app.include_router(agent_status.router)
    into_the_app, real_client = httpx.ASGITransport(app=app), httpx.AsyncClient
    runner, queue = _runner(), _Queue()
    runner.role, runner._queue = "dev", queue

    with (
        patch.object(agent_status, "_get_health_checker", return_value=checker),
        patch(
            "adapters.observability.healthcheck_http.httpx.AsyncClient",
            side_effect=lambda **kw: real_client(transport=into_the_app, **kw),
        ),
    ):
        runner._heartbeat_reporter = HealthCheckHttpReporter(
            base_url="http://runtime-api:8001", fail_silently=False
        )
        consuming = asyncio.create_task(runner._consume_tasks())
        await _until(lambda: "online" in stored and mark_file.exists())

        queue.consumed = False
        await _until(lambda: "degraded" in stored)
        mark_file.unlink()
        told = len(stored)
        await _until(lambda: len(stored) >= told + 3)
        while_cut_off = (set(stored[told:]), mark_file.exists())

        queue.consumed = True
        await _until(lambda: stored[-1] == "online" and mark_file.exists())
        runner._shutdown_event.set()
        await consuming
        await runner._heartbeat_task

    assert while_cut_off == ({"degraded"}, False)
