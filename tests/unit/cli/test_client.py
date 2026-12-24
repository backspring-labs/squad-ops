"""
Unit tests for CLI API client (SIP-0065 D1, D4, D10).

Tests error-to-exit-code mapping, auth headers, injected client, User-Agent.
"""

from unittest.mock import MagicMock

import httpx
import pytest

from squadops.cli import exit_codes
from squadops.cli.client import APIClient, CLIError
from squadops.cli.config import CLIConfig

# =============================================================================
# Client construction (D10)
# =============================================================================


class TestAPIClientConstruction:
    """APIClient accepts injected httpx.Client (D10)."""

    def test_uses_injected_client(self):
        mock_client = MagicMock(spec=httpx.Client)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"ok": True}
        mock_client.request.return_value = mock_response
        api = APIClient(CLIConfig(), client=mock_client)
        result = api.get("/test")
        mock_client.request.assert_called_once()
        assert result == {"ok": True}

    def test_creates_own_client_when_none_injected(self, monkeypatch):
        monkeypatch.delenv("SQUADOPS_TOKEN", raising=False)
        api = APIClient(CLIConfig())
        # Should have created an httpx.Client internally
        assert isinstance(api._client, httpx.Client)
        api.close()

    def test_user_agent_header(self, monkeypatch):
        monkeypatch.delenv("SQUADOPS_TOKEN", raising=False)
        api = APIClient(CLIConfig())
        from squadops import __version__

        assert api._client.headers["user-agent"] == f"squadops-cli/{__version__}"
        api.close()

    def test_auth_header_when_token_provided(self, monkeypatch):
        monkeypatch.setenv("SQUADOPS_TOKEN", "test_token_123")
        api = APIClient(CLIConfig())
        assert api._client.headers["authorization"] == "Bearer test_token_123"
        api.close()

    def test_no_auth_header_when_no_token(self, monkeypatch):
        monkeypatch.delenv("SQUADOPS_TOKEN", raising=False)
        monkeypatch.setattr("squadops.cli.config.load_cached_token", lambda: None)
        api = APIClient(CLIConfig())
        assert "authorization" not in api._client.headers
        api.close()

    def test_token_flag_overrides_env(self, monkeypatch):
        monkeypatch.setenv("SQUADOPS_TOKEN", "env_token")
        api = APIClient(CLIConfig(), token_flag="flag_token")
        assert api._client.headers["authorization"] == "Bearer flag_token"
        api.close()


# =============================================================================
# Error-to-exit-code mapping
# =============================================================================


def _make_api_client_with_response(status_code, body=None, headers=None):
    """Create APIClient with a mock client that returns a fixed response."""
    mock_client = MagicMock(spec=httpx.Client)
    mock_response = MagicMock()
    mock_response.status_code = status_code
    mock_response.headers = headers or {}
    mock_response.text = ""
    if body is not None:
        mock_response.json.return_value = body
    else:
        mock_response.json.side_effect = Exception("no json")
        mock_response.text = "raw error text"
    mock_client.request.return_value = mock_response
    return APIClient(CLIConfig(), client=mock_client)


class TestErrorMapping:
    """HTTP status codes map to correct exit codes."""

    def test_401_maps_to_auth_error(self):
        api = _make_api_client_with_response(401, {"error": {"message": "invalid token"}})
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.AUTH_ERROR
        assert "authentication failed" in str(exc_info.value)

    def test_403_maps_to_auth_error(self):
        api = _make_api_client_with_response(403, {"error": {"message": "forbidden"}})
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.AUTH_ERROR

    def test_404_maps_to_not_found(self):
        api = _make_api_client_with_response(404, {"error": {"message": "project not found"}})
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.NOT_FOUND
        assert "not found" in str(exc_info.value)

    def test_409_maps_to_conflict(self):
        api = _make_api_client_with_response(
            409, {"error": {"message": "illegal state transition"}}
        )
        with pytest.raises(CLIError) as exc_info:
            api.post("/test")
        assert exc_info.value.exit_code == exit_codes.CONFLICT
        assert "conflict" in str(exc_info.value)

    def test_a_refusal_is_printed_with_its_code(self):
        """#3764. Bug caught: the message alone, when the pages that explain a refusal go by its
        code, so a reader who has the page can't find the row."""
        error = {"code": "SET_PROTECTED", "message": "nothing else is played", "details": None}
        api = _make_api_client_with_response(409, {"detail": {"error": error}})
        with pytest.raises(CLIError) as exc_info:
            api.post("/test")
        assert str(exc_info.value) == "Error: conflict — SET_PROTECTED: nothing else is played"

    def test_422_maps_to_validation_error(self):
        api = _make_api_client_with_response(
            422, {"error": {"message": "invalid field", "details": [{"loc": ["body"]}]}}
        )
        with pytest.raises(CLIError) as exc_info:
            api.post("/test")
        assert exc_info.value.exit_code == exit_codes.VALIDATION_ERROR
        assert "validation failed" in str(exc_info.value)

    def test_422_wrapped_detail_envelope_renders_the_message(self):
        """#319: cycle routes nest {"error": {...}} under FastAPI's `detail`. The
        actionable message (e.g. the SIP-0095 preflight's 'pull model X') must reach
        the operator, not get swallowed into an empty 'validation failed —'."""
        api = _make_api_client_with_response(
            422,
            {
                "detail": {
                    "error": {
                        "code": "PREFLIGHT_REJECTED",
                        "message": "requires model `qwen3.6:27b`",
                        "details": None,
                    }
                }
            },
        )
        with pytest.raises(CLIError) as exc_info:
            api.post("/test")
        assert exc_info.value.exit_code == exit_codes.VALIDATION_ERROR
        assert "requires model `qwen3.6:27b`" in str(exc_info.value)

    def test_plain_string_detail_still_renders(self):
        """#319: health/auth return {"detail": "<string>"} — that message must survive
        the unwrap unchanged, not regress to empty."""
        api = _make_api_client_with_response(404, {"detail": "resource missing"})
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert "resource missing" in str(exc_info.value)

    def test_413_maps_to_validation_error(self):
        api = _make_api_client_with_response(413)
        with pytest.raises(CLIError) as exc_info:
            api.post("/test")
        assert exc_info.value.exit_code == exit_codes.VALIDATION_ERROR
        assert "file too large" in str(exc_info.value)

    def test_500_maps_to_general_error(self):
        api = _make_api_client_with_response(500, {"error": {"message": "internal error"}})
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.GENERAL_ERROR

    def test_request_id_appended_to_message(self):
        api = _make_api_client_with_response(
            404,
            {"error": {"message": "not found"}},
            headers={"x-request-id": "req-abc-123"},
        )
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert "req-abc-123" in str(exc_info.value)

    def test_a_204_is_success_with_no_body(self):
        """#1976: a delete answers 204 with no body. Bug caught: the CLI reporting a delete it just
        made as an unexpected response, because it parsed every success as JSON."""
        api = _make_api_client_with_response(204, body=None)
        assert api.delete("/api/v1/models/qwen2.5:7b") == {}

    def test_json_parse_failure(self):
        api = _make_api_client_with_response(200, body=None)
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.GENERAL_ERROR
        assert "unexpected response" in str(exc_info.value)


# =============================================================================
# Network errors
# =============================================================================


class TestNetworkErrors:
    """Network errors map to exit code 20."""

    def test_connect_error(self):
        mock_client = MagicMock(spec=httpx.Client)
        mock_client.request.side_effect = httpx.ConnectError("connection refused")
        api = APIClient(CLIConfig(), client=mock_client)
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.NETWORK_ERROR
        assert "cannot reach" in str(exc_info.value)

    def test_timeout_error(self):
        mock_client = MagicMock(spec=httpx.Client)
        mock_client.request.side_effect = httpx.ReadTimeout("timed out")
        api = APIClient(CLIConfig(), client=mock_client)
        with pytest.raises(CLIError) as exc_info:
            api.get("/test")
        assert exc_info.value.exit_code == exit_codes.NETWORK_ERROR
        assert "timed out" in str(exc_info.value)


# =============================================================================
# A request's own bound, and a timeout said as what it is (#2605)
# =============================================================================


def _transport_client(handler) -> httpx.Client:
    """An httpx client built as ``APIClient`` builds its own, with the configured 30 s bound."""
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api", timeout=30)


@pytest.mark.parametrize(
    ("timeout", "read"),
    [(None, 30), (1800, 1800)],
    ids=["the-configured-bound", "the-requests-own"],
)
def test_a_requests_own_bound_reaches_the_transport(timeout, read):
    """#2605. Bug caught: a long request's bound accepted and dropped, so a baseline capture still
    gives up at the default 30 s while the server is running the product's checks."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.extensions["timeout"])
        return httpx.Response(201, json={"ok": True})

    api = APIClient(CLIConfig(timeout=30), client=_transport_client(handler))

    api.post("/api/v1/projects/p/baselines", json={"idempotency_key": "k"}, timeout=timeout)

    assert seen["read"] == read


@pytest.mark.parametrize(
    ("body", "tail"),
    [
        (
            {"idempotency_key": "cap-7"},
            "Resend it with --idempotency-key cap-7 to read its outcome",
        ),
        (None, "timed out after 1800s"),
    ],
    ids=["keyed", "unkeyed"],
)
def test_a_timed_out_request_says_the_cli_stopped_waiting_and_how_to_read_the_outcome(body, tail):
    """#2605. Bug caught: a timeout read as a failure while the server completes the request,
    with no word that resending the same key replays its outcome; or the message naming the
    default bound when the request had its own."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    api = APIClient(CLIConfig(timeout=30), client=_transport_client(handler))

    with pytest.raises(CLIError) as exc_info:
        api.post("/api/v1/projects/p/baselines", json=body, timeout=1800)

    assert exc_info.value.exit_code == exit_codes.NETWORK_ERROR
    assert str(exc_info.value).endswith(tail)
    assert "may still complete on the server" in str(exc_info.value) or body is None
