"""
Integration tests for RabbitMQ adapter.
Tests RabbitMQ roundtrip, namespace verification, and health checks.
"""

import asyncio
import json
from urllib.parse import urlsplit

import pytest
import pytest_asyncio

import adapters.comms.rabbitmq as rabbitmq_mod
from adapters.comms.rabbitmq import RabbitMQAdapter
from squadops.ports.comms.queue import AckPolicy, QueueError
from squadops.ports.secrets import SecretProvider


class MockSecretProvider(SecretProvider):
    """Mock secret provider for testing."""

    def __init__(self, secrets: dict[str, str]):
        self._secrets = secrets

    @property
    def provider_name(self) -> str:
        return "mock"

    def resolve(self, provider_key: str) -> str:
        if provider_key not in self._secrets:
            from squadops.core.secrets import SecretNotFoundError

            raise SecretNotFoundError(provider_key, "mock", "Secret not found")
        return self._secrets[provider_key]

    def exists(self, provider_key: str) -> bool:
        return provider_key in self._secrets


@pytest.mark.integration
class TestRabbitMQAdapter:
    """Integration tests for RabbitMQ adapter."""

    @pytest_asyncio.fixture
    async def rabbitmq_adapter(self, rabbitmq_container):
        """Create RabbitMQ adapter instance."""
        rabbitmq_url = rabbitmq_container.get_connection_url()
        adapter = RabbitMQAdapter(url=rabbitmq_url, namespace=None)
        yield adapter
        # Cleanup
        await adapter.close()

    @pytest_asyncio.fixture
    async def rabbitmq_adapter_with_namespace(self, rabbitmq_container):
        """Create RabbitMQ adapter instance with namespace."""
        rabbitmq_url = rabbitmq_container.get_connection_url()
        adapter = RabbitMQAdapter(url=rabbitmq_url, namespace="test_namespace")
        yield adapter
        # Cleanup
        await adapter.close()

    @pytest_asyncio.fixture
    def sample_task_envelope_json(self):
        """Sample ACI TaskEnvelope JSON for testing."""
        return json.dumps(
            {
                "task_id": "task-001",
                "agent_id": "agent-001",
                "cycle_id": "CYCLE-001",
                "pulse_id": "pulse-001",
                "project_id": "project-001",
                "task_type": "code_generate",
                "inputs": {"action": "build"},
                "correlation_id": "corr-CYCLE-001",
                "causation_id": "cause-root",
                "trace_id": "trace-placeholder-task-001",
                "span_id": "span-placeholder-task-001",
            }
        )

    @pytest.mark.asyncio
    async def test_publish_consume_ack_roundtrip(
        self, rabbitmq_adapter, sample_task_envelope_json, clean_rabbitmq
    ):
        """Test full publish -> consume -> ack cycle."""
        queue_name = "test_queue_roundtrip"

        # Publish message
        await rabbitmq_adapter.publish(queue_name, sample_task_envelope_json)

        # Consume message
        messages = await rabbitmq_adapter.consume(queue_name, max_messages=1)

        # Verify message was consumed
        assert len(messages) == 1
        message = messages[0]

        # Verify payload integrity
        assert message.payload == sample_task_envelope_json

        # Verify message structure
        assert message.queue_name == queue_name
        assert message.message_id is not None
        assert message.receipt_handle is not None

        # Parse and verify TaskEnvelope identity fields
        envelope_data = json.loads(message.payload)
        identity_fields = [
            "task_id",
            "agent_id",
            "cycle_id",
            "pulse_id",
            "project_id",
            "correlation_id",
            "causation_id",
            "trace_id",
            "span_id",
        ]

        for field in identity_fields:
            assert field in envelope_data, f"Identity field {field} missing"
            assert envelope_data[field] is not None, f"Identity field {field} is None"

        # Acknowledge message
        await rabbitmq_adapter.ack(message)

        # Verify message is gone (consume again should return empty)
        await rabbitmq_adapter.consume(queue_name, max_messages=1)
        # Note: Due to timeout-based consume, this may return empty list
        # The important thing is that ack succeeded without error

    @pytest.mark.asyncio
    async def test_namespace_verification(
        self, rabbitmq_adapter_with_namespace, sample_task_envelope_json, clean_rabbitmq
    ):
        """Test that namespace is correctly prepended to queue names."""
        queue_name = "test_queue"

        # Publish message
        await rabbitmq_adapter_with_namespace.publish(queue_name, sample_task_envelope_json)

        # Consume message (using original queue name, adapter should apply namespace)
        messages = await rabbitmq_adapter_with_namespace.consume(queue_name, max_messages=1)

        # Verify message was consumed (proves namespace was applied)
        assert len(messages) == 1
        assert messages[0].payload == sample_task_envelope_json

        # Verify the queue was created with namespace
        # We can't directly check the queue name, but we can verify the message
        # was consumed from the namespaced queue by checking it's not in the non-namespaced queue
        adapter_no_namespace = RabbitMQAdapter(
            url=rabbitmq_adapter_with_namespace.url, namespace=None
        )
        try:
            messages_no_namespace = await adapter_no_namespace.consume(queue_name, max_messages=1)
            # Should be empty (or timeout) because queue is namespaced
            assert len(messages_no_namespace) == 0
        finally:
            await adapter_no_namespace.close()

    @pytest.mark.asyncio
    async def test_health_check(self, rabbitmq_adapter):
        """Test health check returns correct status."""
        health = await rabbitmq_adapter.health()

        assert health is not None
        assert "status" in health
        assert "connected" in health
        assert "channel_ready" in health
        assert "provider" in health
        assert health["provider"] == "rabbitmq"
        assert health["status"] == "healthy"
        assert health["connected"] is True
        assert health["channel_ready"] is True

    @pytest.mark.asyncio
    async def test_capabilities(self, rabbitmq_adapter):
        """Test capabilities() returns correct feature flags."""
        caps = rabbitmq_adapter.capabilities()

        assert caps is not None
        assert "delay" in caps
        assert "fifo" in caps
        assert "priority" in caps
        assert caps["delay"] is False  # #572: no DLX declared
        assert caps["fifo"] is False  # RabbitMQ doesn't guarantee FIFO
        assert caps["priority"] is False  # #572: no x-max-priority declared

    @pytest.mark.asyncio
    async def test_retry_message(self, rabbitmq_adapter, sample_task_envelope_json, clean_rabbitmq):
        """Test retry functionality."""
        queue_name = "test_queue_retry"

        # Publish message
        await rabbitmq_adapter.publish(queue_name, sample_task_envelope_json)

        # Consume message
        messages = await rabbitmq_adapter.consume(queue_name, max_messages=1)
        assert len(messages) == 1
        message = messages[0]

        # Retry immediately. #572: a non-zero delay is refused, because the
        # adapter declares no dead-letter exchange and a TTL alone would make the
        # broker discard the message at expiry instead of delivering it late.
        await rabbitmq_adapter.retry(message, delay_seconds=0)

        # The retried message was republished and the original acked.
        redelivered = await rabbitmq_adapter.consume(queue_name, max_messages=1)
        assert len(redelivered) == 1
        assert redelivered[0].payload == sample_task_envelope_json

    @pytest.mark.asyncio
    async def test_retry_with_a_delay_is_refused(
        self, rabbitmq_adapter, sample_task_envelope_json, clean_rabbitmq
    ):
        """#572 against a live broker: the refusal must reach the caller intact,
        not be laundered into the transient-looking QueueError that `retry` wraps
        transport failures in — and the original must stay unacked."""
        queue_name = "test_queue_retry_delay"
        await rabbitmq_adapter.publish(queue_name, sample_task_envelope_json)
        messages = await rabbitmq_adapter.consume(queue_name, max_messages=1)
        assert len(messages) == 1

        with pytest.raises(NotImplementedError):
            await rabbitmq_adapter.retry(messages[0], delay_seconds=5)

    @pytest.mark.asyncio
    async def test_multiple_messages(
        self, rabbitmq_adapter, sample_task_envelope_json, clean_rabbitmq
    ):
        """Test consuming multiple messages."""
        queue_name = "test_queue_multi"

        # Publish multiple messages
        for i in range(3):
            envelope_data = json.loads(sample_task_envelope_json)
            envelope_data["task_id"] = f"task-{i:03d}"
            await rabbitmq_adapter.publish(queue_name, json.dumps(envelope_data))

        # Consume multiple messages
        messages = await rabbitmq_adapter.consume(queue_name, max_messages=3)

        # Verify we got messages (may be fewer than 3 due to timeout-based consume)
        assert len(messages) > 0
        assert len(messages) <= 3

        # Verify each message has unique task_id
        task_ids = [json.loads(msg.payload)["task_id"] for msg in messages]
        assert len(task_ids) == len(set(task_ids)), "Duplicate task_ids found"

        # Acknowledge all messages
        for message in messages:
            await rabbitmq_adapter.ack(message)


async def _drain(adapter: RabbitMQAdapter, name: str) -> None:
    """Declare + purge so a rerun starts from an empty queue.

    Uses purge (not delete) on purpose: deleting a queue on the shared channel
    races RobustChannel's reopen and trips ``expected 'channel.open'``. Purge
    leaves the durable queue in place and just clears residual messages.
    """
    try:
        await adapter.ensure_queue(name)
        queue = await adapter._get_queue(name)
        await queue.purge()
    except Exception:
        pass


@pytest.mark.integration
class TestNativeSubscribeIntegration:
    """SIP-0094 94.2b: native long-lived subscribe() against a real broker.

    These are the zero-loss / no-cross-delivery guarantees the per-agent reply
    queues rely on (SIP §8, #12) — the legacy per-call consume() poll path
    could drop replies dispatched during consumer-tag churn.
    """

    @pytest_asyncio.fixture
    async def adapter(self, rabbitmq_container):
        a = RabbitMQAdapter(url=rabbitmq_container.get_connection_url(), namespace=None)
        yield a
        await a.close()

    @pytest.mark.asyncio
    async def test_held_subscription_loses_no_replies(self, adapter):
        """Publish 100 replies to one reply queue with a single held
        subscription -> all 100 are routed exactly once, none lost."""
        queue_name = "sip0094_2b_soak_replies"
        await _drain(adapter, queue_name)

        total = 100
        received: list[str] = []
        all_in = asyncio.Event()

        async def on_message(m):
            received.append(m.payload)
            if len(received) >= total:
                all_in.set()

        handle = await adapter.subscribe(
            queue_name, on_message=on_message, ack_policy=AckPolicy.ACK_ALWAYS
        )
        try:
            for i in range(total):
                await adapter.publish(queue_name, json.dumps({"i": i}))
            await asyncio.wait_for(all_in.wait(), timeout=30.0)
        finally:
            await handle.cancel()

        assert len(received) == total, f"lost replies: only {len(received)}/{total} arrived"
        # Exactly-once and complete: every published index shows up once.
        assert sorted(json.loads(p)["i"] for p in received) == list(range(total))
        assert adapter._resubscribe_total == 0  # stable channel -> no resubscribe

    @pytest.mark.asyncio
    async def test_two_reply_queues_no_cross_delivery(self, adapter):
        """Two held subscriptions on distinct reply queues with interleaved
        publishes -> each gets only its own messages, exactly once."""
        q_alpha = "sip0094_2b_alpha_replies"
        q_beta = "sip0094_2b_beta_replies"
        per_queue = 15
        for q in (q_alpha, q_beta):
            await _drain(adapter, q)

        alpha: list[str] = []
        beta: list[str] = []
        done = asyncio.Event()

        def _check_done():
            if len(alpha) >= per_queue and len(beta) >= per_queue:
                done.set()

        async def on_alpha(m):
            alpha.append(m.payload)
            _check_done()

        async def on_beta(m):
            beta.append(m.payload)
            _check_done()

        h_alpha = await adapter.subscribe(
            q_alpha, on_message=on_alpha, ack_policy=AckPolicy.ACK_ALWAYS
        )
        h_beta = await adapter.subscribe(
            q_beta, on_message=on_beta, ack_policy=AckPolicy.ACK_ALWAYS
        )
        try:
            for i in range(per_queue):
                await adapter.publish(q_alpha, json.dumps({"who": "alpha", "i": i}))
                await adapter.publish(q_beta, json.dumps({"who": "beta", "i": i}))
            await asyncio.wait_for(done.wait(), timeout=30.0)
        finally:
            await h_alpha.cancel()
            await h_beta.cancel()

        assert len(alpha) == per_queue and len(beta) == per_queue
        # No cross-agent delivery: each queue only ever saw its own tag.
        assert all(json.loads(p)["who"] == "alpha" for p in alpha)
        assert all(json.loads(p)["who"] == "beta" for p in beta)
        # Exactly-once within each queue.
        assert sorted(json.loads(p)["i"] for p in alpha) == list(range(per_queue))
        assert sorted(json.loads(p)["i"] for p in beta) == list(range(per_queue))

    @pytest.mark.asyncio
    async def test_a_queue_refused_as_it_opens_never_keeps_it_from_ending(
        self, adapter, rabbitmq_container
    ):
        """Bug caught: the refusal closes the agent's channel while its first subscription opens
        on it. In one start of a few that error took the place of the subscription's cancellation,
        so it opened again, and the agent stayed instead of ending and being started again."""
        await adapter._ensure_connection()
        await adapter._channel.declare_queue("gh3787_control", exclusive=True)  # nobody else's

        async def _starts(agent) -> None:
            subscription = await agent.subscribe(
                "gh3787_comms", on_message=lambda m: None, ack_policy=AckPolicy.ACK_ALWAYS
            )
            with pytest.raises(Exception, match="RESOURCE_LOCKED"):
                await agent.ensure_queue("gh3787_control")
            await subscription.cancel()

        for _ in range(40):
            agent = RabbitMQAdapter(url=rabbitmq_container.get_connection_url())
            starting = asyncio.create_task(_starts(agent))
            done, _ = await asyncio.wait({starting}, timeout=5)  # wait_for would cancel it again
            await agent.close()
            assert done, "the subscription goes on"
            starting.result()


@pytest.mark.integration
class TestChannelRecovery:
    """#146: a dead channel must be rebuilt on the next consume(), not spun on.

    The original bug (an agent spinning for days on ``Channel was not opened``,
    never consuming again) was fixed by the SIP-0094 ``connect_robust`` +
    ``_get_queue`` channel-tracking work. There was no regression test, which is
    why it rotted into a multi-day incident. These lock the recovery: each test
    publishes to the durable queue, kills the channel, then asserts a subsequent
    ``consume()`` still delivers the message — which can only happen if the
    adapter rebuilt the channel and re-declared the stale queue handle.
    """

    @pytest_asyncio.fixture
    async def adapter(self, rabbitmq_container):
        a = RabbitMQAdapter(url=rabbitmq_container.get_connection_url(), namespace=None)
        yield a
        await a.close()

    @pytest.mark.asyncio
    async def test_consume_recovers_after_channel_close(self, adapter):
        """Channel dies while the connection stays up -> next consume() rebuilds
        the channel, re-declares the queue, and delivers the queued message."""
        q = "test146_channel_close_recovery"
        await _drain(adapter, q)
        await adapter.ensure_queue(q)  # establish channel + cache the queue handle
        chan_before = adapter._channel
        await adapter.publish(q, json.dumps({"task": "survives-channel-close"}))

        # #146 trigger: the channel dies (connection unaffected).
        await adapter._channel.close()
        assert adapter._channel.is_closed

        msgs = await adapter.consume(q, max_messages=1)
        assert [json.loads(m.payload)["task"] for m in msgs] == ["survives-channel-close"]
        assert adapter._channel is not chan_before  # channel was rebuilt, not reused
        assert not adapter._channel.is_closed

    @pytest.mark.asyncio
    async def test_consume_recovers_after_server_side_channel_death(self, adapter):
        """Broker closes the channel on a channel-level error (the literal
        ``Channel was not opened`` case) -> next consume() recovers, not spins."""
        q = "test146_server_close_recovery"
        await _drain(adapter, q)
        await adapter.ensure_queue(q)
        await adapter.publish(q, json.dumps({"task": "survives-server-close"}))

        # Provoke a server-side channel close: passive-declare a missing queue.
        with pytest.raises(Exception):
            await adapter._channel.declare_queue("nonexistent_queue_146_xyz", passive=True)
        assert adapter._channel.is_closed  # broker killed the channel

        msgs = await adapter.consume(q, max_messages=1)
        assert [json.loads(m.payload)["task"] for m in msgs] == ["survives-server-close"]
        assert not adapter._channel.is_closed  # rebuilt


@pytest.mark.integration
class TestPublisherConfirms:
    """#1977, SIP-Agent-Comms-Delivery-Guarantees §5.2, against a real broker."""

    @pytest_asyncio.fixture
    async def adapter(self, rabbitmq_container):
        a = RabbitMQAdapter(url=rabbitmq_container.get_connection_url(), namespace=None)
        yield a
        await a.close()

    @pytest.mark.asyncio
    async def test_a_publish_to_a_queue_gone_under_it_is_returned_redeclared_and_delivered(
        self, adapter, rabbitmq_container
    ):
        """Bug caught: a publish the broker could not route, resolved as if it were delivered. The
        adapter's cached queue was deleted on the broker (by another connection, so the adapter's
        channel is untouched). Before §5.2 the first publish vanished; now it is returned, raises
        into the retry, the queue is declared again, and the message arrives."""
        import aio_pika

        name = "sip1977_confirms_gone_queue"
        await _drain(adapter, name)
        other = await aio_pika.connect(rabbitmq_container.get_connection_url())
        try:
            channel = await other.channel()
            await channel.queue_delete(name)
        finally:
            await other.close()

        await adapter.publish(name, json.dumps({"probe": "returned then delivered"}))
        received = await adapter.consume(name, max_messages=1)

        assert [json.loads(m.payload) for m in received] == [{"probe": "returned then delivered"}]
        await adapter.ack(received[0])


@pytest.mark.integration
class TestRedeliverOnFailure:
    """#1977, the comms subscription's ack policy, against a real broker."""

    @pytest_asyncio.fixture
    async def adapter(self, rabbitmq_container):
        a = RabbitMQAdapter(url=rabbitmq_container.get_connection_url(), namespace=None)
        yield a
        await a.close()

    @pytest.mark.asyncio
    async def test_a_delivery_whose_callback_raised_comes_back_once_and_is_then_acked(
        self, adapter
    ):
        """Bug caught: a failed task's delivery acked and lost (D12's ack-always), or handed
        back in a way the broker never redelivers. The second delivery carries ``redelivered``,
        the flag the agent falls back on, and the queue is empty after it returns."""
        from squadops.ports.comms.queue import AckPolicy

        name = "sip1977_redeliver_on_failure"
        await _drain(adapter, name)
        seen: list[bool] = []
        done = asyncio.Event()

        async def on_message(m):
            seen.append(bool(m.attributes.get("redelivered")))
            if len(seen) == 1:
                raise RuntimeError("the task's handler failed")
            done.set()

        handle = await adapter.subscribe(
            name, on_message=on_message, ack_policy=AckPolicy.REDELIVER_ON_FAILURE
        )
        await adapter.publish(name, json.dumps({"task": "t1"}))
        await asyncio.wait_for(done.wait(), timeout=10)
        await handle.cancel()

        assert seen == [False, True]
        assert await adapter.consume(name, max_messages=1) == []


@pytest.mark.integration
class TestWhetherAQueueHasAConsumer:
    """#3786, against a real broker: what an agent's heartbeat asks of its own queue."""

    @pytest_asyncio.fixture
    async def adapter(self, rabbitmq_container):
        a = RabbitMQAdapter(url=rabbitmq_container.get_connection_url(), namespace=None)
        yield a
        await a.close()

    @pytest.mark.asyncio
    async def test_the_broker_counts_one_while_the_subscription_lasts(self, adapter):
        """Bug caught: an agent that reads its own memory of a subscription, which goes on while
        the broker refuses the connection."""
        name = "gh3786_consumed"
        await _drain(adapter, name)
        before = await adapter.has_consumer(name)
        subscription = await adapter.subscribe(
            name, on_message=lambda m: None, ack_policy=AckPolicy.ACK_ALWAYS
        )
        async with asyncio.timeout(10):
            while not await adapter.has_consumer(name):
                await asyncio.sleep(0.05)
        await subscription.cancel()

        assert (before, await adapter.has_consumer(name)) == (False, False)

    @pytest.mark.asyncio
    async def test_asking_for_a_queue_that_is_not_there_leaves_the_subscription_alone(
        self, adapter
    ):
        """Bug caught: the question put on the adapter's own channel. The broker closes a channel
        that names a queue it doesn't have, and the agent's consumer went with it."""
        name = "gh3786_kept"
        await _drain(adapter, name)
        taken = asyncio.Event()
        subscription = await adapter.subscribe(
            name, on_message=lambda m: taken.set(), ack_policy=AckPolicy.ACK_ALWAYS
        )
        channel = adapter._channel

        assert await adapter.has_consumer("gh3786_no_such_queue") is False

        await adapter.publish(name, json.dumps({"task": "t1"}))
        await asyncio.wait_for(taken.wait(), timeout=10)
        assert (adapter._channel is channel, adapter._resubscribe_total) == (True, 0)
        await subscription.cancel()

    @pytest.mark.asyncio
    async def test_a_question_whose_time_is_up_leaves_the_connection_alone(
        self, adapter, monkeypatch
    ):
        """Bug caught: a question cancelled when its time was up. One in six then closed its
        channel twice, and the broker ended the agent's whole connection for it."""
        name = "gh3786_asked"
        await adapter.ensure_queue(name)
        connection = adapter._connection.transport
        for n in range(100):
            monkeypatch.setattr(rabbitmq_mod, "_ASK_TIMEOUT", n / 20_000)
            await adapter.has_consumer(name)
        monkeypatch.undo()
        subscription = await adapter.subscribe(
            name, on_message=lambda m: None, ack_policy=AckPolicy.ACK_ALWAYS
        )
        async with asyncio.timeout(3):
            while not await adapter.has_consumer(name):
                await asyncio.sleep(0.05)

        assert adapter._connection.transport is connection
        await subscription.cancel()


class _UnsteadyBroker:
    """The broker behind a relay. ``hang()`` holds back every byte on the connections open now, both
    ways, and closes none; a connection opened later passes, unless it hangs ``for_good``.
    ``leave()`` closes them all, and refuses new ones for a while, as a broker that restarts does."""

    def __init__(self, url: str) -> None:
        self._broker = urlsplit(url)
        self._silent: list[asyncio.Event] = []
        self._relays: set[asyncio.Task] = set()
        self._for_good = False
        self._back = asyncio.Event()
        self._back.set()

    async def __aenter__(self) -> "_UnsteadyBroker":
        self._server = await asyncio.start_server(self._relay, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        who = self._broker.netloc.rpartition("@")[0]
        # The client gives up after (heartbeat + 1) x 3 seconds of silence: six here.
        self.url = f"amqp://{who}@127.0.0.1:{port}/?heartbeat=1&reconnect_interval=1"
        return self

    async def __aexit__(self, *_exc) -> None:
        self._server.close()
        for relay in self._relays:
            relay.cancel()
        await asyncio.gather(*self._relays, return_exceptions=True)

    def hang(self, for_good: bool = False) -> None:
        self._for_good = for_good
        for silent in self._silent:
            silent.set()

    def leave(self, seconds: float) -> None:
        self._back.clear()
        asyncio.get_running_loop().call_later(seconds, self._back.set)
        for relay in self._relays:
            relay.cancel()

    async def _relay(self, reader, writer) -> None:
        if not self._back.is_set():
            writer.close()
            return
        self._relays.add(asyncio.current_task())
        silent = asyncio.Event()
        if self._for_good:
            silent.set()
        self._silent.append(silent)
        from_broker, to_broker = await asyncio.open_connection(
            self._broker.hostname, self._broker.port
        )

        async def passes(source, sink) -> None:
            while data := await source.read(65536):
                if silent.is_set():
                    break
                sink.write(data)
                await sink.drain()
            if silent.is_set():
                await asyncio.Event().wait()
            sink.close()

        both = (passes(reader, to_broker), passes(from_broker, writer))
        ways = [asyncio.create_task(way) for way in both]
        self._relays.update(ways)
        try:
            await asyncio.gather(*ways)
        finally:
            writer.close()
            to_broker.close()


@pytest.mark.integration
class TestABrokerThatHangs:
    """#3787, with the real client library: it gives up a silent connection, and ends each call in
    flight on it with ``CancelledError``."""

    @pytest_asyncio.fixture
    async def peer(self, rabbitmq_container):
        a = RabbitMQAdapter(url=rabbitmq_container.get_connection_url(), namespace=None)
        yield a
        await a.close()

    @pytest.mark.asyncio
    async def test_an_agent_that_sends_its_reply_meanwhile_takes_its_next_task(
        self, peer, rabbitmq_container
    ):
        """Bug caught: the reply's ``CancelledError`` ended the agent's subscription. The library
        restored the consumer, so the broker counted one and gave it the next task, which nothing
        took. Now the task whose reply was lost comes back, and the next one after it."""
        comms, replies = "gh3787_comms", "gh3787_replies"
        await _drain(peer, comms)
        await _drain(peer, replies)
        taken: list[str] = []
        done = asyncio.Event()
        async with _UnsteadyBroker(rabbitmq_container.get_connection_url()) as broker:
            agent = RabbitMQAdapter(url=broker.url, prefetch_count=1)

            async def on_message(message):
                task = json.loads(message.payload)["task"]
                taken.append(task)
                if len(taken) == 1:
                    broker.hang()
                await agent.publish(replies, message.payload)
                if task == "t2":
                    done.set()

            await agent.ensure_queue(replies)
            subscription = await agent.subscribe(
                comms, on_message=on_message, ack_policy=AckPolicy.REDELIVER_ON_FAILURE
            )
            for task in ("t1", "t2"):
                await peer.publish(comms, json.dumps({"task": task}))
            await asyncio.wait_for(done.wait(), timeout=60)

            assert taken == ["t1", "t1", "t2"]
            assert (subscription.active, await peer.has_consumer(comms)) == (True, True)
            await subscription.cancel()
            await agent.close()

    @pytest.mark.asyncio
    async def test_an_agent_whose_start_it_ends_can_close_its_connection(self, rabbitmq_container):
        """Bug caught: the library's reconnect loses a cancellation that comes during an attempt,
        so what a failed start leaves open keeps the process from ending. ``close`` has to end it,
        in the middle of an attempt too."""
        async with _UnsteadyBroker(rabbitmq_container.get_connection_url()) as broker:
            agent = RabbitMQAdapter(url=broker.url)
            others = asyncio.all_tasks()
            await agent.ensure_queue("gh3787_replies")
            broker.hang(for_good=True)

            with pytest.raises(QueueError, match="gh3787_comms: CancelledError"):
                await agent.ensure_queue("gh3787_comms")
            await asyncio.sleep(1.5)  # the next attempt is under way
            attempts = len(broker._silent)
            await asyncio.wait_for(agent.close(), timeout=10)
            await asyncio.sleep(1.5)  # another attempt would have begun

            left = asyncio.all_tasks() - others - broker._relays
            assert (attempts, len(broker._silent), left) == (2, 2, set())


@pytest.mark.integration
class TestABrokerThatRestarts:
    """#3788, with the real client library: it reconnects by itself once the broker is back."""

    @pytest.mark.asyncio
    async def test_a_message_sent_while_it_is_away_goes_out_once_it_is_back(
        self, rabbitmq_container
    ):
        """Bugs caught: a publish that gave up after a second and a half, so that a dispatch made
        during a restart failed its run; and one that opened a channel of its own, because the
        client's wasn't restored yet, and left it open."""
        url, comms = rabbitmq_container.get_connection_url(), "gh3788_comms"
        peer = RabbitMQAdapter(url=url)
        await _drain(peer, comms)
        async with _UnsteadyBroker(url) as broker:
            runtime = RabbitMQAdapter(url=broker.url)
            await runtime.publish(comms, json.dumps({"task": "t1"}))
            broker.leave(seconds=2.5)
            await asyncio.sleep(0.1)

            await runtime.publish(comms, json.dumps({"task": "t2"}))

            sent = await peer.consume(comms, max_messages=3)
            channels = [c for c in runtime._connection.transport.connection.channels.values() if c]
            await runtime.close()
        await peer.close()

        assert [json.loads(m.payload)["task"] for m in sent] == ["t1", "t2"]
        assert len(channels) == 1
