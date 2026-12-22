"""The host's scripts read Prefect's key from the deploy's ``.env``, and stop without one (#3642)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[3] / "scripts" / "dev"


@pytest.fixture()
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(DEV))
    spec = importlib.util.spec_from_file_location("prefect_key", DEV / "prefect_key.py")
    loaded = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "prefect_key", loaded)
    spec.loader.exec_module(loaded)
    return loaded


def test_a_worktrees_script_reads_the_main_checkouts_key(module, tmp_path, monkeypatch):
    """Bug caught: reading the ``.env`` beside the script. A worktree has none, so the script would
    find no key on the box that holds one."""
    asked: list[Path] = []
    monkeypatch.setattr(module, "main_checkout", lambda path: asked.append(path) or tmp_path)
    (tmp_path / ".env").write_text("OTHER=x\nSQUADOPS_PREFECT_API_KEY=k1\n")

    assert module.prefect_key() == "k1"
    assert asked == [DEV.parents[1]]


@pytest.mark.parametrize("env", [None, "", "SQUADOPS_PREFECT_API_KEY=\n"])
def test_with_none_it_stops_and_names_what_writes_one(module, env, tmp_path, monkeypatch):
    """Bug caught: a request with an empty key. Prefect refuses it, and a script that reads a
    refusal as "nothing found" goes on to report a clean result."""
    monkeypatch.setattr(module, "main_checkout", lambda path: tmp_path)
    if env is not None:
        (tmp_path / ".env").write_text(env)

    with pytest.raises(SystemExit, match=r"SQUADOPS_PREFECT_API_KEY.*deploy_credentials.py ensure"):
        module.prefect_key()
