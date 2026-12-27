"""The deploy service (SIP-0119 §3): one action at a time, each step written before it starts.

What a request may do is decided here, against the journal's history and the host's readings. The
host's own work is behind ``DeployHostPort``. A request is answered once the box is held, or
refused. The steps after that run on a thread of their own, and the record says how they go.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from squadops.campaigns.box import LeaseHolder
from squadops.campaigns.deploy_hold import DeployHoldRefusal
from squadops.deploy import baseline, rules
from squadops.deploy.journal import Entry, History, Line
from squadops.deploy.models import (
    MATCHED,
    NOT_MATCHED,
    STANDING_BOUND,
    STEP_BOUNDS,
    Action,
    Authorization,
    Backup,
    Caller,
    Covers,
    DeployRecord,
    DeployRefused,
    RecordKind,
    RecordState,
    Refusal,
    Restore,
    RestoreDuty,
    Step,
    VerifiedRevision,
)
from squadops.deploy.readings import Service
from squadops.ports.deploy import (
    DeployHostError,
    DeployHostPort,
    DeployJournalPort,
    RuntimeUnreachable,
)

logger = logging.getLogger(__name__)

_FULL_COMMIT = re.compile(r"[0-9a-f]{40}")
_KEY = re.compile(r"[A-Za-z0-9._:-]{8,128}")

#: The services a rollback starts in an order of its own (§3.5): the database's container is
#: recreated with the new password, the runtime starts alone, and Prefect follows once it is well.
DATABASE = "postgres"
RUNTIME = "runtime-api"
PREFECT = "prefect-server"

#: How long an ended step's thread, and a stopped container's sessions, may take to go.
_SETTLE_S = 60.0


class UnknownRecord(Exception):
    """The journal holds no record of this id."""


class _Ended(Exception):
    """A rollback ended this step. What follows it is the rollback's."""


def _in_a_thread(work: Callable[[], None]) -> threading.Thread:
    thread = threading.Thread(target=work, name="deploy-steps", daemon=True)
    thread.start()
    return thread


class DeployService:
    def __init__(
        self,
        host: DeployHostPort,
        journal: DeployJournalPort,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        spawn: Callable[[Callable[[], None]], threading.Thread | None] = _in_a_thread,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._host = host
        self._journal = journal
        self._clock = clock
        self._spawn = spawn
        self._sleep = sleep
        #: One request, verification or authorization is decided at a time.
        self._deciding = threading.Lock()
        #: Held while a line is appended and folded in.
        self._writing = threading.RLock()
        self._history = History.of(Entry.from_dict(line) for line in journal.lines())
        self._working: tuple[str, threading.Thread | None] | None = None
        self._ended: set[str] = set()

    # The journal.

    @property
    def history(self) -> History:
        with self._writing:
            return self._history.snapshot()

    def _say(self, kind: Line, record_id: str | None = None, **data: Any) -> Entry:
        """Write one line, and only then know it. A line that can't be written raises, so what it
        announces doesn't begin."""
        with self._writing:
            entry = Entry(self._history.seq + 1, self._clock(), kind, record_id, data)
            self._journal.append(entry.as_dict())
            self._history.apply(entry)
            return entry

    def _record(self, record_id: str) -> DeployRecord:
        return self.history.records[record_id]

    # Reads.

    def records(self) -> list[DeployRecord]:
        return sorted(self.history.records.values(), key=lambda r: r.requested_at, reverse=True)

    def record(self, record_id: str) -> DeployRecord:
        try:
            return self._record(record_id)
        except KeyError:
            raise UnknownRecord(record_id) from None

    def authorizations(self) -> list[Authorization]:
        now = self._clock()
        live = [a for a in self.history.authorizations.values() if a.live(now)]
        return sorted(live, key=lambda a: a.given_at, reverse=True)

    def current(self) -> dict[str, Any]:
        """What is in service, and what somebody has to do about it (§3.2). It answers with the
        runtime down, and says so when the container engine can't be read."""
        history, now = self.history, self._clock()
        good, before = history.known_good, history.before_known_good
        unfinished = history.unfinished_restore()
        try:
            services: Mapping[str, Service] | None = self._host.services()
            unreadable = None
        except DeployHostError as failure:
            services, unreadable = None, str(failure)
        good_runs = services is not None and good is not None and not _unlike(good, services)
        target = rules.rollback_target(history, known_good_in_service=good_runs)
        running, waiting_on = history.running(), rules.to_act_on(history)
        standing = history.unsettled_record() or (
            history.records[good.record_id] if good and good_runs else None
        )
        about = running or waiting_on
        overdue_at = rules.overdue_at(about) if about else None
        overdue = overdue_at is not None and overdue_at <= now
        return {
            "in_service": {
                "revisions": sorted({s.revision for s in (services or {}).values() if s.revision}),
                "record_id": standing.record_id if standing else None,
                "state": standing.state.value if standing else None,
                "unreadable": unreadable,
            },
            "known_good": _verified(good),
            "verified_before_it": _verified(before),
            "rollback_returns_to": target.to.revision if target else None,
            "running": {
                "record_id": running.record_id,
                "step": running.running_step.step.value if running.running_step else None,
            }
            if running
            else None,
            "box_held_by": history.holder,
            "database_closed_to_writers": history.fence_up,
            "restore_unfinished": {
                "record_id": unfinished.record_id,
                "backup": unfinished.backup.name,
                "owes": [duty.value for duty in unfinished.owes],
            }
            if unfinished
            else None,
            "recovery_needed": overdue
            or (waiting_on is not None and waiting_on.state is not RecordState.WAITING),
            "recovery_overdue": overdue,
            "overdue_at": overdue_at,
            "act_on": about.record_id if about else None,
        }

    # Authorizations (§3.4).

    def authorize(
        self,
        caller: Caller,
        *,
        revision: str,
        covers: Covers,
        hours: float,
        backup: str | None = None,
        preview: bool = False,
    ) -> Authorization:
        """The owner's word for one revision. ``preview`` gives what it would say, and writes
        nothing: what the revision's checks and migrations change is read before it is given."""
        with self._deciding:
            self._well_formed(revision)
            now = self._clock()
            try:
                if not self._host.on_main(revision):
                    raise DeployRefused(Refusal.NOT_ON_MAIN, "main doesn't hold this commit")
                if covers is Covers.RESTORE:
                    facts = self._what_a_restore_loses(revision, backup)
                elif backup is not None:
                    raise DeployRefused(
                        Refusal.MALFORMED, "only a restore's authorization names a backup"
                    )
                else:
                    facts = self._what_the_revision_changes(revision)
            except DeployHostError as failure:
                raise DeployRefused(Refusal.HOST_UNREADABLE, str(failure)) from failure
            given = Authorization(
                authorization_id=f"auth_{uuid.uuid4().hex[:12]}",
                revision=revision,
                covers=covers,
                by=caller,
                given_at=now,
                lapses_at=now + timedelta(hours=hours),
                backup=backup,
                facts=facts,
            )
            if preview:
                return given
            self._say(
                Line.AUTHORIZED,
                authorization_id=given.authorization_id,
                revision=revision,
                covers=covers.value,
                by=caller.as_dict(),
                lapses_at=given.lapses_at.isoformat(),
                backup=backup,
                facts=facts,
            )
            return self.history.authorizations[given.authorization_id]

    def _what_the_revision_changes(self, revision: str) -> dict[str, Any]:
        good = self.history.known_good
        kinds = self._host.migration_kinds(revision)
        known = self._host.migration_kinds(good.revision) if good else {}
        rows = self._host.check_rows(revision)
        return {
            "against": good.revision if good else None,
            "loaded_checks": rules.check_changes(self._host.check_rows(good.revision), rows)
            if good
            else None,
            "new_migrations": {n: kinds[n].value for n in sorted(set(kinds) - set(known))}
            if good
            else None,
        }

    def _what_a_restore_loses(self, revision: str, backup: str | None) -> dict[str, Any]:
        target = self._target(self._host.services())
        if target is None or target.to.revision != revision:
            raise DeployRefused(
                Refusal.NOT_THE_ROLLBACK_TARGET,
                "a rollback wouldn't return to this revision",
                {"would_return_to": target.to.revision if target else None},
            )
        if target.backup is None or target.backup.name != backup:
            raise DeployRefused(
                Refusal.BACKUP_MISSING,
                "that isn't the backup this rollback would restore",
                {"backup": target.backup.name if target.backup else None},
            )
        return self._loss(target.backup)

    def _loss(self, backup: Backup) -> dict[str, Any]:
        return {
            "backup": backup.name,
            "taken_at": backup.taken_at.isoformat(),
            "rows_lost": rules.lost_rows(backup.rows, self._host.row_counts()),
        }

    # Requests (§3.2, §3.5).

    def request(
        self, caller: Caller, *, action: Action, revision: str, key: str
    ) -> tuple[DeployRecord, bool]:
        """Begin what is asked, or refuse it. Returns the record, and whether it had begun before:
        the same request twice is one record, and a revision that is in service and verified is
        answered with its own."""
        with self._deciding:
            self._well_formed(revision, key)
            earlier = self.history.by_key(key)
            if earlier is not None:
                asked = (action.value, revision, caller.client)
                made = (earlier.kind.value, earlier.revision, earlier.requested_by.client)
                if asked != made:
                    raise DeployRefused(
                        Refusal.CONFLICTING_KEY,
                        "this key was used for another request",
                        {"record_id": earlier.record_id},
                    )
                return earlier, True
            begin = {
                Action.DEPLOY: self._deploy,
                Action.ROLLBACK: self._rollback,
                Action.REHEARSE: self._rehearse,
            }[action]
            opening = _Opening(caller, RecordKind(action.value), revision, key)
            try:
                self._square_with_the_box()
                self._empty_what_a_recovery_by_hand_left()
                already = begin(opening)
            except DeployRefused as refused:
                refused.record_id = self._refuse(opening, refused)
                raise
            except DeployHostError as failure:
                unreadable = DeployRefused(Refusal.HOST_UNREADABLE, str(failure))
                unreadable.record_id = self._refuse(opening, unreadable)
                raise unreadable from failure
            return self._record(already or opening.record_id), already is not None

    def _well_formed(self, revision: str, key: str | None = None) -> None:
        if not _FULL_COMMIT.fullmatch(revision):
            raise DeployRefused(
                Refusal.MALFORMED, "a revision is a full commit id: forty hexadecimal digits"
            )
        if key is not None and not _KEY.fullmatch(key):
            raise DeployRefused(
                Refusal.MALFORMED, "an idempotency key is 8 to 128 letters, digits, . _ : or -"
            )

    def _open(self, o: _Opening, **more: Any) -> None:
        self._say(
            Line.REQUESTED,
            o.record_id,
            action=o.kind.value,
            revision=o.revision,
            idempotency_key=o.key,
            by=o.caller.as_dict(),
            **more,
        )
        o.opened = True

    def _refuse(self, o: _Opening, refused: DeployRefused) -> str:
        """Write a refusal made while the request was still being answered."""
        if not o.opened:
            self._open(o)
        self._say(
            Line.REFUSED,
            o.record_id,
            refusal=refused.refusal.value,
            said=refused.said,
            details=refused.details,
        )
        return o.record_id

    def _nothing_in_progress(self) -> None:
        running = self.history.running()
        if running is not None:
            step = running.running_step
            raise DeployRefused(
                Refusal.DEPLOY_IN_PROGRESS,
                f"{running.record_id} is under way",
                {
                    "record_id": running.record_id,
                    "step": step.step.value if step else None,
                    "overdue_at": step.overdue_at.isoformat() if step else None,
                },
            )

    def _authorized(self, revision: str, covers: set[Covers]) -> Authorization:
        found = rules.covering(
            self.history, revision=revision, covers=covers, now=self._clock()
        )  # fmt: skip
        if found is None:
            raise DeployRefused(
                Refusal.NOT_AUTHORIZED, "no live authorization covers this for this revision"
            )
        return found

    def _on_main(self, revision: str) -> None:
        if not self._host.on_main(revision):
            raise DeployRefused(Refusal.NOT_ON_MAIN, "main doesn't hold this commit")

    def _clean_tree(self) -> None:
        changes = self._host.tree().changes
        if changes:
            raise DeployRefused(
                Refusal.TREE_DIRTY,
                "the deploy's directory differs from its commit",
                {"paths": list(changes[:20]), "count": len(changes)},
            )

    # A deploy.

    def _deploy(self, o: _Opening) -> str | None:
        self._nothing_in_progress()
        self._on_main(o.revision)
        authorization = self._authorized(o.revision, {Covers.DEPLOY})
        history, services = self.history, self._host.services()
        good, unsettled = history.known_good, history.unsettled_record()
        again = (
            unsettled
            if unsettled
            and unsettled.kind is RecordKind.DEPLOY
            and unsettled.revision == o.revision
            else None
        )
        if again is None:
            if unsettled is not None and history.holder is not None:
                raise DeployRefused(
                    Refusal.IN_SERVICE_UNVERIFIED,
                    f"{unsettled.record_id} is {unsettled.state.value}: only a rollback, or the "
                    "same revision again, is accepted",
                    {"record_id": unsettled.record_id, "state": unsettled.state.value},
                )
            unlike = _unlike(good, services) if good else ("nothing was ever verified here",)
            if good is None or unlike:
                found = self._find(o.caller, services)
                raise DeployRefused(
                    Refusal.IN_SERVICE_UNVERIFIED,
                    "what is in service was never verified: a verifier reads the record of it first",
                    {"record_id": found, "differs": list(unlike)},
                )
            if good.revision == o.revision:
                self._say(Line.NOTE, good.record_id, asked_again_by=o.caller.as_dict())
                return good.record_id
        self._clean_tree()
        self._open(o, retry_of=again.record_id if again else None)
        facts: dict[str, Any] = {
            "authorization_id": authorization.authorization_id,
            "authorized_by": authorization.by.as_dict(),
            "known_good": good.revision if good else None,
            "changes": dict(authorization.facts),
            "migrations_before": list(
                again.migrations_before if again else self._host.applied_migrations()
            ),
        }
        if again and again.backup:
            facts["backup"] = again.backup.as_dict()
        self._say(Line.FACTS, o.record_id, **facts)
        self._take_the_box(o, second_try=again is not None)
        self._work(o.record_id, lambda: self._deploy_steps(o.record_id))
        return None

    def _find(self, caller: Caller, services: Mapping[str, Service]) -> str:
        """The record of what is in service and that this service never verified (§3.7). The one
        already waiting is used again while it still says what runs."""
        images = {name: s.image_id for name, s in services.items()}
        for record in self.records():
            if record.kind is RecordKind.FOUND:
                if record.state is RecordState.WAITING and dict(record.images) == images:
                    return record.record_id
                break
        runtime = self._host.runtime_deploy()
        # The runtime's image says what runs. Its deploy record can name another service's build.
        label = services[RUNTIME].revision if RUNTIME in services else None
        revision = label or "unknown"
        found = f"dpl_{uuid.uuid4().hex[:12]}"
        self._say(
            Line.REQUESTED,
            found,
            action=RecordKind.FOUND.value,
            revision=self._host.full_commit(revision) or revision,
            idempotency_key=found,
            by=caller.as_dict(),
            state=RecordState.WAITING.value,
        )
        self._say(Line.FACTS, found, images=images, runtime_deploy_id=runtime.deploy_id)
        return found

    def _deploy_steps(self, record_id: str) -> None:
        record = self._record(record_id)
        revision = record.revision
        if record.backup is None:
            with self._step(record_id, Step.MODELS):
                missing = self._host.missing_models(revision)
                if missing:
                    raise DeployRefused(
                        Refusal.MODEL_MISSING,
                        "the box lacks models the revision's profiles name",
                        {"models": list(missing)},
                    )
            with self._step(record_id, Step.BACKUP) as facts:
                facts.update(self._back_up_before(record_id, record))
        elif self.history.fence_up:
            # The earlier try stopped after its backup and before the database was opened again.
            self._let_writers_in(record_id)
        with self._step(record_id, Step.TREE):
            self._clean_tree()
            self._host.move_tree(revision)
        with self._step(record_id, Step.DEPLOY, touches_service=True) as facts:
            end = self._host.run_deploy(record_id)
            self._not_ended(record_id)
            facts.update(code=end.code, tail=list(end.tail), log=end.log)
            services = self._host.services()
            self._say(Line.FACTS, record_id, images={n: s.image_id for n, s in services.items()})
            if not end.ok:
                unbuilt = [
                    n
                    for n, s in services.items()
                    if s.revision is not None and not baseline.names(s.revision, revision)
                ]
                raise DeployRefused(
                    Refusal.BUILD_FAILED if unbuilt else Refusal.START_FAILED,
                    "the revision's deploy script failed",
                    {
                        "not_at_the_revision": unbuilt,
                        "not_well": [n for n, s in services.items() if not s.well],
                        "log": end.log,
                    },
                )
            deploy = self._host.runtime_deploy()
            self._say(Line.FACTS, record_id, runtime_deploy_id=deploy.deploy_id)
        self._own_checks(record_id)
        self._stand(record_id, RecordState.WAITING)

    def _back_up_before(self, record_id: str, record: DeployRecord) -> dict[str, Any]:
        """§3.5 step 8. Nothing may be writing when a rollback would restore this backup."""
        kinds = self._host.migration_kinds(record.revision)
        new = sorted(set(kinds) - set(record.migrations_before))
        needs = rules.needs_restore(new, kinds)
        if needs:
            self._keep_writers_out(record_id)
        backup = self._host.take_backup(record_id, nothing_writing=bool(needs))
        self._not_ended(record_id)
        self._say(Line.FACTS, record_id, backup=backup.as_dict())
        if needs:
            self._still_nobody_writes()
            self._let_writers_in(record_id)
        return {"backup": backup.name, "new_migrations": new, "restored_by_a_rollback": list(needs)}

    def _own_checks(self, record_id: str) -> None:
        with self._step(record_id, Step.CHECKS) as facts:
            end, rows = self._host.run_checks(record_id)
            self._not_ended(record_id)
            facts.update(code=end.code, log=end.log, rows=[[r.row_id, r.passed] for r in rows])
            failed = [f"{r.row_id}: {r.said}" for r in rows if r.passed is False]
            if not end.ok or failed:
                raise DeployRefused(
                    Refusal.CHECKS_FAILED,
                    "the revision's own loaded checks didn't pass",
                    {"failed": failed[:20], "count": len(failed), "log": end.log},
                )

    # A rollback (§3.7).

    def _target(self, services: Mapping[str, Service]) -> rules.RollbackTarget | None:
        history = self.history
        good = history.known_good
        runs = good is not None and not _unlike(good, services)
        return rules.rollback_target(history, known_good_in_service=runs)

    def _rollback(self, o: _Opening) -> None:
        history, now = self.history, self._clock()
        running = history.running()
        if running is not None:
            step = running.running_step
            if step is None or now < step.overdue_at:
                self._nothing_in_progress()
        target = self._target(self._host.services())
        if target is None:
            raise DeployRefused(
                Refusal.NO_ROLLBACK_TARGET, "there is no verified revision to return to"
            )
        if target.to.revision != o.revision:
            raise DeployRefused(
                Refusal.NOT_THE_ROLLBACK_TARGET,
                f"a rollback returns to {target.to.revision}",
                {"would_return_to": target.to.revision},
            )
        kept = self._host.kept_images(o.revision, tuple(target.to.images))
        changed = [n for n, image in target.to.images.items() if kept.get(n) != image]
        if changed:
            raise DeployRefused(
                Refusal.IMAGE_CHANGED,
                "a kept image isn't the one that was verified",
                {"services": sorted(changed)},
            )
        self._clean_tree()
        restore = self._restore_in_service() if running is None else None
        applied = self._host.applied_migrations()
        over = rules.migrations_over(
            applied, self._host.migration_kinds(o.revision), target.to.migrations
        )
        kinds = self._host.migration_kinds(target.leaves) if over and target.leaves else {}
        restore_for = rules.needs_restore(over, kinds)
        facts: dict[str, Any] = {
            "images": dict(target.to.images),
            "leaves": target.leaves,
            "migrations_before": list(applied),
        }
        authorization = (
            self._may_restore(o.revision, target.backup, restore_for)
            if restore_for
            else self._asked_to_restore_again(o.revision, restore)
        )
        if authorization is not None:
            assert target.backup is not None
            facts |= {
                "authorization_id": authorization.authorization_id,
                "authorized_by": authorization.by.as_dict(),
                "backup": target.backup.as_dict(),
                "restores_for": list(restore_for),
            }
        else:
            facts["migrations_left"] = list(over)
            if target.backup and not target.left_verified:
                facts["backup"] = target.backup.as_dict()
        self._open(o, leaves=target.leaves, left_verified=target.left_verified)
        self._say(Line.FACTS, o.record_id, **facts)
        if running is not None:
            self._end(running, o.record_id)
        self._take_the_box(o, second_try=False, rollback=True)
        self._work(o.record_id, lambda: self._rollback_steps(o.record_id))

    def _may_restore(
        self, revision: str, backup: Backup | None, restore_for: tuple[str, ...]
    ) -> Authorization:
        """§3.4: a restore discards what was written since, so each one is the owner's word."""
        if backup is None or not backup.nothing_writing or not self._host.has_backup(backup):
            raise DeployRefused(
                Refusal.BACKUP_MISSING,
                "no backup taken with nothing writing is held from before these migrations",
                {"migrations": list(restore_for), "backup": backup.name if backup else None},
            )
        found = rules.covering(
            self.history,
            revision=revision,
            covers={Covers.RESTORE},
            now=self._clock(),
            backup=backup.name,
        )
        if found is None:
            raise DeployRefused(
                Refusal.RESTORE_NOT_AUTHORIZED,
                "this rollback restores a backup, which needs the owner's authorization",
                {"migrations": list(restore_for), **self._loss(backup)},
            )
        return found

    def _asked_to_restore_again(
        self, revision: str, restore: Restore | None
    ) -> Authorization | None:
        """The owner's word for another restore of the same backup, given since the one in service
        was begun: the way out when the restored database doesn't read as its backup does. Without
        it a rollback goes on from the database that is there."""
        if restore is None or not self._host.has_backup(restore.backup):
            return None
        found = rules.covering(
            self.history,
            revision=revision,
            covers={Covers.RESTORE},
            now=self._clock(),
            backup=restore.backup.name,
        )
        return found if found is not None and found.given_at > restore.begun_at else None

    def _end(self, running: DeployRecord, by: str) -> None:
        """End a step that is past its bound, and read that what it ran is gone (§3.5)."""
        self._ended.add(running.record_id)
        self._say(Line.NOTE, running.record_id, ended_by=by)
        self._host.end_processes_of(running.record_id)
        if self._working and self._working[0] == running.record_id and self._working[1]:
            self._working[1].join(_SETTLE_S)
            if self._working[1].is_alive():
                raise DeployRefused(
                    Refusal.WRITERS_ACTIVE, f"{running.record_id}'s step didn't end when asked to"
                )
        left = self._host.processes_of(running.record_id)
        if left:
            raise DeployRefused(
                Refusal.WRITERS_ACTIVE, "the overdue step still runs", {"processes": list(left)}
            )
        self._say(
            Line.STATE,
            running.record_id,
            state=RecordState.INTERRUPTED.value,
            said=f"past its bound, and ended by {by}",
        )
        if running.kind is RecordKind.REHEARSE:
            self._clear(running.record_id)

    def _rollback_steps(self, record_id: str) -> None:
        record = self._record(record_id)
        with self._step(record_id, Step.QUIESCE, touches_service=True) as facts:
            facts.update(self._keep_writers_out(record_id))
        with self._step(record_id, Step.TREE, touches_service=True):
            self._clean_tree()
            self._host.move_tree(record.revision)
        with self._step(record_id, Step.DATABASE, touches_service=True) as facts:
            self._still_nobody_writes()
            self._restore_in_service()
            if self._still_to_restore(record):
                facts.update(self._restore(record_id, record))
            facts.update(self._settle_the_restore(record_id))
            overdue_at = self._clock() + STEP_BOUNDS[Step.RELEASE] + STEP_BOUNDS[Step.START]
            self._host.write_hold(record_id, overdue_at=overdue_at, reason=self._reason(record))
            self._say(Line.HOLD_TAKEN, record_id, how="written in the database", confirmed=True)
        with self._step(record_id, Step.RELEASE, touches_service=True):
            self._still_nobody_writes()
            held = self._host.held_by()
            if held is None or held.deploy_id != record_id:
                raise DeployHostError("the box isn't held by this record in the database")
            self._host.place_images(record.images)
            self._allow_writers(record_id)
        self._start_everything(record_id, record.images)
        self._own_checks(record_id)
        self._stand(record_id, RecordState.WAITING)

    # A restore, and what it owes (§3.7).

    def _still_to_restore(self, record: DeployRecord) -> bool:
        """Each restore is the owner's word, once. One whose word was used is in service, by an
        earlier try's hand when this rollback ended a step that was still restoring."""
        if record.authorization_id is None:
            return False
        return self.history.authorizations[record.authorization_id].used_by is None

    def _restore(self, record_id: str, record: DeployRecord) -> dict[str, Any]:
        backup = record.backup
        assert backup is not None and record.authorization_id is not None
        loss = self._loss(backup)
        kept_as = f"squadops_before_restore_{self._clock():%Y%m%dt%H%M%S}z"
        self._say(
            Line.RESTORE_BEGUN,
            record_id,
            backup=backup.as_dict(),
            database_kept_as=kept_as,
            authorization_id=record.authorization_id,
        )
        self._host.restore(backup, kept_as=kept_as)
        self._did(record_id, RestoreDuty.DATABASE, "restored")
        return {**loss, "database_kept_as": kept_as}

    def _did(self, record_id: str, duty: RestoreDuty, how: str, **more: Any) -> None:
        self._say(Line.RESTORE_DID, record_id, duty=duty.value, how=how, **more)

    def _restore_in_service(self) -> Restore | None:
        """The restore whose database is in service and that still owes something. One that was cut
        short between the exchange of the databases and its line is read from the server. One that
        never got as far left the database that was there, with what an earlier restore of it owes."""
        restore = self.history.restore
        if restore is not None and RestoreDuty.DATABASE in restore.owes:
            if not self._host.has_database(restore.kept_as):
                return restore.replaces
            self._did(restore.record_id, RestoreDuty.DATABASE, "read from the server")
        return self.history.restore

    def _settle_the_restore(self, record_id: str) -> dict[str, Any]:
        """Do what the restore in service still owes, whichever rollback began it. Each duty is
        safe to repeat, and none restores anything."""
        restore = self._restore_in_service()
        if restore is None:
            return {}
        facts: dict[str, Any] = {
            "restored_by": restore.record_id,
            "owed": [d.value for d in restore.owes],
        }
        if RestoreDuty.WITHHELD_PLAYS in restore.owes:
            facts["withheld_plays_emptied"] = self._empty_withheld_plays(record_id)
        after = rules.lost_rows(restore.backup.rows, self._host.row_counts())
        if after:
            raise DeployRefused(
                Refusal.BACKUP_UNVERIFIED,
                "the restored database doesn't read as the backup does",
                {"tables": after, "backup": restore.backup.name},
            )
        self._did(record_id, RestoreDuty.ROWS, "read")
        self._still_nobody_writes()
        self._did(record_id, RestoreDuty.WRITERS, "nothing writes, and nothing else is owed")
        return facts

    def _empty_withheld_plays(self, record_id: str) -> int:
        emptied = self._host.empty_withheld_plays()
        self._did(record_id, RestoreDuty.WITHHELD_PLAYS, "emptied", emptied=emptied)
        return emptied

    def _empty_what_a_recovery_by_hand_left(self) -> None:
        """Somebody opened a restored database themselves. Its held-out plays go all the same, and
        nothing is deployed or verified on it before they have."""
        restore = self._restore_in_service()
        if restore is not None and restore.owes == (RestoreDuty.WITHHELD_PLAYS,):
            self._empty_withheld_plays(restore.record_id)

    def _start_everything(self, record_id: str, images: Mapping[str, str]) -> None:
        """The runtime alone and already held, then Prefect, then the rest (§3.5)."""
        with self._step(record_id, Step.START, touches_service=True) as facts:
            self._start_the_runtime(record_id)
            self._host.start([PREFECT])
            prompts = self._host.sync_prompts(record_id)
            if prompts is not None:
                facts["prompts"] = {"code": prompts.code, "log": prompts.log}
                if not prompts.ok:
                    raise DeployRefused(
                        Refusal.START_FAILED,
                        "the revision's prompts couldn't be put back",
                        {"log": prompts.log},
                    )
            self._host.start(sorted(set(images) - {DATABASE, RUNTIME, PREFECT}))
            self._not_ended(record_id)
            record = self._record(record_id)
            if record.kind is RecordKind.ROLLBACK:
                self._host.write_runtime_record(record_id, record.revision)
                deploy = self._host.runtime_deploy()
                self._say(Line.FACTS, record_id, runtime_deploy_id=deploy.deploy_id)

    def _start_the_runtime(self, record_id: str) -> None:
        self._host.start([RUNTIME])
        strangers = self._host.strangers()
        if strangers:
            self._host.raise_fence()
            self._host.stop_writers()
            raise DeployRefused(
                Refusal.WRITERS_ACTIVE,
                "a session on the database belongs to no container of the deploy",
                {"sessions": list(strangers)},
            )
        self._say(Line.FENCE_LOWERED, record_id)

    # Keeping writers out, and letting them in (§3.5).

    def _keep_writers_out(self, record_id: str) -> dict[str, Any]:
        """The fence, then the stopped services, then no session: in that order, since a session
        that was already open outlives the fence."""
        self._say(Line.FENCE_RAISED, record_id)
        self._host.raise_fence()
        still = self._host.stop_writers()
        if still:
            raise DeployRefused(
                Refusal.WRITERS_ACTIVE, "a service didn't stop", {"services": list(still)}
            )
        waited = 0.0
        while self._host.sessions() and waited < _SETTLE_S:
            self._sleep(2.0)
            waited += 2.0
        self._still_nobody_writes()
        return {"queues_holding_messages": dict(self._host.queues())}

    def _still_nobody_writes(self) -> None:
        if not self._host.fence_is_up():
            raise DeployRefused(Refusal.WRITERS_ACTIVE, "the writers' role can log in")
        unlisted = self._host.unlisted_writers()
        if unlisted:
            raise DeployRefused(
                Refusal.WRITER_UNLISTED,
                "something that could write to the database isn't on the list",
                {"writers": list(unlisted)},
            )
        sessions = self._host.sessions()
        if sessions:
            raise DeployRefused(
                Refusal.WRITERS_ACTIVE,
                "a session is open on the database",
                {"sessions": list(sessions)},
            )

    def _allow_writers(self, record_id: str) -> None:
        """The one place the login comes back, onto a new password, and never on a restored
        database that something is still owed on."""
        restore = self._restore_in_service()
        if restore is not None:
            raise DeployRefused(
                Refusal.RESTORE_UNFINISHED,
                "the restored database isn't finished, so no writer is let in",
                {"record_id": restore.record_id, "owes": [duty.value for duty in restore.owes]},
            )
        self._host.change_password()
        self._say(Line.PASSWORD_CHANGED, record_id)
        self._host.allow_login()

    def _let_writers_in(self, record_id: str) -> None:
        """The fence of a deploy's own backup comes down the same way: onto a new password."""
        self._allow_writers(record_id)
        self._say(Line.FENCE_LOWERED, record_id)

    # A rehearsal (§3.8).

    def _rehearse(self, o: _Opening) -> None:
        self._nothing_in_progress()
        self._on_main(o.revision)
        authorization = self._authorized(o.revision, {Covers.REHEARSE, Covers.DEPLOY})
        history = self.history
        unsettled = history.unsettled_record()
        if unsettled is not None:
            raise DeployRefused(
                Refusal.IN_SERVICE_UNVERIFIED,
                f"{unsettled.record_id} is {unsettled.state.value}: only a rollback, or the same "
                "revision again, is accepted",
                {"record_id": unsettled.record_id, "state": unsettled.state.value},
            )
        self._open(o)
        self._say(
            Line.FACTS,
            o.record_id,
            authorization_id=authorization.authorization_id,
            authorized_by=authorization.by.as_dict(),
        )
        self._take_the_box(o, second_try=False)
        self._work(o.record_id, lambda: self._rehearse_steps(o.record_id))

    def _rehearse_steps(self, record_id: str) -> None:
        backup = self.history.newest_backup()
        if backup is None or not self._host.has_backup(backup):
            with self._step(record_id, Step.BACKUP) as facts:
                backup = self._host.take_backup(record_id, nothing_writing=False)
                self._not_ended(record_id)
                self._say(Line.FACTS, record_id, backup=backup.as_dict())
                facts["backup"] = backup.name
        with self._step(record_id, Step.REHEARSE) as facts:
            end = self._host.rehearse(record_id, self._record(record_id).revision, backup)
            self._not_ended(record_id)
            facts.update(
                ok=end.ok,
                readings=[dict(r) for r in end.readings],
                removed=list(end.removed),
                left_behind=list(end.left_behind),
                timings_s=dict(end.timings_s),
                backup=backup.name,
            )
        self._say(
            Line.STATE,
            record_id,
            state=RecordState.REHEARSED.value,
            said="it passed" if end.ok else "it didn't pass: the step's readings say what",
        )
        self._give_the_box_back(record_id, "the rehearsal ended")

    def _clear(self, record_id: str) -> None:
        left = self._host.clear_rehearsal(record_id)
        self._say(Line.NOTE, record_id, rehearsal_cleared=not left, left_behind=list(left))
        self._give_the_box_back(record_id, "the rehearsal was cut short")

    # The box (§3.5).

    def _reason(self, record: DeployRecord) -> str:
        return f"{record.kind.value} of {record.revision[:9]}"

    def _take_the_box(self, o: _Opening, *, second_try: bool, rollback: bool = False) -> None:
        record = self._record(o.record_id)
        overdue_at = self._clock() + STEP_BOUNDS[Step.BACKUP]
        self._say(Line.NOTE, o.record_id, asking_for="the box")
        try:
            answer = self._host.take_hold(
                o.record_id,
                overdue_at=overdue_at,
                reason=self._reason(record),
                supersedes=self.history.holder,
            )
        except RuntimeUnreachable as failure:
            if rollback:
                # Written in the database once nothing is shown to be writing, before the start.
                how = "written in the database before the runtime starts"
            elif second_try and self._the_box_is_ours(o.record_id):
                self._host.write_hold(
                    o.record_id, overdue_at=overdue_at, reason=self._reason(record)
                )
                how = "written in the database, which an earlier try already held"
            else:
                self._square_with_the_box()
                raise DeployRefused(Refusal.RUNTIME_UNREACHABLE, str(failure)) from failure
            self._say(Line.HOLD_TAKEN, o.record_id, how=how, confirmed=not rollback)
            return
        if not answer.taken:
            known = {r.value for r in Refusal}
            refusal = answer.refusal if answer.refusal in known else Refusal.BOX_HELD
            raise DeployRefused(
                Refusal(refusal), "the runtime refused the box", {"reasons": list(answer.reasons)}
            )
        self._say(Line.HOLD_TAKEN, o.record_id, how="by the runtime", confirmed=True)

    def _the_box_is_ours(self, record_id: str) -> bool:
        """Whether the lease is an earlier try's, or this record's own, and is confirmed. One that
        isn't was taken from the squad, and nobody read the runs again."""
        lease, ours = self._host.held_by(), {record_id, self.history.holder}
        return lease is not None and lease.confirmed and lease.deploy_id in ours

    def _square_with_the_box(self) -> None:
        """Read the box's lease against what the journal says of it. The owner may have released a
        deploy's hold, and an answer that was lost may have left one nobody knows of."""
        history = self.history
        try:
            lease = self._host.held_by()
        except DeployHostError:
            return
        held_for = lease.deploy_id if lease and lease.holder == LeaseHolder.DEPLOY else None
        stray = history.records.get(held_for or "") if held_for != history.holder else None
        came_to_nothing = stray is not None and (
            (lease is not None and not lease.confirmed)
            or stray.state in (RecordState.REFUSED, RecordState.REHEARSED, RecordState.RUNNING)
        )
        if history.holder and history.hold_confirmed and held_for != history.holder:
            if came_to_nothing and held_for and self._take_the_box_back(held_for):
                return
            self._say(
                Line.HOLD_RELEASED,
                history.holder,
                settled=False,
                why="the box isn't held for this record any more",
                by="somebody else",
            )
            if history.fence_up and history.running() is None:
                self._shut_again_unless_opened_by_hand()
        elif came_to_nothing and held_for:
            self._give_the_box_back(held_for, "its request was refused, or it has ended")

    def _take_the_box_back(self, stray: str) -> bool:
        """A request that came to nothing had taken the hold over from the record that holds the box,
        and its answer was lost. The hold goes back to that record. Released, it would let the squad
        launch on what nobody verified."""
        holder = self.history.holding()
        assert holder is not None
        try:
            answer = self._host.take_hold(
                holder.record_id,
                overdue_at=self._clock() + STANDING_BOUND,
                reason=self._reason(holder),
                supersedes=stray,
            )
        except DeployHostError as failure:
            self._say(Line.NOTE, holder.record_id, box_held_for=stray, not_taken_back=str(failure))
            return True
        return answer.taken

    def _give_the_box_back(self, record_id: str, why: str) -> bool:
        """Release the hold. When the runtime doesn't answer the box stays held, which is the safe
        side, and it is asked again at the next verification or start."""
        try:
            answer = self._host.release_hold(record_id, reason=why)
        except DeployHostError as failure:
            self._say(Line.NOTE, record_id, box_still_held=str(failure))
            return False
        if not answer.taken and answer.refusal != DeployHoldRefusal.NOT_HOLD_HOLDER:
            self._say(Line.NOTE, record_id, box_still_held=answer.refusal)
            return False
        self._say(
            Line.HOLD_RELEASED,
            record_id,
            settled=True,
            why=why,
            by="the service" if answer.taken else "somebody else, before this",
        )
        return True

    def _move_overdue(self, record_id: str, overdue_at: datetime) -> None:
        """Tell the runtime when this record's hold reads overdue. The hold stands either way."""
        if self.history.holder != record_id:
            return
        try:
            self._host.take_hold(
                record_id,
                overdue_at=overdue_at,
                reason=self._reason(self._record(record_id)),
                supersedes=None,
            )
        except DeployHostError as failure:
            logger.info("the hold's overdue time wasn't moved: %s", failure)

    # Steps.

    def _work(self, record_id: str, steps: Callable[[], None]) -> None:
        self._working = (record_id, None)
        self._working = (record_id, self._spawn(lambda: self._settling(record_id, steps)))

    def _settling(self, record_id: str, steps: Callable[[], None]) -> None:
        """Run a record's steps, and write how it ended whatever happens in them."""
        try:
            steps()
        except _Ended:
            return
        except DeployRefused as refused:
            self._ended_badly(record_id, refused.refusal, refused.said, refused.details)
        except DeployHostError as failure:
            self._ended_badly(record_id, Refusal.HOST_UNREADABLE, str(failure), {})
        except Exception as fault:  # noqa: BLE001 - a record is never left running by a fault here
            logger.exception("a step of %s failed in the service itself", record_id)
            said = f"the service itself failed: {type(fault).__name__}"
            self._ended_badly(record_id, Refusal.HOST_UNREADABLE, said, {})

    def _ended_badly(
        self, record_id: str, refusal: Refusal, said: str, details: Mapping[str, Any]
    ) -> None:
        if record_id in self._ended:
            return
        record = self._record(record_id)
        if record.kind is RecordKind.REHEARSE:
            self._say(
                Line.STATE,
                record_id,
                state=RecordState.REHEARSED.value,
                refusal=refusal.value,
                said=said,
                details=dict(details),
            )
            self._clear(record_id)
            return
        if not record.touched_service and record.retry_of is None and self._undo(record_id):
            self._say(
                Line.REFUSED, record_id, refusal=refusal.value, said=said, details=dict(details)
            )
            self._give_the_box_back(record_id, "refused before anything in service changed")
            return
        self._stand(record_id, RecordState.FAILED, refusal=refusal, said=said, details=details)

    def _undo(self, record_id: str) -> bool:
        """Put back what a deploy stopped for its backup, before a refusal gives the box back
        (§3.5). ``False`` when it can't, and the record then stands as failed with the box held."""
        good = self.history.known_good
        if not self._record(record_id).fenced:
            return True
        assert good is not None
        try:
            if self.history.fence_up:
                self._let_writers_in(record_id)
            self._host.place_images(good.images)
            self._start_everything(record_id, good.images)
        except (DeployRefused, DeployHostError) as failure:
            self._say(Line.NOTE, record_id, services_not_started_again=str(failure))
            return False
        return True

    def _stand(
        self,
        record_id: str,
        state: RecordState,
        *,
        refusal: Refusal | None = None,
        said: str = "",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self._say(
            Line.STATE,
            record_id,
            state=state.value,
            refusal=refusal.value if refusal else None,
            said=said,
            details=dict(details or {}),
        )
        self._move_overdue(record_id, self._clock() + STANDING_BOUND)

    def _not_ended(self, record_id: str) -> None:
        if record_id in self._ended:
            raise _Ended

    @contextmanager
    def _step(
        self, record_id: str, step: Step, *, touches_service: bool = False
    ) -> Iterator[dict[str, Any]]:
        """One step: written before it starts, and again when it ends."""
        self._not_ended(record_id)
        bound = STEP_BOUNDS[step]
        entry = self._say(
            Line.STEP_STARTED,
            record_id,
            step=step.value,
            bound_s=bound.total_seconds(),
            touches_service=touches_service,
        )
        self._move_overdue(record_id, entry.at + bound)
        facts: dict[str, Any] = {}
        result = "failed"
        try:
            yield facts
            result = "ok"
        except _Ended:
            result = "ended"
            raise
        finally:
            self._say(Line.STEP_ENDED, record_id, step=step.value, result=result, facts=facts)

    # Verification (§3.6).

    def verify(self, caller: Caller, record_id: str) -> tuple[DeployRecord, bool]:
        """Take the baseline's readings of a record, for somebody who didn't ask for it. Returns the
        record, and whether it had been verified before."""
        with self._deciding:
            record = self.record(record_id)
            if caller.same_holder_as(record.requested_by):
                self._say(Line.NOTE, record_id, verification_refused_to=caller.as_dict())
                raise DeployRefused(
                    Refusal.VERIFIER_IS_DEPLOYER,
                    "whoever asked for a record doesn't verify it",
                    {"record_id": record_id},
                )
            if record.verification is not None:
                self._finish(record_id)
                return self._record(record_id), True
            if record.state is not RecordState.WAITING:
                raise DeployRefused(
                    Refusal.NOT_WAITING,
                    f"the record is {record.state.value}",
                    {"record_id": record_id, "state": record.state.value},
                )
            self._nothing_newer_than(record)
            self._say(Line.NOTE, record_id, reading_the_baseline_for=caller.as_dict())
            try:
                self._empty_what_a_recovery_by_hand_left()
                readings, applied = self._read_baseline(record)
                matched = all(row["ok"] for row in readings)
                if matched:
                    self._host.keep_images(record.revision, record.images)
            except DeployHostError as failure:
                raise DeployRefused(Refusal.HOST_UNREADABLE, str(failure)) from failure
            self._say(
                Line.VERIFICATION,
                record_id,
                result=MATCHED if matched else NOT_MATCHED,
                by=caller.as_dict(),
                readings=readings,
                migrations=list(applied),
            )
            self._finish(record_id)
            return self._record(record_id), False

    def _nothing_newer_than(self, record: DeployRecord) -> None:
        """A record is verified while it is what stands. A deploy or a rollback that came after it is
        settled by its own verification, and never by an older record's."""
        history = self.history
        stands = record.kind is RecordKind.FOUND or history.unsettled == record.record_id
        if stands and not history.running() and history.holder in (None, record.record_id):
            return
        act_on = history.running() or rules.to_act_on(history)
        raise DeployRefused(
            Refusal.NOT_WAITING,
            "another record came after this one",
            {"record_id": record.record_id, "act_on": act_on.record_id if act_on else None},
        )

    def _read_baseline(self, record: DeployRecord) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
        applied = self._host.applied_migrations()
        readings = baseline.judge(
            record,
            baseline.BaselineReadings(
                services=self._host.services(),
                files=self._host.framework_files(record.revision),
                applied=applied,
                commit_migrations=self._host.migration_kinds(record.revision),
                runtime=self._host.runtime_deploy(),
                agents=self._host.agent_revisions(),
                held_by=self._host.held_by(),
            ),
        )
        return readings, applied

    def _finish(self, record_id: str) -> None:
        """What follows a verification, and is safe to repeat at any time: the runtime is told, a
        verified record gives its own hold back, and what no rollback needs any more is let go. A
        record that something came after has no hold, and lets nothing go: a deploy under way has a
        backup that the journal doesn't name yet."""
        record = self._record(record_id)
        verification = record.verification
        assert verification is not None
        if not record.facts.get("runtime_told") and record.runtime_deploy_id:
            try:
                self._host.tell_verification(
                    record.runtime_deploy_id,
                    record_id=record_id,
                    result=verification.result,
                    by=verification.by,
                    at=verification.at,
                )
                self._say(Line.FACTS, record_id, runtime_told=True)
            except DeployHostError as failure:
                self._say(Line.NOTE, record_id, runtime_not_told=str(failure))
        if record.state is RecordState.NOT_MATCHED:
            assert record.last_at is not None
            self._move_overdue(record_id, verification.at + STANDING_BOUND)
            return
        if self.history.holder == record_id:
            self._give_the_box_back(record_id, "verified")
        history = self.history
        good = history.known_good
        if good is None or good.record_id != record_id or history.running() or history.unsettled:
            return
        try:
            self._host.forget_images(self.history.revisions_kept())
            self._host.forget_backups(self.history.backups_needed())
        except DeployHostError as failure:
            self._say(Line.NOTE, record_id, not_let_go=str(failure))

    # The service's own start (§3.6, "After a crash").

    def recover(self) -> None:
        """Read what was under way when the service stopped. It is said, and made safe. Nothing is
        carried on by itself."""
        history = self.history
        running = history.running()
        if running is not None:
            self._interrupted(running)
        if self.history.fence_up:
            try:
                self._shut_again_unless_opened_by_hand()
            except DeployHostError as failure:
                logger.warning("the fence couldn't be read at start: %s", failure)
        history = self.history
        if history.holder and not history.unsettled:
            self._give_the_box_back(history.holder, "its record had ended before the service did")

    def _shut_again_unless_opened_by_hand(self) -> None:
        """A release that died half way may have left the login allowed, so it is shut again (§3.5).

        Somebody who recovered by hand allowed it too, and then the owner released the box, which
        takes a runtime that answers. That deploy isn't shut out of its own database."""
        lease = self._host.held_by()
        held = lease is not None and lease.holder == LeaseHolder.DEPLOY
        if held or self._host.fence_is_up():
            self._host.raise_fence()
            return
        self._say(
            Line.FENCE_LOWERED,
            self.history.unsettled or self.history.holder,
            found="the login was allowed, and no deploy holds the box: it was recovered by hand",
        )
        restore = self._restore_in_service()
        if restore is not None:
            by_hand = "dropped: the database was opened by hand"
            for duty in (RestoreDuty.ROWS, RestoreDuty.WRITERS):
                self._did(restore.record_id, duty, by_hand)
            self._empty_what_a_recovery_by_hand_left()

    def _interrupted(self, running: DeployRecord) -> None:
        record_id = running.record_id
        found: dict[str, Any] = {}
        try:
            self._host.end_processes_of(record_id)
            found["still_running"] = list(self._host.processes_of(record_id))
            found["services"] = {
                n: [s.revision, s.says()] for n, s in self._host.services().items()
            }
            held = self._host.held_by()
            found["box_held_by"] = held.deploy_id if held else None
            if held and held.deploy_id == record_id and self.history.holder != record_id:
                # It stopped between the runtime's answer and the line that says so. A hold that
                # isn't confirmed was never the record's to act under.
                if held.confirmed:
                    how = "found at the service's start"
                    self._say(Line.HOLD_TAKEN, record_id, how=how, confirmed=True)
                else:
                    self._give_the_box_back(record_id, "the runs weren't read again")
        except DeployHostError as failure:
            found["unreadable"] = str(failure)
        self._say(
            Line.STATE,
            record_id,
            state=RecordState.INTERRUPTED.value,
            said="the service stopped while this was under way",
            details=found,
        )
        if running.kind is RecordKind.REHEARSE:
            self._clear(record_id)
        else:
            self._move_overdue(record_id, self._clock())


class _Opening:
    """A request while it is being answered."""

    def __init__(self, caller: Caller, kind: RecordKind, revision: str, key: str) -> None:
        self.caller, self.kind, self.revision, self.key = caller, kind, revision, key
        self.record_id = f"dpl_{uuid.uuid4().hex[:12]}"
        self.opened = False


def _unlike(good: VerifiedRevision, services: Mapping[str, Service]) -> tuple[str, ...]:
    """Each service that isn't what was verified: another image, stopped, or new."""
    return tuple(
        name
        for name in sorted(set(good.images) | set(services))
        if name not in services
        or not services[name].running
        or services[name].image_id != good.images.get(name)
    )


def _verified(v: VerifiedRevision | None) -> dict[str, str] | None:
    return {"revision": v.revision, "record_id": v.record_id} if v else None
