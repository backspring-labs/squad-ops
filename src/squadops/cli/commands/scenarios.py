"""``squadops scenarios``: Outcome Evaluation's held-out suites (SIP-0113 §4.1; the 2.4 plan's D2).

The supervisor drafts a suite from a file (``draft``); the owner reads its full content
(``review``) and approves it (``approve``). A suite is content-addressed, so approving a digest
approves exactly the content reviewed under it. ``list`` and ``show`` give goals and surfaces only,
never steps or checks.

A suite's file is held out: it never lives in a repository the squad's images or prompts are built
from, so ``draft`` refuses one inside a Git working tree. Before a draft, the supervisor checks the
file for values already public (``scripts/dev/heldout_public_check.py``, SIP-0113 §10w): one the
repository or the vault already holds can't tell a leak apart.
"""

from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path

import typer
import yaml

from squadops.capabilities.operation_supply import catalog_scenario_operation
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.cli.client import CLIError
from squadops.cli.client import get_client as _get_client
from squadops.cli.output import print_error, print_json, print_success, print_table
from squadops.cycles.skillset_replay import supplied_vocabulary
from squadops.remote_execution.scenario import ScenarioRefused, frozen_scenario
from squadops.scenarios.play_sets import PlaySet, PlaySetRefused, play_set_of

app = typer.Typer(
    name="scenarios", help="Outcome Evaluation's held-out suites: draft, review, approve"
)

plays_app = typer.Typer(
    name="plays",
    help="Held-out play sets: check, register, approve, evaluate, rule on the exercise",
)
app.add_typer(plays_app, name="plays")

_BASE = "/api/v1/scenario-suites"
_PLAY_SETS = "/api/v1/scenario-play-sets"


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
    return bool(ctx.obj and ctx.obj.get("format") == "json")


def _working_tree(path: Path) -> Path | None:
    """The Git working tree holding ``path``, if any."""
    for parent in (path.resolve().parent, *path.resolve().parents):
        if (parent / ".git").exists():
            return parent
    return None


def _outside_every_repository(out: Path) -> None:
    """Refuse to write what a held-out scenario asked or saw where it can be committed, or reach
    the line's public Release with a checkout's ``var/``."""
    tree = _working_tree(out / "evidence")
    if tree is not None:
        print_error(
            f"{out} is inside the Git working tree {tree}: evidence shows held-out values, so it "
            "is written outside every repository"
        )
        raise typer.Exit(code=2)


def _held_out_file(path: Path) -> dict:
    tree = _working_tree(path)
    if tree is not None:
        print_error(
            f"{path} is inside the Git working tree {tree}: a held-out suite lives outside every "
            "repository, so it can't be committed into what the squad is built from"
        )
        raise typer.Exit(code=2)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        print_error(f"{path}: {e}")
        raise typer.Exit(code=2) from e
    if not isinstance(data, dict):
        print_error(f"{path}: expected a mapping")
        raise typer.Exit(code=2)
    return data


def _play_set(project: str, files: list[Path]) -> PlaySet:
    """The set of the scenarios in ``files``, computed here: the scenarios are never sent."""
    try:
        return play_set_of(project, [_held_out_file(path) for path in files])
    except PlaySetRefused as e:
        print_error(str(e))
        raise typer.Exit(code=2) from e


def _summary_rows(suite: dict) -> list[list[str]]:
    return [
        [
            s["scenario_id"],
            s["version"][:12],
            s["goal"],
            ", ".join(
                f"{x['kind']} {x.get('method') or ''} {x['path']}".replace("  ", " ")
                for x in s["surfaces"]
            ),
        ]
        for s in suite.get("scenarios", [])
    ]


@app.command("draft")
def draft(
    ctx: typer.Context,
    file: Path = typer.Option(..., "--file", "-f", help="The suite: a name and its scenarios"),
):
    """Draft a suite (the supervisor's, D2). The same content again replays its draft."""
    suite = _held_out_file(file)
    data = _call(ctx, "post", _BASE, json=suite)
    if _json(ctx):
        print_json(data)
        return
    print_success(
        f"drafted {data['name']}: {data['digest']} ({data['state']}, {len(data['scenarios'])} scenarios)"
    )


@app.command("list")
def list_suites(ctx: typer.Context):
    """Every suite, with its state: goals and surfaces only."""
    data = _call(ctx, "get", _BASE)
    if _json(ctx):
        print_json(data)
        return
    rows = [
        [
            d["digest"][:16],
            d["name"],
            d["state"],
            str(len(d["scenarios"])),
            d["drafted_by"],
            d.get("approved_by") or "",
        ]
        for d in data
    ]
    print_table(["Digest", "Name", "State", "Scenarios", "Drafted by", "Approved by"], rows)


@app.command("show")
def show(ctx: typer.Context, digest: str = typer.Argument(...)):
    """One suite's goals and surfaces, never its steps or checks."""
    data = _call(ctx, "get", f"{_BASE}/{digest}")
    if _json(ctx):
        print_json(data)
        return
    print_success(f"{data['name']}: {data['digest']} ({data['state']})")
    print_table(["Scenario", "Version", "Goal", "Surfaces"], _summary_rows(data))


@app.command("review")
def review(ctx: typer.Context, digest: str = typer.Argument(...)):
    """The suite's full content, held-out steps included: the owner's review before approving, and
    the reviewing role's (``scenarios:review``)."""
    data = _call(ctx, "get", f"{_BASE}/{digest}/content")
    if _json(ctx):
        print_json(data)
        return
    typer.echo(f"# {data['digest']} ({data['state']})")
    typer.echo(yaml.safe_dump(data["content"], sort_keys=False, allow_unicode=True))


@app.command("approve")
def approve(ctx: typer.Context, digest: str = typer.Argument(...)):
    """Approve the suite with this digest (the owner's, D2): exactly the content ``review`` shows."""
    data = _call(ctx, "post", f"{_BASE}/{digest}/approval")
    if _json(ctx):
        print_json(data)
        return
    print_success(f"approved {data['name']}: {data['digest']} by {data['approved_by']}")


#: SIP-0113 §10p ruling 8 (#2564): an evaluation's page evidence.
_EVALUATIONS = "/api/v1/scenario-evaluations"


@app.command("evidence")
def evidence(
    ctx: typer.Context,
    evaluation_id: str = typer.Argument(...),
    out: Path = typer.Option(..., "--out", help="A directory outside every repository"),
):
    """An evaluation's page evidence (``scenarios:review``), written under ``--out``: a directory
    per scenario, with its screenshot and its details. Refused inside a Git working
    tree: a screenshot shows the scenario's held-out values, and evidence written into a checkout's
    ``var/`` would reach the line's public Release with its records."""
    _outside_every_repository(out)
    data = _call(ctx, "get", f"{_EVALUATIONS}/{evaluation_id}/evidence")
    written = []
    for item in data:
        where = out / item["scenario_id"]
        where.mkdir(parents=True, exist_ok=True)
        stem = where / f"step-{item['step']}"
        if item.get("png_b64"):
            try:
                stem.with_suffix(".png").write_bytes(
                    base64.b64decode(item["png_b64"], validate=True)
                )
            except (binascii.Error, ValueError):
                print_error(f"{item['scenario_id']}: its screenshot isn't base64; not written")
        details = {k: v for k, v in item.items() if k != "png_b64"}
        stem.with_suffix(".json").write_text(json.dumps(details, indent=2), encoding="utf-8")
        written.append(str(stem))
    if _json(ctx):
        print_json({"evaluation_id": evaluation_id, "written": written})
        return
    print_success(f"{len(data)} scenarios' evidence written under {out}")


@app.command("purge-evidence")
def purge_evidence(
    ctx: typer.Context,
    before: str = typer.Option(..., "--before", help="ISO time: the line's cut, e.g. the tag's"),
):
    """Cut step 8 (§10p ruling 8): delete the page evidence of every evaluation made before
    ``--before``, and print the count for ``worktree_hygiene.py --evidence-purged``."""
    data = _call(ctx, "post", f"{_EVALUATIONS}/evidence/purge", json={"before": before})
    if _json(ctx):
        print_json(data)
        return
    print_success(f"purged {data['purged']} scenarios' evidence from before {data['before']}")


_PROJECT = typer.Option(..., "--project", help="The registered Project the scenarios are for")
_FILES = typer.Option(..., "--file", "-f", help="A scenario's file; once for each in the set")


@plays_app.command("register")
def register_plays(ctx: typer.Context, project: str = _PROJECT, files: list[Path] = _FILES):
    """Register a held-out play set (``scenarios:review``): each scenario's id and digest are sent,
    and never the scenario."""
    asked = _play_set(project, files)
    body = {"project_id": project, "scenarios": dict(asked.scenarios)}
    data = _call(ctx, "post", _PLAY_SETS, json=body)
    if _json(ctx):
        print_json(data)
        return
    print_success(f"registered {data['digest']}: {len(data['scenarios'])} scenarios of {project}")


@plays_app.command("approve")
def approve_plays(
    ctx: typer.Context,
    project: str = _PROJECT,
    files: list[Path] = _FILES,
    campaign: str = typer.Option(..., "--campaign", help="The one Campaign it is approved for"),
    exercise: str = typer.Option(..., "--exercise", help="The exercise it is approved for"),
):
    """Approve a registered set for one Campaign (the owner's). The digest approved is computed from
    the files given here, so what is approved is what the owner read."""
    asked = _play_set(project, files)
    body = {"campaign_id": campaign, "exercise": exercise}
    data = _call(ctx, "post", f"{_PLAY_SETS}/{asked.digest}/approvals", json=body)
    if _json(ctx):
        print_json(data)
        return
    print_success(
        f"approved {asked.digest} for {campaign} ({data['exercise']}): "
        f"{data['plays_per_increment']} play of each scenario for each accepted increment, "
        f"{data['repeats']} repeat, {data['machine_plays']} plays the machine failed. No "
        f"standalone evaluation of {project} is accepted until you have ruled on the exercise"
    )


@plays_app.command("list")
def list_plays(
    ctx: typer.Context, project: str | None = typer.Option(None, "--project", help="One Project's")
):
    """Every registered set, with what each is approved for. ``scenarios:review``."""
    params = {"project_id": project} if project else None
    data = _call(ctx, "get", _PLAY_SETS, params=params)
    if _json(ctx):
        print_json(data)
        return
    rows = [
        [
            d["digest"][:16],
            d["project_id"],
            str(len(d["scenarios"])),
            d["registered_by"],
            "; ".join(
                f"{a['campaign_id']}: {'protected' if a['protected'] else 'ruled'}"
                for a in d["approvals"]
            ),
        ]
        for d in data
    ]
    print_table(["Digest", "Project", "Scenarios", "Registered by", "Approved for"], rows)


@plays_app.command("ruled")
def ruled_plays(
    ctx: typer.Context,
    digest: str = typer.Argument(...),
    campaign: str = typer.Option(..., "--campaign", help="The ended Campaign of the exercise"),
):
    """Say that you have ruled on the exercise (the owner's), which ends the set's protection."""
    data = _call(ctx, "post", f"{_PLAY_SETS}/{digest}/approvals/{campaign}/ruling")
    if _json(ctx):
        print_json(data)
        return
    print_success(f"{digest} is no longer protected: {campaign} ruled on by {data['ruled_by']}")


@plays_app.command("check")
def check_plays(files: list[Path] = _FILES):
    """Whether this version's provider can read each scenario, and why not. It is read here, and
    nothing is sent: a reader's refusal quotes the scenario."""
    catalog = packaged_skillsets()
    operation = catalog_scenario_operation(catalog)
    vocabulary = supplied_vocabulary(catalog, operation.skillset, operation.contract)
    unread = False
    for path in files:
        try:
            frozen_scenario(_held_out_file(path), vocabulary)
        except ScenarioRefused as e:
            unread = True
            print_error(f"{path}: " + "; ".join(e.defects))
        else:
            print_success(f"{path}: {vocabulary.reader} reads it")
    if unread:
        raise typer.Exit(code=1)


@plays_app.command("evaluate")
def evaluate_plays(
    ctx: typer.Context,
    project: str = _PROJECT,
    files: list[Path] = _FILES,
    campaign: str | None = typer.Option(None, "--campaign", help="The set's exercise's Campaign"),
    increment: str | None = typer.Option(None, "--increment", help="Its accepted increment"),
    commit: str | None = typer.Option(
        None,
        "--commit",
        help="In place of both: a whole commit id, for a trial, which never counts",
    ),
    retry_of: str | None = typer.Option(None, "--retry-of", help="The owner's one repeat, of this"),
    reason: str = typer.Option("", "--reason", help="Why it is repeated"),
):
    """Ask for the plays of a registered set (``scenarios:review``). The scenarios are sent for the
    worker to play, and the runtime doesn't keep them."""
    asked = _play_set(project, files)
    body = {
        "project_id": project,
        "set_digest": asked.digest,
        "scenarios": [_held_out_file(path) for path in files],
        "campaign_id": campaign,
        "increment_id": increment,
        "commit": commit,
        "retry_of": retry_of,
        "reason": reason,
    }
    data = _call(ctx, "post", _EVALUATIONS, json=body)
    if _json(ctx):
        print_json(data)
        return
    print_success(
        f"{data['evaluation_id']}: {len(data['scenarios'])} plays asked for at "
        f"{data['commit'][:12]} ({data['kind']}). `squadops scenarios plays evaluation "
        f"{data['evaluation_id']}` reads how they stand"
    )


@plays_app.command("evaluation")
def show_evaluation(ctx: typer.Context, evaluation_id: str = typer.Argument(...)):
    """How a held-out evaluation stands: each scenario's id and outcome, with no step or value."""
    data = _call(ctx, "get", f"{_EVALUATIONS}/{evaluation_id}")
    if _json(ctx):
        print_json(data)
        return
    counts = "counts for its exercise" if data["counts"] else "never counts for an exercise"
    print_success(f"{evaluation_id} at {data['commit'][:12]}: {data['state']}, {counts}")
    if data["withheld"]:
        print_success("its outcomes are the owner's alone until the Campaign has ended")
    rows = [
        [
            s["scenario_id"],
            s["not_run"] or s["state"],
            s["outcome"] or "",
            s["reads_as"] or "",
            f"{s['plays']} + {s['repeats']} repeat, {s['machine_plays']} the machine failed",
        ]
        for s in data["scenarios"]
    ]
    print_table(["Scenario", "State", "This play", "Reads as", "Plays so far"], rows)


@plays_app.command("evidence")
def plays_evidence(
    ctx: typer.Context,
    evaluation_id: str = typer.Argument(...),
    out: Path = typer.Option(..., "--out", help="A directory outside every repository"),
):
    """What each play of an evaluation recorded and ran on (``scenarios:review``), a file for each
    scenario under ``--out``. Held out, as the scenarios are."""
    _outside_every_repository(out)
    data = _call(ctx, "get", f"{_EVALUATIONS}/{evaluation_id}/plays")
    if data["withheld"]:
        print_error("withheld: only the owner reads it until the Campaign has ended")
        raise typer.Exit(code=1)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for scenario_id, play in sorted(data["plays"].items()):
        path = out / f"{scenario_id}.json"
        path.write_text(json.dumps(play, indent=2, ensure_ascii=False), encoding="utf-8")
        written.append(str(path))
    if _json(ctx):
        print_json({"evaluation_id": evaluation_id, "written": written})
        return
    print_success(f"what {len(written)} plays recorded is under {out}")
