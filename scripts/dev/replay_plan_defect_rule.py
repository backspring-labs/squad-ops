#!/usr/bin/env python3
"""Replay the plan-defect rule on stored terminations, as #3520 changes it.

The proof #3520 asks for before a Campaign is spent on it: each stored ``correction_termination.json``
that ended a run as a plan defect is read again through ``should_terminate_plan_defect`` with the
record's own carried failures and candidate. The line says whether the rule fires now. A record of a
played failure (a task that runs an operation) no longer fires, and is repaired again until the
attempt cap; any other record fires as it did. Nothing is written.

    replay_plan_defect_rule.py RECORD_OR_DIRECTORY [...]

A directory is searched for ``correction_termination.json`` files. The failed task's type is read
from the end of its task id, which the executor builds as ``…-<task_type>``. A record whose id ends
in no known type is refused, not guessed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

RECORD_NAME = "correction_termination.json"


def task_type_of(task_id: str) -> str:
    """The task type a task id ends with, the longest that matches. Raises when none does."""
    from squadops.tasks.task_types import TaskType

    matches = [t.value for t in TaskType if task_id.endswith(f"-{t.value}")]
    if not matches:
        raise ValueError(f"task id {task_id!r} ends in no known task type")
    return max(matches, key=len)


def _signature(rows: Any) -> frozenset[tuple[str, str, str]]:
    """A rendered signature (``check|file|reason`` rows) read back into its tuples."""
    out = set()
    for row in rows or ():
        check, file, reason = (str(row).split("|", 2) + ["", ""])[:3]
        out.add((check, file, reason))
    return frozenset(out)


def replay(record: dict[str, Any]) -> dict[str, Any]:
    """One stored termination through the rule as it is now."""
    from squadops.cycles.correction_signature import CANDIDATE_NONE, should_terminate_plan_defect
    from squadops.cycles.task_outcome import CorrectionTerminationReason
    from squadops.tasks.task_types import runs_an_operation

    task_type = task_type_of(str(record["failed_task_id"]))
    line: dict[str, Any] = {
        "failed_task_id": record["failed_task_id"],
        "task_type": task_type,
        "reason": record.get("reason"),
    }
    if record.get("reason") != CorrectionTerminationReason.PLAN_DEFECT:
        line["fires_now"] = None
        line["note"] = "not a plan-defect termination: the rule doesn't decide it"
        return line
    carried = _signature(record.get("repeated_signature"))
    candidate = str(record.get("structural_candidate") or "")
    # A plan-defect termination with no candidate ended under the form for a profile that declares
    # no ``decide`` step: the carried failures alone. The record doesn't name the form otherwise.
    decided = candidate not in ("", CANDIDATE_NONE)
    line["carried_failures"] = len(carried)
    line["form"] = "decided" if decided else "no decide step"
    line["fires_now"] = should_terminate_plan_defect(
        carried,
        carried,
        candidate,
        candidate,
        decision_declared=decided,
        criteria_frozen=runs_an_operation(task_type),
    )
    return line


def records(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(sorted(path.rglob(RECORD_NAME)))
        elif path.is_file():
            found.append(path)
        else:
            raise ValueError(f"{path} doesn't exist")
    if not found:
        raise ValueError(f"no {RECORD_NAME} under {', '.join(map(str, paths))}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args(argv)
    for path in records(args.paths):
        line = replay(json.loads(path.read_text(encoding="utf-8")))
        print(json.dumps({"record": str(path), **line}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
