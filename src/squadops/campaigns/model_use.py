"""What a Campaign's cycles used of the model, summed from the runs' own records (#3536).

Each finished run stores its calls and tokens (``cycles.llm_usage``, SIP-0108 §4.1). This is the one
sum of them over a Campaign: the continuation policy's token count and the served reading both
come from it, so the two can't disagree.

A sum says what it leaves out. A run still going has no record, and one that ended without its
record never will: both are named. So is the count of tasks whose reply carried no usage.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from squadops.campaigns.models import CycleKind, LaunchIntent, LaunchIntentState
from squadops.cycles.llm_usage import UsageTotals

if TYPE_CHECKING:
    from squadops.ports.cycles.cycle_registry import CycleRegistryPort


@dataclass(frozen=True)
class CycleModelUse:
    """One cycle's use, over its runs that have a record."""

    cycle_id: str
    kind: CycleKind
    by_task_type: dict[str, UsageTotals]
    #: Its runs with no record, so nothing of theirs is in the sum.
    runs_without_a_record: tuple[str, ...]
    #: Tasks whose reply carried no usage, over the runs that have a record.
    tasks_unreported: int

    @property
    def total(self) -> UsageTotals:
        return sum(self.by_task_type.values(), UsageTotals())


def summed(cycles: Sequence[CycleModelUse]) -> dict[str, UsageTotals]:
    """The cycles' use per task type."""
    by_type: dict[str, UsageTotals] = {}
    for cycle in cycles:
        for task_type, totals in cycle.by_task_type.items():
            by_type[task_type] = by_type.get(task_type, UsageTotals()) + totals
    return by_type


async def campaign_model_use(
    intents: Sequence[LaunchIntent], cycles: CycleRegistryPort
) -> list[CycleModelUse]:
    """The use of each cycle the Campaign launched, in the order it launched them."""
    used = []
    for intent in intents:
        if intent.state is not LaunchIntentState.LAUNCHED or not intent.cycle_id:
            continue
        by_type: dict[str, UsageTotals] = {}
        missing, unreported = [], 0
        for run in await cycles.list_runs(intent.cycle_id):
            summary = await cycles.get_run_loop_summary(run.run_id)
            if summary is None:
                missing.append(run.run_id)
                continue
            unreported += len(summary.usage.tasks_unreported)
            for task_type, totals in summary.usage.by_task_type.items():
                by_type[task_type] = by_type.get(task_type, UsageTotals()) + totals
        used.append(
            CycleModelUse(intent.cycle_id, intent.cycle_kind, by_type, tuple(missing), unreported)
        )
    return used
