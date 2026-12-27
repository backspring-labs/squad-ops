"""``squadops deploys``: the deploy service (SIP-0119 §3.2), which puts a named revision in service,
verifies it, and returns to the last one that was verified.

It is a service of its own, apart from the runtime API, so that it answers while the runtime is down:
``[deployer] base_url`` in the CLI's config, or ``SQUADOPS_DEPLOYER_URL``, says where. Who may ask for
what is the realm's: a deployer requests, another client verifies, and the owner authorizes.
"""

from __future__ import annotations

import dataclasses
import json
import uuid

import typer

from squadops.cli.client import APIClient, CLIError
from squadops.cli.config import load_config
from squadops.cli.output import print_detail, print_error, print_json, print_success, print_table
from squadops.deploy.models import Action, Covers

app = typer.Typer(name="deploys", help="Revisions put in service, verified and rolled back")


def _get_client(ctx: typer.Context) -> APIClient:
    config = load_config()
    return APIClient(dataclasses.replace(config, base_url=config.deployer_url))


def _call(ctx: typer.Context, method: str, path: str, **kwargs):
    client = _get_client(ctx)
    try:
        return getattr(client, method)(path, **kwargs)
    except CLIError as e:
        print_error(str(e))
        if e.detail:
            # What a refusal names, such as the backup that a restore's authorization must name.
            print_error(json.dumps(e.detail, indent=2))
        raise typer.Exit(code=e.exit_code) from e
    finally:
        client.close()


def _json(ctx: typer.Context) -> bool:
    return (ctx.obj or {}).get("format") == "json"


def _in_words(what: object) -> str:
    """What a refusal found. A list of names reads as one; anything deeper is shown as it is."""
    if isinstance(what, list) and all(isinstance(x, str) for x in what):
        return ", ".join(what) or "nothing"
    return what if isinstance(what, str) else json.dumps(what)


def _shown(ctx: typer.Context, record: dict) -> None:
    if _json(ctx):
        print_json(record)
        return
    by = record["requested_by"]
    print_detail(
        {
            "record": record["record_id"],
            "kind": record["kind"],
            "revision": record["revision"],
            "state": record["state"],
            "refused": record["refusal"] or "no",
            "said": record["said"],
            **{f"found: {name}": _in_words(what) for name, what in record["found"].items()},
            "asked by": f"{by['name']} ({by['client']}) at {record['requested_at']}",
            "authorization": record["authorization_id"] or "none",
        }
    )
    if record["steps"]:
        print_table(
            ["Step", "Started", "Ended", "Result", "Overdue at"],
            [
                [
                    s["step"],
                    s["started_at"],
                    s["ended_at"] or "",
                    s["result"] or "",
                    s["overdue_at"],
                ]
                for s in record["steps"]
            ],
        )
    readings = [
        *record["facts"].get("readings", ()),
        *((record["verification"] or {}).get("readings") or ()),
    ]
    if readings:
        print_table(
            ["Read", "Result", "What it says"],
            [
                [
                    r.get("reading") or r.get("check", ""),
                    r.get("result") or ("ok" if r["ok"] else "FAIL"),
                    r["said"],
                ]
                for r in readings
            ],
        )


@app.command("current")
def current(ctx: typer.Context):
    """What is in service, what a rollback returns to, and whether somebody has to act."""
    data = _call(ctx, "get", "/api/v1/deploys/current")
    if _json(ctx):
        print_json(data)
        return
    service, good, running = data["in_service"], data["known_good"], data["running"]
    unfinished = data["restore_unfinished"]
    print_detail(
        {
            "in service": ", ".join(service["revisions"]) or service["unreadable"] or "nothing",
            "its record": f"{service['record_id']} ({service['state']})"
            if service["record_id"]
            else "none: nobody has verified it here",
            "known good": good["revision"] if good else "none yet",
            "a rollback returns to": data["rollback_returns_to"] or "nothing",
            "running": f"{running['record_id']}, at {running['step']}" if running else "nothing",
            "the box": f"held by {data['box_held_by']}" if data["box_held_by"] else "not held",
            "the database": "closed to writers"
            if data["database_closed_to_writers"]
            else "open to writers",
        }
        | (
            {"a restore still owes": ", ".join(unfinished["owes"]).replace("_", " ")}
            if unfinished
            else {}
        )
    )
    if data["recovery_needed"]:
        since = f", overdue since {data['overdue_at']}" if data["recovery_overdue"] else ""
        print_error(f"recovery is needed: {data['act_on']}{since}. squadops deploys procedure")


@app.command("list")
def list_deploys(ctx: typer.Context):
    """Every request there has been, the refused among them."""
    data = _call(ctx, "get", "/api/v1/deploys")
    if _json(ctx):
        print_json(data)
        return
    print_table(
        ["Record", "Kind", "Revision", "State", "Refused", "By", "At"],
        [
            [r["record_id"], r["kind"], r["revision"][:9], r["state"], r["refusal"] or ""]
            + [r["requested_by"]["name"], r["requested_at"]]
            for r in data["deploys"]
        ],
    )


@app.command("show")
def show(ctx: typer.Context, record_id: str = typer.Argument(...)):
    """One request: its steps, and what was read."""
    _shown(ctx, _call(ctx, "get", f"/api/v1/deploys/{record_id}"))


@app.command("request")
def request(
    ctx: typer.Context,
    action: Action = typer.Argument(..., help="rehearse, deploy or rollback"),
    revision: str = typer.Argument(..., help="The full commit, all 40 characters"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Ask for a revision to be rehearsed, deployed, or rolled back to."""
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"action": action.value, "revision": revision, "idempotency_key": key}
    if not _json(ctx):
        print_success(f"asking with the key {key}")
    _shown(
        ctx, _call(ctx, "post", "/api/v1/deploys", json=body, timeout=load_config().long_timeout)
    )


@app.command("verify")
def verify(ctx: typer.Context, record_id: str = typer.Argument(...)):
    """Have the service read what is in service against the record's revision. Whoever requested
    the record is refused."""
    path = f"/api/v1/deploys/{record_id}/verifications"
    _shown(ctx, _call(ctx, "post", path, json={}, timeout=load_config().long_timeout))


@app.command("authorizations")
def authorizations(ctx: typer.Context):
    """The authorizations that stand now."""
    data = _call(ctx, "get", "/api/v1/deploy-authorizations")
    if _json(ctx):
        print_json(data)
        return
    print_table(
        ["Authorization", "Covers", "Revision", "By", "Lapses", "Backup"],
        [
            [a["authorization_id"], a["covers"], a["revision"][:9], a["by"]["name"]]
            + [a["lapses_at"], a["backup"] or ""]
            for a in data["authorizations"]
        ],
    )


@app.command("authorize")
def authorize(
    ctx: typer.Context,
    covers: Covers = typer.Argument(..., help="rehearse, deploy or restore"),
    revision: str = typer.Argument(..., help="The full commit, all 40 characters"),
    hours: float = typer.Option(..., "--hours", help="How long it stands"),
    backup: str | None = typer.Option(None, "--backup", help="For restore: the backup's name"),
    apply: bool = typer.Option(False, "--apply", help="Give it. Without this, a preview"),
):
    """The owner's word for one revision. It previews first: what the revision changes in its own
    checks and in the database, or what a restore loses."""
    body = {"revision": revision, "covers": covers.value, "hours": hours, "preview": not apply}
    if backup:
        body["backup"] = backup
    data = _call(ctx, "post", "/api/v1/deploy-authorizations", json=body)
    if _json(ctx):
        print_json(data)
        return
    print_detail(
        {
            "covers": data["covers"],
            "revision": data["revision"],
            "lapses": data["lapses_at"],
            "backup": data["backup"] or "none",
            "what it changes": json.dumps(data["facts"], indent=2),
        }
    )
    if apply:
        print_success(f"authorized: {data['authorization_id']}")
    else:
        print_success("a preview: nothing is authorized. Give --apply to authorize it")


@app.command("procedure")
def procedure(ctx: typer.Context):
    """How to recover, from the service's own copy of the page."""
    text, _ = _call(ctx, "download", "/api/v1/deploys/procedure")
    print(text.decode())
