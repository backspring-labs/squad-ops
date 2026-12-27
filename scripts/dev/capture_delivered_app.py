#!/usr/bin/env python3
"""Build, boot and photograph a cycle's DELIVERED app, for a release package's ``assets/``.

**Why this exists.** The cut checklist (CLAUDE.md step 7) has said "screenshots (Prefect run,
delivered app) go into that release's ``assets/`` before the script runs" since 2026-08-10, and
v1.7.0 through v1.7.4 all shipped with an EMPTY ``assets/``. That is the #789/#1061 shape: a
manual step that reads as done because nothing reports its absence. A step with that record
needs a command, not a restatement.

**Why it must run before the deploy moves.** The delivered tree lives in the artifact vault and
the package cites a cycle; once the deploy is rebuilt the cycle's evidence is gone (the same
reason ``loop_texture`` is perishable). Capture at the cut, from the deploy that produced it.

**It boots the real thing.** The tree is reconstructed latest-per-filename from the vault and run
in the same sandbox image the boot audit uses, backend and Vite dev server together. Seed
requests, if any, go through the app's OWN API — nothing is stubbed, so a screenshot cannot show
a state the app cannot reach.

    python scripts/dev/capture_delivered_app.py \\
        --cycle cyc_5a6e5ed0caeb --run run_d40b97760495 --version 1.7.5 \\
        --seed-file examples/03_group_run/screenshot_seed.json \\
        --id-from /runs \\
        --route /runs:delivered-app-run-list \\
        --route '/runs/{id}:delivered-app-run-detail' \\
        --route /runs/new:delivered-app-create-run-form

**The run's own interface is the authority (#1665).** Each cycle authors its interface manifest,
so field names, endpoints and client routes vary from roll to roll: v1.8.1's squad roll named
the field ``location`` (not ``meeting_location``), joined at ``/participants`` (not ``/join``)
and had no ``/`` route, so the list screenshot was a blank page written without complaint. The
seed file names candidates and aliases; the capture maps them onto what THIS run's
``interface_manifest.yaml`` declares, or refuses with the mismatch named. Every ``--route`` must
be a route the manifest declares, and every screenshot must render one of its route's declared
``data-testid`` values, or it is refused rather than written.

The label after each route's colon becomes the FILENAME, and `build_release_package.py` turns
that filename into the caption (stem, dashes to spaces) — so label them as captions, not as
slugs.

Two environment facts this encodes, both learned the hard way:

* **Only the frontend port is needed.** Vite proxies ``/api`` to the backend inside the
  container, so the UI is complete through one port and the API port is published only for
  poking at by hand.
* **Snap-confined chromium cannot write to ``/tmp/claude-*`` or to dot-directories.** It writes
  to a plain directory under ``$HOME`` and the files are moved into place afterwards.

The browser is ``--browser``, and a page it could not load is refused as the browser's failure,
never the app's (``capture_browser.py``, #1793). The vault is the main checkout's, so a capture
run from the release package's worktree reads the deploy's artifacts (#1793).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

from squadops.campaigns.increment_tree import ACCEPTED_TREE_ARTIFACT_TYPE
from squadops.campaigns.seed_plan import SeedRefused, body_for, norm_route, under_base
from squadops.cycles.delivered_tree import StoredArtifact, delivered_files
from squadops.sandbox.environment import SANDBOX_ENV_IMAGE

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_browser import add_browser_argument, loaded_dom, screenshot  # noqa: E402
from checkouts import main_checkout  # noqa: E402

#: The checkout the package is written into (a release branch's worktree), and the main one
#: whose ``data/`` the deploy writes: the vault is only ever there.
REPO = Path(__file__).resolve().parents[2]
MAIN = main_checkout(REPO)
VAULT = MAIN / "data/artifacts"
RELEASES = REPO / "site/content/releases"
#: The pinned sandbox environment image, from its one reference (#2582: this was a second copy).
SANDBOX_IMAGE = SANDBOX_ENV_IMAGE
CONTAINER = "squadops-delivered-app-capture"


def sh(*args: str, check: bool = True) -> str:
    r = subprocess.run(args, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise SystemExit(f"failed: {' '.join(args)}\n{r.stderr.strip()}")
    return r.stdout.strip()


def accepted_tree(project: str, cycle: str) -> tuple[str, dict[str, str]] | None:
    """A campaign increment's whole app: the tree its promotion recorded, file name to artifact id
    (SIP-0109 §24ac). An increment's own run holds only the files its change touched, plus the
    scaffold's stubs for the rest, so its latest-per-filename tree photographs a stub page (#2000).
    ``None`` for a cycle no promotion recorded."""
    for meta_path in sorted((VAULT / project / cycle).glob("run_*/art_*/metadata.json")):
        meta = json.loads(meta_path.read_text())
        if meta.get("artifact_type") == ACCEPTED_TREE_ARTIFACT_TYPE:
            tree = json.loads((meta_path.parent / meta["filename"]).read_text())
            return meta["artifact_id"], tree
    return None


def _artifact_dirs(project: str, wanted: set[str]) -> dict[str, Path]:
    """Where each wanted artifact lives in the project's vault, whichever cycle stored it."""
    return {
        d.name: d
        for d in (VAULT / project).glob("*/run_*/art_*")
        if d.name in wanted and d.is_dir()
    }


class _VaultDir:
    """The filesystem vault, read-only, in the two calls ``compose_accepted_tree`` makes (#2008):
    each ``metadata.json`` is an ``ArtifactRef``, field for field."""

    def __init__(self, project: str) -> None:
        self.root = VAULT / project

    async def list_artifacts(self, *, cycle_id: str | None = None, **_: object) -> list:
        from squadops.cycles.models import ArtifactRef

        paths = self.root.glob(f"{cycle_id or '*'}/run_*/art_*/metadata.json")
        return [ArtifactRef(**json.loads(p.read_text())) for p in paths]

    async def retrieve(self, artifact_id: str) -> tuple:
        from squadops.cycles.models import ArtifactRef

        for pattern in (f"*/run_*/{artifact_id}/metadata.json", f"*/{artifact_id}/metadata.json"):
            for p in self.root.glob(pattern):
                ref = ArtifactRef(**json.loads(p.read_text()))
                return ref, (MAIN / ref.vault_uri).read_bytes()
        raise SystemExit(f"the vault holds no {artifact_id}")


def delivered_dirs(
    project: str, cycle: str, run: str, built_on: str | None = None
) -> tuple[dict[str, Path], str]:
    """The delivered app's files, each name to the vault directory of the artifact that holds it,
    and a line saying which tree that is. One selection for both readers, the capture and the boot
    audit (``audit_delivered_app.py``, #2310): two judges assembling one app two ways is #1079's
    shape, and the audit, which kept its own run-only copy, audited an increment's untouched files
    as the scaffold's stubs.

    Per filename, the latest workspace artifact the run accepted. A rejected repair candidate or a
    failed emission is never what the run delivered, however recent; this took the newest file by
    name before, and so could photograph a repair the framework had rejected.

    **A campaign increment is the exception** (#2000): its promotion recorded the whole app as an
    accepted tree, which is what it delivered, so that tree is reconstructed instead, each file from
    the artifact it names. An artifact the tree names but the vault lacks is refused by name.

    **A cycle built on an accepted one without a promotion** (``built_on``, the reference
    increment, #2008) is composed the way a promotion composes it, by ``compose_accepted_tree``:
    the accepted tree it was built on, overlaid with its own files, a scaffold stub never
    shadowing produced content. Its own run holds only its footprint and stubs for the rest, so
    the latest-per-filename tree photographed a stub page, #2000's shape.
    """
    src = VAULT / project / cycle / run
    if not src.is_dir():
        raise SystemExit(f"no vault directory for {project}/{cycle}/{run}")
    tree = accepted_tree(project, cycle)
    if tree is not None:
        tree_id, files = tree
        dirs = _artifact_dirs(project, set(files.values()))
        missing = sorted(name for name, art_id in files.items() if art_id not in dirs)
        if missing:
            raise SystemExit(
                f"the accepted tree {tree_id} of {cycle} names artifacts the vault does not hold: "
                f"{', '.join(missing)}"
            )
        latest = {name: dirs[art_id] for name, art_id in files.items()}
        how = f"the cycle's accepted tree {tree_id}: the whole app its promotion recorded"
    elif built_on is not None:
        import asyncio

        from squadops.campaigns.increment_tree import compose_accepted_tree
        from squadops.cycles.models import ArtifactRef

        own = [ArtifactRef(**json.loads(p.read_text())) for p in src.glob("art_*/metadata.json")]
        files = asyncio.run(compose_accepted_tree(_VaultDir(project), built_on, own))
        dirs = _artifact_dirs(project, set(files.values()))
        latest = {name: dirs[art_id] for name, art_id in files.items() if art_id in dirs}
        how = f"composed on {built_on}'s accepted tree: the whole app the run built on"
    else:
        # An artifact whose content file is missing is not a record of anything delivered.
        records = {}
        for meta_path in src.glob("art_*/metadata.json"):
            meta = json.loads(meta_path.read_text())
            if (meta_path.parent / meta["filename"]).is_file():
                records[meta["artifact_id"]] = (meta, meta_path.parent)
        delivered = delivered_files(StoredArtifact.from_record(m) for m, _ in records.values())
        latest = {name: records[art_id][1] for name, art_id in delivered.items()}
        how = "the run's own files, by the acceptance-aware rule (#1832)"
    return latest, how


def remove_app(app: Path) -> None:
    """Remove a rebuilt app, or say that it can't be."""
    if not app.exists():
        return
    try:
        shutil.rmtree(app)
    except PermissionError:
        # `npm install` runs as root inside the container, so a capture leaves a root-owned
        # `node_modules` the host user cannot unlink. Remove it the same way it was created
        # rather than asking for sudo.
        sh(
            "docker",
            "run",
            "--rm",
            "-v",
            f"{app.parent}:/x",
            SANDBOX_IMAGE,
            "rm",
            "-rf",
            f"/x/{app.name}",
        )
        if app.exists():
            raise SystemExit(f"could not clear {app} — remove it by hand and re-run") from None


def remove_app_at_the_end(app: Path) -> None:
    """``remove_app`` as the capture or the boot audit ends (#3881). An app that stays is named and
    not raised: raised here, it would take the place of the failure that the tool is ending with."""
    try:
        remove_app(app)
    except (OSError, SystemExit) as exc:
        print(f"the rebuilt app stays at {app}: {exc}", file=sys.stderr)


def reconstruct(project: str, cycle: str, run: str, out: Path, built_on: str | None = None) -> int:
    """The delivered tree (``delivered_dirs``), copied into ``out``."""
    latest, how = delivered_dirs(project, cycle, run, built_on)
    remove_app(out)
    print(f"  {how}")
    try:
        for name, art_dir in latest.items():
            source = art_dir / name
            if not source.exists():
                files = [p for p in art_dir.rglob("*") if p.is_file() and p.name != "metadata.json"]
                if not files:
                    continue
                source = files[0]
            dest = out / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
    except BaseException:
        remove_app_at_the_end(out)  # part of an app is nothing to boot or to keep
        raise
    return len(latest)


def cycle_overrides(project: str, cycle: str) -> dict:
    """A cycle's execution overrides, for the two facts a reference increment keeps only there
    (#2008): it stores no manifest of its own, so its registry row names the seeded one and the
    accepted cycle it built on. Every other cycle is read from the vault alone: ``{}``."""
    stored = (VAULT / project / cycle).glob("run_*/art_*/interface_manifest.yaml")
    row = {} if any(stored) else cycle_row(project, cycle)
    return row.get("execution_overrides") or {}


def built_on_cycle(overrides: dict) -> str | None:
    """The accepted cycle a reference increment built on (#2008), from its overrides."""
    return (overrides.get("campaign_proposal") or {}).get("accepted_cycle_id")


def cycle_row(project: str, cycle: str) -> dict:
    """The cycle's registry row from the runtime API (the CLI's client and token, as
    ``launch_reference_increment.py`` uses them)."""
    from squadops.cli.commands.cycles import _get_client

    return _get_client(None).get(f"/api/v1/projects/{project}/cycles/{cycle}")


def seeded_manifest(project: str, cycle: str, plan_refs: list[str] | None = None) -> Path | None:
    """A cycle's seeded ``interface_manifest.yaml``: the one its ``plan_artifact_refs`` name (#2008).

    ``launch_reference_increment.py`` ingests the reference increment's candidate manifest before
    the cycle exists, so it is stored unattached, under ``_unattached/``, and the cycle names it only
    in its ``plan_artifact_refs``, the document it built against. ``plan_refs`` are read from the
    runtime API when not given (the CLI's client and token, as the launcher uses them)."""
    if plan_refs is None:
        plan_refs = (cycle_row(project, cycle).get("execution_overrides") or {}).get(
            "plan_artifact_refs"
        ) or []
    for ref in plan_refs:
        for meta_path in (VAULT / project).glob(f"*/{ref}/metadata.json"):
            meta = json.loads(meta_path.read_text())
            if meta.get("filename") == "interface_manifest.yaml":
                return MAIN / meta["vault_uri"]
    return None


def load_manifest(project: str, cycle: str, plan_refs: list[str] | None = None) -> dict:
    """The cycle's ``interface_manifest.yaml`` from the vault: the latest one, from whichever run
    of the cycle stored it (framing authors it), or, when none did, the seeded one its plan refs
    name (a reference increment, #2008)."""
    found: list[tuple[str, Path]] = []
    for meta_path in (VAULT / project / cycle).glob("run_*/art_*/metadata.json"):
        meta = json.loads(meta_path.read_text())
        if meta.get("filename") == "interface_manifest.yaml":
            found.append((meta.get("created_at", ""), MAIN / meta["vault_uri"]))
    if found:
        return yaml.safe_load(max(found)[1].read_text()) or {}
    seeded = seeded_manifest(project, cycle, plan_refs)
    if seeded is None:
        raise SystemExit(
            f"no interface_manifest.yaml stored for {project}/{cycle}, and none named by its "
            "plan_artifact_refs: the capture maps the seed and the routes onto the run's own "
            "interface, and has none to read"
        )
    return yaml.safe_load(seeded.read_text()) or {}


#: The seeded quality reading's rules (SIP-0113 §10n ruling 2): one route normalisation, one way a
#: seed is placed under a base and one way its values go under a shape's names.
_norm = norm_route
_under_base = under_base


def _endpoints(manifest: dict) -> dict[str, dict]:
    api = manifest.get("api") or {}
    base = api.get("base_path") or ""
    return {
        f"{e['method'].upper()} {_norm(base + e['path'])}": e for e in api.get("endpoints") or []
    }


def list_endpoint(id_from: str, manifest: dict) -> str:
    """``--id-from`` as this run declares it: as it was given, or under the interface's base path,
    the way the seed's own paths are taken (``/runs`` names ``/api/runs`` on an app behind
    ``/api``)."""
    endpoints = _endpoints(manifest)
    base = (manifest.get("api") or {}).get("base_path") or ""
    for candidate in _under_base([f"GET {id_from}"], base):
        if _norm(candidate) in endpoints:
            return candidate.partition(" ")[2]
    declared = sorted(k.partition(" ")[2] for k in endpoints if k.startswith("GET "))
    raise SystemExit(
        f"--id-from {id_from} is not an endpoint this run declares: it GETs {declared}"
    )


def _pick(candidates: list[str], endpoints: dict[str, dict], what: str) -> tuple[str, dict]:
    for candidate in candidates:
        method, _, path = candidate.partition(" ")
        key = f"{method.upper()} {_norm(path)}"
        if key in endpoints:
            return key, endpoints[key]
    raise SystemExit(
        f"none of the seed's {what} endpoints {candidates} is declared by this run's manifest, "
        f"which declares {sorted(endpoints)}"
    )


def _body(
    record: dict, shape: dict, aliases: dict[str, list[str]], where: str
) -> tuple[dict, set[str]]:
    """The record's values under the SHAPE's field names, via the seed's aliases, and the
    record keys that carried over. A required field with no value refuses the capture."""
    try:
        return body_for(
            record, shape.get("required") or [], shape.get("optional") or [], aliases, where
        )
    except SeedRefused as e:
        raise SystemExit(str(e)) from None


def plan_seed(manifest: dict, seed: dict) -> tuple[list[dict], list[str]]:
    """The seed as requests against THIS run's declared interface, and notes on what did not
    carry over. Refuses a seed the interface cannot take rather than sending a request that
    would 422 or 404 halfway through."""
    if not isinstance(seed, dict):
        raise SystemExit(
            "the seed file is the pre-#1665 request list; write it as {create, records, "
            "field_aliases, member_action} so it can be mapped onto each run's interface"
        )
    endpoints = _endpoints(manifest)
    shapes = (manifest.get("api") or {}).get("request_shapes") or {}
    aliases = seed.get("field_aliases") or {}
    base = (manifest.get("api") or {}).get("base_path") or ""
    create_key, create = _pick(_under_base(seed["create"], base), endpoints, "create")
    create_shape = shapes.get(create.get("request") or "", {})
    requests: list[dict] = []
    notes: list[str] = []
    for i, record in enumerate(seed["records"], start=1):
        body, used = _body(record, create_shape, aliases, f"record {i}")
        notes += [
            f"record {i}: {k} dropped, not in {create.get('request')}"
            for k in sorted(set(record) - used)
        ]
        requests.append({"method": "POST", "path": create_key.partition(" ")[2], "body": body})
    member = seed.get("member_action")
    if member:
        key, endpoint = _pick(_under_base(member["endpoints"], base), endpoints, "member action")
        shape = shapes.get(endpoint.get("request") or "", {})
        for j, record in enumerate(member["bodies"], start=1):
            body, _ = _body(record, shape, aliases, f"member action {j}")
            requests.append({"method": "POST", "path": key.partition(" ")[2], "body": body})
    return requests, notes


def declared_routes(manifest: dict, routes: list[tuple[str, str]]) -> dict[str, list[str]]:
    """``{requested path: its declared testids}``; refuses a route the app does not declare,
    which is a blank page (#1665: the list shot at ``/`` on an app routed at ``/runs``)."""
    declared = {
        _norm(r["path"]): list(r.get("testids") or [])
        for r in (manifest.get("frontend") or {}).get("routes") or []
    }
    if not declared:
        raise SystemExit("this run's manifest declares no frontend routes; nothing to photograph")
    unknown = [path for path, _ in routes if _norm(path) not in declared]
    if unknown:
        raise SystemExit(
            f"route(s) {unknown} are not declared by this run's app, which routes "
            f"{sorted(declared)}; a route it does not define photographs as a blank page"
        )
    return {path: declared[_norm(path)] for path, _ in routes}


def rendered_testids(browser: str, ui_port: int, route: str) -> set[str]:
    """The ``data-testid`` values the page at ``route`` actually rendered."""
    dom = loaded_dom(browser, f"http://localhost:{ui_port}{route}", 8000)
    return set(re.findall(r'data-testid="([^"]+)"', dom))


#: The one stack ``boot`` knows how to run: a FastAPI backend and a Vite frontend, a port each.
BOOTS = "fullstack_fastapi_react"


def boot(app: Path, ui_port: int, api_port: int, wait_s: int) -> None:
    sh("docker", "rm", "-f", CONTAINER, check=False)
    sh(
        "docker",
        "run",
        "-d",
        "--name",
        CONTAINER,
        "-v",
        f"{app}:/workspace",
        "-w",
        "/workspace",
        "-p",
        f"{ui_port}:5173",
        "-p",
        f"{api_port}:8000",
        SANDBOX_IMAGE,
        "sh",
        "-c",
        "set -e\n"
        "pip install --quiet -r backend/requirements.txt\n"
        "python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 &\n"
        "cd frontend\n"
        "npm install --no-audit --no-fund --loglevel=error\n"
        "npx vite --host 0.0.0.0 --port 5173",
    )
    deadline = time.time() + wait_s
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"http://localhost:{ui_port}/", timeout=3).read()
            urllib.request.urlopen(f"http://localhost:{api_port}/docs", timeout=3).read()
            return
        except (urllib.error.URLError, OSError, TimeoutError):
            time.sleep(3)
    print(sh("docker", "logs", CONTAINER, check=False), file=sys.stderr)
    raise SystemExit(f"app did not come up within {wait_s}s")


def backend_path(path: str, base: str) -> str:
    """The backend's own path for an endpoint the interface declares (#2234).

    An interface declares its endpoints under its base path (``base_path: /api``, so
    ``/api/runs``) or under none (``base_path: ""``, so ``/runs``). Either way the app's client
    calls ``/api/<path>`` through the dev proxy, which strips ``/api``: the scaffold's
    ``frontend/src/api.js`` and ``vite.config.js`` fix it, and the backend serves its router at the
    root. So the backend's path is the declared one without the base, whatever the base is.
    """
    if base and (path == base or path.startswith(base + "/")):
        return path[len(base) :] or "/"
    return path


def seed(port: int, requests: list[dict], id_from: str) -> None:
    """Drive the app through its own API. A non-2xx is fatal: a screenshot of a state the
    app refused to enter would be a picture of something that never happened.

    A seed path may contain ``{id}``, resolved from ``--id-from`` at the moment it is first
    needed — the requests that act ON a record (join, leave, comment) cannot know its id until
    the requests that CREATE one have run. Without this the run-detail shot read
    ``Participants (0)`` under a filename promising participants, and the filename is the
    caption on the release page.
    """
    ident = ""
    for spec in requests:
        path = spec["path"]
        if "{id}" in path:
            if not ident:
                if not id_from:
                    raise SystemExit(f"seed {path} needs --id-from to resolve {{id}}")
                ident = first_id(port, id_from)
            path = path.replace("{id}", ident)
        body = json.dumps(spec.get("body") or {}).encode()
        req = urllib.request.Request(
            f"http://localhost:{port}{path}",
            data=body if spec.get("method", "POST") != "GET" else None,
            method=spec.get("method", "POST"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status >= 300:
                raise SystemExit(f"seed {path} returned {resp.status}")


def first_id(port: int, path: str) -> str:
    with urllib.request.urlopen(f"http://localhost:{port}{path}", timeout=20) as resp:
        rows = json.load(resp)
    if not rows:
        raise SystemExit(f"--id-from {path} returned nothing to photograph")
    return str(rows[0]["id"])


def shoot(
    browser: str,
    ui_port: int,
    routes: list[tuple[str, str]],
    assets: Path,
    width: int,
    testids: dict[str, list[str]],
) -> list[Path]:
    # Snap-confined chromium refuses /tmp/claude-* and dot-directories; it writes here and
    # the files are moved into the repo afterwards.
    staging = Path.home() / "squadops-capture-staging"
    staging.mkdir(exist_ok=True)
    written = []
    try:
        for route, label in routes:
            target = staging / f"{label}.png"
            # Refused unless a file is written, naming the browser's own load error (#2713).
            screenshot(browser, f"http://localhost:{ui_port}{route}", target, width, 940, 8000)
            # A screenshot of a page that rendered none of its view is a picture of nothing,
            # and its filename is a caption promising something (#1665).
            expected = testids.get(route) or []
            seen = rendered_testids(browser, ui_port, route)
            if not (seen & set(expected) if expected else seen):
                raise SystemExit(
                    f"the page at {route} rendered none of its view's test ids {expected} "
                    f"(saw {sorted(seen)}): a blank or error page, refused rather than written"
                )
            assets.mkdir(parents=True, exist_ok=True)
            dest = assets / target.name
            shutil.move(str(target), dest)
            written.append(dest)
            print(f"  {route:24} -> {dest.relative_to(REPO)} ({dest.stat().st_size} bytes)")
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return written


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cycle", required=True)
    p.add_argument("--run", required=True, help="the IMPLEMENTATION run id, not the framing one")
    p.add_argument("--project", default="group_run")
    p.add_argument("--version", required=True, help="e.g. 1.7.5 — selects site/content/releases/vX")
    p.add_argument(
        "--route",
        action="append",
        default=[],
        metavar="PATH:LABEL",
        help="repeatable; `{id}` is filled from --id-from. LABEL becomes the caption",
    )
    p.add_argument(
        "--id-from",
        default="",
        metavar="PATH",
        help="GET this list endpoint and use the first row's id for `{id}`",
    )
    p.add_argument(
        "--seed-file",
        type=Path,
        help="{create, records, field_aliases, member_action}, mapped onto the run's manifest",
    )
    p.add_argument("--ui-port", type=int, default=5199)
    p.add_argument("--api-port", type=int, default=8099)
    p.add_argument("--width", type=int, default=1180)
    p.add_argument("--wait", type=int, default=180)
    p.add_argument(
        "--keep-up",
        action="store_true",
        help="leave the container running afterwards, and the rebuilt app that it serves",
    )
    add_browser_argument(p)
    args = p.parse_args()

    routes = []
    for spec in args.route:
        if ":" not in spec:
            raise SystemExit(f"--route needs PATH:LABEL, got {spec!r}")
        path, _, label = spec.rpartition(":")
        routes.append((path, label))
    if not routes:
        raise SystemExit("nothing to photograph — pass at least one --route PATH:LABEL")

    overrides = cycle_overrides(args.project, args.cycle)
    manifest = load_manifest(args.project, args.cycle, overrides.get("plan_artifact_refs"))
    built_on = built_on_cycle(overrides)
    stack = manifest.get("stack") or BOOTS
    if stack != BOOTS:
        raise SystemExit(f"this run's app is {stack}, and this capture boots {BOOTS} only")
    # Resolved against the run's interface BEFORE anything boots: a mismatch is named here, not
    # discovered as a 422 halfway through seeding or a blank page on the release.
    route_testids = declared_routes(manifest, routes)
    if args.id_from:
        args.id_from = list_endpoint(args.id_from, manifest)
    requests: list[dict] = []
    if args.seed_file:
        requests, notes = plan_seed(manifest, json.loads(args.seed_file.read_text()))
        for note in notes:
            print(f"  seed: {note}")

    app = Path.home() / ".cache" / "squadops-capture" / args.cycle
    app.parent.mkdir(parents=True, exist_ok=True)
    count = reconstruct(args.project, args.cycle, args.run, app, built_on)
    print(f"reconstructed {count} files of {args.cycle}/{args.run} into {app}")

    try:
        boot(app, args.ui_port, args.api_port, args.wait)
        print(f"app up — ui :{args.ui_port}, api :{args.api_port}")
        # Straight to the backend, at its own paths (#2234). The UI port reached it only where the
        # declared path began with the dev proxy's /api: an interface with no base path declares
        # /runs, which the UI port answers from the client router, so the 2.2.1 cut's seed was a
        # 404. And the base path must come off: the backend serves /runs, never /api/runs (the
        # 1.8.2 cut's 404).
        base = (manifest.get("api") or {}).get("base_path") or ""
        id_from = backend_path(args.id_from, base) if args.id_from else ""
        if requests:
            backend = [r | {"path": backend_path(r["path"], base)} for r in requests]
            seed(args.api_port, backend, id_from)
            print(f"seeded {len(requests)} request(s) through the app's own API")
        if args.id_from:
            ident = first_id(args.api_port, id_from)
            route_testids = {r.replace("{id}", ident): t for r, t in route_testids.items()}
            routes = [(r.replace("{id}", ident), label) for r, label in routes]
        assets = RELEASES / f"v{args.version}" / "assets"
        written = shoot(args.browser, args.ui_port, routes, assets, args.width, route_testids)
    finally:
        if not args.keep_up:
            sh("docker", "rm", "-f", CONTAINER, check=False)
            remove_app_at_the_end(app)

    print(f"\n{len(written)} screenshot(s) in {assets.relative_to(REPO)}")
    print("Now run build_release_package.py WITHOUT --write, read the verdict, run counts and")
    print("check names, and only then re-run with --write (CLAUDE.md step 7).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
