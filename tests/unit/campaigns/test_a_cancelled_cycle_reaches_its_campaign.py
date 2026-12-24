"""A Campaign's cycle cancelled from outside the Campaign (#3568; SIP-0109 §24fg).

Entered at ``POST /api/v1/projects/{p}/cycles/{c}/cancel``, the route ``squadops cycles cancel``
calls, while a scripted squad's Campaign runs through a worker (``machinery``): the executor waits
at a gate or runs a task, the completion boundary hears the cycle's end, and the Campaign decides.

Before this, a cancel between two workloads reached nobody. The Campaign waited at its gate for
good, and a ruling given there afterwards was taken: an approval moved it to ``building`` with
nothing running, and a rejection launched the next cycle.
"""

from __future__ import annotations

import asyncio
import contextlib
import json

import httpx
import pytest
from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.campaigns import campaigns_router
from squadops.api.routes.cycles import runs_router
from squadops.api.routes.cycles.cycles import router as cycles_router
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.continuation import PendingAction
from squadops.campaigns.escalation import escalating_row, resumable_class
from squadops.campaigns.models import CampaignOutcome, CampaignState, ControlOperation
from squadops.campaigns.progress import EVIDENCE_ARTIFACT_TYPE, CannotLaunch
from squadops.cycles.cycle_end import CycleStopReason
from tests.unit.campaigns.builders import move
from tests.unit.campaigns.machinery import PROJECT, compose
from tests.unit.campaigns.test_machinery_campaign import (
    CID,
    INCREMENT_RULING,
    PLAN_REVIEW,
    _rule,
    _start,
)

pytestmark = [pytest.mark.domain_orchestration]

_OWNER = Identity(
    user_id="owner",
    display_name="owner",
    roles=(Role.ADMIN,),
    scopes=tuple(sorted(scopes_for_roles((Role.ADMIN,)))),
    identity_type=IdentityType.HUMAN,
)


class _Running:
    """The machinery's Campaign with the runtime's cycle and gate routes in front of it."""

    def __init__(self, world) -> None:
        self.world = world
        app = FastAPI()

        class AsTheOwner(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = _OWNER
                return await call_next(request)

        app.add_middleware(AsTheOwner)
        app.include_router(campaigns_router)
        app.include_router(cycles_router)
        app.include_router(runs_router)
        register_domain_error_handlers(app)
        app.state.authz_port = KeycloakAuthzAdapter()
        app.state.cycle_registry = world.registry
        app.state.campaign_registry = world.campaigns
        app.state.campaign_progress = world.progress
        app.state.project_registry = world.launch._creation.project_registry
        app.state.worker_registry = world.path.registry
        app.state.cycle_event_bus = world.executor._cycle_event_bus
        app.state.artifact_vault = world.vault
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://runtime"
        )

    async def cancel(self, cycle_id: str) -> httpx.Response:
        return await self.http.post(f"/api/v1/projects/{PROJECT}/cycles/{cycle_id}/cancel")

    async def abort(self) -> httpx.Response:
        return await self.http.post(
            f"/api/v1/campaigns/{CID}/abort", json={"reason": "stop", "idempotency_key": "abort-1"}
        )

    async def packages(self) -> list[dict]:
        """Each evidence package stored for the Campaign, the first written first."""
        refs = await self.world.vault.list_artifacts(
            project_id=PROJECT, artifact_type=EVIDENCE_ARTIFACT_TYPE
        )
        stored = sorted(
            (r for r in refs if r.metadata["part"] == "package"), key=lambda r: r.created_at
        )
        return [json.loads((await self.world.vault.retrieve(r.artifact_id))[1]) for r in stored]

    async def rule(self, run, gate: str, **body) -> httpx.Response:
        return await self.http.post(
            f"/api/v1/projects/{PROJECT}/cycles/{run.cycle_id}/runs/{run.run_id}/gates/{gate}",
            json={"decision": "approved", "notes": "it stays inside the footprint", **body},
        )

    async def approve_the_proposal(self, run) -> httpx.Response:
        proposal = (await self.campaign()).proposal
        binding = {
            name: getattr(proposal.binding, name)
            for name in ("proposal_id", "version", "content_hash", "baseline_tree")
        }
        return await self.rule(
            run, INCREMENT_RULING, binding=binding, idempotency_key=f"rule-{run.run_id}"
        )

    async def campaign(self):
        return await self.world.campaigns.get_campaign(CID)

    async def waiting_at(self, gate: str):
        """The completed run the cycle's executor waits on, at ``gate``."""
        workload = {INCREMENT_RULING: "proposal", PLAN_REVIEW: "framing"}[gate]

        async def found():
            if gate == INCREMENT_RULING:
                if (await self.campaign()).state is not CampaignState.AWAITING_RULING:
                    return None
            for cycle in await self.world.registry.list_cycles(PROJECT):
                for run in await self.world.registry.list_runs(cycle.cycle_id):
                    undecided = not any(d.gate_name == gate for d in run.gate_decisions)
                    if (run.workload_type, run.status, undecided) == (workload, "completed", True):
                        return run
            return None

        return await _until(found, f"no run reached {gate}")

    async def settled(self, state: CampaignState):
        """The Campaign in ``state``, with no cycle's execution left running."""

        async def found():
            current = await self.campaign()
            return current if current.state is state and not self.world.launch._running else None

        return await _until(found, f"the Campaign didn't settle {state}")

    async def decision_on(self, cycle_id: str) -> dict | None:
        """The §10 decision taken on the cycle's end, if one was."""
        rows = [
            e.binding
            for e in await self.world.campaigns.control_log(CID)
            if e.operation is ControlOperation.DECIDE
            and e.target == cycle_id
            and "row" in e.binding
        ]
        assert len(rows) < 2, "decided twice"
        return rows[0] if rows else None

    async def launched(self) -> list[str | None]:
        return [i.cycle_id for i in await self.world.campaigns.launch_intents(CID)]


async def _until(found, what: str, *, seconds: float = 90):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    while loop.time() < deadline:
        got = await found()
        if got is not None:
            return got
        await asyncio.sleep(0.05)
    raise AssertionError(what)


@pytest.fixture
async def running(tmp_path, monkeypatch):
    world = await compose(tmp_path, monkeypatch, campaign=True)

    # The plan gate waits for a person: its design asks a question.
    async def asks(run, cycle):
        return ("which door?",)

    monkeypatch.setattr(world.executor, "_design_questions_for_gate", asks)
    deploy = _Running(world)
    async with world.worker():
        yield deploy
        for task in list(world.launch._running):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    await deploy.http.aclose()
    await world.broker.drained()


@pytest.mark.parametrize("gate", [INCREMENT_RULING, PLAN_REVIEW])
async def test_a_cycle_cancelled_at_a_gate_escalates_its_campaign_and_takes_no_ruling(
    running, gate
):
    """Bugs caught: the Campaign left waiting at a gate nothing follows; the executor's wait there
    never ending; the cycle read as its last run's assessment, so a plan's vacuous ``accepted``
    is built on; and a ruling taken after the cancel."""
    await _start(running.world)
    run = await running.waiting_at(INCREMENT_RULING)
    if gate == PLAN_REVIEW:
        assert (await running.approve_the_proposal(run)).status_code == 200
        run = await running.waiting_at(PLAN_REVIEW)

    assert (await running.cancel(run.cycle_id)).status_code == 200
    await running.settled(CampaignState.ESCALATED)
    if gate == PLAN_REVIEW:
        ruled = await running.rule(run, PLAN_REVIEW)
    else:
        ruled = await running.approve_the_proposal(run)

    decision = await running.decision_on(run.cycle_id)
    assert {k: decision[k] for k in ("row", "action", "ending", "verdict", "ending_detail")} == {
        "row": 21,
        "action": "escalate",
        "ending": "cycle_cancelled",
        "verdict": None,
        "ending_detail": f"cancelled by human:owner after run {run.run_id} ended completed",
    }
    end = await running.world.registry.get_cycle_end(run.cycle_id)
    assert end.stopped_because is CycleStopReason.CYCLE_CANCELLED
    read = (await running.http.get(f"/api/v1/projects/{PROJECT}/cycles/{run.cycle_id}")).json()
    assert (read["status"], read["cancelled_by"]) == ("cancelled", "human:owner")
    # Its failures are read and there were none, which isn't the same as never having looked.
    assert await running.world.registry.get_failure_records(run.cycle_id) == ()
    assert await running.launched() == [run.cycle_id]
    assert ruled.status_code == 409
    stored = await running.world.registry.get_run(run.run_id)
    assert gate not in [d.gate_name for d in stored.gate_decisions]
    assert (await running.campaign()).state is CampaignState.ESCALATED


async def test_a_cycle_cancelled_during_a_run_escalates_as_cancelled(running):
    """The cancel lands as the build's first task answers. Bug caught: the cancelled cycle read as
    one that reached no verdict (row 14), which a delegated supervisor may retry: a person's
    cancel undone by a program."""
    await _start(running.world)
    proposed = await running.waiting_at(INCREMENT_RULING)
    await running.approve_the_proposal(proposed)
    framed = await running.waiting_at(PLAN_REVIEW)
    cancelled = []

    async def cancel_once(reply):
        if not cancelled:
            cancelled.append((await running.cancel(framed.cycle_id)).status_code)

    running.world.broker.on_reply = cancel_once
    assert (await running.rule(framed, PLAN_REVIEW)).status_code == 200
    await running.settled(CampaignState.ESCALATED)

    decision = await running.decision_on(framed.cycle_id)
    end = await running.world.registry.get_cycle_end(framed.cycle_id)
    assert cancelled == [200]
    assert (decision["row"], decision["ending"]) == (21, "cycle_cancelled")
    assert decision["ending_detail"] == f"cancelled by human:owner during run {end.last_run_id}"
    assert (end.stopped_because, end.detail) == (
        CycleStopReason.RUN_CANCELLED,
        decision["ending_detail"],
    )
    assert await running.launched() == [framed.cycle_id]


async def test_a_repair_cancelled_while_it_runs_launches_nothing(running):
    """A repair is a cycle of one workload, whose end was told apart from a sequence's. Bugs caught: its
    cancel heard as a repair that failed, so the Campaign launched the next one on nobody's word; and,
    with none left, a class of escalation whose retry may be delegated to a supervisor."""
    world, ruled, cancelled = running.world, set(), {}

    async def cancel_the_repair(reply):
        for cycle in await world.registry.list_cycles(PROJECT):
            if cycle.kind == "repair" and cycle.cycle_id not in cancelled:
                cancelled[cycle.cycle_id] = 0
                cancelled[cycle.cycle_id] = (await running.cancel(cycle.cycle_id)).status_code

    async def stopped():
        await _rule(world, ruled)
        current = await running.campaign()
        ended = current.state in (CampaignState.ESCALATED, CampaignState.COMPLETED)
        return current if ended and not world.launch._running else None

    world.broker.on_reply = cancel_the_repair
    await _start(world, max_repair_cycles_per_increment=2)
    escalated = await _until(stopped, "the Campaign didn't stop")

    [(repair, answer)] = cancelled.items()
    decision = await running.decision_on(repair)
    end = await world.registry.get_cycle_end(repair)
    assert answer == 200
    assert (decision["row"], decision["ending"]) == (21, "cycle_cancelled")
    assert (end.stopped_because, end.detail) == (
        CycleStopReason.RUN_CANCELLED,
        f"cancelled by human:owner during run {end.last_run_id}",
    )
    assert decision["ending_detail"] == end.detail
    assert (await running.launched())[-1] == repair
    row = escalating_row(escalated, await world.campaigns.control_log(CID))
    assert resumable_class(row) is None


async def test_the_owners_word_after_a_cancel_proposes_again(running):
    """The escalation asks for an action, and one that can be taken has to exist. A retry of a
    proposal nobody approved has nothing to run, and says so."""
    await _start(running.world)
    run = await running.waiting_at(INCREMENT_RULING)
    await running.cancel(run.cycle_id)
    escalated = await running.settled(CampaignState.ESCALATED)

    async def word(action):
        return await running.world.progress.owner_action(
            escalated, action, held=False, actor="owner", actor_role="admin", reason="go on",
            idempotency_key=f"resume-{action}",
        )  # fmt: skip

    with pytest.raises(CannotLaunch, match="no approving ruling is on record"):
        await word(PendingAction.RETRY)
    await running.world.campaigns.transition(CID, await word(PendingAction.PROPOSE))
    await running.world.launch.drain()
    again = await running.waiting_at(INCREMENT_RULING)

    assert again.cycle_id != run.cycle_id
    assert await running.launched() == [run.cycle_id, again.cycle_id]


async def test_an_aborted_campaigns_wait_ends_and_nothing_is_decided(running):
    """An abort ends the Campaign and then cancels its cycle by this path. Bugs caught: the
    executor's wait at the gate outliving the Campaign, or the cancel heard as an ending and
    decided over the abort."""
    await _start(running.world)
    run = await running.waiting_at(INCREMENT_RULING)
    await running.world.campaigns.transition(
        CID,
        move(
            CampaignState.COMPLETED,
            "abort",
            operation=ControlOperation.ABORT,
            outcome=CampaignOutcome.ABORTED,
        ),
    )

    await running.cancel(run.cycle_id)
    ended = await running.settled(CampaignState.COMPLETED)

    assert ended.outcome is CampaignOutcome.ABORTED
    assert await running.decision_on(run.cycle_id) is None


async def test_an_aborted_campaigns_package_holds_what_its_cycle_recorded_as_it_stopped(running):
    """#3747 (§24fk), entered at ``POST /campaigns/{id}/abort`` as the build's first task answers.
    The abort writes the Campaign's package before the cycle it cancels has stopped. Bug caught:
    that package left as the Campaign's last, without the build's verdict, tokens or calls."""
    await _start(running.world)
    await running.approve_the_proposal(await running.waiting_at(INCREMENT_RULING))
    framed = await running.waiting_at(PLAN_REVIEW)
    aborted = []

    async def abort_once(reply):
        if not aborted:
            aborted.append(await running.abort())

    running.world.broker.on_reply = abort_once
    assert (await running.rule(framed, PLAN_REVIEW)).status_code == 200
    ended = await running.settled(CampaignState.COMPLETED)

    [answer] = aborted
    assert (answer.status_code, ended.outcome) == (200, CampaignOutcome.ABORTED)
    assert answer.json()["cancelled_cycles"] == [framed.cycle_id]
    cycle = f"/api/v1/projects/{PROJECT}/cycles/{framed.cycle_id}"
    now = (await running.http.get(f"{cycle}/assessment")).json()
    at_the_abort, last = [doc["cycles"][0]["assessment"] for doc in await running.packages()]
    assert at_the_abort["evidence_identity"] != now["evidence_identity"]
    assert last["evidence_identity"] == now["evidence_identity"]
    read = (await running.http.get(f"/api/v1/campaigns/{CID}/package")).json()
    assert read["identity"] == (await running.packages())[-1]["identity"]
    assert await running.decision_on(framed.cycle_id) is None
