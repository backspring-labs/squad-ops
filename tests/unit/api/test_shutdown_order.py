"""The runtime's shutdown tells the flow executor first (#1929).

Bug caught: the executor told after the pool closes, or not at all. The pool closing and the reply
router failing its waits are what a run in flight reads as its own failure, so the executor has to
know the process is stopping before either happens.

SIP-0110 §5av (#3205): the replays this process runs are settled as interrupted in the same
window. Bug caught: the runner stopped after the pool closes, so its settlements can't be written
and each replay reads `running` until the next start's sweep.

SIP-0113 §10ak (#3535): a held-out play being waited for is asked to stop in the same window. Bug
caught: asked after the pool closes, so its worker plays on for nobody.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from squadops.api.runtime.main import _shutdown


async def test_the_executor_is_told_before_the_pool_closes_and_the_reply_waits_fail():
    order: list[str] = []
    executor = MagicMock()
    executor.begin_shutdown.side_effect = lambda: order.append("executor told")
    pool = AsyncMock()
    pool.close.side_effect = lambda: order.append("pool closed")
    router = AsyncMock()
    router.stop.side_effect = lambda: order.append("reply waits failed")
    replays = AsyncMock()
    replays.stop.side_effect = lambda: order.append("replays settled")
    held_out = AsyncMock()
    held_out.stop.side_effect = lambda: order.append("held-out plays stopped")
    state = SimpleNamespace(
        flow_executor=executor,
        pool=pool,
        reply_router=router,
        replay_runner=replays,
        held_out_evaluations=held_out,
        duty_scheduler=None,
        health_checker=None,
        reconciliation_task=None,
        campaign_sweep_task=None,
        memory_reconcile_task=None,
        engine_info_task=None,
        redis_client=None,
        log_forwarder=None,
        workflow_tracker=None,
    )

    await _shutdown(SimpleNamespace(state=state))

    assert order == [
        "executor told",
        "replays settled",
        "held-out plays stopped",
        "pool closed",
        "reply waits failed",
    ]
