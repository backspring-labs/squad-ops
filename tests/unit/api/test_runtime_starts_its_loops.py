"""The runtime starts every background loop its shutdown stops (#3356).

A loop that is written and never started says nothing: no error, no log line, only a figure that
stays empty or a sweep that never runs. Its own test enters at the loop, so it can't see that.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from squadops.api.runtime import main as runtime_main
from tests.unit.api.test_runtime_opens_no_amqp_connection_of_its_own import _SUBSYSTEMS

pytestmark = [pytest.mark.domain_api]

_LOOPS = {
    "campaign_sweep_task": "_sweep_campaigns",
    "memory_reconcile_task": "_reconcile_memory",
    "engine_info_task": "_report_engine",
}


async def test_startup_starts_each_loop_and_shutdown_stops_it(monkeypatch):
    """Driven through ``_startup`` and ``_stop_work``, every subsystem stubbed and every loop one
    that never ends. Bugs caught: a loop not started, started on another app's state, or left
    running when the runtime stops, where it reads a pool that has closed."""
    started: dict[str, object] = {}

    def never_ending(name):
        async def loop(state):
            started[name] = state
            await asyncio.Event().wait()

        return loop

    monkeypatch.setattr(runtime_main, "create_pool", AsyncMock(return_value=MagicMock()))
    monkeypatch.setattr(runtime_main, "_init_memory", MagicMock())
    for name in _SUBSYSTEMS:
        monkeypatch.setattr(runtime_main, name, AsyncMock())
    for loop in _LOOPS.values():
        monkeypatch.setattr(runtime_main, loop, never_ending(loop))
    state = SimpleNamespace(
        **dict.fromkeys(runtime_main._STATE_SLOTS), config=MagicMock(), flow_executor=None
    )

    await runtime_main._startup(SimpleNamespace(state=state))
    await asyncio.sleep(0)
    assert started == dict.fromkeys(_LOOPS.values(), state)

    await runtime_main._stop_work(state)
    loops = [getattr(state, slot) for slot in _LOOPS]
    ended = await asyncio.wait_for(asyncio.gather(*loops, return_exceptions=True), timeout=5)
    assert [type(e) for e in ended] == [asyncio.CancelledError] * len(_LOOPS)
