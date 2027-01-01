"""``squadops box lease``: the operator's lease on the box, outside every campaign (SIP-0109
§24dw; #2287), over ``/api/v1/box/lease``.

``show`` reads who holds the box, the latest rows of the operator lease's log and of the deploy
hold's (§24fu), the engineering session open beside it (§24fx), and the agents held now, so an operator
checks it is free before starting, and reads why a run waits. ``acquire`` takes it for at most an hour (``--for 30m``), refused while the
supervisor, another operator or a deploy holds it, a run is running or queued, or a campaign is
live. ``release`` gives it back, after the last request served on the box has finished. Each change
sends an idempotency key, minted and printed when none is given, so a retry replays.
"""

from __future__ import annotations

import re
import uuid

import typer

from squadops.cli.client import CLIError
from squadops.cli.client import get_client as _get_client
from squadops.cli.output import print_detail, print_error, print_json, print_success, print_table

app = typer.Typer(name="box", help="The box: who holds it (SIP-0109 §9.3, §24dw)")
lease_app = typer.Typer(name="lease", help="The operator's lease on the box, outside campaigns")
app.add_typer(lease_app, name="lease")
hold_app = typer.Typer(name="deploy-hold", help="A deploy's hold on the box (SIP-0119 §3.5)")
app.add_typer(hold_app, name="deploy-hold")

_DURATION = re.compile(r"^(\d+)([smh]?)$")
_UNIT_S = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_duration(text: str) -> int:
    """``90``, ``90s``, ``30m`` or ``1h``, in seconds."""
    match = _DURATION.match(text.strip())
    if not match:
        raise typer.BadParameter(f"a duration like 30m or 1h, not {text!r}")
    return int(match.group(1)) * _UNIT_S[match.group(2)]


def _call(ctx: typer.Context, method: str, path: str, **kwargs):
    try:
        client = _get_client(ctx)
        data = getattr(client, method)(path, **kwargs)
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
    return data


def _json(ctx: typer.Context) -> bool:
    return (ctx.obj or {}).get("format") == "json"


def deploy_hold_line(lease: dict | None) -> str | None:
    """Which deploy holds the box, or ``None`` when none does. Its hold has no expiry to give. A
    runtime from before §24fu has no such field."""
    if lease is None or not lease.get("deploy_holds"):
        return None
    overdue = (
        f"its recovery is overdue since {lease['overdue_at']}"
        if lease["overdue"]
        else f"overdue from {lease['overdue_at']}"
    )
    return (
        f"the deploy {lease['deploy_id']} holds the box since {lease['acquired_at']}, until the "
        f"deploy service gives it back; {overdue}"
        + ("" if lease["confirmed_at"] else "; not confirmed, so the deploy has changed nothing")
    )


def _holder_line(lease: dict | None) -> str:
    deploys = deploy_hold_line(lease)
    if deploys is not None:
        return deploys
    if lease is None or not (lease["supervisor_holds"] or lease["operator_holds"]):
        return "the squad holds the box: it is free to take"
    who = "the operator" if lease["operator_holds"] else f"the supervisor ({lease['campaign_id']})"
    return f"{who} holds the box: {lease['held_by']}, until {lease['expires_at']}"


def _session_line(session: dict) -> str:
    """An engineering session holds no lease, so it is said beside whoever does (§24fx)."""
    return (
        f"the engineering session {session['session_id']} is open: {session['holder']} since "
        f"{session['opened_at']}, until {session['ends_at']} at the latest. A campaign that asks for "
        "the engine to itself waits for it, and nothing else does"
    )


def _agents_line(held: list[dict] | None) -> str:
    if held is None:
        return "this runtime doesn't say which agents are held"
    if not held:
        return "no agent is held"
    return "1 agent is held" if len(held) == 1 else f"{len(held)} agents are held"


def _held_row(lease: dict) -> list[str]:
    run = lease["run"]
    return [
        lease["agent_id"],
        f"{lease['owner_type']} {lease['owner_ref']}",
        f"{run['project_id']} {run['cycle_id']}" if run else "",
        run["status"] if run else "",
        lease["acquired_at"],
    ]


def _change_row(entry: dict) -> list[str]:
    return [
        str(entry["seq"]),
        entry["operation"],
        entry["outcome"] + (f" ({entry['refusal']})" if entry["refusal"] else ""),
        entry["actor"],
        entry["committed_at"],
        entry["reason"],
    ]


@lease_app.command("show")
def show(ctx: typer.Context):
    """Who holds the box now, the engineering session open beside it, the latest changes of the
    operator's lease, of a deploy's hold and of the sessions, and which agents are held."""
    data = _call(ctx, "get", "/api/v1/box/lease")
    if _json(ctx):
        print_json(data)
        return
    print_success(_holder_line(data["lease"]))
    # A runtime from before §24fx has neither field.
    session = data.get("engineering_session")
    if session:
        print_success(_session_line(session))
    if data["log"]:
        print_table(
            ["Seq", "Change", "Outcome", "By", "At", "Why"], [_change_row(e) for e in data["log"]]
        )
    # A runtime from before §24fu has no such field.
    holds = data.get("deploy_hold_log")
    if holds:
        print_table(
            ["Seq", "Deploy", "Change", "Outcome", "By", "At", "Why"],
            [[row[0], e["deploy_id"], *row[1:]] for e in holds for row in [_change_row(e)]],
        )
    sessions = data.get("engineering_session_log")
    if sessions:
        print_table(
            ["Seq", "Session", "Change", "Outcome", "By", "At", "Why"],
            [[row[0], e["session_id"], *row[1:]] for e in sessions for row in [_change_row(e)]],
        )
    # A runtime from before #3536 has no such field.
    held = data.get("focus_leases")
    print_success(_agents_line(held))
    if held:
        print_table(["Agent", "Held by", "Cycle", "Run", "Since"], [_held_row(x) for x in held])


@lease_app.command("acquire")
def acquire(
    ctx: typer.Context,
    hold_for: str = typer.Option(..., "--for", help="How long, at most 1h: 30m, 1h, 900s"),
    reason: str = typer.Option(..., "--reason", help="Why: recorded on the lease's log"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Take the box for the operator's own inference."""
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"reason": reason, "idempotency_key": key, "expires_in_s": parse_duration(hold_for)}
    _result(ctx, _call(ctx, "post", "/api/v1/box/lease", json=body), key)


@lease_app.command("release")
def release(
    ctx: typer.Context,
    reason: str = typer.Option(..., "--reason", help="Why: recorded on the lease's log"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Give the box back, after the last request served on it has finished."""
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"reason": reason, "idempotency_key": key}
    _result(ctx, _call(ctx, "post", "/api/v1/box/lease/release", json=body), key)


@hold_app.command("release")
def release_deploy_hold(
    ctx: typer.Context,
    deploy_id: str = typer.Argument(..., help="The deploy that holds it, as `lease show` names it"),
    reason: str = typer.Option(..., "--reason", help="Why: recorded on the hold's log"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """The owner's own release, for a deploy recovered by hand. The deploy service gives the box
    back by itself, once a verification matches: what runs now was verified by nobody."""
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"deploy_id": deploy_id, "reason": reason, "idempotency_key": key}
    _result(ctx, _call(ctx, "post", "/api/v1/box/deploy-hold/release", json=body), key)


def _result(ctx: typer.Context, data: dict, key: str) -> None:
    if _json(ctx):
        print_json(data)
        return
    verb = "replayed" if data["replayed"] else "applied"
    print_success(f"{data['entry']['operation']} {verb} (key {key})")
    print_detail({"holds": _holder_line(data["lease"])})
