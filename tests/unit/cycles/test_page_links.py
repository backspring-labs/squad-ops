"""A page link that names no declared page is refused before the file is accepted (#3935).

Whoever writes a page or a component has its links judged against the run's declared routes:
the writing task at its own acceptance, and a repair at its own, on the patched tree. A part of
an address that the code writes out can't fill a route's parameter.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from squadops.capabilities.context_assembly import (
    CONTEXT_CONTRACTS,
    envelope_surface_fragments,
    get_context_contract,
    repair_forwarded_inputs,
)
from squadops.capabilities.handlers.cycle.base import _framework_injected_criteria
from squadops.capabilities.handlers.cycle.qa_test import QATestHandler
from squadops.capabilities.handlers.impl.repair_handlers import (
    DevelopmentCorrectionRepairHandler,
)
from squadops.cycles.acceptance_checks import get_check
from squadops.cycles.page_links import (
    DECLARED_PAGE_ROUTES_KEY,
    declared_page_paths,
    read_page_links,
    unmatched_links,
)
from squadops.cycles.patch_verification import (
    PATCH_FAILED,
    REASON_REPAIRED_FILE_CHECK,
    verify_patched_artifacts,
)
from squadops.cycles.task_plan import _page_link_criteria
from squadops.stacks.scaffold import InterfaceManifest, expand
from squadops.tasks.models import TaskResult

pytestmark = [pytest.mark.domain_capabilities]

_REPO = Path(__file__).resolve().parents[3]
_MANIFESTS = {
    "fullstack_fastapi_react": _REPO / "examples" / "03_group_run" / "interface_manifest.yaml",
    "nextjs_ts": _REPO
    / "tests"
    / "fixtures"
    / "roll_replays"
    / "2-0-0-nextjs-regression-interface_manifest.yaml",
}

_ROUTES = ["/", "/runs", "/runs/new", "/runs/:id", "/people/:id/edit"]
_ENDPOINTS = ["/api/runs", "/api/runs/{run_id}/export"]


def _wrong(content: str, path: str = "src/App.jsx", routes=_ROUTES, endpoints=_ENDPOINTS):
    links = read_page_links(path, content)
    assert links is not None, "the sample didn't parse"
    return [link.written for link in unmatched_links(links, routes, endpoints)]


def _jsx(body: str) -> str:
    return "export default function V({ run, id, q }) {\n  return (<div>\n" + body + "</div>)}\n"


@pytest.mark.parametrize(
    "element",
    [
        '<Link to="/">home</Link>',
        '<Link to="/runs/">list</Link>',
        '<Link to="/runs/new">new</Link>',
        "<Link to={`/runs/${run.id}`}>one</Link>",
        "<Link to={'/runs/' + run.id}>one</Link>",
        "<Link to={`/people/${id}/edit`}>edit</Link>",
        '<NavLink to="/runs?sort=date">sorted</NavLink>',
        '<Link to="/runs#top">top</Link>',
        "<Link to={`/runs?q=${q}`}>found</Link>",
        "<Link to={`/runs${q}`}>maybe a query</Link>",
        "<Link to={{ pathname: '/runs', search: q }}>object</Link>",
        '<Navigate to="/runs" replace />',
        '<a href="/api/runs">raw</a>',
        "<a href={`/api/runs/${run.id}/export`}>export</a>",
        # built from data: the code doesn't write the address
        "<Link to={run.url}>data</Link>",
        "<Link to={`${q}`}>data</Link>",
        "<a href={`/${q}`}>data</a>",
        # not judged: another site, a scheme, a fragment alone, a relative address
        '<a href="https://example.com/nowhere">out</a>',
        '<a href="//example.com/nowhere">out</a>',
        '<a href="mailto:a@b.c">mail</a>',
        '<a href="#nowhere">jump</a>',
        '<a href="nowhere">relative</a>',
        # not a link
        '<img src="/nowhere" />',
        '<form action="/nowhere" />',
    ],
)
def test_an_address_that_is_right_or_not_the_codes_to_judge_passes(element):
    """Bug caught: a good build refused, which costs a repair and can cost the increment."""
    assert _wrong(_jsx(element)) == []


@pytest.mark.parametrize(
    ("element", "written"),
    [
        ('<Link to="/nowhere">x</Link>', '"/nowhere"'),
        ('<NavLink to="/run">x</NavLink>', '"/run"'),
        ('<Navigate to="/home" />', '"/home"'),
        ('<a href="/about">x</a>', '"/about"'),
        # written-out text never fills a parameter, though the path would match at run time
        ('<Link to="/runs/latest">x</Link>', '"/runs/latest"'),
        ("<Link to={`/run/${run.id}`}>x</Link>", "`/run/${run.id}`"),
        ("<Link to={`/runs/${run.id}/edit`}>x</Link>", "`/runs/${run.id}/edit`"),
        ("<Link to={'/run/' + run.id}>x</Link>", "'/run/' + run.id"),
        ("<Link to={q ? '/runs' : '/nowhere'}>x</Link>", "'/nowhere'"),
        ("<Link to={run.url || '/nowhere'}>x</Link>", "'/nowhere'"),
        ("<Link to={{ pathname: '/nowhere' }}>x</Link>", "'/nowhere'"),
        # a declared endpoint is a place for <a href>, not for the router
        ('<Link to="/api/runs">x</Link>', '"/api/runs"'),
    ],
)
def test_an_address_no_route_declares_is_named_as_it_is_written(element, written):
    assert _wrong(_jsx(element)) == [written]


@pytest.mark.parametrize(
    ("path", "source"),
    [
        (
            "src/views/V.jsx",
            "import {useNavigate} from 'react-router-dom'\n"
            "export default function V() { const go = useNavigate(); go('/nowhere'); return null }\n",
        ),
        (
            "app/runs/page.tsx",
            "'use client'\nimport {useRouter} from 'next/navigation'\n"
            "export default function P() { const r = useRouter(); r.push('/nowhere'); return null }\n",
        ),
        (
            "app/runs/page.tsx",
            "import {redirect} from 'next/navigation'\n"
            "export default function P() { redirect('/nowhere') }\n",
        ),
        (
            "app/page.tsx",
            "import Link from 'next/link'\n"
            "export default function P() { return <Link href={'/nowhere'}>x</Link> }\n",
        ),
        (
            "app/page.tsx",
            'export default function P(): JSX.Element { return <a href="/nowhere">x</a> }\n',
        ),
    ],
    ids=["useNavigate", "router.push", "redirect", "next Link", "tsx anchor"],
)
def test_each_way_of_going_to_a_page_is_read(path, source):
    assert [link[1:-1] for link in _wrong(source, path)] == ["/nowhere"]


def test_a_catch_all_page_makes_no_address_right_by_itself():
    """Bug caught: an app with a not-found page declared as ``*`` passes every dead link."""
    assert _wrong(_jsx('<Link to="/nowhere">x</Link>'), routes=["/", "*"]) == ['"/nowhere"']
    assert _wrong(_jsx('<Link to="/docs/a/b">x</Link>'), routes=["/", "/docs/*"]) == []


@pytest.mark.parametrize("stack", sorted(_MANIFESTS))
def test_the_seeded_pages_hold_no_link_and_a_manifest_declares_its_pages(stack):
    """A page no task writes is a seeded one, and it is never judged. Bug caught: a scaffold
    that starts seeding a link, which would then reach an app unread."""
    manifest = InterfaceManifest.from_yaml(_MANIFESTS[stack].read_text(encoding="utf-8"))

    read = {
        f["name"]: read_page_links(f["name"], f["content"])
        for f in expand(manifest)
        if f["name"].endswith((".js", ".jsx", ".ts", ".tsx"))
    }

    assert read, "the stack seeded no script"
    assert {name: links for name, links in read.items() if links != ()} == {}
    assert declared_page_paths(manifest)["routes"] == [r.path for r in manifest.frontend.routes]


async def _evaluate(content: str | None, tmp_path: Path, path="src/App.jsx", **params):
    if content is not None:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    check = get_check("page_links_declared")
    return await check.evaluate({"file": path, **params}, tmp_path, stack=None)


@pytest.mark.parametrize(
    ("stack", "file", "address"),
    [
        ("fullstack_fastapi_react", "frontend/public/favicon.ico", '"/favicon.ico"'),
        ("fullstack_fastapi_react", "frontend/public/docs/report.pdf", '"/docs/report.pdf?v=2"'),
        ("fullstack_fastapi_react", "frontend/public/docs/report.pdf", "`/docs/${run.id}.pdf`"),
        ("nextjs_ts", "app/favicon.ico", '"/favicon.ico"'),
        ("nextjs_ts", "app/robots.txt", '"/robots.txt"'),
    ],
)
async def test_a_link_to_a_file_passes_only_where_the_stack_serves_that_file(
    stack, file, address, tmp_path
):
    """Bug caught: a link to a file nobody wrote, passed because it ends like a file name."""
    manifest = InterfaceManifest.from_yaml(_MANIFESTS[stack].read_text(encoding="utf-8"))
    declared = declared_page_paths(manifest)
    page = _jsx(f"<a href={{{address}}}>x</a>")

    absent = await _evaluate(page, tmp_path, **declared)
    (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / file).write_text("x", encoding="utf-8")
    present = await _evaluate(page, tmp_path, **declared)

    assert (absent.status, present.status) == ("failed", "passed")


@pytest.mark.parametrize(
    ("stack", "file", "address"),
    [
        # a file elsewhere in the tree is not one the app serves
        ("fullstack_fastapi_react", "frontend/src/report.pdf", "/report.pdf"),
        ("fullstack_fastapi_react", "frontend/public/docs/report.pdf", "/report.pdf"),
        # the Next image ships no public/
        ("nextjs_ts", "public/report.pdf", "/report.pdf"),
        ("nextjs_ts", "app/runs/page.tsx", "/page.tsx"),
    ],
)
async def test_a_file_the_app_does_not_serve_makes_no_link_right(stack, file, address, tmp_path):
    manifest = InterfaceManifest.from_yaml(_MANIFESTS[stack].read_text(encoding="utf-8"))
    (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / file).write_text("x", encoding="utf-8")

    outcome = await _evaluate(
        _jsx(f'<a href="{address}">x</a>'), tmp_path, **declared_page_paths(manifest)
    )

    assert outcome.status == "failed"


async def test_the_refusal_names_the_file_the_address_and_every_declared_route(tmp_path):
    outcome = await _evaluate(_jsx('<Link to="/nowhere">x</Link>'), tmp_path, routes=_ROUTES)

    assert outcome.status == "failed"
    said = f"{outcome.reason} {outcome.actual}"
    for expected in ["src/App.jsx", "/nowhere", *_ROUTES]:
        assert expected in said


@pytest.mark.parametrize(
    ("content", "params", "status", "reason"),
    [
        pytest.param(
            _jsx('<Link to="/nowhere">x</Link>'),
            {},
            "skipped",
            "no_declared_routes",
            id="a run with no declared routes",
        ),
        # another check fails an absent file; this one adds no second failure
        pytest.param(None, {"routes": _ROUTES}, "skipped", "file_not_found", id="absent"),
        pytest.param(
            "export default function (\n",
            {"routes": _ROUTES},
            "skipped",
            "page_unread",
            id="unread",
        ),
    ],
)
async def test_a_file_that_was_not_judged_is_never_read_as_passed(
    tmp_path, content, params, status, reason
):
    outcome = await _evaluate(content, tmp_path, **params)

    assert (outcome.status, outcome.reason) == (status, reason)


def _manifest() -> InterfaceManifest:
    return InterfaceManifest.from_yaml(
        _MANIFESTS["fullstack_fastapi_react"].read_text(encoding="utf-8")
    )


def test_a_file_with_a_plan_bound_row_and_an_injected_one_is_judged_once():
    """Bug caught: the two rows naming the file differently, so one bad link counts twice."""

    class _Task:
        expected_artifacts = ("frontend/src/App.jsx", "frontend/src/App.test.jsx", "api/x.py")

    manifest = _manifest()
    bound = tuple(_page_link_criteria(_Task(), manifest))
    assert [c.params["file"] for c in bound] == ["frontend/src/App.jsx"]
    assert bound[0].params["routes"] == declared_page_paths(manifest)["routes"]
    assert _page_link_criteria(_Task(), None) == []

    injected = _framework_injected_criteria(
        [{"name": "frontend/src/App.jsx", "content": ""}],
        bound,
        page_routes=declared_page_paths(manifest),
    )
    assert "page_links_declared" not in [c.check for c in injected]


_PAGE = "frontend/src/views/RunCard.jsx"
_BAD = "export default function RunCard({ run }) {\n  return <a href={`/run/${run.id}`}>x</a>\n}\n"


async def _rows_of(inputs: dict, content: str) -> list[dict]:
    """The rows a handler's own acceptance makes for a file no plan names."""
    checks: list[dict] = []
    await QATestHandler()._evaluate_typed_acceptance(
        inputs, [{"name": _PAGE, "content": content}], checks, [], {}
    )
    return [c for c in checks if c["check"] == "acceptance:page_links_declared"]


async def test_a_component_its_task_did_not_name_is_judged():
    """A later task writes a component its ``expected_artifacts`` don't list."""
    inputs = {
        DECLARED_PAGE_ROUTES_KEY: declared_page_paths(_manifest()),
        "expected_artifacts": ["frontend/src/App.jsx"],
    }

    (row,) = await _rows_of(inputs, _BAD)

    assert (row["status"], row["severity"]) == ("failed", "error")


async def _repair_verdict(inputs: dict, content: str):
    """The repair's own rows, then the verifier's verdict on them: the two real seams."""
    artifacts = [{"name": _PAGE, "content": content}]
    result = _Succeeded({"artifacts": artifacts})
    await DevelopmentCorrectionRepairHandler()._attach_typed_checks(inputs, result)
    return await verify_patched_artifacts(
        [],
        artifacts,
        workspace_files={},
        agent_checks=(result.outputs["repair_typed_checks"],),
        repaired=[_PAGE],
    )


class _Succeeded:
    success = True

    def __init__(self, outputs: dict):
        self.outputs = outputs


async def test_a_dev_repair_of_a_failed_qa_task_is_refused_for_the_link_it_writes(tmp_path):
    """The repair is given only the inputs on a fixed list, copied from the task that failed.
    Bug caught: the declared routes left off it, so the repair's link is never judged."""
    from tests.unit.cycles.test_correction_runner import TestOwnArtifactLocusRouting, cycle

    routes = declared_page_paths(_manifest())
    suite = TestOwnArtifactLocusRouting()
    captured: list = []
    runner, *_ = suite._make_runner(suite._patch_responder(captured))
    failed = suite._failed_qa_envelope()
    failed = dataclasses.replace(failed, inputs={**failed.inputs, DECLARED_PAGE_ROUTES_KEY: routes})

    await runner.run_correction_protocol(
        run_id="run_001",
        cycle=cycle.__wrapped__(),
        envelope=failed,
        result=TaskResult(
            task_id=failed.task_id,
            status="FAILED",
            error="Tests failed (exit 1)",
            outputs={
                "validation_result": {
                    "passed": False,
                    "missing_components": ["tests_failed:exit_1"],
                    "checks": [
                        {
                            "check": "tests_pass",
                            "executed": True,
                            "exit_code": 1,
                            "tests_passed": False,
                            "passed": False,
                        }
                    ],
                }
            },
        ),
        correction_attempts=0,
        prior_outputs={},
        all_artifact_refs=[],
        stored_artifacts=[],
        completed_task_ids=[],
        plan_delta_refs=[],
        correction_budget=3,
    )
    (repair,) = [e for e in captured if e.task_type == "development.correction_repair"]

    refused = await _repair_verdict(repair.inputs, _BAD)
    patched = await _repair_verdict(repair.inputs, _BAD.replace("/run/", "/runs/"))

    assert (refused.status, refused.reason) == (PATCH_FAILED, REASON_REPAIRED_FILE_CHECK)
    assert patched.status != PATCH_FAILED


def test_the_routes_are_on_the_list_a_repair_is_given():
    routes = {"routes": ["/"], "endpoints": []}

    assert repair_forwarded_inputs({DECLARED_PAGE_ROUTES_KEY: routes}) == {
        DECLARED_PAGE_ROUTES_KEY: routes
    }


def test_every_dispatched_task_is_given_the_declared_pages():
    """Bug caught: the routes given only to tasks whose contract asks for a surface, so a
    ``qa.test`` or builder task has none to forward to its repair."""
    manifest = _manifest()
    for task_type in (*CONTEXT_CONTRACTS, "a.task_type_with_no_contract"):
        given = envelope_surface_fragments(get_context_contract(task_type), manifest)
        assert given[DECLARED_PAGE_ROUTES_KEY] == declared_page_paths(manifest), task_type
    assert envelope_surface_fragments(get_context_contract("qa.test"), None) == {}
