"""Whoever evaluates held out can't also be whoever builds (SIP-0113 §10ag, §10ah; #3534).

``scenarios:review`` lets its holder read held-out steps and evidence. These are the two refusals
that keep that holder apart from the work it evaluates, whatever scopes its token carries:

- **its token also carries a role that implements,** so one identity would hold both sides;
- **it acted in the Campaign it would evaluate.**

The owner reads by ``admin`` and is neither: the owner approves what is held out.

What this can't see is who stands behind a client. An operator whose one role acts through two
clients has broken the separation where nothing here reads it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from squadops.auth.models import ROLE_SCOPES, Identity, Role
from squadops.campaigns.models import ControlOutcome
from squadops.cycles.gate_attribution import principal_of

if TYPE_CHECKING:
    from squadops.ports.cycles.campaign_registry import CampaignRegistryPort
    from squadops.ports.cycles.cycle_registry import CycleRegistryPort

#: The roles a reviewer's token may also carry: they read, or they are the owner's. Every other
#: role the code defines implements, so a role added later is refused until it is named here.
MAY_ACCOMPANY_REVIEW = frozenset(
    {Role.ADMIN, Role.OUTCOME_REVIEWER, Role.VIEWER, Role.CAMPAIGN_TRIAGE}
)


class ReviewRefused(Exception):
    """A reviewing act refused because the separation would be broken. ``code`` says which rule."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _is_the_owner(identity: Identity) -> bool:
    return Role.ADMIN in identity.roles and Role.OUTCOME_REVIEWER not in identity.roles


def refuse_an_implementing_role(identity: Identity | None) -> None:
    """Refuse a token that carries a role that implements beside its right to review."""
    if identity is None or _is_the_owner(identity):
        return
    implementing = sorted(set(identity.roles) & (set(ROLE_SCOPES) - MAY_ACCOMPANY_REVIEW))
    if implementing:
        raise ReviewRefused(
            "REVIEWER_ALSO_IMPLEMENTS",
            f"this token also carries {', '.join(implementing)}: held-out material is reviewed "
            "by an identity that holds no role that implements",
        )


async def refuse_a_campaigns_actor(
    identity: Identity | None,
    campaign_id: str | None,
    campaigns: CampaignRegistryPort,
    cycles: CycleRegistryPort,
) -> None:
    """Refuse a reviewer who acted in the Campaign it would evaluate.

    Two records name who acted. The control log has whoever created, steered or ruled on the
    Campaign. A decision at a gate of one of its cycles' runs, the plan gate's among them, is on
    the run and writes no control-log row."""
    if identity is None or campaign_id is None or _is_the_owner(identity):
        return
    acted = {
        entry.actor
        for entry in await campaigns.control_log(campaign_id)
        if entry.outcome is ControlOutcome.APPLIED
    }
    for intent in await campaigns.launch_intents(campaign_id):
        if intent.cycle_id:
            for run in await cycles.list_runs(intent.cycle_id):
                acted |= {principal_of(d.decided_by) for d in run.gate_decisions}
    if identity.user_id in acted:
        raise ReviewRefused(
            "REVIEWER_ACTED_IN_CAMPAIGN",
            f"this identity acted in Campaign {campaign_id}, so it can't review its evaluations",
        )
