"""Tests for chat API routes (SIP-0085 Phase 3).

Tests route logic, validation, and durability semantics using mock deps.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from adapters.comms.a2a_client import A2AClientAdapter
from adapters.comms.a2a_server import A2AServerAdapter, AgentCardConfig, build_agent_card
from adapters.comms.chat_executor import ChatAgentExecutor
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.chat import routes as chat_routes_mod
from squadops.api.routes.chat.routes import agents_router, router
from squadops.comms.models import ChatMessage, ChatSession, SessionNotFoundError
from squadops.config.schema import ChatConfig

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

_DEFAULT_AGENT = {
    "id": "comms-agent",
    "display_name": "Joi",
    "description": "Communications",
    "a2a_messaging_enabled": True,
    "a2a_port": 8080,
    "a2a_host": "localhost",
}


def _now():
    return datetime.now(UTC)


def _setup_app(
    all_agents: dict | None = None,
    messaging_agents: dict | None = None,
    chat_repo: object | None = None,
    a2a_client: object | None = None,
    chat_cache: object | None = None,
    chat_config: ChatConfig | None = None,
):
    """Build a test FastAPI app with chat routes and mock deps."""
    app = FastAPI()
    # #2175: the history bound is read from the app's config, as the runtime holds it.
    app.state.config = SimpleNamespace(comms=SimpleNamespace(chat=chat_config or ChatConfig()))
    app.include_router(router)
    app.include_router(agents_router)
    register_domain_error_handlers(app)  # as the runtime does (#576)

    # #1448: the chat ports are the app's own, on its state — nothing process-wide to restore.
    app.state.chat_repo = chat_repo or _make_chat_repo()
    app.state.chat_cache = chat_cache
    app.state.a2a_client = a2a_client or _make_a2a_client()

    default_all = {"comms-agent": _DEFAULT_AGENT}
    default_msg = {"comms-agent": _DEFAULT_AGENT}

    app.state.all_agents = all_agents if all_agents is not None else default_all
    app.state.messaging_agents = messaging_agents if messaging_agents is not None else default_msg

    return app, ()


def _teardown(originals):
    """Nothing to restore: the ports lived on the test's own app (#1448)."""


def _history_request(*, chat_cache, chat_repo):
    """A request whose app holds the chat ports ``_load_history`` reads (#1448)."""
    from types import SimpleNamespace

    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(chat_cache=chat_cache, chat_repo=chat_repo))
    )


def _make_chat_repo():
    """Build a mock ChatRepository."""
    repo = AsyncMock()
    repo.create_session = AsyncMock()
    repo.get_session = AsyncMock(
        return_value=ChatSession(
            session_id="s1",
            agent_id="comms-agent",
            user_id="anonymous",
            started_at=_now(),
        )
    )
    repo.store_message = AsyncMock(side_effect=lambda m: m)
    repo.get_session_messages = AsyncMock(return_value=[])
    repo.list_sessions = AsyncMock(return_value=[])
    return repo


def _make_a2a_client():
    """Build a mock A2AClientAdapter that streams chunks."""

    async def fake_stream(base_url, message, **kwargs):
        yield "Hello"
        yield " there"

    client = MagicMock()
    client.send_message_stream = fake_stream
    return client


#: What an agent says of a turn it couldn't answer (``ChatAgentExecutor.execute``).
_FAILED = "I encountered an error processing your request."


def _client_of_an_agent(pieces: list[str], breaks: bool) -> A2AClientAdapter:
    """The runtime's own client, in front of an agent's own server and executor in this process. The
    agent's model says these pieces, and then breaks or doesn't."""

    async def chat_stream(_messages):
        for piece in pieces:
            yield piece
        if breaks:
            raise RuntimeError("the engine refused the call")

    prompts = SimpleNamespace(get_system_prompt=lambda _role: SimpleNamespace(content="You help."))
    ports = SimpleNamespace(
        prompt_service=prompts,
        llm=SimpleNamespace(chat_stream=chat_stream, default_model="a-model"),
        request_renderer=None,
        llm_observability=None,
    )
    server = A2AServerAdapter(
        agent_card=build_agent_card(AgentCardConfig("comms-agent", "Joi", "Communications", "1")),
        executor=ChatAgentExecutor(ports=ports, role_id="comms"),
    )
    client = A2AClientAdapter()
    client._client = httpx.AsyncClient(transport=httpx.ASGITransport(app=server._app.build()))
    return client


def _make_cache():
    """Build a mock ChatSessionCache."""
    cache = AsyncMock()
    cache.cache_message = AsyncMock()
    cache.get_messages = AsyncMock(return_value=None)
    cache.cache_session_meta = AsyncMock()
    cache.get_session_meta = AsyncMock(return_value=None)
    cache.invalidate_session = AsyncMock()
    return cache


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSendChatMessage:
    """POST /api/v1/chat/{agent_id} route."""

    def test_returns_streaming_response(self):
        """Successful POST returns SSE stream with text chunks."""
        app, originals = _setup_app()
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "hello"},
            )
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")

            # Parse SSE events
            events = [line for line in response.text.split("\n") if line.startswith("data:")]
            assert len(events) >= 2  # at least chunk events + done event

            # Verify session_id is in response header
            assert "x-session-id" in response.headers
        finally:
            _teardown(originals)

    def test_returns_404_for_unknown_agent(self):
        """Unknown agent_id returns 404 AGENT_NOT_FOUND."""
        app, originals = _setup_app()
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/chat/nonexistent-agent",
                json={"message": "hello"},
            )
            assert response.status_code == 404
            body = response.json()
            assert body["detail"]["error"]["code"] == "AGENT_NOT_FOUND"
        finally:
            _teardown(originals)

    def test_returns_400_for_disabled_agent(self):
        """Agent that exists but has messaging disabled returns 400."""
        neo_config = {
            "id": "neo",
            "display_name": "Neo",
            "description": "Developer",
            "a2a_messaging_enabled": False,
            "a2a_port": 8080,
            "a2a_host": "localhost",
        }
        # neo is in all_agents but NOT in messaging_agents
        app, originals = _setup_app(
            all_agents={"neo": neo_config},
            messaging_agents={},
        )
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/chat/neo",
                json={"message": "hello"},
            )
            assert response.status_code == 400
            body = response.json()
            assert body["detail"]["error"]["code"] == "MESSAGING_NOT_ENABLED"
        finally:
            _teardown(originals)

    def test_persists_user_message_to_postgres(self):
        """User message is stored via ChatRepository (P3-RC2)."""
        repo = _make_chat_repo()
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "test message"},
            )

            # Verify store_message called with user message
            assert repo.store_message.call_count >= 1
            first_call = repo.store_message.call_args_list[0]
            stored_msg = first_call[0][0]
            assert stored_msg.role == "user"
            assert stored_msg.content == "test message"
        finally:
            _teardown(originals)

    def test_creates_new_session_when_no_session_id(self):
        """Omitting session_id creates a new session in Postgres."""
        repo = _make_chat_repo()
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "hello"},
            )

            repo.create_session.assert_called_once()
            created = repo.create_session.call_args[0][0]
            assert created.agent_id == "comms-agent"
        finally:
            _teardown(originals)

    def test_reuses_existing_session(self):
        """Providing session_id reuses the session (no create)."""
        repo = _make_chat_repo()
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "follow-up", "session_id": "s1"},
            )

            repo.create_session.assert_not_called()
            repo.get_session.assert_called_once_with("s1")
        finally:
            _teardown(originals)

    def test_returns_404_for_invalid_session_id(self):
        """Providing a non-existent session_id returns 404."""
        repo = _make_chat_repo()
        repo.get_session = AsyncMock(side_effect=SessionNotFoundError("nope"))
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "hello", "session_id": "bad-session"},
            )
            assert response.status_code == 404
            body = response.json()
            assert body["detail"]["error"]["code"] == "SESSION_NOT_FOUND"
        finally:
            _teardown(originals)

    def test_agent_response_persist_failure_still_completes_stream(self):
        """Failed Postgres write on agent response logs error but stream completes (P3-RC2)."""
        repo = _make_chat_repo()
        # First call (user msg) succeeds; second call (agent response) fails
        call_count = 0

        async def fail_on_second(msg):
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                raise ConnectionError("Postgres connection lost")
            return msg

        repo.store_message = AsyncMock(side_effect=fail_on_second)
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "hello"},
            )
            # Stream completes despite persistence failure
            assert response.status_code == 200
            events = [line for line in response.text.split("\n") if line.startswith("data:")]
            # Should still have text chunks and done event
            done_events = [
                e for e in events if '"done": true' in e.lower() or '"done":true' in e.lower()
            ]
            assert len(done_events) == 1
        finally:
            _teardown(originals)

    @pytest.mark.parametrize(
        ("pieces", "breaks", "told", "ended", "stored"),
        [
            (["One ", "two."], False, "One two.", {"done": True}, ["hello", "One two."]),
            (["One "], True, "One ", {"error": _FAILED}, ["hello"]),
            ([], True, "", {"error": _FAILED}, ["hello"]),
        ],
        ids=["answered", "fails partway", "fails"],
    )
    def test_a_turn_through_the_agents_own_server(self, pieces, breaks, told, ended, stored):
        """#3737, wiring: from the route a person's message comes in by, through the runtime's
        client and the agent's server, to the executor, with a model stood in for. Bugs caught:
        every reply said and stored twice, since the agent's last event holds the whole of it
        again; and a failed turn that ends as done, with the failure stored as the reply."""
        repo = _make_chat_repo()
        app, _ = _setup_app(chat_repo=repo, a2a_client=_client_of_an_agent(pieces, breaks))

        response = TestClient(app).post("/api/v1/chat/comms-agent", json={"message": "hello"})

        events = [json.loads(x[5:]) for x in response.text.splitlines() if x.startswith("data:")]
        assert "".join(e["text"] for e in events if "text" in e) == told
        assert {k: v for k, v in events[-1].items() if k != "session_id"} == ended
        assert [m.args[0].content for m in repo.store_message.await_args_list] == stored

    def test_caches_user_message_to_redis_when_wired(self):
        """When Redis cache is wired, user message is cached best-effort."""
        cache = _make_cache()
        app, originals = _setup_app(chat_cache=cache)
        try:
            client = TestClient(app)
            client.post(
                "/api/v1/chat/comms-agent",
                json={"message": "hello"},
            )

            # cache_message called for user message (at minimum)
            assert cache.cache_message.call_count >= 1
            cached_msg = cache.cache_message.call_args_list[0][0][0]
            assert cached_msg.role == "user"
            assert cached_msg.content == "hello"
        finally:
            _teardown(originals)


class TestGetSessionMessages:
    """GET /api/v1/chat/sessions/{session_id}/messages route."""

    def test_returns_ordered_messages(self):
        """Messages returned in chronological order."""
        repo = _make_chat_repo()
        now = _now()
        repo.get_session_messages = AsyncMock(
            return_value=[
                ChatMessage(
                    message_id="m1",
                    session_id="s1",
                    role="user",
                    content="hello",
                    created_at=now,
                ),
                ChatMessage(
                    message_id="m2",
                    session_id="s1",
                    role="assistant",
                    content="hi there",
                    created_at=now,
                ),
            ]
        )
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            response = client.get("/api/v1/chat/sessions/s1/messages")

            assert response.status_code == 200
            messages = response.json()
            assert len(messages) == 2
            assert messages[0]["role"] == "user"
            assert messages[1]["role"] == "assistant"
            assert messages[1]["content"] == "hi there"
        finally:
            _teardown(originals)

    def test_returns_404_for_unknown_session(self):
        """Unknown session_id returns 404 with SESSION_NOT_FOUND code."""
        repo = _make_chat_repo()
        repo.get_session = AsyncMock(side_effect=SessionNotFoundError("nope"))
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            response = client.get("/api/v1/chat/sessions/bad-session/messages")
            assert response.status_code == 404
            body = response.json()
            assert body["detail"]["error"]["code"] == "SESSION_NOT_FOUND"
        finally:
            _teardown(originals)

    def test_db_error_is_not_masked_as_404(self):
        """A database connection error propagates, not masked as 404."""
        repo = _make_chat_repo()
        repo.get_session = AsyncMock(side_effect=ConnectionError("DB down"))
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app, raise_server_exceptions=False)
            response = client.get("/api/v1/chat/sessions/s1/messages")
            # Must NOT be 404 — DB errors are not session-not-found
            assert response.status_code == 500
        finally:
            _teardown(originals)


class TestListMessagingAgents:
    """GET /api/v1/agents/messaging route."""

    def test_returns_messaging_agents(self):
        """Returns only messaging-enabled agents."""
        app, originals = _setup_app()
        try:
            client = TestClient(app)
            response = client.get("/api/v1/agents/messaging")

            assert response.status_code == 200
            agents = response.json()
            assert len(agents) == 1
            assert agents[0]["agent_id"] == "comms-agent"
            assert agents[0]["display_name"] == "Joi"
            assert agents[0]["a2a_port"] == 8080
        finally:
            _teardown(originals)

    def test_returns_empty_list_when_none_enabled(self):
        """Empty list when no agents have messaging enabled."""
        app, originals = _setup_app(messaging_agents={})
        try:
            client = TestClient(app)
            response = client.get("/api/v1/agents/messaging")

            assert response.status_code == 200
            assert response.json() == []
        finally:
            _teardown(originals)


class TestListAgentSessions:
    """GET /api/v1/chat/{agent_id}/sessions route."""

    def test_returns_sessions_for_agent(self):
        """Returns sessions for the agent+user pair."""
        repo = _make_chat_repo()
        repo.list_sessions = AsyncMock(
            return_value=[
                ChatSession(
                    session_id="s1",
                    agent_id="comms-agent",
                    user_id="anonymous",
                    started_at=_now(),
                ),
            ]
        )
        app, originals = _setup_app(chat_repo=repo)
        try:
            client = TestClient(app)
            response = client.get("/api/v1/chat/comms-agent/sessions")

            assert response.status_code == 200
            sessions = response.json()
            assert len(sessions) == 1
            assert sessions[0]["session_id"] == "s1"
        finally:
            _teardown(originals)

    def test_returns_404_for_unknown_agent(self):
        """Unknown agent returns 404."""
        app, originals = _setup_app()
        try:
            client = TestClient(app)
            response = client.get("/api/v1/chat/nonexistent-agent/sessions")
            assert response.status_code == 404
        finally:
            _teardown(originals)

    def test_returns_400_for_disabled_agent_sessions(self):
        """Agent with messaging disabled returns 400 on session list."""
        neo_config = {
            "id": "neo",
            "display_name": "Neo",
            "description": "Developer",
            "a2a_messaging_enabled": False,
            "a2a_port": 8080,
            "a2a_host": "localhost",
        }
        app, originals = _setup_app(
            all_agents={"neo": neo_config},
            messaging_agents={},
        )
        try:
            client = TestClient(app)
            response = client.get("/api/v1/chat/neo/sessions")
            assert response.status_code == 400
            body = response.json()
            assert body["detail"]["error"]["code"] == "MESSAGING_NOT_ENABLED"
        finally:
            _teardown(originals)


class TestGetUserIdExtraction:
    """_get_user_id() extracts identity from request state."""

    def test_returns_user_id_from_auth_identity(self):
        """Authenticated request returns the identity's user_id."""
        request = MagicMock()
        identity = MagicMock()
        identity.user_id = "user-42"
        request.state.identity = identity

        result = chat_routes_mod._get_user_id(request)
        assert result == "user-42"

    def test_returns_anonymous_when_no_identity(self):
        """Missing auth identity returns 'anonymous' for dev mode."""
        request = MagicMock()
        request.state = MagicMock(spec=[])  # no identity attribute

        result = chat_routes_mod._get_user_id(request)
        assert result == "anonymous"


class TestPortGuards:
    """_get_chat_repo() and _get_a2a_client() guard against unconfigured ports."""

    def test_chat_repo_raises_when_not_configured(self):
        """RuntimeError raised when the app's ChatRepository slot is unset."""
        request = _history_request(chat_cache=None, chat_repo=None)
        with pytest.raises(RuntimeError, match="ChatRepository not configured"):
            chat_routes_mod._get_chat_repo(request)

    def test_a2a_client_raises_when_not_configured(self):
        """RuntimeError raised when the app's A2AClientAdapter slot is unset."""
        from types import SimpleNamespace

        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(a2a_client=None)))
        with pytest.raises(RuntimeError, match="A2AClientAdapter not configured"):
            chat_routes_mod._get_a2a_client(request)


class TestLoadHistory:
    """_load_history() Redis-first with Postgres fallback."""

    async def test_returns_from_redis_cache_on_hit(self):
        """Redis cache hit returns messages without hitting Postgres."""
        cache = _make_cache()
        cache.get_messages = AsyncMock(
            return_value=[
                {
                    "message_id": "m1",
                    "role": "user",
                    "content": "hi",
                    "created_at": "2025-01-01T00:00:00",
                },
                {
                    "message_id": "m2",
                    "role": "assistant",
                    "content": "hello",
                    "created_at": "2025-01-01T00:00:01",
                },
            ]
        )
        repo = _make_chat_repo()

        request = _history_request(chat_cache=cache, chat_repo=repo)

        history = await chat_routes_mod._load_history(request, "s1")

        assert len(history) == 2
        assert history[0] == {"role": "user", "content": "hi"}
        assert history[1] == {"role": "assistant", "content": "hello"}
        # Postgres should NOT have been called
        repo.get_session_messages.assert_not_called()

    async def test_falls_back_to_postgres_on_cache_miss(self):
        """Redis cache miss loads from Postgres and repopulates cache."""
        cache = _make_cache()
        cache.get_messages = AsyncMock(return_value=None)  # cache miss

        now = _now()
        repo = _make_chat_repo()
        repo.get_session_messages = AsyncMock(
            return_value=[
                ChatMessage(
                    message_id="m1",
                    session_id="s1",
                    role="user",
                    content="hello",
                    created_at=now,
                ),
            ]
        )

        request = _history_request(chat_cache=cache, chat_repo=repo)

        history = await chat_routes_mod._load_history(request, "s1")

        assert len(history) == 1
        assert history[0] == {"role": "user", "content": "hello"}
        # Postgres was called
        repo.get_session_messages.assert_called_once_with("s1")
        # Redis was repopulated
        cache.cache_message.assert_called_once()

    async def test_works_without_cache(self):
        """When no cache is configured, loads directly from Postgres."""
        repo = _make_chat_repo()
        repo.get_session_messages = AsyncMock(return_value=[])

        request = _history_request(chat_cache=None, chat_repo=repo)

        history = await chat_routes_mod._load_history(request, "s1")

        assert history == []
        repo.get_session_messages.assert_called_once_with("s1")


class TestChatErrors:
    """Error handler module produces correct HTTP responses."""

    @pytest.mark.parametrize(
        "error_cls,expected_status,expected_code",
        [
            (SessionNotFoundError, 404, "SESSION_NOT_FOUND"),
        ],
    )
    def test_handle_chat_error_maps_correctly(self, error_cls, expected_status, expected_code):
        """handle_chat_error maps domain errors to correct HTTP status and code."""
        from squadops.api.routes.chat.errors import handle_chat_error

        exc = handle_chat_error(error_cls("test"))
        assert exc.status_code == expected_status
        assert exc.detail["error"]["code"] == expected_code


# ---------------------------------------------------------------------------
# #2175: a session is its owner's, and a turn carries its session's history
# ---------------------------------------------------------------------------


def _session(user_id: str = "anonymous", agent_id: str = "comms-agent") -> ChatSession:
    return ChatSession(session_id="s1", agent_id=agent_id, user_id=user_id, started_at=_now())


def _message(role: str, content: str) -> ChatMessage:
    return ChatMessage(
        message_id=f"m-{content}", session_id="s1", role=role, content=content, created_at=_now()
    )


def _capturing_client() -> tuple[MagicMock, list[dict]]:
    """An A2A client that records what each turn sends."""
    sent: list[dict] = []

    async def stream(base_url, message, **kwargs):
        sent.append({"message": message, **kwargs})
        yield "ok"

    client = MagicMock()
    client.send_message_stream = stream
    return client, sent


def _resume(client: TestClient, message: str = "third"):
    return client.post("/api/v1/chat/comms-agent", json={"message": message, "session_id": "s1"})


class TestSessionOwnership:
    """T14 (#2175): a session id is not authorization."""

    @pytest.mark.parametrize(
        ("session", "call"),
        [
            (_session(user_id="user-a"), _resume),
            (_session(user_id="user-a"), lambda c: c.get("/api/v1/chat/sessions/s1/messages")),
            (_session(agent_id="other-agent"), _resume),
        ],
        ids=["another-user-resumes", "another-user-reads", "another-agents-session"],
    )
    def test_a_session_not_yours_is_refused_as_one_that_does_not_exist(self, session, call):
        """Bugs caught: another user's conversation replayed to the agent or returned to the
        caller by guessing its id; a session bound to one agent continued with another; or the
        refusal differing from a missing session's, which tells the caller the id exists."""
        repo = _make_chat_repo()
        repo.get_session = AsyncMock(return_value=session)
        a2a, sent = _capturing_client()
        missing = _make_chat_repo()
        missing.get_session = AsyncMock(side_effect=SessionNotFoundError("Session not found: s1"))

        refused = call(TestClient(_setup_app(chat_repo=repo, a2a_client=a2a)[0]))
        absent = call(TestClient(_setup_app(chat_repo=missing)[0]))

        assert (refused.status_code, refused.json()) == (absent.status_code, absent.json())
        assert absent.status_code == 404
        assert sent == []
        repo.get_session_messages.assert_not_awaited()


class TestTheTurnCarriesItsHistory:
    """SIP-0085 §4, §7, §9; #2175. Entered at ``POST /api/v1/chat/{agent_id}``, the route the
    console calls, and read at what reaches the A2A client."""

    def _send(self, repo, cache=None, config=None, message="third"):
        a2a, sent = _capturing_client()
        app, _ = _setup_app(chat_repo=repo, a2a_client=a2a, chat_cache=cache, chat_config=config)
        response = _resume(TestClient(app), message)
        return response, sent

    def test_the_owners_earlier_turns_reach_the_agent_in_order(self):
        """Bug caught: the agent answering every turn as the first (``_load_history`` was never
        called); or the current message replayed as history as well."""
        repo = _make_chat_repo()
        repo.get_session_messages = AsyncMock(
            return_value=[_message("user", "first"), _message("assistant", "second")]
        )

        response, sent = self._send(repo)

        assert response.status_code == 200
        assert [(s["message"], s["metadata"]) for s in sent] == [
            (
                "third",
                {
                    "history": [
                        {"role": "user", "content": "first"},
                        {"role": "assistant", "content": "second"},
                    ],
                    "history_dropped": 0,
                    "history_unavailable": False,
                },
            )
        ]

    def test_over_the_bound_the_oldest_turns_are_dropped_and_counted(self):
        """Bug caught: a long session sending its whole history, or cutting it silently."""
        repo = _make_chat_repo()
        repo.get_session_messages = AsyncMock(
            return_value=[_message("user", "a"), _message("assistant", "b"), _message("user", "c")]
        )

        _, sent = self._send(repo, config=ChatConfig(history_max_turns=2))

        assert sent[0]["metadata"]["history"] == [
            {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"},
        ]
        assert sent[0]["metadata"]["history_dropped"] == 1

    def test_after_the_cache_expires_the_history_comes_from_postgres(self):
        """Bug caught: a session resumed after Redis's expiry carried no history."""
        repo = _make_chat_repo()
        repo.get_session_messages = AsyncMock(return_value=[_message("user", "first")])
        cache = _make_cache()  # get_messages answers None: a miss

        _, sent = self._send(repo, cache=cache)

        assert sent[0]["metadata"]["history"] == [{"role": "user", "content": "first"}]
        repo.get_session.assert_awaited_once_with("s1")

    def test_a_history_read_that_fails_is_logged_and_the_turn_still_runs(self, caplog):
        """Bug caught: a failed history read failing the turn, or swallowed so the agent answers
        without its history and nobody knows."""
        repo = _make_chat_repo()
        repo.get_session_messages = AsyncMock(side_effect=RuntimeError("postgres down"))

        with caplog.at_level("WARNING", logger="squadops.api.routes.chat.routes"):
            response, sent = self._send(repo)

        assert response.status_code == 200
        assert sent[0]["metadata"] == {
            "history": [],
            "history_dropped": 0,
            "history_unavailable": True,
        }
        assert [r.levelname for r in caplog.records if "postgres down" in r.getMessage()] == [
            "WARNING"
        ]
