"""How long a run's tasks took, added up and end to end (#3356).

A run's elapsed time alone can't say whether its tasks ran one after another or side by side: two
tasks at once for a minute each read as two minutes of work in one. Two figures tell them apart:

- **summed:** every task's own time, added up. It is the work the squad did;
- **the critical path:** the longest chain of tasks in which each began after the one before it
  had ended. The run couldn't have ended sooner on the lanes it had, whatever ran beside it.

They are equal for a run that did one task at a time. The run's elapsed time less its critical path
is time in which its own chain wasn't at work: a gate, the box, and the runtime's own steps.

The chain is read from when each task ran, not from what its plan says it depends on, so a task
that waited only for a free lane is on it. What a plan's own dependencies would allow with lanes to
spare is another question (the Execution Mechanics Port proposal).
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TaskTimes:
    """One run's task times. A task sent again is counted each time it was sent."""

    tasks: int
    summed_seconds: float
    critical_path_seconds: float

    @classmethod
    def of(cls, spans: Iterable[tuple[float, float]]) -> TaskTimes:
        """The times of tasks that ran from the first to the second of each pair, on one clock."""
        by_end = sorted(spans, key=lambda span: span[1])
        ends = [end for _, end in by_end]
        #: The longest chain among the first n tasks to end.
        longest = [0.0]
        for start, end in by_end:
            before = bisect_right(ends, start, hi=len(longest) - 1)
            longest.append(max(longest[-1], longest[before] + end - start))
        return cls(
            tasks=len(by_end),
            summed_seconds=round(sum(end - start for start, end in by_end), 3),
            critical_path_seconds=round(longest[-1], 3),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "tasks": self.tasks,
            "summed_seconds": self.summed_seconds,
            "critical_path_seconds": self.critical_path_seconds,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TaskTimes:
        return cls(
            tasks=int(data["tasks"]),
            summed_seconds=float(data["summed_seconds"]),
            critical_path_seconds=float(data["critical_path_seconds"]),
        )
