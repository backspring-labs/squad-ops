"""``GET /api/v1/projects/{project}/cycles/{cycle}/tasks``: what a cycle ran, and is running (#3536).

The first question about a cycle that has gone quiet is which task it is on, and since when. The
runtime writes a row as it sends a task and closes it as the reply returns (SIP-0089's runtime
activity). This reads those rows, newest first, so the task running now is at the top.

The rows are the dispatcher's best effort: a task whose row couldn't be written ran all the same.
Why a task failed isn't on them. That is in the run's artifacts and the cycle's assessment.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from squadops.api.cycle_schemas import CycleTaskResponse
from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.paging import Page, page
from squadops.api.routes.cycles.ownership import require_cycle
from squadops.api.runtime.deps import get_activity_port
from squadops.auth.models import Scope

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/cycles/{cycle_id}/tasks",
    tags=["cycles"],
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)


@router.get("")
async def list_tasks(
    request: Request, project_id: str, cycle_id: str, page: Page = Depends(page)
) -> list[CycleTaskResponse]:
    """A page of the cycle's tasks, newest first."""
    await require_cycle(request, project_id, cycle_id)
    activities = get_activity_port(request)
    if activities is None:
        raise http_error(
            503, "TASK_RECORD_UNAVAILABLE", "this runtime keeps no record of its tasks"
        )
    return [
        CycleTaskResponse(
            task_id=a.task_id,
            task_type=a.activity_type,
            agent_id=a.agent_id,
            state=a.state,
            started_at=a.started_at,
            ended_at=a.ended_at,
        )
        for a in await activities.list_cycle_activities(
            cycle_id, limit=page.limit, offset=page.offset
        )
    ]
