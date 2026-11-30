"""``scripts/dev/studio_read_place_map.py`` (SIP-0117 R5.39, #3332): the tree the map names,
and where the map may be written. The reads themselves are ``read_place_state``'s, tested at
the runner in ``tests/unit/remote_execution/test_roblox_studio_place_map_read.py``."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from squadops.campaigns.evaluator_trees import FileTree

DEV = Path(__file__).resolve().parents[3] / "scripts" / "dev"


def _script():
    spec = importlib.util.spec_from_file_location(
        "studio_read_place_map", DEV / "studio_read_place_map.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "game"
    (repo / "src" / "Client").mkdir(parents=True)
    (repo / "src" / "Client" / "Deck.luau").write_text("return {}\n")
    (repo / "README.md").write_text("# a game\n")
    for argv in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "baseline"],
    ):
        subprocess.run(["git", "-C", str(repo), *argv], check=True)  # fmt: skip
    return repo


def test_the_map_names_the_identity_a_campaign_gives_the_committed_tree(tmp_path):
    """Bug caught: the map named by a hash a Campaign never computes (git's tree id, or the src
    folder's alone), so every proposal's map reads as one of another tree and fails its task."""
    repo = _repo(tmp_path)

    assert (
        _script().committed_tree(repo)
        == FileTree.of(
            {"README.md": b"# a game\n", "src/Client/Deck.luau": b"return {}\n"}
        ).identity
    )


def test_a_repository_with_an_uncommitted_change_is_refused(tmp_path):
    """Bug caught: the scripts read from disk differ from the committed tree the map names, so
    the map describes a place no baseline holds."""
    repo = _repo(tmp_path)
    (repo / "src" / "Client" / "Deck.luau").write_text("return { shown = true }\n")
    script = _script()

    with pytest.raises(script.Refused, match="uncommitted changes"):
        script.committed_tree(repo)


def test_a_map_written_inside_the_repository_is_refused(tmp_path, monkeypatch, capsys):
    """The map names the place's structure, which is the product's. Bug caught: it written into
    the product's tree, where a commit would carry it and move the tree it names."""
    repo = _repo(tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["studio_read_place_map.py", str(repo), "states.json", str(repo / "map.json")]
    )

    assert _script().main() == 2
    assert "is inside the repository" in capsys.readouterr().out
    assert not (repo / "map.json").exists()
