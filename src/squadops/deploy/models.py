"""The deploy service's vocabulary (SIP-0119 §3.2 to §3.8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any


class Action(StrEnum):
    """What a request may ask for (§3.2)."""

    REHEARSE = "rehearse"
    DEPLOY = "deploy"
    ROLLBACK = "rollback"


class RecordKind(StrEnum):
    """What a journal record is of: a requested action, or what the service found in service that it
    never put there (§3.7)."""

    REHEARSE = "rehearse"
    DEPLOY = "deploy"
    ROLLBACK = "rollback"
    FOUND = "found"


class Covers(StrEnum):
    """What an authorization covers (§3.4). ``DEPLOY`` covers a rehearsal of the revision too."""

    REHEARSE = "rehearse"
    DEPLOY = "deploy"
    RESTORE = "restore"


class RecordState(StrEnum):
    RUNNING = "running"
    WAITING = "waiting_for_verification"
    VERIFIED = "verified"
    NOT_MATCHED = "not_matched"
    FAILED = "failed"
    #: Refused before anything in service changed.
    REFUSED = "refused"
    INTERRUPTED = "interrupted"
    #: A rehearsal that ended, whatever it found. Its result is on the record.
    REHEARSED = "rehearsed"


class Refusal(StrEnum):
    """Why a request, a step or a verification was refused."""

    MALFORMED = "malformed"
    CONFLICTING_KEY = "conflicting_idempotency_key"
    DEPLOY_IN_PROGRESS = "deploy_in_progress"
    HOST_UNREADABLE = "host_unreadable"
    #: On neither main nor next (§6.7). The word is older than next, and is stored in the journal.
    NOT_ON_MAIN = "not_on_main"
    NOT_AUTHORIZED = "not_authorized"
    IN_SERVICE_UNVERIFIED = "in_service_unverified"
    RUNTIME_UNREACHABLE = "runtime_unreachable"
    CAMPAIGN_LIVE = "campaign_live"
    RUN_IN_FLIGHT = "run_in_flight"
    BOX_HELD = "box_held"
    MODEL_MISSING = "model_missing"
    BACKUP_UNVERIFIED = "backup_unverified"
    RESTORE_UNFINISHED = "restore_unfinished"
    TREE_DIRTY = "tree_dirty"
    BUILD_FAILED = "build_failed"
    START_FAILED = "start_failed"
    CHECKS_FAILED = "checks_failed"
    WRITERS_ACTIVE = "writers_active"
    WRITER_UNLISTED = "writer_unlisted"
    NO_ROLLBACK_TARGET = "no_rollback_target"
    NOT_THE_ROLLBACK_TARGET = "not_the_rollback_target"
    IMAGE_CHANGED = "image_changed"
    RESTORE_NOT_AUTHORIZED = "restore_not_authorized"
    BACKUP_MISSING = "backup_missing"
    VERIFIER_IS_DEPLOYER = "verifier_is_deployer"
    NOT_WAITING = "not_waiting_for_verification"


class Step(StrEnum):
    """A step the service works through after it has answered the request. Each is written to the
    journal before it starts (§3.5)."""

    MODELS = "models"
    BACKUP = "backup"
    TREE = "tree"
    DEPLOY = "deploy"
    QUIESCE = "quiesce"
    DATABASE = "database"
    RELEASE = "release"
    START = "start"
    CHECKS = "checks"
    REHEARSE = "rehearse"


#: How long each step may run before it reads overdue (§3.5). Provisional (§5, row 10): set from the
#: rehearsal's own timings before the route's first use.
STEP_BOUNDS: Mapping[Step, timedelta] = {
    Step.MODELS: timedelta(minutes=2),
    Step.BACKUP: timedelta(minutes=20),
    Step.TREE: timedelta(minutes=3),
    Step.DEPLOY: timedelta(minutes=60),
    Step.QUIESCE: timedelta(minutes=5),
    Step.DATABASE: timedelta(minutes=30),
    Step.RELEASE: timedelta(minutes=5),
    Step.START: timedelta(minutes=15),
    Step.CHECKS: timedelta(minutes=15),
    Step.REHEARSE: timedelta(minutes=60),
}

#: How long a failed, unverified or not-matched record may stand before it reads overdue (§3.5).
STANDING_BOUND = timedelta(minutes=30)


@dataclass(frozen=True)
class Caller:
    """Who asked: the token's subject, and the client that holds it. Separation is per client (§3.3)."""

    subject: str
    client: str
    name: str
    role: str

    def as_dict(self) -> dict[str, str]:
        return {
            "subject": self.subject,
            "client": self.client,
            "name": self.name,
            "role": self.role,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, str]) -> Caller:
        return cls(value["subject"], value["client"], value["name"], value["role"])

    def same_holder_as(self, other: Caller) -> bool:
        return self.client == other.client or self.subject == other.subject


@dataclass(frozen=True)
class Backup:
    """The service's own copy of the database, proven by its restore into a scratch database."""

    name: str
    taken_at: datetime
    sha256: str
    #: Rows by table, read from the restored copy.
    rows: Mapping[str, int]
    #: Whether every writer was kept out while it was taken, as a ``restore`` migration needs.
    nothing_writing: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "taken_at": self.taken_at.isoformat(),
            "sha256": self.sha256,
            "rows": dict(self.rows),
            "nothing_writing": self.nothing_writing,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> Backup:
        return cls(
            name=value["name"],
            taken_at=datetime.fromisoformat(value["taken_at"]),
            sha256=value["sha256"],
            rows=dict(value["rows"]),
            nothing_writing=value["nothing_writing"],
        )


@dataclass(frozen=True)
class Authorization:
    """The owner's word for one revision (§3.4)."""

    authorization_id: str
    revision: str
    covers: Covers
    by: Caller
    given_at: datetime
    lapses_at: datetime
    #: The one backup a ``restore`` authorization names, and what restoring it was read to lose.
    backup: str | None = None
    facts: Mapping[str, Any] = field(default_factory=dict)
    used_by: str | None = None

    def live(self, now: datetime) -> bool:
        return self.used_by is None and now < self.lapses_at


class RestoreDuty(StrEnum):
    """What a restore owes before a writer may come in, in this order (§3.5, §3.7)."""

    #: The restored database is the one in service.
    DATABASE = "database_in_service"
    WITHHELD_PLAYS = "withheld_plays_emptied"
    #: It holds the rows its backup did.
    ROWS = "rows_read_as_the_backup"
    #: The three above are done and nothing writes, so the fence may come down.
    WRITERS = "writers_may_return"


@dataclass(frozen=True)
class Restore:
    """A restore that began and isn't settled. What it owes outlives the rollback that began it: the
    next one goes on from here, and so does a service that starts again."""

    record_id: str
    backup: Backup
    #: The name the database in service was given as the restored one took its place. Both change in
    #: one transaction, so a database of this name says that the restored one is in service.
    kept_as: str
    begun_at: datetime
    authorization_id: str
    owes: tuple[RestoreDuty, ...] = tuple(RestoreDuty)
    #: The unfinished restore whose database is in service until this one's takes its place. What that
    #: one owes stands until then.
    replaces: Restore | None = None


@dataclass(frozen=True)
class StepRun:
    step: Step
    started_at: datetime
    bound: timedelta
    ended_at: datetime | None = None
    result: str | None = None
    facts: Mapping[str, Any] = field(default_factory=dict)

    @property
    def overdue_at(self) -> datetime:
        return self.started_at + self.bound


@dataclass(frozen=True)
class Verification:
    result: str
    by: Caller
    at: datetime
    readings: tuple[Mapping[str, Any], ...]


MATCHED = "matched"
NOT_MATCHED = "not_matched"


@dataclass(frozen=True)
class DeployRecord:
    """One request the service accepted or refused, or one finding, as the journal tells it."""

    record_id: str
    kind: RecordKind
    revision: str
    requested_by: Caller
    requested_at: datetime
    idempotency_key: str
    state: RecordState = RecordState.RUNNING
    #: The time of the record's last line.
    last_at: datetime | None = None
    refusal: Refusal | None = None
    said: str = ""
    #: What ``said`` is about, by name: the writer that isn't listed, the services still running.
    found: Mapping[str, Any] = field(default_factory=dict)
    authorization_id: str | None = None
    steps: tuple[StepRun, ...] = ()
    #: Whether a step that changes what is in service has begun.
    touched_service: bool = False
    #: The earlier try this one repeats: its backup is the one a rollback restores (§3.5).
    retry_of: str | None = None
    backup: Backup | None = None
    #: Each service's image id, as step 10 or a rollback left it.
    images: Mapping[str, str] = field(default_factory=dict)
    runtime_deploy_id: str | None = None
    #: The migrations the database listed before this record changed anything.
    migrations_before: tuple[str, ...] = ()
    #: The migrations a rollback left behind, which its target doesn't know.
    migrations_left: tuple[str, ...] = ()
    #: The revision a rollback takes out of service, and whether it had been verified (§3.7).
    leaves: str | None = None
    left_verified: bool = False
    #: Whether this record closed the database to its writers.
    fenced: bool = False
    facts: Mapping[str, Any] = field(default_factory=dict)
    verification: Verification | None = None

    @property
    def running_step(self) -> StepRun | None:
        if self.state is RecordState.RUNNING and self.steps and self.steps[-1].ended_at is None:
            return self.steps[-1]
        return None


@dataclass(frozen=True)
class VerifiedRevision:
    """A revision a rollback may return to: what was in service when it was verified (§3.7)."""

    revision: str
    record_id: str
    images: Mapping[str, str]
    #: The migrations the database listed when it was verified.
    migrations: tuple[str, ...]
    #: The backup taken before it was put over the revision verified before it.
    backup: Backup | None = None


class DeployRefused(Exception):
    """A request or a step the service refuses, with what the refusal read."""

    def __init__(self, refusal: Refusal, said: str, details: Mapping[str, Any] | None = None):
        super().__init__(said)
        self.refusal = refusal
        self.said = said
        self.details = dict(details or {})
        self.record_id: str | None = None


# A release's records file (#3547).


@dataclass(frozen=True)
class Secret:
    #: What holds it: a variable, a file's line, or a container's variable. Never the value.
    source: str
    value: str = field(repr=False)
    #: The registry of the deploy's credentials lists the value as a default that the repository has
    #: published. Any other published value of a deploy's is one somebody has to rotate.
    known_default: bool = False


@dataclass(frozen=True)
class Finding:
    #: The file's name, or its place in the archive when the name itself holds a finding.
    file: str
    #: ``0`` is the file's own name, or the file as a whole.
    line: int
    kind: str


@dataclass(frozen=True)
class Scanned:
    """What a kept file was scanned for."""

    secret_values: int
    shapes: tuple[str, ...]
    #: Each value left out of the scan, by its source, with why.
    not_scanned: Mapping[str, str]


@dataclass(frozen=True)
class ReleaseFile:
    sha256: str
    bytes: int
    files: tuple[str, ...]
    scanned: Scanned
    by: Caller
    at: datetime


class SubmissionEvent(StrEnum):
    SUBMITTED = "submitted"
    KEPT = "kept"
    KEPT_ALREADY = "kept already"
    REFUSED = "refused"
    NOT_SCANNED = "not scanned"


@dataclass(frozen=True)
class Submission:
    """One line of the submissions' own record: a file was sent, or what came of it. It holds nothing
    of what the file said."""

    event: SubmissionEvent
    at: datetime
    by: Caller
    #: The caller's submissions in the hour that ends with this one, itself included.
    this_hour: int
    bytes: int = 0
    findings: int = 0
    #: A kept file's alone.
    sha256: str | None = None


class SubmissionPutOff(Exception):
    """Nothing was read of the file. It can be sent again after ``retry_after_s``."""

    def __init__(self, said: str, *, retry_after_s: int) -> None:
        super().__init__(said)
        self.said, self.retry_after_s = said, retry_after_s


class NotScannable(Exception):
    """The deploy's credentials aren't all known, or one of them is public. So no file can be called
    free of them, and nothing is kept. Names the source, never a value."""


class ReleaseFileRefused(Exception):
    """The file isn't kept. ``findings`` is empty when it couldn't be read as a records file."""

    def __init__(self, said: str, findings: tuple[Finding, ...] = ()) -> None:
        super().__init__(said)
        self.said, self.findings = said, findings
