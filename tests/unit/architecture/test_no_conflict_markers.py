"""No tracked file holds a merge's conflict markers.

A merge of main into a branch left ``<<<<<<< HEAD``, ``=======`` and ``>>>>>>> origin/main`` in
``sips/PORTFOLIO.md``, and it merged (#3386, 2026-12-10): markdown parses with anything in it, so
no check read it. An older lone ``<<<<<<< HEAD`` had sat in SIP-0107 since 2026-09-15. This reads
every tracked text file, prose under ``docs/`` and ``sips/`` included, so it runs in the prose lane.

The anchored-edit format (``squadops.capabilities.anchored_edits``) opens and closes its blocks
with the same seven characters and an upper-case verb (``<<<<<<< SEARCH``, ``>>>>>>> END``). Those
are the format's, in prompts, tests and SIPs, and they are told apart by the label.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_MARKER = re.compile(r"^(<<<<<<<|>>>>>>>) (\S+)")


def git_conflict_markers(text: str) -> list[tuple[int, str]]:
    """Each line of ``text`` that opens or closes a git conflict: its number and the line.

    A git marker's label is a ref: ``HEAD``, a branch, a commit, ``Updated upstream``. The
    anchored-edit format's label is an upper-case verb, and ``HEAD`` is not one of them."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = _MARKER.match(line)
        if match is None:
            continue
        label = match.group(2)
        if label == "HEAD" or not label.isupper() or not label.isalpha():
            found.append((number, line))
    return found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a\n<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> origin/main\n", [2, 6]),
        ("<<<<<<< Updated upstream\nx\n=======\ny\n>>>>>>> Stashed changes\n", [1, 5]),
        (">>>>>>> 341b8ed36 (a commit's subject)\n", [1]),
        (">>>>>>> fix/a-branch\n", [1]),
        # The anchored-edit format's own blocks, and an indented or quoted marker, are not git's.
        ("<<<<<<< SEARCH\nold\n=======\nnew\n>>>>>>> REPLACE\n", []),
        ("<<<<<<< INSERT AFTER import:os\nimport re\n>>>>>>> END\n", []),
        ("    <<<<<<< HEAD\n`>>>>>>> origin/main`\n=======\n", []),
    ],
)
def test_a_git_marker_is_told_from_an_edit_blocks(text, expected):
    assert [number for number, _ in git_conflict_markers(text)] == expected


def test_no_tracked_file_holds_a_conflict_marker():
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, text=True, cwd=_ROOT, check=True
    ).stdout.split("\0")
    assert len(tracked) > 1000, "git ls-files listed too few files to be this repository"
    found = []
    for rel in tracked:
        path = _ROOT / rel
        if not rel or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # an image, an archive
        if rel == "tests/unit/architecture/test_no_conflict_markers.py":
            continue  # this file's own cases
        found += [f"{rel}:{number}: {line}" for number, line in git_conflict_markers(text)]
    assert not found, "a merge's conflict markers are committed:\n" + "\n".join(found)
