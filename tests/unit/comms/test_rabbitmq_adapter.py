"""Unit tests for RabbitMQAdapter cache-recovery and consume_blocking.

Targets the stale-Queue-cache and consumer-tag-churn bugs that caused
``cycle_results_*`` replies to be lost during long waits (see fix branch
``fix/cycle-results-channel-recovery``). Uses MagicMock-backed channels so
no broker is required.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import aio_pika
import pytest

import adapters.comms.rabbitmq as rabbitmq_mod
from adapters.comms.rabbitmq import QueueError, RabbitMQAdapter
from squadops.comms.queue_message import QueueMessage
from squadops.cycles.failure_attribution import TerminalKind
from squadops.execution.reply_router import ReplyRouter
from squadops.execution.run_completion import resolve_terminal_outcome
from squadops.ports.comms.queue import REPLY_QUEUE_DECLARE_ARGS, AckPolicy

pytestmark = [pytest.mark.unit]


def _make_adapter_with_channel(channel_obj) -> RabbitMQAdapter:
    """Build an adapter with pre-wired connection/channel mocks."""
    adapter = RabbitMQAdapter(url="amqp://test", namespace=None)
    conn = MagicMock()
    conn.is_closed = False
    adapter._connection = conn
    adapter._channel = channel_obj
    return adapter


class TestQueueCacheInvalidation:
    """Cached Queue handles are bound to a channel; if the channel is
    swapped (RobustChannel reconnect) the cache must re-declare."""

    async def test_get_queue_redeclares_when_channel_changes(self) -> None:
        """Regression: a cached Queue tied to a closed channel produced
        ``Channel was not opened`` even after RobustChannel reconnected.
        ``_get_queue`` must detect the channel swap and re-declare."""
        ch1 = MagicMock()
        ch1.is_closed = False
        old_queue = MagicMock()
        old_queue.channel = ch1
        ch1.declare_queue = AsyncMock(return_value=old_queue)

        adapter = _make_adapter_with_channel(ch1)
        first = await adapter._get_queue("cycle_results_run_x")
        assert first is old_queue
        ch1.declare_queue.assert_awaited_once()

        # Simulate RobustChannel reconnect: the adapter now holds a fresh
        # channel object. The cached queue is bound to the old one.
        ch2 = MagicMock()
        ch2.is_closed = False
        new_queue = MagicMock()
        new_queue.channel = ch2
        ch2.declare_queue = AsyncMock(return_value=new_queue)
        adapter._channel = ch2

        second = await adapter._get_queue("cycle_results_run_x")

        assert second is new_queue
        ch2.declare_queue.assert_awaited_once_with("cycle_results_run_x", durable=True)

    async def test_invalidate_queue_drops_cached_handle(self) -> None:
        """``invalidate_queue`` must remove the cached Queue so the next
        ``_get_queue`` call re-declares — the recovery hook used by long-
        running poll loops after a transient channel error."""
        ch = MagicMock()
        ch.is_closed = False
        original = MagicMock()
        original.channel = ch
        replacement = MagicMock()
        replacement.channel = ch
        ch.declare_queue = AsyncMock(side_effect=[original, replacement])

        adapter = _make_adapter_with_channel(ch)
        first = await adapter._get_queue("reply_q")
        assert first is original

        await adapter.invalidate_queue("reply_q")

        # After invalidation, next call must re-declare and return the new handle.
        second = await adapter._get_queue("reply_q")
        assert second is replacement
        assert ch.declare_queue.await_count == 2

    async def test_invalidate_queue_unknown_name_is_noop(self) -> None:
        """Invalidating a queue that was never cached must not raise — recovery
        paths can call this defensively."""
        ch = MagicMock()
        ch.is_closed = False
        adapter = _make_adapter_with_channel(ch)

        # Must not raise, even though no cache entry exists.
        await adapter.invalidate_queue("never_cached")
        assert "never_cached" not in adapter._queues


class TestEnsureQueue:
    """``ensure_queue`` eagerly declares a queue the adapter would otherwise
    only create lazily on first consume — needed for ``{agent_id}_replies``
    reply queues, which agents publish to but never consume from (SIP-0094)."""

    async def test_a_refused_first_connection_is_told_as_the_queues_failure(
        self, monkeypatch
    ) -> None:
        """#3794, entered at the reply router: a run's first question to RabbitMQ. Bug caught: the
        client library's own error leaving the adapter, so that the run it ended was recorded as
        failed by something else than the infrastructure (#1824)."""
        refused = AsyncMock(side_effect=aio_pika.exceptions.AMQPConnectionError("refused"))
        monkeypatch.setattr(rabbitmq_mod.aio_pika, "connect_robust", refused)
        router = ReplyRouter(RabbitMQAdapter(url="amqp://nowhere"))

        with pytest.raises(QueueError, match="neo_replies: refused") as told:
            await router.ensure_subscribed("neo")

        ended = resolve_terminal_outcome(told.value, "run_1")
        assert ended.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED

    async def test_declares_with_shared_args(self) -> None:
        """``ensure_queue`` declares the named queue using the single-sourced
        ``REPLY_QUEUE_DECLARE_ARGS`` — not a hardcoded arg set that could drift
        and trip a durable-queue ``PRECONDITION_FAILED`` redeclare."""
        ch = MagicMock()
        ch.is_closed = False
        declared = MagicMock()
        declared.channel = ch
        ch.declare_queue = AsyncMock(return_value=declared)

        adapter = _make_adapter_with_channel(ch)
        await adapter.ensure_queue("neo_replies")

        ch.declare_queue.assert_awaited_once_with("neo_replies", **REPLY_QUEUE_DECLARE_ARGS)

    async def test_replies_and_comms_declare_with_identical_args(self) -> None:
        """D3 single-source invariant: the reply queue and the comms queue must
        be declared with byte-identical args. A drift between the two paths is
        exactly what causes the broker to reject a durable redeclare."""
        ch = MagicMock()
        ch.is_closed = False

        def _fresh_queue(name, **_kw):
            q = MagicMock()
            q.channel = ch
            q.name = name
            return q

        ch.declare_queue = AsyncMock(side_effect=_fresh_queue)

        adapter = _make_adapter_with_channel(ch)
        await adapter.ensure_queue("neo_replies")  # reply queue path
        await adapter._get_queue("neo_comms")  # comms queue path

        results_call, comms_call = ch.declare_queue.await_args_list
        assert results_call.args == ("neo_replies",)
        assert comms_call.args == ("neo_comms",)
        assert results_call.kwargs == comms_call.kwargs == REPLY_QUEUE_DECLARE_ARGS

    async def test_redeclares_after_channel_swap(self) -> None:
        """Edge: after a RobustChannel reconnect the reply queue is cached on a
        dead channel. ``ensure_queue`` must re-declare on the live channel — the
        stale-handle failure class SIP-0094 eliminates."""
        ch1 = MagicMock()
        ch1.is_closed = False
        q1 = MagicMock()
        q1.channel = ch1
        ch1.declare_queue = AsyncMock(return_value=q1)

        adapter = _make_adapter_with_channel(ch1)
        await adapter.ensure_queue("neo_replies")
        ch1.declare_queue.assert_awaited_once()

        # RobustChannel reconnect: adapter now holds a fresh channel.
        ch2 = MagicMock()
        ch2.is_closed = False
        q2 = MagicMock()
        q2.channel = ch2
        ch2.declare_queue = AsyncMock(return_value=q2)
        adapter._channel = ch2

        await adapter.ensure_queue("neo_replies")
        ch2.declare_queue.assert_awaited_once_with("neo_replies", **REPLY_QUEUE_DECLARE_ARGS)


class TestPrefetchQos:
    """#323: an adapter constructed with ``prefetch_count`` must apply it as
    channel QoS so a persistent push consumer is handed one unacked message
    at a time."""

    @staticmethod
    def _connect(adapter: RabbitMQAdapter) -> MagicMock:
        """Wire a live mock connection that yields a fresh mock channel."""
        ch = MagicMock()
        ch.is_closed = False
        ch.set_qos = AsyncMock()
        conn = MagicMock()
        conn.is_closed = False
        conn.channel = AsyncMock(return_value=ch)
        adapter._connection = conn
        return ch

    async def test_prefetch_applied_on_channel_creation(self) -> None:
        """Bug caught: dropping the set_qos call silently reverts to unbounded
        prefetch — the broker flushes the whole queue into the consumer's
        client-side buffer, and an agent dying mid-task takes every buffered
        message with it."""
        adapter = RabbitMQAdapter(url="amqp://test", prefetch_count=1)
        ch = self._connect(adapter)

        await adapter._ensure_connection()

        ch.set_qos.assert_awaited_once_with(prefetch_count=1)

    async def test_no_prefetch_leaves_qos_untouched(self) -> None:
        """Default construction must not impose QoS on the shared channel —
        existing publish-only and reply-subscriber users keep broker-default
        delivery."""
        adapter = RabbitMQAdapter(url="amqp://test")
        ch = self._connect(adapter)

        await adapter._ensure_connection()

        ch.set_qos.assert_not_awaited()


class TestConsumeBlockingErrorWrapping:
    """``consume_blocking`` must wrap broker errors in QueueError so callers
    can recover (invalidate cache, retry) instead of crashing on raw
    aio_pika exceptions."""

    async def test_raises_queue_error_on_broker_failure(self) -> None:
        """If the underlying channel/iterator raises mid-consume, the caller
        sees a typed ``QueueError`` — not a leaky aio_pika exception."""
        ch = MagicMock()
        ch.is_closed = False
        broken_queue = MagicMock()
        broken_queue.channel = ch
        broken_queue.name = "reply_q"

        # Raise a realistic broker-side error from iterator setup.
        def explode(*_a, **_kw):
            raise RuntimeError("Channel was not opened")

        broken_queue.iterator = explode
        ch.declare_queue = AsyncMock(return_value=broken_queue)

        adapter = _make_adapter_with_channel(ch)

        with pytest.raises(QueueError) as exc_info:
            await adapter.consume_blocking("reply_q", timeout=0.05, max_messages=1)

        assert "Channel was not opened" in str(exc_info.value)


class TestPublishRetry:
    """#245: ``publish()`` must survive a connection/channel drop inside
    ``connect_robust``'s reconnect window — bounded retry with backoff, dropping
    the stale Queue handle between tries (mirrors the consume-side recovery) —
    instead of failing the first attempt and losing the message."""

    @staticmethod
    def _publish_adapter(publish_side_effect) -> tuple[RabbitMQAdapter, MagicMock, MagicMock]:
        """Adapter whose only live transport is ``default_exchange.publish``;
        connection/declare/invalidate are stubbed so no broker is needed."""
        ch = MagicMock()
        ch.is_closed = False
        ch.default_exchange.publish = AsyncMock(side_effect=publish_side_effect)
        adapter = _make_adapter_with_channel(ch)

        queue = MagicMock()
        queue.name = "comms.work"
        adapter._ensure_connection = AsyncMock()
        adapter._get_queue = AsyncMock(return_value=queue)
        adapter.invalidate_queue = AsyncMock()
        return adapter, ch, queue

    async def test_recovers_after_transient_channel_drop(self, monkeypatch) -> None:
        """Regression: a publish that hit a dropped channel raised ``QueueError``
        with no retry, losing the message. It must invalidate the stale queue,
        reconnect, and re-publish — succeeding on the second attempt."""
        monkeypatch.setattr(rabbitmq_mod.asyncio, "sleep", AsyncMock())
        adapter, ch, _ = self._publish_adapter([RuntimeError("Channel was not opened"), None])

        await adapter.publish("work", '{"x": 1}')

        # Two transport sends: the dropped one, then the recovered one.
        assert ch.default_exchange.publish.await_count == 2
        # Stale handle dropped exactly once (after the failed attempt).
        adapter.invalidate_queue.assert_awaited_once_with("work")

    async def test_raises_queue_error_after_exhausting_retries(self, monkeypatch) -> None:
        """A persistent broker failure is retried the bounded number of times,
        then surfaced as a typed ``QueueError`` chaining the underlying cause —
        never an infinite loop, never a leaky aio_pika exception."""
        monkeypatch.setattr(rabbitmq_mod.asyncio, "sleep", AsyncMock())
        adapter, ch, _ = self._publish_adapter(RuntimeError("broker down"))

        with pytest.raises(QueueError, match="broker down"):
            await adapter.publish("work", "{}")

        assert ch.default_exchange.publish.await_count == rabbitmq_mod._PUBLISH_MAX_ATTEMPTS

    async def test_first_attempt_success_does_not_retry(self) -> None:
        """The happy path must publish exactly once and never invalidate the
        queue — guards against a regression where the loop always retries."""
        adapter, ch, _ = self._publish_adapter([None])

        await adapter.publish("work", "{}")

        ch.default_exchange.publish.assert_awaited_once()
        adapter.invalidate_queue.assert_not_awaited()


class TestACallMadeWhileTheClientReconnects:
    """#3788: the client library fails such a call at once, and the retries of a publish are over in
    a second and a half. So while RabbitMQ restarted, a dispatch failed its run, and a reply that
    couldn't be sent made the agent run its finished task again."""

    CALLS = [("publish", ("work", "{}")), ("ensure_queue", ("work",))]

    @staticmethod
    def _away() -> tuple[RabbitMQAdapter, asyncio.Event, MagicMock]:
        """An adapter whose client is reconnecting; its broker takes a message only once it is."""
        connected = asyncio.Event()
        adapter, ch, queue = TestPublishRetry._publish_adapter(None)

        async def _asked(*_args, **_kwargs):
            if not connected.is_set():
                raise RuntimeError("Connection was not opened")
            return queue

        adapter._connection.connected = connected
        ch.ready = AsyncMock(side_effect=connected.wait)
        adapter._get_queue = AsyncMock(side_effect=_asked)
        ch.default_exchange.publish = AsyncMock(side_effect=_asked)
        return adapter, connected, ch

    @pytest.mark.parametrize(("call", "args"), CALLS)
    async def test_it_waits_and_then_goes_through(self, call, args) -> None:
        """Bugs caught: a call that doesn't wait; and one that goes on once the connection is back,
        before the client has restored its channel, and so opens another (a channel for each)."""
        adapter, connected, ch = self._away()
        restored = asyncio.Event()
        ch.ready.side_effect = restored.wait
        calling = asyncio.create_task(getattr(adapter, call)(*args))
        asked = []
        for comes_back in (connected, restored):
            await asyncio.sleep(0.02)
            asked.append(adapter._get_queue.await_count)
            comes_back.set()
        await asyncio.wait_for(calling, timeout=2.0)

        assert (asked, adapter._get_queue.await_count) == ([0, 0], 1)

    async def test_it_waits_when_the_connection_ended_before_its_first_channel(self) -> None:
        adapter, connected, _ = self._away()
        adapter._channel = None
        calling = asyncio.create_task(adapter.ensure_queue("work"))
        await asyncio.sleep(0.02)
        asked_while_away = adapter._get_queue.await_count
        connected.set()
        await asyncio.wait_for(calling, timeout=2.0)

        assert (asked_while_away, adapter._get_queue.await_count) == (0, 1)

    async def test_a_connection_that_ends_during_the_send_is_waited_for(self, monkeypatch) -> None:
        monkeypatch.setattr(rabbitmq_mod, "_PUBLISH_RETRY_BACKOFF", 0)
        adapter, connected, ch = self._away()
        connected.set()
        sends = ch.default_exchange.publish.side_effect

        async def _ends(*args, **kwargs):
            if ch.default_exchange.publish.await_count == 1:
                connected.clear()
                asyncio.get_running_loop().call_later(0.05, connected.set)
            return await sends(*args, **kwargs)

        ch.default_exchange.publish.side_effect = _ends
        await adapter.publish("work", "{}")

        assert ch.default_exchange.publish.await_count == 2

    @pytest.mark.parametrize(("call", "args"), CALLS)
    async def test_a_broker_that_stays_away_fails_it_after_the_limit(
        self, monkeypatch, call, args
    ) -> None:
        """Bugs caught: a run, or an agent's task, that waits for good, or once for each try."""
        monkeypatch.setattr(rabbitmq_mod, "_RECONNECT_WAIT", 0.02)
        monkeypatch.setattr(rabbitmq_mod, "_PUBLISH_RETRY_BACKOFF", 60)
        adapter, _, _ = self._away()

        with pytest.raises(QueueError, match="No connection to RabbitMQ for"):
            await asyncio.wait_for(getattr(adapter, call)(*args), timeout=2.0)
        assert adapter._get_queue.await_count == 0

    async def test_our_own_cancellation_ends_the_wait(self) -> None:
        """Bug caught: an agent told to stop that waits for RabbitMQ first."""
        adapter, _, _ = self._away()
        calling = asyncio.create_task(adapter.publish("work", "{}"))
        await asyncio.sleep(0.02)
        calling.cancel()

        with pytest.raises(asyncio.CancelledError):
            await calling
        assert adapter._get_queue.await_count == 0


class TestDelayCapabilityHonesty:
    """#572: the adapter set a per-message TTL with no dead-letter exchange
    declared, so a "delayed" message was *discarded* at expiry rather than
    delivered late — while ``capabilities()['delay']`` advertised True. A caller
    trusting that flag lost messages with no error anywhere."""

    @pytest.mark.parametrize("flag", ["delay", "priority"])
    def test_unimplemented_capabilities_report_false(self, flag) -> None:
        """Each flag is a contract with future callers. `delay` needs a wait
        queue with `x-dead-letter-exchange`; `priority` needs `x-max-priority` on
        the declaration plus a per-message property. Neither is declared
        anywhere, so neither may claim True."""
        adapter = _make_adapter_with_channel(MagicMock())

        assert adapter.capabilities()[flag] is False

    @pytest.mark.parametrize("delay", [1, 30, 3600])
    async def test_non_zero_delay_raises_instead_of_dropping(self, delay) -> None:
        """The message must not reach the broker at all. Publishing it with a TTL
        loses it silently; publishing it without one delivers immediately, which
        is not what the caller asked for. Refusing is the only honest option."""
        adapter, ch, _ = TestPublishRetry._publish_adapter([None])

        with pytest.raises(NotImplementedError, match="Delayed delivery is not supported"):
            await adapter.publish("work", "{}", delay_seconds=delay)

        ch.default_exchange.publish.assert_not_awaited()

    @pytest.mark.parametrize("delay", [None, 0])
    async def test_immediate_publish_is_unaffected(self, delay) -> None:
        """A caller passing 0 (or nothing) takes the immediate path, which must keep
        working exactly as before. (Its one caller, the ACI executor's retry, was deleted
        in #1241; the parameter's contract stands on its own.)"""
        adapter, ch, _ = TestPublishRetry._publish_adapter([None])

        await adapter.publish("work", "{}", delay_seconds=delay)

        ch.default_exchange.publish.assert_awaited_once()

    async def test_retry_does_not_launder_the_refusal_into_a_queue_error(self) -> None:
        """`retry` wraps failures as QueueError, which callers treat as transient
        and retry. A capability gap is permanent — laundering it would retry an
        impossible delay forever instead of surfacing once."""
        adapter, ch, _ = TestPublishRetry._publish_adapter([None])
        adapter.ack = AsyncMock()
        message = QueueMessage(
            message_id="m1",
            queue_name="work",
            payload="{}",
            receipt_handle="1",
            attributes={},
        )

        with pytest.raises(NotImplementedError):
            await adapter.retry(message, delay_seconds=5)

        # The original is left unacked, so the broker still owns it.
        adapter.ack.assert_not_awaited()

    async def test_retry_without_delay_still_republishes_and_acks(self) -> None:
        adapter, ch, _ = TestPublishRetry._publish_adapter([None])
        adapter.ack = AsyncMock()
        message = QueueMessage(
            message_id="m1",
            queue_name="work",
            payload="{}",
            receipt_handle="1",
            attributes={},
        )

        await adapter.retry(message, delay_seconds=0)

        ch.default_exchange.publish.assert_awaited_once()
        adapter.ack.assert_awaited_once()


class _FakeIncoming:
    """Stand-in for an aio_pika incoming message with a trackable ack()."""

    def __init__(self, tag: int, body: str):
        self.delivery_tag = tag
        self.body = body.encode("utf-8")
        self.routing_key = "rk"
        self.exchange = ""
        self.redelivered = False
        self.acked = False
        self.requeued = False

    async def ack(self) -> None:
        self.acked = True

    async def nack(self, requeue: bool = True) -> None:
        self.requeued = requeue


class _FakeIterator:
    """Async context-manager + async-iterator over a fixed message list.

    After the list drains it either raises ``raise_exc`` (to simulate a
    channel-close mid-subscription) or blocks until the task is cancelled
    (to simulate a healthy, idle long-lived consumer). Records enter/exit so
    tests can assert the consumer was torn down on cancel, and sets ``idle``
    once it waits. Closing it raises ``close_exc``, if given.
    """

    def __init__(
        self,
        messages,
        *,
        raise_exc: BaseException | None = None,
        close_exc: BaseException | None = None,
    ):
        self._messages = list(messages)
        self._raise_exc = raise_exc
        self._close_exc = close_exc
        self.entered = False
        self.exited = False
        self.idle = asyncio.Event()

    async def __aenter__(self) -> _FakeIterator:
        self.entered = True
        return self

    async def __aexit__(self, *_exc) -> bool:
        self.exited = True
        if self._close_exc is not None:
            raise self._close_exc
        return False

    def __aiter__(self) -> _FakeIterator:
        return self

    async def __anext__(self):
        if self._messages:
            return self._messages.pop(0)
        if self._raise_exc is not None:
            exc, self._raise_exc = self._raise_exc, None
            raise exc
        # Healthy idle consumer: block until cancelled by handle.cancel().
        self.idle.set()
        await asyncio.sleep(3600)
        raise StopAsyncIteration


def _subscribe_adapter(iterators: list[_FakeIterator]) -> RabbitMQAdapter:
    """Adapter wired so subscribe()'s loop pulls successive fake iterators,
    with connection/declare/invalidate stubbed out (no broker)."""
    adapter = RabbitMQAdapter(url="amqp://test", namespace=None)
    adapter._ensure_connection = AsyncMock()
    adapter.ensure_queue = AsyncMock()
    adapter.invalidate_queue = AsyncMock()

    fake_queue = MagicMock()
    fake_queue.iterator = MagicMock(side_effect=iterators)
    adapter._get_queue = AsyncMock(return_value=fake_queue)
    return adapter


async def _ends(handle) -> bool:
    """Whether one cancellation ends the subscription. ``wait_for`` would cancel it once more."""
    done, _ = await asyncio.wait({asyncio.create_task(handle.cancel())}, timeout=2.0)
    return bool(done) and not handle.active


class TestNativeSubscribe:
    """Native long-lived ``subscribe()`` — the SIP-0094 fix (D6/D9/D12, §7)."""

    async def test_delivers_and_acks(self) -> None:
        """A message on the queue reaches the callback and is acked via the
        underlying aio_pika message — the happy-path long-lived consumer."""
        msg = _FakeIncoming(1, '{"reply":"a"}')
        adapter = _subscribe_adapter([_FakeIterator([msg])])
        received: list = []
        got = asyncio.Event()

        async def on_message(m):
            received.append(m)
            got.set()

        handle = await adapter.subscribe(
            "neo_replies", on_message=on_message, ack_policy=AckPolicy.ACK_ALWAYS
        )
        await asyncio.wait_for(got.wait(), timeout=2.0)
        await handle.cancel()

        assert [m.payload for m in received] == ['{"reply":"a"}']
        assert received[0].queue_name == "neo_replies"
        assert msg.acked is True
        assert adapter._resubscribe_total == 0  # no drop -> no resubscribe

    async def test_callback_exception_does_not_kill_consumer(self) -> None:
        """D12: a raising callback is isolated — the next delivery still
        arrives, both messages are acked, and the consumer never resubscribes."""
        m1 = _FakeIncoming(1, "boom")
        m2 = _FakeIncoming(2, "ok")
        adapter = _subscribe_adapter([_FakeIterator([m1, m2])])
        received: list = []
        second = asyncio.Event()

        async def on_message(m):
            if m.message_id == "1":
                raise RuntimeError("callback boom")
            received.append(m)
            second.set()

        handle = await adapter.subscribe(
            "neo_replies", on_message=on_message, ack_policy=AckPolicy.ACK_ALWAYS
        )
        await asyncio.wait_for(second.wait(), timeout=2.0)
        await handle.cancel()

        assert [m.payload for m in received] == ["ok"]
        assert m1.acked is True and m2.acked is True
        assert adapter._resubscribe_total == 0

    async def test_a_comms_callback_that_raises_is_handed_back_not_acked(self) -> None:
        """#1977, REDELIVER_ON_FAILURE: the raising delivery is nacked with requeue, so the broker
        redelivers it and the subscriber's attempt count bounds it. Bug caught: a failed task's
        delivery acked and lost, as D12's ack-always does. The next delivery still arrives and
        a returning callback's delivery is acked."""
        m1 = _FakeIncoming(1, "boom")
        m2 = _FakeIncoming(2, "ok")
        adapter = _subscribe_adapter([_FakeIterator([m1, m2])])
        second = asyncio.Event()

        async def on_message(m):
            if m.message_id == "1":
                raise RuntimeError("task handler failed")
            second.set()

        handle = await adapter.subscribe(
            "neo_comms", on_message=on_message, ack_policy=AckPolicy.REDELIVER_ON_FAILURE
        )
        await asyncio.wait_for(second.wait(), timeout=2.0)
        await handle.cancel()

        assert (m1.acked, m1.requeued) == (False, True)
        assert (m2.acked, m2.requeued) == (True, False)
        assert adapter._resubscribe_total == 0

    async def test_channel_close_triggers_transparent_resubscribe(self, monkeypatch) -> None:
        """§7 core: when the iterator dies (channel close), the loop
        re-declares + re-consumes and a post-reconnect message is delivered,
        bumping the resubscribe metric and invalidating the stale handle."""
        monkeypatch.setattr(rabbitmq_mod, "_SUBSCRIBE_RECONNECT_BACKOFF", 0.01)

        dead = _FakeIterator([], raise_exc=RuntimeError("Channel was not opened"))
        post = _FakeIncoming(9, "after-reconnect")
        alive = _FakeIterator([post])
        adapter = _subscribe_adapter([dead, alive])
        received: list = []
        got = asyncio.Event()

        async def on_message(m):
            received.append(m)
            got.set()

        handle = await adapter.subscribe(
            "neo_replies", on_message=on_message, ack_policy=AckPolicy.ACK_ALWAYS
        )
        await asyncio.wait_for(got.wait(), timeout=2.0)
        await handle.cancel()

        assert [m.payload for m in received] == ["after-reconnect"]
        assert post.acked is True
        assert adapter._resubscribe_total == 1
        # Stale Queue handle dropped before re-declaring on the live channel.
        adapter.invalidate_queue.assert_awaited_with("neo_replies")

    async def test_cancel_tears_down_consumer(self) -> None:
        """cancel() stops the loop and exits the iterator context so the
        broker-side consumer is released; the handle reports inactive."""
        it = _FakeIterator([])  # no messages -> blocks until cancelled
        adapter = _subscribe_adapter([it])

        handle = await adapter.subscribe(
            "neo_replies", on_message=lambda m: None, ack_policy=AckPolicy.ACK_ALWAYS
        )
        await asyncio.sleep(0.05)  # let the loop enter the iterator
        assert it.entered is True
        assert handle.active is True

        await handle.cancel()

        assert handle.active is False
        assert it.exited is True  # consumer context torn down
        assert adapter._resubscribe_total == 0


class TestACancelledErrorThatIsTheClients:
    """#3787: the client library ends a pending call with ``CancelledError`` too, when it gives up a
    connection on which the broker has sent nothing for minutes.

    Bugs caught: taken for the task's own cancellation, one from an agent's reply ended the agent's
    subscription for good, while the broker went on counting a consumer; and one from the runtime's
    dispatch left the run ``running`` with nobody on it."""

    async def test_a_publish_it_ends_is_tried_again(self, monkeypatch) -> None:
        monkeypatch.setattr(rabbitmq_mod, "_PUBLISH_RETRY_BACKOFF", 0)
        adapter, ch, _ = TestPublishRetry._publish_adapter([asyncio.CancelledError(), None])

        await adapter.publish("work", "{}")

        assert ch.default_exchange.publish.await_count == 2
        adapter.invalidate_queue.assert_awaited_once_with("work")

    async def test_a_publish_it_always_ends_is_a_queue_error_that_names_it(
        self, monkeypatch
    ) -> None:
        monkeypatch.setattr(rabbitmq_mod, "_PUBLISH_RETRY_BACKOFF", 0)
        adapter, _, _ = TestPublishRetry._publish_adapter(asyncio.CancelledError())

        with pytest.raises(QueueError, match="Failed to publish message: CancelledError"):
            await adapter.publish("work", "{}")

    async def test_a_queue_it_leaves_undeclared_is_a_queue_error(self) -> None:
        """The runtime declares an agent's reply queue at its first dispatch, and an agent its own
        as it starts."""
        ch = MagicMock(is_closed=False)
        ch.declare_queue = AsyncMock(side_effect=asyncio.CancelledError())

        with pytest.raises(QueueError, match="neo_replies: CancelledError"):
            await _make_adapter_with_channel(ch).ensure_queue("neo_replies")

    @pytest.mark.parametrize(
        ("call", "raised"),
        [
            ("publish", asyncio.CancelledError()),
            ("publish", RuntimeError("the channel is closed")),
            ("ensure_queue", asyncio.CancelledError()),
        ],
        ids=["publish", "publish, another error in its place", "ensure_queue"],
    )
    async def test_our_own_cancellation_still_ends_the_call_at_once(self, call, raised) -> None:
        """Bug caught: an agent told to stop, or a run told to end, that tries the call again."""
        asked = asyncio.Event()

        async def _hangs(*_args, **_kwargs):
            assert not asked.is_set(), "asked again"
            asked.set()
            try:
                await asyncio.sleep(3600)
            finally:
                raise raised

        ch = MagicMock(is_closed=False)
        ch.declare_queue = AsyncMock(side_effect=_hangs)
        adapter = _make_adapter_with_channel(ch)
        args = ("work", "{}") if call == "publish" else ("work",)
        calling = asyncio.create_task(getattr(adapter, call)(*args))
        await asked.wait()
        calling.cancel()

        with pytest.raises(asyncio.CancelledError):
            await calling
        assert ch.declare_queue.await_count == 1

    @pytest.mark.parametrize(
        ("policy", "settled"),
        [(AckPolicy.REDELIVER_ON_FAILURE, (False, True)), (AckPolicy.ACK_ALWAYS, (True, False))],
        ids=["handed back", "acked"],
    )
    async def test_a_subscription_outlives_the_callback_it_ended(self, policy, settled) -> None:
        """The delivery is settled as after any other failure of its callback."""
        first, second = _FakeIncoming(1, "the reply"), _FakeIncoming(2, "the next task")
        adapter = _subscribe_adapter([_FakeIterator([first, second])])
        taken = asyncio.Event()

        async def on_message(m):
            if m.message_id == "1":
                raise asyncio.CancelledError
            taken.set()

        handle = await adapter.subscribe("neo_comms", on_message=on_message, ack_policy=policy)
        await asyncio.wait_for(taken.wait(), timeout=2.0)

        assert handle.active is True
        assert (first.acked, first.requeued) == settled
        await handle.cancel()

    @pytest.mark.parametrize("settle", ["ack", "nack"])
    async def test_a_subscription_outlives_the_settlement_it_ended(self, settle) -> None:
        first, second = _FakeIncoming(1, "a task"), _FakeIncoming(2, "the next task")
        setattr(first, settle, AsyncMock(side_effect=asyncio.CancelledError()))
        adapter = _subscribe_adapter([_FakeIterator([first, second])])
        taken = asyncio.Event()

        async def on_message(m):
            if m.message_id == "2":
                taken.set()
            elif settle == "nack":
                raise RuntimeError("the task's handler failed")

        handle = await adapter.subscribe(
            "neo_comms", on_message=on_message, ack_policy=AckPolicy.REDELIVER_ON_FAILURE
        )
        await asyncio.wait_for(taken.wait(), timeout=2.0)

        assert handle.active is True
        await handle.cancel()

    async def test_a_subscription_whose_wait_it_ended_is_opened_again(self, monkeypatch) -> None:
        monkeypatch.setattr(rabbitmq_mod, "_SUBSCRIBE_RECONNECT_BACKOFF", 0)
        given_up = _FakeIterator([], raise_exc=asyncio.CancelledError())
        adapter = _subscribe_adapter([given_up, _FakeIterator([_FakeIncoming(1, "a task")])])
        taken = asyncio.Event()

        handle = await adapter.subscribe(
            "neo_comms", on_message=lambda m: taken.set(), ack_policy=AckPolicy.ACK_ALWAYS
        )
        await asyncio.wait_for(taken.wait(), timeout=2.0)

        assert adapter._resubscribe_total == 1
        await handle.cancel()

    async def test_a_subscription_cancelled_during_a_callback_ends_and_settles_nothing(
        self,
    ) -> None:
        """Our own cancellation: the delivery stays the broker's, which gives it out again."""
        message = _FakeIncoming(1, "a task")
        adapter = _subscribe_adapter([_FakeIterator([message])])
        working = asyncio.Event()

        async def on_message(m):
            working.set()
            await asyncio.sleep(3600)

        handle = await adapter.subscribe(
            "neo_comms", on_message=on_message, ack_policy=AckPolicy.REDELIVER_ON_FAILURE
        )
        await working.wait()

        assert await _ends(handle)
        assert (message.acked, message.requeued) == (False, False)

    @pytest.mark.parametrize("where", ["the consumer's close", "the callback", "ack", "nack"])
    async def test_a_cancelled_subscription_ends_when_another_error_takes_its_place(
        self, where
    ) -> None:
        """Bug caught: a queue that is refused closes the channel that all the agent's
        subscriptions use. One that was being cancelled took that error for a drop and opened
        again. So an agent that couldn't start stayed, instead of ending and being started again."""
        message, waiting = _FakeIncoming(1, "a task"), asyncio.Event()
        closed = RuntimeError("the channel is closed")

        async def _is_cancelled(*_args, **_kwargs):
            waiting.set()
            try:
                await asyncio.sleep(3600)
            finally:
                raise closed

        async def on_message(m):
            if where == "the callback":
                await _is_cancelled()
            if where == "nack":
                raise ValueError("the task's handler failed")

        opened = _FakeIterator([message])
        if where == "the consumer's close":
            opened = _FakeIterator([], close_exc=closed)
            waiting = opened.idle
        elif where != "the callback":
            setattr(message, where, _is_cancelled)
        adapter = _subscribe_adapter([opened, _FakeIterator([])])
        handle = await adapter.subscribe(
            "neo_comms", on_message=on_message, ack_policy=AckPolicy.REDELIVER_ON_FAILURE
        )
        await asyncio.wait_for(waiting.wait(), timeout=2.0)

        assert (await _ends(handle), adapter._resubscribe_total) == (True, 0)
        assert (message.acked, message.requeued) == (False, False)


class TestWhetherAQueueHasAConsumer:
    """#3786: an agent asks this of its own queue at every heartbeat, on a channel of its own. The
    broker's answers are the integration tests'; these are the ways it can't be asked."""

    @staticmethod
    def _asking(**channel) -> tuple[RabbitMQAdapter, MagicMock]:
        adapter = _make_adapter_with_channel(MagicMock(is_closed=False))
        asked = MagicMock(queue_declare=AsyncMock(**channel), close=AsyncMock())
        broker = adapter._connection.transport.connection
        broker.is_closed, broker.channel = False, AsyncMock(return_value=asked)
        return adapter, asked

    async def test_the_queue_is_asked_for_under_its_namespace_and_never_declared(self) -> None:
        adapter, asked = self._asking(return_value=MagicMock(consumer_count=1))
        adapter.namespace = "comms.one"

        assert await adapter.has_consumer("neo_comms") is True

        question = asked.queue_declare.await_args
        assert question.args == ("comms.one.neo_comms",)
        assert question.kwargs["passive"] is True
        asked.close.assert_awaited_once()

    @pytest.mark.parametrize(
        "fault",
        [
            RuntimeError("NOT_FOUND - no queue 'neo_comms' in vhost '/'"),
            asyncio.CancelledError(),
        ],
        ids=["no such queue", "a connection given up"],
    )
    async def test_a_question_that_fails_says_no_and_closes_its_channel(self, fault) -> None:
        """Bug caught: a heartbeat loop ended by the broker it asks."""
        adapter, asked = self._asking(side_effect=fault)

        assert await adapter.has_consumer("neo_comms") is False
        asked.close.assert_awaited_once()

    @pytest.mark.parametrize("part", ["channel", "queue_declare", "close"])
    @pytest.mark.parametrize("stopped", [False, True], ids=["its time is up", "the agent stops"])
    async def test_a_broker_that_hangs_holds_the_caller_up_no_longer(
        self, part, stopped, monkeypatch
    ) -> None:
        """Bugs caught: a heartbeat, or an agent's stop, held up by the broker it asks: the client
        doesn't end each call with the time limit or the cancellation put on it, and behind a large
        reply that couldn't leave, one question took more than 30 seconds. And a question cancelled
        when its time is up, which can cost the agent its connection."""
        monkeypatch.setattr(rabbitmq_mod, "_ASK_TIMEOUT", 60.0 if stopped else 0.05)
        asked, answers, cancelled = asyncio.Event(), asyncio.Event(), []

        async def _hangs(*_args, **_kwargs):
            asked.set()
            try:
                await answers.wait()
            except asyncio.CancelledError:
                cancelled.append(part)
                await answers.wait()

        adapter, channel = self._asking(return_value=MagicMock(consumer_count=1))
        broker = adapter._connection.transport.connection
        setattr(broker if part == "channel" else channel, part, _hangs)
        asking = asyncio.create_task(adapter.has_consumer("neo_comms"))
        await asyncio.wait_for(asked.wait(), timeout=2)
        if stopped:
            asking.cancel()
        done, _ = await asyncio.wait({asking}, timeout=2)
        await asyncio.sleep(0)
        answers.set()

        assert (done, cancelled) == ({asking}, [])
        assert asking.cancelled() if stopped else asking.result() is False

    @pytest.mark.parametrize("state", ["never connected", "reconnecting", "closed"])
    async def test_without_a_connection_nothing_is_asked(self, state) -> None:
        """Bug caught: a robust connection isn't ``closed`` while its reconnects are refused, so
        its own word said that all was well."""
        adapter, asked = self._asking(return_value=MagicMock(consumer_count=1))
        if state == "never connected":
            adapter._connection = None
        elif state == "reconnecting":
            adapter._connection.transport = None
        else:
            adapter._connection.transport.connection.is_closed = True

        assert await adapter.has_consumer("neo_comms") is False
        asked.queue_declare.assert_not_awaited()


class TestTheRedeliveredFlagReachesTheConsumer:
    """The dispatch guard (SIP §5.3a, #1626) reads `attributes["redelivered"]`. Its unit
    tests construct that key directly, which proves the guard and NOT the wiring — the
    #1250/#1256/#1261 shape, each latent from its own PR and found by a live cycle.

    This is the cheap seam test: the broker's own flag must arrive under that exact key."""

    @staticmethod
    def _incoming(*, redelivered: bool):
        msg = _FakeIncoming(7, '{"action": "comms.task"}')
        msg.redelivered = redelivered
        return msg

    @pytest.mark.parametrize("flag", [True, False])
    def test_the_brokers_flag_lands_under_the_key_the_guard_reads(self, flag: bool) -> None:
        """A true broker `redelivered` must reach `attributes["redelivered"]` verbatim —
        the guard refuses on exactly this key, and nothing else feeds it."""
        out = RabbitMQAdapter._to_queue_message(self._incoming(redelivered=flag), "eve_comms")

        assert out.attributes["redelivered"] is flag

    def test_the_key_is_always_present_so_absence_never_means_false(self) -> None:
        """The guard treats a missing key as "not redelivered". That is only safe because
        this adapter always sets it; if it ever stopped, every redelivery would run again."""
        out = RabbitMQAdapter._to_queue_message(self._incoming(redelivered=True), "eve_comms")

        assert "redelivered" in out.attributes


class TestPublisherConfirms:
    """#1977, SIP-Agent-Comms-Delivery-Guarantees §5.2."""

    async def test_the_channel_raises_a_publish_the_broker_returns(self) -> None:
        """Bug caught: aio_pika's default ``on_return_raises=False``, under which a mandatory
        publish the broker could not route resolved as if it were delivered."""
        adapter = RabbitMQAdapter(url="amqp://test", namespace=None)
        conn = MagicMock()
        conn.is_closed = False
        conn.channel = AsyncMock(return_value=MagicMock(is_closed=False))
        adapter._connection = conn

        await adapter._ensure_connection()

        assert conn.channel.call_args.kwargs == {
            "publisher_confirms": True,
            "on_return_raises": True,
        }

    async def test_a_returned_publish_is_retried_and_then_a_queue_error(self, monkeypatch) -> None:
        """A publish returned every time, as aiormq raises it with ``on_return_raises``, goes
        through the publish retry and ends in ``QueueError``, each try sent as mandatory."""
        import aiormq.exceptions
        from pamqp.commands import Basic

        monkeypatch.setattr(rabbitmq_mod, "_PUBLISH_RETRY_BACKOFF", 0)
        frame = Basic.Return(reply_code=312, reply_text="NO_ROUTE", exchange="", routing_key="q")
        returned = MagicMock(delivery=frame)
        channel = MagicMock(is_closed=False)
        # As aiormq's channel raises it (`PublishError(message, frame)`): 7.2 reads the frame
        # to describe the error, so one built without it can't say what it is (#3101).
        channel.default_exchange.publish = AsyncMock(
            side_effect=aiormq.exceptions.PublishError(returned, frame)
        )
        queue = MagicMock(channel=channel)
        queue.name = "q"
        channel.declare_queue = AsyncMock(return_value=queue)
        adapter = _make_adapter_with_channel(channel)

        with pytest.raises(QueueError, match="NO_ROUTE"):
            await adapter.publish("q", "{}")

        calls = channel.default_exchange.publish.await_args_list
        assert len(calls) == rabbitmq_mod._PUBLISH_MAX_ATTEMPTS
        assert all(c.kwargs["mandatory"] is True for c in calls)

    async def test_a_failure_that_cant_describe_itself_is_still_a_queue_error(
        self, monkeypatch
    ) -> None:
        """#3101. Bug caught: a library exception whose ``str()`` raises (aiormq 7.2's returned
        publish built without its frame did) escaping the retry as an ``AttributeError`` from
        this adapter's own log line, so the caller never sees the publish fail as one."""

        class Unsayable(Exception):
            def __str__(self) -> str:
                raise AttributeError("'NoneType' object has no attribute 'name'")

        monkeypatch.setattr(rabbitmq_mod, "_PUBLISH_RETRY_BACKOFF", 0)
        channel = MagicMock(is_closed=False)
        channel.default_exchange.publish = AsyncMock(side_effect=Unsayable("NO_ROUTE", "q"))
        queue = MagicMock(channel=channel)
        queue.name = "q"
        channel.declare_queue = AsyncMock(return_value=queue)
        adapter = _make_adapter_with_channel(channel)

        with pytest.raises(QueueError, match=r"Unsayable\('NO_ROUTE', 'q'\)"):
            await adapter.publish("q", "{}")

        assert channel.default_exchange.publish.await_count == rabbitmq_mod._PUBLISH_MAX_ATTEMPTS
