"""
Agent status write routes (#326).

Moved off the unauthenticated /health lane: /health/* is read-only operational
probes only (CLAUDE.md › API Conventions, #218). Writes live here on the authed
/api/v1 lane, gated by the agents:write scope — held by the `agent` realm role
(agent service accounts) and `admin`.
"""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from squadops.api.errors import http_error, server_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.platform_schemas import AgentStatusUpdatedResponse
from squadops.api.runtime.deps import get_health_checker
from squadops.auth.models import Scope

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])
_STATUS = "/status"
#: Where each agent posts its heartbeat, every 30 s (#326). The runtime's composition root names
#: it to the access log's quiet list from here (#2425).
HEARTBEAT_PATH = router.prefix + _STATUS


class AgentLLMStatus(BaseModel):
    """What an agent's own LLM port binds and lists, in its heartbeat (#3261)."""

    provider: str
    #: Where the port sends its calls, without credentials.
    endpoint: str | None = None
    #: The models the port lists; None when it couldn't list them.
    models: list[str] | None = None
    #: Why it couldn't.
    listing_error: str | None = None


class AgentStatusCreate(BaseModel):
    agent_id: str
    lifecycle_state: str
    current_task_id: str | None = None
    version: str | None = None
    # #1720: the commit the agent's image was built from (None when the build recorded none).
    revision: str | None = None
    # #3235: the remote-execution provider the agent's own port binds (``none`` for no port).
    # None from an agent built before agents reported it.
    remote_execution: str | None = None
    # #3261: what the agent's own LLM port binds and lists. None from an agent built before
    # agents reported it.
    llm: AgentLLMStatus | None = None
    tps: int = 0
    memory_count: int | None = None
    # Deprecated fields (ignored if present)
    agent_name: str | None = None
    status: str | None = None


class AgentStatusUpdate(BaseModel):
    lifecycle_state: str | None = None
    current_task_id: str | None = None
    version: str | None = None
    tps: int | None = None
    memory_count: int | None = None


_VALID_LIFECYCLE_STATES = {"STARTING", "READY", "WORKING", "BLOCKED", "CRASHED", "STOPPING"}


def _get_health_checker(request: Request):

    return get_health_checker(request)


@router.post(_STATUS, dependencies=[Depends(require_scopes(Scope.AGENTS_WRITE))])
async def create_or_update_agent_status(
    request: Request, agent_status: AgentStatusCreate
) -> AgentStatusUpdatedResponse:
    """Create or update agent status (heartbeat endpoint)."""
    hc = _get_health_checker(request)
    agent_id = agent_status.agent_id
    if agent_status.agent_name and not agent_id:
        agent_id = agent_status.agent_name.lower()

    if agent_status.lifecycle_state not in _VALID_LIFECYCLE_STATES:
        raise http_error(
            400,
            "VALIDATION_ERROR",
            f"Invalid lifecycle_state: {agent_status.lifecycle_state}. "
            f"Must be one of {sorted(_VALID_LIFECYCLE_STATES)}",
        )

    try:
        return AgentStatusUpdatedResponse.model_validate(
            await hc.update_agent_status_in_db(
                {
                    "agent_id": agent_id,
                    "lifecycle_state": agent_status.lifecycle_state,
                    "current_task_id": agent_status.current_task_id,
                    "version": agent_status.version,
                    "revision": agent_status.revision,
                    "remote_execution": agent_status.remote_execution,
                    "llm": agent_status.llm.model_dump() if agent_status.llm else None,
                    "tps": agent_status.tps,
                    "memory_count": agent_status.memory_count,
                }
            )
        )
    except Exception as e:
        raise server_error(request, "Failed to update agent status", e, logger) from e


@router.put(_STATUS + "/{agent_id}", dependencies=[Depends(require_scopes(Scope.AGENTS_WRITE))])
async def update_agent_status(
    request: Request, agent_id: str, update: AgentStatusUpdate
) -> AgentStatusUpdatedResponse:
    """Update agent status fields."""
    hc = _get_health_checker(request)

    updates = []
    params: list = []
    idx = 1

    if update.lifecycle_state:
        updates.append(f"lifecycle_state = ${idx}")
        params.append(update.lifecycle_state)
        idx += 1
    if update.current_task_id is not None:
        updates.append(f"current_task_id = ${idx}")
        params.append(update.current_task_id)
        idx += 1
    if update.version:
        updates.append(f"version = ${idx}")
        params.append(update.version)
        idx += 1
    if update.tps is not None:
        updates.append(f"tps = ${idx}")
        params.append(update.tps)
        idx += 1
    if update.memory_count is not None:
        updates.append(f"memory_count = ${idx}")
        params.append(update.memory_count)
        idx += 1

    if not updates:
        raise http_error(400, "VALIDATION_ERROR", "No fields to update")

    now = datetime.utcnow()
    updates.append(f"last_heartbeat = ${idx}")
    params.append(now)
    idx += 1
    updates.append(f"updated_at = ${idx}")
    params.append(now)
    idx += 1

    params.append(agent_id.lower())
    query = f"UPDATE agent_status SET {', '.join(updates)} WHERE agent_id = ${idx}"

    try:
        async with hc.pg_pool.acquire() as conn:
            result = await conn.execute(query, *params)
            if result == "UPDATE 0":
                raise http_error(404, "AGENT_NOT_FOUND", f"Agent status {agent_id} not found")
        return AgentStatusUpdatedResponse(status="updated", agent_id=agent_id)
    except HTTPException:
        raise
    except Exception as e:
        raise server_error(request, "Failed to update agent status", e, logger) from e
