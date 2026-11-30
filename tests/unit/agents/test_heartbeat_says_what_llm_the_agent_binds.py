"""An agent's heartbeat says which LLM its own port binds and which models it lists (#3261).

Bug class guarded: a cycle's model check read only the runtime's LLM port, while each agent binds
its own from its container's configuration. The agent's own listing has to travel from its port to
the row a cycle's creation reads, and an agent that couldn't list has to arrive as unlisted, never
as an empty list (which would block every model).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI

from adapters.cycles.memory_deploy_registry import MemoryDeployRegistry
from adapters.observability.healthcheck_http import HealthCheckHttpReporter
from squadops.api.routes import agent_status
from squadops.api.runtime.health_checker import HealthChecker
from squadops.cycles.agent_llm import AgentLLMReport
from squadops.llm.models import ModelInfo

pytestmark = pytest.mark.domain_agents


def _pool() -> tuple[MagicMock, AsyncMock]:
    conn = AsyncMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value = conn
    return pool, conn


def _checker(pool) -> HealthChecker:
    config = MagicMock()
    config.agent.heartbeat_timeout_window = 90
    return HealthChecker(pg_pool=pool, config=config, deploy_registry=MemoryDeployRegistry())


class _Port:
    def __init__(self, listing=None, *, lists=True, raises=None):
        self.listing, self.lists, self.raises, self.calls = listing or [], lists, raises, 0

    def supports(self, capability):
        return self.lists

    async def list_available_models(self):
        self.calls += 1
        if self.raises:
            raise self.raises
        return [ModelInfo(name=n) for n in self.listing]


def _runner(reporter, port, url="http://user:secret@tensorfold:8080/v1?k=x"):
    from squadops.agents.entrypoint import AgentRunner

    runner = AgentRunner.__new__(AgentRunner)
    runner.agent_id = "neo"
    runner._lifecycle_state = "READY"
    runner._heartbeat_reporter = reporter
    runner._shutdown_event = asyncio.Event()
    runner._config = SimpleNamespace(
        remote_execution=SimpleNamespace(provider="none"),
        llm=SimpleNamespace(provider="tensorfold", url=url),
    )
    runner._llm_port = port
    return runner


@pytest.mark.parametrize(
    ("port", "models", "error"),
    [
        (_Port(["scripted", "qwen3.8:27b"]), ["qwen3.8:27b", "scripted"], None),
        (_Port(raises=httpx.ConnectError("refused")), None, "ConnectError: refused"),
        (_Port(lists=False), None, "its provider lists no models"),
    ],
    ids=["listed", "unreachable", "no-listing"],
)
async def test_what_the_agents_own_port_lists_reaches_its_status_row(port, models, error):
    """Wiring, entered at the agent's ``_send_heartbeat``: the real reporter posts into the real
    route, and the real health checker writes the row. Bug caught: the endpoint's credentials
    stored, or a failed listing stored as an empty list."""
    pool, conn = _pool()
    checker = _checker(pool)
    checker._update_runtime_state_heartbeat = AsyncMock()
    app = FastAPI()
    app.include_router(agent_status.router)
    into_the_app = httpx.ASGITransport(app=app)
    real_client = httpx.AsyncClient

    with (
        patch.object(agent_status, "_get_health_checker", return_value=checker),
        patch(
            "adapters.observability.healthcheck_http.httpx.AsyncClient",
            side_effect=lambda **kw: real_client(transport=into_the_app, **kw),
        ),
    ):
        reporter = HealthCheckHttpReporter(base_url="http://runtime-api:8001", fail_silently=False)
        await _runner(reporter, port)._send_heartbeat()

    sql, *params = conn.execute.await_args.args
    assert "llm = $11::jsonb" in sql
    # The pool's codec encodes the object (adapters.persistence.pool). A JSON string passed here
    # was stored as a JSONB string scalar, which `llm->>'provider'` reads as nothing (#3261's
    # first deploy).
    assert params[10] == {
        "provider": "tensorfold",
        "endpoint": "http://tensorfold:8080/v1",
        "models": models,
        "listing_error": error,
    }


async def test_a_listing_is_kept_between_heartbeats_and_a_failed_one_asked_again():
    """Bug caught: every 30 s heartbeat asking the engine, or one failure reported for minutes."""
    reporter = AsyncMock()
    listed, failing = _Port(["qwen3.8:27b"]), _Port(raises=TimeoutError())

    for runner, port in (
        (_runner(reporter, listed), listed),
        (_runner(reporter, failing), failing),
    ):
        await runner._send_heartbeat()
        await runner._send_heartbeat()

    assert (listed.calls, failing.calls) == (1, 2)
    said = reporter.send_status.await_args.kwargs["llm"]
    assert said["models"] is None and "didn't answer within 5s" in said["listing_error"]


@pytest.mark.parametrize(
    ("stored", "age", "expected"),
    [
        (
            {
                "provider": "tensorfold",
                "endpoint": "http://tensorfold:8080",
                "models": ["qwen3.8:27b"],
                "listing_error": None,
            },
            5,
            ("tensorfold", ("qwen3.8:27b",), None, True),
        ),
        (
            {"provider": "ollama", "endpoint": None, "models": None, "listing_error": "refused"},
            3600,
            ("ollama", None, "refused", False),
        ),
        (None, 5, (None, None, None, True)),
        ("a JSON string, not an object", 5, (None, None, None, True)),
    ],
    ids=["listed", "unlisted-and-stale", "older-build", "not-an-object"],
)
async def test_the_runtime_reads_back_what_the_agent_last_said(stored, age, expected):
    """What a cycle's creation asks the health checker for. Bug caught: an unlisted agent read
    as listing nothing, or an agent built before the report read as having said something."""
    pool, conn = _pool()
    heard = datetime.utcnow() - timedelta(seconds=age)
    conn.fetchrow = AsyncMock(
        return_value={"llm": stored, "revision": "3f2a91c", "last_heartbeat": heard}
    )

    report = await _checker(pool).agent_llm("neo")

    assert (report.provider, report.models, report.listing_error, report.fresh) == expected
    assert (report.revision, report.reported_at) == ("3f2a91c", heard)
    assert isinstance(report, AgentLLMReport) and conn.fetchrow.await_args.args[1] == "neo"


async def test_an_agent_that_never_sent_a_heartbeat_has_no_report():
    pool, conn = _pool()
    conn.fetchrow = AsyncMock(return_value=None)

    assert await _checker(pool).agent_llm("neo") is None
