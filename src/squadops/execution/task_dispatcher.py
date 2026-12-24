"""Task-dispatch collaborator (SIP-0097 §6.1).

Owns the request/reply transport, moved verbatim from
``DispatchedFlowExecutor``: ``dispatch_task`` / ``dispatch_with_retry`` /
``create_task_run_if_enabled`` (the callers' surface) and the internal
``_publish_and_await`` / ``_task_heartbeat`` / ``_start_task_activity`` /
``_finish_task_activity``. This is the slice-5 "transport last" extraction:
``CorrectionRunner`` and ``PulseBoundaryRunner`` now depend on this class
directly, retiring their interim executor-supplied dispatch callables
(AC#9).

Per the SIP-0097 observability ownership rule, per-task observability
(RuntimeActivity, Prefect task-run lifecycle, correlation-context scoping)
starts and finishes here.

Outcome *classification/routing* stays with the executor's orchestration
loop (§6.1): ``dispatch_with_retry`` receives the executor's routing
decision as a per-call ``handle_task_outcome`` closure and only acts on the
returned action token — the decision logic never moves.

Cancellation (§6.1 probe, #586): this class owns the dispatch-boundary
check. ``dispatch_task`` probes ``is_cancelled`` before publishing, so no
agent work starts on a cancelled run — on *any* path through this
transport, including the correction/repair and pulse-boundary dispatches
whose runners depend on this class directly. The orchestration loops keep
their own between-task checks; those alone left the long-running paths
uncovered, because a correction loop dispatches many tasks without ever
returning to the loop top (#586: a cancelled run burned five correction
attempts over 2h20m).

The §6.1 LLM observability dependency remains untaken: per-task generation
traces are recorded agent-side today, so the port is not wired until this
class has a real use for it.
"""

from __future__ import annotations

import asyncio
import contextvars
import dataclasses
import json
import logging
import time
import uuid
from typing import TYPE_CHECKING, Any

from squadops.comms.run_cancellation import RUN_ID_METADATA_KEY
from squadops.comms.task_delivery import DISPATCH_ID_METADATA_KEY
from squadops.comms.task_replay import DISPATCH_BOOT_METADATA_KEY
from squadops.cycles.llm_usage import RunUsageAccumulator
from squadops.cycles.run_loop_summary import RunFacts, revision_forms_of
from squadops.cycles.task_times import TaskTimes
from squadops.events.types import EventType
from squadops.execution.execution_errors import (
    _CancellationError,
    end_the_run_if_its_model_server_stayed_away,
)
from squadops.execution.task_naming import build_task_name
from squadops.runtime import reasons
from squadops.tasks.models import TaskResult, TaskResultStatus
from squadops.telemetry.context import use_correlation_context, use_run_ids
from squadops.telemetry.models import CorrelationContext

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from squadops.cycles.models import Cycle
    from squadops.execution.reply_router import ReplyRouter
    from squadops.ports.comms.queue import QueuePort
    from squadops.ports.cycles.workflow_tracker import WorkflowTrackerPort
    from squadops.ports.events.cycle_event_bus import CycleEventBusPort
    from squadops.ports.runtime.activity import RuntimeActivityPort
    from squadops.tasks.models import TaskEnvelope

logger = logging.getLogger(__name__)


#: The stdout heartbeat's milestones (#560): the first three say "still running" early,
#: then one line per ten minutes. The polling ``interval`` bounds how late a milestone
#: line can be.
_HEARTBEAT_MILESTONES = (60.0, 300.0, 600.0)
_HEARTBEAT_PERIOD = 600.0

#: #3266: how long a task cancelled during its hand-off's verdict read may take to close its
#: activity and its task run, inside the cancel's own handling.
CANCEL_SETTLE_SECONDS = 5.0

#: How often an open reply wait asks whether its run was cancelled (#1699). A cancel tells the
#: agent to drop the task and nothing replies (#1648), so without this the wait ran on to the
#: declared bound — 1,800 s on deploy A — and then retried and finalized the cancelled run
#: while the next cycle ran. One registry read per in-flight task per interval.
CANCEL_PROBE_SECONDS = 10.0


@dataclasses.dataclass(frozen=True)
class HandOff:
    """How a reply that leaves the task's verdict to another reader is told, and read (#3000).

    The executor supplies it for a task that can hand off (a product's ``qa.test``, whose suite
    the product's own runner judges, #2949). The transport owns the task's terminal signals
    (#506), and a hand-off's reply is no verdict: its Prefect task run, its activity and its
    ending event are held until ``accepted`` answers.
    """

    #: Whether a failed reply is a hand-off. Pure: it reads the reply and nothing else.
    left: Callable[[TaskResult], bool]
    #: Whether the reader the reply was left to accepted it. Asked once, before the attempt is
    #: routed, so the task ends on the verdict and not on the correction that may follow.
    accepted: Callable[[TaskResult], Awaitable[bool]]


@dataclasses.dataclass(frozen=True)
class _OpenTask:
    """A dispatched task whose terminal signals are still to be set: a hand-off's."""

    activity_id: str | None
    task_run_id: str | None


@dataclasses.dataclass
class _Hold:
    """One ``dispatch_with_retry`` attempt's request that a hand-off be left open, and the open
    task ``dispatch_task`` left for it."""

    left: Callable[[TaskResult], bool]
    open: _OpenTask | None = None


#: The hold of the attempt being dispatched, set by ``dispatch_with_retry`` for the one
#: ``dispatch_task`` call it makes and cleared before anything else is dispatched (#3000).
#: ``dispatch_task`` keeps its signature, which the correction, repair and pulse paths call and
#: every test double of it mirrors; no other caller sets this, so they settle as they always did.
_ATTEMPT_HOLD: contextvars.ContextVar[_Hold | None] = contextvars.ContextVar(
    "squadops_task_attempt_hold", default=None
)


def heartbeat_milestones(interval: float):
    """Elapsed seconds at which the stdout heartbeat logs: 60, 300, 600, 1200, 1800, …
    An interval longer than the first milestone starts at the interval instead, so a
    test or an operator that polls slowly still sees the first line."""
    first = _HEARTBEAT_MILESTONES if interval <= _HEARTBEAT_MILESTONES[0] else (interval,)
    yield from first
    at = max(first[-1], _HEARTBEAT_PERIOD)
    while True:
        at += _HEARTBEAT_PERIOD
        yield at


class TaskDispatcher:
    """Publishes tasks to agent queues and awaits replies (SIP-0094 pattern).

    Plain injected collaborator (not a port); the executor composes a
    default from its own deps. Independently unit-testable without a
    ``DispatchedFlowExecutor`` instance.
    """

    def __init__(
        self,
        queue: QueuePort | None = None,
        reply_router: ReplyRouter | None = None,
        workflow_tracker: WorkflowTrackerPort | None = None,
        activity_port: RuntimeActivityPort | None = None,
        event_bus: CycleEventBusPort | None = None,
        *,
        # 1.8.2 item 15: declared by whoever composes the dispatcher, never defaulted here.
        task_timeout: float,
        is_cancelled: Callable[[str], Awaitable[bool]] | None = None,
        record_authoring_envelope: Callable[[str, dict[str, Any]], Awaitable[Any]] | None = None,
    ) -> None:
        self._queue = queue
        self._reply_router = reply_router
        self._workflow_tracker = workflow_tracker
        self._activity_port = activity_port
        self._event_bus = event_bus
        self._task_timeout = task_timeout
        # §6.1 cancellation probe (#586). Executor-supplied callable, the same
        # idiom as ``store_artifact`` / ``handle_task_outcome``: the transport
        # asks "is this run cancelled?" without taking a registry dependency.
        self._is_cancelled = is_cancelled
        # SIP-0110 §0.11 (#2105): executor-supplied, the same idiom: every reply that carries an
        # authoring seam's envelope is recorded here, on every dispatch path, without the
        # transport taking a registry dependency.
        self._record_authoring_envelope = record_authoring_envelope
        # #1929: this process's boot. Every dispatch carries it, so an agent can tell a restarted
        # runtime asking again for a task it finished from this process's own retry.
        self._boot = uuid.uuid4().hex
        # SIP-0108 §4.1: every reply of a run adds its task's LLM usage here, where every
        # dispatch returns — tasks, retries, correction steps and retests alike — and
        # finalization takes the sum for the run's durable summary.
        self._run_usage: dict[str, RunUsageAccumulator] = {}
        # #1710: every reply's revision forms, kept for the run's durable summary beside its usage.
        self._run_revision_forms: dict[str, list[dict]] = {}
        # #1937: the run's latest lint reading of the tree a qa task evaluated, with that task.
        self._run_lint_findings: dict[str, dict] = {}
        # #3356: when each dispatch of the run began and ended, on this process's clock.
        self._run_task_spans: dict[str, list[tuple[float, float]]] = {}

    def take_run_facts(self, run_id: str) -> RunFacts:
        """What the run's dispatches left for its summary so far, released: called once, at run
        finalization. A run re-attached after a restart has the facts of this process alone."""
        return RunFacts(
            usage=self._run_usage.pop(run_id, RunUsageAccumulator()).summary(),
            task_times=TaskTimes.of(self._run_task_spans.pop(run_id, [])),
            revision_forms=tuple(self._run_revision_forms.pop(run_id, [])),
            lint_findings=self._run_lint_findings.pop(run_id, None),
        )

    # SIP-0087: task-run lifecycle lives here (moved out of WorkflowTrackerBridge) so
    # the task_run_id is known before the agent starts producing logs.
    async def create_task_run_if_enabled(
        self,
        flow_run_id: str | None,
        envelope: TaskEnvelope,
    ) -> str | None:
        """Create a Prefect task_run + set RUNNING. Returns task_run_id or None."""
        if self._workflow_tracker is None or not flow_run_id:
            return None
        task_name = build_task_name(envelope)
        task_run_id = await self._workflow_tracker.create_task_run(
            flow_run_id, envelope.task_id, task_name
        )
        await self._set_task_run_state(task_run_id, "RUNNING", "Running")
        return task_run_id

    async def _set_task_run_state(
        self, task_run_id: str | None, state_type: str, state_name: str
    ) -> None:
        """Best-effort task-run state transition; a tracker failure never touches dispatch."""
        if self._workflow_tracker is None or not task_run_id:
            return
        try:
            await self._workflow_tracker.set_task_run_state(task_run_id, state_type, state_name)
        except Exception:
            logger.warning(
                "best-effort set_task_run_state(%s, %s) failed",
                task_run_id,
                state_type,
                exc_info=True,
            )

    async def _task_heartbeat(
        self,
        envelope: TaskEnvelope,
        *,
        interval: float,
    ) -> None:
        """Log a heartbeat line every ``interval`` seconds until cancelled.

        Runs inside the task's ``use_run_ids`` scope (contextvars copy across
        ``asyncio.create_task``), so emitted records carry the active
        flow_run_id + task_run_id and land in the right Prefect pane.
        """
        start = time.monotonic()
        task_type = (
            envelope.metadata.get("task_type", envelope.task_type)
            if envelope.metadata
            else envelope.task_type
        )
        # #560: milestone cadence on the stdout line — 60 s, 300 s, 600 s, then every
        # 600 s — instead of one line per ``interval``: a three-hour task used to emit ~360.
        # The Prefect-side heartbeat (SIP-0087) is a separate coroutine and is untouched.
        milestones = iter(heartbeat_milestones(interval))
        next_at = next(milestones)
        while True:
            await asyncio.sleep(interval)
            elapsed = time.monotonic() - start
            if elapsed < next_at:
                continue
            logger.info(
                "task_heartbeat elapsed=%.1fs task_type=%s task_id=%s",
                elapsed,
                task_type,
                envelope.task_id,
            )
            while next_at <= elapsed:
                next_at = next(milestones)

    async def _raise_if_cancelled(self, run_id: str) -> None:
        """Raise ``_CancellationError`` when the run has been cancelled (#586).

        No-op when no probe is wired (standalone unit tests, in-memory
        compositions). Probe errors propagate deliberately — the between-task
        check this complements has always been fail-closed, and a probe that
        silently swallowed registry errors would reintroduce the very
        "cancel doesn't stop it" behaviour this exists to prevent.
        """
        if self._is_cancelled is None:
            return
        if await self._is_cancelled(run_id):
            logger.info("Dispatch cancelled: run %s is cancelled", run_id)
            raise _CancellationError(run_id)

    async def dispatch_task(
        self,
        envelope: TaskEnvelope,
        run_id: str,
        *,
        flow_run_id: str | None = None,
        task_run_id: str | None = None,
        heartbeat_interval: float = 30.0,
    ) -> TaskResult:
        """Publish task to agent queue, wait for result on reply queue.

        If ``task_run_id`` is not supplied but ``flow_run_id`` is and a
        :class:`WorkflowTrackerPort` is wired, one is created here — supports
        correction/repair paths that don't pre-create the workflow run.

        #506: the task-run lifecycle is transport-owned end to end — every
        dispatch (re-)enters ``RUNNING`` (a retry re-attempt arrives with a
        prior attempt's already-terminal id), and the terminal state is set
        from the result here, never left to an event bridge that may not know
        the id. All best-effort; tracker failures never touch dispatch.

        Enters a ``CorrelationContext`` scope with flow/task run IDs so the
        ``PrefectLogHandler`` scopes handler logs to the right Prefect task
        pane, and spawns a periodic heartbeat coroutine so long-running LLM
        calls show liveness in the UI.

        Raises:
            _CancellationError — the run was cancelled before this dispatch
                (§6.1 probe, #586). Raised before any Prefect task run is
                created and before publish, so a cancelled run starts no
                further agent work on any path through this transport.
        """
        await self._raise_if_cancelled(run_id)

        if task_run_id is None:
            task_run_id = await self.create_task_run_if_enabled(flow_run_id, envelope)
        else:
            # #506: a SUPPLIED id may be a prior attempt's task run, already
            # terminal (dispatch_with_retry re-dispatches with the same id) —
            # re-enter RUNNING so the in-flight attempt is visible. For a
            # freshly-created id this is an idempotent duplicate. Prefect's own
            # retry model: one task run, state history carries the attempts.
            await self._set_task_run_state(task_run_id, "RUNNING", "Running")

        # SIP-0087 B1: propagate run IDs to the agent over the wire so the
        # agent's PrefectLogHandler can scope handler logs to the right task
        # pane. The agent enters use_correlation_context(...) on receipt.
        envelope = dataclasses.replace(
            envelope,
            flow_run_id=flow_run_id or "",
            task_run_id=task_run_id or "",
        )

        base_ctx = CorrelationContext.from_envelope(
            envelope,
            agent_id=envelope.agent_id or "",
            agent_role=(envelope.metadata.get("role") if envelope.metadata else None),
        )

        with (
            use_correlation_context(base_ctx),
            use_run_ids(flow_run_id=flow_run_id, task_run_id=task_run_id),
        ):
            heartbeat = asyncio.create_task(
                self._task_heartbeat(envelope, interval=heartbeat_interval),
                name=f"prefect-heartbeat-{envelope.task_id}",
            )
            # SIP-0089 §4.4: open a RuntimeActivity for this task (best-effort).
            activity_id = await self._start_task_activity(envelope)
            usage = self._run_usage.setdefault(run_id, RunUsageAccumulator())
            started = time.monotonic()
            try:
                result = await self._publish_and_await(envelope, run_id)
            except BaseException:
                # No reply to read usage from: counted by task id, never as zero.
                usage.record(str(envelope.task_type), envelope.task_id, None)
                # Reply wait raised (rare — _publish_and_await usually returns a
                # FAILED TaskResult): record the task activity as failed.
                await self._finish_task_activity(activity_id, None)
                # #506: terminal task-run state is transport-owned (SIP-0097:
                # per-task observability starts AND finishes here), so every
                # dispatch path — including retry re-attempts and internally-
                # created ids — leaves the row consistent with reality.
                await self._set_task_run_state(task_run_id, "FAILED", "Failed")
                raise
            else:
                usage.record(
                    str(envelope.task_type),
                    envelope.task_id,
                    result.llm_usage if result is not None else None,
                )
                self._run_revision_forms.setdefault(run_id, []).extend(
                    revision_forms_of(
                        envelope.task_id,
                        str(envelope.task_type),
                        result.outputs if result is not None else None,
                    )
                )
                if result is not None and result.authoring_envelope:
                    await self._record_envelope(run_id, result.authoring_envelope)
                lint = (result.outputs or {}).get("lint_findings") if result is not None else None
                if isinstance(lint, dict):
                    self._run_lint_findings[run_id] = {"task_id": envelope.task_id, **lint}
                hold = _ATTEMPT_HOLD.get()
                if (
                    hold is not None
                    and result is not None
                    and result.status != TaskResultStatus.SUCCEEDED
                    and hold.left(result)
                ):
                    # #3000: the reply left the verdict to another reader. The task isn't
                    # failed, and nothing here says it is: ``dispatch_with_retry`` ends it on
                    # the verdict (``_settle``).
                    hold.open = _OpenTask(activity_id, task_run_id)
                    return result
                await self._finish_task_activity(activity_id, result)
                if result is not None and result.status == TaskResultStatus.SUCCEEDED:
                    await self._set_task_run_state(task_run_id, "COMPLETED", "Completed")
                else:
                    await self._set_task_run_state(task_run_id, "FAILED", "Failed")
                return result
            finally:
                self._run_task_spans.setdefault(run_id, []).append((started, time.monotonic()))
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass

    async def _start_task_activity(self, envelope: TaskEnvelope) -> str | None:
        """Open a RuntimeActivity for a dispatched cycle task (§4.4, executor-side).

        Best-effort: returns the activity id, or None when disabled/failed — it
        must never raise, so observability can't break dispatch. D9 (one active
        activity per agent) is enforced by the partial unique index; a leftover
        active row from a prior crashed task is superseded by the adapter and the
        insert retried (#561), so the swallow below no longer hides a permanently
        dead tracking surface — it catches genuine failures only.
        """
        if self._activity_port is None:
            return None
        try:
            activity = await self._activity_port.start_activity(
                envelope.agent_id,
                mode="cycle",
                activity_type=envelope.task_type,
                goal=envelope.task_name or f"{envelope.task_type} ({envelope.cycle_id})",
                source_kind="cycle_task",
                source_ref=envelope.task_id,
                cycle_id=envelope.cycle_id,
                task_id=envelope.task_id,
            )
            return activity.runtime_activity_id
        except Exception:
            logger.warning(
                "best-effort start_activity failed for task %s", envelope.task_id, exc_info=True
            )
            return None

    async def _finish_task_activity(
        self, activity_id: str | None, result: TaskResult | None
    ) -> None:
        """Terminate a task's RuntimeActivity (§4.4, executor-side, best-effort).

        SUCCEEDED → complete; anything else (FAILED/CANCELED/raised/None) → fail.
        Never raises. `update_state`'s active-only guard makes this safe even if
        the activity was already terminalized elsewhere.
        """
        if self._activity_port is None or activity_id is None:
            return
        try:
            if result is not None and result.status == TaskResultStatus.SUCCEEDED:
                await self._activity_port.complete_activity(activity_id)
            else:
                reason = (result.error if result is not None else None) or reasons.ACTIVITY_FAILED
                await self._activity_port.fail_activity(activity_id, reason)
        except Exception:
            logger.warning("best-effort finish_activity failed for %s", activity_id, exc_info=True)

    async def _settle(self, open_task: _OpenTask, *, accepted: bool, reason: str) -> None:
        """End a held task on its verdict (#3000): its activity and its Prefect task run read
        completed for an accepted hand-off, and failed, with ``reason``, for any other.
        Best-effort and never raises, as every signal here is."""
        if self._activity_port is not None and open_task.activity_id is not None:
            try:
                if accepted:
                    await self._activity_port.complete_activity(open_task.activity_id)
                else:
                    await self._activity_port.fail_activity(
                        open_task.activity_id, reason or reasons.ACTIVITY_FAILED
                    )
            except Exception:
                logger.warning(
                    "best-effort finish_activity failed for %s",
                    open_task.activity_id,
                    exc_info=True,
                )
        if accepted:
            await self._set_task_run_state(open_task.task_run_id, "COMPLETED", "Completed")
        else:
            await self._set_task_run_state(open_task.task_run_id, "FAILED", "Failed")

    async def _settle_cancelled(self, open_task: _OpenTask) -> None:
        """End a held task whose run was cancelled while its verdict was read (#3266): its
        activity aborted with the reason the cancel's own sweep gives, and its Prefect task run
        ``Cancelled``. A cancel is no failure, so nothing is failed or counted as one.
        Best-effort and never raises, as ``_settle`` is. Bounded by ``CANCEL_SETTLE_SECONDS``:
        it runs inside the cancel's handling, and a store that doesn't answer must not hold a
        cancelled run open; what it didn't close, the cancel's sweep does."""
        try:
            await asyncio.wait_for(self._close_cancelled(open_task), CANCEL_SETTLE_SECONDS)
        except TimeoutError:
            logger.warning(
                "a cancelled task's activity and task run weren't closed within %ss; the cancel "
                "goes on, and its sweep closes what's left (task run %s)",
                CANCEL_SETTLE_SECONDS,
                open_task.task_run_id,
            )

    async def _close_cancelled(self, open_task: _OpenTask) -> None:
        if self._activity_port is not None and open_task.activity_id is not None:
            try:
                await self._activity_port.abort_activity(
                    open_task.activity_id, reasons.ACTIVITY_STRANDED_AT_CANCEL
                )
            except Exception:
                logger.warning(
                    "best-effort abort_activity failed for %s",
                    open_task.activity_id,
                    exc_info=True,
                )
        await self._set_task_run_state(open_task.task_run_id, "CANCELLED", "Cancelled")

    async def _record_envelope(self, run_id: str, envelope: dict[str, Any]) -> None:
        """Record one authoring envelope (SIP-0110 §0.11). Beside execution: a failure to record
        is logged and never fails, holds or changes the task, whose reply is already here."""
        if self._record_authoring_envelope is None:
            logger.warning(
                "authoring_envelope_not_recorded: no recorder wired",
                extra={"run_id": run_id, "task_id": envelope.get("task_id")},
            )
            return
        try:
            await self._record_authoring_envelope(run_id, envelope)
        except Exception:
            logger.warning(
                "authoring_envelope_not_recorded",
                extra={"run_id": run_id, "task_id": envelope.get("task_id")},
                exc_info=True,
            )

    async def _publish_and_await(
        self,
        envelope: TaskEnvelope,
        run_id: str,
    ) -> TaskResult:
        """Dispatch over ``{agent_id}_comms`` and await the reply via the router.

        SIP-0094: replaces the per-run ``cycle_results_{run_id}`` polling loop
        with a long-lived per-agent subscription. The reply for ``task_id`` is
        delivered through :class:`ReplyRouter`, which resolves the future this
        method awaits.

        Invariants:
        - **Ordering (D14/#2):** ``ensure_subscribed → register → publish`` — the
          consumer is live before any reply can arrive (no first-dispatch race).
        - **No pending-future leak (#9):** every exit path — success, timeout,
          publish failure, router/await failure, cancellation — removes
          ``task_id`` from the router so it never lingers.
        """
        if self._reply_router is None:
            raise RuntimeError(
                "DispatchedFlowExecutor requires a ReplyRouter to dispatch (SIP-0094)"
            )

        reply_queue = f"{envelope.agent_id}_replies"
        queue_name = f"{envelope.agent_id}_comms"
        # 1.8.2 item 15: the declared per-task wait travels with the task, so the agent bounds
        # its handler by the same value this side waits on — not by its model-call timeout.
        # #1648: and its run, so the agent can drop it when that run is cancelled. #1929: and
        # this process's boot, so a task finished for an earlier boot is answered, not re-run.
        # #2333: and this send's own id, so the agent tells the broker's redelivery of it from
        # this process's next send of the same task, which is a fresh execution.
        envelope = dataclasses.replace(
            envelope,
            timeout=self._task_timeout,
            metadata={
                **(envelope.metadata or {}),
                RUN_ID_METADATA_KEY: run_id,
                DISPATCH_BOOT_METADATA_KEY: self._boot,
                DISPATCH_ID_METADATA_KEY: uuid.uuid4().hex,
            },
        )

        # Open the agent's reply subscription and register our future BEFORE
        # publishing, so a fast reply can't arrive before we're listening.
        await self._reply_router.ensure_subscribed(envelope.agent_id)
        fut = self._reply_router.register(
            envelope.task_id, envelope.metadata[DISPATCH_ID_METADATA_KEY]
        )

        message = {
            "action": "comms.task",
            "metadata": {
                "reply_queue": reply_queue,
                "correlation_id": envelope.correlation_id,
            },
            "payload": envelope.to_dict(),
        }

        # #10: if publish fails after register(), the agent never got the task —
        # drop the pending future so it doesn't leak.
        try:
            await self._queue.publish(queue_name, json.dumps(message))
        except Exception:
            self._reply_router.cancel(envelope.task_id)
            raise

        logger.info(
            "Dispatched task %s (%s) to %s, awaiting reply on %s",
            envelope.task_id,
            envelope.task_type,
            queue_name,
            reply_queue,
        )

        try:
            return await self._await_reply(fut, envelope, run_id)
        except _CancellationError:
            # #1699: the run was cancelled while its task was out. Nothing will reply, and
            # the executor ends the run as cancelled — no timeout, no retry.
            self._reply_router.cancel(envelope.task_id)
            raise
        except asyncio.CancelledError:
            self._reply_router.cancel(envelope.task_id)
            raise
        except TimeoutError:
            self._reply_router.cancel(envelope.task_id)
            # 1.8.2 item 15: one line per declared wait that ran out, so a record can read the
            # hang bound firing (the unattended-chain diagnostic's hang cycle) from the log.
            logger.warning(
                "task_timeout task=%s type=%s agent=%s seconds=%s — the declared per-task wait "
                "ran out; the task is failed as a typed fact (#995)",
                envelope.task_id,
                envelope.task_type,
                envelope.agent_id,
                self._task_timeout,
            )
            # #995: the timeout is a MACHINE FACT on the result, not only a sentence in
            # `error`. V7 roll 1's final `development.develop` attempt produced two
            # substantive emissions — 7,516 and 5,322 completion tokens, three path
            # fences each, each with a real rejection — and was then killed by the 1800s
            # timeout mid self-eval. The banked analysis said "the model produced zero
            # response characters … a complete generation drop … no output was emitted"
            # and classified it `execution`: the empty final read was described as the
            # task's whole behaviour, and the logs disprove the mechanism it named.
            # Anything downstream — correction governance, the record, a human at 3am —
            # was pointed at the wrong layer.
            return TaskResult(
                task_id=envelope.task_id,
                status=TaskResultStatus.FAILED,
                error=(
                    f"Timed out waiting for agent {envelope.agent_id} after {self._task_timeout}s"
                ),
                outputs={
                    "task_timeout": {
                        "seconds": self._task_timeout,
                        "agent_id": envelope.agent_id,
                        "task_type": str(envelope.task_type),
                    }
                },
            )
        except Exception as exc:
            # Router-side failure surfaced via the future (e.g. a malformed
            # reply that failed TaskResult.from_dict, or ReplyRouterStopped on
            # shutdown). The future is already settled; just guard the leak.
            self._reply_router.cancel(envelope.task_id)
            return TaskResult(
                task_id=envelope.task_id,
                status=TaskResultStatus.FAILED,
                error=f"Reply wait for agent {envelope.agent_id} failed: {exc}",
            )

    async def _await_reply(self, fut, envelope: TaskEnvelope, run_id: str) -> TaskResult:
        """The reply, or ``TimeoutError`` at the declared wait — asking every
        ``CANCEL_PROBE_SECONDS`` whether the run was cancelled meanwhile (#1699).

        The future is shielded so a probe slice ending never cancels it: a reply that lands
        between slices is still read. A probe that errors mid-wait is logged and the wait goes
        on — unlike the pre-dispatch probe, which is fail-closed (#586), because here an agent
        may be working the task, and a registry blip must not abandon it.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._task_timeout
        while True:
            remaining = deadline - loop.time()
            # A probe holds this wait while Postgres is away (#3795), past the deadline too. A reply
            # that landed meanwhile is read before the deadline is judged.
            if remaining <= 0 and not fut.done():
                raise TimeoutError
            try:
                return await asyncio.wait_for(
                    asyncio.shield(fut), timeout=min(remaining, CANCEL_PROBE_SECONDS)
                )
            except TimeoutError:
                if self._is_cancelled is None or loop.time() >= deadline:
                    continue
            try:
                cancelled = await self._is_cancelled(run_id)
            except Exception:
                logger.warning(
                    "cancel probe failed while task %s awaited its reply; still waiting",
                    envelope.task_id,
                    exc_info=True,
                )
                continue
            if cancelled:
                logger.info(
                    "dispatch_wait_ended_by_cancel task=%s run=%s — the run was cancelled while "
                    "its task awaited a reply (#1699)",
                    envelope.task_id,
                    run_id,
                )
                raise _CancellationError(run_id)

    async def _end_on_the_verdict(
        self,
        held: _OpenTask,
        hand_off: HandOff,
        result: TaskResult,
        envelope: TaskEnvelope,
        *,
        task_context: dict[str, str],
    ) -> None:
        """A hand-off's attempt, then the task's ending on the verdict (#3000, SIP-0077 §24a).

        The task run is named for the hand-off while the verdict is read. A verdict that can't
        be read ends the task failed and raises, as the read did: an open task run or activity
        is never left behind. A run cancelled during the read (#3266) ends the task cancelled,
        never failed: its task run reads ``Cancelled``, its activity is aborted with the cancel's
        reason, no ``task.failed`` is emitted, and the cancellation propagates.
        """
        bus = self._event_bus
        if bus is None:
            raise RuntimeError(
                "a hand-off's attempt and ending are cycle events, and this dispatcher was built "
                "with no event bus"
            )
        bus.emit(
            EventType.TASK_HANDED_OFF,
            entity_type="task",
            entity_id=envelope.task_id,
            context=task_context,
            payload={"task_type": envelope.task_type},
        )
        await self._set_task_run_state(held.task_run_id, "RUNNING", "HandedOff")
        error = result.error or ""
        try:
            accepted = await hand_off.accepted(result)
        except (asyncio.CancelledError, _CancellationError):
            await self._settle_cancelled(held)
            raise
        except BaseException as unread:
            await self._settle(held, accepted=False, reason=f"{type(unread).__name__}: {unread}")
            bus.emit(
                EventType.TASK_FAILED,
                entity_type="task",
                entity_id=envelope.task_id,
                context=task_context,
                payload={
                    "task_type": envelope.task_type,
                    "error": f"the hand-off's verdict couldn't be read: {unread}",
                },
            )
            raise
        await self._settle(held, accepted=accepted, reason=error)
        if accepted:
            bus.emit(
                EventType.TASK_SUCCEEDED,
                entity_type="task",
                entity_id=envelope.task_id,
                context=task_context,
                payload={"task_type": envelope.task_type, "handed_off": True},
            )
        else:
            bus.emit(
                EventType.TASK_FAILED,
                entity_type="task",
                entity_id=envelope.task_id,
                context=task_context,
                payload={"task_type": envelope.task_type, "error": error, "handed_off": True},
            )

    async def dispatch_with_retry(
        self,
        enriched: TaskEnvelope,
        envelope: TaskEnvelope,
        cycle: Cycle,
        run_id: str,
        *,
        flow_run_id: str | None = None,
        task_run_id: str | None = None,
        handle_task_outcome: Callable[[TaskResult], Awaitable[str]],
        screen_success: Callable[[TaskResult], Awaitable[TaskResult]],
        hand_off: HandOff | None,
    ) -> tuple[bool, TaskResult]:
        """Dispatch a task with retry loop for retryable failures.

        Returns (task_succeeded, result). Raises on unrecoverable failures.

        ``handle_task_outcome`` is the executor's routing decision bound as a
        closure over its orchestration state (§6.1: classification/routing
        stays with the orchestration loop). This method only acts on the
        returned action token: "continue" retries the same task,
        "accept_patch" returns success without re-dispatch (#389 — the caller
        substitutes the behaviorally-verified corrected result),
        "break_correction" returns to advance past a corrected failure.

        ``screen_success`` is the executor's last word on an attempt the agent reported
        succeeded, before anything accepts it (SIP-0109 §24do): it returns the result, or the
        failure the executor refuses it as, which is routed as any failed attempt is.

        ``hand_off`` is how a reply that leaves the task's verdict to another reader is told and
        read (#3000, SIP-0077 §24a), or ``None`` for a task that never hands off. Such a reply
        ends nothing: ``task.handed_off`` records the attempt, the verdict is asked for, and the
        task then ends on it, as succeeded or failed, in its task run, its activity and its event
        alike. The attempt is routed afterwards, as any failed reply is.
        """
        while True:
            hold = _Hold(hand_off.left) if hand_off is not None else None
            holding = _ATTEMPT_HOLD.set(hold)
            try:
                result = await self.dispatch_task(
                    enriched,
                    run_id,
                    flow_run_id=flow_run_id,
                    task_run_id=task_run_id,
                )
            finally:
                # Cleared before the attempt is routed: the correction's own dispatches settle
                # themselves.
                _ATTEMPT_HOLD.reset(holding)
            held = hold.open if hold is not None else None
            if result.status == TaskResultStatus.SUCCEEDED:
                result = await screen_success(result)

            # SIP-0087: task_run_id carried in context so the bridge can set
            # terminal Prefect state without owning the ID.
            task_context = {
                "cycle_id": cycle.cycle_id,
                "run_id": run_id,
                "task_run_id": task_run_id or "",
            }
            if held is not None and hand_off is not None:
                await self._end_on_the_verdict(
                    held, hand_off, result, envelope, task_context=task_context
                )
            elif result.status == TaskResultStatus.SUCCEEDED:
                self._event_bus.emit(
                    EventType.TASK_SUCCEEDED,
                    entity_type="task",
                    entity_id=envelope.task_id,
                    context=task_context,
                    payload=TaskResult.success_payload(envelope.task_type, result),
                )
            else:
                self._event_bus.emit(
                    EventType.TASK_FAILED,
                    entity_type="task",
                    entity_id=envelope.task_id,
                    context=task_context,
                    payload={
                        "task_type": envelope.task_type,
                        "error": result.error or "",
                    },
                )

            if result.status != TaskResultStatus.SUCCEEDED:
                end_the_run_if_its_model_server_stayed_away(result, envelope.task_type)
                action = await handle_task_outcome(result)

                if action == "continue":
                    continue  # retry same task
                elif action == "accept_patch":
                    # #389: repaired artifacts behaviorally passed the failed
                    # task's acceptance criteria — re-dispatching would re-roll
                    # the generative output and clobber the repair.
                    return True, result
                elif action == "break_correction":
                    return False, result

                # "raise" actions handled inside handle_task_outcome

            return True, result
