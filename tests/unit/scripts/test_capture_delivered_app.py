"""The delivered-app capture reads the run's own interface (#1665).

What bug would these catch? The three v1.8.1 cut failures, each from a seed written for one
roll's app and replayed on another's: a 422 (``location`` authored where the seed said
``meeting_location``), a 404 (the join endpoint authored as ``/participants``, not ``/join``),
and a blank page written as a screenshot (``/`` photographed on an app routed at ``/runs``).
The two manifest fixtures are the shapes of window pair 5's squad and Solo runs.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "capture_delivered_app", REPO_ROOT / "scripts" / "dev" / "capture_delivered_app.py"
)
capture = importlib.util.module_from_spec(_spec)
sys.modules["capture_delivered_app"] = capture
_spec.loader.exec_module(capture)

SEED = json.loads((REPO_ROOT / "examples" / "03_group_run" / "screenshot_seed.json").read_text())


def _manifest(location: str, join: str, optional: list[str], testids: list[str]) -> dict:
    return {
        "api": {
            "base_path": "",
            "request_shapes": {
                "RunCreate": {"required": ["title", "datetime", location], "optional": optional},
                "JoinRequest": {"required": ["name"]},
            },
            "endpoints": [
                {"method": "POST", "path": "/runs", "request": "RunCreate"},
                {"method": "GET", "path": "/runs"},
                {"method": "GET", "path": "/runs/{run_id}"},
                {"method": "POST", "path": f"/runs/{{run_id}}/{join}", "request": "JoinRequest"},
            ],
        },
        "frontend": {
            "routes": [
                {"path": "/runs", "testids": testids},
                {"path": "/runs/new", "testids": ["create-view"]},
                {"path": "/runs/:run_id", "testids": ["detail-view"]},
            ]
        },
    }


SQUAD = _manifest(
    "location", "participants", ["distance", "pace_target", "route_notes"], ["runs-view"]
)
SOLO = _manifest(
    "meeting_location",
    "join",
    ["distance", "pace_target", "route_notes", "capacity"],
    ["run-list-view"],
)


@pytest.mark.parametrize(
    ("manifest", "field", "join_path", "capacity_kept"),
    [
        (SQUAD, "location", "/runs/{id}/participants", False),
        (SOLO, "meeting_location", "/runs/{id}/join", True),
    ],
)
def test_the_committed_seed_maps_onto_each_runs_authored_interface(
    manifest, field, join_path, capacity_kept
):
    """Bug this catches: the v1.8.1 squad capture's 422 and 404, from a seed replayed verbatim
    on an app that authored different names. The committed seed file is the input."""
    requests, notes = capture.plan_seed(manifest, SEED)

    creates = [r for r in requests if r["path"] == "/runs"]
    joins = [r for r in requests if r["path"] != "/runs"]
    assert len(creates) == 3 and len(joins) == 3
    assert creates[0]["body"][field] == "Riverside Park, east gate"
    assert ("capacity" in creates[0]["body"]) is capacity_kept
    assert {r["path"] for r in joins} == {join_path}
    assert joins[0]["body"] == {"name": "Priya"}
    assert any("capacity dropped" in n for n in notes) is not capacity_kept


def test_a_required_field_the_seed_cannot_fill_is_refused_by_name():
    manifest = _manifest("venue", "participants", [], ["runs-view"])
    with pytest.raises(SystemExit, match="requires 'venue'"):
        capture.plan_seed(manifest, SEED)


def test_an_interface_that_declares_none_of_the_seeds_endpoints_is_refused():
    manifest = _manifest("location", "attendees", [], ["runs-view"])
    with pytest.raises(SystemExit, match="member action endpoints"):
        capture.plan_seed(manifest, SEED)


def test_the_old_request_list_seed_is_refused():
    with pytest.raises(SystemExit, match="pre-#1665 request list"):
        capture.plan_seed(SQUAD, [{"method": "POST", "path": "/runs", "body": {}}])


def test_an_undeclared_route_is_refused_before_anything_boots(monkeypatch):
    """Wiring, entered at ``main``. Bug this catches: the v1.8.1 blank run-list shot at ``/``
    on an app routed at ``/runs``, found only after booting and photographing."""
    monkeypatch.setattr(capture, "load_manifest", lambda project, cycle, plan_refs=None: SQUAD)
    monkeypatch.setattr(capture, "cycle_row", lambda project, cycle: {})
    monkeypatch.setattr(capture, "reconstruct", lambda *a: pytest.fail("reconstructed"))
    monkeypatch.setattr(capture, "boot", lambda *a: pytest.fail("booted"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["capture", "--cycle", "c", "--run", "r", "--version", "1.8.2", "--route", "/:run-list"],
    )
    with pytest.raises(SystemExit, match=r"route\(s\) \['/'\] are not declared"):
        capture.main()


def test_a_detail_route_matches_its_declared_parameter_form():
    assert capture.declared_routes(SQUAD, [("/runs/{id}", "detail")]) == {
        "/runs/{id}": ["detail-view"]
    }


@pytest.mark.parametrize(
    ("rendered", "written"),
    [({"runs-view", "run-row"}, True), (set(), False), ({"app-error"}, False)],
)
def test_a_screenshot_is_written_only_when_its_view_rendered(
    tmp_path, monkeypatch, rendered, written
):
    """Bug this catches: a page that rendered nothing (or only an error boundary) written as a
    screenshot whose filename promises the run list."""
    monkeypatch.setattr(capture.Path, "home", lambda: tmp_path)

    def fake_chromium(cmd, **kwargs):
        target = next(a for a in cmd if a.startswith("--screenshot=")).split("=", 1)[1]
        Path(target).write_bytes(b"png")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(capture.subprocess, "run", fake_chromium)
    monkeypatch.setattr(capture, "rendered_testids", lambda browser, port, route: rendered)
    monkeypatch.setattr(capture, "REPO", tmp_path)
    assets = tmp_path / "assets"
    routes = [("/runs", "delivered-app-run-list")]

    if written:
        out = capture.shoot("chromium", 5199, routes, assets, 1180, {"/runs": ["runs-view"]})
        assert [p.name for p in out] == ["delivered-app-run-list.png"]
    else:
        with pytest.raises(SystemExit, match="rendered none of its view's test ids"):
            capture.shoot("chromium", 5199, routes, assets, 1180, {"/runs": ["runs-view"]})
        assert not (assets / "delivered-app-run-list.png").exists()


BEHIND_API = {**SQUAD, "api": {**SQUAD["api"], "base_path": "/api"}}


def test_the_committed_seed_maps_onto_an_interface_behind_a_base_path():
    """Bug this catches: the committed seed names ``POST /runs``; an interface declaring
    ``base_path: /api`` keys its endpoints ``POST /api/runs``, so the seed matched nothing and the
    1.8.2 cut's capture refused before it booted."""
    requests, _ = capture.plan_seed(BEHIND_API, SEED)
    paths = {r["path"] for r in requests}
    assert paths == {"/api/runs", "/api/runs/{id}/participants"}


@pytest.mark.parametrize(
    ("manifest", "id_from"),
    [(BEHIND_API, "/api/runs"), (BEHIND_API, "/runs"), (SQUAD, "/runs")],
    ids=["base path /api", "base path /api, left out", "no base path"],
)
def test_seed_requests_reach_the_backend_at_its_own_paths_whatever_the_base_path(
    monkeypatch, tmp_path, manifest, id_from
):
    """Wiring, entered at ``main``. Bugs this catches: the 1.8.2 cut's, seed requests sent to the
    backend with ``/api/runs``, which it does not serve (the dev proxy strips ``/api``); and the
    2.2.1 cut's (#2234), an interface with no base path seeded through the UI port at ``/runs``,
    which the client router answers, so the seed was a 404; and ``--id-from /runs``, the form the
    release procedure shows, refused on every app behind ``/api``."""
    seen: list[str] = []

    class _Resp:
        status = 201

        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _urlopen(req, timeout=0):
        url = req if isinstance(req, str) else req.full_url
        seen.append(url)
        return _Resp(b'[{"id": "run-1"}]')

    monkeypatch.setattr(capture, "load_manifest", lambda project, cycle, plan_refs=None: manifest)
    monkeypatch.setattr(capture, "cycle_row", lambda project, cycle: {})
    monkeypatch.setattr(capture, "reconstruct", lambda *a: 0)
    monkeypatch.setattr(capture, "boot", lambda *a: None)
    monkeypatch.setattr(capture, "shoot", lambda *a, **k: [])
    monkeypatch.setattr(capture, "sh", lambda *a, **k: "")
    monkeypatch.setattr(capture.urllib.request, "urlopen", _urlopen)
    monkeypatch.setattr(capture.Path, "home", lambda: tmp_path)
    seed_file = REPO_ROOT / "examples" / "03_group_run" / "screenshot_seed.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "capture",
            "--cycle",
            "c",
            "--run",
            "r",
            "--version",
            "1.8.2",
            "--seed-file",
            str(seed_file),
            "--id-from",
            id_from,
            "--route",
            "/runs/{id}:detail",
            "--ui-port",
            "5199",
            "--api-port",
            "8099",
        ],
    )

    assert capture.main() == 0
    assert seen, "nothing was seeded"
    assert all(u.startswith("http://localhost:8099/runs") for u in seen), seen
    assert not any(":5199" in u for u in seen)


@pytest.mark.parametrize(
    ("manifest", "id_from", "refusal"),
    [
        ({**BEHIND_API, "stack": "nextjs_ts"}, "/runs", "this run's app is nextjs_ts"),
        (BEHIND_API, "/races", r"/races is not an endpoint .*'/api/runs'"),
        (BEHIND_API, "/api/v2/runs", r"/api/v2/runs is not an endpoint .*'/api/runs'"),
    ],
    ids=["a stack it can't boot", "an endpoint that isn't there", "another base path"],
)
def test_what_it_cannot_photograph_is_named_before_anything_boots(
    monkeypatch, manifest, id_from, refusal
):
    """Entered at ``main``. Bug caught: a Next.js run, or a list named wrongly, refused as "not a GET
    endpoint this run declares", with nothing to say what this capture boots or what the run has."""
    monkeypatch.setattr(capture, "load_manifest", lambda project, cycle, plan_refs=None: manifest)
    monkeypatch.setattr(capture, "cycle_row", lambda project, cycle: {})
    monkeypatch.setattr(capture, "boot", lambda *a: pytest.fail("it booted the app"))
    argv = ["--cycle", "c", "--run", "r", "--version", "1.8.2", "--id-from", id_from]
    monkeypatch.setattr(sys, "argv", ["capture", *argv, "--route", "/runs/{id}:detail"])

    with pytest.raises(SystemExit, match=refusal):
        capture.main()


@pytest.mark.parametrize(
    ("path", "base", "backend"),
    [
        ("/api/runs/{id}/join", "/api", "/runs/{id}/join"),
        ("/api", "/api", "/"),
        ("/apis/runs", "/api", "/apis/runs"),
        ("/runs", "", "/runs"),
    ],
)
def test_the_base_path_comes_off_only_as_a_whole_segment(path, base, backend):
    assert capture.backend_path(path, base) == backend


def _stored(vault: Path, cycle: str, run: str, art_id: str, name: str, body: str, **meta) -> None:
    d = vault / "group_run" / cycle / run / art_id
    (d / name).parent.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(body)
    (d / "metadata.json").write_text(json.dumps({"artifact_id": art_id, "filename": name, **meta}))


def test_a_campaign_increment_is_rebuilt_from_its_accepted_tree_not_its_runs_stubs(
    tmp_path, monkeypatch
):
    """Bug caught (#2000, the 2.0.0 cut): increments 1 and 2 photographed as a page reading only
    "RunList". The increment's run holds the scaffold's stub for a view its change did not touch;
    the accepted tree names the real one, stored by an earlier cycle."""
    vault = tmp_path / "artifacts"
    monkeypatch.setattr(capture, "VAULT", vault)
    _stored(vault, "cyc_cal", "run_c", "art_real", "frontend/src/views/RunList.jsx", "REAL")
    _stored(vault, "cyc_inc", "run_i", "art_stub", "frontend/src/views/RunList.jsx", "STUB")
    tree = {"frontend/src/views/RunList.jsx": "art_real"}
    _stored(
        vault,
        "cyc_inc",
        "run_i",
        "art_tree",
        "accepted_tree.json",
        json.dumps(tree),
        artifact_type="accepted_tree",
    )

    out = tmp_path / "app"
    count = capture.reconstruct("group_run", "cyc_inc", "run_i", out)

    assert count == 1
    assert (out / "frontend/src/views/RunList.jsx").read_text() == "REAL"


def test_an_accepted_tree_naming_an_artifact_the_vault_lacks_is_refused_by_name(
    tmp_path, monkeypatch
):
    """Bug caught: a partial tree booted and photographed, with the missing file silently absent."""
    vault = tmp_path / "artifacts"
    monkeypatch.setattr(capture, "VAULT", vault)
    tree = {"backend/routes.py": "art_gone"}
    _stored(
        vault,
        "cyc_inc",
        "run_i",
        "art_tree",
        "accepted_tree.json",
        json.dumps(tree),
        artifact_type="accepted_tree",
    )

    with pytest.raises(SystemExit, match="backend/routes.py"):
        capture.reconstruct("group_run", "cyc_inc", "run_i", tmp_path / "app")


# --------------------------------------------------------------------------- #
# #2008: a reference increment stores no manifest, and its run holds stubs
# --------------------------------------------------------------------------- #


def _artifact(vault, cycle, run, art_id, filename, content, created, *, seeded=False):
    d = vault / "group_run" / cycle / run / art_id if run else vault / "group_run" / cycle / art_id
    (d / filename).parent.mkdir(parents=True, exist_ok=True)
    (d / filename).write_text(content)
    meta = {
        "artifact_id": art_id,
        "project_id": "group_run",
        "artifact_type": "interface_manifest" if filename.endswith(".yaml") else "source",
        "filename": filename,
        "content_hash": "h",
        "size_bytes": len(content),
        "media_type": "text/plain",
        "created_at": created,
        "cycle_id": cycle,
        "run_id": run,
        "metadata": {"scaffold_seeded": True} if seeded else {},
        "vault_uri": str((d / filename).relative_to(vault.parent.parent)),
    }
    for field in ("promotion_status", "system_prompt_bundle_hash", "request_template_id"):
        meta[field] = None
    for field in ("system_fragment_ids", "system_fragment_versions", "capability_supplement_ids"):
        meta[field] = []
    for field in ("request_template_version", "request_render_hash", "full_invocation_bundle_hash"):
        meta[field] = None
    meta["prompt_environment"] = None
    (d / "metadata.json").write_text(json.dumps(meta))


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "data" / "artifacts"
    monkeypatch.setattr(capture, "VAULT", root)
    monkeypatch.setattr(capture, "MAIN", tmp_path)
    return root


def test_a_reference_cycles_manifest_is_the_seeded_one_its_plan_refs_name(vault):
    """Bug caught: the v2.0.1 cut's "no interface_manifest.yaml stored" for the reference build
    half, whose candidate manifest was ingested before the cycle existed and stored unattached."""
    _artifact(vault, "_unattached", None, "art_cand", "interface_manifest.yaml", "api: {}\n", "t1")
    _artifact(vault, "cyc_ref", "run_impl", "art_src", "backend/main.py", "app\n", "t2")

    assert capture.load_manifest("group_run", "cyc_ref", ["art_cand", "art_cr"]) == {"api": {}}
    with pytest.raises(SystemExit, match="none named by its plan_artifact_refs"):
        capture.load_manifest("group_run", "cyc_ref", ["art_cr"])


def test_a_cycle_built_on_an_accepted_one_is_photographed_whole_never_its_stubs(vault, tmp_path):
    """#2008, #2000's shape on a reference increment: its run holds the view it changed and a
    scaffold stub for one it did not. Bug caught: the latest-per-filename tree photographing the
    stub page; the composed tree keeps the accepted view and takes the changed one."""
    _artifact(vault, "cyc_base", "run_b", "art_list", "src/List.jsx", "accepted list\n", "t1")
    _artifact(vault, "cyc_base", "run_b", "art_det", "src/Detail.jsx", "accepted detail\n", "t1")
    _artifact(
        vault, "cyc_ref", "run_r", "art_stub", "src/List.jsx", "FILL SLOT\n", "t2", seeded=True
    )
    _artifact(vault, "cyc_ref", "run_r", "art_new", "src/Detail.jsx", "capacity detail\n", "t3")
    out = tmp_path / "app"

    count = capture.reconstruct("group_run", "cyc_ref", "run_r", out, built_on="cyc_base")

    assert count == 2
    assert (out / "src/List.jsx").read_text() == "accepted list\n"
    assert (out / "src/Detail.jsx").read_text() == "capacity detail\n"


# --------------------------------------------------------------------------- #
# #3881: the rebuilt app is removed as the capture ends
# --------------------------------------------------------------------------- #


@pytest.fixture
def run_the_capture(tmp_path, monkeypatch):
    """The capture as it is run, from ``main``, up to the engine and the browser. ``said`` is each
    command it gives the engine, with whether the app was there at that moment."""
    app = tmp_path / ".cache" / "squadops-capture" / "cyc_1"
    said: list[tuple[str, bool]] = []

    def rebuilt(*args):
        (app / "frontend").mkdir(parents=True)
        (app / "frontend" / "main.jsx").write_text("x")
        return 1

    def engine(*args, check=True):
        said.append((" ".join(args), app.exists()))
        return ""

    def run(*more: str, fails_at: str | None = None, engine=engine) -> int:
        def step(name: str, answer=None):
            def reached(*args, **kwargs):
                if name == fails_at:
                    raise SystemExit(f"the {name} failed")
                return answer

            return reached

        monkeypatch.setattr(capture, "load_manifest", lambda *a: SQUAD)
        monkeypatch.setattr(capture, "cycle_row", lambda *a: {})
        monkeypatch.setattr(capture, "reconstruct", rebuilt)
        monkeypatch.setattr(capture, "boot", step("boot"))
        monkeypatch.setattr(capture, "shoot", step("photograph", []))
        monkeypatch.setattr(capture, "sh", engine)
        monkeypatch.setattr(capture.Path, "home", lambda: tmp_path)
        argv = ["--cycle", "cyc_1", "--run", "r", "--version", "1.8.2", "--route", "/runs:list"]
        monkeypatch.setattr(sys, "argv", ["capture", *argv, *more])
        return capture.main()

    run.app, run.said = app, said
    return run


@pytest.mark.parametrize("fails_at", [None, "boot", "photograph"])
def test_the_rebuilt_app_goes_once_its_container_has_whatever_happened(run_the_capture, fails_at):
    """Bugs caught: every captured app kept for good; one kept only when the capture fails, a boot
    that never came up included; and the files taken from under a container that still serves them."""
    if fails_at is None:
        assert run_the_capture() == 0
    else:
        with pytest.raises(SystemExit, match=f"the {fails_at} failed"):
            run_the_capture(fails_at=fails_at)
    assert not run_the_capture.app.exists()
    assert run_the_capture.said == [(f"docker rm -f {capture.CONTAINER}", True)]


@pytest.mark.parametrize("fails_at", [None, "boot"])
def test_keep_up_leaves_the_container_and_the_files_it_serves(run_the_capture, fails_at):
    if fails_at is None:
        assert run_the_capture("--keep-up") == 0
    else:
        with pytest.raises(SystemExit):
            run_the_capture("--keep-up", fails_at=fails_at)
    assert (run_the_capture.app / "frontend" / "main.jsx").read_text() == "x"
    assert run_the_capture.said == []


@pytest.mark.parametrize("the_engine_removes_it", [True, False])
def test_files_that_this_account_cant_remove_are_removed_as_they_were_made_or_named(
    run_the_capture, monkeypatch, capsys, the_engine_removes_it
):
    """The container writes as root, so the account that ran the capture can't delete all of it. Bugs
    caught: what is left passed over in silence, and an error about it told in place of the failure
    that the capture ended with."""
    remove = capture.shutil.rmtree

    def not_ours(path, ignore_errors=False):
        raise PermissionError(f"not yours: {path}")

    def engine(*args, check=True):
        if args[1] == "run":
            assert args[-3:] == ("rm", "-rf", "/x/cyc_1")
            if not the_engine_removes_it:
                raise SystemExit("failed: docker run")
            remove(run_the_capture.app)
        return ""

    monkeypatch.setattr(capture.shutil, "rmtree", not_ours)

    with pytest.raises(SystemExit, match="the photograph failed"):
        run_the_capture(fails_at="photograph", engine=engine)

    app = run_the_capture.app
    assert app.exists() is not the_engine_removes_it
    assert capsys.readouterr().err == (
        "" if the_engine_removes_it else f"the rebuilt app stays at {app}: failed: docker run\n"
    )


def test_an_app_that_was_only_partly_copied_isnt_left(vault, tmp_path, monkeypatch):
    """A disk that fills, or a stop by hand, while the files are copied out of the vault."""
    for name in ("one", "two"):
        _artifact(vault, "cyc_1", "run_1", f"art_{name}", f"src/{name}.jsx", "x\n", "t1")
    out, copy = tmp_path / "app", capture.shutil.copy2

    def fills_up(source, dest):
        if any(out.rglob("*.jsx")):
            raise OSError(28, "No space left on device")
        return copy(source, dest)

    monkeypatch.setattr(capture.shutil, "copy2", fills_up)

    with pytest.raises(OSError, match="No space left"):
        capture.reconstruct("group_run", "cyc_1", "run_1", out)
    assert not out.exists()
