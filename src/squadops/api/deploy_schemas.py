"""``/api/v1/deploy-records``'s bodies: a deploy record's verification (SIP-0119 §3.6; #3532)."""

from __future__ import annotations

from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from squadops.auth.models import ROLE_SCOPES
from squadops.cycles.deploy_record import DeployVerification, VerificationResult


class DeployVerificationRequest(BaseModel):
    """What a verifier read of the deploy, as the deploy service passes it on. ``record`` is the
    service's own record id. ``verified_at`` is when the verifier's reading was made."""

    model_config = ConfigDict(extra="forbid")

    result: VerificationResult
    verifier: str = Field(min_length=1, max_length=200)
    verifier_role: str
    verified_at: AwareDatetime
    record: str = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=1, max_length=200)

    @field_validator("verifier_role")
    @classmethod
    def _a_role_of_the_realm(cls, value: str) -> str:
        """``/health/deploy`` serves this to anyone, so it can be nothing but a role's name."""
        if value not in ROLE_SCOPES:
            raise ValueError("verifier_role must name a role of the realm")
        return value


class DeployVerificationResponse(BaseModel):
    """A verification as it was recorded."""

    deploy_id: str
    result: VerificationResult
    verifier: str
    verifier_role: str
    verified_at: datetime
    record: str
    idempotency_key: str
    recorded_by: str
    recorded_at: datetime

    @classmethod
    def of(cls, v: DeployVerification) -> DeployVerificationResponse:
        return cls(
            deploy_id=v.deploy_id,
            result=v.result,
            verifier=v.verifier,
            verifier_role=v.verifier_role,
            verified_at=v.verified_at,
            record=v.record,
            idempotency_key=v.idempotency_key,
            recorded_by=v.recorded_by,
            recorded_at=v.recorded_at,
        )


class DeployVerificationResultResponse(BaseModel):
    """The verification, and whether the same request had recorded it already."""

    verification: DeployVerificationResponse
    replayed: bool
