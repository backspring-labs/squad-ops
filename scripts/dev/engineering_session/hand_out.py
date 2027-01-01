"""What a session's evidence holds, handed to root's step by the account that owns it (SIP-0120 §3.8).

Root doesn't read in the account's folder: a link there could lead it anywhere, and a file could keep it busy
for hours. ``root_steps`` starts these two as ``squadops-test-vm``, which can read nothing of the host's that
matters, and stops listening after a while.
"""

from __future__ import annotations

import json
import os
import resource
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

from layout import FILE_BYTES, KEPT, Refused, read_plain
from secret_patterns import PATTERNS

#: Processor time for the search. A text can be written to keep a pattern busy for hours.
LOOK_SECONDS = 15


def _files(folder: Path) -> Iterator[tuple[Path, str]]:
    for top, folders, names in os.walk(folder):
        folders.sort()
        for name in sorted(names):
            path = Path(top) / name
            yield path, str(path.relative_to(folder))


def _say(out: IO[bytes], **words: Any) -> None:
    out.write(json.dumps(words).encode() + b"\n")


def hand_out(folder: Path, out: IO[bytes]) -> int:
    """Each expected plain file: a line with its name and size, and then its content."""
    if folder.is_symlink():
        _say(out, left_out=".", why="the folder is a link")
        return 0
    for path, name in _files(folder):
        try:
            if not KEPT.fullmatch(name):
                raise Refused("isn't one of the files that are kept")
            content = read_plain(path, FILE_BYTES)
        except (OSError, Refused) as e:
            _say(out, left_out=ascii(name)[:300], why=str(e)[:300])
            continue
        _say(out, file=name, size=len(content))
        out.write(content)
    out.flush()
    return 0


def look(folder: Path, out: IO[bytes]) -> int:
    """What in each of root's copies looks like a credential, a line for each file that was searched."""
    resource.setrlimit(resource.RLIMIT_CPU, (LOOK_SECONDS, LOOK_SECONDS))
    for path, name in sorted(_files(folder), key=lambda f: f[0].stat().st_size):
        text = path.read_bytes().decode("utf-8", "replace")
        _say(out, file=name, looks_like=[k for k, rx in PATTERNS.items() if rx.search(text)])
        out.flush()
    return 0


def main(what: str, folder: str) -> int:
    return {"hand-out": hand_out, "look": look}[what](Path(folder), sys.stdout.buffer)
