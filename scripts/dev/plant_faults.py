#!/usr/bin/env python3
"""Plant faults: break the project in one place, run a few tests, and say whether one notices (#3881).

    python scripts/dev/plant_faults.py faults.yaml [--workers 4] [--timeout 120]

    tests: [tests/unit/cycles/test_x.py]
    faults:
      - name: a paused run is read as over
        path: src/squadops/cycles/x.py
        find: 'if run.status in OVER:'       # occurs exactly once in the file
        replace: 'if run.status not in LIVE:'

It copies the checkout that it is called from as it stands, uncommitted work included, and never
changes it. A few copies serve every fault, one after another, and each is put back in between. The
tests run once with no fault first. The exit code is 0 only when every fault was caught.

A run keeps everything in ``<temporary folder>/squadops-faults/<run id>/`` and removes that folder at
its end. A run that was killed can't, so the next one does. A dead wrapper isn't proof that nobody
uses the folder: the tests it started may still be running. So a run holds a lock on a file in its
folder, its test processes inherit the lock, and only a folder whose lock is free is removed. What
can't be judged is kept and named.

The lock is held by whoever has its file descriptor, and Python's ``subprocess`` doesn't pass it on by
itself. So a program that a test started, and that outlives the test process, keeps no folder.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import functools
import os
import queue
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import yaml

FOLDER = "squadops-faults"
LOCK = "lock"

CAUGHT = "caught"
TIMED_OUT = "caught by a timeout"
NOT_CAUGHT = "NOT CAUGHT"
NOT_APPLIED = "NOT APPLIED"
NOTHING_RAN = "NOTHING RAN"


class Fault(NamedTuple):
    name: str
    path: str
    find: str
    replace: str


class Stopped(Exception):
    """A signal asked the run to end."""


class Stop:
    """Which signal came. It is only noted: raised from a handler, it could lose a process that was
    just started, or cut the removal short."""

    signum = 0

    def __call__(self, signum: int, _frame: object) -> None:
        self.signum = signum


@dataclass(frozen=True)
class Run:
    folder: Path
    lock: int
    tests: list[str]
    limit: float
    stop: Stop


# --- the input -------------------------------------------------------------------------------


def read(file: Path) -> tuple[list[str], list[Fault]]:
    try:
        given = yaml.safe_load(file.read_text())
    except (OSError, yaml.YAMLError) as e:
        sys.exit(f"{file}: {e}")
    given = given if isinstance(given, dict) else {}
    tests, faults = given.get("tests"), given.get("faults")
    if not (isinstance(tests, list) and tests and all(isinstance(t, str) for t in tests)):
        sys.exit(f"{file}: `tests` is a list of pytest paths")
    for path in (Path(t.split("::")[0]) for t in tests):
        if path.is_absolute() or ".." in path.parts:
            sys.exit(f"{file}: {path} isn't relative to the project, so it isn't the copy's test")
    if not (isinstance(faults, list) and faults):
        sys.exit(f"{file}: `faults` is a list, with one fault at least")
    for n, fault in enumerate(faults, 1):
        keys = set(fault) if isinstance(fault, dict) else set()
        if keys != set(Fault._fields) or not all(isinstance(v, str) for v in fault.values()):
            sys.exit(f"{file}: fault {n} has name, path, find and replace, and each is text")
    return tests, [Fault(**fault) for fault in faults]


# --- the folder of a run ---------------------------------------------------------------------


def remove(folder: Path) -> None:
    """Remove a folder, never through a link. Its lock file goes last: a removal that is cut short
    leaves a folder that the next run can still judge."""
    for at, inner, _files in os.walk(folder):
        for path in (os.path.join(at, name) for name in inner):
            if not os.path.islink(path):
                os.chmod(path, 0o700)  # a test may have left one that can't be written to
    for entry in list(os.scandir(folder)):
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        elif entry.name != LOCK:
            os.unlink(entry.path)
    (folder / LOCK).unlink(missing_ok=True)
    folder.rmdir()


def remove_a_dead_runs(folder: Path) -> str:
    """Remove a folder that nobody uses. Otherwise, why it is kept."""
    try:
        if not stat.S_ISDIR(folder.lstat().st_mode):
            return "not a folder"
        lock = os.open(folder / LOCK, os.O_RDWR | os.O_NOFOLLOW)
    except OSError as e:
        return f"its lock file can't be read ({e.strerror})"
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        remove(folder)
    except BlockingIOError:
        return "in use"
    except OSError as e:
        return f"it can't be removed ({e})"
    finally:
        os.close(lock)
    return ""


def sweep(root: Path) -> None:
    for folder in sorted(root.iterdir()):
        kept = remove_a_dead_runs(folder)
        print(f"kept, {kept}: {folder}" if kept else f"removed, a dead run's: {folder}", flush=True)


def shared_folder() -> Path:
    root = Path(tempfile.gettempdir()).resolve() / FOLDER
    root.mkdir(exist_ok=True)
    if root.is_symlink():
        sys.exit(f"{root} is a link, and nothing is removed through one")
    if root.stat().st_uid == os.getuid():
        root.chmod(0o1777)  # as /tmp itself: the accounts of a host share it
    return root


@contextlib.contextmanager
def own_folder(root: Path) -> Iterator[tuple[Path, int]]:
    folder = Path(tempfile.mkdtemp(prefix=time.strftime("%m%d-%H%M-"), dir=root))
    try:
        # Locked before it has its name, so that no other run ever finds it there and free.
        lock = os.open(folder / f"{LOCK}.new", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        os.rename(folder / f"{LOCK}.new", folder / LOCK)
        yield folder, lock
    finally:
        remove(folder)


# --- the copies ------------------------------------------------------------------------------


def git(folder: Path, *args: str, **env: str) -> str:
    """Git in ``folder``. A git hook's variables name the hook's own repository, and the command would
    work on that one, so they are left out. A session of its own: Ctrl-C is this run's to answer."""
    done = subprocess.run(
        ["git", "-C", str(folder), *args],
        env=plain_environment() | env,
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        start_new_session=True,
    )
    if done.returncode != 0:
        sys.exit(f"git {' '.join(args)} in {folder}: {done.stderr.strip()}")
    return done.stdout


@functools.cache
def plain_environment() -> dict[str, str]:
    asked = ["git", "rev-parse", "--local-env-vars"]
    left_out = subprocess.run(asked, capture_output=True, text=True, check=True).stdout.split()
    # Compiled files outside the copy would outlive the fault that they were compiled with.
    left_out.append("PYTHONPYCACHEPREFIX")
    return {name: value for name, value in os.environ.items() if name not in left_out}


def copy_git(copy: Path, *args: str) -> str:
    """Git in a copy: on the copy's own repository or on none, and without the person's settings."""
    settings = ["user.name=plant_faults", "user.email=plant_faults@localhost", "gc.auto=0"]
    options = ["--git-dir=.git", *(part for s in settings for part in ("-c", s))]
    return git(copy, *options, *args, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def copy_checkout(checkout: Path, copy: Path) -> str:
    """The checkout's tracked files and its untracked ones that aren't ignored, as they are on disk.
    The commit that the copy is put back to."""
    listed = git(checkout, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    copy.mkdir()
    for name in sorted(set(listed.split("\0")) - {""}):
        source, target = checkout / name, copy / name
        if not os.path.lexists(source):
            continue  # deleted, and not committed yet
        if source.is_dir() and not source.is_symlink():
            print(f"left out, a repository of its own: {name}", flush=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
    copy_git(copy, "init", "--quiet")
    copy_git(copy, "add", "--all", "--force")
    copy_git(copy, "commit", "--quiet", "--message", "the checkout as it stood")
    return copy_git(copy, "rev-parse", "HEAD").strip()


def beside(copy: Path, suffix: str) -> Path:
    return copy.with_name(copy.name + suffix)


def put_back(copy: Path, commit: str) -> None:
    copy_git(copy, "reset", "--quiet", "--hard", commit)
    # Twice -f: once leaves a repository that a test made.
    copy_git(copy, "clean", "--quiet", "-ffdx")
    if beside(copy, ".tmp").exists():
        remove(beside(copy, ".tmp"))
    beside(copy, ".tmp").mkdir()
    beside(copy, ".xml").unlink(missing_ok=True)


def plant(copy: Path, fault: Fault) -> str:
    """Change the copy's file. Otherwise, why the fault can't be planted."""
    target = copy / fault.path
    if not target.resolve().is_relative_to(copy):
        return f"{fault.path} is outside the project"
    if not target.is_file():
        return f"there is no file {fault.path}"
    if fault.find == fault.replace:
        return "it changes nothing"
    was, find = target.read_bytes(), fault.find.encode()
    if was.count(find) != 1:
        return f"its text occurs {was.count(find)} times in {fault.path}"
    target.write_bytes(was.replace(find, fault.replace.encode()))
    return ""


# --- one run of the tests --------------------------------------------------------------------


def end_group(proc: subprocess.Popen) -> None:
    """End the test run's whole process group, and with it what the tests left running: the copy is the
    next fault's. A program that was given a session of its own isn't in the group."""
    for _ in range(200):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            return  # nobody is left; macOS gives the second where only ended ones are
        proc.poll()
        time.sleep(0.05)


def verdict(copy: Path, code: int) -> tuple[str, str]:
    """What pytest's own report says. A test that was skipped didn't run, and neither did one whose
    file couldn't be imported: the report has that file as a case without a class."""
    ran, report = 0, beside(copy, ".xml")
    for case in ET.parse(report).iter("testcase") if report.exists() else ():
        if case.find("skipped") is not None or not case.get("classname"):
            continue
        ran += 1
        if case.find("failure") is not None or case.find("error") is not None:
            return CAUGHT, f"{case.get('classname')}::{case.get('name')}"
    if ran and code == 0:
        return NOT_CAUGHT, f"{ran} passed"
    said = output(copy)
    errors = [line for line in said if line.startswith("ERROR")]
    last = said[-1].strip("= ") if said else "it said nothing"
    return NOTHING_RAN, errors[-1] if errors else f"pytest ended with {code}: {last}"


def output(copy: Path) -> list[str]:
    return beside(copy, ".txt").read_text(errors="replace").splitlines()


def try_tests(run: Run, copy: Path) -> tuple[str, str]:
    environment = plain_environment() | {
        "PYTHONPATH": f"{copy / 'src'}{os.pathsep}{copy}",  # before the editable install's checkout
        "TMPDIR": str(beside(copy, ".tmp")),
    }
    report = f"--junitxml={beside(copy, '.xml')}"
    with beside(copy, ".txt").open("wb") as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "pytest", "-x", "--color=no", report, *run.tests],
            cwd=copy,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=(run.lock,),
        )
    try:
        until = time.monotonic() + run.limit
        while proc.poll() is None:
            if run.stop.signum:
                raise Stopped
            if time.monotonic() > until:
                return TIMED_OUT, f"still going after {run.limit:g} s"
            time.sleep(0.05)
    finally:
        end_group(proc)
    return verdict(copy, proc.returncode)


# --- the whole run ---------------------------------------------------------------------------


def plant_all(run: Run, checkout: Path, faults: list[Fault], workers: int) -> int:
    copies = [run.folder / str(n) for n in range(min(workers, len(faults)))]
    commit = copy_checkout(checkout, copies[0])
    for other in copies[1:]:
        shutil.copytree(copies[0], other, symlinks=True)
    free: queue.SimpleQueue[Path] = queue.SimpleQueue()
    for copy in copies:
        free.put(copy)

    def one(fault: Fault | None) -> tuple[str, str]:
        copy = free.get()
        try:
            put_back(copy, commit)
            if fault and (why := plant(copy, fault)):
                return NOT_APPLIED, why
            return try_tests(run, copy)
        finally:
            free.put(copy)

    kind, detail = one(None)
    if kind != NOT_CAUGHT:
        print("\n".join(output(copies[0])[-20:]))
        print(f"THE CONTROL FAILS, so no fault was planted: {detail}")
        return 1
    print(f"control: {detail}", flush=True)

    caught = 0
    with ThreadPoolExecutor(len(copies)) as pool:
        try:
            for fault, (kind, detail) in zip(faults, pool.map(one, faults), strict=True):
                caught += kind in (CAUGHT, TIMED_OUT)
                print(f"{kind}: {fault.name} | {detail}", flush=True)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    print(f"{caught} of {len(faults)} caught")
    return 0 if caught == len(faults) else 1


def positive(text: str) -> int:
    if int(text) < 1:
        raise ValueError
    return int(text)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Break the project on purpose, and see who notices."
    )
    parser.add_argument("faults", type=Path, help="a YAML file with `tests` and `faults`")
    parser.add_argument("--workers", type=positive, default=4, help="how many copies (default 4)")
    parser.add_argument(
        "--timeout",
        type=positive,
        default=120,
        help="seconds for one run of the tests (default 120)",
    )
    args = parser.parse_args()
    tests, faults = read(args.faults)
    checkout = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").rstrip("\n"))

    stop = Stop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, stop)
    root = shared_folder()
    sweep(root)
    try:
        with own_folder(root) as (folder, lock):
            print(f"copying {checkout} to {folder}", flush=True)
            run = Run(folder, lock, tests, args.timeout, stop)
            return plant_all(run, checkout, faults, args.workers)
    except Stopped:
        print(f"stopped by {signal.Signals(stop.signum).name}")
        return 128 + stop.signum


if __name__ == "__main__":
    sys.exit(main())
