"""Remote execution port (SIP-0117 R3.3, R4.4).

``RemoteExecutionPort`` is one operation: run a provider's operation for a request and return
its result. Everything about how the operation reaches the provider (a worker that connects
outward, its claim, lease and fence) is behind this port. The handler of
``qa.run_remote_operation`` is its only caller.

``WorkerRegistryStorePort`` is where the runtime keeps the workers, the operations queued for
them and each attempt (R5.4). The rules over those rows are the domain's.

The worker has two ports of its own (R5.5). ``WorkerApiPort`` is the runtime as the worker
calls it, and ``OperationRunnerPort`` is the tool on the worker's machine.

An implementation returns a ``RemoteOperationResult`` for every request it accepts. When the
operation can't run it says so, as ``not_executed`` with the reason; it doesn't raise for
that, and it never returns a pass for an operation that didn't run. It raises for a defect of
the deploy, which is no reading of the operation at all: a runtime that refuses the caller, or
an answer it can't read (R5.6).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime

from squadops.remote_execution.models import RemoteOperationRequest, RemoteOperationResult
from squadops.remote_execution.workers import (
    Attempt,
    Claim,
    Enrolment,
    Fence,
    LeaseReading,
    OperationOwner,
    OperationSummary,
    QueuedOperation,
    RecordedRefusal,
    ResultReading,
    ServedOperation,
    ToolHealth,
    WorkerRegistration,
    WorkerReport,
    WorkerSession,
    WorkerWindow,
)


class RemoteExecutionPort(ABC):
    @abstractmethod
    async def run_operation(
        self, request: RemoteOperationRequest, owner: OperationOwner
    ) -> RemoteOperationResult:
        """Run ``request``'s operation for ``owner`` and return what the provider reported.

        ``owner`` is whose operation it is (#3236). A cancel of the owner stops the operation,
        and one asked for after the owner was cancelled isn't run: it reads ``not_executed``."""


class WorkerRegistryTransaction(ABC):
    """The rows of the worker registry, inside one exclusive transaction.

    Rows only: every rule about them is ``squadops.remote_execution.leasing``'s, applied by
    ``squadops.remote_execution.registry.WorkerRegistry``. An implementation stores what it is
    given and returns what it stored.
    """

    @abstractmethod
    async def session(self, session_id: str) -> WorkerSession | None:
        """The session with this id, ended or not."""

    @abstractmethod
    async def live_sessions(self) -> list[WorkerSession]:
        """Every session that has not ended, oldest registration first."""

    @abstractmethod
    async def save_session(self, session: WorkerSession) -> None:
        """Insert the session, or replace the one with its id."""

    @abstractmethod
    async def operation(self, operation_id: str) -> QueuedOperation | None: ...

    @abstractmethod
    async def claimed_operations(self) -> list[QueuedOperation]:
        """Every operation a worker holds."""

    @abstractmethod
    async def queued_operations(self, served: Sequence[ServedOperation]) -> list[QueuedOperation]:
        """The queued operations among ``served``, oldest first."""

    @abstractmethod
    async def operation_for_send(self, task_id: str, dispatch_id: str) -> QueuedOperation | None:
        """The operation a task's send asked for, if it asked (SIP-0117 R5.6: one per send)."""

    @abstractmethod
    async def unsettled_operations_of(self, task_id: str) -> list[QueuedOperation]:
        """Every operation asked for by any send of the task that has no result yet, oldest
        first."""

    @abstractmethod
    async def unsettled_operations_owned(self, key: str, value: str) -> list[QueuedOperation]:
        """Every operation with no result yet whose origin's ``key`` reads ``value``, oldest
        first (#3236). ``key`` is one of ``workers.OWNER_KEYS``."""

    @abstractmethod
    async def settled_operations_owned(self, key: str, value: str) -> list[QueuedOperation]:
        """Every operation with its result whose origin's ``key`` reads ``value``, oldest first
        (#3535)."""

    @abstractmethod
    async def operations_owned(
        self, key: str, value: str, *, limit: int, offset: int
    ) -> list[OperationSummary]:
        """A page of every operation whose origin's ``key`` reads ``value``, newest first, each
        without its files or its evidence's content (#3536)."""

    @abstractmethod
    async def owner_cancelled_at(self, key: str, value: str) -> datetime | None:
        """When the owner was cancelled, or ``None`` when it never was (#3236)."""

    @abstractmethod
    async def record_owner_cancelled(self, key: str, value: str, at: datetime) -> None:
        """Record the owner's cancel. The first one is kept: a repeated cancel changes nothing."""

    @abstractmethod
    async def save_operation(self, operation: QueuedOperation) -> None:
        """Insert the operation, or replace the one with its id, all but its request and its origin:
        the request is as large as the candidate's tree, and a renewal writes the operation every few
        seconds."""

    @abstractmethod
    async def replace_request(self, operation: QueuedOperation) -> None:
        """Replace the stored request and origin with ``operation``'s: a held-out play's, once it has
        its result, with its scenario withheld (#3535), and for one stored before an evaluation could
        own it, with the names it was queued under (#3662). Nothing else changes them."""

    @abstractmethod
    async def attempt(self, operation_id: str, attempt: int) -> Attempt | None: ...

    @abstractmethod
    async def attempts_of(self, worker_id: str) -> list[Attempt]:
        """The worker's attempts across its sessions, most recent claim first."""

    @abstractmethod
    async def save_attempt(self, attempt: Attempt) -> None:
        """Insert the attempt, or replace the one with its operation and number."""

    @abstractmethod
    async def record_refusal(self, refusal: RecordedRefusal) -> None:
        """Append a refused result. Never replaced or removed."""

    @abstractmethod
    async def refusals(self, operation_id: str) -> list[RecordedRefusal]:
        """The results refused for this operation, in the order they arrived."""

    @abstractmethod
    async def refusals_of(self, worker_id: str, limit: int) -> list[RecordedRefusal]:
        """The worker's last ``limit`` refused results across its sessions, newest first
        (#3047: what an operator reads first when a worker's result went nowhere)."""


class WorkerRegistryStorePort(ABC):
    """Where the worker registry's rows are kept (SIP-0117 R3.3, R5.4).

    ``exclusive()`` is the one way in: a transaction no other caller's runs beside, whose
    writes all happen or none do. A claim and a late result are decided against the same rows,
    so they are never read in one transaction and written in another.
    """

    @abstractmethod
    def exclusive(self) -> AbstractAsyncContextManager[WorkerRegistryTransaction]:
        """One exclusive transaction. Leaving it by an exception keeps none of its writes."""


class WorkerApiPort(ABC):
    """The runtime's ``/api/v1/workers``, as a worker calls it (SIP-0117 R3.3, R5.5).

    Every call raises ``RuntimeUnreachable`` when it gets no answer, ``WorkerRefused`` when the
    runtime will not serve this worker, and ``RuntimeAnswerUnreadable`` when the answer isn't
    the document expected. None of them is turned into an empty answer.
    """

    @abstractmethod
    async def register(self, registration: WorkerRegistration) -> Enrolment:
        """Register a session for the worker."""

    @abstractmethod
    async def heartbeat(self, session_id: str, report: WorkerReport) -> None:
        """Report the worker's health while it holds no claim, and what it has to say beside
        it (R5.62). Raises ``UnknownSession`` when the runtime has no live session with this
        id."""

    @abstractmethod
    async def renew(self, session_id: str, report: WorkerReport, fence: Fence) -> LeaseReading:
        """Report as ``heartbeat`` does, and renew the lease of the claim the worker holds.
        Raises ``UnknownSession`` as ``heartbeat`` does."""

    @abstractmethod
    async def claim(self, session_id: str) -> Claim | None:
        """Claim the oldest queued operation the session serves, or ``None`` when there is
        none. Raises ``UnknownSession`` as ``heartbeat`` does."""

    @abstractmethod
    async def submit_result(self, fence: Fence, result: RemoteOperationResult) -> ResultReading:
        """Submit the claim's result. A refusal is returned with its reason, never raised."""

    @abstractmethod
    async def close(self) -> None:
        """Release the connection."""


class WorkerMachinePort(ABC):
    """The machine a worker's tool takes over, as the worker's launcher asks about it (SIP-0117
    R5.64). It reads and never changes anything."""

    @abstractmethod
    def lent(self, now: datetime) -> bool:
        """Whether ``now`` is inside the window in which its owner lends it, as the worker's
        settings declare it. ``False`` for a tool with no window, and for a declaration that is
        absent or can't be read."""

    @abstractmethod
    def in_use(self) -> str | None:
        """Why a worker can't be started on it now without taking it from a person, or ``None``
        when it is free. A state that can't be read is never free."""


class OperationRunnerPort(ABC):
    """The tool on a worker's machine, running a provider's operations (SIP-0117 R4.2, R5.5).

    ``run`` returns a result for every request. When the operation can't begin it returns
    ``not_executed`` with the reason. It is stopped by cancelling the call, and whatever it
    raises is reported as ``interrupted``, since it had started.
    """

    @abstractmethod
    def serves(self) -> tuple[ServedOperation, ...]:
        """The operations this tool runs, as the worker registers them."""

    @abstractmethod
    async def tool_versions(self) -> Mapping[str, str]:
        """The tool and what it runs with, by name, as the worker registers them."""

    @abstractmethod
    def window(self) -> WorkerWindow | None:
        """When the worker's owner lends the machine to this tool, as its settings declare it
        and as the tool reads them, or ``None`` for a tool that declares no window (SIP-0117
        R5.62). The worker registers it, so an operator reads when it accepts work."""

    @abstractmethod
    async def health(self) -> ToolHealth:
        """Whether the tool can run an operation now, in the canonical health vocabulary, and
        why not from the closed list (R5.62). Never what the tool raised."""

    @abstractmethod
    async def run(self, request: RemoteOperationRequest) -> RemoteOperationResult:
        """Run ``request``'s operation and return what it came to."""

    @abstractmethod
    def running_with(self) -> Mapping[str, str]:
        """What the run in progress has established, as its result's ``ran_with`` would carry
        it if it returned now (SIP-0117 R5.30, #3236). A copy, holding a fact only once it has
        been read, and nothing before a run begins.

        The worker reads it for a result it builds itself: after it has stopped a run it
        cancelled, or one that raised, and before it resets the tool. So a play stopped part
        way names what it ran on, and never a fact it didn't reach."""

    @abstractmethod
    async def reset(self) -> None:
        """Reconcile and reset: leave the tool as a new operation can start from, whatever an
        earlier one left behind. Raises when it can't, and then nothing is run on it."""
