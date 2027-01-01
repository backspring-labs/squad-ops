"""A repository-backed product's client routes, rendered in the sandbox from its declared start, at
its increment's acceptance (SIP-0109 §24co, §24bv point 3, §8.3).

A sample application's routes are rendered in the qa role's container, from its stack's probe and
render profiles (``route_rendering.render_routes``). A product made from a blueprint names its
routes in its derived profile (SIP-0112 H.7's ``client_routes``), and its toolchain exists only in
the sandbox. So the candidate is started there from the product's own start declaration (contract
7), in a disposable copy (X-3b), by the scenario runner (SIP-0113 §4.1), and each route's page is
read by the evaluator image's Chromium, with the flags the qa role reads with. The decision is the
sample application's (``acceptance.route_rendering``): a route renders when its view's root anchor
is on the page.

- **The routes** are the profile's. Their anchors and seeds are the approved manifest's, the one
  the profile's routes were read from (H.7): its routes' test ids, the first of each the view's
  root (#659), and ``increment_tree.route_seeds``.
- **The start** is the Development Configuration's, at the revision the cycle pinned, read as the
  cycle-end hook reads it (``runner.configured_start``).
- **The tree** is the candidate delivery verified: its revision is checked against the one
  delivery cut, or nothing is read (``CandidateNotDelivered``).

What blocks every route, never passing one (SIP-0096), each with contract 7's or SIP-0113 §4.1's
reason: no start declaration, one the runner can't read, a declared evaluation secret (none is
resolved before #2421's approval record), no runner, or a start that failed. A route whose view
declares no anchor is blocked too: nothing on its page could show its view rendered. A route the
approved change request adds is judged by the anchor its criteria name for its view (SIP-0109
§24cp), or blocked where they name none. A page an earlier accepted increment added is judged by
the anchor it was accepted with, from the inventory the increment's launch pinned (§24dq).

Nothing here reads a suite or a scenario's steps: the runner is asked to run none.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import yaml

from squadops.campaigns.acceptance import Held, RouteResult, route_rendering
from squadops.campaigns.change_request import anchor_conflicts, pages_carrying
from squadops.campaigns.increment_tree import declared_routes, route_seeds, unseeded_routes
from squadops.campaigns.product_routes import (
    ANCHOR_NOT_UNIQUE,
    FROM_ACCEPTED_PAGE,
    FROM_CHANGE_REQUEST,
    HIDDEN_ANCHOR,
    NO_ANCHOR,
    NO_ANCHOR_REQUESTED,
    NO_MANIFEST,
    NO_RUNNER,
    NO_START_DECLARATION,
    SECRET_NOT_AVAILABLE,
    SHARED_ANCHOR,
    START_FAILED,
    ProductRoutes,
    route_record,
    routes_blocked,
)
from squadops.campaigns.runner_acceptance import CandidateNotDelivered, SandboxTree
from squadops.scenarios.runner import (
    DeclaredStart,
    ReadinessUnsupported,
    RouteReading,
    RouteRequest,
    RunnerNotReached,
    RunnerUnavailable,
    SecretUnavailable,
    StartUndeclared,
    configured_start,
)
from squadops.stacks.scaffold import InterfaceManifest


def _manifest(initialization: Any) -> InterfaceManifest | None:
    if initialization is None:
        return None
    try:
        return InterfaceManifest.from_yaml(initialization.manifest)
    except (ValueError, TypeError, KeyError, yaml.YAMLError):
        return None


def product_start(configuration: Any) -> tuple[DeclaredStart | None, str | None]:
    """The Project's start as the scenario runner runs it (``runner.configured_start``, the
    cycle-end hook's own), or why there is none: contract 7's reasons, and §4.1's for a readiness
    no runner checks. A declared evaluation secret is never resolved before the owner's approval
    record (#2421), so a start that declares one is ``secret not available``."""
    try:
        return configured_start(configuration), None
    except StartUndeclared as e:
        return None, f"{NO_START_DECLARATION}: {e}"
    except SecretUnavailable as e:
        return None, f"{SECRET_NOT_AVAILABLE}: {e}"
    except ReadinessUnsupported as e:
        return None, f"{NO_RUNNER}: {e}"


def _shared_roots(
    anchors: dict[str, tuple[str, ...]], redirects: Mapping[str, str]
) -> dict[str, str]:
    """Each route whose view's root anchor another route's view shares, with one of those
    routes (§24co item 13). A fallback page or a redirect renders another view, and is read broken
    only because that view's root anchor isn't the requested one. Two views with one root anchor
    can't be told apart, so neither route can hold (fail-closed). A route that ``redirects``
    to another is meant to show its view (§24fw), so the two, or two routes redirecting to one
    target, share its root without a clash."""
    by_root: dict[str, list[str]] = {}
    for route, ids in anchors.items():
        if ids:
            by_root.setdefault(ids[0], []).append(route)
    shared: dict[str, str] = {}
    for routes in by_root.values():
        for route in routes:
            view = redirects.get(route, route)
            others = sorted(o for o in routes if redirects.get(o, o) != view)
            if others:
                shared[route] = others[0]
    return shared


def _reused(
    added: Mapping[str, str], *readings: Mapping[str, Iterable[str]]
) -> dict[str, list[str]]:
    """Each added route whose anchor another page carries in any of ``readings``
    (``anchor_conflicts``), with every such page, sorted."""
    reused: dict[str, set[str]] = {}
    for reading in readings:
        for route, others in anchor_conflicts(added, reading).items():
            reused.setdefault(route, set()).update(others)
    return {route: sorted(others) for route, others in reused.items()}


class DeclaredStartRoutes:
    """Renders a product's client routes on its candidate, started by ``runner`` from the
    product's declaration (a ``campaigns.product_routes.RouteRenderer``). ``runner`` is ``None``
    on a deploy that runs none: every route the profile names then reads ``no runner``."""

    def __init__(self, runner: Any) -> None:
        self._runner = runner

    async def render(
        self,
        *,
        profile: Any,
        configuration: Any,
        initialization: Any,
        candidate: SandboxTree,
        verified_candidate_revision: str | None,
        requested_routes: Mapping[str, str],
        accepted_pages: Mapping[str, Sequence[str]],
    ) -> ProductRoutes:
        """Each route the increment is expected to serve, rendered on the candidate started from
        its declaration, and judged as a sample application's is (§8.3). The expected set is the
        routes the profile names, pinned from the approved manifest (so a route the candidate drops
        reads broken); the pages the campaign's accepted increments added (``accepted_pages``, the
        inventory its launch pinned, each with the test ids its page carried when it was accepted,
        its anchor first: §24dq), pinned the same way by that anchor; and the routes the approved
        change request's criteria are asserted on (``requested_routes``, each with the anchor its
        criteria name, ``""`` for none), which the candidate adds or changes. A pinned or accepted
        page is judged by its own anchor whatever the request names; an added one by the
        request's (§24cp). None at all is not applicable (§24bv point 3).

        An added page's anchor is held unique (§24cp item 6) against the manifest's views, every
        page of the inventory (a pinned one's too: §24dr item 3), the other pages the request
        adds, and every page as this candidate rendered it (§24dr item 1). A reused one is blocked.

        Raises:
            CandidateNotDelivered: The candidate's content isn't the revision delivery verified.
        """
        pinned = tuple(profile.client_routes or ())
        earlier = tuple(r for r in accepted_pages if r not in pinned)
        added = tuple(
            r for r in dict.fromkeys(requested_routes) if r not in pinned and r not in earlier
        )
        named = (*pinned, *earlier, *added)
        sources = {
            **{r: FROM_ACCEPTED_PAGE for r in earlier},
            **{r: FROM_CHANGE_REQUEST for r in added},
        }
        if not named:
            return ProductRoutes((), None)
        manifest = _manifest(initialization) if pinned else None
        if pinned and manifest is None:
            return routes_blocked(named, NO_MANIFEST, sources=sources)
        anchors = {r: declared_routes(manifest).get(r, ()) for r in pinned} if manifest else {}
        # §24dq: a page an earlier increment added is judged by the anchor it was accepted with,
        # as a pinned one is by its manifest's: a candidate that drops it reads broken.
        anchors.update({r: tuple(accepted_pages[r]) for r in earlier})
        # A product's change request carries no manifest delta (§24bv point 5): an added route's
        # view's anchor is the one its criteria name (§24cp). With none it can block, and never
        # hold (§8.3's evidence is the anchor).
        anchors.update({r: (requested_routes[r],) if requested_routes[r] else () for r in added})
        seeds = {r: s for r, s in route_seeds(manifest).items() if r in pinned} if manifest else {}
        redirects = (
            {r.path: r.redirects_to for r in manifest.frontend.routes if r.redirects_to}
            if manifest
            else {}
        )
        start, unstartable = product_start(configuration)
        if unstartable is not None or start is None:
            return routes_blocked(named, unstartable or NO_START_DECLARATION, sources=sources)
        if self._runner is None:
            return routes_blocked(
                named, f"{NO_RUNNER}: this runtime runs no scenario runner", sources=sources
            )
        # deferred (pair): squadops.sandbox imports campaigns at load, as runner_acceptance's do
        from squadops.sandbox.models import compute_revision_id

        content = candidate.content
        executable = candidate.executable & content.keys()
        revision = compute_revision_id(content, executable)
        if verified_candidate_revision is not None and revision != verified_candidate_revision:
            raise CandidateNotDelivered(
                f"the candidate's content is revision {revision}, and delivery verified "
                f"{verified_candidate_revision}: the routes would be read on another tree"
            )
        identity = candidate.file_tree.identity
        try:
            evaluation = await self._runner.evaluate_tree(
                tree=content,
                tree_identity=identity,
                executable=sorted(executable),
                stack=None,
                declared=start,
                scenarios=[],
                environment={},
                pages=[],
                routes=[RouteRequest(r, seeds.get(r)) for r in named],
            )
        except RunnerNotReached:
            raise  # #3803: a route blocked by it would send the increment to repair
        except RunnerUnavailable as e:
            return routes_blocked(named, f"{NO_RUNNER}: {e}", sources=sources)
        started = {
            "tree_identity": identity,
            "configuration_revision": configuration.revision,
            "started": evaluation.started,
            "detail": evaluation.start_detail,
        }
        if not evaluation.started:
            return routes_blocked(
                named, f"{START_FAILED}: {evaluation.start_detail}", started, sources
            )
        read = {r.route: r for r in evaluation.routes}
        # §24cp: an added route's anchor another page carries shows nothing of its own view (the
        # app's fallback renders that other view on a page never built), so it's blocked. Another
        # page is the approved manifest's, or one of the inventory (§24dq), a pinned one's too
        # (§24dr item 3: a route both name is judged by its pin's root, and its accepted ids stay
        # taken), or any page as this candidate rendered it (§24dr item 1): the recorded ids are
        # what the pages carried when accepted, and a candidate can put the anchor on another.
        reused = _reused(
            {r: requested_routes[r] for r in added},
            pages_carrying(declared_routes(manifest) if manifest else {}, accepted_pages),
            {r: reading.testids for r, reading in read.items() if reading.testids is not None},
        )
        judged = {
            r.path: r
            for r in route_rendering(
                {r: a for r, a in anchors.items() if a},
                {r: read[r].testids if r in read else None for r in named},
                unseeded=unseeded_routes(named, seeds),
            )
        }
        results = []
        shared = _shared_roots(anchors, redirects)
        for route in sorted(named):
            if not anchors[route] or route in reused:
                why = (
                    f"{ANCHOR_NOT_UNIQUE} ({', '.join(reused[route])})"
                    if route in reused
                    else NO_ANCHOR_REQUESTED
                    if sources.get(route) == FROM_CHANGE_REQUEST
                    else NO_ANCHOR
                )
                results.append(RouteResult(route, Held.BLOCKED_UNVERIFIED, detail=why))
                continue
            if route in shared:
                why = SHARED_ANCHOR.format(other=shared[route])
                results.append(RouteResult(route, Held.BLOCKED_UNVERIFIED, detail=why))
                continue
            result = _explained(judged[route], read.get(route), anchors[route][0])
            results.append(result)
        roots = {r: ids[0] for r, ids in accepted_pages.items() if ids}
        return ProductRoutes(
            tuple(results), route_record(results, anchors, read, started, sources, roots)
        )


def _explained(result: RouteResult, reading: RouteReading | None, root: str) -> RouteResult:
    """``result`` with what its page's reading says of it: why a blocked route wasn't read; and,
    for a broken one whose root anchor is in the markup on an element the page doesn't show
    (§24fb, #2782), that the element is there, so a repair looks at what hides it."""
    if result.held is Held.BLOCKED_UNVERIFIED and not result.unseeded:
        why = (
            reading.detail
            if reading is not None and reading.detail
            else "the runner returned no reading of it"
        )
        return RouteResult(result.path, result.held, detail=why)
    if result.held is Held.BROKEN and reading is not None and root in reading.hidden:
        return dataclasses.replace(result, detail=HIDDEN_ANCHOR.format(anchor=root))
    return result


__all__ = ["DeclaredStartRoutes", "product_start"]
