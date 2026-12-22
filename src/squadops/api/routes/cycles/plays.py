"""``GET /api/v1/projects/{project}/cycles/{cycle}/remote-operations``: a cycle's plays, read (#3536).

A diagnosis of a played product starts from what each play returned: which assertion failed, what
it observed, which script raised, and what the console said. The requester's route serves that to
the agent that waits on it, and only while it waits (``routes/remote_operations.py``). These three
serve it to a reader, afterwards and while a play is in flight:

- the cycle's plays, newest first, each without its bulk;
- one play: its scenario, every claim of it, and its result, with its evidence by name;
- one evidence item's bytes.

They need ``cycles:read``, as the cycle's artifacts do. All three read only.

**Only a cycle the runtime holds, and only its own plays.** The cycle is read first, under its
Project, and an operation another owner asked for is not found. A held-out evaluation belongs to no
cycle, so none is reachable here, by its id or in a list.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from collections import Counter

from fastapi import APIRouter, Depends, Request, Response

from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.paging import Page, page
from squadops.api.runtime.deps import get_cycle_registry, get_worker_registry
from squadops.api.worker_schemas import (
    PlayAttemptDTO,
    PlayEvidenceDTO,
    PlayRefusalDTO,
    PlayResponse,
    PlayResultDTO,
    PlaySummaryResponse,
)
from squadops.auth.models import Scope
from squadops.cycles.models import CycleNotFoundError
from squadops.remote_execution.models import EvidenceItem, RemoteOperationResult
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.wire import ERROR_OPERATION_NOT_FOUND, result_to_wire
from squadops.remote_execution.workers import (
    ORIGIN_CYCLE,
    OperationHistory,
    OperationSummary,
    UnknownOperation,
)

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/cycles/{cycle_id}/remote-operations",
    tags=["remote-operations"],
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)

ERROR_EVIDENCE_NOT_FOUND = "REMOTE_OPERATION_EVIDENCE_NOT_FOUND"
#: An image travels as base64 text (SIP-0117 R5.43), and is served as the image.
_IMAGE = "image/"


def _registry(request: Request) -> WorkerRegistry:
    registry = get_worker_registry(request)
    if registry is None:
        raise http_error(
            503, "WORKER_REGISTRY_UNAVAILABLE", "the worker registry is not configured"
        )
    return registry


async def _require_cycle(request: Request, project_id: str, cycle_id: str) -> None:
    """Refuse a cycle the runtime doesn't hold under this Project. An operation can name any
    owner, and some name one no cycle ever had, so the owner's name alone is no authority."""
    cycle = await get_cycle_registry(request).get_cycle(cycle_id)
    if cycle.project_id != project_id:
        raise CycleNotFoundError(f"Cycle not found: {cycle_id}")


async def _play(
    request: Request, project_id: str, cycle_id: str, operation_id: str
) -> OperationHistory:
    await _require_cycle(request, project_id, cycle_id)
    try:
        history = await _registry(request).history(operation_id)
    except UnknownOperation:
        history = None
    if history is None or history.operation.origin.get(ORIGIN_CYCLE) != cycle_id:
        raise http_error(
            404,
            ERROR_OPERATION_NOT_FOUND,
            "this cycle has no remote operation with this id",
            {"cycle_id": cycle_id, "operation_id": operation_id},
        )
    return history


def _bytes(item: EvidenceItem) -> bytes:
    if item.media_type.startswith(_IMAGE):
        try:
            return base64.b64decode(item.content, validate=True)
        except binascii.Error:
            pass  # A provider's image that isn't base64 is served as it was kept.
    return item.content.encode()


def _evidence(item: EvidenceItem) -> PlayEvidenceDTO:
    content = _bytes(item)
    return PlayEvidenceDTO(
        name=item.name,
        media_type=item.media_type,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )


def _result(result: RemoteOperationResult | None) -> PlayResultDTO | None:
    if result is None:
        return None
    document = result_to_wire(result)
    return PlayResultDTO(
        status=document["status"],
        reason=document["reason"],
        records=document["records"],
        script_errors=document["script_errors"],
        evidence=[_evidence(item) for item in result.evidence],
        provider_version=document["provider_version"],
        ran_with=document["ran_with"],
        tool_unready=document["tool_unready"],
    )


def _summary(play: OperationSummary) -> PlaySummaryResponse:
    return PlaySummaryResponse(
        operation_id=play.operation_id,
        task_id=play.task_id,
        provider=play.provider,
        operation=play.operation,
        source_revision=play.source_revision,
        scenario_id=play.scenario_id,
        scenario_digest=play.scenario_digest,
        state=play.state.value,
        attempt=play.attempt,
        max_attempts=play.max_attempts,
        cancel_requested=play.cancel_requested,
        created_at=play.created_at,
        settled_at=play.settled_at,
        status=play.status.value if play.status is not None else None,
        reason=play.reason,
        outcomes=dict(Counter(outcome.value for outcome in play.outcomes)),
    )


@router.get("")
async def list_plays(
    request: Request, project_id: str, cycle_id: str, page: Page = Depends(page)
) -> list[PlaySummaryResponse]:
    """A page of the cycle's plays, newest first."""
    await _require_cycle(request, project_id, cycle_id)
    plays = await _registry(request).operations_owned(
        ORIGIN_CYCLE, cycle_id, limit=page.limit, offset=page.offset
    )
    return [_summary(play) for play in plays]


@router.get("/{operation_id}")
async def get_play(
    request: Request, project_id: str, cycle_id: str, operation_id: str
) -> PlayResponse:
    """One play: its scenario, every claim of it, and its result."""
    history = await _play(request, project_id, cycle_id, operation_id)
    operation = history.operation
    scenario = operation.request.scenario
    return PlayResponse(
        **_summary(OperationSummary.of(operation)).model_dump(),
        location=operation.request.location,
        named_assertion=scenario.named_assertion,
        scenario=scenario.document,
        attempts=[
            PlayAttemptDTO(
                attempt=a.attempt,
                worker_id=a.worker_id,
                claimed_at=a.claimed_at,
                ended_at=a.ended_at,
                outcome=a.outcome.value if a.outcome is not None else None,
            )
            for a in history.attempts
        ],
        refusals=[
            PlayRefusalDTO(
                attempt=r.fence.attempt, refusal=r.refusal.value, received_at=r.received_at
            )
            for r in history.refusals
        ],
        result=_result(operation.result),
        late_result=_result(operation.late_result),
    )


@router.get("/{operation_id}/evidence/{name}", response_class=Response)
async def get_play_evidence(
    request: Request, project_id: str, cycle_id: str, operation_id: str, name: str
) -> Response:
    """One evidence item's bytes, by the name the play lists. An image is served decoded."""
    history = await _play(request, project_id, cycle_id, operation_id)
    result = history.operation.result
    for item in result.evidence if result is not None else ():
        if item.name == name:
            return Response(content=_bytes(item), media_type=item.media_type)
    raise http_error(
        404,
        ERROR_EVIDENCE_NOT_FOUND,
        "this play kept no evidence item with this name",
        {"operation_id": operation_id, "name": name},
    )
