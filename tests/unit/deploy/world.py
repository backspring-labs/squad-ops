"""A deploy's host in memory (SIP-0119): what each thing the service asks for really changes.

It holds a database whose role can or can't log in, containers with images, the box's lease and the
revisions on main. A test reads what became of them, and not which methods were called.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from squadops.deploy.models import Action, Backup, Caller, Covers
from squadops.deploy.readings import (
    CheckRow,
    FileReading,
    HeldBy,
    HoldAnswer,
    RehearsalEnd,
    RuntimeDeploy,
    ScriptEnd,
    Service,
    Tree,
)
from squadops.deploy.rules import MigrationKind
from squadops.deploy.service import DeployService
from squadops.ports.deploy import (
    DeployHostError,
    DeployHostPort,
    DeployJournalPort,
    RuntimeUnreachable,
)

A, B, C, D = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)
OWNER = Caller("u-owner", "squadops-cli", "owner", "admin")
DEPLOYER = Caller("s-deployer", "the-deployer", "the-deployer", "deployer")
VERIFIER = Caller("s-verifier", "the-verifier", "the-verifier", "deploy-verifier")
BUILT = ("runtime-api", "max", "neo", "squadops-console")
PULLED = ("postgres", "prefect-server", "redis")
WRITERS = ("runtime-api", "prefect-server", "max", "neo")


class ServiceStopped(BaseException):
    """The service's process dies here: nothing after this line runs, no handler among it."""


class World(DeployHostPort):
    """Main holds A, B, C and D, in that order. A is what a person deployed."""

    def __init__(self) -> None:
        self.main = [A, B, C, D]
        self.migrations: dict[str, dict[str, MigrationKind]] = {
            r: {"1000_base.sql": MigrationKind.UNDECLARED} for r in self.main
        }
        self.rows_of_checks: dict[str, dict[str, str]] = {
            r: {"1": "x", "2": "y"} for r in self.main
        }
        self.head, self.changes = A, ()
        self.running = dict.fromkeys((*BUILT, *PULLED), True)
        self.health: dict[str, str | None] = dict.fromkeys(self.running, "healthy")
        self.images = {n: f"{n}@{A[:4]}" for n in BUILT} | {n: f"{n}@pulled" for n in PULLED}
        self.placed = dict(self.images)
        self.tags: dict[str, dict[str, str]] = {}
        self.runtime_record = ("dep_0", A)
        #: The database in service, and each other one by name.
        self.db: dict[str, Any] = {"migrations": ["1000_base.sql"], "rows": {"cycles": 5}}
        self.kept: dict[str, dict[str, Any]] = {}
        self.lease: HeldBy | None = None
        self.overdue_at: datetime | None = None
        #: The runtime takes the hold and goes away before it has read the runs again.
        self.cut_short = False
        self.login, self.password = True, 0
        self.other_sessions: list[str] = []
        self.unlisted: list[str] = []
        self.backups: dict[str, dict[str, Any]] = {}
        self.told: list[tuple[str, str]] = []
        self.live: str | None = None
        self.processes: list[str] = []
        self.missing: tuple[str, ...] = ()
        self.stubborn: tuple[str, ...] = ()
        self.script_code = 0
        self.builds = True
        self.checks: tuple[CheckRow, ...] = (CheckRow("1", True, ""),)
        self.tampered: dict[str, FileReading] = {}
        self.rehearsal_ok = True
        self.rehearsals_left: list[str] = []
        self.runtime_answers = True
        #: Called with each method's name before it acts. A test breaks or stops the world with it.
        self.before: Callable[[str], None] = lambda name: None
        #: What wrote to the database, in order, and whether it held the password in force.
        self.writes: list[str] = []
        #: Each time writers were let into a restored database that wasn't finished.
        self.broken: list[str] = []
        self.log: list[str] = []

    def _do(self, name: str) -> None:
        self.log.append(name)
        self.before(name)

    # Revisions.

    def on_main_or_next(self, revision: str) -> bool:
        self._do("on_main_or_next")
        return revision in self.main

    def full_commit(self, label: str) -> str | None:
        found = [r for r in self.main if r.startswith(label)]
        return found[0] if len(found) == 1 else None

    def check_rows(self, revision: str) -> dict[str, str]:
        return self.rows_of_checks[revision]

    def migration_kinds(self, revision: str) -> dict[str, MigrationKind]:
        if revision not in self.migrations:
            raise DeployHostError(f"{revision} is no commit")
        return self.migrations[revision]

    def missing_models(self, revision: str) -> tuple[str, ...]:
        self._do("missing_models")
        return self.missing

    # The directory.

    def tree(self) -> Tree:
        return Tree(self.head, tuple(self.changes))

    def move_tree(self, revision: str) -> None:
        self._do("move_tree")
        self.head = revision

    # Containers.

    def services(self) -> dict[str, Service]:
        self._do("services")
        return {
            n: Service(
                n,
                self.images[n],
                self._label(n),
                self.running[n],
                self.health[n],
            )
            for n in self.running
        }

    def _label(self, name: str) -> str | None:
        if name in PULLED:
            return None
        return self.images[name].split("@")[1] * 2 + self.images[name].split("@")[1][0]

    def keep_images(self, revision: str, images: dict[str, str]) -> None:
        self._do("keep_images")
        self.tags[revision] = dict(images)

    def kept_images(self, revision: str, services: Any) -> dict[str, str | None]:
        return {n: self.tags.get(revision, {}).get(n) for n in services}

    def forget_images(self, keep: Any) -> None:
        self._do("forget_images")
        self.tags = {r: t for r, t in self.tags.items() if r in keep}

    # Scripts.

    def run_deploy(self, record_id: str) -> ScriptEnd:
        self._do("run_deploy")
        if self.builds:
            for name in BUILT:
                self.images[name] = f"{name}@{self.head[:4]}"
            self.running = dict.fromkeys(self.running, True)
            self._migrate()
        self.runtime_record = (f"dep_{record_id}", self.head)
        return ScriptEnd(self.script_code, ("the end",), "/log")

    def _migrate(self) -> None:
        for name in self.migrations[self.head]:
            if name not in self.db["migrations"]:
                self.db["migrations"].append(name)

    def run_checks(self, record_id: str) -> tuple[ScriptEnd, tuple[CheckRow, ...]]:
        self._do("run_checks")
        failed = any(r.passed is False for r in self.checks)
        return ScriptEnd(int(failed), (), "/log"), self.checks

    def write_runtime_record(self, record_id: str, revision: str) -> None:
        self._do("write_runtime_record")
        self.runtime_record = (f"dep_{record_id}", revision)

    def processes_of(self, record_id: str) -> tuple[str, ...]:
        return tuple(self.processes)

    def end_processes_of(self, record_id: str) -> None:
        self._do("end_processes_of")
        self.processes = []

    # The runtime.

    def _runtime(self) -> None:
        if not (self.runtime_answers and self.running["runtime-api"]):
            raise RuntimeUnreachable("the runtime doesn't answer")

    def take_hold(
        self, record_id: str, *, overdue_at: datetime, reason: str, supersedes: str | None
    ) -> HoldAnswer:
        self._do("take_hold")
        self._runtime()
        holds = self.lease.deploy_id if self.lease and self.lease.holder == "deploy" else None
        if holds != record_id and (holds is None or holds != supersedes):
            if self.live:
                return HoldAnswer(False, self.live, (f"{self.live} said why",))
            if self.lease is not None:
                return HoldAnswer(False, "box_held", (self.lease.holder,))
        confirmed = holds is not None and self.lease is not None and self.lease.confirmed
        self.lease = HeldBy("deploy", record_id, confirmed or not self.cut_short)
        self.overdue_at = overdue_at
        if not self.lease.confirmed:
            raise RuntimeUnreachable("the runtime answered 500")
        return HoldAnswer(True)

    def release_hold(self, record_id: str, *, reason: str) -> HoldAnswer:
        self._do("release_hold")
        self._runtime()
        if self.lease is None or self.lease.deploy_id != record_id:
            return HoldAnswer(False, "not_hold_holder")
        self.lease = None
        return HoldAnswer(True)

    def runtime_deploy(self) -> RuntimeDeploy:
        self._runtime()
        return RuntimeDeploy(*self.runtime_record, self.lease.deploy_id if self.lease else None)

    def agent_revisions(self) -> dict[str, str | None]:
        return {n: self._label(n) for n in ("max", "neo")}

    def tell_verification(self, runtime_deploy_id: str, *, result: str, **_: Any) -> None:
        self._do("tell_verification")
        self._runtime()
        self.told.append((runtime_deploy_id, result))

    # The database.

    def applied_migrations(self) -> tuple[str, ...]:
        return tuple(self.db["migrations"])

    def row_counts(self) -> dict[str, int]:
        return dict(self.db["rows"])

    def held_by(self) -> HeldBy | None:
        return self.lease

    def take_backup(self, record_id: str, *, nothing_writing: bool) -> Backup:
        self._do("take_backup")
        name = f"backup-{len(self.backups)}"
        self.backups[name] = {
            "migrations": list(self.db["migrations"]),
            "rows": dict(self.db["rows"]),
        }
        at = datetime(2027, 1, 1, tzinfo=UTC) + timedelta(hours=len(self.backups))
        return Backup(name, at, "sha", dict(self.db["rows"]), nothing_writing)

    def has_backup(self, backup: Backup) -> bool:
        return backup.name in self.backups

    def forget_backups(self, keep: Any) -> None:
        self._do("forget_backups")
        self.backups = {n: b for n, b in self.backups.items() if n in keep}

    def raise_fence(self) -> None:
        self._do("raise_fence")
        self.login = False

    def fence_is_up(self) -> bool:
        return not self.login

    def stop_writers(self) -> tuple[str, ...]:
        self._do("stop_writers")
        for name in WRITERS:
            if name not in self.stubborn:
                self.running[name] = False
        return tuple(n for n in WRITERS if self.running[n])

    def sessions(self) -> tuple[str, ...]:
        return tuple(self.other_sessions)

    def unlisted_writers(self) -> tuple[str, ...]:
        return tuple(self.unlisted)

    def queues(self) -> dict[str, int]:
        return {"max_comms": 1}

    def restore(self, backup: Backup, *, kept_as: str) -> None:
        self._do("restore")
        self.kept[kept_as] = self.db
        held = self.backups[backup.name]
        self.db = {
            "migrations": list(held["migrations"]),
            "rows": dict(held["rows"]),
            "withheld": 8,
            "restored_from": backup.name,
        }
        self.lease = None

    def has_database(self, name: str) -> bool:
        return name in self.kept

    def empty_withheld_plays(self) -> int:
        self._do("empty_withheld_plays")
        emptied, self.db["withheld"] = self.db.get("withheld", 0), 0
        return emptied

    def write_hold(self, record_id: str, *, overdue_at: datetime, reason: str) -> None:
        self._do("write_hold")
        self.lease, self.overdue_at = HeldBy("deploy", record_id, True), overdue_at

    def change_password(self) -> None:
        assert not self.login, "a new password goes on a role that can't log in"
        self._do("change_password")
        self.password += 1

    def allow_login(self) -> None:
        self._do("allow_login")
        restored_from = self.backups.get(self.db.pop("restored_from", ""))
        if self.db.get("withheld"):
            self.broken.append("writers came in to the withheld plays")
        if restored_from is not None and self.db["rows"] != restored_from["rows"]:
            self.broken.append("writers came in to a database that lost a row")
        self.login = True

    def strangers(self) -> tuple[str, ...]:
        return tuple(self.other_sessions)

    # Starting.

    def place_images(self, images: dict[str, str]) -> None:
        self.placed = dict(images)

    def start(self, services: Any) -> None:
        self._do(f"start {','.join(services)}")
        for name in services:
            self.running[name] = True
            self.images[name] = self.placed[name]
        if "runtime-api" in services:
            self.writes.append("runtime")

    def sync_prompts(self, record_id: str) -> ScriptEnd | None:
        return None

    # The rehearsal.

    def rehearse(self, record_id: str, revision: str, backup: Backup) -> RehearsalEnd:
        self._do("rehearse")
        return RehearsalEnd(self.rehearsal_ok, ({"reading": "build", "said": "built"},))

    def clear_rehearsal(self, record_id: str) -> tuple[str, ...]:
        self._do("clear_rehearsal")
        return tuple(self.rehearsals_left)

    def framework_files(self, revision: str) -> dict[str, FileReading]:
        return {n: self.tampered.get(n, FileReading(read=10)) for n in BUILT}


class MemoryJournal(DeployJournalPort):
    def __init__(self) -> None:
        self.kept: list[dict] = []
        #: Set when the service's process died: it writes nothing on its way out.
        self.dead = False
        #: Called before each line is written.
        self.before: Callable[[], None] = lambda: None

    def lines(self) -> list[dict]:
        return [dict(line) for line in self.kept]

    def append(self, line: Any) -> None:
        if self.dead:
            raise ServiceStopped
        self.before()
        self.kept.append(dict(line))


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


class Deployment:
    """A service on a world, and the people who ask it for things."""

    def __init__(self) -> None:
        self.world, self.journal, self.clock = World(), MemoryJournal(), Clock()
        self._keys = 0
        self.start()

    def start(self) -> None:
        """Start the service, or start it again after it stopped."""
        self.journal.dead, self.journal.before = False, lambda: None
        self.world.before = lambda _: None
        self.service = DeployService(
            self.world,
            self.journal,
            clock=self.clock,
            spawn=lambda work: work(),
            sleep=lambda s: None,
        )
        self.service.recover()

    def key(self) -> str:
        self._keys += 1
        return f"request-{self._keys:04}"

    def ask(self, action: Action, revision: str, key: str | None = None) -> Any:
        record, _ = self.service.request(
            DEPLOYER, action=action, revision=revision, key=key or self.key()
        )
        return record

    def authorize(self, revision: str, covers: Covers = Covers.DEPLOY, **more: Any) -> Any:
        return self.service.authorize(
            OWNER, revision=revision, covers=covers, hours=more.pop("hours", 24), **more
        )

    def verify(self, record_id: str) -> Any:
        record, _ = self.service.verify(VERIFIER, record_id)
        return record

    def deployed(self, revision: str) -> Any:
        """Authorize, deploy and verify a revision."""
        self.authorize(revision)
        return self.verify(self.ask(Action.DEPLOY, revision).record_id)

    def adopted(self) -> Any:
        """A, which a person deployed, read and verified: where the route's own history begins."""
        self.authorize(B)
        try:
            self.ask(Action.DEPLOY, B)
        except Exception as refused:
            return self.verify(refused.details["record_id"])  # type: ignore[attr-defined]
        raise AssertionError("an unverified revision was deployed over")

    @property
    def current(self) -> dict[str, Any]:
        return self.service.current()
