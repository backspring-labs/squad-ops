"""The deploy service's ports (SIP-0119 §3.1): the host it deploys on, its journal's file, and what a
release's records file is scanned against and kept in (#3547).

``DeployHostPort`` is at the grain where order matters. The service decides the order, and the
adapter does one thing at a time, so what keeps a writer out of a restored database is decided and
tested in the domain, on no host at all.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime

from squadops.deploy.models import Backup, Caller, ReleaseFile, Secret, Submission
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


class DeployHostError(Exception):
    """The host couldn't do, or couldn't read, what it was asked. The text holds no secret."""


class RuntimeUnreachable(DeployHostError):
    """The runtime API doesn't answer. It may still be running (§3.5)."""


class DeployHostPort(ABC):
    """One deploy, on one host. Every method raises :class:`DeployHostError` when it can't answer."""

    # Revisions, read from the service's own clone and the remote.

    @abstractmethod
    def on_main_or_next(self, revision: str) -> bool:
        """Whether main or next, read fresh from the remote, holds this commit (§6.7)."""

    @abstractmethod
    def full_commit(self, label: str) -> str | None:
        """The one commit a shortened id names, or ``None`` when it names none."""

    @abstractmethod
    def check_rows(self, revision: str) -> Mapping[str, str]:
        """The revision's loaded-check rows: a digest of each, by id."""

    @abstractmethod
    def migration_kinds(self, revision: str) -> Mapping[str, MigrationKind]:
        """The revision's migrations, by file name, with what each says of a rollback."""

    @abstractmethod
    def missing_models(self, revision: str) -> tuple[str, ...]:
        """The models the revision's profiles name for this box that aren't on it."""

    # The deploy's directory.

    @abstractmethod
    def tree(self) -> Tree: ...

    @abstractmethod
    def move_tree(self, revision: str) -> None:
        """Move the directory to exactly this commit, detached."""

    # Containers and images.

    @abstractmethod
    def services(self) -> Mapping[str, Service]:
        """Each service of the deploy but the inference engine, which no deploy touches."""

    @abstractmethod
    def keep_images(self, revision: str, images: Mapping[str, str]) -> None:
        """Tag each image as this revision's known-good one, so that no reclaim removes it."""

    @abstractmethod
    def kept_images(self, revision: str, services: Collection[str]) -> Mapping[str, str | None]:
        """The image id each service's known-good tag resolves to now."""

    @abstractmethod
    def forget_images(self, keep: Collection[str]) -> None:
        """Remove the known-good tags of every revision that isn't in ``keep``."""

    # The revision's own scripts.

    @abstractmethod
    def run_deploy(self, record_id: str) -> ScriptEnd:
        """The directory's own ``rebuild_and_deploy.sh all``."""

    @abstractmethod
    def run_checks(self, record_id: str) -> tuple[ScriptEnd, tuple[CheckRow, ...]]:
        """The directory's own ``verify_loaded.py``."""

    @abstractmethod
    def write_runtime_record(self, record_id: str, revision: str) -> None:
        """The directory's own ``record_deploy.sh``, after a rollback: what is in service now."""

    @abstractmethod
    def processes_of(self, record_id: str) -> tuple[str, ...]:
        """What a record's steps left running on the host."""

    @abstractmethod
    def end_processes_of(self, record_id: str) -> None: ...

    # The runtime.

    @abstractmethod
    def take_hold(
        self, record_id: str, *, overdue_at: datetime, reason: str, supersedes: str | None
    ) -> HoldAnswer:
        """Ask the runtime for the box, or move when the hold reads overdue. Raises
        :class:`RuntimeUnreachable`."""

    @abstractmethod
    def release_hold(self, record_id: str, *, reason: str) -> HoldAnswer: ...

    @abstractmethod
    def runtime_deploy(self) -> RuntimeDeploy: ...

    @abstractmethod
    def agent_revisions(self) -> Mapping[str, str | None]:
        """Each agent's revision, as ``GET /health/agents`` tells it."""

    @abstractmethod
    def tell_verification(
        self, runtime_deploy_id: str, *, record_id: str, result: str, by: Caller, at: datetime
    ) -> None:
        """Write the verification on the runtime's own deploy record."""

    # The database, always as the recovery role through its container's socket.

    @abstractmethod
    def applied_migrations(self) -> tuple[str, ...]: ...

    @abstractmethod
    def row_counts(self) -> Mapping[str, int]:
        """Rows by table, in service."""

    @abstractmethod
    def held_by(self) -> HeldBy | None: ...

    @abstractmethod
    def take_backup(self, record_id: str, *, nothing_writing: bool) -> Backup:
        """Dump the database into the service's own directory, and prove it by restoring it into a
        scratch database. Raises when the copy doesn't hold what the database does."""

    @abstractmethod
    def has_backup(self, backup: Backup) -> bool:
        """Whether the file is still there, with the digest the journal holds."""

    @abstractmethod
    def forget_backups(self, keep: Collection[str]) -> None: ...

    @abstractmethod
    def raise_fence(self) -> None:
        """Deny the writers' role login. Safe to repeat."""

    @abstractmethod
    def fence_is_up(self) -> bool: ...

    @abstractmethod
    def stop_writers(self) -> tuple[str, ...]:
        """Stop everything that writes the database, and return whatever still runs."""

    @abstractmethod
    def sessions(self) -> tuple[str, ...]:
        """Each session on the database but this one, by what the server says of it."""

    @abstractmethod
    def unlisted_writers(self) -> tuple[str, ...]:
        """Whatever could write to the database and isn't on §3.5's list."""

    @abstractmethod
    def queues(self) -> Mapping[str, int]:
        """Each queue that holds messages, with how many."""

    @abstractmethod
    def restore(self, backup: Backup, *, kept_as: str) -> None:
        """Restore into a database closed to everyone, then give it the name in service and keep the
        one that had it as ``kept_as``."""

    @abstractmethod
    def has_database(self, name: str) -> bool:
        """Whether the server holds a database of this name."""

    @abstractmethod
    def empty_withheld_plays(self) -> int:
        """Take the withheld plays' content out of the database again
        (``docs/ops/database_restore.md`` §5), and return how many were emptied. Safe to repeat."""

    @abstractmethod
    def write_hold(self, record_id: str, *, overdue_at: datetime, reason: str) -> None:
        """Write the deploy's hold in the database itself, as confirmed: the caller knows that
        nothing runs."""

    @abstractmethod
    def change_password(self) -> None:
        """Give the writers' role a new password while it can't log in, write it where the services
        read it, and recreate the database's own container, which carries it.

        The stopped writers' own containers go first: one of them that was started by hand once the
        password is written would read it, and get in."""

    @abstractmethod
    def allow_login(self) -> None: ...

    @abstractmethod
    def strangers(self) -> tuple[str, ...]:
        """Each session on the database that belongs to no container of the deploy."""

    # Starting what a rollback puts back, by image id and with no build.

    @abstractmethod
    def place_images(self, images: Mapping[str, str]) -> None:
        """Point each service's image name at the id it is to run."""

    @abstractmethod
    def start(self, services: Sequence[str]) -> None:
        """Start these alone, and return once each is healthy."""

    @abstractmethod
    def sync_prompts(self, record_id: str) -> ScriptEnd | None:
        """The directory's own prompt sync, on a deploy that reads its prompts from the registry.
        ``None`` where the images carry them."""

    # The rehearsal.

    @abstractmethod
    def rehearse(self, record_id: str, revision: str, backup: Backup) -> RehearsalEnd: ...

    @abstractmethod
    def clear_rehearsal(self, record_id: str) -> tuple[str, ...]:
        """Remove whatever a rehearsal left, and return what couldn't be."""

    # The baseline.

    @abstractmethod
    def framework_files(self, revision: str) -> Mapping[str, FileReading]:
        """The framework's files in each running container, against the commit's. Copied out and
        read, never run."""


class DeployJournalPort(ABC):
    """The journal's file. A line that was appended is on disk when ``append`` returns."""

    @abstractmethod
    def lines(self) -> list[dict]: ...

    @abstractmethod
    def append(self, line: Mapping[str, object]) -> None: ...


class ReleaseFilesPort(ABC):
    """Every credential of the deploy, the files that were found to hold none of them, and who sent
    which."""

    @abstractmethod
    def secrets(self) -> tuple[Secret, ...]:
        """Each credential once, by what holds it, whatever its length. All of them, or
        :class:`~squadops.deploy.models.NotScannable`: a list that lacks one looks like a whole one."""

    @abstractmethod
    def public(self, secrets: Sequence[Secret]) -> Mapping[str, str]:
        """Those whose value main already publishes, by source, each with the file that holds it."""

    @abstractmethod
    def keep(self, file: ReleaseFile, content: bytes, *, at_most: int) -> None:
        """Keep it, and no more than ``at_most`` files: the oldest goes first."""

    @abstractmethod
    def kept(self, sha256: str) -> ReleaseFile | None: ...

    @abstractmethod
    def content(self, sha256: str) -> bytes: ...

    @abstractmethod
    def note(self, submission: Submission) -> None:
        """Add it to the submissions' record, on the disk when this returns."""

    @abstractmethod
    def noted(self) -> Sequence[Submission]:
        """The submissions' record, oldest first."""
