"""
Squad Profile API routes (SIP-0064 §9.2, SIP-0075 CRUD).
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from squadops.api.cycle_schemas import (
    ActiveProfileSetResponse,
    ProfileCloneRequest,
    ProfileCreateRequest,
    ProfileUpdateRequest,
    SetActiveProfileRequest,
    SquadProfileResponse,
)
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.cycles.mapping import profile_to_response
from squadops.api.runtime.deps import (
    get_agent_instances_file,
    get_llm_port,
    get_squad_profile_port,
)
from squadops.auth.models import Scope
from squadops.cycles.deployed_roster import read_enabled_agent_ids
from squadops.cycles.models import (
    AgentProfileEntry,
    ProfileValidationError,
    SquadProfile,
)
from squadops.cycles.profile_utils import (
    slugify_profile_name,
    validate_agent_entries,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/squad-profiles", tags=["squad-profiles"])


def _validate_agent_request(agents_data: list) -> tuple[AgentProfileEntry, ...]:
    """Validate agent entries and convert to domain objects.

    Raises ProfileValidationError on validation failure.
    validate_agent_entries already checks config_overrides keys internally.
    """
    raw = [
        {
            "agent_id": a.agent_id,
            "role": a.role,
            "model": a.model,
            "enabled": a.enabled,
            "config_overrides": a.config_overrides,
            "serves_roles": list(a.serves_roles),
            "skillsets": list(a.skillsets),
        }
        for a in agents_data
    ]
    errors = validate_agent_entries(raw)
    if errors:
        raise ProfileValidationError("; ".join(errors))

    return tuple(
        AgentProfileEntry(
            agent_id=a.agent_id,
            role=a.role,
            model=a.model,
            enabled=a.enabled,
            config_overrides=a.config_overrides,
            serves_roles=tuple(a.serves_roles),
            skillsets=tuple(a.skillsets),
        )
        for a in agents_data
    )


def _require_deployed(request: Request, agents: tuple[AgentProfileEntry, ...]) -> None:
    """Refuse enabled members outside the deployed-agent roster (SIP-0075 AC-10).

    A disabled member is kept as retired history. Create, update and clone all call this.
    """
    deployed = read_enabled_agent_ids(get_agent_instances_file(request))
    unknown = [a.agent_id for a in agents if a.enabled and a.agent_id not in deployed]
    if unknown:
        raise ProfileValidationError(
            f"not in the deployed-agent roster: {', '.join(repr(i) for i in unknown)}"
        )


async def _check_model_availability(
    request: Request, agents: tuple[AgentProfileEntry, ...]
) -> list[str]:
    """Generate warnings for models not currently pulled in Ollama.

    If Ollama is unreachable, skip model validation entirely and log it.
    Never silently produce zero warnings as if validation passed.
    """
    try:
        llm = get_llm_port(request)
    except RuntimeError:
        logger.debug("LLM port not configured — skipping model availability check")
        return []

    try:
        pulled = await llm.refresh_models()
    except Exception:
        logger.warning("Ollama unreachable — skipping model availability check")
        return []

    warnings = []
    for a in agents:
        if a.model and a.model not in pulled:
            warnings.append(f"Model {a.model!r} (agent {a.agent_id}) is not currently pulled")
    return warnings


@router.get("", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def list_profiles(request: Request) -> list[SquadProfileResponse]:

    port = get_squad_profile_port(request)
    profiles = await port.list_profiles()
    active_id = await port.get_active_profile_id()
    return [profile_to_response(p, is_active=(p.profile_id == active_id)) for p in profiles]


@router.get("/active", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_active_profile(request: Request) -> SquadProfileResponse:

    port = get_squad_profile_port(request)
    profile = await port.get_active_profile()
    return profile_to_response(profile, is_active=True)


@router.post("/active", dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))])
async def set_active_profile(
    request: Request, body: SetActiveProfileRequest
) -> ActiveProfileSetResponse:

    port = get_squad_profile_port(request)
    await port.set_active_profile(body.profile_id)
    return ActiveProfileSetResponse(status="ok", active_profile_id=body.profile_id)


@router.post("", status_code=201, dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))])
async def create_profile(request: Request, body: ProfileCreateRequest) -> SquadProfileResponse:

    agents = _validate_agent_request(body.agents)
    _require_deployed(request, agents)
    profile_id = slugify_profile_name(body.name)

    profile = SquadProfile(
        profile_id=profile_id,
        name=body.name,
        description=body.description,
        version=1,
        agents=agents,
        created_at=datetime.now(UTC),
    )

    port = get_squad_profile_port(request)
    created = await port.create_profile(profile)
    warnings = await _check_model_availability(request, agents)
    return profile_to_response(created, warnings=warnings)


@router.put("/{profile_id}", dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))])
async def update_profile(
    request: Request, profile_id: str, body: ProfileUpdateRequest
) -> SquadProfileResponse:

    agents = None
    if body.agents is not None:
        agents = _validate_agent_request(body.agents)
        _require_deployed(request, agents)

    port = get_squad_profile_port(request)
    updated = await port.update_profile(
        profile_id,
        name=body.name,
        description=body.description,
        agents=agents,
    )
    active_id = await port.get_active_profile_id()
    warnings = []
    if body.agents is not None:
        warnings = await _check_model_availability(request, agents)
    return profile_to_response(
        updated, is_active=(updated.profile_id == active_id), warnings=warnings
    )


@router.post(
    "/{profile_id}/clone",
    status_code=201,
    dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))],
)
async def clone_profile(
    request: Request, profile_id: str, body: ProfileCloneRequest
) -> SquadProfileResponse:

    port = get_squad_profile_port(request)
    source = await port.get_profile(profile_id)
    _require_deployed(request, source.agents)
    new_id = slugify_profile_name(body.name)

    cloned = replace(
        source,
        profile_id=new_id,
        name=body.name,
        version=1,
        created_at=datetime.now(UTC),
    )
    created = await port.create_profile(cloned)
    warnings = await _check_model_availability(request, cloned.agents)
    return profile_to_response(created, warnings=warnings)


@router.delete(
    "/{profile_id}", status_code=204, dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))]
)
async def delete_profile(request: Request, profile_id: str) -> None:

    port = get_squad_profile_port(request)
    await port.delete_profile(profile_id)


@router.post("/{profile_id}/activate", dependencies=[Depends(require_scopes(Scope.CYCLES_WRITE))])
async def activate_profile(request: Request, profile_id: str) -> SquadProfileResponse:

    port = get_squad_profile_port(request)
    profile = await port.activate_profile(profile_id)
    return profile_to_response(profile, is_active=True)


@router.get("/{profile_id}", dependencies=[Depends(require_scopes(Scope.CYCLES_READ))])
async def get_profile(request: Request, profile_id: str) -> SquadProfileResponse:

    port = get_squad_profile_port(request)
    profile = await port.get_profile(profile_id)
    active_id = await port.get_active_profile_id()
    return profile_to_response(profile, is_active=(profile.profile_id == active_id))
