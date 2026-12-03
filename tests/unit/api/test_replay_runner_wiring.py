"""The runtime's own replay runner, as its startup builds it (SIP-0110 §5av; #3205).

What bugs would these catch? The runner composed on a dispatcher with no reply router, or on
another queue than the agents listen on, so every replay it starts waits out its timeout; a role
resolved against no squad profile; the deploy's per-task wait not reaching the dispatcher; and
the packaged rubrics not found by the runtime, so every request names "no held rubric".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from squadops.api.runtime.main import _replay_runner
from squadops.cycles.models import AgentProfileEntry, SquadProfile
from squadops.memory.replay_plan import ReplayPlanRefused
from squadops.memory.replay_runs import ReplayState
from squadops.tasks.models import TaskResult
from tests.unit.memory.test_authoring_reconstruct import _captured_envelope
from tests.unit.memory.test_replay_runner import _Cycles, _request, _world

pytestmark = [pytest.mark.domain_memory]

HELD_RUBRIC = "lesson.criterion_already_satisfied@3"


def _profile(*roles: str) -> SquadProfile:
    return SquadProfile(
        profile_id="full",
        name="full",
        description="",
        version=1,
        agents=(
            AgentProfileEntry(
                agent_id="nat", role="strat", model="m", enabled=True, serves_roles=tuple(roles)
            ),
        ),
        created_at=datetime(2026, 12, 3, tzinfo=UTC),
    )


async def test_the_runtimes_runner_sends_a_replay_on_its_queue_to_the_agent_serving_the_role(
    reply_router,
):
    """Wiring, entered at ``main._replay_runner``, the function the runtime's startup calls,
    with the runtime's queue and reply router stood in. The agent answers that the case's
    instrument failed, so one task is sent and the replay completes."""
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
        reply_router=reply_router, memory_store=store, squad_profile=_profile(envelope["role"])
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


async def test_a_role_no_agent_of_the_deploys_profile_serves_is_refused_before_anything_is_sent(
    reply_router,
):
    envelope = await _captured_envelope()
    store, _other_runner, _agent = await _world(envelope)
    queue = reply_router.bind(AsyncMock())
    state = SimpleNamespace(
        reply_router=reply_router, memory_store=store, squad_profile=_profile("qa")
    )
    runner = _replay_runner(
        state, SimpleNamespace(task_timeout_seconds=lambda: 5.0), queue, _Cycles(envelope)
    )

    with pytest.raises(ReplayPlanRefused, match=f"no agent serves role {envelope['role']}"):
        await runner.start(envelope["project_id"], "admin", _request(envelope, rubric=HELD_RUBRIC))

    assert await store.list_replays(envelope["project_id"]) == []
    assert reply_router.registered == []
