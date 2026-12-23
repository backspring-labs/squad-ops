"""What a Campaign's creation is refused for, decided before anything is stored (SIP-0109 §13).

Two routes ask it: the creation, and the check that stores nothing (§24fj, #3549). Both call
``checked_creation`` under ``refused_as_422``, so a definition the check passes is one the
creation takes, and a refused one is refused in the same words.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from fastapi import HTTPException, Request

from squadops.api.campaign_schemas import CampaignCreateRequest
from squadops.api.errors import error_body
from squadops.api.runtime.deps import (
    get_campaign_registry,
    get_goal_set_registry,
    get_project_registry,
    get_scenario_store,
    get_squad_profile_port,
)
from squadops.campaigns import lifecycle
from squadops.campaigns.gate import increment_sequence_refusal
from squadops.campaigns.models import (
    Campaign,
    CampaignDefinition,
    CampaignGoals,
    CampaignNotFoundError,
    CampaignObjective,
    CampaignPolicy,
    CampaignState,
    WorkClass,
)
from squadops.campaigns.repository_backed import creation_refusal
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.cycles.models import (
    GoalSetNotFoundError,
    ProfileNotFoundError,
    ProjectNotFoundError,
    ProjectNotReadyError,
)
from squadops.cycles.preflight import skillset_coverage_decision
from squadops.llm.script import LLMScriptError, ScriptLibrary, ScriptReference
from squadops.ports.scenarios import ScenarioStorePort
from squadops.projects.models import ProjectLifecycleStatus
from squadops.scenarios.suites import SuiteRefused, require_pinnable


@dataclasses.dataclass(frozen=True)
class CheckedCreation:
    """A definition that passed: what its creation stores."""

    campaign: Campaign
    definition: CampaignDefinition | None
    #: Where the definition's scenario suite is pinned, when it names one.
    scenarios: ScenarioStorePort | None


@contextmanager
def refused_as_422() -> Iterator[None]:
    """A creation's refusals as the API answers them."""
    try:
        yield
    except SuiteRefused as e:
        raise HTTPException(422, error_body(e.code, f"scenario_suite: {e}")) from e
    except ValueError as e:
        raise HTTPException(422, error_body("VALIDATION_ERROR", str(e))) from e


async def checked_creation(
    request: Request, body: CampaignCreateRequest, *, actor: str, now: datetime
) -> CheckedCreation:
    """The Campaign ``body`` describes, in ``draft``, once every check passed. Nothing is stored."""
    if body.objective.target_accepted_increments is None:
        # §24ah: a new campaign's measurement has a reader, or row 3 can never stop it in
        # success and it proposes past its objective until a limit stops it.
        raise ValueError(
            "objective.target_accepted_increments is required: the accepted increments "
            "that meet the objective (§10 row 3)"
        )
    if body.objective.work_class is None:
        # SIP-0113 §4.6: a campaign created without its class can never be grouped for AOR.
        raise ValueError(
            "objective.work_class is required: its prd_tier and its attendance, declared "
            "(SIP-0113 §4.6)"
        )
    campaign = Campaign(
        campaign_id=body.campaign_id or lifecycle.new_campaign_id(),
        project_id=body.project_id,
        objective=CampaignObjective(
            statement=body.objective.statement,
            allowed_scope=tuple(body.objective.allowed_scope),
            measurement=body.objective.measurement,
            target_accepted_increments=body.objective.target_accepted_increments,
            work_class=WorkClass(**body.objective.work_class.model_dump()),
            requirements=body.objective.requirements,
            goals=(
                CampaignGoals(**body.objective.goals.model_dump()) if body.objective.goals else None
            ),
            stop_when=body.objective.stop_when,
        ),
        policy=CampaignPolicy(**body.policy.model_dump()),
        state=CampaignState.DRAFT,
        created_at=now,
        created_by=actor,
        updated_at=now,
    )
    _require_profiles(campaign.policy)
    _require_scripts(campaign.policy, ScriptLibrary.packaged())
    await _require_skillsets(request, campaign.policy)
    await _require_project_rules(request, campaign)
    return CheckedCreation(
        campaign=campaign,
        definition=CampaignDefinition(**body.definition.model_dump()) if body.definition else None,
        scenarios=await _pinnable_scenario_store(request, body.scenario_suite),
    )


async def require_storable(
    request: Request,
    checked: CheckedCreation,
    body: CampaignCreateRequest,
    *,
    actor: str,
    actor_role: str,
    now: datetime,
) -> None:
    """What the registry refuses as it stores a creation: a blank reason or key, and an id another
    creation holds. The creation leaves both to the registry, which decides them under its lock."""
    entry = lifecycle.creation_entry(
        checked.campaign,
        actor=actor,
        actor_role=actor_role,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        definition=checked.definition,
        entry_id=lifecycle.new_entry_id(),
        committed_at=now,
    )
    try:
        recorded, *_ = await get_campaign_registry(request).control_log(entry.campaign_id)
    except CampaignNotFoundError:
        return
    lifecycle.require_creation_replay(recorded, entry)


def _require_profiles(policy: CampaignPolicy) -> None:
    """Every request profile the policy names must exist, and the proposal profile must reach
    the increment ruling: a campaign whose launches could never be built, or whose increments
    could never be ruled, is refused at its creation, not discovered at its first launch."""
    # deferred (pair): api and contracts would import each other at load
    from squadops.contracts.cycle_request_profiles import load_profile

    profiles = {}
    for field in ("calibration_profile", "proposal_profile"):
        try:
            profiles[field] = load_profile(getattr(policy, field))
        except FileNotFoundError as e:
            raise ValueError(f"policy.{field}: {e}") from e
    # The increments are launched from the proposal profile: one that never reaches the ruling
    # would escalate every increment the campaign proposes.
    refusal = increment_sequence_refusal(profiles["proposal_profile"].defaults)
    if refusal:
        raise ValueError(f"policy.proposal_profile {policy.proposal_profile!r}: {refusal}")


def _require_scripts(policy: CampaignPolicy, library: ScriptLibrary) -> None:
    """§24dt: every script a scripted campaign names is one this deploy holds, at the version the
    campaign pins, so a campaign that could never answer a launch is refused at its creation and
    not at its first cycle. Which squad reads them is the cycle-create preflight's check, at each
    launch (``scripted_squad_decision``)."""
    for position, named in enumerate(policy.llm_scripts, start=1):
        try:
            library.resolve(ScriptReference.parse(named))
        except LLMScriptError as e:
            raise ValueError(f"policy.llm_scripts entry {position}: {e}") from e


async def _require_skillsets(request: Request, policy: CampaignPolicy) -> None:
    """§24ed: the squad a campaign names carries the skillsets its development profile requires
    (SIP-0116 §9), decided as each launch's own preflight decides it and refused in its words, so
    a campaign whose every launch would be refused is refused at its creation. A policy naming no
    development profile is left to its launches, as before."""
    if policy.development_profile is None:
        return
    try:
        squad = await get_squad_profile_port(request).get_profile(policy.squad_profile)
    except ProfileNotFoundError as e:
        raise ValueError(f"policy.squad_profile: {e}") from e
    decision = skillset_coverage_decision(
        squad, {"development_profile": policy.development_profile}, packaged_skillsets()
    )
    if decision.blocking:
        raise ValueError(
            f"policy.development_profile {policy.development_profile!r}: "
            + " ".join(finding.message for finding in decision.blocking)
        )


async def _require_project_rules(request: Request, campaign: Campaign) -> None:
    """SIP-0109 §24bv point 5: what a Campaign must declare on its Project's kind, refused at
    creation (422), naming the field. A Project the registry doesn't hold is refused at the
    start, where its state is read (§24cc), and is not read here."""
    try:
        project = await get_project_registry(request).get_project(campaign.project_id)
    except ProjectNotFoundError:
        return
    if project.lifecycle_status == ProjectLifecycleStatus.ARCHIVED:
        # SIP-0112 FR-16 (E.4.5, #2709): an archived Project takes no new work, and a Campaign is
        # refused at its creation, not only at its first launch.
        raise ProjectNotReadyError(
            f"Project {campaign.project_id} is archived: restore it before a Campaign is created"
        )
    refusal = creation_refusal(
        campaign,
        repository_backed=project.source is not None,
        latest_goal_set_revision=(
            await _latest_goal_set_revision(request, campaign.project_id)
            if campaign.objective.goals is not None
            else None
        ),
    )
    if refusal:
        raise ValueError(refusal)


async def _latest_goal_set_revision(request: Request, project_id: str) -> int | None:
    """SIP-0115 §5.1: the Project's latest goal-set revision, or ``None`` when none is written."""
    try:
        return (await get_goal_set_registry(request).get_revision(project_id)).revision
    except GoalSetNotFoundError:
        return None


async def _pinnable_scenario_store(
    request: Request, digest: str | None
) -> ScenarioStorePort | None:
    """The scenario store, when the creation names a suite that can be pinned: stored and
    approved (the 2.4 plan's D2). Checked before the campaign exists, so a refused suite creates
    nothing."""
    if digest is None:
        return None
    store = get_scenario_store(request)
    if store is None:
        raise ValueError("scenario_suite: the scenario store is not configured on this deploy")
    await require_pinnable(store, digest)
    return store
