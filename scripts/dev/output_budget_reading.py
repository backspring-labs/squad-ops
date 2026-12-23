#!/usr/bin/env python3
"""How many output tokens each task type's model calls used, and how many their budget cut off: the
measurement a task type's output budget is derived from (#3499).

    python scripts/dev/output_budget_reading.py --since 2026-12-24 [--until 2026-12-31]

It reads the stored calls from LangFuse (``langfuse_api.py`` names the settings), prints counts only,
and writes nothing. Each row is one model and one task type:
- **asks:** a call that was cut off and asked again with a larger budget is one ask. It is read from
  the second call, which says how much it needed;
- **cut off:** the asks whose last call still ended at its budget;
- **the tokens an ask used:** the median, the 90th and 99th percentile, and the largest. ``≥`` marks
  one that a cut-off call stands at or under: that call needed more than it shows, so the figure is
  at least this;
- **budgets:** the budgets the calls were sent with.

A call that says neither its budget nor how it ended (stored before #3499) can't be told from one
that was cut off, and one with no token count says nothing here. Both are counted under the table
and are in no row.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import urllib.error
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from squadops.cycles.emission_integrity import reached_cap

sys.path.insert(0, str(Path(__file__).resolve().parent))
import langfuse_api  # noqa: E402

#: The API's largest page.
PAGE = 100
#: A task's id ends with its type (``task_plan.py``, ``correction_ids.correction_task_id``).
_TASK_TYPE = re.compile(r"[a-z_]+\.[a-z_]+$")


@dataclass(frozen=True)
class Call:
    """One stored model call: what it was sent with, and what it used."""

    task_id: str
    model: str
    at: str
    tokens: int
    budget: int | None
    cut_off: bool

    @property
    def task_type(self) -> str:
        found = _TASK_TYPE.search(self.task_id)
        return found.group() if found else "(no task type)"


def read_call(observation: Mapping[str, Any]) -> Call | None:
    """The call a stored generation holds, or None for one that can't be read: it has no token
    count, or neither its budget nor its ending."""
    metadata = observation.get("metadata") or {}
    budget, ending = metadata.get("output_budget"), metadata.get("termination")
    tokens = observation.get("completionTokens")
    if not tokens or (budget is None and ending is None):
        return None
    return Call(
        task_id=str(metadata.get("task_id") or ""),
        model=str(observation.get("model")),
        at=str(observation["startTime"]),
        tokens=tokens,
        budget=budget,
        cut_off=reached_cap(tokens, budget, ending),
    )


def asks(calls: Iterable[Call]) -> list[Call]:
    """The calls with each second ask in place of the call it repeats: the next call of the same
    task after one that was cut off, sent with a larger budget (``_regrown_budget``)."""
    by_task: dict[tuple[str, str], list[Call]] = defaultdict(list)
    for call in sorted(calls, key=lambda c: (c.at, c.budget or 0)):
        earlier = by_task[call.model, call.task_id]
        if earlier and earlier[-1].cut_off and (call.budget or 0) > (earlier[-1].budget or 0):
            earlier[-1] = call
        else:
            earlier.append(call)
    return [call for task in by_task.values() for call in task]


def percentile(calls: Iterable[Call], p: int) -> str:
    """The tokens ``p`` percent of the asks used at most (the nearest rank), as printed."""
    ranked = sorted(calls, key=lambda c: (c.tokens, c.cut_off))
    rank = max(math.ceil(p / 100 * len(ranked)), 1)
    floor = any(c.cut_off for c in ranked[:rank])
    return f"{'≥ ' if floor else ''}{ranked[rank - 1].tokens:,}"


def render(calls: list[Call], unread: int) -> str:
    lines = [
        "| model | task type | asks | cut off | median | 90th | 99th | largest | budgets |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    rows: dict[tuple[str, str], list[Call]] = defaultdict(list)
    for ask in asks(calls):
        rows[ask.model, ask.task_type].append(ask)
    budgets: dict[tuple[str, str], set[int]] = defaultdict(set)
    for call in calls:
        if call.budget is not None:
            budgets[call.model, call.task_type].add(call.budget)
    for key, row in sorted(rows.items(), key=lambda r: (r[0][0], -sum(c.cut_off for c in r[1]))):
        figures = " | ".join(percentile(row, p) for p in (50, 90, 99, 100))
        sent = ", ".join(f"{b:,}" for b in sorted(budgets[key])) or "not said"
        lines.append(
            f"| {key[0]} | `{key[1]}` | {len(row)} | {sum(c.cut_off for c in row)} | {figures} "
            f"| {sent} |"
        )
    if unread:
        lines += [
            "",
            f"Calls in no row: {unread}. They have no token count, or say neither their budget nor "
            "how they ended.",
        ]
    return "\n".join(lines)


def stored_generations(get: Callable[..., dict], since: datetime, until: datetime) -> list[dict]:
    """Every generation stored in the period, each once. The period has an end, so a call stored
    while this reads moves none from one page to the next."""
    found: dict[str, dict] = {}
    page = pages = 1
    while page <= pages:
        answer = get(
            "observations",
            {
                "type": "GENERATION",
                "fromStartTime": f"{since:%Y-%m-%dT%H:%M:%SZ}",
                "toStartTime": f"{until:%Y-%m-%dT%H:%M:%SZ}",
                "limit": PAGE,
                "page": page,
            },
        )
        found.update((o["id"], o) for o in answer["data"])
        pages = answer["meta"]["totalPages"]
        page += 1
    return list(found.values())


def _moment(text: str) -> datetime:
    at = datetime.fromisoformat(text)
    return at.astimezone(UTC) if at.tzinfo else at.replace(tzinfo=UTC)


def main(argv: list[str] | None = None, *, get: Callable[..., dict] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--since", type=_moment, required=True, help="a date or a time, UTC")
    parser.add_argument("--until", type=_moment, default=datetime.now(UTC), help="default: now")
    args = parser.parse_args(argv)
    if get is None:
        connection = langfuse_api.connection()
        if connection is None:
            print(langfuse_api.NO_KEYS, file=sys.stderr)
            return 2

        def get(path: str, params: dict[str, Any]) -> dict:
            return langfuse_api.get(path, params, **connection)

    try:
        stored = stored_generations(get, args.since, args.until)
    except urllib.error.URLError as e:
        print(f"LangFuse couldn't be read: {e}", file=sys.stderr)
        return 1
    if not stored:
        print(f"no model call is stored from {args.since} to {args.until}", file=sys.stderr)
        return 1
    calls = [call for o in stored if (call := read_call(o)) is not None]
    print(render(calls, unread=len(stored) - len(calls)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
