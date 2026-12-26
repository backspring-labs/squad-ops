"""A counted Campaign has the inference engine to itself (SIP-0109 §24fv; #3541).

Entered where the runtime enters: the launcher's drain, the minute's sweep and a cycle's hearing,
with the real adapter, a real key file and an engine that reads it on each request.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from adapters.llm.engine_clients import create_engine_clients
from squadops.api.runtime import main as runtime_main
from squadops.campaigns.box_reading import BoxReader
from squadops.campaigns.engine_keeper import EngineKeeper
from squadops.campaigns.engine_reservation import readings, reservation, reservation_lines
from squadops.campaigns.launcher import CampaignLauncher
from squadops.campaigns.models import (
    CampaignOutcome,
    CampaignState,
    ControlOperation,
    CycleKind,
    LaunchRequest,
)
from tests.unit.campaigns.builders import campaign, cycle_for, move, policy
from tests.unit.campaigns.fake_engine import KEY_FILE, OTHER, SQUAD, SUPERVISOR, FakeEngine

pytestmark = [pytest.mark.domain_orchestration]

S = CampaignState
CID = "cmp_counted"


class _World:
    def __init__(self, engine: FakeEngine, *, provider="tensorfold", supervisor="seer") -> None:
        self.engine = engine
        self.campaigns = MemoryCampaignRegistry()
        self.cycles = MemoryCycleRegistry()
        self.running: list[tuple[str, str | None]] = []
        self.keeper = EngineKeeper(
            clients=create_engine_clients(
                provider, base_url=engine.url, api_key=SQUAD, key_file=engine.key_file
            ),
            supervisor=supervisor,
            campaigns=self.campaigns,
            running=self._running,
            actor="launcher",
            settle_s=0.05,
            poll_s=0.01,
        )
        self.launcher = CampaignLauncher(
            self.campaigns,
            self.cycles,
            self._build,
            actor="launcher",
            box_verdict=self.keeper.ready_for,
        )

    async def _running(self):
        return tuple(self.running)

    async def _build(self, intent):
        return cycle_for(intent)

    async def add(self, cid: str, *states: CampaignState, reserved: bool, intent=False) -> None:
        """A campaign walked through ``states``; ``intent`` leaves a launch pending in the last."""
        await self.campaigns.create_campaign(
            campaign(cid, policy=policy(engine_reserved=reserved, launch_blocked_attempts=2)),
            actor="o", actor_role="o", reason="r", idempotency_key=f"c-{cid}",
        )  # fmt: skip
        for i, state in enumerate(states):
            last = i == len(states) - 1
            launch = {"launch": LaunchRequest(CycleKind.INCREMENT)} if intent and last else {}
            await self.campaigns.transition(cid, move(state, f"{cid}-{i}", **launch))

    async def counted(self) -> None:
        await self.add(CID, S.CALIBRATING, S.AT_PROPOSAL, reserved=True, intent=True)

    async def go(self, cid: str, state: CampaignState, key: str, **more) -> None:
        await self.campaigns.transition(cid, move(state, key, **more))

    async def rows(self, cid: str = CID) -> list[dict]:
        return [e.binding for e in readings(await self.campaigns.control_log(cid))]

    async def blocked(self, cid: str = CID) -> dict | None:
        found = [
            e.binding
            for e in await self.campaigns.control_log(cid)
            if e.operation is ControlOperation.LAUNCH_BLOCKED
        ]
        return found[-1] if found else None

    async def record(self, cid: str = CID):
        """The readings added up as the evidence package's digest adds them."""
        return reservation(
            {"operation": e.operation, "outcome": e.outcome, "binding": e.binding}
            for e in await self.campaigns.control_log(cid)
        )

    def answered(self) -> dict[str, bool]:
        return {
            name: self.engine.ask(key) == 200
            for name, key in (("squad", SQUAD), ("supervisor", SUPERVISOR), ("other", OTHER))
        }


ALONE = {"squad": True, "supervisor": True, "other": False}
SHARED = {"squad": True, "supervisor": True, "other": True}


@pytest.fixture
def engine(tmp_path):
    keys = tmp_path / "keys.txt"
    keys.write_text(KEY_FILE)
    running = FakeEngine(keys)
    yield running
    running.close()


async def test_a_launch_waits_for_the_engine_to_refuse_everybody_else_and_records_whom_it_served(
    engine,
):
    """The design's whole path. Bugs caught: a cycle launched while another client is still
    answered; the supervisor shut out with the rest; a record that counts the runtime's own
    questions as somebody's refused requests; and the other client left out after the end."""
    world = _World(engine)
    await world.counted()
    engine.ask(OTHER)  # served before the campaign had the engine: not on its record

    [launched] = await world.launcher.drain()

    assert world.answered() == ALONE  # one reply each to the squad and supervisor, one refusal
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), launched.cycle_id)
    await world.go(CID, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)
    assert engine.ask(OTHER) == 401  # still off until the sweep

    await world.keeper.settle()

    assert world.answered() == SHARED
    rows = await world.rows()
    assert [(r["at"], r["held"]) for r in rows] == [
        ("launch", True), ("cycle_ended", True), ("given_back", False),
    ]  # fmt: skip
    assert rows[1]["cycle_id"] == launched.cycle_id
    record = await world.record()
    assert (record.supervisor, record.others, record.refused, record.times) == (1, 0, 2, 1)
    assert "gull" not in str(rows) and "seer" not in str(rows)


async def test_a_campaign_that_doesnt_ask_runs_beside_every_client_and_writes_nothing(engine):
    """§24cu, unchanged. Bug caught: every Campaign shutting the operator's clients out."""
    world = _World(engine)
    await world.add(CID, S.CALIBRATING, S.AT_PROPOSAL, reserved=False, intent=True)

    [launched] = await world.launcher.drain()
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), launched.cycle_id)
    await world.keeper.settle()

    assert world.answered() == SHARED
    assert await world.rows() == []


@pytest.mark.parametrize(
    ("keys", "made", "reason"),
    [
        (KEY_FILE, {"provider": "ollama"}, "this deploy's engine (ollama) can't answer some"),
        (KEY_FILE, {"supervisor": None}, "the deploy names no supervisor"),
        (KEY_FILE, {"supervisor": "nobody"}, "has no line for the client that"),
        (KEY_FILE.replace(" \tgull", "gull"), {}, "line 3 of the engine's key file can't be"),
        (KEY_FILE.replace(" \tgull: ", ""), {}, "line 3 of the engine's key file can't be"),
        (KEY_FILE.replace(SQUAD, "rotated"), {}, "no line with the squad's own key"),
    ],
    ids=["ollama", "no-supervisor", "a-misspelt-one", "a-plain-line", "no-label", "no-own-line"],
)
async def test_a_launch_waits_with_the_reason_when_the_engine_cant_be_reserved(
    engine, keys, made, reason
):
    """Bugs caught: a counted Campaign launched on an engine that serves everybody; and a reason
    that names a client by its label, on a record that gets published."""
    engine.key_file.write_text(keys)
    world = _World(engine, **made)
    await world.counted()

    assert await world.launcher.drain() == []

    row = await world.blocked()
    assert row["refusal"] == "engine_not_reserved" and row["attempt"] == 1
    assert reason in " ".join(row["reasons"])
    assert "seer" not in str(row) and "gull" not in str(row)
    assert await world.rows() == []


async def test_a_launch_waits_while_the_engine_still_answers_a_client_or_serves_an_old_request(
    engine,
):
    """Bugs caught: a switch believed because the file changed, on an engine that reads another
    file; and a reply that began before the switch running on into the counted window."""
    world = _World(engine)
    await world.counted()
    engine.deaf_to = {"gull"}
    await world.launcher.drain()
    assert "still answers the client on line 3" in " ".join((await world.blocked())["reasons"])

    engine.deaf_to, engine.in_flight = set(), 1
    counted = await world.campaigns.get_campaign(CID)
    assert "still serving 1 request" in " ".join((await world.keeper.ready_for(counted)).reasons)

    engine.in_flight = 0
    assert (await world.keeper.ready_for(counted)).allowed

    # From here a request in flight is the squad's or the supervisor's own, and stops nothing.
    engine.in_flight = 1
    assert (await world.keeper.ready_for(counted)).allowed


async def test_a_running_cycle_or_a_live_campaign_beside_it_holds_the_first_launch(engine):
    """Bugs caught: the counted Campaign launched beside a cycle outside it, or beside another
    Campaign; its own run counted as somebody else's; and two Campaigns that wait for each other
    for good, since one in ``launch_blocked`` is live too."""
    world = _World(engine)
    await world.add("cmp_first", S.CALIBRATING, reserved=False)
    await world.counted()
    world.running = [("run_hand", None), ("run_first", "cmp_first"), ("run_own", CID)]

    await world.launcher.drain()

    assert (await world.blocked())["reasons"] == [
        "run run_hand is running",
        "run run_first is running",
        "campaign cmp_first is calibrating",
    ]
    world.running = []
    await world.go(
        "cmp_first", S.LAUNCH_BLOCKED, "waits", operation=ControlOperation.LAUNCH_BLOCKED
    )
    assert (await world.keeper.ready_for(await world.campaigns.get_campaign(CID))).allowed


async def test_a_pause_gives_the_engine_back_and_a_resume_takes_it_again(engine):
    """Bugs caught: the operator's clients shut out for as long as a Campaign stays paused; what
    they were served meanwhile counted against the Campaign; and a Campaign that goes on without the
    engine because nothing was launched."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    await world.go(CID, S.PAUSED, "pause", operation=ControlOperation.PAUSE)
    await world.keeper.settle()
    assert world.answered() == SHARED

    await world.go(CID, S.AT_PROPOSAL, "resume", operation=ControlOperation.RESUME)
    await world.keeper.settle()

    assert world.answered() == ALONE
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")
    assert [r["at"] for r in await world.rows()] == [
        "launch", "given_back", "taken_back", "cycle_ended",
    ]  # fmt: skip
    record = await world.record()
    assert (record.others, record.times, record.held) == (0, 2, True)


async def test_a_resume_beside_another_campaign_doesnt_have_the_engine_and_the_record_says_so(
    engine,
):
    """Bug caught: a Campaign resumed beside another one recorded as having the engine alone."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    await world.go(CID, S.PAUSED, "pause", operation=ControlOperation.PAUSE)
    await world.keeper.settle()
    await world.add("cmp_other", S.CALIBRATING, reserved=False)
    await world.go(CID, S.AT_PROPOSAL, "resume", operation=ControlOperation.RESUME)

    await world.keeper.settle()
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")

    assert [r["held"] for r in await world.rows()] == [True, False, False]
    assert (await world.record()).without == ("cyc_1",)


async def test_a_client_added_meanwhile_is_switched_off_by_the_next_sweep(engine):
    """Bug caught: the clients to refuse remembered from the launch instead of read again."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    with engine.key_file.open("a") as keys:
        keys.write(" \tlate: k-late-4444\n")
    assert engine.ask("k-late-4444") == 200

    await world.keeper.settle()

    assert engine.ask("k-late-4444") == 401
    assert world.answered() == ALONE


async def test_an_engine_that_starts_again_is_written_down_and_its_new_counts_are_kept(engine):
    """Bugs caught: counts that start from nothing read as a negative number of replies; and a
    restart nobody can see in the record. The clients stay off across it: the file says so."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    for _ in range(3):
        engine.ask(SUPERVISOR)
    await world.keeper.settle()  # no restart: writes nothing, and has seen those three
    assert [r["at"] for r in await world.rows()] == ["launch"]

    engine.restart()
    assert engine.ask(OTHER) == 401
    await world.keeper.settle()
    engine.ask(SUPERVISOR)
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")

    assert [r["at"] for r in await world.rows()] == ["launch", "engine_restarted", "cycle_ended"]
    record = await world.record()
    assert (record.restarts, record.supervisor, record.refused) == (1, 4, 1)


async def test_the_next_campaign_starts_from_counts_of_its_own(engine):
    """Bug caught: an engine that started again while nobody had it, written on the next Campaign's
    record as a restart it never lived through."""
    world = _World(engine)
    await world.counted()
    engine.ask(SUPERVISOR)
    await world.launcher.drain()
    await world.go(CID, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)
    await world.keeper.settle()
    engine.restart()

    await world.add("cmp_second", S.CALIBRATING, S.AT_PROPOSAL, reserved=True, intent=True)
    await world.launcher.drain()

    assert [(r["at"], r["restarted"]) for r in await world.rows("cmp_second")] == [
        ("launch", False)
    ]


async def test_the_runtimes_own_questions_arent_told_as_somebodys_refused_requests(engine):
    """The engine counts them under one name with everybody's. Bug caught: a record that shows a
    client knocking on the engine when only the runtime had asked whether it would be refused."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    assert (await world.keeper.ready_for(await world.campaigns.get_campaign(CID))).allowed  # again
    assert engine.ask(OTHER) == 401

    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")

    [launch, ended] = await world.rows()
    assert ended["served"]["refused"] - launch["served"]["refused"] == 2
    assert (ended["asked"], (await world.record()).refused) == (1, 1)


async def test_a_reading_the_engine_didnt_give_is_a_row_that_says_so(engine):
    """Bug caught: a cycle whose end couldn't be read missing from the record without a word, or
    stopping the Campaign's next step."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    engine.down = True

    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")  # re-heard

    [_, row] = await world.rows()
    assert (row["served"], row["held"]) == (None, True)
    assert "answered 500" in row["unread"]
    engine.down = False
    engine.ask(SUPERVISOR)
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_2")
    record = await world.record()
    assert (record.unread, record.supervisor) == (1, 1)  # the next reading spans the gap


async def test_nothing_else_is_launched_beside_it_and_a_campaign_waits_without_an_attempt(engine):
    """Read by the box reader every launch path asks. Bugs caught: a cycle started by hand beside a
    counted Campaign, which has been possible; a second Campaign launched beside it, or escalated
    for waiting; and the one that was already running stopped by one that only asks."""
    world = _World(engine)
    await world.counted()
    box = BoxReader(
        campaigns=world.campaigns, engines={}, project_registry=None, cycle_registry=None,
        deploy_registry=SimpleNamespace(latest=AsyncMock(return_value=None)),
    )  # fmt: skip

    async def refusals():
        found = [(await box.verdict(cid)).refusal for cid in (None, "cmp_second", CID)]
        return [str(refusal) if refusal else None for refusal in found]

    assert await refusals() == ["engine_reserved", None, None]  # it asks, and hasn't got it yet
    await world.launcher.drain()
    assert await refusals() == ["engine_reserved", "engine_reserved", None]

    await world.add("cmp_second", S.CALIBRATING, S.AT_PROPOSAL, reserved=False, intent=True)
    second = CampaignLauncher(
        world.campaigns, world.cycles, world._build, actor="l",
        box_verdict=lambda c: box.verdict(c.campaign_id),
    )  # fmt: skip
    assert await second.drain() == []
    row = await world.blocked("cmp_second")
    assert (row["refusal"], row["attempt"]) == ("engine_reserved", 0)
    assert row["reasons"] == [f"the engine is reserved for campaign {CID}"]

    await world.go(CID, S.PAUSED, "pause", operation=ControlOperation.PAUSE)
    assert await refusals() == [None, None, None]


async def test_the_minutes_sweep_gives_the_engine_back_before_it_retries_what_waited(
    engine, monkeypatch
):
    """Entered at the runtime's sweep, with its launch gate. Bugs caught: an engine never given back
    because nothing calls the keeper; and a campaign that waited for it left for another minute."""
    world = _World(engine)
    await world.counted()
    box = BoxReader(
        campaigns=world.campaigns, engines={}, project_registry=None, cycle_registry=None,
        deploy_registry=SimpleNamespace(latest=AsyncMock(return_value=None)),
    )  # fmt: skip
    state = SimpleNamespace(box_reader=box, engine_keeper=world.keeper, campaign_progress=None)
    gate = partial(runtime_main._launch_gate, state)
    assert (await gate(await world.campaigns.get_campaign(CID))).allowed
    await world.add("cmp_second", S.CALIBRATING, S.AT_PROPOSAL, reserved=True, intent=True)
    waiting = CampaignLauncher(
        world.campaigns, world.cycles, world._build, actor="l", box_verdict=gate
    )
    await waiting.drain()
    assert (await world.blocked("cmp_second"))["refusal"] == "engine_reserved"
    await world.go(CID, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)

    async def retry():
        state.retried = await waiting.retry_blocked(datetime.now(UTC))

    state.campaign_launch = SimpleNamespace(retry_blocked=retry)
    slept = AsyncMock(side_effect=[None, asyncio.CancelledError()])
    with monkeypatch.context() as patched, pytest.raises(asyncio.CancelledError):
        patched.setattr(runtime_main, "asyncio", SimpleNamespace(sleep=slept))
        await runtime_main._sweep_campaigns(state)

    assert [r["at"] for r in await world.rows()] == ["launch", "given_back"]
    assert [e.operation for e in state.retried] == [ControlOperation.LAUNCH_UNBLOCKED]
    assert world.answered() == ALONE  # the second campaign's now


@pytest.mark.parametrize(
    ("served", "says"),
    [
        ({"others": 0}, "none to anybody else"),
        ({"others": 2}, "**2 to somebody else**"),
    ],
)
def test_the_digest_says_whom_the_engine_served(served, says):
    """The package's own section, from its rows alone. Bug caught: a reply to somebody else that
    only the rows hold."""

    def row(at, held, **counted):
        counts = {"squad": 5, "supervisor": 1, "others": 0, "refused": 3, "generated": 9, **counted}
        return {
            "operation": "engine_reading",
            "outcome": "applied",
            "binding": {
                "at": at, "held": held, "served": counts, "asked": 0, "restarted": False, "beside": [],
            },
        }  # fmt: skip

    rows = [row("launch", True), row("given_back", False, squad=7, refused=4, **served)]
    lines = "\n".join(reservation_lines({"engine_reserved": True}, rows))

    assert f"2 to the squad, 0 to the supervisor, {says}" in lines
    assert "requests refused meanwhile: 1" in lines
    assert reservation_lines({}, rows) == []
    assert "never had it" in reservation_lines({"engine_reserved": True}, [])[0]
