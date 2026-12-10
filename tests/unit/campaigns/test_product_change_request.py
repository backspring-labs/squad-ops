"""The rails on a repository-backed Project (SIP-0109 §24bv point 5, and §24cj's scope ruling).

Entered at ``validate_proposal``, the one function the proposal task's handler calls, with the
product context the run composes: the shared fixture's Tally as its derived profile was recorded,
its tree as the fixture holds it. The documents are invented changes to Tally.
"""

from __future__ import annotations

import dataclasses

import pytest
import yaml

from squadops.campaigns.change_request import (
    IncrementBasis,
    PlacedCriterionFile,
    ProductContext,
    ProposalContext,
    RefusalKind,
    authored_view,
    content_hash,
    load_stored_change_request,
    stored_change_request,
    validate_proposal,
)
from squadops.campaigns.criterion_placement import runner_placements
from squadops.projects.derived_profile import parse_profile
from tests.fixtures.shared_contract.repository import product_files, recorded

_PROFILE = parse_profile(recorded("derived_profile", "valid"))
#: Tally's surfaces as the proposal's handler reads them (``product_context``).
_PRODUCT = ProductContext(
    surfaces=(
        ("http_base", "http://127.0.0.1:18407/"),
        ("command", "python3 -m tally"),
        ("package", "tally"),
    ),
    placements=runner_placements(_PROFILE.runners, _PROFILE.gaps, product_files()),
    test_files=_PROFILE.test_files,
)


def _context(scope=("tally/**",), product=_PRODUCT, prior=()) -> ProposalContext:
    return ProposalContext(
        proposal_id="prop_tally0001",
        version=1,
        baseline_tree="f" * 64,
        baseline_manifest="",
        expected_stack="",
        allowed_scope=scope,
        prior_criteria=prior,
        product=product,
    )


def _request(**overrides) -> dict:
    authored = {
        "kind": "feature",
        "prd_delta": [
            {
                "id": "report-totals",
                "op": "add",
                "text": "The report ends in a total.",
                "main": True,
            }
        ],
        "footprint": ["tally/report.py"],
        "criteria": [
            {
                "id": "R1",
                "statement": "The report's last line is the total of its amounts",
                "surface_kind": "package",
                "surface": "tally.report",
                "observable": "render([3, 4])'s last line is 'total 7'",
            }
        ],
        "must_not_break": [],
    }
    authored.update(overrides)
    return authored


def test_an_accepted_product_request_carries_its_basis_footprint_and_placed_criterion_file():
    """The accepted shape. Bugs caught: the placed criterion file left out of the footprint, so
    the build may not write the test the evaluation runs; the placement not stored, so every reader
    after the proposal places it again (or can't, with no stack); the basis not stored, so the
    request reads back as a sample application's and its authored footprint is dropped."""
    verdict = validate_proposal(_request(), _context())

    assert verdict.accepted, verdict.refusals
    request = verdict.change_request
    assert request.basis is IncrementBasis.CAMPAIGN_BRANCH
    assert request.footprint == ("tally/report.py", "checks/check_criterion_R1.py")
    assert request.criterion_files == (PlacedCriterionFile("R1", "checks/check_criterion_R1.py"),)
    assert load_stored_change_request(stored_change_request(request)) == request


def test_the_ruling_binds_the_authored_footprint():
    """§9.2 on a product, where the footprint is authored. Bug caught: the footprint left out of
    the hash as a derived field, so a stored request whose footprint was widened after the ruling
    loads as the request that was ruled on."""
    request = validate_proposal(_request(), _context()).change_request
    data = yaml.safe_load(stored_change_request(request))
    data["footprint"] = ["tally/**", "checks/check_criterion_R1.py"]

    with pytest.raises(ValueError, match="does not match its hash"):
        load_stored_change_request(yaml.safe_dump(data))


@pytest.mark.parametrize(
    ("overrides", "kind", "detail"),
    [
        (
            {"manifest_delta": [{"op": "remove", "target": "entity", "key": "Run"}]},
            RefusalKind.MANIFEST_DELTA_ON_PRODUCT,
            "no interface manifest",
        ),
        ({"footprint": []}, RefusalKind.NOTHING_TO_BUILD, "names no file"),
        ({"footprint": ["tally/report.py", "tools/build.py"]}, RefusalKind.OUT_OF_SCOPE, "tools"),
        (
            {"footprint": ["/etc/passwd"]},
            RefusalKind.MALFORMED,
            "leaves the product's repository",
        ),
    ],
    ids=["a manifest delta", "no footprint", "out of scope", "an absolute path"],
)
def test_a_product_request_breaking_a_rail_is_refused_by_name(overrides, kind, detail):
    """Bug caught: a product request with a manifest delta, nothing to build, a footprint outside
    the objective's scope, or a path outside the product, reaching the gate."""
    verdict = validate_proposal(_request(**overrides), _context())

    assert not verdict.accepted
    assert [r.kind for r in verdict.refusals if r.kind is kind], verdict.refusals
    assert any(detail in r.detail for r in verdict.refusals if r.kind is kind)


def test_the_products_own_tests_are_the_scopes_and_the_placed_criterion_file_is_not():
    """§24cj, the supervisor's ruling under the owner's delegation: on a product, only the criterion
    test files the framework places are the framework's. Bugs caught: the product's own test edits
    let through a scope of its source alone (the scope stops governing them); or the placed
    criterion file read against the scope, so a scope of ``tally/**`` admits no criterion at all."""
    own_test = _request(footprint=["tally/report.py", "checks/check_report.py"])

    refused = validate_proposal(own_test, _context())
    placed_only = validate_proposal(_request(), _context(scope=("tally/report.py",)))
    widened = validate_proposal(own_test, _context(scope=("tally/**", "checks/check_report.py")))

    [out] = [r for r in refused.refusals if r.kind is RefusalKind.OUT_OF_SCOPE]
    assert "checks/check_report.py" in out.detail and "tally/report.py" not in out.detail
    assert placed_only.accepted, placed_only.refusals
    assert widened.accepted, widened.refusals


@pytest.mark.parametrize(
    ("path", "pattern", "inside"),
    [
        ("checks/check_report.py", "checks/**/check_*.py", True),
        ("checks/unit/check_report.py", "checks/**/check_*.py", True),
        ("checks/unit/deep/check_report.py", "checks/**/check_*.py", True),
        ("report.py", "**/report.py", True),
        ("tally/a/b/report.py", "tally/**/a/**/report.py", True),
        ("tally/a/report.py", "tally/**/a/**/report.py", True),
        ("tally/report.py", "tally/**/a/**/report.py", False),
        ("checksum/check_report.py", "checks/**/check_*.py", False),
        ("checks/report_check.py", "checks/**/check_*.py", False),
        ("tally/report.py", "checks/**", False),
    ],
)
def test_a_double_star_directory_stands_for_none_too(path, pattern, inside):
    """#3493. Bug caught: ``checks/**/check_*.py`` covering a file two folders down and refusing
    the one directly under ``checks/``, which is where a product keeps most of them. And the
    fix widening a pattern past its own folder or its file's name."""
    from squadops.campaigns.change_request import in_footprint

    assert in_footprint(path, (pattern,)) is inside


def test_a_scope_written_with_a_double_star_covers_the_folders_own_files():
    """#3493, entered at ``validate_proposal``. Bug caught: the 2.10 counted Campaign's scope,
    written to cover every test file under one folder, refusing a product test file directly in
    that folder as outside the objective's scope."""
    own_test = _request(footprint=["tally/report.py", "checks/check_report.py"])

    verdict = validate_proposal(own_test, _context(scope=("tally/**", "checks/**/check_*.py")))
    elsewhere = validate_proposal(own_test, _context(scope=("tally/**", "other/**/check_*.py")))

    assert verdict.accepted, verdict.refusals
    [out] = [r for r in elsewhere.refusals if r.kind is RefusalKind.OUT_OF_SCOPE]
    assert "checks/check_report.py" in out.detail


def test_a_footprint_naming_its_own_placed_criterion_file_is_the_request_without_it():
    """#3493: the framework appends each placed criterion file to the footprint, so a request that
    names one asks for what it would get. Bugs caught: the placed file read against the scope, so
    a revision that kept the footprint it was shown is refused for the framework's own file; and
    the excuse reaching a test path the framework places nothing at."""
    plain = validate_proposal(_request(), _context()).change_request
    naming_placed = _request(footprint=["tally/report.py", "checks/check_criterion_R1.py"])
    naming_another = _request(footprint=["tally/report.py", "checks/check_criterion_R2.py"])

    accepted = validate_proposal(naming_placed, _context())
    refused = validate_proposal(naming_another, _context())

    assert accepted.accepted, accepted.refusals
    assert accepted.change_request == plain
    [out] = [r for r in refused.refusals if r.kind is RefusalKind.OUT_OF_SCOPE]
    assert "checks/check_criterion_R2.py" in out.detail and "leave those out" in out.detail
    assert "tally/report.py" not in out.detail.split("outside the objective")[0]


def test_a_stored_request_shown_for_revision_is_as_authored_and_passes_the_rails_again():
    """#3493, entered where the gate builds a revision's block (``authored_view``) and fed back
    through the rails the revision meets. Bug caught: the revision shown the stored document, whose
    derived fields and placed criterion file it is refused for keeping (``authored_derived_field``
    on basis, criterion_files and goals_revision, then ``out_of_scope``)."""
    first = validate_proposal(_request(), _context()).change_request
    stored = stored_change_request(first)

    shown = yaml.safe_load(authored_view(stored))
    again = validate_proposal(shown, _context())

    assert shown["footprint"] == ["tally/report.py"]
    assert not {
        "basis", "criterion_files", "goals_revision", "content_hash",
        "proposal_id", "version", "baseline_tree",
    } & set(shown)  # fmt: skip
    assert again.accepted, again.refusals
    assert again.change_request == first
    # The stored document itself is what the rails refuse: the defect, on the same input.
    kept = validate_proposal(yaml.safe_load(stored), _context())
    assert [r.kind for r in kept.refusals] == [RefusalKind.AUTHORED_DERIVED_FIELD]


def test_a_document_that_is_no_mapping_is_shown_as_it_is():
    """Bug caught: a stored artifact that isn't a change request raising inside the gate, where
    the loader's own refusal should name it."""
    assert authored_view("- not\n- a request\n") == "- not\n- a request\n"


@pytest.mark.parametrize(
    ("criterion", "detail"),
    [
        ({"surface_kind": "command", "surface": "tally-cli export"}, "no command 'tally-cli"),
        ({"surface_kind": "package", "surface": "tallyx"}, "no package 'tallyx'"),
        ({"surface_kind": "client_route", "surface": "/report"}, "no UI base"),
        ({"surface_kind": "endpoint", "surface": "/report"}, "no endpoint"),
    ],
    ids=["an undeclared command", "another package", "a page with no UI", "an endpoint unwritten"],
)
def test_a_criterion_on_a_surface_the_profile_doesnt_name_is_refused(criterion, detail):
    """§24bv point 5: a criterion asserts at a surface the derived profile names. Bugs caught: a
    criterion on a command or package Tally doesn't declare, or on a page with no UI base,
    admitted, so its test asserts where no caller reaches."""
    authored = _request()
    authored["criteria"][0].update(criterion)

    verdict = validate_proposal(authored, _context())

    [refusal] = [r for r in verdict.refusals if r.kind is RefusalKind.UNKNOWN_SURFACE]
    assert detail in refusal.detail


@pytest.mark.parametrize(
    "surface",
    [("command", "python3 -m tally report"), ("endpoint", "GET /report"), ("package", "tally")],
)
def test_a_criterion_on_a_declared_surface_or_under_one_is_accepted(surface):
    """Bug caught: a subcommand of a declared command, an endpoint under the HTTP base, or the
    package itself refused as unknown."""
    authored = _request()
    authored["criteria"][0].update(surface_kind=surface[0], surface=surface[1])

    assert validate_proposal(authored, _context()).accepted


def test_a_criterion_whose_paths_leave_the_footprint_or_no_runner_tests_is_refused():
    """Bugs caught: a criterion exercising a file the build may not touch, or one no runner can
    host, accepted and frozen with no test file the product's checks run."""
    stray, untested = _request(), _request(footprint=["tally/report.py", "tools/build.py"])
    stray["criteria"][0]["paths"] = ["tally/ledger.py"]
    untested["criteria"][0]["paths"] = ["tools/build.py"]

    stray_verdict = validate_proposal(stray, _context())
    untested_verdict = validate_proposal(untested, _context(scope=("tally/**", "tools/**")))

    assert [r.kind for r in stray_verdict.refusals] == [RefusalKind.SURFACE_OUTSIDE_FOOTPRINT]
    assert [r.kind for r in untested_verdict.refusals] == [RefusalKind.UNPLACEABLE_CRITERION]
    assert "no runner's tests cover tools/build.py" in untested_verdict.refusals[0].detail


def test_a_criterion_file_name_the_product_already_holds_elsewhere_is_refused_at_the_rails():
    """#2860, entered where the proposal's rails run (``validate_proposal``), with the placements
    the runtime reads from the head (``runner_placements``). Bug caught: the rails accept
    ``checks/check_criterion_R1.py`` while the product holds a module of that name at another
    path, and the runner's collection stops on the two (#2858)."""
    tree = (*product_files(), "legacy/check_criterion_R1.py")
    product = dataclasses.replace(
        _PRODUCT, placements=runner_placements(_PROFILE.runners, _PROFILE.gaps, tree)
    )

    verdict = validate_proposal(_request(), _context(product=product))

    [refusal] = verdict.refusals
    assert refusal.kind is RefusalKind.UNPLACEABLE_CRITERION
    assert "legacy/check_criterion_R1.py" in refusal.detail


def test_a_sample_applications_request_still_refuses_a_footprint_and_criterion_paths():
    """The manifest rails are unchanged. Bug caught: the product's authored fields admitted on a
    sample application, whose footprint the stack's scaffold map derives."""
    sample = dataclasses.replace(_context(), product=None, baseline_manifest="api: {}\n")

    footprint = validate_proposal({**_request(), "manifest_delta": []}, sample)
    criterion = _request()
    del criterion["footprint"]
    criterion["criteria"][0]["paths"] = ["tally/report.py"]

    assert [r.kind for r in footprint.refusals] == [RefusalKind.AUTHORED_DERIVED_FIELD]
    assert "paths are named only on a repository-backed Project" in (
        validate_proposal(criterion, sample).refusals[0].detail
    )


# --- the outside review of #2771 (§24cj): unique placements, and a placement bound and checked --


def _two(first: str, second: str) -> dict:
    authored = _request()
    authored["criteria"].append({**authored["criteria"][0], "id": second})
    authored["criteria"][0]["id"] = first
    return authored


@pytest.mark.parametrize(
    ("ids", "prior", "kind", "named"),
    [
        (("T-1", "T_1"), (), RefusalKind.CRITERION_FILE_COLLISION, "criteria T-1, T_1 would share"),
        (("R1", "R1"), (), RefusalKind.DUPLICATE_CRITERION, "criterion R1 is named 2 times"),
        (("T-1", "R2"), ("T_1",), RefusalKind.CRITERION_FILE_COLLISION, "rename T-1"),
    ],
    ids=["two ids one file", "one id twice", "an id naming a frozen criterion's file"],
)
@pytest.mark.parametrize("basis", ["product", "sample application"])
def test_two_criteria_that_would_share_a_test_file_are_refused_by_name(
    ids, prior, kind, named, basis
):
    """The review's P1. ``T-1`` and ``T_1`` both name ``check_criterion_T_1.py``. Bugs caught: the
    second criterion's test overwriting the first's, one verifier bundle frozen for two criteria,
    and on a later increment a new criterion's file overwriting a frozen one's. Both bases name a
    file the same way (``scaffold.criterion_module_name``), so both refuse it."""
    context = _context(prior=prior)
    if basis == "sample application":
        context = dataclasses.replace(context, product=None, baseline_manifest="api: {}\n")
    authored = _two(*ids)
    if basis == "sample application":
        del authored["footprint"]

    verdict = validate_proposal(authored, context)

    assert not verdict.accepted
    [refusal] = [r for r in verdict.refusals if r.kind is kind]
    assert named in refusal.detail


def test_a_placement_that_puts_two_criteria_at_one_path_is_refused_whatever_placed_them():
    """Unique placed paths across the proposal, checked on the placements themselves, not only on
    the ids. Bug caught: a runner whose template names no criterion (a malformed placement handed
    to the rails as data) placing every criterion at one file, accepted."""
    from squadops.campaigns.criterion_placement import RunnerPlacement

    one_file = RunnerPlacement("unittest", ("report",), ("tally/**",), "checks/check_fixed.py")
    context = _context(product=dataclasses.replace(_PRODUCT, placements=(one_file,)))

    verdict = validate_proposal(_two("R1", "R2"), context)

    [refusal] = verdict.refusals
    assert refusal.kind is RefusalKind.CRITERION_FILE_COLLISION
    assert refusal.detail.startswith("criteria R1, R2 would all be placed at checks/check_fixed.py")


def _stored(**edit) -> str:
    """The accepted request's stored document, with ``edit`` applied to its data after the
    ruling, its hash left as the ruling bound it."""
    data = yaml.safe_load(
        stored_change_request(validate_proposal(_request(), _context()).change_request)
    )
    for key, value in edit.items():
        data[key] = value(data) if callable(value) else value
    return yaml.safe_dump(data, sort_keys=False)


@pytest.mark.parametrize(
    ("edit", "refused"),
    [
        # Moved, with its footprint entry moved to match: only the hash can tell.
        (
            {
                "criterion_files": [
                    {"criterion_id": "R1", "path": "checks/check_criterion_R1x.py"}
                ],
                "footprint": ["tally/report.py", "checks/check_criterion_R1x.py"],
            },
            "not named for it",
        ),
        (
            {
                "criterion_files": [{"criterion_id": "R1", "path": "tests/check_criterion_R1.py"}],
                "footprint": ["tally/report.py", "tests/check_criterion_R1.py"],
            },
            "does not match its hash",
        ),
        ({"criterion_files": []}, "its criteria are R1, and it places none"),
        (
            {
                "criterion_files": [{"criterion_id": "R1", "path": "checks/check_criterion_R1.py"}]
                * 2
            },
            "each criterion once",
        ),
        ({"footprint": ["tally/report.py"]}, "is not in the footprint"),
        (
            {"criterion_files": [{"criterion_id": "R9", "path": "checks/check_criterion_R9.py"}]},
            "it places R9",
        ),
    ],
    ids=[
        "renamed for no criterion",
        "moved under another root",
        "dropped",
        "placed twice",
        "left out of the footprint",
        "placed for another criterion",
    ],
)
def test_a_stored_placement_changed_after_the_ruling_is_refused_by_name(edit, refused):
    """The review's P2. The placement is derived, and every reader after the ruling reads it from
    the stored request. Bugs caught: a placement edited in the vault (the test moved, dropped,
    doubled, renamed, left out of what the build may write) read as the one ruled on, so the build
    writes, and the evaluation freezes, a file nobody approved."""
    with pytest.raises(ValueError, match=refused):
        load_stored_change_request(_stored(**edit))


def test_the_ruling_binds_the_placement_where_nothing_else_tells_it_apart():
    """The hash half of P2: a placement moved to another file of the footprint named for its
    criterion, the footprint untouched, is consistent on its face. Bug caught: the placement left
    out of the hash, so the build writes, and the evaluation freezes, a file nobody approved."""
    authored = _request(footprint=["tally/report.py", "tests/check_criterion_R1.py"])
    authored["criteria"][0]["paths"] = ["tally/report.py"]
    verdict = validate_proposal(authored, _context(scope=("tally/**", "tests/**")))
    assert verdict.accepted, verdict.refusals
    data = yaml.safe_load(stored_change_request(verdict.change_request))
    data["criterion_files"] = [{"criterion_id": "R1", "path": "tests/check_criterion_R1.py"}]

    with pytest.raises(ValueError, match="does not match its hash"):
        load_stored_change_request(yaml.safe_dump(data, sort_keys=False))


def test_a_sample_applications_request_carrying_a_placement_is_refused():
    """The mirror: a sample application's stack places its criteria. Bug caught: a placement
    written into its stored request read by ``increment_criterion_files`` over the stack's."""
    from tests.unit.campaigns.test_change_request import _STORED_REQUESTS

    stored = _STORED_REQUESTS[0].read_text()  # a request stored by a live campaign, as stored
    load_stored_change_request(stored)
    data = yaml.safe_load(stored)
    data["criterion_files"] = [{"criterion_id": "T1", "path": "backend/tests/x.py"}]

    with pytest.raises(ValueError, match="a sample application's request places no criterion"):
        load_stored_change_request(yaml.safe_dump(data, sort_keys=False))


# --- §24cp (#2779): a page criterion names its view's anchor where the change adds the page -----

#: Tally with a UI base, its profile judging two pages (SIP-0112 H.7's ``client_routes``).
_WITH_PAGES = dataclasses.replace(
    _PRODUCT,
    surfaces=(*_PRODUCT.surfaces, ("ui_base", "http://127.0.0.1:18408/")),
    judged_routes=("/", "*"),
)
#: The hash ``origin/main`` (before §24cp) computes for ``_on_a_page("/")`` under this context:
#: a request that names no anchor keeps the document and the hash it had.
_HASH_BEFORE_ANCHORS = "83b4cece33099bb2d7ba1205a44151c8d585e756306a10bfa9458133b91cdf40"


def _on_a_page(route: str, anchor: object = None, cid: str = "R1") -> dict:
    criterion = {
        "id": cid,
        "statement": "The report page shows the total",
        "surface_kind": "client_route",
        "surface": route,
        "observable": "the page's last line reads 'total 7'",
    }
    if anchor is not None:
        criterion["anchor"] = anchor
    return criterion


def test_a_page_the_change_adds_is_accepted_with_its_anchor_stored_and_bound_by_the_ruling():
    """The accepted shape. Bugs caught: the anchor dropped by the parse or the stored document, so
    acceptance never learns it and the added page blocks forever; or left out of the hash, so an
    anchor changed after the ruling (to one the candidate happens to render) loads as ruled."""
    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/totals", "totals-view")]), _context(product=_WITH_PAGES)
    )

    assert verdict.accepted, verdict.refusals
    stored = stored_change_request(verdict.change_request)
    data = yaml.safe_load(stored)
    assert data["criteria"][0]["anchor"] == "totals-view"
    assert load_stored_change_request(stored).criteria[0].anchor == "totals-view"
    data["criteria"][0]["anchor"] = "report-view"
    with pytest.raises(ValueError, match="does not match its hash"):
        load_stored_change_request(yaml.safe_dump(data, sort_keys=False))


def test_a_request_that_names_no_anchor_keeps_the_document_and_hash_it_had():
    """Additive: stored only when set. Bug caught: an empty ``anchor`` written into every
    criterion, so each request stored before §24cp fails its hash on load and every campaign in
    flight refuses its own approved change request."""
    verdict = validate_proposal(_request(criteria=[_on_a_page("/")]), _context(product=_WITH_PAGES))

    assert verdict.accepted, verdict.refusals
    # A request stored before §24ek's main mark existed: the same request, its mark taken off.
    unmarked = dataclasses.replace(
        verdict.change_request,
        prd_delta=tuple(dataclasses.replace(s, main="") for s in verdict.change_request.prd_delta),
    )
    assert content_hash(unmarked) == _HASH_BEFORE_ANCHORS
    [criterion] = yaml.safe_load(stored_change_request(verdict.change_request))["criteria"]
    assert "anchor" not in criterion


@pytest.mark.parametrize(
    ("criteria", "kind", "detail"),
    [
        ([_on_a_page("/totals")], RefusalKind.ANCHOR_REQUIRED, "/totals, a page this change adds"),
        (
            [_on_a_page("/", "list-view")],
            RefusalKind.ANCHOR_ON_JUDGED_ROUTE,
            "names anchor 'list-view' on /, a page acceptance already reads",
        ),
        (
            [_on_a_page("/totals", "totals-view"), _on_a_page("/totals", "sum-view", "R2")],
            RefusalKind.ANCHORS_DISAGREE,
            "criteria on /totals name 2 anchors (R2: 'sum-view'; R1: 'totals-view')",
        ),
    ],
    ids=["an added page with none", "a judged page with one", "one added page, two anchors"],
)
def test_a_page_criterion_whose_anchor_disagrees_with_its_page_is_refused_by_name(
    criteria, kind, detail
):
    """§24cp's rails. Bugs caught: an added page proposed with no anchor, which can only block at
    acceptance (#2779); an anchor on a judged page, which nothing reads, so the proposer believes
    it holds the view to it; two roots named for one view, of which acceptance reads one."""
    verdict = validate_proposal(_request(criteria=criteria), _context(product=_WITH_PAGES))

    assert [r.kind for r in verdict.refusals] == [kind]
    assert detail in verdict.refusals[0].detail


def test_two_criteria_on_one_added_page_naming_one_anchor_are_accepted():
    """The edge beside the disagreement. Bug caught: the second criterion on a page refused as a
    disagreement with the first."""
    criteria = [_on_a_page("/totals", "totals-view"), _on_a_page("/totals", "totals-view", "R2")]

    verdict = validate_proposal(_request(criteria=criteria), _context(product=_WITH_PAGES))

    assert verdict.accepted, verdict.refusals


@pytest.mark.parametrize(
    "anchor",
    ["", "totals view", 'totals"view', "7-up", "totals/view", 7, "t" * 65],
    ids=["empty", "a space", "a quote", "a leading digit", "a slash", "a number", "too long"],
)
def test_an_anchor_that_is_no_data_testid_value_is_refused_as_malformed(anchor):
    """Bug caught: an anchor no element's attribute and no selector can name exactly, so the page
    reading and the criterion's test look for different things, or nothing is found at all."""
    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/totals", anchor)]), _context(product=_WITH_PAGES)
    )

    assert [r.kind for r in verdict.refusals] == [RefusalKind.MALFORMED]
    assert "is no data-testid value" in verdict.refusals[0].detail


def test_an_anchor_off_a_page_or_on_a_sample_application_is_refused_as_malformed():
    """Bugs caught: an anchor on a package criterion stored, where nothing renders a view; one on
    a sample application's request, whose views are anchored by its manifest delta, so two
    sources name one view's root."""
    on_a_package = _request()
    on_a_package["criteria"][0]["anchor"] = "report-view"
    sample = dataclasses.replace(_context(), product=None, baseline_manifest="api: {}\n")
    on_a_sample = _request(criteria=[_on_a_page("/", "list-view")])
    del on_a_sample["footprint"]

    off_a_page = validate_proposal(on_a_package, _context(product=_WITH_PAGES))
    sampled = validate_proposal(on_a_sample, sample)

    assert [r.kind for r in off_a_page.refusals] == [RefusalKind.MALFORMED]
    assert "this criterion asserts at a package, which has none" in off_a_page.refusals[0].detail
    assert [r.kind for r in sampled.refusals] == [RefusalKind.MALFORMED]
    assert "anchor is named only on a repository-backed Project" in sampled.refusals[0].detail


def test_a_page_on_a_product_with_no_ui_base_is_refused_by_its_surface_alone():
    """Bug caught: a page the product can't serve also told to name an anchor, so the proposer
    is sent to fix the anchor of a page no start declaration serves."""
    verdict = validate_proposal(_request(criteria=[_on_a_page("/totals")]), _context())

    assert [r.kind for r in verdict.refusals] == [RefusalKind.UNKNOWN_SURFACE]


@pytest.mark.parametrize(
    "route",
    [
        "/reports/:report_id",
        "/reports/{report_id}",
        "/reports/[report_id]",
        "/reports/[...slug]",
        "/docs/*",
    ],
)
def test_an_added_page_whose_path_needs_a_seed_is_refused_by_name(route):
    """The outside review of #2780 (P2 1): an added page's anchor is read at its path as written,
    and nothing seeds a page the change adds, so a parameter or a wildcard there could only block
    at acceptance. Bug caught: such a page passing the rails with its anchor, and the increment
    built only to block on it at delivery, every time."""
    verdict = validate_proposal(
        _request(criteria=[_on_a_page(route, "report-view")]), _context(product=_WITH_PAGES)
    )

    assert [r.kind for r in verdict.refusals] == [RefusalKind.ADDED_ROUTE_UNSEEDABLE]
    assert f"asserts at {route}, a page this change adds" in verdict.refusals[0].detail
    assert "such as /reports/latest" in verdict.refusals[0].detail


def test_a_parameterized_page_the_profile_judges_is_not_refused_for_its_seed():
    """The edge: a pinned parameterized route is seeded from its approved manifest (§24co item
    6). Bug caught: the seed rule applied to every page, so a criterion on an existing detail page
    is refused."""
    judging_a_detail_page = dataclasses.replace(
        _WITH_PAGES, judged_routes=(*_WITH_PAGES.judged_routes, "/shelves/:shelf_id")
    )

    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/shelves/:shelf_id")]),
        _context(product=judging_a_detail_page),
    )

    assert verdict.accepted, verdict.refusals


#: The approved manifest's routes and the test ids each view carries, as ``product_context`` reads
#: them from a greenfield product's input: the home page's root and its link, the 404 view's root.
_ANCHORED_PAGES = dataclasses.replace(
    _WITH_PAGES,
    route_anchors=(("/", ("home-view", "add-entry-link")), ("*", ("not-found-view",))),
)


@pytest.mark.parametrize(
    ("criteria", "refused"),
    [
        ([_on_a_page("/export", "home-view")], {"/export": "/"}),
        ([_on_a_page("/export", "add-entry-link")], {"/export": "/"}),
        ([_on_a_page("/export", "not-found-view")], {"/export": "*"}),
        (
            [_on_a_page("/export", "export-view"), _on_a_page("/archive", "export-view", "R2")],
            {"/archive": "/export", "/export": "/archive"},
        ),
    ],
    ids=[
        "a pinned page's root",
        "another id a pinned view carries",
        "the fallback view's root",
        "two added pages, one anchor",
    ],
)
def test_an_added_pages_anchor_another_page_carries_is_refused_by_name(criteria, refused):
    """The outside review's final round (P2): an added page's anchor is the only evidence its
    view renders. One another page carries reads held on a page the build never made, where the
    app's fallback renders that other view. Bugs caught: uniqueness checked within a route only,
    so ``/export`` reusing the home view's ``home-view`` holds while ``/export`` was never built;
    only a view's root read, so an id it carries elsewhere is reused; two added pages sharing
    one."""
    verdict = validate_proposal(_request(criteria=criteria), _context(product=_ANCHORED_PAGES))

    kinds = [r.kind for r in verdict.refusals]
    assert kinds == [RefusalKind.ANCHOR_NOT_UNIQUE] * len(refused)
    for route, other in refused.items():
        [refusal] = [r for r in verdict.refusals if f"for {route}," in r.detail]
        assert f"and {other} already carries it" in refusal.detail
        assert "Name an anchor no other page carries" in refusal.detail


def test_an_added_page_with_an_anchor_no_page_carries_is_accepted():
    """The edge beside the refusal. Bug caught: every anchor refused once a manifest is known."""
    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/export", "export-view")]),
        _context(product=_ANCHORED_PAGES),
    )

    assert verdict.accepted, verdict.refusals


# --- §24dq (#2783): the pages earlier increments added, from the inventory the launch pinned ---

#: ``/totals``, which an earlier increment added and acceptance held, with the ids its page carried
#: then, its anchor first, as ``product_context`` reads the launch block's inventory.
_TOTALS = (("/totals", ("totals-view", "totals-row")),)


@pytest.mark.parametrize(
    "product",
    [
        dataclasses.replace(_ANCHORED_PAGES, accepted_pages=_TOTALS),
        dataclasses.replace(_WITH_PAGES, judged_routes=(), accepted_pages=_TOTALS),
    ],
    ids=["beside-an-approved-manifest", "a-product-with-no-manifest"],
)
@pytest.mark.parametrize("anchor", ["totals-view", "totals-row"], ids=["its-root", "another-id"])
def test_an_added_pages_anchor_an_earlier_increments_page_carries_is_refused(product, anchor):
    """The issue's case at the rails: ``/summary`` is never built, and the app's fallback renders
    the totals view there. No manifest names ``/totals``, and it isn't in this request, so before
    the inventory nothing knew its ids. Bugs caught: the inventory unread, so ``/summary`` holds
    on the totals view; only its root read; or a product with no manifest read as having no
    other page at all."""
    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/summary", anchor)]), _context(product=product)
    )

    [refusal] = verdict.refusals
    assert refusal.kind is RefusalKind.ANCHOR_NOT_UNIQUE
    assert f"name anchor {anchor!r} for /summary" in refusal.detail
    assert "and /totals already carries it" in refusal.detail


@pytest.mark.parametrize(
    ("anchor", "refused"),
    [(None, []), ("totals-view", [RefusalKind.ANCHOR_ON_JUDGED_ROUTE])],
    ids=["naming-none", "naming-one"],
)
def test_a_criterion_on_an_earlier_increments_page_is_judged_by_its_accepted_anchor(
    anchor, refused
):
    """A change to a page an earlier increment added. Acceptance reads that page by the anchor it
    was accepted with, as a pinned page by its manifest's. Bugs caught: the page read as added
    again, so a criterion changing it is refused for naming no anchor; or a second anchor
    accepted on it, one acceptance never reads."""
    product = dataclasses.replace(_WITH_PAGES, judged_routes=(), accepted_pages=_TOTALS)

    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/totals", anchor)]), _context(product=product)
    )

    assert [r.kind for r in verdict.refusals] == refused


@pytest.mark.parametrize("anchor", ["totals-link", "totals-row"], ids=["the-manifests", "accepted"])
def test_a_page_the_manifest_and_the_inventory_both_name_keeps_both_their_ids(anchor):
    """A route a later profile pins that an earlier increment added (its pin moved after the
    acceptance). Bug caught: one reading replacing the other, so an id only the manifest's view
    declares (or only the accepted page showed) is free to reuse."""
    product = dataclasses.replace(
        _ANCHORED_PAGES,
        route_anchors=(("/totals", ("totals-view", "totals-link")),),
        accepted_pages=_TOTALS,
    )

    verdict = validate_proposal(
        _request(criteria=[_on_a_page("/summary", anchor)]), _context(product=product)
    )

    assert [r.kind for r in verdict.refusals] == [RefusalKind.ANCHOR_NOT_UNIQUE]


# --- SIP-0112 H.35 (#3155): a path the product's owner reserves is no proposal's to change -------


def _reserving(*reserved: str) -> ProductContext:
    return dataclasses.replace(_PRODUCT, reserved_paths=reserved)


@pytest.mark.parametrize(
    ("reserved", "footprint", "detail"),
    [
        (("tally/report.py",), ["tally/report.py"], "the footprint reaches tally/report.py, "),
        (("tally",), ["tally/report.py"], "the footprint reaches tally/report.py (tally), "),
        (("tally/ledger.py",), ["tally/**"], "the footprint reaches tally/** (tally/ledger.py), "),
        (
            ("**/report.py",),
            ["tally/ledger.py", "tally/report.py"],
            "the footprint reaches tally/report.py (**/report.py), ",
        ),
    ],
    ids=["the file", "its folder", "a glob that holds it", "a reserved glob"],
)
def test_a_request_whose_footprint_reaches_a_reserved_path_is_refused_by_path(
    reserved, footprint, detail
):
    """Entered at ``validate_proposal``. Bug caught: a proposal to change what a save holds
    reaching the increment gate and a build, on a product whose owner reserved the schema."""
    verdict = validate_proposal(
        _request(footprint=footprint), _context(product=_reserving(*reserved))
    )

    assert not verdict.accepted
    [refusal] = [r for r in verdict.refusals if r.kind is RefusalKind.RESERVED_PATH]
    assert refusal.detail.startswith(detail)
    assert "which the product's owner reserves from a cycle's change" in refusal.detail


def test_a_criterion_file_the_framework_would_place_at_a_reserved_path_is_refused():
    """The framework writes too. Bug caught: a criterion's own test placed under a folder the
    owner reserved, so the framework changes what no cycle may."""
    verdict = validate_proposal(_request(), _context(product=_reserving("checks")))

    assert not verdict.accepted
    [refusal] = [r for r in verdict.refusals if r.kind is RefusalKind.RESERVED_PATH]
    assert refusal.detail.startswith(
        "a criterion's own test file would be placed at checks/check_criterion_R1.py (checks)"
    )


@pytest.mark.parametrize(
    "reserved",
    [(), ("tally/ledger.py",), ("docs", "**/secrets.py")],
    ids=["none reserved", "a file beside the change", "a folder and a glob elsewhere"],
)
def test_a_request_beside_the_reserved_paths_is_accepted_as_before(reserved):
    """Bug caught: every proposal on a product refused once it reserves one path, or a product
    reserving none held to a rule it never declared."""
    verdict = validate_proposal(_request(), _context(product=_reserving(*reserved)))

    assert verdict.accepted, verdict.refusals
    assert verdict.change_request.footprint == ("tally/report.py", "checks/check_criterion_R1.py")
