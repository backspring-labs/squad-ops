"""
Model registry + management API routes (SIP-0074 §5.9, SIP-0075 §2.3).

Registry endpoint: read-only model specs (code-defined, change on redeploy).
Management endpoints: pulled models, pull/delete via Ollama proxy.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, Request, Response

from squadops.api.cycle_schemas import (
    ModelSpecResponse,
    PulledModelResponse,
    PullModelRequest,
    PullStatusResponse,
)
from squadops.api.errors import http_error, server_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.runtime.deps import get_llm_port, get_squad_profile_port
from squadops.api.runtime.pull_tracker import (
    complete_pull_job,
    create_pull_job,
    fail_pull_job,
    get_pull_job,
)
from squadops.auth.models import Scope
from squadops.llm.exceptions import LLMConnectionError, LLMModelNotFoundError
from squadops.llm.model_registry import MODEL_SPECS
from squadops.ports.llm.provider import LLMCapability

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/models", tags=["models"])

_CACHE_HEADERS = {"Cache-Control": "public, max-age=300"}

#: The pulls in progress, kept until each ends: the loop holds a task by a weak reference alone.
_pulling: set[asyncio.Task] = set()


@router.get("", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def list_models(response: Response) -> list[ModelSpecResponse]:
    """Return all model registry entries."""

    response.headers.update(_CACHE_HEADERS)
    return [
        ModelSpecResponse(
            name=spec.name,
            context_window=spec.context_window,
            default_max_completion=spec.default_max_completion,
        )
        for spec in MODEL_SPECS.values()
    ]


def _llm_port_supporting(request: Request, capability: str):
    """Get the LLM port from DI, requiring a declared capability.

    Asks the port what it can do rather than which adapter class it is. The
    former ``isinstance(port, OllamaAdapter)`` check made every one of these
    routes 503 under any other provider — including one that supports the
    operation perfectly well (#313, #559 applied to adapter identity).

    The 503 stays: it is the honest answer for a provider that genuinely cannot
    manage models. What changes is that the reason is a declared capability
    rather than a vendor name.
    """

    try:
        port = get_llm_port(request)
    except RuntimeError:
        raise http_error(503, "LLM_UNAVAILABLE", "LLM port not configured") from None

    if not port.supports(capability):
        raise http_error(
            503,
            "CAPABILITY_UNSUPPORTED",
            f"The configured LLM provider does not support '{capability}'",
        )
    return port


@router.get("/pulled", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def list_pulled_models(request: Request) -> list[PulledModelResponse]:
    """List locally pulled models with active profile cross-reference."""

    port = _llm_port_supporting(request, LLMCapability.MODEL_LISTING)

    try:
        available = await port.list_available_models()
    except Exception as e:
        raise server_error(
            request, "LLM provider unreachable", e, logger, status=503, code="LLM_UNAVAILABLE"
        ) from e

    # Cross-reference against active squad profile
    active_agents: dict[str, list[str]] = {}  # model -> [agent_id, ...]
    try:
        profile_port = get_squad_profile_port(request)
        active_id = await profile_port.get_active_profile_id()
        if active_id:
            profile = await profile_port.get_profile(active_id)
            for agent in profile.agents:
                if agent.model:
                    active_agents.setdefault(agent.model, []).append(agent.agent_id)
    except Exception:
        logger.debug("Could not resolve active profile for model cross-ref")

    results = []
    for model in available:
        name = model.name
        spec = MODEL_SPECS.get(name)
        results.append(
            PulledModelResponse(
                name=name,
                size_bytes=model.size_bytes,
                modified_at=model.modified_at,
                in_active_profile=name in active_agents,
                used_by_active_profile=active_agents.get(name, []),
                registry_spec=(
                    ModelSpecResponse(
                        name=spec.name,
                        context_window=spec.context_window,
                        default_max_completion=spec.default_max_completion,
                    )
                    if spec
                    else None
                ),
            )
        )
    return results


@router.post("/pull", status_code=202, dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))])
async def pull_model(request: Request, body: PullModelRequest) -> PullStatusResponse:
    """Start pulling a model in the background. Returns 202 with pull_id."""

    port = _llm_port_supporting(request, LLMCapability.MODEL_MANAGEMENT)
    job = create_pull_job(body.name)

    async def _do_pull():
        try:
            await port.pull_model(body.name)
            complete_pull_job(job.pull_id)
        except Exception as e:
            fail_pull_job(job.pull_id, str(e))

    task = asyncio.create_task(_do_pull())
    _pulling.add(task)
    task.add_done_callback(_pulling.discard)

    return PullStatusResponse(
        pull_id=job.pull_id,
        model_name=job.model_name,
        status=job.status,
    )


@router.get("/pull/{pull_id}/status", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def pull_status(pull_id: str) -> PullStatusResponse:
    """Poll the status of a model pull job."""

    job = get_pull_job(pull_id)
    if not job:
        raise http_error(404, "PULL_JOB_NOT_FOUND", "Pull job not found or expired")

    return PullStatusResponse(
        pull_id=job.pull_id,
        model_name=job.model_name,
        status=job.status,
        error=job.error,
    )


@router.delete(
    "/{model_name:path}",
    status_code=204,
    dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))],
)
async def delete_model(request: Request, model_name: str) -> None:
    """Delete a locally pulled model."""

    port = _llm_port_supporting(request, LLMCapability.MODEL_MANAGEMENT)

    try:
        await port.delete_model(model_name)
    except LLMModelNotFoundError as e:
        raise http_error(404, "MODEL_NOT_FOUND", f"Model '{model_name}' not found locally") from e
    except LLMConnectionError as e:
        raise server_error(
            request, "LLM provider unreachable", e, logger, status=503, code="LLM_UNAVAILABLE"
        ) from e
