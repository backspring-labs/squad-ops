"""The replay as a task an agent is sent (SIP-0110 §5av; #3205).

What bugs would these catch? A replay handler registered and never given the agent's handlers, so
every dispatched replay fails on the agent; the task's experiment not reaching ``replay`` as it was
sent, so the baseline arm authors from another prompt than the capture; an agent replaying an
envelope its own handlers can't author, answered as an empty success; a failure answered with no
reason, which the runtime would settle as the model's answer.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from squadops.bootstrap.handlers import create_handler_registry
from squadops.capabilities.handlers.authoring_replay_task import (
    EXPERIMENT_INPUT,
    RECORDS_OUTPUT,
    AuthoringReplayHandler,
)
from squadops.llm.exceptions import LLMUnreachableError
from squadops.tasks.task_types import TaskType
from tests.unit.memory.test_authoring_reconstruct import _captured_envelope, _tools
from tests.unit.memory.test_authoring_replay_runner import _Model, _payload

pytestmark = [pytest.mark.domain_memory]


def _context(model) -> SimpleNamespace:
    _registry, prompt_service, renderer = _tools()
    return SimpleNamespace(
        ports=SimpleNamespace(prompt_service=prompt_service, request_renderer=renderer, llm=model)
    )


async def test_a_dispatched_replay_runs_on_the_agents_own_handlers_and_answers_its_records():
    """Wiring, entered at the registry an agent builds for its roles
    (``create_handler_registry``), by the task type the runtime dispatches. The baseline arm's
    first model call is the captured prompt, unchanged."""
    envelope = await _captured_envelope()
    handler = create_handler_registry(roles=["strat"]).get(TaskType.MEMORY_REPLAY_AUTHORING)
    model = _Model()

    result = await handler.handle(_context(model), {EXPERIMENT_INPUT: _payload(envelope)})

    assert result.success is True and result.error is None
    records = result.outputs[RECORDS_OUTPUT]
    [check] = [r for r in records if r["record"] == "validity"]
    by_arm = {r["arm"]: r for r in records if r["record"] == "authoring"}
    assert (check["valid"], check["baseline_exact"]) == (True, True)
    assert sorted(by_arm) == ["baseline", "scoped_memory", "static_guidance"]
    assert by_arm["baseline"]["calls"][0]["messages_sha256"] == envelope["messages_sha256"]
    assert by_arm["baseline"]["first_call_is_the_capture"] is True
    assert model.asked == 3
    assert result.evidence.task_type == "memory.replay_authoring"


async def test_a_replay_whose_model_server_stayed_away_ends_with_that_named(monkeypatch):
    """Bugs caught (#3799): an authoring no model answered recorded as that arm's failure, which
    the lesson's score would count; and the wait made again for every authoring left."""
    monkeypatch.setattr("squadops.capabilities.handlers.cycle.base.GIVE_UP_SECONDS", 0.0)
    asked = []

    async def _away(messages, **kwargs):
        asked.append(messages[-1].content)
        raise LLMUnreachableError("Failed to connect to the model server")

    model = _Model()
    model.chat_stream_with_usage = _away
    envelope = await _captured_envelope()
    handler = create_handler_registry(roles=["strat"]).get(TaskType.MEMORY_REPLAY_AUTHORING)

    result = await handler.handle(_context(model), {EXPERIMENT_INPUT: _payload(envelope)})

    assert result.success is False and result.outputs == {}
    assert result.error == (
        "the replay stopped: LLMUnreachableError: Failed to connect to the model server, away for 0 s"
    )
    assert len(set(asked)) == 1, "an authoring after the one that gave up was asked too"


async def test_an_agent_whose_handlers_dont_author_the_envelope_answers_a_failure_with_its_kind():
    """A strategy envelope sent to an agent that serves only QA."""
    envelope = await _captured_envelope()
    handler = create_handler_registry(roles=["qa"]).get(TaskType.MEMORY_REPLAY_AUTHORING)
    model = _Model()

    result = await handler.handle(_context(model), {EXPERIMENT_INPUT: _payload(envelope)})

    assert result.success is False and result.outputs == {}
    assert result.error.startswith("the replay stopped: HandlerNotFoundError")
    assert model.asked == 0


@pytest.mark.parametrize(
    ("inputs", "says"),
    [
        ({}, "a replay task carries its experiment, with at least one case"),
        ({EXPERIMENT_INPUT: {"cases": []}}, "with at least one case"),
        ({EXPERIMENT_INPUT: "proposals-v1"}, "a replay task carries its experiment"),
        (
            {EXPERIMENT_INPUT: {"cases": [{"task_type": "memory.replay_authoring"}]}},
            "a replay doesn't replay a replay",
        ),
    ],
)
async def test_a_replay_task_that_cant_run_as_sent_is_refused_with_why(inputs, says):
    handler = create_handler_registry(roles=["strat"]).get(TaskType.MEMORY_REPLAY_AUTHORING)

    result = await handler.handle(_context(_Model()), inputs)

    assert result.success is False and says in result.error


async def test_a_replay_handler_never_given_its_handlers_says_so():
    """Bug caught: the binding step dropped from the registry's build, read on the agent as a
    replay that found no handler for anything."""
    envelope = await _captured_envelope()

    result = await AuthoringReplayHandler().handle(
        _context(_Model()), {EXPERIMENT_INPUT: _payload(envelope)}
    )

    assert result.success is False
    assert result.error == "this agent's replay handler was never given its handlers"


def test_every_authoring_role_holds_the_replay_and_no_step_list_plans_it():
    """Bugs caught: a role whose agent can't be sent a replay of its own envelopes; and the
    replay offered to a planner as a task of an implementation plan."""
    for role in ("lead", "strat", "dev", "qa", "builder", "data"):
        held = create_handler_registry(roles=[role]).list_task_types()
        assert TaskType.MEMORY_REPLAY_AUTHORING in held, role
    assert TaskType.MEMORY_REPLAY_AUTHORING.plannable is False
