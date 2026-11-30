"""
Run commands (SIP-0065 §6.3).
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import typer
import yaml

from squadops.campaigns.gate import INCREMENT_RULING_GATE, binding_from_change_request
from squadops.cli import exit_codes
from squadops.cli.client import CLIError
from squadops.cli.client import get_client as _get_client
from squadops.cli.output import (
    print_detail,
    print_error,
    print_json,
    print_success,
    print_table,
)
from squadops.cli.paging import limit_option, offset_option, say_when_full
from squadops.cycles.delivered_tree import StoredArtifact, delivered_files


def _format_duration(started: str | None, finished: str | None) -> str:
    """Compute human-readable duration from ISO timestamp strings."""
    if not started or not finished:
        return ""
    try:
        s = datetime.fromisoformat(started)
        f = datetime.fromisoformat(finished)
        delta = f - s
        total = int(delta.total_seconds())
        if total < 60:
            return f"{total}s"
        minutes, seconds = divmod(total, 60)
        return f"{minutes}m{seconds}s"
    except (ValueError, TypeError):
        return ""


app = typer.Typer(name="runs", help="Manage execution runs within cycles")


@app.command("list")
def list_runs(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    limit: int = limit_option("Runs"),
    offset: int = offset_option("in run order"),
):
    """List a page of a cycle's runs, in run order."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    quiet = ctx.obj.get("quiet", False) if ctx.obj else False

    try:
        client = _get_client(ctx)
        data = client.get(
            f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs",
            params={"limit": limit, "offset": offset},
        )
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        rows = [
            [
                r["run_id"],
                str(r["run_number"]),
                r.get("workload_type", "") or "",
                r["status"],
                r.get("started_at", "") or "",
                r.get("finished_at", "") or "",
                _format_duration(r.get("started_at"), r.get("finished_at")),
            ]
            for r in data
        ]
        print_table(
            ["Run ID", "#", "Workload", "Status", "Started", "Finished", "Duration"],
            rows,
            quiet=quiet,
        )
        if not quiet:
            say_when_full(len(data), limit, offset)


@app.command("ls", hidden=True)
def list_runs_alias(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    limit: int = limit_option("Runs"),
    offset: int = offset_option("in run order"),
):
    """Alias for list."""
    list_runs(ctx, project_id, cycle_id, limit, offset)


@app.command("show")
def show_run(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    run_id: str = typer.Argument(...),
):
    """Show run details."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    quiet = ctx.obj.get("quiet", False) if ctx.obj else False

    try:
        client = _get_client(ctx)
        data = client.get(f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}")
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        holds = data.pop("binding_holds", None) or []
        halt = data.pop("halt", None)
        print_detail(data, quiet=quiet)
        if halt:
            # SIP-0110 §A.3.8 (T13): an emergency withdrawal halted it, and where it restarted.
            restart = (
                f"restarted as {halt.get('restart_run_id') or '(not yet)'} from "
                f"{halt['restart_from_task_id']}"
                if halt.get("restart_from_task_id")
                else "nothing in it restarts: it built on work an earlier run did"
            )
            print_detail(
                {
                    "halted_by": f"{halt['requested_by']}'s emergency withdrawal of "
                    f"{halt['record_id']}: {halt['why']}",
                    "restart": restart,
                },
                quiet=quiet,
            )
        if holds:
            # SIP-0110 §5ag (#2178): each time the run was held on a task's bindings, and why.
            print_table(
                ["Hold", "Task", "Unresolved", "Held at", "Released", "Cause"],
                [_hold_row(h) for h in holds],
                quiet=quiet,
                title="Binding holds",
            )


def _hold_row(hold: dict) -> list[str]:
    unresolved = "; ".join(
        f"{u.get('ref')} ({u.get('kind')}): {u.get('reason')}" for u in hold.get("unresolved", [])
    )
    return [
        hold.get("hold_id", ""),
        hold.get("task_type", ""),
        unresolved,
        hold.get("held_at", ""),
        hold.get("released_at") or "held",
        hold.get("cause") or "",
    ]


@app.command("cat", hidden=True)
def show_run_alias(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    run_id: str = typer.Argument(...),
):
    """Alias for show."""
    show_run(ctx, project_id, cycle_id, run_id)


@app.command("retry")
def retry_run(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    workload_type: str | None = typer.Option(
        None,
        "--workload-type",
        help=(
            "Explicit workload for the new run; by default the server resolves "
            "it positionally from the cycle's workload_sequence (#433)"
        ),
    ),
):
    """Create a new run (retry) for a cycle and enqueue it for execution.

    The new run is dispatched server-side — the same as `cycles create` and
    `runs resume`.
    """
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"

    try:
        client = _get_client(ctx)
        path = f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs"
        if workload_type:
            path += f"?workload_type={quote(workload_type)}"
        data = client.post(path)
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        print_success(f"Run {data.get('run_id', '')} created")


@app.command("cancel")
def cancel_run(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    run_id: str = typer.Argument(...),
):
    """Cancel a run."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"

    try:
        client = _get_client(ctx)
        data = client.post(f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/cancel")
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        print_success(f"Run {run_id} cancelled")


def _approval_fields(task_instructions: Path | None, accept_gap: list[str]) -> dict[str, Any]:
    """The increment gate approval's own fields: its task instructions (SIP-0110 Appendix A
    §3.5) and the coverage gaps it accepts by id (SIP-0109 §24ek), each only when given."""
    fields: dict[str, Any] = {}
    if task_instructions is not None:
        fields["task_instructions"] = _instructions_file(task_instructions)
    if accept_gap:
        fields["accepted_gaps"] = list(accept_gap)
    return fields


@app.command("gate")
def gate_decision(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    run_id: str = typer.Argument(...),
    gate_name: str = typer.Argument(...),
    approve: bool = typer.Option(False, "--approve", help="Approve the gate"),
    reject: bool = typer.Option(False, "--reject", help="Reject the gate"),
    with_refinements: bool = typer.Option(
        False,
        "--with-refinements",
        help="Approve, storing --notes as refinement_notes.md beside the plan: a record for "
        "the operator, which no agent is shown",
    ),
    return_for_revision: bool = typer.Option(
        False, "--return-for-revision", help="Return for revision on same workload path"
    ),
    notes: str | None = typer.Option(None, "--notes", help="Decision notes"),
    waive: list[str] = typer.Option(
        [],
        "--waive",
        help="Waive an unverified check id (repeatable; --approve only, "
        "requires --waiver-reason). SIP-0096 accept-with-waiver.",
    ),
    waiver_reason: str | None = typer.Option(
        None, "--waiver-reason", help="Reason for the waiver (required with --waive)"
    ),
    as_agent: bool = typer.Option(
        False,
        "--as-agent",
        help="Record this decision as made by an autonomous agent, not a person (#812). "
        "An agent using a human's credentials is invisible to the token, so declaring is "
        "the only way the record can be true.",
    ),
    change_request: Path | None = typer.Option(
        None,
        "--change-request",
        help="The increment gate only (SIP-0109 §9.2): the change_request.yaml you reviewed. "
        "The ruling binds to its identity, so it cannot approve a version you did not read.",
    ),
    idempotency_key: str | None = typer.Option(
        None,
        "--idempotency-key",
        help="The increment gate only: resend a key to replay the ruling, not repeat it.",
    ),
    classification: str | None = typer.Option(
        None,
        "--classification",
        help="The increment gate only, required on a return or rejection (SIP-0109 §24bi): what "
        "went wrong with the proposal, one of scope_too_large, criteria_not_checkable, "
        "conflicts_with_an_earlier_increment, ambiguous_manifest_delta, "
        "sound_proposal_built_badly, or unclassified with --classification-rationale.",
    ),
    classification_rationale: str | None = typer.Option(
        None,
        "--classification-rationale",
        help="With --classification unclassified: why none of the classes fits.",
    ),
    task_instructions: Path | None = typer.Option(
        None,
        "--task-instructions",
        help="The increment gate's approval only (SIP-0110 Appendix A §3.5): a YAML list of "
        "{text, task_types, carries_into?} for the ruled cycle's framing and build. Unlike "
        "--notes, these reach the tasks they name.",
    ),
    accept_gap: list[str] = typer.Option(
        [],
        "--accept-gap",
        help="The increment gate's approval only (SIP-0109 §24ek): a coverage gap the proposal "
        "declares, accepted by its id. Repeat it for each; an approval that leaves one unaccepted "
        "is refused.",
    ),
):
    """Record a gate decision.

    Wire mapping: --approve sends "approved", --reject sends "rejected",
    --with-refinements sends "approved_with_refinements",
    --return-for-revision sends "returned_for_revision". --waive/--waiver-reason
    ride the approved decision as an explicit accept-with-waiver (§6.5).
    """
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"

    # D20: Exactly one decision flag required
    flags = {
        "--approve": approve,
        "--reject": reject,
        "--with-refinements": with_refinements,
        "--return-for-revision": return_for_revision,
    }
    selected = [name for name, val in flags.items() if val]
    if len(selected) != 1:
        valid_flags = ", ".join(flags.keys())
        print_error(f"Error: must specify exactly one decision flag. Valid flags: {valid_flags}")
        raise typer.Exit(code=2)

    # Wire mapping: CLI flag → API decision value
    if approve:
        decision = "approved"
    elif reject:
        decision = "rejected"
    elif with_refinements:
        decision = "approved_with_refinements"
    else:
        decision = "returned_for_revision"

    body: dict[str, Any] = {"decision": decision}
    # #812: only sent when declared. Omitted → the API uses the token's own identity type,
    # which is the truthful default for a person and the known gap for an undeclared agent.
    if as_agent:
        body["decided_by_kind"] = "agent"
    if notes:
        body["notes"] = notes
    if waive:
        body["waived_checks"] = list(waive)
    if waiver_reason:
        body["waiver_reason"] = waiver_reason
    body.update(
        _increment_ruling_fields(
            gate_name, change_request, idempotency_key, classification, classification_rationale
        )
    )
    body.update(_approval_fields(task_instructions, accept_gap))

    try:
        client = _get_client(ctx)
        data = client.post(
            f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/gates/{gate_name}",
            json=body,
        )
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        print_success(f"Gate {gate_name!r} {decision}")


def _instructions_file(path: Path) -> list[dict]:
    """A ruling's task instructions from YAML: a list of mappings, each with its text and task
    types. Anything else is refused here, before the ruling is sent."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        print_error(f"{path}: {e}")
        raise typer.Exit(code=2) from e
    if not isinstance(data, list) or not all(isinstance(i, dict) for i in data):
        print_error(f"{path}: expected a list of {{text, task_types}} mappings")
        raise typer.Exit(code=2)
    return data


def _increment_ruling_fields(
    gate_name: str,
    change_request: Path | None,
    key: str | None,
    classification: str | None,
    rationale: str | None,
) -> dict:
    """The increment ruling's binding, read from the change request the supervisor reviewed, its
    retry key (minted and printed when none is given), and a return's classification (SIP-0109
    §24bi; the API refuses a return without one, and says why). Nothing for any other gate, which
    refuses the flags."""
    if gate_name != INCREMENT_RULING_GATE:
        if any(v is not None for v in (change_request, key, classification, rationale)):
            print_error(
                "--change-request, --idempotency-key and --classification belong to "
                f"{INCREMENT_RULING_GATE}"
            )
            raise typer.Exit(code=2)
        return {}
    if change_request is None:
        print_error(
            f"{INCREMENT_RULING_GATE} binds to the change request you reviewed: "
            "pass --change-request change_request.yaml"
        )
        raise typer.Exit(code=2)
    try:
        binding = binding_from_change_request(change_request.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as e:
        print_error(f"{change_request}: not a change request this ruling can bind to: {e}")
        raise typer.Exit(code=2) from e
    key = key or f"cli-{uuid.uuid4().hex}"
    print_success(f"binding {binding.proposal_id} v{binding.version} (key {key})")
    fields: dict = {"binding": dataclasses.asdict(binding), "idempotency_key": key}
    if classification:
        fields["classification"] = classification
    if rationale:
        fields["classification_rationale"] = rationale
    return fields


@app.command("resume")
def resume_run(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    run_id: str = typer.Argument(...),
    reason: str | None = typer.Option(None, "--reason", help="Reason for resuming"),
):
    """Resume a paused or failed run from its latest checkpoint."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"

    body = {}
    if reason:
        body["resume_reason"] = reason

    try:
        client = _get_client(ctx)
        data = client.post(
            f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/resume",
            json=body if body else None,
        )
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        print_success(f"Run {run_id} resumed")


@app.command("checkpoints")
def list_checkpoints(
    ctx: typer.Context,
    project_id: str = typer.Argument(...),
    cycle_id: str = typer.Argument(...),
    run_id: str = typer.Argument(...),
):
    """List checkpoints for a run."""
    fmt = ctx.obj.get("format", "table") if ctx.obj else "table"
    quiet = ctx.obj.get("quiet", False) if ctx.obj else False

    try:
        client = _get_client(ctx)
        data = client.get(
            f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/checkpoints"
        )
        client.close()
    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e

    if fmt == "json":
        print_json(data)
    else:
        rows = [
            [
                str(cp["checkpoint_index"]),
                str(cp["completed_task_count"]),
                str(cp["artifact_ref_count"]),
                cp.get("created_at", ""),
            ]
            for cp in data
        ]
        print_table(["Index", "Tasks Completed", "Artifacts", "Created At"], rows, quiet=quiet)


@app.command("assemble")
def assemble_run(
    ctx: typer.Context,
    project_id: str = typer.Argument(..., help="Project ID"),
    cycle_id: str = typer.Argument(..., help="Cycle ID"),
    run_id: str = typer.Argument(..., help="Run ID"),
    out: Path = typer.Option(
        Path("./output"),
        "--out",
        help="Output directory",
    ),
):
    """Assemble build artifacts from a completed run into a local directory.

    Downloads source, test, and config artifacts and writes them
    preserving their original filenames.
    """
    try:
        client = _get_client(ctx)

        # 1. Fetch cycle metadata for output directory naming
        cycle_data = client.get(f"/api/v1/projects/{project_id}/cycles/{cycle_id}")
        pid = cycle_data.get("project_id") or ""
        output_dir_name = pid if pid else cycle_id[:12]

        # 2. Fetch run to get artifact_refs
        run_data = client.get(f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}")
        artifact_refs = run_data.get("artifact_refs", [])

        if not artifact_refs:
            client.close()
            print_error("No artifacts found for this run")
            raise typer.Exit(code=exit_codes.NOT_FOUND)

        # 3. Fetch metadata for each artifact; the run's delivered files are chosen by the one
        #    rule every reader uses (#1832): failed emissions and repair candidates are never
        #    delivered, produced code beats a scaffold stub (#881), then the latest.
        records = {
            meta["artifact_id"]: meta
            for meta in (client.get(f"/api/v1/artifacts/{ref_id}") for ref_id in artifact_refs)
        }
        delivered = set(
            delivered_files(StoredArtifact.from_record(m) for m in records.values()).values()
        )
        build_artifacts = [meta for art_id, meta in records.items() if art_id in delivered]

        if not build_artifacts:
            client.close()
            print_error(
                "No build artifacts (source/test/config) found — "
                "this run may only contain planning artifacts"
            )
            raise typer.Exit(code=exit_codes.NOT_FOUND)

        # 4. Create output directory and download each artifact
        target_dir = out / output_dir_name
        target_dir.mkdir(parents=True, exist_ok=True)

        written_files: list[str] = []
        for meta in build_artifacts:
            content, _ = client.download(f"/api/v1/artifacts/{meta['artifact_id']}/download")
            filepath = target_dir / meta["filename"]
            filepath.parent.mkdir(parents=True, exist_ok=True)
            filepath.write_bytes(content)
            written_files.append(meta["filename"])

        client.close()

        # 5. Print file tree and README content (if present)
        print_success(f"Assembled {len(written_files)} file(s) to {target_dir}")
        rows = [
            [meta["filename"], meta.get("artifact_type", ""), str(meta.get("size_bytes", ""))]
            for meta in build_artifacts
        ]
        quiet = ctx.obj.get("quiet", False) if ctx.obj else False
        print_table(["Filename", "Type", "Size"], rows, quiet=quiet)

        # Print README content if one was assembled
        readme_path = target_dir / "README.md"
        if readme_path.exists():
            typer.echo(f"\n--- {readme_path.name} ---")
            typer.echo(readme_path.read_text(encoding="utf-8"))

    except CLIError as e:
        print_error(str(e))
        raise typer.Exit(code=e.exit_code) from e
