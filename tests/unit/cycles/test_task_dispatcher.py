"""Tests for TaskDispatcher (src/squadops/execution/task_dispatcher.py).

The request/reply transport moved out of DispatchedFlowExecutor in SIP-0097
slice 5; these classes moved with it (from test_dispatched_flow_executor.py,
assertions unchanged) and now construct the collaborator directly — no
executor anywhere (SIP-0097 §9). Covers publish/await mechanics, timeout,
the SIP-0087 Prefect task-run lifecycle + contextvar scope + heartbeat, and
the SIP-0094 no-pending-future-leak invariants.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from squadops.comms.queue_message import QueueMessage
from squadops.config.schema import CommsDeliveryConfig
from squadops.events.types import EventType
from squadops.execution.execution_errors import _CancellationError
from squadops.execution.task_dispatcher import TaskDispatcher
from squadops.ports.comms.task_attempts import TaskAttemptsPort
from squadops.tasks.models import TaskEnvelope, TaskResult

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

pytestmark = [pytest.mark.domain_orchestration]


async def _unscreened(result: TaskResult) -> TaskResult:
    """The executor's ``screen_success`` where it accepts every succeeded attempt."""
    return result


# ---------------------------------------------------------------------------
# Fixtures — FakeReplyRouter + the `reply_router` fixture live in conftest.py
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_queue(reply_router):
    """Mock QueuePort bound to the reply router: publishing a ``comms.task``
    auto-delivers the agent's reply (SIP-0094 cutover)."""
    mock = AsyncMock()
    mock.ack.return_value = None
    mock.invalidate_queue.return_value = None
    mock.consume.return_value = []
    return reply_router.bind(mock)


@pytest.fixture
def dispatcher(mock_queue, reply_router):
    return TaskDispatcher(
        queue=mock_queue,
        reply_router=reply_router,
        task_timeout=5.0,  # Short timeout for tests
    )


# ---------------------------------------------------------------------------
# Dispatch mechanics
# ---------------------------------------------------------------------------


class TestDispatchTask:
    """Verify publish/consume mechanics of dispatch_task."""

    async def test_publishes_to_agent_comms_queue(self, dispatcher, mock_queue) -> None:
        """Task is published to {agent_id}_comms with comms.task action."""
        # Default reply_router responder auto-succeeds the dispatched task.
        envelope = TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev"},
        )

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(envelope, "run_001")

        # Verify publish to correct queue
        mock_queue.publish.assert_awaited_once()
        pub_args = mock_queue.publish.call_args
        assert pub_args.args[0] == "neo_comms"

        published = json.loads(pub_args.args[1])
        assert published["action"] == "comms.task"
        # SIP-0094: reply address is now the per-agent reply queue.
        assert published["metadata"]["reply_queue"] == "neo_replies"
        assert published["payload"]["task_id"] == "task_abc"

    async def test_returns_agent_result_from_router(self, dispatcher, reply_router) -> None:
        """The agent's TaskResult (delivered via the reply router) is returned
        by _dispatch_task with its outputs intact (SIP-0094)."""
        reply_router.results["task_abc"] = TaskResult(
            task_id="task_abc", status="SUCCEEDED", outputs={"summary": "implemented"}
        )

        envelope = TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev"},
        )

        result = await dispatcher.dispatch_task(envelope, "run_001")

        assert result.task_id == "task_abc"
        assert result.status == "SUCCEEDED"
        assert result.outputs["summary"] == "implemented"
        # The reply router/subscribe primitive owns ack now — not the executor
        # (ack behavior is covered in test_reply_router.py).

    async def test_timeout_returns_failed(self, dispatcher, reply_router) -> None:
        """If the agent never replies within the timeout, returns FAILED."""
        reply_router.suppress.add("task_abc")  # agent never replies
        dispatcher._task_timeout = 0.1  # Very short

        envelope = TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev"},
        )

        # NOTE: do NOT patch asyncio.sleep here. The concurrent heartbeat loop
        # (`while True: await asyncio.sleep(30)`) would then spin instantly and
        # starve the event loop, so wait_for's 0.1s timer never fires. With real
        # sleep the heartbeat parks for 30s and the timeout fires cleanly.
        result = await dispatcher.dispatch_task(envelope, "run_001")

        assert result.status == "FAILED"
        assert "Timed out" in result.error
        # #995: and as a MACHINE fact, not only an English sentence. Everything
        # downstream read an empty result and described the empty final read as the
        # task's behaviour — V7 roll 1's analysis called it "a complete generation drop"
        # for a task that had just emitted 12,838 completion tokens across two rounds.
        assert result.outputs["task_timeout"]["agent_id"] == "neo"
        assert result.outputs["task_timeout"]["task_type"] == "development.design"
        assert result.outputs["task_timeout"]["seconds"] > 0

    # SIP-0094 removed the executor-side reply polling loop (consume_blocking +
    # invalidate_queue recovery). Two tests that asserted that mechanism —
    # transient-consume-error recovery and "uses long-block consume not short
    # poll" — are deleted here; their coverage moved to the reply substrate:
    # channel-close resubscribe is tested in tests/unit/comms/
    # test_rabbitmq_adapter.py (94.2b) and the router resolve path in
    # tests/unit/cycles/test_reply_router.py.


# ---------------------------------------------------------------------------
# SIP-0087: Prefect task-run lifecycle + contextvar scope + heartbeat
# ---------------------------------------------------------------------------


class TestDispatchTaskPrefectLifecycle:
    """Verify dispatch_task drives the Prefect task-run lifecycle, enters the
    correlation contextvar scope, and spawns the heartbeat."""

    @pytest.fixture
    def envelope(self):
        return TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev", "task_type": "dev.design"},
        )

    @pytest.fixture
    def mock_reporter(self):
        reporter = MagicMock()
        reporter.create_task_run = AsyncMock(return_value="tr_new")
        reporter.set_task_run_state = AsyncMock()
        return reporter

    def _build_dispatcher(self, mock_queue, mock_reporter=None):
        return TaskDispatcher(
            queue=mock_queue,
            reply_router=mock_queue.reply_router,
            task_timeout=5.0,
            workflow_tracker=mock_reporter,
        )

    def _wire_success_reply(self, mock_queue, task_id: str):
        """Seed the reply router so the dispatched task gets a SUCCEEDED reply."""
        mock_queue.reply_router.results[task_id] = TaskResult(
            task_id=task_id, status="SUCCEEDED", outputs={"summary": "ok", "artifacts": []}
        )

    async def test_creates_task_run_and_sets_running_when_prefect_enabled(
        self, mock_queue, mock_reporter, envelope
    ):
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(envelope, "run_001", flow_run_id="fr_abc")

        # #185: label prefixes with the agent (envelope.agent_id="neo"), not
        # the role ("dev") — proves the executor wires build_task_name through.
        mock_reporter.create_task_run.assert_awaited_once_with(
            "fr_abc", "task_abc", "neo: development.design"
        )
        # #506: transport-owned lifecycle — RUNNING at creation, terminal from
        # the result (the bridge no longer writes task-run state).
        assert mock_reporter.set_task_run_state.await_args_list == [
            call("tr_new", "RUNNING", "Running"),
            call("tr_new", "COMPLETED", "Completed"),
        ]

    async def test_no_prefect_calls_when_reporter_missing(self, mock_queue, envelope):
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter=None)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await dispatcher.dispatch_task(envelope, "run_001", flow_run_id="fr_abc")

        assert result.status == "SUCCEEDED"

    async def test_no_prefect_calls_when_flow_run_id_missing(
        self, mock_queue, mock_reporter, envelope
    ):
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(envelope, "run_001", flow_run_id=None)

        mock_reporter.create_task_run.assert_not_awaited()
        mock_reporter.set_task_run_state.assert_not_awaited()

    async def test_skips_creation_when_task_run_id_preallocated(
        self, mock_queue, mock_reporter, envelope
    ):
        # Sequential path pre-creates the task_run (so TASK_DISPATCHED can
        # emit it) and passes task_run_id in. _dispatch_task must not create
        # a second one — but it DOES re-enter RUNNING (#506): the supplied id
        # may be a prior attempt's already-terminal task run, and the retry
        # re-attempt was invisible in flight for exactly that reason (the
        # July-19 develop task heartbeating with no live row).
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(
                envelope, "run_001", flow_run_id="fr_abc", task_run_id="tr_preallocated"
            )

        mock_reporter.create_task_run.assert_not_awaited()
        assert mock_reporter.set_task_run_state.await_args_list == [
            call("tr_preallocated", "RUNNING", "Running"),
            call("tr_preallocated", "COMPLETED", "Completed"),
        ]

    async def test_failed_result_sets_terminal_failed(self, mock_queue, mock_reporter, envelope):
        # a FAILED reply must leave the row FAILED — before #506 nothing
        # transitioned an internally-created task run, so it hung RUNNING
        mock_queue.reply_router.results[envelope.task_id] = TaskResult(
            task_id=envelope.task_id, status="FAILED", outputs={}, error="boom"
        )
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(envelope, "run_001", flow_run_id="fr_abc")

        assert mock_reporter.set_task_run_state.await_args_list == [
            call("tr_new", "RUNNING", "Running"),
            call("tr_new", "FAILED", "Failed"),
        ]

    async def test_tracker_failure_never_breaks_dispatch(self, mock_queue, mock_reporter, envelope):
        # best-effort contract: a tracker transport error is logged, never raised
        mock_reporter.set_task_run_state = AsyncMock(side_effect=RuntimeError("prefect down"))
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            result = await dispatcher.dispatch_task(
                envelope, "run_001", flow_run_id="fr_abc", task_run_id="tr_x"
            )

        assert result.status == "SUCCEEDED"

    async def test_published_envelope_carries_run_ids(self, mock_queue, mock_reporter, envelope):
        """SIP-0087 B1: dispatched envelope on the wire carries flow_run_id /
        task_run_id so the agent can scope its handler logs to the right
        Prefect task pane."""
        published_payload: dict[str, object] = {}

        async def capture_publish(_queue_name, body):
            published_payload.update(json.loads(body)["payload"])

        mock_queue.publish.side_effect = capture_publish
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(
                envelope, "run_001", flow_run_id="fr_abc", task_run_id="tr_123"
            )

        assert published_payload["flow_run_id"] == "fr_abc"
        assert published_payload["task_run_id"] == "tr_123"

    async def test_published_envelope_run_ids_empty_when_prefect_disabled(
        self, mock_queue, envelope
    ):
        """No Prefect → run IDs serialize as empty strings (not nulls)."""
        published_payload: dict[str, object] = {}

        async def capture_publish(_queue_name, body):
            published_payload.update(json.loads(body)["payload"])

        mock_queue.publish.side_effect = capture_publish
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter=None)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(envelope, "run_001")

        assert published_payload["flow_run_id"] == ""
        assert published_payload["task_run_id"] == ""

    async def test_scopes_correlation_context_during_publish(
        self, mock_queue, mock_reporter, envelope
    ):
        """The publish coroutine must see the active CorrelationContext so
        any logs emitted during dispatch land in the right Prefect pane."""
        from squadops.telemetry.context import get_correlation_context

        seen: dict[str, object] = {}

        async def capture_ctx(*args, **kwargs):
            ctx = get_correlation_context()
            seen["cycle_id"] = ctx.cycle_id if ctx else None
            seen["flow_run_id"] = ctx.flow_run_id if ctx else None
            seen["task_run_id"] = ctx.task_run_id if ctx else None

        mock_queue.publish.side_effect = capture_ctx
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(
                envelope, "run_001", flow_run_id="fr_abc", task_run_id="tr_123"
            )

        assert seen == {
            "cycle_id": "cyc_001",
            "flow_run_id": "fr_abc",
            "task_run_id": "tr_123",
        }
        # Context must be cleared after dispatch returns.
        assert get_correlation_context() is None

    async def test_task_heartbeat_logs_periodically_under_contextvar_scope(
        self, mock_queue, envelope, caplog
    ):
        """``_task_heartbeat`` emits an INFO line per interval and carries
        the live correlation context so records are tagged for Prefect."""
        import logging as stdlog

        import squadops.execution.task_dispatcher as dfe
        from squadops.telemetry.context import (
            get_correlation_context,
            use_correlation_context,
            use_run_ids,
        )
        from squadops.telemetry.models import CorrelationContext

        dispatcher = self._build_dispatcher(mock_queue)

        seen_ids: list[tuple[str | None, str | None]] = []
        real_sleep = asyncio.sleep

        clock = {"now": 0.0}

        async def capturing_sleep(_interval: float) -> None:
            ctx = get_correlation_context()
            seen_ids.append((ctx.flow_run_id if ctx else None, ctx.task_run_id if ctx else None))
            clock["now"] += 60.0  # #560: the stdout line is milestone-paced, first at 60 s
            # Let the event loop advance; real sleep avoids tight-looping.
            await real_sleep(0)

        with (
            patch.object(dfe.asyncio, "sleep", capturing_sleep),
            patch.object(dfe.time, "monotonic", lambda: clock["now"]),
            caplog.at_level(stdlog.INFO, logger=dfe.__name__),
        ):
            base = CorrelationContext(cycle_id="cyc_001")
            with (
                use_correlation_context(base),
                use_run_ids(flow_run_id="fr_abc", task_run_id="tr_123"),
            ):
                hb = asyncio.create_task(dispatcher._task_heartbeat(envelope, interval=0.01))
                # Yield a few times so the heartbeat can iterate.
                for _ in range(5):
                    await real_sleep(0)
                hb.cancel()
                try:
                    await hb
                except asyncio.CancelledError:
                    pass

        messages = [r.getMessage() for r in caplog.records if "task_heartbeat" in r.getMessage()]
        assert messages, "expected at least one task_heartbeat log line"
        first = messages[0]
        assert "task_type=dev.design" in first
        assert "task_id=task_abc" in first
        # Heartbeat coroutine saw the active flow/task run IDs via contextvar
        # inheritance at create_task time.
        assert ("fr_abc", "tr_123") in seen_ids

    async def test_dispatch_task_cancels_heartbeat_on_return(
        self, mock_queue, mock_reporter, envelope
    ):
        """After ``_dispatch_task`` returns, no orphan heartbeat task should
        remain on the event loop."""
        self._wire_success_reply(mock_queue, envelope.task_id)
        dispatcher = self._build_dispatcher(mock_queue, mock_reporter)

        with patch(
            "squadops.execution.task_dispatcher.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatcher.dispatch_task(
                envelope, "run_001", flow_run_id="fr_abc", task_run_id="tr_123"
            )

        leftover = [
            t
            for t in asyncio.all_tasks()
            if t.get_name().startswith("prefect-heartbeat-") and not t.done()
        ]
        assert leftover == []


class TestPublishAndAwaitInvariants:
    """SIP-0094 cutover invariants of _publish_and_await: ordering (D14/#2),
    pending-future-leak safety on every exit path (#9/#10), concurrent
    first-dispatch (#13), and global task_id uniqueness across runs (D14)."""

    @staticmethod
    def _env(task_id="t1", agent_id="neo"):
        return TaskEnvelope(
            task_id=task_id,
            agent_id=agent_id,
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev"},
        )

    async def test_subscribes_and_registers_before_publish(
        self, dispatcher, mock_queue, reply_router
    ):
        """D14/#2: ensure_subscribed + register happen BEFORE publish, so a fast
        reply can't arrive before the consumer is live."""
        seen = {}

        async def _publish(queue_name, payload, delay_seconds=None):
            data = json.loads(payload)
            seen["registered"] = data["payload"]["task_id"] in reply_router.registered
            seen["subscribed"] = "neo" in reply_router.subscribed
            reply_router._autorespond(data["payload"])

        mock_queue.publish.side_effect = _publish

        await dispatcher._publish_and_await(self._env(), "run_001")

        assert seen == {"registered": True, "subscribed": True}

    async def test_publish_failure_removes_pending_future(
        self, dispatcher, mock_queue, reply_router
    ):
        """#10: if publish raises after register(), the pending future is dropped
        (no leak) and the error propagates."""
        mock_queue.publish.side_effect = RuntimeError("broker down")

        with pytest.raises(RuntimeError, match="broker down"):
            await dispatcher._publish_and_await(self._env("t_fail"), "run_001")

        assert "t_fail" in reply_router.cancelled
        assert "t_fail" not in reply_router._futures

    async def test_timeout_leaves_no_pending_future(self, dispatcher, reply_router):
        """#9: a timed-out dispatch cancels its future (no leak) and returns FAILED."""
        reply_router.suppress.add("t_to")
        dispatcher._task_timeout = 0.1

        result = await dispatcher._publish_and_await(self._env("t_to"), "run_001")

        assert result.status == "FAILED"
        assert "t_to" in reply_router.cancelled
        assert "t_to" not in reply_router._futures

    async def test_concurrent_dispatch_same_agent_both_resolve(
        self, dispatcher, mock_queue, reply_router
    ):
        """#13: two concurrent dispatches to one agent both resolve to their own
        results and both publish to that agent's comms queue."""
        reply_router.results["ta"] = TaskResult(
            task_id="ta", status="SUCCEEDED", outputs={"n": "a"}
        )
        reply_router.results["tb"] = TaskResult(
            task_id="tb", status="SUCCEEDED", outputs={"n": "b"}
        )

        ra, rb = await asyncio.gather(
            dispatcher._publish_and_await(self._env("ta"), "run_001"),
            dispatcher._publish_and_await(self._env("tb"), "run_001"),
        )

        assert ra.outputs["n"] == "a"
        assert rb.outputs["n"] == "b"
        pub_queues = [c.args[0] for c in mock_queue.publish.call_args_list]
        assert pub_queues.count("neo_comms") == 2

    async def test_cross_run_task_ids_dont_collide(self, dispatcher, reply_router):
        """D14: globally-unique task_ids from different runs resolve to their own
        results on the shared per-agent reply queue (no cross-run mixup)."""
        reply_router.results["task-run_aaaa-1"] = TaskResult(
            task_id="task-run_aaaa-1", status="SUCCEEDED", outputs={"r": "a"}
        )
        reply_router.results["task-run_bbbb-1"] = TaskResult(
            task_id="task-run_bbbb-1", status="SUCCEEDED", outputs={"r": "b"}
        )

        r1 = await dispatcher._publish_and_await(self._env("task-run_aaaa-1"), "run_aaaa")
        r2 = await dispatcher._publish_and_await(self._env("task-run_bbbb-1"), "run_bbbb")

        assert r1.outputs["r"] == "a"
        assert r2.outputs["r"] == "b"


class TestAcceptPatchToken:
    """#389: the "accept_patch" routing token returns success WITHOUT
    re-dispatching the task."""

    def _envelope(self):
        return TaskEnvelope(
            task_id="task_patch",
            agent_id="bob",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="builder.assemble",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "builder"},
        )

    def _cycle(self):
        from squadops.cycles.models import Cycle, TaskFlowPolicy

        return Cycle(
            cycle_id="cyc_001",
            project_id="proj_001",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
        )

    async def test_accept_patch_returns_success_without_redispatch(
        self, mock_queue, reply_router
    ) -> None:
        """Bug caught: an unhandled token falls through the retry loop and
        re-dispatches — the generative re-roll that clobbers the repair."""
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
            event_bus=MagicMock(),
        )
        envelope = self._envelope()
        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"], status="FAILED", error="acceptance failed"
        )

        async def handle_outcome(result):
            return "accept_patch"

        with patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock):
            task_succeeded, result = await dispatcher.dispatch_with_retry(
                envelope,
                envelope,
                self._cycle(),
                "run_001",
                handle_task_outcome=handle_outcome,
                screen_success=_unscreened,
                hand_off=None,
            )

        assert task_succeeded is True
        # The dispatcher hands back the raw failed result; the executor
        # substitutes the corrected one from its holder (#389).
        assert result.status == "FAILED"
        assert mock_queue.publish.await_count == 1

    async def test_a_success_the_screen_refuses_is_routed_and_its_redispatch_screened(
        self, mock_queue, reply_router
    ) -> None:
        """SIP-0109 §24do. Bug caught: a succeeded attempt returned as the task's success before
        the executor's screen refuses it, so a criterion that passes on the head is accepted; or a
        refusal emitted as ``task.succeeded``; or a re-dispatch after the refusal left unscreened."""
        events = MagicMock()
        dispatcher = TaskDispatcher(
            queue=mock_queue, reply_router=reply_router, task_timeout=5.0, event_bus=events
        )
        envelope = self._envelope()
        reply_router.responder = lambda env: TaskResult(task_id=env["task_id"], status="SUCCEEDED")
        screened: list[str] = []
        routed: list[TaskResult] = []

        async def screen(result):
            screened.append(result.status)
            if len(screened) == 1:
                return dataclasses.replace(result, status="FAILED", error="passes on the head")
            return result

        async def handle_outcome(result):
            routed.append(result)
            return "continue"

        with patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock):
            task_succeeded, result = await dispatcher.dispatch_with_retry(
                envelope,
                envelope,
                self._cycle(),
                "run_001",
                handle_task_outcome=handle_outcome,
                screen_success=screen,
                hand_off=None,
            )

        assert (task_succeeded, result.status) == (True, "SUCCEEDED")
        assert screened == ["SUCCEEDED", "SUCCEEDED"]
        assert [(r.status, r.error) for r in routed] == [("FAILED", "passes on the head")]
        assert mock_queue.publish.await_count == 2
        emitted = [c.args[0] for c in events.emit.call_args_list]
        assert emitted == [EventType.TASK_FAILED, EventType.TASK_SUCCEEDED]

    # ---------------------------------------------------------------------------
    # Cancellation probe (#586)
    # ---------------------------------------------------------------------------

    @pytest.mark.parametrize(
        ("evidence", "carried"),
        [({"duration_ms": 1234}, 1234.0), ({"duration_ms": "fast"}, None), (None, None)],
        ids=["a-number", "not-a-number", "no-evidence"],
    )
    async def test_a_success_carries_the_handlers_duration_to_the_authoring_metrics(
        self, mock_queue, reply_router, evidence, carried
    ) -> None:
        """#950 (SIP-0093 PR 93.4), entered at ``dispatch_with_retry`` with the real metrics
        bridge listening. Bugs caught: the handler's run time dropped on the way to the event, so
        the plan's authoring duration (and ``task_duration_ms``) is never recorded; a result
        without a number for it recorded as taking no time."""
        from squadops.events.bridges.metrics import MetricsBridge
        from squadops.events.models import CycleEvent

        metrics = MagicMock()
        bridge = MetricsBridge(metrics)
        events = MagicMock()
        events.emit.side_effect = lambda event_type, **kw: bridge.on_event(
            CycleEvent(
                event_id="e", occurred_at=datetime(2026, 12, 13, tzinfo=UTC), source_service="t",
                source_version="0", event_type=event_type, entity_type=kw["entity_type"],
                entity_id=kw["entity_id"], context=kw.get("context") or {},
                payload=kw.get("payload") or {}, sequence=1, semantic_key="k",
            )
        )  # fmt: skip
        dispatcher = TaskDispatcher(
            queue=mock_queue, reply_router=reply_router, task_timeout=5.0, event_bus=events
        )
        envelope = dataclasses.replace(self._envelope(), task_type="governance.merge_plan")
        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"], status="SUCCEEDED", execution_evidence=evidence
        )

        async def handle_outcome(result):
            return "continue"

        with patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock):
            await dispatcher.dispatch_with_retry(
                envelope, envelope, self._cycle(), "run_001",
                handle_task_outcome=handle_outcome, screen_success=_unscreened, hand_off=None,
            )  # fmt: skip

        recorded = {c.args[0]: c.kwargs for c in metrics.histogram.call_args_list}
        if carried is None:
            assert recorded == {}
        else:
            assert recorded["plan_authoring_duration_ms"] == {
                "value": carried,
                "labels": {"task_type": "governance.merge_plan"},
            }
            assert recorded["task_duration_ms"]["value"] == carried


class TestCancellationProbe:
    """§6.1 dispatch-boundary cancellation check.

    Before #586 this class documented the probe as "deliberately not wired"
    while ``CorrectionRunner`` documented itself as relying on it — so the only
    real check was the executor's between-task one, and a run cancelled inside
    a correction loop kept dispatching repairs for 2h20m.
    """

    def _envelope(self):
        return TaskEnvelope(
            task_id="task_repair",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.develop",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev"},
        )

    async def test_cancelled_run_raises_before_publishing(self, mock_queue, reply_router) -> None:
        """Bug caught: a repair dispatched onto a cancelled run — the #586 shape.

        The assertion that matters is ``publish`` never happening: raising after
        publish would still hand the agent an LLM task to burn.
        """
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
            is_cancelled=AsyncMock(return_value=True),
        )

        with pytest.raises(_CancellationError) as exc_info:
            await dispatcher.dispatch_task(self._envelope(), "run_001")

        assert "run_001" in str(exc_info.value)
        mock_queue.publish.assert_not_awaited()

    async def test_cancelled_run_creates_no_prefect_task_run(
        self, mock_queue, reply_router
    ) -> None:
        """Bug caught: probing after task-run creation orphans a RUNNING
        task_run in the Prefect UI for every cancelled dispatch."""
        tracker = AsyncMock()
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            workflow_tracker=tracker,
            task_timeout=5.0,
            is_cancelled=AsyncMock(return_value=True),
        )

        with pytest.raises(_CancellationError):
            await dispatcher.dispatch_task(self._envelope(), "run_001", flow_run_id="flow_001")

        tracker.create_task_run.assert_not_awaited()
        tracker.set_task_run_state.assert_not_awaited()

    async def test_live_run_dispatches_normally(self, mock_queue, reply_router) -> None:
        """Bug caught: a probe wired fail-closed (always raising) would kill
        every healthy run — the inverse regression of the fix."""
        probe = AsyncMock(return_value=False)
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
            is_cancelled=probe,
        )

        with patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock):
            result = await dispatcher.dispatch_task(self._envelope(), "run_001")

        assert result.status == "SUCCEEDED"
        mock_queue.publish.assert_awaited_once()
        probe.assert_awaited_once_with("run_001")

    async def test_probe_failure_propagates_rather_than_dispatching(
        self, mock_queue, reply_router
    ) -> None:
        """Bug caught: swallowing probe errors silently restores the #586
        behaviour — a registry blip would resume dispatching on a cancelled
        run. The between-task check this complements is fail-closed too."""
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
            is_cancelled=AsyncMock(side_effect=RuntimeError("registry down")),
        )

        with pytest.raises(RuntimeError, match="registry down"):
            await dispatcher.dispatch_task(self._envelope(), "run_001")

        mock_queue.publish.assert_not_awaited()

    async def test_a_run_cancelled_while_its_task_is_out_ends_the_wait(
        self, mock_queue, reply_router, monkeypatch, caplog
    ) -> None:
        """#1699 (deploy A's chain, cycle 2): the cancel told the agent to drop the task,
        nothing replied, and the wait ran its whole 1,800 s bound — then logged a timeout,
        retried, and finalized the cancelled run while the next cycle ran. Bug caught: a
        wait that asks about the cancel only before publishing."""
        monkeypatch.setattr("squadops.execution.task_dispatcher.CANCEL_PROBE_SECONDS", 0.01)
        reply_router.suppress.add("task_repair")  # the agent dropped it: nothing replies
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
            is_cancelled=AsyncMock(side_effect=[False, False, True]),
        )
        loop = asyncio.get_running_loop()
        started = loop.time()

        with caplog.at_level("INFO"), pytest.raises(_CancellationError):
            await dispatcher.dispatch_task(self._envelope(), "run_001")

        assert loop.time() - started < 1.0, "ended by the cancel, not the 5 s bound"
        assert "task_repair" not in reply_router._futures, "no pending future left behind"
        assert "dispatch_wait_ended_by_cancel task=task_repair run=run_001" in caplog.text
        assert "task_timeout" not in caplog.text

    async def test_a_probe_error_mid_wait_keeps_waiting_for_the_reply(
        self, mock_queue, reply_router, monkeypatch
    ) -> None:
        """Bug caught: a registry blip during a long wait abandoning a task its agent is still
        working. The wait's probe is not the fail-closed pre-dispatch one (#586)."""
        monkeypatch.setattr("squadops.execution.task_dispatcher.CANCEL_PROBE_SECONDS", 0.01)
        reply_router.suppress.add("task_repair")
        calls = 0

        async def probe(run_id: str) -> bool:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("registry blip")
            if calls == 3:  # the agent answers after the blip
                reply_router._futures["task_repair"].set_result(
                    TaskResult(task_id="task_repair", status="SUCCEEDED", outputs={})
                )
            return False

        dispatcher = TaskDispatcher(
            queue=mock_queue, reply_router=reply_router, task_timeout=5.0, is_cancelled=probe
        )

        result = await dispatcher.dispatch_task(self._envelope(), "run_001")

        assert result.status == "SUCCEEDED"
        assert calls == 3

    @pytest.mark.parametrize("replied", [True, False], ids=["replied", "no-reply"])
    async def test_a_probe_held_past_the_deadline_reads_the_reply_that_landed_meanwhile(
        self, mock_queue, reply_router, monkeypatch, replied
    ) -> None:
        """#3795: the probe waits while Postgres is away, and can hold this wait past its deadline.
        Bugs caught: work that an agent returned in time thrown away as a timeout; or a wait with no
        reply that no deadline ends."""
        monkeypatch.setattr("squadops.execution.task_dispatcher.CANCEL_PROBE_SECONDS", 0.01)
        reply_router.suppress.add("task_repair")
        calls = 0

        async def probe(run_id: str) -> bool:
            nonlocal calls
            calls += 1
            if calls == 2:
                if replied:
                    reply_router._futures["task_repair"].set_result(
                        TaskResult(task_id="task_repair", status="SUCCEEDED", outputs={})
                    )
                await asyncio.sleep(0.3)
            return False

        dispatcher = TaskDispatcher(
            queue=mock_queue, reply_router=reply_router, task_timeout=0.2, is_cancelled=probe
        )

        result = await asyncio.wait_for(
            dispatcher.dispatch_task(self._envelope(), "run_001"), timeout=5
        )

        assert (result.status, "task_timeout" in (result.outputs or {})) == (
            ("SUCCEEDED", False) if replied else ("FAILED", True)
        )

    async def test_unwired_probe_dispatches(self, mock_queue, reply_router) -> None:
        """Bug caught: making the probe mandatory breaks the standalone and
        in-memory compositions that construct a dispatcher without one."""
        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
        )

        with patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock):
            result = await dispatcher.dispatch_task(self._envelope(), "run_001")

        assert result.status == "SUCCEEDED"
        mock_queue.publish.assert_awaited_once()

    async def test_retry_loop_stops_when_cancelled_mid_flight(
        self, mock_queue, reply_router
    ) -> None:
        """Bug caught: cancel landing during a retry/correction sequence lets the
        loop re-dispatch anyway. Probing inside ``dispatch_task`` (not only at
        the loop top) is what bounds post-cancel work to the in-flight task."""
        from squadops.cycles.models import Cycle, TaskFlowPolicy

        cancelled = {"now": False}

        async def probe(run_id: str) -> bool:
            return cancelled["now"]

        dispatcher = TaskDispatcher(
            queue=mock_queue,
            reply_router=reply_router,
            task_timeout=5.0,
            event_bus=MagicMock(),
            is_cancelled=probe,
        )
        envelope = self._envelope()
        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"], status="FAILED", error="needs repair"
        )

        async def handle_outcome(result):
            # Stands in for the correction protocol: the run is cancelled while
            # the outcome is being routed, then the loop asks for a re-dispatch.
            cancelled["now"] = True
            return "continue"

        cycle = Cycle(
            cycle_id="cyc_001",
            project_id="proj_001",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
        )

        with (
            patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock),
            pytest.raises(_CancellationError),
        ):
            await dispatcher.dispatch_with_retry(
                envelope,
                envelope,
                cycle,
                "run_001",
                handle_task_outcome=handle_outcome,
                screen_success=_unscreened,
                hand_off=None,
            )

        # One dispatch happened (the in-flight task); the retry never published.
        assert mock_queue.publish.await_count == 1


class TestHeartbeatMilestones:
    """#560: the stdout heartbeat logs at 60, 300, 600 s and then every 600 s — a
    three-hour task emits ~21 lines instead of ~360."""

    def test_the_cadence(self):
        from squadops.execution.task_dispatcher import heartbeat_milestones

        gen = heartbeat_milestones(30.0)
        assert [next(gen) for _ in range(6)] == [60.0, 300.0, 600.0, 1200.0, 1800.0, 2400.0]

    def test_a_slow_poll_still_gets_its_first_line(self):
        from squadops.execution.task_dispatcher import heartbeat_milestones

        gen = heartbeat_milestones(120.0)
        assert [next(gen) for _ in range(3)] == [120.0, 1200.0, 1800.0]

    async def test_the_loop_logs_only_at_milestones(self, caplog):
        import logging as stdlog

        import squadops.execution.task_dispatcher as dfe
        from squadops.execution.task_dispatcher import TaskDispatcher

        envelope = TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev", "task_type": "dev.design"},
        )
        dispatcher = TaskDispatcher.__new__(TaskDispatcher)
        clock = {"now": 0.0}
        real_sleep = asyncio.sleep

        async def fake_sleep(_interval):
            clock["now"] += 30.0
            await real_sleep(0)

        with (
            patch.object(dfe.asyncio, "sleep", fake_sleep),
            patch.object(dfe.time, "monotonic", lambda: clock["now"]),
            caplog.at_level(stdlog.INFO, logger=dfe.__name__),
        ):
            hb = asyncio.create_task(dispatcher._task_heartbeat(envelope, interval=30.0))
            for _ in range(25):  # 25 polls × 30 s = 750 s of task time
                await real_sleep(0)
            hb.cancel()
            try:
                await hb
            except asyncio.CancelledError:
                pass
        lines = [r.getMessage() for r in caplog.records if "task_heartbeat" in r.getMessage()]
        elapsed = [float(ln.split("elapsed=")[1].split("s")[0]) for ln in lines]
        assert elapsed[:3] == [60.0, 300.0, 600.0], lines
        assert len(elapsed) <= 4


class TestTheDeclaredWaitTravelsWithTheTask:
    """1.8.2 item 15: the orchestrator's declared per-task wait is stamped on the task it
    publishes, so the agent bounds the handler by the same value, and a wait that runs out is
    logged as the bound firing."""

    @staticmethod
    def _envelope() -> TaskEnvelope:
        return TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
            metadata={"role": "dev"},
        )

    async def test_the_published_task_carries_the_declared_wait(self, dispatcher, mock_queue):
        """Bug this catches: the agent bounding its handler by its model-call timeout while
        this side waits on a different, declared value — two ends of one hang."""
        await dispatcher.dispatch_task(self._envelope(), "run_001")

        (call,) = [c for c in mock_queue.publish.await_args_list if c.args[0] == "neo_comms"]
        payload = json.loads(call.args[1])["payload"]
        assert payload["timeout"] == 5.0
        # #1648: and its run, so the agent can drop it when that run is cancelled.
        assert payload["metadata"]["run_id"] == "run_001"

    async def test_the_agent_drops_the_task_this_side_published_once_its_run_is_cancelled(
        self, dispatcher, mock_queue
    ):
        """#1648 wiring across the wire: the message this dispatcher publishes and the notice
        the cancel route publishes, each delivered to the agent's own subscription callback.
        Bug this catches: the run stamped under one key and read under another, or a notice
        shape one side writes and the other does not read — each side's tests pass, and no
        cancelled run's task is ever dropped."""
        from squadops.agents.entrypoint import AgentRunner
        from squadops.comms.queue_message import QueueMessage
        from squadops.comms.run_cancellation import control_queue, run_cancelled_notice

        await dispatcher.dispatch_task(self._envelope(), "run_001")
        (published,) = [c for c in mock_queue.publish.await_args_list if c.args[0] == "neo_comms"]

        with patch.object(AgentRunner, "__init__", lambda self, *a, **kw: None):
            runner = AgentRunner.__new__(AgentRunner)
        runner.agent_id = "neo"
        runner._queue = AsyncMock()
        runner.system = MagicMock()
        runner.system.orchestrator = AsyncMock()

        def delivered(queue_name, body):
            return QueueMessage(
                message_id="m",
                queue_name=queue_name,
                payload=body,
                receipt_handle="r",
                attributes={},
            )

        notice = json.dumps(run_cancelled_notice("cyc_001", ["run_001"]))
        await runner._process_control_message(delivered(control_queue("neo"), notice))
        await runner._process_comms_message(delivered("neo_comms", published.args[1]))

        runner.system.orchestrator.submit_task.assert_not_awaited()
        runner._queue.publish.assert_not_awaited()

    async def test_a_wait_that_runs_out_is_logged_as_the_bound_firing(
        self, dispatcher, reply_router, caplog
    ):
        """Bug this catches: the hang bound firing with no line a record can read, so the
        unattended-chain diagnostic's hang cycle reads as never having reached it."""
        reply_router.suppress.add("task_abc")
        dispatcher._task_timeout = 0.1
        with caplog.at_level("WARNING"):
            result = await dispatcher.dispatch_task(self._envelope(), "run_001")

        assert result.outputs["task_timeout"]["seconds"] == 0.1
        (line,) = [r.getMessage() for r in caplog.records if "task_timeout task=" in r.getMessage()]
        assert line.startswith(
            "task_timeout task=task_abc type=development.design agent=neo seconds=0.1"
        )


class TestARestartedRuntimesRedispatchIsAnsweredNotRerun:
    """#1929, across the real boundary: the message ``dispatch_task`` publishes is the one the
    agent's handler reads. A second dispatcher is a restarted runtime: its re-dispatch of a task
    the agent finished is answered with the agent's reply. Its own retry runs fresh.

    Bug caught: the re-attach's copy of the in-flight task run in full by the agent (live on
    2026-10-03: one framing task sent three times, the copies run while the real next task
    shared the GPU). And the over-correction, a retry answered from the store with its own
    failure, so a failed task never ran again."""

    @staticmethod
    def _agent():
        from squadops.agents.entrypoint import AgentRunner
        from squadops.tasks.models import TaskResult

        with patch.object(AgentRunner, "__init__", lambda self, *a, **kw: None):
            agent = AgentRunner.__new__(AgentRunner)
        agent.agent_id, agent.role = "neo", "dev"
        agent._queue = AsyncMock()
        agent._config = MagicMock()
        agent.system = MagicMock()
        agent.system.orchestrator = AsyncMock()
        agent.system.orchestrator.submit_task.return_value = TaskResult(
            task_id="task_abc", status="SUCCEEDED", outputs={"summary": "designed"}
        )
        agent.system.ports.llm_observability = None
        return agent

    @staticmethod
    async def _sent(dispatcher, mock_queue, envelope) -> dict:
        with patch("squadops.execution.task_dispatcher.asyncio.sleep", new_callable=AsyncMock):
            await dispatcher.dispatch_task(envelope, "run_001")
        return json.loads(mock_queue.publish.call_args.args[1])

    async def test_the_restarted_runtime_is_answered_and_its_retry_runs(
        self, mock_queue, reply_router
    ):
        envelope = TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="development.design_plan",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
        )
        before = TaskDispatcher(queue=mock_queue, reply_router=reply_router, task_timeout=5.0)
        restarted = TaskDispatcher(queue=mock_queue, reply_router=reply_router, task_timeout=5.0)
        agent = self._agent()

        runs, replies, sends = [], [], []
        for dispatcher in (before, restarted, restarted):  # the original, the copy, a retry
            message = await self._sent(dispatcher, mock_queue, envelope)
            await agent._handle_task_envelope(message, message["metadata"])
            runs.append(agent.system.orchestrator.submit_task.await_count)
            replies.append(json.loads(agent._queue.publish.call_args.args[1]))
            sends.append(message["payload"]["metadata"]["dispatch_id"])

        assert runs == [1, 1, 2]  # the copy is answered, the retry runs
        # with the reply the original sent, named as the answer to the copy's own send (#2932)
        assert replies[1]["payload"] == replies[0]["payload"]
        assert [r["metadata"]["dispatch_id"] for r in replies] == sends


class _SendRecord(TaskAttemptsPort):
    """The agent's delivery record (#1977), held in this process."""

    def __init__(self) -> None:
        self.attempts: dict[str, int] = {}
        self.done: set[str] = set()

    async def completed(self, key: str) -> bool:
        return key in self.done

    async def begin_attempt(self, key: str) -> int:
        self.attempts[key] = self.attempts.get(key, 0) + 1
        return self.attempts[key]

    async def mark_completed(self, key: str) -> None:
        self.done.add(key)


class TestTheRuntimesNextSendOfATaskIsNotARedelivery:
    """#2333, across the real boundary and through the agent's comms path, where its delivery
    record (#1977, SIP-Agent-Comms-Delivery-Guarantees §5.3c) reads each delivery. The runtime
    sends a task again under its own id for a fresh execution: a retry, or the original task's
    re-run after a correction round's patch retest fails. The broker delivers one send again when
    its ack is lost.

    Bug caught: the record keyed by the task id alone, so the runtime's next send of a task that
    had replied once was acked as a duplicate, never run and never answered, and the runtime
    waited out its per-task wait (R5's pair, 2026-10-15: three times on one roll, and two
    correction rounds briefed on a timeout instead of the failing suite). And the
    over-correction: a broker redelivery of a send that completed, run again."""

    @staticmethod
    def _delivered(message: dict, n: int, *, redelivered: bool) -> QueueMessage:
        return QueueMessage(
            message_id=str(n),
            queue_name="neo_comms",
            payload=json.dumps(message),
            receipt_handle=str(n),
            attributes={"redelivered": redelivered},
        )

    async def test_each_send_runs_or_is_answered_and_a_redelivery_of_one_is_not_run(
        self, mock_queue, reply_router
    ):
        envelope = TaskEnvelope(
            task_id="task_abc",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type="qa.test",
            correlation_id="corr",
            causation_id="cause",
            trace_id="trace",
            span_id="span",
        )
        before = TaskDispatcher(queue=mock_queue, reply_router=reply_router, task_timeout=5.0)
        restarted = TaskDispatcher(queue=mock_queue, reply_router=reply_router, task_timeout=5.0)
        agent = TestARestartedRuntimesRedispatchIsAnsweredNotRerun._agent()
        agent._task_attempts = _SendRecord()
        agent._delivery = CommsDeliveryConfig()
        sent = TestARestartedRuntimesRedispatchIsAnsweredNotRerun._sent

        runs, replies = [], []
        deliveries = []
        for n, dispatcher in enumerate((before, before, restarted), start=1):
            deliveries.append(
                self._delivered(await sent(dispatcher, mock_queue, envelope), n, redelivered=False)
            )
        # the first send, its re-run from the same runtime, and a restarted runtime's copy; then
        # the broker hands the re-run back, its ack lost
        deliveries.append(dataclasses.replace(deliveries[1], attributes={"redelivered": True}))
        for delivery in deliveries:
            await agent._process_comms_message(delivery)
            runs.append(agent.system.orchestrator.submit_task.await_count)
            replies.append(agent._queue.publish.await_count)

        assert runs == [1, 2, 2, 2]  # the re-run runs; the copy is answered; the redelivery isn't
        assert replies == [1, 2, 3, 3]
