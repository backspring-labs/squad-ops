"""The worker's loop, over the real registry (SIP-0117 R3.3, R5.5).

Each test enters at ``Worker.serve()``, the call the worker's process makes, with the runtime
in-process and the test's clock. What it asserts is what the runtime then holds: the
operation's state, its result, and each attempt.
"""

from __future__ import annotations

import pytest

from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from squadops.remote_execution import leasing
from squadops.remote_execution.models import OperationStatus
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.serving import IDLE_POLL, REASON_CANCELLED, Worker
from squadops.remote_execution.workers import (
    OperationState,
    RuntimeAnswerUnreadable,
    WorkerRefused,
)
from tests.unit.remote_execution.registry_contract import (
    PLAY,
    Clock,
    as_served,
    passing,
    queue,
    registration,
    request,
)
from tests.unit.remote_execution.worker_harness import (
    RegistryWorkerApi,
    ScriptedRunner,
    Serving,
    sleeping_on,
)


class _World:
    def __init__(self) -> None:
        self.clock = Clock()
        self.store = MemoryWorkerRegistryStore()
        self.registry = WorkerRegistry(self.store, clock=self.clock)
        self.api = RegistryWorkerApi(self.registry, self.clock)
        self.runner = ScriptedRunner(self.clock)
        self.worker = Worker(
            self.api,
            self.runner,
            worker_id="macbook",
            platform="darwin-arm64",
            clock=self.clock,
            sleep=sleeping_on(self.clock),
        )

    async def enqueue(self, *, max_attempts: int = 2, dispatch_id: str = "dispatch-1"):
        return await queue(
            self.registry, request(dispatch_id=dispatch_id), max_attempts=max_attempts
        )

    async def stored(self, operation_id: str):
        """The operation's row as it is stored. Reading it decides nothing about its lease."""
        async with self.store.exclusive() as tx:
            return await tx.operation(operation_id)

    def settled(self, operation_id: str):
        async def holds() -> bool:
            return (await self.stored(operation_id)).state is OperationState.SETTLED

        return holds

    def claimed(self, operation_id: str, attempt: int = 1):
        async def holds() -> bool:
            operation = await self.stored(operation_id)
            return operation.state is OperationState.CLAIMED and operation.attempt == attempt

        return holds

    async def attempts(self):
        async with self.store.exclusive() as tx:
            return [
                (a.attempt, a.outcome.value if a.outcome else None)
                for a in reversed(await tx.attempts_of("macbook"))
            ]


@pytest.fixture
def w() -> _World:
    return _World()


async def test_a_queued_operation_is_run_and_settled_with_the_tools_result(w):
    """The whole of R3.3 from the worker's side. Bug caught: a worker that registers without
    what it serves (so nothing is ever handed to it), or one that stops renewing while the tool
    runs, so an operation longer than a lease is taken from it. This one runs for 150 seconds
    against a 60-second lease and is accepted on its first attempt."""
    queued = await w.enqueue()
    w.runner.run_seconds = 150

    async with Serving(w.worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    operation = await w.stored(queued.operation_id)
    assert operation.result == as_served(passing("dispatch-1"))
    assert await w.attempts() == [(1, "accepted")]
    assert w.api.renewals >= 150 // leasing.HEARTBEAT_SECONDS - 1
    assert await w.registry.refusals(queued.operation_id) == []
    ((session, health),) = await w.registry.sessions()
    assert (session.worker_id, session.platform, health) == ("macbook", "darwin-arm64", "online")
    assert session.operations == (PLAY,)
    assert session.tool_versions == {"scripted-editor": "7.2"}
    assert w.runner.runs == [queued.request]
    assert w.runner.resets == 1  # at start (#3046), and none for a run that ended cleanly


async def test_a_tool_that_answers_a_probe_late_while_it_runs_keeps_its_lease(w):
    """#3185, entered at ``Worker.serve()``. Bug caught: a renewal that waits on a probe of the
    tool. Roblox Studio answered one after 60 seconds while a play was ending, the 60-second
    lease ran out behind it, and a finished play was taken from the worker. Here a probe made
    while the tool runs lasts 90 seconds, and the 150-second operation is accepted on its
    first attempt because the tool is never probed while it runs."""
    queued = await w.enqueue()
    w.runner.run_seconds = 150
    w.runner.busy_probe_seconds = 90

    async with Serving(w.worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    assert await w.attempts() == [(1, "accepted")]
    assert (await w.stored(queued.operation_id)).result == as_served(passing("dispatch-1"))
    assert w.runner.probes_while_running == 0
    assert w.runner.resets == 1  # the start's (#3046), and none for a claim that was kept
    ((_, health),) = await w.registry.sessions()
    assert health == "online"


async def test_an_operation_that_ends_while_a_refused_renewal_is_out_submits_and_isnt_reset(w):
    """#3185's second half. Bug caught: a worker that reads a refused renewal as "the tool is
    still running", so it resets a tool that had returned (the reset is what relaunched Studio
    into an update, #3184) and tells the runtime nothing of the finished result. The renewal
    here is 70 seconds in flight against a 60-second lease, and the 20-second operation ends
    inside it. The late result reaches the runtime, which refuses and records it; the tool
    isn't stopped or reset; and the second attempt runs on it as it stands."""
    queued = await w.enqueue(max_attempts=2)
    w.runner.run_seconds = 20
    w.api.renewal_takes = [70]

    async with Serving(w.worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    assert await w.attempts() == [(1, "expired"), (2, "accepted")]
    refused = await w.registry.refusals(queued.operation_id)
    assert [(r.fence.attempt, r.refusal.value) for r in refused] == [(1, "not_claimed")]
    assert w.runner.stopped_at == []
    assert w.runner.resets == 1  # the start's only
    assert len(w.runner.runs) == 2
    assert (await w.stored(queued.operation_id)).result == as_served(passing("dispatch-1"))


async def test_a_cancel_stops_the_tool_resets_it_and_settles_the_operation_interrupted(w):
    """R3.3's cancel row. Bug caught: a cancelled operation left running on the tool, or
    settled as anything but ``interrupted`` (it had started), or the tool handed its next
    operation without a reset."""
    queued = await w.enqueue()
    w.runner.run_seconds = None
    w.runner.establishes = {"scripted-editor": "7.2", "place": "p-1"}

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))
        await w.registry.cancel(queued.operation_id)
        await serving.until(w.settled(queued.operation_id))

    operation = await w.stored(queued.operation_id)
    assert (operation.result.status, operation.result.reason) == (
        OperationStatus.INTERRUPTED,
        REASON_CANCELLED,
    )
    assert operation.result.dispatch_id == "dispatch-1"
    # #3236: what the run had established, read after it was stopped and before the reset
    # (the harness's reset clears it, so a read after the reset would carry nothing).
    # R5.32: who served it is the registry's word, added at acceptance to what the run named.
    assert dict(operation.result.ran_with) == {
        "scripted-editor": "7.2",
        "place": "p-1",
        "served_by": "macbook",
    }
    assert len(w.runner.stopped_at) == 1
    assert w.runner.resets == 2  # at start (#3046), then after the cancel
    assert await w.attempts() == [(1, "accepted")]


async def test_a_lease_that_runs_out_unrenewed_stops_the_tool_and_the_next_attempt_runs(w):
    """R3.3's expiry row, from the worker's side. Bug caught: a worker that keeps its tool
    running on an operation the runtime has given up on (two attempts then run at once on one
    tool), one that stops at the first missed renewal instead of at the lease's end, one that
    submits the late result, or one that resets twice for one ending."""
    queued = await w.enqueue(max_attempts=2)
    w.runner.run_seconds = None

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))
        lease_ends = (await w.stored(queued.operation_id)).lease_expires_at
        w.api.down = {"renew", "claim", "heartbeat", "submit_result"}

        async def stopped_and_reset() -> bool:
            return w.runner.resets == 2  # the start's (#3046), then the lease's end

        await serving.until(stopped_and_reset)
        assert len(w.runner.stopped_at) == 1
        assert w.runner.stopped_at[0] >= lease_ends

        w.api.down = set()
        w.runner.run_seconds = 20
        await serving.until(w.settled(queued.operation_id))

    operation = await w.stored(queued.operation_id)
    assert operation.result == as_served(passing("dispatch-1"))
    assert await w.attempts() == [(1, "expired"), (2, "accepted")]
    assert await w.registry.refusals(queued.operation_id) == []
    assert len(w.runner.runs) == 2
    assert w.runner.resets == 2


async def test_what_the_tool_raises_settles_the_operation_interrupted_with_it(w):
    """Bug caught: a tool's crash killing the worker with the claim held (the operation then
    waits out its lease for nothing), or reported as ``not_executed`` when it had started."""
    queued = await w.enqueue()
    w.runner.raises = RuntimeError("the place file is locked")
    w.runner.establishes = {"scripted-editor": "7.2"}

    async with Serving(w.worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    result = (await w.stored(queued.operation_id)).result
    assert result.status is OperationStatus.INTERRUPTED
    assert result.reason == (
        "the tool raised while the operation ran: RuntimeError: the place file is locked"
    )
    assert result.records == ()
    # #3236, read before the reset; the registry adds who served it (R5.32).
    assert dict(result.ran_with) == {"scripted-editor": "7.2", "served_by": "macbook"}
    assert w.runner.resets == 2  # at start (#3046), then after the crash


@pytest.mark.parametrize("ending", ["a cancel", "a raise"])
async def test_a_tool_that_cant_say_what_it_ran_with_is_still_answered(w, ending):
    """#3236. Bug caught: a ``running_with`` that raises taking the worker down with the claim
    held, or an answer that hides it behind an empty ``ran_with`` with nothing said."""
    queued = await w.enqueue()
    w.runner.running_with_raises = OSError("the record is gone")
    if ending == "a cancel":
        w.runner.run_seconds = None
    else:
        w.runner.raises = RuntimeError("the place file is locked")

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))
        if ending == "a cancel":
            await w.registry.cancel(queued.operation_id)
        await serving.until(w.settled(queued.operation_id))

    result = (await w.stored(queued.operation_id)).result
    # Nothing the run named; the registry's own word on who served it is still there (R5.32).
    assert (result.status, dict(result.ran_with)) == (
        OperationStatus.INTERRUPTED,
        {"served_by": "macbook"},
    )
    assert result.reason.endswith(
        "; what it ran with couldn't be read: OSError: the record is gone"
    )
    assert w.runner.resets == 2


async def test_a_tool_that_cant_be_reset_runs_nothing_until_it_can(w):
    """Bug caught: an operation run on a tool whose state is unknown. After a cancel whose
    reset failed, the next operation is answered ``not_executed`` with why and never reaches
    the tool; once the tool resets, the one after runs."""
    first = await w.enqueue(dispatch_id="dispatch-1")
    w.runner.run_seconds = None

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(first.operation_id))
        w.runner.reset_raises = ConnectionError("the editor is not answering")
        await w.registry.cancel(first.operation_id)
        await serving.until(w.settled(first.operation_id))

        second = await w.enqueue(dispatch_id="dispatch-2")
        await serving.until(w.settled(second.operation_id))
        assert len(w.runner.runs) == 1

        w.runner.reset_raises = None
        w.runner.run_seconds = 0
        third = await w.enqueue(dispatch_id="dispatch-3")
        await serving.until(w.settled(third.operation_id))

    assert (await w.stored(first.operation_id)).result.reason == (
        f"{REASON_CANCELLED}; the worker's tool was not reset: "
        "ConnectionError: the editor is not answering"
    )
    refused = (await w.stored(second.operation_id)).result
    assert refused.status is OperationStatus.NOT_EXECUTED
    assert refused.reason == (
        f"the worker's tool could not be reset (operation {first.operation_id} was "
        "cancelled): ConnectionError: the editor is not answering"
    )
    assert refused.dispatch_id == "dispatch-2"
    assert refused.tool_unready is True  # #3192: the worker's tool, never the request
    assert (await w.stored(third.operation_id)).result == as_served(passing("dispatch-3"))
    assert [r.dispatch_id for r in w.runner.runs] == ["dispatch-1", "dispatch-3"]
    assert w.runner.resets == 2  # at start (#3046), and the one that held before the third


async def test_a_reset_that_fails_at_a_claim_reads_not_ready_on_the_status_until_one_holds(w):
    """#3184. In the rehearsal the worker's status file read ``tool_ready: true`` with no note
    after two failed resets, while the runtime's row for it read offline. Bug caught: a status
    that records the reset made at the start alone, so a host reading it (``squadops doctor``,
    the service's own check) is told a tool is ready that every claim is refused on."""
    reports = []
    worker = Worker(
        w.api, w.runner, worker_id="macbook", platform="darwin-arm64", clock=w.clock,
        sleep=sleeping_on(w.clock), report=reports.append,
    )  # fmt: skip
    first = await w.enqueue(dispatch_id="dispatch-1")
    w.runner.run_seconds = None

    async with Serving(worker) as serving:
        await serving.until(w.claimed(first.operation_id))
        assert (reports[-1].tool_ready, reports[-1].tool_note) == (True, "")
        w.runner.reset_raises = ConnectionError("the editor is not answering")
        await w.registry.cancel(first.operation_id)
        await serving.until(w.settled(first.operation_id))
        assert (reports[-1].tool_ready, reports[-1].tool_note) == (
            False,
            "ConnectionError: the editor is not answering",
        )

        w.runner.reset_raises = None
        w.runner.run_seconds = 0
        second = await w.enqueue(dispatch_id="dispatch-2")
        await serving.until(w.settled(second.operation_id))

    assert (reports[-1].tool_ready, reports[-1].tool_note) == (True, "")
    assert (await w.stored(second.operation_id)).result == as_served(passing("dispatch-2"))


async def test_a_worker_whose_session_was_ended_stops_its_tool_and_registers_again(w):
    """Bug caught: a worker that keeps polling a session the runtime ended and looks idle
    forever, or keeps its tool running on the attempt that ended with the session."""
    queued = await w.enqueue(max_attempts=2)
    w.runner.run_seconds = None

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))
        ((first, _),) = await w.registry.sessions()
        intruder = await w.registry.register(registration("macbook", PLAY))

        async def stopped() -> bool:
            return bool(w.runner.stopped_at)

        await serving.until(stopped)
        w.runner.run_seconds = 0
        await serving.until(w.settled(queued.operation_id))

    ((session, _),) = await w.registry.sessions()
    assert session.session_id not in (first.session_id, intruder.session_id)
    assert (await w.stored(queued.operation_id)).result == as_served(passing("dispatch-1"))
    assert await w.attempts() == [(1, "expired"), (2, "accepted")]
    assert w.runner.resets == 2  # at start (#3046), then for the session it lost


async def test_a_worker_told_to_stop_while_it_is_stopping_its_tool_stops(w):
    """Found by this suite: the worker read its own cancellation as the tool's and served on,
    so the process could not be stopped. Bug caught: a stop request that arrives while the
    tool is being stopped is swallowed. ``Serving`` fails when the worker serves on."""
    queued = await w.enqueue()
    w.runner.run_seconds = None

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))
        w.api.down = {"renew", "claim", "heartbeat", "submit_result"}

        async def being_stopped() -> bool:
            return bool(w.runner.stopped_at)

        await serving.until(being_stopped)

    assert w.runner.resets == 1  # at start (#3046) only: a worker being stopped resets nothing
    assert (await w.stored(queued.operation_id)).state is OperationState.CLAIMED


async def test_a_worker_started_before_the_runtime_registers_once_it_answers(w):
    """Bug caught: a worker that exits, or never tries again, when the runtime isn't up yet."""
    w.api.down = {"register"}

    async with Serving(w.worker) as serving:
        started = w.clock()

        async def waited() -> bool:
            return w.clock() >= started + 5 * IDLE_POLL

        await serving.until(waited)
        assert await w.registry.sessions() == []

        w.api.down = set()

        async def registered() -> bool:
            return len(await w.registry.sessions()) == 1

        await serving.until(registered)


async def test_a_result_the_runtime_cant_take_yet_is_submitted_again_and_accepted(w):
    """Bug caught: a result dropped at the first failed submission, so a finished operation
    waits out its lease and runs a second time."""
    queued = await w.enqueue()
    w.api.down = {"submit_result"}

    async with Serving(w.worker) as serving:
        renewed_from = w.api.renewals

        async def retried() -> bool:
            return w.api.renewals >= renewed_from + 3

        await serving.until(retried)
        assert (await w.stored(queued.operation_id)).state is OperationState.CLAIMED

        w.api.down = set()
        await serving.until(w.settled(queued.operation_id))

    assert (await w.stored(queued.operation_id)).result == as_served(passing("dispatch-1"))
    assert await w.attempts() == [(1, "accepted")]
    assert len(w.runner.runs) == 1


async def test_a_result_the_runtime_never_takes_is_given_up_after_one_lease(w):
    """Bug caught: a worker that holds a claim for ever, renewing it, because the submission
    alone keeps failing. It stops after one lease's length, the lease runs out, and the
    operation's last attempt settles as ``interrupted``."""
    queued = await w.enqueue(max_attempts=1)
    w.api.down = {"submit_result"}

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))
        claimed_at = w.clock()

        async def settled() -> bool:
            return (await w.registry.operation(queued.operation_id)).state is (
                OperationState.SETTLED
            )

        await serving.until(settled)

    operation = await w.stored(queued.operation_id)
    assert operation.result.status is OperationStatus.INTERRUPTED
    assert await w.attempts() == [(1, "expired")]
    assert (w.clock() - claimed_at).total_seconds() < 3 * leasing.LEASE_SECONDS


@pytest.mark.parametrize(
    "refusal",
    [WorkerRefused("HTTP 403: Missing required scopes"), RuntimeAnswerUnreadable("no lease_id")],
    ids=["refused", "unreadable"],
)
async def test_a_worker_the_runtime_refuses_stops_and_leaves_nothing_running(w, refusal):
    """Bug caught: a refusal retried for ever as if the runtime were only unreachable (a wrong
    secret then looks like an idle worker), or the tool left running when the worker stops."""
    queued = await w.enqueue()
    w.runner.run_seconds = None

    async with Serving(w.worker) as serving:
        await serving.until(w.claimed(queued.operation_id))

        async def renew(*_):
            raise refusal

        w.api.renew = renew
        ended = await serving.ended_with()

    assert ended is refusal
    assert len(w.runner.stopped_at) == 1


async def test_a_result_with_evidence_past_its_limit_is_settled_not_executed_naming_it(w):
    """#3049, entered at ``Worker.serve()``. Bugs caught: a provider's oversized console stored
    in the operation's row and sent on every reading of it; the item cut to fit, so the evidence
    reads as complete; or the records credited without the evidence they rest on."""
    from dataclasses import replace

    from squadops.remote_execution.models import EVIDENCE_ITEM_LIMIT_BYTES, EvidenceItem

    queued = await w.enqueue()
    w.runner.result = replace(
        passing("dispatch-1"),
        evidence=(
            EvidenceItem("play_log.json", "{}"),
            EvidenceItem("console.txt", "x" * (EVIDENCE_ITEM_LIMIT_BYTES + 1)),
        ),
    )

    async with Serving(w.worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    result = (await w.stored(queued.operation_id)).result
    assert (result.status, result.records, result.evidence) == (
        OperationStatus.NOT_EXECUTED,
        (),
        (),
    )
    assert result.reason == (
        "the provider's result can't be returned: evidence item 'console.txt' is 262,145 "
        "bytes, past the 262,144-byte limit"
    )
    assert result.ran_with == {"worker": "worker", "served_by": "macbook"}


async def test_a_worker_resets_its_tool_before_it_registers_and_records_what_it_knows(w):
    """#3046, entered at ``Worker.serve()``. Bugs caught:
    - a worker started after a reboot registering with its tool closed, so its health reads
      offline and nothing is ever queued for it (an offline worker is handed nothing);
    - a status that never says the worker registered, or when the runtime last answered, so its
      host can't tell a worker that serves from one that is cut off."""
    reports = []
    worker = Worker(
        w.api,
        w.runner,
        worker_id="macbook",
        platform="darwin-arm64",
        clock=w.clock,
        sleep=sleeping_on(w.clock),
        runtime_api_url="http://spark.test:8001",
        report=reports.append,
    )
    queued = await w.enqueue()

    async with Serving(worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    first, last = reports[0], reports[-1]
    assert (first.tool_ready, first.session_id, w.runner.resets) == (True, None, 1)
    ((session, _),) = await w.registry.sessions()
    assert (last.session_id, last.runtime_api_url) == (session.session_id, "http://spark.test:8001")
    assert last.registered_at is not None and last.last_answer_at >= last.registered_at
    assert last.to_document()["session_id"] == session.session_id


async def test_a_worker_whose_tool_wont_reset_at_start_registers_and_says_why(w):
    """#3046. Bugs caught: a worker that dies at start when its tool is closed (so the service
    restarts it in a loop and never registers), or one that registers and runs claims on a tool
    whose state is unknown."""
    reports = []
    w.runner.reset_raises = ConnectionError("Studio is not answering")
    worker = Worker(
        w.api, w.runner, worker_id="macbook", platform="darwin-arm64", clock=w.clock,
        sleep=sleeping_on(w.clock), report=reports.append,
    )  # fmt: skip
    queued = await w.enqueue()

    async with Serving(worker) as serving:
        await serving.until(w.settled(queued.operation_id))

    result = (await w.stored(queued.operation_id)).result
    assert (reports[0].tool_ready, reports[0].tool_note) == (
        False,
        "ConnectionError: Studio is not answering",
    )
    assert result.status is OperationStatus.NOT_EXECUTED
    assert "its tool's state is unknown" in result.reason
    assert w.runner.runs == []


async def test_a_refused_operations_log_line_names_the_reason_its_result_carries(w, caplog):
    """#3518, entered at the worker's serving loop. Bug caught: the worker's log saying only
    ``not_executed, accepted`` for a request it refused, so a refusal on the Mac (a place it
    doesn't hold, the machine in use) could be read only at the runtime."""
    import logging

    from squadops.remote_execution.models import RemoteOperationResult

    queued = await w.enqueue()
    w.runner.result = RemoteOperationResult(
        status=OperationStatus.NOT_EXECUTED,
        reason="the request pins place aaaa, and this worker holds place bbbb",
        dispatch_id="dispatch-1",
    )

    with caplog.at_level(logging.INFO, logger="squadops.remote_execution.serving"):
        async with Serving(w.worker) as serving:
            await serving.until(w.settled(queued.operation_id))

    assert (
        f"operation {queued.operation_id} attempt 1: not_executed (the request pins place aaaa, "
        "and this worker holds place bbbb), accepted"
    ) in caplog.messages
