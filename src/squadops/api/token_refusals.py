"""What a token that isn't taken is answered with: one answer, for every service that reads the
realm's tokens (#3546, #3804; the runtime API, and the deploy service of SIP-0119)."""

from __future__ import annotations

from squadops.auth.models import AuthUnavailableError, TokenExpiredError

#: What the API answers a token it won't take: the code, the message, and RFC 6750 §3.1's
#: challenge. An expired token has its own answer (#3546), because it is the one refusal a client
#: recovers from by itself: it takes a new token and sends the request again. Before it, both
#: read ``INVALID_TOKEN``, "Invalid or expired token", and a client couldn't tell a lapse from a
#: token that will never be taken.
_EXPIRED_TOKEN = (
    "TOKEN_EXPIRED",
    "The access token has expired: take a new one and send the request again",
    'Bearer error="invalid_token", error_description="The access token expired"',
)
_INVALID_TOKEN = ("INVALID_TOKEN", "Invalid token", 'Bearer error="invalid_token"')


def token_refusal(exc: Exception) -> tuple[int, str, str, dict[str, str]]:
    """The answer to the failure a token's validation raised: status, code, message, headers.

    A token that couldn't be judged gets a 503 (#3804): a 401 tells a client that its credential
    is wrong, and a client that sends the same request again would have been served."""
    if isinstance(exc, AuthUnavailableError):
        return (
            503,
            "AUTH_UNAVAILABLE",
            "The sign-in server's keys can't be read, so the token wasn't checked: send the "
            "request again",
            {},
        )
    code, message, challenge = (
        _EXPIRED_TOKEN if isinstance(exc, TokenExpiredError) else _INVALID_TOKEN
    )
    return 401, code, message, {"WWW-Authenticate": challenge}
