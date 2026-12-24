"""Where a cycle's workload loop starts, and what it starts with (#257, #434, SIP-0109 §24fs).

A cycle is entered at its first run when it is created, at a later one when a person resumes or
retries it, and at the run it stopped at when the runtime restarts. The loop threads what each
workload hands the next, and what a revision revises, in memory (SIP-0097 §6.6), so an entry past
the first run builds both again from the record: the runs, their gate decisions and the vault.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from squadops.cycles.lifecycle import superseding_decision
from squadops.cycles.models import Cycle, GateDecisionValue, RunStatus, WorkloadType
from squadops.memory.emergency import carried_by_a_restart

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Entry:
    """Where the loop starts. ``ended`` is a run that ended before a restart, in any way: the loop
    goes on from its ending, and never runs it again. The two counts are what the framing budgets
    had spent by then."""

    run_id: str
    index: int
    ended: bool
    forwarding_overrides: dict[str, Any] | None
    framing_rerolls: int
    framing_revisions: int


def typed_workload_position(
    run: Any, workload_sequence: Any, non_cancelled: Sequence[Any]
) -> int | None:
    """#880: a run's own ``workload_type`` is authoritative for its position.

    The purely positional map (D14) counts FAILED runs, so a failed
    implementation occupies its slot forever and a retry run indexes past
    the sequence end — sitting ``queued`` with no error, no log, no
    terminal state (roll 14, `run_ae48ceb8d12d`). The run record has
    carried its workload_type since #433; resolving from it makes a
    retry-after-failure map to the SAME position as the run it retries.

    Repeated types are disambiguated by ordinal (this run's rank among
    non-cancelled runs of its type), clamped to the type's last occurrence
    — which is exactly the retry case: two implementation runs, one
    sequence slot, both map to it. ``None`` = no typed answer (legacy run
    or no sequence); the caller falls back to the positional map.
    """
    wt = getattr(run, "workload_type", None)
    if not wt or not isinstance(workload_sequence, list) or not workload_sequence:
        return None
    occurrences = [
        i
        for i, entry in enumerate(workload_sequence)
        if isinstance(entry, dict) and entry.get("type") == wt
    ]
    if not occurrences:
        return None
    ordinal = sum(
        1
        for r in non_cancelled
        if getattr(r, "workload_type", None) == wt and r.run_number <= run.run_number
    )
    return occurrences[min(max(ordinal, 1), len(occurrences)) - 1]


class CycleEntry:
    """Answers one question of the loop: ``at``."""

    #: What it borrows from the executor, read at call time (§38).
    BORROWED = (
        "_build_forwarding_overrides",
        "_create_next_workload_run",
        "_cycle_registry",
        "_workload_gate",
    )

    def __init__(self, *, executor: Callable[[], Any]) -> None:
        self._executor = executor

    def __getattr__(self, name: str) -> Any:
        if name in CycleEntry.BORROWED:
            return getattr(self._executor(), name)
        raise AttributeError(name)

    async def at(self, cycle: Cycle, run_id: str, *, reentry: bool) -> Entry:
        """The entry at ``run_id``. ``reentry`` is a restart's (#1922): a run superseded by a
        revision that was never created is given it here, and the budgets go on from what they had
        spent. A person's resume or retry runs ``run_id`` again, with the budgets afresh."""
        runs = await self._runs(cycle)
        if reentry:
            run_id, runs = await self._its_revision(cycle, run_id, runs)
        entered = next((r for r in runs if r.run_id == run_id), None)
        index = self.starting_index(cycle, runs, run_id)
        # #434: a mid-sequence entry has no threaded value: what the uninterrupted loop would have
        # handed on is built from the workload before it, then from the runs this one revises.
        forwarding = await self.forwarding_before(cycle, runs, index) if index > 0 else None
        rerolls = revisions = 0
        for run in runs:
            if entered is None or run.run_number >= entered.run_number:
                break
            if run.halt is not None and run.halt.restart_run_id == run_id:
                forwarding = carried_by_a_restart(run, run.halt.restart_from_task_id, forwarding)
            decision = superseding_decision(run)
            if decision is None or run.workload_type != entered.workload_type:
                continue
            if decision.decision == GateDecisionValue.REJECTED:
                rerolls += 1
            elif run.workload_type == WorkloadType.FRAMING:  # a proposal's have their own budget
                revisions += 1
            forwarding = await self._workload_gate.carried_past(
                cycle, run, decision, forwarding, attempt=rerolls
            )
        return Entry(
            run_id=run_id,
            index=index,
            ended=(
                reentry
                and entered is not None
                and entered.status not in (RunStatus.QUEUED.value, RunStatus.RUNNING.value)
            ),
            forwarding_overrides=forwarding,
            framing_rerolls=rerolls if reentry else 0,
            framing_revisions=revisions if reentry else 0,
        )

    async def _runs(self, cycle: Cycle) -> list[Any]:
        listed = await self._cycle_registry.list_runs(cycle.cycle_id)
        return sorted(listed, key=lambda r: r.run_number)

    async def _its_revision(
        self, cycle: Cycle, run_id: str, runs: list[Any]
    ) -> tuple[str, list[Any]]:
        """``run_id`` and the cycle's runs, or, when that run was superseded and the process died
        before its revision's run was created, that run, created now."""
        run = next((r for r in runs if r.run_id == run_id), None)
        if run is None or superseding_decision(run) is None:
            return run_id, runs
        sequence = cycle.resolved_config().get("workload_sequence", [])
        entry = next(e for e in sequence if e.get("type") == run.workload_type)
        revision = await self._create_next_workload_run(
            cycle, run, entry, config_hash=run.resolved_config_hash
        )
        logger.warning(
            "revision_created_after_a_restart",
            extra={"cycle_id": cycle.cycle_id, "run_id": revision.run_id, "revises": run_id},
        )
        return revision.run_id, await self._runs(cycle)

    @staticmethod
    def starting_index(cycle: Cycle, runs: Sequence[Any], run_id: str) -> int:
        """Workload-sequence index that ``run_id`` occupies (#257, #880).

        Typed resolution first: the run's own ``workload_type`` selects its sequence position (see
        ``typed_workload_position``: a failed predecessor no longer displaces a retry past the
        sequence end). Legacy runs without a type keep the positional map: one run per position
        among non-cancelled runs sorted by run_number (D14). Returns 0 when the run is the
        first/only one (the cycle-create entry) or is not found.
        """
        non_cancelled = [r for r in runs if r.status != RunStatus.CANCELLED.value]
        sequence = cycle.resolved_config().get("workload_sequence", [])
        for index, run in enumerate(non_cancelled):
            if run.run_id == run_id:
                typed = typed_workload_position(run, sequence, non_cancelled)
                return index if typed is None else typed
        return 0

    async def forwarding_before(
        self, cycle: Cycle, runs: Sequence[Any], index: int
    ) -> dict[str, Any] | None:
        """What the workload before ``index`` hands on (#434).

        A post-crash retry or #257 mid-sequence resume started workload N without workload N-1's
        promoted outputs (including the gate-approved implementation plan) and silently fell back
        to static task steps (RC-4). Every input is durable (vault promotions, run records), and
        the live transition builds fresh from them at each hop, so rebuilding from the completed
        run at ``index - 1`` yields exactly the value the uninterrupted loop would have threaded. A
        missing or non-completed prior run degrades to no forwarding (logged), matching pre-#434
        behavior.
        """
        # #880: prior = the last COMPLETED run AT the preceding position, resolved the same way run
        # positions are (typed first, positional for legacy). The bare positional pick chose
        # whatever run sat at index - 1: on the retry-after-failure shape that was the FAILED
        # implementation, so the retry entered without the framing's promoted plan.
        non_cancelled = [r for r in runs if r.status != RunStatus.CANCELLED.value]
        sequence = cycle.resolved_config().get("workload_sequence", [])
        candidates = []
        for position, run in enumerate(non_cancelled):
            typed = typed_workload_position(run, sequence, non_cancelled)
            if (position if typed is None else typed) == index - 1 and (
                run.status == RunStatus.COMPLETED.value
            ):
                candidates.append(run)
        if not candidates:
            logger.warning(
                "Cannot rebuild forwarding for cycle %s: no completed run at workload position %d",
                cycle.cycle_id,
                index - 1,
            )
            return None
        return await self._build_forwarding_overrides(
            cycle, max(candidates, key=lambda r: r.run_number)
        )
