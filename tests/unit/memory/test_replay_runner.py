"""The runtime's side of a replay an API client asked for (SIP-0110 §5av; #3205).

What bugs would these catch? A replay planned and never sent, or sent and never settled, so it
reads `running` for ever; an agent recreated under a task settled as the lesson's failure, or as
a completed replay an approval may cite; a refused request leaving a row behind; a case that
failed its instrument authored anyway; and a restarted runtime leaving a dead process's replay
running.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from adapters.memory.cross_cycle import InMemoryCrossCycleMemoryStore
from squadops.bootstrap.handlers import create_handler_registry
from squadops.capabilities.handlers.authoring_replay_task import EXPERIMENT_INPUT
from squadops.execution.replay_runner import (
    RESTARTED,
    STOPPING,
    ReplayRunner,
    interrupt_replays_left_running,
)
from squadops.memory.authoring_envelope import envelope_id
from squadops.memory.lessons import Applicability, PatternRevision
from squadops.memory.observations import Classification, Observation, ObservationSource
from squadops.memory.replay_plan import ReplayPlanRefused, ReplayRequest
from squadops.memory.replay_runs import ReplayState, begin, settle
from squadops.tasks.models import TaskResult, TaskResultStatus
from tests.unit.memory.test_authoring_reconstruct import _captured_envelope, _tools
from tests.unit.memory.test_authoring_replay_runner import _Model

pytestmark = [pytest.mark.domain_memory]

NOW = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)
RUBRIC = "# Rubric `lesson.check@1`\n\nRead it.\n"


class _Cycles:
    def __init__(self, *envelopes: dict) -> None:
        self._by_id = {envelope_id(e): e for e in envelopes}

    async def get_authoring_envelopes(self, envelope_ids):
        return [self._by_id[i] for i in envelope_ids if i in self._by_id]


class _Agent:
    """The role's agent, in process: the task type looked up in the registry an agent builds,
    and its handler run with the agent's own prompt assets and model."""

    def __init__(self, roles=("strat",), model=None) -> None:
        self.registry = create_handler_registry(roles=list(roles))
        self.model = model or _Model()
        self.received: list = []
        _registry, prompt_service, renderer = _tools()
        self._context = SimpleNamespace(
            ports=SimpleNamespace(
                prompt_service=prompt_service, request_renderer=renderer, llm=self.model
            )
        )

    async def dispatch(self, envelope, run_id):
        self.received.append((envelope, run_id))
        result = await self.registry.get(envelope.task_type).handle(self._context, envelope.inputs)
        return TaskResult(
            task_id=envelope.task_id,
            status=TaskResultStatus.SUCCEEDED if result.success else TaskResultStatus.FAILED,
            outputs=result.outputs,
            error=result.error,
        )


async def _world(envelope: dict, dispatch=None):
    store = InMemoryCrossCycleMemoryStore()
    captured = datetime.fromisoformat(envelope["captured_at"])
    await store.record_observations(
        [
            Observation(
                source=ObservationSource.PROPOSAL_RULING,
                source_id="obs_a",
                project_id=envelope["project_id"],
                observed_at=captured - timedelta(days=1),
                classification=Classification("proposal_classification", ("scope_too_large",)),
                cycle_id="cyc_elsewhere",
            )
        ]
    )
    await store.record_revision(
        PatternRevision(
            pattern_id="pat_a",
            revision=1,
            target_behavior="name the element",
            text="Name the manifest element it checks.",
            applicability=Applicability(envelope["project_id"], ("*",), ("*",), ("*",), ("*",)),
            template_id="t",
            template_version="1",
            drafter_model="m",
            drafter_version="1",
            cited_observations=("obs_a",),
            created_at=captured,
        )
    )
    agent = _Agent()
    runner = ReplayRunner(
        store=store,
        cycle_registry=_Cycles(envelope),
        dispatch=dispatch or agent.dispatch,
        framework_git_sha="afdc2be48",
        rubric_text=lambda rubric_id: RUBRIC if rubric_id == "lesson.check@1" else None,
        clock=lambda: NOW,
    )
    return store, runner, agent


def _request(envelope: dict, **change) -> ReplayRequest:
    asked = {
        "experiment_id": "lesson-check-1",
        "envelope_ids": (envelope_id(envelope),),
        "revision_ids": ("pat_a@1",),
        "rubric": "lesson.check@1",
        "generations": 2,
        "seed": 7,
        **change,
    }
    return ReplayRequest(**asked)


async def test_a_replay_runs_from_its_request_to_its_stored_records():
    """Wiring, entered at ``ReplayRunner.start``, where the route will enter, through the task
    the runtime dispatches and the handler the agent's registry holds for it. The envelope
    reaches the agent's authoring seam unchanged in its baseline arm."""
    envelope = await _captured_envelope()
    store, runner, agent = await _world(envelope)

    begun = await runner.start(envelope["project_id"], "campaign-supervisor", _request(envelope))
    assert begun.state is ReplayState.RUNNING and begun.requested_by == "campaign-supervisor"
    assert (await store.get_replay(begun.replay_id)).state is ReplayState.RUNNING
    await runner.wait(begun.replay_id)

    held = await store.get_replay(begun.replay_id)
    assert (held.state, held.reason, held.settled_at) == (ReplayState.COMPLETED, "", NOW)
    assert held.manifest == begun.manifest and held.manifest["generations"] == 2
    [check] = [r for r in held.records if r["record"] == "validity"]
    authored = [r for r in held.records if r["record"] == "authoring"]
    assert (check["valid"], check["baseline_exact"]) == (True, True)
    assert sorted((r["arm"], r["generation"]) for r in authored) == [
        ("baseline", 0),
        ("baseline", 1),
        ("scoped_memory", 0),
        ("scoped_memory", 1),
    ]
    baselines = [r for r in authored if r["arm"] == "baseline"]
    assert all(r["first_call_is_the_capture"] is True for r in baselines)
    assert all(r["calls"][0]["messages_sha256"] == envelope["messages_sha256"] for r in baselines)
    assert agent.model.asked == 4

    sent = [e for e, _run in agent.received]
    assert len(sent) == 5 and {run for _e, run in agent.received} == {begun.replay_id}
    assert {(e.task_type, e.agent_id, e.metadata["role"]) for e in sent} == {
        ("memory.replay_authoring", "nat", envelope["role"])
    }
    assert (sent[0].inputs[EXPERIMENT_INPUT]["validity_only"], sent[0].project_id) == (
        True,
        envelope["project_id"],
    )
    assert [len(e.inputs[EXPERIMENT_INPUT]["schedule"]) for e in sent] == [0, 1, 1, 1, 1]
    assert len({e.task_id for e in sent}) == 5


async def test_an_agent_that_never_answers_ends_the_replay_interrupted_with_what_was_gathered():
    """The dispatcher answers a task nobody replied to with a failed result carrying its
    timeout. Bug caught: that result settled as the replay's failure, or as completed."""
    envelope = await _captured_envelope()
    agent = _Agent()

    async def dispatch(task, run_id):
        if len(agent.received) >= 2:
            return TaskResult(
                task_id=task.task_id,
                status=TaskResultStatus.FAILED,
                error="Timed out waiting for agent nat after 1800s",
                outputs={"task_timeout": {"seconds": 1800}},
            )
        return await agent.dispatch(task, run_id)

    store, runner, _unused = await _world(envelope, dispatch=dispatch)

    begun = await runner.start(envelope["project_id"], "admin", _request(envelope))
    await runner.wait(begun.replay_id)

    held = await store.get_replay(begun.replay_id)
    assert held.state is ReplayState.INTERRUPTED
    assert held.reason.startswith("agent nat didn't answer task 3 within the deploy's wait")
    assert "Timed out waiting for agent nat" in held.reason
    assert [r["record"] for r in held.records] == ["validity", "authoring"]


async def test_an_agent_that_answers_it_couldnt_run_the_task_ends_the_replay_failed_with_why():
    envelope = await _captured_envelope()
    qa_only = _Agent(roles=("qa",))
    store, runner, _unused = await _world(envelope, dispatch=qa_only.dispatch)

    begun = await runner.start(envelope["project_id"], "admin", _request(envelope))
    await runner.wait(begun.replay_id)

    held = await store.get_replay(begun.replay_id)
    assert (held.state, held.records) == (ReplayState.FAILED, ())
    assert held.reason.startswith("agent nat couldn't run task 1: the replay stopped:")
    assert qa_only.model.asked == 0


async def test_a_case_that_fails_its_instrument_is_recorded_and_never_authored():
    """The envelope's inputs no longer produce its prompt. Bug caught: the replay's arms
    authored from a prompt the model never saw, and scored."""
    envelope = await _captured_envelope()
    envelope["inputs"]["prd"] = "## Expansion Tier 1\n1. Something else entirely"
    store, runner, agent = await _world(envelope)

    begun = await runner.start(envelope["project_id"], "admin", _request(envelope))
    await runner.wait(begun.replay_id)

    held = await store.get_replay(begun.replay_id)
    assert held.state is ReplayState.COMPLETED
    [check] = held.records
    assert (check["record"], check["valid"]) == ("validity", False)
    assert len(agent.received) == 1 and agent.model.asked == 0


@pytest.mark.parametrize(
    ("change", "stored", "says"),
    [
        ({"envelope_ids": ("sha256:nowhere",)}, {}, "no stored envelope is sha256:nowhere"),
        ({"revision_ids": ("pat_none@1",)}, {}, "not this project's lesson revisions"),
        ({"rubric": "lesson.other@1"}, {}, "no held rubric is named lesson.other@1"),
        ({}, {"agent_id": ""}, "envelopes that name no agent"),
    ],
    ids=["no such envelope", "another project's lesson", "a rubric not held", "no capturing agent"],
)
async def test_a_request_that_cant_be_planned_records_nothing_and_sends_nothing(
    change, stored, says
):
    """The last case is §5ay's: a case is replayed on the agent that captured it, so an envelope
    that names none can't be sent anywhere."""
    envelope = {**await _captured_envelope(), **stored}
    store, runner, agent = await _world(envelope)

    with pytest.raises(ReplayPlanRefused, match=says):
        await runner.start(envelope["project_id"], "admin", _request(envelope, **change))

    assert await store.list_replays(envelope["project_id"]) == []
    assert agent.received == []


async def test_a_runtime_that_stops_settles_what_it_was_running_as_interrupted():
    envelope = await _captured_envelope()
    reached = asyncio.Event()

    async def never(task, run_id):
        reached.set()
        await asyncio.Event().wait()

    store, runner, _unused = await _world(envelope, dispatch=never)
    begun = await runner.start(envelope["project_id"], "admin", _request(envelope))
    await reached.wait()

    await runner.stop()

    held = await store.get_replay(begun.replay_id)
    assert (held.state, held.reason, held.records) == (ReplayState.INTERRUPTED, STOPPING, ())


async def test_a_restarted_runtime_settles_a_dead_processs_replays_and_leaves_the_settled():
    store = InMemoryCrossCycleMemoryStore()
    manifest = {"experiment_id": "x-1", "cases": [{"envelope_id": "env_a"}]}
    left = begin(project_id="p", requested_by="a", requested_at=NOW, manifest=manifest)
    done = begin(project_id="p", requested_by="a", requested_at=NOW, manifest=manifest)
    for run in (left, done):
        await store.record_replay(run)
    await store.record_replay_settled(settle(done, ReplayState.COMPLETED, at=NOW))

    assert await interrupt_replays_left_running(store, now=lambda: NOW) == 1
    assert await interrupt_replays_left_running(store, now=lambda: NOW) == 0

    swept = await store.get_replay(left.replay_id)
    assert (swept.state, swept.reason, swept.settled_at) == (
        ReplayState.INTERRUPTED,
        RESTARTED,
        NOW,
    )
    assert (await store.get_replay(done.replay_id)).state is ReplayState.COMPLETED


async def test_a_store_that_cant_be_read_at_startup_settles_nothing_and_doesnt_raise():
    class _Down:
        async def list_running_replays(self):
            raise ConnectionError("db down")

    assert await interrupt_replays_left_running(_Down()) == 0
