"""``squadops workers``: the worker registry, as an operator reads it (#3047).

``list`` shows each live session: its health (``offline`` once it has gone silent), when it was
last heard from, and what it serves and holds. ``show`` is one worker's session with its held
operation and its recent refused results. Both read ``GET /api/v1/workers``, which needs
``workers:read``.

Both say why a worker isn't ready when it said so itself (SIP-0117 R5.62): the reason beside
its status, and that it said it was stopping. ``show`` adds the window its owner declared and
whether the worker applies it, the commit it runs from, and its last connection gap.
"""

from __future__ import annotations

import typer

from squadops.cli.client import CLIError
from squadops.cli.client import get_client as _get_client
from squadops.cli.output import print_detail, print_error, print_json, print_table
from squadops.remote_execution.workers import PLACE_FACT, WINDOW_APPLIED

app = typer.Typer(name="workers", help="The remote-execution workers: list them, show one")


def _call(ctx: typer.Context, path: str):
    try:
        client = _get_client(ctx)
        data = client.get(path)
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
    return data


def _fmt(ctx: typer.Context) -> tuple[bool, bool]:
    obj = ctx.obj or {}
    return obj.get("format") == "json", bool(obj.get("quiet", False))


def _served(worker: dict) -> str:
    return ", ".join(f"{o['provider']}/{o['operation']}" for o in worker["operations"]) or "-"


def _health_in_a_row(worker: dict) -> str:
    """The health for the list, and why it isn't simply ready when the worker said so itself:
    that it was stopping, or the reason beside the status it still reports."""
    if worker["stopping"] is not None:
        return f"{worker['health']} (stopping: {worker['stopping']['reason']})"
    if worker["status_reason"] is not None and worker["reported_status"] == worker["health"]:
        return f"{worker['health']} ({worker['status_reason']})"
    return worker["health"]


def _health_in_full(worker: dict) -> str:
    """The health, with what the worker last reported when the two differ. The reason goes
    with the status it was given beside: a silent worker's is its last report's."""
    health, reported, reason = worker["health"], worker["reported_status"], worker["status_reason"]
    if reported != health:
        return f"{health} (last reported {reported}" + (f": {reason})" if reason else ")")
    return f"{health} ({reason})" if reason else health


def _window(worker: dict) -> str:
    """The window as its owner wrote it, with whether the worker applies it said first: a window
    that covers a run means nothing on a worker that doesn't."""
    window = worker["window"]
    if window is None:
        return "-"
    if window["applied"] == WINDOW_APPLIED:
        applied = "applied"
    else:
        applied = f"not applied ({window['applied']})"
    written = [
        f"{name} {window[key]}"
        for name, key in (
            ("from", "start"),
            ("to", "end"),
            ("daily", "daily"),
            ("idle threshold (s)", "idle_threshold_s"),
        )
        if window[key] is not None
    ]
    return f"{applied}: " + (", ".join(written) if written else "nothing written")


def _gap(worker: dict) -> str:
    gap = worker["last_gap"]
    if gap is None:
        return "-"
    return (
        f"{gap['failures']} calls unanswered from {gap['first_failure_at']} to "
        f"{gap['last_failure_at']} (last: {gap['last_error']}), reported {gap['reported_at']}"
    )


def _refused_revision(worker: dict) -> str:
    refused = worker["refused_revision"]
    if refused is None:
        return "-"
    at_step = f" at {refused['step']}" if refused["step"] is not None else ""
    return (
        f"{refused['commit']} {refused['reason']}{at_step}, refused {refused['refused_at']}, "
        f"reported {refused['reported_at']}"
    )


def _holding(worker: dict) -> str:
    held = [
        f"{h['operation_id']} (attempt {h['attempt']} of {h['max_attempts']}"
        + (", asked to stop" if h["cancel_requested"] else "")
        + ")"
        for h in worker["held"]
    ]
    return ", ".join(held) or "-"


@app.command("list")
def list_workers(ctx: typer.Context):
    """Every live worker session: its health, last heartbeat, what it serves and holds."""
    data = _call(ctx, "/api/v1/workers")
    as_json, quiet = _fmt(ctx)
    if as_json:
        print_json(data)
        return
    print_table(
        ["Worker", "Health", "Last heartbeat", "Serves", "Holding", "Refused lately"],
        [
            [
                w["worker_id"],
                _health_in_a_row(w),
                w["last_heartbeat_at"],
                _served(w),
                _holding(w),
                str(len(w["recent_refusals"])),
            ]
            for w in data
        ],
        quiet=quiet,
        title="Workers",
    )


@app.command("show")
def show_worker(ctx: typer.Context, worker_id: str = typer.Argument(..., help="The worker's id")):
    """One worker's live session, its held operation and its recent refused results."""
    data = _call(ctx, f"/api/v1/workers/{worker_id}")
    as_json, quiet = _fmt(ctx)
    if as_json:
        print_json(data)
        return
    print_detail(
        {
            "worker": data["worker_id"],
            "session": data["session_id"],
            "platform": data["platform"],
            "health": _health_in_full(data),
            "stopping": (
                f"{data['stopping']['reason']}, said at {data['stopping']['reported_at']}"
                if data["stopping"] is not None
                else "-"
            ),
            "registered": data["registered_at"],
            "last heartbeat": data["last_heartbeat_at"],
            "last gap": _gap(data),
            "window": _window(data),
            "revision": data["revision"] or "not stated",
            "refused revision": _refused_revision(data),
            "serves": _served(data),
            # #3475: the place it holds is said on its own line, never as a tool's version.
            "place": data["tool_versions"].get(PLACE_FACT) or "-",
            "tool versions": ", ".join(
                f"{k} {v}" for k, v in data["tool_versions"].items() if k != PLACE_FACT
            )
            or "-",
            "holding": _holding(data),
        },
        quiet=quiet,
    )
    if data["recent_refusals"]:
        print_table(
            ["Operation", "Attempt", "Session", "Refusal", "Received"],
            [
                [
                    r["operation_id"],
                    str(r["attempt"]),
                    r["session_id"],
                    r["refusal"],
                    r["received_at"],
                ]
                for r in data["recent_refusals"]
            ],
            quiet=quiet,
            title="Refused results, newest first",
        )
