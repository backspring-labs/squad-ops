"""A repository-backed product's client routes, rendered on its candidate started from its declared
start, in the sandbox (SIP-0109 §24co, §24bv point 3, §8.3; SIP-0112 contract 7, H.7).

The runner is the sandbox's own (``ContainerScenarioRunner``), the browser's container the fake's,
answering each URL as Chromium's dumped DOM would. The product is invented: ``shelfkeeper``, made
from a blueprint, its approved manifest naming four routes and a create.

What bugs would these catch?
- a route held because its page was read, with nothing on it showing its view: the root anchor
  the judgement keys on (#659) taken from somewhere other than the approved manifest, or a route
  with no anchor read as rendered;
- a route the app doesn't serve read as unread, not broken, so an increment that dropped a page is
  only ever blocked, never rejected (the sample-app rule reads it broken);
- every route passed or skipped when nothing could start the product: no start declaration, one
  the runner can't read, a secret nobody approved, no runner, or a start that failed (contract 7);
- the candidate read other than the one delivery verified;
- the reason a route wasn't read lost from what the campaign reads.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

import pytest

from adapters.sandbox.scenario_runner import ContainerScenarioRunner
from squadops.campaigns.acceptance import Held, RouteResult
from squadops.campaigns.product_routes import (
    NO_ANCHOR,
    NO_ANCHOR_REQUESTED,
    NO_MANIFEST,
    SHARED_ANCHOR,
    ProductRoutes,
)
from squadops.campaigns.runner_acceptance import CandidateNotDelivered, SandboxTree
from squadops.projects.development_configuration import (
    Commands,
    DevelopmentConfiguration,
    EntryPoint,
    Readiness,
    StartDeclaration,
)
from squadops.projects.initialization import ProjectInitialization
from squadops.sandbox.models import compute_revision_id
from squadops.scenarios.declared_routes import DeclaredStartRoutes, product_start
from squadops.scenarios.runner import RunnerNotReached, RunnerUnavailable
from tests.unit.campaigns.test_runner_acceptance_sandbox import HEAD, _profile
from tests.unit.sandbox.test_scenario_runner import EVALUATOR
from tests.unit.sandbox.test_scenario_runner_routes import _app, _Browser, _dom, _ip, _live

APP_IP = "10.89.0.7"
ROUTES = ["/", "/add", "/shelves/:shelf_id", "*", "/about", "/tags/:tag"]
MANIFEST = """
version: 1
kind: interface_manifest
project_id: shelfkeeper
stack: fullstack_fastapi_react
entities:
  - name: Shelf
    fields:
      - { name: id, type: string, required: true, generated: true }
      - { name: title, type: string, required: true }
api:
  base_path: ""
  request_shapes:
    ShelfCreate:
      required: [title]
  endpoints:
    - { method: GET, path: /shelves, summary: list shelves, response: "list[Shelf]" }
    - { method: POST, path: /shelves, summary: add a shelf, request: ShelfCreate,
        response: Shelf, success_status: 201 }
    - { method: GET, path: "/shelves/{shelf_id}", summary: one shelf, response: Shelf }
frontend:
  routes:
    - { path: "/", view: ShelfListView, testids: [shelf-list, add-shelf-link] }
    - { path: "/add", view: AddShelfView, testids: [add-shelf-view, shelf-title-input] }
    - { path: "/shelves/:shelf_id", view: ShelfView, testids: [shelf-detail] }
    - { path: "*", view: NotFoundView, testids: [not-found-view] }
    - { path: "/about", view: AboutView }
    - { path: "/tags/:tag", view: TagView, testids: [tag-view] }
"""
INITIALIZATION = ProjectInitialization(
    "prj-shelf", "a" * 40, "main", "fullstack_fastapi_react", "sha256:m", MANIFEST, (), "owner",
    datetime(2026, 10, 28, 12, 0, tzinfo=UTC),
)  # fmt: skip
START = StartDeclaration(
    working_directory=".",
    start=("python3", "-m", "shelfkeeper", "serve"),
    readiness=Readiness("http", "http://127.0.0.1:8000/healthz", 20),
    entry_points=(
        EntryPoint("http_base", "http://127.0.0.1:8000/"),
        EntryPoint("ui_base", "http://127.0.0.1:5173/"),
    ),
    install=(("pip", "install", "-e", "."),),
)
#: Each page as a correct candidate renders it.
PAGES = {
    f"http://{APP_IP}:5173/": _dom("shelf-list", "add-shelf-link"),
    f"http://{APP_IP}:5173/add": _dom("add-shelf-view"),
    f"http://{APP_IP}:5173/shelves/sh-9": _dom("shelf-detail"),
    f"http://{APP_IP}:5173/__squadops_unmatched__": _dom("not-found-view"),
    f"http://{APP_IP}:5173/about": _dom(),
}
CHANGES = {"shelfkeeper/web.py": b"PAGES = 5\n"}


async def render_product_routes(
    *, runner, requested_routes=None, accepted_pages=None, **kw
) -> ProductRoutes:
    """The renderer the runtime root builds over the sandbox's runner, rendering once."""
    return await DeclaredStartRoutes(runner).render(
        requested_routes=requested_routes or {}, accepted_pages=accepted_pages or {}, **kw
    )


def _configuration(start=START) -> DevelopmentConfiguration:
    return DevelopmentConfiguration(
        project_id="prj-shelf",
        revision=6,
        validated_at_commit="a" * 40,
        project_type="service",
        target="python",
        stack="fullstack_fastapi_react",
        commands=Commands(working_directory=".", checks=(), start=start),
        instruction_sources=(),
    )


def _runner(tmp_path, container, seen=None) -> ContainerScenarioRunner:
    return ContainerScenarioRunner(
        container=container,
        root=tmp_path / "sandbox",
        image="sandbox:pinned",
        http_client_factory=_app(seen if seen is not None else [], created={"id": "sh-9"}),
        poll_interval_seconds=0.01,
        app_network="squadops-sandbox-apps",
        evaluator_image=EVALUATOR,
        resolve_host=_ip,
    )


def _candidate() -> tuple[SandboxTree, str]:
    tree = SandboxTree(HEAD, changes=CHANGES)
    return tree, compute_revision_id(tree.content, frozenset())


async def _render(tmp_path, *, pages=PAGES, configuration=None, runner="sandbox", **kw):
    candidate, revision = _candidate()
    return await render_product_routes(
        profile=kw.pop("profile", _profile(client_routes=ROUTES)),
        configuration=configuration or _configuration(),
        initialization=kw.pop("initialization", INITIALIZATION),
        runner=_runner(tmp_path, _Browser(pages)) if runner == "sandbox" else runner,
        candidate=candidate,
        verified_candidate_revision=kw.pop("verified", revision),
        requested_routes=kw.pop("requested", {}),
        accepted_pages=kw.pop("accepted", {}),
    )


def _held(routes: ProductRoutes) -> dict[str, tuple[str, str]]:
    return {r.path: (str(r.held), r.detail) for r in routes.results}


async def test_each_route_renders_its_view_on_the_candidate_started_from_its_declaration(tmp_path):
    """The reading end to end. Bugs caught: a route held with no anchor of its view on the page;
    the catch-all read as written; the parameterized route never brought into being; the started
    tree other than the candidate, or the start other than the declared one."""
    container = _Browser(PAGES)
    candidate, revision = _candidate()

    routes = await render_product_routes(
        profile=_profile(client_routes=ROUTES),
        configuration=_configuration(),
        initialization=INITIALIZATION,
        runner=_runner(tmp_path, container),
        candidate=candidate,
        verified_candidate_revision=revision,
    )

    assert _held(routes) == {
        "*": ("held", ""),
        "/": ("held", ""),
        "/about": ("blocked_unverified", NO_ANCHOR),
        "/add": ("held", ""),
        "/shelves/:shelf_id": ("held", ""),
        "/tags/:tag": ("blocked_unverified", ""),
    }
    # No create carries ``tag``: nothing brings its page into being, and the verdict says so.
    [tag] = [r for r in routes.results if r.path == "/tags/:tag"]
    assert tag.unseeded
    assert routes.record["start"] == {
        "tree_identity": candidate.file_tree.identity,
        "configuration_revision": 6,
        "started": True,
        "detail": None,
    }
    by_route = {r["route"]: r for r in routes.record["routes"]}
    assert by_route["/shelves/:shelf_id"] == {
        "route": "/shelves/:shelf_id",
        "source": "approved_manifest",
        "held": "held",
        "anchor": "shelf-detail",
        "read_at": "/shelves/sh-9",
        "seen": ["shelf-detail"],
        "detail": None,
    }
    # The declared start, in a copy of the candidate: its install, then its own start argv.
    setup, app = [s for s in container.specs if s.image == "sandbox:pinned"]
    assert (setup.command, app.command) == (
        ["pip", "install", "-e", "."],
        ["python3", "-m", "shelfkeeper", "serve"],
    )
    assert container.held[0] == candidate.content


@pytest.mark.parametrize(
    "page",
    [
        _dom("shelf-list"),
        _dom("shelf-title-input"),
        "<html><body><h1>404 Not Found</h1></body></html>",
        # The outside review's P2 on 8c09cd4f: a fallback page carrying the view's anchor only in an
        # inert template (or a noscript), which Chromium's dump keeps.
        '<html><body><p data-testid="not-found-view"></p><template><form '
        'data-testid="add-shelf-view"></form></template></body></html>',
        '<html><body><p data-testid="not-found-view"></p><noscript><form '
        'data-testid="add-shelf-view"></form></noscript></body></html>',
        # §24co item 13. A script that sends /add to / leaves home's view in the dump (read live).
        _dom("shelf-list", "add-shelf-link"),
        _dom("not-found-view"),
        '<html><body><p data-testid="not-found-view"></p><form data-testid="add-shelf-view" '
        'hidden=""></form></body></html>',
        '<html><body><p data-testid="not-found-view"></p><section style="display: none"><form '
        'data-testid="add-shelf-view"></form></section></body></html>',
        '<html><body><div aria-hidden="true"><form data-testid="add-shelf-view"></form></div>'
        "</body></html>",
    ],
    ids=[
        "another-views-page",
        "its-root-anchor-missing",
        "the-app-doesnt-serve-it",
        "a-fallback-with-the-anchor-only-in-a-template",
        "a-fallback-with-the-anchor-only-in-a-noscript",
        "a-redirect-that-renders-home",
        "a-fallback-that-renders-another-view",
        "the-anchor-hidden-by-its-attribute",
        "the-anchor-hidden-by-an-ancestors-inline-style",
        "the-anchor-under-an-aria-hidden-ancestor",
    ],
)
async def test_a_route_whose_page_lacks_its_views_root_anchor_is_broken(tmp_path, page):
    """§8.3 and #659, as a sample application reads it: a page read without its view's root
    anchor is broken, so the increment is rejected, not merely blocked. Bugs caught: any page
    read counted as rendered; one of the view's other anchors taken for its root; a page the app
    doesn't serve (its 404 page, or another view's) read as unread."""
    routes = await _render(tmp_path, pages={**PAGES, f"http://{APP_IP}:5173/add": page})

    [add] = [r for r in routes.results if r.path == "/add"]
    assert (add.held, add.missing) == (Held.BROKEN, ("add-shelf-view",))


async def test_a_route_whose_anchor_a_stylesheet_hides_is_broken_and_says_the_element_is_there(
    tmp_path,
):
    """SIP-0109 §24fb (#2782), entered at the renderer acceptance calls
    (``DeclaredStartRoutes.render``), over the sandbox's runner. The page's markup carries
    ``/add``'s root anchor, and the live page hides it: a class whose rule says ``display: none``,
    which a dumped DOM can't tell from a shown element. Bugs caught: the route held, crediting a
    view nobody can see (the issue); the route broken with nothing said, so a repair looks for a
    missing element that is there; or the hidden ids lost from the route's record."""
    hidden = _live(_dom("add-shelf-view", "shelf-title-input"), hidden=("add-shelf-view",))

    routes = await _render(tmp_path, pages={**PAGES, f"http://{APP_IP}:5173/add": hidden})

    [add] = [r for r in routes.results if r.path == "/add"]
    assert (add.held, add.missing) == (Held.BROKEN, ("add-shelf-view",))
    assert add.detail == (
        "its view's root anchor 'add-shelf-view' is on the page, on an element the page doesn't "
        "show: a stylesheet's rule hides it or one of its parents"
    )
    [record] = [r for r in routes.record["routes"] if r["route"] == "/add"]
    assert (record["seen"], record["hidden"]) == (["shelf-title-input"], ["add-shelf-view"])
    # A page that hides nothing records no such key, as before.
    [home] = [r for r in routes.record["routes"] if r["route"] == "/"]
    assert "hidden" not in home


async def test_a_page_the_browser_never_read_is_blocked_with_the_runners_reason(tmp_path):
    """SIP-0096: a page nothing read is unread, never broken, and the verdict says why. Bug
    caught: the runner's reason lost, so the campaign and a successor's brief read only "not
    rendered" for a page the browser couldn't read."""
    pages = {url: dom for url, dom in PAGES.items() if not url.endswith("/add")}

    routes = await _render(tmp_path, pages=pages)

    assert _held(routes)["/add"] == ("blocked_unverified", "the browser read no page")


@pytest.mark.parametrize(
    ("page", "held"),
    [(_dom("add-shelf-view"), Held.HELD), (_dom("not-found-view"), Held.BROKEN)],
    ids=["landed-on-its-target", "landed-elsewhere"],
)
async def test_a_declared_redirect_shares_its_targets_root_without_blocking_either(
    tmp_path, page, held
):
    """#3876, §24fw: the redirect is meant to show the target's view, so the shared root is no
    clash (§24co item 13). Bug caught: both routes blocked as indistinguishable."""
    manifest = INITIALIZATION.manifest + (
        '    - { path: "/new", view: NewRedirect, redirects_to: "/add" }\n'
    )

    routes = await _render(
        tmp_path,
        pages={**PAGES, f"http://{APP_IP}:5173/new": page},
        profile=_profile(client_routes=[*ROUTES, "/new"]),
        initialization=dataclasses.replace(INITIALIZATION, manifest=manifest),
    )

    by_path = {r.path: r.held for r in routes.results}
    assert (by_path["/new"], by_path["/add"]) == (held, Held.HELD)


def _with(start, **kw):
    return dataclasses.replace(start, **kw)


@pytest.mark.parametrize(
    ("configuration", "detail"),
    [
        (_configuration(start=None), "no start declaration: the Project declares no start"),
        (
            _configuration(
                start=_with(
                    START, evaluation_environment=(("SHELF_TOKEN", "secret://shelf_token"),)
                )
            ),
            "secret not available: the start declares SHELF_TOKEN, and no approval releases it",
        ),
        (
            _configuration(
                start=_with(START, readiness=Readiness("command", "python3 -m probe", 20))
            ),
            "no runner: no runner for readiness 'command'",
        ),
        (
            _configuration(start=_with(START, entry_points=())),
            "no start declaration: the declaration names no entry_points: contract 7 declares "
            "at least one",
        ),
    ],
    ids=["none", "a-secret-nobody-approved", "a-command-readiness", "malformed"],
)
async def test_without_a_start_the_runner_can_run_every_route_is_blocked_naming_why(
    tmp_path, configuration, detail
):
    """Contract 7 (SIP-0112 §8.2.1): no declaration, or one that can't be run, blocks every
    route with its reason, and nothing is started. Bugs caught: the gap relaxed, so routes pass
    or vanish; a secret started without, so a start that needed it reads as the app's failure."""
    container = _Browser(PAGES)
    candidate, revision = _candidate()

    routes = await render_product_routes(
        profile=_profile(client_routes=ROUTES),
        configuration=configuration,
        initialization=INITIALIZATION,
        runner=_runner(tmp_path, container),
        candidate=candidate,
        verified_candidate_revision=revision,
    )

    assert set(_held(routes).values()) == {("blocked_unverified", detail)}
    assert container.specs == []


class _FailingSetup(_Browser):
    async def run(self, spec):
        if spec.image == "sandbox:pinned":
            self.specs.append(spec)
            from squadops.tools.models import ContainerResult

            return ContainerResult("", 2, "", "pip: no matching distribution\n")
        return await super().run(spec)


class _Unavailable:
    async def evaluate_tree(self, **kw):
        raise RunnerUnavailable("the sandbox service is unreachable: refused")


@pytest.mark.parametrize(
    ("runner", "detail"),
    [
        ("failing", "start failed: setup step 1 exited 2"),
        (None, "no runner: this runtime runs no scenario runner"),
        (_Unavailable(), "no runner: the sandbox service is unreachable: refused"),
    ],
    ids=["a-start-that-fails", "no-runner", "the-runner-unreachable"],
)
async def test_a_start_that_fails_or_no_runner_blocks_every_route(tmp_path, runner, detail):
    """Contract 7's "start failed" and §4.1's "no runner". Bugs caught: a failed start read as
    every page broken, so the squad is told its pages are wrong when nothing ran; or no runner
    read as nothing to render."""
    if runner == "failing":
        runner = _runner(tmp_path, _FailingSetup(PAGES))

    routes = await _render(tmp_path, runner=runner)

    assert set(_held(routes).values()) == {("blocked_unverified", detail)}


async def test_a_runner_that_couldnt_be_asked_is_never_a_blocked_route(tmp_path):
    """#3803. Bug caught: a sandbox restarting under an increment's acceptance blocking its routes,
    so the Campaign sends a change nobody read to repair."""

    class _Away:
        async def evaluate_tree(self, **kw):
            raise RunnerNotReached("the sandbox service is unreachable, away for 900 s")

    with pytest.raises(RunnerNotReached, match="away for 900 s"):
        await _render(tmp_path, runner=_Away())


@pytest.mark.parametrize(
    ("profile", "initialization", "expected"),
    [
        (_profile(), INITIALIZATION, {}),
        (_profile(client_routes=[]), INITIALIZATION, {}),
        (
            _profile(client_routes=["/"]),
            None,
            {"/": ("blocked_unverified", NO_MANIFEST)},
        ),
        (
            _profile(client_routes=["/"]),
            dataclasses.replace(INITIALIZATION, manifest="frontend: [unclosed"),
            {"/": ("blocked_unverified", NO_MANIFEST)},
        ),
    ],
    ids=["no-blueprint", "no-routes", "no-initialization", "an-unreadable-manifest"],
)
async def test_routes_apply_only_where_the_profile_names_them_and_need_their_anchors(
    tmp_path, profile, initialization, expected
):
    """§24bv point 3: not applicable where the profile names no route. Where it names some, the
    anchors are the approved manifest's: none readable blocks every route. Bug caught: a route
    judged with no anchor, which reads any page as rendered."""
    routes = await _render(tmp_path, profile=profile, initialization=initialization)

    assert _held(routes) == expected
    assert (routes.record is None) == (not expected)


async def test_a_candidate_other_than_the_verified_one_is_never_read(tmp_path):
    """§24cl item 4's rule, for the routes. Bug caught: the pages read on a tree delivery never
    verified, so an increment is accepted on another candidate's pages."""
    with pytest.raises(CandidateNotDelivered, match="the routes would be read on another tree"):
        await _render(tmp_path, verified="0" * 64)


def test_the_start_is_read_from_the_configuration_at_its_revision():
    """Contract 7, as the scenario runner runs it. Bug caught: the start read from another
    revision, or its ui_base dropped, so no page can be read."""
    start, why = product_start(_configuration())

    assert why is None
    assert (start.start, start.setup, start.configuration_revision) == (
        ("python3", "-m", "shelfkeeper", "serve"),
        (("pip", "install", "-e", "."),),
        6,
    )
    assert (start.port, start.api_port, start.ui_port, start.ready_path) == (
        8000,
        8000,
        5173,
        "/healthz",
    )


def test_a_blocked_routes_reason_reaches_what_the_campaign_reads():
    """The verdict's ``blocked`` lines are what the campaign and a successor's brief read. Bug
    caught: a product route's reason dropped, so the squad is told only "not rendered"."""
    from squadops.campaigns.acceptance import increment_acceptance

    acceptance = increment_acceptance(
        (), (), (RouteResult("/add", Held.BLOCKED_UNVERIFIED, detail="start failed: boom"),)
    )

    assert acceptance.blocked == ("route /add: not rendered: start failed: boom",)


@pytest.mark.parametrize(
    "page",
    [
        _dom("archive-view"),  # the new view renders: still no anchor the request names
        "<html><body><h1>500</h1></body></html>",  # the new route is broken
        None,  # the browser read nothing there
    ],
    ids=["it-renders", "it-is-broken", "nothing-read"],
)
async def test_a_route_the_change_request_adds_is_judged_and_never_held_without_an_anchor(
    tmp_path, page
):
    """The outside review of #2777 (P2): a route the candidate adds was outside the route checks,
    so it could be broken without affecting acceptance. The change request's ``client_route``
    criteria name it, so it's in the expected set beside the pinned ones. A product's request
    carries no manifest delta (§24bv point 5), so nothing names its view's anchor: it blocks,
    whatever its page shows, and the increment can't be accepted with it. Bugs caught: an added
    route left out; one held because its page was read; the pinned routes dropped when one is
    added, so removing an existing page goes unseen."""
    archive = f"http://{APP_IP}:5173/shelves/archive"
    pages = {**PAGES, **({archive: page} if page is not None else {})}

    routes = await _render(tmp_path, pages=pages, requested={"/shelves/archive": "", "/add": ""})

    held = _held(routes)
    assert held["/shelves/archive"] == ("blocked_unverified", NO_ANCHOR_REQUESTED)
    # The pinned routes are judged as before; a route the request names and the profile pins is
    # judged once, by its pinned anchor.
    assert (held["/"], held["/add"]) == (("held", ""), ("held", ""))
    by_route = {r["route"]: r for r in routes.record["routes"]}
    assert (by_route["/shelves/archive"]["source"], by_route["/add"]["source"]) == (
        "change_request",
        "approved_manifest",
    )


async def test_an_added_route_blocks_the_increment_and_a_dropped_pinned_one_rejects_it(tmp_path):
    """The verdict the campaign reads (``increment_acceptance``). Bugs caught: an increment with
    an added route accepted; a pinned route the candidate dropped read as anything but broken."""
    from squadops.campaigns.acceptance import IncrementVerdict, increment_acceptance

    added = await _render(tmp_path / "added", requested={"/shelves/archive": ""})
    dropped = await _render(
        tmp_path / "dropped",
        pages={**PAGES, f"http://{APP_IP}:5173/add": _dom("not-found-view")},
        requested={"/shelves/archive": ""},
    )

    blocked = increment_acceptance((), (), added.results)
    rejected = increment_acceptance((), (), dropped.results)
    assert blocked.verdict is IncrementVerdict.BLOCKED_UNVERIFIED
    assert f"route /shelves/archive: not rendered: {NO_ANCHOR_REQUESTED}" in blocked.blocked
    assert rejected.verdict is IncrementVerdict.REJECTED
    assert rejected.unmet == ("route /add: missing add-shelf-view",)


async def test_a_product_with_no_blueprint_judges_the_routes_its_request_adds(tmp_path):
    """A product whose profile names no route (no blueprint, so no manifest) can still add a page
    under its ui_base. Bug caught: no pinned routes read as nothing to judge, so the added page is
    never read and the increment is accepted on its criteria alone."""
    routes = await _render(
        tmp_path, profile=_profile(), initialization=None, requested={"/report": ""}
    )

    assert _held(routes) == {"/report": ("blocked_unverified", NO_ANCHOR_REQUESTED)}


async def test_two_routes_whose_views_share_a_root_anchor_can_neither_hold(tmp_path):
    """§24co item 13: a fallback or a redirect is read broken because it shows another view's root
    anchor, which holds only while no two routes share one (#2780 makes them unique at the rails).
    Bug caught: a route held on a page that is another route's view with the same root anchor."""
    shared = MANIFEST.replace(
        "testids: [add-shelf-view, shelf-title-input]", "testids: [shelf-list, shelf-title-input]"
    )
    initialization = dataclasses.replace(INITIALIZATION, manifest=shared)

    routes = await _render(tmp_path, initialization=initialization)

    held = _held(routes)
    assert held["/"] == (
        "blocked_unverified",
        "its view's root anchor is also /add's, so its page can't be told from that one's",
    )
    assert held["/add"] == (
        "blocked_unverified",
        "its view's root anchor is also /'s, so its page can't be told from that one's",
    )
    assert held["/shelves/:shelf_id"] == ("held", "")


# --- §24cp (#2779): an added route is judged by the anchor its change request names ------------

_ARCHIVE = f"http://{APP_IP}:5173/shelves/archive"


@pytest.mark.parametrize(
    ("page", "held", "missing"),
    [
        (_dom("archive-view", "archive-row"), Held.HELD, ()),
        (_dom("shelf-list"), Held.BROKEN, ("archive-view",)),
        ("<html><body><h1>500</h1></body></html>", Held.BROKEN, ("archive-view",)),
    ],
    ids=["its-view-renders", "another-views-page", "a-server-error"],
)
async def test_an_added_route_is_judged_by_the_anchor_its_request_names(
    tmp_path, page, held, missing
):
    """#2779: the change request names the view's anchor, so the added route is judged as a
    pinned one is, by its root anchor on the page (§8.3). Bugs caught: the requested anchor never
    reaching the judgement, so an added route still only blocks; any page read held, so a broken
    new page is accepted; the record naming no anchor for it."""
    routes = await _render(
        tmp_path, pages={**PAGES, _ARCHIVE: page}, requested={"/shelves/archive": "archive-view"}
    )

    [archive] = [r for r in routes.results if r.path == "/shelves/archive"]
    assert (archive.held, archive.missing) == (held, missing)
    by_route = {r["route"]: r for r in routes.record["routes"]}
    assert (by_route["/shelves/archive"]["source"], by_route["/shelves/archive"]["anchor"]) == (
        "change_request",
        "archive-view",
    )
    # The pinned routes are judged beside it, as before.
    assert (_held(routes)["/"], _held(routes)["/add"]) == (("held", ""), ("held", ""))


async def test_an_added_route_with_its_anchor_that_nothing_read_is_blocked_with_the_reason(
    tmp_path,
):
    """SIP-0096 on an added route: a page the browser didn't read is unread, never broken, and
    never held because an anchor was named. Bug caught: a named anchor read as evidence on its
    own."""
    routes = await _render(tmp_path, requested={"/shelves/archive": "archive-view"})

    assert _held(routes)["/shelves/archive"] == ("blocked_unverified", "the browser read no page")


async def test_an_added_parameterized_route_stored_before_the_rule_still_blocks_unseeded(tmp_path):
    """Fail-closed kept (the outside review of #2780, P2 1): the rails now refuse an added route
    whose page needs a seed, and a request stored before them may still name one. Nothing seeds
    it, so it blocks, never holds, whatever anchor it names. Bug caught: the requested anchor
    taken as enough, so the route is read at its path as written (``:shelf_id`` literally)."""
    pages = {**PAGES, f"http://{APP_IP}:5173/shelves/:shelf_id/notes": _dom("notes-view")}

    routes = await _render(
        tmp_path, pages=pages, requested={"/shelves/:shelf_id/notes": "notes-view"}
    )

    [notes] = [r for r in routes.results if r.path == "/shelves/:shelf_id/notes"]
    assert (notes.held, notes.unseeded) == (Held.BLOCKED_UNVERIFIED, True)


async def test_a_pinned_route_is_judged_by_its_manifests_anchor_whatever_the_request_names(
    tmp_path,
):
    """The pin holds (§24co item 11): a route the profile pins keeps its approved manifest's
    anchor. Bug caught: a request's anchor replacing the pinned one, so a change that rewrote an
    existing page to show only the anchor its proposal named reads held."""
    pages = {**PAGES, f"http://{APP_IP}:5173/add": _dom("add-form-v2")}

    routes = await _render(tmp_path, pages=pages, requested={"/add": "add-form-v2"})

    [add] = [r for r in routes.results if r.path == "/add"]
    assert (add.held, add.missing) == (Held.BROKEN, ("add-shelf-view",))


def test_the_routes_a_stored_request_names_carry_their_anchors_in_order():
    """``requested_routes``, which delivery hands the renderer. Bugs caught: the anchor dropped on
    the way from the stored request; a second criterion on a route, naming none, blanking the
    first one's; an endpoint criterion's path taken for a page."""
    from squadops.campaigns.change_request import (
        ChangeKind,
        ChangeRequest,
        Criterion,
        IncrementBasis,
        PlacedCriterionFile,
        SurfaceKind,
        content_hash,
        stored_change_request,
    )
    from squadops.campaigns.product_routes import requested_routes

    def page(cid, route, anchor=""):
        return Criterion(cid, "s", SurfaceKind.CLIENT_ROUTE, route, "o", anchor=anchor)

    criteria = (
        page("A1", "/shelves/archive", "archive-view"),
        Criterion("A2", "s", SurfaceKind.ENDPOINT, "GET /shelves", "o"),
        page("A3", "/shelves/archive"),
        page("A4", "/add"),
    )
    request = ChangeRequest(
        "prop_shelf0001", 1, "f" * 64, ChangeKind.FEATURE, (), (), criteria, (),
        basis=IncrementBasis.CAMPAIGN_BRANCH, footprint=("web/**",),
        criterion_files=tuple(
            PlacedCriterionFile(c.id, f"web/criterion_{c.id}.test.jsx") for c in criteria
        ),
    )  # fmt: skip
    request = dataclasses.replace(
        request,
        footprint=("web/**", *(f.path for f in request.criterion_files)),
    )
    stored = stored_change_request(dataclasses.replace(request, content_hash=content_hash(request)))

    assert requested_routes(stored) == {"/shelves/archive": "archive-view", "/add": ""}
    assert list(requested_routes(stored)) == ["/shelves/archive", "/add"]


@pytest.mark.parametrize(
    ("requested", "blocked", "home"),
    [
        (
            {"/shelves/archive": "shelf-list"},
            {"/shelves/archive": "/"},
            ("blocked_unverified", SHARED_ANCHOR.format(other="/shelves/archive")),
        ),
        ({"/shelves/archive": "add-shelf-link"}, {"/shelves/archive": "/"}, ("held", "")),
        (
            {"/shelves/archive": "archive-view", "/shelves/recent": "archive-view"},
            {"/shelves/archive": "/shelves/recent", "/shelves/recent": "/shelves/archive"},
            ("held", ""),
        ),
    ],
    ids=["a pinned view's root", "another id a pinned view carries", "two added pages"],
)
async def test_an_added_route_whose_anchor_another_page_carries_never_holds(
    tmp_path, requested, blocked, home
):
    """The outside review's final round (P2), at the renderer, for a request stored before the
    rails refused it: the candidate never builds the added pages, and the app's fallback renders
    the home view (or one shared view) there, so each page shows the anchor its request named.
    Where the reused anchor is the pinned view's root, the pinned page can't be told from the
    added one either, so it's blocked too (§24co item 13); otherwise it holds by its own anchor.
    Bug caught: such a page read held, an increment accepted with a page that doesn't exist."""
    fallback = _dom("shelf-list", "add-shelf-link", "archive-view")
    pages = {**PAGES, **{f"http://{APP_IP}:5173{r}": fallback for r in requested}}

    routes = await _render(tmp_path, pages=pages, requested=requested)

    held = _held(routes)
    for route, other in blocked.items():
        assert held[route] == (
            "blocked_unverified",
            f"the change request names an anchor another page carries ({other})",
        )
    assert held["/"] == home


# --- §24dq (#2783): the pages earlier increments added join the expected set at acceptance ---

#: ``/shelves/archive``, which an earlier increment added and acceptance held, with the ids its
#: page carried then, its anchor first: the inventory the increment's launch pinned.
_ACCEPTED = {"/shelves/archive": ("archive-view", "archive-row")}
_RECENT = f"http://{APP_IP}:5173/shelves/recent"
#: The two places an inventory is read beside: a blueprint's pinned routes, and a product with no
#: approved manifest, where nothing else names a page.
_BESIDE = pytest.mark.parametrize(
    "beside",
    [{}, {"profile": _profile(), "initialization": None}],
    ids=["beside-the-manifests-routes", "a-product-with-no-manifest"],
)


@_BESIDE
@pytest.mark.parametrize(
    ("page", "held", "missing"),
    [
        (_dom("archive-view", "archive-row"), Held.HELD, ()),
        (_dom("not-found-view"), Held.BROKEN, ("archive-view",)),
    ],
    ids=["the-candidate-keeps-it", "the-candidate-drops-it"],
)
async def test_a_page_an_earlier_increment_added_is_judged_by_its_accepted_anchor(
    tmp_path, beside, page, held, missing
):
    """An accepted page is pinned by the anchor it was accepted with, as a manifest's route is by
    its manifest's. Bugs caught: the inventory never reaching the expected set, so a candidate that
    drops an accepted page is accepted; or a product with no manifest judging none of its pages."""
    routes = await _render(
        tmp_path, pages={**PAGES, _ARCHIVE: page}, accepted=_ACCEPTED, **dict(beside)
    )

    [archive] = [r for r in routes.results if r.path == "/shelves/archive"]
    assert (archive.held, archive.missing) == (held, missing)
    [record] = [r for r in routes.record["routes"] if r["route"] == "/shelves/archive"]
    assert (record["source"], record["anchor"]) == ("accepted_page", "archive-view")
    # §24dr item 2: the root its promotion records it under again.
    assert record["accepted_root"] == "archive-view"


async def test_an_accepted_page_is_judged_by_its_accepted_anchor_whatever_the_request_names(
    tmp_path,
):
    """A request stored before the rails refused it names another anchor for the accepted page it
    changes. Bug caught: the page judged as one the request adds, by the anchor it names, so a
    change can rewrite the page to show only that id and the accepted anchor holds nothing."""
    routes = await _render(
        tmp_path,
        pages={**PAGES, _ARCHIVE: _dom("archive-view", "archive-row")},
        accepted=_ACCEPTED,
        requested={"/shelves/archive": "archive-v2"},
    )

    assert _held(routes)["/shelves/archive"] == ("held", "")
    [record] = [r for r in routes.record["routes"] if r["route"] == "/shelves/archive"]
    assert (record["source"], record["anchor"]) == ("accepted_page", "archive-view")


@_BESIDE
@pytest.mark.parametrize(
    ("reused", "archive"),
    [
        ("archive-view", ("blocked_unverified", SHARED_ANCHOR.format(other="/shelves/recent"))),
        ("archive-row", ("held", "")),
    ],
    ids=["the-accepted-pages-root", "another-id-it-carried"],
)
async def test_a_page_never_built_reusing_an_earlier_increments_anchor_never_holds(
    tmp_path, beside, reused, archive
):
    """The issue's acceptance case at the renderer, for a request stored before the rails refused
    it: ``/shelves/recent`` names an anchor ``/shelves/archive`` carried when it was accepted. The
    candidate never builds ``/shelves/recent``, and the app's fallback renders the archive view
    there. Where the reused anchor is the archive view's root, that page can't be told from the new
    one either (§24co item 13). Bug caught: ``/shelves/recent`` read held, an increment accepted
    with a page that doesn't exist."""
    archive_view = _dom("archive-view", "archive-row")
    pages = {**PAGES, _ARCHIVE: archive_view, _RECENT: archive_view}

    routes = await _render(
        tmp_path,
        pages=pages,
        accepted=_ACCEPTED,
        requested={"/shelves/recent": reused},
        **dict(beside),
    )

    held = _held(routes)
    assert held["/shelves/recent"] == (
        "blocked_unverified",
        "the change request names an anchor another page carries (/shelves/archive)",
    )
    assert held["/shelves/archive"] == archive


async def test_a_pinned_page_the_inventory_also_names_keeps_its_accepted_ids_at_acceptance(
    tmp_path,
):
    """The renderer's counterpart of the rails' ``test_a_page_the_manifest_and_the_inventory_both_
    name_keeps_both_their_ids`` (the outside review's item 3, SIP-0109 §24dr). The profile pins
    ``/add`` by its manifest's ``add-shelf-view``; the inventory names ``/add`` too, with
    ``add-shelf-note``, which its page showed when it was accepted and this reading of it doesn't.
    A request stored before the rails refused it adds ``/shelves/recent`` naming
    ``add-shelf-note``; the candidate never builds it, and the fallback renders the add view there
    with its note. Bug caught: the pinned route's inventory ids dropped from the uniqueness check,
    so ``/shelves/recent`` reads held on a page that doesn't exist."""
    pages = {**PAGES, _RECENT: _dom("add-shelf-view", "add-shelf-note")}

    routes = await _render(
        tmp_path,
        pages=pages,
        accepted={"/add": ("add-shelf-view", "add-shelf-note")},
        requested={"/shelves/recent": "add-shelf-note"},
    )

    held = _held(routes)
    assert held["/shelves/recent"] == (
        "blocked_unverified",
        "the change request names an anchor another page carries (/add)",
    )
    assert held["/add"] == ("held", "")
    [record] = [r for r in routes.record["routes"] if r["route"] == "/add"]
    assert (record["source"], record["anchor"]) == ("approved_manifest", "add-shelf-view")
    assert record["accepted_root"] == "add-shelf-view"
    assert "accepted_root" not in next(r for r in routes.record["routes"] if r["route"] == "/")
