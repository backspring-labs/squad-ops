"""The worker launcher's rules (SIP-0117 R5.64; #3533 part 3).

Entered at ``Launcher.step``, which ``run`` repeats, over a machine the test scripts and on the
test's clock. ``test_launcher_host.py`` runs the same launcher on real processes, git and
environments.

What bugs would these catch?
- A revision that never comes to serve left running, with nobody at the Mac to put the one before
  it back, or tried again and again on one naming.
- A play cut by a switch, or a worker started over a person who came back.
- A window the owner closed that the running worker goes on playing in.
- A refusal nobody hears of, or the Mac kept awake outside its window.
"""

from __future__ import annotations

import asyncio
import signal
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from squadops.ports.remote_execution import WorkerMachinePort
from squadops.remote_execution.launcher import (
    POLL,
    RESTART_AFTER,
    SETTINGS_EVERY,
    START_BOUND,
    Launcher,
    Memory,
    Naming,
    RevisionRefused,
    SettingsUnreadable,
    StartReading,
    WorkerSettings,
)
from squadops.remote_execution.workers import RefusedRevision, RevisionRefusal
from tests.unit.remote_execution.registry_contract import T0, Clock

OLD, NEW, NEWER = "a" * 40, "b" * 40, "c" * 40


class _Machine(WorkerMachinePort):
    def __init__(self) -> None:
        self.used_by: str | None = None
        self.open = False

    def lent(self, now: datetime) -> bool:
        return self.open

    def in_use(self) -> str | None:
        return self.used_by


@dataclass
class _Process:
    commit: str
    settings: Mapping[str, str]
    code: int | None = None
    #: How it takes each signal: ends, or goes on.
    ends_on: tuple[signal.Signals, ...] = (signal.SIGUSR1, signal.SIGTERM, signal.SIGKILL)
    signals: list[signal.Signals] = field(default_factory=list)


class _Host:
    """The machine as the launcher sees it. Every worker it starts registers, unless its commit
    is in ``never_registers``, and is ended by any signal, unless the test changes its process."""

    def __init__(self, clock: Clock, memory: Memory | None = None) -> None:
        self._clock = clock
        self.memory = memory or Memory()
        self.machine = _Machine()
        self.values: dict[str, str] = {"window": "first"}
        self.settings_error: str | None = None
        self.named: Naming | None = None
        self.naming_error: str | None = None
        self.prepared = {OLD}
        self.preparing_waits: asyncio.Event | None = None
        self.refuses: dict[str, RevisionRefused] = {}
        self.prepares: list[str] = []
        self.abandoned: list[str] = []
        self.never_registers: set[str] = set()
        self.never_answered: set[str] = set()
        self.cant_start: set[str] = set()
        self.processes: list[_Process] = []
        self.others: list[int] = []
        self.awake = False
        self.kept: list[set[str]] = []
        self.doing = ""
        self.disk_full = False
        self.takes_long_to_drop = 0

    def name(self, commit: str) -> Naming:
        self.named = Naming(f"naming-{self._clock().isoformat()}", commit, self._clock())
        return self.named

    @property
    def running(self) -> _Process | None:
        live = [p for p in self.processes if p.code is None]
        assert len(live) <= 1, "two workers run at once"
        return live[0] if live else None

    def recall(self):
        return self.memory

    def remember(self, memory):
        if self.disk_full:
            raise OSError(28, "No space left on device")
        self.memory = memory

    def settings(self):
        if self.settings_error is not None:
            raise SettingsUnreadable(self.settings_error)
        return WorkerSettings(dict(self.values), Path("/status.json"), self.machine)

    def naming(self):
        if self.naming_error is not None:
            raise ValueError(self.naming_error)
        return self.named

    def show(self, doing, commit, pid):
        if self.disk_full:
            raise OSError(28, "No space left on device")
        self.doing = doing

    async def prepare(self, commit, settings):
        self.prepares.append(commit)
        try:
            if self.preparing_waits is not None:
                await self.preparing_waits.wait()
        except asyncio.CancelledError:
            for _ in range(self.takes_long_to_drop):
                await asyncio.sleep(0)
            self.abandoned.append(commit)
            raise
        if commit in self.refuses:
            raise self.refuses[commit]
        self.prepared.add(commit)

    def is_prepared(self, commit):
        return commit in self.prepared

    def keep_only(self, commits):
        self.kept.append(commits)

    def workers(self):
        return self.others

    def start(self, commit, settings):
        if commit in self.cant_start:
            raise OSError("no such file")
        self.processes.append(_Process(commit, settings.values))
        return len(self.processes)

    def exit_code(self, pid):
        return self.processes[pid - 1].code

    def signal(self, pid, signum):
        process = self.processes[pid - 1]
        process.signals.append(signum)
        if signum in process.ends_on:
            process.code = 0

    def last_lines(self):
        return "the last lines"

    def start_reading(self, status_file):
        running = self.running
        if running is None or running.commit in self.never_registers:
            # What an earlier worker left there.
            return StartReading(T0 - timedelta(hours=2), T0 - timedelta(hours=1))
        now = self._clock()
        # A registration is an answer of its own, at the same moment as the registration.
        heartbeat = timedelta(seconds=0 if running.commit in self.never_answered else 1)
        return StartReading(now, now + heartbeat)

    def keep_awake(self, held):
        changed, self.awake = held != self.awake, held
        return changed


class _World:
    def __init__(self, memory: Memory | None = None) -> None:
        self.clock = Clock()
        self.host = _Host(self.clock, memory)
        #: How long the Mac has been awake. ``clock`` alone goes on while it sleeps.
        self.awake = 0.0
        self.launcher = Launcher(
            self.host, clock=self.clock, awake=lambda: self.awake, sleep=self._sleep
        )

    async def _sleep(self, seconds: float) -> None:
        self.clock.advance(seconds)
        self.awake += seconds
        await asyncio.sleep(0)

    async def steps(self, count: int = 1) -> None:
        for _ in range(count):
            await self.launcher.step()
            await self._sleep(POLL.total_seconds())

    async def pass_time(self, span: timedelta) -> None:
        await self.steps(int(span / POLL) + 1)

    @property
    def started(self) -> list[str]:
        return [p.commit for p in self.host.processes]


async def _serving(commit: str = OLD) -> _World:
    """A launcher that restarted with ``commit`` as the revision that serves, and runs it."""
    w = _World(Memory(serving=commit))
    await w.steps(2)
    assert w.host.running.commit == commit
    return w


async def test_a_revision_named_by_hand_is_prepared_then_switched_to_and_kept():
    """The whole switch. Bugs caught: the running worker stopped before the new revision is
    ready; a switch that doesn't drain; the revision to go back to removed, or not remembered."""
    w = await _serving()
    w.host.preparing_waits = asyncio.Event()
    named = w.host.name(NEW)

    await w.steps(20)
    while_preparing = (w.host.running.commit, list(w.host.running.signals))
    w.host.preparing_waits.set()
    await w.steps(5)

    assert while_preparing == (OLD, [])
    assert w.host.processes[0].signals == [signal.SIGUSR1], "drained, and never cut"
    assert (w.host.running.commit, w.host.doing) == (NEW, f"running {NEW}")
    assert w.host.memory == Memory(serving=NEW, previous=OLD, decided=named.naming_id)
    assert w.host.kept == [{NEW, OLD}]
    assert w.host.prepares == [NEW]


async def test_the_first_revision_ever_named_is_started_and_has_none_before_it():
    """Bug caught: a launcher with nothing in memory that waits for a worker to drain, or that
    remembers itself as the revision to go back to."""
    w = _World()
    await w.steps(2)
    idle = (w.host.doing, w.started)
    named = w.host.name(NEW)

    await w.steps(5)

    assert idle == ("nothing is named to run", [])
    assert w.host.memory == Memory(serving=NEW, previous=None, decided=named.naming_id)
    assert w.host.kept == [{NEW}]


async def test_a_switch_waits_for_the_claim_and_then_again_for_the_person_who_came_back():
    """Bugs caught: the new worker started, which takes Studio over, while somebody uses the Mac;
    a drain asked before the Mac is free, so nothing serves for hours; the wait after the drain
    forgotten."""
    w = await _serving()
    w.host.machine.used_by = "the screen is locked"
    w.host.name(NEW)

    await w.steps(30)
    waiting = (w.host.running.commit, list(w.host.running.signals), w.host.doing)
    w.host.running.ends_on = ()
    w.host.machine.used_by = None
    await w.steps(1)
    holding_a_claim = w.host.running
    w.host.machine.used_by = "it was used in the last 300 s"
    await w.steps(3)
    still = (w.host.running, w.started)
    holding_a_claim.code = 0
    await w.steps(10)
    after_the_drain = (w.host.running, w.host.doing)
    w.host.machine.used_by = None
    await w.steps(3)

    assert waiting == (
        OLD, [], f"running {OLD}, and waiting to switch to {NEW}: the screen is locked"
    )  # fmt: skip
    assert holding_a_claim.signals == [signal.SIGUSR1], "asked to drain once"
    assert still == (holding_a_claim, [OLD])
    assert after_the_drain == (None, f"waiting to start {NEW}: it was used in the last 300 s")
    assert w.host.memory.serving == NEW


@pytest.mark.parametrize("how", ["exits", "never registers", "never answered", "can't be started"])
async def test_a_revision_that_doesnt_come_to_serve_is_replaced_by_the_one_before_it(how):
    """Design §2.2's way back. Bugs caught: the Mac left with no worker; a revision that
    registers nothing left running for good; the old worker's status read as the new one's; a
    registration with no heartbeat after it taken for serving; one naming tried for ever; the way
    back waiting for a person who came back, with nothing serving meanwhile."""
    w = await _serving()
    if how == "never answered":
        w.host.never_answered.add(NEW)
    if how == "never registers":
        w.host.never_registers.add(NEW)
    if how == "can't be started":
        w.host.cant_start.add(NEW)
    named = w.host.name(NEW)
    if how == "exits":
        w.host.never_registers.add(NEW)
        await w.steps(4)
        assert w.host.running.commit == NEW
        w.host.running.code = 1
        w.host.machine.used_by = "it was used in the last 300 s"
        refused_by = w.clock()
        await w.steps(2)
    else:
        refused_by = w.clock() + START_BOUND + timedelta(minutes=1)
        await w.steps(4)
        w.host.machine.used_by = "it was used in the last 300 s"
        await w.pass_time(START_BOUND + timedelta(seconds=30))
    await w.pass_time(timedelta(minutes=20))

    refused = w.host.memory.refused
    assert (refused.commit, refused.reason, refused.step) == (
        NEW,
        "failed_to_start",
        "not_registered" if how.startswith("never") else "exited",
    )
    assert refused.refused_at <= refused_by
    assert (w.host.running.commit, w.host.memory.serving, w.host.memory.decided) == (
        OLD,
        OLD,
        named.naming_id,
    )
    assert w.started.count(NEW) <= 1, "one naming is one try"
    if how.startswith("never"):
        [tried] = [p for p in w.host.processes if p.commit == NEW]
        assert tried.signals == [signal.SIGTERM]


async def test_the_start_is_bound_by_the_time_the_mac_was_awake():
    """Outside a window nothing keeps the Mac awake. Bug caught: a Mac that slept through the five
    minutes refusing a revision that had seconds to run, and starting the old one over the person
    who woke it."""
    w = await _serving()
    w.host.never_registers.add(NEW)
    w.host.name(NEW)
    await w.steps(6)
    w.clock.advance(3 * 3600)

    await w.steps(3)
    after_the_sleep = (w.host.running.commit, w.host.memory.refused)
    w.host.never_registers.clear()
    await w.steps(2)

    assert after_the_sleep == (NEW, None)
    assert w.host.memory.serving == NEW


async def test_a_trial_that_hangs_when_told_to_drain_is_still_bound():
    """Bug caught: settings changed during a start, and a worker that neither registers nor
    drains waited for without end, with the revision that served never put back."""
    w = await _serving()
    w.host.never_registers.add(NEW)
    w.host.name(NEW)
    await w.steps(6)
    w.host.running.ends_on = (signal.SIGKILL,)
    w.host.values["window"] = "second"

    await w.pass_time(START_BOUND + timedelta(minutes=1))

    assert w.host.processes[1].signals == [signal.SIGUSR1, signal.SIGTERM, signal.SIGKILL]
    assert (w.host.running.commit, w.host.running.settings["window"]) == (OLD, "second")
    assert w.host.memory.refused.step == "not_registered"


async def test_a_worker_that_wont_stop_is_ended_and_the_one_before_it_still_starts():
    """Bug caught: a hung revision that ignores the stop holds the launcher, so nothing serves."""
    w = await _serving()
    w.host.never_registers.add(NEW)
    w.host.name(NEW)
    await w.steps(4)
    w.host.running.ends_on = (signal.SIGKILL,)

    await w.pass_time(START_BOUND)
    await w.steps(3)

    assert w.host.processes[1].signals == [signal.SIGTERM, signal.SIGKILL]
    assert w.host.running.commit == OLD


async def test_a_revision_refused_before_it_starts_leaves_the_worker_and_naming_it_again_tries_again():
    """Bugs caught: the running worker drained for a revision that can't run; a refusal that
    outlives the revision serving after all; the second naming of a commit taken for the first."""
    w = await _serving()
    w.host.refuses[NEW] = RevisionRefused(
        RevisionRefusal.FAILED_TO_PREPARE, "environment", "pip ended with 1: /private/path"
    )
    w.host.name(NEW)
    at = w.clock() + POLL
    await w.steps(20)
    refused, untouched = w.host.memory, list(w.host.running.signals)

    del w.host.refuses[NEW]
    w.host.name(NEW)
    await w.steps(5)

    assert refused.refused == RefusedRevision(NEW, "failed_to_prepare", "environment", at)
    assert (refused.serving, untouched, w.host.prepares) == (OLD, [], [NEW, NEW])
    assert (w.host.memory.serving, w.host.memory.refused) == (NEW, None)


async def test_a_naming_made_while_another_is_prepared_or_waits_replaces_it():
    """Bugs caught: the first naming's build going on beside the second's; the revision that was
    replaced started because it was ready first."""
    w = await _serving()
    w.host.preparing_waits = asyncio.Event()
    w.host.name(NEW)
    await w.steps(2)
    w.host.name(NEWER)
    await w.steps(1)
    abandoned = list(w.host.abandoned)

    w.host.machine.used_by = "the screen is locked"
    w.host.preparing_waits.set()
    await w.steps(3)
    w.host.name(NEW)
    await w.steps(3)
    w.host.machine.used_by = None
    await w.steps(4)

    assert abandoned == [NEW]
    assert w.started == [OLD, NEW]


async def test_naming_what_already_serves_starts_nothing_and_clears_an_old_refusal():
    w = _World(Memory(serving=OLD, refused=RefusedRevision(NEW, "not_on_main", None, T0)))
    await w.steps(2)
    named = w.host.name(OLD)

    await w.steps(3)

    assert (w.started, w.host.prepares) == ([OLD], [])
    assert w.host.memory == Memory(serving=OLD, decided=named.naming_id)


async def test_a_worker_that_exits_by_itself_is_started_again_after_a_pause():
    """Bugs caught: a crash that waits for the Mac to be idle, so a worker is away for hours; or
    one that restarts in a tight loop."""
    w = await _serving()
    w.host.machine.used_by = "it was used in the last 300 s"
    w.host.running.code = 1

    await w.steps(3)
    pausing = (w.host.running, w.host.doing)
    await w.pass_time(RESTART_AFTER)

    assert pausing == (None, f"starting {OLD} again shortly")
    assert w.started == [OLD, OLD]


async def test_a_worker_that_exits_while_another_revision_waits_is_started_again():
    """Bug caught: nothing serving for as long as somebody uses the Mac, because a revision is
    ready and can't be switched to."""
    w = await _serving()
    w.host.machine.used_by = "the screen is locked"
    w.host.name(NEW)
    await w.steps(4)
    w.host.running.code = 1

    await w.pass_time(RESTART_AFTER + 2 * POLL)
    meanwhile = w.host.running.commit
    w.host.machine.used_by = None
    await w.steps(4)

    assert meanwhile == OLD
    assert w.host.memory.serving == NEW


async def test_changed_settings_stop_the_worker_at_once_and_start_it_when_the_mac_is_free():
    """§2.3: a window the owner closes. Bugs caught: the worker going on with the settings it was
    started with; the restart taking the Mac from the person who has just edited the file; the
    machine kept awake for the window that was closed."""
    w = await _serving()
    w.host.machine.open = True
    await w.steps(1)
    awake = w.host.awake
    w.host.values = {"window": "second"}
    w.host.machine = closed = _Machine()
    closed.used_by = "it was used in the last 300 s"

    await w.pass_time(SETTINGS_EVERY)
    stopped = (list(w.host.processes[0].signals), w.host.running, w.host.awake)
    closed.used_by = None
    await w.steps(3)

    assert awake is True
    assert stopped == ([signal.SIGUSR1], None, False)
    assert (w.host.running.commit, w.host.running.settings) == (OLD, {"window": "second"})
    assert w.host.memory.refused is None, "the owner's settings are no revision's failure"


async def test_settings_unreadable_twice_stop_the_worker_and_once_do_not():
    """Bugs caught: a worker that goes on under settings its owner has replaced with ones nobody
    can read; one stopped because the file was read while an editor was writing it."""
    w = await _serving()
    w.host.settings_error = "line 3 isn't KEY=VALUE"
    await w.pass_time(SETTINGS_EVERY)
    once = list(w.host.running.signals)

    await w.pass_time(SETTINGS_EVERY)
    twice = (w.host.running, w.host.doing)
    w.host.settings_error = None
    await w.pass_time(SETTINGS_EVERY)

    assert once == []
    assert twice == (None, "waiting for the worker's settings, which can't be read")
    assert w.host.running.commit == OLD


async def test_the_machine_is_kept_awake_exactly_while_it_is_lent():
    """Decision 8. Bug caught: the assertion tied to a worker running, so a Mac sleeps through
    the window in which nothing was named yet, or stays awake after it."""
    w = _World()
    readings = []
    for open_ in (False, True, True, False):
        w.host.machine.open = open_
        await w.steps(1)
        readings.append(w.host.awake)

    assert readings == [False, True, True, False]


async def test_a_revision_that_isnt_there_any_more_is_prepared_again_before_it_starts():
    """A launcher is replaced, and what its interpreter built goes with it. Bug caught: the
    revision that serves failing to start for ever, on a Mac nobody is at."""
    w = _World(Memory(serving=OLD))
    w.host.prepared.clear()

    await w.steps(4)

    assert w.host.prepares == [OLD]
    assert (w.host.running.commit, w.host.memory) == (OLD, Memory(serving=OLD))


async def test_a_worker_started_by_hand_is_waited_for_and_never_joined_by_a_second():
    """Bug caught: two workers under one id, each ending the other's session."""
    w = _World(Memory(serving=OLD))
    w.host.others = [4242]
    await w.steps(3)
    waiting = (list(w.started), w.host.doing)
    w.host.others = []

    await w.steps(1)

    assert waiting == (
        [],
        f"waiting to start {OLD}: a worker this launcher didn't start is running (pids 4242)",
    )
    assert w.started == [OLD]


async def test_a_full_disk_stops_no_worker_and_loses_nothing_that_was_decided(caplog):
    """Entered at ``run``. Bugs caught: a reading for ``status`` that can't be written ending the
    launcher, which stops a worker in the middle of a play; what was decided on a full disk
    never written once there is room; the revision to go back to lost on the way."""
    w = await _serving()
    running = asyncio.ensure_future(w.launcher.run())
    w.host.disk_full = True
    first = w.host.running
    for _ in range(50):
        await asyncio.sleep(0)
    unhurt = (running.done(), list(first.signals))
    w.host.name(NEW)
    while w.host.running is None or w.host.running.commit != NEW:
        await asyncio.sleep(0)
    for _ in range(50):
        await asyncio.sleep(0)
    unwritten = w.host.memory
    w.host.disk_full = False
    for _ in range(50):
        await asyncio.sleep(0)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert unhurt == (False, [])
    assert unwritten == Memory(serving=OLD)
    assert (w.host.memory.serving, w.host.memory.previous) == (NEW, OLD)
    said = [r.getMessage() for r in caplog.records if "No space left" in r.getMessage()]
    assert len(said) == len(set(said)) == 2, "each is said once, and not at each look"


async def test_a_look_that_fails_is_followed_by_the_next(caplog):
    """Bug caught: a failure nobody foresaw ending the launcher, and its worker with it."""
    w = await _serving()
    listed, w.host.workers = w.host.workers, lambda: (_ for _ in ()).throw(OSError("ps failed"))
    w.host.running.code = 1
    running = asyncio.ensure_future(w.launcher.run())
    for _ in range(100):
        await asyncio.sleep(0)
    none_ran = w.host.running
    w.host.workers = listed
    for _ in range(100):
        await asyncio.sleep(0)
    restarted = w.host.running
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert (none_ran, restarted.commit) == (None, OLD)
    assert [r.getMessage() for r in caplog.records].count("OSError: ps failed") == 1


async def test_a_preparation_that_fails_in_an_unknown_way_is_refused_once():
    """Bug caught: one naming prepared again at every look, for ever."""
    w = await _serving()
    w.host.refuses[NEW] = RuntimeError("nobody foresaw this")
    w.host.name(NEW)

    await w.steps(20)

    assert w.host.prepares == [NEW]
    assert (w.host.memory.refused.reason, w.host.memory.refused.step) == (
        "failed_to_prepare",
        "environment",
    )
    assert w.host.running.commit == OLD


async def test_a_naming_that_cant_be_read_changes_nothing_and_is_read_again():
    w = await _serving()
    w.host.naming_error = "named.json isn't a naming"
    await w.steps(3)
    before = (w.host.running.commit, list(w.host.prepares))
    w.host.naming_error = None
    w.host.name(NEW)

    await w.steps(5)

    assert before == (OLD, [])
    assert w.host.memory.serving == NEW


@pytest.mark.parametrize("trying", [False, True], ids=["serving", "a-revision-being-tried"])
async def test_a_launcher_told_to_stop_stops_its_worker_and_a_naming_it_hadnt_decided_is_kept(
    trying,
):
    """Bugs caught: a worker left behind with nobody to restart it; the machine left awake; a
    revision that was being tried remembered as the one that serves, so the next start runs it
    without ever having judged it."""
    w = await _serving()
    before = w.host.memory
    if trying:
        w.host.never_registers.add(NEW)
        w.host.name(NEW)
    w.host.machine.open = True

    running = asyncio.ensure_future(w.launcher.run())
    for _ in range(200):
        await asyncio.sleep(0)
        if w.host.running and w.host.running.commit == (NEW if trying else OLD) and w.host.awake:
            break
    stopped = w.host.running
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert (stopped.commit, stopped.signals) == (NEW if trying else OLD, [signal.SIGTERM])
    assert (w.host.running, w.host.awake) == (None, False)
    assert w.host.memory == replace(before)
