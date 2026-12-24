#!/usr/bin/env python3
"""Restart the Studio worker by hand, onto one named commit of main (SIP-0117 R5.63; #3533).

# Platform: dev-mac (ps, ioreg and launchctl, as macOS has them)

Until the worker's launcher is installed, the worker moves to a deploy's commit by hand. This is
that restart, as one command, run from the checkout the worker runs from:

    restart_studio_worker.py --commit <the full commit> --env-file ~/.config/squadops/worker.env

In this order:

1. **It reads, and refuses by name before anything changes.** The commit is a full id on
   ``origin/main``. The checkout is on ``main`` with no tracked change, and at the commit or
   behind it. The worker's service isn't loaded, since launchd restarts that worker itself. The
   env file is a worker's settings. At most one worker runs. A commit that changes what
   ``pyproject.toml`` declares to install, or a file under ``requirements/``, is refused until
   you say the environment is installed (``--deps-installed``): the script never installs.
2. **It waits until the Mac is free:** unlocked, its session on the console, and untouched for
   ``--idle-seconds``. The worker opens Studio when it starts, which would take the screen from
   a person using it.
3. **It stops the running worker,** before the checkout moves: a worker imports as it goes, so
   a checkout moved under it would run two revisions at once. ``--stop drained`` (the default)
   sends SIGUSR1 and waits for the play it holds to be submitted. Only a worker this script
   started, from a commit that drains, is drained: SIGUSR1 ends any other at once with no word
   to the runtime, so that one is refused until you ask for ``--stop at-once`` (SIGTERM).
4. **It moves the checkout to the commit,** forward only.
5. **It starts the worker** from the checkout, with the env file's settings and the commit as
   ``SQUADOPS_GIT_SHA``, which the worker registers as its revision. The environment is the
   service's: the env file's settings and no variable of the shell that ran the script.
6. **It waits for the worker's own status file to say it registered,** and says what it read.

It exits 0 when the worker registered, 2 when it refused and changed nothing, and 1 when it
stopped part-way, saying what runs now. It never installs, never ends a process by force, and
never moves the checkout back.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from squadops._version import GIT_SHA_ENV
from squadops.remote_execution.host_service import (
    LABEL,
    ServicePaths,
    parse_env_file,
    worker_config,
)
from squadops.remote_execution.workers import is_full_commit

REPO = Path(__file__).resolve().parents[2]
WORKER_MODULE = "squadops.remote_execution.worker_main"
#: The first commit of main whose worker drains on SIGUSR1 and says so in its last heartbeat
#: (SIP-0117 R5.62, PR #3800). An earlier worker has no handler for the signal, and it ends.
DRAINS_FROM = "a7210b61ee3fcafc6a76ffbea9794588f068893b"
#: The lock files' directory. A commit that changes one changes what an environment holds.
REQUIREMENTS = "requirements"
#: What launchd gives a LaunchAgent to find programs with, so a hand start finds what the
#: service finds and nothing else.
SERVICE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
#: How long a worker stopped at once is waited for: its last heartbeat waits ten seconds.
STOP_SECONDS = 30.0
POLL_SECONDS = 5.0


class Refused(Exception):
    """The restart can't be made as asked. Nothing was changed."""


class StoppedPartWay(Exception):
    """Something was changed and the restart didn't finish. The message says what runs now."""


@dataclass(frozen=True)
class Reading:
    """The Mac, as a restart reads it before it takes the screen."""

    locked: bool
    session_available: bool
    idle_seconds: float

    def not_free(self, idle_needed: float) -> str:
        """Why the Mac isn't free for the restart, or ``""``."""
        if self.locked:
            return "the screen is locked"
        if not self.session_available:
            return "its session isn't on the console"
        if self.idle_seconds < idle_needed:
            return (
                f"it was touched {self.idle_seconds:.0f} s ago, and the restart waits for "
                f"{idle_needed:.0f} s untouched"
            )
        return ""


class Mac:
    """What the restart reads of its host and does to it."""

    def service_loaded(self) -> bool:
        done = subprocess.run(
            ["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        return done.returncode == 0

    def reading(self) -> Reading:
        from adapters.remote_execution.game_dev_roblox_studio.studio_app import MacStudioApp

        # The three readings are the host's own and read nothing of the app.
        host = MacStudioApp(Path("/Applications/RobloxStudio.app"))
        return Reading(host.locked(), host.session_available(), host.idle_seconds())

    def workers(self) -> list[int]:
        done = subprocess.run(
            ["ps", "-axo", "pid=,uid=,command="], capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            raise OSError(f"ps failed: {done.stderr.strip() or done.returncode}")
        return worker_pids_in(done.stdout, os.getuid())

    def alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def signal(self, pid: int, signum: signal.Signals) -> None:
        os.kill(pid, signum)

    def start(self, command: list[str], *, cwd: Path, env: Mapping[str, str], log: Path) -> int:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as out:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=dict(env),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        return process.pid

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def monotonic(self) -> float:
        return time.monotonic()

    def now(self) -> datetime:
        return datetime.now(UTC)


def worker_pids_in(ps: str, uid: int) -> list[int]:
    """The ids of ``uid``'s worker processes in ``ps -axo pid=,uid=,command=``'s output: each
    process whose command runs the worker's module with ``-m``."""
    found = []
    for line in ps.splitlines():
        fields = line.split()
        if len(fields) < 4 or not (fields[0].isdigit() and fields[1].isdigit()):
            continue
        words = fields[2:]
        runs_it = any(flag == "-m" and module == WORKER_MODULE for flag, module in pairwise(words))
        if runs_it and int(fields[1]) == uid:
            found.append(int(fields[0]))
    return sorted(found)


def _git(checkout: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(checkout), *args], capture_output=True, text=True, check=False
    )


def _git_out(checkout: Path, *args: str) -> str:
    done = _git(checkout, *args)
    if done.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed in {checkout}: {done.stderr.strip()}")
    return done.stdout.strip()


def _is_ancestor(checkout: Path, older: str, newer: str) -> bool:
    done = _git(checkout, "merge-base", "--is-ancestor", older, newer)
    if done.returncode not in (0, 1):
        raise Refused(
            f"git can't compare {older} with {newer} in {checkout}: {done.stderr.strip()}"
        )
    return done.returncode == 0


def read_checkout(checkout: Path, commit: str, *, deps_installed: bool) -> str:
    """The checkout's head, once it is known that the checkout can move to ``commit`` forward
    and run it. Raises ``Refused`` naming why it can't."""
    branch = _git(checkout, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if branch != "main":
        raise Refused(
            f"{checkout} is on {branch or 'no branch'}, and the worker runs from a checkout on main"
        )
    # Each line is two status letters, a space and the path. The first letter can be a space,
    # so the output is read as git wrote it.
    status = _git(checkout, "status", "--porcelain", "--untracked-files=no")
    if status.returncode != 0:
        raise Refused(f"git status failed in {checkout}: {status.stderr.strip()}")
    changed = status.stdout.splitlines()
    if changed:
        shown = ", ".join(line[3:] for line in changed[:5])
        raise Refused(
            f"{checkout} has {len(changed)} tracked change(s) ({shown}"
            f"{', ...' if len(changed) > 5 else ''}): commit or put them aside first"
        )
    if _git(checkout, "cat-file", "-e", f"{commit}^{{commit}}").returncode != 0:
        raise Refused(f"{commit} isn't a commit {checkout} has, after fetching origin's main")
    if not _is_ancestor(checkout, commit, "origin/main"):
        raise Refused(f"{commit} isn't on origin/main, and the worker runs a commit of main")
    head = _git_out(checkout, "rev-parse", "HEAD")
    if head != commit and not _is_ancestor(checkout, head, commit):
        raise Refused(
            f"{checkout} is at {head}, which isn't behind {commit}: this script moves a "
            "checkout forward only. To run an earlier commit, put the checkout there yourself "
            "and name that commit"
        )
    if head != commit and not deps_installed:
        moved = dependency_changes(checkout, head, commit)
        if moved:
            raise Refused(
                f"{commit} changes what the environment is installed from "
                f"({', '.join(moved)}), and this script installs nothing: install it, then "
                "run again with --deps-installed"
            )
    return head


def dependency_changes(checkout: Path, head: str, commit: str) -> list[str]:
    """What differs between ``head`` and ``commit`` in what an environment is installed from:
    the lock files, and what ``pyproject.toml`` declares to install. Another change to
    ``pyproject.toml`` (a version, a tool's settings) installs nothing new."""
    moved = _git_out(checkout, "diff", "--name-only", head, commit, "--", REQUIREMENTS)
    changed = moved.splitlines()
    if _declared(checkout, head) != _declared(checkout, commit):
        changed.append("pyproject.toml's dependencies")
    return changed


def _declared(checkout: Path, revision: str) -> dict[str, object]:
    """What ``pyproject.toml`` at ``revision`` declares to install."""
    text = _git_out(checkout, "show", f"{revision}:pyproject.toml")
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"pyproject.toml at {revision} can't be read: {e}") from e
    project = document.get("project", {})
    return {
        "requires-python": project.get("requires-python"),
        "dependencies": project.get("dependencies"),
        "optional-dependencies": project.get("optional-dependencies"),
        "build-system": document.get("build-system"),
    }


def _record_path(paths: ServicePaths) -> Path:
    return paths.logs / "worker-hand-start.json"


def _started_by_hand(paths: ServicePaths) -> dict[str, object] | None:
    """The record of the worker this script last started, or ``None`` when there is none."""
    path = _record_path(paths)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise Refused(f"{path} isn't the record this script writes ({e}): remove it") from e
    if not isinstance(record, dict) or not {"pid", "commit"} <= set(record):
        raise Refused(f"{path} isn't the record this script writes: remove it")
    return record


def how_to_stop(
    running: list[int], stop: str, checkout: Path, paths: ServicePaths, drains_from: str
) -> tuple[int, signal.Signals] | None:
    """The worker to stop and the signal that stops it as asked, or ``None`` when none runs.
    Raises ``Refused`` for two workers, and for a drain asked of a worker not known to drain."""
    if not running:
        return None
    if len(running) > 1:
        raise Refused(
            f"{len(running)} workers run (pids {', '.join(map(str, running))}), and one "
            "restart replaces one worker: stop the ones that shouldn't run"
        )
    [pid] = running
    if stop == "at-once":
        return pid, signal.SIGTERM
    record = _started_by_hand(paths)
    started_here = record is not None and record["pid"] == pid
    if not started_here or not _is_ancestor(checkout, drains_from, str(record["commit"])):
        raise Refused(
            f"worker {pid} isn't known to drain: "
            + (
                f"this script started it from {record['commit']}, from before a worker drained"
                if started_here
                else "this script didn't start it"
            )
            + ". SIGUSR1 would end it at once with no word to the runtime. Run again with "
            "--stop at-once, which abandons a play in flight"
        )
    return pid, signal.SIGUSR1


def wait_for_the_mac(mac: Mac, idle_needed: float, wait_seconds: float, say) -> None:
    """Returns when the Mac is free. Raises ``Refused`` when it isn't within ``wait_seconds``,
    or when it can't be read: a person's absence is never guessed."""
    deadline = mac.monotonic() + wait_seconds
    said = ""
    while True:
        try:
            why = mac.reading().not_free(idle_needed)
        except OSError as e:
            raise Refused(f"the Mac's state can't be read, so it isn't taken: {e}") from e
        if not why:
            return
        if mac.monotonic() >= deadline:
            raise Refused(
                f"the Mac wasn't free within {wait_seconds / 60:g} minutes: {why}. Nothing "
                "was changed"
            )
        if why.split(",")[0] != said:
            said = why.split(",")[0]
            say(f"waiting for the Mac: {why}")
        mac.sleep(POLL_SECONDS)


def stop_the_worker(mac: Mac, pid: int, signum: signal.Signals, drain_seconds: float, say) -> None:
    """Stop worker ``pid`` and wait until it is gone. Raises ``StoppedPartWay`` when it still
    runs after its time: it is never ended by force."""
    drained = signum is signal.SIGUSR1
    wait = drain_seconds if drained else STOP_SECONDS
    say(
        f"worker {pid}: asked to drain (SIGUSR1), waiting up to {wait / 60:g} minutes for the "
        "play it holds"
        if drained
        else f"worker {pid}: asked to stop at once (SIGTERM)"
    )
    try:
        mac.signal(pid, signum)
    except ProcessLookupError:
        return
    deadline = mac.monotonic() + wait
    while mac.alive(pid):
        if mac.monotonic() >= deadline:
            raise StoppedPartWay(
                f"worker {pid} still runs {wait:g} s after it was asked to "
                + (
                    "drain. It takes no new play and exits when the one it holds is "
                    "submitted. Run this again once it has, or with --stop at-once"
                    if drained
                    else "stop. It wasn't ended by force"
                )
                + ". The checkout wasn't moved and no worker was started"
            )
        mac.sleep(min(POLL_SECONDS, 2.0))


def worker_environment(values: Mapping[str, str], commit: str, home: Path) -> dict[str, str]:
    """What the worker is started with: the env file's settings, the commit it runs from, and
    what launchd gives a LaunchAgent. Nothing of the shell that ran the script."""
    kept = {name: os.environ[name] for name in ("USER", "LOGNAME", "TMPDIR") if name in os.environ}
    return {**kept, "HOME": str(home), "PATH": SERVICE_PATH, **values, GIT_SHA_ENV: commit}


def confirm_the_start(
    mac: Mac, pid: int, status_file: Path, started: datetime, start_seconds: float, log: Path,
    log_from: int,
) -> dict[str, object]:  # fmt: skip
    """The worker's status once it says it registered since ``started``. Raises
    ``StoppedPartWay`` when it exited, or hasn't registered within ``start_seconds``."""
    deadline = mac.monotonic() + start_seconds
    status: dict[str, object] = {}
    while True:
        status = _status_since(status_file, started) or status
        if status.get("registered_at"):
            return status
        if not mac.alive(pid):
            raise StoppedPartWay(
                f"the worker (pid {pid}) exited before it registered. No worker runs now. "
                f"Its last lines, from {log}:\n{_tail(log, log_from)}"
            )
        if mac.monotonic() >= deadline:
            raise StoppedPartWay(
                f"the worker (pid {pid}) runs and hasn't registered after {start_seconds:g} s. "
                f"It was left running. Its status says: {_said(status)}"
            )
        mac.sleep(min(POLL_SECONDS, 2.0))


def _status_since(status_file: Path, started: datetime) -> dict[str, object] | None:
    """The status the worker started at ``started`` wrote, or ``None`` while the file is the
    earlier worker's or isn't there yet."""
    try:
        status = json.loads(status_file.read_text(encoding="utf-8"))
        written = datetime.fromisoformat(status["started_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return status if written >= started else None


def _said(status: Mapping[str, object]) -> str:
    if not status:
        return "nothing yet (it wrote no status)"
    said = {k: status.get(k) for k in ("tool_ready", "tool_note", "last_unreachable")}
    return ", ".join(f"{k}={v!r}" for k, v in said.items())


def _tail(log: Path, start: int, lines: int = 15) -> str:
    try:
        with log.open("rb") as f:
            f.seek(start)
            text = f.read().decode("utf-8", errors="replace")
    except OSError as e:
        return f"(the log can't be read: {e})"
    return "\n".join(text.splitlines()[-lines:]) or "(it wrote nothing)"


def restart(
    options: argparse.Namespace, mac: Mac, home: Path, *, drains_from: str = DRAINS_FROM, say=print
) -> None:
    paths = ServicePaths(home)
    checkout: Path = options.checkout.expanduser().resolve()
    commit: str = options.commit

    # 1. Read, and refuse before anything changes.
    if not is_full_commit(commit):
        raise Refused(
            f"--commit is {commit!r}, and the worker registers a full commit id (40 lowercase "
            "hexadecimal characters)"
        )
    if mac.service_loaded():
        raise Refused(
            f"the worker's service ({LABEL}) is loaded, and launchd restarts that worker "
            "itself: a worker started beside it would be a second one under the same id"
        )
    env_file: Path = options.env_file.expanduser()
    try:
        values = parse_env_file(env_file.read_text(encoding="utf-8"), str(env_file))
        config = worker_config(values)
    except (OSError, ValueError) as e:
        raise Refused(f"{env_file} isn't a worker's settings: {e}") from e
    python: Path = (options.python or checkout / ".venv" / "bin" / "python").expanduser()
    if not python.is_file():
        raise Refused(f"{python} isn't there: the worker runs on the checkout's environment")
    fetched = _git(checkout, "fetch", "--quiet", "origin", "main")
    if fetched.returncode != 0:
        raise Refused(f"origin's main couldn't be fetched: {fetched.stderr.strip()}")
    head = read_checkout(checkout, commit, deps_installed=options.deps_installed)
    running = mac.workers()
    stopping = how_to_stop(running, options.stop, checkout, paths, drains_from)

    say(f"worker {config.worker_id}: {checkout} is at {head}, and is asked to run {commit}")
    if options.dry_run:
        say(
            "dry run, nothing changed. It would wait for the Mac, "
            + (f"stop worker {stopping[0]} ({stopping[1].name}), " if stopping else "")
            + ("move the checkout, " if head != commit else "")
            + "and start the worker"
        )
        return

    # 2. Wait until the Mac is free, then read again what the wait may have changed.
    wait_for_the_mac(mac, options.idle_seconds, options.wait_minutes * 60, say)
    if mac.workers() != running:
        raise Refused(
            f"the workers running changed while the Mac was waited for (pids {running} "
            f"before, {mac.workers()} now): run again"
        )
    if read_checkout(checkout, commit, deps_installed=options.deps_installed) != head:
        raise Refused(f"{checkout} moved while the Mac was waited for: run again")

    # 3. Stop the running worker, before the checkout moves under it.
    if stopping is not None:
        stop_the_worker(mac, *stopping, options.drain_minutes * 60, say)

    # 4. Move the checkout, forward only.
    if head != commit:
        moved = _git(checkout, "merge", "--ff-only", "--quiet", commit)
        if moved.returncode != 0:
            raise StoppedPartWay(
                f"{checkout} couldn't be moved to {commit}: {moved.stderr.strip()}. "
                + ("The worker was stopped, and no" if stopping else "No")
                + " worker runs now"
            )
        say(f"{checkout} moved to {commit}")

    # 5. Start the worker, stating the commit it runs from.
    log_from = paths.log.stat().st_size if paths.log.is_file() else 0
    started = mac.now()
    pid = mac.start(
        [str(python), "-m", WORKER_MODULE],
        cwd=checkout,
        env=worker_environment(values, commit, home),
        log=paths.log,
    )
    _record(paths, {"pid": pid, "commit": commit, "checkout": str(checkout),
                    "started_at": started.isoformat(timespec="seconds")})  # fmt: skip
    say(f"worker started (pid {pid}), logging to {paths.log}")

    # 6. Its own status says whether it registered.
    status = confirm_the_start(
        mac, pid, Path(config.status_file).expanduser(), started, options.start_seconds, paths.log,
        log_from,
    )  # fmt: skip
    say(
        f"worker {config.worker_id} runs {commit} and registered as session "
        f"{status.get('session_id')}. On the runtime, `squadops workers show "
        f"{config.worker_id}` reads this commit as its revision"
    )


def _record(paths: ServicePaths, record: dict[str, object]) -> None:
    path = _record_path(paths)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.chmod(partial, 0o600)
    os.replace(partial, path)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--commit", required=True, help="the full commit of main to run")
    parser.add_argument("--env-file", type=Path, required=True, help="the worker's settings")
    parser.add_argument(
        "--checkout", type=Path, default=REPO, help="the checkout the worker runs from"
    )
    parser.add_argument("--python", type=Path, help="default: the checkout's .venv/bin/python")
    parser.add_argument(
        "--stop", choices=("drained", "at-once"), default="drained",
        help="drained: the play in flight is submitted first. at-once: it is abandoned",
    )  # fmt: skip
    parser.add_argument("--idle-seconds", type=float, default=120.0)
    parser.add_argument("--wait-minutes", type=float, default=60.0)
    parser.add_argument("--drain-minutes", type=float, default=30.0)
    parser.add_argument("--start-seconds", type=float, default=300.0)
    parser.add_argument(
        "--deps-installed", action="store_true",
        help="the checkout's environment already holds what the commit installs",
    )  # fmt: skip
    parser.add_argument("--dry-run", action="store_true", help="read and refuse, change nothing")
    return parser


def main(
    argv: list[str] | None = None,
    *,
    mac: Mac | None = None,
    home: Path | None = None,
    drains_from: str = DRAINS_FROM,
) -> int:
    options = _parser().parse_args(argv)
    for name in ("idle_seconds", "wait_minutes", "drain_minutes", "start_seconds"):
        if getattr(options, name) < 0:
            raise SystemExit(f"--{name.replace('_', '-')} can't be below zero")
    if mac is None:
        if sys.platform != "darwin":
            raise SystemExit("restart_studio_worker.py runs on the dev-mac profile only")
        mac = Mac()
    try:
        restart(options, mac, home or Path.home(), drains_from=drains_from)
    except Refused as e:
        print(f"refused, nothing changed: {e}", file=sys.stderr)
        return 2
    except StoppedPartWay as e:
        print(f"stopped part-way: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
