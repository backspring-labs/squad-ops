"""The deploy service's journal, and the history it tells (SIP-0119 §3.6).

The journal is lines, each numbered and synced before what it announces begins. ``History`` is the
fold of them: everything the service knows about its own past is read from the lines, so a service
that stopped at any point knows as much at its next start as it had written.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from squadops.deploy.models import (
    MATCHED,
    Authorization,
    Backup,
    Caller,
    Covers,
    DeployRecord,
    RecordKind,
    RecordState,
    Refusal,
    Restore,
    RestoreDuty,
    Step,
    StepRun,
    Verification,
    VerifiedRevision,
)


class Line(StrEnum):
    """What a journal line says."""

    REQUESTED = "requested"
    REFUSED = "refused"
    STEP_STARTED = "step_started"
    STEP_ENDED = "step_ended"
    FACTS = "facts"
    STATE = "state"
    HOLD_TAKEN = "hold_taken"
    HOLD_RELEASED = "hold_released"
    FENCE_RAISED = "fence_raised"
    PASSWORD_CHANGED = "password_changed"
    FENCE_LOWERED = "fence_lowered"
    RESTORE_BEGUN = "restore_begun"
    #: One duty of the restore that is under way is done, or was dropped, and how.
    RESTORE_DID = "restore_did"
    AUTHORIZED = "authorized"
    VERIFICATION = "verification"
    #: Something the service did or read that no field above holds.
    NOTE = "note"


@dataclass(frozen=True)
class Entry:
    """One line. ``seq`` rises by one with every line and never goes back."""

    seq: int
    at: datetime
    kind: Line
    record_id: str | None
    data: Mapping[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "at": self.at.isoformat(),
            "kind": self.kind.value,
            "record": self.record_id,
            **self.data,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> Entry:
        data = {k: v for k, v in value.items() if k not in ("seq", "at", "kind", "record")}
        return cls(
            seq=value["seq"],
            at=datetime.fromisoformat(value["at"]),
            kind=Line(value["kind"]),
            record_id=value["record"],
            data=data,
        )


class JournalBroken(Exception):
    """The journal's lines don't follow each other, so the service's past can't be read."""


def _without(restore: Restore, duty: RestoreDuty) -> Restore | None:
    owes = tuple(d for d in restore.owes if d is not duty)
    return replace(restore, owes=owes) if owes else None


@dataclass
class History:
    """What the journal's lines add up to."""

    seq: int = 0
    records: dict[str, DeployRecord] = field(default_factory=dict)
    authorizations: dict[str, Authorization] = field(default_factory=dict)
    known_good: VerifiedRevision | None = None
    #: The revision verified before the known-good one, while a rollback may still return to it.
    before_known_good: VerifiedRevision | None = None
    #: The record that holds the box, and whether the database is known to say so.
    holder: str | None = None
    hold_confirmed: bool = False
    #: The deploy or rollback that has put something in service and isn't verified, or was cut short
    #: while it held the box. The owner's release of the box doesn't settle it.
    unsettled: str | None = None
    fence_up: bool = False
    #: The restore that still owes something. No writer is let in while it does.
    restore: Restore | None = None
    #: When a rollback last left each revision (§3.4): putting it back needs a later authorization.
    left_at: dict[str, datetime] = field(default_factory=dict)

    @classmethod
    def of(cls, entries: Iterable[Entry]) -> History:
        history = cls()
        for entry in entries:
            history.apply(entry)
        return history

    def apply(self, entry: Entry) -> None:
        if entry.seq != self.seq + 1:
            raise JournalBroken(f"line {entry.seq} follows line {self.seq}")
        self.seq = entry.seq
        getattr(self, f"_{entry.kind.value}")(entry)
        if entry.record_id in self.records:
            self._change(entry.record_id, last_at=entry.at)

    def snapshot(self) -> History:
        """This moment's history, which later lines don't change."""
        return replace(
            self,
            records=dict(self.records),
            authorizations=dict(self.authorizations),
            left_at=dict(self.left_at),
        )

    def _change(self, record_id: str | None, **changes: Any) -> DeployRecord:
        if record_id is None or record_id not in self.records:
            raise JournalBroken(f"line {self.seq} is about a record no line opened: {record_id}")
        self.records[record_id] = replace(self.records[record_id], **changes)
        return self.records[record_id]

    # Each line's meaning.

    def _requested(self, entry: Entry) -> None:
        assert entry.record_id is not None
        d = entry.data
        self.records[entry.record_id] = DeployRecord(
            record_id=entry.record_id,
            kind=RecordKind(d["action"]),
            revision=d["revision"],
            requested_by=Caller.from_dict(d["by"]),
            requested_at=entry.at,
            idempotency_key=d["idempotency_key"],
            state=RecordState(d.get("state", RecordState.RUNNING)),
            retry_of=d.get("retry_of"),
            leaves=d.get("leaves"),
            left_verified=d.get("left_verified", False),
        )
        if d.get("leaves"):
            self.left_at[d["leaves"]] = entry.at

    def _refused(self, entry: Entry) -> None:
        self._change(
            entry.record_id,
            state=RecordState.REFUSED,
            refusal=Refusal(entry.data["refusal"]),
            said=entry.data["said"],
            found=entry.data["details"],
        )

    def _step_started(self, entry: Entry) -> None:
        record = self.records[entry.record_id or ""]
        run = StepRun(
            step=Step(entry.data["step"]),
            started_at=entry.at,
            bound=timedelta(seconds=entry.data["bound_s"]),
        )
        self._change(
            entry.record_id,
            steps=(*record.steps, run),
            touched_service=record.touched_service or entry.data["touches_service"],
        )

    def _step_ended(self, entry: Entry) -> None:
        record = self.records[entry.record_id or ""]
        run = replace(
            record.steps[-1],
            ended_at=entry.at,
            result=entry.data["result"],
            facts=entry.data.get("facts", {}),
        )
        self._change(entry.record_id, steps=(*record.steps[:-1], run))

    def _facts(self, entry: Entry) -> None:
        record = self.records[entry.record_id or ""]
        known: dict[str, Any] = {}
        rest = dict(entry.data)
        backup = rest.pop("backup", None)
        if backup is not None:
            known["backup"] = Backup.from_dict(backup)
        for name in ("migrations_before", "migrations_left"):
            if name in rest:
                known[name] = tuple(rest.pop(name))
        for name in ("images", "authorization_id", "runtime_deploy_id"):
            if name in rest:
                known[name] = rest.pop(name)
        self._change(entry.record_id, **known, facts={**record.facts, **rest})

    def _state(self, entry: Entry) -> None:
        d = entry.data
        self._change(
            entry.record_id,
            state=RecordState(d["state"]),
            refusal=Refusal(d["refusal"]) if d.get("refusal") else None,
            said=d.get("said", ""),
            found=d.get("details", {}),
        )

    def _hold_taken(self, entry: Entry) -> None:
        record = self._change(entry.record_id)
        self.holder = entry.record_id
        self.hold_confirmed = entry.data["confirmed"]
        if record.kind in (RecordKind.DEPLOY, RecordKind.ROLLBACK):
            self.unsettled = entry.record_id

    def _hold_released(self, entry: Entry) -> None:
        if self.holder == entry.record_id:
            self.holder, self.hold_confirmed = None, False
        # A refusal before anything changed settles its record. The owner's release doesn't.
        if self.unsettled == entry.record_id and entry.data["settled"]:
            self.unsettled = None

    def _fence_raised(self, entry: Entry) -> None:
        self._change(entry.record_id, fenced=True)
        self.fence_up = True

    def _password_changed(self, _entry: Entry) -> None:
        """Said for the record. The fence is up until ``fence_lowered``."""

    def _fence_lowered(self, _entry: Entry) -> None:
        self.fence_up = False

    def _authorized(self, entry: Entry) -> None:
        d = entry.data
        self.authorizations[d["authorization_id"]] = Authorization(
            authorization_id=d["authorization_id"],
            revision=d["revision"],
            covers=Covers(d["covers"]),
            by=Caller.from_dict(d["by"]),
            given_at=entry.at,
            lapses_at=datetime.fromisoformat(d["lapses_at"]),
            backup=d.get("backup"),
            facts=d.get("facts", {}),
        )

    def _restore_begun(self, entry: Entry) -> None:
        d = entry.data
        assert entry.record_id is not None
        before = self.restore
        if before is not None and RestoreDuty.DATABASE in before.owes:
            before = before.replaces  # That one's database never came into service.
        self.restore = Restore(
            record_id=entry.record_id,
            backup=Backup.from_dict(d["backup"]),
            kept_as=d["database_kept_as"],
            begun_at=entry.at,
            authorization_id=d["authorization_id"],
            replaces=before,
        )

    def _restore_did(self, entry: Entry) -> None:
        if self.restore is None:
            raise JournalBroken(f"line {self.seq} is about a restore no line began")
        duty, restore = RestoreDuty(entry.data["duty"]), self.restore
        if duty is not RestoreDuty.DATABASE and RestoreDuty.DATABASE in restore.owes:
            # Done to the database in service, which is the earlier restore's still. Once that one
            # owes nothing, there is nothing left to finish: this one's never came.
            if restore.replaces is None:
                raise JournalBroken(f"line {self.seq} is about a restored database not in service")
            left = _without(restore.replaces, duty)
            self.restore = replace(restore, replaces=left) if left else None
            return
        if duty is RestoreDuty.DATABASE:
            # The owner's word was for this one restore, and it is made.
            given = self.authorizations[restore.authorization_id]
            self.authorizations[given.authorization_id] = replace(given, used_by=restore.record_id)
        self.restore = _without(replace(restore, replaces=None), duty)

    def _verification(self, entry: Entry) -> None:
        d = entry.data
        verification = Verification(
            result=d["result"],
            by=Caller.from_dict(d["by"]),
            at=entry.at,
            readings=tuple(d["readings"]),
        )
        matched = d["result"] == MATCHED
        record = self._change(
            entry.record_id,
            state=RecordState.VERIFIED if matched else RecordState.NOT_MATCHED,
            verification=verification,
        )
        if matched:
            self._now_known_good(record, tuple(d["migrations"]))
            # A finding says what is in service now, whoever put it there. Any other record settles
            # itself alone.
            if self.unsettled == record.record_id or record.kind is RecordKind.FOUND:
                self.unsettled = None

    def _note(self, _entry: Entry) -> None:
        """Read by people. Nothing is decided from it."""

    def _now_known_good(self, record: DeployRecord, migrations: tuple[str, ...]) -> None:
        """§3.7: what a rollback may return to, once this record is verified."""
        now = VerifiedRevision(
            revision=record.revision,
            record_id=record.record_id,
            images=dict(record.images),
            migrations=migrations,
        )
        if record.kind is RecordKind.DEPLOY:
            self.before_known_good = self.known_good
            now = replace(now, backup=record.backup)
        elif record.kind is RecordKind.ROLLBACK and not record.left_verified:
            # Back on the known-good revision. The one before it stays a target unless the deploy
            # that failed left migrations behind, which nothing says an older revision runs on.
            assert self.known_good is not None
            now = replace(now, backup=self.known_good.backup)
            if record.migrations_left:
                self.before_known_good = None
        else:
            # A finding has no history of the service's own behind it, and a rollback from a
            # verified revision has used the one target there was.
            self.before_known_good = None
        self.known_good = now

    # What the service asks of its past.

    def by_key(self, key: str) -> DeployRecord | None:
        """The request this key already made. A refused one made nothing, so its key is free."""
        for record in self.records.values():
            if record.idempotency_key == key and record.state is not RecordState.REFUSED:
                return record
        return None

    def running(self) -> DeployRecord | None:
        return next((r for r in self.records.values() if r.state is RecordState.RUNNING), None)

    def holding(self) -> DeployRecord | None:
        return self.records[self.holder] if self.holder else None

    def unsettled_record(self) -> DeployRecord | None:
        return self.records[self.unsettled] if self.unsettled else None

    def newest_backup(self) -> Backup | None:
        taken = [r.backup for r in self.records.values() if r.backup]
        return max(taken, key=lambda b: b.taken_at, default=None)

    def unfinished_restore(self) -> Restore | None:
        """The one whose database is in service, as far as a line has said. Only the server knows
        whether a newer one's took its place just before the service stopped."""
        return self.restore and (self.restore.replaces or self.restore)

    def backups_needed(self) -> set[str]:
        """The copies a rollback could still restore, and the newest, which a rehearsal does."""
        unsettled = self.unsettled_record()
        needed = [unsettled.backup if unsettled else None, self.newest_backup()]
        needed.append(self.restore.backup if self.restore else None)
        if self.known_good and self.before_known_good:
            needed.append(self.known_good.backup)
        return {b.name for b in needed if b}

    def revisions_kept(self) -> set[str]:
        """The revisions whose images are kept: each one a rollback may return to."""
        return {v.revision for v in (self.known_good, self.before_known_good) if v}
