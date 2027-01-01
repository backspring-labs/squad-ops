"""``/api/v1/box/engineering-session``: the host's side says that a session opens, and that it is over
(SIP-0120 §3.6; SIP-0109 §24fx; #3913). Entered at the HTTP surface as a deploy's hold is, with the
identity of the host's side."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from adapters.cycles import memory_campaign_registry
from squadops.auth.models import Role
from squadops.campaigns.models import CampaignState
from tests.unit.api.test_box_lease_routes import _World
from tests.unit.api.test_campaign_routes import _identity
from tests.unit.campaigns.builders import campaign, move, policy

pytestmark = pytest.mark.auth

URL = "/api/v1/box/engineering-session"


def _in(**more) -> str:
    return (datetime.now(UTC) + timedelta(**more)).isoformat()


@pytest.fixture
def world() -> _World:
    world = _World()
    world.identity = _identity(Role.ENGINEERING_HOST, user="host")
    return world


def _open(world, session_id: str, key: str, **more):
    body = {"session_id": session_id, "holder": "a builder", "ends_at": _in(hours=3),
            "reason": "a try", "idempotency_key": key} | more  # fmt: skip
    return world.client.post(URL, json=body)


def _close(world, session_id: str, key: str):
    return world.client.post(
        f"{URL}/close", json={"session_id": session_id, "reason": "done", "idempotency_key": key}
    )


def _read(world) -> dict:
    world.identity = _identity(Role.CAMPAIGN_TRIAGE, user="reader")
    body = world.client.get("/api/v1/box/lease").json()
    world.identity = _identity(Role.ENGINEERING_HOST, user="host")
    return body


def _refusal(response) -> tuple[int, str, dict]:
    error = response.json()["detail"]["error"]
    return response.status_code, error["code"], error["details"]


def _ends(body: dict) -> datetime:
    return datetime.fromisoformat(body["ends_at"])


def test_a_session_is_open_until_it_is_closed_and_every_change_is_kept(world):
    """Bugs caught: the host's row written as nobody's role; a retry opening a second session, or moving
    the end of the first; one host closing another's; a session that the box's reading doesn't show, or
    still shows once it is closed; and a change that reaches neither the log nor the security audit."""
    ends_at = _in(hours=3)
    opened = _open(world, "ses-1", "o1", ends_at=ends_at)
    retried = _open(world, "ses-1", "o1", ends_at=ends_at)
    under_another_key = _open(world, "ses-1", "o2", ends_at=ends_at)
    longer = _open(world, "ses-1", "o3", ends_at=_in(hours=4))
    another = _open(world, "ses-2", "o4")
    not_its = _close(world, "ses-2", "c1")
    while_open = _read(world)
    closed = _close(world, "ses-1", "c2")
    closed_again = _close(world, "ses-1", "c2")
    after = _read(world)

    assert opened.status_code == 200, opened.json()
    entry = opened.json()["entry"]
    assert entry == {
        "seq": 1, "operation": "open", "outcome": "applied", "session_id": "ses-1", "actor": "host",
        "actor_role": "engineering-host", "reason": "a try", "idempotency_key": "o1",
        "committed_at": entry["committed_at"], "holder": "a builder", "ends_at": entry["ends_at"],
        "refusal": None, "reasons": [],
    }  # fmt: skip
    session = {"session_id": "ses-1", "holder": "a builder", "opened_at": entry["committed_at"],
               "ends_at": entry["ends_at"]}  # fmt: skip
    assert _ends(session) == datetime.fromisoformat(ends_at)
    assert opened.json() == {"entry": entry, "replayed": False, "session": session}
    for again in (retried, under_another_key):
        assert again.json() == {"entry": entry, "replayed": True, "session": session}
    assert while_open["engineering_session"] == session
    for response, refusal in (
        (longer, "session_open"), (another, "session_open"), (not_its, "not_session_holder"),
    ):  # fmt: skip
        status, code, details = _refusal(response)
        assert (status, code, details["refusal"]) == (409, "ENGINEERING_SESSION_REFUSED", refusal)
        [said] = details["reasons"]
        assert said.startswith("the engineering session ses-1 is open: a builder has it since")
    assert (closed.status_code, closed.json()["session"]) == (200, None)
    assert (closed_again.json()["replayed"], closed_again.json()["entry"]["seq"]) == (True, 5)
    assert after["engineering_session"] is None
    assert [
        (e["seq"], e["operation"], e["session_id"], e["refusal"])
        for e in after["engineering_session_log"]
    ] == [
        (5, "close", "ses-1", None),
        (4, "close", "ses-2", "not_session_holder"),
        (3, "open", "ses-2", "session_open"),
        (2, "open", "ses-1", "session_open"),
        (1, "open", "ses-1", None),
    ]
    assert [(e.action, e.result, dict(e.metadata)["session_id"]) for e in world.audit.events] == [
        ("box.engineering_session_open", "success", "ses-1"),
        ("box.engineering_session_open", "denied", "ses-1"),
        ("box.engineering_session_open", "denied", "ses-2"),
        ("box.engineering_session_close", "denied", "ses-2"),
        ("box.engineering_session_close", "success", "ses-1"),
    ]


def test_a_session_whose_host_died_is_over_at_its_end_and_isnt_opened_again(world, monkeypatch):
    """Bugs caught: the box's reading showing a session past its end, or the next one refused for it; a
    key answered with the success of a session that has ended; the same session opened anew, which moves
    its end; and its return refused once it comes."""
    ends_at = _in(hours=3)
    assert _open(world, "ses-1", "o1", ends_at=ends_at).status_code == 200
    monkeypatch.setattr(memory_campaign_registry, "_now", lambda: datetime.fromisoformat(ends_at))

    assert _read(world)["engineering_session"] is None
    replayed = _refusal(_open(world, "ses-1", "o1", ends_at=ends_at))
    anew = _refusal(_open(world, "ses-1", "o2", ends_at=_in(hours=9)))
    returned = _close(world, "ses-1", "c1")
    following = _open(world, "ses-2", "o3", ends_at=_in(hours=9))

    assert (replayed[0], replayed[2]["refusal"], replayed[2]["seq"]) == (409, "session_over", 0)
    assert (anew[0], anew[2]["refusal"], anew[2]["seq"]) == (409, "session_over", 2)
    assert (returned.status_code, returned.json()["entry"]["seq"]) == (200, 3)
    assert following.json()["session"]["session_id"] == "ses-2"


@pytest.mark.parametrize(
    ("states", "reserved", "refused"),
    [
        ((), True, False),
        ((CampaignState.CALIBRATING,), True, True),
        ((CampaignState.CALIBRATING, CampaignState.LAUNCH_BLOCKED), True, True),
        ((CampaignState.CALIBRATING, CampaignState.PAUSED), True, False),
        ((CampaignState.CALIBRATING,), False, False),
    ],
    ids=["a draft", "running", "waiting to launch", "paused", "one that shares the engine"],
)
async def test_a_session_opens_beside_every_campaign_but_a_live_one_that_asks_for_the_engine(
    world, states, reserved, refused
):
    """Bugs caught: a session let in beside a counted Campaign; and one kept out by a Campaign that
    shares the engine, or by one that isn't running, when the squad's work is to go on beside it."""
    await world.campaigns.create_campaign(
        campaign("cmp_a", policy=policy(engine_reserved=reserved)),
        actor="o", actor_role="o", reason="r", idempotency_key="c",
    )  # fmt: skip
    for state in states:
        await world.campaigns.transition("cmp_a", move(state, f"to-{state}"))

    response = _open(world, "ses-1", "o1")

    assert response.status_code == (409 if refused else 200), response.json()
    if refused:
        assert _refusal(response)[2] == {
            "seq": 1, "refusal": "reserved_campaign_live",
            "reasons": [f"campaign cmp_a is {states[-1]} and asks for the engine to itself"],
        }  # fmt: skip


def test_a_deploy_keeps_a_session_out_and_a_session_keeps_no_deploy_out(world):
    """Bugs caught: a machine opened while the deploy replaces what runs beside it; and a deploy, or the
    operator's lease, that waits for a builder."""
    deploy = {"deploy_id": "deploy-7", "reason": "a deploy", "overdue_at": "2999-01-01T00:00:00Z"}

    def as_the_deploy(path: str, **body):
        world.identity = _identity(Role.DEPLOY_SERVICE, user="svc")
        response = world.client.post(f"/api/v1/box/deploy-hold{path}", json=body)
        world.identity = _identity(Role.ENGINEERING_HOST, user="host")
        return response.status_code

    assert as_the_deploy("", **deploy, idempotency_key="t1") == 200
    refused = _refusal(_open(world, "ses-1", "o1"))[2]
    given = {"deploy_id": "deploy-7", "reason": "verified", "idempotency_key": "r1"}
    assert as_the_deploy("/release", **given) == 200
    opened = _open(world, "ses-1", "o2")

    assert refused["refusal"] == "deploy_holds_the_box"
    assert refused["reasons"][0].startswith("the deploy deploy-7 holds the box, since")
    assert opened.status_code == 200, opened.json()
    assert as_the_deploy("", **deploy, idempotency_key="t2") == 200
    assert _read(world)["engineering_session"]["session_id"] == "ses-1"


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ({"ends_at": _in(seconds=-1)}, "a session's end is in the future"),
        ({"ends_at": _in(hours=13)}, "a session lasts 12 hours at most"),
        ({"ends_at": "2999-01-01T00:00:00"}, "timezone"),
        ({"ends_at": None}, "ends_at"),
        ({"holder": " "}, "holder"),
        ({"reason": "  "}, "reason"),
        ({"session_id": " "}, "session_id"),
        ({"renew": True}, "renew"),
    ],
    ids=["over already", "too long", "no zone", "no end", "nobody's", "no reason", "no id", "a renewal"],
)  # fmt: skip
async def test_a_session_that_isnt_one_is_refused_before_the_log(world, body, said):
    """Bugs caught: a session with no end, or one of days, which a counted Campaign would wait out; and
    an end read in the wrong zone."""
    response = _open(world, **({"session_id": "ses-1", "key": "o1"} | body))

    assert response.status_code == 422, response.json()
    assert said in response.text
    assert await world.campaigns.engineering_session_log() == []


@pytest.mark.parametrize(
    "role",
    [Role.ADMIN, Role.OPERATOR, Role.DEPLOY_SERVICE, Role.CAMPAIGN_SUPERVISOR, Role.AGENT, Role.WORKER],
)  # fmt: skip
async def test_only_the_hosts_side_says_that_a_session_opens_or_is_over(world, role):
    """Bug caught: the session closed on the record by somebody who can't see whether its machine is
    gone, so a counted Campaign launches beside it; or opened by the squad itself."""
    assert _open(world, "ses-1", "o1").status_code == 200
    world.identity = _identity(role, user="someone")

    assert [_open(world, "ses-2", "o2").status_code, _close(world, "ses-1", "c1").status_code] == [
        403, 403,
    ]  # fmt: skip
    assert len(await world.campaigns.engineering_session_log()) == 1
