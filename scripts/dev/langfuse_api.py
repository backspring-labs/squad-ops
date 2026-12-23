"""LangFuse's public API with the deploy's own keys: a single home for the request (#1756, #3499).

The host and keys are the deploy's settings: ``SQUADOPS__LANGFUSE__HOST`` (default
``http://localhost:3001``), ``SQUADOPS__LANGFUSE__PUBLIC_KEY`` and ``SQUADOPS__LANGFUSE__SECRET_KEY``.
"""

from __future__ import annotations

import base64
import functools
import json
import os
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

#: What a script says when ``connection`` answers None.
NO_KEYS = "set SQUADOPS__LANGFUSE__PUBLIC_KEY and SQUADOPS__LANGFUSE__SECRET_KEY"

Opener = Callable[[urllib.request.Request], Any]


def connection() -> dict[str, str] | None:
    """``get``'s host and keys, or None where a key isn't set."""
    host = os.environ.get("SQUADOPS__LANGFUSE__HOST", "http://localhost:3001")
    public_key = os.environ.get("SQUADOPS__LANGFUSE__PUBLIC_KEY", "")
    secret_key = os.environ.get("SQUADOPS__LANGFUSE__SECRET_KEY", "")
    if not (public_key and secret_key):
        return None
    return {"host": host, "public_key": public_key, "secret_key": secret_key}


def get(
    path: str,
    params: dict[str, Any] | None = None,
    *,
    host: str,
    public_key: str,
    secret_key: str,
    opener: Opener = functools.partial(urllib.request.urlopen, timeout=60),
) -> dict[str, Any]:
    """``GET /api/public/<path>``, decoded."""
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    request = urllib.request.Request(f"{host.rstrip('/')}/api/public/{path}{query}")
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
    request.add_header("Authorization", f"Basic {token}")
    with opener(request) as response:
        return json.loads(response.read().decode())
