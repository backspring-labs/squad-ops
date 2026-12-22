"""Prefect's server, for callers that present the deploy's key (#3642).

Prefect 2 has no credential to ask for: its API, its web page and the task logs it stores answered
whoever reached them. Compose runs this module in Prefect's own image, where ``prefect server
start`` ran the same server with nothing in front of it.

**The check is in the server's own process, so every way in meets it:** the published port, the
container's own address (any account on the host reaches that, published or not), and the console's
``/prefect/`` route. A proxy beside the server would leave the server's own address open.

The key is accepted in two forms:

- ``Authorization: Bearer <key>``: what the deploy's services send, and Prefect's own client.
- ``Authorization: Basic``, with any user name and the key as the password: what a browser asks a
  person for.

``GET /api/health`` alone is answered without it. It says ``true`` and nothing else, and the
container's health check and ``squadops doctor`` read it.

Only the standard library and Prefect: this runs in Prefect's image, which has no SquadOps package.
"""

from __future__ import annotations

import base64
import hmac
from pathlib import Path

#: The deploy's key, which compose mounts from ``secrets/prefect_api_key.txt``.
KEY_FILE = Path("/run/secrets/prefect_api_key")
#: The one request answered without the key.
HEALTH = ("GET", "/api/health")

_REFUSED = b'{"detail":"This server answers only with the deploy\'s key (#3642)."}'
_REFUSED_HEADERS = [
    (b"content-type", b"application/json"),
    (b"content-length", str(len(_REFUSED)).encode()),
    (b"www-authenticate", b'Basic realm="SquadOps Prefect", charset="UTF-8"'),
]


def presented_key(authorization: bytes) -> bytes:
    """The key an ``Authorization`` header carries, or nothing when it carries none."""
    scheme, _, value = authorization.partition(b" ")
    if scheme.lower() == b"bearer":
        return value.strip()
    if scheme.lower() == b"basic":
        try:
            return base64.b64decode(value.strip(), validate=True).partition(b":")[2]
        except ValueError:  # not base64
            return b""
    return b""


class RequireCredential:
    """An ASGI application that hands a request to ``app`` only when it presents ``key``."""

    def __init__(self, app, key: str) -> None:
        if not key:
            raise ValueError("no key was given, and Prefect isn't served without one (#3642)")
        self._app = app
        self._key = key.encode()

    async def __call__(self, scope, receive, send) -> None:
        # "lifespan" is the server starting and stopping the application; no caller sends it.
        if scope["type"] == "lifespan" or self._answers(scope):
            await self._app(scope, receive, send)
        elif scope["type"] == "websocket":
            # Closed before it is accepted, which the server answers as 403.
            await send({"type": "websocket.close", "code": 1008})
        else:
            await send({"type": "http.response.start", "status": 401, "headers": _REFUSED_HEADERS})
            await send({"type": "http.response.body", "body": _REFUSED})

    def _answers(self, scope) -> bool:
        if scope["type"] == "http" and (scope["method"], scope["path"]) == HEALTH:
            return True
        presented = [value for name, value in scope["headers"] if name == b"authorization"]
        return len(presented) == 1 and hmac.compare_digest(presented_key(presented[0]), self._key)


def create_app() -> RequireCredential:
    """What uvicorn serves. The key is read first: with none, nothing starts."""
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    if not key:
        raise ValueError(f"{KEY_FILE} holds no key, and Prefect isn't served without one (#3642)")
    from prefect.server.api.server import create_app as prefect_server

    return RequireCredential(prefect_server(), key)
