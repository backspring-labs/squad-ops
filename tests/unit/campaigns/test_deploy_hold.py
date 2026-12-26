"""A deploy's hold on the box: its lease and its rules (SIP-0119 §3.5; SIP-0109 §24fu; #3532)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from squadops.campaigns.box import (
    BoxLease,
    EngineReading,
    LaunchRefusal,
    LeaseHolder,
    Model,
    OperatorLeaseChange,
    OperatorLeaseOperation,
    box_quietness,
    launch_verdict,
    lease_refusal,
    operator_lease_refusal,
)
from squadops.campaigns.deploy_hold import (
    DeployHoldChange,
    DeployHoldOperation,
    deploy_held,
    deploy_hold_refusal,
)
from squadops.campaigns.models import CampaignState, ControlOperation
from tests.unit.campaigns.builders import campaign

NOW = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
TAKEN = NOW - timedelta(hours=20)
QUIET = box_quietness([Model("m")], [EngineReading("ollama", ())])


def _hold(deploy_id: str = "deploy-7", *, overdue_at: datetime = NOW + timedelta(hours=1)):
    return BoxLease(
        LeaseHolder.DEPLOY, "deploy-service", TAKEN, deploy_id=deploy_id, overdue_at=overdue_at
    )


def _operators(*, expires_at: datetime = NOW + timedelta(minutes=30)) -> BoxLease:
    return BoxLease(LeaseHolder.OPERATOR, "ada", TAKEN, expires_at=expires_at)


SUPERVISORS = BoxLease(
    LeaseHolder.SUPERVISOR, "sup", TAKEN, expires_at=NOW + timedelta(minutes=5), campaign_id="cmp_a"
)
SQUADS = BoxLease(LeaseHolder.SQUAD, "squadops", TAKEN)


@pytest.mark.parametrize(
    "fields",
    [
        {"holder": LeaseHolder.DEPLOY, "overdue_at": NOW},
        {"holder": LeaseHolder.DEPLOY, "deploy_id": "deploy-7"},
        {"holder": LeaseHolder.DEPLOY, "deploy_id": "d", "overdue_at": NOW, "expires_at": NOW},
        {"holder": LeaseHolder.DEPLOY, "deploy_id": "d", "overdue_at": NOW, "campaign_id": "cmp_a"},
        {"holder": LeaseHolder.OPERATOR, "expires_at": NOW, "deploy_id": "d"},
        {"holder": LeaseHolder.SUPERVISOR, "expires_at": NOW, "overdue_at": NOW},
        {"holder": LeaseHolder.SQUAD, "deploy_id": "d", "overdue_at": NOW},
        {"holder": LeaseHolder.OPERATOR, "expires_at": NOW, "confirmed_at": NOW},
    ],
    ids=[
        "no deploy named",
        "never overdue",
        "a deploy's that expires",
        "a deploy's in a campaign",
        "the operator's naming a deploy",
        "the supervisor's overdue",
        "the squad's naming a deploy",
        "the operator's confirmed",
    ],
)
def test_only_a_deploys_hold_names_a_deploy_and_it_never_expires(fields):
    """Bugs caught: a deploy's hold that ends by itself, so the squad launches on a revision nobody
    verified; and a hold that names no deploy, so a refused launch can't say what to finish."""
    with pytest.raises(ValueError):
        BoxLease(held_by="x", acquired_at=NOW, **fields)


@pytest.mark.parametrize(
    ("overdue_at", "said"),
    [
        (NOW + timedelta(seconds=1), ""),
        (NOW, "; its recovery is overdue since 2026-12-25 15:00:00Z"),
        (NOW - timedelta(days=3), "; its recovery is overdue since 2026-12-22 15:00:00Z"),
    ],
    ids=["in its time", "at the bound", "three days past it"],
)
def test_a_launch_is_refused_for_as_long_as_the_deploy_holds_and_says_when_it_is_overdue(
    overdue_at, said
):
    """Bugs caught: the hold read as over once it is overdue; and a refusal that prints ``until
    None``, or gives a time of day for a hold that began yesterday."""
    verdict = launch_verdict(_hold(overdue_at=overdue_at), QUIET, NOW)

    assert verdict.refusal is LaunchRefusal.DEPLOY_HOLDS_THE_BOX
    assert verdict.reasons == (
        "the deploy deploy-7 holds the box, since 2026-12-24 19:00:00Z and until the deploy "
        f"service gives it back{said}",
    )


def test_the_supervisor_and_the_operator_are_refused_a_box_a_deploy_holds():
    """Bugs caught: a hold with no expiry read as an expired lease, which anyone may take; and the
    refusal failing on the expiry it has none of."""
    hold = _hold(overdue_at=NOW - timedelta(hours=1))
    at_the_gate = campaign("cmp_a", state=CampaignState.AWAITING_RULING)
    asked = OperatorLeaseChange(
        operation=OperatorLeaseOperation.ACQUIRE, actor="ada", actor_role="admin",
        reason="a local model", idempotency_key="k", expires_in_s=900,
    )  # fmt: skip

    supervisors = lease_refusal(ControlOperation.LEASE_ACQUIRE, hold, at_the_gate, "sup", NOW, ())
    refusal, reasons = operator_lease_refusal(
        asked, hold, NOW, runs_in_flight=(), live_campaigns=()
    )

    assert str(supervisors) == "box_held"
    assert str(refusal) == "box_held"
    assert [r.split(",")[0] for r in reasons] == ["the deploy deploy-7 holds the box"]


def _acquire(deploy_id: str = "deploy-8", *, supersedes: str | None = None) -> DeployHoldChange:
    return DeployHoldChange(
        operation=DeployHoldOperation.ACQUIRE, deploy_id=deploy_id, actor="deploy-service",
        actor_role="deploy-service", reason="a deploy", idempotency_key="k",
        overdue_at=NOW + timedelta(hours=2), supersedes=supersedes,
    )  # fmt: skip


def _release(deploy_id: str = "deploy-7") -> DeployHoldChange:
    return DeployHoldChange(
        operation=DeployHoldOperation.RELEASE, deploy_id=deploy_id, actor="deploy-service",
        actor_role="deploy-service", reason="verified", idempotency_key="k",
    )  # fmt: skip


BUSY = {
    "runs_in_flight": ("run_1", "run_2"),
    "live_campaigns": (("cmp_b", CampaignState.PAUSED),),
}
IDLE = {
    "runs_in_flight": (),
    "live_campaigns": (("cmp_c", CampaignState.DRAFT), ("cmp_d", CampaignState.COMPLETED)),
}


@pytest.mark.parametrize(
    ("change", "current", "box", "refusal", "read"),
    [
        (_acquire(), SQUADS, IDLE, None, ()),
        (_acquire(), None, IDLE, None, ()),
        (_acquire(), _operators(expires_at=NOW), IDLE, None, ()),
        (_acquire(), SQUADS, BUSY, "run_in_flight", ("run run_1", "run run_2")),
        (
            _acquire(),
            SQUADS,
            BUSY | {"runs_in_flight": ()},
            "campaign_live",
            ("campaign cmp_b is paused",),
        ),
        (_acquire(), _operators(), IDLE, "box_held", ("the operator (ada) holds the box",)),
        (_acquire(), SUPERVISORS, IDLE, "box_held", ("the supervisor (sup) holds the box",)),
        (_acquire(), _hold(), IDLE, "box_held", ("the deploy deploy-7 holds the box",)),
        (_acquire("deploy-7"), _hold(), BUSY, None, ()),
        (_acquire(supersedes="deploy-7"), _hold(), BUSY, None, ()),
        (
            _acquire(supersedes="deploy-6"),
            _hold(),
            IDLE,
            "not_hold_holder",
            ("the deploy deploy-7 holds the box",),
        ),
        (
            _acquire("deploy-7", supersedes="deploy-6"),
            _hold(),
            IDLE,
            "not_hold_holder",
            ("the deploy deploy-7 holds the box",),
        ),
        (
            _acquire(supersedes="deploy-7"),
            SQUADS,
            IDLE,
            "not_hold_holder",
            ("the squad holds the box",),
        ),
        (
            _acquire(supersedes="deploy-7"),
            _operators(),
            IDLE,
            "not_hold_holder",
            ("the operator (ada) holds the box",),
        ),
        (_release(), _hold(overdue_at=NOW - timedelta(days=1)), BUSY, None, ()),
        (
            _release("deploy-8"),
            _hold(),
            IDLE,
            "not_hold_holder",
            ("the deploy deploy-7 holds the box",),
        ),
        (_release(), SQUADS, IDLE, "not_hold_holder", ("the squad holds the box",)),
        (_release(), None, IDLE, "not_hold_holder", ("the squad holds the box",)),
    ],
    ids=[
        "from the squad",
        "before any lease was recorded",
        "from an operator's lease that has expired",
        "beside runs",
        "beside a paused campaign",
        "from the operator",
        "from the supervisor",
        "from another deploy",
        "its own, moved beside runs and a campaign",
        "from the deploy it supersedes, beside runs and a campaign",
        "superseding a deploy that doesn't hold it",
        "its own, superseding one that doesn't hold it",
        "superseding when the squad holds it",
        "superseding when the operator holds it",
        "given back, overdue",
        "given back by another deploy",
        "given back when the squad holds it",
        "given back before any lease was recorded",
    ],
)
def test_who_may_take_move_and_give_back_the_hold(change, current, box, refusal, read):
    """Bugs caught: a deploy taken under a queued run or a paused campaign; a rollback refused by
    what waits behind the deploy that failed; a rollback taking a hold it didn't name; and a hold
    given back by another deploy, so the squad launches while the first is unfinished."""
    refused, reasons = deploy_hold_refusal(change, current, NOW, **box)

    assert (str(refused) if refused else None) == refusal
    assert [r[: len(w)] for r, w in zip(reasons, read, strict=True)] == list(read)


@pytest.mark.parametrize(
    "state", [s for s in CampaignState if s.value not in ("draft", "completed")]
)
def test_every_campaign_that_has_started_and_not_completed_refuses_a_deploy(state):
    """Bug caught: the operator's list of quiet states used here, which lets a paused or an escalated
    campaign go on afterwards on a framework it didn't start on."""
    refused, reasons = deploy_hold_refusal(
        _acquire(), SQUADS, NOW, runs_in_flight=(), live_campaigns=(("cmp_b", state),)
    )

    assert (str(refused), reasons) == ("campaign_live", (f"campaign cmp_b is {state}",))


def test_a_move_keeps_when_the_box_was_taken_and_a_takeover_starts_again():
    """Bugs caught: a deploy that moves when it is overdue reading as one that has just begun; and a
    rollback that reads as holding the box since the deploy it replaced took it."""
    moved = deploy_held(_acquire("deploy-7"), _hold(), NOW)
    taken_over = deploy_held(_acquire("deploy-8", supersedes="deploy-7"), _hold(), NOW)

    assert (moved.deploy_id, moved.acquired_at, moved.overdue_at) == (
        "deploy-7", TAKEN, NOW + timedelta(hours=2)
    )  # fmt: skip
    assert (taken_over.deploy_id, taken_over.acquired_at) == ("deploy-8", NOW)
    assert deploy_held(_release(), _hold(), NOW) == BoxLease(LeaseHolder.SQUAD, "squadops", NOW)


@pytest.mark.parametrize(
    "fields",
    [
        {"operation": DeployHoldOperation.ACQUIRE},
        {"operation": DeployHoldOperation.RELEASE, "overdue_at": NOW},
        {"operation": DeployHoldOperation.RELEASE, "supersedes": "deploy-6"},
        {"operation": DeployHoldOperation.RELEASE, "reason": "  "},
        {"operation": DeployHoldOperation.RELEASE, "deploy_id": " "},
        {"operation": DeployHoldOperation.CONFIRM},
        {"operation": DeployHoldOperation.RELEASE, "held_since": NOW},
    ],
    ids=[
        "never overdue",
        "a release overdue",
        "a release superseding",
        "no reason",
        "no deploy",
        "a confirm of no acquisition",
        "a release of one",
    ],
)
def test_a_change_that_says_too_little_or_too_much_is_no_change(fields):
    """Bug caught: a change the log's own constraints refuse, found only at the database."""
    asked = {"deploy_id": "deploy-7", "actor": "a", "actor_role": "r", "reason": "why"}
    with pytest.raises(ValueError):
        DeployHoldChange(idempotency_key="k", **(asked | fields))
