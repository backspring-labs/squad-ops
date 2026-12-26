#!/usr/bin/env python3
"""Draw a cycle's run from the runtime's own record, for a release package's ``assets/`` (#3547).

    python scripts/dev/draw_cycle_run.py --project <project> --cycle <cycle> --version 2.11.1 \\
        --label the-counted-increment-corrected-once

It runs in any clone, for whoever may read the cycle (``cycles:read``): it asks the runtime API which
tasks the cycle ran (``GET …/cycles/{id}/tasks``) and draws one bar for each, on one time axis, under
the cycle's runs. A correction shows as it does on Prefect's page: a failed task, then the repair.

``capture_prefect_run.py`` photographs Prefect's own page instead. That needs the deploy's one Prefect
key, which can also start and cancel runs, so whoever prepares a release from outside the box draws
the run and doesn't photograph it (the owner, 2026-12-25).

**The picture says where it came from:** the cycle, its runs with their states, when it began, how long
it took, how many tasks are drawn, and that the runtime's record is what they were drawn from. That
record is best effort (#3536): a task whose row couldn't be written ran all the same.

**It names no Project,** since the picture is published and a Project's name can be a private product's.

It refuses a cycle that is still going (``--allow-running`` to look at one), and one with no task on
record.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parents[2]
RELEASES = REPO / "site" / "content" / "releases"
#: The API's largest page.
PAGE = 200
#: A cycle's states that won't change by themselves any more.
ENDED = frozenset({"completed", "failed", "cancelled"})

WIDTH, LEFT, RIGHT, ROW, BAR = 1200, 330, 110, 20, 12
SURFACE, INK, MUTED, GRID = "#ffffff", "#191919", "#666666", "#e4e4e4"
#: One hue for work done. A task that ended otherwise has its own colour, and says so in words.
FILLS = {"completed": "#257de0", "failed": "#dc3c3d", "aborted": "#8a8a8a", "running": "#ffffff"}
RUN_FILL = "#c9c9c9"
#: The axis's steps, in minutes: the first that gives at most eight marks.
STEPS = (1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440, 2880, 10080)


class NotDrawn(Exception):
    """Why there is nothing to draw."""


def _at(value: Any) -> datetime | None:
    if not value:
        return None
    read = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return read if read.tzinfo else read.replace(tzinfo=UTC)


def _span(seconds: float) -> str:
    minutes, left = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min {left:02d} s"


def _mark(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}"


def _text(x: float, y: float, text: str, *, fill: str = INK, size: int = 12, more: str = "") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-size="{size}"{more}>{escape(text)}</text>'


def draw(
    cycle: Mapping[str, Any], tasks: Sequence[Mapping[str, Any]], *, drawn_at: datetime
) -> str:
    """The picture, as SVG. ``tasks`` in any order."""
    rows = sorted((t for t in tasks if _at(t["started_at"])), key=lambda t: _at(t["started_at"]))
    if not rows:
        raise NotDrawn(f"the runtime's record holds no task of {cycle['cycle_id']}")
    runs = [r for r in cycle["runs"] if _at(r["started_at"])]
    begins = min(_at(x["started_at"]) for x in [*rows, *runs])
    ends = max(_at(x.get(k)) or begins for x in [*rows, *runs]
               for k in ("started_at", "ended_at", "finished_at"))  # fmt: skip
    seconds = max((ends - begins).total_seconds(), 1.0)
    across = WIDTH - LEFT - RIGHT

    def x(at: datetime) -> float:
        return LEFT + across * (at - begins).total_seconds() / seconds

    failed = sum(t["state"] == "failed" for t in rows)
    unstarted = len(cycle["runs"]) - len(runs)
    open_ended = sum(not _at(t["ended_at"]) for t in rows)
    top = 96
    plot = top + ROW * (len(runs) + len(rows)) + 10
    height = plot + 62
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" role="img" '
        f'font-family="system-ui, sans-serif" aria-label="The tasks of cycle {escape(cycle["cycle_id"])}">',
        f'<rect width="{WIDTH}" height="{height}" fill="{SURFACE}"/>',
        _text(24, 34, f"Cycle {cycle['cycle_id']}", size=18, more=' font-weight="600"'),
        _text(
            24,
            56,
            f"{cycle['status']} · began {begins.astimezone(UTC):%Y-%m-%d %H:%M} UTC · "
            f"{_span(seconds)} · {len(rows)} tasks on record, {failed} failed"
            + (f", {open_ended} with no end on record" if open_ended else "")
            + (f" · runs that never started: {unstarted}" if unstarted else ""),
            fill=MUTED,
            size=13,
        ),
    ]
    step = next((s for s in STEPS if seconds / 60 / s <= 8), STEPS[-1])
    for minutes in range(0, int(seconds // 60) + 1, step):
        at = LEFT + across * minutes * 60 / seconds
        out.append(f'<path d="M{at:.1f} {top - 8}V{plot}" stroke="{GRID}"/>')
        out.append(_text(at, plot + 16, _mark(minutes), fill=MUTED, more=' text-anchor="middle"'))
    out.append(_text(24, plot + 16, "hours:minutes since it began", fill=MUTED))

    def bar(y: int, start: datetime, end: datetime | None, fill: str, says: str) -> None:
        left, right = x(start), x(end or ends)
        edge = f' stroke="{MUTED}"' if fill == SURFACE else ""
        out.append(
            f'<rect x="{left:.1f}" y="{y + (ROW - BAR) / 2:.1f}" width="{max(right - left, 2):.1f}" '
            f'height="{BAR}" rx="2" fill="{fill}"{edge}><title>{escape(says)}</title></rect>'
        )

    y = top
    for run in runs:
        name = f"run {run['run_number']}" + (
            f": {run['workload_type']}" if run["workload_type"] else ""
        )
        out.append(_text(24, y + 14, name, more=' font-weight="600"'))
        bar(
            y, _at(run["started_at"]), _at(run["finished_at"]), RUN_FILL, f"{name}: {run['status']}"
        )
        out.append(_text(WIDTH - RIGHT + 10, y + 14, run["status"], fill=MUTED))
        y += ROW
    for task in rows:
        state, end = task["state"], _at(task["ended_at"])
        out.append(_text(24, y + 14, f"{task['task_type']} · {task['agent_id']}"))
        fill = FILLS.get(state, FILLS["aborted"]) if end else FILLS["running"]
        bar(y, _at(task["started_at"]), end, fill, f"{task['task_type']}: {state}")
        if state != "completed" or not end:
            said = state if end else "no end on record"
            out.append(_text(WIDTH - RIGHT + 10, y + 14, said))
        y += ROW
    out.append(
        _text(
            24,
            height - 16,
            f"Drawn {drawn_at:%Y-%m-%d} from SquadOps' own record of the tasks it sent. "
            "A task whose row couldn't be written isn't here.",
            fill=MUTED,
        )
    )
    return "\n".join([*out, "</svg>"]) + "\n"


def read(client: Any, project: str, cycle_id: str) -> tuple[dict, list[dict]]:
    """The cycle, and every task on its record."""
    path = f"/api/v1/projects/{project}/cycles/{cycle_id}"
    cycle, tasks = client.get(path), []
    while page := client.get(f"{path}/tasks", params={"limit": PAGE, "offset": len(tasks)}):
        tasks += page
        if len(page) < PAGE:
            break
    return cycle, tasks


def main(argv: Sequence[str] | None = None, *, client: Any = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--cycle", required=True)
    ap.add_argument("--version", required=True, help="the release, e.g. 2.11.1")
    ap.add_argument("--label", default="the-cycles-run", help="the file's name, and its caption")
    ap.add_argument("--releases", type=Path, default=RELEASES, help=argparse.SUPPRESS)
    ap.add_argument("--allow-running", action="store_true", help="draw a cycle that hasn't ended")
    args = ap.parse_args(argv)

    from squadops.cli.client import APIClient, CLIError
    from squadops.cli.config import load_config

    client = client or APIClient(load_config())
    try:
        cycle, tasks = read(client, args.project, args.cycle)
        if cycle["status"] not in ENDED and not args.allow_running:
            raise NotDrawn(
                f"{args.cycle} is {cycle['status']}: a half-drawn run reads as a whole one"
            )
        picture = draw(cycle, tasks, drawn_at=datetime.now(UTC))
    except (CLIError, NotDrawn) as e:
        print(f"NOT DRAWN: {e}", file=sys.stderr)
        return 1
    to = args.releases / f"v{args.version.lstrip('v')}" / "assets" / f"{args.label}.svg"
    to.parent.mkdir(parents=True, exist_ok=True)
    to.write_text(picture, encoding="utf-8")
    print(f"{to} ({len(tasks)} tasks on record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
