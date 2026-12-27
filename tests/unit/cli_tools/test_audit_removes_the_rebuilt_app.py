"""The boot audit removes the app it rebuilt (#3881), and keeps the download caches beside it.

What bugs would these catch? Each audited run's whole app, its dependencies included, left under the
temporary folder for good; one left only when the audit fails, which is when it returns early; and an
app that couldn't be removed passed over in silence, or told as the audit's verdict.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_DEV = Path(__file__).resolve().parents[3] / "scripts" / "dev"
_CONTRACT = SimpleNamespace(
    skeleton=SimpleNamespace(expander="nextjs_ts"), behavioral=SimpleNamespace(probes=())
)
_DONE = SimpleNamespace(status="succeeded", diagnostics=())


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(_DEV))
    spec = importlib.util.spec_from_file_location(
        "audit_removes_the_rebuilt_app", _DEV / "audit_delivered_app.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Backend:
    """The sandbox, as far as the disk goes: an install writes into the app and into the cache."""

    fails_at: str | None = None

    def __init__(self, *, store, cache_root, **_):
        self._store, self._cache = store, cache_root

    def _reached(self, step: str) -> SimpleNamespace:
        if self.fails_at == f"{step} raises":
            raise RuntimeError("the engine went away")
        if self.fails_at == step:
            return SimpleNamespace(
                status="failed",
                exit_classification="nonzero_exit",
                diagnostics=("it broke",),
                ready=False,
                startup_diagnostics=("it broke",),
            )
        return _DONE

    async def install_dependencies(self, *, revision):
        for made in (self._store.workspace_dir(revision.cycle_id), self._cache):
            (made / "node_modules").mkdir(parents=True)
            (made / "node_modules" / "one.js").write_text("x")
        return self._reached("install")

    async def build_frontend(self, *, revision):
        return self._reached("build")

    async def start_application(self, *, revision):
        ended = self._reached("boot")
        if ended is not _DONE:
            return ended
        return SimpleNamespace(ready=True, endpoints=("http://app",), cleanup_handle="c")

    async def stop_application(self, *, revision, cleanup_handle):
        return self._reached("stop")


@pytest.fixture
def run_the_audit(audit, tmp_path, monkeypatch):
    """The audit as it is run, from ``main``, with the vault, the contract and the engine stood in."""
    capture = importlib.import_module("capture_delivered_app")
    monkeypatch.setattr(capture, "cycle_overrides", lambda project, cycle: {})
    monkeypatch.setattr(audit, "_select_deliverable", lambda *a: ({"package.json": "{}"}, "a tree"))
    monkeypatch.setattr(audit, "_declared_routes", lambda *a: ({}, {}))
    monkeypatch.setattr(audit.VerificationContract, "from_yaml", lambda text: _CONTRACT)
    monkeypatch.setattr(audit, "ContainerBackend", _Backend)
    monkeypatch.setattr(audit, "_AUDIT_ROOT", tmp_path / "audit")
    contract = tmp_path / "contract.yaml"
    contract.write_text("")

    def run(*more: str, fails_at: str | None = None) -> int:
        monkeypatch.setattr(_Backend, "fails_at", fails_at)
        argv = ["audit", "cyc_1", "run_240677fa54cf99", "--contract", str(contract), *more]
        monkeypatch.setattr(sys, "argv", argv)
        return audit.main()

    return run


@pytest.fixture
def app(tmp_path) -> Path:
    return tmp_path / "audit" / "cycles" / "audit_run_240677fa54cf"


@pytest.fixture
def cached(tmp_path) -> Path:
    return tmp_path / "audit" / "caches" / "node_modules" / "one.js"


@pytest.mark.parametrize(
    ("fails_at", "code", "verdict"),
    [
        (None, 0, "PASS"),
        ("install", 1, "FAIL install"),
        ("build", 1, "FAIL build"),
        ("boot", 1, "FAIL boot"),
    ],
)
def test_the_rebuilt_app_is_gone_whatever_the_verdict(
    run_the_audit, app, cached, capsys, fails_at, code, verdict
):
    assert run_the_audit(fails_at=fails_at) == code
    assert (app.exists(), cached.exists()) == (False, True)
    assert capsys.readouterr().out.splitlines()[-1].startswith(verdict)


@pytest.mark.parametrize("fails_at", ["build raises", "stop raises"])
def test_the_rebuilt_app_is_gone_when_the_audit_itself_breaks(run_the_audit, app, cached, fails_at):
    with pytest.raises(RuntimeError, match="the engine went away"):
        run_the_audit(fails_at=fails_at)
    assert (app.exists(), cached.exists()) == (False, True)


def test_keep_leaves_the_app_and_says_where(run_the_audit, app, capsys):
    assert run_the_audit("--keep", fails_at="build") == 1
    assert (app / "workspace" / "node_modules" / "one.js").read_text() == "x"
    assert capsys.readouterr().err == f"the rebuilt app is kept at {app}\n"


def test_an_app_that_cant_be_removed_is_named_and_the_verdict_stands(
    run_the_audit, app, capsys, monkeypatch
):
    """Its owner is another account, and the container that would remove it doesn't start."""
    capture = importlib.import_module("capture_delivered_app")

    def refused(path, ignore_errors=False):
        if not ignore_errors:
            raise PermissionError(f"not yours: {path}")

    def no_engine(*args, **_):
        raise SystemExit(f"failed: {args[0]} {args[1]}")

    monkeypatch.setattr(capture.shutil, "rmtree", refused)
    monkeypatch.setattr(capture, "sh", no_engine)

    assert run_the_audit() == 0

    said = capsys.readouterr()
    assert said.err == f"the rebuilt app stays at {app}: failed: docker run\n"
    assert said.out.splitlines()[-1].startswith("PASS")
