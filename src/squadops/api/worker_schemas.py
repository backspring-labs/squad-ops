"""Request and response bodies of ``/api/v1/workers`` and ``/api/v1/remote-operations``
(SIP-0117 R3.3, R5.4, R5.6).

A request and a result travel as the documents ``squadops.remote_execution.wire`` reads and
writes, so the routes, the store, the worker and the requester share one reading of them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    """A body a worker sends: a key this version doesn't know is refused, never dropped."""

    model_config = ConfigDict(extra="forbid")


class ServedOperationDTO(_Strict):
    provider: str
    operation: str


class WorkerWindowDTO(_Strict):
    """When a worker's owner lends its machine (SIP-0117 R5.62): the four settings as written,
    and whether the worker applies them, as it reads its own declaration."""

    #: ISO 8601 with a UTC offset, as written. ``None`` where nothing is written.
    start: str | None
    end: str | None
    #: Daily hours inside the span, ``HH:MM-HH:MM`` in the start's UTC offset.
    daily: str | None
    #: Seconds without input before the tool may take the machine's front.
    idle_threshold_s: str | None
    #: ``yes``, or what is wrong with the declaration: ``not_dedicated``, ``window_unreadable``
    #: or ``threshold_too_low``.
    applied: str


class WorkerRegistrationRequest(_Strict):
    worker_id: str
    platform: str
    tool_versions: dict[str, str]
    operations: list[ServedOperationDTO]
    #: Absent from a tool that declares no window, and from a worker built before R5.62.
    window: WorkerWindowDTO | None = None
    #: The full commit the worker runs from. Absent when whatever started it stated none.
    revision: str | None = None


class WorkerSessionResponse(BaseModel):
    session_id: str
    worker_id: str
    registered_at: datetime
    #: How often to heartbeat and how long a lease lasts, so a worker carries neither number.
    heartbeat_seconds: float
    lease_seconds: float


class FenceDTO(_Strict):
    """The ids of the claim a worker holds. Its session is the one in the path."""

    operation_id: str
    attempt: int
    lease_id: str


class ConnectionGapDTO(_Strict):
    """The calls that got no answer since the runtime last answered this worker (R5.62)."""

    first_failure_at: datetime
    last_failure_at: datetime
    failures: int
    #: What didn't answer last: the runtime or the identity provider, and whether it gave no
    #: answer or a server error. Never the error's text.
    last_error: str


class RefusedRevisionDTO(_Strict):
    """A revision the worker's launcher was given and doesn't run (R5.64)."""

    commit: str
    reason: str
    step: str | None = None
    refused_at: datetime


class HeartbeatRequest(_Strict):
    runtime_status: str
    #: The claim the worker holds, to renew its lease. Absent when it holds none.
    fence: FenceDTO | None = None
    #: Why the status isn't simply ready, from a closed list (R5.62). Absent when it is.
    status_reason: str | None = None
    #: Carried by the first heartbeat that gets through after calls that didn't.
    gap: ConnectionGapDTO | None = None
    #: Why the worker is stopping. Its last heartbeat alone carries it.
    stopping: str | None = None
    #: Carried by the first heartbeat after the worker's launcher refused a revision (R5.64).
    refused_revision: RefusedRevisionDTO | None = None


class LeaseDTO(BaseModel):
    #: Whether the lease is still held. When it isn't, ``refusal`` says why, and the worker
    #: stops, resets and claims again.
    held: bool
    refusal: str | None
    expires_at: datetime | None
    cancel_requested: bool


class HeartbeatResponse(BaseModel):
    #: The reading of the fence the heartbeat presented, or ``None`` when it presented none.
    lease: LeaseDTO | None


class ClaimDTO(BaseModel):
    operation_id: str
    attempt: int
    lease_id: str
    lease_expires_at: datetime
    #: The worker's last attempt ended with no result: reconcile and reset before this one.
    reconcile_first: bool
    request: dict[str, Any]


class ClaimResponse(BaseModel):
    #: The operation claimed, or ``None`` when nothing the worker serves is queued or it
    #: already holds a claim.
    claim: ClaimDTO | None


class ResultRequest(_Strict):
    fence: FenceDTO
    result: dict[str, Any]


class ResultResponse(BaseModel):
    accepted: bool
    #: The same claim had already had this result accepted; nothing was stored again.
    replayed: bool


class RemoteOperationCreate(_Strict):
    """A requester's operation to queue (R5.6)."""

    #: The request, as ``wire.request_to_wire`` writes it.
    request: dict[str, Any]
    #: Who asked, for the audit: the agent it ran in. The task and its send are the request's.
    origin: dict[str, str]
    #: How many times a worker may claim it. The requester's to say.
    max_attempts: int = Field(ge=1)


class RemoteOperationResponse(BaseModel):
    """One operation as it stands, for the requester that waits on it."""

    operation_id: str
    #: ``queued``, ``claimed`` or ``settled``.
    state: str
    attempt: int
    max_attempts: int
    cancel_requested: bool
    created_at: datetime
    settled_at: datetime | None
    #: The result as ``wire.result_to_wire`` writes it, once the operation is settled.
    result: dict[str, Any] | None
    #: A worker's result that arrived after the operation was asked to stop (R5.30): kept for
    #: the record, and no evidence. ``result`` then reads ``interrupted``.
    late_result: dict[str, Any] | None = None
    #: How long a lease lasts. A claimed operation asked to stop is settled within it: by its
    #: worker, or by its lease running out. So a requester carries no such number itself.
    lease_seconds: float


class PlaySummaryResponse(BaseModel):
    """One of a cycle's remote operations, without its bulk (#3536)."""

    operation_id: str
    task_id: str
    provider: str
    operation: str
    #: The revision of the candidate tree it verified.
    source_revision: str
    scenario_id: str
    scenario_digest: str
    #: ``queued``, ``claimed`` or ``settled``.
    state: str
    attempt: int
    max_attempts: int
    cancel_requested: bool
    created_at: datetime
    settled_at: datetime | None
    #: ``completed``, ``not_executed`` or ``interrupted``, once it is settled.
    status: str | None
    #: Why it didn't complete, or ``""``.
    reason: str
    #: How many of its assertions had each outcome, once it is settled.
    outcomes: dict[str, int]


class PlayAttemptDTO(BaseModel):
    """One claim of a play. The session and lease ids are the worker's, and are left out."""

    attempt: int
    worker_id: str
    claimed_at: datetime
    ended_at: datetime | None
    #: ``accepted``, ``expired`` or ``cancelled``, once it has ended.
    outcome: str | None


class PlayRefusalDTO(BaseModel):
    attempt: int
    refusal: str
    received_at: datetime


class PlayEvidenceDTO(BaseModel):
    """One evidence item, by name. Its bytes are the ``/evidence/{name}`` route's."""

    name: str
    media_type: str
    size_bytes: int
    #: Of the bytes the evidence route returns.
    sha256: str


class PlayResultDTO(BaseModel):
    """A result as ``wire.result_to_wire`` writes it, its evidence by name."""

    status: str
    reason: str
    #: Each assertion's id, outcome, and expected and observed value.
    records: list[dict[str, Any]]
    #: The errors its provider read in the tool's log, each in a file of the candidate.
    script_errors: list[dict[str, Any]]
    evidence: list[PlayEvidenceDTO]
    provider_version: str
    ran_with: dict[str, str]
    #: The worker's tool couldn't run it, and nothing about the candidate was learned.
    tool_unready: bool


class PlayResponse(PlaySummaryResponse):
    """One of a cycle's remote operations, whole except for the candidate's files."""

    #: Where it ran: ``agent``, ``sandbox`` or ``worker``.
    location: str
    #: The assertion its criterion names. Every other one is a precondition.
    named_assertion: str
    #: The scenario's declaration, as frozen.
    scenario: str
    attempts: list[PlayAttemptDTO]
    refusals: list[PlayRefusalDTO]
    result: PlayResultDTO | None
    #: What a worker returned after the play was asked to stop: kept, and no evidence.
    late_result: PlayResultDTO | None


class HeldOperationDTO(BaseModel):
    """An operation a session holds (#3047). Its lease id is the worker's to present, and is
    left out."""

    operation_id: str
    provider: str
    operation: str
    attempt: int
    max_attempts: int
    lease_expires_at: datetime | None
    cancel_requested: bool
    #: Who asked: the cycle, run and task ids.
    origin: dict[str, str]
    scenario_id: str


class RefusedResultDTO(BaseModel):
    operation_id: str
    attempt: int
    session_id: str
    refusal: str
    received_at: datetime


class WorkerWindowReading(BaseModel):
    """The window a worker registered (R5.62): its settings as written, and whether the worker
    applies them. A window that covers a run means nothing where ``applied`` isn't ``yes``."""

    start: str | None
    end: str | None
    daily: str | None
    idle_threshold_s: str | None
    applied: str


class ConnectionGapReading(BaseModel):
    """The last stretch in which the worker's calls got no answer, as it counted them (R5.62)."""

    first_failure_at: datetime
    last_failure_at: datetime
    failures: int
    last_error: str
    #: When the runtime received it.
    reported_at: datetime


class StopReading(BaseModel):
    """The worker said it was stopping (R5.62): a silence after this is a stop, not a loss."""

    reason: str
    reported_at: datetime


class RefusedRevisionReading(BaseModel):
    """The last revision the worker's launcher was given and doesn't run (R5.64): why, and at
    which step, each from a closed list. The worker's host has the log."""

    commit: str
    reason: str
    step: str | None
    refused_at: datetime
    #: When the runtime received it.
    reported_at: datetime


class WorkerReadingResponse(BaseModel):
    """One live session as an operator reads it (#3047)."""

    worker_id: str
    session_id: str
    platform: str
    #: ``offline`` once it has gone silent, else what it last reported.
    health: str
    #: What it last reported, whether or not it is still heard from.
    reported_status: str
    #: Why the reported status isn't simply ready, from a closed list, or ``None`` (R5.62).
    status_reason: str | None
    registered_at: datetime
    last_heartbeat_at: datetime
    tool_versions: dict[str, str]
    operations: list[ServedOperationDTO]
    #: When it accepts work that takes its machine, or ``None`` for a tool with no window and
    #: for a worker built before R5.62.
    window: WorkerWindowReading | None
    #: The full commit it runs from, or ``None`` when it stated none.
    revision: str | None
    last_gap: ConnectionGapReading | None
    stopping: StopReading | None
    refused_revision: RefusedRevisionReading | None
    held: list[HeldOperationDTO]
    recent_refusals: list[RefusedResultDTO]
