#!/usr/bin/env python3
"""Count a private product's own names in this repository, without printing one (#3552).

A private product's facts are read from its checkout at run time and never copied here: its file
paths, its module names, its instance names. On 2026-12-10 an instance name of one was found in
eight tracked files, where it had been since 2026-11-17. This check is run where the product's
repository is, and says where such names are:

    python scripts/dev/private_product_names_check.py --product ~/private/product.git \\
        --names-to ~/private/names-found.txt

**The names it looks for:**
- the stem of every file the product tracks at ``--rev``, its name with its extension (a short
  stem is still a name once it carries one), and its path;
- every line of ``--names FILE``, for names no path holds (an instance, a label, an item's id).

**The names it leaves out,** because they say nothing of the product: a name shorter than
``--min-length``, a stem or a file name this repository's own tracked files also carry, and every
line of ``--ignore FILE`` (names somebody read and ruled common).

**What it prints:** the count of names found, and each tracked file that holds one with its count
of names and of occurrences. **Never a name.** ``--names-to`` writes the names found, each with
its count, to a file outside this repository, readable by its owner only. All matching is in this
process, so no name is in an argument list.

A name is matched as a whole word, in the case the product writes it.

Exits 0 when no name is found, 1 when one is, and 2 when the product can't be read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]


class Unreadable(Exception):
    """The product's repository, or a file of names, couldn't be read."""


def _tracked(repo: Path, rev: str | None = None) -> list[str]:
    """The paths a repository tracks: a bare repository's or a checkout's at ``rev``, or the
    working tree's own when ``rev`` is None."""
    command = (
        ["git", "-C", str(repo), "ls-tree", "-r", "-z", "--name-only", rev]
        if rev
        else ["git", "-C", str(repo), "ls-files", "-z"]
    )
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Unreadable(f"{repo} isn't a git repository that holds {rev or 'tracked files'}")
    return [path for path in done.stdout.split("\0") if path]


def _lines(path: Path | None) -> set[str]:
    if path is None:
        return set()
    try:
        return {line.strip() for line in path.read_text(encoding="utf-8").splitlines()} - {""}
    except OSError as exc:
        raise Unreadable(f"{path} can't be read") from exc


def _stem(path: str) -> str:
    """A file's name before its first dot: ``Thing.client.luau`` and ``Thing.py`` are ``Thing``."""
    return PurePosixPath(path).name.split(".", 1)[0]


def product_names(
    product_paths: list[str],
    own_paths: list[str],
    *,
    extra: set[str],
    ignore: set[str],
    min_length: int,
) -> set[str]:
    """The names to look for: the product's stems, file names and paths and the extra names,
    less the short, the ones this repository's own files carry, and the ignored."""
    own_stems = {_stem(path) for path in own_paths}
    own = set(own_paths)
    stems = {_stem(path) for path in product_paths} - own_stems
    file_names = {PurePosixPath(path).name for path in product_paths} - {
        PurePosixPath(path).name for path in own_paths
    }
    paths = {path for path in product_paths if "/" in path} - own
    return {
        name
        for name in stems | file_names | paths | extra
        if len(name) >= min_length and name not in ignore
    }


def find(names: set[str], root: Path, own_paths: list[str]) -> dict[str, Counter[str]]:
    """Each tracked file that holds a name, with the names it holds and how often."""
    if not names:
        return {}
    # Longest first, so a path wins over the stem at its end.
    pattern = re.compile(
        r"(?<![A-Za-z0-9_])(?:"
        + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
        + r")(?![A-Za-z0-9_])"
    )
    found: dict[str, Counter[str]] = {}
    for path in own_paths:
        try:
            text = (root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # a binary file, or one the index names and the tree lacks
        hits = Counter(pattern.findall(text))
        if hits:
            found[path] = hits
    return found


def write_names(path: Path, root: Path, found: dict[str, Counter[str]]) -> None:
    """The names found, each with its count, for the product's owner. Refused inside the
    repository, where a name written is a name one ``git add`` from public."""
    target = path.expanduser().resolve()
    if target == root.resolve() or root.resolve() in target.parents:
        raise Unreadable(f"--names-to must be outside the repository, and {path} is inside it")
    totals: Counter[str] = Counter()
    for hits in found.values():
        totals.update(hits)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        for name, count in totals.most_common():
            out.write(f"{count}\t{name}\n")
    os.chmod(target, 0o600)


def report(found: dict[str, Counter[str]], looked_for: int) -> dict[str, object]:
    names = set()
    for hits in found.values():
        names.update(hits)
    return {
        "names_looked_for": looked_for,
        "names_found": len(names),
        "files": [
            {"path": path, "names": len(hits), "occurrences": sum(hits.values())}
            for path, hits in sorted(found.items())
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--rev", default="HEAD")
    parser.add_argument("--names", type=Path)
    parser.add_argument("--ignore", type=Path)
    parser.add_argument("--names-to", type=Path)
    parser.add_argument("--min-length", type=int, default=6)
    parser.add_argument("--repo", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        own_paths = _tracked(args.repo)
        names = product_names(
            _tracked(args.product.expanduser(), args.rev),
            own_paths,
            extra=_lines(args.names),
            ignore=_lines(args.ignore),
            min_length=args.min_length,
        )
        found = find(names, args.repo, own_paths)
        if args.names_to:
            write_names(args.names_to, args.repo, found)
    except Unreadable as exc:
        print(f"private_product_names_check: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report(found, len(names)), indent=2))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
