"""``/api/v1/box/deploy-hold``: a deploy takes the box, and gives it back (SIP-0119 §3.5; SIP-0109
§24fu; #3532). Entered at the HTTP surface as the operator's lease is (``test_box_lease_routes``),
with the deploy service's identity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from squadops.auth.models import Role
from squadops.campaigns.models import CampaignState
from tests.unit.api.test_box_lease_routes import _live, _supervisor_holds, _World
from tests.unit.api.test_campaign_routes import _identity
from tests.unit.campaigns.builders import move

pytestmark = pytest.mark.auth

URL = "/api/v1/box/deploy-hold"
OVERDUE = "2999-01-01T00:00:00Z"


@pytest.fixture
def world() -> _World:
    world = _World()
    world.identity = _identity(Role.DEPLOY_SERVICE, user="svc")
    return world


def _take(world, deploy_id: str, key: str, **more):
    return world.client.post(
        URL,
        json={"deploy_id": deploy_id, "overdue_at": OVERDUE, "reason": "a deploy",
              "idempotency_key": key} | more,
    )  # fmt: skip


def _give_back(world, deploy_id: str, key: str):
    return world.client.post(
        f"{URL}/release",
        json={"deploy_id": deploy_id, "reason": "verified", "idempotency_key": key},
    )


def _refusal(response) -> tuple[int, str, dict]:
    error = response.json()["detail"]["error"]
    return response.status_code, error["code"], error["details"]


def test_a_deploy_holds_the_box_until_it_gives_it_back_and_every_change_is_kept(world):
    """Bugs caught: the hold's answer with no lease in it, or one that reads as free; a retry acting
    twice, or a key reused for another deploy taken as a retry; another deploy giving the box back; a
    squad's box "given back" with success; and a change that reaches neither the log nor the security
    audit."""
    taken = _take(world, "deploy-7", "t1")
    retried = _take(world, "deploy-7", "t1")
    reused = _take(world, "deploy-8", "t1")
    not_its = _give_back(world, "deploy-8", "r1")
    not_its_again = _give_back(world, "deploy-8", "r1")
    given = _give_back(world, "deploy-7", "r2")
    nobodys = _give_back(world, "deploy-7", "r3")
    world.identity = _identity(Role.ADMIN, user="ada")
    read = world.client.get("/api/v1/box/lease").json()

    assert taken.status_code == 200, taken.json()
    entry = taken.json()["entry"]
    assert entry == {
        "seq": 1, "operation": "acquire", "outcome": "applied", "deploy_id": "deploy-7",
        "actor": "svc", "actor_role": "deploy-service", "reason": "a deploy",
        "idempotency_key": "t1", "committed_at": entry["committed_at"], "overdue_at": OVERDUE,
        "supersedes": None, "refusal": None, "reasons": [],
    }  # fmt: skip
    lease = taken.json()["lease"]
    assert lease == {
        "holder": "deploy", "held_by": "svc", "campaign_id": None,
        "acquired_at": entry["committed_at"], "expires_at": None, "supervisor_holds": False,
        "operator_holds": False, "deploy_holds": True, "deploy_id": "deploy-7",
        "overdue_at": OVERDUE, "overdue": False,
    }  # fmt: skip
    assert (retried.status_code, retried.json()["replayed"], retried.json()["entry"]) == (
        200, True, entry
    )  # fmt: skip
    assert _refusal(reused) == (
        409, "DEPLOY_HOLD_REFUSED",
        {"seq": 0, "refusal": "conflicting_idempotency_key", "reasons": []},
    )  # fmt: skip
    status, code, details = _refusal(not_its)
    assert (status, code, details["seq"], details["refusal"]) == (
        409, "DEPLOY_HOLD_REFUSED", 2, "not_hold_holder"
    )  # fmt: skip
    assert [r.split(",")[0] for r in details["reasons"]] == ["the deploy deploy-7 holds the box"]
    assert _refusal(not_its_again)[2] == details
    assert (given.status_code, given.json()["lease"]["holder"]) == (200, "squad")
    assert _refusal(nobodys)[2] == {
        "seq": 4, "refusal": "not_hold_holder", "reasons": ["the squad holds the box"],
    }  # fmt: skip
    assert (read["lease"]["holder"], read["log"]) == ("squad", [])
    assert [
        (e["seq"], e["operation"], e["deploy_id"], e["refusal"]) for e in read["deploy_hold_log"]
    ] == [
        (4, "release", "deploy-7", "not_hold_holder"),
        (3, "release", "deploy-7", None),
        (2, "release", "deploy-8", "not_hold_holder"),
        (1, "acquire", "deploy-7", None),
    ]
    assert [(e.action, e.result, dict(e.metadata)["deploy_id"]) for e in world.audit.events] == [
        ("box.deploy_hold_acquire", "success", "deploy-7"),
        ("box.deploy_hold_acquire", "denied", "deploy-8"),
        ("box.deploy_hold_release", "denied", "deploy-8"),
        ("box.deploy_hold_release", "denied", "deploy-8"),
        ("box.deploy_hold_release", "success", "deploy-7"),
        ("box.deploy_hold_release", "denied", "deploy-7"),
    ]


@pytest.mark.parametrize(
    ("setup", "refusal", "read"),
    [
        ("queued", "run_in_flight", ["run run_queued"]),
        ("calibrating", "campaign_live", ["campaign cmp_live00000001 is calibrating"]),
        ("paused", "campaign_live", ["campaign cmp_live00000001 is paused"]),
        ("escalated", "campaign_live", ["campaign cmp_live00000001 is escalated"]),
        ("supervisor", "box_held", ["the supervisor (sup) holds the box until"]),
        ("operator", "box_held", ["the operator (ada) holds the box until"]),
        ("another deploy", "box_held", ["the deploy deploy-1 holds the box, since"]),
    ],
)
async def test_the_box_is_not_taken_from_whoever_is_using_it(world, setup, refusal, read):
    """Bugs caught: the route that reads no run, or no campaign; and a paused campaign let through, as
    the operator's lease lets it."""
    if setup == "queued":
        world.box.runs = ("run_queued",)
    elif setup == "supervisor":
        await _supervisor_holds(world)
    elif setup == "operator":
        world.identity = _identity(Role.ADMIN, user="ada")
        assert world.take("op").status_code == 200
        world.identity = _identity(Role.DEPLOY_SERVICE, user="svc")
    elif setup == "another deploy":
        assert _take(world, "deploy-1", "first").status_code == 200
    else:
        await _live(world, setup)
    before = await world.campaigns.box_lease()

    status, code, details = _refusal(_take(world, "deploy-7", "t1"))

    assert (status, code, details["refusal"]) == (409, "DEPLOY_HOLD_REFUSED", refusal)
    assert [r[: len(w)] for r, w in zip(details["reasons"], read, strict=True)] == read
    assert await world.campaigns.box_lease() == before


async def test_a_deploy_moves_its_bound_and_a_rollback_takes_the_hold_over_beside_what_waits(world):
    """Bugs caught: a second step's longer bound refused by a run that is queued behind the hold; a
    rollback refused by the campaign it can't finish; and one that takes the hold without naming whose
    it was."""
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    first = _take(world, "deploy-7", "t1", overdue_at=past).json()["lease"]
    world.box.runs = ("run_queued",)
    await _live(world, "paused")
    await world.campaigns.transition("cmp_live00000001", move(CampaignState.CALIBRATING, "resume"))

    moved = _take(world, "deploy-7", "t2").json()["lease"]
    unnamed = _refusal(_take(world, "rollback-8", "t3"))
    wrong = _refusal(_take(world, "rollback-8", "t4", supersedes="deploy-6"))
    over = _take(world, "rollback-8", "t5", supersedes="deploy-7")

    assert (first["overdue"], moved["overdue"], moved["overdue_at"]) == (True, False, OVERDUE)
    assert moved["acquired_at"] == first["acquired_at"]
    assert (unnamed[2]["refusal"], wrong[2]["refusal"]) == ("box_held", "not_hold_holder")
    assert over.status_code == 200, over.json()
    assert (over.json()["entry"]["supersedes"], over.json()["lease"]["deploy_id"]) == (
        "deploy-7", "rollback-8"
    )  # fmt: skip


@pytest.mark.parametrize(
    ("role", "body", "status"),
    [
        (Role.CAMPAIGN_SUPERVISOR, {}, 403),
        (Role.OPERATOR, {}, 403),
        (Role.DEPLOYER, {}, 403),
        (Role.DEPLOY_VERIFIER, {}, 403),
        (Role.ADMIN, {}, 200),
        (Role.DEPLOY_SERVICE, {"overdue_at": "2999-01-01T00:00:00"}, 422),
        (Role.DEPLOY_SERVICE, {"overdue_at": None}, 422),
        (Role.DEPLOY_SERVICE, {"reason": "  "}, 422),
        (Role.DEPLOY_SERVICE, {"deploy_id": " "}, 422),
        (Role.DEPLOY_SERVICE, {"expires_in_s": 60}, 422),
    ],
    ids=[
        "a campaign's supervisor",
        "an operator",
        "a deployer",
        "a deploy's verifier",
        "the owner",
        "a time with no zone",
        "no bound",
        "no reason",
        "no deploy",
        "an expiry",
    ],
)
async def test_only_the_deploy_service_and_the_owner_take_the_hold_and_only_a_whole_one(
    world, role, body, status
):
    """Bugs caught: the hold open to the identity that asks for the deploy, which would then hold the
    box with no service behind it; a bound read in the wrong zone; and an expiry taken and dropped."""
    world.identity = _identity(role, user="someone")

    response = _take(world, **({"deploy_id": "deploy-7", "key": "t1"} | body))

    assert response.status_code == status, response.json()
    taken = await world.campaigns.box_lease()
    assert (taken.deploy_id if taken else None) == ("deploy-7" if status == 200 else None)


def test_the_operator_cannot_take_or_give_back_a_deploys_box(world):
    """Bug caught: a hold with no expiry read as an expired lease by the operator's own routes, which
    lets anyone release it."""
    assert _take(world, "deploy-7", "t1").status_code == 200
    world.identity = _identity(Role.ADMIN, user="ada")

    taken, given = world.take("op1"), world.give_back("op2")

    assert _refusal(taken)[1:] == (
        "OPERATOR_LEASE_REFUSED",
        {"seq": 1, "refusal": "box_held", "reasons": _refusal(taken)[2]["reasons"]},
    )
    assert _refusal(taken)[2]["reasons"][0].startswith("the deploy deploy-7 holds the box, since")
    assert _refusal(given)[2]["refusal"] == "not_lease_holder"


def test_a_run_that_starts_as_the_box_is_taken_gets_the_box_back(world):
    """Bug caught: a run admitted between the reading of the runs and the hold, whose containers the
    deploy then stops under it (#3532)."""
    readings = [(), ("run_late",)]

    async def read() -> tuple[str, ...]:
        return readings.pop(0)

    world.box.runs_running_or_queued = read
    status, code, details = _refusal(_take(world, "deploy-7", "t1"))
    assert (status, code) == (409, "DEPLOY_HOLD_REFUSED")
    assert (details["refusal"], details["reasons"]) == ("run_in_flight", ["run run_late"])
    world.identity = _identity(Role.ADMIN, user="ada")
    held = world.client.get("/api/v1/box/lease").json()
    assert held["lease"]["holder"] == "squad"
    assert [(e["operation"], e["outcome"]) for e in held["deploy_hold_log"]] == [
        ("release", "applied"),
        ("acquire", "applied"),
    ]


def test_a_deploy_that_holds_the_box_moves_with_runs_waiting_behind_it(world):
    """Bug caught: the second reading applied to a move, which gives the box to the very run that
    waits for the deploy to end."""
    assert _take(world, "deploy-7", "t1").status_code == 200
    world.box.runs = ("run_waiting",)
    assert _take(world, "deploy-7", "t2").json()["lease"]["holder"] == "deploy"
    over = _take(world, "deploy-8", "t3", supersedes="deploy-7")
    assert over.json()["lease"]["deploy_id"] == "deploy-8"
