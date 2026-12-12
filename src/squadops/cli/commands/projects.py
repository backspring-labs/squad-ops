"""
Project commands (SIP-0065 §6.3).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import typer
import yaml

from squadops.cli import exit_codes
from squadops.cli.client import CLIError
from squadops.cli.client import get_client as _get_client
from squadops.cli.forge_token import gh_token as _gh_token
from squadops.cli.output import print_detail, print_error, print_json, print_success, print_table
from squadops.projects.derived_profile import parse_profile
from squadops.projects.models import ProjectLifecycleStatus

app = typer.Typer(name="projects", help="Manage projects")


@app.command("list")
def list_projects(ctx: typer.Context):
    """List all projects."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    quiet = ctx.obj.get("quiet", False) if ctx.obj else False

    try:
        client = _get_client(ctx)
        data = client.get("/api/v1/projects")
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        rows = [[p["project_id"], p["name"], p.get("description", "")] for p in data]
        print_table(["Project ID", "Name", "Description"], rows, quiet=quiet)


@app.command("ls", hidden=True)
def list_projects_alias(ctx: typer.Context):
    """Alias for list."""
    list_projects(ctx)


@app.command("show")
def show_project(ctx: typer.Context, project_id: str = typer.Argument(...)):
    """Show project details."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    quiet = ctx.obj.get("quiet", False) if ctx.obj else False

    profile: dict | None = None
    try:
        client = _get_client(ctx)
        data = client.get(f"/api/v1/projects/{project_id}")
        if data.get("source") and fmt != "json":
            profile = _derived_profile(client, project_id)
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
        return
    print_detail(data, quiet=quiet)
    if data.get("source"):
        _print_gaps(project_id, profile, quiet=quiet)


@app.command("update")
def update_project(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    expected_version: int = typer.Option(
        ..., "--expected-version", help="The record version you read (squadops projects show)"
    ),
    name: str | None = typer.Option(None, "--name"),
    description: str | None = typer.Option(None, "--description"),
    tags: list[str] | None = typer.Option(None, "--tag", help="Repeat for each; replaces all"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Change a Project's name, description or tags at the version you read (SIP-0112 E.4.5)."""
    fields: dict = {"expected_version": expected_version}
    for key, value in (("name", name), ("description", description), ("tags", tags)):
        if value is not None:
            fields[key] = value
    if len(fields) == 1:
        print_error("name at least one of --name, --description and --tag")
        raise typer.Exit(code=exit_codes.VALIDATION_ERROR)
    _lifecycle_act(ctx, project_id, "", idempotency_key, fields, method="put")


@app.command("archive")
def archive_project(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    expected_version: int = typer.Option(
        ..., "--expected-version", help="The record version you read (squadops projects show)"
    ),
    reason: str = typer.Option(..., "--reason"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Archive a READY Project (SIP-0112 E.4.5): no new Cycle or Campaign starts on it, and
    nothing of it is erased. Refused while work is under way on it."""
    _lifecycle_act(ctx, project_id, "archive", idempotency_key,
                   {"expected_version": expected_version, "reason": reason})  # fmt: skip


@app.command("restore")
def restore_project(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    expected_version: int = typer.Option(..., "--expected-version"),
    token_from_gh: bool = typer.Option(False, "--token-from-gh"),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Restore an archived Project to READY through validation of its source (SIP-0112 FR-16)."""
    body: dict = {"expected_version": expected_version}
    if token_from_gh:
        body["token"] = _gh_token()
    _lifecycle_act(ctx, project_id, "restore", idempotency_key, body)


def _lifecycle_act(
    ctx: typer.Context,
    project_id: str,
    act: str,
    idempotency_key: str | None,
    fields: dict,
    *,
    method: str = "post",
) -> None:
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    path = f"/api/v1/projects/{project_id}" + (f"/{act}" if act else "")
    try:
        client = _get_client(ctx)
        data = getattr(client, method)(path, json={"idempotency_key": key, **fields})
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    project = data["project"]
    print_success(
        f"{project['project_id']} {project['lifecycle_status']} at record version "
        f"{project['record_version']} (key {data['idempotency_key']})"
    )


@app.command("history")
def project_history(ctx: typer.Context, project_id: str = typer.Argument(...)):
    """Show every change a Project's record took, oldest first (SIP-0112 E.4.5)."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    quiet = ctx.obj.get("quiet", False) if ctx.obj else False
    try:
        client = _get_client(ctx)
        data = client.get(f"/api/v1/projects/{project_id}/history")
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
        return
    rows = [
        [str(e["record_version"]), e["operation"], e["actor"], e["recorded_at"]]
        for e in data["events"]
    ]
    print_table(
        ["Version", "Operation", "Actor", "Recorded at"],
        rows,
        quiet=quiet,
        title=f"{project_id} at record version {data['record_version']}",
    )


@app.command("cat", hidden=True)
def show_project_alias(ctx: typer.Context, project_id: str = typer.Argument(...)):
    """Alias for show."""
    show_project(ctx, project_id)


@app.command("import")
def import_project(
    ctx: typer.Context,
    repo: str = typer.Option(..., "--repo", help="The product's authoritative repository"),
    name: str = typer.Option(..., "--name", help="The Project's name"),
    base_ref: str = typer.Option(
        ..., "--base-ref", help="The ref development starts from, e.g. refs/heads/main"
    ),
    contribution_mode: str = typer.Option(
        ...,
        "--contribution-mode",
        help="How changes reach the product: review_request | patch_export | direct_push",
    ),
    owner: str = typer.Option(..., "--owner", help="The product's owner or maintainer"),
    delegate: list[str] = typer.Option(
        [],
        "--delegate",
        help="An action the owner delegates (repeatable): engineering_decisions | "
        "candidate_acceptance | contribution | integration",
    ),
    project_id: str | None = typer.Option(None, "--id", help="Default: prj- and the name"),
    description: str = typer.Option("", "--description"),
    repository_root: str = typer.Option(".", "--repository-root"),
    acceptance_policy: str | None = typer.Option(None, "--acceptance-policy"),
    idempotency_key: str | None = typer.Option(
        None, "--idempotency-key", help="Resend the printed key to retry safely"
    ),
):
    """Register an existing product (SIP-0112 E.4.1). It stays REGISTERING until its source is
    proven reachable. Without --idempotency-key one is minted and printed, so a retry after a
    dropped connection replays rather than registering twice."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {
        "idempotency_key": key,
        "name": name,
        "description": description,
        "origin": {"mode": "import"},
        "source": {
            "repo_uri": repo,
            "base_ref": base_ref,
            "contribution_mode": contribution_mode,
            "repository_root": repository_root,
        },
        "ownership": {
            "owner": owner,
            "delegated_actions": delegate,
            "acceptance_policy_ref": acceptance_policy,
        },
    }
    if project_id:
        body["project_id"] = project_id
    try:
        client = _get_client(ctx)
        data = client.post("/api/v1/projects", json=body)
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
        return
    project = data["project"]
    verb = "replayed" if data["replayed"] else "registered"
    print_success(
        f"{verb}: {project['project_id']} {project['lifecycle_status']} "
        f"(record version {project['record_version']}, key {data['idempotency_key']})"
    )


@app.command("validate")
def validate_project(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Reach a private repository with your own GitHub access (`gh auth token`), once",
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Reach a registered product's source (SIP-0112 E.4.2): READY at its base ref's commit, or
    FAILED_REGISTRATION with the reason. Run it again to retry a failed registration."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"idempotency_key": key}
    if token_from_gh:
        body["token"] = _gh_token()
    try:
        client = _get_client(ctx)
        data = client.post(f"/api/v1/projects/{project_id}/validate", json=body)
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
        return
    project = data["project"]
    status = project["lifecycle_status"]
    found = (
        project["development_baseline_commit"]
        if status == ProjectLifecycleStatus.READY
        else project["validation_diagnostic"]
    )
    print_success(f"{project['project_id']} {status}: {found} (key {data['idempotency_key']})")
    if status != ProjectLifecycleStatus.READY:
        raise typer.Exit(code=1)


@app.command("configure")
def configure_project(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    file: Path = typer.Option(
        ..., "--file", "-f", help="YAML or JSON with `technical` (commands, start) and `quality`"
    ),
    expected_revision: int | None = typer.Option(
        None, "--expected-revision", help="Default: the Project's current revision"
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Record a Project's next Development Configuration revision (SIP-0112 E.4.2): its native
    checks and its start declaration, validated, with the repository's instruction sources."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    try:
        spec = yaml.safe_load(file.read_text())
    except (OSError, yaml.YAMLError) as e:
        print_error(f"cannot read {file}: {e}")
        raise typer.Exit(code=2) from e
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    try:
        client = _get_client(ctx)
        if expected_revision is None:
            current = client.get(f"/api/v1/projects/{project_id}")
            expected_revision = current.get("development_configuration_revision") or 0
        data = client.post(
            f"/api/v1/projects/{project_id}/development-configurations",
            json={
                "idempotency_key": key,
                "expected_revision": expected_revision,
                **{k: spec[k] for k in ("technical", "quality") if k in (spec or {})},
            },
        )
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
        return
    configuration = data["configuration"]
    sources = configuration["document"]["configuration"]["instruction_sources"]
    verb = "replayed" if data["replayed"] else "recorded"
    print_success(
        f"{verb}: {project_id} Development Configuration revision {configuration['revision']} "
        f"({len(sources)} instruction source(s) found; key {data['idempotency_key']})"
    )


@app.command("configuration")
def show_configuration(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    revision: int | None = typer.Option(None, "--revision", help="Default: the current one"),
):
    """Show a Project's Development Configuration, as stored."""
    path = (
        f"/api/v1/projects/{project_id}/development-configurations/{revision}"
        if revision is not None
        else f"/api/v1/projects/{project_id}/development-configuration"
    )
    try:
        client = _get_client(ctx)
        data = client.get(path)
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    if fmt == "json":
        print_json(data)
    else:
        typer.echo(yaml.safe_dump(data["document"], sort_keys=False))


@app.command("baseline")
def baseline(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    capture: bool = typer.Option(
        False, "--capture", help="Run the product's checks now, rather than show the latest"
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """A Project's inherited baseline (SIP-0112 FR-20): each of its own checks on the pinned,
    unmodified source, PASS, FAIL or UNVERIFIED with the reason."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    try:
        client = _get_client(ctx)
        data = (
            # #2605: a capture runs the product's install and every check before it answers.
            client.post(
                f"/api/v1/projects/{project_id}/baselines",
                json={"idempotency_key": key},
                timeout=client.long_timeout,
            )
            if capture
            else client.get(f"/api/v1/projects/{project_id}/baseline")
        )
        client.close()
    except CLIError as e:
        named = not capture or key in str(e)
        print_error(str(e) if named else f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    document = data["document"]
    rows = [
        [c["id"], c["result"], c.get("attribution", ""), c.get("reason", "")]
        for c in document["checks"]
    ]
    print_table(["Check", "Result", "Attribution", "Reason"], rows, quiet=False)
    print_success(
        f"{project_id} at {document['commit'][:12]}, configuration revision "
        f"{document['development_configuration_revision']}"
    )
    _print_gaps(project_id, data.get("derived_profile"))


def _derived_profile(client, project_id: str) -> dict | None:
    """The Project's derived profile (SIP-0112 H.4, contract 8), or ``None`` when its latest
    baseline has none."""
    try:
        return client.get(f"/api/v1/projects/{project_id}/profile")["document"]
    except CLIError as e:
        if e.exit_code != exit_codes.NOT_FOUND:
            raise
        return None


def _print_gaps(project_id: str, document: dict | None, *, quiet: bool = False) -> None:
    """Each gap the derived profile names (H.6): its kind, what it stops, and where."""
    if document is None:
        typer.echo(
            f"{project_id} has no derived profile: its latest baseline was captured before "
            f"profiles were derived, or none is. Capture it (squadops projects baseline "
            f"{project_id} --capture)."
        )
        return
    profile = parse_profile(document)
    if not profile.gaps:
        print_success(f"{project_id}'s derived profile names no gap")
        return
    rows = [
        [g.id, g.kind, g.stops, g.subject or "", ", ".join(g.paths), g.reason] for g in profile.gaps
    ]
    print_table(
        ["Gap", "Kind", "Stops", "Subject", "Paths", "Why"], rows, quiet=quiet, title="Gaps"
    )


@app.command("contribute")
def contribute(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Option(..., "--cycle", help="The cycle whose run is contributed"),
    run_id: str = typer.Option(..., "--run", help="The run whose verified change is contributed"),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Contribute with your own GitHub access (`gh auth token`), for this act only",
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Contribute a run's verified change through the Project's own process (SIP-0112 FR-06):
    for review_request, push its branch and open the pull request; for patch_export, record
    the run's patch as the contribution. Recorded pending until the product takes it."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"cycle_id": cycle_id, "run_id": run_id, "idempotency_key": key}
    if token_from_gh:
        body["token"] = _gh_token()
    try:
        client = _get_client(ctx)
        data = client.post(f"/api/v1/projects/{project_id}/contributions", json=body)
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    contribution = data["contribution"]
    print_detail(contribution)
    where = contribution["review_url"] or "the run's source_change.patch"
    again = " (already contributed)" if data.get("replayed") else ""
    print_success(f"{contribution['mode']} {contribution['commit'][:12]}: {where}{again}")


@app.command("unintegrated")
def unintegrated(ctx: typer.Context, project_id: str = typer.Argument(...)):
    """List the increments the Project's Campaigns accepted that its integrated commit doesn't
    carry yet (SIP-0109 §24dc), and where each stands: not contributed, contribution pending, or
    merged and not synced. Nothing listed means every accepted increment is integrated."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    try:
        client = _get_client(ctx)
        data = client.get(f"/api/v1/projects/{project_id}/unintegrated-increments")
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    if not data:
        print_success(f"{project_id}: every accepted increment is in its integrated commit")
        return
    rows = [
        [i["campaign_id"], i["cycle_id"], i["title"] or "—", i["standing"], i["review_url"] or "—"]
        for i in data
    ]
    print_table(["Campaign", "Cycle", "Title", "Standing", "Review request"], rows)


@app.command("check-integration")
def check_integration(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Read review requests' state with your own GitHub access (`gh auth token`), once",
    ),
):
    """The check a Campaign's draft makes (SIP-0112 H.30): sync where a contribution is pending,
    re-validate where one merged, then list what still isn't in, and what each row waits on.
    Nothing listed means the draft may proceed. The forge is only read."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    body = {"token": _gh_token()} if token_from_gh else {}
    try:
        client = _get_client(ctx)
        data = client.post(f"/api/v1/projects/{project_id}/integration-check", json=body)
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    for step in ("merge_state_unread", "validation_failed"):
        if data[step]:
            print_error(f"{step}: {data[step]['reason']}: {data[step]['message']}")
    if data["revalidated_at"]:
        print_success(f"{project_id} re-validated at {data['revalidated_at'][:12]}")
    if data["next_step"]:
        print_success(f"next: {data['next_step']}")
    if data["clear"]:
        print_success(f"{project_id}: every accepted increment is in its integrated commit")
        return
    rows = [
        [i["campaign_id"], i["cycle_id"], i["waits_on"], i["clears_when"]]
        for i in data["remaining"]
    ]
    print_table(["Campaign", "Cycle", "Waits on", "Clears when"], rows)


@app.command("initialize")
def initialize(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    manifest: Path = typer.Option(
        ...,
        "--manifest",
        exists=True,
        dir_okay=False,
        help="The approved interface manifest (YAML) the blueprint's layout is rendered from",
    ),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Push with your own GitHub access (`gh auth token`), for this act only",
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Make a greenfield Project's first commit (SIP-0112 E.4.6): its blueprint's layout, rendered
    from the approved interface manifest, pushed to the empty branch you made for it, never
    forced. Then validate it as any registered product."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    body = {"manifest": manifest.read_text(), "idempotency_key": key}
    if token_from_gh:
        body["token"] = _gh_token()
    try:
        client = _get_client(ctx)
        data = client.post(f"/api/v1/projects/{project_id}/initializations", json=body)
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    initialization = data["initialization"]
    print_detail({k: v for k, v in initialization.items() if k != "files"})
    again = " (already initialized)" if data.get("replayed") else ""
    print_success(
        f"{initialization['branch']} at {initialization['commit'][:12]}: "
        f"{len(initialization['files'])} files of the {initialization['stack']} blueprint{again}. "
        f"Next: squadops projects validate {project_id}"
    )


@app.command("sync")
def sync(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    token_from_gh: bool = typer.Option(
        False,
        "--token-from-gh",
        help="Read review requests' state with your own GitHub access (`gh auth token`)",
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key"),
):
    """Read a Project's upstream against its approved development baseline (SIP-0112 FR-21):
    what changed, by the evidence it invalidates, and where each pending contribution stands.
    Moves nothing: `projects validate` advances the baseline, then configure and baseline."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    key = idempotency_key or f"cli-{uuid.uuid4().hex}"
    try:
        client = _get_client(ctx)
        body = {"idempotency_key": key, **({"token": _gh_token()} if token_from_gh else {})}
        data = client.post(f"/api/v1/projects/{project_id}/syncs", json=body)
        client.close()
    except CLIError as e:
        print_error(f"{e} (idempotency key {key})")
        raise typer.Exit(code=e.exit_code) from e
    if fmt == "json":
        print_json(data)
        return
    document = data["document"]
    drift = document.get("drift")
    if drift is None:
        print_success(f"{project_id} upstream is its baseline, {document['baseline_commit'][:12]}")
    else:
        rows = [[c, len(paths), ", ".join(paths[:4])] for c, paths in drift["changed"].items()]
        # #2606: what SquadOps's own integrated contributions account for, apart (v1 has none)
        rows += [
            [f"{c}, by {i['cycle_id']}", len(paths), ", ".join(paths[:4])]
            for i in drift.get("integrated", [])
            for c, paths in i["changed"].items()
        ]
        print_table(["Changed", "Paths", "First paths"], rows, quiet=False)
        relevant = ", ".join(drift["relevant"]) or "none beyond source"
        print_success(
            f"{project_id} upstream {document['upstream_commit'][:12]} is past its baseline "
            f"{document['baseline_commit'][:12]}; evidence to revalidate: {relevant}"
        )
    for c in document["contributions"]:
        where = c["integrated_commit"] or c["review_url"] or ""
        print_success(f"contribution {c['cycle_id']}/{c['run_id']}: {c['state']} {where}")
