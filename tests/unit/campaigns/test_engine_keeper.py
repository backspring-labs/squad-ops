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
from squadops.campaigns.engine_reservation import (
    Exclusivity,
    ReadingAt,
    Served,
    reading,
    readings,
    reservation,
    reservation_lines,
)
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
        self._made = (provider, supervisor)
        self.start_the_runtime()

    def start_the_runtime(self) -> None:
        """The runtime's part as a new process makes it: nothing remembered but the registry."""
        provider, supervisor = self._made
        self.keeper = EngineKeeper(
            clients=create_engine_clients(
                provider,
                base_url=self.engine.url,
                api_key=SQUAD,
                key_file=self.engine.key_file,
            ),
            supervisor=supervisor,
            campaigns=self.campaigns,
            running=self._running,
            actor="launcher",
            settle_s=0.05,
            poll_s=0.01,
        )
        self.box = BoxReader(
            campaigns=self.campaigns, engines={}, cycle_registry=None,
            deploy_registry=SimpleNamespace(latest=AsyncMock(return_value=None)),
        )  # fmt: skip
        self.gate = partial(
            runtime_main._launch_gate,
            SimpleNamespace(box_reader=self.box, engine_keeper=self.keeper),
        )
        self.launcher = CampaignLauncher(
            self.campaigns, self.cycles, self._build, actor="launcher", box_verdict=self.gate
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

    async def _package_rows(self, cid: str) -> list[dict]:
        return [
            {"operation": e.operation, "outcome": e.outcome, "binding": e.binding}
            for e in await self.campaigns.control_log(cid)
        ]

    async def record(self, cid: str = CID):
        """The readings added up as the evidence package's digest adds them."""
        ended = (await self.campaigns.get_campaign(cid)).state is S.COMPLETED
        return reservation(await self._package_rows(cid), ended=ended)

    async def digest(self, cid: str = CID) -> str:
        state = (await self.campaigns.get_campaign(cid)).state
        doc = {"policy": {"engine_reserved": True}, "state": state}
        return "\n".join(reservation_lines(doc, await self._package_rows(cid)))

    async def allowed(self, *cids: str) -> dict[str, bool]:
        """Whether each campaign's next launch goes ahead now, asked where the runtime asks."""
        found = {}
        for cid in cids:
            found[cid] = (await self.gate(await self.campaigns.get_campaign(cid))).allowed
        return found

    async def pause(self, cid: str, key: str) -> None:
        await self.go(cid, S.PAUSED, key, operation=ControlOperation.PAUSE)

    async def resume(self, cid: str, key: str) -> None:
        await self.go(cid, S.AT_PROPOSAL, key, operation=ControlOperation.RESUME)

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
    assert record.exclusivity is Exclusivity.DEMONSTRATED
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
    assert (record.others, record.times) == (0, 2)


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
    record = await world.record()
    assert (record.without, record.exclusivity) == (("cyc_1",), Exclusivity.INDETERMINATE)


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
    await world.go(CID, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)
    await world.keeper.settle()
    record = await world.record()
    assert record.exclusivity is Exclusivity.INDETERMINATE
    assert ["started again 1 time" in doubt for doubt in record.doubts] == [True]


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

    async def refusals():
        found = [(await world.box.verdict(cid)).refusal for cid in (None, "cmp_second", CID)]
        return [str(refusal) if refusal else None for refusal in found]

    assert await refusals() == ["engine_reserved", None, None]  # it asks, and hasn't got it yet
    await world.launcher.drain()
    assert await refusals() == ["engine_reserved", "engine_reserved", None]

    await world.add("cmp_second", S.CALIBRATING, S.AT_PROPOSAL, reserved=False, intent=True)
    second = CampaignLauncher(
        world.campaigns, world.cycles, world._build, actor="l",
        box_verdict=lambda c: world.box.verdict(c.campaign_id),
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
    state = SimpleNamespace(engine_keeper=world.keeper, campaign_progress=None)
    gate = world.gate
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


# One Campaign at a time, whatever happens between two sweeps (the outside review, 2026-12-26).

SECOND = "cmp_second"


async def _paused_and_overtaken(world) -> None:
    """A gets the engine and pauses. B gets it. A goes on. No sweep has run."""
    await world.counted()
    await world.launcher.drain()
    await world.pause(CID, "pause")
    await world.add(SECOND, S.CALIBRATING, S.AT_PROPOSAL, reserved=True, intent=True)
    await world.launcher.drain()
    await world.resume(CID, "resume")


@pytest.mark.parametrize("asks_first", [CID, SECOND])
@pytest.mark.parametrize("sweeps", [0, 1, 3])
@pytest.mark.parametrize("restarted", [False, True], ids=["one-process", "a-restart"])
async def test_of_two_campaigns_one_has_the_engine_whichever_went_on_before_the_sweep(
    engine, asks_first, sweeps, restarted
):
    """Bugs caught: a paused Campaign's last reading still read as having the engine once it goes on,
    so that two have it and each refuses the other for good; the one that has it changed by who asks
    first, by a sweep or by a restart; and the second never let in after the first has ended."""
    world = _World(engine)
    await _paused_and_overtaken(world)
    if restarted:
        world.start_the_runtime()

    for _ in range(sweeps):
        await world.keeper.settle()
    order = sorted((CID, SECOND), key=lambda cid: cid != asks_first)
    for _ in range(2):
        assert await world.allowed(*order) == {CID: False, SECOND: True}
    assert [(r["at"], r["held"]) for r in await world.rows()] == [
        ("launch", True), ("given_back", False),
    ]  # fmt: skip

    await world.go(SECOND, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)
    assert await world.allowed(CID) == {CID: True}
    await world.keeper.settle()

    assert (await world.rows())[-1]["held"] and not (await world.rows(SECOND))[-1]["held"]
    first, second = await world.record(), await world.record(SECOND)
    assert (first.times, first.overlap, second.times, second.overlap) == (2, False, 1, False)


async def test_a_campaign_paused_and_resumed_between_two_sweeps_asks_for_the_engine_again(engine):
    """Bug caught: the pause left out of the record, because nobody else took the engine meanwhile."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    await world.pause(CID, "pause")
    await world.resume(CID, "resume")
    engine.in_flight = 1
    # It hasn't the engine, so a campaign that asks for none isn't held up by it.
    assert (await world.box.verdict("cmp_third")).allowed

    await world.keeper.settle()
    assert [r["at"] for r in await world.rows()] == ["launch", "given_back"]

    engine.in_flight = 0
    await world.keeper.settle()
    assert [r["at"] for r in await world.rows()] == ["launch", "given_back", "taken_back"]


async def test_the_sweep_gives_no_second_campaign_what_a_waiting_one_has(engine):
    """Bug caught: a Campaign that went on after a pause taking the engine from one that has it and
    waits in ``launch_blocked``, which isn't in the way of a Campaign that asks."""
    world = _World(engine)
    await _paused_and_overtaken(world)
    await world.go(SECOND, S.LAUNCH_BLOCKED, "waits", operation=ControlOperation.LAUNCH_BLOCKED)

    await world.keeper.settle()

    assert not (await world.rows())[-1]["held"] and (await world.rows(SECOND))[-1]["held"]


async def test_a_pause_while_a_reading_is_taken_isnt_undone_by_it(engine):
    """Bugs caught: a launch allowed, or an engine held, on a reading that began before the pause and
    was written after the Campaign had gone on."""
    world = _World(engine)
    await world.counted()
    taken = world.keeper._clients.counts

    async def paused_meanwhile():
        found = await taken()
        if (await world.campaigns.get_campaign(CID)).state is S.AT_PROPOSAL and not landed:
            landed.append(True)
            await world.pause(CID, "pause")
            await world.resume(CID, "resume")
        return found

    landed: list[bool] = []
    world.keeper._clients.counts = paused_meanwhile

    verdict = await world.keeper.ready_for(await world.campaigns.get_campaign(CID))

    assert verdict.reasons == ("the campaign was stopped while the engine was made ready",)
    assert (await world.keeper.ready_for(await world.campaigns.get_campaign(CID))).allowed


async def test_a_repeated_launch_paused_during_its_check_creates_no_cycle_until_it_has_the_engine(
    engine,
):
    """The launch was read once and never made, as when the runtime stops before its cycle. Bug caught:
    the repeat answered from who had the engine before the check, so a cycle was created after a pause
    had given it back (the outside review's second reading of #3842)."""
    world = _World(engine)
    await world.counted()
    assert await world.allowed(CID) == {CID: True}
    clients, paused = world.keeper._clients, []
    refused = clients.refused

    async def paused_meanwhile(line):
        if not paused:
            paused.append(line)
            await world.pause(CID, "pause")
            await world.resume(CID, "resume")
        return await refused(line)

    clients.refused = paused_meanwhile

    assert await world.launcher.drain() == [] and paused
    assert "stopped while the engine was made ready" in str(await world.blocked())
    # The next try asks for the engine anew, and one that repeats it writes no second row.
    assert [await world.allowed(CID) for _ in range(2)] == [{CID: True}] * 2
    assert [r["at"] for r in await world.rows()] == ["launch", "given_back", "launch"]


async def test_a_record_that_gives_the_engine_to_two_campaigns_is_settled_on_the_later(engine):
    """Rows no version of this code writes. Bugs caught: two owners kept for good, and either of
    their records read as clean."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    await world.add(SECOND, S.CALIBRATING, S.AT_PROPOSAL, reserved=True)
    log = await world.campaigns.control_log(SECOND)
    await world.campaigns.transition(
        SECOND, reading(ReadingAt.LAUNCH, log, Served(1, 0, 0, 0, 0), held=True, asked=0, actor="l")
    )

    for _ in range(2):
        await world.keeper.settle()

    assert await world.allowed(CID, SECOND) == {CID: False, SECOND: True}
    first = await world.record()
    assert (first.overlap, first.exclusivity) == (True, Exclusivity.CONTRADICTED)
    assert "had the engine at the same time" in await world.digest()


# What the record may say (the outside review, 2026-12-26).

LATE = "k-late-4444"


def _add_a_client(engine) -> None:
    with engine.key_file.open("a") as keys:
        keys.write(f" \tlate: {LATE}\n")


@pytest.mark.parametrize("restarted", [False, True], ids=["one-process", "a-restart"])
async def test_somebody_else_seen_by_the_sweep_stays_on_the_record_when_the_end_cant_be_read(
    engine, restarted
):
    """Bug caught: a reply the runtime had counted told as none, because the sweep kept what it saw
    to itself and the reading at the end failed."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    _add_a_client(engine)
    assert engine.ask(LATE) == 200
    await world.keeper.settle()
    if restarted:
        world.start_the_runtime()
    engine.down = True
    await world.pause(CID, "pause")

    await world.keeper.settle()

    record = await world.record()
    assert (record.others, record.exclusivity) == (1, Exclusivity.CONTRADICTED)
    digest = await world.digest()
    assert "**exclusivity contradicted:**" in digest and "at least 1 to somebody else" in digest
    assert "couldn't be read at the end 1 time" in digest


async def test_somebody_else_is_written_once_and_counted_to_the_end(engine):
    """An engine that goes on answering a client that was switched off. Bug caught: a row a minute
    for as long as it does."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    engine.deaf_to = {"gull"}
    for _ in range(3):
        assert engine.ask(OTHER) == 200
        await world.keeper.settle()

    await world.pause(CID, "pause")
    await world.keeper.settle()

    assert [r["at"] for r in await world.rows()] == ["launch", "somebody_else", "given_back"]
    assert (await world.record()).others == 3


async def test_the_runtimes_questions_are_taken_off_on_both_sides_of_a_reading_that_failed(engine):
    """Bug caught: the runtime's own questions told as somebody's refused requests, because the row
    between them had no counts of its own."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    counted = await world.campaigns.get_campaign(CID)
    assert (await world.keeper.ready_for(counted)).allowed  # one question, and the sweep sees it
    await world.keeper.settle()
    assert (await world.keeper.ready_for(counted)).allowed  # one more, that no reading has seen
    engine.down = True
    await world.keeper.cycle_ended(counted, "cyc_1")
    assert [r["asked"] for r in await world.rows()] == [1, 1]
    assert (await world.record()).refused == 0

    engine.down = False
    await world.keeper.cycle_ended(counted, "cyc_2")

    assert ((await world.rows())[-1]["asked"], (await world.record()).refused) == (1, 0)


async def test_a_reading_that_fails_at_the_end_keeps_the_last_counts_and_claims_nothing(engine):
    """Bugs caught: an unread end told as "none to anybody else"; and what the sweep had read of the
    squad's and the supervisor's replies thrown away with it."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    for _ in range(3):
        engine.ask(SUPERVISOR)
    await world.keeper.settle()  # writes nothing, and has seen those three
    engine.down = True
    await world.pause(CID, "pause")
    await world.keeper.settle()

    record = await world.record()
    assert (record.supervisor, record.others) == (3, 0)
    assert record.exclusivity is Exclusivity.INDETERMINATE
    digest = await world.digest()
    assert "at least 3 to the supervisor, none seen to anybody else" in digest
    assert "exclusivity indeterminate" in digest


async def test_a_package_written_at_the_close_ends_at_the_last_cycles_own_reading(engine):
    """A Campaign's package is written as it completes, before the sweep. Bugs caught: every finished
    record told as still going on; and one whose last cycle couldn't be read told as clean."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    counted = await world.campaigns.get_campaign(CID)
    await world.keeper.cycle_ended(counted, "cyc_1")
    assert (await world.record()).exclusivity is Exclusivity.INDETERMINATE  # it still has it
    engine.down = True
    await world.keeper.cycle_ended(counted, "cyc_2")
    await world.go(CID, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)
    assert (await world.record()).exclusivity is Exclusivity.INDETERMINATE  # its end wasn't read

    rows = await world._package_rows(CID)
    read = [r for r in rows if r["binding"].get("cycle_id") != "cyc_2"]

    assert reservation(read, ended=True).exclusivity is Exclusivity.DEMONSTRATED


async def test_a_runtime_that_started_again_says_that_nobody_was_reading(engine):
    """An engine that started again in that time, and has counted more since than before, shows
    nothing. Bug caught: that time told as watched."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    world.start_the_runtime()

    await world.keeper.settle()
    await world.keeper.settle()  # once is enough

    assert [r["at"] for r in await world.rows()] == ["launch", "watched_again"]
    await world.keeper.cycle_ended(await world.campaigns.get_campaign(CID), "cyc_1")
    await world.go(CID, S.COMPLETED, "end", outcome=CampaignOutcome.SUCCESS)
    record = await world.record()
    assert record.exclusivity is Exclusivity.INDETERMINATE
    assert ["the runtime itself started again" in doubt for doubt in record.doubts] == [True]


# A key taken away doesn't end what is being served (the outside review, 2026-12-26).


@pytest.mark.parametrize("switched_by", ["the launch", "the sweep", "a sweep before a restart"])
async def test_the_next_launch_waits_for_a_client_that_was_switched_off_while_it_was_served(
    engine, switched_by
):
    """Bug caught: a launch beside a request that somebody else's key began before it was switched
    off, because the Campaign already had the engine."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    _add_a_client(engine)
    assert engine.ask(LATE) == 200
    engine.in_flight = 1  # its next one, still being served
    if switched_by != "the launch":
        await world.keeper.settle()
        assert engine.ask(LATE) == 401
    if switched_by == "a sweep before a restart":
        world.start_the_runtime()
    counted = await world.campaigns.get_campaign(CID)

    for _ in range(2):
        verdict = await world.keeper.ready_for(counted)
        assert "still serving 1 request" in " ".join(verdict.reasons)

    engine.in_flight = 0
    assert (await world.keeper.ready_for(counted)).allowed
    engine.in_flight = 1  # and from here it is the squad's or the supervisor's own again
    assert (await world.keeper.ready_for(counted)).allowed


async def test_an_end_read_while_a_switched_off_client_may_still_be_served_claims_nothing(engine):
    """The engine counts a reply when it is over. Bug caught: one that was still running at the end
    told as none."""
    world = _World(engine)
    await world.counted()
    await world.launcher.drain()
    _add_a_client(engine)
    engine.in_flight = 1
    await world.keeper.settle()
    await world.pause(CID, "pause")
    await world.keeper.settle()

    record = await world.record()

    assert (record.others, record.exclusivity) == (0, Exclusivity.INDETERMINATE)
    assert ["may still have been being served" in doubt for doubt in record.doubts] == [True]


@pytest.mark.parametrize(
    ("served", "says", "verdict"),
    [
        ({"others": 0}, "none to anybody else", "demonstrated"),
        ({"others": 2}, "**2 to somebody else**", "contradicted"),
    ],
)
def test_the_digest_says_whom_the_engine_served(served, says, verdict):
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
    asked = {"policy": {"engine_reserved": True}, "state": "completed"}
    lines = "\n".join(reservation_lines(asked, rows))

    assert f"exclusivity {verdict}:" in lines
    assert f"2 to the squad, 0 to the supervisor, {says}" in lines
    assert "requests refused meanwhile: 1" in lines
    assert reservation_lines({**asked, "policy": {}}, rows) == []
    never = "\n".join(reservation_lines(asked, []))
    assert "exclusivity indeterminate" in never and "never had it" in never
