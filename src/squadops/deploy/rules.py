"""The deploy route's pure decisions (SIP-0119 §3.4, §3.5, §3.7)."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from squadops.deploy.journal import History
from squadops.deploy.models import (
    STANDING_BOUND,
    Authorization,
    Backup,
    Covers,
    DeployRecord,
    RecordKind,
    RecordState,
    VerifiedRevision,
)

#: The states a record stands in until somebody acts on it.
STANDING = frozenset({RecordState.WAITING, RecordState.FAILED, RecordState.NOT_MATCHED})


class MigrationKind(StrEnum):
    """What a migration's first lines say of a rollback over it (§3.7)."""

    COMPATIBLE = "compatible"
    RESTORE = "restore"
    #: A migration from before the declaration. One the target doesn't know can't be shown to be
    #: compatible, so a rollback over it restores.
    UNDECLARED = "undeclared"


#: A migration says which kind it is in its first lines (§3.7), so one further down is prose.
DECLARED_WITHIN_LINES = 10
_DECLARATION = re.compile(r"-- rollback: (compatible|restore)\s*")


def declared_kind(migration: str) -> MigrationKind:
    """What a migration's own first lines say of a rollback over it."""
    for line in migration.splitlines()[:DECLARED_WITHIN_LINES]:
        said = _DECLARATION.fullmatch(line)
        if said:
            return MigrationKind(said.group(1))
    return MigrationKind.UNDECLARED


@dataclass(frozen=True)
class RollbackTarget:
    to: VerifiedRevision
    #: Whether what is left had been verified: the known-good revision, found bad (§3.7).
    left_verified: bool
    #: The backup that undoes what was put over the target, when there is one.
    backup: Backup | None
    leaves: str | None


def rollback_target(history: History, *, known_good_in_service: bool) -> RollbackTarget | None:
    """What a rollback returns to (§3.7). It is always a verified revision, and never goes forward."""
    good = history.known_good
    if good is None:
        return None
    unsettled = history.unsettled_record()
    if unsettled is not None and unsettled.kind is RecordKind.ROLLBACK and unsettled.left_verified:
        # A rollback from a verified revision that didn't end well: the same target again.
        if history.before_known_good is None:
            return None
        return RollbackTarget(history.before_known_good, True, good.backup, good.revision)
    if unsettled is not None:
        # A rollback that didn't end well leaves what it set out to leave.
        leaves = unsettled.leaves if unsettled.kind is RecordKind.ROLLBACK else unsettled.revision
        return RollbackTarget(good, False, unsettled.backup, leaves)
    if not known_good_in_service:
        return RollbackTarget(good, False, None, None)
    if history.before_known_good is None:
        return None
    return RollbackTarget(history.before_known_good, True, good.backup, good.revision)


def covering(
    history: History,
    *,
    revision: str,
    covers: Collection[Covers],
    now: datetime,
    backup: str | None = None,
) -> Authorization | None:
    """The live authorization for exactly this (§3.4), the newest when there are several."""
    left = history.left_at.get(revision)
    found = [
        a
        for a in history.authorizations.values()
        if a.revision == revision
        and a.covers in covers
        and a.live(now)
        and a.backup == backup
        and (a.covers is not Covers.DEPLOY or left is None or a.given_at > left)
    ]
    return max(found, key=lambda a: a.given_at, default=None)


def overdue_at(record: DeployRecord) -> datetime | None:
    """When this record reads overdue, or ``None`` when it stands for nothing (§3.5)."""
    step = record.running_step
    if step is not None:
        return step.overdue_at
    if record.state is RecordState.INTERRUPTED:
        return record.last_at
    if record.state in STANDING and record.kind is not RecordKind.FOUND:
        assert record.last_at is not None
        return record.last_at + STANDING_BOUND
    return None


def to_act_on(history: History) -> DeployRecord | None:
    """The record that waits for somebody: to verify it, to repeat it, or to roll back from it."""
    record = history.unsettled_record()
    return record if record is not None and record.state is not RecordState.RUNNING else None


def migrations_over(
    applied: Collection[str], target_files: Collection[str], target_had: Collection[str]
) -> tuple[str, ...]:
    """The migrations in the database that came after the target was verified."""
    return tuple(sorted(set(applied) - set(target_files) - set(target_had)))


def needs_restore(over: Collection[str], kinds: Mapping[str, MigrationKind]) -> tuple[str, ...]:
    """Those of ``over`` that the target can't run on."""
    return tuple(
        name
        for name in over
        if kinds.get(name, MigrationKind.UNDECLARED) is not MigrationKind.COMPATIBLE
    )


def check_changes(known_good: Mapping[str, str], candidate: Mapping[str, str]) -> dict[str, list]:
    """The loaded-check rows the candidate removed or changed, by id (§3.6). An added row weakens
    nothing, so it is only counted."""
    return {
        "removed": sorted(set(known_good) - set(candidate)),
        "changed": sorted(
            row for row in set(known_good) & set(candidate) if known_good[row] != candidate[row]
        ),
        "added": sorted(set(candidate) - set(known_good)),
    }


def lost_rows(backup: Mapping[str, int], now: Mapping[str, int]) -> dict[str, dict[str, int]]:
    """What a restore loses, by table: each one whose count differs from the backup's."""
    tables = sorted(set(backup) | set(now))
    return {
        table: {"in_the_backup": backup.get(table, 0), "in_service": now.get(table, 0)}
        for table in tables
        if backup.get(table, 0) != now.get(table, 0)
    }
