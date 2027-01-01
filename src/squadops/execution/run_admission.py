"""A run's admission — #1507 step 2 (docs/plans/1-9-0-completion-boundary-map.md).

The reserve-buffer guard and the focus-lease recruitment that ``execute_run`` runs between
planning and seeding, and the release its ``finally`` runs whatever the outcome — what admits a
participant also lets it go. Moved as found; the recruited ids are recorded on ``RunInProgress``
the moment admission returns them, so the release sees exactly who was recruited.

It borrows late (defended-bespoke-decisions §38), by the executor's own names.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from squadops.campaigns.box import LaunchRefusal
from squadops.cycles.failure_attribution import TerminalKind
from squadops.cycles.run_loop_summary import RunTerminalDecision
from squadops.execution.execution_errors import _ExecutionError, _RecruitmentRejectedError
from squadops.execution.run_provisioning import RunInProgress
from squadops.runtime import reasons
from squadops.runtime.admission import admit_participants, release_participants
from squadops.runtime.focus_reaper import release_owner_leases
from squadops.runtime.recruitment import reserve_buffer_decision

# The executor's logger name, not this module's: the sweep's warning is read by where it has always
# come from, and an extraction changes no line anyone reads.
logger = logging.getLogger("squadops.execution.dispatched_flow_executor")

#: How often a run waiting for the box reads the lease again (SIP-0109 §9.3; #1802).
BOX_POLL_S = 15.0

#: What a queued run waits out for as long as it lasts (§24fu, §24fv, §24fx): it is the deploy, the other
#: campaign or the engineering session that has to end, not the run.
_NO_CEILING = frozenset(
    {
        LaunchRefusal.DEPLOY_HOLDS_THE_BOX,
        LaunchRefusal.ENGINE_RESERVED,
        LaunchRefusal.ENGINEERING_SESSION_OPEN,
    }
)


class RunAdmission:
    """Admits a run's participants before it seeds, and releases them when it ends."""

    #: What admission borrows from the executor, read at call time (§38).
    BORROWED = (
        "_assignment_port",
        "_coordinator",
        "_focus_lease_port",
        "_campaign_registry",
        "_cycle_registry",
        "_box_verdict",
    )

    def __init__(self, *, executor: Callable[[], Any]) -> None:
        self._executor = executor

    def __getattr__(self, name: str) -> Any:
        if name in RunAdmission.BORROWED:
            return getattr(self._executor(), name)
        raise AttributeError(name)

    async def await_box(self, run_id: str, cycle_id: str) -> None:
        """SIP-0109 §9.3 (#1802, #1928): a run starts only when a launch could. The supervisor
        does not hold the box, and the box is quiet: every resident model is one the active
        deploy record declares. It is the launch's own verdict (``launch_verdict``, read
        through the box reader), so a run start refuses what a launch refuses.

        It waits, still queued, reading the box every ``BOX_POLL_S``, and starts once a launch
        would be allowed. A wait, not a failure (§24l), so an approval granted while the
        supervisor held the box, or before its model was unloaded, does not become a dead
        increment. Its ceiling is one full lease (``lease_expiry_s``) of the campaign whose box
        it waits on: the holding campaign while the lease is held, else the run's own. While the
        operator holds the box (§24dw), the ceiling is what remains of the operator's lease,
        re-read each poll so a renewal extends it, and then the run's own campaign's lease.
        Past it the run fails unstarted, with the reasons. A run outside every campaign has no lease to
        wait out, and on a box that is not quiet it is refused at once, as its launch is (the
        create route's 409). An executor with no box reader has no box to read.

        **While a deploy holds the box there is no ceiling** (§24fu, SIP-0119 §3.5), for a run in a
        campaign or outside every one. The hold has no expiry, so nothing says how long is too long,
        and it is the deploy that has to be finished, not the run. Every ceiling above counts from
        the hold's end: a run that waited a day behind a deploy has waited none of its own time.
        **So is it while another campaign has the engine to itself** (§24fv): a run whose gate was
        approved meanwhile isn't launched beside it, and isn't lost for having been approved then.
        **And while an engineering session is open** (§24fx), for a run of a campaign that asks for the
        engine to itself and for no other: one that went on after a pause can meet a session that was
        opened meanwhile.
        """
        if self._box_verdict is None:
            return
        campaign_id = (await self._cycle_registry.get_cycle(cycle_id)).campaign_id
        refused_since: datetime | None = None
        waiting_out: LaunchRefusal | None = None
        started: datetime | None = None
        bound_s = 0.0
        while True:
            verdict = await self._box_verdict(campaign_id)
            now = datetime.now(UTC)
            if verdict.allowed:
                if refused_since is not None:
                    logger.info(
                        "run_start_box_free run=%s waited_s=%.0f",
                        run_id,
                        (now - refused_since).total_seconds(),
                    )
                return
            refused_since = refused_since or now
            if verdict.refusal in _NO_CEILING:
                if waiting_out is not verdict.refusal:
                    logger.warning(
                        "run_start_waiting_for_box run=%s refusal=%s bound_s=none: %s",
                        run_id,
                        verdict.refusal,
                        "; ".join(verdict.reasons),
                    )
                waiting_out, started = verdict.refusal, None
                await asyncio.sleep(BOX_POLL_S)
                continue
            waiting_out = None
            if started is None:
                started = now
                waited_on = await self._waited_on(campaign_id, now)
                bound_s = await self._one_lease_s(waited_on)
                own_s = bound_s
                logger.warning(
                    "run_start_waiting_for_box run=%s refusal=%s campaign=%s bound_s=%.0f: %s",
                    run_id,
                    verdict.refusal,
                    waited_on,
                    bound_s,
                    "; ".join(verdict.reasons),
                )
            if verdict.refusal is LaunchRefusal.OPERATOR_HOLDS_THE_BOX:
                bound_s = max(bound_s, await self._operator_remaining_s(now, started) + own_s)
            if (now - started).total_seconds() >= bound_s:
                raise _ExecutionError(
                    _box_refused(run_id, verdict, bound_s),
                    terminal=RunTerminalDecision(kind=TerminalKind.INFRASTRUCTURE_FAILED),
                )
            await asyncio.sleep(BOX_POLL_S)

    async def _waited_on(self, campaign_id: str | None, now: datetime) -> str | None:
        """The campaign whose box a refused run start waits on: the lease's holder while the
        supervisor holds it, else the run's own campaign; ``None`` outside every campaign."""
        registry = self._campaign_registry
        if registry is not None:
            lease = await registry.box_lease()
            if lease is not None and lease.supervisor_holds(now) and lease.campaign_id:
                return lease.campaign_id
        return campaign_id

    async def _operator_remaining_s(self, now: datetime, started: datetime) -> float:
        """How long from ``started`` the operator's lease holds the box (§24dw), or 0."""
        if self._campaign_registry is None:
            return 0.0
        lease = await self._campaign_registry.box_lease()
        if lease is None or not lease.operator_holds(now):
            return 0.0
        return (lease.expires_at - started).total_seconds()

    async def _one_lease_s(self, campaign_id: str | None) -> float:
        if campaign_id is None or self._campaign_registry is None:
            return 0.0
        campaign = await self._campaign_registry.get_campaign(campaign_id)
        return float(campaign.policy.lease_expiry_s)

    async def admit(
        self, state: RunInProgress, participating_agent_ids: set[str], run_id: str
    ) -> None:
        # SIP-0089 §2.5: reserve-buffer guard. The plan now names every
        # agent this run would recruit. If one is committed to — or about to
        # start — a hard duty window (§11.4), defer the run rather than pull
        # the agent into cycle work. Opt-in: skipped when no AssignmentPort
        # is wired. Decision is pure (time-injected) and lives in the runtime
        # domain; we only enforce it here.
        if self._assignment_port is not None:
            guard_now = datetime.now(UTC)
            active_assignments = await self._assignment_port.list_active_assignments(guard_now)
            decision = reserve_buffer_decision(
                active_assignments,
                participating_agent_ids,
                guard_now,
            )
            if not decision.allowed:
                raise _RecruitmentRejectedError(decision.blocking_agent_id, decision.reason)

        # SIP-0089 §3.5 (#233): having cleared the reserve-buffer guard, route
        # recruitment through the coordinator — each participant transitions
        # ambient→cycle, acquiring its cycle FocusLease (§3.4). A lease
        # conflict is a deferral, not a failure: it rides the same
        # _RecruitmentRejectedError → RUN_PAUSED path with a typed focus_lease_*
        # reason (no new EventType). admission rolls back any agents it already
        # recruited before deferring, so a paused run strands no one in cycle.
        # Opt-in: skipped when no coordinator is wired (§2.5-only fallback).
        if self._coordinator is not None:
            admission = await admit_participants(
                self._coordinator,
                participating_agent_ids,
                owner_ref=run_id,
            )
            if not admission.admitted:
                raise _RecruitmentRejectedError(admission.blocking_agent_id, admission.reason)
            state.recruited_agent_ids = admission.recruited_agent_ids

    async def release(self, run_id: str, recruited_agent_ids: tuple[str, ...]) -> None:
        # SIP-0089 §3.5 (#233): release the cycle leases this run acquired,
        # whatever the outcome (completed/failed/paused/cancelled). Best-effort
        # and isolated per agent — a stranded cycle lease would block all of an
        # agent's future recruitment, so this must run before anything that can
        # raise. Empty (and skipped) when the run recruited no one.
        if self._coordinator is not None and recruited_agent_ids:
            await release_participants(self._coordinator, recruited_agent_ids, owner_ref=run_id)
        # #373: then sweep anything still held under this run's owner_ref.
        # `recruited_agent_ids` records only the agents *this* admission call
        # transitioned; a recruitment replay (#288 idempotent-skip on a
        # resumed run) leaves leases owned by this run that the release above
        # cannot see. Best-effort — a sweep failure must not mask the run's
        # own outcome.
        if self._coordinator is not None and self._focus_lease_port is not None:
            try:
                await release_owner_leases(
                    self._coordinator,
                    self._focus_lease_port,
                    run_id,
                    reason_code=reasons.LEASE_STRANDED_AT_RUN_FINALIZE,
                )
            except Exception:
                logger.warning("Stranded-lease sweep failed for run %s", run_id, exc_info=True)


def _box_refused(run_id: str, verdict: Any, bound_s: float) -> str:
    why = "; ".join(verdict.reasons) or str(verdict.refusal)
    if bound_s <= 0:
        return (
            f"run {run_id} is refused: {why}. A run outside every campaign has no lease to wait "
            "out, and is refused at once, as its launch is (SIP-0109 §9.3, #1928)"
        )
    waited = (
        "what the operator's lease held it for and one full lease of its campaign"
        if verdict.refusal is LaunchRefusal.OPERATOR_HOLDS_THE_BOX
        else "one full lease of its campaign"
    )
    return (
        f"run {run_id} waited {bound_s:.0f}s for the box, {waited}, and a launch is still "
        f"refused: {why} (SIP-0109 §9.3, §24dw, #1928)"
    )
