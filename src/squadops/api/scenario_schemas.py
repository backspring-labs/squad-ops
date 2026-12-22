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

from squadops.scenarios.held_out import EvaluationKind, PlayEvaluation, counted, verdict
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


class PlayEvaluationRequest(BaseModel):
    """A held-out evaluation, as a reviewer asks for it (SIP-0113 §10ak). An accepted increment is
    named by its Campaign, and its commit is never sent. What a play counts as isn't either."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1)
    set_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    #: Each scenario of the set, whole.
    scenarios: list[dict[str, Any]] = Field(min_length=1, max_length=64)
    commit: str | None = None
    campaign_id: str | None = None
    increment_id: str | None = None
    retry_of: str | None = None
    reason: str = Field(default="", max_length=500)


class HeldOutScenarioDTO(BaseModel):
    """One scenario of an evaluation: an opaque id and how it stands, with no step or value."""

    scenario_id: str
    #: ``waiting``, ``ran``, or ``not_run`` when the machine didn't run it.
    state: str
    #: Why the machine didn't run it, from a closed list.
    not_run: str | None = None
    #: What this play found. ``None`` for one that didn't run, and while it is withheld.
    outcome: str | None = None
    #: What the scenario reads as over every play that counted at the increment.
    reads_as: str | None = None
    #: Substantive plays, repeats and plays the machine failed, so far.
    plays: int
    repeats: int
    machine_plays: int


class PlayEvaluationResponse(BaseModel):
    evaluation_id: str
    project_id: str
    kind: str
    #: Whether it counts for an exercise. A standalone evaluation never does.
    counts: bool
    state: str
    set_digest: str
    commit: str
    tree_identity: str
    campaign_id: str | None = None
    increment_id: str | None = None
    retry_of: str | None = None
    reason: str = ""
    requested_by: str
    requested_at: datetime
    ended_at: datetime | None = None
    #: The outcomes are held back from this reader until the Campaign has ended.
    withheld: bool
    scenarios: list[HeldOutScenarioDTO]

    @classmethod
    def of(
        cls, evaluation: PlayEvaluation, counting: Sequence[PlayEvaluation], *, withheld: bool
    ) -> PlayEvaluationResponse:
        plays = {p.scenario_id: p for p in evaluation.plays}
        scenarios = []
        for planned in evaluation.planned:
            play = plays.get(planned.scenario_id)
            count = counted(counting, planned.scenario_id, evaluation.increment_id)
            shown = play is not None and play.substantive and not withheld
            scenarios.append(
                HeldOutScenarioDTO(
                    scenario_id=planned.scenario_id,
                    state="waiting" if play is None else "ran" if play.substantive else "not_run",
                    not_run=play.not_run.value if play is not None and play.not_run else None,
                    outcome=play.outcome.value if play is not None and shown else None,
                    reads_as=verdict(counting, planned.scenario_id, evaluation.increment_id)
                    if shown and evaluation.increment_id is not None
                    else None,
                    plays=count.substantive,
                    repeats=count.repeats,
                    machine_plays=count.machine,
                )
            )
        return cls(
            evaluation_id=evaluation.evaluation_id,
            project_id=evaluation.project_id,
            kind=evaluation.kind.value,
            counts=evaluation.kind is EvaluationKind.COMMISSIONING,
            state="running" if evaluation.running else "ended",
            set_digest=evaluation.set_digest,
            commit=evaluation.commit,
            tree_identity=evaluation.tree_identity,
            campaign_id=evaluation.campaign_id,
            increment_id=evaluation.increment_id,
            retry_of=evaluation.retry_of,
            # Why a play is repeated says what the first one found.
            reason="" if withheld else evaluation.reason,
            requested_by=evaluation.requested_by,
            requested_at=evaluation.requested_at,
            ended_at=evaluation.ended_at,
            withheld=withheld,
            scenarios=scenarios,
        )


class HeldOutEvidenceResponse(BaseModel):
    evaluation_id: str
    withheld: bool
    #: Each play's evidence by scenario id: what it expected and observed, and what it ran on.
    plays: dict[str, dict[str, Any]]
