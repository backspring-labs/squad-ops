"""What calls Prefect presents the deploy's key, from the compose file to the request (#3642).

Entered where a service enters: compose's own environment through ``load_config``, then the
factories the runtime API and the agents call. The server is the deploy's own check
(``infra/prefect/require_credential.py``) over a stand-in for Prefect, so a caller that sends the
key in a form the check doesn't take fails here and not on a deploy.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import yaml

from adapters.cycles.memory_deploy_registry import MemoryDeployRegistry
from adapters.cycles.workflow_tracker_factory import create_workflow_tracker
from adapters.observability.log_forwarder import create_log_forwarder
from squadops.api.runtime.health_checker import HealthChecker
from squadops.config.loader import load_config
from squadops.telemetry.context import use_correlation_context
from squadops.telemetry.models import CorrelationContext
from tests.unit.config.test_loader_secrets_seam import _ENV, _Stub

ROOT = Path(__file__).resolve().parents[3]
KEY, PASSWORD = "the-deploys-prefect-key", "the-deploys-redis-password"
_FROM_COMPOSE = ("SQUADOPS__PREFECT__API_KEY", "SQUADOPS__COMMS__REDIS__URL")

_spec = importlib.util.spec_from_file_location(
    "require_credential", ROOT / "infra" / "prefect" / "require_credential.py"
)
_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_check)


class Prefect:
    """What the deploy's server answers, and the bodies it was sent."""

    ANSWERS = {"/api/flows/filter": [{"id": "flow-1"}], "/api/version": "0.8.4", "/api/logs/": {}}

    def __init__(self) -> None:
        self.received: dict[str, object] = {}

    async def __call__(self, scope, receive, send) -> None:
        body = (await receive())["body"]
        self.received[scope["path"]] = json.loads(body) if body else None
        answer = json.dumps(self.ANSWERS[scope["path"]]).encode()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": answer})


@pytest.fixture()
def prefect(monkeypatch) -> Prefect:
    server = Prefect()
    transport = httpx.ASGITransport(app=_check.RequireCredential(server, KEY))
    monkeypatch.setattr(
        httpx, "AsyncClient", functools.partial(httpx.AsyncClient, transport=transport)
    )
    return server


def _config(monkeypatch, service: str, key: str = KEY):
    """The configuration ``service`` loads, its two references resolved as its secrets hold them."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"][service]
    env = _ENV | {name: compose["environment"][name] for name in _FROM_COMPOSE}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    held = _Stub({"prefect_api_key": key, "redis_password": PASSWORD})
    return load_config(
        cli_overrides={"secrets": {"provider": "env"}}, secret_provider_factory=lambda _: held
    )


@pytest.fixture(autouse=True)
def _root_logger_as_it_was():
    before = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = before


@pytest.mark.parametrize("service", ["runtime-api", "neo"])
async def test_a_services_reports_reach_prefect(service, monkeypatch, prefect):
    """Bug caught: a factory that drops the key. Reports are best-effort, so every one is refused
    and nothing fails: the flow run is a placeholder and the task's log pane stays empty."""
    config = _config(monkeypatch, service)

    flow_id = await create_workflow_tracker(config.prefect).ensure_flow()
    forwarder = await create_log_forwarder(config.prefect)
    with use_correlation_context(
        CorrelationContext(cycle_id="c", flow_run_id="f", task_run_id="t")
    ):
        logging.getLogger("squadops.test").warning("a task's line")
    await forwarder.aclose()

    assert flow_id == "flow-1"
    assert [line["message"] for line in prefect.received["/api/logs/"]] == ["a task's line"]
    assert config.comms.redis.url == f"redis://:{PASSWORD}@redis:6379/0"


@pytest.mark.parametrize(
    ("key", "status", "version", "notes"),
    [
        (KEY, "online", "0.8.4", "API responding"),
        ("last-months-key", "offline", "Unknown", "Prefect refused this deploy's key (HTTP 401)"),
    ],
    ids=["the key", "a stale key"],
)
async def test_the_platform_reads_prefect_online_only_when_it_takes_the_key(
    key, status, version, notes, monkeypatch, prefect
):
    """Bug caught: the health read asking ``/health``, which the check leaves open. It read a server
    that refused everything the deploy sent it as online."""
    checker = HealthChecker(
        pg_pool=MagicMock(),
        config=_config(monkeypatch, "runtime-api", key),
        deploy_registry=MemoryDeployRegistry(),
    )

    read = await checker.check_prefect()

    assert (read["status"], read["version"]) == (status, version)
    assert notes in read["notes"]
    assert key not in str(read)


def test_with_no_key_no_header_is_sent():
    """Edge: a Prefect that asks for none is sent none, rather than an empty bearer token."""
    from squadops.config.schema import PrefectConfig

    assert PrefectConfig().request_headers() == {}
    assert PrefectConfig(api_key="k").request_headers() == {"Authorization": "Bearer k"}
