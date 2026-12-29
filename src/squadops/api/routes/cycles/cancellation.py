"""Propagate a cycle/run cancellation beyond the registry (#77, #529).

Flipping registry status is the source of truth, but a cancelled run leaves two
kinds of live state behind, and each needs an explicit hand-off:

- **#77 — the Prefect flow run.** Without this it keeps executing (orphaned
  GPU/LLM work). We reconstruct the flow-run name(s) for the cancelled run(s)
  via the same ``flow_run_name`` the executor wrote, find the still-running flow
  run(s), and transition them to CANCELLED so workers stop.
- **#529 — the run's focus leases.** Cancellation bypasses the executor's
  finalize path, so the cycle leases the run holds are never released. Post-#288
  that is a hard block: the next cycle recruiting any of those agents pauses at
  admission with ``focus_lease_conflict`` and needs manual SQL to clear.
- **#561 — the cycle's open runtime activities.** Same bypass, same shape: the
  ``RunCompletion`` sweep never runs, so each recruited agent keeps an active
  row that trips ``uq_runtime_activities_one_active_per_agent`` on every later
  dispatch, silently ending that agent's activity tracking.

All three are best-effort and never raise, so the cancel route reports the
cycle/run as cancelled even if Prefect is unreachable or no runtime wiring
exists (the failure is logged).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from fastapi import Request

from squadops.api.cycle_schemas import CycleCancelResponse, RunCancelResponse
from squadops.api.runtime.deps import (
    get_activity_port,
    get_cancel_queue_port,
    get_cycle_event_bus,
    get_cycle_registry,
    get_focus_lease_port,
    get_runtime_coordinator,
    get_worker_registry,
    get_workflow_tracker,
)
from squadops.comms.run_cancellation import control_queue, run_cancelled_notice
from squadops.cycles.cycle_end import RecordedEnd
from squadops.cycles.flow_runs import end_open_flow_runs
from squadops.cycles.gate_attribution import compose_decided_by
from squadops.cycles.lifecycle import TERMINAL_STATES, ending_owed_at_cancel
from squadops.cycles.models import IllegalStateTransitionError, RunStatus
from squadops.cycles.naming import flow_run_name
from squadops.events.types import EventType
from squadops.ports.comms.queue import QueuePort
from squadops.remote_execution.leasing import owner_ended
from squadops.remote_execution.workers import ORIGIN_CYCLE
from squadops.runtime import reasons
from squadops.runtime.activity_reaper import abort_cycle_activities
from squadops.runtime.focus_reaper import release_owner_leases

logger = logging.getLogger(__name__)


async def cancel_orphaned_flow_runs(
    request: Request, project_id: str, cycle_id: str, run_ids: list[str]
) -> int:
    """Transition still-running Prefect flow runs for the given cycle runs to
    CANCELLED. Returns the number cancelled (0 if none active / Prefect off)."""
    if not run_ids:
        return 0
    try:
        tracker = get_workflow_tracker(request)
        names = [flow_run_name(project_id, cycle_id, rid) for rid in run_ids]
        flow_run_ids = await end_open_flow_runs(tracker, names, status=RunStatus.CANCELLED)
        if flow_run_ids:
            logger.info(
                "#77: cancelled %d orphaned Prefect flow run(s) for cycle %s (runs=%s)",
                len(flow_run_ids),
                cycle_id,
                run_ids,
            )
        return len(flow_run_ids)
    except Exception:
        logger.warning(
            "#77: Prefect cancel propagation failed for cycle %s", cycle_id, exc_info=True
        )
        return 0


async def release_cancelled_run_leases(request: Request, cycle_id: str, run_ids: list[str]) -> int:
    """Release the focus leases held by the cancelled run(s). Returns how many cleared.

    Each run's leases are keyed by ``owner_ref = run_id`` (the executor's
    recruitment call), so the sweep needs nothing but the ids the route already
    has — which is the point: the agents a dead or cancelled run recruited are
    exactly what a caller *cannot* enumerate.

    Returns 0 when no coordinator/lease port is wired (a pool-less deployment
    has no leases to release).
    """
    coordinator = get_runtime_coordinator(request)
    focus_lease = get_focus_lease_port(request)
    if coordinator is None or focus_lease is None or not run_ids:
        return 0

    released = 0
    for run_id in run_ids:
        try:
            released += await release_owner_leases(
                coordinator, focus_lease, run_id, reason_code=reasons.LEASE_STRANDED_AT_CANCEL
            )
        except Exception:
            logger.warning(
                "#529: focus-lease release failed for cancelled run %s", run_id, exc_info=True
            )
    if released:
        logger.info(
            "#529: released %d stranded focus lease(s) for cancelled cycle %s (runs=%s)",
            released,
            cycle_id,
            run_ids,
        )
    return released


#: Seconds a person's cancel waits for the agents' notices. A send waits while RabbitMQ is away
#: (#3788). A notice that isn't out by then goes out later by itself. It isn't cut off, because that
#: can close the channel on which every agent's replies arrive.
_NOTICES_WITHIN = 2.0

#: The notices still on their way: asyncio alone doesn't keep a task alive.
_telling: set[asyncio.Task[bool]] = set()


async def _tell(queue: QueuePort, agent_id: str, notice: str) -> bool:
    """Send an agent its notice, and say whether it is out. A failure is logged."""
    try:
        await queue.publish(control_queue(agent_id), notice)
    except Exception:
        logger.warning("#1648: cancel notice to %s failed", agent_id, exc_info=True)
        return False
    return True


async def notify_agents_of_cancel(request: Request, cycle_id: str, run_ids: list[str]) -> int:
    """Tell every agent holding the cancelled run's work to drop it (#1648). Returns how many
    agents were told by the time this answers.

    The agents are the ones with an open activity in the cycle (a dispatched task not yet
    answered) and the ones the run holds a lease on. Read BEFORE the activities are ended and
    the leases released, which is what makes them findable. The notice goes on each agent's
    control queue, not its comms queue: the agent takes one comms delivery at a time, so a
    notice there would wait behind the task it was sent to stop. Best-effort, never raises: a
    cancel succeeds whether or not the agents hear of it.
    """
    queue = get_cancel_queue_port(request)
    if queue is None or not run_ids:
        return 0
    import json

    agents: set[str] = set()
    activity_port = get_activity_port(request)
    focus_lease = get_focus_lease_port(request)
    try:
        if activity_port is not None:
            agents |= {
                a.agent_id for a in await activity_port.list_active_activities(cycle_id=cycle_id)
            }
        if focus_lease is not None:
            for run_id in run_ids:
                agents |= {
                    lease.agent_id
                    for lease in await focus_lease.list_active_leases(owner_ref=run_id)
                }
    except Exception:
        logger.warning(
            "#1648: could not read which agents hold cancelled cycle %s's work",
            cycle_id,
            exc_info=True,
        )
    if not agents:
        return 0
    notice = json.dumps(run_cancelled_notice(cycle_id, run_ids))
    telling = [asyncio.create_task(_tell(queue, agent_id, notice)) for agent_id in sorted(agents)]
    _telling.update(telling)
    for task in telling:
        task.add_done_callback(_telling.discard)
    done, late = await asyncio.wait(telling, timeout=_NOTICES_WITHIN)
    told = sum(task.result() for task in done)
    logger.info(
        "#1648: told %d agent(s) to drop cancelled cycle %s's tasks (runs=%s), %d notice(s) still on "
        "the way: %s",
        told,
        cycle_id,
        ",".join(run_ids),
        len(late),
        ",".join(sorted(agents)),
    )
    return told


async def abort_cancelled_cycle_activities(request: Request, cycle_id: str) -> int:
    """End the cycle's open runtime activities. Returns how many flipped.

    Scoped to the cycle rather than the cancelled run because that is how
    activities are owned — ``RunCompletion.finalize`` sweeps by ``cycle_id``
    too, and a cycle runs one workload at a time, so a run-cancel ends the only
    dispatch loop the cycle has.

    Returns 0 when no activity port is wired (a pool-less deployment records no
    activities).
    """
    activity_port = get_activity_port(request)
    if activity_port is None:
        return 0

    try:
        aborted = await abort_cycle_activities(
            activity_port, cycle_id, reason_code=reasons.ACTIVITY_STRANDED_AT_CANCEL
        )
    except Exception:
        logger.warning(
            "#561: activity teardown failed for cancelled cycle %s", cycle_id, exc_info=True
        )
        return 0
    if aborted:
        logger.info(
            "#561: ended %d open runtime activity row(s) for cancelled cycle %s",
            aborted,
            cycle_id,
        )
    return aborted


@dataclass(frozen=True)
class OwnedCancel:
    """What asking an owner's remote operations to stop came to (#3236). ``reached`` is how many
    were asked, and 0 says none were out. ``None`` says they couldn't be asked, with ``failure``
    naming why: the two are never the same answer, since after a failure a play may still be
    with a worker."""

    reached: int | None
    failure: str | None = None


async def cancel_owned_remote_operations(
    request: Request, key: str, value: str, *, because: str, final: bool
) -> OwnedCancel:
    """Ask every remote operation the owner still has out to stop (SIP-0117 R5.30, #3236).

    ``key`` is the origin key the owner is named by: a cycle's, or a Campaign's. A queued
    operation is settled with ``because``, and a claimed one's worker is told at its next
    renewal. ``final`` says the owner itself has ended, and nothing new is queued for it.

    A deploy that runs no worker registry has none out. A failure never blocks the cancel it
    serves, and is never read as "none were out": it is returned by name, for the cancel's
    answer to carry. Each operation's lease and its requester's wait still end it.
    """
    registry = get_worker_registry(request)
    if registry is None:
        return OwnedCancel(0)
    try:
        reached = await registry.cancel_owned(key, value, because=because, final=final)
    except Exception as e:  # noqa: BLE001 - the cancel this serves must go through
        logger.warning(
            "#3236: the cancel of %s=%s didn't reach its remote operations",
            key,
            value,
            exc_info=True,
        )
        return OwnedCancel(
            None, f"the worker registry couldn't be asked ({type(e).__name__}): see the log"
        )
    return OwnedCancel(len(reached))


async def cancel_run_by_the_existing_path(
    request, project_id: str, cycle_id: str, run_id: str, *, failure_reason: str | None = None
) -> RunCancelResponse:
    """Cancel one run everywhere it lives: its status, its Prefect flow run, its focus leases and
    its cycle's open activities, telling its agents first. The run route calls it for an
    operator's cancel, and a task instruction's emergency withdrawal for its halt (SIP-0110
    §A.3.8, T13), so a halt stops a run exactly as a cancel does.

    ``failure_reason`` is the caller's to give (#3875): the two differ in what they owe."""

    await get_cycle_registry(request).cancel_run(run_id, failure_reason=failure_reason)
    # #3236: by the cycle, as the activities are owned (a cycle runs one workload at a time).
    # Not final: the cycle may go on to another run, and a play for that one is run.
    operations_cancelled = await cancel_owned_remote_operations(
        request,
        ORIGIN_CYCLE,
        cycle_id,
        because=f"run {run_id} of cycle {cycle_id} was cancelled",
        final=False,
    )
    # #1648: first, while the activities and leases still say who holds the run's tasks.
    agents_notified = await notify_agents_of_cancel(request, cycle_id, [run_id])
    cancelled = await cancel_orphaned_flow_runs(request, project_id, cycle_id, [run_id])
    leases_released = await release_cancelled_run_leases(request, cycle_id, [run_id])
    activities_ended = await abort_cancelled_cycle_activities(request, cycle_id)
    return RunCancelResponse(
        status="cancelled",
        run_id=run_id,
        prefect_flow_runs_cancelled=cancelled,
        focus_leases_released=leases_released,
        activities_ended=activities_ended,
        agents_notified=agents_notified,
        remote_operations_cancelled=operations_cancelled.reached,
        remote_operations_cancel_failure=operations_cancelled.failure,
    )


async def record_the_cancel_ending(registry, cycle_id: str, runs, by: str) -> RecordedEnd | None:
    """Record ``cycle_cancelled`` when the cancel owes it (``ending_owed_at_cancel``, #3265).
    Returns what was recorded. A failure is logged and never blocks the cancel it serves; the
    cycle then reads ``cancelled`` with no ending, as before."""
    try:
        owed = ending_owed_at_cancel(cycle_id, runs, await registry.get_cycle_end(cycle_id), by=by)
        if owed is not None:
            await registry.record_cycle_end(owed)
            logger.info(
                "#3265: cycle %s cancelled between workloads; recorded its ending %s (%s)",
                cycle_id,
                owed.stopped_because.value,
                owed.detail,
            )
        return owed
    except Exception:
        logger.warning(
            "#3265: cancelled cycle %s's ending couldn't be recorded", cycle_id, exc_info=True
        )
        return None


async def cancel_cycle_by_the_existing_path(
    request, project_id: str, cycle_id: str
) -> CycleCancelResponse:
    """Cancel a cycle everywhere it lives: its flag, its event, its Prefect flow runs, its
    in-flight runs, its focus leases and its open activities, telling its agents first.

    The one cancel path: the cycle route calls it, and so does a campaign's abort (SIP-0109
    §12a: "the running cycle is cancelled by the existing path"). The cycle records who asked, the
    caller of whichever route it was (#3568).
    """

    registry = get_cycle_registry(request)
    by = compose_decided_by(getattr(request.state, "identity", None))
    await registry.cancel_cycle(cycle_id, by=by)

    # #3236: the cycle's remote operations are asked to stop, and nothing new is queued for it.
    # An abort left a claimed play to run to its end, and its result was taken as any other's.
    operations_cancelled = await cancel_owned_remote_operations(
        request,
        ORIGIN_CYCLE,
        cycle_id,
        because=owner_ended(ORIGIN_CYCLE, cycle_id),
        final=True,
    )

    # SIP-0077: cycle.cancelled

    get_cycle_event_bus(request).emit(
        EventType.CYCLE_CANCELLED,
        entity_type="cycle",
        entity_id=cycle_id,
        context={"cycle_id": cycle_id, "project_id": project_id},
        payload={"project_id": project_id},
    )

    # #77: stop the orphaned Prefect flow run(s) for this cycle's runs so
    # workers don't keep executing a logically-cancelled cycle.
    runs = await registry.list_runs(cycle_id)
    run_ids = [run.run_id for run in runs]
    # #1648: first, while the activities and leases still say who holds the runs' tasks.
    agents_notified = await notify_agents_of_cancel(request, cycle_id, run_ids)
    cancelled = await cancel_orphaned_flow_runs(request, project_id, cycle_id, run_ids)

    # #3265: a cycle cancelled between workloads ends no run, so its ending is recorded here,
    # before any run is cancelled below (a run still queued or running owes its own ending).
    await record_the_cancel_ending(registry, cycle_id, runs, by)

    # #529: `cancel_cycle` writes only the cycle's `cancelled` flag, so an
    # in-flight run stays `running` forever — a stale status, and one that
    # makes the run look live to the startup lease reaper. Transition them
    # here, per-run isolated so one failure never blocks the rest.
    for run in runs:
        if RunStatus(run.status) in TERMINAL_STATES:
            continue
        try:
            await registry.cancel_run(run.run_id)
        except IllegalStateTransitionError:
            logger.info("cancel_cycle: run %s ended first", run.run_id)
        except Exception:
            logger.warning("cancel_cycle: run %s could not be cancelled", run.run_id, exc_info=True)

    # #529: release the focus leases those runs hold. Swept across every run,
    # not just the in-flight ones — a lease stranded under an already-terminal
    # run is exactly #373's case and blocks recruitment just as hard.
    leases_released = await release_cancelled_run_leases(request, cycle_id, run_ids)

    # #561: and end the cycle's open activity rows. One left active trips the
    # one-active-per-agent index on every later dispatch, silently ending
    # that agent's activity tracking.
    activities_ended = await abort_cancelled_cycle_activities(request, cycle_id)

    return CycleCancelResponse(
        status="cancelled",
        cycle_id=cycle_id,
        prefect_flow_runs_cancelled=cancelled,
        focus_leases_released=leases_released,
        activities_ended=activities_ended,
        agents_notified=agents_notified,
        remote_operations_cancelled=operations_cancelled.reached,
        remote_operations_cancel_failure=operations_cancelled.failure,
    )
