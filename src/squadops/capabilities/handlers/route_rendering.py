"""Every declared route renders (SIP-0109 §8.3; #1705 e, part 3).

The candidate is stood up in the qa container: the backend by the stack's probe profile (the
boot the behavioural probes use, #822) on the port the scaffold's dev proxy targets, the frontend
by its own dev server, which proxies ``/api`` to it. A route with a parameter is brought into
being through the API first, by its seed (the create request the create probe sends). Each page
is then read by headless Chromium, and the ``data-testid`` values it rendered are what is judged.

Anything that could not be read — no browser, an app that did not boot, a seed the app refused —
is ``None`` for that route: unrendered, ``blocked_unverified``, never passed (SIP-0096).
"""

from __future__ import annotations

import contextlib
import logging
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from squadops.campaigns.increment_tree import route_param
from squadops.core.bounded_run import run_bounded_sync, stop_group

if TYPE_CHECKING:
    from squadops.capabilities.handlers.probe_runner import ExecutionProfile

logger = logging.getLogger(__name__)

#: The headless browser the qa role's image declares (``agents/instances/qa/system-packages.txt``).
BROWSER = "chromium"
_NPM_INSTALL_TIMEOUT_S = 600
#: How long one page's reading may take. A product's page, read in the sandbox, has the same bound
#: (SIP-0109 §24co).
DUMP_DOM_TIMEOUT_S = 60
#: The virtual time a page is given before it is read, so its client router has rendered the view.
#: Virtual time stops while a fetch is pending. One number for both readers below.
PAGE_VIRTUAL_TIME_MS = 8000
#: How the qa role reads a sample application's page (§8.3): headless, its virtual time run, and
#: the DOM it built written out. The sandbox read a product's pages with these flags too (SIP-0109
#: §24co) until §24fb (#2782): a dumped DOM can't say what a stylesheet hides, so a product's page
#: is read live by the evaluator's driver, with the same virtual time.
DUMP_DOM_FLAGS = (
    "--headless",
    "--disable-gpu",
    "--no-sandbox",
    f"--virtual-time-budget={PAGE_VIRTUAL_TIME_MS}",
    "--dump-dom",
)


@dataclass(frozen=True)
class RenderProfile:
    """How a stack's application is stood up so its pages can be read (§8.3). The backend is
    booted by the stack's probe profile (#822), prepared first when the profile declares a
    preparation, on ``backend_port``, the port its frontend proxies to (any free port when
    ``None``). The frontend is started by ``frontend_argv`` in ``frontend_dir`` after an install
    there; with no ``frontend_argv`` the backend serves the pages itself (#1973: a Next.js app
    serves its pages and its API from one process)."""

    backend_port: int | None
    frontend_dir: str | None
    frontend_argv: tuple[str, ...]

    @property
    def serves_its_own_pages(self) -> bool:
        return not self.frontend_argv


#: Keyed by the ``render_profile`` name a ``ScaffoldStack`` declares, like the probe profiles.
#: A stack that declares none cannot have its pages read: every route is unrendered, blocked.
_PROFILES: dict[str, RenderProfile] = {
    # The scaffold's dev proxy sends ``/api`` to localhost:8000 (``frontend/vite.config.js``).
    "vite_dev_proxy": RenderProfile(
        backend_port=8000,
        frontend_dir="frontend",
        frontend_argv=("npx", "vite", "--host", "127.0.0.1", "--port", "{port}", "--strictPort"),
    ),
    # #1973: a Next.js app is one process. The probe profile's preparation installs and builds
    # it, ``next start`` serves its pages and its API on one port, and there is no frontend to
    # start beside it.
    "next_start": RenderProfile(backend_port=None, frontend_dir=None, frontend_argv=()),
}


def render_profile_for(name: str) -> RenderProfile | None:
    return _PROFILES.get(name)


@dataclass(frozen=True)
class RenderSteps:
    """The rendering's side effects, injectable so the orchestration is testable without a
    browser or a Node toolchain. The defaults are the real ones."""

    install_frontend: Callable[[Path], str | None] = field(default=None)  # type: ignore[assignment]
    prepare: Callable[[Path, tuple[str, ...], float], str | None] = field(default=None)  # type: ignore[assignment]
    start: Callable[[Path, list[str]], Any] = field(default=None)  # type: ignore[assignment]
    stop: Callable[[Any], None] = field(default=None)  # type: ignore[assignment]
    ready: Callable[[str, float], bool] = field(default=None)  # type: ignore[assignment]
    seed: Callable[[str, Mapping[str, Any]], Any] = field(default=None)  # type: ignore[assignment]
    dump_dom: Callable[[str], str | None] = field(default=None)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        defaults = {
            "install_frontend": _npm_install,
            "prepare": _prepare,
            "start": _start,
            "stop": _stop,
            "ready": _ready,
            "seed": _seed,
            "dump_dom": _dump_dom,
        }
        for name, step in defaults.items():
            if getattr(self, name) is None:
                object.__setattr__(self, name, step)


def render_routes(
    tree: Mapping[str, str],
    routes: Mapping[str, Any],
    seeds: Mapping[str, Mapping[str, Any]],
    *,
    profile: RenderProfile,
    backend: ExecutionProfile,
    steps: RenderSteps | None = None,
    startup_timeout_s: float = 120.0,
) -> dict[str, frozenset[str] | None]:
    """The test ids each declared route's page rendered, by route; ``None`` for a page that could
    not be read. Every route is answered — an app that would not stand up answers ``None`` for
    all of them, with the reason logged, rather than raising.

    ``backend`` is the stack's probe profile (#822): its preparation, with its own time limit,
    its boot and its readiness path, so the app is stood up here exactly as the probes stand it
    up."""
    if not routes:
        return {}
    steps = steps or RenderSteps()
    unread: dict[str, frozenset[str] | None] = {route: None for route in routes}
    # A straggler's late write must not turn a finished reading into a crash.
    with tempfile.TemporaryDirectory(prefix="render-", ignore_cleanup_errors=True) as root:
        workspace = Path(root)
        for path, content in tree.items():
            target = workspace / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        if not profile.serves_its_own_pages:
            failure = steps.install_frontend(workspace / str(profile.frontend_dir))
            if failure:
                logger.warning("route rendering: frontend install failed: %s", failure)
                return unread
        if backend.prepare_argv:
            failure = steps.prepare(workspace, backend.prepare_argv, backend.prepare_timeout_s)
            if failure:
                logger.warning("route rendering: the candidate did not prepare: %s", failure)
                return unread
        port = str(profile.backend_port or _free_port())
        server = steps.start(workspace, [a.replace("{port}", port) for a in backend.boot_argv])
        frontend = None
        ui = api = f"http://127.0.0.1:{port}"
        if not profile.serves_its_own_pages:
            ui_port = _free_port()
            frontend = steps.start(
                workspace / str(profile.frontend_dir),
                [a.replace("{port}", str(ui_port)) for a in profile.frontend_argv],
            )
            ui = f"http://127.0.0.1:{ui_port}"
        try:
            up = steps.ready(api + backend.ready_path, startup_timeout_s) and (
                profile.serves_its_own_pages or steps.ready(ui + "/", startup_timeout_s)
            )
            if not up:
                logger.warning("route rendering: the candidate did not stand up")
                return unread
            rendered: dict[str, frozenset[str] | None] = {}
            for route in routes:
                path = _reachable_path(route, seeds.get(route), api, steps)
                dom = steps.dump_dom(ui + path) if path is not None else None
                # #2776: the ids the page's rendered elements carry, read as a product's page is
                # (``view_anchors``), never a pattern over the dump's text, which counted an id in a
                # script's source, a text node, a ``<template>`` or a ``<noscript>`` as rendered.
                rendered[route] = view_anchors(dom) if dom else None
            return rendered
        finally:
            steps.stop(frontend)
            steps.stop(server)


#: The segment a catch-all route is read at: one no declared route serves, so the router falls
#: through to the catch-all (#2754).
UNMATCHED_SEGMENT = "__squadops_unmatched__"


def catch_all_path(route: str) -> str | None:
    """The concrete path a catch-all client route is read at, or ``None`` for any other route.
    ``*`` is read at ``/__squadops_unmatched__`` and ``/docs/*`` at
    ``/docs/__squadops_unmatched__``: a path is what a browser asks for, and ``*`` is none, so
    reading the route as written read no page at all (#2754)."""
    if route == "*":
        return f"/{UNMATCHED_SEGMENT}"
    if route.endswith("/*"):
        return f"{route[:-1]}{UNMATCHED_SEGMENT}"
    return None


def literal_path(route: str) -> str | None:
    """The path ``route`` is read at without a seed: a catch-all's unmatched path
    (``catch_all_path``), or the route as written when it has no parameter. ``None`` for a
    parameterized route, whose page only a seed brings into being."""
    if (unmatched := catch_all_path(route)) is not None:
        return unmatched
    if not any(route_param(s) is not None for s in route.split("/")):
        return route
    return None


def seeded_path(route: str, seed: Mapping[str, Any], created: Any) -> str | None:
    """The path a parameterized ``route`` is read at once its seed's create answered
    ``created``: its parameter filled with the created resource's ``id``. ``None`` when the
    answer names no id (a seed the app refused answers nothing)."""
    identifier = created.get("id") if isinstance(created, Mapping) else None
    if identifier in (None, ""):
        return None
    # The segment as the manifest wrote it; a seed stored before #1973 names only its param.
    segment = seed.get("segment") or f":{seed['param']}"
    return route.replace(str(segment), str(identifier))


def _reachable_path(
    route: str, seed: Mapping[str, Any] | None, api: str, steps: RenderSteps
) -> str | None:
    """The concrete path to read ``route`` at, or ``None`` when its page cannot be reached: a
    parameter with no seed, or a seed the app refused or answered without an ``id``. A
    catch-all is read where nothing else is served (``catch_all_path``)."""

    if (path := literal_path(route)) is not None:
        return path
    if seed is None:
        logger.warning("route rendering: no seed brings %s into being, so it is not read", route)
        return None
    path = seeded_path(route, seed, steps.seed(api + str(seed["path"]), seed["json"]))
    if path is None:
        logger.warning("route rendering: seeding %s produced no id", route)
    return path


#: The elements whose content a dumped page carries without having rendered it. A ``<template>``'s
#: content is an inert fragment, never connected to the document. Chromium runs with scripting on,
#: so a ``<noscript>``'s content is never rendered, though its serialized text parses as markup
#: here. An anchor inside either is no evidence the view rendered (SIP-0109 §24co item 12).
INERT_ELEMENTS = frozenset({"template", "noscript"})
#: The inline declarations that hide an element and all it holds (SIP-0109 §24co item 13).
HIDING_DECLARATIONS = frozenset(
    {
        ("display", "none"),
        ("visibility", "hidden"),
        ("visibility", "collapse"),
        ("content-visibility", "hidden"),
    }
)
#: HTML's void elements: they hold nothing, and the serializer writes no end tag for them.
_VOID = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input", "keygen", "link", "meta",
        "param", "source", "track", "wbr",
    }
)  # fmt: skip


def hidden_in_markup(attrs: list[tuple[str, str | None]]) -> bool:
    """Whether an element's own markup hides it, and so everything it holds (SIP-0109 §24co item
    13): the ``hidden`` attribute (whatever its value), ``aria-hidden="true"``, or an inline
    ``style`` declaring ``display: none``, ``visibility: hidden`` or ``collapse``, or
    ``content-visibility: hidden``. A stylesheet's rule can't be read from the markup: §24co item
    13 names what that leaves unjudged."""
    values = {k: (v or "") for k, v in attrs}
    if "hidden" in values:
        return True
    if values.get("aria-hidden", "").strip().lower() == "true":
        return True
    for declaration in values.get("style", "").split(";"):
        prop, _, value = declaration.partition(":")
        value = value.lower().replace("!important", "").strip()
        if (prop.strip().lower(), value) in HIDING_DECLARATIONS:
            return True
    return False


class _Anchors(HTMLParser):
    """Each ``data-testid`` a rendered element of a page carries, and nothing else: none on an
    element inside an inert one (``INERT_ELEMENTS``) or hidden by its own or an ancestor's markup
    (``hidden_in_markup``), however deep. The open elements are held as a stack: Chromium's
    serializer writes every non-void element's end tag, so the stack is the document's tree."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: set[str] = set()
        self._open: list[tuple[str, bool]] = []
        self._suppressing = 0

    def _count(self, attrs: list[tuple[str, str | None]]) -> None:
        if not self._suppressing:
            self.found.update(v for k, v in attrs if k == "data-testid" and v)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        suppresses = tag in INERT_ELEMENTS or hidden_in_markup(attrs)
        if tag in _VOID:
            if not suppresses:
                self._count(attrs)
            return
        self._open.append((tag, suppresses))
        self._suppressing += suppresses
        self._count(attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # HTML ignores a self-closing slash on a non-void element, so ``<template/>`` opens one,
        # as a browser parses it: what follows is inert until its end tag (fail-closed).
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        """Close ``tag`` and whatever it still holds open. An end tag that opened nothing is
        ignored, so a stray one never ends a hidden or inert region early."""
        at = next((i for i in range(len(self._open) - 1, -1, -1) if self._open[i][0] == tag), None)
        if at is None:
            return
        for _tag, suppresses in self._open[at:]:
            self._suppressing -= suppresses
        del self._open[at:]


def view_anchors(dom: str) -> frozenset[str]:
    """The test ids a dumped page's rendered elements carry (§8.3), read from their attributes.
    A product's page is read this way (SIP-0109 §24co items 5, 12 and 13), and so is the qa role's
    reading of a sample application's (#2776). These don't count:
    - a ``data-testid="…"`` in a script's text or a text node, which is no element;
    - an element inside a ``<template>``, whose content is never connected to the document;
    - an element inside a ``<noscript>``, which a scripted page never renders;
    - an element its own markup or an ancestor's hides (``hidden_in_markup``).

    An inert or hidden element that never closes leaves every element after it uncounted, so a
    page can only lose anchors and read broken, never gain one (fail-closed)."""
    parser = _Anchors()
    parser.feed(dom)
    parser.close()
    return frozenset(parser.found)


# --- the real steps ---------------------------------------------------------------------------


def _npm_install(frontend: Path) -> str | None:
    argv = ["npm", "install", "--no-audit", "--no-fund", "--loglevel=error"]
    try:
        completed = run_bounded_sync(argv, cwd=frontend, timeout=_NPM_INSTALL_TIMEOUT_S)
    except OSError as e:
        return f"{type(e).__name__}: {e}"
    if completed.timed_out:
        return f"{' '.join(argv)} timed out after {_NPM_INSTALL_TIMEOUT_S}s"
    if completed.returncode != 0:
        return " ".join(completed.stderr.decode("utf-8", "replace").split())[-500:]
    return None


def _prepare(workspace: Path, argv: tuple[str, ...], timeout_s: float) -> str | None:
    """The probe profile's preparation, within its own limit (#827: a Next app is built before
    it can serve)."""
    try:
        completed = run_bounded_sync(argv, cwd=workspace, timeout=timeout_s)
    except OSError as e:
        return f"{type(e).__name__}: {e}"
    if completed.timed_out:
        return f"{' '.join(argv)} timed out after {timeout_s}s"
    if completed.returncode != 0:
        output = completed.stderr or completed.stdout
        return " ".join(output.decode("utf-8", "replace").split())[-500:]
    return None


def _start(cwd: Path, argv: list[str]) -> subprocess.Popen | None:
    """Each server in a session of its own: ``npx`` starts the dev server as a child, and
    stopping ``npx`` alone left that child serving, and writing into the workspace being removed
    (found by the live check on roll 4's app)."""
    try:
        return subprocess.Popen(  # noqa: S603 — fixed argv, workspace-scoped
            argv,
            cwd=str(cwd),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as e:
        logger.warning("route rendering: could not start %s: %s", argv[0], e)
        return None


def _stop(proc: subprocess.Popen | None) -> None:
    """The server's whole process group: the launcher and everything it started."""
    if proc is not None:
        stop_group(proc)


def _ready(url: str, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(url, timeout=3).status_code < 500:
                return True
        time.sleep(1)
    return False


def _seed(url: str, body: Mapping[str, Any]) -> Any:
    with contextlib.suppress(httpx.HTTPError, ValueError):
        response = httpx.post(url, json=dict(body), timeout=10)
        if response.is_success:
            return response.json()
    return None


def _dump_dom(url: str) -> str | None:
    argv = [BROWSER, *DUMP_DOM_FLAGS, url]
    try:
        completed = run_bounded_sync(argv, cwd=None, timeout=DUMP_DOM_TIMEOUT_S)
    except OSError as e:
        logger.warning("route rendering: %s could not read %s: %s", BROWSER, url, e)
        return None
    if completed.timed_out:
        logger.warning(
            "route rendering: %s could not read %s: no exit within %ss",
            BROWSER,
            url,
            DUMP_DOM_TIMEOUT_S,
        )
        return None
    return completed.stdout.decode("utf-8", "replace") or None


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
