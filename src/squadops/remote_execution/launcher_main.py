"""The worker launcher's entrypoint (SIP-0117 R5.64, #3533).

# Platform: dev-mac (launchd, a LaunchAgent whose files belong to root)

Composition root: binds the launcher's rules to its machine and to the worker's provider, and
runs until it is told to stop. ``scripts/dev/worker_launcher.py`` installs it, names the revision
it runs and reads what it is doing::

    python -m squadops.remote_execution.launcher_main \\
        --env-file ~/.config/squadops/worker.env --repository https://…/squad-ops.git

It is given no setting of the worker's and no credential. SIGTERM and SIGINT stop it, and the
worker with it, at once. Its exit then says it was stopped, so launchd starts it again unless
the service was unloaded. It ends cleanly only for a user it wasn't installed for.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import logging
import os
import pwd
import signal
import sys
from pathlib import Path

from squadops._version import resolve_git_sha
from squadops.remote_execution.host_service import LauncherFiles, ServicePaths
from squadops.remote_execution.launcher import Launcher

logger = logging.getLogger(__name__)

#: The exit of a launcher that was told to stop.
STOPPED = 143


def build_launcher(env_file: Path, repository: str, home: Path) -> Launcher:
    # Composition root: the one place the launcher meets its adapters.
    from adapters.remote_execution.factory import create_launcher_host

    paths = ServicePaths(home)
    host = create_launcher_host(
        paths.launcher_state,
        env_file=env_file,
        repository=repository,
        worker_log=paths.log,
        home=home,
        revision=resolve_git_sha(),
    )
    return Launcher(host)


async def run_until_stopped(launcher: Launcher) -> None:
    running = asyncio.ensure_future(launcher.run())
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, running.cancel)
    try:
        await running
    except asyncio.CancelledError:
        logger.info("the launcher was stopped, and its worker with it")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the worker's launcher (SIP-0117 R5.64)")
    parser.add_argument("--user", required=True, help="the user whose session it runs in")
    parser.add_argument("--env-file", type=Path, required=True, help="the worker's settings")
    parser.add_argument("--repository", required=True, help="where main is fetched from")
    options = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if pwd.getpwuid(os.getuid()).pw_name != options.user:
        logger.info("this launcher runs for another user of this machine")
        return 0
    home = Path.home()
    files = LauncherFiles(ServicePaths(home).launcher_state)
    files.state.mkdir(parents=True, exist_ok=True)
    with files.lock.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logger.error("another launcher runs for this user (it holds %s)", files.lock)
            return 1
        launcher = build_launcher(options.env_file.expanduser(), options.repository, home)
        asyncio.run(run_until_stopped(launcher))
    return STOPPED


if __name__ == "__main__":
    sys.exit(main())
