"""The deploy service's journal on disk (SIP-0119 §3.6): a line is whole and synced, or it isn't there."""

from __future__ import annotations

import os

import pytest

from adapters.deploy.journal_file import FileJournal


@pytest.fixture
def path(tmp_path):
    return tmp_path / "journal.jsonl"


def test_a_line_is_synced_before_append_returns(path, monkeypatch):
    # By inode: what names a descriptor's path is Linux's own (/proc), and this runs on macOS too.
    synced = []
    really = os.fsync
    monkeypatch.setattr(
        "adapters.deploy.journal_file.os.fsync",
        lambda fd: (synced.append(os.fstat(fd).st_ino), really(fd)),
    )
    FileJournal(path).append({"n": 1, "said": "naïve\nline"})
    # The directory too, once: without that, a crash can lose the new file whole.
    assert synced == [path.stat().st_ino, path.parent.stat().st_ino]
    FileJournal(path).append({"n": 2})
    assert synced[2:] == [path.stat().st_ino]
    assert FileJournal(path).lines() == [{"n": 1, "said": "naïve\nline"}, {"n": 2}]
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("before", [[], [{"n": 1}]])
def test_a_line_cut_off_by_a_crash_is_set_aside_and_the_next_one_reads(path, before):
    journal = FileJournal(path)
    for line in before:
        journal.append(line)
    with open(path, "ab") as held:
        held.write(b'{"n": 2, "kind": "step_be')
    assert FileJournal(path).lines() == before
    assert path.with_suffix(".cut-off").read_text() == '{"n": 2, "kind": "step_be\n'
    journal.append({"n": 3})
    assert FileJournal(path).lines() == [*before, {"n": 3}]


def test_a_line_that_cant_be_written_whole_leaves_no_half_behind(path, monkeypatch):
    journal = FileJournal(path)
    journal.append({"n": 1})
    really = os.write
    monkeypatch.setattr(
        "adapters.deploy.journal_file.os.write", lambda fd, data: really(fd, data[:4])
    )
    with pytest.raises(OSError, match="wasn't written whole"):
        journal.append({"n": 2})
    monkeypatch.undo()
    journal.append({"n": 3})
    assert journal.lines() == [{"n": 1}, {"n": 3}]


def test_a_damaged_line_in_the_middle_is_never_passed_over(path):
    path.write_text('{"n": 1}\nnot json\n{"n": 3}\n')
    with pytest.raises(ValueError):
        FileJournal(path).lines()
