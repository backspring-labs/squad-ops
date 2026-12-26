"""What the host's port answers the deploy service with (SIP-0119 §3.5, §3.6)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Tree:
    """The deploy's directory: the commit it is at, and each path that differs from it."""

    head: str
    changes: tuple[str, ...]


@dataclass(frozen=True)
class Service:
    """A running service of the deploy, as the container engine tells it."""

    name: str
    image_id: str
    #: The image's revision label: a commit, in full or shortened. ``None`` for a pulled image.
    revision: str | None
    running: bool
    #: ``healthy``, ``unhealthy``, ``starting``, or ``None`` when the service declares no check.
    health: str | None

    @property
    def well(self) -> bool:
        return self.running and self.health in ("healthy", None)

    def says(self) -> str:
        return f"{'running' if self.running else 'not running'}, {self.health or 'no health check'}"


@dataclass(frozen=True)
class ScriptEnd:
    """How one of the revision's own scripts ended."""

    code: int
    #: Its last lines, for the record.
    tail: tuple[str, ...]
    #: Where the whole output is kept, on the box.
    log: str

    @property
    def ok(self) -> bool:
        return self.code == 0


@dataclass(frozen=True)
class CheckRow:
    """A row of the revision's own loaded checks."""

    row_id: str
    #: ``None`` for a row that was skipped: its container isn't part of this deploy.
    passed: bool | None
    said: str


@dataclass(frozen=True)
class HoldAnswer:
    """The runtime's answer to a request for the box."""

    taken: bool
    refusal: str | None = None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class HeldBy:
    """The box's one lease, read from the database itself."""

    holder: str
    deploy_id: str | None
    #: Whether the runs were read again once a deploy had taken it, and none was left (SIP-0109
    #: §24fu). A hold that isn't confirmed keeps launches out, and is nobody's to deploy under.
    confirmed: bool


@dataclass(frozen=True)
class RuntimeDeploy:
    """The runtime's own account of what it is (``GET /health/deploy``)."""

    deploy_id: str | None
    revision: str | None
    hold_deploy_id: str | None


@dataclass(frozen=True)
class FileReading:
    """The framework's files in one running container against the same files at a commit (§3.6)."""

    read: int
    differs: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    #: In the container, and in no commit. Those the build is known to write aren't listed.
    unknown: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.read > 0 and not (self.differs or self.missing or self.unknown)


@dataclass(frozen=True)
class RehearsalEnd:
    """What a rehearsal showed (§3.8): counts and check results, and never a row of the copy."""

    ok: bool
    readings: tuple[Mapping[str, str], ...]
    removed: tuple[str, ...] = ()
    left_behind: tuple[str, ...] = ()
    timings_s: Mapping[str, float] = field(default_factory=dict)
