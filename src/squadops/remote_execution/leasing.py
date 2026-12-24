"""The lease rules for a remote operation, as pure decisions (SIP-0117 R3.3, R5.4).

Each function takes what is stored and the time, and returns what should be stored or why a
request is refused. None reads a clock or a store, so the rules are the same whatever keeps
the rows, and a test states a time and reads an answer.

The rules:

- **One lease per operation, and it is the fence.** A heartbeat or a result presents the
  operation, attempt, session and lease ids. All four are the current ones and the lease has
  not run out, or it is refused with the reason.
- **A lease that runs out ends its attempt.** The operation is queued again for a new attempt,
  with the attempt number advanced at the next claim. On the last attempt it settles as
  ``interrupted``: a worker held it, so it may have started, and that is never a failure or a
  pass.
- **A cancel** settles a queued operation as ``not_executed``, and marks a claimed one for its
  worker to see at its next heartbeat. A marked operation whose lease then runs out settles
  as ``interrupted``, whatever attempts it had left: nobody wants it run again (R5.6).
- **Health is what the worker last reported, while it is being heard from.** A session silent
  past ``SESSION_SILENT_SECONDS`` reads ``offline``, and so does one whose worker said it was
  stopping (R5.62). Busy is the lease, never a health value.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import cast, get_args

from squadops.remote_execution.models import (
    OperationStatus,
    RemoteOperationRequest,
    RemoteOperationResult,
)
from squadops.remote_execution.workers import (
    REFUSAL_STEPS,
    WINDOW_APPLIED,
    WINDOW_NOT_APPLIED,
    ConnectionGap,
    Fence,
    FenceRefusal,
    NoWorker,
    OperationState,
    QueuedOperation,
    RefusedRevision,
    RevisionRefusal,
    StatusReason,
    StopReason,
    UnreachableKind,
    WorkerRegistration,
    WorkerReport,
    WorkerSession,
    WorkerWindow,
    is_full_commit,
)
from squadops.runtime.models import RuntimeStatus

#: How long a lease lasts from a claim or a renewal. A worker is told it when it registers,
#: with the interval to renew at, so it carries neither number itself.
LEASE_SECONDS = 60
HEARTBEAT_SECONDS = 15
#: A session not heard from for this long reads as offline: three missed heartbeats.
SESSION_SILENT_SECONDS = 45

RUNTIME_STATUSES: tuple[str, ...] = get_args(RuntimeStatus)
#: What a registration's ``window.applied`` may read (R5.62).
WINDOW_APPLIED_VALUES: tuple[str, ...] = (WINDOW_APPLIED, *WINDOW_NOT_APPLIED)
#: The longest a window setting may be. Each is a time, daily hours or a number of seconds as
#: its owner wrote it, and the reading that shows them is no place for anything longer.
WINDOW_SETTING_MAX = 64

REASON_CANCELLED_UNCLAIMED = "cancelled before a worker claimed it"
#: A held-out play's stored result, once its evaluation has recorded it (#3535).
REASON_WITHHELD = "held out: the evaluation that owns this play holds what it found"
#: What ended an operation's owner, by the origin key the cancel was asked by (#3236).
_OWNER_ENDED = {
    "cycle_id": "cycle {} was cancelled",
    "campaign_id": "Campaign {} was aborted",
    "evaluation_id": "evaluation {} ended",
}


def runtime_status(value: str) -> RuntimeStatus:
    """``value`` as a health value, or ``ValueError`` when it is outside the vocabulary. Busy
    is one such word: it is the lease, never a health value."""
    if value not in RUNTIME_STATUSES:
        raise ValueError(f"runtime_status {value!r} is none of {', '.join(RUNTIME_STATUSES)}")
    return cast(RuntimeStatus, value)


class ReportInvalid(ValueError):
    """What a heartbeat says beside its status can't be read (R5.62). ``errors`` names every
    defect, as a registration's refusal does."""

    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = tuple(errors)


@dataclass(frozen=True)
class GapSaid:
    """A connection gap as a heartbeat words it, before it is read."""

    first_failure_at: datetime
    last_failure_at: datetime
    failures: int
    last_error: str


def worker_report(
    status: RuntimeStatus,
    *,
    reason: str | None,
    stopping: str | None,
    gap: GapSaid | None,
    refused_revision: RefusedRevision | None = None,
) -> WorkerReport:
    """A heartbeat's report as the registry keeps it, or ``ReportInvalid`` naming every defect
    (R5.62): a reason, a stop or a gap's kind outside its closed list, a gap's time with no
    zone, a gap that ends before it starts, or one with no failure in it, and a refused
    revision that can't be read as one (R5.64). ``status`` is already read
    (:func:`runtime_status`)."""
    errors: list[str] = []
    read_reason = _one_of(StatusReason, "status_reason", reason, errors)
    read_stop = _one_of(StopReason, "stopping", stopping, errors)
    read_gap: ConnectionGap | None = None
    if gap is not None:
        kind = _one_of(UnreachableKind, "gap.last_error", gap.last_error, errors)
        if gap.first_failure_at.tzinfo is None or gap.last_failure_at.tzinfo is None:
            errors.append("gap.first_failure_at and gap.last_failure_at each name a time zone")
        elif gap.last_failure_at < gap.first_failure_at:
            errors.append("gap.last_failure_at is before gap.first_failure_at")
        if gap.failures < 1:
            errors.append(f"gap.failures is {gap.failures}, and a gap has at least one")
        if kind is not None and not errors:
            read_gap = ConnectionGap(
                gap.first_failure_at, gap.last_failure_at, gap.failures, kind.value
            )
    if refused_revision is not None:
        errors += refused_revision_errors(refused_revision)
    if errors:
        raise ReportInvalid(errors)
    return WorkerReport(
        status=status,
        reason=read_reason,
        gap=read_gap,
        stopping=read_stop,
        refused_revision=refused_revision,
    )


def refused_revision_errors(refused: RefusedRevision) -> list[str]:
    """What is wrong with a refused revision as a launcher words it (R5.64), or ``[]``: a commit
    that isn't a full id, a reason outside its closed list, a step that isn't one of that
    reason's, or a time with no zone."""
    errors: list[str] = []
    if not is_full_commit(refused.commit):
        errors.append(
            f"refused_revision.commit {refused.commit!r} isn't a full commit id: 40 lowercase "
            "hexadecimal characters"
        )
    reason = _one_of(RevisionRefusal, "refused_revision.reason", refused.reason, errors)
    if reason is not None:
        steps = REFUSAL_STEPS[reason]
        if refused.step is None and steps:
            errors.append(f"refused_revision.step is missing: {reason.value} is at one of {steps}")
        elif refused.step is not None and refused.step not in steps:
            errors.append(
                f"refused_revision.step {refused.step!r} is none of {reason.value}'s: "
                f"{', '.join(steps) or 'it has none'}"
            )
    if refused.refused_at.tzinfo is None:
        errors.append("refused_revision.refused_at names no time zone")
    return errors


def _one_of[E: StrEnum](
    vocabulary: type[E], name: str, value: str | None, errors: list[str]
) -> E | None:
    """``value`` as a member of the closed list, or ``None`` with the defect added when it is
    outside it. ``None`` is a heartbeat that didn't say."""
    if value is None:
        return None
    try:
        return vocabulary(value)
    except ValueError:
        known = ", ".join(member.value for member in vocabulary)
        errors.append(f"{name} {value!r} is none of {known}")
        return None


def registration_errors(registration: WorkerRegistration) -> list[str]:
    """Everything wrong with a registration, or ``[]``. A worker that names nothing it serves,
    or names one operation twice, is refused: it could never be matched, or would be matched
    ambiguously. So is one whose window or revision can't be read as what it says (R5.62)."""
    errors: list[str] = []
    if not registration.worker_id.strip():
        errors.append("worker_id is empty")
    if not registration.platform.strip():
        errors.append("platform is empty")
    if not registration.operations:
        errors.append("the worker names no operation it serves")
    seen: set[tuple[str, str]] = set()
    for served in registration.operations:
        key = (served.provider, served.operation)
        if not served.provider.strip() or not served.operation.strip():
            errors.append(f"an operation with an empty provider or name: {key!r}")
        elif key in seen:
            errors.append(f"{served.provider}/{served.operation} is named more than once")
        seen.add(key)
    for tool, version in registration.tool_versions.items():
        if not str(tool).strip() or not str(version).strip():
            errors.append(f"a tool version with an empty name or value: {tool!r}: {version!r}")
    return errors + _window_errors(registration.window) + _revision_errors(registration.revision)


def _window_errors(window: WorkerWindow | None) -> list[str]:
    """What is wrong with a registered window (R5.62). Its settings are as their owner wrote
    them, so a time that can't be read is no defect here: ``applied`` says so. A value outside
    ``applied``'s list, and a setting too long to be one, are."""
    if window is None:
        return []
    errors: list[str] = []
    if window.applied not in WINDOW_APPLIED_VALUES:
        errors.append(
            f"window.applied {window.applied!r} is none of {', '.join(WINDOW_APPLIED_VALUES)}"
        )
    settings = {
        "start": window.start,
        "end": window.end,
        "daily": window.daily,
        "idle_threshold_s": window.idle_threshold_s,
    }
    for name, written in settings.items():
        if written is not None and len(written) > WINDOW_SETTING_MAX:
            errors.append(f"window.{name} is {len(written)} characters, over {WINDOW_SETTING_MAX}")
    return errors


def _revision_errors(revision: str | None) -> list[str]:
    if revision is None or is_full_commit(revision):
        return []
    return [
        f"revision {revision!r} isn't a full commit id: 40 lowercase hexadecimal characters, "
        "or none at all"
    ]


def health(session: WorkerSession, now: datetime) -> RuntimeStatus:
    """The session's health now: ``offline`` once it has ended, said it was stopping or gone
    silent, and otherwise what it last reported."""
    if session.ended_at is not None or session.stopping is not None:
        return "offline"
    if now - session.last_heartbeat_at > timedelta(seconds=SESSION_SILENT_SECONDS):
        return "offline"
    return session.runtime_status


def lease_ran_out(operation: QueuedOperation, now: datetime) -> bool:
    """Whether a claimed operation's lease has run out. ``False`` for one nobody holds."""
    if operation.state is not OperationState.CLAIMED:
        return False
    if operation.lease_expires_at is None:
        raise ValueError(f"operation {operation.operation_id} is claimed and has no lease expiry")
    return now > operation.lease_expires_at


def claimable_by(operation: QueuedOperation, session: WorkerSession) -> bool:
    """Whether ``session`` may claim ``operation``: it is queued, nobody asked for it to stop,
    and the session serves it."""
    return (
        operation.state is OperationState.QUEUED
        and not operation.cancel_requested
        and session.serves(operation.request.provider, operation.request.operation)
    )


def claimed(
    operation: QueuedOperation, session: WorkerSession, lease_id: str, now: datetime
) -> QueuedOperation:
    """``operation`` as claimed by ``session``: the next attempt, under a new lease."""
    if not claimable_by(operation, session):
        raise ValueError(
            f"operation {operation.operation_id} can't be claimed by session {session.session_id}"
        )
    return replace(
        operation,
        state=OperationState.CLAIMED,
        attempt=operation.attempt + 1,
        lease_id=lease_id,
        session_id=session.session_id,
        lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
    )


def fence_refusal(
    operation: QueuedOperation | None, fence: Fence, now: datetime
) -> FenceRefusal | None:
    """Why ``fence`` isn't the current one for ``operation``, or ``None`` when it is.

    The order matters to the reason given: an operation that has its result is settled
    whatever the fence says, and an attempt number is read before the session and lease that
    belong to it.
    """
    if operation is None:
        return FenceRefusal.UNKNOWN_OPERATION
    if operation.state is OperationState.SETTLED:
        return FenceRefusal.ALREADY_SETTLED
    if operation.state is OperationState.QUEUED:
        return FenceRefusal.NOT_CLAIMED
    if fence.attempt != operation.attempt:
        return FenceRefusal.STALE_ATTEMPT
    if fence.session_id != operation.session_id:
        return FenceRefusal.STALE_SESSION
    if fence.lease_id != operation.lease_id:
        return FenceRefusal.STALE_LEASE
    if lease_ran_out(operation, now):
        return FenceRefusal.LEASE_EXPIRED
    return None


def renewed(operation: QueuedOperation, now: datetime) -> QueuedOperation:
    """A held lease, extended from ``now``."""
    if operation.state is not OperationState.CLAIMED:
        raise ValueError(f"operation {operation.operation_id} holds no lease to renew")
    return replace(operation, lease_expires_at=now + timedelta(seconds=LEASE_SECONDS))


def settled(
    operation: QueuedOperation, result: RemoteOperationResult, now: datetime
) -> QueuedOperation:
    """``operation`` with its result. The lease is released: a settled operation holds none."""
    if operation.state is OperationState.SETTLED:
        raise ValueError(f"operation {operation.operation_id} already has its result")
    return replace(
        operation,
        state=OperationState.SETTLED,
        lease_id=None,
        session_id=None,
        lease_expires_at=None,
        result=result,
        settled_at=now,
    )


def after_expiry(operation: QueuedOperation, now: datetime) -> QueuedOperation:
    """``operation`` once its current attempt has ended without a result: queued again while
    an attempt is left, and settled as ``interrupted`` on the last. One asked to stop is
    settled too: queued again it could never be claimed (``claimable_by``), and its requester
    would wait on an operation nothing will end."""
    if operation.state is not OperationState.CLAIMED:
        raise ValueError(f"operation {operation.operation_id} has no attempt to end")
    if operation.cancel_requested:
        return settled(
            operation,
            RemoteOperationResult(
                status=OperationStatus.INTERRUPTED,
                reason=(
                    f"cancelled while attempt {operation.attempt} held it, and worker session "
                    f"{operation.session_id} stopped renewing its lease before it answered"
                ),
                dispatch_id=operation.request.dispatch_id,
            ),
            now,
        )
    if operation.attempt < operation.max_attempts:
        return replace(
            operation,
            state=OperationState.QUEUED,
            lease_id=None,
            session_id=None,
            lease_expires_at=None,
        )
    return settled(
        operation,
        RemoteOperationResult(
            status=OperationStatus.INTERRUPTED,
            reason=(
                f"the lease on attempt {operation.attempt} of {operation.max_attempts} ended "
                f"with no result: worker session {operation.session_id} stopped renewing it"
            ),
            dispatch_id=operation.request.dispatch_id,
        ),
        now,
    )


def owner_ended(key: str, value: str) -> str:
    """What ended the owner a cancel was asked by: a cycle's cancel, a Campaign's abort, or
    an evaluation's end (#3535)."""
    if key not in _OWNER_ENDED:
        raise ValueError(f"an owner is cancelled by one of {', '.join(_OWNER_ENDED)}, not {key!r}")
    return _OWNER_ENDED[key].format(value)


def settled_after_cancel(
    operation: QueuedOperation, late: RemoteOperationResult, now: datetime
) -> QueuedOperation:
    """``operation`` when its worker's result arrives after it was asked to stop (#3236).

    The cancel was recorded first, so it wins: the operation reads ``interrupted``, and that is
    what every reader of its result sees. What the worker did run stays on the record as
    ``late_result``, and is no evidence for the owner that stopped it."""
    if not operation.cancel_requested:
        raise ValueError(f"operation {operation.operation_id} was not asked to stop")
    stopped = settled(
        operation,
        RemoteOperationResult(
            status=OperationStatus.INTERRUPTED,
            reason=(
                f"cancelled while attempt {operation.attempt} held it. Its worker's result "
                f"({late.status.value}) arrived after the cancel: it is kept as the late "
                "result, and is no evidence"
            ),
            dispatch_id=operation.request.dispatch_id,
        ),
        now,
    )
    return replace(stopped, late_result=late)


def superseded_reason(dispatch_id: str) -> str:
    """Why an older send's operation was stopped: its task was sent again (SIP-0117 R5.6)."""
    return f"superseded: its task was sent again, as dispatch {dispatch_id}"


def cancelled(operation: QueuedOperation, now: datetime, *, reason: str) -> QueuedOperation:
    """``operation`` after a cancel. Claimed: marked, for its worker to stop and submit
    ``interrupted``. Queued and never claimed: settled as ``not_executed`` with ``reason``,
    since no worker began it. Queued again after an attempt whose lease ran out: settled as
    ``interrupted``, since that attempt began and whether it ran is unknown. Settled:
    unchanged, since its result stands."""
    if operation.state is OperationState.SETTLED:
        return operation
    if operation.state is OperationState.CLAIMED:
        return replace(operation, cancel_requested=True)
    if operation.attempt == 0:
        status = OperationStatus.NOT_EXECUTED
    else:
        status = OperationStatus.INTERRUPTED
        reason = (
            f"{reason}; attempt {operation.attempt} had begun and its lease ran out with no "
            "result, so whether it ran is unknown"
        )
    return settled(
        replace(operation, cancel_requested=True),
        RemoteOperationResult(
            status=status, reason=reason, dispatch_id=operation.request.dispatch_id
        ),
        now,
    )


def scenario_withheld(request: RemoteOperationRequest) -> RemoteOperationRequest:
    """``request`` with its scenario replaced by its digest (SIP-0113 §10aj, #3535): what the
    registry keeps of a held-out play it has a result for. A scenario's id is opaque, and an
    assertion's need not be, so those go too."""
    scenario = request.scenario
    return replace(
        request,
        scenario=replace(
            scenario, assertions=(), named_assertion=scenario.digest, document=scenario.digest
        ),
    )


def result_withheld(result: RemoteOperationResult) -> RemoteOperationResult:
    """``result`` as whether it ran, and what it ran with. Each assertion's record, the evidence,
    the script errors and the reason can all quote the scenario or what it found."""
    return replace(result, reason=REASON_WITHHELD, records=(), evidence=(), script_errors=())


def no_worker_for(
    provider: str,
    operation: str,
    sessions: Iterable[WorkerSession],
    now: datetime,
    *,
    place: str = "",
) -> NoWorker | None:
    """Why no registered worker can run ``provider``'s ``operation`` now, or ``None`` when one
    can. The words go into a ``not_executed`` result, so they say which it is: nobody serves
    the operation, none that does holds the ``place`` asked for (#3475), or the workers that do
    aren't being heard from, with each one that said it was stopping named as that (R5.62).
    With no ``place``, any worker that serves the operation counts. With one, only a worker
    that registered that place: one that named none is never assumed to hold it."""
    serving = [s for s in sessions if s.ended_at is None and s.serves(provider, operation)]
    if not serving:
        return NoWorker(f"no registered worker serves {provider}/{operation}")
    if place:
        holding = [s for s in serving if s.place == place]
        if not holding:
            held = ", ".join(
                f"{s.worker_id} holds " + (f"place {s.place[:16]}…" if s.place else "no place")
                for s in sorted(serving, key=lambda s: s.worker_id)
            )
            return NoWorker(
                f"no registered worker that serves {provider}/{operation} holds place "
                f"{place[:16]}…: {held}"
            )
        serving = holding
    if any(health(s, now) != "offline" for s in serving):
        return None
    unreachable = tuple(sorted({s.worker_id for s in serving}))
    last_heard = max(s.last_heartbeat_at for s in serving)
    # R5.62: a worker that said it was stopping is named as that, so the result reads as a
    # stop and never as a connection lost.
    stopped = "".join(
        f"; {s.worker_id} said it was stopping: {s.stopping}"
        for s in sorted(serving, key=lambda s: s.worker_id)
        if s.stopping is not None
    )
    # R5.64: a worker still heard from that reported itself offline says why, so work refused
    # outside a window reads as that and never as a worker that went away.
    said = "".join(
        f"; {s.worker_id} reported {s.status_reason}"
        for s in sorted(serving, key=lambda s: s.worker_id)
        if s.status_reason is not None and s.stopping is None
    )
    return NoWorker(
        f"{', '.join(unreachable)} serves {provider}/{operation} and is offline "
        f"(last heard from at {last_heard.isoformat(timespec='seconds')}{stopped}{said})",
        unreachable=unreachable,
    )
