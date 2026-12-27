"""The worktree hygiene sweep (1.8.2 plan §3.2 item 9), on a fixture of the 2026-09-24 cleanup.

What bug would these catch? The cleanup's two risks: removing a worktree whose gitignored
``var/`` held the only copy of a line's records (1.7.4 and 1.7.5 were one command from gone),
and removing work that was not merged. A squash-merged branch is off main's history, so a sweep
that judges by ancestry alone either keeps everything or, loosened, deletes live work.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "worktree_hygiene", REPO_ROOT / "scripts" / "dev" / "worktree_hygiene.py"
)
hygiene = importlib.util.module_from_spec(_spec)
sys.modules["worktree_hygiene"] = hygiene  # dataclasses resolve annotations via it
_spec.loader.exec_module(hygiene)


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(cwd: Path, name: str) -> str:
    (cwd / name).write_text(name)
    _git("add", name, cwd=cwd)
    _git("commit", "-q", "-m", name, cwd=cwd)
    return _git("rev-parse", "HEAD", cwd=cwd)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture(autouse=True)
def nothing_is_in_use(monkeypatch, request):
    """The machine's own processes and containers are no part of a fixture. A test of the reading
    itself is marked by asking for ``the_real_reading``."""
    if "the_real_reading" not in request.fixturenames:
        monkeypatch.setattr(hygiene, "read_uses", lambda: [])


@pytest.fixture
def the_real_reading(tmp_path, monkeypatch):
    """Real ``lsof``; ``docker`` answers with what the returned function was given."""
    if shutil.which("lsof") is None:
        pytest.skip("lsof isn't installed")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    def containers(*shown: dict, rc: int = 0) -> None:
        (bin_dir / "shown.json").write_text(json.dumps(list(shown)))
        docker = bin_dir / "docker"
        docker.write_text(
            f'#!/bin/sh\n[ "$1" = ps ] && {{ echo {"id" if shown else ""}; exit {rc}; }}\n'
            f"cat {bin_dir / 'shown.json'}\n"
        )
        docker.chmod(0o755)

    containers()
    monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    return containers


@pytest.fixture
def cleanup(tmp_path):
    """The 2026-09-24 shape in miniature. A driver worktree holds records the main checkout
    lacks, one that differs and one it shares. Merged, open, dirty and run-on worktrees sit
    beside it, one holds a real data/, and there are stale branches of each kind."""
    main = tmp_path / "squad-ops"
    main.mkdir()
    _git("init", "-q", "-b", "main", cwd=main)
    (main / ".gitignore").write_text("var/\ndata/\n__pycache__/\n")
    _git("add", ".gitignore", cwd=main)
    _git("commit", "-q", "-m", "init", cwd=main)
    sets = "verification_sets/1-7-4-fastapi-react"
    _write(main / "var" / sets / "roll-01.json", "shared")
    _write(main / "var" / sets / "roll-02.json", "main's copy")

    def add(name: str, *, branch: str | None = None) -> Path:
        path = tmp_path / name
        where = ["-b", branch, str(path)] if branch else ["--detach", str(path), "main"]
        _git("worktree", "add", "-q", *where, cwd=main)
        return path

    driver = add("driver-1-7-4")
    _write(driver / "var" / sets / "roll-01.json", "shared")
    _write(driver / "var" / sets / "roll-02.json", "the driver's copy")
    _write(driver / "var" / sets / "roll-03.json", "only here")
    _write(driver / "var" / sets / ".head_pin", "abc1234")
    _write(driver / "__pycache__" / "x.pyc", "disposable")

    heads: dict[str, str] = {}
    for name, branch in (
        ("feat-merged", "feature/merged"),
        ("feat-open", "feature/open"),
        ("feat-dirty", "feature/dirty"),
        ("feat-late", "feature/late"),
    ):
        wt = add(name, branch=branch)
        heads[branch] = _commit(wt, f"{name}.txt")
    (tmp_path / "feat-dirty" / "notes.txt").write_text("unsaved")
    heads["feature/late@pr"] = heads["feature/late"]
    heads["feature/late"] = _commit(tmp_path / "feat-late", "after-the-merge.txt")
    _write(add("deploy-copy") / "data" / "artifacts" / "a.json", "{}")

    for branch in ("old/merged-pr", "old/ancestor", "old/unmerged", "old/closed"):
        _git("branch", branch, "main", cwd=main)
    for branch in ("old/merged-pr", "old/unmerged", "old/closed"):
        _git("switch", "-q", branch, cwd=main)
        heads[branch] = _commit(main, f"{branch.replace('/', '-')}.txt")
    _git("switch", "-q", "main", cwd=main)

    prs = {
        "feature/merged": hygiene.PullRequest(1, "MERGED", heads["feature/merged"]),
        "feature/open": hygiene.PullRequest(2, "OPEN", heads["feature/open"]),
        "feature/dirty": hygiene.PullRequest(3, "MERGED", heads["feature/dirty"]),
        "feature/late": hygiene.PullRequest(4, "MERGED", heads["feature/late@pr"]),
        "old/merged-pr": hygiene.PullRequest(5, "MERGED", heads["old/merged-pr"]),
        "old/closed": hygiene.PullRequest(6, "CLOSED", heads["old/closed"]),
    }
    return main, tmp_path, prs.get


def _worktrees(main: Path) -> set[str]:
    return {w.path.name for w in hygiene.list_worktrees(main)}


def _branches(main: Path) -> set[str]:
    return set(_git("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=main).split())


def test_apply_reproduces_the_cleanup(cleanup, tmp_path):
    """The whole sweep, entered at ``main`` as the operator runs it. Bug this catches: a
    worktree removed before its records exist elsewhere, a differing record overwritten in the
    main checkout, or unmerged work swept with the merged."""
    main, root, lookup = cleanup
    archive = tmp_path / "archive"
    sets = Path("verification_sets/1-7-4-fastapi-react")

    rc = hygiene.main(["--apply", "--archive-root", str(archive)], cwd=main, pr_lookup=lookup)

    assert rc == 0
    var = main / "var" / sets
    assert (var / "roll-03.json").read_text() == "only here"
    assert (var / ".head_pin").read_text() == "abc1234"
    assert (var / "roll-02.json").read_text() == "main's copy"
    assert (var / "roll-02.driver-1-7-4.json").read_text() == "the driver's copy"
    kept = archive / "driver-1-7-4-var" / sets
    assert {p.name: p.read_text() for p in kept.iterdir()} == {
        "roll-01.json": "shared",
        "roll-02.json": "the driver's copy",
        "roll-03.json": "only here",
        ".head_pin": "abc1234",
    }
    assert _worktrees(main) == {"feat-open", "feat-dirty", "feat-late", "deploy-copy"}
    assert _branches(main) == {
        "main",
        "feature/open",
        "feature/dirty",
        "feature/late",
        "old/unmerged",
        "old/closed",
    }


def test_the_preview_names_every_reason_and_changes_nothing(cleanup, capsys):
    """Bug this catches: a preview that acts, or one that says "keep" without the reason a
    person needs to decide what to do by hand."""
    main, _, lookup = cleanup
    before = (_worktrees(main), _branches(main), sorted((main / "var").rglob("*")))

    assert hygiene.main([], cwd=main, pr_lookup=lookup) == 0

    assert (_worktrees(main), _branches(main), sorted((main / "var").rglob("*"))) == before
    out = capsys.readouterr().out
    for expected in (
        "PR #2 is open",
        "uncommitted work in 1 paths",
        "PR #4 merged, but the branch has commits it did not carry",
        "a real data/ with 1 files",
        "PR #6 closed unmerged",
        "no PR, and its head is not on main",
        "no PR; its head is on main",
        "4 files; 2 missing from the main checkout, 1 differ",
    ):
        assert expected in out, expected


def test_a_record_that_cannot_be_placed_keeps_the_worktree(cleanup, tmp_path, capsys):
    """Bug this catches: removal after a failed preservation. An archive that already holds a
    different file under the same name must not be overwritten, and the worktree must stay."""
    main, root, lookup = cleanup
    archive = tmp_path / "archive"
    _write(archive / "driver-1-7-4-var/verification_sets/1-7-4-fastapi-react/roll-03.json", "other")

    rc = hygiene.main(["--apply", "--archive-root", str(archive)], cwd=main, pr_lookup=lookup)

    assert rc == 1
    assert "driver-1-7-4" in _worktrees(main)
    assert "roll-03.json exists and differs" in capsys.readouterr().out


def test_an_archive_inside_a_checkout_is_refused(cleanup):
    """Bug this catches: an archive under the main checkout's ``var/``, which ``git clean -X``
    removes along with the records it was meant to back up."""
    main, _, lookup = cleanup
    with pytest.raises(SystemExit, match="is inside the checkout"):
        hygiene.main(
            ["--apply", "--archive-root", str(main / "var" / "archive")],
            cwd=main,
            pr_lookup=lookup,
        )
    assert "driver-1-7-4" in _worktrees(main)


def test_apply_without_an_archive_root_is_refused(cleanup):
    main, _, lookup = cleanup
    with pytest.raises(SystemExit):
        hygiene.main(["--apply"], cwd=main, pr_lookup=lookup)


@pytest.mark.parametrize(
    ("prs", "expected"),
    [
        ([], None),
        (
            [
                {"number": 9, "state": "MERGED", "headRefOid": "a"},
                {"number": 7, "state": "OPEN", "headRefOid": "b"},
            ],
            hygiene.PullRequest(7, "OPEN", "b"),
        ),
        (
            [
                {"number": 3, "state": "MERGED", "headRefOid": "a"},
                {"number": 8, "state": "CLOSED", "headRefOid": "c"},
            ],
            hygiene.PullRequest(8, "CLOSED", "c"),
        ),
    ],
)
def test_an_open_pr_outranks_a_newer_closed_one(prs, expected):
    """Bug this catches: a branch name reused for new work after its first PR merged, judged by
    the old merged PR and swept while the new one is open."""
    assert hygiene.pick_pr(prs) == expected


def test_a_failed_pr_lookup_refuses_rather_than_guessing(monkeypatch, tmp_path):
    """Bug this catches: gh unavailable read as "no PR", which turns every squash-merged
    branch into "not on main" at best and, if ancestry were loosened, live work into "merged"."""
    monkeypatch.setattr(
        hygiene.subprocess,
        "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout="", stderr="auth required"),
    )
    with pytest.raises(SystemExit, match="auth required"):
        hygiene.gh_pr_lookup(tmp_path)("feature/x")


def test_an_applied_run_records_its_verdict_beside_the_release(cleanup, tmp_path):
    """Cut step 8's record (#1957), entered at ``main`` as the cut runs it. Bug caught: a record
    that omits a problem the run left, so the release check reads a finished cut that is not."""
    import yaml

    main, _, lookup = cleanup
    archive = tmp_path / "archive"
    _write(archive / "driver-1-7-4-var/verification_sets/1-7-4-fastapi-react/roll-03.json", "other")

    rc = hygiene.main(
        ["--apply", "--archive-root", str(archive), "--record-release", "v2.1.0"],
        cwd=main,
        pr_lookup=lookup,
    )

    record = yaml.safe_load(
        (main / "site/content/releases/v2.1.0/housekeeping.yaml").read_text(encoding="utf-8")
    )
    assert rc == 1
    assert record["tag"] == "v2.1.0"
    assert [p for p in record["problems"] if "roll-03.json exists and differs" in p]
    assert "old/merged-pr" in record["branches_deleted"]


def test_recording_a_release_needs_an_applied_run(cleanup):
    main, _, lookup = cleanup
    with pytest.raises(SystemExit):
        hygiene.main(["--record-release", "v2.1.0"], cwd=main, pr_lookup=lookup)
    assert not (main / "site").exists()


def test_the_cuts_page_evidence_purge_is_recorded_with_its_count(cleanup, tmp_path):
    """SIP-0113 §10p ruling 8 (#2564): cut step 8 records how many scenarios' evidence the purge
    removed, which ``check_release_packages.py`` asks of every release from 2.4.0. Bug caught: the
    count dropped between the flag and the record."""
    import yaml

    main, _, lookup = cleanup

    hygiene.main(
        ["--apply", "--archive-root", str(tmp_path / "archive"), "--record-release", "v2.4.0",
         "--evidence-purged", "7"],
        cwd=main, pr_lookup=lookup,
    )  # fmt: skip

    record = yaml.safe_load(
        (main / "site/content/releases/v2.4.0/housekeeping.yaml").read_text(encoding="utf-8")
    )
    assert record["scenario_evidence_purged"] == 7


@pytest.mark.parametrize(
    "argv",
    [["--evidence-purged", "3"], ["--apply", "--archive-root", "/x", "--record-release", "v2.4.0",
                                  "--evidence-purged", "-1"]],
    ids=["without-a-record", "a-negative-count"],
)  # fmt: skip
def test_a_purge_count_is_refused_without_a_record_or_below_zero(cleanup, argv):
    main, _, lookup = cleanup
    with pytest.raises(SystemExit):
        hygiene.main(argv, cwd=main, pr_lookup=lookup)
    assert not (main / "site").exists()


def test_a_worktree_another_tool_keeps_elsewhere_is_kept_and_named(cleanup, tmp_path, capsys):
    """#2751: git lists every worktree of the repository, wherever it lives. Another tool keeps
    one detached on main under ``~/.config``, and the sweep read it as finished work and marked it
    for removal, which the cut's ``--apply`` would have done. Bug caught: a worktree outside the
    checkout's roots (beside it, or ``.claude/worktrees/``) judged at all."""
    main, _, prs = cleanup
    elsewhere = tmp_path / "config" / "tool" / "reviewed"
    elsewhere.parent.mkdir(parents=True)
    _git("worktree", "add", "-q", "--detach", str(elsewhere), "main", cwd=main)
    nested = main / ".claude" / "worktrees" / "agent-done"
    _git("worktree", "add", "-q", "--detach", str(nested), "main", cwd=main)

    trees, _ = hygiene.survey(main, prs)
    found = {f.worktree.path.name: f for f in trees}

    assert found["reviewed"].remove is False
    assert found["reviewed"].reason.startswith("outside this checkout's worktree roots")
    # A checkout's own agent worktree, detached on main, is still judged and removed.
    assert found["agent-done"].remove is True


def test_a_worktree_on_which_nothing_has_begun_is_kept(cleanup, tmp_path):
    """Found by the first preview of 2026-12-27: a worktree made minutes earlier for new work sat
    on main's commit with no PR yet, and read as finished. Bug caught: the folder removed from
    under whoever is about to work in it."""
    main, root, prs = cleanup
    _git("worktree", "add", "-q", "-b", "feature/new", str(root / "feat-new"), "main", cwd=main)

    assert (
        hygiene.main(["--apply", "--archive-root", str(tmp_path / "a")], cwd=main, pr_lookup=prs)
        == 0
    )

    assert "feat-new" in _worktrees(main)
    assert "feature/new" in _branches(main)


@pytest.mark.parametrize(
    "stray",
    [".env", "notes/plan.md", "__pycache__/.env", ".mypy_cache/3.12/keep.txt"],
    ids=["settings", "a-note", "settings-among-the-bytecode", "a-note-among-the-types"],
)
def test_an_ignored_file_that_nothing_makes_again_keeps_the_worktree(cleanup, tmp_path, stray):
    """``git worktree remove`` deletes ignored files without a word, and ``git status`` doesn't show
    them. Bug caught: a settings file or a note gone with its worktree, also when it lies in a
    folder that is a cache by its name."""
    main, root, prs = cleanup
    (main / ".git" / "info" / "exclude").write_text(".env\nnotes/\n.mypy_cache/\n")
    _write(root / "feat-merged" / stray, "only here")

    trees, _ = hygiene.survey(main, prs)
    found = {f.worktree.path.name: f for f in trees}["feat-merged"]
    hygiene.main(["--apply", "--archive-root", str(tmp_path / "a")], cwd=main, pr_lookup=prs)

    assert found.reason == f"PR #1 merged, but 1 ignored files that aren't caches: {stray}"
    assert (root / "feat-merged" / stray).read_text() == "only here"


def test_the_caches_python_writes_dont_keep_a_worktree(cleanup):
    main, root, prs = cleanup
    (main / ".git" / "info" / "exclude").write_text(".*_cache/\n*.egg-info/\n")
    for cache in (
        "src/__pycache__/a.cpython-312.pyc",
        ".pytest_cache/v/cache/nodeids",
        ".pytest_cache/CACHEDIR.TAG",
        ".ruff_cache/0.17.1/1234567890",
        ".mypy_cache/3.12/a/b.data.json",
        ".mypy_cache/3.12/cache.db-wal",
        "squadops.egg-info/SOURCES.txt",
    ):
        _write(root / "feat-merged" / cache, "made again")

    trees, _ = hygiene.survey(main, prs)

    assert {f.worktree.path.name: f.remove for f in trees}["feat-merged"] is True


def test_a_process_elsewhere_with_a_file_open_inside_keeps_the_worktree(
    cleanup, tmp_path, the_real_reading, capsys
):
    """The outside review of 2026-12-27 removed a worktree under a live process: its working
    directory was elsewhere, and only that was asked. Bug caught: that reading."""
    main, root, prs = cleanup
    held = root / "feat-merged" / "__pycache__" / "held.pyc"
    _write(held, "open")
    reader = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys; f = open(sys.argv[1]); print('up', flush=True); input()",
            str(held),
        ],
        cwd="/",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        assert reader.stdout.readline() == b"up\n"
        hygiene.main(["--retire", "feature/merged"], cwd=main, pr_lookup=prs)
        assert f"in use by process {reader.pid}" in capsys.readouterr().out
        assert held.exists()
    finally:
        reader.communicate(b"\n", timeout=10)

    hygiene.main(["--retire", "feature/merged"], cwd=main, pr_lookup=prs)
    assert "feat-merged" not in _worktrees(main)


@pytest.mark.parametrize("held_by", ["a mount", "its compose project"])
def test_a_container_keeps_the_worktree_it_mounts_or_was_started_from(
    cleanup, the_real_reading, held_by
):
    main, root, prs = cleanup
    inside = str(root / "feat-merged" / "config")
    the_real_reading(
        {
            "Name": "/an-app",
            "Mounts": [{"Source": inside}] if held_by == "a mount" else [],
            "Config": {
                "Labels": {"com.docker.compose.project.working_dir": inside}
                if held_by == "its compose project"
                else None
            },
        }
    )

    found = {f.worktree.path.name: f for f in hygiene.survey(main, prs)[0]}

    assert found["feat-merged"].reason == "PR #1 merged, but in use by container an-app"
    assert found["driver-1-7-4"].remove is True


def test_a_reading_that_fails_is_not_a_reading_of_nothing(cleanup, the_real_reading):
    """Bug caught: Docker's failed list taken for "no containers", and a mounted folder removed."""
    main, _, prs = cleanup
    the_real_reading(rc=1)

    found = {f.worktree.path.name: f for f in hygiene.survey(main, prs)[0]}

    assert found["feat-merged"].remove is False
    assert "couldn't be read" in found["feat-merged"].reason


def test_what_came_into_use_after_the_survey_is_kept(cleanup, tmp_path, monkeypatch, capsys):
    """A sweep takes minutes. Bug caught: a worktree removed on the reading it started with."""
    main, root, prs = cleanup
    now = [hygiene.Use(str(root / "feat-merged" / "a.txt"), "process 7 (pytest)")]
    readings = iter([[]])
    monkeypatch.setattr(hygiene, "read_uses", lambda: next(readings, now))

    rc = hygiene.main(["--apply", "--archive-root", str(tmp_path / "a")], cwd=main, pr_lookup=prs)

    assert rc == 1
    assert "feat-merged kept: in use by process 7 (pytest)" in capsys.readouterr().out
    assert _worktrees(main) >= {"feat-merged"}
    assert "driver-1-7-4" not in _worktrees(main)


def test_a_pr_that_was_pushed_to_from_elsewhere_is_fetched_before_it_is_judged(cleanup, tmp_path):
    """#3881: the merged head was a commit this clone didn't have, and a branch that lacked nothing
    was kept as one with commits of its own."""
    main, root, prs = cleanup
    origin = tmp_path / "origin.git"
    _git("clone", "-q", "--bare", str(main), str(origin), cwd=tmp_path)
    elsewhere = tmp_path / "elsewhere"
    _git("clone", "-q", "-b", "feature/merged", str(origin), str(elsewhere), cwd=tmp_path)
    head = _commit(elsewhere, "pushed-from-elsewhere.txt")
    _git("push", "-q", "origin", "HEAD:refs/pull/1/head", cwd=elsewhere)
    _git("remote", "add", "origin", str(origin), cwd=main)
    merged = hygiene.PullRequest(1, "MERGED", head)

    trees, _ = hygiene.survey(main, lambda b: merged if b == "feature/merged" else prs(b))

    assert {f.worktree.path.name: f.reason for f in trees}["feat-merged"] == "PR #1 merged"


@pytest.mark.parametrize(
    ("branch", "expected"),
    [("pr-3270", 3270), ("review/3270", 3270), ("pr-3270-notes", None), ("feature/3270-a", None)],
)
def test_a_branch_fetched_by_number_is_judged_by_that_pr(tmp_path, monkeypatch, branch, expected):
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\n[ "$2" = list ] && { echo "[]"; exit 0; }\n'
        'echo "{\\"number\\": $3, \\"state\\": \\"MERGED\\", \\"headRefOid\\": \\"abc\\"}"\n'
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")

    found = hygiene.gh_pr_lookup(tmp_path)(branch)

    assert (found.number if found else None) == expected


def test_retiring_a_merged_branch_removes_it_and_its_worktree_alone(cleanup, capsys):
    main, _, prs = cleanup
    before, branches = _worktrees(main), _branches(main)

    assert hygiene.main(["--retire", "feature/merged"], cwd=main, pr_lookup=prs) == 0

    assert _worktrees(main) == before - {"feat-merged"}
    assert _branches(main) == branches - {"feature/merged"}
    assert "removed the worktree" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("branch", "said"),
    [
        ("feature/open", "PR #2 is open"),
        ("feature/dirty", "uncommitted work in 1 paths"),
        ("feature/late", "commits it did not carry"),
        ("old/closed", "PR #6 closed unmerged"),
        ("main", "the base branch"),
        ("feature/none", "no worktree or local branch here"),
    ],
)
def test_retiring_keeps_what_isnt_finished_and_says_why(cleanup, capsys, branch, said):
    main, _, prs = cleanup
    before = _worktrees(main), _branches(main)

    assert hygiene.main(["--retire", branch], cwd=main, pr_lookup=prs) == 0

    assert (_worktrees(main), _branches(main)) == before
    assert said in capsys.readouterr().out


def test_retiring_keeps_a_record_that_the_main_checkout_lacks(cleanup, capsys):
    """It archives nothing. Bug caught: the 1.7.4 loss again, one merge at a time."""
    main, root, prs = cleanup
    _write(root / "feat-merged" / "var" / "sets" / "roll-09.json", "only here")

    hygiene.main(["--retire", "feature/merged"], cwd=main, pr_lookup=prs)

    assert "1 records under var/ that the main checkout lacks" in capsys.readouterr().out
    assert (root / "feat-merged" / "var" / "sets" / "roll-09.json").read_text() == "only here"
