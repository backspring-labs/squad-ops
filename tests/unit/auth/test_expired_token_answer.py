"""An expired token gets its own 401, apart from a token the API will never take (#3546).

Both read ``INVALID_TOKEN``, "Invalid or expired token". A client couldn't tell a lapse, which it
recovers from by taking a new token, from a refusal it should stop on. On 2026-12-08 a CLI token
lapsed in the middle of a release task and a lane read the database from a shell to go on.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from squadops.api.middleware.auth import AuthMiddleware, RequestIDMiddleware, require_auth
from squadops.auth.models import (
    IdentityResolutionError,
    TokenExpiredError,
    TokenValidationError,
)
from tests.unit.auth.test_keycloak_adapter import _adapter, _make_claims, _Realm, _serving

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
