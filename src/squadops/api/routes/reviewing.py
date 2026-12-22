"""What every route that serves held-out material shares (SIP-0113 §10ah; #3534, #3535): the
scenario store, and the reviewer's admission."""

from __future__ import annotations

from fastapi import Request

from squadops.api.errors import http_error
from squadops.api.runtime.deps import (
    get_audit_port,
    get_campaign_registry,
    get_cycle_registry,
    get_scenario_store,
)
from squadops.auth.models import AuditEvent, Identity
from squadops.ports.scenarios import ScenarioStorePort
from squadops.scenarios.play_sets import PlaySetRefused
from squadops.scenarios.separation import (
    ReviewRefused,
    refuse_a_campaigns_actor,
    refuse_an_implementing_role,
)


def scenario_store(request: Request) -> ScenarioStorePort:
    store = get_scenario_store(request)
    if store is None:
        raise http_error(503, "SCENARIO_STORE_UNAVAILABLE", "the scenario store is not configured")
    return store


def audit_review(
    request: Request,
    identity: Identity | None,
    resource: tuple[str, str],
    refused: ReviewRefused | PlaySetRefused | None = None,
) -> None:
    """A reviewing act or its refusal, to the security audit: who, what and which rule, and never
    anything held out. Fail-open, as the port's contract says."""
    audit = get_audit_port(request)
    if audit is None:
        return
    try:
        audit.record(
            AuditEvent(
                action="scenarios.review",
                actor_id=identity.user_id if identity is not None else "anonymous",
                actor_type=identity.identity_type if identity is not None else "unknown",
                resource_type=resource[0],
                resource_id=resource[1],
                result="denied" if refused else "success",
                denial_reason=refused.code if refused else None,
                request_id=request.headers.get("X-Request-ID"),
            )
        )
    except Exception:  # noqa: BLE001 — fail-open, as the port's contract says
        pass


async def admit_reviewer(
    request: Request,
    identity: Identity | None,
    resource: tuple[str, str],
    campaign_id: str | None = None,
) -> None:
    """Hold the separation on a reviewing act (§10ah), and audit it either way."""
    try:
        refuse_an_implementing_role(identity)
        if campaign_id is not None:
            await refuse_a_campaigns_actor(
                identity, campaign_id, get_campaign_registry(request), get_cycle_registry(request)
            )
    except ReviewRefused as e:
        audit_review(request, identity, resource, e)
        raise http_error(403, e.code, str(e)) from e
    audit_review(request, identity, resource)
