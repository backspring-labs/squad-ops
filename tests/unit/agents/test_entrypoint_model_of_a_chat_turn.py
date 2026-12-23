"""The model a chat turn asks for is the one the deploy's engine serves (#3680).

Wiring: the ports are the agent's own, built by ``AgentRunner._create_system`` from a deploy's
configuration, and the turn enters at ``ChatAgentExecutor.execute``, which the messaging server
hands each one to. What it asks for is read off the wire, in each engine's own dialect.

Bug caught: an agent's port took its default model from the agent's own entry, an Ollama name, over
the deploy's setting. The production engine refuses that name, so no chat turn had been answered
since the engine changed.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from adapters.comms.chat_executor import ChatAgentExecutor
from adapters.llm.script_positions import InProcessScriptPositions
from tests.unit.llm.conformance import (
    TENSORFOLD_KEY,
    TENSORFOLD_SERVED,
    _tensorfold,
    _tf_frames,
    wire,
)

pytestmark = [pytest.mark.domain_agents]

#: The model the agent's own entry names (``agents/instances/instances.yaml``): Ollama's name.
ITS_OWN = "llama3.1:8b"


def _config(provider: str, model: str | None, key: str | None):
    """The fields ``_create_ports`` reads, as a deploy on ``provider`` carries them."""
    return SimpleNamespace(
        llm=SimpleNamespace(
            provider=provider, url="http://engine:8080", timeout=5, api_key=key, model=model
        ),
        prompts=SimpleNamespace(asset_source_provider="filesystem"),
        telemetry=SimpleNamespace(backend="null", otlp_endpoint=None),
        langfuse=SimpleNamespace(enabled=False),
        tools=SimpleNamespace(filesystem=SimpleNamespace(provider="local")),
        remote_execution=SimpleNamespace(provider="none", wait_seconds=900, max_attempts=2),
        runtime_api_url="http://runtime-api:8001",
        auth=SimpleNamespace(agent_client=None, oidc=None),
        comms=SimpleNamespace(delivery=None),
    )


async def _agent(monkeypatch, config):
    from squadops.agents import entrypoint

    monkeypatch.setattr(
        entrypoint,
        "load_instance_config",
        lambda aid: {"id": aid, "role": "comms", "model": ITS_OWN},
    )
    monkeypatch.setattr("adapters.comms.factory.create_queue_adapter", lambda *a, **k: AsyncMock())
    monkeypatch.setattr("adapters.comms.factory.create_task_attempts", lambda *a, **k: None)
    monkeypatch.setattr(
        "adapters.llm.factory.create_script_positions", lambda comms: InProcessScriptPositions()
    )
    agent = entrypoint.AgentRunner(role="comms", agent_id="the-chat-agent")
    agent._config = config
    agent.system = await agent._create_system()
    return agent


class _Engine:
    """Either engine, answering in its own dialect, and the model each generation asked it for."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self._tensorfold = _tensorfold(_tf_frames())

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path in ("/v1/chat/completions", "/api/chat"):
            self.asked.append(json.loads(request.content)["model"])
        if request.url.path == "/api/chat":
            lines = [{"message": {"content": "Hello."}, "done": False}, {"done": True}]
            return httpx.Response(200, text="".join(json.dumps(line) + "\n" for line in lines))
        return self._tensorfold(request)


async def _turn(agent) -> str:
    """One chat turn through the executor; the state it ended in."""
    states = []
    queue = SimpleNamespace(enqueue_event=AsyncMock(side_effect=lambda e: states.append(e.status)))
    context = MagicMock(task_id="t1", context_id="c1", message=SimpleNamespace(metadata={}))
    context.get_user_input.return_value = "What is the squad doing?"
    await ChatAgentExecutor(ports=agent.system.ports, role_id="comms").execute(context, queue)
    return states[-1].state.value


@pytest.mark.parametrize(
    ("provider", "deploys", "key", "asked"),
    [
        # Production: the overlay names the served model with the provider, the URL and the key.
        ("tensorfold", TENSORFOLD_SERVED, TENSORFOLD_KEY, TENSORFOLD_SERVED),
        # Ollama: an agent's service sets none, and it serves whatever model it has pulled.
        ("ollama", None, None, ITS_OWN),
        ("ollama", "qwen2.5:7b", None, "qwen2.5:7b"),
    ],
)
async def test_a_chat_turn_asks_for_the_model_the_deploy_serves(
    monkeypatch, provider, deploys, key, asked
):
    engine = _Engine()
    with wire(engine):
        agent = await _agent(monkeypatch, _config(provider, deploys, key))
        assert await _turn(agent) == "completed"
    assert engine.asked == [asked]


async def test_the_agents_own_name_alone_is_refused_by_the_production_engine(monkeypatch):
    """What the deploy's setting is for: without it the turn fails before anything is sent."""
    engine = _Engine()
    with wire(engine):
        agent = await _agent(monkeypatch, _config("tensorfold", None, TENSORFOLD_KEY))
        assert await _turn(agent) == "failed"
    assert engine.asked == []


async def test_the_queues_chat_action_records_the_model_that_answered(monkeypatch):
    """Bug caught: the record of a reply named the agent's own model whichever one answered."""
    engine = _Engine()
    with wire(engine):
        agent = await _agent(monkeypatch, _config("tensorfold", TENSORFOLD_SERVED, TENSORFOLD_KEY))
        records = MagicMock()
        object.__setattr__(agent.system.ports, "llm_observability", records)
        agent._queue = AsyncMock()
        await agent._handle_chat_message(
            {"action": "comms.chat", "payload": {"message": "Hello?", "session_id": "s1"}}, {}
        )
    [recorded] = records.record_generation.call_args_list
    assert (engine.asked, recorded.args[1].model) == ([TENSORFOLD_SERVED], TENSORFOLD_SERVED)
