"""Reading revisions from git (SIP-0119 §3.5): the service's clone, and the deploy's directory."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from adapters.deploy.revisions import Revisions
from adapters.deploy.shell import Shell
from squadops.deploy.rules import MigrationKind
from squadops.ports.deploy import DeployHostError

ROW = "checks:\n- {{id: {id}, container: c, what: w, code: print(1), expect: '{expect}'}}\n"


def _git(where: Path, *args: str) -> str:
    named = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.check_output(["git", "-C", str(where), *named, *args], text=True).strip()


def _commit(where: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(text)
    _git(where, "add", "--all")
    _git(where, "commit", "--quiet", "-m", "x")
    return _git(where, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """A remote, the service's clone and the deploy's directory, with one commit on main."""
    remote = tmp_path / "remote"
    remote.mkdir()
    _git(remote, "init", "--quiet", "-b", "main")
    first = _commit(
        remote,
        {
            "infra/migrations/0001_first.sql": "-- 0001\ncreate table a ();\n",
            "scripts/dev/loaded_checks.yaml": ROW.format(id=1, expect="1"),
            "config/profiles/bootstrap/box.yaml": "squad_profile: big\n",
            "config/squad-profiles.yaml": "profiles:\n- profile_id: big\n  agents:\n"
            "  - {agent_id: a, model: m1, enabled: true}\n"
            "  - {agent_id: b, model: m2, enabled: false}\n",
        },
    )
    for name in ("clone", "deploy"):
        subprocess.check_call(["git", "clone", "--quiet", str(remote), str(tmp_path / name)])
    return (
        remote,
        first,
        Revisions(Shell(lambda: ()), clone=tmp_path / "clone", deploy=tmp_path / "deploy"),
    )


def test_main_is_read_fresh_and_a_branch_isnt_on_it(repos):
    remote, first, revisions = repos
    second = _commit(remote, {"x": "2"})
    _git(remote, "checkout", "--quiet", "-b", "side")
    side = _commit(remote, {"x": "3"})
    assert revisions.on_main_or_next(first)
    assert revisions.on_main_or_next(second), "a commit merged after the clone was made"
    assert not revisions.on_main_or_next(side)
    assert not revisions.on_main_or_next("f" * 40)


def test_a_commit_of_next_is_found_until_next_moves_away_from_it_or_goes(repos, tmp_path):
    """What the owner runs before main takes it (§6.7). A branch whose name only begins the same
    isn't it, and a commit that next has left behind is on neither."""
    remote, _, revisions = repos
    _git(remote, "checkout", "--quiet", "-b", "next-idea")
    idea = _commit(remote, {"idea": "1"})
    assert not revisions.on_main_or_next(idea)
    _git(remote, "checkout", "--quiet", "-b", "next", "main")
    batch = _commit(remote, {"batch": "a value nobody else has"})
    assert revisions.on_main_or_next(batch)
    assert revisions.published_in("a value nobody else has") == "batch"
    revisions.move_tree(batch)
    assert (tmp_path / "deploy" / "batch").exists()

    _git(remote, "reset", "--quiet", "--hard", "main")
    assert not revisions.on_main_or_next(batch), "next was moved back"
    _git(remote, "reset", "--quiet", "--hard", batch)
    assert revisions.on_main_or_next(batch)
    _git(remote, "checkout", "--quiet", "main")
    _git(remote, "branch", "--quiet", "-D", "next")
    assert not revisions.on_main_or_next(batch), "next was deleted"
    _git(remote, "branch", "--quiet", "next/idea", batch)
    assert not revisions.on_main_or_next(batch), "a branch under the name isn't next"
    assert revisions.on_main_or_next(_git(remote, "rev-parse", "main"))


def test_a_remote_that_doesnt_answer_is_an_error_and_never_a_no(repos, tmp_path):
    remote, first, revisions = repos
    remote.rename(tmp_path / "gone")
    with pytest.raises(DeployHostError, match="git fetch"):
        revisions.on_main_or_next(first)


def test_a_short_id_names_one_commit_and_nothing_else_does(repos):
    _, first, revisions = repos
    assert revisions.full_commit(first[:9]) == first
    assert revisions.full_commit("0000000") is None
    assert revisions.full_commit("--all") is None


def test_the_directory_moves_to_exactly_the_commit_and_runs_no_hook(repos, tmp_path):
    remote, first, revisions = repos
    second = _commit(remote, {"x": "2"})
    ran = tmp_path / "ran"
    hook = tmp_path / "deploy" / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {ran}\n")
    hook.chmod(0o755)
    revisions.move_tree(second)
    assert (revisions.tree().head, revisions.tree().changes) == (second, ())
    assert not ran.exists()
    (tmp_path / "deploy" / "x").write_text("by hand")
    (tmp_path / "deploy" / "new file").write_text("")
    assert set(revisions.tree().changes) == {"x", "new file"}
    with pytest.raises(DeployHostError):
        revisions.move_tree(first)


def test_what_a_move_brings_can_be_read_by_a_container_with_an_account_of_its_own(repos, tmp_path):
    """The unit's mask is the service's own (#3879). A file that only the deploy's account can read
    matches the commit, and leaves an image's `node`, or Grafana, without it."""
    remote, _, revisions = repos
    second = _commit(remote, {"infra/grafana/new/board.json": "{}", "infra/evaluator/x.mjs": "1"})
    before = os.umask(0o077)
    try:
        revisions.move_tree(second)
    finally:
        os.umask(before)
    deploy = tmp_path / "deploy" / "infra"
    assert {
        name: (deploy / name).stat().st_mode & 0o777
        for name in ("grafana/new", "grafana/new/board.json", "evaluator/x.mjs")
    } == {"grafana/new": 0o755, "grafana/new/board.json": 0o644, "evaluator/x.mjs": 0o644}


def test_a_migration_declares_its_kind_in_its_first_lines_alone(repos):
    remote, _, revisions = repos
    second = _commit(
        remote,
        {
            "infra/migrations/0002_adds.sql": "-- 0002\n-- rollback: compatible\nselect 1;\n",
            "infra/migrations/0003_drops.sql": "-- rollback: restore\nselect 1;\n",
            "infra/migrations/0004_prose.sql": "\n" * 10 + "-- rollback: compatible\n",
            "infra/migrations/0005_other.sql": "-- rollback: compatible, we think\n",
            "infra/migrations/README.md": "-- rollback: compatible\n",
        },
    )
    assert revisions.on_main_or_next(second)
    assert revisions.migration_kinds(second) == {
        "0001_first.sql": MigrationKind.UNDECLARED,
        "0002_adds.sql": MigrationKind.COMPATIBLE,
        "0003_drops.sql": MigrationKind.RESTORE,
        "0004_prose.sql": MigrationKind.UNDECLARED,
        "0005_other.sql": MigrationKind.UNDECLARED,
    }


def test_a_row_reads_as_changed_when_what_it_expects_did(repos):
    remote, first, revisions = repos
    second = _commit(
        remote,
        {
            "scripts/dev/loaded_checks.yaml": ROW.format(id=1, expect="2"),
            "scripts/dev/loaded_checks.d/7.yaml": ROW.format(id=7, expect="1"),
        },
    )
    assert revisions.on_main_or_next(second)
    before, after = revisions.check_rows(first), revisions.check_rows(second)
    assert (set(before), set(after)) == ({"1"}, {"1", "7"})
    assert before["1"] != after["1"]


def test_the_models_are_those_the_boxs_squad_runs_at_that_revision(repos):
    remote, first, revisions = repos
    assert revisions.squad_models(first, "box") == {"m1"}
    second = _commit(remote, {"config/profiles/bootstrap/box.yaml": "squad_profile: gone\n"})
    assert revisions.on_main_or_next(second)
    with pytest.raises(DeployHostError, match="'gone', which that revision doesn't have"):
        revisions.squad_models(second, "box")
