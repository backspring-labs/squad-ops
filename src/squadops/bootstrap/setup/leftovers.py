"""What finished work left on this machine (#3881).

By 2026-12-27 one development box held 160 GB of it: 129 worktrees, and 7.2 million files in one
temporary folder. Nothing had said so, because the disk's floor was never reached. These readers
say it. They remove nothing: what a leftover holds is a person's to judge.

Each returns ``None`` when there is nothing to say, and says so when it can't read.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

#: Work goes days without a commit, and rarely two weeks. A worktree that is kept on purpose is
#: locked (``git worktree lock --reason``), and a locked one isn't counted.
WORKTREE_AGE_DAYS = 14
#: Age alone misses a pile that grew fast: of the 141 worktrees of 2026-12-27, 5 were that old.
WORKTREES = 20
#: The temporary folder that every account shares. On a Mac it isn't the default one, which is the
#: account's own under ``/var/folders``, and it is a link (#3890).
SHARED_TEMP = "/tmp"
#: One temporary folder. A run of the whole suite writes well under this.
TEMP_FOLDER_BYTES = 5 * 10**9
#: A folder whose files can't be counted in this time holds millions of them.
TEMP_MEASURE_TIMEOUT_S = 20
#: Tests and image builds leave a few at any moment.
UNNAMED_VOLUMES = 10

_UNNAMED = re.compile(r"[0-9a-f]{64}")
_HELPER = re.compile(r"from multiprocessing\.(?:spawn|forkserver|resource_tracker) import")


@dataclass(frozen=True)
class Leftover:
    message: str
    #: What to run to see more, never a command that removes.
    look: str


def _run(argv: list[str], timeout: float = 30) -> str | None:
    """A command's output, or ``None`` when it failed, isn't installed or took too long."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def worktrees(repo: Path, now: float | None = None) -> Leftover | None:
    look = "python scripts/dev/worktree_hygiene.py"
    listed = _run(["git", "-C", str(repo), "worktree", "list", "--porcelain"])
    if listed is None:
        return Leftover("the repository's worktrees couldn't be read", look)
    heads = []
    # The first is the main checkout.
    for entry in listed.strip().split("\n\n")[1:]:
        fields = dict(line.partition(" ")[::2] for line in entry.splitlines())
        if "locked" not in fields and "HEAD" in fields:
            heads.append((fields["HEAD"], fields["worktree"]))
    if not heads:
        return None
    shown = _run(
        ["git", "-C", str(repo), "log", "--no-walk", "--format=%H %ct", *{sha for sha, _ in heads}]
    )
    if shown is None:
        return Leftover("the worktrees' commits couldn't be read", look)
    committed = {sha: int(at) for sha, at in (line.split() for line in shown.splitlines())}
    before = (now or time.time()) - WORKTREE_AGE_DAYS * 86400
    old = [path for sha, path in heads if committed[sha] < before]
    if not old and len(heads) <= WORKTREES:
        return None
    return Leftover(
        f"{len(heads)} worktrees, {len(old)} of them with no commit of the last "
        f"{WORKTREE_AGE_DAYS} days. One that is kept on purpose: git worktree lock --reason",
        look,
    )


def large_temporary_folders(roots: Iterable[str | Path] | None = None) -> Leftover | None:
    roots = roots or (tempfile.gettempdir(), SHARED_TEMP)
    # du measures a link itself, which is 0, so each is resolved. Two names of one folder are one.
    folders = list(dict.fromkeys(Path(root).resolve() for root in roots))
    look = f"du -k -d 3 {' '.join(map(str, folders))} | sort -rn | head"
    said: list[str] = []
    sizes: dict[Path, int] = {}
    for folder in folders:
        measured = _sizes(folder)
        if isinstance(measured, str):
            said.append(measured)
        else:
            sizes |= measured
    large = {path: size for path, size in sizes.items() if size >= TEMP_FOLDER_BYTES}
    # A folder is named by its deepest part that is large by itself.
    deepest = {p: s for p, s in large.items() if not any(p in other.parents for other in large)}
    ranked = sorted(deepest.items(), key=lambda entry: entry[1], reverse=True)
    if ranked:
        parts = "; ".join(f"{p} {s / 10**9:.0f} GB" for p, s in ranked)
        said.insert(0, f"large temporary folders: {parts}")
    return Leftover(". ".join(said), look) if said else None


def _sizes(root: Path) -> dict[Path, int] | str:
    """Each folder under ``root`` with its size in bytes, or why ``root`` couldn't be measured."""
    try:
        # -k and -d are the forms BSD and GNU share (#2402). An unreadable entry, such as another
        # account's, makes du exit non-zero with every total that it could read.
        done = subprocess.run(
            ["du", "-k", "-d", "3", str(root)],
            capture_output=True,
            text=True,
            timeout=TEMP_MEASURE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return (
            f"{root} couldn't be measured in {TEMP_MEASURE_TIMEOUT_S} s: it holds very many files"
        )
    except OSError as exc:
        return f"{root} couldn't be measured ({exc})"
    sizes = {}
    for line in done.stdout.splitlines():
        size, _, path = line.partition("\t")
        sizes[Path(path)] = int(size) * 1024
    if root not in sizes:
        # du ends with the root's own total, whatever it couldn't read below it.
        return f"{root} couldn't be measured ({done.stderr.strip() or 'du gave no total'})"
    return sizes


def unnamed_volumes() -> Leftover | None:
    look = "docker volume ls -f dangling=true"
    listed = _run(["docker", "volume", "ls", "-q", "-f", "dangling=true"])
    if listed is None:
        return Leftover("Docker's volumes couldn't be read", look)
    count = sum(1 for name in listed.split() if _UNNAMED.fullmatch(name))
    if count <= UNNAMED_VOLUMES:
        return None
    return Leftover(f"{count} unnamed Docker volumes that no container uses", look)


def helpers_without_a_parent() -> Leftover | None:
    look = "ps -axo pid,ppid,etime,command"
    listed = _run(["ps", "-axo", "pid=,ppid=,command="])
    if listed is None:
        return Leftover("the processes couldn't be read", look)
    pids = []
    for line in listed.splitlines():
        pid, parent, command = line.split(None, 2)
        if parent == "1" and _HELPER.search(command):
            pids.append(pid)
    if not pids:
        return None
    return Leftover(
        f"{len(pids)} Python helper processes outlived what started them: {', '.join(pids)}", look
    )


#: Name to reader, in the order that the doctor prints.
READERS: dict[str, Callable[[Path], Leftover | None]] = {
    "worktrees": worktrees,
    "temporary folders": lambda _repo: large_temporary_folders(),
    "volumes": lambda _repo: unnamed_volumes(),
    "helpers": lambda _repo: helpers_without_a_parent(),
}
