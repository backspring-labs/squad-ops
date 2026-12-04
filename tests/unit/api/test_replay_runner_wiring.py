"""The runtime's own replay runner, as its startup builds it (SIP-0110 §5av; #3205).

What bugs would these catch? The runner composed on a dispatcher with no reply router, or on
another queue than the agents listen on, so every replay it starts waits out its timeout; a role
resolved against no squad profile; the deploy's per-task wait not reaching the dispatcher; and
the packaged rubrics not found by the runtime, so every request names "no held rubric".
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from squadops.api.runtime.main import _replay_runner
from squadops.memory.replay_plan import ReplayPlanRefused
from squadops.memory.replay_runs import ReplayState
from squadops.tasks.models import TaskResult
from tests.unit.memory.test_authoring_reconstruct import _captured_envelope
from tests.unit.memory.test_replay_runner import _Cycles, _request, _world

pytestmark = [pytest.mark.domain_memory]

HELD_RUBRIC = "lesson.criterion_already_satisfied@3"


class _SquadProfiles:
    """What ``state.squad_profile`` is in the runtime: the squad-profile port, never a profile.
    A replay reads none of it (§5ay), so every method refuses to be called."""

    def __getattr__(self, name):
        raise AssertionError(f"a replay read the squad-profile port's {name}")


async def test_the_runtimes_runner_sends_a_replay_on_its_queue_to_the_agent_that_captured_the_case(
    reply_router,
):
    """Wiring, entered at ``main._replay_runner``, the function the runtime's startup calls,
    with the runtime's queue and reply router stood in, and its state holding what the runtime
    puts there. The agent answers that the case's instrument failed, so one task is sent and
    the replay completes.

    Bug caught (the first live replay, 2026-12-04): the runner resolved the role's agent from
    ``state.squad_profile`` as if it were a profile. It is the port, so every request was
    refused with "no agent serves role". This test handed it a profile, and passed."""
    envelope = await _captured_envelope()
    store, _other_runner, _agent = await _world(envelope)
    queue = reply_router.bind(AsyncMock())
    published: list[tuple[str, dict]] = []
    publish = queue.publish

    async def recording(queue_name, payload, delay_seconds=None):
        published.append((queue_name, json.loads(payload)))
        return await publish(queue_name, payload, delay_seconds)

    queue.publish = recording
    reply_router.responder = lambda task: TaskResult(
        task_id=task["task_id"],
        status="SUCCEEDED",
        outputs={
            "records": [
                {
                    "record": "validity",
                    "envelope_id": task["inputs"]["experiment"]["cases"][0]["envelope_id"],
                    "valid": False,
                }
            ]
        },
    )
    state = SimpleNamespace(
        reply_router=reply_router, memory_store=store, squad_profile=_SquadProfiles()
    )
    config = SimpleNamespace(task_timeout_seconds=lambda: 5.0)

    runner = _replay_runner(state, config, queue, _Cycles(envelope))
    begun = await runner.start(
        envelope["project_id"], "admin", _request(envelope, rubric=HELD_RUBRIC)
    )
    await runner.wait(begun.replay_id)

    held = await store.get_replay(begun.replay_id)
    assert (held.state, len(held.records)) == (ReplayState.COMPLETED, 1)
    assert held.manifest["rubric"] == HELD_RUBRIC and held.manifest["rubric_sha256"]
    [(queue_name, message)] = published
    assert queue_name == "nat_comms" and message["action"] == "comms.task"
    assert message["metadata"]["reply_queue"] == "nat_replies"
    sent = message["payload"]
    assert (sent["task_type"], sent["agent_id"], sent["timeout"]) == (
        "memory.replay_authoring",
        "nat",
        5.0,
    )
    assert sent["inputs"]["experiment"]["validity_only"] is True
    assert reply_router.subscribed == ["nat"]


async def test_an_envelope_that_names_no_agent_is_refused_before_anything_is_sent(reply_router):
    """§5ay: a case is replayed on the agent that captured it. One whose envelope names none
    has nowhere to go, and is refused with its id before a row or a task exists."""
    envelope = {**await _captured_envelope(), "agent_id": ""}
    store, _other_runner, _agent = await _world(envelope)
    queue = reply_router.bind(AsyncMock())
    state = SimpleNamespace(
        reply_router=reply_router, memory_store=store, squad_profile=_SquadProfiles()
    )
    runner = _replay_runner(
        state, SimpleNamespace(task_timeout_seconds=lambda: 5.0), queue, _Cycles(envelope)
    )

    with pytest.raises(ReplayPlanRefused, match="envelopes that name no agent"):
        await runner.start(envelope["project_id"], "admin", _request(envelope, rubric=HELD_RUBRIC))

    assert await store.list_replays(envelope["project_id"]) == []
    assert reply_router.registered == []
