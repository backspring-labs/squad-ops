"""``squadops release-files``: a release's records file at the deploy service (SIP-0119 §6.5; #3547).

The service scans the file for the deploy's secrets, which are on its box, and keeps one that holds
none under its sha256. Whoever reviews or publishes fetches it by that digest.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import typer

from squadops.cli import exit_codes
from squadops.cli.client import APIClient, CLIError
from squadops.cli.config import load_config
from squadops.cli.output import print_detail, print_error, print_json, print_success, print_table

app = typer.Typer(name="release-files", help="A release's records file, scanned for secrets")

_ROUTE = "/api/v1/release-files"


def _get_client(ctx: typer.Context) -> APIClient:
    config = load_config()
    return APIClient(dataclasses.replace(config, base_url=config.deployer_url))


def _failed(e: CLIError) -> typer.Exit:
    print_error(str(e))
    if findings := (e.detail or {}).get("findings"):
        print_table(["File", "Line", "What"], [[f["file"], f["line"], f["kind"]] for f in findings])
    return typer.Exit(code=e.exit_code)


def _shown(ctx: typer.Context, kept: dict) -> None:
    if (ctx.obj or {}).get("format") == "json":
        print_json(kept)
        return
    scanned = kept["scanned"]
    print_detail(
        {
            "sha256": kept["sha256"],
            "files": len(kept["files"]),
            "bytes": kept["bytes"],
            "scanned for": f"{scanned['secret_values']} secrets, {len(scanned['shapes'])} shapes",
            "submitted by": f"{kept['submitted_by']['name']} at {kept['at']}",
        }
    )
    if scanned["not_scanned"]:
        print_table(["Not looked for", "Why"], [list(x) for x in scanned["not_scanned"].items()])


@app.command("submit")
def submit(ctx: typer.Context, file: Path = typer.Argument(..., exists=True, dir_okay=False)):
    """Have a records file scanned. One with no finding is kept, and its sha256 is its name."""
    client = _get_client(ctx)
    try:
        kept = client.send(_ROUTE, file.read_bytes(), media_type="application/gzip")
    except CLIError as e:
        raise _failed(e) from e
    finally:
        client.close()
    _shown(ctx, kept)


@app.command("show")
def show(ctx: typer.Context, sha256: str = typer.Argument(...)):
    """What a kept file holds, and what it was scanned for."""
    client = _get_client(ctx)
    try:
        kept = client.get(f"{_ROUTE}/{sha256}")
    except CLIError as e:
        raise _failed(e) from e
    finally:
        client.close()
    _shown(ctx, kept)


@app.command("fetch")
def fetch(
    ctx: typer.Context,
    sha256: str = typer.Argument(...),
    out: Path = typer.Option(..., "--out", help="Where to write it"),
):
    """Fetch a kept file. One that isn't what its sha256 says isn't written."""
    client = _get_client(ctx)
    try:
        content, _ = client.download(f"{_ROUTE}/{sha256}/content")
    except CLIError as e:
        raise _failed(e) from e
    finally:
        client.close()
    if hashlib.sha256(content).hexdigest() != sha256:
        print_error("what arrived isn't the file with that sha256: nothing is written")
        raise typer.Exit(code=exit_codes.GENERAL_ERROR)
    out.write_bytes(content)
    print_success(f"{out} is {sha256}")
