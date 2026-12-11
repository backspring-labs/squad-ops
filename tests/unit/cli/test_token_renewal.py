"""The CLI renews its token when the API refuses it, once, and sends the request again (#3546).

An access token lasts minutes. The client read its token once, when it was built, so a command
that outlived it ended "authentication failed" with a refresh token unused in the cache. These
enter at ``APIClient``, as a command does, with the token in the cache file and the API and the
identity provider's refresh as the only fakes.
"""

from __future__ import annotations

import json
import time

import httpx
import pytest

from squadops.cli import exit_codes
from squadops.cli.auth import CachedToken, load_cached_token, save_token
from squadops.cli.client import APIClient, CLIError
from squadops.cli.config import CLIConfig

_EXPIRED_BODY = {
    "detail": {"error": {"code": "TOKEN_EXPIRED", "message": "expired", "details": None}}
}


def _cached(access: str, refresh: str | None = "refresh-1") -> CachedToken:
    return CachedToken(
        access_token=access,
        refresh_token=refresh,
        # Not expired by the CLI's own clock: the API is what says so.
        expires_at=time.time() + 300,
        token_endpoint="http://idp.invalid/token",
        client_id="squadops-cli",
        grant_type="password",
    )


class _Api:
    """The runtime API: takes ``accepted`` tokens, answers every other one 401."""

    def __init__(self, accepted: set[str], refused_status: int = 401) -> None:
        self.accepted = accepted
        self.refused_status = refused_status
        self.seen: list[tuple[str, bytes]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        self.seen.append((token, request.content))
        if token in self.accepted:
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(self.refused_status, json=_EXPIRED_BODY)


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """Builds the client a command gets, over ``api``, with ``refreshed`` as the identity
    provider's answer to a refresh (``None``: refused). Returns the client and the refresh log."""
    monkeypatch.delenv("SQUADOPS_TOKEN", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    real_client = httpx.Client

    def build(api: _Api, refreshed: CachedToken | None) -> tuple[APIClient, list[str]]:
        refreshes: list[str] = []

        def refresh(token: CachedToken) -> CachedToken | None:
            refreshes.append(token.access_token)
            return refreshed

        monkeypatch.setattr("squadops.cli.config.refresh_access_token", refresh)
        monkeypatch.setattr(
            "squadops.cli.client.httpx.Client",
            lambda **kwargs: real_client(transport=httpx.MockTransport(api), **kwargs),
        )
        return APIClient(CLIConfig()), refreshes

    return build


def test_a_refused_token_is_renewed_and_the_same_request_is_sent_again(cli):
    save_token(_cached("old"))
    api = _Api(accepted={"new"})
    client, refreshes = cli(api, _cached("new", refresh="refresh-2"))

    answer = client.post("/api/v1/things", json={"name": "x"})

    assert answer == {"ok": True}
    assert [token for token, _ in api.seen] == ["old", "new"]
    assert [json.loads(body) for _, body in api.seen] == [{"name": "x"}, {"name": "x"}]
    assert refreshes == ["old"]
    # The next command starts from the renewed token, and its refresh token.
    cached = load_cached_token()
    assert (cached.access_token, cached.refresh_token) == ("new", "refresh-2")


def test_later_requests_of_the_same_command_use_the_renewed_token(cli):
    save_token(_cached("old"))
    api = _Api(accepted={"new"})
    client, refreshes = cli(api, _cached("new"))

    client.get("/api/v1/things")
    client.get("/api/v1/things")

    assert [token for token, _ in api.seen] == ["old", "new", "new"]
    assert refreshes == ["old"]


@pytest.mark.parametrize(
    ("refreshed", "sends"),
    [
        (None, ["old"]),  # the session reached its limit: the refresh is refused
        (_cached("still-refused"), ["old", "still-refused"]),  # renewed, and refused again
    ],
    ids=["refresh-refused", "renewed-token-refused"],
)
def test_a_token_that_cant_be_renewed_ends_as_an_auth_error_after_one_try(cli, refreshed, sends):
    """Bug caught: a client that renews and resends until something gives."""
    save_token(_cached("old"))
    api = _Api(accepted=set())
    client, refreshes = cli(api, refreshed)

    with pytest.raises(CLIError) as refusal:
        client.get("/api/v1/things")

    assert refusal.value.exit_code == exit_codes.AUTH_ERROR
    assert [token for token, _ in api.seen] == sends
    assert refreshes == ["old"]


def test_a_token_from_the_environment_is_never_renewed(cli, monkeypatch):
    """Only the cached token has a refresh token beside it. Bug caught: a 401 on an operator's
    own ``SQUADOPS_TOKEN`` answered by quietly swapping in whoever last ran ``squadops login``."""
    save_token(_cached("cached"))
    monkeypatch.setenv("SQUADOPS_TOKEN", "from-env")
    api = _Api(accepted={"new"})
    client, refreshes = cli(api, _cached("new"))

    with pytest.raises(CLIError) as refusal:
        client.get("/api/v1/things")

    assert refusal.value.exit_code == exit_codes.AUTH_ERROR
    assert [token for token, _ in api.seen] == ["from-env"]
    assert refreshes == []
    assert load_cached_token().access_token == "cached"


def test_a_403_is_not_a_reason_to_renew(cli):
    """A 403 says the identity lacks a scope: a new token of the same identity lacks it too."""
    save_token(_cached("old"))
    api = _Api(accepted=set(), refused_status=403)
    client, refreshes = cli(api, _cached("new"))

    with pytest.raises(CLIError):
        client.get("/api/v1/things")

    assert [token for token, _ in api.seen] == ["old"]
    assert refreshes == []


def test_an_upload_sends_its_file_again_from_the_start(cli, tmp_path):
    """Bug caught: the second send reading an already-read file handle and uploading nothing."""
    save_token(_cached("old"))
    api = _Api(accepted={"new"})
    client, _ = cli(api, _cached("new"))
    artifact = tmp_path / "notes.txt"
    artifact.write_bytes(b"the file's bytes")

    assert client.upload("/api/v1/artifacts", artifact, {"kind": "note"}) == {"ok": True}

    assert [token for token, _ in api.seen] == ["old", "new"]
    assert all(b"the file's bytes" in body for _, body in api.seen)


def test_a_download_is_renewed_too(cli):
    save_token(_cached("old"))
    api = _Api(accepted={"new"})
    client, _ = cli(api, _cached("new"))

    content, _name = client.download("/api/v1/artifacts/a1/download")

    assert json.loads(content) == {"ok": True}
    assert [token for token, _ in api.seen] == ["old", "new"]
