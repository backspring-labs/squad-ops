"""#218: every route the runtime API registers sits in a lane, and the lanes are what the
standard says they are.

The surface had accreted four URL-prefix conventions with no owning rule — `/api/v1`,
unversioned `/api/chat` + `/api/agents`, `/health`, `/auth` — each chosen per SIP in
isolation, and nothing failed. The standard is `docs/architecture/api-route-lanes.md`;
this test enumerates the routers `main.py` registers (by importing the route modules, not
the app, so no config or services are needed) and holds the surface to it.
"""

from __future__ import annotations

import ast
import difflib
import importlib
import inspect
import os
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args, get_origin

import pytest
from fastapi import APIRouter, Depends
from fastapi.datastructures import DefaultPlaceholder
from fastapi.dependencies.models import Dependant
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from squadops.api.middleware.auth import holds_scopes, require_roles, require_scopes
from squadops.auth.models import ROLE_SCOPES, Scope

pytestmark = [pytest.mark.domain_api]

_REPO = Path(__file__).resolve().parents[3]
_MAIN = _REPO / "src" / "squadops" / "api" / "runtime" / "main.py"
_ACCESS = _REPO / "docs" / "architecture" / "route-access.md"

#: The lanes, by prefix — the standard's table.
RESOURCE = "/api/v1/"
PROBE = "/health"
IDENTITY = "/auth"

#: The resource routes that name no scope, by what each group checks instead: who may call is
#: read in the route, from the thing it is about.
NAMES_NO_SCOPE: dict[str, tuple[str, ...]] = {
    "the gate decides the scope (`_gate_scopes`)": (
        "/api/v1/projects/{project_id}/cycles/{cycle_id}/runs/{run_id}/gates/{gate_name}",
    ),
    "whoever is signed in may see which agents answer a message": ("/api/v1/agents/messaging",),
    "a chat session is its owner's (`_owned_session`)": (
        "/api/v1/chat/{agent_id}",
        "/api/v1/chat/{agent_id}/sessions",
        "/api/v1/chat/sessions/{session_id}",
        "/api/v1/chat/sessions/{session_id}/messages",
        "/api/v1/chat/sessions/{session_id}/capture-choices",
        "/api/v1/chat/sessions/{session_id}/captures",
    ),
    "a memory record's kind and scope decide its writers and readers (SIP-0110 §A.3.3)": (
        "/api/v1/memory-records",
        "/api/v1/memory-records/{record_id}",
        "/api/v1/memory-records/{record_id}/uses",
        "/api/v1/memory-records/{record_id}/revisions",
        "/api/v1/memory-records/{record_id}/revisions/{number}/source",
        "/api/v1/memory-records/{record_id}/withdrawal",
    ),
}
_NAMING_NONE = {path for paths in NAMES_NO_SCOPE.values() for path in paths}

#: Routes off every lane, each keyed to the issue that moves it. An entry here is a
#: deviation on record, not a permission: the test fails a route off-lane that is NOT
#: listed, and fails a listed prefix that no longer has any route (the entry is stale).
KNOWN_DEVIATIONS: dict[str, str] = {}


def _registered_routers() -> list[tuple[str, APIRouter]]:
    """The routers main.py includes — read from its own AST: every `app.include_router(x)`
    resolved through the `from squadops.api.routes... import ...` that bound `x`."""
    tree = ast.parse(_MAIN.read_text(encoding="utf-8"), filename=str(_MAIN))
    bound: dict[str, tuple[str, str]] = {}
    names: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("squadops.api.routes")
        ):
            for alias in node.names:
                bound[alias.asname or alias.name] = (node.module, alias.name)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "include_router"
            and node.args
            and isinstance(node.args[0], ast.Name)
        ):
            names.append(node.args[0].id)
    assert names, "main.py registers no routers — the enumeration is broken"
    routers: list[tuple[str, APIRouter]] = []
    for name in names:
        assert name in bound, f"{name} is registered but not imported from squadops.api.routes"
        module, attr = bound[name]
        router = getattr(importlib.import_module(module), attr)
        assert isinstance(router, APIRouter), name
        routers.append((name, router))
    return routers


def _routes() -> list[tuple[str, str, frozenset[str]]]:
    """(router name, full path, methods) for every route registered."""
    out = []
    for name, router in _registered_routers():
        for route in router.routes:
            methods = frozenset(getattr(route, "methods", None) or ())
            out.append((name, route.path, methods))
    assert len(out) >= 20, f"only {len(out)} routes enumerated — the enumeration is broken"
    return out


def _lane(path: str) -> str | None:
    if path.startswith(RESOURCE):
        return "resource"
    if path == PROBE or path.startswith(PROBE + "/"):
        return "probe"
    if path == IDENTITY or path.startswith(IDENTITY + "/"):
        return "identity"
    return None


def test_every_route_is_in_a_lane_or_a_recorded_deviation():
    """Bug caught: a fifth convention. A new router with its own prefix — `/api/foo`,
    `/v1/...`, `/internal/...` — that a neighbourhood decision found reasonable."""
    off_lane = [
        f"{name}: {path}"
        for name, path, _ in _routes()
        if _lane(path) is None and not any(path.startswith(p) for p in KNOWN_DEVIATIONS)
    ]
    assert not off_lane, (
        "routes off every lane and not recorded as a deviation "
        "(docs/architecture/api-route-lanes.md):\n  " + "\n  ".join(off_lane)
    )


def test_no_api_v2():
    """Rule 2: extend v1 — the API is versioned by getting v1 right, not by prefix."""
    assert not [p for _, p, _ in _routes() if p.startswith("/api/v2")]


def test_the_probe_lane_is_read_only():
    """Rule 3: `/health` is the only unauthenticated lane, so a write there is a security
    regression — #326 moved the agent-status ingest to `/api/v1/agents` for this reason."""
    writes = [
        f"{name}: {sorted(methods)} {path}"
        for name, path, methods in _routes()
        if _lane(path) == "probe" and methods - {"GET", "HEAD", "OPTIONS"}
    ]
    assert not writes, "writable routes under /health:\n  " + "\n  ".join(writes)


def test_the_middleware_allowlists_exactly_the_probe_lane():
    """The auth boundary matches the lane table: GET/HEAD under `/health` without a
    token, nothing else — read from the middleware's own declaration."""
    from squadops.api.middleware import auth

    assert auth._ALWAYS_ALLOWLISTED_PREFIXES == (PROBE,)
    assert auth._DOCS_PATHS == {"/docs", "/openapi.json", "/redoc"}


def test_recorded_deviations_still_exist():
    """The other side: an entry that outlives its routes would quietly license the next
    one under that prefix. Empty since #219 moved the chat routes onto /api/v1 — the last
    deviation the standard recorded."""
    paths = [p for _, p, _ in _routes()]
    stale = [prefix for prefix in KNOWN_DEVIATIONS if not any(p.startswith(prefix) for p in paths)]
    assert not stale, f"deviations recorded for routes that no longer exist: {stale}"


def test_the_standard_names_every_lane_and_the_deviation():
    """The document is the owning standard; its table must agree with this test's."""
    doc = (_REPO / "docs" / "architecture" / "api-route-lanes.md").read_text(encoding="utf-8")
    for token in ("/api/v1/<resource>", "/health/*", "/auth/*", "No `/api/v2`", "#219"):
        assert token in doc, token


def _plain_error_bodies(path: Path, root: Path = _REPO) -> list[str]:
    """Each error body in ``path`` written as a bare string, an f-string or a ``str(...)``."""

    def plain(node: ast.expr | None) -> bool:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return True
        if isinstance(node, ast.JoinedStr | ast.BoolOp):
            return True
        return isinstance(node, ast.Call) and getattr(node.func, "id", None) == "str"

    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", None))
        kwargs = {k.arg: k.value for k in node.keywords}
        if name == "HTTPException":
            detail = kwargs.get("detail", node.args[1] if len(node.args) > 1 else None)
            if plain(detail):
                found.append(f"{path.relative_to(root)}:{node.lineno}")
        if name == "JSONResponse" and isinstance(kwargs.get("content"), ast.Dict):
            content = kwargs["content"]
            for key, value in zip(content.keys, content.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "detail" and plain(value):
                    found.append(f"{path.relative_to(root)}:{node.lineno}")
    return found


def test_no_route_or_middleware_answers_an_error_with_a_plain_string():
    """#1976, the standard's rule 5. Bug caught: an error body a client can't read as
    ``{"error": {"code", "message", "details"}}``. 24 were left on the auth middleware and the
    health, agent-status, auth, model, project and profile routes, and some 500s carried the
    exception's text on unauthenticated routes. ``squadops.api.errors`` builds the body."""
    found = [
        hit
        for path in sorted((_REPO / "src" / "squadops" / "api").rglob("*.py"))
        for hit in _plain_error_bodies(path)
    ]
    assert found == []


def test_the_scan_finds_each_plain_form(tmp_path):
    source = tmp_path / "routes.py"
    source.write_text(
        "raise HTTPException(404, 'gone')\n"
        "raise HTTPException(status_code=500, detail=f'failed: {e}')\n"
        "raise HTTPException(status_code=422, detail=str(e))\n"
        "raise HTTPException(status_code=403, detail=reason or 'Forbidden')\n"
        "return JSONResponse(content={'detail': 'Authentication service unavailable'})\n"
        "raise HTTPException(status_code=404, detail=error_body('X', 'gone'))\n"
    )
    assert _plain_error_bodies(source, tmp_path) == [f"routes.py:{n}" for n in (1, 2, 3, 4, 5)]


def _api_routes() -> list[tuple[str, APIRoute]]:
    return [
        (name, route)
        for name, router in _registered_routers()
        for route in router.routes
        if isinstance(route, APIRoute)
    ]


def _undeclared_body(route: APIRoute) -> str | None:
    """Why a route's success body is undeclared, or None when it is (#1976).

    A JSON body is a model, a list of one or a map of one: OpenAPI can then describe it, and a
    client can read what the route promises. A body that isn't JSON (a download, a stream, plain
    text) declares its class instead, and a 204 has no body (FastAPI refuses a 204 with a model).
    An optional model is a model that may be null."""
    cls = route.response_class
    if not isinstance(cls, DefaultPlaceholder) and not issubclass(cls, JSONResponse):
        return None if route.response_model is None else "a non-JSON body with a JSON model"
    if route.status_code == 204:
        return None
    model = route.response_model
    if model is None:
        return "no response model"
    origin, args = get_origin(model), get_args(model)
    if origin is list and len(args) == 1:
        model = args[0]
    elif origin is dict and len(args) == 2 and args[0] is str:
        model = args[1]
    elif type(None) in args and len(args) == 2:
        model = next(a for a in args if a is not type(None))
    if isinstance(model, type) and issubclass(model, BaseModel):
        return None
    return f"an untyped body ({route.response_model!r})"


def test_every_route_declares_its_response():
    """#1976, the standard's rule 6. Bug caught: a route whose body OpenAPI can't describe, so a
    client learns its fields by reading the handler. 62 of 85 routes declared none, and the memory
    routes declared `dict[str, Any]`, which documents nothing."""
    undeclared = [
        f"{name}: {sorted(route.methods)} {route.path}: {why}"
        for name, route in _api_routes()
        if (why := _undeclared_body(route))
    ]
    assert not undeclared, "routes with an undeclared body:\n  " + "\n  ".join(undeclared)


def test_a_delete_answers_204():
    """#1976, rule 6: a delete answers 204 with no body (the owner's ruling, 2026-10-14)."""
    wrong = [
        f"{name}: {route.path} answers {route.status_code}"
        for name, route in _api_routes()
        if "DELETE" in route.methods and route.status_code != 204
    ]
    assert not wrong, "\n".join(wrong)


class _Thing(BaseModel):
    name: str


@pytest.mark.parametrize(
    ("declared", "why"),
    [
        ({"response_model": _Thing}, None),
        ({"response_model": list[_Thing]}, None),
        ({"response_model": dict[str, _Thing]}, None),
        ({"response_class": __import__("fastapi").responses.PlainTextResponse}, None),
        ({"status_code": 204}, None),
        ({}, "no response model"),
        ({"response_model": dict[str, Any]}, "an untyped body"),
        ({"response_model": list[dict[str, Any]]}, "an untyped body"),
        ({"response_model": _Thing | None}, None),
        ({"response_model": dict | None}, "an untyped body"),
    ],
)
def test_the_declaration_check_reads_each_form(declared, why):
    router = APIRouter()
    router.add_api_route("/x", lambda: None, methods=["GET"], **declared)
    [route] = router.routes
    found = _undeclared_body(route)
    assert (found is None) if why is None else found.startswith(why)


def _dependencies(node: Dependant) -> Iterator[Any]:
    for child in node.dependencies:
        yield child.call
        yield from _dependencies(child)


def _asks_for(route: APIRoute) -> set[str]:
    """The scopes and roles the route names, read from what `require_scopes` and `require_roles`
    were given. One given nothing passes every caller, so it asks for nothing here either."""
    named: set[str] = set()
    for call in _dependencies(route.dependant):
        if getattr(call, "__qualname__", "").startswith(("require_scopes.", "require_roles.")):
            given = inspect.getclosurevars(call).nonlocals
            named.update(given.get("scopes", ()), given.get("roles", ()))
    return named


def test_every_resource_route_asks_for_a_scope():
    """The standard's rule 7 (#3679). Bug caught: a route any signed-in account may call. The
    middleware asks for a token and no more, and the three assignment routes had asked for no
    scope since 1.1, so a read-only account could put an agent on duty."""
    open_to_all = [
        f"{name}: {sorted(route.methods)} {route.path}"
        for name, route in _api_routes()
        if _lane(route.path) == "resource"
        and not _asks_for(route)
        and route.path not in _NAMING_NONE
    ]
    assert not open_to_all, "routes that ask for no scope:\n  " + "\n  ".join(open_to_all)


def test_a_route_that_names_no_scope_still_exists_and_still_names_none():
    """The other side: an entry that outlives its reason would let the next route at that path
    ask for nothing."""
    assert _NAMING_NONE <= {route.path for _, route in _api_routes() if not _asks_for(route)}


@pytest.mark.parametrize(
    ("dependencies", "asked"),
    [
        ([require_scopes("agents:read")], {"agents:read"}),
        ([require_roles("admin")], {"admin"}),
        ([require_scopes()], set()),
        ([lambda: None], set()),
        ([], set()),
    ],
)
@pytest.mark.parametrize("on_the_router", [True, False])
def test_the_scope_check_reads_each_form(dependencies, asked, on_the_router):
    needs = [Depends(d) for d in dependencies]
    router = APIRouter(dependencies=needs if on_the_router else [])
    router.add_api_route(
        "/x", lambda: None, methods=["GET"], dependencies=[] if on_the_router else needs
    )
    [route] = router.routes
    assert _asks_for(route) == asked


# --- who may call each route (#3719) ---

_ROUTES = "squadops.api.routes."
_REGENERATE = "UPDATE_ROUTE_ACCESS=1 pytest tests/unit/api/test_route_lanes.py"


def _read_inside(route: APIRoute) -> set[str]:
    """The scopes the route's own code asks for past its declaration, in `holds_scopes` or a
    nested `require_scopes`: its own body's, and those of the route modules' functions it names."""
    asking = {holds_scopes.__name__, require_scopes.__name__}
    todo: list[Any] = [route.endpoint, *_dependencies(route.dependant)]
    seen: set[Any] = set()
    found: set[str] = set()
    while todo:
        function = todo.pop()
        ours = inspect.isfunction(function) and function.__module__.startswith(_ROUTES)
        if not ours or function in seen:
            continue
        seen.add(function)
        [definition] = ast.parse(textwrap.dedent(inspect.getsource(function))).body
        # The body alone: the signature's `Depends(require_scopes(...))` is the declaration.
        for part in (node for line in definition.body for node in ast.walk(line)):
            if isinstance(part, ast.ImportFrom):
                deferred = importlib.import_module(part.module)
                todo += [getattr(deferred, alias.name, None) for alias in part.names]
            if isinstance(part, ast.Name):
                todo.append(getattr(inspect.getmodule(function), part.id, None))
            if isinstance(part, ast.Call) and getattr(part.func, "id", None) in asking:
                named = [arg.attr for arg in part.args if isinstance(arg, ast.Attribute)]
                found.update(getattr(Scope, name) for name in named)
    return found


def _access_page() -> str:
    reasons = {path: why for why, paths in NAMES_NO_SCOPE.items() for path in paths}
    rows = []
    for _, route in _api_routes():
        if _lane(route.path) != "resource":
            continue
        asks = ", ".join(sorted(_asks_for(route))) or f"none: {reasons.get(route.path, 'open')}"
        inside = ", ".join(sorted(_read_inside(route)))
        rows += [f"| {method} | `{route.path}` | {asks} | {inside} |" for method in route.methods]
    holders = [
        f"| {scope} | {', '.join(sorted(r for r, held in ROLE_SCOPES.items() if scope in held))} |"
        for scope in sorted(set().union(*ROLE_SCOPES.values()))
    ]
    return "\n".join(
        [
            "# Who may call each route",
            "",
            f"**Generated from the code. Don't edit it by hand:** `{_REGENERATE}`.",
            "",
            "A test holds this page to the code (#3719), so a change to who may call a route always",
            "changes it. Read that change as a change of access.",
            "",
            "- **Asks for** is the scope the route declares. A caller without it is refused.",
            "- **And in its code** is each scope the route's own code asks for after that, for some",
            "  callers or some states. A check that isn't of a scope isn't listed: whose chat session",
            "  it is, or whether a reviewer acted in the Campaign.",
            "- `/health/*` asks for no sign-in and only reads. `/auth/*` answers about the caller.",
            "",
            "## The roles that hold each scope",
            "",
            "| scope | roles |",
            "|---|---|",
            *holders,
            "",
            "## The routes",
            "",
            "| method | route | asks for | and in its code |",
            "|---|---|---|---|",
            *sorted(rows, key=lambda row: (row.split("`")[1], row)),
            "",
        ]
    )


def test_the_access_page_says_who_may_call_each_route():
    """Bug caught: a route opened to more callers with nothing to show it. Eleven routes that
    need the owner's scope could ask for any reader's instead, and the whole suite passed."""
    page = _access_page()
    if os.environ.get("UPDATE_ROUTE_ACCESS"):
        _ACCESS.write_text(page, encoding="utf-8")
        return
    held = _ACCESS.read_text(encoding="utf-8") if _ACCESS.exists() else ""
    changed = [
        line
        for line in difflib.unified_diff(held.splitlines(), page.splitlines(), lineterm="", n=0)
        if line[:1] in "+-" and line[:3] not in ("+++", "---")
    ]
    assert not changed, (
        f"who may call a route changed. If it is meant, regenerate {_ACCESS.name} "
        f"({_REGENERATE}) and say so in the pull request:\n  " + "\n  ".join(changed)
    )
