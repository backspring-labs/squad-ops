"""The runtime's side of a replay an API client asked for (SIP-0110 §5av; #3205, the 2.10 plan's
item 9): plan it from the stores, record it, send its parts to the agents of its cases' roles
through the task dispatcher, and settle it.

**What an agent is sent.** First each role's cases with nothing scheduled, to check every
case's instrument (the baseline reproduces the captured prompt, and the memory arm differs
only by the lessons' section). Then one task per scheduled authoring of a case that passed, in
the schedule's order, so each task is one model-backed authoring and is held to the deploy's
per-task wait like any other.

**How it ends.** ``completed`` when every scheduled authoring of a valid case answered.
``interrupted`` when an agent didn't answer within the wait (it was recreated or stopped under
the task) or the runtime itself is stopping: never the model's answer, and its records are
those gathered until then. ``failed`` when an agent answered that it couldn't run the task.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from squadops.capabilities.handlers.authoring_replay_task import EXPERIMENT_INPUT, RECORDS_OUTPUT
from squadops.memory.replay_plan import ReplayPlan, ReplayPlanRefused, ReplayRequest, plan_replay
from squadops.memory.replay_runs import ReplayRun, ReplayState, begin, settle
from squadops.memory.rubrics import RubricVersionNotHeld, held_rubric_text
from squadops.ports.cycles.cycle_registry import CycleRegistryPort
from squadops.ports.memory.cross_cycle import CrossCycleMemoryStorePort
from squadops.tasks.models import TaskEnvelope, TaskResult, TaskResultStatus
from squadops.tasks.task_types import TaskType

logger = logging.getLogger(__name__)

#: The key the dispatcher's timeout result carries (``TaskDispatcher._publish_and_await``).
_TIMEOUT_OUTPUT = "task_timeout"

RESTARTED = "the runtime restarted while it ran"
STOPPING = "the runtime stopped while it ran"

Dispatch = Callable[[TaskEnvelope, str], Awaitable[TaskResult]]


class _Ended(Exception):  # noqa: N818 - a settlement, not an error
    def __init__(self, state: ReplayState, reason: str) -> None:
        super().__init__(reason)
        self.state, self.reason = state, reason


class ReplayRunner:
    """Starts replays and runs each to its settlement in this process."""

    def __init__(
        self,
        *,
        store: CrossCycleMemoryStorePort,
        cycle_registry: CycleRegistryPort,
        dispatch: Dispatch,
        agent_for_role: Callable[[str], str],
        framework_git_sha: str,
        rubric_text: Callable[[str], str | None] = held_rubric_text,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._cycles = cycle_registry
        self._dispatch = dispatch
        self._agent_for_role = agent_for_role
        self._sha = framework_git_sha
        self._rubric_text = rubric_text
        self._clock = clock
        self._running: dict[str, asyncio.Task[None]] = {}

    async def start(self, project_id: str, requested_by: str, request: ReplayRequest) -> ReplayRun:
        """Plan ``request``, record the replay as running and begin it. Returns the recorded
        replay at once: its records are read later, by its id.

        Raises :class:`ReplayPlanRefused` for a request that can't be planned, with every
        defect, before anything is recorded or sent."""
        try:
            rubric = self._rubric_text(request.rubric)
        except RubricVersionNotHeld as exc:
            raise ReplayPlanRefused([f"rubric {request.rubric}: {exc}"]) from exc
        plan = plan_replay(
            request,
            project_id=project_id,
            envelopes=await self._cycles.get_authoring_envelopes(request.envelope_ids),
            revisions=await self._store.list_revisions(project_id),
            observations=await self._store.list_observations(project_id),
            rubric_text=rubric,
            framework_git_sha=self._sha,
            now=self._clock(),
        )
        agents, unserved = {}, []
        for role in plan.roles:
            try:
                agents[role] = self._agent_for_role(role)
            except Exception as exc:  # noqa: BLE001 - named with the role, whatever the resolver raised
                unserved.append(f"no agent serves role {role}: {exc}")
        if unserved:
            raise ReplayPlanRefused(unserved)
        run = begin(
            project_id=project_id,
            requested_by=requested_by,
            requested_at=self._clock(),
            manifest=plan.manifest,
        )
        await self._store.record_replay(run)
        task = asyncio.create_task(self._run(run, plan, agents), name=f"replay-{run.replay_id}")
        self._running[run.replay_id] = task
        task.add_done_callback(lambda _t: self._running.pop(run.replay_id, None))
        return run

    async def wait(self, replay_id: str) -> None:
        """Until the replay this process is running has settled. A no-op for any other."""
        task = self._running.get(replay_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def stop(self) -> None:
        """Stop every replay this process is running, each settled as interrupted."""
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(self, run: ReplayRun, plan: ReplayPlan, agents: Mapping[str, str]) -> None:
        records: list[dict[str, Any]] = []
        sent = 0
        try:
            for role in plan.roles:
                sent += 1
                answered = await self._send(
                    run, agents[role], role, sent, plan.experiment(role, validity_only=True)
                )
                records.extend(r for r in answered if r.get("record") == "validity")
            valid = {r["envelope_id"] for r in records if r.get("valid") is True}
            for part in plan.schedule:
                if part[0] not in valid:
                    continue
                role = plan.role_of[part[0]]
                sent += 1
                answered = await self._send(
                    run, agents[role], role, sent, plan.experiment(role, scheduled=[part])
                )
                records.extend(r for r in answered if r.get("record") == "authoring")
            await self._settle(run, ReplayState.COMPLETED, records)
        except _Ended as ended:
            await self._settle(run, ended.state, records, ended.reason)
        except asyncio.CancelledError:
            await asyncio.shield(self._settle(run, ReplayState.INTERRUPTED, records, STOPPING))
            raise
        except Exception as exc:  # noqa: BLE001 - settled with its kind, never left running
            logger.exception("replay %s stopped on an error of the runtime's own", run.replay_id)
            await self._settle(
                run, ReplayState.FAILED, records, f"the runtime: {type(exc).__name__}: {exc}"
            )

    async def _send(
        self, run: ReplayRun, agent_id: str, role: str, index: int, experiment: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """One task of the replay, on ``agent_id``: its records, or how the replay ends."""
        envelope = TaskEnvelope(
            task_id=f"replay-{run.replay_id}-{index:03d}",
            agent_id=agent_id,
            cycle_id=run.replay_id,
            pulse_id=uuid.uuid4().hex,
            project_id=run.project_id,
            task_type=TaskType.MEMORY_REPLAY_AUTHORING,
            correlation_id=run.replay_id,
            causation_id=run.replay_id,
            trace_id=uuid.uuid4().hex,
            span_id=uuid.uuid4().hex,
            inputs={EXPERIMENT_INPUT: experiment},
            metadata={"role": role, "replay_id": run.replay_id},
        )
        result = await self._dispatch(envelope, run.replay_id)
        outputs = result.outputs or {}
        if result.status == TaskResultStatus.SUCCEEDED and isinstance(
            outputs.get(RECORDS_OUTPUT), list
        ):
            return [dict(r) for r in outputs[RECORDS_OUTPUT]]
        if _TIMEOUT_OUTPUT in outputs:
            raise _Ended(
                ReplayState.INTERRUPTED,
                f"agent {agent_id} didn't answer task {index} within the deploy's wait: it was "
                f"recreated or stopped while the replay ran ({result.error or 'no reply'})",
            )
        raise _Ended(
            ReplayState.FAILED,
            f"agent {agent_id} couldn't run task {index}: {result.error or 'it answered no records'}",
        )

    async def _settle(
        self, run: ReplayRun, state: ReplayState, records: list[dict[str, Any]], reason: str = ""
    ) -> None:
        settled = settle(run, state, at=self._clock(), records=records, reason=reason)
        try:
            if not await self._store.record_replay_settled(settled):
                logger.warning("replay %s was already settled; %s is dropped", run.replay_id, state)
        except Exception:  # noqa: BLE001 - logged with the replay; the startup sweep settles it
            logger.exception("replay %s couldn't be settled as %s", run.replay_id, state.value)


async def interrupt_replays_left_running(
    store: CrossCycleMemoryStorePort, *, now: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> int:
    """At the runtime's start: every replay a dead process left recorded as running is settled
    as interrupted, since nothing is running it now. Best-effort, like the other startup
    sweeps: a store that can't be read is logged and nothing is settled. Returns how many."""
    try:
        left = await store.list_running_replays()
    except Exception:  # noqa: BLE001 - a sweep never blocks the runtime's start
        logger.exception("replays left running couldn't be read at startup")
        return 0
    settled = 0
    for run in left:
        try:
            ended = settle(run, ReplayState.INTERRUPTED, at=now(), reason=RESTARTED)
            settled += await store.record_replay_settled(ended)
        except Exception:  # noqa: BLE001 - one replay's failure leaves the others to be settled
            logger.exception("replay %s couldn't be settled as interrupted", run.replay_id)
    if settled:
        logger.warning("startup: %d replay(s) left running were settled as interrupted", settled)
    return settled
