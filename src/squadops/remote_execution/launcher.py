"""The worker's launcher: which revision of the worker runs on this machine, and how it is
prepared, started and recovered from (SIP-0117 R5.64, #3533).

The launcher is one small program that the machine's service runs, and the worker is its child.
It isn't part of any revision it runs: it is installed in its own directory, and a new revision
moves the worker and never the launcher. It holds no credential and calls the runtime for
nothing, so what it has to say goes to the runtime in its worker's heartbeat.

**What it runs is named by hand.** A *naming* is one full commit and an id of its own
(``Naming``). Each naming is decided once: it becomes the revision that serves, or it is refused.
Naming the same commit again is a new naming, and a new try.

**A named revision is prepared first**, while the worker that is running serves on. A revision
that isn't on main, or that can't be prepared, is refused and changes nothing.

**Then the worker is switched:**

- the launcher waits until the machine is free, since a starting worker takes its tool over;
- it asks the running worker to drain, which finishes and submits the claim it holds;
- it waits again until the machine is free, and starts the prepared revision;
- the new worker has ``START_BOUND`` to register and have a heartbeat accepted, read from the
  status it records on this machine. When it exits first or hasn't by then, it is stopped, the
  naming is refused as ``failed_to_start``, and the revision before it is started at once.

**A worker that exits by itself** is started again after ``RESTART_AFTER``, on its own revision.

**The worker's settings are its owner's.** The launcher reads them each ``SETTINGS_EVERY`` and
never writes them. A worker that runs on settings that have changed is drained at once, so a
window that was closed isn't played in, and it is started on the new ones when the machine is
free. Settings that can't be read twice running stop the worker the same way, and nothing starts
until they can be.

**The machine is kept awake exactly while its owner lends it**, by the same settings.

Every step that isn't a rule (a process, a file, git) is the host's, behind ``LauncherHost``.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from squadops.remote_execution.workers import RefusedRevision, RevisionRefusal

if TYPE_CHECKING:
    from squadops.ports.remote_execution import WorkerMachinePort

logger = logging.getLogger(__name__)

#: How often the launcher looks at its worker, at the machine and for a naming.
POLL = timedelta(seconds=5)
#: How often it reads the worker's settings again.
SETTINGS_EVERY = timedelta(seconds=60)
#: How long a new revision has to register and have a heartbeat accepted.
START_BOUND = timedelta(minutes=5)
#: How long after a worker exited by itself it is started again.
RESTART_AFTER = timedelta(seconds=30)
#: How long a worker told to stop at once is waited for before it is ended. Its last heartbeat
#: takes ten seconds at most.
STOP_WITHIN = timedelta(seconds=15)


@dataclass(frozen=True)
class Naming:
    """One revision named by hand, once."""

    naming_id: str
    commit: str
    named_at: datetime


@dataclass(frozen=True)
class Memory:
    """What the launcher keeps between its own starts. It says what served, and never what to do
    next: a naming that wasn't decided is judged from the start."""

    #: The revision that serves, and the one that served before it. Both stay prepared.
    serving: str | None = None
    previous: str | None = None
    #: The last naming that was decided.
    decided: str | None = None
    #: The last revision refused, until another one serves.
    refused: RefusedRevision | None = None


@dataclass(frozen=True)
class WorkerSettings:
    """The worker's settings as its owner wrote them, and what the launcher needs of them."""

    values: Mapping[str, str]
    #: Where a worker started on them records its status.
    status_file: Path
    machine: WorkerMachinePort


@dataclass(frozen=True)
class StartReading:
    """What a worker recorded of its own start (``WorkerStatus``)."""

    registered_at: datetime | None
    last_answer_at: datetime | None


class SettingsUnreadable(Exception):
    """The worker's settings can't be read, or aren't a worker's."""


class RevisionRefused(Exception):
    """A revision the launcher doesn't run: why, and at which step (``REFUSAL_STEPS``). The
    message is this machine's own and goes to its log alone."""

    def __init__(self, reason: RevisionRefusal, step: str | None, detail: str) -> None:
        super().__init__(detail)
        self.reason, self.step = reason, step


class LauncherHost(Protocol):
    """What the launcher does on its machine."""

    def settings(self) -> WorkerSettings:
        """The worker's settings now. Raises ``SettingsUnreadable``."""
        ...

    def naming(self) -> Naming | None:
        """The last naming, or ``None`` when nothing was named. One that can't be read raises
        ``ValueError``."""
        ...

    def recall(self) -> Memory:
        """What an earlier start of the launcher kept, or an empty memory at the first. One that
        can't be read raises ``ValueError``."""
        ...

    def remember(self, memory: Memory) -> None:
        """Keep the launcher's memory, and put its refusal where a worker reads it."""
        ...

    def show(self, doing: str, commit: str | None, pid: int | None) -> None:
        """Record what the launcher is doing, for a person at this machine."""
        ...

    async def prepare(self, commit: str, settings: WorkerSettings) -> None:
        """Make ``commit`` ready to run, and leave one that is ready as it is. Raises
        ``RevisionRefused``. Cancelling it leaves nothing running."""
        ...

    def is_prepared(self, commit: str) -> bool:
        """Whether ``commit`` is ready to run on this machine now."""
        ...

    def keep_only(self, commits: set[str]) -> None:
        """Remove every prepared revision but these."""
        ...

    def workers(self) -> list[int]:
        """This user's worker processes, whatever started them."""
        ...

    def start(self, commit: str, settings: WorkerSettings) -> int:
        """Start ``commit``'s worker and return its process id. ``OSError`` when it can't be."""
        ...

    def exit_code(self, pid: int) -> int | None:
        """The exit code of a worker this launcher started, or ``None`` while it runs."""
        ...

    def signal(self, pid: int, signum: signal.Signals) -> None:
        """Signal a process. One that has ended is left alone."""
        ...

    def last_lines(self) -> str:
        """What the last worker started has logged, its end alone."""
        ...

    def start_reading(self, status_file: Path) -> StartReading | None:
        """The status recorded at ``status_file``, or ``None`` when none can be read."""
        ...

    def keep_awake(self, held: bool) -> bool:
        """Hold the machine and its display awake, or let go. Whether that changed anything."""
        ...


@dataclass(frozen=True)
class _Preparing:
    commit: str
    #: The naming it decides, or ``None`` for the revision that serves, prepared again.
    naming: Naming | None
    task: asyncio.Task[None]


@dataclass
class _Child:
    pid: int
    commit: str
    settings: WorkerSettings
    started_at: datetime
    #: How long the machine had been awake then: the start's bound is counted in that.
    started_awake: float
    #: The naming this start decides, or ``None`` for a revision that already served.
    trial: Naming | None
    #: Asked to drain: its exit is the launcher's doing.
    draining: bool = False


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Launcher:
    def __init__(
        self,
        host: LauncherHost,
        *,
        clock: Callable[[], datetime] = _utc_now,
        awake: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """``awake`` counts the seconds this machine was awake, which Python's monotonic clock
        does on macOS and Linux: it stands still while the machine sleeps."""
        self._host = host
        self._memory = host.recall()
        #: What is remembered hasn't reached the machine's files yet. At the start neither has
        #: the refused revision, which the first worker is told again.
        self._unsaved = True
        self._clock = clock
        self._awake = awake
        self._sleep = sleep
        self._settings: WorkerSettings | None = None
        self._settings_read_at: datetime | None = None
        self._unreadable = 0
        self._child: _Child | None = None
        #: What is being prepared, and the naming that is prepared and waiting for its switch.
        self._preparing: _Preparing | None = None
        self._ready: Naming | None = None
        #: The next start waits until the machine is free: the launcher stopped the last worker,
        #: and a person may have come back since.
        self._when_free = False
        self._not_before: datetime | None = None
        self._said: dict[str, str] = {}

    async def run(self) -> None:
        """Run until the call is cancelled. The worker is then stopped at once, and the machine
        let go."""
        try:
            while True:
                try:
                    await self.step()
                except Exception as e:
                    # A look that failed is no reason to stop the worker, which ending would.
                    if self._say("step", f"{type(e).__name__}: {e}", logging.ERROR):
                        logger.exception("this look wasn't finished, and the next one goes on")
                else:
                    self._say("step", "every look is finished", logging.DEBUG)
                await self._sleep(POLL.total_seconds())
        finally:
            await self._drop_preparing()
            self._host.keep_awake(False)
            if self._child is not None:
                await self._stop(self._child)

    async def step(self) -> None:
        """Look once, and do what is due."""
        now = self._clock()
        self._save()
        self._read_settings(now)
        self._keep_awake(now)
        self._take_exit(now)
        await self._judge_start(now)
        await self._follow(now)
        doing = self._act(now)
        self._say("doing", doing)
        child = self._child
        self._host.show(doing, child.commit if child else None, child.pid if child else None)

    # ------------------------------------------------------------------ the owner's settings

    def _read_settings(self, now: datetime) -> None:
        if self._settings_read_at is not None and now < self._settings_read_at + SETTINGS_EVERY:
            return
        self._settings_read_at = now
        try:
            read = self._host.settings()
        except SettingsUnreadable as e:
            self._unreadable += 1
            self._say("settings", f"the worker's settings can't be read: {e}", logging.ERROR)
            # Once can be a file read while it is being written.
            if self._unreadable > 1:
                self._settings = None
            return
        self._unreadable = 0
        self._say("settings", "the worker's settings were read")
        if self._settings is None or read.values != self._settings.values:
            self._settings = read

    def _keep_awake(self, now: datetime) -> None:
        lent = self._settings is not None and self._settings.machine.lent(now)
        if self._host.keep_awake(lent):
            logger.info("the machine is %s", "kept awake: its window is open" if lent else "let go")

    # ------------------------------------------------------------------ the worker's process

    def _take_exit(self, now: datetime) -> None:
        child = self._child
        if child is None:
            return
        code = self._host.exit_code(child.pid)
        if code is None:
            return
        self._child = None
        if child.draining:
            logger.info("the worker on %s drained and exited (%s)", child.commit, code)
            return
        logger.warning(
            "the worker on %s exited by itself (%s). Its last lines:\n%s",
            child.commit,
            code,
            self._host.last_lines(),
        )
        if child.trial is not None:
            self._put_back(child.trial, "exited", f"its worker exited ({code})", now)
        else:
            self._not_before = now + RESTART_AFTER

    async def _judge_start(self, now: datetime) -> None:
        """Whether the revision being tried serves: registered since it was started, and a
        heartbeat accepted after that."""
        child = self._child
        if child is None or child.trial is None:
            return
        reading = self._host.start_reading(child.settings.status_file)
        registered = reading.registered_at if reading is not None else None
        answered = reading.last_answer_at if reading is not None else None
        if (
            registered is not None
            and answered is not None
            and child.started_at <= registered < answered
        ):
            before = self._memory.serving
            self._remember(
                Memory(serving=child.commit, previous=before, decided=child.trial.naming_id)
            )
            self._host.keep_only({c for c in (child.commit, before) if c is not None})
            self._ready = None
            child.trial = None
            logger.info("%s serves, and %s is kept to go back to", child.commit, before)
            return
        if self._awake() < child.started_awake + START_BOUND.total_seconds():
            return
        logger.warning(
            "the worker on %s hasn't had a heartbeat accepted in %s. Its last lines:\n%s",
            child.commit,
            START_BOUND,
            self._host.last_lines(),
        )
        await self._stop(child)
        self._child = None
        self._put_back(child.trial, "not_registered", "no heartbeat was accepted in time", now)

    def _put_back(self, naming: Naming, step: str, detail: str, now: datetime) -> None:
        """Refuse a revision that didn't come to serve. The one before it starts next, at once:
        the machine was free for this start."""
        self._refuse(naming, RevisionRefused(RevisionRefusal.FAILED_TO_START, step, detail), now)
        self._when_free = False
        self._not_before = None

    async def _stop(self, child: _Child) -> None:
        """Stop a worker at once, and end it when it doesn't stop."""
        self._host.signal(child.pid, signal.SIGTERM)
        waited = 0.0
        while self._host.exit_code(child.pid) is None:
            if waited >= STOP_WITHIN.total_seconds():
                logger.error("the worker on %s didn't stop and is ended", child.commit)
                self._host.signal(child.pid, signal.SIGKILL)
                return
            await self._sleep(0.5)
            waited += 0.5

    def _drain(self, child: _Child) -> None:
        self._host.signal(child.pid, signal.SIGUSR1)
        child.draining = True
        self._when_free = True

    # ------------------------------------------------------------------ the revision named

    async def _follow(self, now: datetime) -> None:
        """Prepare the revision named last, unless its naming was decided."""
        done = self._preparing if self._preparing and self._preparing.task.done() else None
        if done is not None:
            self._preparing = None
            self._take_prepared(done, now)
        try:
            named = self._host.naming()
        except ValueError as e:
            self._say("naming", f"what was named can't be read: {e}", logging.ERROR)
            return
        if named is None or named.naming_id == self._memory.decided:
            return
        if self._child is not None and self._child.trial is not None:
            return  # the revision being tried is decided first
        if self._ready is not None and self._ready.naming_id != named.naming_id:
            logger.info("%s was named after %s, and replaces it", named.commit, self._ready.commit)
            self._ready = None
        if self._ready is not None or self._settings is None:
            return
        if self._preparing is not None:
            if self._preparing.naming is None or self._preparing.naming == named:
                return
            await self._drop_preparing()
        if named.commit == self._memory.serving:
            logger.info("%s was named, and serves already", named.commit)
            self._remember(replace(self._memory, decided=named.naming_id, refused=None))
            return
        logger.info("%s was named (%s): preparing it", named.commit, named.naming_id)
        self._prepare(named.commit, named, self._settings)

    def _prepare(self, commit: str, naming: Naming | None, settings: WorkerSettings) -> None:
        task = asyncio.ensure_future(self._prepared(commit, settings))
        self._preparing = _Preparing(commit, naming, task)

    async def _prepared(self, commit: str, settings: WorkerSettings) -> None:
        """Every failure to prepare is a refusal, so a naming is decided once whatever failed."""
        try:
            await self._host.prepare(commit, settings)
        except RevisionRefused:
            raise
        except Exception as e:
            logger.exception("preparing %s failed in a way the launcher doesn't know", commit)
            raise RevisionRefused(
                RevisionRefusal.FAILED_TO_PREPARE, "environment", f"{type(e).__name__}: {e}"
            ) from e

    async def _drop_preparing(self) -> None:
        """Cancel a preparation and wait until nothing of it runs. Cancelled itself meanwhile, it
        says so, and the launcher's own stop goes on."""
        if self._preparing is None:
            return
        task = self._preparing.task
        task.cancel()
        await asyncio.wait({task})
        self._preparing = None
        if not task.cancelled() and task.exception() is not None:
            logger.info("the preparation that was dropped had ended: %s", task.exception())

    def _take_prepared(self, done: _Preparing, now: datetime) -> None:
        try:
            done.task.result()
        except RevisionRefused as e:
            if done.naming is not None and done.naming.naming_id != self._memory.decided:
                self._refuse(done.naming, e, now)
            else:
                logger.error("%s, which serves, can't be prepared again: %s", done.commit, e)
                self._not_before = now + RESTART_AFTER
            return
        logger.info("%s is prepared", done.commit)
        self._ready = done.naming

    def _refuse(self, naming: Naming, why: RevisionRefused, now: datetime) -> None:
        logger.error(
            "%s is refused: %s%s: %s",
            naming.commit,
            why.reason.value,
            f" at {why.step}" if why.step else "",
            why,
        )
        self._ready = None
        refused = RefusedRevision(naming.commit, why.reason.value, why.step, now)
        self._remember(replace(self._memory, decided=naming.naming_id, refused=refused))

    def _remember(self, memory: Memory) -> None:
        self._memory, self._unsaved = memory, True
        self._save()

    def _save(self) -> None:
        """Write what is remembered, and again at the next look when it can't be."""
        if not self._unsaved:
            return
        try:
            self._host.remember(self._memory)
        except OSError as e:
            self._say("memory", f"what it remembers can't be written: {e}", logging.ERROR)
            return
        self._unsaved = False
        self._say("memory", "what it remembers is written")

    # ------------------------------------------------------------------ what is due

    def _act(self, now: datetime) -> str:
        """Drain, start or wait, whichever is due, and what that is."""
        child, settings = self._child, self._settings
        if child is not None:
            return self._act_on(child, settings)
        if settings is None:
            return "waiting for the worker's settings, which can't be read"
        wanted = self._ready.commit if self._ready is not None else self._memory.serving
        if wanted is None:
            return "preparing the first revision" if self._preparing else "nothing is named to run"
        in_use = settings.machine.in_use() if self._ready is not None or self._when_free else None
        trial = self._ready
        if in_use is not None:
            if self._when_free or self._memory.serving is None:
                return f"waiting to start {wanted}: {in_use}"
            # The worker exited by itself while another revision waits for the machine.
            wanted, trial = self._memory.serving, None
        if trial is None and self._not_before is not None and now < self._not_before:
            return f"starting {wanted} again shortly"
        if not self._host.is_prepared(wanted):
            # What served can be gone: its environment is built on this launcher's interpreter,
            # and a launcher can be replaced. A naming's own is prepared again before its try.
            if self._preparing is None:
                self._prepare(wanted, trial, settings)
                self._ready = None
            return f"preparing {wanted} again: it isn't there to run"
        others = self._host.workers()
        if others:
            return (
                f"waiting to start {wanted}: a worker this launcher didn't start is running "
                f"(pids {', '.join(map(str, others))})"
            )
        return self._start(wanted, settings, trial, now)

    def _act_on(self, child: _Child, settings: WorkerSettings | None) -> str:
        if child.draining:
            return f"waiting for the worker on {child.commit} to finish its claim and exit"
        if settings is None or settings.values != child.settings.values:
            logger.info("the worker's settings changed: draining the worker that runs on the old")
            self._drain(child)
            return f"draining the worker on {child.commit}: its settings changed"
        if child.trial is not None:
            return f"waiting for a first heartbeat from {child.commit}"
        if self._ready is None:
            return f"running {child.commit}"
        in_use = settings.machine.in_use()
        if in_use is not None:
            return (
                f"running {child.commit}, and waiting to switch to {self._ready.commit}: {in_use}"
            )
        logger.info("switching from %s to %s", child.commit, self._ready.commit)
        self._drain(child)
        return f"draining the worker on {child.commit}, to switch to {self._ready.commit}"

    def _start(
        self, commit: str, settings: WorkerSettings, trial: Naming | None, now: datetime
    ) -> str:
        self._when_free = False
        self._not_before = None
        try:
            pid = self._host.start(commit, settings)
        except OSError as e:
            logger.error("the worker on %s can't be started: %s", commit, e)
            if trial is not None:
                self._put_back(trial, "exited", f"it can't be started: {e}", now)
            else:
                self._not_before = now + RESTART_AFTER
            return f"{commit} couldn't be started"
        self._child = _Child(pid, commit, settings, now, self._awake(), trial)
        logger.info("started the worker on %s (pid %s)", commit, pid)
        return f"started {commit}"

    def _say(self, about: str, what: str, level: int = logging.INFO) -> bool:
        """Log what changed since it was last said of the same thing, and nothing twice. Returns
        whether it was said now."""
        if self._said.get(about) == what:
            return False
        self._said[about] = what
        logger.log(level, "%s", what)
        return True
