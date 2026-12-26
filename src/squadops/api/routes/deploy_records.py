"""``/api/v1/deploy-records``: a deploy record's verification (SIP-0119 §3.6; #3532).

A deploy record says what a deploy put in service (#1720). Whether what runs is that is read by an
identity other than the deployer's, through the deploy service, which records the answer here.

- **Verifications are appended,** and the newest is the record's. The record is never rewritten.
- **The path names the runtime's own record** (``dep_…``). The body's ``record`` is the deploy
  service's.
- **The scope is ``box:deploy``,** the one the service already holds (§6.2).

``GET /health/deploy`` serves what it read, with the verifier's role and never the name.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request

from squadops.api.deploy_schemas import (
    DeployVerificationRequest,
    DeployVerificationResponse,
    DeployVerificationResultResponse,
)
from squadops.api.errors import http_error
from squadops.api.middleware.auth import require_scopes
from squadops.api.routes.campaigns.campaigns import actor_from
from squadops.api.runtime.deps import get_deploy_registry
from squadops.auth.models import Identity, Scope
from squadops.cycles.deploy_record import DeployVerification, VerificationKeyReusedError

router = APIRouter(prefix="/api/v1/deploy-records", tags=["deploy-records"])


@router.post("/{deploy_id}/verifications", status_code=201)
async def record_deploy_verification(
    request: Request,
    deploy_id: str,
    body: DeployVerificationRequest,
    identity: Identity | None = Depends(require_scopes(Scope.BOX_DEPLOY)),
) -> DeployVerificationResultResponse:
    """Append what a verifier read of a deploy record. The same request again answers the row it
    made the first time."""
    registry = get_deploy_registry(request)
    if await registry.get(deploy_id) is None:
        raise http_error(404, "DEPLOY_RECORD_NOT_FOUND", f"no deploy record {deploy_id}")
    sent_by, _ = actor_from(identity)
    try:
        verification, replayed = await registry.record_verification(
            DeployVerification(
                deploy_id=deploy_id,
                result=body.result,
                verifier=body.verifier,
                verifier_role=body.verifier_role,
                verified_at=body.verified_at,
                record=body.record,
                idempotency_key=body.idempotency_key,
                recorded_by=sent_by,
                recorded_at=datetime.now(UTC),
            )
        )
    except VerificationKeyReusedError as e:
        raise http_error(
            409,
            "IDEMPOTENCY_KEY_CONFLICT",
            f"the idempotency key {body.idempotency_key} was used for another verification",
        ) from e
    return DeployVerificationResultResponse(
        verification=DeployVerificationResponse.of(verification), replayed=replayed
    )
