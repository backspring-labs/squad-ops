"""What a worker reports of itself, and how the runtime reads it (SIP-0117 R5.62; #3533 part 1,
#3554's second half).

The wiring tests enter at ``Worker.serve()`` and at ``serve_until_stopped``, the calls the
worker's process makes. The first goes through the HTTP adapter and the real routes to
``GET /api/v1/workers``, so each side of the wire is proved against the other. The loop's own
rules run over the registry in-process, on the test's clock.

What bugs would these catch?
- A field the worker sends under a name the route doesn't read, which each side's own tests
  pass through.
- A gap reported twice, or lost with the heartbeat that carried it.
- A worker that drains by dropping the claim it holds, or by taking another.
- A stop that reads as a lost connection, or a worker a signal can't stop while the runtime is
  away.
- A reset that failed read as a tool that is ready.
"""

from __future__ import annotations

import asyncio
import json
import signal
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest

from adapters.remote_execution.http_worker_api import HttpWorkerApi
from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from squadops.auth.models import Role
from squadops.cli.commands.workers import _refused_revision as _refused_revision_line
from squadops.remote_execution import leasing, serving
from squadops.remote_execution.host_service import write_whole
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.serving import Worker
from squadops.remote_execution.worker_main import refused_revision_reader, serve_until_stopped
from squadops.remote_execution.workers import (
    WINDOW_APPLIED,
    ConnectionGap,
    OperationState,
    StatusReason,
    StopReason,
    ToolHealth,
    UnreachableKind,
    WorkerWindow,
)
from tests.unit.api.worker_world import World, identity
from tests.unit.remote_execution.registry_contract import Clock, as_served, passing, queue, request
from tests.unit.remote_execution.worker_harness import (
    RegistryWorkerApi,
    ScriptedRunner,
    Serving,
    sleeping_on,
)

pytestmark = pytest.mark.auth

REVISION = "0123456789abcdef0123456789abcdef01234567"
WINDOW = WorkerWindow(
    start="2026-12-24T09:00:00-05:00",
    end="2026-12-31T17:00:00-05:00",
    daily="09:00-17:00",
    idle_threshold_s="300",
    applied=WINDOW_APPLIED,
)
HEARTBEAT = timedelta(seconds=leasing.HEARTBEAT_SECONDS)


def _iso(moment) -> str:
    """A time as the routes word it."""
    return moment.isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- over HTTP


class _Line(httpx.AsyncBaseTransport):
    """The worker's connection to the runtime's app. The test cuts it, or has a gateway answer
    for the runtime, and reads back what was sent and when."""

    def __init__(self, world: World) -> None:
        self._app = httpx.ASGITransport(app=world.app)
        self._clock = world.clock
        self.cut = False
        self.gateway_answers = False
        #: When each call got no answer from the runtime.
        self.unanswered_at: list = []
        #: Each heartbeat the runtime answered: when, and its body.
        self.heartbeats: list[tuple] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.cut:
            self.unanswered_at.append(self._clock())
            raise httpx.ConnectError("the test cut the line", request=request)
        if self.gateway_answers:
            self.unanswered_at.append(self._clock())
            return httpx.Response(502, text="bad gateway", request=request)
        received_at = self._clock()
        answer = await self._app.handle_async_request(request)
        if request.url.path.endswith("/heartbeats"):
            # Recorded once the runtime has answered, so a test that waits on it reads a
            # registry the heartbeat has already reached.
            self.heartbeats.append((received_at, json.loads(request.content)))
        return answer


async def _token() -> str:
    return "the-worker-token"


async def test_what_a_worker_says_of_itself_reaches_the_operators_reading_over_http():
    """The wiring: ``Worker.serve()``, the HTTP adapter, the routes, the registry and the
    reading an operator makes. The tool here isn't ready, the line is cut and then a gateway
    answers for the runtime, and the worker is drained."""
    world = World()
    world.tokens["operator"] = identity(Role.OPERATOR)
    line = _Line(world)
    tool = ScriptedRunner(world.clock)
    tool.declared_window = WINDOW
    tool.probe = ToolHealth("offline", StatusReason.TOOL_NOT_READY)
    worker = Worker(
        HttpWorkerApi("http://runtime.test", _token, transport=line),
        tool,
        worker_id="macbook",
        platform="darwin-arm64",
        clock=world.clock,
        sleep=sleeping_on(world.clock),
        revision=REVISION,
    )

    async def reading() -> dict:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=world.app), base_url="http://runtime.test"
        ) as operator:
            reply = await operator.get(
                "/api/v1/workers", headers={"Authorization": "Bearer operator"}
            )
        assert reply.status_code == 200, reply.text
        [only] = reply.json()
        return only

    async def heard() -> bool:
        return bool(line.heartbeats)

    def unanswered(count: int):
        async def holds() -> bool:
            return len(line.unanswered_at) >= count

        return holds

    def gap_reported():
        async def holds() -> bool:
            return any("gap" in body for _, body in line.heartbeats)

        return holds

    async with Serving(worker) as serving:
        await serving.until(heard)
        registered = await reading()

        line.cut = True
        await serving.until(unanswered(3))
        line.cut, line.gateway_answers = False, True
        await serving.until(unanswered(5))
        line.gateway_answers = False
        failures = list(line.unanswered_at)
        await serving.until(gap_reported())
        after_gap = await reading()
        # Two more beats: a gap the runtime has is never sent again.
        beats = len(line.heartbeats)
        await serving.until(lambda: _reached(len(line.heartbeats) >= beats + 2))

        worker.drain()
        assert await serving.ended_with() is None
    stopped = await reading()

    assert registered["window"] == {
        "start": "2026-12-24T09:00:00-05:00",
        "end": "2026-12-31T17:00:00-05:00",
        "daily": "09:00-17:00",
        "idle_threshold_s": "300",
        "applied": "yes",
    }
    assert registered["revision"] == REVISION
    assert (registered["health"], registered["reported_status"], registered["status_reason"]) == (
        "offline",
        "offline",
        "tool_not_ready",
    )
    assert (registered["last_gap"], registered["stopping"]) == (None, None)

    carried = [(at, body["gap"]) for at, body in line.heartbeats if "gap" in body]
    assert len(carried) == 1, "the gap is carried by one heartbeat, the first that got through"
    [(reported_at, _)] = carried
    assert len(failures) >= 5
    assert after_gap["last_gap"] == {
        "first_failure_at": _iso(failures[0]),
        "last_failure_at": _iso(failures[-1]),
        "failures": len(failures),
        "last_error": "runtime_server_error",
        "reported_at": _iso(reported_at),
    }

    last_at, last = line.heartbeats[-1]
    assert last == {"runtime_status": "offline", "stopping": "drained"}
    assert stopped["stopping"] == {"reason": "drained", "reported_at": _iso(last_at)}
    assert (stopped["health"], stopped["reported_status"], stopped["status_reason"]) == (
        "offline",
        "offline",
        None,
    )
    # What was registered, and the last gap, are still the session's.
    assert (stopped["window"], stopped["revision"]) == (registered["window"], REVISION)
    assert stopped["last_gap"] == after_gap["last_gap"]


async def _reached(holds: bool) -> bool:
    return holds


async def test_what_a_launcher_refused_reaches_the_operators_reading_once_for_each_session(
    tmp_path, monkeypatch
):
    """SIP-0117 R5.64's wiring, from the file the launcher leaves to ``squadops workers show``:
    the reader the worker's process is built with, the loop, the adapter, the routes, the
    registry and the CLI. The launcher holds no credential, so this is its only way to say it.

    Bugs caught: a refusal made while the worker serves never sent; one sent with every
    heartbeat; one lost when the runtime forgets the session; a file nobody can read stopping
    the worker, or sent and refused by the runtime, which stops it too."""
    world = World()
    world.tokens["operator"] = identity(Role.OPERATOR)
    line = _Line(world)
    left = tmp_path / "refused-revision.json"
    monkeypatch.setenv("SQUADOPS_REFUSED_REVISION_FILE", str(left))
    worker = Worker(
        HttpWorkerApi("http://runtime.test", _token, transport=line),
        ScriptedRunner(world.clock),
        worker_id="macbook",
        platform="darwin-arm64",
        clock=world.clock,
        sleep=sleeping_on(world.clock),
        refused_revision=refused_revision_reader(),
    )
    said = {
        "commit": "b" * 40,
        "reason": "failed_to_prepare",
        "step": "environment",
        "refused_at": "2026-11-10T14:58:00+00:00",
    }

    def beats(more: int):
        wanted = len(line.heartbeats) + more

        async def holds() -> bool:
            return len(line.heartbeats) >= wanted

        return holds

    def carried() -> list[dict]:
        return [b["refused_revision"] for _, b in line.heartbeats if "refused_revision" in b]

    async with Serving(worker) as serving:
        await serving.until(beats(2))
        before = carried()
        left.write_text('{"commit": "b')
        await serving.until(beats(2))
        half_written = carried()
        write_whole(left, said)
        await serving.until(beats(3))
        once = carried()
        # The runtime forgets the session, as when another process registers under this id.
        async with world.store.exclusive() as tx:
            [session] = await tx.live_sessions()
            await tx.save_session(replace(session, ended_at=world.clock()))
        await serving.until(beats(3))
        [reading] = await _operators_reading(world)

    assert (before, half_written, once) == ([], [], [said])
    assert carried() == [said, said]
    refused = reading["refused_revision"]
    assert {k: refused[k] for k in ("commit", "reason", "step", "refused_at")} == {
        **said,
        "refused_at": "2026-11-10T14:58:00Z",
    }
    assert _refused_revision_line(reading) == (
        f"{'b' * 40} failed_to_prepare at environment, refused 2026-11-10T14:58:00Z, "
        f"reported {refused['reported_at']}"
    )


async def _operators_reading(world: World) -> list[dict]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=world.app), base_url="http://runtime.test"
    ) as operator:
        reply = await operator.get("/api/v1/workers", headers={"Authorization": "Bearer operator"})
    assert reply.status_code == 200, reply.text
    return reply.json()


# --------------------------------------------------------------------------- the loop


class _World:
    def __init__(self) -> None:
        self.clock = Clock()
        self.store = MemoryWorkerRegistryStore()
        self.registry = WorkerRegistry(self.store, clock=self.clock)
        self.api = RegistryWorkerApi(self.registry, self.clock)
        self.tool = ScriptedRunner(self.clock)
        self.worker = Worker(
            self.api,
            self.tool,
            worker_id="macbook",
            platform="darwin-arm64",
            clock=self.clock,
            sleep=sleeping_on(self.clock),
        )

    async def session(self):
        """The worker's one live session, as stored."""
        [(session, _)] = await self.registry.sessions()
        return session

    async def health(self) -> str:
        [(_, health)] = await self.registry.sessions()
        return health

    async def registered(self) -> bool:
        return bool(await self.registry.sessions())

    def state(self, operation_id: str, state: OperationState):
        async def holds() -> bool:
            async with self.store.exclusive() as tx:
                return (await tx.operation(operation_id)).state is state

        return holds

    def heard_since(self, moment):
        async def holds() -> bool:
            return (await self.session()).last_heartbeat_at > moment

        return holds


@pytest.fixture
def w() -> _World:
    return _World()


async def test_a_gap_while_an_operation_runs_is_carried_by_the_renewal_that_gets_through(w):
    """The claim-held path: the renewal reports, and the lease outlives the gap. Bug caught: a
    gap counted only between claims, so a connection lost during a play never reaches the
    runtime; or one that ends the operation it only delayed."""
    w.tool.run_seconds = 50
    queued = await queue(w.registry, request(), max_attempts=1)
    w.api.down_as = UnreachableKind.IDENTITY_PROVIDER_NO_ANSWER

    async with Serving(w.worker) as serving:
        await serving.until(w.state(queued.operation_id, OperationState.CLAIMED))
        claimed_at = w.clock()
        w.api.down = {"renew"}
        await serving.until(lambda: _reached(len(w.api.unanswered) >= 2))
        w.api.down = set()
        await serving.until(w.state(queued.operation_id, OperationState.SETTLED))

    session = await w.session()
    assert w.api.unanswered == ["renew", "renew"]
    assert session.last_gap == ConnectionGap(
        first_failure_at=claimed_at + HEARTBEAT,
        last_failure_at=claimed_at + 2 * HEARTBEAT,
        failures=2,
        last_error=UnreachableKind.IDENTITY_PROVIDER_NO_ANSWER,
    )
    assert session.last_gap_reported_at == claimed_at + 3 * HEARTBEAT
    async with w.store.exclusive() as tx:
        assert (await tx.operation(queued.operation_id)).result == as_served(passing())


@pytest.mark.parametrize(
    "probe",
    [ToolHealth("online"), ToolHealth("offline", StatusReason.TOOL_UNREACHABLE)],
    ids=["a-probe-that-reads-ready", "a-probe-with-its-own-reason"],
)
async def test_a_reset_that_failed_is_the_reason_given_until_a_reset_holds(w, probe):
    """Bug caught: a worker whose tool was never reset reading ready, so its next claim's
    ``not_executed`` comes with no warning; or the reset's failure hiding for good once the
    tool is reset."""
    w.tool.probe = probe
    w.tool.reset_raises = RuntimeError("the tool held a place it couldn't close")

    async with Serving(w.worker) as serving:
        await serving.until(w.registered)
        unreset = await w.session()
        w.tool.reset_raises = None
        queued = await queue(w.registry, request(), max_attempts=1)
        await serving.until(w.state(queued.operation_id, OperationState.SETTLED))
        await serving.until(w.heard_since(w.clock()))
        reset = await w.session()

    assert (unreset.runtime_status, unreset.status_reason) == (
        probe.status,
        StatusReason.TOOL_NOT_RESET,
    )
    assert (reset.runtime_status, reset.status_reason) == (probe.status, probe.reason)
    assert w.tool.resets == 1


async def test_outside_the_window_is_the_reason_given_before_a_reset_that_failed(w):
    """R5.64. Bug caught: a Mac outside its window read as one whose tool is broken, so an
    operator repairs what its owner simply has back."""
    w.tool.reset_raises = OSError("the place is open elsewhere")
    w.tool.probe = ToolHealth("offline", StatusReason.OUTSIDE_WINDOW)
    async with Serving(w.worker) as serving:
        await serving.until(w.registered)
        await serving.until(w.heard_since(w.clock()))
        outside = await w.session()
        w.tool.probe = ToolHealth("online")
        await serving.until(w.heard_since(w.clock() + HEARTBEAT))
        opened = await w.session()

    assert (outside.runtime_status, outside.status_reason) == ("offline", "outside_window")
    assert (opened.runtime_status, opened.status_reason) == ("online", "tool_not_reset")


async def test_a_play_queued_before_the_window_closed_isnt_claimed_until_it_opens(w):
    """R5.62's §2.3: the window is when the owner lends the Mac, whatever the play does. Bug
    caught: a play that was waiting run in Studio on a Mac its owner has back."""
    async with Serving(w.worker) as serving:
        await serving.until(w.registered)
        w.tool.probe = ToolHealth("offline", StatusReason.OUTSIDE_WINDOW)
        await serving.until(w.heard_since(w.clock() + HEARTBEAT))
        waiting = await queue(w.registry)
        await serving.until(w.heard_since(w.clock() + 3 * HEARTBEAT))
        outside = (await w.state(waiting.operation_id, OperationState.QUEUED)(), len(w.tool.runs))
        w.tool.probe = ToolHealth("online")
        await serving.until(w.state(waiting.operation_id, OperationState.SETTLED))

    assert (outside, len(w.tool.runs)) == ((True, 0), 1)


async def test_a_drained_worker_finishes_the_claim_it_holds_and_takes_no_other(w):
    """R5.62's drain. Bug caught: a drain that stops the operation in flight (a play lost to a
    restart), or one that goes on claiming, so the worker never stops."""
    w.tool.run_seconds = 40
    held = await queue(w.registry, request(), max_attempts=1)
    w.clock.advance(1)  # the older operation is claimed first
    waiting = await queue(w.registry, request(dispatch_id="dispatch-2"), max_attempts=1)

    async with Serving(w.worker) as serving:
        await serving.until(w.state(held.operation_id, OperationState.CLAIMED))
        w.worker.drain()
        raised = await serving.ended_with()

    session = await w.session()
    async with w.store.exclusive() as tx:
        finished, untouched = (
            await tx.operation(held.operation_id),
            await tx.operation(waiting.operation_id),
        )
    assert raised is None
    assert (finished.state, finished.result) == (OperationState.SETTLED, as_served(passing()))
    assert (untouched.state, untouched.attempt) == (OperationState.QUEUED, 0)
    assert w.tool.stopped_at == []
    assert (session.stopping, session.runtime_status, await w.health()) == (
        StopReason.DRAINED,
        "offline",
        "offline",
    )
    assert session.stopping_reported_at == session.last_heartbeat_at == w.clock()


async def test_a_worker_drained_before_the_runtime_ever_answered_stops_with_no_session(w):
    """Bug caught: a drain that waits for a runtime that is away, so a restart hangs on the
    very outage it was meant to follow."""
    w.api.down = {"register"}

    async with Serving(w.worker) as serving:
        await serving.until(lambda: _reached(len(w.api.unanswered) >= 2))
        w.worker.drain()
        raised = await serving.ended_with()

    assert raised is None
    assert await w.registry.sessions() == []


# --------------------------------------------------------------------------- the process


class _Signals:
    """The loop's signal handlers, as ``serve_until_stopped`` sets them. ``deliver`` calls the
    handler as the loop would on the signal, so no test sends its own process a real one."""

    def __init__(self, monkeypatch) -> None:
        self._handlers: dict = {}
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(
            loop,
            "add_signal_handler",
            lambda signum, callback, *args: self._handlers.__setitem__(signum, (callback, args)),
        )

    def deliver(self, signum: int) -> None:
        callback, args = self._handlers[signum]
        callback(*args)


@pytest.mark.parametrize(
    ("signum", "said", "finished"),
    [
        (signal.SIGTERM, StopReason.SIGNAL, False),
        (signal.SIGINT, StopReason.SIGNAL, False),
        (signal.SIGUSR1, StopReason.DRAINED, True),
    ],
    ids=["SIGTERM", "SIGINT", "SIGUSR1"],
)
async def test_each_signal_stops_the_process_its_own_way_and_the_runtime_is_told_which(
    w, monkeypatch, signum, said, finished
):
    """Entered at ``serve_until_stopped``, which the worker's process runs. Bug caught: a stop
    that reaches the runtime as silence, as every stop did before R5.62; SIGTERM finishing a
    play the operator meant to end; or SIGUSR1 abandoning the one it was meant to keep."""
    signals = _Signals(monkeypatch)
    w.tool.run_seconds = 40
    held = await queue(w.registry, request(), max_attempts=1)
    process = asyncio.ensure_future(serve_until_stopped(w.worker))

    for _ in range(5000):
        if await w.state(held.operation_id, OperationState.CLAIMED)():
            break
        await asyncio.sleep(0)
    signals.deliver(signum)
    await asyncio.wait_for(process, timeout=10)

    session = await w.session()
    async with w.store.exclusive() as tx:
        operation = await tx.operation(held.operation_id)
    assert (session.stopping, await w.health()) == (said, "offline")
    assert (operation.state is OperationState.SETTLED, w.tool.stopped_at == []) == (
        finished,
        finished,
    )


@pytest.mark.parametrize(
    ("runtime", "logged"),
    [
        ("away", "the runtime wasn't told that the worker is stopping (signal): the test cut"),
        ("hangs", "the runtime wasn't told that the worker is stopping (signal): no answer in"),
    ],
)
async def test_a_stop_the_runtime_cant_be_told_of_still_stops_and_says_so_in_its_log(
    w, monkeypatch, caplog, runtime, logged
):
    """Bug caught: a worker that can't be stopped while the runtime is away or slow, because
    its last heartbeat is retried, raises, or waits for an answer that never comes. The
    session then reads as it was, which is what the runtime saw."""
    monkeypatch.setattr(serving, "LAST_HEARTBEAT_SECONDS", 0.05)
    signals = _Signals(monkeypatch)
    process = asyncio.ensure_future(serve_until_stopped(w.worker))
    for _ in range(5000):
        if await w.registered():
            break
        await asyncio.sleep(0)
    if runtime == "away":
        w.api.down = {"heartbeat", "claim"}
    else:
        w.api.heartbeat_hangs = True

    with caplog.at_level("WARNING", logger="squadops.remote_execution.serving"):
        signals.deliver(signal.SIGTERM)
        await asyncio.wait_for(process, timeout=10)

    session = await w.session()
    assert (session.stopping, session.runtime_status) == (None, "online")
    assert logged in caplog.text
