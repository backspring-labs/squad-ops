"""#3876: a route that only sends the visitor on declares ``redirects_to``.

Such a page settles on its target's view, so the acceptance reading held every correct redirect
broken for not showing an anchor of its own (cyc_a44ea6d81988). What bugs would these catch? The
redirect still judged on an anchor of its own; one held by a page that never left, or that landed on
a third view; the audit and the Campaign's acceptance disagreeing; a redirect nothing could follow
authored and accepted; and an existing manifest changing its hash or its generated files.
"""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

from squadops.campaigns.acceptance import Held, route_rendering
from squadops.campaigns.increment_tree import declared_routes, unseeded_routes
from squadops.cycles.manifest_diagnostics import _route_detail
from squadops.cycles.manifest_gates import _testid_findings
from squadops.cycles.plan_review_packet import (
    PacketInputs,
    PacketRevision,
    build_plan_review_packet,
)
from squadops.stacks.scaffold import InterfaceManifest, expand

pytestmark = [pytest.mark.domain_orchestration]

_ROOT = Path(__file__).resolve().parents[3]
_STACKS = ("fullstack_fastapi_react", "nextjs_ts")


def _manifest_dict(stack: str = "fullstack_fastapi_react", *, redirect: str | None = "/runs"):
    front = {"path": "/", "view": "RootRedirect", "purpose": "send the visitor to the runs"}
    if redirect is None:
        front["testids"] = ["root-redirect"]
    else:
        front["redirects_to"] = redirect
    return {
        "version": 1,
        "kind": "interface_manifest",
        "project_id": "runs",
        "stack": stack,
        "entities": [
            {
                "name": "Run",
                "fields": [
                    {"name": "id", "type": "string", "required": True, "generated": True},
                    {"name": "title", "type": "string", "required": True},
                ],
            }
        ],
        "api": {
            "request_shapes": {},
            "endpoints": [
                {"method": "GET", "path": "/api/runs", "summary": "list", "response": "list[Run]"}
            ],
        },
        "frontend": {
            "routes": [
                front,
                {"path": "/runs", "view": "RunsListView", "testids": ["runs-list-view", "run-row"]},
                {"path": "/about", "view": "AboutView", "testids": ["about-view"]},
            ]
        },
    }


def _manifest(stack: str = "fullstack_fastapi_react", **kw) -> InterfaceManifest:
    return InterfaceManifest.from_dict(_manifest_dict(stack, **kw))


def _load_audit():
    sys.path.insert(0, str(_ROOT / "scripts" / "dev"))
    spec = importlib.util.spec_from_file_location(
        "audit_delivered_app", _ROOT / "scripts" / "dev" / "audit_delivered_app.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- what the authoring gate accepts and refuses ---------------------------------------------


def test_a_redirect_to_a_declared_route_is_accepted_and_owes_no_anchor_of_its_own():
    manifest = _manifest()

    assert manifest.lint() == []
    assert _testid_findings(manifest) == []


def _edit_front(**change):
    def edit(routes):
        routes[0].update(change)

    return edit


def _second_hop(routes):
    routes[2] = {"path": "/about", "view": "AboutView", "redirects_to": "/"}


@pytest.mark.parametrize(
    ("edit", "says"),
    [
        (_edit_front(redirects_to="/elsewhere"), "is not a declared route"),
        (_edit_front(redirects_to="/"), "is the route itself"),
        (_second_hop, "redirects in turn"),
        (_edit_front(testids=["root-redirect"]), "remove its `testids`"),
    ],
    ids=["undeclared", "itself", "a-redirect", "with-testids"],
)
def test_a_redirect_nothing_could_follow_is_refused_saying_what_to_write(edit, says):
    data = _manifest_dict()
    edit(data["frontend"]["routes"])

    errors = InterfaceManifest.from_dict(data).lint()

    assert any(says in e for e in errors), errors


@pytest.mark.parametrize("target", ["/runs/{run_id}", "/runs/:run_id", "/runs/[run_id]", "*"])
def test_a_redirect_to_a_path_nothing_would_fill_is_refused(target):
    data = _manifest_dict(redirect=target)
    data["frontend"]["routes"].append({"path": target, "view": "OneView", "testids": ["one"]})

    errors = InterfaceManifest.from_dict(data).lint()

    assert any("has a path parameter" in e for e in errors), errors


def test_a_manifest_that_declares_no_redirect_keeps_its_canonical_form():
    """An empty ``redirects_to`` in the canonical form would change every stored hash."""
    plain = _manifest(redirect=None)
    written_empty = copy.deepcopy(_manifest_dict(redirect=None))
    written_empty["frontend"]["routes"][0]["redirects_to"] = ""

    assert "redirects_to" not in yaml.safe_dump(plain._canonical())
    assert InterfaceManifest.from_dict(written_empty).content_hash() == plain.content_hash()
    assert _manifest()._canonical()["frontend"]["routes"][0]["redirects_to"] == "/runs"


# --- how the page is judged --------------------------------------------------------------------

_LIST = frozenset({"runs-list-view", "run-row"})


def _readings(manifest: InterfaceManifest, front: frozenset[str]):
    """``/``'s verdict from the Campaign's acceptance and from the boot audit, on one page."""
    declared = declared_routes(manifest)
    rendered = {"/": front, "/runs": _LIST, "/about": frozenset({"about-view"})}
    accepted = route_rendering(declared, rendered, unseeded=unseeded_routes(declared, {}))
    [root] = [r for r in accepted if r.path == "/"]
    failed = _load_audit().route_failures(declared, rendered, {})
    return root.held, [f.split(":")[0] for f in failed]


@pytest.mark.parametrize(
    ("redirect", "front", "held", "audit_fails"),
    [
        ("/runs", _LIST, Held.HELD, []),
        ("/runs", frozenset({"root-redirect"}), Held.BROKEN, ["/"]),
        ("/runs", frozenset({"about-view"}), Held.BROKEN, ["/"]),
        (None, _LIST, Held.BROKEN, ["/"]),
    ],
    ids=["landed-on-its-target", "never-left", "a-third-view", "undeclared-as-before"],
)
def test_a_redirect_is_held_on_its_targets_root_by_acceptance_and_audit_alike(
    redirect, front, held, audit_fails
):
    assert _readings(_manifest(redirect=redirect), front) == (held, audit_fails)


def test_only_the_targets_root_is_the_redirects():
    """The target's other ids are its own page's; copied, a redirect would owe each of them."""
    assert declared_routes(_manifest())["/"] == ("runs-list-view",)


# --- what readers of the manifest show ----------------------------------------------------------


def test_the_diagnostics_and_the_review_packet_name_the_target():
    manifest_yaml = yaml.safe_dump(_manifest_dict(), sort_keys=False)

    packet = build_plan_review_packet(
        PacketInputs("cyc_1", "run_1", "g", PacketRevision(manifest_yaml=manifest_yaml))
    )

    assert "`/`: RootRedirect, redirects to `/runs`" in packet.markdown
    assert "redirects_to=/runs" in str(_route_detail(_manifest()))


@pytest.mark.parametrize(
    ("stack", "path", "navigates"),
    [
        ("fullstack_fastapi_react", "RootRedirect.jsx", '<Navigate to="/runs" replace />'),
        ("nextjs_ts", "app/page.tsx", 'router.replace("/runs")'),
    ],
)
def test_the_seeded_view_of_a_redirect_already_redirects(stack, path, navigates):
    """Seeded as a page with nothing in it, the route would be broken until a role filled it."""
    files = {f["name"]: f["content"] for f in expand(_manifest(stack))}
    [content] = [body for name, body in files.items() if name.endswith(path)]

    assert navigates.replace('"', "'") in content.replace('"', "'")
