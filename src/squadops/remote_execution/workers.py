"""Workers, the operations queued for them, and each attempt at one (SIP-0117 R3.3, R5.4).

A worker is a process on another machine that connects outward to the runtime API. It
registers a **session**, claims at most one **operation** under a **lease**, renews the lease
while the operation runs, and submits a result. The runtime believes a result only when the
ids it presents are the current ones: its **fence**.

R3.3 calls the unit of work an assignment. That word is SIP-0089's (an agent's assignment),
so here it is the operation and its attempt (R5.4).

Nothing here decides anything. The rules are ``squadops.remote_execution.leasing``'s, and the
storage is an adapter's behind ``squadops.ports.remote_execution.WorkerRegistryPort``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from squadops.remote_execution.models import (
    AssertionOutcome,
    OperationStatus,
    RemoteOperationRequest,
    RemoteOperationResult,
)
from squadops.runtime.models import RuntimeStatus


class OperationState(StrEnum):
    """Where a queued operation is. ``claimed`` is the lease: a worker is busy with it."""

    QUEUED = "queued"
    CLAIMED = "claimed"
    #: It has its result, whichever kind: completed, not executed or interrupted.
    SETTLED = "settled"


class AttemptOutcome(StrEnum):
    """How an attempt ended."""

    #: Its result was accepted.
    ACCEPTED = "accepted"
    #: Its lease ran out, or its worker registered again while holding it.
    EXPIRED = "expired"
    #: Its result arrived after the operation was asked to stop, and is kept as the late result.
    CANCELLED = "cancelled"


class FenceRefusal(StrEnum):
    """Why a fence presented with a heartbeat or a result isn't the current one."""

    UNKNOWN_OPERATION = "unknown_operation"
    #: The operation already has its result, from another attempt.
    ALREADY_SETTLED = "already_settled"
    #: No worker holds the operation: its lease ran out and it waits for a new claim.
    NOT_CLAIMED = "not_claimed"
    STALE_ATTEMPT = "stale_attempt"
    STALE_SESSION = "stale_session"
    STALE_LEASE = "stale_lease"
    #: The ids are the current ones and the lease ran out before this arrived.
    LEASE_EXPIRED = "lease_expired"


#: The fact a worker registers about the place it holds (#3475, SIP-0117 R5.49): the non-script
#: baseline digest of the one place its provider plays on. It travels in ``tool_versions``,
#: though a place is no tool's version, because that map already crosses registration, the
#: session store, the route and ``workers list`` with no schema change, and because a place map
#: is keyed on what it was read with. If a second such fact arrives, sessions get their own field.
PLACE_FACT = "place"


#: A worker applies its window (SIP-0117 R5.62).
WINDOW_APPLIED = "yes"
#: Why a worker doesn't apply the window it carries, as it reads its own declaration (R5.62):
#: the names a play's refusal already gives the same defects (R5.33).
WINDOW_NOT_APPLIED = ("not_dedicated", "window_unreadable", "threshold_too_low")

#: A full commit id. A worker names what it runs from by nothing shorter (R5.62).
_FULL_COMMIT_LENGTH = 40


def is_full_commit(value: str) -> bool:
    return len(value) == _FULL_COMMIT_LENGTH and all(c in "0123456789abcdef" for c in value)


class StatusReason(StrEnum):
    """Why a worker's tool isn't simply ready, said beside the status it reports (SIP-0117
    R5.62). A closed list: the reading an operator and the triage role make of a worker never
    carries what a tool raised."""

    #: The tool didn't answer the worker's probe.
    TOOL_UNREACHABLE = "tool_unreachable"
    #: The tool answered, and it isn't in a state the worker runs an operation in.
    TOOL_NOT_READY = "tool_not_ready"
    #: The worker's last reset of the tool failed. It is tried again at the next claim, which is
    #: answered ``not_executed`` when it fails again.
    TOOL_NOT_RESET = "tool_not_reset"
    #: The clock is outside the window in which the worker's owner lends its machine (R5.64).
    #: The tool isn't asked, and the worker takes no work.
    OUTSIDE_WINDOW = "outside_window"


class StopReason(StrEnum):
    """Why a worker's last heartbeat says it is stopping (SIP-0117 R5.62)."""

    #: It was asked to drain: it finished and submitted the claim it held, if any.
    DRAINED = "drained"
    #: It was told to stop at once. A claim it held is abandoned, and its lease runs out.
    SIGNAL = "signal"


class RevisionRefusal(StrEnum):
    """Why the worker's launcher doesn't run a revision it was given (SIP-0117 R5.64)."""

    #: The commit isn't on the repository's main.
    NOT_ON_MAIN = "not_on_main"
    #: It couldn't be made ready to run. The worker that was running serves on.
    FAILED_TO_PREPARE = "failed_to_prepare"
    #: Its worker didn't come to serve, and the revision before it was put back.
    FAILED_TO_START = "failed_to_start"


#: The step at which each refusal happened, by a closed list. The host's log has the rest: what
#: a build or a worker printed can hold a path or a setting, so it stays on the host.
REFUSAL_STEPS: Mapping[RevisionRefusal, tuple[str, ...]] = {
    RevisionRefusal.NOT_ON_MAIN: (),
    RevisionRefusal.FAILED_TO_PREPARE: (
        "fetch",
        "drain_unknown",
        "source",
        "environment",
        "settings",
    ),
    RevisionRefusal.FAILED_TO_START: ("exited", "not_registered"),
}


@dataclass(frozen=True)
class RefusedRevision:
    """A revision the worker's launcher was given and doesn't run (SIP-0117 R5.64). The launcher
    holds no credential, so the worker it runs says this for it, in its next heartbeat."""

    commit: str
    #: A ``RevisionRefusal``'s value, and one of its ``REFUSAL_STEPS`` or ``None`` where it has
    #: none. Plain words, because a session keeps them as they were said (``WorkerSession``).
    reason: str
    step: str | None
    refused_at: datetime

    def to_document(self) -> dict[str, str | None]:
        return {
            "commit": self.commit,
            "reason": self.reason,
            "step": self.step,
            "refused_at": self.refused_at.isoformat(),
        }


class UnreachableKind(StrEnum):
    """What didn't answer when a call to the runtime failed (SIP-0117 R5.62). A gap names the
    last one, never the error's text."""

    RUNTIME_NO_ANSWER = "runtime_no_answer"
    RUNTIME_SERVER_ERROR = "runtime_server_error"
    IDENTITY_PROVIDER_NO_ANSWER = "identity_provider_no_answer"
    IDENTITY_PROVIDER_SERVER_ERROR = "identity_provider_server_error"


@dataclass(frozen=True)
class WorkerWindow:
    """When a worker's owner lends its machine to the tool, as the worker's settings declare it
    (SIP-0117 R5.33, R5.62). The four settings are as written, unparsed, and ``None`` where
    nothing is written: an operator reads what the owner wrote. ``applied`` is the worker's own
    reading of them: ``WINDOW_APPLIED``, or one of ``WINDOW_NOT_APPLIED``. A window that covers
    a run means nothing on a worker that doesn't apply it."""

    #: ISO 8601 with a UTC offset.
    start: str | None
    end: str | None
    #: Daily hours inside the span, ``HH:MM-HH:MM`` in the start's UTC offset.
    daily: str | None
    #: Seconds without keyboard or mouse input before the tool may take the machine's front.
    idle_threshold_s: str | None
    applied: str


@dataclass(frozen=True)
class ToolHealth:
    """What a worker's probe of its tool found: the status, and why it isn't simply ready."""

    status: RuntimeStatus
    reason: StatusReason | None = None


@dataclass(frozen=True)
class ConnectionGap:
    """A stretch in which a worker's calls to the runtime got no answer, as the worker counted
    it (SIP-0117 R5.62). The first heartbeat that gets through carries it."""

    first_failure_at: datetime
    last_failure_at: datetime
    failures: int
    #: What didn't answer last: an ``UnreachableKind``'s value. A plain word, because a session
    #: keeps it as its worker said it (see ``WorkerSession``).
    last_error: str


@dataclass(frozen=True)
class WorkerReport:
    """What a heartbeat says beside the lease it renews (SIP-0117 R5.62)."""

    status: RuntimeStatus
    reason: StatusReason | None = None
    #: The calls that got no answer since the runtime last answered, or ``None`` when all did.
    gap: ConnectionGap | None = None
    #: Set on a worker's last heartbeat alone.
    stopping: StopReason | None = None
    #: The revision the worker's launcher last refused, until a heartbeat has said it (R5.64).
    refused_revision: RefusedRevision | None = None


@dataclass(frozen=True)
class ServedOperation:
    """One operation of one provider that a worker can run."""

    provider: str
    operation: str


@dataclass(frozen=True)
class WorkerRegistration:
    """What a worker says about itself when it registers (R3.3's first step)."""

    #: The worker's logical identity, the same across its sessions.
    worker_id: str
    platform: str
    tool_versions: Mapping[str, str]
    operations: tuple[ServedOperation, ...]
    #: When its owner lends the machine, or ``None`` for a tool that declares no window (R5.62).
    window: WorkerWindow | None = None
    #: The full commit the worker runs from, as whatever started it states it, or ``None`` when
    #: it was started without one (R5.62).
    revision: str | None = None


@dataclass(frozen=True)
class WorkerSession:
    """One registration of a worker. A worker that registers again ends its earlier session."""

    session_id: str
    worker_id: str
    platform: str
    tool_versions: Mapping[str, str]
    operations: tuple[ServedOperation, ...]
    #: What the worker last reported, in the canonical health vocabulary. Whether it is still
    #: being heard from is ``leasing.health``'s to say.
    runtime_status: RuntimeStatus
    registered_at: datetime
    last_heartbeat_at: datetime
    ended_at: datetime | None = None
    # What the worker said of itself (R5.62). Each word below is kept as it was said and
    # accepted: its closed list is held where a worker's word enters (``leasing.worker_report``
    # and ``leasing.registration_errors``) and by the table, never where a session is read. So
    # a runtime rolled back under a session that a later version wrote shows that version's
    # word, and goes on serving every worker.
    #: As registered: the window, and the commit the worker runs from.
    window: WorkerWindow | None = None
    revision: str | None = None
    #: Why the reported status isn't simply ready, as the last heartbeat said it: a
    #: ``StatusReason``'s value.
    status_reason: str | None = None
    #: The last connection gap a heartbeat carried, and when the runtime received it.
    last_gap: ConnectionGap | None = None
    last_gap_reported_at: datetime | None = None
    #: The worker said it was stopping, why (a ``StopReason``'s value), and when the runtime
    #: received that. A session that goes silent with this set was stopped, and one without it
    #: was lost.
    stopping: str | None = None
    stopping_reported_at: datetime | None = None
    #: The last revision its launcher refused, and when the runtime received that (R5.64).
    refused_revision: RefusedRevision | None = None
    refused_revision_reported_at: datetime | None = None

    def serves(self, provider: str, operation: str) -> bool:
        return ServedOperation(provider, operation) in self.operations

    @property
    def place(self) -> str:
        """The place this worker held when it registered (``PLACE_FACT``), or empty for one that
        named none. The worker's own check at each operation stays the authority (R5.49)."""
        return self.tool_versions.get(PLACE_FACT, "")


@dataclass(frozen=True)
class Fence:
    """The four ids a heartbeat or a result presents (R3.3). All four are the current ones, or
    it is refused."""

    operation_id: str
    attempt: int
    session_id: str
    lease_id: str


#: The origin keys that say whose operation it is (#3236).
ORIGIN_CYCLE = "cycle_id"
ORIGIN_CAMPAIGN = "campaign_id"
#: A reviewer's held-out evaluation (SIP-0113 §10aj, #3535). What it asks and finds is held out:
#: the registry keeps neither once the operation is settled and recorded.
ORIGIN_EVALUATION = "evaluation_id"
#: The keys a cancel may be asked by: a cycle's cancel, a Campaign's abort, an evaluation's end.
OWNER_KEYS = (ORIGIN_CYCLE, ORIGIN_CAMPAIGN, ORIGIN_EVALUATION)


@dataclass(frozen=True)
class OperationOwner:
    """Whose operation it is (#3236): the cycle it verifies for, and the Campaign when the cycle
    is one's and the asker knows it; or a reviewer's evaluation (:meth:`evaluation`, #3535). A
    cycle's cancel and a Campaign's abort ask every operation they own to stop, so no operation is
    asked for without an owner.

    A task's handler knows its cycle and not its Campaign. That is enough: a Campaign's abort
    cancels each cycle it launched by the cycle's own path."""

    cycle_id: str
    campaign_id: str | None = None
    evaluation_id: str | None = None

    def __post_init__(self) -> None:
        if self.evaluation_id is not None:
            if not self.evaluation_id.strip() or self.cycle_id or self.campaign_id is not None:
                raise ValueError(
                    "an evaluation owns an operation by its own id alone: a Campaign it reads is "
                    "on its record, and the Campaign's abort doesn't reach its plays"
                )
            return
        if not self.cycle_id.strip():
            raise ValueError("an operation's owner names its cycle, and this one is empty")
        if self.campaign_id is not None and not self.campaign_id.strip():
            raise ValueError("an operation's owner names its Campaign or leaves it out: empty")

    @classmethod
    def evaluation(cls, evaluation_id: str) -> OperationOwner:
        return cls("", evaluation_id=evaluation_id)

    def as_origin(self) -> dict[str, str]:
        if self.evaluation_id is not None:
            return {ORIGIN_EVALUATION: self.evaluation_id}
        origin = {ORIGIN_CYCLE: self.cycle_id}
        if self.campaign_id is not None:
            origin[ORIGIN_CAMPAIGN] = self.campaign_id
        return origin

    @classmethod
    def from_origin(cls, origin: Mapping[str, str]) -> OperationOwner:
        """The owner ``origin`` names, or ``ValueError`` when it names none, or a cycle and an
        evaluation both."""
        if ORIGIN_EVALUATION in origin:
            return cls(
                origin.get(ORIGIN_CYCLE, ""),
                origin.get(ORIGIN_CAMPAIGN),
                evaluation_id=origin[ORIGIN_EVALUATION],
            )
        if not str(origin.get(ORIGIN_CYCLE, "")).strip():
            raise ValueError(
                f"the origin names no {ORIGIN_CYCLE}, so whose operation it is can't be read"
            )
        return cls(origin[ORIGIN_CYCLE], origin.get(ORIGIN_CAMPAIGN))


class CancelEffect(StrEnum):
    """What an owner's cancel did to one of its operations (#3236)."""

    #: No worker held it, so the cancel gave it its result.
    SETTLED = "settled_by_cancel"
    #: A worker holds it. It is asked to stop, and is told at its next renewal.
    STOP_REQUESTED = "stop_requested"


@dataclass(frozen=True)
class CancelledOperation:
    """One operation an owner's cancel reached, and what the cancel did to it."""

    operation_id: str
    task_id: str
    effect: CancelEffect


@dataclass(frozen=True)
class OwnerCancelled:
    """Why nothing was queued: the operation's owner was cancelled, so nothing new runs for it."""

    reason: str


@dataclass(frozen=True)
class QueuedOperation:
    """One operation, from the request for it to its result."""

    operation_id: str
    request: RemoteOperationRequest
    #: Who asked, for the audit: the cycle, run and task ids.
    origin: Mapping[str, str]
    #: How many times it may be claimed. An expiry on the last one settles it as interrupted.
    max_attempts: int
    state: OperationState
    created_at: datetime
    #: The number of the current attempt, or of the last one. 0 before the first claim.
    attempt: int = 0
    lease_id: str | None = None
    session_id: str | None = None
    lease_expires_at: datetime | None = None
    #: Asked to stop. A queued operation settles at once; a claimed one's worker sees this at
    #: its next heartbeat.
    cancel_requested: bool = False
    result: RemoteOperationResult | None = None
    settled_at: datetime | None = None
    #: A worker's result that arrived after the operation was asked to stop (#3236): kept for
    #: the record, and no evidence. ``result`` then reads ``interrupted``.
    late_result: RemoteOperationResult | None = None

    @property
    def held_out(self) -> bool:
        """Whether it plays a held-out scenario: a reviewer's evaluation owns it (#3535)."""
        return ORIGIN_EVALUATION in self.origin

    @property
    def fence(self) -> Fence | None:
        """The fence of the attempt that holds it, or ``None`` when none does."""
        if self.state is not OperationState.CLAIMED:
            return None
        if self.lease_id is None or self.session_id is None:
            raise ValueError(f"operation {self.operation_id} is claimed and holds no lease")
        return Fence(self.operation_id, self.attempt, self.session_id, self.lease_id)


@dataclass(frozen=True)
class OperationSummary:
    """One operation without its bulk (#3536): the candidate's files and the evidence's content
    are left out, so a cycle's plays are listed without moving either. Read-only, and never what
    a claim or a result is decided against."""

    operation_id: str
    task_id: str
    provider: str
    operation: str
    source_revision: str
    scenario_id: str
    scenario_digest: str
    state: OperationState
    attempt: int
    max_attempts: int
    cancel_requested: bool
    created_at: datetime
    settled_at: datetime | None
    #: The result's status and reason, or ``None`` and ``""`` while there is no result.
    status: OperationStatus | None
    reason: str
    #: Each assertion's outcome, in the result's order.
    outcomes: tuple[AssertionOutcome, ...]

    @classmethod
    def of(cls, operation: QueuedOperation) -> OperationSummary:
        request, result = operation.request, operation.result
        return cls(
            operation_id=operation.operation_id,
            task_id=request.task_id,
            provider=request.provider,
            operation=request.operation,
            source_revision=request.source_revision,
            scenario_id=request.scenario.scenario_id,
            scenario_digest=request.scenario.digest,
            state=operation.state,
            attempt=operation.attempt,
            max_attempts=operation.max_attempts,
            cancel_requested=operation.cancel_requested,
            created_at=operation.created_at,
            settled_at=operation.settled_at,
            status=result.status if result is not None else None,
            reason=result.reason if result is not None else "",
            outcomes=tuple(r.outcome for r in result.records) if result is not None else (),
        )


@dataclass(frozen=True)
class OperationHistory:
    """One operation with every claim of it and every result refused for it (#3536)."""

    operation: QueuedOperation
    attempts: tuple[Attempt, ...]
    refusals: tuple[RecordedRefusal, ...]


@dataclass(frozen=True)
class Attempt:
    """One claim of an operation, kept after it ends: the record a late result is read against."""

    operation_id: str
    attempt: int
    session_id: str
    worker_id: str
    lease_id: str
    claimed_at: datetime
    ended_at: datetime | None = None
    outcome: AttemptOutcome | None = None

    @property
    def fence(self) -> Fence:
        return Fence(self.operation_id, self.attempt, self.session_id, self.lease_id)


@dataclass(frozen=True)
class Claim:
    """What a worker is given when it claims: the request, and the fence it runs under."""

    fence: Fence
    request: RemoteOperationRequest
    lease_expires_at: datetime
    #: The worker's last attempt ended without a result, so whatever it left behind is unknown.
    #: It reconciles and resets before it starts this one (R3.3's expiry row).
    reconcile_first: bool = False


@dataclass(frozen=True)
class LeaseReading:
    """What a heartbeat that presented a fence is told about its lease."""

    #: ``None`` when the lease is held, and why it isn't otherwise. A worker told its lease
    #: isn't held stops, resets and claims again.
    refusal: FenceRefusal | None
    expires_at: datetime | None = None
    cancel_requested: bool = False


@dataclass(frozen=True)
class ResultReading:
    """What submitting a result came to."""

    #: ``None`` when the result was accepted, and why it wasn't otherwise.
    refusal: FenceRefusal | None
    #: The same fence submitted the result it had already had accepted. It is answered as
    #: accepted and nothing is stored again.
    replayed: bool = False


@dataclass(frozen=True)
class RecordedRefusal:
    """A result that was refused, kept: a late completion is evidence about a worker."""

    fence: Fence
    refusal: FenceRefusal
    received_at: datetime


@dataclass(frozen=True)
class HostCheck:
    """One check of a worker's host, as its provider makes it (#3046): what was checked, whether
    it holds, and what was found. Read by ``squadops doctor``."""

    name: str
    passed: bool
    message: str


@dataclass(frozen=True)
class WorkerStatus:
    """What a worker process knows of itself, recorded where its host reads it (#3046): whether its
    tool's last reset held, the session it registered as, and when the runtime last answered.
    The host never asks the runtime: a worker connects outward only."""

    worker_id: str
    runtime_api_url: str
    started_at: datetime
    #: The tool's last reset, at the worker's start or at a claim (#3184): ``None`` until one is
    #: tried, then whether it held.
    tool_ready: bool | None = None
    #: Why the tool isn't ready, or ``""``.
    tool_note: str = ""
    session_id: str | None = None
    registered_at: datetime | None = None
    #: The runtime's last answer to a registration, heartbeat or renewal.
    last_answer_at: datetime | None = None
    #: The last time it couldn't be reached, and why.
    last_unreachable_at: datetime | None = None
    last_unreachable: str = ""

    def to_document(self) -> dict[str, object]:
        def when(moment: datetime | None) -> str | None:
            return moment.isoformat() if moment is not None else None

        return {
            "worker_id": self.worker_id,
            "runtime_api_url": self.runtime_api_url,
            "started_at": when(self.started_at),
            "tool_ready": self.tool_ready,
            "tool_note": self.tool_note,
            "session_id": self.session_id,
            "registered_at": when(self.registered_at),
            "last_answer_at": when(self.last_answer_at),
            "last_unreachable_at": when(self.last_unreachable_at),
            "last_unreachable": self.last_unreachable,
        }


@dataclass(frozen=True)
class Enrolment:
    """What a worker is told when it registers: its session, and the cadence to keep."""

    session_id: str
    #: How often to heartbeat, and how long a lease lasts from a claim or a renewal.
    heartbeat: timedelta
    lease: timedelta


class RuntimeUnreachable(Exception):
    """A call to the runtime got no answer: the network, the identity provider or the runtime
    itself is down. The worker tries again. ``kind`` says which didn't answer, for the gap a
    worker reports once it is heard again (R5.62)."""

    def __init__(self, message: str, *, kind: UnreachableKind) -> None:
        super().__init__(message)
        self.kind = kind


class WorkerRefused(Exception):
    """The runtime answered and will not serve this worker: its credentials, its scope, or a
    request the runtime can't read. Trying again changes nothing, so the worker stops."""


class RuntimeAnswerUnreadable(Exception):
    """The runtime's answer isn't the document its caller reads: a key missing or of the
    wrong kind. The two are different versions, so a worker stops and a requester raises."""


class RequestRefused(Exception):
    """The runtime answered and will not take a requester's call: its credentials, its scope,
    a request the runtime can't read, or a send that is no longer its task's current one.
    Trying again changes nothing. It is never read as an operation that didn't run (R5.6)."""


class UnknownSession(LookupError):
    """No live session has this id: it never registered here, or its worker registered again."""


class UnknownOperation(LookupError):
    """No operation has this id."""


class SendConflict(Exception):
    """A send asked again for its operation with a different request. A send's request is
    built once from its inputs, so two different ones under one dispatch id are a defect, and
    the first stands (R5.6)."""


@dataclass(frozen=True)
class NoWorker:
    """Why no registered worker can run an operation now, in words for a ``not_executed``."""

    reason: str
    #: The workers that serve the operation and aren't being heard from.
    unreachable: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class Enqueued:
    """What a send's request to queue came to (R5.6)."""

    operation: QueuedOperation
    #: The send had already asked, and this is the operation it asked for then.
    repeated: bool
    #: The older sends' operations this one stopped.
    superseded: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class WorkerReading:
    """One live session as an operator reads it (#3047): is it being heard from, what does it
    serve, what is it holding, and which of its worker's results were refused lately."""

    session: WorkerSession
    #: ``leasing.health`` now: ``offline`` once it has gone silent.
    health: RuntimeStatus
    #: The operations it holds under a live lease.
    held: tuple[QueuedOperation, ...]
    #: The worker's latest refused results across its sessions, newest first.
    refusals: tuple[RecordedRefusal, ...]
