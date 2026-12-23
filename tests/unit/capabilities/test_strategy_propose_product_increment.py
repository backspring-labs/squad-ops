"""``strategy.propose_increment`` on a repository-backed Project (SIP-0109 §24bv point 5), entered at
``handle()``.

The real prompt assets render through the real renderer and assembler; the model is stubbed with
the emissions under test. The task's inputs are the ones its run composes: the ``product_proposal``
input (``execution.product_proposal``, read here from the shared fixture's recorded Tally) and the
``source_repository`` view every task of a source-backed run is given. The change requests are
invented changes to Tally.
"""

from __future__ import annotations

import copy
import re
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from adapters.prompts.factory import create_prompt_asset_source, create_prompt_repository
from squadops.capabilities.handlers.planning.proposal import StrategyProposeIncrementHandler
from squadops.execution.product_proposal import profile_view
from squadops.llm.models import ChatMessage
from squadops.outcomes.proposal_evidence import PROPOSAL_EVIDENCE_INPUT
from squadops.projects.derived_profile import parse_profile
from squadops.prompts.assembler import PromptAssembler
from squadops.prompts.renderer import RequestTemplateRenderer
from tests.fixtures.shared_contract.repository import product_files, recorded

_HEAD = "2" * 40
_REQUEST = """\
kind: feature
prd_delta:
  - id: report-totals
    op: add
    text: "The report ends in a line giving the total of its amounts."
    main: true
footprint:
  - "tally/report.py"
criteria:
  - id: R1
    statement: The report's last line is the total of its amounts
    surface_kind: package
    surface: "tally.report"
    observable: "render([3, 4])'s last line is 'total 7'"
must_not_break: []
"""


def _fenced(doc: str) -> str:
    return f"My proposal.\n\n```yaml:change_request.yaml\n{doc}\n```\n"


def _ctx(*replies: str) -> MagicMock:
    ctx = MagicMock()
    ctx.role_id = "strat"
    ctx.ports.llm.chat_stream_with_usage = AsyncMock(
        side_effect=[ChatMessage(role="assistant", content=r) for r in replies]
    )
    ctx.ports.llm.default_model = "m"
    ctx.ports.llm_observability = None
    ctx.correlation_context = None
    ctx.ports.request_renderer = RequestTemplateRenderer(create_prompt_asset_source("filesystem"))
    ctx.ports.prompt_service = PromptAssembler(create_prompt_repository("filesystem"))
    return ctx


def _inputs(*, product: bool = True) -> dict:
    profile = parse_profile(recorded("derived_profile", "valid"))
    inputs: dict = {
        "resolved_config": {
            "proposal_max_attempts": 2,
            "campaign_proposal": {
                "proposal_id": "prop_tally0001",
                "version": 1,
                "basis": "campaign_branch",
                "baseline_tree": "f" * 64,
                "objective": {
                    "statement": "the report says what it adds up to",
                    "allowed_scope": ["tally/**"],
                    "measurement": "one accepted increment",
                    "requirements": "repo:file:README.md@current",
                },
                "prior_criteria": [],
                # §24dr item 4: every repository-backed launch pins one, empty for none.
                "accepted_pages": [],
                "inherited_pages": [],
                "inherited_pages_unrecorded": 0,
            },
        },
        "source_repository": {
            "commit": _HEAD,
            "map": "- `tally/report.py` (812 bytes)\n- `checks/check_report.py` (640 bytes)",
            "checks": [{"id": "report", "argv": ["python3", "-m", "unittest"]}],
            "runners": [],
            "instructions": {},
            "existing_files": {},
        },
    }
    if product:
        inputs["product_proposal"] = {
            "head": {"commit": _HEAD, "tree": "f" * 64},
            "profile": profile_view(profile, product_files()),
            "previous_verification": {
                "source": "the calibration record's inherited baseline",
                "commit": _HEAD,
                "checks": [
                    {"id": "report", "result": "PASS"},
                    {"id": "notify", "result": "UNVERIFIED", "reason": "TALLY_SMTP_HOST unset"},
                ],
            },
            "requirements": {
                "ref": f"repo:file:README.md@{_HEAD}",
                "content": "# Tally\n\nTally adds up a ledger and reports it.",
            },
        }
    return inputs


def _named(result, name: str) -> dict:
    """The proposal's artifact named ``name``: the change request, or a review beside it."""
    [artifact] = [a for a in result.outputs["artifacts"] if a["name"] == name]
    return artifact


def _prompts(ctx) -> list[str]:
    return [
        "\n".join(m.content for m in call.args[0])
        for call in ctx.ports.llm.chat_stream_with_usage.call_args_list
    ]


async def test_the_product_proposal_sees_the_product_and_emits_a_placed_change_request():
    """Wiring: the real render reaches the model with what §24bv point 5 gives a proposal, and the
    artifact is the rails' typed request. Bugs caught: the product's input composed and never
    rendered (a slot no handler fills, #1289's shape); the sample application's manifest prompt
    sent to a product; a stored request without its placed criterion file or its basis."""
    ctx = _ctx(_fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert f"accepted as it stands at commit `{_HEAD}`" in prompt
    assert "- `unittest` tests `tally/**`: a criterion's test is placed at " in prompt
    assert "`checks/check_criterion_{criterion}.py`" in prompt
    assert "- command: `python3 -m tally`" in prompt
    assert "- missing_environment (notify), on `**`" in prompt
    assert "- `notify`: UNVERIFIED (TALLY_SMTP_HOST unset)" in prompt
    assert f"as `repo:file:README.md@{_HEAD}` reads them" in prompt
    assert "Tally adds up a ledger and reports it." in prompt
    assert "- `tally/report.py` (812 bytes)" in prompt  # the head's tree view
    assert "interface manifest, exactly as it stands" not in prompt
    artifact = _named(result, "change_request.yaml")
    document = yaml.safe_load(artifact["content"])
    assert document["basis"] == "campaign_branch"
    assert document["footprint"] == ["tally/report.py", "checks/check_criterion_R1.py"]
    assert document["criterion_files"] == [
        {"criterion_id": "R1", "path": "checks/check_criterion_R1.py"}
    ]


async def test_a_manifest_delta_on_a_product_is_returned_to_the_proposer_and_revised():
    """Bug caught: the product rail's refusal never reaching the proposer as a reason it can act
    on, so a request carrying a manifest delta is retried blind until its budget is spent."""
    with_delta = yaml.safe_load(_REQUEST)
    with_delta["manifest_delta"] = [{"op": "remove", "target": "entity", "key": "Ledger"}]
    ctx = _ctx(_fenced(yaml.safe_dump(with_delta)), _fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    first, second = _prompts(ctx)
    assert "[manifest_delta_on_product]" not in first
    assert "[manifest_delta_on_product]" in second
    assert result.success


def _reserving(*reserved: str) -> dict:
    """The run's input for Tally, with ``reserved`` declared by its Development Configuration:
    composed as ``execution.product_proposal`` composes it, through ``profile_view``."""
    import dataclasses

    profile = dataclasses.replace(
        parse_profile(recorded("derived_profile", "valid")), reserved_paths=reserved
    )
    inputs = _inputs()
    inputs["product_proposal"]["profile"] = profile_view(profile, product_files())
    return inputs


async def test_a_proposal_reaching_a_reserved_path_is_shown_it_refused_by_path_and_revises():
    """SIP-0112 H.35 (#3155). Wiring, entered at ``handle()`` with the input the run composes,
    so the declaration is followed from the derived profile to the prompt and to the rails. Bugs
    caught: the reserved paths composed and never shown, so the proposer is refused for a path
    nobody named; or shown and never read by the rails, so the refusal is the model's to make."""
    reaching = yaml.safe_load(_REQUEST)
    beside = yaml.safe_load(_REQUEST)
    beside["footprint"] = ["tally/ledger.py"]
    beside["criteria"][0]["surface"] = "tally.ledger"
    ctx = _ctx(_fenced(yaml.safe_dump(reaching)), _fenced(yaml.safe_dump(beside)))

    result = await StrategyProposeIncrementHandler().handle(
        ctx, _reserving("tally/report.py", "docs")
    )

    first, second = _prompts(ctx)
    assert (
        "**Paths the product's owner reserves.** The owner changes these themselves, and no "
        "cycle writes\nthem."
    ) in first
    assert first.rstrip().count("- `tally/report.py`\n- `docs`") == 1
    assert (
        "the footprint reaches tally/report.py, which the product's owner reserves from a "
        "cycle's change"
    ) in second
    assert result.success, result.error
    artifact = _named(result, "change_request.yaml")
    assert yaml.safe_load(artifact["content"])["footprint"][0] == "tally/ledger.py"


async def test_a_product_reserving_nothing_is_sent_the_request_it_always_was():
    """The edge every product is today. Bugs caught: the section rendered empty, a blank line
    added where it would stand, or a key added to the input, any of which changes a captured
    proposal's prompt and so every replay taken from it."""
    with_none, as_before = _ctx(_fenced(_REQUEST)), _ctx(_fenced(_REQUEST))

    await StrategyProposeIncrementHandler().handle(with_none, _reserving())
    await StrategyProposeIncrementHandler().handle(as_before, _inputs())

    assert _prompts(with_none) == _prompts(as_before)
    assert "reserves" not in _prompts(with_none)[0]
    assert "reserved_paths" not in _reserving()["product_proposal"]["profile"]
    assert _reserving("docs")["product_proposal"]["profile"]["reserved_paths"] == ["docs"]


async def test_a_branch_proposal_given_no_product_input_fails_and_never_reads_as_a_manifests():
    """The edge. Bug caught: a campaign-branch proposal with no ``product_proposal`` input read as
    a sample application's, whose rails would refuse it for want of a manifest, or worse, propose
    against an empty one."""
    ctx = _ctx(_fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs(product=False))

    assert not result.success
    assert "was given no product_proposal" in result.error
    ctx.ports.llm.chat_stream_with_usage.assert_not_called()


async def test_a_greenfield_products_approved_manifest_is_rendered_beside_the_tree():
    """Bug caught: the approved manifest composed onto the input (H.1) and never rendered, so the
    proposer is never shown the structure the product was initialized from."""
    inputs = _inputs()
    inputs["product_proposal"]["approved_manifest"] = {
        "stack": "fullstack_fastapi_react",
        "commit": "1" * 40,
        "content": "api:\n  endpoints:\n    - {method: GET, path: /ledger}\n",
    }
    ctx, plain = _ctx(_fenced(_REQUEST)), _ctx(_fenced(_REQUEST))

    await StrategyProposeIncrementHandler().handle(ctx, inputs)
    await StrategyProposeIncrementHandler().handle(plain, _inputs())

    [prompt] = _prompts(ctx)
    assert "### The interface manifest this product was initialized from" in prompt
    assert "- {method: GET, path: /ledger}" in prompt
    assert "initialized from" not in _prompts(plain)[0]


# --- SIP-0109 §24cp (#2779): a page criterion names its view's anchor where the change adds it --

_ADDS_A_PAGE = """\
kind: feature
prd_delta:
  - id: report-totals-page
    op: add
    text: "A totals page shows the ledger's total."
    main: true
footprint:
  - "tally/report.py"
criteria:
  - id: R1
    statement: The totals page shows the ledger's total
    surface_kind: client_route
    surface: "/totals"
    observable: "the page reads 'total 7' for amounts 3 and 4"
must_not_break: []
"""


def _with_pages() -> dict:
    """Tally's input with a UI base its start serves, and its profile judging two pages."""
    inputs = _inputs()
    profile = inputs["product_proposal"]["profile"]
    profile["public_surfaces"].append({"kind": "ui_base", "url": "http://127.0.0.1:18408/"})
    profile["client_routes"] = ["/", "*"]
    return inputs


async def test_a_page_the_change_adds_is_returned_for_its_anchor_and_stored_with_it():
    """Wiring at ``handle()``: the profile's judged pages and the anchor rule reach the proposer
    through their assets, the rails read the judged pages from the input the run composed
    (``product_context``), the refusal reaches the revision, and the stored request carries the
    anchor acceptance will read. Bugs caught: the rule taught nowhere, so every added page is
    refused blind; ``client_routes`` composed and never read, so a page the profile already
    judges is refused for its missing anchor; the anchor dropped from the stored document."""
    revised = yaml.safe_load(_ADDS_A_PAGE)
    revised["criteria"][0]["anchor"] = "totals-view"
    ctx = _ctx(_fenced(_ADDS_A_PAGE), _fenced(yaml.safe_dump(revised, sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, _with_pages())

    assert result.success, result.error
    first, second = _prompts(ctx)
    assert "**The pages acceptance already reads.**" in first
    assert "\n- `/`\n- `*`\n" in first
    assert "**A criterion on a page this change adds names its view's `anchor`.**" in first
    assert 'anchor: "export-view"' in first  # the example
    assert "[anchor_required]" in second and "/totals, a page this change adds" in second
    artifact = _named(result, "change_request.yaml")
    [criterion] = yaml.safe_load(artifact["content"])["criteria"]
    assert (criterion["surface"], criterion["anchor"]) == ("/totals", "totals-view")


async def test_a_page_criterion_on_a_judged_page_is_accepted_without_an_anchor():
    """The edge: the pages the profile judges come from the run's input. Bug caught: the rails
    reading no judged pages from it, so a criterion on an existing page is refused for an anchor
    the rule says it must not name."""
    on_the_list = _ADDS_A_PAGE.replace('surface: "/totals"', 'surface: "/"')
    ctx = _ctx(_fenced(on_the_list))

    result = await StrategyProposeIncrementHandler().handle(ctx, _with_pages())

    assert result.success, result.error
    artifact = _named(result, "change_request.yaml")
    assert "anchor" not in yaml.safe_load(artifact["content"])["criteria"][0]


async def test_a_product_whose_profile_judges_no_page_is_shown_none():
    """Bug caught: the judged-pages section rendered empty for a product with no client routes
    (Tally, which has no blueprint), telling the proposer every page is judged by nothing."""
    ctx = _ctx(_fenced(_REQUEST))

    await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    assert "The pages acceptance already reads" not in _prompts(ctx)[0]


async def test_an_added_parameterized_page_is_refused_and_never_stored_for_a_build():
    """The outside review of #2780 (P2 1), end to end under the supervisor's refusal: an added
    page whose path needs a seed is refused at every attempt, so no change request is stored and
    nothing is built to block at delivery. The proposer is told the rule before its first attempt
    and why at its second. Bugs caught: the rule taught nowhere; the refusal reaching no revision;
    a request stored anyway, so the supervisor rules on, and the squad builds, a page acceptance
    can never read."""
    unseedable = yaml.safe_load(_ADDS_A_PAGE)
    unseedable["criteria"][0].update(surface="/reports/:report_id", anchor="report-view")
    reply = _fenced(yaml.safe_dump(unseedable, sort_keys=False))
    ctx = _ctx(reply, reply)

    result = await StrategyProposeIncrementHandler().handle(ctx, _with_pages())

    first, second = _prompts(ctx)
    assert "a page this change adds\nwhose path has a parameter" in first
    assert "[added_route_unseedable]" in second
    assert "/reports/:report_id, a page this change adds" in second
    assert not result.success
    assert not result.outputs.get("artifacts")


async def test_an_added_page_reusing_a_pinned_views_anchor_is_returned_and_revised():
    """The outside review's final round (P2), at ``handle()``: the rails read every anchor of the
    approved manifest from the input the run composed (``product_context``), so a page this change
    adds that reuses the home view's root is returned for revision, and only an anchor of its own
    is stored. Bug caught: the manifest's anchors composed and never read, so the reuse passes and
    a page never built reads held where the app's fallback renders the home view."""
    from tests.unit.campaigns.test_product_routes import MANIFEST

    inputs = _with_pages()
    inputs["product_proposal"]["approved_manifest"] = {
        "stack": "fullstack_fastapi_react",
        "commit": "1" * 40,
        "content": MANIFEST,
    }
    reusing = yaml.safe_load(_ADDS_A_PAGE)
    reusing["criteria"][0]["anchor"] = "shelf-list"  # the home view's root, in MANIFEST
    own = yaml.safe_load(_ADDS_A_PAGE)
    own["criteria"][0]["anchor"] = "totals-view"
    ctx = _ctx(
        _fenced(yaml.safe_dump(reusing, sort_keys=False)),
        _fenced(yaml.safe_dump(own, sort_keys=False)),
    )

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    first, second = _prompts(ctx)
    assert "Give each page its own anchor, one no other page carries" in first
    assert "[anchor_not_unique]" in second
    assert "anchor 'shelf-list' for /totals, a page this change adds, and / already" in second
    assert result.success, result.error
    artifact = _named(result, "change_request.yaml")
    assert yaml.safe_load(artifact["content"])["criteria"][0]["anchor"] == "totals-view"


def _after_totals(pages: list) -> dict:
    """Tally with a UI base and no blueprint, so no approved manifest and no judged page, launched
    with the inventory ``increment_launch`` pins (§24dq): ``/totals``, an earlier increment's."""
    inputs = _inputs()
    inputs["product_proposal"]["profile"]["public_surfaces"].append(
        {"kind": "ui_base", "url": "http://127.0.0.1:18408/"}
    )
    inputs["resolved_config"]["campaign_proposal"]["accepted_pages"] = pages
    return inputs


async def test_a_page_reusing_an_earlier_increments_anchor_is_returned_and_revised():
    """SIP-0109 §24dq, at ``handle()`` with the real assets, on a product with no approved
    manifest: the launch block's inventory reaches the proposer, who is shown ``/totals`` and the
    ids its page carried, and the rails, which return ``/summary`` reusing ``totals-row``. Bugs
    caught: the inventory pinned and never read, so the reuse passes and ``/summary``, never built,
    holds where the fallback renders the totals view; or the proposer told nothing, so it guesses
    an anchor and spends a revision learning it was taken."""
    page = {"route": "/totals", "anchor": "totals-view", "testids": ["totals-view", "totals-row"]}
    reusing = yaml.safe_load(_ADDS_A_PAGE)
    reusing["criteria"][0].update(surface="/summary", anchor="totals-row")
    own = yaml.safe_load(_ADDS_A_PAGE)
    own["criteria"][0].update(surface="/summary", anchor="summary-view")
    ctx = _ctx(
        _fenced(yaml.safe_dump(reusing, sort_keys=False)),
        _fenced(yaml.safe_dump(own, sort_keys=False)),
    )

    result = await StrategyProposeIncrementHandler().handle(ctx, _after_totals([page]))

    first, second = _prompts(ctx)
    assert "**The pages acceptance already reads.**" in first
    assert (
        "\n- `/totals`, added by an earlier increment: its page carries `totals-view`, "
        "`totals-row`\n" in first
    )
    assert "[anchor_not_unique]" in second
    assert "anchor 'totals-row' for /summary, a page this change adds, and /totals" in second
    assert result.success, result.error
    artifact = _named(result, "change_request.yaml")
    assert yaml.safe_load(artifact["content"])["criteria"][0]["anchor"] == "summary-view"


async def test_another_campaigns_page_is_taken_and_a_change_to_that_page_names_its_own_anchor():
    """SIP-0109 §24fa (#2997), at ``handle()`` with the real assets: ``/totals`` was added by
    another Campaign of the product, so this Campaign's own inventory is empty and no manifest
    names it. The proposer is shown the page under its own heading, never as one acceptance
    reads; the rails return ``/summary`` reusing ``totals-row``; and a change to ``/totals``
    itself, naming the anchor that page already renders, is taken. Bugs caught: the launch's
    list never read by the rails, which is the issue; the page listed as judged, so a criterion
    on it is told to name no anchor and nothing reads it; or the page's own anchor refused on
    its own route."""
    page = {"route": "/totals", "anchor": "totals-view", "testids": ["totals-view", "totals-row"]}
    reusing = yaml.safe_load(_ADDS_A_PAGE)
    reusing["criteria"][0].update(surface="/summary", anchor="totals-row")
    changing = yaml.safe_load(_ADDS_A_PAGE)
    changing["criteria"][0].update(surface="/totals", anchor="totals-view")
    ctx = _ctx(
        _fenced(yaml.safe_dump(reusing, sort_keys=False)),
        _fenced(yaml.safe_dump(changing, sort_keys=False)),
    )
    inputs = _after_totals([])
    inputs["resolved_config"]["campaign_proposal"]["inherited_pages"] = [page]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    first, second = _prompts(ctx)
    assert "**Pages other Campaigns added to this product.**" in first
    assert "\n- `/totals`: its page carries `totals-view`, `totals-row`\n" in first
    # The outside review of #3591, point 4: the list is context, and says so before the pages.
    scope = first.index("It adds nothing to what this increment must do, and no criterion")
    assert first.index("**Pages other Campaigns added") < scope < first.index("- `/totals`:")
    assert "**The list above is incomplete.**" not in first  # every carried row records pages
    assert "**The pages acceptance already reads.**" not in first
    assert "[anchor_not_unique]" in second
    assert "anchor 'totals-row' for /summary, a page this change adds, and /totals" in second
    assert result.success, result.error
    criterion = yaml.safe_load(_named(result, "change_request.yaml")["content"])["criteria"][0]
    assert (criterion["surface"], criterion["anchor"]) == ("/totals", "totals-view")


_ABSENT = object()


@pytest.mark.parametrize(
    ("key", "value", "why"),
    [
        ("inherited_pages", _ABSENT, "the launch pinned no `inherited_pages`, so it was written"),
        (
            "inherited_pages_unrecorded",
            _ABSENT,
            "the launch pinned no `inherited_pages_unrecorded`, so it was written",
        ),
        ("inherited_pages", None, "the launch's `inherited_pages` is None, not a list of pages"),
        ("inherited_pages", {}, "the launch's `inherited_pages` is {}, not a list of pages"),
        ("inherited_pages", "", "the launch's `inherited_pages` is '', not a list of pages"),
        ("inherited_pages", [{"route": "/totals"}], "names no route or no anchor"),
        ("inherited_pages_unrecorded", None, "`inherited_pages_unrecorded` is None, not a count"),
        ("inherited_pages_unrecorded", "1", "`inherited_pages_unrecorded` is '1', not a count"),
        ("inherited_pages_unrecorded", True, "`inherited_pages_unrecorded` is True, not a count"),
        ("inherited_pages_unrecorded", -1, "`inherited_pages_unrecorded` is -1, not a count"),
    ],
    ids=[
        "no pages key",
        "no count key",
        "pages null",
        "pages a mapping",
        "pages a string",
        "a page with no anchor",
        "count null",
        "count a string",
        "count a boolean",
        "count negative",
    ],
)
async def test_a_block_whose_inherited_pages_cant_be_read_as_written_fails_the_proposal(
    key, value, why
):
    """SIP-0109 §24fa, and the outside review of #3591, point 3: both keys are required and each
    is read as what it is. A missing key is the skew a mixed deploy makes, where a runtime-api
    from before §24fa launched the proposal. Bug caught: null, a wrong type or a missing key read
    as "no page" or "none unrecorded", so a page reusing another Campaign's anchor passes the
    rails, as before #2997, or an incomplete list is shown as whole."""
    ctx = _ctx(_fenced(_ADDS_A_PAGE))
    inputs = _after_totals([])
    block = inputs["resolved_config"]["campaign_proposal"]
    if value is _ABSENT:
        del block[key]
    else:
        block[key] = value

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert not result.success
    assert "the accepted-page inventory can't be read" in result.error
    assert why in result.error
    ctx.ports.llm.chat_stream_with_usage.assert_not_awaited()


@pytest.mark.parametrize(
    ("pages", "listed"),
    [
        ([], "\n- none recorded\n"),
        (
            [{"route": "/totals", "anchor": "totals-view", "testids": ["totals-view"]}],
            "\n- `/totals`: its page carries `totals-view`\n",
        ),
    ],
    ids=["no page recorded", "one page recorded"],
)
async def test_carried_increments_with_no_page_record_are_shown_and_never_stop_the_proposal(
    pages, listed
):
    """The outside review of #3591, point 2. Two accepted increments of other Campaigns are in
    the product from before pages were recorded. The proposer is told the list is short, by how
    many, and to read the product's tree before naming an anchor, and the proposal goes ahead.
    Bugs caught: the count carried on the block and shown to nobody, so a list missing a page
    reads as whole (what the first form of this change did when no page was recorded: no
    section at all); or a product with such history refused every proposal."""
    ctx = _ctx(_fenced(_REQUEST))
    inputs = _after_totals([])
    inputs["resolved_config"]["campaign_proposal"].update(
        inherited_pages=pages, inherited_pages_unrecorded=2
    )

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    [prompt] = _prompts(ctx)
    assert result.success, result.error
    assert "**Pages other Campaigns added to this product.**" in prompt
    assert listed in prompt
    assert "**The list above is incomplete.**" in prompt
    assert "before pages were recorded: 2." in prompt
    assert "look through the product's tree, listed in this request" in prompt
    assert "### The product's tree at commit" in prompt  # the tree it is told to look through
    assert "{{" not in prompt


async def test_a_product_no_other_campaign_added_a_page_to_is_shown_no_section_for_them():
    """The edge beside it: nothing inherited and nothing unrecorded. Bug caught: an empty
    section, or the incomplete notice, shown to every proposal on a product with one Campaign."""
    ctx = _ctx(_fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(ctx, _after_totals([]))

    [prompt] = _prompts(ctx)
    assert result.success, result.error
    assert "other Campaigns" not in prompt and "none recorded" not in prompt


_INHERITED = {"route": "/totals", "anchor": "totals-view", "testids": ["totals-view", "totals-row"]}


def _adds_summary() -> str:
    """A change request the rails take as it is: it adds ``/summary`` with an anchor of its own."""
    request = yaml.safe_load(_ADDS_A_PAGE)
    request["criteria"][0].update(surface="/summary", anchor="summary-view")
    return _fenced(yaml.safe_dump(request, sort_keys=False))


async def test_the_declared_fault_makes_the_first_answer_reuse_an_inherited_anchor_and_no_other():
    """#3605, entered at ``handle()`` with the real assets and rails: the diagnostic for the
    live demonstration of SIP-0109 §24fa. The cycle declares the fault and its launch bound
    ``/totals`` as another Campaign's page. The model answers the same valid request twice. The
    first answer reaches the rails naming ``totals-view`` and is returned; the second is read as
    the model wrote it and taken. Bugs caught: the proposal's seam not asking for the fault, so
    the diagnostic's first answer passes and it shows nothing; the fault applied to the revision
    too, so no proposal of the diagnostic can ever be taken; or the stored request carrying the
    injected anchor."""
    ctx = _ctx(_adds_summary(), _adds_summary())
    ctx.task_id = "task-run_1-m001-strategy.propose_increment"
    inputs = _after_totals([])
    inputs["resolved_config"]["campaign_proposal"]["inherited_pages"] = [_INHERITED]
    inputs["resolved_config"]["fault_injection"] = ["proposal_reuses_inherited_anchor"]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    _first, second = _prompts(ctx)
    assert "[anchor_not_unique]" in second
    assert "anchor 'totals-view' for /summary, a page this change adds, and /totals" in second
    assert result.success, result.error
    criterion = yaml.safe_load(_named(result, "change_request.yaml")["content"])["criteria"][0]
    assert (criterion["surface"], criterion["anchor"]) == ("/summary", "summary-view")


async def test_a_cycle_that_declares_no_fault_reads_the_first_answer_as_the_model_wrote_it():
    """The edge beside it, and every cycle but a diagnostic's: the same launch and the same
    answer, with nothing declared. Bug caught: the seam faulting an undeclared cycle, which
    would return every real proposal that adds a page beside an inherited one."""
    ctx = _ctx(_adds_summary())
    ctx.task_id = "task-run_1-m001-strategy.propose_increment"
    inputs = _after_totals([])
    inputs["resolved_config"]["campaign_proposal"]["inherited_pages"] = [_INHERITED]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    assert len(_prompts(ctx)) == 1


async def test_an_inventory_the_proposal_cant_read_fails_it_and_proposes_nothing():
    """The edge: a page with no anchor can't be held against. Bug caught: it skipped, so the
    proposal runs with that page's anchor free to reuse."""
    ctx = _ctx(_fenced(_ADDS_A_PAGE))

    result = await StrategyProposeIncrementHandler().handle(ctx, _after_totals([{"route": "/t"}]))

    assert not result.success
    assert "names no route or no anchor" in result.error
    ctx.ports.llm.chat_stream_with_usage.assert_not_awaited()


async def test_a_block_an_old_runtime_api_launched_with_no_inventory_fails_the_proposal():
    """SIP-0109 §24dr item 4, the skew a mixed deploy makes: a runtime-api from before §24dq
    launched the proposal, so its block names no inventory. Bug caught: the new nat reading it as
    an empty one, so a page reusing an accepted page's anchor passes the rails, as before #2783."""
    ctx = _ctx(_fenced(_ADDS_A_PAGE))
    inputs = _after_totals([])
    del inputs["resolved_config"]["campaign_proposal"]["accepted_pages"]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert not result.success
    assert "the accepted-page inventory can't be read: the launch pinned none" in result.error
    ctx.ports.llm.chat_stream_with_usage.assert_not_awaited()


# --- SIP-0115 §5.2, §5.3: a goal-set Campaign's proposal (SIP-0109 §24cy) ---

#: The ``goals`` input ``execution.product_proposal`` composes, for an invented goal set on Tally:
#: the first item accepted, the second abandoned, so the third is next.
_GOALS = {
    "revision": 4,
    "reads": "current",
    "goal": "Tally tells a reader what their ledger adds up to",
    "expected_results": [
        {
            "id": "ER-total",
            "statement": "The report ends in the total of its amounts",
            "surface": {"kind": "package_interface", "ref": "tally.report"},
        },
        {
            "id": "ER-plain",
            "statement": "The report reads plainly",
            "surface": {"kind": "none", "reason": "judged by the owner"},
        },
    ],
    "constraints": ["No network access"],
    "out_of_scope": ["Currencies"],
    "backlog": [
        {"id": "B-1", "title": "Parse amounts", "description": "", "serves": ["ER-total"],
         "status": "accepted"},
        {"id": "B-2", "title": "Round totals", "description": "", "serves": ["ER-total"],
         "status": "abandoned", "reason": "§10 row 13: its increment was abandoned"},
        {"id": "B-3", "title": "Report totals", "description": "The report's last line totals it.",
         "serves": ["ER-total"], "status": "pending"},
    ],
    "next_item": "B-3",
}  # fmt: skip


def _on_goals() -> dict:
    inputs = _inputs()
    product = inputs["product_proposal"]
    del product["requirements"]
    product["goals"] = _GOALS
    objective = inputs["resolved_config"]["campaign_proposal"]["objective"]
    del objective["requirements"]
    objective["goals"] = {"goal_set": "prj-tally", "revision": "current"}
    return inputs


def _naming(item: str | None) -> str:
    # A feature names the requirement it adds, on a goal set as anywhere (#3338): 2.9's ruler
    # returned every first proposal that named none.
    request = yaml.safe_load(_REQUEST)
    if item is not None:
        request["backlog_item"] = item
        # §24ek: on a goal set, the main outcome names the item the request serves.
        request["prd_delta"][0]["main"] = item
    return _fenced(yaml.safe_dump(request, sort_keys=False))


async def test_a_result_seen_in_play_is_shown_to_the_proposal_as_a_scenario_surface():
    """Wiring, entered at ``handle()`` with the input the run composes. Bug caught (#3042): a
    result on a ``scenario`` surface rendered as "not observed", or with its kind dropped, so
    the proposer is steered off the scenario criterion the result needs."""
    import copy

    inputs = copy.deepcopy(_on_goals())
    inputs["product_proposal"]["goals"]["expected_results"][0]["surface"] = {
        "kind": "scenario",
        "ref": "the HUD in a play session",
    }
    ctx = _ctx(_naming("B-3"))

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert (
        "- `ER-total`: The report ends in the total of its amounts "
        "(scenario `the HUD in a play session`)"
    ) in prompt
    assert "- `ER-plain`: The report reads plainly (not observed: judged by the owner)" in prompt


async def test_an_endpoint_written_as_the_request_shows_one_is_accepted():
    """#3675, entered at ``handle()``. Bug caught: the request naming ``endpoint`` as a surface and
    never its form, so 24 of 70 first answers gave a bare path or a URL and were refused for it."""
    ctx = _ctx(_fenced(_REQUEST))
    await StrategyProposeIncrementHandler().handle(ctx, _inputs())
    [prompt] = _prompts(ctx)
    [shown] = re.findall(r'an endpoint is written with its method: "([^"]+)"', prompt)
    asked = _REQUEST.replace("surface_kind: package", "surface_kind: endpoint")

    def answered(surface: str) -> str:
        return _fenced(asked.replace('surface: "tally.report"', f'surface: "{surface}"'))

    result = await StrategyProposeIncrementHandler().handle(_ctx(answered(shown)), _inputs())
    bare = await StrategyProposeIncrementHandler().handle(
        _ctx(*[answered(shown.split()[-1])] * 2), _inputs()
    )

    assert result.success, result.error
    assert not bare.success and "is no endpoint" in bare.error


async def test_a_goal_set_request_never_says_to_leave_out_what_the_rails_ask_for():
    """#3672, entered at ``handle()``: a request that leaves out exactly the keys its prompt says to
    leave out is accepted. Bug caught: the goal set's section told every feature to leave its
    ``prd_delta`` out after a rail began refusing one without it (§24ej), and 8 of 14 first
    answers were refused for obeying."""
    ctx = _ctx(_naming("B-3"))
    await StrategyProposeIncrementHandler().handle(ctx, _on_goals())
    [prompt] = _prompts(ctx)
    told = {
        key
        for said in re.findall(r"\bLeave ([^.]*?) out\b", " ".join(prompt.split()))
        for key in re.findall(r"`(\w+)`", said)
    }
    assert "content_hash" in told, "the prompt's own instruction is no longer found"
    written = yaml.safe_load(_REQUEST) | {"backlog_item": "B-3"}
    written["prd_delta"][0]["main"] = "B-3"
    obeying = {key: value for key, value in written.items() if key not in told}

    result = await StrategyProposeIncrementHandler().handle(
        _ctx(_fenced(yaml.safe_dump(obeying, sort_keys=False))), _on_goals()
    )

    assert result.success, result.error


async def test_a_goal_set_proposal_is_shown_the_goal_set_and_names_the_next_item():
    """Wiring (anti-pattern 6a), entered at ``handle()`` with the input the run composes. Bugs
    caught: the goal set composed and never rendered, so the proposer is shown no requirements at
    all; the abandoned item's reason or an item's status dropped (§5.2); the next item computed
    and not shown, so the proposer guesses; the stored request without its item or its revision,
    so the submission binds the proposal to nothing (§5.5a)."""
    ctx = _ctx(_naming("B-3"))

    result = await StrategyProposeIncrementHandler().handle(ctx, _on_goals())

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert "### The product's goal set, revision 4" in prompt
    assert "**The goal:** Tally tells a reader what their ledger adds up to" in prompt
    assert "- `ER-total`: The report ends in the total of its amounts (package_interface " in prompt
    assert "- `ER-plain`: The report reads plainly (not observed: judged by the owner)" in prompt
    assert "- No network access" in prompt and "- Currencies" in prompt
    assert "1. `B-1` Parse amounts: **accepted** (serves ER-total)" in prompt
    assert "2. `B-2` Round totals: **abandoned** (serves ER-total). §10 row 13: its" in prompt
    assert "**Your proposal serves B-3, and only it:** Report totals." in prompt
    assert "backlog_item: B-3" in prompt
    assert "requirements, as `repo:file" not in prompt  # no requirements source is named
    artifact = _named(result, "change_request.yaml")
    stored = yaml.safe_load(artifact["content"])
    assert (stored["backlog_item"], stored["goals_revision"]) == ("B-3", 4)


@pytest.mark.parametrize(
    ("readings", "shown"),
    [(['play: {"wins": 43}'], True), ([], False)],
    ids=["a reading", "no increment read yet"],
)
async def test_a_goal_set_proposal_is_shown_the_products_latest_reading(readings, shown):
    """§24dk, entered at ``handle()``. Bugs caught: the reading composed and not rendered, so the
    squad never sees how its work played; a heading with nothing under it on a Campaign's first
    proposal, which reads as a measure of nothing."""
    ctx = _ctx(_naming("B-3"))
    inputs = _on_goals()
    inputs["product_proposal"]["goals"] = {**_GOALS, "latest_readings": readings}

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert ("How the product measured" in prompt) is shown
    assert ('- play: {"wins": 43}' in prompt) is shown


@pytest.mark.parametrize(
    ("assessments", "shown"),
    [
        (["`ER-1` stale: **not_met**, cause app_work; assessment 2 by op. the sum is off"], True),
        ([], False),
    ],
    ids=["an assessment", "none assessed yet"],
)
async def test_a_goal_set_proposal_is_shown_the_operators_latest_assessments(assessments, shown):
    """#2954, entered at ``handle()``. Bugs caught: the assessments composed and not rendered, so
    the squad never sees how its results were judged; a heading with nothing under it before
    anything was assessed."""
    ctx = _ctx(_naming("B-3"))
    inputs = _on_goals()
    inputs["product_proposal"]["goals"] = {**_GOALS, "assessments": assessments}

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert ("How the operator judged each expected result" in prompt) is shown
    assert ("- `ER-1` stale: **not_met**, cause app_work; assessment 2" in prompt) is shown


@pytest.mark.parametrize(
    ("named", "why"),
    [
        (None, "names no backlog item"),
        ("B-2", "names backlog_item 'B-2', which is abandoned"),
        ("B-1", "names backlog_item 'B-1', which is accepted"),
        ("B-9", "names backlog_item 'B-9', which the backlog doesn't hold"),
    ],
    ids=["names none", "names the abandoned item", "names an accepted item", "names no such item"],
)
async def test_a_proposal_naming_any_but_the_next_item_is_returned_before_a_cycle_is_spent(
    named, why
):
    """§5.3's rail, judged in the proposal task by the real rails on the real input. Bugs caught:
    a proposal naming no item, or an earlier, abandoned or unknown one, reaching the increment
    gate and spending a ruling and a cycle; the refusal not naming the item to propose, so the
    revision guesses again."""
    ctx = _ctx(_naming(named), _naming("B-3"))

    result = await StrategyProposeIncrementHandler().handle(ctx, _on_goals())

    _first, second = _prompts(ctx)
    assert "[not_the_next_backlog_item]" in second
    assert why in second and "backlog_item: B-3" in second
    assert result.success, result.error
    artifact = _named(result, "change_request.yaml")
    assert yaml.safe_load(artifact["content"])["backlog_item"] == "B-3"


async def test_a_requirements_campaigns_proposal_naming_an_item_is_returned():
    """The edge: no goal set. Bug caught: a ``backlog_item`` stored on a Campaign with no backlog,
    so a submission binds it to an item nothing reads."""
    ctx = _ctx(_naming("B-3"), _fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    _first, second = _prompts(ctx)
    assert "this Campaign works from no goal set" in second
    assert result.success, result.error
    assert "backlog_item" not in yaml.safe_load(result.outputs["artifacts"][0]["content"])


async def test_a_product_proposal_is_shown_that_a_half_already_true_stays_in_one_criterion():
    """#2935, through the real render. Bug caught: BT-2's proposal wrote the half of its item the
    head already met as its own criterion, and that criterion's pass abandoned a sound increment
    at row 19. The rule alone didn't prevent it, so the request shows the case, as a split of the
    example's two halves into one criterion."""
    ctx = _ctx(_naming("B-3"))

    await StrategyProposeIncrementHandler().handle(ctx, _on_goals())

    [prompt] = _prompts(ctx)
    assert "**What the product already does stays inside the criterion that changes it.**" in prompt
    assert "this is one criterion, not\ntwo:" in prompt


async def test_a_scenario_proposal_emits_what_each_scenario_observes_for_its_ruling():
    """#3044, entered at the handler's ``handle()``, as the proposal task runs it. Bugs caught:
    a reviewer ruling on a scenario criterion from raw YAML, never shown which assertion is the
    criterion's or what it observes; or the review folded into the stored request, moving the
    hash the ruling binds to."""
    from adapters.remote_execution.fixture_operation_runner import VOCABULARY
    from squadops.campaigns.change_request import SCENARIO_REVIEW_FILENAME
    from tests.unit.campaigns.test_scenario_criterion import _request as scenario_request

    inputs = _inputs()
    inputs["product_proposal"]["scenario_vocabulary"] = VOCABULARY.to_document()
    ctx = _ctx(_fenced(yaml.safe_dump(scenario_request(), sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    request, review = _named(result, "change_request.yaml"), _named(result, "scenario_review.md")
    assert "scenario_review" not in request["content"]
    assert (review["name"], review["media_type"]) == (SCENARIO_REVIEW_FILENAME, "text/markdown")
    assert "## C-2: Clicking the panel's button opens the door" in review["content"]
    assert (
        "| `door-open` (named) | property (path=`Workspace.Door`, name=`CanCollide`) | server "
        "| equals `false` |"
    ) in review["content"]
    # With no map of the place, nothing is said of what a readout holds.
    assert "A number's digits in a readout" not in review["content"]
    assert "| `spawned` (precondition) |" in review["content"]


_SCENARIO_SKILL = [
    {
        "skillset": "fixture-design",
        "version": 1,
        "skill": "scenario-authoring",
        "digest": "0" * 64,
        "files": {
            "SKILL.md": (
                '---\nname: scenario-authoring\ndescription: d\nstops: ["no scenario:"]\n---\n'
                "Write the scenario. If its effect can't be observed, write no change request "
                "and say in one line: `no scenario: <why>`.\n"
            )
        },
    }
]


async def test_a_proposal_answered_with_its_skills_stop_is_not_asked_to_revise():
    """SIP-0116 §17o, at the seam the outside review named: the proposal's revision loop. Bug
    caught: the stop read as a missing ``change_request.yaml`` block, so the model is asked
    again for the change request its skill told it to refuse, and the task fails as "refused
    after its revision budget" with the reason lost."""
    from squadops.capabilities.skill_stops import SkillStop

    line = "no scenario: the total line shows itself as a sound, which fixture/1 can't observe"
    ctx = _ctx(f"`{line}`", _fenced(_REQUEST))
    ctx.task_id = "task-proposal"

    result = await StrategyProposeIncrementHandler().handle(
        ctx, {**_inputs(), "skills": _SCENARIO_SKILL}
    )

    assert ctx.ports.llm.chat_stream_with_usage.await_count == 1
    assert result.success is False
    assert ctx.skill_stop == SkillStop("fixture-design", "scenario-authoring", "no scenario:", line)


# --- SIP-0116 §17ag: a skill's coverage rule, held to its letter (#3482) ---

_TOTAL = "The report ends in the total of its amounts."
_ABOVE = "Every line above the total is as it was."

#: A skill that says a criterion quotes the item it reads, as the scenario-authoring skill does.
_QUOTING_SKILL = [
    {
        **_SCENARIO_SKILL[0],
        "files": {
            "SKILL.md": (
                '---\nname: scenario-authoring\ndescription: d\nquotes_item_after: "Reads:"\n---\n'
                "Each criterion's `observable` quotes the sentence it reads after `Reads:`.\n"
            )
        },
    }
]


def _on_its_own_result(skills: list | None = _QUOTING_SKILL) -> dict:
    """The goal set's next item with a result only it serves, in two sentences: the change, and
    what it leaves alone. ``ER-plain`` is its own too, and its owner says nothing observes it."""
    inputs = copy.deepcopy(_on_goals())
    goals = inputs["product_proposal"]["goals"]
    goals["expected_results"].append(
        {
            "id": "ER-closing",
            "statement": f"{_TOTAL} {_ABOVE}",
            "surface": {"kind": "package_interface", "ref": "tally.report"},
        }
    )
    goals["backlog"][2]["serves"] = ["ER-total", "ER-closing", "ER-plain"]
    if skills is not None:
        inputs["skills"] = skills
    return inputs


def _reading(*observables: str, **more) -> str:
    """The request for B-3 with one criterion for each of ``observables``."""
    request = yaml.safe_load(_REQUEST)
    [criterion] = request["criteria"]
    request["backlog_item"] = request["prd_delta"][0]["main"] = "B-3"
    request["criteria"] = [
        {**criterion, "id": f"R{n}", "observable": o} for n, o in enumerate(observables, start=1)
    ]
    return _fenced(yaml.safe_dump({**request, **more}, sort_keys=False))


async def test_a_sentence_of_the_item_nothing_quotes_is_returned_by_name_and_folded_in():
    """The issue's case, entered at ``handle()`` with the input the run composes. Bugs caught: a
    request that leaves a sentence of its item out reaching the gate, where each miss costs a
    ruling and a revision; the refusal naming the item and not the sentence, so the revision
    guesses; the list the proposer is shown differing from the one the rail reads."""
    ctx = _ctx(
        _reading(f'the last line is "total 7". Reads: "{_TOTAL}"'),
        _reading(f'the last line is "total 7", the first still "3". Reads: "{_TOTAL}" "{_ABOVE}"'),
    )

    result = await StrategyProposeIncrementHandler().handle(ctx, _on_its_own_result())

    first, second = _prompts(ctx)
    assert f"word for word:\n\n1. {_TOTAL}\n2. {_ABOVE}\n\nYour request reads each" in first
    refusals = re.findall(r"^- \[(\w+)\] (.*)$", second, re.M)
    assert [kind for kind, _ in refusals] == ["item_sentence_unread"]
    [(_, detail)] = refusals
    assert detail.startswith("no criterion quotes 1 of the 2 sentences of the item after `Reads:`")
    assert _ABOVE in detail and _TOTAL not in detail
    assert result.success, result.error
    stored = yaml.safe_load(_named(result, "change_request.yaml")["content"])
    assert _ABOVE in stored["criteria"][0]["observable"]


_GAP = {
    "id": "G1",
    "requirement": "report-lines",
    "effect": _ABOVE,
    "why": "no check here compares two reports",
}
_LINES_KEPT = {"id": "report-lines", "op": "add", "text": _ABOVE}
_FROZEN = {
    "criterion_id": "K1",
    "statement": "The lines are the ledger's",
    "surface": "tally.report",
    "observable": f'the lines are "3" and "4". Reads: "{_ABOVE}"',
}


@pytest.mark.parametrize(
    ("observables", "more", "frozen", "refused"),
    [
        ([f"Reads: {_TOTAL}", f"Reads: {_ABOVE}"], {}, [], None),
        ([f"Reads: {_TOTAL}"], {"gaps": [_GAP]}, [], None),
        ([f"Reads: {_TOTAL}"], {}, [_FROZEN], None),
        ([f"Reads: {_TOTAL}"], {"retires": [{"criterion_id": "K1", "reason": "r"}]}, [_FROZEN],
         _ABOVE),
        ([f"Reads: {_TOTAL}"], {}, [{**_FROZEN, "observable": f"it holds: {_ABOVE}"}], _ABOVE),
        ([f"Reads: {_TOTAL} Every line above"], {}, [],
         f"{_ABOVE} [quoted nowhere: 'the total is as it was']"),
    ],
    ids=[
        "a criterion each",
        "a gap quotes it",
        "a frozen criterion quotes it",
        "the frozen one is retired",
        "a frozen one that quotes nothing",
        "quoted in part",
    ],
)  # fmt: skip
async def test_a_sentence_is_covered_by_a_criterion_a_frozen_one_or_a_gap(
    observables, more, frozen, refused
):
    """§17ag's three readers, entered at ``handle()``. Bugs caught: a sentence an earlier
    increment froze a criterion for asked for again, when no test of it can fail before the
    change; a declared gap refused; the request retiring the one criterion that read a sentence;
    and half a quotation passed, or refused without saying which half is missing."""
    if "gaps" in more:
        prd = yaml.safe_load(_REQUEST)["prd_delta"]
        more = {**more, "prd_delta": [{**prd[0], "main": "B-3"}, _LINES_KEPT]}
    ctx = _ctx(*[_reading(*observables, **more)] * 2)
    inputs = _on_its_own_result()
    block = inputs["resolved_config"]["campaign_proposal"]
    block["frozen_criteria"] = frozen
    block["prior_criteria"] = [c["criterion_id"] for c in frozen]

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    prompts = _prompts(ctx)
    marked = f"2. {_ABOVE} (read already by `K1`)" in prompts[0]
    assert marked is (bool(frozen) and "Reads:" in frozen[0]["observable"])
    if refused is None:
        assert result.success, result.error
        return
    assert re.findall(r"^- \[(\w+)\]", prompts[1], re.M) == ["item_sentence_unread"]
    assert f": (1) {refused}. Quote each word for word" in prompts[1]


@pytest.mark.parametrize(
    "inputs",
    [
        lambda: _on_its_own_result(skills=None),
        lambda: _on_its_own_result(skills=_SCENARIO_SKILL),
        lambda: {**_on_goals(), "skills": _QUOTING_SKILL},
    ],
    ids=["no skill", "a skill that declares no rule", "an item with no result of its own"],
)
async def test_a_proposal_taught_no_rule_or_given_no_list_is_held_to_none(inputs):
    """The unchanged half. Bugs caught: the rule applied to every stack's proposals, though one
    skill teaches it (a web request would be refused for a quotation nobody asked it for); and a
    request held to a result three items serve, or refused for a list it was never shown."""
    ctx = _ctx(_naming("B-3"))

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs())

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert "**The item's sentences.**" not in prompt


@pytest.mark.parametrize(
    ("goal", "skills", "refused"),
    [
        (_TOTAL, _QUOTING_SKILL, []),
        (f"{_TOTAL} {_ABOVE}", _QUOTING_SKILL, []),
        (_TOTAL, None, ["goal_text_copied"]),
        ("the last line is", _QUOTING_SKILL, ["goal_text_copied"]),
    ],
    ids=["the item's sentence", "all of the item", "no rule to quote", "another goal's words"],
)
async def test_quoting_the_item_is_no_copy_of_a_goal_that_says_the_same(goal, skills, refused):
    """SIP-0113 §10am. Bugs caught: one rail refusing the quotation the other asks for, so no
    request passes both and the proposal spends its budget; and the exemption reaching a goal
    the item doesn't say, which stays the evaluator's."""
    reply = _reading(f'the last line is "total 7". Reads: "{_TOTAL}" "{_ABOVE}"')
    ctx = _ctx(reply, reply)
    inputs = _on_its_own_result(skills)
    inputs[PROPOSAL_EVIDENCE_INPUT] = {
        "goals": [{"goal_id": "g_report", "statement": goal, "result": "failed"}]
    }

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success is not bool(refused), result.error
    *_, last = _prompts(ctx)
    assert re.findall(r"^- \[(\w+)\]", last, re.M) == refused


async def test_a_handed_skill_whose_header_cant_be_read_fails_the_task_by_name():
    """The edge: a kept copy whose front matter doesn't parse. Bug caught: the rule silently
    dropped, so the task's prompt reads as one that was held to it."""
    broken = [{**_QUOTING_SKILL[0], "files": {"SKILL.md": "---\nname: [\n---\nBody.\n"}}]
    ctx = _ctx(_naming("B-3"))

    with pytest.raises(ValueError, match="skill fixture-design/scenario-authoring: SKILL.md"):
        await StrategyProposeIncrementHandler().handle(ctx, _on_its_own_result(broken))
    ctx.ports.llm.chat_stream_with_usage.assert_not_awaited()


def _mapped_inputs(place_map: dict | None = None) -> dict:
    """``_inputs()`` with the fixture's scenario reader and the door place's map (SIP-0117
    R5.39), as a run composes them for a Campaign on a mapped place."""
    from adapters.remote_execution.fixture_operation_runner import VOCABULARY
    from tests.unit.remote_execution.place_map_fixture import door_map

    inputs = _inputs()
    inputs["product_proposal"]["scenario_vocabulary"] = VOCABULARY.to_document()
    inputs["product_proposal"]["place_map"] = place_map if place_map is not None else door_map()
    return inputs


async def test_a_scenario_reaching_past_the_place_map_is_returned_and_revised_with_its_adds():
    """SIP-0117 R5.39 (#3332), entered at ``handle()``: the proposer is shown the place's map,
    and a scenario that clicks a control neither the map nor the change holds is returned to it
    by name. Its revision declares the panel it adds, and is accepted with ``adds`` stored.
    Bugs caught: the map never reaching the prompt; the check never wired into the seam, so the
    unmapped click is ruled on by a person and spends a play; ``adds`` dropped from the stored
    request, so the ruling binds to a request that doesn't say what it adds."""
    from tests.unit.campaigns.test_scenario_criterion import _request as scenario_request

    unmapped = scenario_request()
    revised = {**scenario_request(), "adds": [{"path": "PlayerGui.DoorPanel"}]}
    ctx = _ctx(
        _fenced(yaml.safe_dump(unmapped, sort_keys=False)),
        _fenced(yaml.safe_dump(revised, sort_keys=False)),
    )

    result = await StrategyProposeIncrementHandler().handle(ctx, _mapped_inputs())

    first, second = _prompts(ctx)
    assert "### The place's map, read on tree `" + "f" * 64 + "`" in first
    # The door map's reader declares no observation that reads a listed value, so none is named.
    assert "Read by another observation" not in first
    assert (
        "- `PlayerGui.Deck.Crate.Bench` TextButton, client: start not shown, not actionable; "
        "crate_open shown, actionable"
    ) in first
    assert "[path_unmapped] criterion C-2: step 2 (click_gui) names " in second
    assert result.success, result.error
    stored = yaml.safe_load(result.outputs["artifacts"][0]["content"])
    assert stored["adds"] == [{"path": "PlayerGui.DoorPanel"}]


async def test_a_scenario_keyed_on_text_where_the_place_holds_a_number_is_returned_by_name():
    """SIP-0117 R5.39, entered at ``handle()``. The 2.9 rehearsals' defect: a rule keyed on
    strings where the game holds a number, caught then only by a person reading the source.
    Bug caught: the mistyped key passing the seam, so the criterion passes on a rule the game
    never calls with those values."""
    from tests.unit.campaigns.test_scenario_criterion import _request as scenario_request
    from tests.unit.remote_execution.scenario_fixture import DOOR_OPENS

    scenario = {
        **DOOR_OPENS,
        "assertions": [
            DOOR_OPENS["assertions"][0],
            {
                "id": "door-open",
                "observe": {
                    "kind": "attribute",
                    "path": "Workspace.Door",
                    "name": "Gauge",
                    "context": "server",
                },
                "expect": {"op": "equals", "value": "2"},
            },
        ],
    }
    mistyped = {**scenario_request(scenario), "adds": [{"path": "PlayerGui.DoorPanel"}]}
    ctx = _ctx(*[_fenced(yaml.safe_dump(mistyped, sort_keys=False))] * 2)

    result = await StrategyProposeIncrementHandler().handle(ctx, _mapped_inputs())

    _first, second = _prompts(ctx)
    assert (
        "[value_mistyped] criterion C-2: assertion door-open reads attribute Workspace.Door "
        "'Gauge' in server and compares it with '2' (text), and the place holds that value as "
        "number"
    ) in second
    assert result.success is False


async def test_a_scenario_reading_a_containers_text_is_returned_naming_the_labels_under_it():
    """#3480 part 2 (SIP-0117 R5.61), entered at ``handle()``. The 2026-12-06 Campaign's second
    proposal named a panel and asked for its text; the reader answers that a panel has none, so
    the check never ran and a gate ruling was spent. Bugs caught: the reader's declaration not
    reaching the seam's check, so the read passes and a person returns it; the refusal not
    naming the labels under the panel, so the revision guesses a second time; the proposer not
    told what reads a label's text until it has been refused for it."""
    from tests.unit.campaigns.test_scenario_criterion import _request as scenario_request
    from tests.unit.remote_execution.place_map_fixture import (
        TALLY,
        TALLY_COUNT,
        TALLY_TOTAL,
        tally_map,
    )
    from tests.unit.remote_execution.scenario_fixture import DOOR_OPENS

    def proposal(path: str) -> str:
        scenario = {
            **DOOR_OPENS,
            "steps": [],
            "assertions": [
                DOOR_OPENS["assertions"][0],
                {
                    "id": "door-open",
                    "observe": {"kind": "gui_state", "path": path, "state": "text",
                                "context": "client"},
                    "expect": {"op": "equals", "value": "1 / 3"},
                },
            ],
        }  # fmt: skip
        return _fenced(yaml.safe_dump(scenario_request(scenario, surface=path), sort_keys=False))

    ctx = _ctx(proposal(TALLY), proposal(TALLY_COUNT))

    result = await StrategyProposeIncrementHandler().handle(ctx, _mapped_inputs(tally_map()))

    first, second = _prompts(ctx)
    # The proposer is told before it writes, from the map's own declaration.
    assert (
        "**Read by another observation.** Each of these reads a value listed above, at the "
        "path it names."
    ) in first
    assert "- `gui_state` with `state: text` reads what is listed as `property` `Text`" in first
    assert (
        f"[path_unmapped] criterion C-2: assertion door-open reads gui_state {TALLY} in client: "
        "gui_state state 'text' reads what the map lists as property 'Text', and no state of "
        "the place lists one at that path, which the map holds as Frame, and the proposal "
        f"doesn't add one. Under it, these hold one: {TALLY_COUNT}, {TALLY_TOTAL}."
    ) in second
    assert result.success, result.error
    stored = yaml.safe_load(result.outputs["artifacts"][0]["content"])
    assert stored["criteria"][0]["surface"] == TALLY_COUNT


@pytest.mark.parametrize(
    ("expect", "named"),
    [
        ({"op": "contains", "value": "3"}, True),
        # The exact check, which the map's text lets a proposer write.
        ({"op": "equals", "value": "1 / 3"}, False),
    ],
    ids=["a-numbers-digits", "the-whole-text"],
)
async def test_the_ruler_is_shown_a_contains_on_a_readout_that_holds_more_than_one_number(
    expect, named
):
    """#3480 part 3 (SIP-0117 R5.61), entered at ``handle()``. The 2026-12-07 shakeout's
    proposal checked a readout of the form "N / M" for a number's digits, which also passes on a
    total ten times too high. The seam accepts it: whether something else pins the number is
    the ruling's to read, so the ruling is shown the check and the text the map read. Bugs
    caught: the check refused at the seam, which the ruling's bar passes when another criterion
    pins the number; the ruler left to find it in raw YAML; the note written for an exact check."""
    from tests.unit.campaigns.test_scenario_criterion import _request as scenario_request
    from tests.unit.remote_execution.place_map_fixture import TALLY_COUNT, tally_map
    from tests.unit.remote_execution.scenario_fixture import DOOR_OPENS

    scenario = {
        **DOOR_OPENS,
        "steps": [],
        "assertions": [
            DOOR_OPENS["assertions"][0],
            {
                "id": "door-open",
                "observe": {"kind": "gui_state", "path": TALLY_COUNT, "state": "text",
                            "context": "client"},
                "expect": expect,
            },
        ],
    }  # fmt: skip
    request = scenario_request(scenario, surface=TALLY_COUNT)
    ctx = _ctx(_fenced(yaml.safe_dump(request, sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, _mapped_inputs(tally_map()))

    assert result.success, result.error
    assert len(_prompts(ctx)) == 1
    review = _named(result, "scenario_review.md")["content"]
    note = (
        "- `door-open` checks for `3` in a text the map read as `0 / 3` at `start`, which "
        "holds 2 numbers."
    )
    assert (note in review) is named
    assert ("The bar: returned, unless the proposal says what else pins the number." in review) is (
        named
    )


async def test_a_place_map_read_on_another_tree_fails_the_task_before_the_model_is_asked():
    """SIP-0117 R5.39: a map is versioned against the tree it was read on. Bug caught: a map
    read before the last accepted increment shown and checked, so what that increment added
    reads as unmapped and the proposer is refused for the framework's stale input."""
    from tests.unit.remote_execution.place_map_fixture import door_map

    ctx = _ctx(_fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(
        ctx, _mapped_inputs(door_map(baseline_tree="e" * 64))
    )

    assert result.success is False
    assert "read on tree eeeeeeeeeeee, and the proposal changes tree ffffffffffff" in result.error
    assert ctx.ports.llm.chat_stream_with_usage.await_count == 0


_PANEL_BUTTON = "PlayerGui.DoorPanel.OpenButton"


def _shaped(shape: str) -> dict:
    """The door request, with the panel its click needs added, and one shape of 2.10 item 10."""
    import copy

    from tests.unit.campaigns.test_scenario_criterion import _request as scenario_request
    from tests.unit.remote_execution.scenario_fixture import DOOR_OPENS

    scenario = copy.deepcopy(DOOR_OPENS)
    shown = {"kind": "gui_state", "path": _PANEL_BUTTON, "state": "visible", "context": "client"}
    if shape == "not_equals_on_added":
        scenario["assertions"][1] = {
            "id": "door-open", "observe": {"kind": "property", "path": "Workspace.Door",
                                           "name": "CanCollide", "context": "server"},
            "expect": {"op": "equals", "value": False},
        }  # fmt: skip
        # The criterion's own reading: absent on the baseline, so not_equals passes there.
        scenario["assertions"].append(
            {"id": "panel", "observe": shown, "expect": {"op": "not_equals", "value": False}}
        )
        scenario["named_assertion"] = "panel"
    elif shape == "setup_needs_added":
        scenario["setup"].append(
            {"action": "wait_until", "observe": shown, "expect": {"op": "equals", "value": True},
             "deadline_s": 5}
        )  # fmt: skip
    elif shape == "precondition_on_added":
        scenario["assertions"].append(
            {"id": "panel", "observe": shown, "expect": {"op": "equals", "value": True}}
        )
    elif shape == "reading_repeats_wait":
        door = scenario["assertions"][1]
        scenario["steps"] = [
            {"action": "hold_key", "key": "E", "seconds": 3},
            {"action": "wait_until", "observe": door["observe"], "expect": door["expect"],
             "deadline_s": 20},
        ]  # fmt: skip
    elif shape == "untimed_wait":
        door = scenario["assertions"][1]
        scenario["steps"].append(
            {"action": "wait_until", "observe": door["observe"], "expect": door["expect"],
             "deadline_s": 20}
        )  # fmt: skip
    surface = {"surface": _PANEL_BUTTON} if shape == "not_equals_on_added" else {}
    request = {**scenario_request(scenario, **surface), "adds": [{"path": "PlayerGui.DoorPanel"}]}
    if shape == "empty_prd_delta":
        request["prd_delta"] = []
    return request


@pytest.mark.parametrize(
    "shape",
    [
        "empty_prd_delta",
        "not_equals_on_added",
        "setup_needs_added",
        "precondition_on_added",
        "reading_repeats_wait",
    ],
)
async def test_each_shape_2_9_returned_by_hand_is_returned_by_name_at_the_seam(shape):
    """The 2.10 plan's item 10 (#3338, SIP-0109 §24ej), entered at ``handle()``. Every rehearsal
    of 2.9's certification returned an increment's first proposal on at least one of these, and
    the ruler's first read missed one. Bug caught: any of them reaching a person, or a play,
    before the rails name it to the proposer."""
    from adapters.remote_execution.fixture_operation_runner import VOCABULARY

    inputs = _inputs()
    inputs["product_proposal"]["scenario_vocabulary"] = VOCABULARY.to_document()
    ctx = _ctx(*[_fenced(yaml.safe_dump(_shaped(shape), sort_keys=False))] * 2)

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    _first, second = _prompts(ctx)
    kinds = re.findall(r"^- \[(\w+)\]", second, re.M)
    assert kinds == [shape], kinds
    assert result.success is False


async def test_a_wait_for_an_effect_that_isnt_timed_is_not_refused_as_a_repeated_reading():
    """The rule's edge: a click, a wait for the door, then the door read is the ordinary way to
    let an effect land. Bug caught: the repeated-wait rule refusing every scenario that waits
    for its own effect, when only a held key's time is defeated by the wait."""
    from adapters.remote_execution.fixture_operation_runner import VOCABULARY

    inputs = _inputs()
    inputs["product_proposal"]["scenario_vocabulary"] = VOCABULARY.to_document()
    ctx = _ctx(_fenced(yaml.safe_dump(_shaped("untimed_wait"), sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error


async def test_a_whole_places_map_reaches_the_proposer_as_a_selection_that_says_so():
    """SIP-0117 R5.39 part 3, entered at ``handle()``. Bugs caught: a map the size of a whole
    place's (about 13,000 instances) rendered whole into the request; or a selection the
    proposer isn't told is one, so it reads an unlisted path as one the place doesn't hold."""
    from tests.unit.remote_execution.place_map_fixture import door_map

    document = door_map()
    start = document["states"][0]
    start["instances"] = [
        *start["instances"],
        *({"path": f"Workspace.Yard.Row{n // 100}.Part{n}", "class": "Part",
           "context": "server"} for n in range(13_000)),
    ]  # fmt: skip
    document["states"] = [start]
    ctx = _ctx(_fenced(_REQUEST))

    small = await StrategyProposeIncrementHandler().handle(
        _ctx(_fenced(_REQUEST)), _mapped_inputs()
    )
    result = await StrategyProposeIncrementHandler().handle(ctx, _mapped_inputs(document))

    assert small.success and result.success, result.error
    [prompt] = _prompts(ctx)
    import re

    left_out = re.search(
        r"\*\*What this selection leaves out:\*\* (\d+) instances and 0 values", prompt
    )
    assert left_out and int(left_out.group(1)) > 12_000
    assert re.search(r"- `Workspace\.Yard\.Row\d+`: 100 instances \(Part 100\)", prompt)
    assert len(prompt) < 120_000


def _outcomes(edit) -> dict:
    request = yaml.safe_load(_REQUEST)
    edit(request)
    return request


def _second_section(r):
    r["prd_delta"].append({"id": "report-csv", "op": "add", "text": "The report exports as CSV."})


@pytest.mark.parametrize(
    ("edit", "kind"),
    [
        (lambda r: r["prd_delta"][0].pop("main"), "main_outcome_unmarked"),
        (lambda r: (_second_section(r), r["prd_delta"][1].update(main=True)),
         "main_outcome_unmarked"),
        (lambda r: r["prd_delta"][0].update(main="B-9"), "main_outcome_not_the_item"),
        (lambda r: r.update(gaps=[{"id": "G1", "requirement": "nowhere", "effect": "e",
                                   "why": "w"}]), "gap_unknown_requirement"),
        (lambda r: r.update(gaps=[{"id": "G1", "requirement": "report-totals",
                                   "effect": "the total is right", "why": "w"}]),
         "gap_on_main_outcome"),
        (lambda r: r["criteria"][0].update(players=2), "multi_client_criterion"),
    ],
)  # fmt: skip
async def test_a_main_outcome_or_gap_the_seam_cant_rule_on_is_returned_by_name(edit, kind):
    """SIP-0109 §24ek and SIP-0117 R5.42 (#3335, #3336), entered at ``handle()``. Bugs caught: a
    feature with no main outcome, or two, ruled on as if the ruler knew what it's for; a main
    mark that names some other item; a gap on nothing, or on the main outcome itself, so the
    increment's point is accepted unverified; a multi-client effect proposed as checked."""
    ctx = _ctx(*[_fenced(yaml.safe_dump(_outcomes(edit), sort_keys=False))] * 2)

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    _first, second = _prompts(ctx)
    kinds = re.findall(r"^- \[(\w+)\]", second, re.M)
    assert kinds == [kind], kinds
    assert result.success is False


async def test_a_declared_gap_reaches_the_ruler_after_the_main_outcome():
    """SIP-0109 §24ek, entered at ``handle()``. Bugs caught: the gap stored but never shown, so
    an approval accepts what nobody read; the main outcome shown after the gaps, so the ruler
    reads the caveats before the claim."""
    gap = {"id": "G1", "requirement": "report-csv", "effect": "the file opens in a spreadsheet",
           "why": "no check here opens another application"}  # fmt: skip
    request = _outcomes(lambda r: (_second_section(r), r.update(gaps=[gap])))
    ctx = _ctx(_fenced(yaml.safe_dump(request, sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    assert result.success, result.error
    stored = yaml.safe_load(_named(result, "change_request.yaml")["content"])
    assert stored["gaps"] == [gap]
    review = _named(result, "increment_review.md")["content"]
    assert review.index("## Main outcome") < review.index("## Coverage gaps")
    assert "- **report-totals:** The report ends in a line giving the total" in review
    assert "| `G1` | report-csv | the file opens in a spreadsheet |" in review


async def test_a_gaps_text_with_a_pipe_stays_in_its_cell():
    """The Spark's review. Bug caught: a `|` or a line break in a gap's text ends its cell, so
    the ruler reads the why under the wrong column, or loses it."""
    gap = {"id": "G1", "requirement": "report-csv", "effect": "opens in A | B",
           "why": "no check\nopens it"}  # fmt: skip
    request = _outcomes(lambda r: (_second_section(r), r.update(gaps=[gap])))
    ctx = _ctx(_fenced(yaml.safe_dump(request, sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, _inputs())

    review = _named(result, "increment_review.md")["content"]
    assert "| `G1` | report-csv | opens in A \\| B | no check opens it |" in review


_TREE = ["tally/report.py", "tally/ledger.py", "checks/check_report.py"]


@pytest.mark.parametrize(
    ("footprint", "paths", "rows"),
    [
        # #3178's shape: a path one directory off the file the product holds.
        (["tally/report.py", "tally/ui/report.py"], _TREE,
         ["| `tally/report.py` | held |",
          "| `tally/ui/report.py` | **new**: the product holds no file at this path; nearest "
          "held: `tally/report.py` |"]),
        # #3382: a common name held in many places names the first three, in order.
        (["tally/new/__init__.py"],
         [*_TREE, "tally/d/__init__.py", "tally/a/__init__.py", "tally/c/__init__.py",
          "tally/b/__init__.py"],
         ["| `tally/new/__init__.py` | **new**: the product holds no file at this path; nearest "
          "held: `tally/a/__init__.py`, `tally/b/__init__.py`, `tally/c/__init__.py` |"]),
        # #3382: a new file no held file shares a name with names no neighbour.
        (["tally/summary.py"], _TREE,
         ["| `tally/summary.py` | **new**: the product holds no file at this path |"]),
        (["tally/*.py", "tally/docs/**"], _TREE,
         ["| `tally/*.py` | a pattern matching 2 files |",
          "| `tally/docs/**` | a pattern matching **no file** the product holds |"]),
        (["tally/l*.py", "tally/ledge?.py"], _TREE,
         ["| `tally/l*.py` | a pattern matching 1 file |",
          "| `tally/ledge?.py` | a pattern matching 1 file |"]),
        # Shown no tree: nothing is said of what the product holds.
        (["tally/report.py"], None, None),
    ],
)  # fmt: skip
async def test_the_ruler_reads_each_footprint_path_against_the_product(footprint, paths, rows):
    """#3181, entered at ``handle()`` with the ``source_repository`` view a source-backed run
    gives. Bugs caught: a footprint approved with a path the product doesn't hold, unread
    against the tree (#3178: two approved footprints named a HUD one directory off the one the
    product held); a glob that matches nothing read as covering something; and a section
    written for a proposal shown no tree, claiming what the product holds."""
    request = _outcomes(lambda r: r.update(footprint=footprint))
    inputs = _inputs()
    if paths is None:
        inputs["source_repository"].pop("paths", None)
    else:
        inputs["source_repository"]["paths"] = paths
    ctx = _ctx(_fenced(yaml.safe_dump(request, sort_keys=False)))

    result = await StrategyProposeIncrementHandler().handle(ctx, inputs)

    assert result.success, result.error
    review = _named(result, "increment_review.md")["content"]
    if rows is None:
        assert "## Footprint against the product" not in review
        return
    section = review[review.index("## Footprint against the product") :]
    shown = [line for line in section.splitlines() if line.startswith("| `")]
    # The authored entries, then the criterion's own test file the framework adds, which is new.
    assert shown == [
        *rows,
        "| `checks/check_criterion_R1.py` | **new**: the product holds no file at this path |",
    ]
    # After the claim and its caveats: the ruler reads what the change is before where it lands.
    assert review.index("## Main outcome") < review.index("## Footprint against the product")


async def test_the_proposer_is_shown_what_each_label_reads_at_each_state():
    """#3480 part 1, entered at ``handle()`` with a stored map whose labels carry their text.
    Bugs caught: the proposer shown only that two labels hold text, so it names the one that
    holds words and no number (the 2026-12-06 return, criteria_not_checkable); a state's text
    left out, so a check can't be written on the readout's form after the change."""
    from tests.unit.remote_execution.place_map_fixture import door_map

    document = door_map()
    for state, gold in zip(document["states"], ("Gold: 0 / 100", "Gold: 15 / 100"), strict=True):
        state["instances"] = [
            *state["instances"],
            {"path": "PlayerGui.Deck.Gold", "class": "TextLabel", "context": "client"},
            {"path": "PlayerGui.Deck.Caption", "class": "TextLabel", "context": "client"},
        ]
        state["values"] = [
            *state["values"],
            {"kind": "property", "path": "PlayerGui.Deck.Gold", "name": "Text", "type": "text",
             "context": "client", "text": gold},
            {"kind": "property", "path": "PlayerGui.Deck.Caption", "name": "Text",
             "type": "text", "context": "client", "text": "Your gold"},
        ]  # fmt: skip
    ctx = _ctx(_fenced(_REQUEST))

    result = await StrategyProposeIncrementHandler().handle(ctx, _mapped_inputs(document))

    assert result.success, result.error
    [prompt] = _prompts(ctx)
    assert (
        '- property `PlayerGui.Deck.Gold` `Text`: text, client; reads "Gold: 0 / 100" at start, '
        '"Gold: 15 / 100" at crate_open'
    ) in prompt
    assert '- property `PlayerGui.Deck.Caption` `Text`: text, client; reads "Your gold"' in prompt
    assert "check a readout by its whole text" in prompt
