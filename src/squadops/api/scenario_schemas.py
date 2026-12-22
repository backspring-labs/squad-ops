"""The held-out scenario suites' HTTP shapes (SIP-0113 §4.1; #2413).

A summary carries a suite's goals and surfaces, never its steps or checks. The full content
(``SuiteContentResponse``) answers only ``scenarios:review``: the reviewing role, and the owner, who
reads what they approve.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from squadops.scenarios.play_sets import PlayApproval, PlaySetRecord


class SuiteDraftRequest(BaseModel):
    """The suite's document, as ``squadops.scenarios.models.parse_suite`` reads it."""

    name: str
    scenarios: list[dict[str, Any]]


class SurfaceDTO(BaseModel):
    kind: str
    path: str
    method: str | None = None


class ScenarioSummaryDTO(BaseModel):
    scenario_id: str
    version: str
    goal: str
    surfaces: list[SurfaceDTO]


class SuiteSummaryResponse(BaseModel):
    digest: str
    name: str
    state: str
    drafted_by: str
    drafted_at: datetime
    approved_by: str | None = None
    approved_at: datetime | None = None
    scenarios: list[ScenarioSummaryDTO]


class SuiteContentResponse(BaseModel):
    """The suite as drafted, held-out steps and checks included: the owner's review."""

    digest: str
    state: str
    content: dict[str, Any]


class ScenarioEvidenceResponse(BaseModel):
    """A failed or blocked page scenario's evidence (SIP-0113 §10p ruling 8): the reviewing
    role's and the owner's (``scenarios:review``), since a screenshot of a filled form shows a
    step's values."""

    scenario_id: str
    step: int
    png_b64: str | None = None
    role: str | None = None
    nodes: list[dict[str, Any]]
    errors: list[str]
    failed_requests: list[str]
    withheld: list[str]
    sha256: str
    size: int


class EvidencePurgeRequest(BaseModel):
    """The cut's purge (§10p ruling 8, cut step 8): every evaluation made before ``before``."""

    before: datetime


class EvidencePurgeResponse(BaseModel):
    before: datetime
    purged: int


class PlaySetRequest(BaseModel):
    """A held-out play set, by digest (SIP-0113 §10ai): never a scenario."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1)
    #: Each scenario's opaque id, and the digest of its canonical text.
    scenarios: dict[str, str]


class PlaySetApprovalRequest(BaseModel):
    """What the owner approves a set for: one Campaign of one exercise."""

    model_config = ConfigDict(extra="forbid")

    campaign_id: str = Field(min_length=1)
    exercise: str = Field(min_length=1, max_length=200)


class PlaySetApprovalResponse(BaseModel):
    campaign_id: str
    exercise: str
    plays_per_increment: int
    repeats: int
    machine_plays: int
    approved_by: str
    approved_at: datetime
    ruled_by: str | None = None
    ruled_at: datetime | None = None
    #: From the approval until the owner has ruled on the exercise.
    protected: bool

    @classmethod
    def of(cls, approval: PlayApproval) -> PlaySetApprovalResponse:
        return cls(
            campaign_id=approval.campaign_id,
            exercise=approval.exercise,
            plays_per_increment=approval.allowance.per_increment,
            repeats=approval.allowance.repeats,
            machine_plays=approval.allowance.machine_plays,
            approved_by=approval.approved_by,
            approved_at=approval.approved_at,
            ruled_by=approval.ruled_by,
            ruled_at=approval.ruled_at,
            protected=approval.protected,
        )


class PlaySetResponse(BaseModel):
    digest: str
    project_id: str
    scenarios: dict[str, str]
    registered_by: str
    registered_at: datetime
    approvals: list[PlaySetApprovalResponse]

    @classmethod
    def of(cls, record: PlaySetRecord, approvals: Sequence[PlayApproval]) -> PlaySetResponse:
        digest = record.play_set.digest
        return cls(
            digest=digest,
            project_id=record.play_set.project_id,
            scenarios=dict(record.play_set.scenarios),
            registered_by=record.registered_by,
            registered_at=record.registered_at,
            approvals=[PlaySetApprovalResponse.of(a) for a in approvals if a.set_digest == digest],
        )
