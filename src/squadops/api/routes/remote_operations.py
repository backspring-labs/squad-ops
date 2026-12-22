"""``/api/v1/remote-operations``: a requester's calls (SIP-0117 R3.3, R5.6).

The handler of ``qa.run_remote_operation`` runs in an agent, and a worker on another machine
runs the operation. These routes are how the one's request reaches the other's queue:

- **create** queues an operation for a worker that serves it. With no such worker being heard
  from, nothing is queued, and the answer says which it is;
- **read** returns the operation as it stands, with its result once it has one;
- **cancel** asks for it to stop. A queued operation settles as ``not_executed`` at once. A
  claimed one is marked: its worker sees that at its next heartbeat and submits
  ``interrupted``.

Every route needs ``operations:request``, which the agent role alone holds. A worker's role
doesn't, so a worker can't queue work for itself, and no person's role does.

A person reads a cycle's plays under the cycle (``routes/cycles/plays.py``, #3536).

**Only the task's current send** (R5.6). A request names its task and the send of it (the
dispatch id the runtime minted, #2932). Every route answers only while that send is the one the
runtime's reply router is waiting on for the task. One client identity serves all of the squad's
agents, so the send is what tells one requester from another. An earlier send's reply would be
dropped as stale, so its operation is read by nobody: its calls are refused, and a newer send's
create stops its operation. A create the send already made returns the operation it made (200),
so a requester that lost the answer, or restarted, reads the one it has.
"""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import APIRouter, Depends, Request, Response

from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.runtime.deps import get_cycle_registry, get_reply_router, get_worker_registry
from squadops.api.worker_schemas import RemoteOperationCreate, RemoteOperationResponse
from squadops.auth.models import Scope
from squadops.cycles.models import CycleNotFoundError
from squadops.execution.reply_router import ReplyRouter
from squadops.remote_execution.models import RemoteOperationRequest
from squadops.remote_execution.registry import WorkerRegistry, cadence
from squadops.remote_execution.wire import (
    ERROR_NO_WORKER,
    ERROR_OPERATION_NOT_FOUND,
    ERROR_OWNER_CANCELLED,
    ERROR_OWNER_MISSING,
    ERROR_OWNER_NOT_YOURS,
    ERROR_OWNER_UNKNOWN,
    ERROR_SEND_NOT_CURRENT,
    request_from_wire,
    result_to_wire,
)
from squadops.remote_execution.workers import (
    ORIGIN_CAMPAIGN,
    NoWorker,
    OperationOwner,
    OwnerCancelled,
    QueuedOperation,
    SendConflict,
    UnknownOperation,
)

router = APIRouter(
    prefix="/api/v1/remote-operations",
    tags=["remote-operations"],
    dependencies=[Depends(require_scopes(Scope.OPERATIONS_REQUEST))],
)

#: The origin key the route writes itself: the identity the request was made under.
ORIGIN_REQUESTED_BY = "requested_by"
#: The send already asked, with a different request.
ERROR_SEND_CONFLICT = "REMOTE_OPERATION_SEND_CONFLICT"


def _registry(request: Request) -> WorkerRegistry:
    registry = get_worker_registry(request)
    if registry is None:
        raise http_error(
            503, "WORKER_REGISTRY_UNAVAILABLE", "the worker registry is not configured"
        )
    return registry


def _reply_router(request: Request) -> ReplyRouter:
    router = get_reply_router(request)
    if router is None:
        raise http_error(
            503, "REPLY_ROUTER_UNAVAILABLE", "the runtime holds no task's current send"
        )
    return router


async def _owned_origin(
    request: Request, asked: Mapping[str, str], owner: OperationOwner
) -> dict[str, str]:
    """``asked`` with whose operation it is as the runtime's own record has it (R5.30).

    A task's handler names its cycle, which is all its context holds. The cycle is read here:
    one the runtime doesn't hold is refused, since no cancel could reach an operation queued
    for it. Its Campaign is written from the cycle's record, over whatever the body said under
    that key, so a Campaign's abort reaches the operation by the Campaign itself and never only
    through the cycle's cancel."""
    try:
        cycle = await get_cycle_registry(request).get_cycle(owner.cycle_id)
    except CycleNotFoundError:
        raise http_error(
            422,
            ERROR_OWNER_UNKNOWN,
            "origin names a cycle the runtime doesn't hold, so no cancel could reach an "
            "operation queued for it; nothing was queued",
            {"cycle_id": owner.cycle_id},
        ) from None
    origin = {key: value for key, value in asked.items() if key != ORIGIN_CAMPAIGN}
    if cycle.campaign_id:
        origin[ORIGIN_CAMPAIGN] = cycle.campaign_id
    return origin


def _require_current(request: Request, operation_request: RemoteOperationRequest) -> None:
    """Refuse a call made under a send that isn't its task's current one."""
    task_id, dispatch_id = operation_request.task_id, operation_request.dispatch_id
    current = _reply_router(request).current_dispatch(task_id)
    if current != dispatch_id:
        raise http_error(
            403,
            ERROR_SEND_NOT_CURRENT,
            "the runtime is not waiting on this send of the task, so nothing is done under it",
            {"task_id": task_id, "dispatch_id": dispatch_id, "waiting": current is not None},
        )


async def _current_operation(request: Request, operation_id: str) -> QueuedOperation:
    """The operation, when it was asked for by its task's current send."""
    try:
        operation = await _registry(request).operation(operation_id)
    except UnknownOperation:
        raise _unknown(operation_id) from None
    if operation.held_out:  # #3535: an agent isn't told that a reviewer's play exists
        raise _unknown(operation_id)
    _require_current(request, operation.request)
    return operation


def _unknown(operation_id: str):
    return http_error(
        404,
        ERROR_OPERATION_NOT_FOUND,
        "no remote operation has this id",
        {"operation_id": operation_id},
    )


def _response(operation: QueuedOperation) -> RemoteOperationResponse:
    _, lease = cadence()
    return RemoteOperationResponse(
        operation_id=operation.operation_id,
        state=operation.state.value,
        attempt=operation.attempt,
        max_attempts=operation.max_attempts,
        cancel_requested=operation.cancel_requested,
        created_at=operation.created_at,
        settled_at=operation.settled_at,
        result=result_to_wire(operation.result) if operation.result is not None else None,
        late_result=(
            result_to_wire(operation.late_result) if operation.late_result is not None else None
        ),
        lease_seconds=lease.total_seconds(),
    )


@router.post("", status_code=201)
async def create(
    request: Request, response: Response, body: RemoteOperationCreate
) -> RemoteOperationResponse:
    """Queue an operation for a worker that serves it: once per send of its task."""
    try:
        operation_request = request_from_wire(body.request)
    except ValueError as e:
        raise http_error(
            422, "OPERATION_REQUEST_INVALID", "the request can't be read", {"defect": str(e)}
        ) from None
    blank = sorted(k for k, v in body.origin.items() if not k.strip() or not v.strip())
    if not body.origin or blank:
        raise http_error(
            422,
            "OPERATION_ORIGIN_INVALID",
            "origin says who asked, for the audit: it is required, and every key and value "
            "of it is text",
            {"blank": blank},
        )
    try:
        owner = OperationOwner.from_origin(body.origin)
    except ValueError as e:
        raise http_error(
            422,
            ERROR_OWNER_MISSING,
            "origin names whose operation it is: a cancel of its cycle has to reach it",
            {"defect": str(e)},
        ) from None
    if owner.evaluation_id is not None:
        # #3535: an evaluation's plays are the runtime's own to ask for, held out from every agent.
        raise http_error(
            403,
            ERROR_OWNER_NOT_YOURS,
            "origin names an evaluation, and only the runtime asks for an evaluation's plays",
        )
    _require_current(request, operation_request)
    origin = await _owned_origin(request, body.origin, owner)
    identity = getattr(request.state, "identity", None)
    if identity is not None:
        # The route's own word on who asked, over whatever the body said under that key.
        origin[ORIGIN_REQUESTED_BY] = identity.user_id
    try:
        queued = await _registry(request).enqueue(
            operation_request, origin, max_attempts=body.max_attempts, only_with_worker=True
        )
    except SendConflict as e:
        raise http_error(
            409,
            ERROR_SEND_CONFLICT,
            "this send already asked for an operation, with a different request",
            {"defect": str(e)},
        ) from None
    if isinstance(queued, NoWorker):
        raise http_error(
            409,
            ERROR_NO_WORKER,
            "no worker can run the operation now; nothing was queued",
            {"reason": queued.reason, "unreachable": list(queued.unreachable)},
        )
    if isinstance(queued, OwnerCancelled):
        raise http_error(
            409,
            ERROR_OWNER_CANCELLED,
            "the operation's owner was cancelled; nothing was queued",
            {"reason": queued.reason},
        )
    if queued.repeated:
        response.status_code = 200
    return _response(queued.operation)


@router.get("/{operation_id}")
async def read(request: Request, operation_id: str) -> RemoteOperationResponse:
    """The operation as it stands. A lease that ran out is ended first, so the answer never
    shows an operation held by a worker that stopped renewing it."""
    return _response(await _current_operation(request, operation_id))


@router.post("/{operation_id}/cancel")
async def cancel(request: Request, operation_id: str) -> RemoteOperationResponse:
    """Ask for the operation to stop, and return it as that left it. Asking again, or asking
    of one that already has its result, changes nothing."""
    await _current_operation(request, operation_id)
    try:
        return _response(await _registry(request).cancel(operation_id))
    except UnknownOperation:
        raise _unknown(operation_id) from None
