#!/usr/bin/env python3
"""A running service reads the checkout's file (#2960, #3642).

Compose mounts some files into a service one at a time. A ``git pull`` replaces such a file rather
than writing into it, so the running container keeps reading the old one, and neither a reload nor
``docker compose up`` notices. The deploy compares the file the service reads with the checkout's,
and restarts the service when they differ.

    python3 scripts/dev/ops/mounted_file.py caddy | prefect-server

Exit 0 when the service reads the checkout's file (after a restart if one was needed), 1 otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
READABLE_WITHIN_S = 30.0

MATCH, DIFFERS, UNREADABLE = "match", "differs", "unreadable"


@dataclass(frozen=True)
class MountedFile:
    """One file compose mounts into one service."""

    container: str
    mounted: str
    source: str

    def checkout(self) -> bytes:
        return (REPO / self.source).read_bytes()

    def read(self) -> bytes | None:
        """The file the container reads, or None when it can't be read (it isn't running)."""
        proc = subprocess.run(
            ["docker", "exec", self.container, "cat", self.mounted], capture_output=True, timeout=30
        )
        return proc.stdout if proc.returncode == 0 else None

    def restart(self) -> bool:
        proc = subprocess.run(
            ["docker", "restart", self.container], capture_output=True, timeout=120
        )
        return proc.returncode == 0


#: The mounted files whose change a deploy must put in service, by compose service.
MOUNTED_FILES = {
    "caddy": MountedFile("squadops-caddy", "/etc/caddy/Caddyfile", "console/Caddyfile"),
    "prefect-server": MountedFile(
        "squadops-prefect-server",
        "/opt/squadops/require_credential.py",
        "infra/prefect/require_credential.py",
    ),
}


def digest(content: bytes | None) -> str:
    return "unreadable" if content is None else hashlib.sha256(content).hexdigest()[:12]


def compare(checkout: bytes, running: bytes | None) -> str:
    """Whether the service reads the checkout's file. An unreadable one is never taken as a match."""
    if running is None:
        return UNREADABLE
    return MATCH if running == checkout else DIFFERS


def ensure(file: MountedFile, checkout: bytes, *, sleep=time.sleep) -> int:
    name, container = Path(file.source).name, file.container
    running = file.read()
    state = compare(checkout, running)
    print(f"   {name}: checkout {digest(checkout)}, {container} reads {digest(running)}")
    if state == MATCH:
        print(f"   {container} runs the checkout's {name}")
        return 0
    if state == UNREADABLE:
        print(f"   {name} can't be read in {container}: is it running?", file=sys.stderr)
        return 1
    print(f"   {container} reads an older {name}: restarting it (nothing less reads the new one)")
    if not file.restart():
        print(f"   docker restart {container} failed", file=sys.stderr)
        return 1
    deadline = time.monotonic() + READABLE_WITHIN_S
    running = file.read()
    while running is None and time.monotonic() < deadline:
        sleep(1.0)
        running = file.read()
    state = compare(checkout, running)
    print(f"   after the restart, {container} reads {digest(running)}")
    if state != MATCH:
        print(f"   {container} still doesn't read the checkout's {name}", file=sys.stderr)
        return 1
    print(f"   {container} runs the checkout's {name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("service", choices=sorted(MOUNTED_FILES))
    file = MOUNTED_FILES[parser.parse_args(argv).service]
    return ensure(file, file.checkout())


if __name__ == "__main__":
    sys.exit(main())
