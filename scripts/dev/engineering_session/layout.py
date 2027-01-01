"""Where an engineering session keeps things on the host, and the small reads everybody shares (SIP-0120).

Two accounts, neither with any right on the host. Builders sign in as ``squadops-test``, which passes their
words on and can start a session. The machine is ``squadops-test-vm``'s, which nobody signs in as, and which
runs nothing outside a session's own unit. So code that broke out of the machine has neither.

Four kinds of place, by who may write there:

- **root's:** the programs, the settings, the clean image, and the records. Both accounts read them.
- **the sign-in account's:** ``asked/``, the request to open a session.
- **the machine account's:** ``work/``, where the running session keeps its machine. It is emptied at the end.
  Root never reads in there itself: that account hands out what is kept (``hand_out.py``).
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
MACHINE_ACCOUNT = "squadops-test-vm"
UNIT = "squadops-test-session.service"
IMAGE_UNIT = "squadops-test-image.service"
#: The one port of the host's loopback that leads to the machine. The network rules keep it to its account.
WAY_IN_PORT = 10022
#: The machine's own user, which has every right in there.
GUEST = "builder"

ETC = Path("/etc/squadops-test-copy")
HOME = Path("/var/lib/squadops-test")
RUN = Path("/run/squadops-test-copy")

CONFIG = ETC / "config.toml"
#: Where SquadOps answers, and the client that tells it of a session. Only root can read it.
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

ASKED = HOME / "asked"
REQUEST = ASKED / "request.json"
WORK = HOME / "work"
MACHINE = WORK / "machine"
EVIDENCE = WORK / "evidence"
#: What the running session saw, a line each.
FACTS = WORK / "facts.jsonl"
CONTROL = RUN / "control.sock"

BUILDER_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
COMMIT = re.compile(r"[0-9a-f]{40}")

#: What a try writes (``test_copy.py``), with a builder's own notes beside it. Nothing else is taken out.
_WRITTEN = (
    r"\w[\w.-]{0,79}/(?:"
    r"evidence\.json|progress\.json|summary\.md|cycle\.json|runs\.json|notes\.md|logs/\w[\w.-]{0,79}\.log)"
)
EXPECTED = re.compile(r"(?:\./)?" + _WRITTEN, re.ASCII)
#: The same in a session's evidence, under the machine that it came from.
KEPT = re.compile(r"machine-\d{1,4}/" + _WRITTEN, re.ASCII)
#: The most of one file, and of a whole session's evidence however many machines it had.
FILE_BYTES, ALL_BYTES, FILES = 20 * 2**20, 300 * 2**20, 1000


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

    @classmethod
    def read(cls, path: Path = CONFIG) -> Config:
        raw = tomllib.loads(path.read_text())
        machine, host = raw["machine"], raw["host"]
        return cls(
            longest_hours=raw["longest_hours"],
            memory_gib=machine["memory_gib"],
            processors=machine["processors"],
            disk_gb=machine["disk_gb"],
            memory_available_gib=host["memory_available_gib"],
            disk_free_gb=host["disk_free_gb"],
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
