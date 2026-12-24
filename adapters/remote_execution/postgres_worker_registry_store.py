"""The worker registry's rows in Postgres (SIP-0117 R5.4), over the runtime's one pool.

Migration 2300 creates its tables, and 2304 adds what a worker reports to its session (R5.62).
A lease is the operation's own row, so it outlives the runtime that granted it (R3.3: "a
durable token of its own, because a lease outlives a runtime restart").

``exclusive()`` is one database transaction under one advisory lock, so no two callers decide
about the registry's rows at once, on this runtime or another. The registry is small and its
calls are short: a worker claims every few seconds at most.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import asyncpg

from squadops.ports.remote_execution import WorkerRegistryStorePort, WorkerRegistryTransaction
from squadops.remote_execution.models import AssertionOutcome, OperationStatus
from squadops.remote_execution.wire import (
    request_from_wire,
    request_to_wire,
    result_from_wire,
    result_to_wire,
)
from squadops.remote_execution.workers import (
    Attempt,
    AttemptOutcome,
    ConnectionGap,
    Fence,
    FenceRefusal,
    OperationState,
    OperationSummary,
    QueuedOperation,
    RecordedRefusal,
    RefusedRevision,
    ServedOperation,
    WorkerSession,
    WorkerWindow,
)

#: The advisory lock's class, apart from the migrations' single-key lock and SIP-0112's 112.
_LOCK_CLASS = 117

_SESSION_COLUMNS = (
    "session_id, worker_id, platform, tool_versions, operations, runtime_status, "
    "registered_at, last_heartbeat_at, ended_at, declared_window, revision, status_reason, "
    "last_gap, last_gap_reported_at, stopping, stopping_reported_at, refused_revision, "
    "refused_revision_reported_at"
)
#: A session's columns that change after it is registered. What it registered never does.
_SESSION_CHANGES = (
    "runtime_status",
    "last_heartbeat_at",
    "ended_at",
    "status_reason",
    "last_gap",
    "last_gap_reported_at",
    "stopping",
    "stopping_reported_at",
    "refused_revision",
    "refused_revision_reported_at",
)
_WINDOW_KEYS = frozenset({"start", "end", "daily", "idle_threshold_s", "applied"})
_REFUSED_KEYS = frozenset({"commit", "reason", "step", "refused_at"})
_GAP_KEYS = frozenset({"first_failure_at", "last_failure_at", "failures", "last_error"})
_OPERATION_COLUMNS = (
    "operation_id, provider, operation, request, origin, max_attempts, state, created_at, "
    "attempt, lease_id, session_id, lease_expires_at, cancel_requested, result, settled_at, "
    "late_result"
)
#: ``OperationSummary``'s columns (#3536). The request and the result are read by key, so the
#: candidate's files and the evidence's content stay in the database.
_SUMMARY_COLUMNS = (
    "operation_id, task_id, provider, operation, request ->> 'source_revision' AS source_revision, "
    "request #>> '{scenario,scenario_id}' AS scenario_id, "
    "request #>> '{scenario,digest}' AS scenario_digest, state, attempt, max_attempts, "
    "cancel_requested, created_at, settled_at, result ->> 'status' AS status, "
    "result ->> 'reason' AS reason, result -> 'records' AS records"
)
_ATTEMPT_COLUMNS = (
    "operation_id, attempt, session_id, worker_id, lease_id, claimed_at, ended_at, outcome"
)


class PostgresWorkerRegistryStore(WorkerRegistryStorePort):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @asynccontextmanager
    async def exclusive(self) -> AsyncIterator[WorkerRegistryTransaction]:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1, 0)", _LOCK_CLASS)
            yield _PostgresTransaction(conn)


class _PostgresTransaction(WorkerRegistryTransaction):
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def session(self, session_id: str) -> WorkerSession | None:
        row = await self._conn.fetchrow(
            f"SELECT {_SESSION_COLUMNS} FROM remote_worker_sessions WHERE session_id = $1",
            session_id,
        )
        return _session(row) if row else None

    async def live_sessions(self) -> list[WorkerSession]:
        rows = await self._conn.fetch(
            f"SELECT {_SESSION_COLUMNS} FROM remote_worker_sessions "
            "WHERE ended_at IS NULL ORDER BY registered_at, session_id"
        )
        return [_session(row) for row in rows]

    async def save_session(self, session: WorkerSession) -> None:
        await self._conn.execute(
            f"INSERT INTO remote_worker_sessions ({_SESSION_COLUMNS}) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18) "
            "ON CONFLICT (session_id) DO UPDATE SET "
            + ", ".join(f"{column} = EXCLUDED.{column}" for column in _SESSION_CHANGES),
            session.session_id,
            session.worker_id,
            session.platform,
            dict(session.tool_versions),
            [{"provider": s.provider, "operation": s.operation} for s in session.operations],
            session.runtime_status,
            session.registered_at,
            session.last_heartbeat_at,
            session.ended_at,
            _window_document(session.window),
            session.revision,
            session.status_reason,
            _gap_document(session.last_gap),
            session.last_gap_reported_at,
            session.stopping,
            session.stopping_reported_at,
            session.refused_revision.to_document() if session.refused_revision else None,
            session.refused_revision_reported_at,
        )

    async def operation(self, operation_id: str) -> QueuedOperation | None:
        row = await self._conn.fetchrow(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations WHERE operation_id = $1",
            operation_id,
        )
        return _operation(row) if row else None

    async def claimed_operations(self) -> list[QueuedOperation]:
        rows = await self._conn.fetch(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations "
            "WHERE state = $1 ORDER BY created_at, operation_id",
            OperationState.CLAIMED.value,
        )
        return [_operation(row) for row in rows]

    async def queued_operations(self, served: Sequence[ServedOperation]) -> list[QueuedOperation]:
        rows = await self._conn.fetch(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations "
            "WHERE state = $1 AND (provider, operation) IN "
            "(SELECT * FROM unnest($2::text[], $3::text[])) "
            "ORDER BY created_at, operation_id",
            OperationState.QUEUED.value,
            [s.provider for s in served],
            [s.operation for s in served],
        )
        return [_operation(row) for row in rows]

    async def operation_for_send(self, task_id: str, dispatch_id: str) -> QueuedOperation | None:
        row = await self._conn.fetchrow(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations "
            "WHERE task_id = $1 AND dispatch_id = $2",
            task_id,
            dispatch_id,
        )
        return _operation(row) if row else None

    async def unsettled_operations_of(self, task_id: str) -> list[QueuedOperation]:
        rows = await self._conn.fetch(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations "
            "WHERE task_id = $1 AND state <> $2 ORDER BY created_at, operation_id",
            task_id,
            OperationState.SETTLED.value,
        )
        return [_operation(row) for row in rows]

    async def unsettled_operations_owned(self, key: str, value: str) -> list[QueuedOperation]:
        rows = await self._conn.fetch(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations "
            "WHERE origin ->> $1 = $2 AND state <> $3 ORDER BY created_at, operation_id",
            key,
            value,
            OperationState.SETTLED.value,
        )
        return [_operation(row) for row in rows]

    async def settled_operations_owned(self, key: str, value: str) -> list[QueuedOperation]:
        rows = await self._conn.fetch(
            f"SELECT {_OPERATION_COLUMNS} FROM remote_operations "
            "WHERE origin ->> $1 = $2 AND state = $3 ORDER BY created_at, operation_id",
            key,
            value,
            OperationState.SETTLED.value,
        )
        return [_operation(row) for row in rows]

    async def operations_owned(
        self, key: str, value: str, *, limit: int, offset: int
    ) -> list[OperationSummary]:
        rows = await self._conn.fetch(
            f"SELECT {_SUMMARY_COLUMNS} FROM remote_operations WHERE origin ->> $1 = $2 "
            "ORDER BY created_at DESC, operation_id DESC LIMIT $3 OFFSET $4",
            key,
            value,
            limit,
            offset,
        )
        return [_summary(row) for row in rows]

    async def owner_cancelled_at(self, key: str, value: str) -> datetime | None:
        return await self._conn.fetchval(
            "SELECT cancelled_at FROM remote_operation_cancelled_owners "
            "WHERE owner_key = $1 AND owner_value = $2",
            key,
            value,
        )

    async def record_owner_cancelled(self, key: str, value: str, at: datetime) -> None:
        await self._conn.execute(
            "INSERT INTO remote_operation_cancelled_owners (owner_key, owner_value, cancelled_at) "
            "VALUES ($1,$2,$3) ON CONFLICT (owner_key, owner_value) DO NOTHING",
            key,
            value,
            at,
        )

    async def save_operation(self, operation: QueuedOperation) -> None:
        await self._conn.execute(
            f"INSERT INTO remote_operations ({_OPERATION_COLUMNS}) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16) "
            "ON CONFLICT (operation_id) DO UPDATE SET state = EXCLUDED.state, "
            "attempt = EXCLUDED.attempt, lease_id = EXCLUDED.lease_id, "
            "session_id = EXCLUDED.session_id, lease_expires_at = EXCLUDED.lease_expires_at, "
            "cancel_requested = EXCLUDED.cancel_requested, result = EXCLUDED.result, "
            "settled_at = EXCLUDED.settled_at, late_result = EXCLUDED.late_result",
            operation.operation_id,
            operation.request.provider,
            operation.request.operation,
            request_to_wire(operation.request),
            dict(operation.origin),
            operation.max_attempts,
            operation.state.value,
            operation.created_at,
            operation.attempt,
            operation.lease_id,
            operation.session_id,
            operation.lease_expires_at,
            operation.cancel_requested,
            result_to_wire(operation.result) if operation.result is not None else None,
            operation.settled_at,
            result_to_wire(operation.late_result) if operation.late_result is not None else None,
        )

    async def replace_request(self, operation: QueuedOperation) -> None:
        await self._conn.execute(
            "UPDATE remote_operations SET request = $2, origin = $3 WHERE operation_id = $1",
            operation.operation_id,
            request_to_wire(operation.request),
            dict(operation.origin),
        )

    async def attempt(self, operation_id: str, attempt: int) -> Attempt | None:
        row = await self._conn.fetchrow(
            f"SELECT {_ATTEMPT_COLUMNS} FROM remote_operation_attempts "
            "WHERE operation_id = $1 AND attempt = $2",
            operation_id,
            attempt,
        )
        return _attempt(row) if row else None

    async def attempts_of(self, worker_id: str) -> list[Attempt]:
        rows = await self._conn.fetch(
            f"SELECT {_ATTEMPT_COLUMNS} FROM remote_operation_attempts WHERE worker_id = $1 "
            "ORDER BY claimed_at DESC, operation_id DESC, attempt DESC",
            worker_id,
        )
        return [_attempt(row) for row in rows]

    async def save_attempt(self, attempt: Attempt) -> None:
        await self._conn.execute(
            f"INSERT INTO remote_operation_attempts ({_ATTEMPT_COLUMNS}) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8) "
            "ON CONFLICT (operation_id, attempt) DO UPDATE SET ended_at = EXCLUDED.ended_at, "
            "outcome = EXCLUDED.outcome",
            attempt.operation_id,
            attempt.attempt,
            attempt.session_id,
            attempt.worker_id,
            attempt.lease_id,
            attempt.claimed_at,
            attempt.ended_at,
            attempt.outcome.value if attempt.outcome is not None else None,
        )

    async def record_refusal(self, refusal: RecordedRefusal) -> None:
        await self._conn.execute(
            "INSERT INTO remote_operation_refusals "
            "(operation_id, attempt, session_id, lease_id, refusal, received_at) "
            "VALUES ($1,$2,$3,$4,$5,$6)",
            refusal.fence.operation_id,
            refusal.fence.attempt,
            refusal.fence.session_id,
            refusal.fence.lease_id,
            refusal.refusal.value,
            refusal.received_at,
        )

    async def refusals(self, operation_id: str) -> list[RecordedRefusal]:
        rows = await self._conn.fetch(
            "SELECT operation_id, attempt, session_id, lease_id, refusal, received_at "
            "FROM remote_operation_refusals WHERE operation_id = $1 ORDER BY refusal_id",
            operation_id,
        )
        return [_refusal(row) for row in rows]

    async def refusals_of(self, worker_id: str, limit: int) -> list[RecordedRefusal]:
        rows = await self._conn.fetch(
            "SELECT r.operation_id, r.attempt, r.session_id, r.lease_id, r.refusal, "
            "r.received_at FROM remote_operation_refusals r "
            "JOIN remote_worker_sessions s ON s.session_id = r.session_id "
            "WHERE s.worker_id = $1 ORDER BY r.refusal_id DESC LIMIT $2",
            worker_id,
            limit,
        )
        return [_refusal(row) for row in rows]


def _session(row: asyncpg.Record) -> WorkerSession:
    """A session as its row holds it.

    What its worker said of itself is read as stored (R5.62), and through no list of this
    version's: a deploy's way back leaves the database as a later revision migrated it, and
    every call to the registry reads the live sessions. Read through this version's lists, one
    word a later version accepted would stop every registration, claim and reading here. The
    lists are held where a worker's word enters, and by the table's own constraints.
    """
    return WorkerSession(
        session_id=row["session_id"],
        worker_id=row["worker_id"],
        platform=row["platform"],
        tool_versions=dict(row["tool_versions"]),
        operations=tuple(
            ServedOperation(served["provider"], served["operation"]) for served in row["operations"]
        ),
        runtime_status=row["runtime_status"],
        registered_at=row["registered_at"],
        last_heartbeat_at=row["last_heartbeat_at"],
        ended_at=row["ended_at"],
        window=_window(row["declared_window"], row["session_id"]),
        revision=row["revision"],
        status_reason=row["status_reason"],
        last_gap=_gap(row["last_gap"], row["session_id"]),
        last_gap_reported_at=row["last_gap_reported_at"],
        stopping=row["stopping"],
        stopping_reported_at=row["stopping_reported_at"],
        refused_revision=_refused_revision(row["refused_revision"], row["session_id"]),
        refused_revision_reported_at=row["refused_revision_reported_at"],
    )


def _window_document(window: WorkerWindow | None) -> dict[str, Any] | None:
    if window is None:
        return None
    return {
        "start": window.start,
        "end": window.end,
        "daily": window.daily,
        "idle_threshold_s": window.idle_threshold_s,
        "applied": window.applied,
    }


def _stored(document: Any, keys: frozenset[str], what: str, session_id: str) -> Mapping[str, Any]:
    """A stored document that holds every one of ``keys``: what this version reads of it.

    A key beside them is a later version's, and is left unread as a later version's column is.
    A document without one of them was written by no version, and is raised: read with that
    key guessed, it would be shown to an operator as what the worker said.
    """
    if not isinstance(document, Mapping):
        raise ValueError(
            f"session {session_id}: its stored {what} is {document!r}, and an object is read"
        )
    missing = sorted(keys - set(document))
    if missing:
        raise ValueError(
            f"session {session_id}: its stored {what} lacks {', '.join(missing)}: {document!r}"
        )
    return document


def _window(document: Any, session_id: str) -> WorkerWindow | None:
    if document is None:
        return None
    stored = _stored(document, _WINDOW_KEYS, "window", session_id)
    return WorkerWindow(
        start=stored["start"],
        end=stored["end"],
        daily=stored["daily"],
        idle_threshold_s=stored["idle_threshold_s"],
        applied=stored["applied"],
    )


def _gap_document(gap: ConnectionGap | None) -> dict[str, Any] | None:
    if gap is None:
        return None
    return {
        "first_failure_at": gap.first_failure_at.isoformat(),
        "last_failure_at": gap.last_failure_at.isoformat(),
        "failures": gap.failures,
        "last_error": gap.last_error,
    }


def _gap(document: Any, session_id: str) -> ConnectionGap | None:
    if document is None:
        return None
    stored = _stored(document, _GAP_KEYS, "connection gap", session_id)
    return ConnectionGap(
        first_failure_at=datetime.fromisoformat(stored["first_failure_at"]),
        last_failure_at=datetime.fromisoformat(stored["last_failure_at"]),
        failures=stored["failures"],
        last_error=stored["last_error"],
    )


def _refused_revision(document: Any, session_id: str) -> RefusedRevision | None:
    if document is None:
        return None
    stored = _stored(document, _REFUSED_KEYS, "refused revision", session_id)
    return RefusedRevision(
        commit=stored["commit"],
        reason=stored["reason"],
        step=stored["step"],
        refused_at=datetime.fromisoformat(stored["refused_at"]),
    )


def _operation(row: asyncpg.Record) -> QueuedOperation:
    return QueuedOperation(
        operation_id=row["operation_id"],
        request=request_from_wire(row["request"]),
        origin=dict(row["origin"]),
        max_attempts=row["max_attempts"],
        state=OperationState(row["state"]),
        created_at=row["created_at"],
        attempt=row["attempt"],
        lease_id=row["lease_id"],
        session_id=row["session_id"],
        lease_expires_at=row["lease_expires_at"],
        cancel_requested=row["cancel_requested"],
        result=result_from_wire(row["result"]) if row["result"] is not None else None,
        settled_at=row["settled_at"],
        late_result=(
            result_from_wire(row["late_result"]) if row["late_result"] is not None else None
        ),
    )


def _summary(row: asyncpg.Record) -> OperationSummary:
    return OperationSummary(
        operation_id=row["operation_id"],
        task_id=row["task_id"],
        provider=row["provider"],
        operation=row["operation"],
        source_revision=row["source_revision"],
        scenario_id=row["scenario_id"],
        scenario_digest=row["scenario_digest"],
        state=OperationState(row["state"]),
        attempt=row["attempt"],
        max_attempts=row["max_attempts"],
        cancel_requested=row["cancel_requested"],
        created_at=row["created_at"],
        settled_at=row["settled_at"],
        status=OperationStatus(row["status"]) if row["status"] is not None else None,
        reason=row["reason"] or "",
        outcomes=tuple(AssertionOutcome(r["outcome"]) for r in row["records"] or ()),
    )


def _attempt(row: asyncpg.Record) -> Attempt:
    return Attempt(
        operation_id=row["operation_id"],
        attempt=row["attempt"],
        session_id=row["session_id"],
        worker_id=row["worker_id"],
        lease_id=row["lease_id"],
        claimed_at=row["claimed_at"],
        ended_at=row["ended_at"],
        outcome=AttemptOutcome(row["outcome"]) if row["outcome"] is not None else None,
    )


def _refusal(row: asyncpg.Record) -> RecordedRefusal:
    return RecordedRefusal(
        Fence(row["operation_id"], row["attempt"], row["session_id"], row["lease_id"]),
        FenceRefusal(row["refusal"]),
        row["received_at"],
    )
