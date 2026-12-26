"""
Keycloak AuthPort adapter (SIP-0062).

JWT validation with JWKS caching, key rotation handling, and stampede protection.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jwt
from jwt import PyJWK
from jwt.exceptions import (
    ExpiredSignatureError,
    InvalidSignatureError,
    InvalidTokenError,
    PyJWTError,
)

from squadops.auth.models import (
    AuthUnavailableError,
    Identity,
    IdentityResolutionError,
    IdentityType,
    TokenClaims,
    TokenExpiredError,
    TokenValidationError,
    scopes_for_roles,
)
from squadops.ports.auth.authentication import AuthPort

logger = logging.getLogger(__name__)

# #158: default timeout for JWKS/OIDC HTTP fetches; tunable for slow networks.
_DEFAULT_HTTP_TIMEOUT = 10.0

#: How long an identity provider that failed to give its keys isn't asked again (#3804). Short,
#: since a runtime with no keys yet takes no token until it has them.
_ASK_AGAIN_SECONDS = 5.0


class _UnknownKey(InvalidSignatureError):
    """The token names a key the key set doesn't hold, which is what a key rotation looks like."""


class KeycloakAuthAdapter(AuthPort):
    """OIDC token validation against a Keycloak realm via JWKS."""

    def __init__(
        self,
        issuer_url: str,
        audience: str,
        jwks_url: str | None = None,
        roles_claim_path: str = "realm_access.roles",
        jwks_cache_ttl_seconds: int = 3600,
        jwks_forced_refresh_min_interval_seconds: int = 30,
        clock_skew_seconds: int = 30,
        issuer_public_url: str | None = None,
        http_timeout_seconds: float = _DEFAULT_HTTP_TIMEOUT,
        jwks_file: Path | None = None,
    ) -> None:
        self._issuer_url = issuer_url.rstrip("/")
        self._audience = audience
        # Accept tokens with either the internal or public issuer URL
        self._allowed_issuers = {self._issuer_url}
        if issuer_public_url:
            self._allowed_issuers.add(issuer_public_url.rstrip("/"))
        self._jwks_url = jwks_url or f"{self._issuer_url}/protocol/openid-connect/certs"
        self._roles_claim_path = roles_claim_path
        self._jwks_cache_ttl = jwks_cache_ttl_seconds
        self._forced_refresh_min_interval = jwks_forced_refresh_min_interval_seconds
        self._clock_skew = clock_skew_seconds
        self._http_timeout = http_timeout_seconds
        #: Where the realm's keys outlive this process. The deploy service gives one: it must take
        #: the owner's token when the realm it would ask is what failed (SIP-0119 §3.3).
        self._jwks_file = jwks_file

        self._jwks: dict | None = None
        self._jwks_fetched_at: float = 0.0
        self._last_forced_refresh: float = float("-inf")
        self._refreshing = asyncio.Lock()
        #: When the last read of the keys failed, and why; None once one has succeeded.
        self._failed: tuple[float, str] | None = None
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self._http_timeout)
        return self._client

    def _refresh_is_due(self, *, force: bool) -> bool:
        """Whether the kept keys are to be read again: past their TTL, or, when ``force``d by a
        token they don't verify, not read for such a token lately (stampede protection)."""
        now = time.monotonic()
        if force:
            return now - self._last_forced_refresh >= self._forced_refresh_min_interval
        return now - self._jwks_fetched_at >= self._jwks_cache_ttl

    async def _fetch_jwks(self, *, force: bool = False) -> dict:
        """The realm's keys, read again when that is due (:meth:`_refresh_is_due`).

        One caller reads them at a time. While the identity provider is away (#3804) the kept
        keys serve on, and it is asked again no sooner than ``_ASK_AGAIN_SECONDS`` after it
        failed: one that takes a connection and never answers costs each request that asks it
        the whole timeout.

        Raises:
            AuthUnavailableError: no keys are kept, and none could be read.
        """
        if self._jwks is not None:
            if not self._refresh_is_due(force=force):
                return self._jwks
            if not force and self._refreshing.locked():
                return self._jwks  # somebody is reading them; the kept ones verify meanwhile
        async with self._refreshing:
            if self._jwks is not None and not self._refresh_is_due(force=force):
                return self._jwks  # read while this caller waited
            if self._failed is not None:
                failed_at, reason = self._failed
                if time.monotonic() - failed_at < _ASK_AGAIN_SECONDS:
                    return self._kept_keys(reason)
            try:
                client = await self._get_client()
                response = await client.get(self._jwks_url)
                response.raise_for_status()
                keys = response.json()
            except Exception as e:
                reason = f"{type(e).__name__}: {e}"
                self._failed = (time.monotonic(), reason)
                logger.warning("jwks_unavailable %s (%s)", self._jwks_url, reason)
                return self._kept_keys(reason)
            self._jwks, self._failed = keys, None
            self._jwks_fetched_at = time.monotonic()
            if force:
                self._last_forced_refresh = self._jwks_fetched_at
            self._write_down(keys)
            logger.debug("JWKS fetched from %s", self._jwks_url)
            return keys

    def _write_down(self, keys: dict) -> None:
        """Keep the realm's public keys on disk, where a caller asked for it."""
        if self._jwks_file is None:
            return
        whole = self._jwks_file.with_suffix(".new")
        try:
            whole.write_text(json.dumps(keys))
            whole.replace(self._jwks_file)
        except OSError as e:
            logger.warning("jwks_not_kept %s (%s)", self._jwks_file, e)

    def _kept_keys(self, reason: str) -> dict:
        if self._jwks is None and self._jwks_file is not None and self._jwks_file.exists():
            # A process that started while the realm was down: the last keys it published.
            self._jwks = json.loads(self._jwks_file.read_text())
        if self._jwks is None:
            raise AuthUnavailableError(f"The realm's keys couldn't be read: {reason}")
        return self._jwks

    def _decode(self, token: str, jwks: dict) -> dict:
        """Verify ``token`` with the realm key its header names, as RS256 and nothing else.

        The algorithm is pinned, never read from the token: an HMAC token signed with the realm's
        public key, which the JWKS endpoint publishes, is refused whatever key it names
        (GHSA-3qf3-8w2g-rqmx, #2073). A ``kid`` the key set does not hold raises ``_UnknownKey``.
        """
        kid = jwt.get_unverified_header(token).get("kid")
        if not kid:
            raise InvalidTokenError("Token header names no signing key (kid)")
        jwk = next((k for k in jwks.get("keys", ()) if k.get("kid") == kid), None)
        if jwk is None:
            raise _UnknownKey(f"No key in the realm's key set has kid {kid!r}")
        return jwt.decode(
            token,
            PyJWK(jwk, algorithm="RS256").key,
            algorithms=["RS256"],
            audience=self._audience,
            # Either the internal or the public issuer URL.
            issuer=sorted(self._allowed_issuers),
            leeway=self._clock_skew,
        )

    async def validate_token(self, token: str) -> TokenClaims:
        """Decode and validate a JWT against JWKS."""
        try:
            payload = self._decode(token, await self._fetch_jwks())
        except ExpiredSignatureError as e:
            raise TokenExpiredError("Token has expired") from e
        except InvalidSignatureError:
            # On signature failure, try a forced JWKS refresh once (key rotation)
            logger.info("JWT signature failed, attempting JWKS refresh for key rotation")
            try:
                payload = self._decode(token, await self._fetch_jwks(force=True))
            except ExpiredSignatureError as e:
                # Signed by a key the cache didn't hold yet, and past its lifetime (#3546).
                raise TokenExpiredError("Token has expired") from e
            except PyJWTError as retry_e:
                if isinstance(retry_e, _UnknownKey) and self._failed is not None:
                    # Nobody can say whether the realm has rotated to that key (#3804).
                    raise AuthUnavailableError(
                        f"{retry_e}, and the keys couldn't be read again: {self._failed[1]}"
                    ) from retry_e
                raise TokenValidationError(
                    f"Token validation failed after JWKS refresh: {retry_e}"
                ) from retry_e
        except PyJWTError as e:
            raise TokenValidationError(f"Token validation failed: {e}") from e

        # Extract roles from configurable claim path
        roles = self._extract_claim_path(payload, self._roles_claim_path)
        if not isinstance(roles, (list, tuple)):
            roles = []

        # Extract scopes
        scope_str = payload.get("scope", "")
        scopes = tuple(scope_str.split()) if scope_str else ()

        # Parse timestamps
        exp = payload.get("exp", 0)
        iat = payload.get("iat", 0)

        # Handle audience (can be string or list)
        aud = payload.get("aud", self._audience)
        if isinstance(aud, list):
            aud = tuple(aud)

        return TokenClaims(
            subject=payload.get("sub", ""),
            issuer=payload.get("iss", ""),
            audience=aud,
            expires_at=datetime.fromtimestamp(exp, tz=UTC),
            issued_at=datetime.fromtimestamp(iat, tz=UTC),
            roles=tuple(roles),
            scopes=scopes,
            raw_claims=payload,
        )

    async def resolve_identity(self, claims: TokenClaims) -> Identity:
        """Map token claims to a domain Identity."""
        if not claims.subject:
            raise IdentityResolutionError("Token claims missing 'sub' (subject)")

        raw = claims.raw_claims
        display_name = (
            raw.get("preferred_username") or raw.get("name") or raw.get("email") or claims.subject
        )

        # Determine identity type
        azp = raw.get("azp", "")
        identity_type = (
            IdentityType.SERVICE
            if azp and not raw.get("preferred_username")
            else IdentityType.HUMAN
        )

        # #270: effective scopes = OAuth scopes on the token ∪ scopes implied by
        # the realm roles. Keycloak issues roles, not the fine-grained cycles:*
        # scopes #150 enforces; this bridges the two so a role-bearing token
        # satisfies the scope-gated routes without a Keycloak change.
        effective_scopes = tuple(sorted(set(claims.scopes) | scopes_for_roles(claims.roles)))

        return Identity(
            user_id=claims.subject,
            display_name=display_name,
            roles=claims.roles,
            scopes=effective_scopes,
            identity_type=identity_type,
        )

    async def close(self) -> None:
        """Release HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    @staticmethod
    def _extract_claim_path(payload: dict, path: str) -> list | None:
        """Extract a value from a nested dict using a dot-delimited path."""
        parts = path.split(".")
        current = payload
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                return None
            if current is None:
                return None
        return current
