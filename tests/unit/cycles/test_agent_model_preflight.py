"""A cycle's model check reads each agent's own LLM port, not only the runtime's (#3261).

Bug class guarded: each agent binds its LLM adapter itself, from its own container's
configuration, and the model check read only the runtime's port. An agent built or recreated
with another endpoint, or left on an old one after an engine switch, passed creation and failed
at its first generation: #3235's shape, for remote execution, found again for the LLM.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from squadops.cycles.agent_llm import AgentLLMReport
from squadops.cycles.models import AgentProfileEntry, SquadProfile
from squadops.cycles.preflight import agent_model_decision

pytestmark = pytest.mark.domain_orchestration

AT = datetime(2026, 11, 29, 23, 0, tzinfo=UTC)


def _profile(*agents: tuple[str, str, bool]) -> SquadProfile:
    return SquadProfile(
        profile_id="full",
        name="Full",
        description="",
        version=1,
        agents=tuple(
            AgentProfileEntry(agent_id=a, role=a, model=m, enabled=e, serves_roles=(a,))
            for a, m, e in agents
        ),
        created_at=AT,
    )


def _said(models=("qwen3.8:27b", "scripted"), **over) -> AgentLLMReport:
    fields = {
        "provider": "tensorfold",
        "endpoint": "http://tensorfold:8080",
        "models": tuple(models) if models is not None else None,
        "listing_error": None,
        "revision": "3f2a91c",
        "reported_at": AT,
        "fresh": True,
    }
    return AgentLLMReport(**(fields | over))


def test_an_agent_whose_own_port_lacks_its_model_blocks_by_name():
    """Bug caught: the agent left on another engine passes because the runtime's port has it."""
    profile = _profile(("neo", "qwen3.8:27b", True), ("eve", "qwen3.8:27b", True))
    on_the_old_engine = _said(models=("qwen3.6:27b",), endpoint="http://ollama:11434")

    decision = agent_model_decision(profile, {"neo": _said(), "eve": on_the_old_engine})

    assert [f.code for f in decision.blocking] == ["agent_model_unavailable"]
    message = decision.blocking[0].message
    assert message.startswith("squad profile `full` gives agent eve model `qwen3.8:27b`")
    assert (
        "tensorfold at http://ollama:11434, build 3f2a91c, said at 2026-11-29 23:00:00Z" in message
    )
    assert "lists `qwen3.6:27b`" in message
    assert decision.warnings == ()


@pytest.mark.parametrize(
    ("model", "listed"),
    [("llama3.2", ("llama3.2:latest",)), ("qwen3.8:27b", ("scripted", "qwen3.8:27b"))],
    ids=["tagless-is-latest", "exact"],
)
def test_a_model_the_agents_own_port_lists_passes(model, listed):
    decision = agent_model_decision(_profile(("neo", model, True)), {"neo": _said(models=listed)})

    assert decision.blocking == () and decision.warnings == ()


@pytest.mark.parametrize(
    ("report", "says"),
    [
        (None, "agent neo has sent this runtime no heartbeat"),
        (
            _said(fresh=False),
            "agent neo isn't being heard from (it last said so with build 3f2a91c",
        ),
        (_said(provider=None), "agent neo doesn't say what LLM it binds"),
        (
            _said(models=None, listing_error="ConnectError: refused"),
            "couldn't list its models: ConnectError: refused",
        ),
    ],
    ids=["never-heard", "stale", "old-build", "unlisted"],
)
def test_an_agent_whose_report_cant_say_warns_and_allows(report, says):
    """SIP-0095 §6.2: missing evidence never blocks. Bug caught: a stale or unlisted report read
    as a definitive listing, blocking a cycle on evidence the agent never gave."""
    decision = agent_model_decision(_profile(("neo", "qwen3.8:27b", True)), {"neo": report})

    assert decision.blocking == ()
    assert [f.code for f in decision.warnings] == ["agent_model_unverifiable"]
    assert says in decision.warnings[0].message
    assert "`qwen3.8:27b`" in decision.warnings[0].message


def test_a_disabled_agent_is_not_checked():
    profile = _profile(("neo", "qwen3.8:27b", True), ("bob", "qwen3.8:27b", False))

    decision = agent_model_decision(profile, {"neo": _said()})

    assert decision.blocking == () and decision.warnings == ()
