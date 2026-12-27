"""The doctor's report of what finished work left on the machine (#3881)."""

import os
import subprocess
import tempfile
import time

import pytest

from squadops.bootstrap.setup import checks, leftovers

DAY = 86400
UNNAMED = [f"{n:064x}" for n in range(200)]


def _git(*args, cwd, at=None):
    dated = {"GIT_COMMITTER_DATE": f"{int(at)} +0000"} if at else {}
    who = ("-c", "user.email=t@t", "-c", "user.name=t")
    subprocess.run(
        ["git", *who, *args], cwd=cwd, check=True, capture_output=True, env=os.environ | dated
    )


def _tool(tmp_path, monkeypatch, name, output, rc=0):
    """A stand-in on PATH, so that the reader's own command line and parsing run."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    (folder / "said").write_text(output)
    (folder / name).write_text(f'#!/bin/sh\ncat "{folder / "said"}"\nexit {rc}\n')
    (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(folder), prepend=os.pathsep)


def test_only_an_old_worktree_that_nobody_locked_is_counted(tmp_path):
    """Bugs caught: the main checkout or a worktree of today's work called a leftover, and one that
    is kept on purpose named at every run until nobody reads the line."""
    now = time.time()
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("commit", "-q", "--allow-empty", "-m", "old", cwd=repo, at=now - 30 * DAY)
    for name in ("finished", "kept"):
        _git("worktree", "add", "-q", "--detach", str(tmp_path / name), cwd=repo)
    _git("worktree", "lock", str(tmp_path / "kept"), cwd=repo)

    assert leftovers.worktrees(repo, now - 20 * DAY) is None

    _git("worktree", "add", "-q", "-b", "today", str(tmp_path / "today"), cwd=repo)
    _git("commit", "-q", "--allow-empty", "-m", "new", cwd=tmp_path / "today", at=now)

    assert leftovers.worktrees(repo, now).message.startswith("2 worktrees, 1 of them")


def test_many_worktrees_are_said_however_new_they_are(tmp_path, monkeypatch):
    """Found on the box this was written for: 141 worktrees, 94 of them merged, and 5 old ones.
    Bug caught: a pile that grows fast and is never old."""
    monkeypatch.setattr(leftovers, "WORKTREES", 1)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("commit", "-q", "--allow-empty", "-m", "now", cwd=repo)
    _git("worktree", "add", "-q", "--detach", str(tmp_path / "a"), cwd=repo)
    assert leftovers.worktrees(repo) is None

    _git("worktree", "add", "-q", "--detach", str(tmp_path / "b"), cwd=repo)

    assert leftovers.worktrees(repo).message.startswith("2 worktrees, 0 of them")


def test_a_large_folder_is_named_by_its_deepest_large_part(tmp_path, monkeypatch):
    """Real ``du``. Bug caught: only the temporary root named, which says nothing about whose."""
    monkeypatch.setattr(leftovers, "TEMP_FOLDER_BYTES", 200_000)
    root = tmp_path / "tmp"
    (root / "tool" / "session" / "copies").mkdir(parents=True)
    (root / "small").mkdir()
    (root / "tool" / "session" / "copies" / "a").write_bytes(os.urandom(400_000))
    (root / "small" / "a").write_bytes(b"x")

    message = leftovers.large_temporary_folders([root]).message

    assert f"{root}/tool/session/copies " in message
    assert message.count(str(root)) == 1


def _large(folder):
    folder.mkdir(parents=True)
    (folder / "a").write_bytes(os.urandom(400_000))


def _temporary_folders(monkeypatch, default, shared):
    """What the doctor reads when nobody names a folder."""
    monkeypatch.setattr(leftovers, "TEMP_FOLDER_BYTES", 200_000)
    monkeypatch.setattr(tempfile, "tempdir", str(default))
    monkeypatch.setattr(leftovers, "SHARED_TEMP", str(shared))
    return leftovers.READERS["temporary folders"](None)


def test_the_accounts_folder_and_the_shared_one_behind_a_link_are_both_read(tmp_path, monkeypatch):
    """A Mac's layout, with real ``du``: the default folder is the account's own, and ``/tmp`` is a
    link. Bug caught (#3890): 9 GB under ``/private/tmp`` and "no leftover temporary folders"."""
    _large(tmp_path / "account" / "tests")
    _large(tmp_path / "private" / "sessions")
    (tmp_path / "tmp").symlink_to("private")

    message = _temporary_folders(monkeypatch, tmp_path / "account", tmp_path / "tmp").message

    assert f"{tmp_path.resolve()}/account/tests " in message
    assert f"{tmp_path.resolve()}/private/sessions " in message


def test_one_folder_with_two_names_is_measured_and_named_once(tmp_path, monkeypatch):
    """Without ``TMPDIR`` both are ``/tmp``. Bugs caught: a large folder said twice, under two names,
    and a folder that takes 20 s to give up on read twice."""
    _large(tmp_path / "private" / "sessions")
    (tmp_path / "tmp").symlink_to("private")

    found = _temporary_folders(monkeypatch, tmp_path / "private", tmp_path / "tmp")

    assert found.message.count("sessions") == 1
    assert found.look == f"du -k -d 3 {tmp_path.resolve()}/private | sort -rn | head"


def test_a_folder_that_isnt_there_doesnt_hide_the_other_and_isnt_called_clean(
    tmp_path, monkeypatch
):
    """Bug caught: ``du`` prints no total for a missing folder, which read as nothing in it."""
    _large(tmp_path / "shared" / "sessions")

    message = _temporary_folders(monkeypatch, tmp_path / "gone", tmp_path / "shared").message

    assert f"{tmp_path.resolve()}/shared/sessions " in message
    assert f"{tmp_path.resolve()}/gone couldn't be measured" in message


def test_a_folder_too_full_to_measure_is_said_and_not_passed(tmp_path, monkeypatch):
    """The folder that this check was written for holds 7.2 million files. Bug caught: a reading
    that ran out of time taken for "nothing here"."""
    _tool(tmp_path, monkeypatch, "du", "")
    (tmp_path / "bin" / "du").write_text("#!/bin/sh\nexec sleep 30\n")
    monkeypatch.setattr(leftovers, "TEMP_MEASURE_TIMEOUT_S", 0.2)

    assert "holds very many files" in leftovers.large_temporary_folders([tmp_path]).message


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (UNNAMED[:11], "11 unnamed Docker volumes that no container uses"),
        (UNNAMED[:10], None),
        ([f"squad-ops_data_{n}" for n in range(50)], None),
    ],
    ids=["more-than-a-few", "a-few", "named-ones"],
)
def test_unnamed_volumes_are_counted_and_named_ones_never(tmp_path, monkeypatch, names, expected):
    _tool(tmp_path, monkeypatch, "docker", "\n".join(names))

    found = leftovers.unnamed_volumes()

    assert (found.message if found else None) == expected


def test_a_helper_counts_only_once_its_parent_has_ended(tmp_path, monkeypatch):
    """Bug caught: the agents' own live helpers, which look the same, called leftovers."""
    helper = "python3.12 -c from multiprocessing.spawn import spawn_main; spawn_main(tracker_fd=18)"
    lines = [
        f" 954722     1 {helper}",
        f"3611194 34742 {helper}",
        "    812     1 /usr/sbin/cron -f",
    ]
    _tool(tmp_path, monkeypatch, "ps", "\n".join(lines))

    assert leftovers.helpers_without_a_parent().message.endswith("started them: 954722")


@pytest.mark.parametrize(
    ("tool", "read"),
    [("docker", leftovers.unnamed_volumes), ("ps", leftovers.helpers_without_a_parent)],
)
def test_what_cant_be_read_isnt_called_clean(tmp_path, monkeypatch, tool, read):
    _tool(tmp_path, monkeypatch, tool, "", rc=1)

    assert "couldn't be read" in read().message


def test_the_doctor_warns_and_never_fails_on_a_leftover(monkeypatch):
    """Entered at ``run_checks``, as the command does. Bug caught: a bootstrap that stops because
    an old worktree exists."""
    found = leftovers.Leftover("3 of 9 worktrees", "a command")
    monkeypatch.setattr(
        checks, "LEFTOVER_READERS", {"worktrees": lambda repo: found, "volumes": lambda repo: None}
    )

    results = checks.run_checks(None, category="leftovers")

    assert [(r.name, r.passed, r.heuristic, r.message, r.detail) for r in results] == [
        ("leftovers:worktrees", False, True, "3 of 9 worktrees", "Look: a command"),
        ("leftovers:volumes", True, True, "no leftover volumes", None),
    ]
