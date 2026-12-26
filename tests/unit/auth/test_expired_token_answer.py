"""An expired token gets its own 401, apart from a token the API will never take (#3546).

Both read ``INVALID_TOKEN``, "Invalid or expired token". A client couldn't tell a lapse, which it
recovers from by taking a new token, from a refusal it should stop on. On 2026-12-08 a CLI token
lapsed in the middle of a release task and a lane read the database from a shell to go on.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from adapters.auth.keycloak.auth_adapter import KeycloakAuthAdapter
from adapters.remote_execution.http_worker_api import HttpWorkerApi
from squadops.api.middleware.auth import AuthMiddleware, RequestIDMiddleware, require_auth
from squadops.auth.models import (
    AuthUnavailableError,
    IdentityResolutionError,
    TokenExpiredError,
    TokenValidationError,
)
from squadops.remote_execution.workers import RuntimeUnreachable
from tests.unit.auth.test_keycloak_adapter import (
    ISSUER,
    _adapter,
    _make_claims,
    _Realm,
    _serving,
)

pytestmark = pytest.mark.auth

_EXPIRED = (
    "TOKEN_EXPIRED",
    "The access token has expired: take a new one and send the request again",
    'Bearer error="invalid_token", error_description="The access token expired"',
)
_INVALID = ("INVALID_TOKEN", "Invalid token", 'Bearer error="invalid_token"')


def _app(auth_port) -> TestClient:
    app = FastAPI()
    app.add_middleware(AuthMiddleware, auth_port=auth_port, provider="keycloak")
    app.add_middleware(RequestIDMiddleware)

    @app.get("/api/v1/things")
    async def things():
        return {"reached": True}

    return TestClient(app)


def _port_raising(exc: Exception) -> AsyncMock:
    port = AsyncMock()
    port.validate_token = AsyncMock(side_effect=exc)
    return port


def _answer(response) -> tuple[str, str, str]:
    error = response.json()["detail"]["error"]
    return error["code"], error["message"], response.headers["www-authenticate"]


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (TokenExpiredError("Token has expired"), _EXPIRED),
        (TokenValidationError("Token validation failed: bad signature"), _INVALID),
        (IdentityResolutionError("no roles"), _INVALID),
        (RuntimeError("anything else"), _INVALID),
    ],
)
def test_the_middleware_answers_an_expired_token_apart_from_every_other_refusal(raised, expected):
    response = _app(_port_raising(raised)).get(
        "/api/v1/things", headers={"Authorization": "Bearer t"}
    )

    assert response.status_code == 401
    assert _answer(response) == expected
    assert response.json()["detail"]["error"]["details"] is None
    assert response.headers["x-request-id"]


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (TokenExpiredError("Token has expired"), _EXPIRED),
        (TokenValidationError("bad"), _INVALID),
    ],
)
def test_a_routes_own_dependency_gives_the_same_two_answers(raised, expected):
    """``require_auth`` is the second place a token is validated. Bug caught: the dependency
    left answering one code for both while the middleware answers two."""
    app = FastAPI()
    port = _port_raising(raised)

    @app.get("/protected")
    async def protected(identity=Depends(require_auth(lambda: port))):  # noqa: B008
        return {"reached": True}

    response = TestClient(app).get("/protected", headers={"Authorization": "Bearer t"})

    assert response.status_code == 401
    assert _answer(response) == expected


def test_a_token_nobody_could_check_is_a_503_at_both_places_and_audited_as_an_error():
    """#3804. A 401 stops a client whose credential is good. Bugs caught: one of the two places
    left on 401; or the outage in the audit log as a caller denied."""
    port, audit = _port_raising(AuthUnavailableError("the keys couldn't be read")), MagicMock()
    app = FastAPI()
    app.add_middleware(AuthMiddleware, auth_port=port, provider="keycloak", audit_port=audit)
    app.add_middleware(RequestIDMiddleware)
    bare = FastAPI()

    @bare.get("/api/v1/things")
    async def things(identity=Depends(require_auth(lambda: port))):  # noqa: B008
        return {"reached": True}

    for served in (app, bare):
        response = TestClient(served).get("/api/v1/things", headers={"Authorization": "Bearer t"})
        error = response.json()["detail"]["error"]
        assert (response.status_code, error["code"]) == (503, "AUTH_UNAVAILABLE")
        assert "send the request again" in error["message"]
        assert "www-authenticate" not in response.headers
    [event] = [call.args[0] for call in audit.record.call_args_list]
    assert (event.action, event.result) == ("auth.token_rejected", "error")
    assert event.denial_reason == "the keys couldn't be read"


class TestTheWholePathFromASignedToken:
    """The wiring tests: a token the realm signed, through the identity adapter and the
    middleware, as a request reaches the runtime API."""

    @pytest.fixture(scope="class")
    def realm(self) -> _Realm:
        return _Realm()

    def test_a_token_past_its_lifetime_is_answered_as_expired(self, realm):
        token = realm.token(_make_claims(exp_offset=-600))

        response = _app(_adapter(realm)).get(
            "/api/v1/things", headers={"Authorization": f"Bearer {token}"}
        )

        assert response.status_code == 401
        assert _answer(response) == _EXPIRED

    async def test_a_worker_asks_again_while_the_sign_in_server_is_away(self, realm):
        """#3804, through the worker's own client. Bug caught: the answer read as a refusal, on
        which a worker ends and stops the play it is running."""
        adapter = KeycloakAuthAdapter(issuer_url=ISSUER, audience="squadops-runtime")
        _serving(adapter, realm.jwks).side_effect = httpx.ConnectError("refused")

        async def token() -> str:
            return realm.token(_make_claims())

        api = HttpWorkerApi(
            "http://runtime", token, transport=httpx.ASGITransport(app=_app(adapter).app)
        )

        with pytest.raises(RuntimeUnreachable, match="AUTH_UNAVAILABLE"):
            await api.claim("ses_1")

    def test_an_expired_token_signed_by_a_rotated_key_is_still_answered_as_expired(self, realm):
        """Bug caught: the refresh-after-rotation path reporting an expired token as "failed
        after JWKS refresh", which a client reads as a token to stop on."""
        rotated = _Realm(kid="rotated-key")
        adapter = _adapter(realm)  # the cache holds the key from before the rotation
        _serving(adapter, rotated.jwks)

        response = _app(adapter).get(
            "/api/v1/things",
            headers={"Authorization": f"Bearer {rotated.token(_make_claims(exp_offset=-600))}"},
        )

        assert _answer(response) == _EXPIRED

    def test_an_expired_token_a_stranger_signed_is_not_told_it_expired(self, realm):
        """The signature is read before the lifetime. Bug caught: anyone able to write
        ``exp`` in the past learning that a forged token was otherwise acceptable."""
        stranger = _Realm(kid=realm.kid)
        adapter = _adapter(realm)
        _serving(adapter, realm.jwks)

        response = _app(adapter).get(
            "/api/v1/things",
            headers={"Authorization": f"Bearer {stranger.token(_make_claims(exp_offset=-600))}"},
        )

        assert response.status_code == 401
        assert _answer(response) == _INVALID

    def test_a_live_token_reaches_the_route(self, realm):
        response = _app(_adapter(realm)).get(
            "/api/v1/things", headers={"Authorization": f"Bearer {realm.token(_make_claims())}"}
        )

        assert (response.status_code, response.json()) == (200, {"reached": True})
