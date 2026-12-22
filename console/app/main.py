"""SquadOps Console — FastAPI wrapper around Continuum shell.

Thin application layer that boots ContinuumRuntime with SquadOps plugins,
mounts the auth BFF, registers command handlers, and serves the SvelteKit shell.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path

import httpx
from auth_bff import configure as configure_auth
from auth_bff import router as auth_bff_router
from auth_bff import session_access_token
from auth_bff import shutdown as shutdown_auth
from continuum.adapters.web.api import router as continuum_api_router
from continuum.app.runtime import ContinuumRuntime
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from session_store import MemorySessionStore, RedisSessionStore

logger = logging.getLogger("squadops.console")


class HealthProbeSuccessFilter(logging.Filter):
    """Drops uvicorn's access line for ``GET /health`` answered 2xx (#2425).

    The container's health check sends one every 30 s, and Docker keeps its own history of them,
    so the line has no reader. A failed probe and every other request are still logged. The
    runtime API drops the same routine successes (``squadops.api.runtime.logging_setup``); this
    image does not carry that package, hence its own copy. uvicorn's access record carries
    ``(client, method, path, http_version, status)``; a record of any other shape passes.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:
            return True
        method, path, status = args[1], args[2], args[4]
        probe = method == "GET" and path == "/health"
        return not (probe and isinstance(status, int) and 200 <= status < 300)


# On the logger, not a handler: uvicorn's startup dictConfig replaces its handlers.
logging.getLogger("uvicorn.access").addFilter(HealthProbeSuccessFilter())

# ── Environment ──────────────────────────────────────────────────────────────

#: #2431: every setting is required. Compose sets each for squadops-console (docker-compose.yml);
#: a default here took effect only when one was missing, and then hid it (the realm never
#: reached the console, so every deploy's tab read "(dev)").
REQUIRED_SETTINGS: list[str] = []


def _setting(name: str, *, may_be_empty: bool = False) -> str:
    """The setting's value; a missing one stops the console at startup, named."""
    REQUIRED_SETTINGS.append(name)
    value = os.environ.get(name)
    if value is None or (not value and not may_be_empty):
        raise RuntimeError(
            f"console: {name} is required, and docker-compose.yml sets it for squadops-console "
            "(#2431)"
        )
    return value


SQUADOPS_API_URL = _setting("SQUADOPS_API_URL")
SQUADOPS_API_PUBLIC_URL = _setting("SQUADOPS_API_PUBLIC_URL")
PREFECT_API_URL = _setting("PREFECT_API_URL")
PREFECT_API_PUBLIC_URL = _setting("PREFECT_API_PUBLIC_URL")
LANGFUSE_API_URL = _setting("LANGFUSE_API_URL")
LANGFUSE_API_PUBLIC_URL = _setting("LANGFUSE_API_PUBLIC_URL")
_REALM = _setting("SQUADOPS_REALM")
# Derive browser tab title from realm: "squadops-dev" → "squad_ops (dev)"
_env = _REALM.replace("squadops-", "")
_CONSOLE_TITLE = f"squad_ops ({_env})"
KEYCLOAK_URL = _setting("KEYCLOAK_URL")
KEYCLOAK_PUBLIC_URL = _setting("KEYCLOAK_PUBLIC_URL")
CONSOLE_CLIENT_ID = _setting("CONSOLE_CLIENT_ID")
CONSOLE_REDIRECT_URI = _setting("CONSOLE_REDIRECT_URI")
# Empty selects in-memory sessions: named, never reached by leaving it out.
REDIS_URL = _setting("REDIS_URL", may_be_empty=True)

# ── The caller's authorization (#2068) ─────────────────────────────────────

_api_client: httpx.AsyncClient | None = None

#: The authorization of the person a console call is made for. Every call to the runtime API
#: carries it, so the API applies that user's own role; the console holds no credential of its
#: own (#2068: a service account would have let every console user act with its role).
_caller_authorization: ContextVar[str | None] = ContextVar("caller_authorization", default=None)


async def _authorization_for(request: Request) -> str | None:
    """The caller's own authorization: their ``Authorization`` header, else their console
    session's access token. ``None`` when they have neither, and the API refuses the call."""
    header = request.headers.get("authorization")
    if header:
        return header
    session_id = request.cookies.get("session_id")
    token = await session_access_token(session_id) if session_id else None
    return f"Bearer {token}" if token else None


def _caller_headers() -> dict[str, str]:
    authorization = _caller_authorization.get()
    return {"Authorization": authorization} if authorization else {}


async def _api_request(method: str, path: str, *, json: dict | None = None) -> httpx.Response:
    """Make a request to the runtime API as the command's caller."""
    assert _api_client is not None
    return await _api_client.request(method, path, json=json, headers=_caller_headers())


# ── Command handlers ────────────────────────────────────────────────────────


async def squadops_health_check(args: dict, context: dict) -> dict:
    """Check runtime API health."""
    resp = await _api_request("GET", "/health")
    return resp.json()


async def squadops_create_cycle(args: dict, context: dict) -> dict:
    """Create a new cycle."""
    project_id = args["project_id"]
    body = {k: v for k, v in args.items() if k != "project_id"}
    resp = await _api_request("POST", f"/api/v1/projects/{project_id}/cycles", json=body)
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_create_run(args: dict, context: dict) -> dict:
    """Create a new run for a cycle."""
    project_id = args["project_id"]
    cycle_id = args["cycle_id"]
    body = {k: v for k, v in args.items() if k not in ("project_id", "cycle_id")}
    resp = await _api_request(
        "POST", f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs", json=body
    )
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_cancel_cycle(args: dict, context: dict) -> dict:
    """Cancel a cycle."""
    project_id = args["project_id"]
    cycle_id = args["cycle_id"]
    resp = await _api_request("POST", f"/api/v1/projects/{project_id}/cycles/{cycle_id}/cancel")
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_cancel_run(args: dict, context: dict) -> dict:
    """Cancel a run."""
    project_id = args["project_id"]
    cycle_id = args["cycle_id"]
    run_id = args["run_id"]
    resp = await _api_request(
        "POST",
        f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/cancel",
    )
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_gate_approve(args: dict, context: dict) -> dict:
    """Approve a gate decision."""
    project_id = args["project_id"]
    cycle_id = args["cycle_id"]
    run_id = args["run_id"]
    gate_name = args["gate_name"]
    resp = await _api_request(
        "POST",
        f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/gates/{gate_name}",
        json={"decision": "approved"},
    )
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_gate_reject(args: dict, context: dict) -> dict:
    """Reject a gate decision."""
    project_id = args["project_id"]
    cycle_id = args["cycle_id"]
    run_id = args["run_id"]
    gate_name = args["gate_name"]
    resp = await _api_request(
        "POST",
        f"/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/gates/{gate_name}",
        json={"decision": "rejected"},
    )
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_ingest_artifact(args: dict, context: dict) -> dict:
    """Ingest an artifact via multipart form data."""
    import base64

    project_id = args["project_id"]
    filename = args.get("filename", "artifact.txt")
    artifact_type = args.get("artifact_type", "documentation")
    media_type = args.get("media_type", "text/plain")

    # Decode base64 content if provided, otherwise use raw text content
    if args.get("content_base64"):
        file_bytes = base64.b64decode(args["content_base64"])
    else:
        content = args.get("content", "")
        file_bytes = content.encode() if isinstance(content, str) else content

    assert _api_client is not None
    resp = await _api_client.post(
        f"/api/v1/projects/{project_id}/artifacts/ingest",
        files={"file": (filename, file_bytes, media_type)},
        data={
            "artifact_type": artifact_type,
            "filename": filename,
            "media_type": media_type,
        },
        headers=_caller_headers(),
    )

    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_set_baseline(args: dict, context: dict) -> dict:
    """Set a baseline artifact."""
    project_id = args["project_id"]
    artifact_type = args["artifact_type"]
    body = {k: v for k, v in args.items() if k not in ("project_id", "artifact_type")}
    resp = await _api_request(
        "POST",
        f"/api/v1/projects/{project_id}/baseline/{artifact_type}",
        json=body,
    )
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_download_artifact(args: dict, context: dict) -> dict:
    """Download an artifact (returns base64-encoded content)."""
    import base64

    artifact_id = args["artifact_id"]
    resp = await _api_request("GET", f"/api/v1/artifacts/{artifact_id}/download")
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    # Response is binary file content, not JSON
    content_type = resp.headers.get("content-type", "application/octet-stream")
    return {
        "artifact_id": artifact_id,
        "content_base64": base64.b64encode(resp.content).decode(),
        "content_type": content_type,
        "size_bytes": len(resp.content),
    }


async def squadops_set_active_profile(args: dict, context: dict) -> dict:
    """Set the active squad profile."""
    resp = await _api_request("POST", "/api/v1/squad-profiles/active", json=args)
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


async def squadops_revise_goal_set(args: dict, context: dict) -> dict:
    """Write a Project's next goal-set revision (SIP-0115 §8.3, slice 4, #2887): the goals panel's
    edit. ``expected_revision`` is the revision the edit began from, so a revision written first
    by someone else is the API's 409 ``STALE_GOAL_SET_REVISION``, relayed to the panel as is."""
    project_id = args["project_id"]
    body = {k: v for k, v in args.items() if k != "project_id"}
    resp = await _api_request(
        "POST", f"/api/v1/projects/{project_id}/goal-set/revisions", json=body
    )
    if resp.status_code >= 400:
        return {"error": resp.text, "status_code": resp.status_code}
    return resp.json()


# ── Command handler registry ────────────────────────────────────────────────

COMMAND_HANDLERS = {
    "squadops.health_check": squadops_health_check,
    "squadops.create_cycle": squadops_create_cycle,
    "squadops.create_run": squadops_create_run,
    "squadops.cancel_cycle": squadops_cancel_cycle,
    "squadops.cancel_run": squadops_cancel_run,
    "squadops.gate_approve": squadops_gate_approve,
    "squadops.gate_reject": squadops_gate_reject,
    "squadops.ingest_artifact": squadops_ingest_artifact,
    "squadops.set_baseline": squadops_set_baseline,
    "squadops.download_artifact": squadops_download_artifact,
    "squadops.set_active_profile": squadops_set_active_profile,
    "squadops.revise_goal_set": squadops_revise_goal_set,
}

# ── Application lifecycle ───────────────────────────────────────────────────

_runtime: ContinuumRuntime | None = None


#: The perspectives the shell ships (Continuum v1.0.3): a plugin's panel or nav target names one of
#: these, or one this console adds below.
BUILTIN_PERSPECTIVES = ("signal", "research", "time", "discovery", "systems")

#: The perspectives this console adds to the shell's, registered at boot: ``(id, label, route
#: prefix, description)``. A plugin's nav entry opening a perspective listed nowhere opens nothing.
CUSTOM_PERSPECTIVES = (
    ("cycles", "Cycles", "/cycles", "Cycle lifecycle management and run monitoring"),
    ("squad", "Squad", "/squad", "Squad configuration, agent health, and model management"),
    (
        "memory",
        "Memory",
        "/memory",
        "Memory records: their sources, revisions, uses and, apart, their effect (SIP-0110 §A.3.11)",
    ),
    (
        "campaigns",
        "Campaigns",
        "/campaigns",
        "Campaigns: state, increment, ledger, digest and escalations; read-only (SIP-0069 §14)",
    ),
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _runtime, _api_client

    # Create shared httpx client for runtime-api calls
    _api_client = httpx.AsyncClient(
        base_url=SQUADOPS_API_URL,
        timeout=httpx.Timeout(connect=5.0, read=120.0, write=5.0, pool=5.0),
    )

    # Create session stores — try Redis, fall back to memory
    session_store: MemorySessionStore | RedisSessionStore
    login_store: MemorySessionStore | RedisSessionStore
    if REDIS_URL:
        try:
            import redis.asyncio as aioredis

            redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
            await redis_client.ping()
            session_store = RedisSessionStore(redis_client, prefix="squadops:session:")
            login_store = RedisSessionStore(redis_client, prefix="squadops:login:")
            # The address without the password it carries (#3642).
            logger.info("Session store: Redis (%s)", REDIS_URL.rpartition("@")[2])
        except Exception as exc:
            logger.warning(
                "Redis connection failed (%s) — falling back to in-memory sessions",
                type(exc).__name__,
            )
            session_store = MemorySessionStore()
            login_store = MemorySessionStore()
    else:
        session_store = MemorySessionStore()
        login_store = MemorySessionStore()
        logger.info("Session store: in-memory (set REDIS_URL for persistence)")

    # Configure auth BFF
    configure_auth(
        keycloak_url=KEYCLOAK_URL,
        keycloak_public_url=KEYCLOAK_PUBLIC_URL,
        client_id=CONSOLE_CLIENT_ID,
        redirect_uri=CONSOLE_REDIRECT_URI,
        session_store=session_store,
        login_store=login_store,
        secure_cookies=CONSOLE_REDIRECT_URI.startswith("https://"),
    )

    # Boot Continuum runtime with SquadOps plugins
    _runtime = ContinuumRuntime(plugins_dir="./plugins")

    # Register command handlers BEFORE boot so load_commands_from_registry()
    # can link them to command definitions during registry resolution.
    for command_id, handler in COMMAND_HANDLERS.items():
        _runtime._command_bus.register_handler(command_id, handler)

    await _runtime.boot()

    # Register custom perspectives not built into the Continuum shell
    from continuum.domain.perspectives import PerspectiveSpec

    for perspective_id, label, route_prefix, description in CUSTOM_PERSPECTIVES:
        _runtime._registry.perspectives.append(
            PerspectiveSpec(
                id=perspective_id, label=label, route_prefix=route_prefix, description=description
            )
        )

    # Attach runtime to app state so Continuum API routes can access it
    app.state.runtime = _runtime

    logger.info("SquadOps Console started (lifecycle_state=%s)", _runtime.lifecycle.state)

    yield

    # Shutdown
    await shutdown_auth()
    if _api_client:
        await _api_client.aclose()
        _api_client = None
    if _runtime:
        await _runtime.shutdown()
    logger.info("SquadOps Console stopped")


# ── FastAPI app ──────────────────────────────────────────────────────────────

app = FastAPI(title="SquadOps Console", lifespan=lifespan)

# CORS for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4040",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Continuum API routes (/health, /api/registry, /plugins/{id}/assets/...)
app.include_router(continuum_api_router)

# Auth BFF routes (/auth/login, /auth/callback, /auth/refresh, /auth/logout)
app.include_router(auth_bff_router)

#: Continuum's command route; its handlers are this module's ``COMMAND_HANDLERS``.
COMMAND_ROUTE = "/api/commands/execute"


@app.middleware("http")
async def _commands_run_as_their_caller(request: Request, call_next):
    """#2068: Continuum hands a command handler no caller (its user is a fixed operator), so the
    caller's own authorization is set here, around the command, for every call the handler makes
    to the runtime API."""
    if request.url.path != COMMAND_ROUTE:
        return await call_next(request)
    reset = _caller_authorization.set(await _authorization_for(request))
    try:
        return await call_next(request)
    finally:
        _caller_authorization.reset(reset)


# Health proxy routes (same-origin for console plugins)
@app.get("/api/health/infra")
async def proxy_health_infra():
    """Proxy infrastructure health from runtime-api."""
    resp = await _api_request("GET", "/health/infra")
    if resp.status_code != 200:
        from fastapi.responses import JSONResponse

        return JSONResponse({"error": "upstream unavailable"}, status_code=resp.status_code)
    return resp.json()


@app.get("/api/health/host")
async def proxy_health_host():
    """Proxy the host's reading from runtime-api, for the Systems perspective's Host panel
    (#2204b)."""
    resp = await _api_request("GET", "/health/host")
    if resp.status_code != 200:
        from fastapi.responses import JSONResponse

        return JSONResponse({"error": "upstream unavailable"}, status_code=resp.status_code)
    return resp.json()


@app.get("/api/health/agents")
async def proxy_health_agents():
    """Proxy agent health status from runtime-api."""
    resp = await _api_request("GET", "/health/agents")
    if resp.status_code != 200:
        from fastapi.responses import JSONResponse

        return JSONResponse({"error": "upstream unavailable"}, status_code=resp.status_code)
    return resp.json()


# ── Chat proxy routes (SSE streaming — SIP-0085 Phase 4) ──────────────────


@app.post("/api/v1/chat/{path:path}")
async def proxy_chat_stream(path: str, request: Request):
    """Streaming proxy for chat POST — SSE via fetch+ReadableStream (P4-RC2).

    Uses httpx streaming so the SSE connection stays open for the generator lifetime.
    """
    from fastapi.responses import StreamingResponse

    headers: dict[str, str] = {}
    authorization = await _authorization_for(request)
    if authorization:
        headers["Authorization"] = authorization

    content_type = request.headers.get("content-type")
    if content_type:
        headers["Content-Type"] = content_type

    body = await request.body()

    assert _api_client is not None

    # Must keep the stream context open for the generator's lifetime —
    # return StreamingResponse from inside the async-with block.
    upstream = await _api_client.send(
        _api_client.build_request(
            "POST",
            f"/api/v1/chat/{path}",
            params=request.query_params.multi_items(),
            content=body if body else None,
            headers=headers,
        ),
        stream=True,
    )

    # Error responses are JSON, not SSE — drain and return buffered. So is a chat POST that answers
    # no stream, such as a capture's confirmation (#2180): only a turn's reply is SSE.
    if upstream.status_code >= 400 or not upstream.headers.get("content-type", "").startswith(
        "text/event-stream"
    ):
        from fastapi.responses import Response as FastAPIResponse

        body_bytes = await upstream.aread()
        await upstream.aclose()
        return FastAPIResponse(
            content=body_bytes,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/json"),
        )

    response_headers: dict[str, str] = {"Cache-Control": "no-cache"}
    session_id = upstream.headers.get("x-session-id")
    if session_id:
        response_headers["X-Session-Id"] = session_id

    async def relay():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()

    return StreamingResponse(
        relay(),
        status_code=upstream.status_code,
        media_type="text/event-stream",
        headers=response_headers,
    )


@app.get("/api/v1/chat/{path:path}")
async def proxy_chat_get(path: str, request: Request):
    """Buffered proxy for chat GET — session history, message list."""
    from fastapi.responses import Response as FastAPIResponse

    headers: dict[str, str] = {}
    authorization = await _authorization_for(request)
    if authorization:
        headers["Authorization"] = authorization

    assert _api_client is not None
    resp = await _api_client.get(
        f"/api/v1/chat/{path}", params=request.query_params.multi_items(), headers=headers
    )

    return FastAPIResponse(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type"),
    )


@app.get("/api/v1/agents/messaging")
async def proxy_agents_messaging(request: Request):
    """Passthrough for agent discovery — dedicated route to avoid wildcard conflicts."""
    from fastapi.responses import Response as FastAPIResponse

    headers: dict[str, str] = {}
    authorization = await _authorization_for(request)
    if authorization:
        headers["Authorization"] = authorization

    assert _api_client is not None
    resp = await _api_client.get("/api/v1/agents/messaging", headers=headers)

    return FastAPIResponse(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type"),
    )


# Runtime API proxy — same-origin passthrough so plugins avoid cross-origin issues
@app.api_route("/api/v1/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_runtime_api(path: str, request: Request):
    """Reverse-proxy /api/v1/* to the runtime-api."""
    from fastapi.responses import Response as FastAPIResponse

    headers: dict[str, str] = {}
    authorization = await _authorization_for(request)
    if authorization:
        headers["Authorization"] = authorization

    body = await request.body()
    content_type = request.headers.get("content-type")
    if content_type:
        headers["Content-Type"] = content_type

    assert _api_client is not None
    resp = await _api_client.request(
        request.method,
        f"/api/v1/{path}",
        params=request.query_params.multi_items(),
        content=body if body else None,
        headers=headers,
    )

    return FastAPIResponse(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type"),
    )


# Inject SquadOps config into shell HTML
@app.get("/config.js")
async def config_js():
    """Serve runtime configuration as a JS module for the shell."""
    from fastapi.responses import Response

    js = f"""
window.__SQUADOPS_CONFIG__ = {{
    apiBaseUrl: "",
    prefectBaseUrl: "{PREFECT_API_PUBLIC_URL}",
    langfuseBaseUrl: "{LANGFUSE_API_PUBLIC_URL}",
    keycloakPublicUrl: "{KEYCLOAK_PUBLIC_URL}",
    consoleClientId: "{CONSOLE_CLIENT_ID}",
}};

document.title = '{_CONSOLE_TITLE}';

// Wire Continuum shell logout to auth BFF (RP-Initiated Logout)
window.continuum = window.continuum || {{}};
window.continuum.onLogout = function() {{
    window.location = '/auth/logout';
}};

// Authorized fetch client — plugins MUST use this instead of raw fetch()
window.squadops = window.squadops || {{}};
(function() {{
    let _accessToken = null;
    const MAX_LOOPS = 3;
    const LOOP_KEY = '__squadops_auth_loop_count';

    function _getLoopCount() {{
        return parseInt(sessionStorage.getItem(LOOP_KEY) || '0', 10);
    }}

    function _incrementLoop() {{
        const count = _getLoopCount() + 1;
        sessionStorage.setItem(LOOP_KEY, String(count));
        return count;
    }}

    function _clearLoopCount() {{
        sessionStorage.removeItem(LOOP_KEY);
    }}

    function _showLoopError() {{
        _clearLoopCount();
        document.body.innerHTML =
            '<div style="max-width:480px;margin:80px auto;font-family:sans-serif;text-align:center">' +
            '<h2>Authentication Error</h2>' +
            '<p>Unable to establish a session after multiple attempts.</p>' +
            '<p>This usually means your session expired during a server restart.</p>' +
            '<p><a href="/auth/logout" style="color:#4f46e5">Click here to logout</a> and try again.</p>' +
            '</div>';
    }}

    async function apiFetch(url, options = {{}}) {{
        options.headers = options.headers || {{}};
        if (_accessToken) {{
            options.headers['Authorization'] = 'Bearer ' + _accessToken;
        }}

        let resp = await fetch(url, options);

        // On 401, try refreshing the token (handles expired token AND bootstrap race)
        if (resp.status === 401) {{
            const refreshResp = await fetch('/auth/refresh', {{
                method: 'POST',
                credentials: 'include',
            }});

            if (refreshResp.ok) {{
                const data = await refreshResp.json();
                _accessToken = data.access_token;
                _clearLoopCount();
                options.headers['Authorization'] = 'Bearer ' + _accessToken;
                resp = await fetch(url, options);
            }} else {{
                // Refresh failed — redirect to login
                _accessToken = null;
                if (_getLoopCount() >= MAX_LOOPS) {{
                    _showLoopError();
                    return resp;
                }}
                _incrementLoop();
                const loginResp = await fetch('/auth/login');
                const loginData = await loginResp.json();
                window.location = loginData.auth_url;
                return resp;
            }}
        }}

        return resp;
    }}

    window.squadops.apiFetch = apiFetch;

    window.squadops.setAccessToken = function(token) {{
        _accessToken = token;
    }};

    // Auth bootstrap — establish session on page load
    (async function() {{
        try {{
            const resp = await fetch('/auth/refresh', {{
                method: 'POST',
                credentials: 'include',
            }});
            if (resp.ok) {{
                const data = await resp.json();
                _accessToken = data.access_token;
                _clearLoopCount();
            }} else {{
                // No session — redirect to Keycloak login (with loop detection)
                if (_getLoopCount() >= MAX_LOOPS) {{
                    _showLoopError();
                    return;
                }}
                _incrementLoop();
                const loginResp = await fetch('/auth/login');
                const loginData = await loginResp.json();
                window.location = loginData.auth_url;
            }}
        }} catch (e) {{
            console.warn('Auth bootstrap failed:', e);
        }}
    }})();
}})();
"""
    return Response(content=js, media_type="application/javascript")


# SvelteKit shell — mounted LAST for SPA fallback
shell_path = Path("./web/build")
if shell_path.exists():
    app.mount("/", StaticFiles(directory=str(shell_path), html=True), name="shell")
