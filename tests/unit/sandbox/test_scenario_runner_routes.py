"""The scenario runner reads a started tree's client routes (SIP-0109 §24co, §8.3; SIP-0113 §4.1).

The app is started from its declaration in the disposable copy, as every evaluation's is, and each
route's page is read live by the evaluator image's driver on the app network (SIP-0109 §24fb,
#2782), given the virtual time the qa role's reading of a sample application's gives it. The
browser's container is the fake's, answering each URL as ``route_reading.mjs`` would.

What bugs would these catch?
- a test id on an element a stylesheet hides counted as rendered, which a dumped DOM can't tell
  from a shown one (#2782); or an id counted that the markup's own rule doesn't count;
- a page given another virtual time than a sample application's, so one product reads differently;
- a page read at the app's name, which a UI server may refuse, or off the declared UI base;
- a catch-all route read as written (``*``), so no page is read at all (#2754);
- a parameterized route read with its parameter unfilled, or its seed sent through the scenarios'
  API prefix rather than to the app's own address (§10n ruling 8);
- a test id in a script's text counted as rendered;
- a page nothing read reported with test ids, or with no reason.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest

from squadops.campaigns.evaluator_trees import FileTree
from squadops.capabilities.handlers.route_rendering import PAGE_VIRTUAL_TIME_MS
from squadops.scenarios.runner import DeclaredStart, RouteReading, RouteRequest, TreeEvaluation
from squadops.tools.exceptions import ToolContainerError
from squadops.tools.models import ContainerResult, ContainerSpec
from tests.unit.sandbox.test_scenario_runner import EVALUATOR, TREE, _Container, _runner

NETWORK = "squadops-sandbox-apps"
APP_IP = "10.89.0.7"
START = DeclaredStart(
    start=("python3", "-m", "shelfkeeper"),
    port=8000,
    ready_kind="http",
    ready_path="/healthz",
    ready_timeout_seconds=5.0,
    configuration_revision=4,
    api_port=8000,
    api_path="/api",
    ui_port=5173,
    ui_path="",
)
SEED = {
    "method": "POST",
    "path": "/shelves",
    "json": {"title": "Field notes"},
    "param": "shelf_id",
    "segment": ":shelf_id",
}


def _dom(*ids: str, script: str = "") -> str:
    body = "".join(f'<div data-testid="{i}"></div>' for i in ids)
    return f"<html><body>{body}<script>{script}</script></body></html>\n"


def _route_request(spec: ContainerSpec) -> dict | None:
    """The route the evaluator's driver was asked to read, when ``spec`` is such a request."""
    if spec.image != EVALUATOR or not spec.stdin:
        return None
    return json.loads(spec.stdin).get("route")


def _live(dom: str, *, hidden: tuple[str, ...] = (), **answer) -> str:
    """The driver's answer for a page whose markup is ``dom``: every test id shown, but those the
    live page hides (``hidden``), as ``route_reading.mjs`` writes it."""
    ids = sorted(set(re.findall(r'data-testid="([^"]+)"', dom)))
    return json.dumps(
        {
            "route": {
                "dom": dom,
                "visible": [i for i in ids if i not in hidden],
                "hidden": sorted(hidden),
                **answer,
            }
        }
    )


class _Browser(_Container):
    """The app network, with the driver's live reading answered by the URL it was asked for.
    ``pages`` maps a URL to its markup, read with every id shown, or to a whole answer."""

    def __init__(self, pages: dict[str, str], *, exit_code: int = 0, fails: bool = False) -> None:
        super().__init__()
        self.pages, self.exit_code, self.fails = pages, exit_code, fails

    async def run(self, spec: ContainerSpec) -> ContainerResult:
        request = _route_request(spec)
        if request is not None:
            self.specs.append(spec)
            if self.fails:
                raise ToolContainerError("docker: no such network")
            page = self.pages.get(request["url"], "")
            answer = page if page.startswith("{") else _live(page)
            return ContainerResult("", self.exit_code, answer, "")
        return await super().run(spec)


def _app(seen: list, *, created: dict | None = None, status: int = 201):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.host, request.url.port, request.url.path))
        if request.method == "POST":
            seen.append(json.loads(request.content))
            return httpx.Response(status, json=created if created is not None else {})
        return httpx.Response(200, text="ok")

    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _ip(name: str) -> str:
    assert name.startswith("squadops-app-eval-")
    return APP_IP


async def _read(tmp_path, container, routes, *, start=START, app=None, **kw) -> TreeEvaluation:
    runner = _runner(
        tmp_path,
        container,
        app=app or _app([]),
        app_network=kw.pop("app_network", NETWORK),
        resolve_host=_ip,
    )
    return await runner.evaluate_tree(
        tree=TREE,
        tree_identity=FileTree.of(TREE).identity,
        executable={"run.sh"},
        stack=None,
        declared=start,
        scenarios=[],
        environment={},
        pages=[],
        routes=routes,
    )


def _url(path: str) -> str:
    return f"http://{APP_IP}:5173{path}"


async def test_each_route_is_read_by_the_images_driver_at_the_apps_ip_on_the_ui_base(tmp_path):
    """The reading end to end. Bugs caught: another program run in the image than its driver, or
    a page given another virtual time than a sample application's; the page read at the app's
    name or off its UI base; the browser given a route out or a privilege; a catch-all read as
    ``*``; a test id in a script's text counted."""
    container = _Browser(
        {
            _url("/"): _dom("shelf-list", "add-link", script="h = '<p data-testid=\"ghost\">'"),
            _url("/__squadops_unmatched__"): _dom("not-found"),
        }
    )

    result = await _read(tmp_path, container, [RouteRequest("/"), RouteRequest("*")])

    assert result.routes == (
        RouteReading("/", "/", ("add-link", "shelf-list")),
        RouteReading("*", "/__squadops_unmatched__", ("not-found",)),
    )
    browsers = [s for s in container.specs if _route_request(s) is not None]
    assert [_route_request(s) for s in browsers] == [
        {"url": _url("/"), "settle_ms": PAGE_VIRTUAL_TIME_MS},
        {"url": _url("/__squadops_unmatched__"), "settle_ms": PAGE_VIRTUAL_TIME_MS},
    ]
    for spec in browsers:
        # The image's own entrypoint, its driver: nothing else is run in it.
        assert (spec.entrypoint, spec.command) == (None, None)
        assert (spec.network, spec.volumes, spec.env) == (NETWORK, (), ())
        assert spec.cap_drop_all and spec.no_new_privileges
    # The app was torn down after the pages were read: nothing is left running.
    assert container.torn_down[-2:] == ["stop cid-detached", "remove cid-detached"]


async def test_an_id_counts_only_where_the_markup_and_the_live_page_both_show_it(tmp_path):
    """SIP-0109 §24fb (#2782), entered at ``evaluate_tree``, the call an acceptance makes. The
    page's markup carries ``promo`` on an element a stylesheet's rule hides, which the driver
    reports hidden; and the driver claims ``ghost``, which the markup carries only in a script's
    text. Bugs caught: the hidden id counted, so an anchor nobody can see reads as rendered (the
    issue); the live page's word taken alone, so an id gains a page the markup's rule refuses;
    or what the navigation ended at lost from the record."""
    dom = _dom("runs-view", "promo", script="h = '<p data-testid=\"ghost\">'")
    answer = json.dumps(
        {
            "route": {
                "dom": dom,
                "visible": ["ghost", "runs-view"],
                "hidden": ["promo"],
                "final_url": _url("/login"),
                "status": 200,
            }
        }
    )

    result = await _read(tmp_path, _Browser({_url("/runs"): answer}), [RouteRequest("/runs")])

    assert result.routes == (
        RouteReading(
            "/runs",
            "/runs",
            ("runs-view",),
            hidden=("promo",),
            final_url=_url("/login"),
            status=200,
        ),
    )


async def test_a_parameterized_route_is_read_once_its_seed_brought_its_page_into_being(tmp_path):
    """§8.3's seed, sent to the app's own address with the path as the manifest writes it
    (§10n ruling 8), never through the declared API prefix. Bugs caught: the seed sent under
    ``/api``; the page read with ``:shelf_id`` unfilled; the seed's body lost."""
    seen: list = []
    container = _Browser({_url("/shelves/sh-41"): _dom("shelf-detail")})

    result = await _read(
        tmp_path,
        container,
        [RouteRequest("/shelves/:shelf_id", SEED)],
        app=_app(seen, created={"id": "sh-41"}),
    )

    assert result.routes == (
        RouteReading("/shelves/:shelf_id", "/shelves/sh-41", ("shelf-detail",)),
    )
    [app] = [s for s in container.specs if s.name and s.name.startswith("squadops-app-eval-")]
    posted = seen.index(("POST", app.name, 8000, "/shelves"))
    assert seen[posted + 1] == {"title": "Field notes"}


@pytest.mark.parametrize(
    ("container", "start", "app", "network", "route", "reading"),
    [
        (
            _Browser({}),
            DeclaredStart(**{**START.__dict__, "ui_port": None}),
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading(
                "/", None, None, "the start declares no ui_base, so no page of it can be read"
            ),
        ),
        (
            _Browser({}),
            START,
            None,
            NETWORK,
            RouteRequest("/shelves/:shelf_id"),
            RouteReading("/shelves/:shelf_id", None, None, "no seed brings its page into being"),
        ),
        (
            _Browser({}),
            START,
            "refused",
            NETWORK,
            RouteRequest("/shelves/:shelf_id", SEED),
            RouteReading(
                "/shelves/:shelf_id", None, None, "its seed's create was refused or named no id"
            ),
        ),
        (
            _Browser({}, exit_code=133),
            START,
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading("/", "/", None, "the browser exited 133"),
        ),
        (
            _Browser({}),
            START,
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading("/", "/", None, "the browser read no page"),
        ),
        (
            _Browser({}, fails=True),
            START,
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading(
                "/", "/", None, "the browser's container didn't run: docker: no such network"
            ),
        ),
        (
            _Browser(
                {_url("/"): json.dumps({"route": {"error": "the page didn't settle in 60s"}})}
            ),
            START,
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading("/", "/", None, "the browser read no page: the page didn't settle in 60s"),
        ),
        (
            _Browser({_url("/"): json.dumps({"pages": []})}),
            START,
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading("/", "/", None, "the browser's answer couldn't be read"),
        ),
        (
            _Browser({_url("/"): '{"route": {"dom": "<html>"'}),
            START,
            None,
            NETWORK,
            RouteRequest("/"),
            RouteReading("/", "/", None, "the browser's answer couldn't be read"),
        ),
    ],
    ids=[
        "no-ui-base",
        "no-seed",
        "a-seed-refused",
        "the-browser-crashed",
        "nothing-dumped",
        "the-container-didnt-run",
        "the-driver-says-why",
        "an-older-drivers-answer",
        "a-cut-off-answer",
    ],
)
async def test_a_page_nothing_read_is_unread_with_why(
    tmp_path, container, start, app, network, route, reading
):
    """SIP-0096: a page never read has no test ids, and says why. Bugs caught: a page with no
    reading reported as an empty one (which the judgement would read as broken, not unread), or
    a crashed browser's partial output read as the page."""
    result = await _read(
        tmp_path,
        container,
        [route],
        start=start,
        app=_app([], status=409) if app == "refused" else None,
        app_network=network,
    )

    assert result.routes == (reading,)


async def test_off_the_app_network_or_without_the_image_no_page_is_read(tmp_path):
    """The browser reaches the app only on the app network, and only from the evaluator's image.
    Bug caught: a page read by a browser on the host, outside the sandbox's posture."""
    absent = _Browser({})
    absent._image_present = False

    off = await _read(tmp_path / "off", _Browser({}), [RouteRequest("/")], app_network=None)
    gone = await _read(tmp_path / "gone", absent, [RouteRequest("/")])

    assert off.routes == (
        RouteReading("/", None, None, "no app network, so no browser can reach the app"),
    )
    assert gone.routes == (
        RouteReading("/", None, None, f"the evaluator's image is absent: {EVALUATOR}"),
    )


def test_a_reading_crosses_the_wire_as_it_was_and_an_older_service_answers_none():
    """The runtime reads the service's answer (``TreeEvaluation.from_dict``). Bugs caught: an
    unread page's ``None`` arriving as an empty reading, so it is judged broken; an answer with no
    ``routes`` key (a service that predates §24co) failing, rather than leaving each route
    unread."""
    live = RouteReading(
        "/", "/", ("shelf-list",), hidden=("promo",), final_url=_url("/"), status=200
    )
    evaluation = TreeEvaluation(
        "t" * 64, started=True, routes=(live, RouteReading("*", None, None, "why"))
    )
    wire = json.loads(json.dumps(evaluation.as_dict()))
    older = {k: v for k, v in wire.items() if k != "routes"}
    # A service from before §24fb answers no ``hidden``, ``final_url`` or ``status``.
    before = {**wire, "routes": [{k: r[k] for k in ("route", "path", "testids", "detail")} for r in wire["routes"]]}  # fmt: skip

    assert TreeEvaluation.from_dict(wire).routes == evaluation.routes
    assert TreeEvaluation.from_dict(older).routes == ()
    assert TreeEvaluation.from_dict(before).routes == (
        RouteReading("/", "/", ("shelf-list",)),
        RouteReading("*", None, None, "why"),
    )
    request = RouteRequest("/shelves/:shelf_id", SEED)
    assert RouteRequest.from_dict(json.loads(json.dumps(request.as_dict()))) == request


async def test_the_routes_are_read_after_the_quality_reading_and_the_scenarios(tmp_path):
    """A route's seed writes to the instance, so it comes last. Bug caught: the routes read first,
    so a seeded record changes the pages Lighthouse and axe measure, or what a scenario finds."""
    from tests.unit.sandbox.test_scenario_runner import _ANSWER, SCENARIO

    events: list = []

    class _Ordered(_Browser):
        async def run(self, spec):
            if _route_request(spec) is not None:
                events.append("route")
            elif spec.image == EVALUATOR:
                events.append("quality")
                return ContainerResult("", 0, json.dumps(_ANSWER) + "\n", "")
            return await super().run(spec)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/shelves":
            events.append("seed")
            return httpx.Response(201, json={"id": "sh-1"})
        if request.url.path.startswith("/api/counters/"):
            events.append("scenario")
            return httpx.Response(200, json={"name": "apples", "count": 1})
        return httpx.Response(200, text="ok")

    runner = _runner(
        tmp_path,
        _Ordered({}),
        app=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        app_network=NETWORK,
        resolve_host=_ip,
    )
    await runner.evaluate_tree(
        tree=TREE, tree_identity=FileTree.of(TREE).identity, executable={"run.sh"}, stack=None,
        declared=START, scenarios=[SCENARIO], environment={}, pages=["/"],
        routes=[RouteRequest("/shelves/:shelf_id", SEED)],
    )  # fmt: skip

    assert events == ["quality", "scenario", "seed", "route"]


async def test_a_route_is_read_under_the_declared_ui_bases_path(tmp_path):
    """SIP-0113 §4.1: a page is "a path from its declared UI base". Bug caught: a product served
    under a base path read at its origin's root, so every one of its pages reads broken."""
    container = _Browser({f"http://{APP_IP}:5173/shelf/add": _dom("add-view")})

    result = await _read(
        tmp_path,
        container,
        [RouteRequest("/add")],
        start=DeclaredStart(**{**START.__dict__, "ui_path": "/shelf"}),
    )

    assert result.routes == (RouteReading("/add", "/add", ("add-view",)),)
