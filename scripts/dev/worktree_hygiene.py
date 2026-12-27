#!/usr/bin/env python3
"""Worktree and branch hygiene: find what merged, keep its records, remove the rest.

1.8.2 plan §3.2 item 9, written from the 2026-09-24 cleanup, which found 18 worktrees and 86
local branches whose work had long merged. Two of those driver worktrees held the only copies of
the 1.7.4 and 1.7.5 verification-set records, in a gitignored ``var/`` that ``git status``
never shows. A worktree is disposable; what a driver wrote into it may not be.

Previews by default. ``--apply``, for each worktree whose work is merged:

1. copies every ``var/`` file the main checkout lacks into the main checkout's ``var/``; a file
   that exists there with different bytes is kept beside it as ``<stem>.<worktree><suffix>``
2. archives the whole ``var/`` under ``--archive-root/<worktree>-var/``
3. verifies both copies byte for byte, and only then
4. removes the worktree (never ``--force``) and deletes its branch

Then it deletes the merged branches no worktree holds and prunes worktree entries whose
directory is gone. Nothing is touched if it has uncommitted work, an open PR, a PR closed
unmerged, commits its merged PR did not carry, a real ``data/``, a lock, an ignored file that
isn't a cache (``git worktree remove`` deletes those without a word), a process or container that
uses it, or a branch on which nothing has begun. Each of those is named with its reason. What can't be read counts as in use.

"Merged" is read from the branch's PR, because a squash merge leaves the branch off main's
history. A branch with no PR, or a detached worktree, is merged only if its head is on the
base (``origin/main``, else ``main``).

    python scripts/dev/worktree_hygiene.py
    python scripts/dev/worktree_hygiene.py --apply \\
        --archive-root ~/squadops-deploy-logs/worktree-var-archive

``--retire BRANCH`` is for the moment after a merge, and ``safe_merge.sh`` calls it: the same
judgement for one branch and its worktree (#3881). It archives nothing, so it also keeps a
worktree with records under ``var/`` that the main checkout lacks. It exits 0 either way: the
merge is done, and what stays is named.

    python scripts/dev/worktree_hygiene.py --retire fix/1234-a-name
"""

from __future__ import annotations

import argparse
import filecmp
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checkouts import main_checkout  # noqa: E402

#: The ignored directory whose contents are evidence and are preserved before removal.
RECORDS_DIR = "var"
#: A real (not symlinked) ``data/`` in a worktree is a deploy's volume or a copy of one. This
#: tool never moves one; the worktree is kept and named.
DATA_DIR = "data"
BASE_BRANCH = "main"

#: What Python's tools write into a checkout and write again. A file in one of these folders that
#: the tool doesn't write (a settings file, a note) isn't a cache, so each name is matched whole.
_CACHE_FILE = re.compile(
    r"""(?:^|/)(?:
        __pycache__/[^/]+\.pyc(?:\.\d+)?
      | \.pytest_cache/(?:CACHEDIR\.TAG|README\.md|\.gitignore|v/cache/[a-z]+)
      | \.ruff_cache/(?:CACHEDIR\.TAG|\.gitignore|[\d.]+/\d+)
      | \.mypy_cache/(?:CACHEDIR\.TAG|\.gitignore|missing_stubs|[\d.]+/.+\.(?:json|ff|db(?:-\w+)?))
      | [^/]+\.egg-info/(?:PKG-INFO|[A-Za-z_-]+\.txt)
    )$""",
    re.VERBOSE,
)
#: A branch made by fetching a pull request by its number, which no pull request is headed by.
_BY_NUMBER = re.compile(r"(?:pr|review)[-/](\d+)")


@dataclass(frozen=True)
class PullRequest:
    number: int
    state: str  # OPEN | CLOSED | MERGED
    head_oid: str


PrLookup = Callable[[str], "PullRequest | None"]


@dataclass(frozen=True)
class Use:
    """A path that something running, or a container, holds."""

    path: str
    by: str


@dataclass(frozen=True)
class Worktree:
    path: Path
    head: str
    branch: str | None  # None when detached
    locked: bool = False
    prunable: bool = False


@dataclass(frozen=True)
class RecordFile:
    rel: str  # relative to the worktree's var/
    state: str  # same | missing | differs


@dataclass
class WorktreeFinding:
    worktree: Worktree
    remove: bool
    reason: str
    records: list[RecordFile] = field(default_factory=list)


@dataclass
class BranchFinding:
    branch: str
    head: str
    delete: bool
    reason: str


def git(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} (in {cwd}) failed: {proc.stderr.strip()}")
    return proc


def gh_pr_lookup(main: Path) -> PrLookup:
    """The branch's PR from GitHub. An open PR outranks a newer closed or merged one, because a
    branch name reused for new work after an old PR merged still holds that new work."""

    def lookup(branch: str) -> PullRequest | None:
        proc = subprocess.run(
            [
                "gh",
                "pr",
                "list",
                "--head",
                branch,
                "--state",
                "all",
                "--limit",
                "20",
                "--json",
                "number,state,headRefOid",
            ],
            cwd=main,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise SystemExit(
                f"gh pr list --head {branch} failed: {proc.stderr.strip()} — a squash merge is "
                "recognised only by its PR, so nothing is judged without it"
            )
        found = pick_pr(json.loads(proc.stdout or "[]"))
        by_number = _BY_NUMBER.fullmatch(branch)
        if found is None and by_number:
            shown = subprocess.run(
                ["gh", "pr", "view", by_number[1], "--json", "number,state,headRefOid"],
                cwd=main,
                capture_output=True,
                text=True,
            )
            # A number that no pull request has is only a name: the branch is judged as any other.
            found = pick_pr([json.loads(shown.stdout)]) if shown.returncode == 0 else None
        return found

    return lookup


def pick_pr(prs: list[dict]) -> PullRequest | None:
    if not prs:
        return None
    open_prs = [p for p in prs if p["state"] == "OPEN"]
    chosen = max(open_prs or prs, key=lambda p: p["number"])
    return PullRequest(int(chosen["number"]), str(chosen["state"]), str(chosen["headRefOid"]))


def list_worktrees(main: Path) -> list[Worktree]:
    """Every worktree except the main one (``git worktree list`` names it first)."""
    blocks = git("worktree", "list", "--porcelain", cwd=main).stdout.strip().split("\n\n")
    out: list[Worktree] = []
    for block in blocks[1:]:
        fields: dict[str, str] = {}
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            fields[key] = value
        branch = fields.get("branch", "").removeprefix("refs/heads/") or None
        out.append(
            Worktree(
                path=Path(fields["worktree"]),
                head=fields.get("HEAD", ""),
                branch=branch,
                locked="locked" in fields,
                prunable="prunable" in fields,
            )
        )
    return out


def base_ref(main: Path) -> str:
    remote = f"origin/{BASE_BRANCH}"
    found = git("rev-parse", "--verify", "--quiet", remote, cwd=main, check=False)
    return remote if found.returncode == 0 else BASE_BRANCH


def is_ancestor(main: Path, commit: str, of: str) -> bool:
    return git("merge-base", "--is-ancestor", commit, of, cwd=main, check=False).returncode == 0


def carried(main: Path, head: str, pr: PullRequest) -> bool:
    """Whether the pull request's own head holds ``head``. The clone lacks that commit when
    somebody pushed to the pull request from elsewhere, and git then answers as if it were not an
    ancestor: a branch that lacks nothing read as one with commits of its own (#3881)."""
    if head == pr.head_oid:
        return True
    if git("cat-file", "-e", f"{pr.head_oid}^{{commit}}", cwd=main, check=False).returncode != 0:
        git("fetch", "-q", "origin", f"pull/{pr.number}/head", cwd=main, check=False)
    return is_ancestor(main, head, pr.head_oid)


def merged(
    main: Path, base: str, branch: str | None, head: str, pr_lookup: PrLookup
) -> tuple[bool, str]:
    pr = pr_lookup(branch) if branch else None
    if pr is not None:
        tag = f"PR #{pr.number}"
        if pr.state == "OPEN":
            return False, f"{tag} is open"
        if pr.state == "MERGED":
            if carried(main, head, pr) or is_ancestor(main, head, base):
                return True, f"{tag} merged"
            return False, f"{tag} merged, but the branch has commits it did not carry"
        if is_ancestor(main, head, base):
            return True, f"{tag} closed; its commits are on {base}"
        return False, f"{tag} closed unmerged"
    if is_ancestor(main, head, base):
        return True, f"no PR; its head is on {base}"
    return False, f"no PR, and its head is not on {base}"


def record_files(records: Path, main_records: Path) -> list[RecordFile]:
    out: list[RecordFile] = []
    for f in sorted(p for p in records.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = f.relative_to(records).as_posix()
        twin = main_records / rel
        if not twin.exists():
            state = "missing"
        elif filecmp.cmp(f, twin, shallow=False):
            state = "same"
        else:
            state = "differs"
        out.append(RecordFile(rel, state))
    return out


def _real_dir_with_files(path: Path) -> int:
    if path.is_symlink() or not path.is_dir():
        return 0
    return sum(1 for p in path.rglob("*") if p.is_file())


def within_roots(main: Path, path: Path) -> bool:
    """Whether the sweep may judge a worktree: one beside the main checkout, or under its
    ``.claude/worktrees/``. Git lists every worktree of the repository wherever it lives, and a
    checkout another tool keeps at a pinned commit (detached on main, under ``~/.config``) read as finished work and was marked for removal (#2751). Anything else is
    kept and named, for a person to remove by hand if it is ours."""
    resolved, root = path.resolve(), main.resolve()
    return resolved.parent == root.parent or (root / ".claude" / "worktrees") in resolved.parents


def strays(worktree: Path) -> list[str]:
    """The ignored files that ``git worktree remove`` would delete and nothing makes again.
    ``var/`` and ``data/`` have rules of their own."""
    listed = git(
        "ls-files", "-z", "--others", "--ignored", "--exclude-standard", cwd=worktree
    ).stdout.split("\0")
    own_rule = (RECORDS_DIR, DATA_DIR)
    return [
        f for f in listed if f and f.split("/")[0] not in own_rule and not _CACHE_FILE.search(f)
    ]


def read_uses() -> list[Use] | None:
    """What this account's processes have open or work in, and what each container, stopped ones
    too, mounts or was started from. ``None`` when either can't be read, which is not "nothing".

    A working directory alone isn't enough: a process elsewhere can hold a file in the worktree
    open (the outside review of 2026-12-27). Another account's processes aren't seen here."""
    if shutil.which("lsof") is None:
        return None
    # lsof exits 1 when it couldn't read some file, with every line that it could read.
    opened = subprocess.run(["lsof", "-nPw", "-Fpcn"], capture_output=True, text=True)
    if not opened.stdout:
        return None
    uses: list[Use] = []
    pid = command = ""
    for line in opened.stdout.splitlines():
        kind, value = line[:1], line[1:]
        if kind == "p":
            pid = value
        elif kind == "c":
            command = value
        elif kind == "n" and value.startswith("/"):
            uses.append(Use(value, f"process {pid} ({command})"))
    if shutil.which("docker") is None:
        return uses
    listed = subprocess.run(["docker", "ps", "-aq"], capture_output=True, text=True)
    if listed.returncode != 0:
        return None
    if not listed.stdout.split():
        return uses
    shown = subprocess.run(
        ["docker", "inspect", *listed.stdout.split()], capture_output=True, text=True
    )
    if shown.returncode != 0:
        return None
    for container in json.loads(shown.stdout):
        by = f"container {container['Name'].lstrip('/')}"
        labels = container["Config"].get("Labels") or {}
        started_from = labels.get("com.docker.compose.project.working_dir")
        mounted = [mount.get("Source") for mount in container.get("Mounts") or []]
        uses += [Use(str(Path(path).resolve()), by) for path in (started_from, *mounted) if path]
    return uses


def used_by(worktree: Path, uses: Sequence[Use] | None) -> str | None:
    if uses is None:
        return "whether something uses it couldn't be read (lsof, docker)"
    root = worktree.resolve()
    inside = sorted({u.by for u in uses if Path(u.path).is_relative_to(root)})
    if not inside:
        return None
    more = f" and {len(inside) - 3} more" if len(inside) > 3 else ""
    return f"in use by {', '.join(inside[:3])}{more}"


def why_kept(worktree: Path, uses: Sequence[Use] | None) -> str | None:
    """Why a worktree whose work is merged stays all the same, or ``None``."""
    left = strays(worktree)
    if left:
        more = ", …" if len(left) > 3 else ""
        return f"{len(left)} ignored files that aren't caches: {', '.join(left[:3])}{more}"
    return used_by(worktree, uses)


def judge(
    main: Path, base: str, wt: Worktree, pr_lookup: PrLookup, uses: Sequence[Use] | None
) -> WorktreeFinding:
    if not within_roots(main, wt.path):
        return WorktreeFinding(
            wt,
            False,
            "outside this checkout's worktree roots (beside it, or .claude/worktrees/): "
            "another tool's, or remove it by hand",
        )
    if wt.prunable:
        return WorktreeFinding(wt, True, "its directory is gone (prune)")
    if wt.locked:
        return WorktreeFinding(wt, False, "locked")
    if wt.branch and is_ancestor(main, wt.head, base) and pr_lookup(wt.branch) is None:
        # A squash merge always leaves a PR, so this isn't merged work: it's a worktree somebody has
        # just made, and removing it would take the folder from under them.
        return WorktreeFinding(
            wt, False, "a branch with no PR and no commit of its own: work that hasn't begun"
        )
    dirty = git("status", "--porcelain", cwd=wt.path).stdout.splitlines()
    if dirty:
        return WorktreeFinding(wt, False, f"uncommitted work in {len(dirty)} paths")
    data_files = _real_dir_with_files(wt.path / DATA_DIR)
    if data_files:
        return WorktreeFinding(
            wt, False, f"a real {DATA_DIR}/ with {data_files} files; move it by hand"
        )
    ok, reason = merged(main, base, wt.branch, wt.head, pr_lookup)
    kept = why_kept(wt.path, uses) if ok else None
    if kept:
        ok, reason = False, f"{reason}, but {kept}"
    records = wt.path / RECORDS_DIR
    found = (
        record_files(records, main / RECORDS_DIR)
        if records.is_dir() and not records.is_symlink()
        else []
    )
    return WorktreeFinding(wt, ok, reason, found)


def survey(main: Path, pr_lookup: PrLookup) -> tuple[list[WorktreeFinding], list[BranchFinding]]:
    base = base_ref(main)
    uses = read_uses()
    trees: list[WorktreeFinding] = []
    held = {git("branch", "--show-current", cwd=main).stdout.strip()}
    for wt in list_worktrees(main):
        if wt.branch:
            held.add(wt.branch)
        trees.append(judge(main, base, wt, pr_lookup, uses))

    branches: list[BranchFinding] = []
    refs = git(
        "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", cwd=main
    ).stdout.splitlines()
    for line in refs:
        name, _, head = line.partition(" ")
        if name == BASE_BRANCH or name in held:
            continue
        ok, reason = merged(main, base, name, head, pr_lookup)
        branches.append(BranchFinding(name, head, ok, reason))
    return trees, branches


def suffixed(rel: str, tag: str) -> str:
    """``a/roll-01.json`` → ``a/roll-01.<tag>.json``; ``a/.head_pin`` → ``a/.head_pin.<tag>``."""
    p = Path(rel)
    return (p.parent / f"{p.stem}.{tag}{p.suffix}").as_posix()


def _place(src: Path, dest: Path) -> str | None:
    """Copy ``src`` to ``dest`` unless an identical file is already there. A different file
    already at ``dest`` is never overwritten."""
    if dest.exists():
        return None if filecmp.cmp(src, dest, shallow=False) else f"{dest} exists and differs"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return None


def preserve(main: Path, finding: WorktreeFinding, archive_root: Path) -> list[str]:
    """Copy the records into the main checkout and the archive, then verify both copies.
    Returns the problems; an empty list means the worktree may go."""
    wt = finding.worktree
    records = wt.path / RECORDS_DIR
    tag = wt.path.name
    archive = archive_root / f"{tag}-{RECORDS_DIR}"
    problems: list[str] = []
    for rf in finding.records:
        src = records / rf.rel
        home = main / RECORDS_DIR / (suffixed(rf.rel, tag) if rf.state == "differs" else rf.rel)
        for dest in (home, archive / rf.rel):
            problem = _place(src, dest)
            if problem:
                problems.append(problem)
            elif not filecmp.cmp(src, dest, shallow=False):
                problems.append(f"{dest} does not match {src} after the copy")
    return problems


def check_archive_root(archive_root: Path, main: Path, trees: Sequence[WorktreeFinding]) -> None:
    root = archive_root.expanduser().resolve()
    for checkout in (main, *(f.worktree.path for f in trees)):
        if root == checkout or checkout in root.parents:
            raise SystemExit(
                f"--archive-root {root} is inside the checkout {checkout}; an archive there dies "
                "with it (or with `git clean -X`)"
            )


def remove(main: Path, wt: Worktree) -> str | None:
    """Remove one worktree and its branch, or say why not. What it holds and what uses it is read
    again here: the survey is of a moment ago, and a sweep of a hundred takes minutes."""
    kept = why_kept(wt.path, read_uses())
    if kept:
        return kept
    removed = git("worktree", "remove", str(wt.path), cwd=main, check=False)
    if removed.returncode != 0:
        return removed.stderr.strip()
    if wt.branch:
        git("branch", "-D", wt.branch, cwd=main)
    return None


def retire(main: Path, branch: str, pr_lookup: PrLookup) -> str:
    """What became of a branch that has just merged, and of the worktree that holds it."""
    base = base_ref(main)
    if branch == BASE_BRANCH:
        return f"{branch} is the base branch: nothing to remove"
    held = [wt for wt in list_worktrees(main) if wt.branch == branch]
    if not held:
        head = git(
            "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=main, check=False
        )
        if head.returncode != 0:
            return f"no worktree or local branch here holds {branch}"
        if git("branch", "--show-current", cwd=main).stdout.strip() == branch:
            return f"kept the branch {branch}: the main checkout is on it"
        ok, reason = merged(main, base, branch, head.stdout.strip(), pr_lookup)
        if not ok:
            return f"kept the branch {branch}: {reason}"
        git("branch", "-D", branch, cwd=main)
        return f"removed the branch {branch}"
    found = judge(main, base, held[0], pr_lookup, read_uses())
    path, reason = found.worktree.path, None if found.remove else found.reason
    only_here = [r.rel for r in found.records if r.state != "same"]
    if reason is None and only_here:
        reason = f"{len(only_here)} records under {RECORDS_DIR}/ that the main checkout lacks"
    if reason is None and found.worktree.prunable:
        git("worktree", "prune", cwd=main)
        git("branch", "-D", branch, cwd=main)
        return f"removed the branch {branch}; its worktree {path} was gone already"
    reason = reason or remove(main, found.worktree)
    if reason:
        return (
            f"kept the worktree {path}: {reason}. Once that is settled: "
            f"git -C {main} worktree remove {path} && git -C {main} branch -D {branch}"
        )
    return f"removed the worktree {path} and its branch {branch}"


def apply(
    main: Path,
    trees: Sequence[WorktreeFinding],
    branches: Sequence[BranchFinding],
    archive_root: Path,
) -> list[str]:
    check_archive_root(archive_root, main, trees)
    archive_root = archive_root.expanduser().resolve()
    problems: list[str] = []
    for f in trees:
        if not f.remove:
            continue
        if f.worktree.prunable:
            git("worktree", "prune", cwd=main)
            continue
        kept = preserve(main, f, archive_root)
        if kept:
            problems += [f"{f.worktree.path} kept: {p}" for p in kept]
            continue
        problem = remove(main, f.worktree)
        if problem:
            problems.append(f"{f.worktree.path} kept: {problem}")
    for b in branches:
        if b.delete:
            git("branch", "-D", b.branch, cwd=main)
    return problems


def render(trees: Sequence[WorktreeFinding], branches: Sequence[BranchFinding]) -> str:
    lines = [f"WORKTREES ({len(trees)} besides the main checkout)"]
    for f in trees:
        wt = f.worktree
        what = wt.branch or f"detached {wt.head[:8]}"
        verdict = "REMOVE" if f.remove else "keep  "
        lines.append(f"  {verdict} {wt.path}  [{what}]  {f.reason}")
        if f.records:
            counts = {s: sum(1 for r in f.records if r.state == s) for s in ("missing", "differs")}
            lines.append(
                f"         {RECORDS_DIR}/: {len(f.records)} files; {counts['missing']} missing "
                f"from the main checkout, {counts['differs']} differ (kept suffixed)"
            )
    lines.append(f"BRANCHES ({len(branches)} held by no worktree)")
    for b in branches:
        lines.append(f"  {'DELETE' if b.delete else 'keep  '} {b.branch}  {b.reason}")
    return "\n".join(lines)


def main(
    argv: Sequence[str] | None = None,
    *,
    cwd: Path | None = None,
    pr_lookup: PrLookup | None = None,
) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="act; without it, only preview")
    ap.add_argument(
        "--archive-root",
        type=Path,
        help="required with --apply: where each worktree's var/ is archived, outside any checkout",
    )
    ap.add_argument(
        "--retire",
        metavar="BRANCH",
        help="after its merge: remove this branch and its worktree if nothing is lost, or say why not",
    )
    ap.add_argument(
        "--record-release",
        metavar="TAG",
        help="with --apply, at a release cut (step 8): write the verdict to "
        "site/content/releases/TAG/housekeeping.yaml, which check_release_packages.py reads",
    )
    ap.add_argument(
        "--evidence-purged",
        metavar="N",
        type=int,
        help="with --record-release, from 2.4.0: how many scenarios' page evidence "
        "`squadops scenarios purge-evidence` purged at this cut (SIP-0113 §10p ruling 8)",
    )
    args = ap.parse_args(argv)
    if args.retire and (args.apply or args.archive_root or args.record_release):
        ap.error("--retire judges one branch by itself: it takes no other option")
    if args.apply and args.archive_root is None:
        ap.error("--apply requires --archive-root")
    if args.record_release and not args.apply:
        ap.error("--record-release records an applied run: it requires --apply")
    if args.evidence_purged is not None and (not args.record_release or args.evidence_purged < 0):
        ap.error("--evidence-purged is a count of zero or more, recorded with --record-release")
    main_path = main_checkout(cwd or Path.cwd())
    if args.retire:
        print(retire(main_path, args.retire, pr_lookup or gh_pr_lookup(main_path)))
        return 0
    trees, branches = survey(main_path, pr_lookup or gh_pr_lookup(main_path))
    print(render(trees, branches))
    if not args.apply:
        print("\npreview only; --apply --archive-root <dir> acts")
        return 0
    problems = apply(main_path, trees, branches, args.archive_root)
    for p in problems:
        print(f"  ✗ {p}")
    print(f"\napplied; {len(problems)} problems")
    if args.record_release:
        path = record_release(
            main_path, args.record_release, trees, branches, problems, args.evidence_purged
        )
        print(f"recorded: {path.relative_to(main_path)}")
    return 1 if problems else 0


def record_release(
    main: Path,
    tag: str,
    trees: Sequence[WorktreeFinding],
    branches: Sequence[BranchFinding],
    problems: Sequence[str],
    evidence_purged: int | None = None,
) -> Path:
    """Cut step 8's record (#1957), beside the release package: what this run removed, and every
    problem it left. ``check_release_packages.py`` refuses the release until it exists, clean."""
    import yaml

    target = main / "site" / "content" / "releases" / tag / "housekeeping.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "tag": tag,
        "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "worktrees_removed": sorted(str(f.worktree.path) for f in trees if f.remove),
        "branches_deleted": sorted(b.branch for b in branches if b.delete),
        "problems": list(problems),
        # SIP-0113 §10p ruling 8: the line's page evidence, purged at its cut, from 2.4.0.
        **({"scenario_evidence_purged": evidence_purged} if evidence_purged is not None else {}),
    }
    target.write_text(yaml.safe_dump(record, sort_keys=False), encoding="utf-8")
    return target


if __name__ == "__main__":
    sys.exit(main())
