"""A reviewer's held-out plays (SIP-0113 §10ak; #3535), entered at ``/api/v1/scenario-evaluations``
and read at the worker's claim: the routes, the service, the runtime's own remote-execution port and
the real registry, over the packaged Studio skillset's operation and vocabulary.

Every scenario here is invented for this file.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field, replace
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from adapters.remote_execution.registry_remote_execution import RegistryRemoteExecution
from adapters.scenarios.memory_scenario_store import MemoryScenarioStore
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.scenario_play_evaluations import router as evaluations_router
from squadops.api.routes.scenario_play_sets import router as play_sets_router
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.evaluator_trees import FileTree
from squadops.campaigns.models import (
    CampaignNotFoundError,
    CampaignOutcome,
    CampaignState,
    ControlOperation,
    ControlOutcome,
)
from squadops.capabilities.skillsets import packaged_skillsets
from squadops.projects.models import CheckoutTree, SourceUnavailable
from squadops.remote_execution.models import (
    RAN_WITH_ASSERTIONS_RECORDED,
    AssertionOutcome,
    AssertionRecord,
    EvidenceItem,
    OperationStatus,
    RemoteOperationResult,
)
from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.scenario import staged_revision
from squadops.remote_execution.workers import PLACE_FACT, ServedOperation
from squadops.scenarios.held_out_evaluations import HeldOutEvaluations
from tests.unit.campaigns.builders import campaign
from tests.unit.remote_execution.registry_contract import T0, Clock, registration
from tests.unit.remote_execution.worker_harness import sleeping_on

pytestmark = pytest.mark.auth

EVALUATIONS, SETS = "/api/v1/scenario-evaluations", "/api/v1/scenario-play-sets"
PROJECT, CAMPAIGN, INCREMENT = "prj-one", "cmp_exercise0001", "prop_first"
ACCEPTED, EARLIER, ELSEWHERE = "a" * 40, "b" * 40, "c" * 40
PLACE = "d" * 64
#: Held in one scenario and in what a play of it observes, and nowhere else.
SECRET = "Zanzibar lanterns"
FILES = {
    "src/shared/Lamp.luau": b"return {}\n",
    "tests/lamp.spec.luau": b"-- the product's own test\n",
    "assets/lamp.png": b"\x89PNG\xff",
}


def scenario(scenario_id: str, text: str = SECRET, assertions: int = 1) -> dict[str, Any]:
    clock = {
        "kind": "property",
        "path": "Workspace.Lamp",
        "name": "Brightness",
        "context": "server",
    }
    return {
        "schema": "squadops.scenario/1",
        "scenario_id": scenario_id,
        "reader": "roblox-studio/1",
        "setup": [],
        "steps": [{"action": "hold_key", "key": "W", "seconds": 3}],
        "assertions": [
            {"id": f"{text} {n}", "observe": clock, "expect": {"op": "equals", "value": n}}
            for n in range(1, assertions + 1)
        ],
        "named_assertion": f"{text} 1",
    }


ONE, TWO = scenario("s-1"), scenario("s-2")


class _Campaigns:
    def __init__(self) -> None:
        self.held = campaign(CAMPAIGN, project_id=PROJECT)
        self.accepted = {INCREMENT: ACCEPTED}
        self.identity = FileTree.of(FILES).identity

    async def get_campaign(self, campaign_id):
        if campaign_id != CAMPAIGN:
            raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
        return self.held

    async def control_log(self, campaign_id):
        def row(operation, outcome, **binding):
            return SimpleNamespace(
                operation=operation, outcome=outcome, binding=binding, actor="supervisor"
            )

        promote, applied = ControlOperation.PROMOTE, ControlOutcome.APPLIED
        return [
            row(promote, applied, calibration_record_id="cal", commit=EARLIER, identity="x"),
            row(promote, ControlOutcome.REFUSED, cycle_id="cyc_refused", commit=ELSEWHERE),
            *(
                row(promote, applied, cycle_id=f"cyc_{i}", commit=c, identity=self.identity)
                for i, c in self.accepted.items()
            ),
        ]

    async def launch_intents(self, campaign_id):
        return []

    def end(self) -> None:
        self.held = replace(
            self.held, state=CampaignState.COMPLETED, outcome=CampaignOutcome.SUCCESS
        )


class _Cycles:
    async def get_cycle(self, cycle_id):
        context = SimpleNamespace(development_configuration_revision=3, pinned_commit=EARLIER)
        return SimpleNamespace(increment_id=cycle_id[4:], source_context=context)


class _Projects:
    place = PLACE

    async def get_project(self, project_id):
        return SimpleNamespace(source=SimpleNamespace(repo_uri="file:///x", base_ref="main"))

    async def get_development_configuration(self, project_id, revision=None):
        return SimpleNamespace(pinned_place=self.place)

    async def get_derived_profile(self, project_id, *, at=None):
        return SimpleNamespace(test_files=("tests/**",), test_support_files=())


class _Repository:
    unreachable = False

    def __init__(self) -> None:
        self.held = {ACCEPTED, EARLIER}

    async def tree_at(self, project_id, commit):
        if commit not in self.held:
            raise SourceUnavailable(f"no commit {commit}", reason="read")
        return CheckoutTree(commit, dict(FILES), frozenset(), frozenset(), frozenset())

    async def sync(self, project_id, locator, ref):
        if self.unreachable:
            raise SourceUnavailable("the remote didn't answer", reason="unreachable")


@dataclass
class _Answer:
    """What the worker returns for a play: each assertion's outcome, or how it ended."""

    status: OperationStatus = OperationStatus.COMPLETED
    outcome: AssertionOutcome = AssertionOutcome.PASSED
    recorded: int | None = None
    leave_out: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def to(self, request) -> RemoteOperationResult:
        ids = request.scenario.assertions
        completed = self.status is OperationStatus.COMPLETED
        counted = (
            {} if self.recorded is None else {RAN_WITH_ASSERTIONS_RECORDED: str(self.recorded)}
        )
        return RemoteOperationResult(
            status=self.status,
            reason="" if completed else f"stopped while waiting for {SECRET}",
            records=tuple(
                AssertionRecord(i, self.outcome, f"saw {SECRET}", f"wanted {SECRET}", "server")
                for i in ids[: len(ids) - self.leave_out]
            )
            if completed
            else (),
            evidence=(EvidenceItem("console", SECRET),) if completed else (),
            provider_version="roblox-studio@1",
            ran_with={"place_baseline": PLACE[:16], **counted},
            dispatch_id=request.dispatch_id,
            **self.extra,
        )


class World:
    def __init__(self) -> None:
        self.clock = Clock()
        self.store, self.campaigns = MemoryScenarioStore(), _Campaigns()
        self.projects, self.repository = _Projects(), _Repository()
        self.registry = WorkerRegistry(MemoryWorkerRegistryStore(), clock=self.clock)
        self.identity: Identity | None = None
        self.audit: list[Any] = []
        self.claims: list[Any] = []
        world, app = self, FastAPI()

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(play_sets_router)
        app.include_router(evaluations_router)
        register_domain_error_handlers(app)
        app.state.scenario_store = self.store
        app.state.authz_port = KeycloakAuthzAdapter()
        app.state.audit_port = SimpleNamespace(record=self.audit.append)
        app.state.campaign_registry, app.state.project_registry = self.campaigns, self.projects
        app.state.cycle_registry = _Cycles()
        self.app = app
        self.restart()

    def restart(self) -> HeldOutEvaluations:
        """A new process of the runtime's. The one before it stops where it slept: it runs nothing
        more, and hands nothing over."""
        self.process = process = object()
        passing = sleeping_on(self.clock)

        async def sleep(seconds: float) -> None:
            await passing(seconds)
            if self.process is not process:
                await asyncio.Event().wait()

        self.service = HeldOutEvaluations(
            store=self.store,
            port=RegistryRemoteExecution(
                self.registry,
                origin={"requester": "runtime-api"},
                wait=timedelta(seconds=300),
                max_attempts=1,
                clock=lambda: (self.clock.now - T0).total_seconds(),
                sleep=sleep,
            ),
            registry=self.registry,
            projects=self.projects,
            repository=self.repository,
            campaigns=self.campaigns,
            cycles=_Cycles(),
            catalog=packaged_skillsets(),
            clock=self.clock,
        )
        self.app.state.held_out_evaluations = self.service
        return self.service

    async def call(
        self, method: str, path: str, *roles: str, body: Any = None, user: str = ""
    ) -> httpx.Response:
        """As ``user``, or as an account named for its first role."""
        roles = roles or (Role.OUTCOME_REVIEWER,)
        scopes, user = tuple(sorted(scopes_for_roles(roles))), user or roles[0]
        self.identity = Identity(user, user, roles, scopes, IdentityType.SERVICE)
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://runtime") as client:
            return await client.request(method, path, json=body)

    async def registered(self, *documents: dict) -> str:
        from squadops.scenarios.play_sets import play_set_of

        held = play_set_of(PROJECT, documents)
        body = {"project_id": PROJECT, "scenarios": dict(held.scenarios)}
        assert (await self.call("POST", SETS, body=body)).status_code == 201
        return held.digest

    async def approved(self, *documents: dict) -> str:
        digest = await self.registered(*documents)
        body = {"campaign_id": CAMPAIGN, "exercise": "the exercise"}
        answer = await self.call("POST", f"{SETS}/{digest}/approvals", Role.ADMIN, body=body)
        assert answer.status_code == 201, answer.text
        return digest

    async def ask(self, digest: str, *documents: dict, by: str = Role.OUTCOME_REVIEWER, **named):
        body = {"project_id": PROJECT, "set_digest": digest, "scenarios": list(documents)}
        return await self.call("POST", EVALUATIONS, by, body=body | named)

    async def serve(self) -> str:
        """A worker that holds the place and is heard from. Returns its session."""
        serving = replace(
            registration("mac", ServedOperation("roblox-studio", "play_scenario")),
            tool_versions={PLACE_FACT: PLACE},
        )
        return (await self.registry.register(serving)).session_id

    async def played(self, answer: httpx.Response, *answers: _Answer) -> dict[str, Any]:
        """The evaluation once a worker has answered each play in turn, as the owner reads it."""
        assert answer.status_code == 201, answer.text
        evaluation_id = answer.json()["evaluation_id"]
        session = await self.serve()
        for each in answers:
            claim = None
            while claim is None:
                await asyncio.sleep(0)
                claim = await self.registry.claim(session)
            self.claims.append(claim)
            await self.registry.submit_result(claim.fence, each.to(claim.request))
        await self.service.wait(evaluation_id)
        return (await self.call("GET", f"{EVALUATIONS}/{evaluation_id}", Role.ADMIN)).json()

    async def accepted_and_played(self, digest: str, *documents: dict, answers) -> dict[str, Any]:
        await self.serve()
        asked = await self.ask(digest, *documents, campaign_id=CAMPAIGN, increment_id=INCREMENT)
        return await self.played(asked, *answers)


@pytest.fixture
def world() -> World:
    return World()


def _code(answer: httpx.Response) -> tuple[int, str]:
    return answer.status_code, answer.json()["detail"]["error"]["code"]


def _outcomes(evaluation: dict[str, Any]) -> dict[str, Any]:
    return {s["scenario_id"]: s["outcome"] or s["not_run"] for s in evaluation["scenarios"]}


async def test_an_accepted_increments_play_reaches_the_worker_as_its_campaigns_own_would(world):
    """The wiring, from the route to the worker's claim. Bugs caught: the caller's commit played in
    place of the promoted one, the product's tests staged into the place, the place left unpinned,
    or the play owned by a cycle no evaluation's end reaches."""
    digest = await world.approved(ONE)

    ended = await world.accepted_and_played(digest, ONE, answers=[_Answer()])

    [claim] = world.claims
    staged = {"src/shared/Lamp.luau": "return {}\n"}
    assert dict(claim.request.source_files) == staged
    assert claim.request.source_revision == staged_revision(staged)
    assert (claim.request.provider, claim.request.operation) == ("roblox-studio", "play_scenario")
    assert (claim.request.place, claim.request.mode) == (PLACE, "play")
    assert json.loads(claim.request.scenario.document) == ONE
    operation = await world.registry.operation(claim.fence.operation_id)
    assert operation.origin["evaluation_id"] == ended["evaluation_id"]
    assert (ended["commit"], ended["counts"], ended["state"]) == (ACCEPTED, True, "ended")
    assert ended["tree_identity"] == world.campaigns.identity
    assert _outcomes(ended) == {"s-1": "passed"}


async def test_what_was_held_out_rests_in_the_evidence_store_alone(world):
    """Bug caught: a scenario's text, or what a play saw, left in the queue, put in the outcomes, or
    written on the audit."""
    digest = await world.approved(ONE)
    ended = await world.accepted_and_played(digest, ONE, answers=[_Answer()])
    world.campaigns.end()

    operation = await world.registry.operation(world.claims[0].fence.operation_id)
    outcomes = await world.call("GET", f"{EVALUATIONS}/{ended['evaluation_id']}")
    evidence = await world.call("GET", f"{EVALUATIONS}/{ended['evaluation_id']}/plays")

    for place in (repr(operation), outcomes.text, repr(world.audit)):
        assert SECRET not in place
    play = evidence.json()["plays"]["s-1"]
    assert play["assertions"][0]["observed"] == f"saw {SECRET}"
    assert play["not_staged"] == ["assets/lamp.png"]
    assert play["ran_with"]["place_baseline"] == PLACE[:16]


@pytest.mark.parametrize(
    ("answer", "outcome", "used"),
    [
        (_Answer(), "passed", (1, 0)),
        (_Answer(outcome=AssertionOutcome.FAILED), "not_passed", (1, 0)),
        (_Answer(outcome=AssertionOutcome.SETUP_FAILED), "not_passed", (1, 0)),
        (_Answer(leave_out=1), "not_passed", (1, 0)),
        (_Answer(status=OperationStatus.INTERRUPTED, recorded=1), "incomplete", (1, 0)),
        (_Answer(status=OperationStatus.NOT_EXECUTED, recorded=2), "incomplete", (1, 0)),
        (_Answer(status=OperationStatus.INTERRUPTED, recorded=0), "interrupted", (0, 1)),
        (_Answer(status=OperationStatus.INTERRUPTED), "interrupted", (0, 1)),
        (_Answer(status=OperationStatus.NOT_EXECUTED), "refused", (0, 1)),
        (
            _Answer(status=OperationStatus.NOT_EXECUTED, extra={"tool_unready": True}),
            "tool_unready",
            (0, 1),
        ),
    ],
    ids=[
        "passed",
        "failed",
        "its setup failed",
        "a record missing",
        "interrupted after a record",
        "refused after it had played",
        "interrupted before any record",
        "its worker said nothing",
        "refused",
        "the tool wasn't ready",
    ],
)
async def test_the_workers_result_decides_what_a_play_was_and_what_it_used(
    world, answer, outcome, used
):
    """Bug caught: a play that observed something free to be asked again, the machine's failure
    using the one play allowed, or a missing record read as a pass."""
    two = scenario("s-1", assertions=2)
    digest = await world.approved(two)

    ended = await world.accepted_and_played(digest, two, answers=[answer])

    [read] = ended["scenarios"]
    assert (read["outcome"] if used[0] else read["not_run"]) == outcome
    assert (read["plays"], read["machine_plays"]) == used


async def test_a_play_that_counted_isnt_played_again_and_the_machines_are_bounded(world):
    """Bug caught: the whole set replayed because one of its plays never ran, or a set played until
    the machine lets it pass."""
    digest = await world.approved(ONE, TWO)
    unready = _Answer(status=OperationStatus.NOT_EXECUTED)
    named = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT}

    first = await world.accepted_and_played(digest, ONE, TWO, answers=[_Answer(), unready])
    second = await world.played(await world.ask(digest, ONE, TWO, **named), unready)
    third = await world.played(await world.ask(digest, ONE, TWO, **named), unready)
    refused = await world.ask(digest, ONE, TWO, **named)

    assert _outcomes(first) == {"s-1": "passed", "s-2": "refused"}
    assert _outcomes(second) == _outcomes(third) == {"s-2": "refused"}
    assert _code(refused) == (409, "PLAYS_EXHAUSTED")


async def test_the_repeat_is_the_owners_once_and_never_replaces_the_first_play(world):
    """Bug caught: a custodian replaying a failure, a second repeat, or a pass on the repeat read as
    the scenario's result."""
    digest = await world.approved(ONE)
    failed = _Answer(outcome=AssertionOutcome.FAILED)
    first = await world.accepted_and_played(digest, ONE, answers=[failed])
    again = {
        "campaign_id": CAMPAIGN,
        "increment_id": INCREMENT,
        "retry_of": first["evaluation_id"],
        "reason": "the place was being moved",
    }

    by_the_reviewer = await world.ask(digest, ONE, **again)
    unexplained = await world.ask(digest, ONE, by=Role.ADMIN, **again | {"reason": " "})
    repeat = await world.played(await world.ask(digest, ONE, by=Role.ADMIN, **again), _Answer())
    twice = await world.ask(digest, ONE, by=Role.ADMIN, **again)
    reviewers = await world.call("GET", f"{EVALUATIONS}/{repeat['evaluation_id']}")

    assert _code(by_the_reviewer) == (403, "REPEAT_IS_THE_OWNERS")
    assert _code(unexplained) == (422, "EVALUATION_INVALID")
    [read] = repeat["scenarios"]
    assert (read["outcome"], read["reads_as"], read["repeats"]) == ("passed", "not_passed", 1)
    assert _code(twice) == (409, "PLAYS_EXHAUSTED")
    assert (reviewers.json()["withheld"], reviewers.json()["reason"]) == (True, "")


async def test_a_play_answered_after_the_wait_ran_out_leaves_nothing_behind(world):
    """Bug caught: the runtime's wait ends, the evaluation is closed with the play as the machine's,
    and the worker's late answer then rests in the queue for good."""
    digest = await world.approved(ONE)
    session = await world.serve()
    asked = await world.ask(digest, ONE, campaign_id=CAMPAIGN, increment_id=INCREMENT)
    evaluation_id = asked.json()["evaluation_id"]
    claim = None
    while claim is None:
        await asyncio.sleep(0)
        claim = await world.registry.claim(session)

    # The worker renews its lease and never answers, for as long as the runtime waits.
    ended = asyncio.create_task(world.service.wait(evaluation_id))
    while not ended.done():
        await world.registry.heartbeat(session, "online", claim.fence)
        await asyncio.sleep(0)
    await world.registry.submit_result(claim.fence, _Answer().to(claim.request))

    read = (await world.call("GET", f"{EVALUATIONS}/{evaluation_id}", Role.ADMIN)).json()
    operation = await world.registry.operation(claim.fence.operation_id)
    assert (_outcomes(read), read["state"]) == ({"s-1": "interrupted"}, "ended")
    assert operation.late_result is not None
    assert SECRET not in repr(operation)


@pytest.mark.parametrize("commit", [ACCEPTED, EARLIER], ids=["the accepted one", "another"])
@pytest.mark.parametrize(
    "sent",
    [ONE, scenario("s-1", SECRET + "."), scenario("s-9", "quiet harbours")],
    ids=["the set itself", "a character changed", "unrelated"],
)
async def test_no_standalone_play_is_a_way_round_a_protected_set(world, sent, commit):
    """Bug caught: the protection keyed on the set or the scenario, so a copy with one character
    changed plays for free."""
    await world.approved(ONE)
    other = await world.registered(sent)
    await world.serve()

    refused = await world.ask(other, sent, commit=commit)

    assert _code(refused) == (409, "SET_PROTECTED")
    assert await world.store.play_evaluations(PROJECT) == []


async def test_a_set_is_tried_once_before_it_is_approved_and_the_trial_never_counts(world):
    """Bug caught: a trial read as the exercise's, repeated until the set passes, or an approval
    slipping past a trial still being played."""
    digest = await world.registered(ONE)
    await world.serve()
    asked = await world.ask(digest, ONE, commit=EARLIER)
    approval = {"campaign_id": CAMPAIGN, "exercise": "the exercise"}

    meanwhile = await world.call("POST", f"{SETS}/{digest}/approvals", Role.ADMIN, body=approval)
    another = await world.ask(digest, ONE, commit=EARLIER)
    trial = await world.played(asked, _Answer())
    again = await world.ask(digest, ONE, commit=ACCEPTED)
    approved = await world.call("POST", f"{SETS}/{digest}/approvals", Role.ADMIN, body=approval)
    counted = await world.accepted_and_played(digest, ONE, answers=[_Answer()])

    assert _code(meanwhile) == _code(another) == (409, "EVALUATION_RUNNING")
    assert (trial["kind"], trial["counts"]) == ("standalone", False)
    assert trial["scenarios"][0]["reads_as"] is None
    assert _code(again) == (409, "PLAYS_EXHAUSTED")
    assert approved.status_code == 201
    assert counted["scenarios"][0]["plays"] == 1


async def test_outcomes_are_the_owners_alone_until_the_campaign_has_ended(world):
    """Bug caught: a custodian learning mid-Campaign that an increment failed, and carrying it into
    the next ruling."""
    digest = await world.approved(ONE)
    failed = _Answer(outcome=AssertionOutcome.FAILED)
    ended = await world.accepted_and_played(digest, ONE, answers=[failed])
    path = f"{EVALUATIONS}/{ended['evaluation_id']}"

    async def read() -> tuple:
        one = (await world.call("GET", path)).json()
        [listed] = (await world.call("GET", f"{EVALUATIONS}?project_id={PROJECT}")).json()
        plays = (await world.call("GET", f"{path}/plays")).json()
        assert listed == one
        [play] = one["scenarios"]
        return (
            play["state"],
            play["outcome"],
            play["reads_as"],
            one["withheld"],
            len(plays["plays"]),
        )

    running = await read()
    owners = (await world.call("GET", f"{path}/plays", Role.ADMIN)).json()
    world.campaigns.end()
    after = await read()

    assert running == ("ran", None, None, True, 0)
    assert owners["plays"]["s-1"]["assertions"][0]["outcome"] == "failed"
    assert after == ("ran", "not_passed", "not_passed", False, 1)


async def test_a_restart_waits_for_the_play_it_asked_for_and_records_the_ones_it_hadnt(world):
    """Bug caught: a play that ran while the runtime was away lost, played a second time, or its
    evaluation left running for good."""
    digest = await world.approved(ONE, TWO)
    session = await world.serve()
    asked = await world.ask(digest, ONE, TWO, campaign_id=CAMPAIGN, increment_id=INCREMENT)
    evaluation_id = asked.json()["evaluation_id"]
    claim = None
    while claim is None:
        await asyncio.sleep(0)
        claim = await world.registry.claim(session)
    service = world.restart()
    await world.registry.submit_result(claim.fence, _Answer().to(claim.request))

    assert await service.resume() == 1
    await service.wait(evaluation_id)

    read = (await world.call("GET", f"{EVALUATIONS}/{evaluation_id}", Role.ADMIN)).json()
    assert _outcomes(read) == {"s-1": "passed", "s-2": "runtime_restarted"}
    assert read["state"] == "ended"
    assert SECRET not in repr(await world.registry.operation(claim.fence.operation_id))


async def test_a_runtime_told_to_stop_stops_its_play_and_the_next_one_ends_the_evaluation(world):
    """Bug caught: a deploy in the middle of a play that leaves the worker playing for nobody, or
    uses up the one play the scenario was allowed."""
    digest = await world.approved(ONE, TWO)
    session = await world.serve()
    named = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT}
    asked = await world.ask(digest, ONE, TWO, **named)
    evaluation_id = asked.json()["evaluation_id"]
    claim = None
    while claim is None:
        await asyncio.sleep(0)
        claim = await world.registry.claim(session)

    await world.service.stop()
    told = await world.registry.heartbeat(session, "online", claim.fence)
    stopped = _Answer(OperationStatus.INTERRUPTED, recorded=0)
    await world.registry.submit_result(claim.fence, stopped.to(claim.request))
    service = world.restart()
    assert await service.resume() == 1
    await service.wait(evaluation_id)

    read = (await world.call("GET", f"{EVALUATIONS}/{evaluation_id}", Role.ADMIN)).json()
    again = await world.ask(digest, ONE, TWO, **named)
    assert told.cancel_requested
    assert (_outcomes(read), read["state"]) == (
        {"s-1": "interrupted", "s-2": "runtime_restarted"},
        "ended",
    )
    assert again.status_code == 201, again.text


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"increment_id": "prop_never"}, (409, "INCREMENT_NOT_ACCEPTED")),
        ({"commit": ACCEPTED}, (422, "EVALUATION_INVALID")),
        ({"increment_id": None}, (422, "EVALUATION_INVALID")),
        ({"scenarios": [TWO]}, (422, "NOT_THE_PLAY_SET")),
        ({"scenarios": [ONE, TWO]}, (422, "NOT_THE_PLAY_SET")),
        ({"set_digest": "0" * 64}, (404, "PLAY_SET_NOT_FOUND")),
        ({"project_id": "prj-two"}, (404, "PLAY_SET_NOT_FOUND")),
    ],
    ids=[
        "an increment never accepted",
        "a commit beside the increment",
        "half named",
        "another scenario",
        "one more than the set",
        "no such set",
        "another Project's set",
    ],
)
async def test_what_isnt_the_approved_play_is_refused_with_nothing_recorded(world, change, refusal):
    """Bug caught: a scenario outside the approved set played, or a caller choosing the commit an
    increment is read at."""
    digest = await world.approved(ONE)
    await world.serve()
    named = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT} | change
    scenarios = named.pop("scenarios", [ONE])

    refused = await world.ask(named.pop("set_digest", digest), *scenarios, **named)

    assert _code(refused) == refusal
    assert SECRET not in refused.text
    assert await world.store.play_evaluations() == []
    assert world.audit[-1].denial_reason == refusal[1]


async def test_a_tree_that_isnt_the_promoted_one_and_a_commit_nobody_holds_are_refused(world):
    """Bug caught: a rewritten commit, or another repository's, evaluated as the increment."""
    digest = await world.approved(ONE)
    await world.serve()
    world.campaigns.identity = "f" * 64
    named = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT}
    changed = await world.ask(digest, ONE, **named)
    world.campaigns.accepted = {INCREMENT: ELSEWHERE}
    missing = await world.ask(digest, ONE, **named)

    world.repository.unreachable = True
    unread = await world.ask(digest, ONE, **named)

    assert _code(changed) == (409, "ACCEPTED_TREE_MISMATCH")
    assert _code(missing) == (422, "COMMIT_NOT_HELD")
    assert _code(unread) == (503, "SOURCE_UNAVAILABLE")


async def test_a_scenario_the_provider_cant_read_is_named_and_never_quoted(world):
    """Bug caught: the reader's refusal, which quotes the scenario, sent through the runtime."""
    unread = scenario("s-1") | {"steps": [{"action": SECRET}]}
    digest = await world.approved(unread)
    await world.serve()

    refused = await world.ask(digest, unread, campaign_id=CAMPAIGN, increment_id=INCREMENT)

    assert _code(refused) == (422, "SCENARIO_UNREADABLE")
    assert "s-1" in refused.text and SECRET not in refused.text


@pytest.mark.parametrize(
    ("roles", "status"),
    [
        ((Role.AGENT,), 403),
        ((Role.OPERATOR,), 403),
        ((Role.CAMPAIGN_TRIAGE,), 403),
        ((Role.OUTCOME_REVIEWER, Role.OPERATOR), 403),
        ((Role.OUTCOME_REVIEWER,), 200),
    ],
    ids=["agent", "operator", "triage", "a reviewer that also operates", "reviewer"],
)
async def test_only_a_reviewer_that_doesnt_build_reaches_an_evaluation(world, roles, status):
    """Bug caught: a route of this file left on a scope a building role holds."""
    digest = await world.approved(ONE)
    ended = await world.accepted_and_played(digest, ONE, answers=[_Answer()])
    path = f"{EVALUATIONS}/{ended['evaluation_id']}"
    asked = {"project_id": PROJECT, "set_digest": digest, "scenarios": [ONE]}
    named = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT}

    answers = [
        await world.call("GET", path, *roles),
        await world.call("GET", f"{path}/plays", *roles),
        await world.call("GET", f"{EVALUATIONS}?project_id={PROJECT}", *roles),
    ]
    ask = await world.call("POST", EVALUATIONS, *roles, body=asked | named)

    assert [a.status_code for a in answers] == [status] * 3
    assert ask.status_code == (403 if status == 403 else 409)  # 409: its play is used
