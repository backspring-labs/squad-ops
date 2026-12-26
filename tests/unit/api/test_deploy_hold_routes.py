"""``/api/v1/box/deploy-hold``: a deploy takes the box, and gives it back (SIP-0119 §3.5; SIP-0109
§24fu; #3532). Entered at the HTTP surface as the operator's lease is (``test_box_lease_routes``),
with the deploy service's identity."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

import httpx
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
        "supersedes": None, "held_since": entry["committed_at"], "refusal": None, "reasons": [],
    }  # fmt: skip
    lease = taken.json()["lease"]
    assert lease == {
        "holder": "deploy", "held_by": "svc", "campaign_id": None,
        "acquired_at": entry["committed_at"], "expires_at": None, "supervisor_holds": False,
        "operator_holds": False, "deploy_holds": True, "deploy_id": "deploy-7",
        "overdue_at": OVERDUE, "overdue": False, "confirmed_at": lease["confirmed_at"],
    }  # fmt: skip
    assert lease["confirmed_at"] is not None
    assert (retried.status_code, retried.json()["replayed"], retried.json()["entry"]) == (
        200, True, entry
    )  # fmt: skip
    assert _refusal(reused) == (
        409, "DEPLOY_HOLD_REFUSED",
        {"seq": 0, "refusal": "conflicting_idempotency_key", "reasons": []},
    )  # fmt: skip
    status, code, details = _refusal(not_its)
    assert (status, code, details["seq"], details["refusal"]) == (
        409, "DEPLOY_HOLD_REFUSED", 3, "not_hold_holder"
    )  # fmt: skip
    assert [r.split(",")[0] for r in details["reasons"]] == ["the deploy deploy-7 holds the box"]
    assert _refusal(not_its_again)[2] == details
    assert (given.status_code, given.json()["lease"]["holder"]) == (200, "squad")
    assert _refusal(nobodys)[2] == {
        "seq": 5, "refusal": "not_hold_holder", "reasons": ["the squad holds the box"],
    }  # fmt: skip
    assert (read["lease"]["holder"], read["log"]) == ("squad", [])
    assert [
        (e["seq"], e["operation"], e["deploy_id"], e["refusal"]) for e in read["deploy_hold_log"]
    ] == [
        (5, "release", "deploy-7", "not_hold_holder"),
        (4, "release", "deploy-7", None),
        (3, "release", "deploy-8", "not_hold_holder"),
        (2, "confirm", "deploy-7", None),
        (1, "acquire", "deploy-7", None),
    ]
    assert [(e.action, e.result, dict(e.metadata)["deploy_id"]) for e in world.audit.events] == [
        ("box.deploy_hold_acquire", "success", "deploy-7"),
        ("box.deploy_hold_confirm", "success", "deploy-7"),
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


class _Readings:
    """What each reading of the runs finds, in order. An exception is a reading that never came
    back. The last one stands from then on."""

    def __init__(self, *found: tuple[str, ...] | Exception) -> None:
        self.found = list(found)

    async def __call__(self) -> tuple[str, ...]:
        reading = self.found.pop(0) if len(self.found) > 1 else self.found[0]
        if isinstance(reading, Exception):
            raise reading
        return reading


LATE = ("run_late",)


def _log(world) -> list[tuple[str, str]]:
    world.identity = _identity(Role.ADMIN, user="ada")
    rows = world.client.get("/api/v1/box/lease").json()["deploy_hold_log"]
    world.identity = _identity(Role.DEPLOY_SERVICE, user="svc")
    return [(e["operation"], e["outcome"]) for e in reversed(rows)]


@pytest.mark.parametrize("key", ["t1", "t2"], ids=["the same request again", "a new request"])
async def test_a_run_that_starts_as_the_box_is_taken_gets_the_box_back_and_stays_the_answer(
    world, key
):
    """Bugs caught: a run admitted between the reading of the runs and the hold, whose containers the
    deploy then stops under it (#3532); and the refusal lost on a retry, which answered 200 with the
    squad holding the box (the outside review of #3840)."""
    world.box.runs_running_or_queued = _Readings((), LATE)
    refused = _refusal(_take(world, "deploy-7", "t1"))
    assert refused[:2] == (409, "DEPLOY_HOLD_REFUSED")
    assert (refused[2]["refusal"], refused[2]["reasons"]) == ("run_in_flight", ["run run_late"])
    assert (await world.campaigns.box_lease()).holder == "squad"

    again = _refusal(_take(world, "deploy-7", key))

    assert (again[2]["refusal"], again[2]["reasons"]) == ("run_in_flight", ["run run_late"])
    assert (await world.campaigns.box_lease()).holder == "squad"
    if key == "t1":
        assert again == refused
        assert _log(world) == [("acquire", "applied"), ("confirm", "refused")]


async def test_the_answer_of_a_box_given_back_outlives_the_run_and_a_later_hold(world):
    """Bug caught: the retry of a request that was refused answered from the hold that a later
    request took, so whoever sent the first one goes on as if it held the box."""
    world.box.runs_running_or_queued = _Readings((), LATE, ())
    refused = _refusal(_take(world, "deploy-7", "t1"))
    assert _take(world, "deploy-7", "t2").json()["lease"]["confirmed_at"] is not None

    assert _refusal(_take(world, "deploy-7", "t1")) == refused
    assert (await world.campaigns.box_lease()).deploy_id == "deploy-7"


@pytest.mark.parametrize("key", ["t1", "t2"], ids=["the same request again", "a new request"])
@pytest.mark.parametrize("cut_short", [1, 2], ids=["once", "twice"])
@pytest.mark.parametrize("found", [(), LATE], ids=["nothing runs", "a run started meanwhile"])
async def test_a_hold_whose_second_reading_never_came_is_read_before_it_is_anybodys(
    world, key, cut_short, found
):
    """Bug caught: the request stopped between taking the box and reading the runs again. The retry
    found the box taken, and was told that the deploy holds it beside a run that nobody had looked
    for (the outside review of #3840, reproduced there with both keys)."""
    lost = ConnectionError("the registry went away")
    world.box.runs_running_or_queued = _Readings(*[(), lost] * cut_short, found)
    for earlier in ("t1", "t5")[:cut_short]:
        with pytest.raises(ConnectionError):
            _take(world, "deploy-7", earlier)
    provisional = await world.campaigns.box_lease()
    assert (provisional.deploy_id, provisional.confirmed_at) == ("deploy-7", None)

    response = _take(world, "deploy-7", key)

    held = await world.campaigns.box_lease()
    if found:
        assert _refusal(response)[2]["refusal"] == "run_in_flight"
        assert held.holder == "squad"
    else:
        assert response.status_code == 200, response.json()
        assert response.json()["lease"]["confirmed_at"] is not None
        assert (held.deploy_id, held.acquired_at) == ("deploy-7", provisional.acquired_at)


@pytest.mark.parametrize(
    "ended_by", ["a takeover", "its release", "its release, and the box taken anew"]
)
async def test_a_hold_that_ended_before_it_was_confirmed_is_never_answered_with_success(
    world, ended_by
):
    """Bug caught: the retry of a request that was cut short, answered from its row in the log when
    the box is another deploy's or the squad's by then."""
    world.box.runs_running_or_queued = _Readings((), ConnectionError("gone"), ())
    with pytest.raises(ConnectionError):
        _take(world, "deploy-7", "t1")
    if ended_by == "a takeover":
        assert _take(world, "deploy-8", "t2", supersedes="deploy-7").status_code == 200
    else:
        assert _give_back(world, "deploy-7", "r1").status_code == 200
    if ended_by.endswith("taken anew"):
        assert _take(world, "deploy-7", "t2").status_code == 200
    held = await world.campaigns.box_lease()

    first, again = (_refusal(_take(world, "deploy-7", "t1")) for _ in range(2))

    assert (first[2]["refusal"], again) == ("not_hold_holder", first)
    assert await world.campaigns.box_lease() == held


@pytest.mark.parametrize(
    ("ended_by", "holder"),
    [
        ("a takeover", "the deploy deploy-8 holds the box"),
        ("its release", "the squad holds the box"),
        ("its release, and the box taken anew", "the deploy deploy-7 holds the box"),
    ],
)
async def test_a_confirmed_hold_that_has_ended_is_not_answered_with_success_again(
    world, ended_by, holder
):
    """Bug caught: the request that took the box, sent again after the box went to somebody else, and
    answered from the log as held (#3848). The refusal says who has it, and changes nothing."""
    assert _take(world, "deploy-7", "t1").json()["lease"]["confirmed_at"] is not None
    if ended_by == "a takeover":
        assert _take(world, "deploy-8", "t2", supersedes="deploy-7").status_code == 200
    else:
        assert _give_back(world, "deploy-7", "r1").status_code == 200
    if ended_by.endswith("taken anew"):
        assert _take(world, "deploy-7", "t2").status_code == 200
    held, log = await world.campaigns.box_lease(), await world.campaigns.deploy_hold_log()

    status, code, details = _refusal(_take(world, "deploy-7", "t1"))

    assert (status, code) == (409, "DEPLOY_HOLD_REFUSED")
    assert (details["seq"], details["refusal"]) == (0, "not_hold_holder")
    assert [r.split(",")[0] for r in details["reasons"]] == [holder]
    assert await world.campaigns.box_lease() == held
    assert await world.campaigns.deploy_hold_log() == log


async def test_a_takeover_of_a_hold_nobody_confirmed_makes_the_reading_that_is_missing(world):
    """Bug caught: a second try of a deploy, which takes the hold over from the first and never reads
    the runs, so a request that was cut short is all it takes to deploy beside one."""
    world.box.runs_running_or_queued = _Readings((), ConnectionError("gone"), LATE)
    with pytest.raises(ConnectionError):
        _take(world, "deploy-7", "t1")

    refused = _refusal(_take(world, "deploy-8", "t2", supersedes="deploy-7"))

    assert (refused[2]["refusal"], refused[2]["reasons"]) == ("run_in_flight", ["run run_late"])
    assert (await world.campaigns.box_lease()).holder == "squad"


@pytest.mark.parametrize(
    ("first", "second", "answers", "holder"),
    [
        (LATE, (), (409, 409), "squad"),
        ((), LATE, (200, 200), "deploy"),
        (LATE, LATE, (409, 409), "squad"),
        ((), (), (200, 200), "deploy"),
    ],
    ids=["the first finds a run", "the second finds one", "both do", "neither does"],
)
async def test_two_requests_of_one_deploy_at_once_get_one_answer(
    world, first, second, answers, holder
):
    """Both have the box taken and neither has read again when the other does. Bugs caught: the one
    that found nothing told it holds a box that the other gave back; and a hold that one was told is
    confirmed, given back under it by the other."""
    app = world.client.app
    asking: ContextVar[str] = ContextVar("asking")
    both_in, first_done = asyncio.Event(), asyncio.Event()
    seen: list[str] = []

    async def read() -> tuple[str, ...]:
        """The first reading of each request finds nothing. The second waits until both are in, and
        the second request's until the first's answer is out."""
        name = asking.get()
        seen.append(name)
        if seen.count(name) == 1:
            return ()
        if sum(seen.count(n) == 2 for n in ("a", "b")) == 2:
            both_in.set()
        await both_in.wait()
        if name == "b":
            await first_done.wait()
        return first if name == "a" else second

    world.box.runs_running_or_queued = read

    async def ask(name: str) -> int:
        asking.set(name)
        change = {"deploy_id": "deploy-7", "overdue_at": OVERDUE, "reason": "a deploy"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://runtime"
        ) as client:
            answer = await client.post(URL, json=change | {"idempotency_key": name})
        if name == "a":
            first_done.set()
        return answer.status_code

    got = await asyncio.wait_for(asyncio.gather(ask("a"), ask("b")), timeout=20)

    assert tuple(got) == answers
    lease = await world.campaigns.box_lease()
    assert (lease.holder, lease.confirmed_at is not None) == (holder, holder == "deploy")


def test_a_deploy_that_holds_the_box_moves_with_runs_waiting_behind_it(world):
    """Bug caught: the second reading applied to a move, which gives the box to the very run that
    waits for the deploy to end."""
    assert _take(world, "deploy-7", "t1").status_code == 200
    world.box.runs = ("run_waiting",)
    assert _take(world, "deploy-7", "t2").json()["lease"]["holder"] == "deploy"
    over = _take(world, "deploy-8", "t3", supersedes="deploy-7")
    assert over.json()["lease"]["deploy_id"] == "deploy-8"
