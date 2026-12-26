"""
Platform health routes — infra probes + agent status.

Replaces the legacy health-check service endpoints with routes
served directly from runtime-api.

Read-only lane: /health/* is unauthenticated (middleware allowlist), so only
GET probes may live here. Agent-status writes are on the authed /api/v1 lane
(routes/agent_status.py, #326).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request

from squadops.api.errors import http_error, server_error
from squadops.api.platform_schemas import (
    ActivityResponse,
    AgentHealthResponse,
    DeployHealthResponse,
    DeployHoldSummary,
    DeployVerificationSummary,
    HostResponse,
    InfraProbeResponse,
    RuntimeStateResponse,
)
from squadops.api.runtime.agent_labels import get_role_label
from squadops.api.runtime.deps import (
    get_box_reader,
    get_campaign_registry,
    get_deploy_registry,
    get_health_checker,
)
from squadops.api.runtime.host_reading import (
    BOARD_TEMPERATURE_CRITICAL_CELSIUS,
    BOARD_TEMPERATURE_WARN_CELSIUS,
    host_verdicts,
)
from squadops.campaigns.box import (
    DISK_FLOOR_BYTES,
    MEMORY_FLOOR_AFTER_LOAD_BYTES,
    MEMORY_FLOOR_BEFORE_LOAD_BYTES,
)
from squadops.cycles.deploy_record import revision_matches_deploy

router = APIRouter(prefix="/health", tags=["platform-health"])
logger = logging.getLogger(__name__)


def _get_health_checker(request: Request):

    return get_health_checker(request)


@router.get("/infra")
async def health_infra(request: Request) -> list[InfraProbeResponse]:
    """Run all infrastructure probes concurrently."""
    hc = _get_health_checker(request)
    results = await asyncio.gather(
        hc.check_rabbitmq(),
        hc.check_postgres(),
        hc.check_redis(),
        hc.check_prefect(),
        hc.check_prometheus(),
        hc.check_grafana(),
        hc.check_otel_collector(),
        hc.check_langfuse(),
        hc.check_keycloak(),
    )
    return [InfraProbeResponse.model_validate(r) for r in results]


@router.get("/host")
async def health_host(request: Request) -> HostResponse:
    """The machine the deploy runs on (#2204): its resources against the box's floors, each
    engine's loaded models, and the box in SIP-0109's terms. Numbers and states only: this lane is
    unauthenticated, so no process name, command line, path or deploy identifier. A source that
    can't be read reports as unknown, never as healthy."""

    host = await _get_health_checker(request).read_host_resources()
    try:
        snap = await get_box_reader(request).snapshot()
    except Exception:  # noqa: BLE001 — an unread box is unknown, never quiet
        snap = None
    loaded = (
        None
        if snap is None
        else [None if r.loaded is None else [m.name for m in r.loaded] for r in snap.readings]
    )
    return HostResponse.model_validate(
        {
            "host": host,
            "floors": {
                "memory_available_before_load_bytes": MEMORY_FLOOR_BEFORE_LOAD_BYTES,
                "memory_available_after_load_bytes": MEMORY_FLOOR_AFTER_LOAD_BYTES,
                "disk_available_bytes": DISK_FLOOR_BYTES,
            },
            "limits": {
                "board_temperature_warn_celsius": BOARD_TEMPERATURE_WARN_CELSIUS,
                "board_temperature_critical_celsius": BOARD_TEMPERATURE_CRITICAL_CELSIUS,
            },
            # #2204b: each reading against its limit, decided here so the console only colours it.
            "verdicts": host_verdicts(
                host,
                loaded,
                memory_floor_before_load=MEMORY_FLOOR_BEFORE_LOAD_BYTES,
                memory_floor_after_load=MEMORY_FLOOR_AFTER_LOAD_BYTES,
                disk_floor=DISK_FLOOR_BYTES,
            ),
            "engines": (
                None
                if snap is None
                else [
                    {
                        "engine": r.engine,
                        "loaded": None if r.loaded is None else [m.name for m in r.loaded],
                    }
                    for r in snap.readings
                ]
            ),
            "box": (
                None
                if snap is None
                else {
                    "quiet": snap.quietness.quiet,
                    "lease": (
                        None
                        if snap.lease is None
                        else {
                            "holder": snap.lease.holder.value,
                            "expires_at": (
                                snap.lease.expires_at.isoformat() if snap.lease.expires_at else None
                            ),
                            "overdue_at": (
                                snap.lease.overdue_at.isoformat() if snap.lease.overdue_at else None
                            ),
                            "overdue": snap.lease.overdue(datetime.now(UTC)),
                        }
                    ),
                }
            ),
        }
    )


@router.get("/deploy")
async def health_deploy(request: Request) -> DeployHealthResponse:
    """The deploy this runtime is part of (SIP-0119 §3.2, #3532): the latest deploy record's id and
    revisions, what its verification read, and the deploy that holds the box.

    This lane is unauthenticated, so it names no identity: a verification gives its role, never who
    made it. A read that fails is a failure and not an empty answer, which would say that nothing
    was recorded and that nothing holds the box."""
    try:
        deploys = get_deploy_registry(request)
        record = await deploys.latest()
        verified = await deploys.latest_verification(record.deploy_id) if record else None
        lease = await get_campaign_registry(request).box_lease()
    except Exception as e:
        raise server_error(request, "Failed to read the deploy", e, logger) from e
    return DeployHealthResponse(
        deploy_id=record.deploy_id if record else None,
        recorded_at=record.recorded_at if record else None,
        revision=record.source_revision if record else None,
        services={s.service: s.revision for s in record.services} if record else None,
        verification=(
            DeployVerificationSummary(
                result=verified.result.value, role=verified.verifier_role, at=verified.verified_at
            )
            if verified
            else DeployVerificationSummary(result="none", role=None, at=None)
        ),
        hold=(
            DeployHoldSummary(
                deploy_id=lease.deploy_id,
                since=lease.acquired_at,
                overdue=lease.overdue(datetime.now(UTC)),
                overdue_at=lease.overdue_at,
            )
            if lease is not None and lease.deploy_id is not None and lease.overdue_at is not None
            else None
        ),
    )


@router.get("/agents")
async def health_agents(request: Request) -> list[AgentHealthResponse]:
    """Get agent health status."""
    hc = _get_health_checker(request)
    return [AgentHealthResponse.model_validate(a) for a in await hc.get_agent_status()]


@router.get("/agents/status/{agent_id}")
async def get_agent_status_by_id(request: Request, agent_id: str) -> AgentHealthResponse:
    """Get a single agent's status."""
    hc = _get_health_checker(request)
    try:
        async with hc.pg_pool.acquire() as conn:
            # LEFT JOIN the SIP-0089 runtime row so the single-agent route carries
            # posture (mode) + the canonical health signal (runtime_status), at
            # parity with GET /health/agents (#230). Health is runtime_status; the
            # legacy network_status field is gone (#305 Part B).
            row = await conn.fetchrow(
                "SELECT s.agent_id, s.lifecycle_state, s.version, s.revision, s.tps, "
                "s.memory_count, s.last_heartbeat, s.current_task_id, "
                "r.mode, r.runtime_status "
                "FROM agent_status s "
                "LEFT JOIN agent_runtime_state r ON r.agent_id = s.agent_id "
                "WHERE s.agent_id = $1",
                agent_id.lower(),
            )
        if not row:
            raise http_error(404, "AGENT_NOT_FOUND", f"Agent status {agent_id} not found")

        lifecycle_state = (
            (row["lifecycle_state"] or "UNKNOWN")
            if hc._heartbeat_is_fresh(row["last_heartbeat"])
            else "UNKNOWN"
        )

        instances = hc._load_instances()
        info = instances.get(row["agent_id"], {})
        role = info.get("role", "unknown")

        deployed = (await hc.deployed_revisions() or {}).get(row["agent_id"])
        return AgentHealthResponse.model_validate(
            {
                "agent_id": row["agent_id"],
                "agent_name": hc._get_display_name(row["agent_id"]),
                "role": role,
                "role_label": get_role_label(role),
                # SIP-0089 posture + canonical health (None when no runtime row) — #231
                "mode": row["mode"],
                "runtime_status": row["runtime_status"],
                "lifecycle_state": lifecycle_state,
                "version": row["version"],
                "revision": row["revision"],
                # #1720: the latest deploy record's revision for this agent's service, and whether
                # the agent still runs it.
                "deployed_revision": deployed,
                "revision_matches_deploy": revision_matches_deploy(row["revision"], deployed),
                "tps": row["tps"],
                "memory_count": row.get("memory_count", 0) or 0,
                "last_seen": (
                    row["last_heartbeat"].isoformat() + "Z" if row["last_heartbeat"] else None
                ),
                "current_task_id": row["current_task_id"],
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        raise server_error(request, "Failed to get agent status", e, logger) from e


@router.get("/agents/{agent_id}/runtime-state")
async def get_agent_runtime_state(request: Request, agent_id: str) -> RuntimeStateResponse:
    """Return the SIP-0089 AgentRuntimeState for an agent.

    Returns 404 if no row exists yet (agent has not heartbeated since the
    runtime-state migration applied).
    """
    hc = _get_health_checker(request)
    try:
        # Normalize case to match the sibling /agents/status/{agent_id} route,
        # which lower-cases agent_id; rows are stored lower-cased.
        state = await hc.get_runtime_state(agent_id.lower())
    except Exception as e:
        raise server_error(request, "Failed to read runtime state", e, logger) from e
    if state is None:
        raise http_error(
            404, "RUNTIME_STATE_NOT_FOUND", f"No runtime state for agent_id={agent_id}"
        )
    return RuntimeStateResponse.model_validate(state)


@router.get("/agents/{agent_id}/activity")
async def get_agent_current_activity(request: Request, agent_id: str) -> ActivityResponse:
    """Return the agent's current (active) RuntimeActivity (SIP-0089 §4.7).

    Returns 404 when the agent has no active activity (idle), or when the
    runtime-api has no RuntimeActivityPort wired.
    """
    hc = _get_health_checker(request)
    try:
        activity = await hc.get_current_activity(agent_id.lower())
    except Exception as e:
        raise server_error(request, "Failed to read activity", e, logger) from e
    if activity is None:
        raise http_error(404, "ACTIVITY_NOT_FOUND", f"No active activity for agent_id={agent_id}")
    return ActivityResponse.model_validate(activity)


# NOTE: POST /health/agents/status and PUT /health/agents/status/{agent_id}
# moved to /api/v1/agents/status (routes/agent_status.py) in #326 — /health is
# the unauthenticated lane and must stay read-only.
