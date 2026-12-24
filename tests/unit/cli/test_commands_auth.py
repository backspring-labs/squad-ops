"""
Unit tests for CLI auth commands (login, logout, whoami).
"""

from __future__ import annotations

import json
import time
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from squadops.cli import exit_codes
from squadops.cli.auth import CachedToken, save_token
from squadops.cli.main import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolate_token_dir(tmp_path, monkeypatch):
    """Route all token I/O to tmp_path so tests are isolated."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


@pytest.fixture()
def saved_token(tmp_path):
    """Save a valid token and return it."""
    token = CachedToken(
        access_token="test_access",
        refresh_token="test_refresh",
        expires_at=time.time() + 300,
        token_endpoint="http://kc/token",
        client_id="squadops-cli",
        grant_type="password",
    )
    save_token(token)
    return token


# ---------------------------------------------------------------------------
# login
# ---------------------------------------------------------------------------


class TestLoginCommand:
    @patch("squadops.cli.commands.auth.password_login")
    def test_password_login_success(self, mock_login):
        mock_login.return_value = CachedToken(
            access_token="tok",
            refresh_token="ref",
            expires_at=time.time() + 300,
            token_endpoint="http://kc/token",
            client_id="squadops-cli",
            grant_type="password",
        )
        result = runner.invoke(app, ["login", "-u", "admin", "-p", "pass"])
        assert result.exit_code == 0
        assert "Login successful" in result.output
        mock_login.assert_called_once()

    @pytest.mark.parametrize(
        ("argv", "used"),
        [
            (["login", "-u", "admin"], "from-env"),
            (["login", "-u", "admin", "-p", "typed"], "typed"),
        ],
        ids=["the environment", "-p over the environment"],
    )
    @patch("squadops.cli.commands.auth.getpass.getpass")
    @patch("squadops.cli.commands.auth.password_login")
    def test_the_password_comes_from_the_environment_without_a_prompt(
        self, mock_login, mock_prompt, monkeypatch, argv, used
    ):
        """#2291: a script passes the password as SQUADOPS_PASSWORD, so it is never an argument
        `ps` shows or a failure quotes. Bug caught: the variable ignored, so a detached script
        blocks on a prompt it can't answer; or it overriding a password typed on purpose."""
        mock_login.return_value = CachedToken(
            access_token="tok",
            refresh_token="ref",
            expires_at=time.time() + 300,
            token_endpoint="http://kc/token",
            client_id="squadops-cli",
            grant_type="password",
        )
        monkeypatch.setenv("SQUADOPS_PASSWORD", "from-env")

        result = runner.invoke(app, argv)

        assert result.exit_code == 0
        assert mock_login.call_args.args[3] == used
        mock_prompt.assert_not_called()

    @patch("squadops.cli.commands.auth.client_credentials_login")
    def test_client_credentials_login_success(self, mock_login):
        mock_login.return_value = CachedToken(
            access_token="tok",
            refresh_token=None,
            expires_at=time.time() + 300,
            token_endpoint="http://kc/token",
            client_id="svc",
            grant_type="client_credentials",
        )
        result = runner.invoke(
            app,
            [
                "login",
                "--client-credentials",
                "--client-id",
                "svc",
                "--client-secret",
                "sec",
            ],
        )
        assert result.exit_code == 0
        assert "Login successful" in result.output

    def test_client_credentials_requires_secret(self, monkeypatch):
        monkeypatch.delenv("SQUADOPS_CLIENT_SECRET", raising=False)
        result = runner.invoke(app, ["login", "--client-credentials"])
        assert result.exit_code == exit_codes.GENERAL_ERROR
        assert "SQUADOPS_CLIENT_SECRET" in result.output

    @patch("squadops.cli.auth.httpx.post")
    def test_a_clients_secret_comes_from_the_environment(self, mock_post, monkeypatch):
        """#3764. Bug caught: the variable ignored, which leaves the argument that ps shows to every
        account on the host as the only way to give a client's secret."""
        mock_post.return_value = httpx.Response(
            200,
            json={"access_token": "tok", "expires_in": 600},
            request=httpx.Request("POST", "http://kc/token"),
        )
        monkeypatch.setenv("SQUADOPS_CLIENT_SECRET", "from-env")

        result = runner.invoke(app, ["login", "--client-credentials", "--client-id", "svc"])

        assert result.exit_code == 0, result.output
        assert mock_post.call_args.kwargs["data"]["client_secret"] == "from-env"

    def test_password_login_requires_username(self):
        result = runner.invoke(app, ["login"])
        assert result.exit_code == exit_codes.GENERAL_ERROR

    @patch("squadops.cli.commands.auth.password_login")
    def test_login_invalid_credentials(self, mock_login):
        mock_login.side_effect = httpx.HTTPStatusError(
            "401",
            request=httpx.Request("POST", "http://kc/token"),
            response=httpx.Response(401),
        )
        result = runner.invoke(app, ["login", "-u", "admin", "-p", "bad"])
        assert result.exit_code == exit_codes.AUTH_ERROR
        assert "invalid credentials" in result.output

    @pytest.mark.parametrize(
        ("status", "body", "printed"),
        [
            (
                400,
                '{"error": "invalid_grant", "error_description": "Account is not fully set up"}',
                "authentication failed (HTTP 400) — invalid_grant: Account is not fully set up",
            ),
            (404, '{"error": "Realm does not exist"}', "(HTTP 404) — Realm does not exist"),
            (
                401,
                '{"error": "invalid_client", "error_description": "Invalid client"}',
                "invalid credentials (HTTP 401) — invalid_client: Invalid client",
            ),
            (502, "<html>Bad gateway</html>", "authentication failed (HTTP 502)"),
            (404, '["not an identity provider"]', "authentication failed (HTTP 404)"),
            (404, '{"error": {"code": "ROUTE_NOT_FOUND"}}', "authentication failed (HTTP 404)"),
        ],
        ids=["no name", "no realm", "no client", "not JSON", "a list", "another server's error"],
    )
    @patch("squadops.cli.auth.httpx.post")
    def test_a_refused_sign_in_says_why_in_the_providers_words(
        self, mock_post, status, body, printed
    ):
        """#3764. Bugs caught: the reason dropped, so that an account made without a name reads as
        "HTTP 400" and nothing says what it lacks; and an answer that isn't an identity provider's,
        such as a proxy's page, ending the command in a traceback."""
        mock_post.return_value = httpx.Response(
            status, text=body, request=httpx.Request("POST", "http://kc/token")
        )
        result = runner.invoke(app, ["login", "-u", "reviewer", "-p", "pass"])

        assert result.exit_code == exit_codes.AUTH_ERROR
        assert " ".join(result.output.split()).endswith(printed)

    @patch("squadops.cli.commands.auth.password_login")
    def test_login_connection_refused(self, mock_login):
        mock_login.side_effect = httpx.ConnectError("refused")
        result = runner.invoke(app, ["login", "-u", "admin", "-p", "pass"])
        assert result.exit_code == exit_codes.NETWORK_ERROR

    @patch("squadops.cli.commands.auth.password_login")
    def test_login_timeout(self, mock_login):
        mock_login.side_effect = httpx.ReadTimeout("timeout")
        result = runner.invoke(app, ["login", "-u", "admin", "-p", "pass"])
        assert result.exit_code == exit_codes.NETWORK_ERROR

    @patch("squadops.cli.commands.auth.password_login")
    def test_login_json_output(self, mock_login):
        mock_login.return_value = CachedToken(
            access_token="tok",
            refresh_token="ref",
            expires_at=time.time() + 300,
            token_endpoint="http://kc/token",
            client_id="squadops-cli",
            grant_type="password",
        )
        result = runner.invoke(app, ["--json", "login", "-u", "admin", "-p", "pass"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["status"] == "authenticated"
        assert data["grant_type"] == "password"


# ---------------------------------------------------------------------------
# logout
# ---------------------------------------------------------------------------


class TestLogoutCommand:
    def test_logout_removes_token(self, saved_token):
        result = runner.invoke(app, ["logout"])
        assert result.exit_code == 0
        assert "Logged out" in result.output

    def test_logout_no_token(self):
        result = runner.invoke(app, ["logout"])
        assert result.exit_code == 0
        assert "No cached token" in result.output

    def test_logout_json_output(self, saved_token):
        result = runner.invoke(app, ["--json", "logout"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["status"] == "logged_out"
        assert data["token_removed"] is True


# ---------------------------------------------------------------------------
# auth whoami
# ---------------------------------------------------------------------------


class TestWhoamiCommand:
    def test_whoami_authenticated(self, saved_token):
        result = runner.invoke(app, ["auth", "whoami"])
        assert result.exit_code == 0
        assert "authenticated" in result.output

    def test_whoami_no_token(self):
        result = runner.invoke(app, ["auth", "whoami"])
        assert result.exit_code == exit_codes.AUTH_ERROR

    def test_whoami_expired_token(self):
        token = CachedToken(
            access_token="old",
            refresh_token=None,
            expires_at=time.time() - 100,
            token_endpoint="http://kc/token",
            client_id="cli",
            grant_type="password",
        )
        save_token(token)
        result = runner.invoke(app, ["auth", "whoami"])
        assert result.exit_code == exit_codes.AUTH_ERROR
        assert "expired" in result.output

    def test_whoami_json_output(self, saved_token):
        result = runner.invoke(app, ["--json", "auth", "whoami"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["status"] == "authenticated"
        assert data["grant_type"] == "password"
