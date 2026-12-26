"""``GET /api/v1/projects/{project}/cycles/{cycle}/prompts``: what a cycle's tasks were shown (#3536).

Many a diagnosis turns on what a model was given: a file its prompt names and doesn't show, or two
instructions that contradict each other. The runtime keeps the prompt of each task that writes a
proposal, a plan, code, tests or a repair, whole and as it was sent (SIP-0110 §0.11's authoring
envelope). These two serve it to a reader:

- the cycle's prompts, newest first, each without its text;
- one prompt: its messages, and the call's settings.

They need ``cycles:read``, as the cycle's artifacts do.

**What isn't here.** A task's first prompt is the one that is kept, so asking the model again inside
the task adds none. A task that only reads or judges, such as a failure's analysis, has none kept.
The inputs an envelope holds for a replay aren't served: they hold more than the model was shown.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from squadops.api.cycle_schemas import CyclePromptResponse, CyclePromptSummaryResponse
from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.paging import Page, page
from squadops.api.routes.cycles.ownership import require_cycle
from squadops.api.runtime.deps import get_cycle_registry
from squadops.auth.models import Scope
from squadops.memory.authoring_envelope import captured_prompt

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/cycles/{cycle_id}/prompts",
    tags=["cycles"],
    dependencies=[Depends(require_scopes(Scope.CYCLES_READ))],
)


@router.get("")
async def list_prompts(
    request: Request, project_id: str, cycle_id: str, page: Page = Depends(page)
) -> list[CyclePromptSummaryResponse]:
    """A page of the cycle's prompts, newest first, each without its text."""
    await require_cycle(request, project_id, cycle_id)
    prompts = await get_cycle_registry(request).list_cycle_prompts(
        cycle_id, limit=page.limit, offset=page.offset
    )
    return [CyclePromptSummaryResponse.model_validate(p) for p in prompts]


@router.get("/{prompt_id}")
async def get_prompt(
    request: Request, project_id: str, cycle_id: str, prompt_id: str
) -> CyclePromptResponse:
    """One prompt, as the model was sent it."""
    await require_cycle(request, project_id, cycle_id)
    found = await get_cycle_registry(request).get_cycle_prompt(cycle_id, prompt_id)
    if found is None:
        raise http_error(404, "PROMPT_NOT_FOUND", f"no task of cycle {cycle_id} was given it")
    run_id, envelope = found
    summary = CyclePromptSummaryResponse.model_validate(captured_prompt(run_id, envelope))
    return CyclePromptResponse(
        **summary.model_dump(),
        agent_id=envelope["agent_id"],
        messages=envelope["messages"],
        settings=envelope["chat_kwargs"],
        template=envelope["request_template"],
    )
