"""
RabbitMQ adapter implementation for QueuePort.
"""

import asyncio
import inspect
import logging
from typing import Any

import aio_pika
from aio_pika import Connection, Message, Queue

from squadops.comms.queue_message import QueueMessage
from squadops.ports.comms.queue import (
    REPLY_QUEUE_DECLARE_ARGS,
    AckPolicy,
    QueueError,
    QueuePort,
    SubscriptionCallback,
    SubscriptionHandle,
)

logger = logging.getLogger(__name__)

# SIP-0094 D6/§7: pause before re-establishing a dropped long-lived
# subscription, so a flapping channel doesn't spin a tight reconnect loop.
_SUBSCRIBE_RECONNECT_BACKOFF = 0.5

# #245: a publish issued inside connect_robust's reconnect window hits a stale
# channel ("Channel was not opened") and, with a single attempt, lost the
# message. Unlike subscribe (a long-lived loop), a publish is a bounded
# operation: retry a small number of times with backoff — invalidating the
# stale Queue handle between tries so the next attempt re-declares against the
# live channel — then surface QueueError so the caller is never blocked forever.
_PUBLISH_MAX_ATTEMPTS = 3
_PUBLISH_RETRY_BACKOFF = 0.5

# #3788: the longest a call waits for the client to have its connection back, before it is tried.
# The client tries every five seconds, and a broker that restarts is away for about fifteen.
_RECONNECT_WAIT = 60.0


def _said(error: BaseException | None) -> str:
    """What a publish's failure says, for the log and the ``QueueError`` (#3101). A library's
    exception whose own text can't be built is still the failure: it is named by its type and
    arguments, and never replaces the publish's failure with a formatting error. aiormq's
    returned-publish error reads its frame to describe itself, and one built without it raised
    from ``str()`` inside this adapter's retry."""
    try:
        return str(error) or type(error).__name__
    except Exception:  # noqa: BLE001 - the failure being described must stay the failure
        return f"{type(error).__name__}{getattr(error, 'args', ())!r}"


def _end_if_cancelled(error: BaseException) -> None:
    """End this task if it is being cancelled, whatever ``error`` it was given (#3787).

    ``CancelledError`` alone says neither way:

    - The client library ends a pending call with it too, when it gives up a connection on which the
      broker has sent nothing for about three minutes. That is the transport's fault, like any other.
      Taken for a cancellation, it ended the subscription of an agent that was sending its reply just
      then, and the agent never took another task.
    - An error that the library meets while it closes a consumer takes our cancellation's place. A
      subscription that took it for a drop opened again, and whoever had cancelled it waited for good.
    """
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError from error


# #3786: the longest an agent waits to hear whether its queue has a consumer. It asks at every
# heartbeat, and a broker that hangs must not hold that up.
_ASK_TIMEOUT = 3.0

# #158: default poll window for the bounded consume() wait (how long a single
# collect_messages() cycle blocks before returning). Tunable via the constructor.
_DEFAULT_CONSUME_POLL_TIMEOUT = 1.0


class RabbitMQAdapter(QueuePort):
    """
    RabbitMQ implementation of QueuePort.

    Handles connection management, queue operations, and message acknowledgment.
    Supports namespace prefixing for queue names.
    """

    def __init__(
        self,
        url: str,
        namespace: str | None = None,
        consume_poll_timeout_seconds: float = _DEFAULT_CONSUME_POLL_TIMEOUT,
        prefetch_count: int | None = None,
    ):
        """
        Initialize RabbitMQ adapter.

        Args:
            url: RabbitMQ connection URL (e.g., 'amqp://user:pass@host:port/vhost')
            namespace: Optional namespace to prepend to queue names (e.g., 'comms.namespace')
            consume_poll_timeout_seconds: Bounded wait per consume() poll cycle (#158).
            prefetch_count: Per-consumer QoS prefetch applied to the channel
                (#323). Bounds how many unacked messages the broker pushes to
                a long-lived consumer; None keeps the broker default
                (unbounded).
        """
        self.url = url
        self.namespace = namespace
        self._consume_poll_timeout = consume_poll_timeout_seconds
        self._prefetch_count = prefetch_count
        self._connection: Connection | None = None
        self._channel: aio_pika.Channel | None = None
        self._queues: dict[str, Queue] = {}
        # SIP-0094 D7: count of times a long-lived subscription had to
        # re-establish after its channel dropped. Surfaced via health() so a
        # flapping reply channel is observable rather than silent.
        self._resubscribe_total = 0

    async def _ensure_connection(self) -> None:
        """Ensure RabbitMQ connection and channel are established."""
        if self._connection is None or self._connection.is_closed:
            self._connection = await aio_pika.connect_robust(self.url)
            logger.info("RabbitMQ connection established")

        if self._channel is None or self._channel.is_closed:
            # #1977, SIP-Agent-Comms-Delivery-Guarantees §5.2: the broker confirms each publish, and
            # a mandatory publish it cannot route is returned as an error. aio_pika's default
            # (on_return_raises=False) resolved a returned publish as if it were delivered.
            self._channel = await self._connection.channel(
                publisher_confirms=True, on_return_raises=True
            )
            if self._prefetch_count is not None:
                # #323: bound unacked deliveries so a persistent subscribe()
                # consumer is handed one message at a time instead of the
                # broker flushing the whole queue into its client-side buffer.
                await self._channel.set_qos(prefetch_count=self._prefetch_count)
            logger.debug("RabbitMQ channel created")

    async def _reconnected(self) -> None:
        """Wait while the client reconnects (#3788). A call made meanwhile fails at once, and the
        retries of a publish are over in a second and a half: a broker that restarts takes longer.

        The client restores its channel a moment after its connection. A call that went on before
        that opened another channel, which stayed open for as long as the process ran."""
        connection = self._connection
        if connection is None or connection.is_closed or connection.connected.is_set():
            return
        logger.warning("no connection to RabbitMQ: waiting for the client to reconnect")
        channel = self._channel  # a robust one, which has `ready`
        back = connection.connected.wait() if channel is None else channel.ready()  # type: ignore[attr-defined]
        try:
            await asyncio.wait_for(back, _RECONNECT_WAIT)
        except TimeoutError as e:
            raise QueueError(f"No connection to RabbitMQ for {_RECONNECT_WAIT:.0f} seconds") from e

    def _apply_namespace(self, queue_name: str) -> str:
        """Apply namespace prefix to queue name if configured."""
        if self.namespace:
            return f"{self.namespace}.{queue_name}"
        return queue_name

    async def _get_queue(self, queue_name: str) -> Queue:
        """Get or create a queue, applying namespace if configured.

        Cached Queue handles are bound to the channel they were declared on.
        If the underlying channel reconnects (RobustChannel) the cached
        handle can become stale and operations against it raise
        ``Channel was not opened``. We track which channel each cached
        queue is bound to and re-declare on mismatch.
        """
        full_name = self._apply_namespace(queue_name)
        await self._ensure_connection()

        cached = self._queues.get(full_name)
        if cached is not None and getattr(cached, "channel", None) is self._channel:
            return cached

        queue = await self._channel.declare_queue(full_name, **REPLY_QUEUE_DECLARE_ARGS)
        self._queues[full_name] = queue
        logger.debug(f"Declared queue: {full_name}")
        return queue

    async def ensure_queue(self, queue_name: str) -> None:
        """Idempotently declare ``queue_name`` with the shared
        :data:`REPLY_QUEUE_DECLARE_ARGS` (SIP-0094 D3).

        Thin wrapper over :meth:`_get_queue`, so the reply queue is declared
        with byte-identical args to the agent comms queue. Agents call this at
        startup for their ``{agent_id}_replies`` queue — which they only ever
        publish to, never consume from — so the lazy declaration on
        :meth:`consume` never creates it.
        """
        try:
            await self._reconnected()
            await self._get_queue(queue_name)
        except (Exception, asyncio.CancelledError) as e:
            # A first connection that is refused raises aio_pika's own error. A run is told by
            # ``QueueError`` that the queue failed it, and not its work (#1824, #3794).
            _end_if_cancelled(e)
            raise QueueError(f"Failed to declare queue {queue_name}: {_said(e)}") from e

    async def invalidate_queue(self, queue_name: str) -> None:
        """Drop the cached Queue handle for ``queue_name``.

        Called by long-running consume loops after a transient failure
        (e.g. ``Channel was not opened``) so the next call re-declares
        against the current channel.
        """
        full_name = self._apply_namespace(queue_name)
        self._queues.pop(full_name, None)

    async def publish(
        self, queue_name: str, payload: str, delay_seconds: int | None = None
    ) -> None:
        """
        Publish a message to a queue.

        Args:
            queue_name: Name of the queue
            payload: Message payload (must be ACI TaskEnvelope JSON)
            delay_seconds: Optional delay before message becomes available.
                Only ``None``/``0`` (immediate) is supported — see Raises.

        Raises:
            QueueError: If publishing fails
            NotImplementedError: If a non-zero ``delay_seconds`` is requested.
                This adapter cannot delay delivery (#572), and the previous
                behavior — a per-message TTL with no dead-letter exchange —
                made the broker *discard* the message when the TTL expired.
                Failing loudly beats losing the message: a caller that wanted
                a delay has to know it did not get one.
        """
        if delay_seconds is not None and delay_seconds > 0:
            raise NotImplementedError(
                f"Delayed delivery is not supported by this queue provider "
                f"(delay_seconds={delay_seconds}); capabilities()['delay'] is False. "
                f"Delivering it immediately would be wrong and setting a TTL would "
                f"drop it — declare a dead-letter exchange or adopt "
                f"rabbitmq-delayed-message-exchange before relying on this."
            )

        # Build the message once; only the transport send is retried. A bad
        # payload fails here, before the loop, so it is never retried.
        message_properties: dict[str, Any] = {
            "delivery_mode": aio_pika.DeliveryMode.PERSISTENT,
        }

        message = Message(
            body=payload.encode("utf-8"),
            **message_properties,
        )

        last_exc: BaseException | None = None
        for attempt in range(1, _PUBLISH_MAX_ATTEMPTS + 1):
            await self._reconnected()
            try:
                await self._ensure_connection()
                queue = await self._get_queue(queue_name)

                # mandatory (§5.2): an unroutable publish is returned, and with the channel's
                # on_return_raises it raises here, into the retry and then QueueError. A broker
                # nack raises the same way under publisher confirms.
                await self._channel.default_exchange.publish(
                    message,
                    routing_key=queue.name,
                    mandatory=True,
                )

                if attempt > 1:
                    logger.info(
                        "Published message to queue %s on attempt %d/%d",
                        queue.name,
                        attempt,
                        _PUBLISH_MAX_ATTEMPTS,
                    )
                else:
                    logger.debug("Published message to queue: %s", queue.name)
                return

            except (Exception, asyncio.CancelledError) as e:
                _end_if_cancelled(e)
                # A drop inside connect_robust's reconnect window leaves a stale
                # channel/Queue handle. Drop the cached handle so the next attempt
                # re-declares against the live channel (the _get_queue channel-swap
                # path), back off, and retry.
                last_exc = e
                await self.invalidate_queue(queue_name)
                if attempt < _PUBLISH_MAX_ATTEMPTS:
                    logger.warning(
                        "publish to %s failed (attempt %d/%d): %s; retrying",
                        queue_name,
                        attempt,
                        _PUBLISH_MAX_ATTEMPTS,
                        _said(e),
                    )
                    await asyncio.sleep(_PUBLISH_RETRY_BACKOFF * attempt)

        why = _said(last_exc)
        logger.error(
            "Failed to publish message to queue %s after %d attempts: %s",
            queue_name,
            _PUBLISH_MAX_ATTEMPTS,
            why,
        )
        raise QueueError(f"Failed to publish message: {why}") from last_exc

    @staticmethod
    def _to_queue_message(
        message: aio_pika.abc.AbstractIncomingMessage, queue_name: str
    ) -> QueueMessage:
        """Build a canonical :class:`QueueMessage` from an aio_pika delivery.

        Single-sources the field/attribute mapping shared by :meth:`consume`,
        :meth:`consume_blocking`, and :meth:`subscribe`. The raw aio_pika
        message is stashed in ``attributes["message"]`` so :meth:`ack` /
        :meth:`retry` can act on it later.
        """
        return QueueMessage(
            message_id=str(message.delivery_tag),
            queue_name=queue_name,
            payload=message.body.decode("utf-8"),
            receipt_handle=str(message.delivery_tag),
            attributes={
                "delivery_tag": message.delivery_tag,
                "routing_key": message.routing_key,
                "exchange": message.exchange,
                "redelivered": message.redelivered,
                "message": message,  # Store message object for ack
            },
        )

    async def consume(self, queue_name: str, max_messages: int = 1) -> list[QueueMessage]:
        """
        Consume messages from a queue.

        Args:
            queue_name: Name of the queue
            max_messages: Maximum number of messages to retrieve (default: 1)

        Returns:
            List of QueueMessage objects

        Raises:
            QueueError: If consumption fails
        """
        try:
            await self._ensure_connection()
            queue = await self._get_queue(queue_name)

            messages = []

            # Use iterator with timeout wrapper to avoid blocking indefinitely
            # This approach collects messages up to max_messages, then breaks
            async def collect_messages():
                async with queue.iterator(no_ack=False) as queue_iter:
                    async for message in queue_iter:
                        messages.append(self._to_queue_message(message, queue_name))

                        # Break after getting max_messages
                        if len(messages) >= max_messages:
                            break

            # Run with timeout to avoid blocking if no messages are available
            # Note: This is a simplified approach; for production long-running consumers,
            # consider using a callback-based consumer pattern
            try:
                await asyncio.wait_for(collect_messages(), timeout=self._consume_poll_timeout)
            except TimeoutError:
                # Timeout is acceptable - we may have gotten some messages or none
                pass

            logger.debug(f"Consumed {len(messages)} message(s) from queue: {queue.name}")
            return messages

        except Exception as e:
            logger.error(f"Failed to consume messages from queue {queue_name}: {e}")
            raise QueueError(f"Failed to consume messages: {e}") from e

    async def consume_blocking(
        self, queue_name: str, timeout: float, max_messages: int = 1
    ) -> list[QueueMessage]:
        """Hold a single consumer registration on ``queue_name`` for up to
        ``timeout`` seconds, returning as soon as ``max_messages`` arrive.

        This avoids the consumer-tag churn of repeatedly calling :meth:`consume`
        in a poll loop, which on busy/empty queues can race with arriving
        messages (a message dispatched to a consumer tag that's about to be
        canceled may not be redelivered to the next short-lived iterator).
        """
        try:
            await self._ensure_connection()
            queue = await self._get_queue(queue_name)

            messages: list[QueueMessage] = []

            async def collect_messages():
                async with queue.iterator(no_ack=False) as queue_iter:
                    async for message in queue_iter:
                        messages.append(self._to_queue_message(message, queue_name))
                        if len(messages) >= max_messages:
                            break

            try:
                await asyncio.wait_for(collect_messages(), timeout=timeout)
            except TimeoutError:
                pass

            logger.debug(f"consume_blocking returned {len(messages)} message(s) from {queue.name}")
            return messages

        except Exception as e:
            logger.error(f"Failed to consume_blocking from queue {queue_name}: {e}")
            raise QueueError(f"Failed to consume_blocking: {e}") from e

    async def subscribe(
        self,
        queue_name: str,
        *,
        on_message: SubscriptionCallback,
        ack_policy: AckPolicy,
    ) -> SubscriptionHandle:
        """Native long-lived subscription on ``queue_name`` (SIP-0094 §7).

        This is **the** SIP-0094 fix: instead of opening a fresh short-lived
        consumer per reply wait (which races arriving messages against
        consumer-tag teardown), it holds a single ``queue.iterator`` consumer
        for the whole subscription and routes every delivery to ``on_message``.

        **Channel-close resubscribe (the riskiest part).** The shared
        RobustChannel can be replaced under us on reconnect, which strands a
        long-lived consumer bound to the dead channel. The reconnect loop here
        treats any termination of the iterator — an exception from a dropped
        channel, or a clean end — as a signal to re-establish: it invalidates
        the cached (stale) Queue handle, re-declares against the live channel
        (the ``_get_queue`` channel-swap path), and re-opens the consumer,
        bumping :attr:`_resubscribe_total` (D7) so flapping is observable. The
        iterator surfacing the channel failure is what drives this, which is
        why a separate ``add_close_callback`` re-consume isn't used — that would
        race RobustChannel's own consumer restoration and double-subscribe.

        Callback exceptions are isolated: a raising ``on_message`` never stops
        the consumer. Its delivery is acked under ``ACK_ALWAYS`` (D12: reply
        messages are never redelivered) and handed back with
        ``nack(requeue=True)`` under ``REDELIVER_ON_FAILURE`` (#1977, the
        subscriber bounds the redeliveries). The queue is declared before
        consuming (D9).

        Args:
            queue_name: Queue to subscribe to.
            on_message: Sync or async callable invoked with each QueueMessage.

        Returns:
            A :class:`SubscriptionHandle`; ``await handle.cancel()`` cancels the
            consumer and tears down the loop.
        """
        await self.ensure_queue(queue_name)

        async def _run() -> None:
            first_attempt = True
            while True:
                if not first_attempt:
                    # Re-establishing after a drop or clean end: drop the stale
                    # cached handle, back off, and count the resubscribe.
                    self._resubscribe_total += 1
                    await self.invalidate_queue(queue_name)
                    logger.info(
                        "subscribe: re-establishing subscription to %s (resubscribe #%d)",
                        queue_name,
                        self._resubscribe_total,
                    )
                    await asyncio.sleep(_SUBSCRIBE_RECONNECT_BACKOFF)
                first_attempt = False

                try:
                    await self._ensure_connection()
                    queue = await self._get_queue(queue_name)
                    async with queue.iterator(no_ack=False) as queue_iter:
                        async for message in queue_iter:
                            await self._dispatch_subscription_delivery(
                                message, on_message, queue_name, ack_policy
                            )
                except (Exception, asyncio.CancelledError) as exc:
                    _end_if_cancelled(exc)
                    logger.warning(
                        "subscribe: subscription to %s dropped (%s); will resubscribe",
                        queue_name,
                        _said(exc),
                    )
                    continue
                # Iterator ended without error (consumer cancelled server-side):
                # loop back to re-establish rather than silently stop.
                logger.info("subscribe: iterator on %s ended; will resubscribe", queue_name)

        task = asyncio.create_task(_run(), name=f"rabbitmq-subscribe:{queue_name}")
        return SubscriptionHandle(task, queue_name)

    async def _dispatch_subscription_delivery(
        self,
        message: aio_pika.abc.AbstractIncomingMessage,
        on_message: SubscriptionCallback,
        queue_name: str,
        ack_policy: AckPolicy,
    ) -> None:
        """Route one native delivery to the callback, then settle it by ``ack_policy``.

        A raising callback never tears down the consumer. Its delivery is acked
        under ``ACK_ALWAYS`` (D12) and handed back for redelivery under
        ``REDELIVER_ON_FAILURE`` (#1977). A callback that returns is acked.
        """
        queue_message = self._to_queue_message(message, queue_name)
        try:
            result = on_message(queue_message)
            if inspect.isawaitable(result):
                await result
        except (Exception, asyncio.CancelledError) as exc:
            _end_if_cancelled(exc)
            if ack_policy is AckPolicy.REDELIVER_ON_FAILURE:
                logger.exception("subscribe: callback raised on %s; handing it back", queue_name)
                try:
                    await message.nack(requeue=True)
                except (Exception, asyncio.CancelledError) as nack_exc:
                    _end_if_cancelled(nack_exc)
                    logger.exception("subscribe: nack failed on %s", queue_name)
                return
            logger.exception("subscribe: callback raised on %s; acking and continuing", queue_name)
        try:
            await message.ack()
        except (Exception, asyncio.CancelledError) as exc:
            _end_if_cancelled(exc)
            logger.exception("subscribe: ack failed on %s", queue_name)

    async def ack(self, message: QueueMessage) -> None:
        """
        Acknowledge a message, removing it from the queue.

        Args:
            message: QueueMessage to acknowledge

        Raises:
            QueueError: If acknowledgment fails
        """
        try:
            # Extract stored message object
            stored_message = message.attributes.get("message")
            if stored_message is None:
                raise QueueError(
                    "Message object not found in attributes (message may have expired)"
                )

            # Acknowledge the message
            await stored_message.ack()
            logger.debug(f"Acknowledged message: {message.message_id}")

        except Exception as e:
            logger.error(f"Failed to acknowledge message {message.message_id}: {e}")
            raise QueueError(f"Failed to acknowledge message: {e}") from e

    async def retry(self, message: QueueMessage, delay_seconds: int) -> None:
        """
        Retry a message by republishing it with a delay.

        Args:
            message: QueueMessage to retry
            delay_seconds: Delay before message becomes available again. Only
                ``0`` (immediate) is supported — see Raises.

        Raises:
            QueueError: If retry fails
            NotImplementedError: If a non-zero ``delay_seconds`` is requested
                (#572). Propagated from :meth:`publish`, and deliberately not
                softened into an immediate retry: a backoff that silently
                becomes a hot loop is how a retry storm starts. The original
                message is left unacked, so it is not lost.
        """
        try:
            # Republish the message with delay
            await self.publish(message.queue_name, message.payload, delay_seconds=delay_seconds)

            # Acknowledge the original message
            await self.ack(message)

            logger.debug(f"Retried message {message.message_id} with {delay_seconds}s delay")

        except NotImplementedError:
            # A capability gap, not a transport failure. Laundering it into a
            # QueueError would hand it to callers that treat QueueError as
            # transient and retry — the unsupported delay would then be
            # attempted forever instead of surfacing once.
            raise
        except Exception as e:
            logger.error(f"Failed to retry message {message.message_id}: {e}")
            raise QueueError(f"Failed to retry message: {e}") from e

    async def has_consumer(self, queue_name: str) -> bool:
        """Whether the broker counts a consumer on ``queue_name`` (#3786).

        The broker is asked, because nothing here knows: a robust connection isn't ``closed``
        while its reconnects are refused, and a subscription waits for it in silence. It is asked
        on a channel of its own. The broker closes the channel that names a queue it doesn't
        have, and closing the shared one would end the consumer.

        No answer counts as no consumer: the broker hangs, or for want of memory it holds back a
        connection that sends. The question runs in a task of its own, which is left to end by
        itself when its time is up. The client's calls can outlast a time limit put on them. And one
        cancelled while it closes its channel closes it twice, for which the broker can end the
        whole connection.
        """
        asking = asyncio.create_task(self._count_consumers(queue_name))
        done, _ = await asyncio.wait({asking}, timeout=_ASK_TIMEOUT)
        if not done:
            logger.info("the broker didn't say in time who consumes %s", queue_name)
        return bool(done) and asking.result() > 0

    async def _count_consumers(self, queue_name: str) -> int:
        """What the broker counts on the queue, 0 when it doesn't say. Never raises."""
        transport = self._connection.transport if self._connection is not None else None
        if transport is None or transport.connection.is_closed:
            return 0
        try:
            channel = await transport.connection.channel(publisher_confirms=False)
            try:
                queue = await channel.queue_declare(self._apply_namespace(queue_name), passive=True)
            finally:
                await channel.close()
        except (Exception, asyncio.CancelledError) as exc:
            logger.info("the broker didn't say who consumes %s: %s", queue_name, _said(exc))
            return 0
        return queue.consumer_count or 0

    async def health(self) -> dict[str, Any]:
        """
        Check the health status of the queue provider.

        Returns:
            Dictionary with health status information
        """
        try:
            await self._ensure_connection()

            # Check connection and channel state
            is_connected = self._connection is not None and not self._connection.is_closed
            has_channel = self._channel is not None and not self._channel.is_closed

            status = "healthy" if (is_connected and has_channel) else "unhealthy"

            return {
                "status": status,
                "connected": is_connected,
                "channel_ready": has_channel,
                "provider": "rabbitmq",
                "resubscribe_total": self._resubscribe_total,
            }

        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return {
                "status": "unhealthy",
                "connected": False,
                "channel_ready": False,
                "provider": "rabbitmq",
                "error": str(e),
            }

    def capabilities(self) -> dict[str, bool]:
        """
        Return the capabilities supported by this queue provider.

        Each flag is a contract with future callers, so it reports what this
        adapter *does*, not what RabbitMQ *could* do with configuration this
        adapter never applies (#572).

        Returns:
            Dictionary with capability flags
        """
        return {
            # #572: delayed delivery needs a wait queue with
            # `x-dead-letter-exchange` pointing back at the work exchange, or the
            # rabbitmq-delayed-message-exchange plugin. Neither is declared, and
            # the TTL-only version this replaced made the broker *discard* the
            # message at expiry rather than deliver it late. `publish` now raises
            # on a non-zero delay instead.
            "delay": False,
            "fifo": False,  # RabbitMQ does not guarantee FIFO ordering
            # #572 (same class, found alongside): priority needs `x-max-priority`
            # on the queue declaration and a `priority` property per message.
            # `_get_queue` declares neither and `publish` sets neither, so the
            # broker ignores priority entirely — a caller ordering work by it
            # would get plain FIFO-ish delivery and never know.
            "priority": False,
        }

    async def close(self) -> None:
        """Close the RabbitMQ connection and channel."""
        try:
            if self._channel and not self._channel.is_closed:
                await self._channel.close()
            if self._connection and not self._connection.is_closed:
                await self._connection.close()
            logger.info("RabbitMQ connection closed")
        except Exception as e:
            logger.error(f"Error closing RabbitMQ connection: {e}")
