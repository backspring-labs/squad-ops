"""Builders shared by the campaign tests (SIP-0109), and by part B's Postgres tests."""

from __future__ import annotations

from datetime import UTC, datetime

from squadops.campaigns.models import (
    Campaign,
    CampaignObjective,
    CampaignPolicy,
    CampaignState,
    CampaignTransition,
    ControlOperation,
    PlanGate,
    WorkClass,
)

T0 = datetime(2026, 10, 2, 3, 0, tzinfo=UTC)


def policy(**overrides) -> CampaignPolicy:
    values = dict(
        max_cycles=6,
        max_elapsed_s=12 * 3600,
        budget_tokens=2_000_000,
        max_repair_cycles_per_increment=1,
        max_retry_cycles_per_increment=1,
        max_proposal_run_retries=1,
        max_proposal_revisions=2,
        max_rejected_proposals_in_row=2,
        max_unaccepted_increments=2,
        ruling_bound_s=1800,
        lease_expiry_s=3600,
        launch_blocked_interval_s=300,
        launch_blocked_attempts=6,
        calibration_profile="validated-fullstack",
        proposal_profile="campaign-increment",
        squad_profile="full-38",
        plan_gate=PlanGate.SUPERVISED,
    )
    values.update(overrides)
    return CampaignPolicy(**values)


def campaign(campaign_id: str = "cmp_aaaaaaaaaaaa", **overrides) -> Campaign:
    values = dict(
        campaign_id=campaign_id,
        project_id="group_run",
        objective=CampaignObjective(
            statement="evolve group_run toward its PRD's expansion scope",
            allowed_scope=("backend", "frontend"),
            measurement="two accepted increments",
            target_accepted_increments=2,
            work_class=WorkClass(prd_tier="tier-1", attendance="unattended"),
        ),
        policy=policy(),
        state=CampaignState.DRAFT,
        created_at=T0,
        created_by="owner",
        updated_at=T0,
    )
    values.update(overrides)
    return Campaign(**values)


def move(
    to: CampaignState,
    key: str,
    *,
    operation: ControlOperation = ControlOperation.DECIDE,
    **overrides,
) -> CampaignTransition:
    values = dict(
        operation=operation,
        actor="squadops",
        actor_role="system",
        reason=f"to {to}",
        idempotency_key=key,
        next_state=to,
    )
    values.update(overrides)
    return CampaignTransition(**values)


class LandsFirst:
    """A campaign registry where ``others`` are applied in the instant before the first write that
    ``before`` picks: after its caller read the campaign, and before what it wrote arrives."""

    def __init__(self, inner, before, *others: CampaignTransition) -> None:
        self._inner, self._before, self._others = inner, before, others

    async def transition(self, campaign_id: str, transition: CampaignTransition):
        if self._others and self._before(transition):
            others, self._others = self._others, ()
            for other in others:
                await self._inner.transition(campaign_id, other)
        return await self._inner.transition(campaign_id, transition)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def cycle_for(intent, *, project_id: str = "group_run"):
    """The cycle an intent describes, with a fresh id per call, as the cycle-create path mints one."""
    import uuid

    from squadops.cycles.models import Cycle, TaskFlowPolicy

    return Cycle(
        cycle_id=f"cyc_{uuid.uuid4().hex[:12]}",
        project_id=project_id,
        created_at=datetime.now(UTC),
        created_by="launcher",
        prd_ref=None,
        squad_profile_id="full",
        squad_profile_snapshot_ref="sha256:abc",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        campaign_id=intent.campaign_id,
        kind=intent.cycle_kind.value,
    )


async def quiet_box(_campaign=None):
    """A box that allows every launch (SIP-0109 §9.3): no lease held, nothing loud resident."""
    from squadops.campaigns.box import LaunchVerdict

    return LaunchVerdict(None)


class QuietBox:
    """The runtime's box reader, for a world whose box is quiet and idle."""

    async def verdict(self, _campaign_id):
        return await quiet_box()

    async def runs_in_flight(self) -> tuple[str, ...]:
        return ()
