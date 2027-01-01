"""An engineering session beside the box: its rules, and what waits for it (SIP-0120 §3.6; SIP-0109
§24fx; #3913).

What a launch does beside one is entered where the runtime enters: the launcher's drain and its sweep,
through the runtime's own launch gate, over the registry that the runtime gives them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from adapters.cycles import memory_campaign_registry
from squadops.campaigns.box import BoxLease, LeaseHolder
from squadops.campaigns.engineering_session import (
    EngineeringSession,
    EngineeringSessionChange,
    EngineeringSessionEntry,
    EngineeringSessionOperation,
    EngineeringSessionRefused,
    open_session,
    replayed,
    session_entry,
    session_refusal,
    wrong_end,
)
from squadops.campaigns.launcher import CampaignLauncher
from squadops.campaigns.models import CampaignState, ControlOperation
from squadops.campaigns.projection import ProjectingCampaignRegistry
from tests.unit.campaigns.builders import campaign, policy
from tests.unit.campaigns.test_engine_keeper import CID, OTHER, _World, engine  # noqa: F401

pytestmark = [pytest.mark.domain_orchestration]

S = CampaignState
NOW = datetime(2026, 12, 29, 15, 0, tzinfo=UTC)
OPENED = NOW - timedelta(hours=2)
ENDS = NOW + timedelta(hours=3)
DEPLOYS = BoxLease(LeaseHolder.DEPLOY, "svc", OPENED, deploy_id="deploy-7", overdue_at=ENDS)
OPERATORS = BoxLease(LeaseHolder.OPERATOR, "ada", OPENED, expires_at=ENDS)
COUNTED = campaign("cmp_counted", policy=policy(engine_reserved=True), state=S.LAUNCH_BLOCKED)


def opening(session_id="ses-1", key="k", *, ends_at=ENDS, holder="a builder", reason="a try"):
    return EngineeringSessionChange(
        operation=EngineeringSessionOperation.OPEN, session_id=session_id, actor="host",
        actor_role="engineering-host", reason=reason, idempotency_key=key, holder=holder,
        ends_at=ends_at,
    )  # fmt: skip


def closing(session_id="ses-1", key="c"):
    return EngineeringSessionChange(
        operation=EngineeringSessionOperation.CLOSE, session_id=session_id, actor="host",
        actor_role="engineering-host", reason="done", idempotency_key=key,
    )  # fmt: skip


def _row(change: EngineeringSessionChange) -> EngineeringSessionEntry:
    return session_entry(change, 1, OPENED)


FIRST = EngineeringSession("ses-1", "a builder", OPENED, ENDS)
SAID = (
    "the engineering session ses-1 is open: a builder has it since 2026-12-29 13:00:00Z and until "
    "2026-12-29 18:00:00Z"
)


@pytest.mark.parametrize(
    ("change", "found", "refusal", "read"),
    [
        (opening(), {}, None, ()),
        (opening(), {"lease": OPERATORS}, None, ()),
        (opening("ses-2"), {"current": FIRST}, "session_open", (SAID,)),
        (
            opening(ends_at=ENDS + timedelta(hours=1)),
            {"current": FIRST, "opened": _row(opening())},
            "session_open",
            (SAID,),
        ),
        (
            opening(),
            {"opened": _row(opening())},
            "session_over",
            (
                "the engineering session ses-1 was opened 2026-12-29 13:00:00Z and is over: another is "
                "opened under an id of its own",
            ),
        ),
        (
            opening(),
            {"reserving": [COUNTED]},
            "reserved_campaign_live",
            ("campaign cmp_counted is launch_blocked and asks for the engine to itself",),
        ),
        (
            opening(),
            {"lease": DEPLOYS},
            "deploy_holds_the_box",
            (
                "the deploy deploy-7 holds the box, since 2026-12-29 13:00:00Z and until the deploy "
                "service gives it back",
            ),
        ),
        (closing(), {"current": FIRST}, None, ()),
        (closing(), {"reserving": [COUNTED], "lease": DEPLOYS, "current": FIRST}, None, ()),
        (closing(), {"opened": _row(opening())}, None, ()),
        (closing("ses-0"), {"current": FIRST}, "not_session_holder", (SAID,)),
    ],
    ids=[
        "nobody in the way",
        "beside an operator's lease",
        "beside another session",
        "its own, with a later end",
        "one that is over, again",
        "beside a campaign that still waits for the engine",
        "under a deploy",
        "closed",
        "closed beside a campaign that waits and a deploy",
        "closed after its end",
        "another's closed",
    ],
)
def test_who_may_open_and_close_a_session(change, found, refusal, read):
    """Bugs caught: two sessions at once; an end moved by asking again, or by opening the same session
    anew once it is over; a session let in beside a counted Campaign or a deploy; a close refused for
    what is none of its business, so the Campaign behind it waits on; and one that ends another's."""
    facts = {"current": None, "opened": None, "lease": None, "reserving": []} | found

    refused, reasons = session_refusal(
        change, facts.pop("current"), facts.pop("opened"), NOW, **facts
    )

    assert (str(refused) if refused else None, reasons) == (refusal, read)


@pytest.mark.parametrize(
    ("last", "is_open"),
    [
        (None, False),
        (_row(opening(ends_at=NOW + timedelta(seconds=1))), True),
        (_row(opening(ends_at=NOW)), False),
        (_row(closing()), False),
    ],
    ids=["none yet", "a second before its end", "at its end", "closed"],
)
def test_a_session_is_over_at_its_end_and_not_a_moment_later(last, is_open):
    """Bug caught: a session whose host died with it open read as open past its end, so a counted
    Campaign never launches again."""
    found = open_session(last, NOW)

    assert (found is not None) is is_open
    if found is not None:
        assert (found.opened_at, found.ends_at) == (OPENED, NOW + timedelta(seconds=1))


@pytest.mark.parametrize(
    ("ends_at", "wrong"),
    [
        (NOW, "a session's end is in the future"),
        (NOW - timedelta(days=1), "a session's end is in the future"),
        (NOW + timedelta(seconds=1), None),
        (NOW + timedelta(hours=12), None),
        (NOW + timedelta(hours=12, seconds=1), "a session lasts 12 hours at most"),
    ],
)
def test_a_session_ends_within_twelve_hours(ends_at, wrong):
    assert wrong_end(ends_at, NOW) == wrong


@pytest.mark.parametrize(
    ("prior", "change", "current", "opened", "answer"),
    [
        (None, opening(), None, None, None),
        (_row(opening()), opening(), FIRST, _row(opening()), "the row that opened it"),
        (None, opening(key="k2", reason="again"), FIRST, _row(opening()), "the row that opened it"),
        (None, opening(key="k2", ends_at=NOW), FIRST, _row(opening()), None),
        (None, opening(key="k2", holder="another"), FIRST, _row(opening()), None),
        (_row(opening()), opening(ends_at=NOW), FIRST, _row(opening()), "conflicting_idempotency_key"),
        (_row(opening()), opening(), None, _row(opening()), "session_over"),
        (_row(closing()), closing(), None, _row(opening()), "the row that closed it"),
        (_row(closing()), closing(), FIRST, None, "the row that closed it"),
    ],
    ids=[
        "nothing before",
        "its key again",
        "the same session under another key",
        "under another key, with another end",
        "under another key, for somebody else",
        "its key with another end",
        "its key after the session ended",
        "a close's key again",
        "a close's key beside a later session",
    ],
)  # fmt: skip
def test_what_was_asked_before_is_answered_only_while_it_is_still_so(
    prior, change, current, opened, answer
):
    """Bugs caught: an open answered from its row once the session is over, so its machine goes on beside
    a counted Campaign (#3848's fault, in a deploy's hold); and a request for a later end answered with
    success, which the host would take for a yes."""
    if answer in ("conflicting_idempotency_key", "session_over"):
        with pytest.raises(EngineeringSessionRefused) as refused:
            replayed(prior, change, current, opened, NOW)
        assert (refused.value.entry.seq, str(refused.value.entry.refusal)) == (0, answer)
        return

    found = replayed(prior, change, current, opened, NOW)

    if answer is None:
        assert found is None
    else:
        expected = prior if answer == "the row that closed it" else opened
        assert (found.entry, found.replayed, found.session) == (expected, True, current)


@pytest.mark.parametrize(
    "fields",
    [
        {"operation": "open", "holder": "a builder"},
        {"operation": "open", "ends_at": ENDS},
        {"operation": "open", "ends_at": ENDS, "holder": " "},
        {"operation": "close", "ends_at": ENDS},
        {"operation": "close", "holder": "a builder"},
        {"operation": "close", "reason": " "},
        {"operation": "close", "session_id": " "},
    ],
    ids=[
        "no end", "nobody's", "a blank holder", "a close with an end", "a close with a holder",
        "no reason", "no session",
    ],
)  # fmt: skip
def test_a_change_that_says_too_little_or_too_much_is_no_change(fields):
    """Bug caught: a change the log's own constraints refuse, found only at the database."""
    asked = {"session_id": "ses-1", "actor": "a", "actor_role": "r", "reason": "why"} | fields
    with pytest.raises(ValueError):
        EngineeringSessionChange(
            idempotency_key="k", **(asked | {"operation": EngineeringSessionOperation(asked["operation"])})
        )  # fmt: skip


# --- what waits for a session, and what doesn't ---------------------------------------------------


@pytest.fixture
def world(engine) -> _World:  # noqa: F811 — the fixture, by its name
    """The runtime's launch path over the registry it is given: the one that projects its rows."""
    world = _World(engine)
    world.campaigns = ProjectingCampaignRegistry(
        world.campaigns, audit=MagicMock(), events=MagicMock()
    )
    world.start_the_runtime()
    return world


async def _open(world, session_id="ses-1", key="k", *, hours=3):
    return await world.campaigns.change_engineering_session(
        opening(session_id, key, ends_at=datetime.now(UTC) + timedelta(hours=hours))
    )


def _later(monkeypatch, **more) -> None:
    """The registry's clock, moved on."""
    monkeypatch.setattr(
        memory_campaign_registry, "_now", lambda: datetime.now(UTC) + timedelta(**more)
    )


async def _blocked(world, cid: str = CID) -> list[dict]:
    return [
        e.binding
        for e in await world.campaigns.control_log(cid)
        if e.operation is ControlOperation.LAUNCH_BLOCKED
    ]


@pytest.mark.parametrize("ended_by", ["its close", "its end"])
async def test_a_counted_campaign_waits_out_a_session_and_goes_on_by_itself(
    world, monkeypatch, ended_by
):
    """Two attempts escalate this Campaign. Bugs caught: a counted Campaign launched beside a builder's
    machine; one that spends its attempts on a session and escalates, or writes a row a minute while it
    waits; a row that names neither the session nor its end; and a session that ended by its time alone
    waited for until somebody closes it."""
    opened = (await _open(world)).session
    await world.counted()

    assert await world.launcher.drain() == []
    for hours in (1, 2):
        assert await world.launcher.retry_blocked(datetime.now(UTC) + timedelta(hours=hours)) == []

    [row] = await _blocked(world)
    assert (row["refusal"], row["attempt"]) == ("engineering_session_open", 0)
    assert row["reasons"] == [
        f"the engineering session ses-1 is open: a builder has it since "
        f"{opened.opened_at:%Y-%m-%d %H:%M:%SZ} and until {opened.ends_at:%Y-%m-%d %H:%M:%SZ}"
    ]
    if ended_by == "its close":
        await world.campaigns.change_engineering_session(closing())
    else:
        _later(monkeypatch, hours=3)
    [unblocked] = await world.launcher.retry_blocked(datetime.now(UTC))
    assert unblocked.operation is ControlOperation.LAUNCH_UNBLOCKED
    [launched] = await world.launcher.drain()
    assert launched.created


async def test_a_session_is_read_before_the_box_so_that_waiting_for_it_spends_nothing(world):
    """Bug caught: a builder's model resident while the session lasts read first, which spends the
    Campaign's attempts on a box it isn't waiting for, and escalates it overnight."""
    await _open(world)
    await world.counted()

    async def a_strangers_model():
        raise AssertionError("the engines were read for a launch that waits for a session")

    world.box.snapshot = a_strangers_model

    await world.launcher.drain()

    assert [r["refusal"] for r in await _blocked(world)] == ["engineering_session_open"]


async def test_nobody_else_waits_for_a_session(world):
    """Bugs caught: an ordinary Campaign's launch, its run, or a cycle started by hand refused for a
    builder's session, which would stop the squad's work for as long as somebody tries something."""
    await world.add("cmp_plain", S.CALIBRATING, S.AT_PROPOSAL, reserved=False, intent=True)
    await _open(world)

    [launched] = await world.launcher.drain()

    assert launched.created and await _blocked(world, "cmp_plain") == []
    assert (await world.box.verdict("cmp_plain")).allowed
    assert (await world.box.verdict(None)).allowed


async def test_a_session_and_a_live_counted_campaign_refuse_each_other_whoever_came_first(world):
    """Bugs caught: a session let in beside a counted Campaign that runs, or beside one that waits behind
    an earlier session, which would then wait for one after another for good."""
    await _open(world, "ses-1", "k1")
    await world.counted()
    await world.launcher.drain()
    await world.campaigns.change_engineering_session(closing("ses-1", "c1"))

    with pytest.raises(EngineeringSessionRefused) as waiting:
        await _open(world, "ses-2", "k2")
    await world.launcher.retry_blocked(datetime.now(UTC))
    [_launched] = await world.launcher.drain()
    with pytest.raises(EngineeringSessionRefused) as running:
        await _open(world, "ses-2", "k3")
    await world.pause(CID, "pause")
    paused = await _open(world, "ses-2", "k4")

    assert [str(r.value.entry.refusal) for r in (waiting, running)] == [
        "reserved_campaign_live"
    ] * 2
    assert waiting.value.entry.reasons == (
        f"campaign {CID} is launch_blocked and asks for the engine to itself",
    )
    assert paused.session.session_id == "ses-2"


async def test_a_campaign_resumed_beside_a_session_hasnt_the_engine_until_the_session_ends(world):
    """A session may be opened while the Campaign is paused, with a cycle still going. Bugs caught: the
    sweep giving the engine back to the resumed Campaign beside a builder's machine, so that its record
    says it was alone; its queued run started there; and its next launch."""
    await world.counted()
    await world.launcher.drain()
    await world.pause(CID, "pause")
    await world.keeper.settle()
    await _open(world)
    await world.resume(CID, "resume")

    await world.keeper.settle()

    assert [(r["at"], r["held"]) for r in await world.rows()] == [
        ("launch", True), ("given_back", False),
    ]  # fmt: skip
    # The verdict a queued run's start asks (``RunAdmission.await_box``), and the launch's own gate.
    assert str((await world.box.verdict(CID)).refusal) == "engineering_session_open"
    assert await world.allowed(CID) == {CID: False}

    await world.campaigns.change_engineering_session(closing())
    await world.keeper.settle()

    assert [(r["at"], r["held"]) for r in await world.rows()][2:] == [("taken_back", True)]


async def test_a_session_let_in_while_the_launch_was_being_checked_is_found_before_the_cycle(world):
    """The Campaign is stopped and goes on between the box's reading and the engine's. Bug caught: a
    launch that had read no session a moment before, and so launches beside one."""
    await world.counted()
    read = world.box.verdict

    async def then_a_session(campaign_id):
        verdict = await read(campaign_id)
        await world.pause(CID, "pause")
        await _open(world)
        await world.resume(CID, "resume")
        return verdict

    launcher = CampaignLauncher(
        world.campaigns, world.cycles, world._build, actor="launcher",
        box_verdict=_gate(SimpleNamespace(verdict=then_a_session), world.keeper),
    )  # fmt: skip

    assert await launcher.drain() == []

    [row] = await _blocked(world)
    assert (row["refusal"], row["attempt"]) == ("engineering_session_open", 0)


def _gate(box, keeper):
    from functools import partial

    from squadops.api.runtime import main as runtime_main

    return partial(runtime_main._launch_gate, SimpleNamespace(box_reader=box, engine_keeper=keeper))
