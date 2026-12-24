"""The one place a cycle ends — #1507 step 3 (docs/plans/1-9-0-completion-boundary-map.md).

Every way ``execute_cycle`` ends — the single-workload fast path, a failed or cancelled run, the
sequence's last workload, and each way the inter-workload gate stops it — reaches ``end``, which
produces one read-only ``CycleEnd``. It is the seam 2.0's continuation request enters (the Campaign
SIP's Appendix A); in 1.9 nothing enters there.

It reads the last run's terminal decision as its loop summary recorded it, and writes two things:
the cycle's failure records (SIP-0109 §14, #1710), from the one producer, before anything reads
an attribution; and the ending itself (§12a, #1803), before the campaign is told, so a telling
that fails can be repeated from it. It borrows the registry and the vault late (defended-bespoke-decisions §38).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from squadops.cycles.cycle_end import (
    CycleEnd,
    CycleStopReason,
    RecordedEnd,
    declared_detail,
    declared_stop_reason,
    stop_on_its_run,
)
from squadops.cycles.lifecycle import cancel_detail, ending_owed_at_cancel
from squadops.cycles.models import Cycle, RunStatus
from squadops.execution.cycle_evidence import record_cycle_failures

logger = logging.getLogger(__name__)

#: The stops a cycle's cancel gives a loop between two workloads (#3568, SIP-0109 §24fg): its wait
#: at the gate ended by the cancel, or the registry refused, in a cancelled cycle, the decision the
#: gate went on to record (``gate_failed``) or the next run (``run_failed``).
_STOPS_A_CANCEL_GIVES = frozenset(
    {CycleStopReason.RUN_CANCELLED, CycleStopReason.GATE_FAILED, CycleStopReason.RUN_FAILED}
)


class CycleCompletion:
    """Ends a cycle: one ``CycleEnd`` per ending."""

    BORROWED = ("_cycle_registry", "_artifact_vault", "_campaign_progress")

    def __init__(self, *, executor: Callable[[], Any]) -> None:
        self._executor = executor

    def __getattr__(self, name: str) -> Any:
        if name in CycleCompletion.BORROWED:
            return getattr(self._executor(), name)
        raise AttributeError(name)

    async def end(
        self,
        cycle_id: str,
        last_run: Any,
        stopped_because: CycleStopReason,
        *,
        detail: str | None = None,
    ) -> CycleEnd:
        """``detail`` is what the stop names beyond its reason (#3128: the artifact a gate
        couldn't read). It is recorded with the ending, before the campaign is told. An ending
        the run declared names its own (#3496: the skill and the line a run was stopped on)."""
        stopped_because = stop_on_its_run(stopped_because, last_run.status)
        cancelled = await self._stopped_by_its_cancel(cycle_id, stopped_because)
        if cancelled is not None and last_run.status == RunStatus.COMPLETED.value:
            return await self._end_cancelled(cancelled, last_run)
        summary = await self._cycle_registry.get_run_loop_summary(last_run.run_id)
        terminal = getattr(summary, "terminal", None)
        # #2890: a failed run whose raise site declared the cycle's own ending (a criterion already
        # met on the head) is recorded and heard as that ending, never as a failed build.
        stopped_because = declared_stop_reason(stopped_because, terminal)
        detail = detail or declared_detail(stopped_because, terminal)
        if cancelled is not None and stopped_because is CycleStopReason.RUN_CANCELLED:
            detail = cancel_detail(cancelled.cancelled_by, last_run, during=True)
        await self._record_failures(cycle_id, last_run.run_id)
        await self._record_end(cycle_id, last_run.run_id, stopped_because, detail)
        await self._hear_campaign(cycle_id, last_run, stopped_because)
        return CycleEnd(
            cycle_id=cycle_id,
            last_run_id=last_run.run_id,
            last_run_status=last_run.status,
            last_run_terminal=getattr(summary, "terminal", None),
            stopped_because=stopped_because,
        )

    async def _stopped_by_its_cancel(
        self, cycle_id: str, stopped_because: CycleStopReason
    ) -> Cycle | None:
        """The cycle, when it was cancelled and its loop stopped as a cancel stops one. ``None``
        for a cycle that ran to its last workload or was stopped by a gate's decision, whenever
        the cancel came: it has an ending of its own. So has one whose last run failed."""
        if stopped_because not in _STOPS_A_CANCEL_GIVES:
            return None
        cycle = await self._cycle_registry.get_cycle(cycle_id)
        return cycle if cycle.cancelled else None

    async def _end_cancelled(self, cycle: Cycle, last_run: Any) -> CycleEnd:
        """End a cycle its cancel stopped between two workloads, ``last_run`` having completed.
        The ending is the cancel's, which records it (``cancel_cycle_by_the_existing_path``,
        #3265): it is recorded here only when this comes first. The campaign is told either way."""
        registry, cycle_id = self._cycle_registry, cycle.cycle_id
        await self._record_failures(cycle_id, last_run.run_id)
        owed = ending_owed_at_cancel(
            cycle_id,
            await registry.list_runs(cycle_id),
            await registry.get_cycle_end(cycle_id),
            by=cycle.cancelled_by,
        )
        if owed is not None:
            await self._record_end(cycle_id, owed.last_run_id, owed.stopped_because, owed.detail)
        await self._hear_campaign(cycle_id, last_run, CycleStopReason.CYCLE_CANCELLED)
        return CycleEnd(
            cycle_id=cycle_id,
            last_run_id=last_run.run_id,
            last_run_status=last_run.status,
            last_run_terminal=None,
            stopped_because=CycleStopReason.CYCLE_CANCELLED,
        )

    async def _hear_campaign(
        self, cycle_id: str, last_run: Any, stopped_because: CycleStopReason
    ) -> None:
        """SIP-0109 §10, Appendix A: a campaign's cycle ends here, and its campaign decides what
        follows. After the failure records, which the decision's assessment reads (§14). A
        failure is logged loudly and does not stop the ending: the campaign is then left where
        it was, and the startup re-entry hears it again from the recorded ending (§12a,
        ``CampaignProgress.rehear_ended``)."""
        cycle = await self._cycle_registry.get_cycle(cycle_id)
        if not cycle.campaign_id:
            return
        if self._campaign_progress is None:
            logger.error(
                "campaign_cycle_ended_unheard",
                extra={"cycle_id": cycle_id, "campaign_id": cycle.campaign_id},
            )
            return
        try:
            await self._campaign_progress.cycle_ended(cycle, last_run, stopped_because)
        except Exception:
            logger.exception(
                "campaign_progress_failed",
                extra={"cycle_id": cycle_id, "campaign_id": cycle.campaign_id},
            )

    async def _record_end(
        self,
        cycle_id: str,
        last_run_id: str,
        stopped_because: CycleStopReason,
        detail: str | None = None,
    ) -> None:
        """Record how the cycle ended before its campaign is told (SIP-0109 §12a, #1803), so a
        campaign the telling did not move is re-heard at startup from this record. A failed write
        is logged loudly and does not stop the ending: that ending then cannot be re-heard."""
        try:
            await self._cycle_registry.record_cycle_end(
                RecordedEnd(cycle_id, last_run_id, stopped_because, detail)
            )
        except Exception:
            logger.exception(
                "cycle_end_not_recorded",
                extra={"cycle_id": cycle_id, "last_run_id": last_run_id},
            )

    async def _record_failures(self, cycle_id: str, last_run_id: str) -> None:
        """Persist the ending's failure records. A failed write is logged loudly and does not
        stop the ending: the cycle then has no record set, and its attribution is read from the
        producer, as for a cycle that ended before the records existed."""
        try:
            await record_cycle_failures(
                self._cycle_registry, self._artifact_vault, cycle_id, last_run_id
            )
        except Exception:
            logger.exception(
                "failure_records_not_written",
                extra={"cycle_id": cycle_id, "last_run_id": last_run_id},
            )
