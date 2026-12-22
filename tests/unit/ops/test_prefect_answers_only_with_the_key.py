"""Prefect's server answers only a caller that presents the deploy's key (#3642).

Prefect 2 has no credential to ask for, so ``infra/prefect/require_credential.py`` stands in front
of it in the server's own process. What these catch: a request that reaches Prefect without the
key, a kind of request the check forgot (a socket, a second header), and a server that starts
serving with no key at all.
"""

from __future__ import annotations

import base64
import importlib.util
import sys
import types
from pathlib import Path

import httpx
import pytest

_PATH = Path(__file__).resolve().parents[3] / "infra" / "prefect" / "require_credential.py"
_spec = importlib.util.spec_from_file_location("require_credential", _PATH)
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

KEY = "a-key-only-this-test-knows"


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


class Prefect:
    """The server behind the check: it says what reached it."""

    def __init__(self) -> None:
        self.reached: list[tuple[str, str]] = []

    async def __call__(self, scope, receive, send) -> None:
        self.reached.append((scope["type"], scope.get("path", "")))
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"task logs"})


async def _ask(prefect: Prefect, method: str, path: str, headers=()) -> httpx.Response:
    transport = httpx.ASGITransport(app=rc.RequireCredential(prefect, KEY))
    async with httpx.AsyncClient(transport=transport, base_url="http://prefect:4200") as client:
        return await client.request(method, path, headers=list(headers))


@pytest.mark.parametrize(
    "authorization",
    [f"Bearer {KEY}", f"bearer {KEY}", _basic("anyone", KEY), _basic("", KEY)],
    ids=["a service", "lower case", "a browser", "a browser, no name"],
)
async def test_a_caller_with_the_key_reaches_prefect(authorization):
    prefect = Prefect()

    answer = await _ask(prefect, "POST", "/api/logs/filter", [("Authorization", authorization)])

    assert (answer.status_code, answer.text) == (200, "task logs")
    assert prefect.reached == [("http", "/api/logs/filter")]


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [("Authorization", "")],
        [("Authorization", KEY)],
        [("Authorization", "Bearer ")],
        [("Authorization", "Bearer wrong")],
        [("Authorization", f"Bearer {KEY}x")],
        [("Authorization", f"Token {KEY}")],
        [("Authorization", _basic(KEY, ""))],
        [("Authorization", _basic("anyone", "wrong"))],
        [("Authorization", "Basic not-base64!")],
        [("Authorization", "Basic " + base64.b64encode(KEY.encode()).decode())],
        [("Authorization", "Bearer wrong"), ("Authorization", f"Bearer {KEY}")],
        [("X-Api-Key", KEY)],
    ],
    ids=[
        "none",
        "empty",
        "no scheme",
        "empty bearer",
        "wrong key",
        "longer key",
        "another scheme",
        "the key as the user name",
        "wrong password",
        "not base64",
        "no colon",
        "two headers",
        "another header",
    ],
)
async def test_any_other_caller_is_refused_and_never_reaches_prefect(headers):
    prefect = Prefect()

    answer = await _ask(prefect, "POST", "/api/logs/filter", headers)

    assert answer.status_code == 401
    # What makes a browser ask a person for the key, rather than show an error.
    assert answer.headers["www-authenticate"].startswith("Basic ")
    assert KEY not in answer.text
    assert prefect.reached == []


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "/api/health", 200),
        ("POST", "/api/health", 401),
        ("GET", "/api/health/", 401),
        ("GET", "/api/healthz", 401),
        ("GET", "/", 401),
        ("GET", "/ui-settings", 401),
        ("GET", "/docs", 401),
        ("GET", "/openapi.json", 401),
        ("OPTIONS", "/api/logs/filter", 401),
    ],
)
async def test_only_the_health_check_is_open(method, path, status):
    """Bug caught: an exception written as a prefix, which opens every path that starts with it."""
    prefect = Prefect()

    assert (await _ask(prefect, method, path)).status_code == status
    assert len(prefect.reached) == (status == 200)


@pytest.mark.parametrize(
    ("headers", "sent", "reached"),
    [
        ([], [{"type": "websocket.close", "code": 1008}], []),
        ([(b"authorization", f"Bearer {KEY}".encode())], [], ["websocket"]),
    ],
    ids=["no key", "the key"],
)
async def test_a_socket_is_asked_for_the_key_too(headers, sent, reached):
    """Bug caught: a check written for requests alone. Prefect serves task runs over a socket."""
    prefect, answers = Prefect(), []

    async def send(message):
        answers.append(message)

    scope = {
        "type": "websocket",
        "path": "/api/task_runs/subscriptions/scheduled",
        "headers": headers,
    }
    await rc.RequireCredential(prefect, KEY)(scope, None, send)

    assert answers == sent
    assert [kind for kind, _ in prefect.reached] == reached


async def test_the_servers_own_start_and_stop_reach_prefect():
    """Bug caught: a refused lifespan. Prefect would serve with its migrations not applied and its
    scheduler and cleanup services not running."""
    prefect = Prefect()

    await rc.RequireCredential(prefect, KEY)({"type": "lifespan"}, None, None)

    assert prefect.reached == [("lifespan", "")]


@pytest.fixture()
def _prefect_installed(monkeypatch):
    """Prefect's own ``create_app``, as the image has it, and what it returned."""
    built = Prefect()
    server = types.ModuleType("prefect.server.api.server")
    server.create_app = lambda: built
    for name in ("prefect", "prefect.server", "prefect.server.api"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "prefect.server.api.server", server)
    return built


async def test_the_served_application_reads_the_mounted_key(
    tmp_path, monkeypatch, _prefect_installed
):
    """Entered at ``create_app``, which is what uvicorn calls. The file ends in a newline, as one
    written by hand does."""
    monkeypatch.setattr(rc, "KEY_FILE", tmp_path / "prefect_api_key")
    rc.KEY_FILE.write_text(f"{KEY}\n")

    transport = httpx.ASGITransport(app=rc.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://prefect:4200") as client:
        refused = await client.get("/api/version")
        answered = await client.get("/api/version", headers={"Authorization": f"Bearer {KEY}"})

    assert (refused.status_code, answered.status_code) == (401, 200)
    assert _prefect_installed.reached == [("http", "/api/version")]


@pytest.mark.parametrize("held", [None, "", "\n"], ids=["no file", "empty", "blank"])
def test_with_no_key_nothing_is_served(held, tmp_path, monkeypatch, _prefect_installed):
    """Bug caught: a missing secret read as an empty key, which an empty password would match."""
    monkeypatch.setattr(rc, "KEY_FILE", tmp_path / "prefect_api_key")
    if held is not None:
        rc.KEY_FILE.write_text(held)

    with pytest.raises((FileNotFoundError, ValueError), match="prefect_api_key"):
        rc.create_app()


def test_the_check_itself_refuses_an_empty_key():
    """Edge: an empty password would otherwise equal the key, and open the server to anyone."""
    with pytest.raises(ValueError, match="no key was given"):
        rc.RequireCredential(Prefect(), "")
