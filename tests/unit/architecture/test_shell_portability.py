"""Shared scripts run on every bootstrap profile as it ships (#2402; CLAUDE.md, Structure).

`run_prose_lane.sh` exited 127 on the MacBook (`mapfile: command not found`): macOS ships bash 3.2,
and CI runs bash 5 on Ubuntu, so the lane was green in CI and broken on the box it serves. Bare
`sed -i` in bootstrap failed the same way (BSD sed reads the next argument as the backup suffix).
This guard runs on Ubuntu, so the Linux CI catches the Mac defect: a script under `scripts/` uses
only what bash 3.2 and the flags BSD and GNU share allow, unless its header declares the one box it
is for (`# Platform: local-spark`).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.domain_contracts]

REPO_ROOT = Path(__file__).resolve().parents[3]

#: Each construct the rule refuses, and what it is. A comment line is never read.
REFUSED = (
    (re.compile(r"\bmapfile\b|\breadarray\b"), "mapfile/readarray (bash 4)"),
    (re.compile(r"\b(?:declare|local|typeset)\s+-[a-zA-Z]*A"), "an associative array (bash 4)"),
    (re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*(?:,,|\^\^)\}"), "a case-changing expansion (bash 4)"),
    (re.compile(r"\b(?:declare|local)\s+-[a-zA-Z]*n\b"), "a nameref (bash 4.3)"),
    (re.compile(r"\bwait\s+-n\b"), "wait -n (bash 4.3)"),
    (re.compile(r"\bshopt\s+-s\s+globstar\b"), "globstar (bash 4)"),
    (re.compile(r"\bcoproc\b"), "coproc (bash 4)"),
    (re.compile(r"\bgrep\s+(?:-[a-zA-Z]*P\b|--perl-regexp)"), "grep -P (GNU)"),
    (re.compile(r"\bsed\s+(?:-[a-zA-Z]+\s+)*-i(?:\s|$)"), "a bare sed -i (GNU)"),
    (re.compile(r"\breadlink\s+-f\b"), "readlink -f (GNU)"),
    (re.compile(r"\bdate\s+(?:-[a-zA-Z]+\s+)*-d\b"), "date -d (GNU)"),
    (re.compile(r"\bstat\s+-c\b"), "stat -c (GNU)"),
    (re.compile(r"\bsort\s+-[a-zA-Z]*V"), "sort -V (GNU)"),
    (re.compile(r"\bfind\b.*\s-printf\b"), "find -printf (GNU)"),
    # The file-copying install, with the flag alone or in a cluster (`-Dm644`), and never the
    # `install -D` of a JavaScript package manager.
    (
        re.compile(
            r"(?<![\w-])(?<!npm )(?<!pnpm )(?<!yarn )(?<!bun )"
            r"install\s+(?:[^\s;&|]+\s+)*?-[a-zA-Z]*D"
        ),
        "install -D (GNU)",
    ),
)
#: A header line naming the one box a script is for. Only its first lines are read.
PLATFORM = re.compile(r"^#\s*Platform:\s*\S", re.IGNORECASE)
HEADER_LINES = 20


def violations(path: Path, text: str) -> list[str]:
    """Each refused construct in ``text``, as ``path:line: what``, or none for a declared script."""
    lines = text.splitlines()
    if any(PLATFORM.match(line) for line in lines[:HEADER_LINES]):
        return []
    found = []
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("#"):
            continue
        found.extend(
            f"{path}:{number}: {what}" for pattern, what in REFUSED if pattern.search(line)
        )
    return found


def test_every_shared_script_runs_on_every_profile():
    """Bug caught: a bash-4 construct or a GNU-only flag in a shared script, green on the Ubuntu CI
    and broken on the MacBook's stock bash 3.2 and BSD userland."""
    found = [
        v
        for path in sorted((REPO_ROOT / "scripts").rglob("*.sh"))
        for v in violations(path.relative_to(REPO_ROOT), path.read_text(errors="replace"))
    ]

    assert found == [], "\n".join(found)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("#!/usr/bin/env bash\nmapfile -t xs < <(ls)\n", ["s.sh:2: mapfile/readarray (bash 4)"]),
        ("#!/usr/bin/env bash\n# Platform: local-spark\nmapfile -t xs < <(ls)\n", []),
        ('sed -i "s|a|b|" .env\n', ["s.sh:1: a bare sed -i (GNU)"]),
        ('sed -i.bak "s|a|b|" .env\n', []),
        ("uid=$(stat -c %u dir)\n", ["s.sh:1: stat -c (GNU)"]),
        ("# mapfile is bash 4, so this reads a loop\nwhile read -r f; do :; done\n", []),
        ('echo "${name,,}"\n', ["s.sh:1: a case-changing expansion (bash 4)"]),
        ("run_or_dry sudo install -m 644 -D conf /etc/d/conf\n", ["s.sh:1: install -D (GNU)"]),
        ('required_step "The unit" sudo -n install -Dm644 u /etc/d/u\n', ["s.sh:1: install -D (GNU)"]),
        ("install -d -m 700 dir && npm install -D typescript\n", []),
    ],
    ids=["mapfile-undeclared", "mapfile-declared", "bare-sed-i", "sed-i-with-suffix", "stat-c",
         "a-comment-naming-it", "lowercase-expansion", "install-D", "install-D-in-a-cluster",
         "install-d-and-npms-D"],
)  # fmt: skip
def test_the_rule_refuses_and_accepts_by_the_construct_and_the_header(text, found):
    """The issue's accepted and refused cases. Bug caught: a declared script refused, so a Spark-only
    script must lie about its platform; or a comment, or an attached sed suffix, read as a use."""
    assert violations(Path("s.sh"), text) == found


#: A reader that stops before its input ends. What writes to it then dies of SIGPIPE.
STOPS_EARLY = re.compile(
    r"(?<!\|)\|(?!\|)\s*(?:head\b|grep\s+(?:-\S+\s+)*(?:-[a-zA-Z]*[qm]|--quiet|--max-count))"
)
PIPEFAIL = re.compile(r"^\s*set\s+-.*\bpipefail\b", re.MULTILINE)


def early_readers(path: Path, text: str) -> list[str]:
    """Each pipe into a reader that stops early, in a script where that fails the pipe. What
    `bootstrap.sh` sources runs under its `set -euo pipefail`."""
    if not PIPEFAIL.search(text) and "bootstrap" not in path.parts:
        return []
    return [
        f"{path}:{number}: {line.strip()}"
        for number, line in enumerate(text.splitlines(), 1)
        if not line.lstrip().startswith("#") and STOPS_EARLY.search(line)
    ]


def test_no_script_pipes_into_a_reader_that_stops_early():
    """Bug caught (#3734): `printf "$paths" | grep -q` under pipefail. grep stops at its first match,
    the writer dies on the rest, and the answer turns round: a change with code in it was read as
    documents only, and CI skipped its tests. Give the reader its text with `<<<`, or read to the
    end (`sed -n 1,10p`)."""
    found = [
        v
        for path in sorted((REPO_ROOT / "scripts").rglob("*.sh"))
        for v in early_readers(path.relative_to(REPO_ROOT), path.read_text(errors="replace"))
    ]

    assert found == [], "\n".join(found)


SAFE = "set -euo pipefail\n"


@pytest.mark.parametrize(
    ("path", "text", "refused"),
    [
        ("s.sh", SAFE + 'if printf "%s" "$x" | grep -qvE "$P"; then\n', True),
        ("s.sh", SAFE + "ls -1t | head -1\n", True),
        ("s.sh", SAFE + "ls | grep -i -m1 x\n", True),
        ("s.sh", 'echo "$x" | grep -q y\n', False),
        ("scripts/bootstrap/lib/s.sh", 'echo "$x" | grep -q y\n', True),
        ("s.sh", SAFE + 'grep -q y <<<"$x" || grep -q z <<<"$x"\n', False),
        ("s.sh", SAFE + "ls | grep x | sed -n 1p\n", False),
        ("s.sh", SAFE + "# never `ls | head -1`\n", False),
    ],
    ids=["grep-q", "head", "grep-m", "no-pipefail", "sourced-by-bootstrap", "a-here-string",
         "read-to-the-end", "a-comment"],
)  # fmt: skip
def test_the_rule_reads_the_pipe_and_whether_it_can_fail(path, text, refused):
    assert bool(early_readers(Path(path), text)) is refused
