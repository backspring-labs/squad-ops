"""Campaign commands (SIP-0109 §13, #1799): the CLI over ``/api/v1/campaigns``.

Every control operation sends an idempotency key. Without ``--idempotency-key`` one is minted
and printed, so a retry after a dropped connection can resend the same key and replay, rather
than act twice.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

import typer
import yaml

from squadops.campaigns.models import ControlOperation, RefusalReason
from squadops.cli.client import CLIError
from squadops.cli.client import get_client as _get_client
from squadops.cli.commands.box import deploy_hold_line
from squadops.cli.forge_token import gh_token
from squadops.cli.output import print_detail, print_error, print_json, print_success, print_table
from squadops.cli.paging import limit_option, offset_option, say_when_full

app = typer.Typer(name="campaigns", help="Create, read and control campaigns (SIP-0109)")


def _fmt(ctx: typer.Context) -> tuple[str, bool]:
    obj = ctx.obj or {}
    return obj.get("format", "table"), obj.get("quiet", False)


def _call(ctx: typer.Context, method: str, path: str, *, long_wait: bool = False, **kwargs):
    """``long_wait``: the route does the product's own work before it answers, so the CLI waits
    the configured long timeout (``[api] long_timeout``, #2605), not the short one."""
    try:
        client = _get_client(ctx)
        if long_wait:
            kwargs["timeout"] = client.long_timeout
        data = getattr(client, method)(path, **kwargs)
        client.close()
    except CLIError as e:
        detail = e.detail if isinstance(e.detail, dict) else {}
        if detail.get("refusal") == RefusalReason.RESUME_NOT_DELEGATED:
            # SIP-0109 §24da: the operator's resume refused by the campaign's declaration, which the
            # 403's "authentication failed" would misname: the reason, and the row recording it.
            print_error(
                f"resume not delegated (recorded as {detail.get('entry_id')}): {detail.get('why')}"
            )
        else:
            print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
    return data


def _key(given: str | None) -> str:
    return given or f"cli-{uuid.uuid4().hex}"


def _show_result(ctx: typer.Context, data: dict, key: str) -> None:
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    entry, campaign = data["entry"], data["campaign"]
    verb = "replayed" if data.get("replayed") else "applied"
    print_success(
        f"{entry['operation']} {verb}: {campaign['campaign_id']} "
        f"{entry['prior_state']} → {entry['next_state']} (key {key})"
    )
    if data.get("cancelled_cycles"):
        print_success(f"cancelled cycles: {', '.join(data['cancelled_cycles'])}")
    if data.get("launched_cycles"):
        print_success(f"launched cycles: {', '.join(data['launched_cycles'])}")
    refused = data.get("refused_launch")
    if refused:
        # #2621: applied, and then its own launch refused: the campaign waits on the owner.
        print_error(
            f"launch refused, {campaign['campaign_id']} is {campaign['state']}: {refused['reason']}"
        )


def _show_reading(ctx: typer.Context, data: dict) -> None:
    """A definition its creation would take, as SquadOps reads it (SIP-0109 §24fj)."""
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    print_success("the creation would take this definition, read as below; nothing was stored")
    print_detail(
        {**data, "objective": json.dumps(data["objective"]), "policy": json.dumps(data["policy"])},
        quiet=quiet,
    )


@app.command("create")
def create_campaign(
    ctx: typer.Context,
    file: Path = typer.Option(
        ..., "--file", "-f", help="YAML or JSON: project_id, objective, policy"
    ),
    reason: str = typer.Option(..., "--reason", help="Why: recorded on the control log"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
    campaign_id: str | None = typer.Option(None, "--campaign-id"),
    validate_only: bool = typer.Option(
        False, "--validate-only", help="Run every check of the creation and store nothing"
    ),
):
    """Create a campaign, in draft. Every policy limit is required. The file's path and sha256
    are recorded on the creation row (#1954), so the campaign names the file that made it."""
    try:
        raw = file.read_bytes()
        spec = yaml.safe_load(raw)
    except (OSError, yaml.YAMLError) as e:
        print_error(f"cannot read {file}: {e}")
        raise typer.Exit(code=2) from e
    if not isinstance(spec, dict):
        print_error(f"{file} is not a definition: it holds no project_id, objective or policy")
        raise typer.Exit(code=2)
    key = _key(idempotency_key)
    body = {
        **spec,
        "reason": reason,
        "idempotency_key": key,
        "definition": {"path": str(file), "sha256": hashlib.sha256(raw).hexdigest()},
    }
    if campaign_id:
        body["campaign_id"] = campaign_id
    if validate_only:
        _show_reading(ctx, _call(ctx, "post", "/api/v1/campaigns/validate", json=body))
        return
    _show_result(ctx, _call(ctx, "post", "/api/v1/campaigns", json=body), key)


@app.command("list")
def list_campaigns(
    ctx: typer.Context,
    project_id: str = typer.Option(..., "--project", "-p"),
    limit: int = limit_option("Campaigns"),
    offset: int = offset_option("newest first"),
):
    """List a page of a project's campaigns, newest first."""
    params = {"project_id": project_id, "limit": limit, "offset": offset}
    data = _call(ctx, "get", "/api/v1/campaigns", params=params)
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    rows = [[c["campaign_id"], c["state"], c.get("outcome") or "", c["updated_at"]] for c in data]
    print_table(["Campaign ID", "State", "Outcome", "Updated"], rows, quiet=quiet)
    if not quiet:
        say_when_full(len(data), limit, offset)


@app.command("show")
def show_campaign(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """Show a campaign, and the definition file its creation row records (#1954)."""
    data = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}")
    log = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/control-log")
    created = next((e for e in log if e["operation"] == ControlOperation.CREATE), None)
    recorded = (created or {}).get("binding", {}).get("definition")
    data = {**data, "definition": recorded}
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
    else:
        print_detail(
            {
                **data,
                "objective": json.dumps(data["objective"]),
                "policy": json.dumps(data["policy"]),
                "proposal": _submitted(data),
                "definition": (
                    f"{recorded['path']} (sha256 {recorded['sha256']})"
                    if recorded
                    else "not recorded (created before #1954, or without a file)"
                ),
            },
            quiet=quiet,
        )


def _submitted(campaign: dict) -> str:
    """The proposal last submitted to the increment gate, with the ids an approval accepts by
    name (SIP-0109 §24ek, §24fm): what ``runs gate --accept-gap`` takes. A runtime built before
    §24fm answers without it, and that is said: it isn't read as a Campaign with no proposal."""
    if "proposal" not in campaign:
        return "not answered: this runtime was built before SIP-0109 §24fm"
    proposal = campaign["proposal"]
    if proposal is None:
        return "none submitted"
    binding = proposal["binding"]
    gaps = ", ".join(proposal["gaps"]) if proposal["gaps"] else "none"
    return (
        f"{binding['proposal_id']} v{binding['version']}, from run {proposal['run_id']} of "
        f"cycle {proposal['cycle_id']}; declares gaps: {gaps}"
    )


@app.command("log")
def control_log(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """The campaign's control log, refusals included."""
    data = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/control-log")
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    rows = _log_rows(data)
    print_table(["#", "At", "Operation", "Outcome", "State", "Actor", "Reason"], rows, quiet=quiet)


def _log_rows(entries: list[dict]) -> list[list]:
    """One table row per control-log entry; a refusal names its reason in the outcome cell."""
    return [
        [
            e["seq"],
            e["committed_at"],
            e["operation"],
            e["outcome"] + (f" ({e['refusal']})" if e.get("refusal") else ""),
            f"{e['prior_state']} → {e['next_state']}",
            f"{e['actor']} ({e['actor_role']})",
            e["reason"],
        ]
        for e in entries
    ]


def _control(
    ctx: typer.Context,
    operation: str,
    campaign_id: str,
    reason: str,
    idempotency_key: str | None,
    expected_state: str | None,
    action: str | None = None,
    *,
    long_wait: bool = False,
) -> None:
    key = _key(idempotency_key)
    body = {"reason": reason, "idempotency_key": key}
    if expected_state:
        body["expected_state"] = expected_state
    if action:
        body["action"] = action
    path = f"/api/v1/campaigns/{campaign_id}/{operation}"
    _show_result(ctx, _call(ctx, "post", path, json=body, long_wait=long_wait), key)


_REASON = typer.Option(..., "--reason", help="Why: recorded on the control log")
_KEY = typer.Option(None, "--idempotency-key", help="Resend a key to replay, not repeat")
_EXPECTED = typer.Option(None, "--expected-state", help="Refuse if the campaign has moved")


@app.command("digest")
def digest(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """Print the campaign's morning digest, from its latest evidence package (§14)."""
    data = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/package")
    fmt, _quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    typer.echo(data["digest"])


@app.command("ledger")
def ledger(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """The proposal ledger (§9.4): each version, its ruling, its outcome, its classification."""
    entries = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/ledger")
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(entries)
        return
    rows = [
        [
            f"{e['proposal_id']} v{e['version']}",
            (e.get("ruling") or {}).get("decision", "—"),
            str((e.get("outcome") or {}).get("row", "—")),
            # #2578 part 4: each cycle that carried the version, with the row that decided it.
            ", ".join(
                f"{c['kind']} {c['cycle_id']} ({c.get('row', '…')})" for c in e.get("cycles") or []
            )
            or "—",
            (e.get("classification") or {}).get("classification", "—"),
        ]
        for e in entries
    ]
    print_table(["Proposal", "Ruling", "Decided (row)", "Cycles", "Classified"], rows, quiet=quiet)


def _stopped(item: dict) -> str | None:
    """Why a pending item has no proposal, when a skill stopped the runs written for it
    (SIP-0109 §24fc): how many in a row, and what the last stopped on."""
    stops = item.get("stops") or 0
    if not stops:
        return None
    runs = "its last proposal run" if stops == 1 else f"its last {stops} proposal runs"
    said = item.get("stop_detail") or "the stop's line wasn't recorded"
    return f"a skill stopped {runs} ({item.get('stop_cycle_id')}): {said}"


@app.command("backlog")
def backlog(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """A goal-set Campaign's backlog (SIP-0115 §4): each item's status, derived from its control
    log at the revision it reads now, and the next item a proposal must name."""
    data = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/backlog")
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    following = data["next_item"] or ("none: the backlog is done" if data["done"] else "none")
    print_success(
        f"{data['campaign_id']} reads revision {data['revision']} ({data['reads']}); "
        f"next item: {following}"
    )
    rows = [
        [
            str(i["position"]) if i["position"] is not None else "—",
            i["item_id"],
            i["title"],
            i["label"],
            f"{i['proposal_id']} v{i['version']} (r{i['revision']})" if i["proposal_id"] else "—",
            i.get("reason") or _stopped(i) or "—",
        ]
        for i in data["items"]
    ]
    print_table(["#", "Item", "Title", "Status", "Last proposal", "Why"], rows, quiet=quiet)


@app.command("classify")
def classify(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    proposal_id: str = typer.Option(..., "--proposal"),
    version: int = typer.Option(..., "--version"),
    classification: str = typer.Option(
        ...,
        "--as",
        help="scope_too_large | criteria_not_checkable | conflicts_with_an_earlier_increment | "
        "ambiguous_manifest_delta | sound_proposal_built_badly",
    ),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
):
    """Classify what went wrong with a proposal version (the supervisor's reading, §9.4)."""
    key = _key(idempotency_key)
    body = {
        "proposal_id": proposal_id,
        "version": version,
        "classification": classification,
        "reason": reason,
        "idempotency_key": key,
    }
    _show_result(
        ctx, _call(ctx, "post", f"/api/v1/campaigns/{campaign_id}/classifications", json=body), key
    )


@app.command("escalations")
def escalations(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """The campaign's escalations (SIP-0109 §24bj, §24bw): each one's kind and state, what could
    not be established (a plan gate's failed conditions, a held cycle's unbound records), its
    questions, and its late answer."""
    entries = _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/escalations")
    fmt, quiet = _fmt(ctx)
    if fmt == "json":
        print_json(entries)
        return
    rows = [
        [
            e["escalation_id"],
            _kind(e),
            e["state"],
            e["run_id"],
            ", ".join(f["condition"] for f in e["failed"]),
            "; ".join(e["questions"]) or "—",
            "; ".join(f"{d}: {a}" for d, a in (e.get("answers") or {}).items()) or "—",
        ]
        for e in entries
    ]
    print_table(
        ["Escalation", "Kind", "State", "Run", "Failed", "Questions", "Late answer"],
        rows,
        quiet=quiet,
    )


def _kind(entry: dict) -> str:
    """``plan_review``, or ``binding_hold (store)`` with its cause class (§24bw)."""
    kind = entry.get("kind") or "plan_review"
    return f"{kind} ({entry['hold_class']})" if entry.get("hold_class") else kind


@app.command("answer")
def answer(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    escalation_id: str = typer.Argument(...),
    given: list[str] = typer.Option(
        ...,
        "--answer",
        help="DECISION_ID=ANSWER, once per decision answered (see `escalations` for the ids)",
    ),
    reason: str = _REASON,
    as_agent: bool = typer.Option(
        False,
        "--as-agent",
        help="Record this answer as an autonomous agent's, not a person's (#812). An agent using "
        "a human's credentials is invisible to the token, so declaring is the only way the record "
        "can be true.",
    ),
):
    """Answer an expired or cancelled escalation late (SIP-0109 §24bj, §24bm), one answer per
    decision, by its id. A record: it never reopens the campaign or resumes the parked cycle. A
    later tier campaign carries a compatible answer into its plan. The same answers again replay."""
    answers = {}
    for item in given:
        decision_id, sep, text = item.partition("=")
        if not sep or not decision_id.strip():
            print_error(f"--answer {item!r}: expected DECISION_ID=ANSWER")
            raise typer.Exit(code=2)
        answers[decision_id.strip()] = text.strip()
    data = _call(
        ctx,
        "post",
        f"/api/v1/campaigns/{campaign_id}/escalations/{escalation_id}/answer",
        json={
            "answers": answers,
            "reason": reason,
            **({"answered_by_kind": "agent"} if as_agent else {}),
        },
    )
    _show_result(ctx, data, f"escalation_answered:{escalation_id}")


@app.command("push-review")
def push_review(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Push with your own GitHub access (`gh auth token`), for this act only: required",
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Push a repository-backed Campaign's review request to the product (SIP-0109 §24ci (b)), at
    its close or when the owner asks: its campaign branch, as squadops/<campaign>. The first push
    opens the review request; one after a rebase is forced with a lease on the commit last pushed,
    and refused if someone else moved the branch. Nothing in the deploy holds a token for it, so
    your own is required, for this push only."""
    if not token_from_gh:
        print_error(
            "a campaign's review request is pushed with your own token, for this push only: "
            "pass --token-from-gh"
        )
        raise typer.Exit(code=2)
    key = _key(idempotency_key)
    body = {"idempotency_key": key, "token": gh_token()}
    data = _call(ctx, "post", f"/api/v1/campaigns/{campaign_id}/review-pushes", json=body)
    fmt, _quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    how = f"forced with a lease on {data['lease'][:12]}" if data["forced"] else "not forced"
    again = " (already pushed)" if data.get("replayed") else ""
    print_success(
        f"{data['branch']} at {data['commit'][:12]}, {how}: {data['review_url']}{again} (key {key})"
    )


@app.command("contribute")
def contribute(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Open it with your own GitHub access (`gh auth token`), for this act only: required",
    ),
):
    """Open a closed Campaign's contribution to the product (SIP-0109 §24dc). A close records what
    is due and opens nothing, so this is the act that does. Its criterion files are moved and run
    on the product's runner first. Once per Campaign: one already contributed is answered with its
    record, and a failed attempt's reason is on its `contribution_failed` row. Merging stays the
    owner's."""
    if not token_from_gh:
        print_error(
            "a campaign's contribution is opened with your own token, for this act only: "
            "pass --token-from-gh"
        )
        raise typer.Exit(code=2)
    body = {"token": gh_token()}
    data = _call(
        ctx, "post", f"/api/v1/campaigns/{campaign_id}/contributions", long_wait=True, json=body
    )
    fmt, _quiet = _fmt(ctx)
    if fmt == "json":
        print_json(data)
        return
    c = data["contribution"]
    where = c["review_url"] or f"{c['mode']}, nothing pushed"
    again = " (already contributed)" if data.get("replayed") else ""
    print_success(f"{campaign_id}: {c['commit'][:12]}, {c['state']}: {where}{again}")


@app.command("dismiss-contribution")
def dismiss_contribution(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    source_ref: str | None = typer.Option(
        None, "--source-ref", help="Where the decision came from: a conversation's or issue's link"
    ),
    idempotency_key: str | None = _KEY,
):
    """Declare a closed, unmerged contribution won't land (SIP-0109 §24dg): the owner's alone. It
    stops blocking `projects unintegrated`, and the record stays, with who and why. It can't be
    undone: re-opening isn't built."""
    key = _key(idempotency_key)
    body = {"reason": reason, "idempotency_key": key}
    if source_ref is not None:
        body["source_ref"] = source_ref
    path = f"/api/v1/campaigns/{campaign_id}/contribution-dismissal"
    _show_result(ctx, _call(ctx, "post", path, json=body), key)


@app.command("start")
def start(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
):
    """Start a draft campaign: its calibration cycle launches (the owner or the supervisor)."""
    # SIP-0113 §10l: a repository-backed campaign's start evaluates its calibration record's
    # commit (the product built, started and read) before it promotes and decides it.
    _control(ctx, "start", campaign_id, reason, idempotency_key, None, long_wait=True)


@app.command("pause")
def pause(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
    expected_state: str | None = _EXPECTED,
):
    """Pause a campaign (the supervisor's brake)."""
    _control(ctx, "pause", campaign_id, reason, idempotency_key, expected_state)


@app.command("delegate")
def delegate(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    source_ref: str | None = typer.Option(
        None, "--source-ref", help="Where the decision came from: a conversation's or issue's link"
    ),
    idempotency_key: str | None = _KEY,
    expected_state: str | None = _EXPECTED,
):
    """Grant the operator this Campaign's goal-set curation: its promotions, drops and splits (SIP-0115
    Q41). The owner's alone, for the Campaign's life, and needed once on every Campaign the operator
    should curate, whoever created it."""
    key = _key(idempotency_key)
    body = {"reason": reason, "idempotency_key": key}
    if source_ref is not None:
        body["source_ref"] = source_ref
    if expected_state:
        body["expected_state"] = expected_state
    path = f"/api/v1/campaigns/{campaign_id}/goal-delegation"
    _show_result(ctx, _call(ctx, "post", path, json=body), key)


@app.command("resume")
def resume(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
    expected_state: str | None = _EXPECTED,
    action: str | None = typer.Option(
        None,
        "--action",
        help=(
            "The action the owner names: required to resume an escalated campaign (propose, "
            "abandon_and_propose, repair, retry), except one escalated over a launch the box "
            "kept refusing, which resumes into launch_blocked; a paused one resumes into its "
            "held action"
        ),
    ),
):
    """Resume a paused or escalated campaign. An escalation, a limit's pause and the owner's own
    pause need the owner's word (§10, §24az); the supervisor resumes its own pause."""
    _control(ctx, "resume", campaign_id, reason, idempotency_key, expected_state, action)


@app.command("abort")
def abort(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
    expected_state: str | None = _EXPECTED,
):
    """Abort a campaign: terminal, and its running cycle is cancelled."""
    _control(ctx, "abort", campaign_id, reason, idempotency_key, expected_state)


# --- the box lease (SIP-0109 §9.3; #1802) ---------------------------------------------------------

lease_app = typer.Typer(
    name="lease", help="The box lease: the supervisor holds the Spark at a gate"
)
app.add_typer(lease_app)


def _show_lease(ctx: typer.Context, lease: dict | None) -> None:
    fmt, _quiet = _fmt(ctx)
    if fmt == "json":
        print_json(lease)
        return
    if lease is None:
        print_success("no lease recorded: the squad holds the box")
        return
    deploys = deploy_hold_line(lease)
    if deploys is not None:
        print_success(deploys)
        return
    if lease["expires_at"] is None:
        print_success(f"the squad holds the box, since {lease['acquired_at']}")
        return
    held = lease["supervisor_holds"] or lease.get("operator_holds")
    holds = "holds the box" if held else "does not hold the box"
    print_success(
        f"{lease['holder']} ({lease['held_by']}) {holds}; campaign {lease['campaign_id']}, "
        f"acquired {lease['acquired_at']}, expires {lease['expires_at']}"
    )


@lease_app.command("show")
def lease_show(ctx: typer.Context, campaign_id: str = typer.Argument(...)):
    """Who holds the box now (one lease, read through any campaign)."""
    _show_lease(ctx, _call(ctx, "get", f"/api/v1/campaigns/{campaign_id}/lease"))


@lease_app.command("acquire")
def lease_acquire(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    expires_in: int = typer.Option(
        ..., "--expires-in", help="Seconds to hold the box, at most the policy's lease_expiry_s"
    ),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
):
    """Take the box for this campaign's increment gate; while held, no cycle launches and no
    run starts. Refused outside the gate, while a run is in flight, or while another holds it."""
    key = _key(idempotency_key)
    data = _call(
        ctx,
        "post",
        f"/api/v1/campaigns/{campaign_id}/lease",
        json={"reason": reason, "idempotency_key": key, "expires_in_s": expires_in},
    )
    _show_lease(ctx, data["lease"])


@lease_app.command("release")
def lease_release(
    ctx: typer.Context,
    campaign_id: str = typer.Argument(...),
    reason: str = _REASON,
    idempotency_key: str | None = _KEY,
):
    """Give the box back to the squad, the operator's models unloaded."""
    key = _key(idempotency_key)
    data = _call(
        ctx,
        "post",
        f"/api/v1/campaigns/{campaign_id}/lease/release",
        json={"reason": reason, "idempotency_key": key},
    )
    _show_lease(ctx, data["lease"])
