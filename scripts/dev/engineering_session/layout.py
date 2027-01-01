"""Where an engineering session keeps things on the host, and the small reads everybody shares (SIP-0120).

Three kinds of place, by who may write there:

- **root's:** the programs, the settings, the clean image, and the records. A builder and the account
  ``squadops-test`` read them and can't change them.
- **the account's:** ``work/``, where the running session keeps its machine. It is emptied at the end.
- **nobody's:** what comes out of the machine is data. It is read with a limit, and never run.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ACCOUNT = "squadops-test"
UNIT = "squadops-test-session.service"
#: The one port of the host's loopback that leads to the machine. The network rules keep it to the account.
WAY_IN_PORT = 10022
#: The machine's own user, which has every right in there.
GUEST = "builder"

ETC = Path("/etc/squadops-test-copy")
HOME = Path("/var/lib/squadops-test")
RUN = Path("/run/squadops-test-copy")

CONFIG = ETC / "config.toml"
RUNTIME_CLIENT = ETC / "runtime.json"
NETWORK_RULES = ETC / "network.nft"
BUILDERS = ETC / "builders"  # one public key for each builder: <name>.pub

IMAGE = HOME / "image" / "clean.qcow2"
IMAGE_FACTS = HOME / "image" / "image.json"
RECORDS = HOME / "records"
#: The session that is open, as root wrote it: who, and until when.
OPEN = RECORDS / "open.json"
#: Why the last `open` was refused.
REFUSED = RECORDS / "refused.json"
#: Sessions whose end the runtime hasn't been told, because it didn't answer.
UNTOLD = RECORDS / "untold"

WORK = HOME / "work"
REQUEST = WORK / "request.json"
MACHINE = WORK / "machine"
EVIDENCE = WORK / "evidence"
#: What the running session saw, a line each.
FACTS = WORK / "facts.jsonl"
CONTROL = RUN / "control.sock"

BUILDER_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
COMMIT = re.compile(r"[0-9a-f]{40}")


class Refused(Exception):
    """What was asked isn't done, and why."""


@dataclass(frozen=True)
class Config:
    longest_hours: float
    memory_gib: int
    processors: int
    disk_gb: int
    memory_available_gib: float
    disk_free_gb: float
    runtime_url: str
    token_url: str

    @classmethod
    def read(cls, path: Path = CONFIG) -> Config:
        raw = tomllib.loads(path.read_text())
        machine, host, runtime = raw["machine"], raw["host"], raw["runtime"]
        return cls(
            longest_hours=raw["longest_hours"],
            memory_gib=machine["memory_gib"],
            processors=machine["processors"],
            disk_gb=machine["disk_gb"],
            memory_available_gib=host["memory_available_gib"],
            disk_free_gb=host["disk_free_gb"],
            runtime_url=runtime["url"],
            token_url=runtime["token_url"],
        )


def builders(folder: Path = BUILDERS) -> dict[str, str]:
    """Each builder's public key, by name."""
    return {p.stem: p.read_text().strip() for p in sorted(folder.glob("*.pub"))}


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def read_plain(path: Path, limit: int, owner: int | None = None) -> bytes:
    """A file's content, when it is a plain file of at most ``limit`` bytes that ``owner`` owns. It is
    for root's reading of what the account wrote, so a link there leads nowhere."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        seen = os.fstat(f.fileno())
        if not stat.S_ISREG(seen.st_mode):
            raise Refused(f"{path.name} isn't a plain file")
        if owner is not None and seen.st_uid != owner:
            raise Refused(f"{path.name} belongs to somebody else")
        content = f.read(limit + 1)
    if len(content) > limit:
        raise Refused(f"{path.name} is longer than {limit} bytes")
    return content


def write_json(path: Path, value: Any, mode: int = 0o644) -> None:
    """Written whole or not at all, so a reader never sees half of it."""
    part = path.with_name(path.name + ".part")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w") as f:
        os.fchmod(f.fileno(), mode)
        json.dump(value, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    part.replace(path)
