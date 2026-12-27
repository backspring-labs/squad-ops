#!/usr/bin/env python3
# Platform: local-spark
"""Turn Docker's live-restore on or off, with no container stopped (#3887).

On 2026-12-27 the Docker daemon crashed, and the whole deploy stayed down until it was started by
hand. The containers had outlived the daemon. It was the daemon systemd started two seconds later
that stopped them, because live-restore was off. It stops them the way `docker stop` does, and
`restart: unless-stopped` never starts again what was stopped that way. With live-restore on, the
new daemon takes the running containers over instead.

    docker_live_restore.py on    the setting this deploy runs with
    docker_live_restore.py off   before a planned reboot or a Docker update (docs/ops/host_reboot.md)

The setting goes into /etc/docker/daemon.json beside whatever else is there, Docker validates the
file before it is installed, and the daemon is reloaded, never restarted. Writing under /etc and the
reload need sudo, so run it in a terminal that can ask for the password.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KEY = "live-restore"
CONFIG = Path("/etc/docker/daemon.json")
#: How long the daemon has to say that the reload took.
RELOAD_WAIT_S = 10


class Refused(Exception):
    """The setting can't be changed. The message says why, and what was left as it was."""


def merged(existing: str | None, wanted: bool) -> str:
    """The config file's text with the setting in it, and every other key as it was.

    ``off`` writes ``false``. A reload ignores a key the file doesn't have, so removing it would
    leave the daemon as it is.
    """
    try:
        config = json.loads(existing) if existing and existing.strip() else {}
    except ValueError as e:
        raise Refused(f"{CONFIG} isn't valid JSON ({e}). It was left as it is.") from e
    if not isinstance(config, dict):
        raise Refused(f"{CONFIG} doesn't hold a JSON object. It was left as it is.")
    return json.dumps({**config, KEY: wanted}, indent=2) + "\n"


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False)


def daemon_setting() -> bool:
    """What the running daemon has, which is what counts when it crashes."""
    done = _run("docker", "info", "--format", "{{.LiveRestoreEnabled}}")
    answer = done.stdout.strip()
    if done.returncode != 0 or answer not in ("true", "false"):
        raise Refused(f"the Docker daemon doesn't answer: {done.stderr.strip() or answer}")
    return answer == "true"


def change(wanted: bool, config: Path) -> str:
    """Write the setting, reload the daemon, and read it back from the daemon."""
    word = "on" if wanted else "off"
    existing = config.read_text() if config.exists() else None
    text = merged(existing, wanted)
    if daemon_setting() == wanted and existing and json.loads(existing).get(KEY) is wanted:
        return f"live-restore was already {word}, and nothing was changed"

    with tempfile.TemporaryDirectory() as folder:
        staged = Path(folder) / "daemon.json"
        staged.write_text(text)
        checked = _run("dockerd", "--validate", "--config-file", str(staged))
        if checked.returncode != 0:
            raise Refused(
                f"Docker refuses the file, and {config} was left: {checked.stderr.strip()}"
            )
        for command in (
            ("mkdir", "-p", "-m", "755", str(config.parent)),
            ("install", "-m", "644", "-o", "root", "-g", "root", str(staged), str(config)),
            ("systemctl", "reload", "docker"),
        ):
            # Not captured: sudo asks for the password on the terminal.
            if subprocess.run(["sudo", *command], check=False).returncode != 0:
                raise Refused(f"`sudo {' '.join(command)}` failed. Run this again once it can.")

    deadline = time.monotonic() + RELOAD_WAIT_S
    while daemon_setting() != wanted:
        if time.monotonic() > deadline:
            raise Refused(
                f"{config} says {word} and the daemon doesn't, {RELOAD_WAIT_S} seconds after its "
                "reload. `journalctl -u docker -n 20` says why."
            )
        time.sleep(0.5)
    return f"live-restore is {word}, and no container was stopped"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("setting", choices=("on", "off"))
    args = parser.parse_args(argv)
    try:
        print(change(args.setting == "on", CONFIG))
    except Refused as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
