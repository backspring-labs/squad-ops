"""What the worker registry guarantees, whatever keeps its rows (SIP-0117 R3.3, R5.4).

One suite, run over the memory store by the unit tests and over Postgres by the integration
tests. A subclass supplies ``store``. Each test enters at ``WorkerRegistry``, the object the
routes call, so the rules and the rows are proved together.
"""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from squadops.remote_execution import leasing
from squadops.remote_execution.models import (
    AssertionOutcome,
    AssertionRecord,
    EvidenceItem,
    OperationStatus,
    RemoteOperationRequest,
    RemoteOperationResult,
)
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.workers import (
    ORIGIN_CAMPAIGN,
    ORIGIN_CYCLE,
    ORIGIN_EVALUATION,
    WINDOW_APPLIED,
    AttemptOutcome,
    CancelEffect,
    ConnectionGap,
    Enqueued,
    Fence,
    FenceRefusal,
    NoWorker,
    OperationOwner,
    OperationState,
    OperationSummary,
    OwnerCancelled,
    RefusedRevision,
    SendConflict,
    ServedOperation,
    StatusReason,
    StopReason,
    UnknownOperation,
    UnknownSession,
    UnreachableKind,
    WorkerRegistration,
    WorkerReport,
    WorkerWindow,
)
from tests.unit.remote_execution.scenario_fixture import door_opens

T0 = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)
LEASE = timedelta(seconds=leasing.LEASE_SECONDS)
PLAY = ServedOperation("fixture-editor", "play_scenario")
BUILD = ServedOperation("fixture-editor", "build_place")
ORIGIN = {"cycle_id": "cyc_1", "run_id": "run_1", "task_id": "task_1"}


@dataclass
class Clock:
    now: datetime = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


_TASKS = itertools.count(1)


def request(
    served: ServedOperation = PLAY, dispatch_id: str = "dispatch-1", task_id: str | None = None
):
    """A request. Each is for a task of its own unless the test names one, so two requests
    are two operations unless a test makes them one task's sends."""
    return RemoteOperationRequest(
        contract="game.playtest",
        mode="simulation",
        provider=served.provider,
        operation=served.operation,
        location="worker",
        source_revision="rev_1",
        source_files={"src/server/init.luau": "return {}\n"},
        scenario=door_opens(),
        task_id=task_id if task_id is not None else f"task_{next(_TASKS)}",
        dispatch_id=dispatch_id,
        place="",  # the fixture provider holds no place
    )


async def queue(registry: WorkerRegistry, asked=None, *, max_attempts: int = 2):
    """Queue a request, whether or not a worker is registered yet, and return its operation."""
    enqueued = await registry.enqueue(
        asked if asked is not None else request(),
        ORIGIN,
        max_attempts=max_attempts,
        only_with_worker=False,
    )
    assert isinstance(enqueued, Enqueued), enqueued
    return enqueued.operation


async def owned(
    registry: WorkerRegistry, cycle: str, campaign: str | None = None, *, max_attempts: int = 2
):
    """Queue a request for the cycle (and its Campaign), and return its operation (#3236)."""
    origin = {"cycle_id": cycle, **({"campaign_id": campaign} if campaign else {})}
    enqueued = await registry.enqueue(
        request(), origin, max_attempts=max_attempts, only_with_worker=False
    )
    assert isinstance(enqueued, Enqueued), enqueued
    return enqueued.operation


def cycle_cancel(registry: WorkerRegistry, cycle: str):
    return registry.cancel_owned(
        ORIGIN_CYCLE, cycle, because=f"cycle {cycle} was cancelled", final=True
    )


def passing(dispatch_id: str = "dispatch-1", by: str = "worker") -> RemoteOperationResult:
    return RemoteOperationResult(
        status=OperationStatus.COMPLETED,
        records=(
            AssertionRecord("door_opens", AssertionOutcome.PASSED, "open", "open", "server"),
            AssertionRecord("score_counts", AssertionOutcome.FAILED, "0", "1", "server"),
        ),
        provider_version="fixture-editor@1",
        ran_with={"worker": by},
        dispatch_id=dispatch_id,
    )


def as_served(result: RemoteOperationResult, by: str = "macbook") -> RemoteOperationResult:
    """``result`` as the registry keeps it once accepted from worker ``by`` (#3200): who served it
    is the registry's word, written into ``ran_with``."""
    return replace(result, ran_with={**result.ran_with, "served_by": by})


class _NoSession:
    """A store's transaction that no longer returns any session, and is otherwise itself."""

    def __init__(self, tx) -> None:
        self._tx = tx

    async def session(self, session_id: str):
        return None

    def __getattr__(self, name: str):
        return getattr(self._tx, name)


def registration(worker_id: str = "macbook", *served: ServedOperation) -> WorkerRegistration:
    return WorkerRegistration(
        worker_id=worker_id,
        platform="macos-arm64",
        tool_versions={"fixture-editor": "1.0"},
        operations=served or (PLAY,),
    )


class WorkerRegistryContract:
    @pytest.fixture
    def clock(self) -> Clock:
        return Clock()

    @pytest.fixture
    def registry(self, store, clock) -> WorkerRegistry:
        return WorkerRegistry(store, clock=clock)

    async def test_a_claim_is_the_oldest_operation_the_session_serves_under_a_new_lease(
        self, registry, clock
    ):
        """Bug caught: a worker handed an operation it doesn't serve, a newer operation before
        an older one, or a second claim while it still holds the first."""
        other = await queue(registry, request(BUILD), max_attempts=2)
        clock.advance(1)
        first = await queue(registry, request(PLAY), max_attempts=2)
        clock.advance(1)
        await queue(registry, request(PLAY), max_attempts=2)
        session = await registry.register(registration("macbook", PLAY))

        claim = await registry.claim(session.session_id)
        again = await registry.claim(session.session_id)

        assert claim.fence.operation_id == first.operation_id
        assert (claim.fence.attempt, claim.fence.session_id) == (1, session.session_id)
        assert claim.request == first.request
        assert claim.lease_expires_at == clock.now + LEASE
        assert claim.reconcile_first is False
        assert again is None
        assert (await registry.operation(other.operation_id)).state is OperationState.QUEUED

    @pytest.mark.parametrize(
        ("stale", "refusal"),
        [
            ({"attempt": 2}, FenceRefusal.STALE_ATTEMPT),
            ({"session_id": "wks-someone-else"}, FenceRefusal.STALE_SESSION),
            ({"lease_id": "lease-earlier"}, FenceRefusal.STALE_LEASE),
            ({"operation_id": "rop-never-queued"}, FenceRefusal.UNKNOWN_OPERATION),
        ],
        ids=["attempt", "session", "lease", "operation"],
    )
    async def test_a_result_under_any_id_that_is_not_current_is_refused_and_recorded(
        self, registry, stale, refusal
    ):
        """Bug caught: a fence checked on some of its ids, so a result with the right lease
        and the wrong attempt settles the operation. And a refusal that leaves no record."""
        queued = await queue(registry, request(), max_attempts=2)
        session = await registry.register(registration())
        claim = await registry.claim(session.session_id)
        presented = Fence(**{**claim.fence.__dict__, **stale})

        refused = await registry.submit_result(presented, passing())

        assert refused.refusal is refusal
        assert (await registry.operation(queued.operation_id)).state is OperationState.CLAIMED
        recorded = await registry.refusals(presented.operation_id)
        assert [(r.fence, r.refusal) for r in recorded] == [(presented, refusal)]

        accepted = await registry.submit_result(claim.fence, passing())

        assert accepted.refusal is None
        settled = await registry.operation(queued.operation_id)
        assert (settled.state, settled.result) == (OperationState.SETTLED, as_served(passing()))
        assert settled.fence is None

    async def test_a_late_result_never_satisfies_a_newer_attempt(self, registry, clock):
        """R3.3's fence, whole. Bug caught: the first worker's completion, arriving after its
        lease ran out and another worker took the operation, read as the operation's result."""
        queued = await queue(registry, request(), max_attempts=3)
        first = await registry.register(registration("macbook"))
        second = await registry.register(registration("mac-mini"))
        early = await registry.claim(first.session_id)
        clock.advance(leasing.LEASE_SECONDS + 1)

        newer = await registry.claim(second.session_id)
        late = await registry.submit_result(early.fence, passing(by="macbook"))

        assert newer.fence.attempt == 2
        assert late.refusal is FenceRefusal.STALE_ATTEMPT
        held = await registry.operation(queued.operation_id)
        assert (held.state, held.fence) == (OperationState.CLAIMED, newer.fence)

        assert (await registry.submit_result(newer.fence, passing(by="mac-mini"))).refusal is None
        assert (await registry.operation(queued.operation_id)).result.ran_with == {
            "worker": "mac-mini",
            "served_by": "mac-mini",
        }

    async def test_who_served_a_result_is_the_registrys_word_not_the_workers(self, registry):
        """#3200. Bug caught: a reading taking the worker's own name for itself, so a baseline's
        and a candidate's plays read as one worker's (or as two) on a claim nothing checked."""
        queued = await queue(registry, request())
        session = await registry.register(registration("macbook"))
        claim = await registry.claim(session.session_id)
        claimed = replace(passing(), ran_with={"served_by": "somebody-else", "tool": "7"})

        assert (await registry.submit_result(claim.fence, claimed)).refusal is None

        assert (await registry.operation(queued.operation_id)).result.ran_with == {
            "served_by": "macbook",
            "tool": "7",
        }

    async def test_a_result_whose_session_the_store_cant_return_is_never_settled_on_the_workers_word(
        self, registry, monkeypatch
    ):
        """#3200, from the MacBook lane's review. The fence was accepted under the session, so a
        store that can't return it is a defect. Bug caught: the result settled with the worker's
        own ``served_by`` standing as the registry's, so two plays read as one worker's on the
        workers' say."""
        queued = await queue(registry, request())
        session = await registry.register(registration("macbook"))
        claim = await registry.claim(session.session_id)
        claimed = replace(passing(), ran_with={"served_by": "somebody-else"})

        async def lost(tx, fence, result):
            return await type(registry)._served(registry, _NoSession(tx), fence, result)

        monkeypatch.setattr(registry, "_served", lost)

        with pytest.raises(RuntimeError, match="which the store doesn't hold"):
            await registry.submit_result(claim.fence, claimed)

        assert (await registry.operation(queued.operation_id)).result is None

    async def test_a_lease_that_runs_out_requeues_and_the_last_attempt_ends_interrupted(
        self, registry, clock
    ):
        """Bug caught: an operation held for ever by a worker that went to sleep; an attempt
        number that doesn't advance, so a late result's fence matches the next attempt; or an
        exhausted operation read as failed or passed."""
        queued = await queue(registry, request(dispatch_id="d-7"), max_attempts=2)
        session = await registry.register(registration())
        first = await registry.claim(session.session_id)
        clock.advance(leasing.LEASE_SECONDS + 1)

        requeued = await registry.operation(queued.operation_id)
        second = await registry.claim(session.session_id)

        assert (requeued.state, requeued.attempt, requeued.fence) == (
            OperationState.QUEUED,
            1,
            None,
        )
        assert second.fence.attempt == 2
        assert second.fence.lease_id != first.fence.lease_id
        assert second.reconcile_first is True

        clock.advance(leasing.LEASE_SECONDS + 1)
        ended = await registry.operation(queued.operation_id)

        assert ended.state is OperationState.SETTLED
        assert ended.result.status is OperationStatus.INTERRUPTED
        assert "attempt 2 of 2" in ended.result.reason
        assert session.session_id in ended.result.reason
        assert (ended.result.dispatch_id, ended.result.records) == ("d-7", ())
        assert await registry.claim(session.session_id) is None

    async def test_a_heartbeat_renews_the_lease_and_carries_a_cancel(self, registry, clock):
        """Bug caught: a long operation losing its lease while its worker reports in; a cancel
        the worker never hears about; a cancelled operation's ``interrupted`` result refused."""
        queued = await queue(registry, request(), max_attempts=1)
        session = await registry.register(registration())
        claim = await registry.claim(session.session_id)

        clock.advance(40)
        renewed = await registry.heartbeat(session.session_id, "online", claim.fence)
        clock.advance(40)  # 80 s after the claim: past the first expiry, inside the renewed one
        await registry.cancel(queued.operation_id)
        told = await registry.heartbeat(session.session_id, "degraded", claim.fence)

        assert (renewed.refusal, renewed.expires_at) == (None, T0 + timedelta(seconds=40) + LEASE)
        assert renewed.cancel_requested is False
        assert (told.refusal, told.cancel_requested) == (None, True)
        assert await registry.heartbeat(session.session_id, "online", None) is None

        interrupted = RemoteOperationResult(
            status=OperationStatus.INTERRUPTED,
            reason="cancelled during the play session",
            dispatch_id="dispatch-1",
        )
        assert (await registry.submit_result(claim.fence, interrupted)).refusal is None
        assert (await registry.operation(queued.operation_id)).result == as_served(interrupted)

    async def test_a_heartbeat_after_the_lease_ran_out_is_told_so_and_the_operation_is_freed(
        self, registry, clock
    ):
        """Bug caught: a heartbeat that revives a lease already run out, so two workers can
        hold one operation once the second has claimed it."""
        queued = await queue(registry, request(), max_attempts=2)
        session = await registry.register(registration())
        claim = await registry.claim(session.session_id)
        clock.advance(leasing.LEASE_SECONDS + 1)

        reading = await registry.heartbeat(session.session_id, "online", claim.fence)

        assert (reading.refusal, reading.expires_at) == (FenceRefusal.LEASE_EXPIRED, None)
        assert (await registry.operation(queued.operation_id)).state is OperationState.QUEUED
        late = await registry.submit_result(claim.fence, passing())
        assert late.refusal is FenceRefusal.NOT_CLAIMED

    async def test_a_worker_that_registers_again_ends_its_session_and_the_attempt_it_held(
        self, registry
    ):
        """A restart. Bug caught: the old session still able to renew or submit, or the
        operation it held staying claimed by a process that no longer exists."""
        queued = await queue(registry, request(), max_attempts=2)
        before = await registry.register(registration("macbook"))
        held = await registry.claim(before.session_id)

        after = await registry.register(registration("macbook"))

        assert after.session_id != before.session_id
        with pytest.raises(UnknownSession):
            await registry.heartbeat(before.session_id, "online", held.fence)
        with pytest.raises(UnknownSession):
            await registry.claim(before.session_id)
        assert (await registry.operation(queued.operation_id)).state is OperationState.QUEUED
        assert [s.session_id for s, _ in await registry.sessions()] == [after.session_id]

        reclaimed = await registry.claim(after.session_id)

        assert (reclaimed.fence.attempt, reclaimed.reconcile_first) == (2, True)
        stale = await registry.submit_result(held.fence, passing())
        assert stale.refusal is FenceRefusal.STALE_ATTEMPT

    async def test_the_same_fence_resubmitting_its_accepted_result_is_answered_once(self, registry):
        """A worker whose first submission's reply was lost. Bug caught: the retry refused, so
        the worker reports a failure for work that was accepted; or the retry's body stored
        over the result that was accepted."""
        queued = await queue(registry, request(), max_attempts=1)
        session = await registry.register(registration())
        claim = await registry.claim(session.session_id)
        await registry.submit_result(claim.fence, passing(by="first"))

        again = await registry.submit_result(claim.fence, passing(by="retry"))

        assert (again.refusal, again.replayed) == (None, True)
        assert (await registry.operation(queued.operation_id)).result.ran_with == {
            "worker": "first",
            "served_by": "macbook",
        }
        assert await registry.refusals(queued.operation_id) == []

    async def test_a_cancel_before_any_claim_settles_as_not_executed(self, registry):
        """Bug caught: a cancelled operation a worker can still claim and run; or one that
        reads interrupted, though no worker began it."""
        queued = await queue(registry, request(dispatch_id="d-9"), max_attempts=2)
        session = await registry.register(registration())

        cancelled = await registry.cancel(queued.operation_id)

        assert cancelled.state is OperationState.SETTLED
        assert (cancelled.result.status, cancelled.result.reason, cancelled.result.dispatch_id) == (
            OperationStatus.NOT_EXECUTED,
            leasing.REASON_CANCELLED_UNCLAIMED,
            "d-9",
        )
        assert await registry.claim(session.session_id) is None
        with pytest.raises(UnknownOperation):
            await registry.cancel("rop-never-queued")

    async def test_a_cancelled_claim_whose_worker_goes_silent_settles_interrupted(
        self, registry, clock
    ):
        """R5.6. Bug caught: the lease runs out, an attempt is left, and the operation is
        queued again still marked cancelled: no worker may claim it and nothing settles it, so
        its requester waits on it for ever."""
        queued = await queue(registry, request(dispatch_id="d-4"), max_attempts=3)
        session = await registry.register(registration())
        await registry.claim(session.session_id)

        marked = await registry.cancel(queued.operation_id)
        clock.advance(leasing.LEASE_SECONDS + 1)
        after = await registry.operation(queued.operation_id)

        assert (marked.state, marked.cancel_requested) == (OperationState.CLAIMED, True)
        assert after.state is OperationState.SETTLED
        assert (after.result.status, after.result.reason, after.result.dispatch_id) == (
            OperationStatus.INTERRUPTED,
            f"cancelled while attempt 1 held it, and worker session {session.session_id} "
            "stopped renewing its lease before it answered",
            "d-4",
        )
        assert await registry.claim(session.session_id) is None

    async def test_two_workers_claiming_at_once_never_share_an_operation(self, registry):
        """Bug caught: a claim that reads the queue and writes the lease in two steps, so two
        workers that ask together are both handed the one operation."""
        queued = await queue(registry, request(), max_attempts=2)
        sessions = [await registry.register(registration(f"worker-{n}")) for n in range(4)]

        claims = await asyncio.gather(*(registry.claim(s.session_id) for s in sessions))

        won = [c for c in claims if c is not None]
        assert [c.fence.operation_id for c in won] == [queued.operation_id]
        assert won[0].fence.attempt == 1

    @pytest.mark.parametrize(
        ("silent_for", "serving", "reason", "unreachable"),
        [
            (0, BUILD, "no registered worker serves fixture-editor/play_scenario", ()),
            (
                leasing.SESSION_SILENT_SECONDS + 1,
                PLAY,
                "macbook serves fixture-editor/play_scenario and is offline "
                "(last heard from at 2026-11-10T15:00:00+00:00)",
                ("macbook",),
            ),
            (leasing.SESSION_SILENT_SECONDS, PLAY, None, ()),
        ],
        ids=["nobody serves it", "its worker went silent", "its worker is heard from"],
    )
    async def test_an_operation_no_worker_can_run_now_says_which_reason(
        self, registry, clock, silent_for, serving, reason, unreachable
    ):
        """Bug caught: "no worker" for a worker that is only asleep, which sends the operator
        to install something that is installed; or a silent worker counted as available, so
        the operation waits out its whole timeout."""
        await registry.register(registration("macbook", serving))
        clock.advance(silent_for)

        verdict = await registry.no_worker_for("fixture-editor", "play_scenario")

        assert (verdict.reason if verdict else None) == reason
        assert (verdict.unreachable if verdict else ()) == unreachable
        health = "offline" if silent_for > leasing.SESSION_SILENT_SECONDS else "online"
        assert [status for _, status in await registry.sessions()] == [health]

    async def test_a_registration_that_could_never_be_matched_is_refused_with_every_defect(
        self, registry
    ):
        """Bug caught: a worker registered with nothing to serve, which then looks available
        and is never given work; or only the first defect named."""
        bad = WorkerRegistration(
            worker_id=" ",
            platform="",
            tool_versions={"studio": ""},
            operations=(PLAY, PLAY, ServedOperation("fixture-editor", "")),
        )

        with pytest.raises(ValueError) as raised:
            await registry.register(bad)

        assert str(raised.value).split("; ") == [
            "worker_id is empty",
            "platform is empty",
            "fixture-editor/play_scenario is named more than once",
            "an operation with an empty provider or name: ('fixture-editor', '')",
            "a tool version with an empty name or value: 'studio': ''",
        ]
        assert await registry.sessions() == []
        with pytest.raises(ValueError, match="names no operation"):
            await registry.register(WorkerRegistration("macbook", "macos-arm64", {}, operations=()))

    async def test_a_health_word_outside_the_vocabulary_is_refused(self, registry):
        """Bug caught: ``busy`` stored as a health value. Busy is the lease."""
        session = await registry.register(registration())

        with pytest.raises(ValueError, match="'busy' is none of online, degraded"):
            await registry.heartbeat(session.session_id, "busy", None)

    async def test_a_transaction_that_fails_keeps_none_of_its_writes(self, store, registry):
        """The store's own promise. Bug caught: a claim whose lease is written and whose
        attempt row is not, which leaves an operation no fence can ever settle."""
        queued = await queue(registry, request(), max_attempts=1)
        session = await registry.register(registration())

        with pytest.raises(RuntimeError, match="mid-transaction"):
            async with store.exclusive() as tx:
                operation = await tx.operation(queued.operation_id)
                await tx.save_operation(
                    leasing.claimed(operation, session, "lease-half-written", T0)
                )
                raise RuntimeError("mid-transaction")

        assert (await registry.operation(queued.operation_id)).state is OperationState.QUEUED
        assert (await registry.claim(session.session_id)).fence.attempt == 1

    # ------------------------------------------------------------------ one operation per send

    async def test_a_send_that_asks_again_is_given_the_operation_it_asked_for(
        self, clock, registry
    ):
        """A requester whose answer was lost, or that restarted, asks again under the same
        send (R5.6). Bug caught: a second operation for one send, both run in the editor and
        one read by nobody; or the repeat refused because the worker went quiet since."""
        session = await registry.register(registration())
        asked = request(task_id="task_7", dispatch_id="send-1")
        first = await registry.enqueue(asked, ORIGIN, max_attempts=2, only_with_worker=True)
        await registry.claim(session.session_id)
        clock.advance(leasing.SESSION_SILENT_SECONDS + 5)  # quiet, and its lease still held

        again = await registry.enqueue(asked, ORIGIN, max_attempts=2, only_with_worker=True)

        assert isinstance(first, Enqueued) and isinstance(again, Enqueued)
        assert (first.repeated, again.repeated) == (False, True)
        assert again.operation.operation_id == first.operation.operation_id
        assert again.operation.state is OperationState.CLAIMED
        assert await registry.no_worker_for(PLAY.provider, PLAY.operation) is not None

    async def test_a_send_asking_with_a_different_request_is_refused_and_the_first_stands(
        self, registry
    ):
        """Bug caught: the second request replacing the first under one send, so the result
        read is for a tree or scenario the send never asked about."""
        first = await queue(registry, request(task_id="task_7", dispatch_id="send-1"))
        changed = replace(
            request(task_id="task_7", dispatch_id="send-1"), source_revision="rev_other"
        )

        with pytest.raises(SendConflict, match="send-1 of task task_7"):
            await registry.enqueue(changed, ORIGIN, max_attempts=2, only_with_worker=False)

        stored = await registry.operation(first.operation_id)
        assert stored.request.source_revision == "rev_1"
        assert stored.state is OperationState.QUEUED

    async def test_a_newer_send_stops_every_older_sends_operation_and_reads_only_its_own(
        self, clock, registry
    ):
        """The task was sent again (a retry, a resumed run), so the older sends' replies would
        be dropped and their operations read by nobody (R5.6). Bug caught: an older operation
        left to run in the editor beside the new one; another task's operation stopped; or a
        settled result rewritten."""
        session = await registry.register(registration())
        claimed = await queue(registry, request(task_id="task_7", dispatch_id="send-1"))
        await registry.claim(session.session_id)
        clock.advance(1)  # oldest first: the order the stopped operations are named in
        queued = await queue(registry, request(task_id="task_7", dispatch_id="send-2"))
        other = await queue(registry, request(task_id="task_8", dispatch_id="send-1"))

        newest = await registry.enqueue(
            request(task_id="task_7", dispatch_id="send-3"),
            ORIGIN,
            max_attempts=2,
            only_with_worker=True,
        )

        assert isinstance(newest, Enqueued)
        assert newest.superseded == (claimed.operation_id, queued.operation_id)
        held = await registry.operation(claimed.operation_id)
        assert (held.state, held.cancel_requested) == (OperationState.CLAIMED, True)
        stopped = await registry.operation(queued.operation_id)
        assert (stopped.state, stopped.result.status, stopped.result.reason) == (
            OperationState.SETTLED,
            OperationStatus.NOT_EXECUTED,
            leasing.superseded_reason("send-3"),
        )
        assert stopped.result.dispatch_id == "send-2"
        assert (await registry.operation(other.operation_id)).state is OperationState.QUEUED

    @pytest.mark.parametrize(
        ("holds", "queued"),
        [("a" * 64, True), ("b" * 64, False), (None, False)],
        ids=["the-place-asked", "another-place", "no-place"],
    )
    async def test_an_operation_for_a_place_is_queued_only_while_a_worker_holds_it(
        self, registry, holds, queued
    ):
        """#3475. Bugs caught: an operation for one place queued and leased to a worker holding
        another, so it is refused at the worker after a lease and a Studio reset; a worker that
        registered no place assumed to hold it; or the registered place lost by the store, so
        no worker ever holds it. The worker's own check stays the authority (R5.49)."""
        from squadops.remote_execution.workers import PLACE_FACT

        base = registration()
        facts = {**base.tool_versions, **({PLACE_FACT: holds} if holds else {})}
        session = await registry.register(replace(base, tool_versions=facts))

        answer = await registry.enqueue(
            replace(request(), place="a" * 64), ORIGIN, max_attempts=2, only_with_worker=True
        )

        assert session.place == (holds or "")
        assert isinstance(answer, Enqueued) is queued
        if not queued:
            held = f"place {'b' * 16}…" if holds else "no place"
            assert answer.reason == (
                f"no registered worker that serves {PLAY.provider}/{PLAY.operation} holds place "
                f"{'a' * 16}…: macbook holds {held}"
            )

    async def test_a_newer_send_with_no_worker_queues_nothing_and_still_stops_the_older(
        self, store, registry
    ):
        """Bug caught: the older send's operation left queued because the newer one couldn't
        be, so it runs for nobody the moment a worker returns."""
        older = await queue(registry, request(task_id="task_7", dispatch_id="send-1"))

        newer = await registry.enqueue(
            request(task_id="task_7", dispatch_id="send-2"),
            ORIGIN,
            max_attempts=2,
            only_with_worker=True,
        )

        assert isinstance(newer, NoWorker)
        assert newer.reason == "no registered worker serves fixture-editor/play_scenario"
        stopped = await registry.operation(older.operation_id)
        assert (stopped.state, stopped.result.reason) == (
            OperationState.SETTLED,
            leasing.superseded_reason("send-2"),
        )
        async with store.exclusive() as tx:
            assert await tx.operation_for_send("task_7", "send-2") is None

    async def test_a_cancel_after_an_attempt_that_lapsed_is_interrupted_never_not_executed(
        self, clock, registry
    ):
        """Queued again after its first attempt's lease ran out, then stopped. Bug caught: it
        reads not executed, "no worker began it", though attempt 1 began in the editor and
        may have run there."""
        session = await registry.register(registration())
        queued = await queue(registry, request(dispatch_id="d-3"), max_attempts=2)
        await registry.claim(session.session_id)
        clock.advance(leasing.LEASE_SECONDS + 1)
        assert (await registry.operation(queued.operation_id)).state is OperationState.QUEUED

        stopped = await registry.cancel(queued.operation_id)

        assert (stopped.result.status, stopped.result.reason) == (
            OperationStatus.INTERRUPTED,
            f"{leasing.REASON_CANCELLED_UNCLAIMED}; attempt 1 had begun and its lease ran out "
            "with no result, so whether it ran is unknown",
        )

    async def test_an_operator_reads_each_live_session_with_what_it_holds_and_its_refusals(
        self, registry, clock
    ):
        """#3047, on every store. Bug caught: another worker's refusals shown as this one's; an
        earlier session's refusals lost when its worker registered again; a silent session read
        as online; or an operation shown held by a worker whose lease ran out."""
        queued = await queue(registry, request(), max_attempts=3)
        first = await registry.register(registration("macbook"))
        early = await registry.claim(first.session_id)
        a = await registry.submit_result(replace(early.fence, lease_id="lease-earlier"), passing())
        clock.advance(1)
        again = await registry.register(registration("macbook"))
        b = await registry.submit_result(early.fence, passing())
        clock.advance(1)
        other = await registry.register(registration("mac-mini"))
        held = await registry.claim(other.session_id)
        c = await registry.submit_result(replace(held.fence, lease_id="lease-earlier"), passing())
        clock.advance(leasing.HEARTBEAT_SECONDS)
        await registry.heartbeat(again.session_id, "online", None)
        while_held = await registry.readings()
        clock.advance(leasing.LEASE_SECONDS)
        await registry.heartbeat(again.session_id, "degraded", None)

        lapsed = await registry.readings()
        newest = await registry.readings(refusals=1)

        assert [(r.session.worker_id, r.health) for r in while_held] == [
            ("macbook", "online"),
            ("mac-mini", "online"),
        ]
        assert [o.fence for o in while_held[1].held] == [held.fence]
        assert [(r.session.session_id, r.health) for r in lapsed] == [
            (again.session_id, "degraded"),
            (other.session_id, "offline"),
        ]
        macbook, mini = lapsed
        assert [(r.fence, r.refusal) for r in macbook.refusals] == [
            (early.fence, b.refusal),
            (replace(early.fence, lease_id="lease-earlier"), a.refusal),
        ]
        assert [(r.fence, r.refusal) for r in mini.refusals] == [
            (replace(held.fence, lease_id="lease-earlier"), c.refusal)
        ]
        assert (macbook.held, mini.held) == ((), ())
        assert (await registry.operation(queued.operation_id)).state is OperationState.QUEUED
        assert [r.fence for r in newest[0].refusals] == [early.fence]

    async def test_an_owners_plays_are_a_page_newest_first_without_their_bulk(
        self, registry, clock
    ):
        """#3536, on every store: what a cycle's list route returns. Bug caught: another cycle's
        play listed; the page taken before the order; a settled play's outcomes lost on the way
        out of the store's columns; or a play shown held by a worker whose lease ran out."""
        first = await owned(registry, "cyc_a", max_attempts=2)
        clock.advance(1)
        await owned(registry, "cyc_b")
        clock.advance(1)
        second = await owned(registry, "cyc_a", max_attempts=2)
        session = await registry.register(registration())
        claim = await registry.claim(session.session_id)
        await registry.submit_result(claim.fence, passing())
        await registry.claim(session.session_id)  # cyc_b's
        clock.advance(leasing.LEASE_SECONDS + 1)

        plays = await registry.operations_owned(ORIGIN_CYCLE, "cyc_a", limit=10, offset=0)

        assert [p.operation_id for p in plays] == [second.operation_id, first.operation_id]
        waiting, settled = plays
        assert (waiting.state, waiting.status, waiting.outcomes) == (
            OperationState.QUEUED,
            None,
            (),
        )
        assert settled == OperationSummary.of(await registry.operation(first.operation_id))
        assert settled.outcomes == (AssertionOutcome.PASSED, AssertionOutcome.FAILED)
        assert (settled.status, settled.scenario_id) == (
            OperationStatus.COMPLETED,
            first.request.scenario.scenario_id,
        )
        [older] = await registry.operations_owned(ORIGIN_CYCLE, "cyc_a", limit=1, offset=1)
        assert older.operation_id == first.operation_id
        [lapsed] = await registry.operations_owned(ORIGIN_CYCLE, "cyc_b", limit=10, offset=0)
        assert (lapsed.state, lapsed.attempt) == (OperationState.QUEUED, 1)
        with pytest.raises(ValueError, match="requested_by"):
            await registry.operations_owned("requested_by", "agent", limit=1, offset=0)

    async def test_a_plays_history_is_every_claim_and_every_refused_result(self, registry, clock):
        """#3536. Bug caught: only the last claim shown, so a play that lapsed on one worker and
        passed on another reads as one clean attempt."""
        queued = await owned(registry, "cyc_a", max_attempts=2)
        lost = await registry.register(registration("macbook"))
        early = await registry.claim(lost.session_id)
        clock.advance(leasing.LEASE_SECONDS + 1)
        late = await registry.submit_result(early.fence, passing())
        other = await registry.register(registration("mac-mini"))
        again = await registry.claim(other.session_id)
        await registry.submit_result(again.fence, passing())

        history = await registry.history(queued.operation_id)

        assert [(a.attempt, a.worker_id, a.outcome) for a in history.attempts] == [
            (1, "macbook", AttemptOutcome.EXPIRED),
            (2, "mac-mini", AttemptOutcome.ACCEPTED),
        ]
        assert [(r.fence, r.refusal) for r in history.refusals] == [(early.fence, late.refusal)]
        assert history.operation.result == as_served(passing(), "mac-mini")
        with pytest.raises(UnknownOperation):
            await registry.history("rop_none")

    # ------------------------------------------------------------------ an owner's cancel (#3236)

    async def test_an_owners_cancel_stops_what_it_has_out_and_nothing_else(self, registry, clock):
        """SIP-0117 R5.30. Bug caught (2026-11-19): an aborted Campaign's repair cycle left its
        claimed play with the worker. The play ran to its end and its result was taken as any
        other's, because nothing could ask for "this cycle's operations"."""
        session = await registry.register(registration())
        held = await owned(registry, "cyc_9")
        claim = await registry.claim(session.session_id)
        clock.advance(1)
        waiting = await owned(registry, "cyc_9")
        elsewhere = await owned(registry, "cyc_other")

        reached = await cycle_cancel(registry, "cyc_9")

        assert [(c.operation_id, c.task_id, c.effect) for c in reached] == [
            (held.operation_id, held.request.task_id, CancelEffect.STOP_REQUESTED),
            (waiting.operation_id, waiting.request.task_id, CancelEffect.SETTLED),
        ]
        told = await registry.heartbeat(session.session_id, "online", claim.fence)
        assert (told.refusal, told.cancel_requested) == (None, True)
        settled = await registry.operation(waiting.operation_id)
        assert (settled.state, settled.result.status, settled.result.reason) == (
            OperationState.SETTLED,
            OperationStatus.NOT_EXECUTED,
            f"{leasing.REASON_CANCELLED_UNCLAIMED}: cycle cyc_9 was cancelled",
        )
        untouched = await registry.operation(elsewhere.operation_id)
        assert (untouched.state, untouched.cancel_requested) == (OperationState.QUEUED, False)

    async def test_a_result_that_arrives_after_the_cancel_is_kept_and_is_no_evidence(
        self, registry, store
    ):
        """The play that finished before its worker's next renewal. Bug caught: the same
        incident's other half. The cancel was recorded first, so it wins: every reader of the
        operation sees ``interrupted``, and what the worker ran stays on the record."""
        session = await registry.register(registration())
        operation = await owned(registry, "cyc_9", max_attempts=1)
        claim = await registry.claim(session.session_id)
        await cycle_cancel(registry, "cyc_9")

        answered = await registry.submit_result(claim.fence, passing())
        again = await registry.submit_result(claim.fence, passing(by="retry"))

        stored = await registry.operation(operation.operation_id)
        assert (answered.refusal, answered.replayed) == (None, False)
        assert (again.refusal, again.replayed) == (None, True)
        assert (stored.state, stored.result.status, stored.result.records) == (
            OperationState.SETTLED,
            OperationStatus.INTERRUPTED,
            (),
        )
        assert stored.result.reason == (
            "cancelled while attempt 1 held it. Its worker's result (completed) arrived after "
            "the cancel: it is kept as the late result, and is no evidence"
        )
        # #3200: who served a late result is the registry's word too.
        assert stored.late_result == as_served(passing())
        async with store.exclusive() as tx:
            assert (await tx.attempt(operation.operation_id, 1)).outcome is AttemptOutcome.CANCELLED
        assert await registry.refusals(operation.operation_id) == []

    async def test_a_result_settled_before_the_cancel_stands(self, registry):
        """The registry's order decides a race, and the rows say which came first. Bug caught:
        a cancel that rewrites a result already taken in, so a reading its cycle acted on
        changes under it."""
        session = await registry.register(registration())
        operation = await owned(registry, "cyc_9")
        claim = await registry.claim(session.session_id)
        await registry.submit_result(claim.fence, passing())

        reached = await cycle_cancel(registry, "cyc_9")

        stored = await registry.operation(operation.operation_id)
        assert reached == []
        assert (stored.result, stored.late_result, stored.cancel_requested) == (
            as_served(passing()),
            None,
            False,
        )

    @pytest.mark.parametrize("lapsed_first", [False, True], ids=["cancel-then-silence", "silence"])
    async def test_a_cancelled_operation_whose_worker_never_answers_is_never_run_again(
        self, registry, clock, lapsed_first
    ):
        """A worker that disconnects during the cancel, or was gone before it. Bug caught: the
        lease runs out, an attempt is left, and the operation goes to the next worker: a
        cancelled play runs after all."""
        first = await registry.register(registration())
        second = await registry.register(registration("mac-mini"))
        operation = await owned(registry, "cyc_9", max_attempts=3)
        await registry.claim(first.session_id)

        if lapsed_first:
            clock.advance(leasing.LEASE_SECONDS + 1)
        reached = await cycle_cancel(registry, "cyc_9")
        clock.advance(leasing.LEASE_SECONDS + 1)

        after = await registry.operation(operation.operation_id)
        assert [c.effect for c in reached] == [
            CancelEffect.SETTLED if lapsed_first else CancelEffect.STOP_REQUESTED
        ]
        assert (after.state, after.result.status) == (
            OperationState.SETTLED,
            OperationStatus.INTERRUPTED,
        )
        assert await registry.claim(second.session_id) is None

    async def test_a_cancelled_owner_is_asked_nothing_new_and_a_runs_cancel_isnt_final(
        self, registry
    ):
        """Bug caught: a delivery that reads its cancelled play as interrupted and asks for the
        next criterion's, which then runs for a cycle that has ended. And the opposite: a run's
        cancel that shuts its cycle to the plays of the run that follows."""
        await registry.register(registration())
        await registry.cancel_owned(
            ORIGIN_CYCLE, "cyc_run", because="run run_1 of cycle cyc_run was cancelled", final=False
        )
        await cycle_cancel(registry, "cyc_9")
        await registry.cancel_owned(
            ORIGIN_CAMPAIGN, "cmp_3", because="Campaign cmp_3 was aborted", final=True
        )

        async def ask(origin):
            return await registry.enqueue(request(), origin, max_attempts=1, only_with_worker=True)

        after_run = await ask({"cycle_id": "cyc_run"})
        after_cycle = await ask({"cycle_id": "cyc_9"})
        after_abort = await ask({"cycle_id": "cyc_new", "campaign_id": "cmp_3"})

        at = "2026-11-10T15:00:00+00:00"
        assert isinstance(after_run, Enqueued)
        assert after_cycle == OwnerCancelled(
            f"cycle cyc_9 was cancelled at {at}, so nothing is run for it"
        )
        assert after_abort == OwnerCancelled(
            f"Campaign cmp_3 was aborted at {at}, so nothing is run for it"
        )

    async def test_a_campaigns_abort_reaches_a_play_whose_cycle_had_ended(self, registry):
        """Bug caught: an abort that cancels only the cycles still running, so a play asked for
        by a cycle that has ended runs on with nobody waiting."""
        await registry.register(registration())
        play = await owned(registry, "cyc_ended", "cmp_3")
        other = await owned(registry, "cyc_x", "cmp_4")

        reached = await registry.cancel_owned(
            ORIGIN_CAMPAIGN, "cmp_3", because="Campaign cmp_3 was aborted", final=True
        )

        assert [c.operation_id for c in reached] == [play.operation_id]
        assert (await registry.operation(other.operation_id)).state is OperationState.QUEUED

    async def test_an_owners_cancel_asked_again_changes_nothing(self, registry, clock):
        """A repeated abort. Bug caught: the second cancel settling what the first only marked,
        or moving the time the owner was cancelled at."""
        session = await registry.register(registration())
        held = await owned(registry, "cyc_9")
        await registry.claim(session.session_id)
        clock.advance(1)
        waiting = await owned(registry, "cyc_9")
        first = await cycle_cancel(registry, "cyc_9")
        settled_once = await registry.operation(waiting.operation_id)
        clock.advance(5)

        second = await cycle_cancel(registry, "cyc_9")

        marked = await registry.operation(held.operation_id)
        assert [c.effect for c in first] == [CancelEffect.STOP_REQUESTED, CancelEffect.SETTLED]
        assert [(c.operation_id, c.effect) for c in second] == [
            (held.operation_id, CancelEffect.STOP_REQUESTED)
        ]
        assert (marked.state, marked.cancel_requested) == (OperationState.CLAIMED, True)
        assert await registry.operation(waiting.operation_id) == settled_once
        refused = await registry.enqueue(
            request(), {"cycle_id": "cyc_9"}, max_attempts=1, only_with_worker=False
        )
        assert "was cancelled at 2026-11-10T15:00:01+00:00" in refused.reason

    @pytest.mark.parametrize("ends", ["result", "late result", "cancel", "lease"])
    async def test_a_held_out_plays_scenario_leaves_the_registry_however_it_ends(
        self, registry, clock, ends
    ):
        """SIP-0113 §10aj (#3535). Bug caught: the scenario left at rest in the queue, in reach of
        whoever reads its table or a backup of it, on one of the ways a play ends; or withheld
        while a worker still has to be given it, so a second attempt plays nothing. Postgres keeps
        a saved operation's request as it was queued, so a redaction that only saves the operation
        changes nothing there."""
        session = await registry.register(registration())
        asked = request()
        queued = await registry.enqueue(
            asked,
            OperationOwner.evaluation("evl_1").as_origin(),
            max_attempts=2,
            only_with_worker=False,
        )
        operation_id = queued.operation.operation_id
        if ends == "cancel":
            await registry.cancel(operation_id)
        else:
            claim = await registry.claim(session.session_id)
            assert claim.request == asked
        if ends == "result":
            await registry.submit_result(claim.fence, passing())
        elif ends == "late result":
            await registry.cancel(operation_id)
            await registry.submit_result(claim.fence, passing())
        elif ends == "lease":
            clock.advance(leasing.LEASE_SECONDS + 1)
            assert (await registry.operation(operation_id)).request == asked  # it may run again
            session = await registry.register(registration())
            assert (await registry.claim(session.session_id)).request == asked
            clock.advance(leasing.LEASE_SECONDS + 1)

        stored = await registry.operation(operation_id)
        assert stored.state is OperationState.SETTLED
        assert stored.request == leasing.scenario_withheld(asked)
        scenario = stored.request.scenario
        assert (scenario.document, scenario.assertions) == (asked.scenario.digest, ())
        assert (scenario.scenario_id, scenario.digest) == (
            asked.scenario.scenario_id,
            asked.scenario.digest,
        )
        again = await registry.enqueue(
            asked, {"evaluation_id": "evl_1"}, max_attempts=2, only_with_worker=False
        )
        assert (again.repeated, again.operation) == (True, stored)
        with pytest.raises(SendConflict):
            await registry.enqueue(
                replace(asked, source_revision="rev_2"),
                {"evaluation_id": "evl_1"},
                max_attempts=2,
                only_with_worker=False,
            )

    @pytest.mark.parametrize("late", [False, True], ids=["its result", "a late result"])
    async def test_an_evaluations_results_are_withheld_when_it_asks_and_nobody_elses(
        self, registry, clock, late
    ):
        """Bug caught: a play's expected and observed values left in the queue after the evidence
        store holds them, a late result's too; another owner's evidence emptied with them; or
        whether it ran, which the record is told by, lost."""
        session = await registry.register(registration())
        told = replace(passing(), reason="", evidence=(EvidenceItem("play.log", "a value"),))
        for origin in ({"evaluation_id": "evl_1"}, {"cycle_id": "cyc_1"}):
            await registry.enqueue(request(), origin, max_attempts=1, only_with_worker=False)
            clock.advance(1)  # claimed in the order they were asked for
        held = await registry.claim(session.session_id)
        if late:
            await registry.cancel(held.fence.operation_id)
        await registry.submit_result(held.fence, told)
        other = await registry.claim(session.session_id)
        await registry.submit_result(other.fence, told)
        waiting = await registry.enqueue(
            request(), {"evaluation_id": "evl_1"}, max_attempts=1, only_with_worker=False
        )
        before = await registry.operation(held.fence.operation_id)

        reached = await registry.withhold_results("evl_1")
        again = await registry.withhold_results("evl_1")

        stored = await registry.operation(held.fence.operation_id)
        assert (reached, again) == (1, 0)
        for kept, was in ((stored.result, before.result), (stored.late_result, before.late_result)):
            if was is not None:
                assert kept == leasing.result_withheld(was)
                assert (kept.records, kept.evidence, kept.script_errors) == ((), (), ())
                assert (kept.status, kept.ran_with) == (was.status, was.ran_with)
        assert (stored.late_result is not None) == late
        assert (await registry.operation(other.fence.operation_id)).result == as_served(told)
        assert (
            await registry.operation(waiting.operation.operation_id)
        ).state is OperationState.QUEUED

    async def test_an_answer_that_comes_after_its_evaluation_ended_is_stored_withheld(
        self, registry
    ):
        """Bug caught: a play its requester had stopped waiting for, answered once nobody was left
        to record it, so what it found rests in the queue and in every backup."""
        queued = await registry.enqueue(
            request(), {"evaluation_id": "evl_1"}, max_attempts=1, only_with_worker=False
        )
        session = await registry.register(registration("macbook", PLAY))
        claim = await registry.claim(session.session_id)
        await registry.cancel_owned(
            ORIGIN_EVALUATION, "evl_1", because="its evaluation ended", final=True
        )

        await registry.submit_result(claim.fence, passing())

        kept = await registry.operation(queued.operation.operation_id)
        assert kept.late_result == leasing.result_withheld(as_served(passing()))
        assert kept.result == leasing.result_withheld(kept.result)
        assert kept.request == leasing.scenario_withheld(claim.request)

    async def test_one_settled_play_is_withheld_by_its_id_whoever_owns_it(self, registry):
        """Bug caught: a held-out play stored under a cycle's kind of owner left whole, or still
        named after what it checks (#3662); its neighbour emptied with it; or one a worker still runs
        losing what it is to play."""
        settled = []
        for task in ("task-a", "task-b"):
            queued = await registry.enqueue(
                request(task_id=task),
                {"cycle_id": "set-1", "requester": "a_script"},
                max_attempts=1,
                only_with_worker=False,
            )
            settled.append(queued.operation.operation_id)
        session = await registry.register(registration("macbook", PLAY))
        first = await registry.claim(session.session_id)
        with pytest.raises(ValueError, match="not settled"):
            await registry.withhold_operation(first.fence.operation_id)
        await registry.submit_result(first.fence, passing())
        second = await registry.claim(session.session_id)
        await registry.submit_result(second.fence, passing())
        before = await registry.operation(second.fence.operation_id)

        changed = [await registry.withhold_operation(first.fence.operation_id) for _ in range(2)]

        kept = await registry.operation(first.fence.operation_id)
        assert changed == [True, False]
        held = first.request.scenario
        assert vars(kept.request.scenario) == {
            "scenario_id": held.digest,
            "digest": held.digest,
            "assertions": (),
            "named_assertion": held.digest,
            "document": held.digest,
        }
        name = f"withheld-{first.fence.operation_id}"
        assert kept.request == replace(
            first.request, scenario=kept.request.scenario, task_id=name, dispatch_id=name
        )
        assert kept.result == replace(
            leasing.result_withheld(as_served(passing())), dispatch_id=name
        )
        assert kept.origin == {"cycle_id": name, "requester": "a_script"}
        assert await registry.operation(second.fence.operation_id) == before
        with pytest.raises(UnknownOperation):
            await registry.withhold_operation("rop-none")

    async def test_an_evaluations_play_withheld_by_its_id_keeps_its_owner_and_names(self, registry):
        """Bug caught: a play renamed under its evaluation, which then finds it by neither."""
        queued = await registry.enqueue(
            request(), {"evaluation_id": "evl_1"}, max_attempts=1, only_with_worker=False
        )
        session = await registry.register(registration("macbook", PLAY))
        claim = await registry.claim(session.session_id)
        await registry.submit_result(claim.fence, passing())

        await registry.withhold_operation(queued.operation.operation_id)

        kept = await registry.operation(queued.operation.operation_id)
        assert kept.origin == {"evaluation_id": "evl_1"}
        assert (kept.request.task_id, kept.request.dispatch_id) == (
            claim.request.task_id,
            claim.request.dispatch_id,
        )

    async def test_an_evaluations_end_stops_its_plays_and_its_owner_is_it_alone(self, registry):
        """Bug caught: a play left running for an evaluation that ended; or an owner that names a
        cycle too, whose cancel would stop a reviewer's play and tell the squad one exists."""
        mine = await registry.enqueue(
            request(), {"evaluation_id": "evl_1"}, max_attempts=1, only_with_worker=False
        )
        await owned(registry, "cyc_1")

        [reached] = await registry.cancel_owned(
            ORIGIN_EVALUATION, "evl_1", because="evaluation evl_1 ended", final=True
        )
        refused = await registry.enqueue(
            request(), {"evaluation_id": "evl_1"}, max_attempts=1, only_with_worker=False
        )

        assert reached.operation_id == mine.operation.operation_id
        assert isinstance(refused, OwnerCancelled)
        for mixed in (
            {"evaluation_id": "evl_1", "cycle_id": "cyc_1"},
            {"evaluation_id": "evl_1", "campaign_id": "cmp_1"},
            {"evaluation_id": " "},
        ):
            with pytest.raises(ValueError, match="by its own id alone"):
                await registry.enqueue(request(), mixed, max_attempts=1, only_with_worker=False)

    async def test_an_operation_nobody_owns_is_the_callers_defect(self, registry):
        """Bug caught: an operation queued with no owner, which no cancel can ever reach."""
        with pytest.raises(ValueError, match="names no cycle_id"):
            await registry.enqueue(
                request(), {"agent_id": "eve"}, max_attempts=1, only_with_worker=False
            )
        with pytest.raises(ValueError, match="named by one of cycle_id, campaign_id"):
            await registry.cancel_owned("task_id", "task_1", because="anything", final=True)

    async def test_what_a_worker_registers_and_reports_is_kept_as_it_said_it(self, registry, clock):
        """R5.62, over each store's own rows. Bug caught: a column left out of the insert, the
        update or the read, so the window, the commit, a reason, a gap or a stop is lost between
        a heartbeat and the reading. The memory store keeps the session whole, so only the
        columns show it."""
        window = WorkerWindow(
            start="2026-12-24T09:00:00-05:00",
            end="2026-12-31T17:00:00-05:00",
            daily="09:00-17:00",
            idle_threshold_s="300",
            applied=WINDOW_APPLIED,
        )
        commit = "0123456789abcdef0123456789abcdef01234567"
        gap = ConnectionGap(
            first_failure_at=T0 - timedelta(seconds=90),
            last_failure_at=T0 - timedelta(seconds=30),
            failures=4,
            last_error=UnreachableKind.RUNTIME_SERVER_ERROR,
        )
        session = await registry.register(replace(registration(), window=window, revision=commit))

        clock.advance(15)
        refused = RefusedRevision("b" * 40, "failed_to_start", "exited", T0 - timedelta(minutes=2))
        await registry.report(
            session.session_id,
            WorkerReport("degraded", StatusReason.TOOL_NOT_RESET, gap, refused_revision=refused),
            None,
        )
        [(said, _)] = await registry.sessions()
        clock.advance(15)
        await registry.report(session.session_id, WorkerReport("online"), None)
        [(cleared, _)] = await registry.sessions()
        clock.advance(15)
        await registry.report(
            session.session_id, WorkerReport("offline", stopping=StopReason.SIGNAL), None
        )
        [(stopped, _)] = await registry.sessions()

        assert (said.window, said.revision) == (window, commit)
        assert (said.runtime_status, said.status_reason) == (
            "degraded",
            StatusReason.TOOL_NOT_RESET,
        )
        assert (said.last_gap, said.last_gap_reported_at) == (gap, T0 + timedelta(seconds=15))
        assert (said.stopping, said.stopping_reported_at) == (None, None)
        # A reason is its own heartbeat's. The last gap stays until the next one.
        assert (cleared.runtime_status, cleared.status_reason) == ("online", None)
        assert (cleared.last_gap, cleared.last_gap_reported_at) == (
            gap,
            T0 + timedelta(seconds=15),
        )
        assert (stopped.stopping, stopped.stopping_reported_at) == (
            StopReason.SIGNAL,
            T0 + timedelta(seconds=45),
        )
        # R5.64: so does the revision its launcher last refused, with when it was heard.
        for later in (said, cleared, stopped):
            assert (later.refused_revision, later.refused_revision_reported_at) == (
                refused,
                T0 + timedelta(seconds=15),
            )
        # What was registered is the session's for as long as it lives.
        assert (stopped.window, stopped.revision) == (window, commit)

    @pytest.mark.parametrize(
        "window",
        [None, WorkerWindow(None, None, None, None, "not_dedicated")],
        ids=["no-window-declared", "a-window-with-nothing-written"],
    )
    async def test_a_worker_that_states_no_window_or_commit_is_kept_as_stating_none(
        self, registry, window
    ):
        """Bug caught: nothing written read back as an empty window that applies, or a worker
        built before R5.62 refused by the store's own columns."""
        session = await registry.register(replace(registration(), window=window))

        await registry.report(session.session_id, WorkerReport("online"), None)

        [(kept, health)] = await registry.sessions()
        assert (kept.window, kept.revision, health) == (window, None, "online")
        assert (kept.status_reason, kept.last_gap, kept.stopping) == (None, None, None)

    async def test_work_asked_for_outside_a_workers_window_is_refused_as_that(
        self, registry, clock
    ):
        """R5.64, decision 9. Bug caught: a play refused because "the worker is offline", which
        sends an operator to look for a fault in a Mac whose owner has it back until evening."""
        session = await registry.register(registration())
        clock.advance(10)
        await registry.report(
            session.session_id, WorkerReport("offline", StatusReason.OUTSIDE_WINDOW), None
        )

        refused = await registry.enqueue(request(), ORIGIN, max_attempts=1, only_with_worker=True)

        assert refused == NoWorker(
            "macbook serves fixture-editor/play_scenario and is offline "
            "(last heard from at 2026-11-10T15:00:10+00:00; macbook reported outside_window)",
            unreachable=("macbook",),
        )

    async def test_a_worker_that_said_it_is_stopping_is_offline_at_once_and_named_as_stopped(
        self, registry, clock
    ):
        """R5.62. Bug caught: work queued for 45 seconds to a worker that said it was stopping,
        because the status beside the stop was still a healthy one; or a stop answered in the
        words of a lost connection, which sends an operator to the network."""
        session = await registry.register(registration())
        clock.advance(10)

        # The stop decides, whatever status it came with.
        await registry.report(
            session.session_id, WorkerReport("degraded", stopping=StopReason.DRAINED), None
        )
        refused = await registry.enqueue(request(), ORIGIN, max_attempts=1, only_with_worker=True)

        [(_, health)] = await registry.sessions()
        assert health == "offline"
        assert refused == NoWorker(
            "macbook serves fixture-editor/play_scenario and is offline "
            "(last heard from at 2026-11-10T15:00:10+00:00; macbook said it was stopping: "
            "drained)",
            unreachable=("macbook",),
        )
