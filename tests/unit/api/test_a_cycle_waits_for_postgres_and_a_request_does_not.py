"""While Postgres or the sandbox is away a request is refused, and a cycle in progress waits (#3795,
#3803).

Entered at ``_init_cycle_subsystem``, the runtime's own wiring of its cycle ports, with a pool whose
server is away. Both used to read through one registry, so a cycle at its gate gave up after the
quick tries that suit a request. Its gate could still be ruled on, and no run followed.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import asyncpg
import httpx
import pytest

from squadops.api.runtime import main as runtime_main
from squadops.config.schema import AppConfig
from squadops.ports.sandbox import SandboxUnreachable

pytestmark = [pytest.mark.domain_api]


class _AwayPool:
    """A pool whose server refuses every connection, until the pool itself is closed."""

    def __init__(self) -> None:
        self.asked = 0
        self.closes_after = 10_000

    def acquire(self) -> _AwayPool:
        return self

    async def __aenter__(self):
        self.asked += 1
        if self.asked > self.closes_after + 100:
            pytest.fail("the closed pool is still asked for a connection")
        if self.asked > self.closes_after:
            raise asyncpg.InterfaceError("pool is closed")
        raise ConnectionRefusedError("the server is away")

    async def __aexit__(self, *_exc: object) -> bool:
        return False


async def _composed(
    monkeypatch, tmp_path, *, registry: str, pool: _AwayPool, sandbox: str = "none"
):
    """The state that the runtime's own wiring leaves, over ``pool``."""
    from tests.unit.cli.test_integration import _test_config

    settings = _test_config().model_dump(exclude_unset=True)
    settings["cycles"]["registry_provider"] = registry
    config = AppConfig.model_validate(
        {
            **settings,
            "sandbox_client": {
                "provider": sandbox,
                "service_url": "http://sandbox.invalid:8002",
                "service_token": "test-token",
            },
            "dispatch": {"task_timeout": 1800},
        }
    )
    monkeypatch.chdir(tmp_path)  # the artifact vault stands in the working directory
    # The one step of the wiring that has to read the database, and refuses to start without it.
    monkeypatch.setattr(runtime_main, "_cut_over_project_registry", AsyncMock())
    state = runtime_main.create_app(config).state
    runtime_main._init_memory(state, config, pool)
    await runtime_main._init_cycle_subsystem(state, config, pool)
    return state


async def test_while_postgres_is_away_a_request_is_refused_and_a_cycle_goes_on_asking(
    monkeypatch, tmp_path
):
    """Bugs caught: the executor handed the registry that requests read, so a restart of Postgres
    ends each cycle at its gate; or the requests handed the executor's, so a caller hangs until
    Postgres is back instead of being told."""
    pool = _AwayPool()
    state = await _composed(monkeypatch, tmp_path, registry="postgres", pool=pool)
    at_once = asyncio.sleep
    monkeypatch.setattr("adapters.persistence.transient.asyncio.sleep", lambda _seconds: at_once(0))

    pool.asked = 0
    with pytest.raises(ConnectionRefusedError):
        await state.cycle_registry.get_cycle("cyc_1")
    by_the_request = pool.asked

    pool.asked, pool.closes_after = 0, 200
    with pytest.raises(asyncpg.InterfaceError, match="pool is closed"):
        await state.flow_executor.execute_cycle("cyc_1", "run_1")

    assert by_the_request == 3
    assert pool.asked > 200


async def test_on_the_memory_store_the_executor_reads_what_the_requests_wrote(
    monkeypatch, tmp_path
):
    """Bug caught: a second memory registry made for the executor, so no cycle that a request
    creates is ever found by what runs it."""
    state = await _composed(monkeypatch, tmp_path, registry="memory", pool=_AwayPool())

    assert state.flow_executor._cycle_registry is state.cycle_registry


async def test_while_the_sandbox_is_away_a_request_is_refused_and_a_cycle_waits(
    monkeypatch, tmp_path
):
    """#3803, the same two for the sandbox service. Bugs caught: the executor handed the client that
    refuses at once, so a restart of the service ends a finished build as the squad's failure; or
    the requests handed the executor's, so a baseline capture hangs for fifteen minutes."""
    asked: list[str] = []

    async def refused(self, method, url, **_request):
        asked.append(method)
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx.AsyncClient, "request", refused)
    monkeypatch.setattr("squadops.core.absence.ASK_AGAIN_SECONDS", 0.001)
    monkeypatch.setattr("adapters.sandbox.http_client.GIVE_UP_SECONDS", 0.05)
    state = await _composed(
        monkeypatch, tmp_path, registry="memory", pool=_AwayPool(), sandbox="http"
    )

    with pytest.raises(SandboxUnreachable):
        await state.sandbox_client.release_workspace("cyc_1")
    by_the_request, asked[:] = len(asked), []
    with pytest.raises(SandboxUnreachable, match="away for"):
        await state.flow_executor._sandbox.release_workspace("cyc_1")

    assert by_the_request == 1
    assert len(asked) > 1
