"""The typed change request: a proposal's only output, and its rails (SIP-0109 §7.2, §9.1; #1706).

The strategy role authors a change request; everything here is the framework's, and pure:
- ``parse_change_request`` reads the authored document into the typed shape, and refuses what
  the role may not author (the footprint, the content hash);
- ``apply_manifest_delta`` applies the typed delta to the accepted manifest, operation by
  operation, and refuses an operation that does not fit it;
- ``derive_footprint`` derives the files the change may touch from the stack's own scaffold map:
  every product file whose expansion the delta changes, plus the stack's qa test namespace;
- ``validate_proposal`` runs the rails in order and returns the change request or every
  refusal. An out-of-scope proposal is refused, never trimmed (§9.1), and a delta the SIP-0103
  manifest gates refuse is refused with their findings (§7.2).

On a repository-backed Project (§24bv point 5, §24cj) there is no manifest: the request names its
basis (``campaign_branch``), authors its footprint as path globs, and asserts at the derived
profile's public surfaces; each criterion's own test file is placed under the product's runners
(``criterion_placement``) and stored with it. ``_validate_product_proposal`` runs those rails.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from fnmatch import fnmatch
from typing import Any

import yaml

from squadops.campaigns.criterion_placement import (
    CRITERION_STEM,
    RunnerPlacement,
    Unplaceable,
    page_loader_for,
    place_criterion,
)
from squadops.campaigns.item_coverage import ItemCoverage, sentences_of
from squadops.campaigns.page_loader import page_loader_path
from squadops.campaigns.scenario_shapes import shape_findings
from squadops.cycles.acceptance_check_spec import parse_method_path
from squadops.cycles.manifest_gates import assess_winnability
from squadops.cycles.verification_contract import VerificationContract
from squadops.remote_execution.place_map import (
    VALUE_TYPES,
    AddedElement,
    PlaceMap,
    digits_in_a_readout,
    normalized,
    place_findings,
)
from squadops.remote_execution.scenario import (
    ScenarioRefused,
    ScenarioVocabulary,
    canonical_text,
    read_declaration,
)
from squadops.stacks.scaffold import (
    MANIFEST_ELEMENT_KEYS,
    InterfaceManifest,
    criterion_module_name,
    expand,
    is_qa_test_path_for_stack,
    qa_test_namespace,
    qa_test_namespace_for_stack,
    undefined_manifest_keys,
)
from squadops.stacks.scaffold_contract import emit_contract_dict

# =============================================================================
# The shape (§7.2)
# =============================================================================


class ChangeKind(StrEnum):
    FEATURE = "feature"
    FIX = "fix"
    #: Adds no discriminating tests (§8.2), so it may carry no new criteria.
    REFACTOR = "refactor"


class PrdOp(StrEnum):
    ADD = "add"
    MODIFY = "modify"
    RETIRE = "retire"


class DeltaOp(StrEnum):
    ADD = "add"
    MODIFY = "modify"
    REMOVE = "remove"


class DeltaTarget(StrEnum):
    """What a manifest operation acts on, and how it is keyed in the manifest."""

    ENTITY = "entity"  # by name
    REQUEST_SHAPE = "request_shape"  # by name
    ENDPOINT = "endpoint"  # by "METHOD /path"
    CLIENT_ROUTE = "client_route"  # by path
    ERROR_CODE = "error_code"  # by code


#: #3044: the directory a scenario criterion's declaration is addressed under: its place in the
#: change request's footprint and in a tree staged for a play. No tree the product is contributed
#: from holds a file there (SIP-0109 §24es, #3468).
SCENARIO_CRITERIA_DIR = ".squadops/scenarios"


class SurfaceKind(StrEnum):
    """A criterion's public surface: something a caller or a browser reaches (§7.2). On a
    repository-backed Project, also a command-line entry point or a package's public interface,
    whichever the derived profile names (§24bv point 5)."""

    ENDPOINT = "endpoint"
    CLIENT_ROUTE = "client_route"
    COMMAND = "command"
    PACKAGE = "package"
    #: #3044, on a repository-backed Project only: a frozen scenario its provider's reader runs
    #: (SIP-0117 R5.8). The criterion's ``scenario`` is the declaration, and its surface is the
    #: path its named assertion observes.
    SCENARIO = "scenario"


class IncrementBasis(StrEnum):
    """What an increment's accepted tree is, as its launch's ``campaign_proposal`` block names it
    (§24bv point 5). The one marker every increment seam reads, never whether a manifest is
    present: a repository-backed increment carries none."""

    #: A sample application's: the vault's accepted tree and its interface manifest.
    MANIFEST = "manifest"
    #: A repository-backed Project's: the campaign branch's head (§24bv point 2), which has no
    #: interface manifest. Contract 1 names its pin the same way (``pinned_from``).
    CAMPAIGN_BRANCH = "campaign_branch"

    @property
    def has_manifest(self) -> bool:
        """Whether the change is a typed delta to an interface manifest, whose footprint the
        stack's scaffold map derives. On the campaign branch it is authored instead."""
        return self is IncrementBasis.MANIFEST

    @property
    def evaluated_at_delivery(self) -> bool:
        """Whether the increment's acceptance (§8) is judged at its delivery, on the product's own
        runner in the sandbox, runtime-side (§24cd point 6), rather than by the qa role's
        ``qa.evaluate_increment`` at the end of its plan. A product's toolchain exists only in the
        sandbox, where its declared commands run (SIP-0102 X-3a). The plan and the delivery both
        ask it, so exactly one evaluator judges each increment."""
        return self is IncrementBasis.CAMPAIGN_BRANCH


@dataclass(frozen=True)
class PrdSection:
    id: str
    op: PrdOp
    text: str = ""
    #: §24ek (the 2.10 plan's item 6, #3335): this section is the increment's main player
    #: outcome. ``true`` as authored, or on a goal-set Campaign the backlog item it serves.
    #: Empty for every other section; left out of the document when empty.
    main: str = ""


@dataclass(frozen=True)
class CoverageGap:
    """§24ek: an effect of a requirement the scenario vocabulary can't prove, declared rather
    than checked weakly, and accepted by name in the ruling."""

    id: str
    #: The ``prd_delta`` section whose effect this is.
    requirement: str
    #: What can't be proven.
    effect: str
    #: Why the vocabulary can't prove it.
    why: str


@dataclass(frozen=True)
class ManifestOperation:
    """One typed operation. ``definition`` is the target's whole new definition, in the
    manifest's own form, for ``add`` and ``modify``; ``None`` for ``remove``."""

    op: DeltaOp
    target: DeltaTarget
    key: str
    definition: dict | None = None


@dataclass(frozen=True)
class Criterion:
    id: str
    statement: str
    surface_kind: SurfaceKind
    #: ``"METHOD /path"`` for an endpoint, the path for a client route.
    surface: str
    #: What the criterion's test observes there.
    observable: str
    #: §24bv point 5, on a repository-backed Project only: the product paths it exercises, which
    #: choose the runner its test is placed under. Empty, the footprint's are. Left out of the
    #: document and its hash when empty, so every request stored before keeps its identity.
    paths: tuple[str, ...] = ()
    #: §24cp, on a repository-backed Project's ``client_route`` criterion only: the ``data-testid``
    #: its page's view renders on its root element, as a manifest's route names its first test id
    #: (#659). A route the request adds is judged rendered at acceptance by it (§8.3, §24co item
    #: 11). Authored and hashed; left out of the document and its hash when empty, as ``paths``.
    anchor: str = ""
    #: #3044, on a ``scenario`` criterion only: the scenario's declaration (``squadops.scenario/1``),
    #: as authored. Checked against the supplier's vocabulary when the proposal is validated, and
    #: placed by the framework as its canonical text. Left out of the document and its hash when
    #: empty, as ``anchor``.
    scenario: Mapping[str, Any] | None = None
    #: §24ek, SIP-0117 R5.42 (the 2.10 plan's item 7, #3336): how many clients its effect needs.
    #: No vocabulary plays a second client yet, so one above 1 is refused at the seam: such an
    #: effect is a declared gap. Left out of the document and its hash at 1.
    players: int = 1


@dataclass(frozen=True)
class PlacedCriterionFile:
    """A criterion's own test file on a repository-backed Project (§24bv point 5): placed by the
    framework under the runner that covers it, never authored."""

    criterion_id: str
    path: str
    #: #2799, on a page criterion under a vitest runner only: the framework's page loader beside
    #: ``path``, which its test loads the view through (``campaigns.page_loader``). Placed with the
    #: file and hashed with it; left out of the document and its hash when empty, as ``anchor``.
    page_loader: str = ""


@dataclass(frozen=True)
class Retirement:
    criterion_id: str
    reason: str


@dataclass(frozen=True)
class ChangeRequest:
    """§7.2's typed change request. ``footprint`` and ``content_hash`` are the framework's:
    derived from the delta and computed over the content, never authored."""

    proposal_id: str
    version: int
    baseline_tree: str
    kind: ChangeKind
    prd_delta: tuple[PrdSection, ...]
    manifest_delta: tuple[ManifestOperation, ...]
    criteria: tuple[Criterion, ...]
    must_not_break: tuple[str, ...]
    retires: tuple[Retirement, ...] = ()
    replaces_verifiers: tuple[Retirement, ...] = ()
    #: SIP-0113 §10t ruling 4: the goals the proposal means to move, by the ids it was shown. Read
    #: after the build by the ledger; left out of the document and its hash when empty, so every
    #: request stored before §4.5 keeps its identity. Only the proposer and the supervisor see it.
    moves_goals: tuple[str, ...] = ()
    #: §24bv point 5: the accepted tree it changes. Stored only for a campaign branch.
    basis: IncrementBasis = IncrementBasis.MANIFEST
    #: Derived from the manifest delta on a sample application. On a campaign branch, authored as
    #: path globs, with the framework's placed criterion files appended.
    footprint: tuple[str, ...] = ()
    #: §24bv point 5: each criterion's test file on a campaign branch, placed by the framework.
    #: Empty on a sample application, whose stack places it (``scaffold.criterion_test_path``).
    criterion_files: tuple[PlacedCriterionFile, ...] = ()
    #: SIP-0115 §5.3 (SIP-0109 §24cy), on a goal-set Campaign only: the backlog item the increment
    #: serves, authored. Left out of the document and its hash when empty, as ``moves_goals``.
    backlog_item: str = ""
    #: SIP-0115 §5.5a: the goal-set revision the proposal was created under. Derived (written by
    #: the rails from the input the proposal read, never authored), and hashed, so a ruling binds
    #: to it: the increment is judged against the item as that revision states it.
    goals_revision: int | None = None
    #: SIP-0117 R5.39 (#3332), on a campaign branch only: the instances and values the footprint
    #: adds to the place, authored, so a scenario may read them although the place's map doesn't
    #: hold them yet. Left out of the document and its hash when empty, as ``moves_goals``.
    adds: tuple[AddedElement, ...] = ()
    #: §24ek (#3335): the effects the vocabulary can't prove, declared, each accepted by name in
    #: the ruling. Left out of the document and its hash when empty, as ``moves_goals``.
    gaps: tuple[CoverageGap, ...] = ()
    content_hash: str = ""


class RefusalKind(StrEnum):
    MALFORMED = "malformed"
    AUTHORED_DERIVED_FIELD = "authored_derived_field"
    DELTA_DOES_NOT_FIT = "delta_does_not_fit"
    MANIFEST_GATES = "manifest_gates"
    OUT_OF_SCOPE = "out_of_scope"
    UNKNOWN_SURFACE = "unknown_surface"
    UNKNOWN_PRIOR_CRITERION = "unknown_prior_criterion"
    KEEP_AND_RETIRE = "keep_and_retire"
    NO_CRITERIA = "no_criteria"
    REUSED_CRITERION = "reused_criterion"
    NOTHING_TO_BUILD = "nothing_to_build"
    UNDEFINED_KEY = "undefined_key"
    SURFACE_OUTSIDE_FOOTPRINT = "surface_outside_footprint"
    UNKNOWN_GOAL = "unknown_goal"
    GOAL_TEXT_COPIED = "goal_text_copied"
    #: §24bv point 5: a repository-backed Project has no interface manifest to apply a delta to.
    MANIFEST_DELTA_ON_PRODUCT = "manifest_delta_on_product"
    #: §24bv point 5: no runner of the product's can host the criterion's own test file.
    UNPLACEABLE_CRITERION = "unplaceable_criterion"
    #: SIP-0112 H.35 (#3155): the footprint names a path the product's owner reserves.
    RESERVED_PATH = "reserved_path"
    #: §24cj: one id named by two criteria of one request.
    DUPLICATE_CRITERION = "duplicate_criterion"
    #: §24cj: two criteria whose own test files would be one file (``T-1`` and ``T_1``).
    CRITERION_FILE_COLLISION = "criterion_file_collision"
    #: §24cp: a page criterion on a route the product's profile doesn't judge, so the change adds
    #: it, names no anchor its view renders: nothing at acceptance could show the page rendered.
    ANCHOR_REQUIRED = "anchor_required"
    #: §24cp: an anchor on a route the profile already judges, by its approved manifest's anchor.
    ANCHOR_ON_JUDGED_ROUTE = "anchor_on_judged_route"
    #: §24cp: two criteria on one added route naming different anchors: a view has one root.
    ANCHORS_DISAGREE = "anchors_disagree"
    #: §24cp (the outside review's P2 1): an added route with a parameter or a wildcard, whose
    #: page only a seed brings into being, and a route the request adds has none.
    ADDED_ROUTE_UNSEEDABLE = "added_route_unseedable"
    #: §24cp (the outside review's final round, P2): an added page's anchor that another page
    #: already carries, a pinned route's in the approved manifest or another added page's. A page
    #: the build never made could show it: the app's fallback renders that other view there.
    ANCHOR_NOT_UNIQUE = "anchor_not_unique"
    #: SIP-0115 §5.3 (SIP-0109 §24cy): a goal-set Campaign's proposal names no backlog item, or
    #: any but the next eligible one (the first pending in the order; an abandoned one is skipped).
    #: Also a ``backlog_item`` on a Campaign that names no goal set. One item per increment.
    NOT_THE_NEXT_ITEM = "not_the_next_backlog_item"
    #: #3044: a scenario criterion on a cycle whose squad keeps no scenario reader's vocabulary.
    SCENARIO_UNVERIFIABLE = "scenario_unverifiable"
    #: #3044: a scenario its reader can't run: outside its vocabulary, named for another
    #: criterion, or on a surface its named assertion doesn't observe.
    SCENARIO_OUTSIDE_VOCABULARY = "scenario_outside_vocabulary"
    #: SIP-0117 R5.39 (#3332): a scenario reads or acts on a path, or reads a value, that no state
    #: of the place's map holds and the proposal doesn't add.
    PATH_UNMAPPED = "path_unmapped"
    #: SIP-0117 R5.39: a scenario compares a value with one of another type than the map's.
    VALUE_MISTYPED = "value_mistyped"
    #: SIP-0117 R5.39: a scenario acts on an instance that no state of the place lets a player
    #: act on (it exists, and isn't shown or isn't active).
    NOT_ACTIONABLE = "not_actionable"
    #: SIP-0117 R5.39: the proposal says it adds an instance or a value the place already holds.
    ADDS_WHAT_IS_THERE = "adds_what_is_there"
    #: §24ej (the 2.10 plan's item 10, #3338): a feature that changes no requirement.
    EMPTY_PRD_DELTA = "empty_prd_delta"
    #: §24ej: a not_equals on an element the change adds, which its absence meets on the baseline.
    NOT_EQUALS_ON_ADDED = "not_equals_on_added"
    #: §24ej: a setup action that needs an element the change adds, so the baseline's setup fails.
    SETUP_NEEDS_ADDED = "setup_needs_added"
    #: §24ej: a precondition on an element the change adds, which the baseline can't hold.
    PRECONDITION_ON_ADDED = "precondition_on_added"
    #: §24ej: a named reading that repeats its own wait after a held key, so time held never counts.
    READING_REPEATS_WAIT = "reading_repeats_wait"
    #: SIP-0117 R5.41: ``unchanged`` on an element the change adds, absent at both reads.
    UNCHANGED_ON_ADDED = "unchanged_on_added"
    #: §24ek (#3335): a feature marks no main outcome, or more than one.
    MAIN_OUTCOME_UNMARKED = "main_outcome_unmarked"
    #: §24ek: on a goal-set Campaign, the main outcome names another item than the request's.
    MAIN_OUTCOME_NOT_THE_ITEM = "main_outcome_not_the_item"
    #: §24ek: a gap that names no section of the request, or an id given twice.
    GAP_UNKNOWN_REQUIREMENT = "gap_unknown_requirement"
    #: §24ek: a gap on the main outcome: an increment whose main outcome can't be verified isn't
    #: proposed as useful.
    GAP_ON_MAIN_OUTCOME = "gap_on_main_outcome"
    #: SIP-0117 R5.42 (#3336): a criterion whose effect needs more than one client, which no
    #: vocabulary can play yet.
    MULTI_CLIENT_CRITERION = "multi_client_criterion"
    #: SIP-0116 §17af (#3482): a sentence of the request's backlog item that no criterion and no
    #: gap quotes, on a proposal shown a skill that declares the rule.
    ITEM_SENTENCE_UNREAD = "item_sentence_unread"


@dataclass(frozen=True)
class ProposalRefusal:
    kind: RefusalKind
    detail: str


@dataclass(frozen=True)
class ProposalVerdict:
    """The rails' answer: the change request, or every refusal (never only the first)."""

    change_request: ChangeRequest | None
    refusals: tuple[ProposalRefusal, ...] = ()
    candidate_manifest: str = ""

    @property
    def accepted(self) -> bool:
        return self.change_request is not None and not self.refusals


class ChangeRequestError(ValueError):
    """An authored document that does not have the change request's shape."""


# =============================================================================
# Parsing the authored document
# =============================================================================

#: Fields the framework derives; a document that authors them is refused, not corrected. On a
#: campaign branch the footprint is authored instead (§24bv point 5), and every other one stays.
_DERIVED_FIELDS = (
    "footprint",
    "content_hash",
    "proposal_id",
    "version",
    "baseline_tree",
    "basis",
    "criterion_files",
    "goals_revision",
)


def _derived_fields(basis: IncrementBasis) -> tuple[str, ...]:
    """The fields a document on ``basis`` may not author."""
    if basis.has_manifest:
        return _DERIVED_FIELDS
    return tuple(f for f in _DERIVED_FIELDS if f != "footprint")


def parse_change_request(
    authored: dict,
    *,
    proposal_id: str,
    version: int,
    baseline_tree: str,
    basis: IncrementBasis = IncrementBasis.MANIFEST,
) -> ChangeRequest:
    """The typed change request an authored document describes. On a campaign branch (§24bv
    point 5) the document authors its ``footprint``, and a criterion may name its ``paths``.

    Raises:
        ChangeRequestError: If a required field is missing, a value is outside its vocabulary,
            or the document authors a field the framework derives.
    """
    if not isinstance(authored, dict):
        raise ChangeRequestError("a change request is a mapping")
    authored_derived = [f for f in _derived_fields(basis) if f in authored]
    if authored_derived:
        raise ChangeRequestError(
            f"the framework derives {', '.join(authored_derived)}; the proposal may not author it"
        )
    try:
        request = ChangeRequest(
            proposal_id=proposal_id,
            version=version,
            baseline_tree=baseline_tree,
            kind=ChangeKind(authored["kind"]),
            prd_delta=tuple(
                PrdSection(
                    id=_text(s, "id"),
                    op=PrdOp(s["op"]),
                    text=str(s.get("text", "")),
                    main=_main_mark(s),
                )
                for s in authored.get("prd_delta") or ()
            ),
            manifest_delta=tuple(
                ManifestOperation(
                    op=DeltaOp(o["op"]),
                    target=DeltaTarget(o["target"]),
                    key=_text(o, "key"),
                    definition=o.get("definition"),
                )
                for o in authored.get("manifest_delta") or ()
            ),
            criteria=tuple(_criterion(c, basis) for c in authored.get("criteria") or ()),
            must_not_break=tuple(str(i) for i in authored.get("must_not_break") or ()),
            retires=_retirements(authored.get("retires")),
            replaces_verifiers=_retirements(authored.get("replaces_verifiers")),
            moves_goals=_goal_ids(authored.get("moves_goals")),
            backlog_item=_backlog_item(authored.get("backlog_item")),
            adds=_adds(authored.get("adds"), basis),
            gaps=_gaps(authored.get("gaps")),
            basis=basis,
            footprint=() if basis.has_manifest else _paths(authored.get("footprint"), "footprint"),
        )
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, ChangeRequestError):
            raise
        raise ChangeRequestError(f"not a change request: {e!r}") from e
    for op in request.manifest_delta:
        if (op.op is DeltaOp.REMOVE) != (op.definition is None):
            raise ChangeRequestError(
                f"{op.op} {op.target} {op.key!r}: add and modify carry the whole new definition; "
                "remove carries none"
            )
    return request


def _criterion(raw: Any, basis: IncrementBasis) -> Criterion:
    if basis.has_manifest and "paths" in raw:
        raise ChangeRequestError(
            f"criterion {raw.get('id')!r}: paths are named only on a repository-backed Project; "
            "on this application the stack places a criterion's test"
        )
    surface_kind = SurfaceKind(raw["surface_kind"])
    return Criterion(
        id=_text(raw, "id"),
        statement=_text(raw, "statement"),
        surface_kind=surface_kind,
        surface=_text(raw, "surface"),
        observable=_text(raw, "observable"),
        paths=_paths(raw.get("paths"), f"criterion {raw.get('id')!r} paths"),
        anchor=_anchor(raw, surface_kind, basis),
        scenario=_scenario(raw, surface_kind, basis),
        players=_players(raw),
    )


def _scenario(raw: Any, surface_kind: SurfaceKind, basis: IncrementBasis) -> dict | None:
    """A ``scenario`` criterion's declaration (#3044), or ``None`` for every other criterion.
    Its content is checked against the supplier's vocabulary when the proposal is validated."""
    where = f"criterion {raw.get('id')!r}"
    if surface_kind is not SurfaceKind.SCENARIO:
        if "scenario" in raw:
            raise ChangeRequestError(
                f"{where}: a scenario is declared only by a criterion whose surface_kind is "
                f"scenario, and this one asserts at a {surface_kind}. Leave scenario out"
            )
        return None
    if basis.has_manifest:
        raise ChangeRequestError(
            f"{where}: a scenario criterion is run by a provider on a repository-backed "
            "Project's tree; this application's criteria are tests its stack places"
        )
    value = raw.get("scenario")
    if not isinstance(value, dict) or not value:
        raise ChangeRequestError(
            f"{where}: a scenario criterion declares its scenario: an object with schema, "
            "scenario_id, reader, setup, steps, assertions and named_assertion"
        )
    return value


#: §24cp: an anchor is a ``data-testid`` value, written as a manifest's test ids are
#: (``shelf-list``): a letter, then letters, digits, ``-`` or ``_``. Nothing that needs quoting in
#: an attribute or a selector, so the page's reading and the test's query name one element.
_ANCHOR = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")


def _anchor(raw: Any, surface_kind: SurfaceKind, basis: IncrementBasis) -> str:
    """A criterion's ``anchor`` (§24cp), or ``""`` when it names none. Named only on a
    repository-backed Project's page criterion: a sample application's views are anchored by its
    manifest delta's routes (``testids``), and an endpoint, a command or a package has no view."""
    if "anchor" not in raw:
        return ""
    where = f"criterion {raw.get('id')!r}"
    if basis.has_manifest:
        raise ChangeRequestError(
            f"{where}: anchor is named only on a repository-backed Project; on this application "
            "a view's anchors are its route's testids in the manifest delta"
        )
    if surface_kind is not SurfaceKind.CLIENT_ROUTE:
        raise ChangeRequestError(
            f"{where}: anchor names the view a page renders, and this criterion asserts at a "
            f"{surface_kind}, which has none. Leave anchor out"
        )
    value = raw["anchor"]
    if not isinstance(value, str) or not _ANCHOR.fullmatch(value):
        raise ChangeRequestError(
            f"{where}: anchor {value!r} is no data-testid value: write a letter, then letters, "
            "digits, - or _ (at most 64), such as 'totals-view'"
        )
    return value


def _main_mark(section: Any) -> str:
    """§24ek: a section's ``main`` mark, as authored: ``true``, or the backlog item it serves."""
    value = section.get("main")
    if value is None or value is False:
        return ""
    if value is True:
        return "true"
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise ChangeRequestError(
        f"prd_delta {section.get('id')!r}: main is true, or the backlog item the section serves"
    )


def _players(raw: Any) -> int:
    value = raw.get("players", 1)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ChangeRequestError(
            f"criterion {raw.get('id')!r}: players is how many clients its effect needs, 1 or more"
        )
    return value


def _gaps(raw: Any) -> tuple[CoverageGap, ...]:
    """§24ek: the declared coverage gaps, as authored: each ``{id, requirement, effect, why}``."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ChangeRequestError("gaps is a list of {id, requirement, effect, why}")
    gaps = []
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) != {"id", "requirement", "effect", "why"}:
            raise ChangeRequestError(
                f"gaps: {entry!r} is an object of id, requirement, effect, why"
            )
        gaps.append(
            CoverageGap(
                _text(entry, "id"),
                _text(entry, "requirement"),
                _text(entry, "effect"),
                _text(entry, "why"),
            )
        )
    return tuple(gaps)


def _adds(raw: Any, basis: IncrementBasis) -> tuple[AddedElement, ...]:
    """SIP-0117 R5.39 (#3332): what the footprint adds to the place, as authored. Each is an
    instance, ``{path}``, or a value, ``{kind, path, name, type}``, named as the observation that
    reads it names it, with the type it holds."""
    if raw is None:
        return ()
    if basis.has_manifest:
        raise ChangeRequestError(
            "adds names what a change adds to a place, on a repository-backed Project; this "
            "application's change is its manifest delta"
        )
    if not isinstance(raw, list):
        raise ChangeRequestError("adds is a list of the instances and values the footprint adds")
    added: list[AddedElement] = []
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ChangeRequestError(
                f"adds: {entry!r} is an object naming its path: {{path}} for an instance, "
                "{kind, path, name, type} for a value"
            )
        unknown = sorted(set(entry) - {"path", "kind", "name", "type", "context"})
        if unknown:
            raise ChangeRequestError(f"adds: {entry!r} has unknown keys {unknown}")
        path = normalized(entry["path"].strip())
        context = entry.get("context", "")
        if not path or not isinstance(context, str):
            raise ChangeRequestError(
                f"adds: {entry!r}: its path is non-empty text, and its context, when named, text"
            )
        if "kind" not in entry:
            if "name" in entry or "type" in entry:
                raise ChangeRequestError(
                    f"adds: {entry!r} names a value's name or type, and no kind: a value is "
                    "named by the observation that reads it (kind, path, name) and its type"
                )
            added.append(AddedElement(path, context=context))
            continue
        kind, value_type, name = entry.get("kind"), entry.get("type"), entry.get("name", "")
        if (
            not isinstance(kind, str)
            or not kind
            or not isinstance(name, str)
            or value_type not in VALUE_TYPES
        ):
            raise ChangeRequestError(
                f"adds: {entry!r}: a value names its observation kind, its name as text, and its "
                f"type, one of {', '.join(sorted(VALUE_TYPES))}"
            )
        added.append(AddedElement(path, kind, name, value_type, context))
    return tuple(dict.fromkeys(added))


def _paths(raw: Any, field_name: str) -> tuple[str, ...]:
    """Repository-relative path globs, as a footprint or a criterion's paths are authored: each
    inside the product, never absolute and never climbing out of it."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(p, str) and p.strip() for p in raw):
        raise ChangeRequestError(f"{field_name} is a list of repository-relative path globs")
    for p in raw:
        if p.strip().startswith("/") or ".." in p.strip().split("/"):
            raise ChangeRequestError(f"{field_name}: {p!r} leaves the product's repository")
    return tuple(dict.fromkeys(p.strip() for p in raw))


def stored_change_request(request: ChangeRequest) -> str:
    """The document the proposal run stores (``change_request.yaml``), which
    ``load_stored_change_request`` reads back: every field, the derived ones included, as plain
    YAML data. ``moves_goals`` only when it names a goal (§10t ruling 4); ``basis``,
    ``criterion_files`` and a criterion's ``paths`` only on a campaign branch (§24bv point 5)."""
    return _dumped(_authored_fields(dataclasses.asdict(request)))


def role_view(document: str) -> str:
    """A stored change request as every role but its proposer is shown it: without the goals it
    means to move (SIP-0113 §10t ruling 4), so no framing or build role is told which held-out
    goal its work is aimed at. A document that names none is returned as it is. For showing only:
    its hash is the whole request's, so it is never loaded back."""
    data = yaml.safe_load(document)
    if not isinstance(data, dict) or "moves_goals" not in data:
        return document
    return _dumped({k: v for k, v in data.items() if k != "moves_goals"})


def authored_view(document: str) -> str:
    """A stored change request as its proposer is shown it to revise (§9.2, #3493): as authored.
    The stored document carries what the rails added: the fields the framework derives, and on a
    campaign branch each placed criterion file at the end of the footprint. A revision that kept
    either was refused (``authored_derived_field``, ``out_of_scope``) for the text it was told was
    its own. For showing only: its hash is the whole request's, so it is never loaded back."""
    data = yaml.safe_load(document)
    if not isinstance(data, dict):
        return document
    basis = IncrementBasis(data.get("basis") or IncrementBasis.MANIFEST)
    placed = {f["path"] for f in data.get("criterion_files") or ()}
    shown = {k: v for k, v in data.items() if k not in _derived_fields(basis)}
    if "footprint" in shown:
        shown["footprint"] = [p for p in shown["footprint"] if p not in placed]
    return _dumped(shown)


def _authored_fields(payload: dict) -> dict:
    """``payload`` without what a request before them never carried, when it is empty: absent, as
    in every request before §4.5 (``moves_goals``), §24bv point 5 (``basis``,
    ``criterion_files``, a criterion's ``paths``) and §24cy (``backlog_item``,
    ``goals_revision``). So every stored request keeps its document and its hash."""
    out = {
        k: v
        for k, v in payload.items()
        if not (k in ("moves_goals", "criterion_files", "backlog_item", "adds", "gaps") and not v)
        and not (k == "goals_revision" and v is None)
        and not (k == "basis" and v == IncrementBasis.MANIFEST)
    }
    if "criteria" in out:
        out["criteria"] = [
            {
                k: v
                for k, v in c.items()
                if (k not in ("paths", "anchor", "scenario") or v)
                and not (k == "players" and v == 1)
            }
            for c in out["criteria"]
        ]
    if "prd_delta" in out:
        # §24ek: a section's main mark only where it has one.
        out["prd_delta"] = [
            {k: v for k, v in sec.items() if k != "main" or v} for sec in out["prd_delta"]
        ]
    if "adds" in out:
        # SIP-0117 R5.39: as authored, a value's type under ``type``, an instance's path alone.
        out["adds"] = [
            {
                **(
                    {"path": a["path"]}
                    if not a["kind"]
                    else {
                        "kind": a["kind"], "path": a["path"], "name": a["name"],
                        "type": a["value_type"],
                    }
                ),
                **({"context": a["context"]} if a["context"] else {}),
            }
            for a in out["adds"]
        ]  # fmt: skip
    if "criterion_files" in out:
        # #2799: a placed file's page loader only where it has one.
        out["criterion_files"] = [
            {k: v for k, v in f.items() if k != "page_loader" or v} for f in out["criterion_files"]
        ]
    return out


def _dumped(data: dict) -> str:
    return yaml.safe_dump(_plain(data), sort_keys=False, allow_unicode=True)


def _plain(value: Any) -> Any:
    """Enums to their values, tuples to lists: the document's YAML carries plain data."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if hasattr(value, "value") and isinstance(value.value, str):
        return value.value
    return value


@dataclass(frozen=True)
class StoredProposal:
    """What a stored change request's proposer authored, and what its parse was given: the
    document's fields without the ones the framework derives, and the proposal's identity."""

    authored: dict
    proposal_id: str
    version: int
    baseline_tree: str
    basis: IncrementBasis
    criterion_files: tuple[PlacedCriterionFile, ...]


def stored_proposal(document: str) -> StoredProposal:
    """The authored side of a stored change request (``change_request.yaml``). The one inverse of
    :func:`stored_change_request`, which :func:`load_stored_change_request` and a recorded script
    (#2892) both read: the stored footprint on a campaign branch is the authored globs with the
    placed criterion files appended, and every other derived field is the framework's.

    Raises:
        ChangeRequestError: the document is not a stored change request.
    """
    data = yaml.safe_load(document)
    if not isinstance(data, dict):
        raise ChangeRequestError("a stored change request is a mapping")
    try:
        basis = IncrementBasis(str(data.get("basis") or IncrementBasis.MANIFEST))
    except ValueError as e:
        raise ChangeRequestError(f"the stored change request's basis is unknown: {e}") from e
    try:
        placed = tuple(
            PlacedCriterionFile(
                str(f["criterion_id"]), str(f["path"]), str(f.get("page_loader") or "")
            )
            for f in data.get("criterion_files") or ()
        )
        authored = {k: v for k, v in data.items() if k not in _derived_fields(basis)}
        if not basis.has_manifest:
            # The stored footprint is the authored globs with the placed files appended.
            stored = {f.path for f in placed}
            authored["footprint"] = [p for p in data.get("footprint") or () if p not in stored]
        return StoredProposal(
            authored=authored,
            proposal_id=str(data["proposal_id"]),
            version=int(data["version"]),
            baseline_tree=str(data["baseline_tree"]),
            basis=basis,
            criterion_files=placed,
        )
    except (KeyError, TypeError) as e:
        raise ChangeRequestError(f"the stored change request has no {e}") from e


def load_stored_change_request(document: str) -> ChangeRequest:
    """A change request as the proposal run stored it (``change_request.yaml``): the authored
    content, parsed by the one parse, with the framework's derived fields restored. The stored
    hash must be the content's, so a document altered after it was ruled on is refused."""
    proposal = stored_proposal(document)
    data = yaml.safe_load(document)
    basis, placed = proposal.basis, proposal.criterion_files
    try:
        request = parse_change_request(
            proposal.authored,
            proposal_id=proposal.proposal_id,
            version=proposal.version,
            baseline_tree=proposal.baseline_tree,
            basis=basis,
        )
    except (KeyError, TypeError) as e:
        raise ChangeRequestError(f"the stored change request has no {e}") from e
    stored_hash = str(data.get("content_hash") or "")
    revision = data.get("goals_revision")
    restored = dataclasses.replace(
        request,
        footprint=() if basis.has_manifest else _paths(data.get("footprint"), "footprint"),
        criterion_files=placed,
        goals_revision=int(revision) if revision is not None else None,
    )
    # §24cj: the placement is checked whole before the hash, so a stored placement that disagrees
    # with its own criteria is refused by name, whatever hash it carries.
    inconsistent = placement_inconsistency(restored)
    if inconsistent:
        raise ChangeRequestError(
            f"the stored change request's placement is refused: {inconsistent}"
        )
    if content_hash(restored) != stored_hash:
        raise ChangeRequestError("the stored change request's content does not match its hash")
    return dataclasses.replace(
        restored, footprint=tuple(data.get("footprint") or ()), content_hash=stored_hash
    )


def placed_page_loaders(request: ChangeRequest) -> tuple[str, ...]:
    """#2799: the page loaders the request's placement put beside its page criteria's files, once
    each, in order: the framework's files, written into every tree a criterion's test runs on."""
    return tuple(dict.fromkeys(f.page_loader for f in request.criterion_files if f.page_loader))


#: The review aid a proposal emits beside its change request when it names scenarios (#3044).
SCENARIO_REVIEW_FILENAME = "scenario_review.md"
#: §24ek (#3335): the review aid that shows the ruler the main outcome first, then the gaps.
INCREMENT_REVIEW_FILENAME = "increment_review.md"


def _cell(text: str) -> str:
    """Authored text as one Markdown table cell: a ``|`` would end the cell, and a line break
    the row (the Spark lane's review)."""
    return text.replace("|", "\\|").replace("\n", " ")


def increment_review(
    request: ChangeRequest,
    item: Mapping[str, Any] | None = None,
    product_paths: Sequence[str] | None = None,
) -> str:
    """§24ek: what the ruler reads first: the increment's main outcome, beside the backlog item
    it names when the Campaign has a goal set (``item``, its id, title and description), then
    each declared coverage gap, which the approval accepts by its id. #3181: then the
    footprint, read against the paths the product holds (``product_paths``, every path at the
    head the proposal was shown), when they're given. Empty for a request with none of the
    three. Derived, never stored in the request."""
    main = next((s for s in request.prd_delta if s.main), None)
    footprint = footprint_against(request.footprint, product_paths)
    if main is None and not request.gaps and not footprint:
        return ""
    if main is None and not request.gaps:
        return "\n".join(footprint) + "\n"
    lines = ["## Main outcome", ""]
    if main is None:
        lines.append("- none marked")
    else:
        lines.append(f"- **{main.id}:** {main.text}")
        if item is not None:
            lines.append(
                f"- **Serves backlog item {item.get('id')}:** {item.get('title')}"
                + (f" — {item['description']}" if item.get("description") else "")
            )
            lines.append(
                "- **For the ruler:** whether this section is what the item asks for is the "
                "ruling's judgement; the seam checks only that it names the item"
            )
    lines += ["", "## Coverage gaps", ""]
    if not request.gaps:
        lines.append("- none declared")
    else:
        lines += [
            "Each is accepted by its id in the approval (`--accept-gap`), or the proposal is "
            "returned.",
            "",
            "| gap | requirement | can't be proven | why |",
            "|---|---|---|---|",
            *(
                f"| `{_cell(g.id)}` | {_cell(g.requirement)} | {_cell(g.effect)} | {_cell(g.why)} |"
                for g in request.gaps
            ),
        ]
    if footprint:
        lines += ["", *footprint]
    return "\n".join(lines) + "\n"


def _nearest_held(path: str, product_paths: Sequence[str]) -> str:
    """#3382: the product's files with a new path's file name, at most three: the one it most
    likely meant, as #3178's footprints named a module one directory off the one the product
    held. ``""`` when none shares it. Close paths by spelling aren't named: a genuinely new file
    beside its neighbours (a criterion's own test) would point the ruler at the wrong one."""
    name = path.rsplit("/", 1)[-1]
    near = sorted(p for p in product_paths if p.rsplit("/", 1)[-1] == name)[:3]
    return f"; nearest held: {', '.join(f'`{_cell(p)}`' for p in near)}" if near else ""


def footprint_against(footprint: Sequence[str], product_paths: Sequence[str] | None) -> list[str]:
    """#3181: each footprint entry as the product holds it, for the ruler: a literal path is
    held or new, and a glob reads with the count of files it matches. ``[]`` with no footprint,
    or no paths to read it against. A new file is no refusal: it's an ordinary change, and so is
    one sharing its name with a file elsewhere. The ruler reads whether a new path is the one
    meant, as #3178's two approved footprints named a HUD that lived one directory deeper."""
    if not footprint or product_paths is None:
        return []
    held = set(product_paths)
    rows = []
    for entry in footprint:
        if "*" in entry or "?" in entry:
            count = sum(1 for p in held if _path_match(p, entry))
            where = (
                f"a pattern matching {count} file{'s' * (count != 1)}"
                if count
                else ("a pattern matching **no file** the product holds")
            )
        else:
            where = (
                "held"
                if entry in held
                else "**new**: the product holds no file at this path"
                + _nearest_held(entry, product_paths)
            )
        rows.append(f"| `{_cell(entry)}` | {where} |")
    return [
        "## Footprint against the product",
        "",
        "A new path is an ordinary change. Read whether it's the one meant, beside the files the "
        "product holds.",
        "",
        "| path | in the product |",
        "|---|---|",
        *rows,
    ]


def scenario_review(request: ChangeRequest, product: ProductContext | None) -> str:
    """What each scenario criterion observes, beside what it claims, for whoever rules on the
    increment (#3044): an observation must read the player-facing effect the criterion names,
    and a check that reads a value the change itself sets can pass while the player still can't
    open the door. Empty for a request with no scenario. Derived from the request, never stored
    in it, so the ruled document and its hash are unchanged.

    #3480 part 3 (SIP-0117 R5.61): on a mapped place (``product``, the rails' reading of the
    proposal's product input; ``None`` on a sample application), a check that ``contains`` a
    number's digits on a readout the map read with more than one number is named under its
    scenario, with the text the map read. It stays the ruling's to return or pass."""
    blocks = []
    for c in request.criteria:
        if c.surface_kind is not SurfaceKind.SCENARIO or c.scenario is None:
            continue
        scenario = c.scenario
        lines = [
            f"## {c.id}: {c.statement}",
            "",
            f"- **Claims:** {c.observable}",
            f"- **Reader:** `{scenario['reader']}`",
            f"- **Setup:** {_review_actions(scenario['setup'])}",
            f"- **Steps:** {_review_actions(scenario['steps'])}",
            "",
            "| assertion | observes | in | expects |",
            "|---|---|---|---|",
        ]
        for a in scenario["assertions"]:
            marker = " (named)" if a["id"] == scenario["named_assertion"] else " (precondition)"
            lines.append(
                f"| `{a['id']}`{marker} | {_review_observation(a['observe'])} | "
                f"{a['observe']['context']} | {_review_expectation(a['expect'])} |"
            )
        lines += _readout_lines(scenario, product)
        blocks.append("\n".join(lines))
    if not blocks:
        return ""
    return (
        "# What each scenario observes\n\n"
        "The named assertion must fail on the accepted baseline and pass on the candidate; each "
        "precondition must pass on both. Check that each observation reads the effect its "
        "criterion claims, not a value the change itself sets.\n\n" + "\n\n".join(blocks) + "\n"
    )


def _readout_lines(scenario: Mapping[str, Any], product: ProductContext | None) -> list[str]:
    """#3480 part 3: each of the scenario's checks the supervisor's bar on ``contains`` is read
    against, on a place whose map carries its labels' text; nothing where there is no map."""
    if product is None or product.place_map is None or product.scenario_vocabulary is None:
        return []
    found = digits_in_a_readout(
        read_declaration(scenario, product.scenario_vocabulary), product.place_map
    )
    if not found:
        return []
    return [
        "",
        "**A number's digits in a readout that holds more than one.** `contains` also passes on "
        "a longer number and on the other one, and no operator anchors an end of a text: "
        "`equals` on the whole text is the exact check. The bar: returned, unless the proposal "
        "says what else pins the number.",
        "",
        *(
            f"- `{f.assertion_id}` checks for `{f.digits}` in a text the map read as "
            f"`{_cell(f.text)}` at `{f.state_id}`, which holds {f.numbers} numbers."
            for f in found
        ),
    ]


def _review_observation(observe: Mapping[str, Any]) -> str:
    arguments = ", ".join(f"{k}=`{v}`" for k, v in observe.items() if k not in ("kind", "context"))
    return f"{observe['kind']} ({arguments})"


def _review_expectation(expect: Mapping[str, Any]) -> str:
    if "from" in expect:
        # SIP-0117 R5.41: a comparison with an earlier reading, its band and its numbering.
        text = f"{expect['op']} from reading `{expect['from']}`"
        if "band" in expect:
            lo, hi = expect["band"]
            text += f" by [{lo}, {hi}]{' a second' if expect.get('per_second') else ''}"
        return text + (f" as {expect['as']}" if expect.get("as") else "")
    if "value" not in expect:
        return str(expect["op"])
    return f"{expect['op']} `{json.dumps(expect['value'])}`"


def _review_actions(actions: Sequence[Mapping[str, Any]]) -> str:
    if not actions:
        return "none"
    return "; ".join(
        f"{a['action']}("
        + ", ".join(f"{k}={json.dumps(v)}" for k, v in a.items() if k != "action")
        + ")"
        for a in actions
    )


def placed_scenarios(request: ChangeRequest) -> dict[str, str]:
    """#3044: each scenario criterion's declaration, as the framework writes it, by its placed
    path: the canonical text its digest is taken over. The framework's own, read from the change
    request by everything that plays one and laid only into a tree staged for a play: never into
    the delivered candidate, so never into what a Campaign contributes (SIP-0109 §24es)."""
    return {
        scenario_criterion_path(c.id): canonical_text(c.scenario)
        for c in request.criteria
        if c.surface_kind is SurfaceKind.SCENARIO and c.scenario is not None
    }


def placement_inconsistency(request: ChangeRequest) -> str | None:
    """Why a request's criterion placement can't be its own (§24cj), or ``None``. A sample
    application's places nothing: its stack does. A campaign branch's places each criterion
    exactly once, at a path of its own, in the footprint, named by that criterion's id as the
    rails name it (``criterion_<id>``). The rails write only such a placement, so anything else
    was written by something else, and every reader refuses it rather than build on it."""
    placed = request.criterion_files
    if request.basis.has_manifest:
        return "a sample application's request places no criterion file" if placed else None
    ids = [c.id for c in request.criteria]
    by_id = Counter(f.criterion_id for f in placed)
    if sorted(by_id) != sorted(set(ids)) or any(n != 1 for n in by_id.values()):
        return (
            f"its criteria are {', '.join(ids) or 'none'}, and it places "
            f"{', '.join(f.criterion_id for f in placed) or 'none'}: each criterion once"
        )
    paths = [f.path for f in placed]
    if len(set(paths)) != len(paths):
        return f"two criteria are placed at one path ({', '.join(sorted(paths))})"
    for f in placed:
        if f.path not in request.footprint:
            return f"criterion {f.criterion_id}'s file {f.path} is not in the footprint"
        stem = re.escape(CRITERION_STEM + criterion_module_name(f.criterion_id))
        if not re.search(stem + r"(?![A-Za-z0-9_])", f.path.rsplit("/", 1)[-1]):
            return f"criterion {f.criterion_id}'s file {f.path} is not named for it"
    kinds = {c.id: c.surface_kind for c in request.criteria}
    for f in placed:
        # #3044: the framework places a scenario at its one path, and nothing else there.
        scenario = kinds.get(f.criterion_id) is SurfaceKind.SCENARIO
        if scenario != (f.path == scenario_criterion_path(f.criterion_id)):
            return (
                f"criterion {f.criterion_id}'s file {f.path} isn't where the framework places "
                + ("a scenario" if scenario else "only a scenario")
            )
        # #2799: the rails place a loader only beside a page criterion's file, at the loader's
        # one path for it, and every reader writes or freezes the file at that path.
        if f.page_loader and kinds.get(f.criterion_id) is not SurfaceKind.CLIENT_ROUTE:
            return f"criterion {f.criterion_id} is no page criterion, and places a page loader"
        if f.page_loader and f.page_loader != page_loader_path(f.path):
            return (
                f"criterion {f.criterion_id}'s page loader {f.page_loader} is not the one beside "
                f"its file {f.path}"
            )
    return None


def _text(raw: Any, key: str) -> str:
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise ChangeRequestError(f"{key} is required text")
    return value


def _backlog_item(raw: Any) -> str:
    """``backlog_item``: one item's id, as the backlog shows it, or ``""`` when not named."""
    if raw is None:
        return ""
    if not isinstance(raw, str) or not raw.strip():
        raise ChangeRequestError(
            "backlog_item is the id of the one backlog item the increment serves, as the "
            "backlog shows it"
        )
    return raw.strip()


def _goal_ids(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ChangeRequestError("moves_goals is a list of the goal ids the proposal was shown")
    ids = tuple(raw)
    if not all(isinstance(i, str) and i.strip() for i in ids):
        raise ChangeRequestError("each of moves_goals is a goal id, as the evidence shows it")
    return ids


def _retirements(raw: Any) -> tuple[Retirement, ...]:
    return tuple(
        Retirement(criterion_id=_text(r, "criterion_id"), reason=_text(r, "reason"))
        for r in raw or ()
    )


def content_hash(request: ChangeRequest) -> str:
    """The hash a ruling binds to (§9.2): the authored content, not the derived fields or the
    proposal's identity.

    On a campaign branch (§24bv point 5, §24cj) it binds what the build is held to as well: the
    footprint, authored with the placed criterion files appended, and the placement itself. The
    placement is derived, but every reader after the ruling reads it from the stored request and
    none can derive it again (they hold no profile), so a placement changed after the ruling must
    be a request nobody ruled on, as a changed footprint is."""
    payload = _authored_fields(dataclasses.asdict(request))
    for derived in ("content_hash", "proposal_id", "version", "baseline_tree"):
        payload.pop(derived)
    payload.pop("basis", None)
    if request.basis.has_manifest:
        payload.pop("footprint")
        payload.pop("criterion_files", None)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# =============================================================================
# Applying the delta to the accepted manifest
# =============================================================================


class DeltaDoesNotFit(ValueError):
    """An operation that does not fit the manifest it is applied to."""


def apply_manifest_delta(baseline_manifest: str, delta: tuple[ManifestOperation, ...]) -> str:
    """The manifest the delta produces from the accepted one, as YAML.

    Raises:
        DeltaDoesNotFit: For each operation that does not fit, all of them in one message: an
            ``add`` of something present, a ``modify`` or ``remove`` of something absent, or a
            definition whose own key disagrees with the operation's.
    """
    manifest = copy.deepcopy(yaml.safe_load(baseline_manifest))
    problems = []
    for op in delta:
        try:
            _apply(manifest, op)
        except DeltaDoesNotFit as e:
            problems.append(str(e))
    if problems:
        raise DeltaDoesNotFit("; ".join(problems))
    return yaml.safe_dump(manifest, sort_keys=False)


def _apply(manifest: dict, op: ManifestOperation) -> None:
    api = manifest.setdefault("api", {})
    if op.target is DeltaTarget.ENTITY:
        _apply_to_list(manifest.setdefault("entities", []), op, lambda e: e.get("name"))
    elif op.target is DeltaTarget.ENDPOINT:
        _apply_to_list(
            api.setdefault("endpoints", []),
            op,
            lambda e: f"{str(e.get('method', '')).upper()} {e.get('path')}",
        )
    elif op.target is DeltaTarget.CLIENT_ROUTE:
        _apply_to_list(
            manifest.setdefault("frontend", {}).setdefault("routes", []),
            op,
            lambda r: r.get("path"),
        )
    elif op.target is DeltaTarget.REQUEST_SHAPE:
        _apply_to_mapping(api.setdefault("request_shapes", {}), op)
    elif op.target is DeltaTarget.ERROR_CODE:
        _apply_to_mapping(api.setdefault("error_contract", {}).setdefault("codes", {}), op)


def _apply_to_list(items: list, op: ManifestOperation, key_of) -> None:
    index = next((i for i, item in enumerate(items) if key_of(item) == op.key), None)
    if op.op is DeltaOp.ADD:
        if index is not None:
            raise DeltaDoesNotFit(f"add {op.target} {op.key!r}: it already exists")
        _check_definition_key(op, key_of)
        items.append(copy.deepcopy(op.definition))
    elif index is None:
        raise DeltaDoesNotFit(f"{op.op} {op.target} {op.key!r}: it does not exist")
    elif op.op is DeltaOp.MODIFY:
        _check_definition_key(op, key_of)
        items[index] = copy.deepcopy(op.definition)
    else:
        del items[index]


def _check_definition_key(op: ManifestOperation, key_of) -> None:
    if not isinstance(op.definition, dict) or key_of(op.definition) != op.key:
        raise DeltaDoesNotFit(
            f"{op.op} {op.target} {op.key!r}: its definition names {key_of(op.definition or {})!r}"
        )


def _apply_to_mapping(items: dict, op: ManifestOperation) -> None:
    present = op.key in items
    if op.op is DeltaOp.ADD and present:
        raise DeltaDoesNotFit(f"add {op.target} {op.key!r}: it already exists")
    if op.op is not DeltaOp.ADD and not present:
        raise DeltaDoesNotFit(f"{op.op} {op.target} {op.key!r}: it does not exist")
    if op.op is DeltaOp.REMOVE:
        del items[op.key]
    else:
        items[op.key] = copy.deepcopy(op.definition)


# =============================================================================
# The footprint (§7.2: derived by the stack's scaffold map, never authored)
# =============================================================================


def derive_footprint(baseline_manifest: str, candidate_manifest: str) -> tuple[str, ...]:
    """The files the change may touch: each product file whose expansion differs between the
    accepted manifest and the delta's (added, changed or removed), plus the stack's qa test
    namespace as ``<dir>**`` patterns. Sorted, so equal deltas give equal footprints."""

    return derive_footprint_from(
        InterfaceManifest.from_yaml(baseline_manifest),
        InterfaceManifest.from_yaml(candidate_manifest),
    )


def derive_footprint_from(before: Any, after: Any) -> tuple[str, ...]:
    """``derive_footprint`` over parsed manifests: the one derivation, for a caller that
    already holds them."""

    old = {f["name"]: f["content"] for f in expand(before)}
    new = {f["name"]: f["content"] for f in expand(after)}
    namespace = qa_test_namespace(after)
    changed = {
        name
        for name in old.keys() | new.keys()
        if old.get(name) != new.get(name) and not name.startswith(namespace)
    }
    return tuple(sorted(changed)) + tuple(f"{prefix}**" for prefix in namespace)


def footprint_product_files(footprint: tuple[str, ...]) -> tuple[str, ...]:
    """The product files a footprint admits: every entry but the qa test namespace's ``<dir>**``
    patterns, which ``derive_footprint_from`` appends whatever the delta (#1961)."""
    return tuple(p for p in footprint if not p.endswith("**"))


def _path_match(path: str, pattern: str) -> bool:
    """``fnmatch`` with ``[`` literal (#2512). A footprint or a scope uses ``*`` and ``**`` only,
    and a Next.js dynamic route is a bracketed directory: read as a class, ``[run_id]`` matched
    ``r`` and never itself.

    ``**/`` is zero or more directories (#3493), as in gitignore and a shell's globstar:
    ``tests/**/*.spec.luau`` covers ``tests/a.spec.luau`` as well as ``tests/unit/a.spec.luau``.
    ``fnmatch`` alone needs at least one directory there, so an entry written to cover every
    spec file under ``tests/`` refused the ones directly in it."""
    literal = pattern.replace("[", "[[]")
    return any(fnmatch(path, variant) for variant in _with_no_directories(literal))


def _with_no_directories(pattern: str) -> tuple[str, ...]:
    """``pattern``, and each reading of it with some of its ``**/`` standing for no directory."""
    head, *rest = pattern.split("**/")
    variants = [head]
    for part in rest:
        variants = [v + joint + part for v in variants for joint in ("**/", "")]
    return tuple(variants)


def in_footprint(path: str, footprint: tuple[str, ...]) -> bool:
    return any(_path_match(path, pattern) for pattern in footprint)


# =============================================================================
# The rails, in order
# =============================================================================


@dataclass(frozen=True)
class ProposalContext:
    """What the rails read beside the authored document (§9.1's inputs)."""

    proposal_id: str
    version: int
    baseline_tree: str
    baseline_manifest: str
    expected_stack: str
    #: The objective's allowed scope: path patterns the footprint must stay within.
    allowed_scope: tuple[str, ...]
    #: The ids of the criteria frozen by earlier accepted increments.
    prior_criteria: tuple[str, ...] = field(default_factory=tuple)
    #: The ids of the goals the proposal was shown (SIP-0113 §4.5): what ``moves_goals`` may name.
    shown_goals: tuple[str, ...] = field(default_factory=tuple)
    #: Each shown goal's id and statement, which nothing every role reads may copy (§10t ruling 7).
    shown_goal_statements: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    #: §24bv point 5: a repository-backed Project's proposal reads its derived profile in place of
    #: a manifest. ``None`` on a sample application.
    product: ProductContext | None = None
    #: SIP-0115 §5.3 (§24cy): a goal-set Campaign's backlog, as its proposal was shown it. ``None``
    #: on every other Campaign.
    backlog: BacklogRail | None = None
    #: SIP-0116 §17af (#3482): the item's sentences the request's criteria have to quote, when a
    #: skill the proposal was shown declares that rule. ``None`` holds the request to none.
    coverage: ItemCoverage | None = None


@dataclass(frozen=True)
class BacklogRail:
    """What the one-item rail reads of a goal-set Campaign's backlog (SIP-0115 §5.3): the
    revision the proposal read, the next eligible item, and each item's status there."""

    revision: int
    #: The first pending item of the revision's order; ``None`` when none is pending.
    next_item: str | None
    #: Each item's id and its status label, in the order shown.
    statuses: tuple[tuple[str, str], ...] = ()


#: §24bv point 5: the proposal task's input on a repository-backed Project, composed at its run
#: (``execution.product_proposal``) and read by its handler, which builds the rails' context.
PRODUCT_PROPOSAL_INPUT = "product_proposal"


@dataclass(frozen=True)
class ProductContext:
    """What a repository-backed Project's rails read of its derived profile (§24bv point 5): the
    public surfaces a criterion may assert on, and each runner a criterion's test is placed under.
    """

    #: Each surface as ``(kind, value)``: ``http_base`` and ``ui_base`` with their URL, a
    #: ``command`` with its argv joined, a ``package`` with its name.
    surfaces: tuple[tuple[str, str], ...]
    placements: tuple[RunnerPlacement, ...]
    #: Contract 8's ``files.test``: the globs that class the product's own test files.
    test_files: tuple[str, ...] = ()
    #: SIP-0112 H.35 (#3155): the paths the product's owner reserves from a cycle's change. A
    #: footprint that names one is refused (``RESERVED_PATH``).
    reserved_paths: tuple[str, ...] = ()
    #: §24cp: the client routes the profile pins (SIP-0112 H.7), each judged at acceptance by its
    #: approved manifest's anchor (§24co item 5). A page criterion on any other route adds it, and
    #: names its view's anchor.
    judged_routes: tuple[str, ...] = ()
    #: §24cp: each route of the approved manifest the product was initialized from (SIP-0112
    #: H.1) with every test id its view carries, the first its root (#659). An added page names an
    #: anchor none of them carries. Empty for a product initialized from no manifest.
    route_anchors: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: §24dq: each page the campaign's accepted increments added, with the test ids its page
    #: carried when acceptance held it, its anchor first: the accepted-page inventory its launch
    #: pinned. Each is judged at acceptance by that anchor, as a judged route is by its manifest's,
    #: and an added page names an anchor none of them carries. Empty before any page was accepted.
    accepted_pages: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: §24fa (#2997): each page another Campaign of the product added that this Campaign's
    #: branch is based on, with the test ids it was accepted with, its anchor first. An added page
    #: names an anchor none of them carries. Their routes are not judged: a criterion on one adds
    #: nothing, and names the anchor its view renders, as on any page acceptance doesn't pin.
    inherited_pages: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: #3044: the vocabulary of the reader that runs this cycle's scenarios, read from the kept
    #: copy of the skillset its record names as the operation's supplier (SIP-0116 §17g). ``None``
    #: when no supplier holds one, and then a scenario criterion is refused as unverifiable.
    scenario_vocabulary: ScenarioVocabulary | None = None
    #: SIP-0117 R5.39 (#3332): the place's map, read on the tree the proposal changes, when the
    #: cycle was given one. A scenario's paths and value types are checked against it.
    place_map: PlaceMap | None = None

    def serves(self, kind: str) -> tuple[str, ...]:
        return tuple(value for k, value in self.surfaces if k == kind)

    def product_paths(self, paths: Iterable[str]) -> tuple[str, ...]:
        """``paths`` without the product's own test files: what a criterion exercises when it
        names no paths of its own is the footprint's product files, never the tests it edits."""
        return tuple(p for p in paths if not any(_path_match(p, g) for g in self.test_files))


def qa_namespace_paths(paths: Iterable[str], stack: str) -> tuple[str, ...]:
    """The paths in ``stack``'s qa test namespace, in their order: the footprint's ``<dir>**``
    patterns and any test file a plan names there. The framework places these (§7.2: derived,
    never authored), so the objective's scope never reads them (#2743, the owner's ruling of
    2026-10-28). An unknown stack has no namespace, and every path stays the scope's."""
    return tuple(p for p in paths if is_qa_test_path_for_stack(p, stack))


def outside_allowed_scope(
    paths: Iterable[str],
    allowed_scope: Sequence[str],
    *,
    stack: str,
    placed: Iterable[str] = (),
) -> list[str]:
    """The paths no entry of the objective's allowed scope covers, in their order, leaving out
    the framework's: ``stack``'s qa test namespace (``qa_namespace_paths``), and on a
    repository-backed Project the criterion test files the framework itself placed (``placed``,
    §24bv point 5). A product's own test files stay the scope's, as every other product file does.
    An entry is a glob (``backend/**``) or a path prefix (``backend``). One reading for the
    proposal's rails (§9.1) and the plan-review tier (§24bj), so the two cannot disagree on what
    is in scope."""
    paths = tuple(paths)
    framework = set(qa_namespace_paths(paths, stack)) | set(placed)
    return [
        p
        for p in paths
        if p not in framework
        and not any(
            _path_match(p, scope) or p.startswith(scope.rstrip("*")) for scope in allowed_scope
        )
    ]


def validate_proposal(authored: dict, context: ProposalContext) -> ProposalVerdict:
    """Every rail, every refusal. A malformed document or a delta that does not fit stops the
    rails that need a candidate manifest; the rest still run. A repository-backed Project's
    proposal runs its own rails (``_validate_product_proposal``)."""
    if context.product is not None:
        return _validate_product_proposal(authored, context, context.product)
    try:
        request = parse_change_request(
            authored,
            proposal_id=context.proposal_id,
            version=context.version,
            baseline_tree=context.baseline_tree,
        )
    except ChangeRequestError as e:
        kind = (
            RefusalKind.AUTHORED_DERIVED_FIELD
            if "the framework derives" in str(e)
            else RefusalKind.MALFORMED
        )
        return ProposalVerdict(None, (ProposalRefusal(kind, str(e)),))

    refusals = (
        _criteria_refusals(request, context)
        + _undefined_key_refusals(request)
        + _goal_refusals(request, context)
        + _goal_copy_refusals(request, context)
        + _backlog_refusals(request, context)
    )
    try:
        candidate = apply_manifest_delta(context.baseline_manifest, request.manifest_delta)
    except DeltaDoesNotFit as e:
        return ProposalVerdict(
            None, (ProposalRefusal(RefusalKind.DELTA_DOES_NOT_FIT, str(e)), *refusals)
        )

    for finding in assess_winnability(candidate, context.expected_stack):
        refusals.append(
            ProposalRefusal(RefusalKind.MANIFEST_GATES, f"{finding.proof}: {finding.detail}")
        )
    if any(r.kind is RefusalKind.MANIFEST_GATES for r in refusals):
        return ProposalVerdict(None, tuple(refusals), candidate)

    footprint = derive_footprint(context.baseline_manifest, candidate)
    outside = outside_allowed_scope(footprint, context.allowed_scope, stack=context.expected_stack)
    if outside:
        namespace = qa_test_namespace_for_stack(context.expected_stack)
        refusals.append(
            ProposalRefusal(
                RefusalKind.OUT_OF_SCOPE,
                f"the delta reaches {', '.join(outside)}, outside the objective's allowed scope "
                f"({', '.join(context.allowed_scope)}); a proposal is refused, never trimmed"
                + (
                    f". The qa test namespace ({', '.join(namespace)}) is the framework's, "
                    "and the scope does not read it"
                    if namespace
                    else ""
                ),
            )
        )
    if request.kind is not ChangeKind.REFACTOR and not footprint_product_files(footprint):
        # #1961: an empty delta derives a footprint of tests only, so no build could satisfy the
        # criteria; the 2.0 set's prop_5fb2d8136c36 v1 passed every rail and reached the gate.
        refusals.append(
            ProposalRefusal(
                RefusalKind.NOTHING_TO_BUILD,
                f"this {request.kind} declares nothing for a build to implement: its manifest "
                "delta changes no product file, so the build could touch only tests. Everything "
                "the accepted manifest declares is already built; a behaviour change needs the "
                "manifest delta that declares it",
            )
        )
    refusals.extend(_surface_refusals(request, candidate))
    if footprint_product_files(footprint):
        # With nothing to build, ``nothing_to_build`` above already names the cause.
        refusals.extend(
            _unbuildable_surface_refusals(request, context.baseline_manifest, candidate, footprint)
        )
    if refusals:
        return ProposalVerdict(None, tuple(refusals), candidate)
    final = dataclasses.replace(request, footprint=footprint)
    return ProposalVerdict(
        dataclasses.replace(final, content_hash=content_hash(final)), (), candidate
    )


def _validate_product_proposal(
    authored: dict, context: ProposalContext, product: ProductContext
) -> ProposalVerdict:
    """§24bv point 5's rails, on a repository-backed Project. Its change request is read against
    the product, not a manifest:
    - ``manifest_delta`` is refused: there is no interface manifest to apply it to;
    - ``footprint`` is authored, as path globs, and must lie inside the objective's scope. A
      product's own test files are product files, and stay the scope's (the supervisor's ruling
      under the owner's delegation, 2026-10-28; §24cj);
    - each criterion's surface is one the derived profile names, its paths lie inside the
      footprint, and its own test file is placed by the framework under the runner that covers
      them (``criterion_placement``). Those placed files are the framework's, so the scope never
      reads them, and they are appended to the footprint the build may write;
    - a page criterion on a route the profile doesn't judge names the anchor its view renders,
      and one on a judged route names none (``_anchor_refusals``, §24cp).
    The criteria, goal and retirement rails are the sample application's, unchanged."""
    try:
        request = parse_change_request(
            authored,
            proposal_id=context.proposal_id,
            version=context.version,
            baseline_tree=context.baseline_tree,
            basis=IncrementBasis.CAMPAIGN_BRANCH,
        )
    except ChangeRequestError as e:
        kind = (
            RefusalKind.AUTHORED_DERIVED_FIELD
            if "the framework derives" in str(e)
            else RefusalKind.MALFORMED
        )
        return ProposalVerdict(None, (ProposalRefusal(kind, str(e)),))
    refusals = (
        _criteria_refusals(request, context)
        + _goal_refusals(request, context)
        + _goal_copy_refusals(request, context)
        + _backlog_refusals(request, context)
        + _item_sentence_refusals(request, context)
    )
    if request.manifest_delta:
        refusals.append(
            ProposalRefusal(
                RefusalKind.MANIFEST_DELTA_ON_PRODUCT,
                "this product has no interface manifest, so a manifest_delta has nothing to apply "
                "to. Leave it out, and name the files your change touches in footprint",
            )
        )
    footprint = request.footprint
    refusals.extend(_delta_refusals(request))
    refusals.extend(_outcome_refusals(request, context))
    if request.kind is not ChangeKind.REFACTOR and not footprint:
        refusals.append(
            ProposalRefusal(
                RefusalKind.NOTHING_TO_BUILD,
                f"this {request.kind} names no file for a build to change: footprint lists the "
                "product's files (path globs) the change touches",
            )
        )
    # The scope's refusal keeps its place among the rails; it is read below, once the criterion
    # files are placed, so a footprint that names one is not refused for it (#3493).
    scope_refusal_at = len(refusals)
    refusals.extend(_product_surface_refusals(request, product))
    refusals.extend(_anchor_refusals(request, product))
    refusals.extend(_adds_refusals(request, product))
    placed: list[PlacedCriterionFile] = []
    for c in request.criteria:
        if c.surface_kind is SurfaceKind.SCENARIO:
            refused = _scenario_refusals(c, product, request.adds)
            if refused:
                refusals.extend(refused)
            else:
                # No runner runs a scenario, so none places it: the framework does (#3044).
                placed.append(PlacedCriterionFile(c.id, scenario_criterion_path(c.id)))
            continue
        paths = c.paths or product.product_paths(footprint)
        stray = [p for p in c.paths if not in_footprint(p, footprint)]
        if stray:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.SURFACE_OUTSIDE_FOOTPRINT,
                    f"criterion {c.id} exercises {', '.join(stray)}, which the footprint leaves "
                    "out, so the build may not touch it and the criterion cannot be met",
                )
            )
            continue
        try:
            path = place_criterion(c.id, paths, product.placements)
        except Unplaceable as e:
            refusals.append(ProposalRefusal(RefusalKind.UNPLACEABLE_CRITERION, str(e)))
            continue
        # #2799: a page criterion's test loads its view through the loader its runner places.
        loader = (
            page_loader_for(path, product.placements)
            if c.surface_kind is SurfaceKind.CLIENT_ROUTE
            else ""
        )
        placed.append(PlacedCriterionFile(c.id, path, loader))
    outside = outside_allowed_scope(
        footprint, context.allowed_scope, stack="", placed=(f.path for f in placed)
    )
    if outside:
        refusals.insert(
            scope_refusal_at,
            ProposalRefusal(
                RefusalKind.OUT_OF_SCOPE,
                f"the footprint reaches {', '.join(outside)}, outside the objective's allowed "
                f"scope ({', '.join(context.allowed_scope)}); a proposal is refused, never "
                "trimmed. The framework places each criterion's own test file and adds it to "
                "the footprint itself, so leave those out. Every other file, the product's own "
                "tests included, is read against the scope",
            ),
        )
    refusals.extend(_reserved_path_refusals(footprint, placed, product))
    if not any(r.kind in _IDENTITY_REFUSALS for r in refusals):
        # A collision the ids already show is named once, by them.
        refusals.extend(_placed_collision_refusals(placed))
    if refusals:
        return ProposalVerdict(None, tuple(refusals))
    final = dataclasses.replace(
        request,
        footprint=(*footprint, *(f.path for f in placed if f.path not in footprint)),
        criterion_files=tuple(placed),
        # SIP-0115 §5.5a: bound to the revision it was created under, recorded with it.
        goals_revision=context.backlog.revision if context.backlog is not None else None,
    )
    return ProposalVerdict(dataclasses.replace(final, content_hash=content_hash(final)), ())


def _outcome_refusals(request: ChangeRequest, context: ProposalContext) -> list[ProposalRefusal]:
    """§24ek (#3335, #3336): a feature marks exactly one main outcome; on a goal-set Campaign it
    names the request's own backlog item, the owner's approved text being the outside anchor.
    Each gap names a section of the request, never the main one. A criterion that needs more
    than one client is refused: no vocabulary plays a second client yet, so its effect is a
    declared gap."""
    refusals: list[ProposalRefusal] = []
    sections = {s.id: s for s in request.prd_delta}
    marked = [s for s in request.prd_delta if s.main]
    if request.kind is ChangeKind.FEATURE:
        # A feature with no sections is refused as an empty delta (§24ej), which says it.
        if request.prd_delta and len(marked) != 1:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.MAIN_OUTCOME_UNMARKED,
                    f"this feature marks {len(marked) or 'no'} main outcome"
                    f"{'s' if len(marked) > 1 else ''}: mark exactly one prd_delta section with "
                    "main, the player outcome the increment is for",
                )
            )
        expected = request.backlog_item or "true"
        for s in marked:
            if s.main != expected:
                refusals.append(
                    ProposalRefusal(
                        RefusalKind.MAIN_OUTCOME_NOT_THE_ITEM,
                        f"prd_delta {s.id} is marked main: {s.main}, and this proposal serves "
                        + (
                            f"backlog item {request.backlog_item}: mark it main: "
                            f"{request.backlog_item}"
                            if request.backlog_item
                            else "no backlog item: mark it main: true"
                        ),
                    )
                )
    ids = [g.id for g in request.gaps]
    for gap in request.gaps:
        if ids.count(gap.id) > 1 or gap.requirement not in sections:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.GAP_UNKNOWN_REQUIREMENT,
                    f"gap {gap.id} "
                    + (
                        "is declared twice"
                        if ids.count(gap.id) > 1
                        else f"names requirement {gap.requirement!r}, which no prd_delta "
                        "section of this proposal is"
                    ),
                )
            )
        elif sections[gap.requirement].main:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.GAP_ON_MAIN_OUTCOME,
                    f"gap {gap.id} is on {gap.requirement}, the main outcome: an increment whose "
                    "main outcome can't be verified isn't proposed as useful. Split it, or wait "
                    "for the vocabulary",
                )
            )
    refusals.extend(
        ProposalRefusal(
            RefusalKind.MULTI_CLIENT_CRITERION,
            f"criterion {c.id} needs {c.players} clients, and no vocabulary plays more than one "
            "yet: declare its effect as a gap instead",
        )
        for c in request.criteria
        if c.players > 1
    )
    return refusals


def _delta_refusals(request: ChangeRequest) -> list[ProposalRefusal]:
    """§24ej (#3338): a feature that changes no requirement. Every rehearsal of 2.9's
    certification returned a first proposal on it."""
    if request.kind is not ChangeKind.FEATURE or request.prd_delta:
        return []
    return [
        ProposalRefusal(
            RefusalKind.EMPTY_PRD_DELTA,
            "this feature changes no requirement: prd_delta names each requirement it adds or "
            "modifies, against the requirements above, so the increment's ruling reads what it "
            "is for",
        )
    ]


def _reserved_path_refusals(
    footprint: Sequence[str], placed: Sequence[PlacedCriterionFile], product: ProductContext
) -> list[ProposalRefusal]:
    """SIP-0112 H.35 (#3155): a change request that reaches a path the product's owner reserves
    from a cycle's change is refused, by path. Two ways to reach one: the authored footprint
    (``reserved_paths.reached_by``), and a criterion's own file, or a page's loader, which the
    framework would place there."""
    # deferred (pair): projects imports campaigns at load
    from squadops.projects.reserved_paths import naming, reached_by, reserved_among

    refusals = []
    reached = reached_by(footprint, product.reserved_paths)
    if reached:
        refusals.append(
            ProposalRefusal(
                RefusalKind.RESERVED_PATH,
                f"the footprint reaches {naming(reached)}, which the product's owner reserves "
                "from a cycle's change; a proposal is refused, never trimmed. Name the files "
                "the change touches without them. If the change can't be made without one, it "
                "is the owner's to make",
            )
        )
    files = reserved_among(
        (p for f in placed for p in (f.path, f.page_loader) if p), product.reserved_paths
    )
    if files:
        refusals.append(
            ProposalRefusal(
                RefusalKind.RESERVED_PATH,
                f"a criterion's own test file would be placed at {naming(files)}, which the "
                "product's owner reserves from a cycle's change. Name each criterion's `paths` "
                "so its runner places the file elsewhere, or leave the criterion to the owner",
            )
        )
    return refusals


def _product_surface_refusals(
    request: ChangeRequest, product: ProductContext
) -> list[ProposalRefusal]:
    """Each criterion's surface must be one the derived profile names (§24bv point 5): an endpoint
    or a page the start declaration serves, a declared command (or a subcommand of one), or a
    declared package (or a name inside it)."""
    refusals = []
    for c in request.criteria:
        reason = _unserved(c, product)
        if reason:
            refusals.append(
                ProposalRefusal(RefusalKind.UNKNOWN_SURFACE, f"criterion {c.id}: {reason}")
            )
    return refusals


def _anchor_refusals(request: ChangeRequest, product: ProductContext) -> list[ProposalRefusal]:
    """§24cp: a page criterion on a route the profile doesn't judge adds that route, and names the
    anchor its view renders, which is what acceptance reads the page for (§8.3). One on a judged
    route names none: that route is judged by its approved manifest's anchor (§24co item 5), and a
    second anchor would be one nothing reads. The criteria on one added route name one anchor. An
    added route whose page needs a seed (``_unseedable``) is refused: nothing seeds it, so it could
    only block. A criterion on a page the product can't serve is refused by its surface alone.

    §24dq: a page an earlier increment added and acceptance held is judged as a pinned one is, by
    the anchor it was accepted with, and its ids are held against as the manifest's are. No
    manifest names it (§24bv point 5), so without the inventory a later page could reuse it."""
    judged = set(product.judged_routes) | {route for route, _ids in product.accepted_pages}
    refusals: list[ProposalRefusal] = []
    named: dict[str, dict[str, list[str]]] = {}
    for c in request.criteria:
        if c.surface_kind is not SurfaceKind.CLIENT_ROUTE or _unserved(c, product):
            continue
        if c.surface in judged:
            if c.anchor:
                refusals.append(
                    ProposalRefusal(
                        RefusalKind.ANCHOR_ON_JUDGED_ROUTE,
                        f"criterion {c.id} names anchor {c.anchor!r} on {c.surface}, a page "
                        "acceptance already reads by its own view's anchor. Leave anchor out",
                    )
                )
            continue
        if _unseedable(c.surface):
            refusals.append(
                ProposalRefusal(
                    RefusalKind.ADDED_ROUTE_UNSEEDABLE,
                    f"criterion {c.id} asserts at {c.surface}, a page this change adds whose path "
                    "has a parameter or a wildcard. Acceptance opens an added page at its path as "
                    "written, and nothing fills in a parameter for a page the change adds, so it "
                    "could never be shown rendered. Assert at a fixed path instead, such as "
                    "/reports/latest for /reports/:report_id",
                )
            )
            continue
        if not c.anchor:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.ANCHOR_REQUIRED,
                    f"criterion {c.id} asserts at {c.surface}, a page this change adds, and names "
                    "no anchor: name in anchor the data-testid its view renders on its root "
                    "element, which acceptance reads the page for",
                )
            )
            continue
        named.setdefault(c.surface, {}).setdefault(c.anchor, []).append(c.id)
    for route, anchors in named.items():
        if len(anchors) > 1:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.ANCHORS_DISAGREE,
                    f"criteria on {route} name {len(anchors)} anchors ("
                    + "; ".join(f"{', '.join(ids)}: {a!r}" for a, ids in sorted(anchors.items()))
                    + "): its view has one root element, so they name one anchor",
                )
            )
    single = {route: next(iter(anchors)) for route, anchors in named.items() if len(anchors) == 1}
    taken = pages_carrying(
        dict(product.route_anchors), dict(product.accepted_pages), dict(product.inherited_pages)
    )
    for route, others in sorted(anchor_conflicts(single, taken).items()):
        anchor, ids = single[route], named[route][single[route]]
        refusals.append(
            ProposalRefusal(
                RefusalKind.ANCHOR_NOT_UNIQUE,
                f"criteria {', '.join(ids)} name anchor {anchor!r} for {route}, a page this change "
                f"adds, and {', '.join(others)} already carries it. A page the build never makes "
                "would show it anyway, as the app's fallback renders that other view there. Name "
                "an anchor no other page carries, such as one made from this page's own path",
            )
        )
    return refusals


def anchor_conflicts(
    added: Mapping[str, str], taken: Mapping[str, Iterable[str]]
) -> dict[str, list[str]]:
    """Each added route whose anchor another page carries (§24cp), with those pages, sorted: a
    route in ``taken`` carrying it among its test ids (the approved manifest's views, each with
    every id it renders, and the pages earlier increments added, each with every id its page
    carried when it was accepted: §24dq), or another added route naming it. One reading for the rails, which
    refuse the request, and the renderer, which blocks such a route on a request stored before
    the rule. An anchor no other page carries is the only evidence that page renders its own
    view: a reused one reads held on a page the build never made, where the app's fallback renders
    the other view."""
    carriers: dict[str, set[str]] = {}
    for route, ids in taken.items():
        for testid in ids:
            carriers.setdefault(testid, set()).add(route)
    for route, anchor in added.items():
        if anchor:
            carriers.setdefault(anchor, set()).add(route)
    return {
        route: sorted(carriers[anchor] - {route})
        for route, anchor in added.items()
        if anchor and carriers[anchor] - {route}
    }


def pages_carrying(*readings: Mapping[str, Iterable[str]]) -> dict[str, tuple[str, ...]]:
    """Each page's test ids across ``readings``, merged per route, in order: the approved
    manifest's views and the accepted-page inventory (§24dq), the pages an added page's anchor
    is held unique against (``anchor_conflicts``). One reading for the rails and the renderer."""
    merged: dict[str, tuple[str, ...]] = {}
    for reading in readings:
        for route, ids in reading.items():
            merged[route] = tuple(dict.fromkeys((*merged.get(route, ()), *ids)))
    return merged


def _unseedable(route: str) -> bool:
    """Whether an added route's page needs a seed to exist (§24cp, the outside review's P2 1): a
    segment that is a parameter as the route renderer reads one (``:x`` or ``{x}``,
    ``increment_tree.route_param``), a bracketed one (``[x]``, a Next.js dynamic segment) or a
    wildcard (``*``). Seeds come from an approved manifest's creates, which only a pinned route
    has (§24co item 6), so such a page is never read and its route could only block."""
    # deferred (cycle): campaigns.increment_tree imports this module at load
    from squadops.campaigns.increment_tree import route_param

    return any(
        route_param(s) is not None or (s.startswith("[") and s.endswith("]")) or "*" in s
        for s in route.split("/")
    )


def is_scenario_path(path: str) -> bool:
    """Whether ``path`` is under the directory scenario declarations are addressed by (#3044)."""
    return path.startswith(SCENARIO_CRITERIA_DIR + "/")


def scenario_criterion_path(criterion_id: str) -> str:
    """The path a scenario criterion's declaration is addressed by: in its change request, its
    one-file bundle and a tree staged for its play. The product's tree holds none (§24es)."""
    return f"{SCENARIO_CRITERIA_DIR}/{CRITERION_STEM}{criterion_module_name(criterion_id)}.json"


def _scenario_refusals(
    c: Criterion, product: ProductContext, adds: Sequence[AddedElement] = ()
) -> list[ProposalRefusal]:
    """A scenario criterion (#3044) is run by the reader its cycle's supplier kept, so it is
    checked against that reader's vocabulary: its declaration is one the reader executes, it is
    this criterion's (its ``scenario_id``), and its surface is the path its named assertion
    observes, which is what the plan gate shows a reviewer."""
    vocabulary = product.scenario_vocabulary
    if vocabulary is None:
        return [
            ProposalRefusal(
                RefusalKind.SCENARIO_UNVERIFIABLE,
                f"criterion {c.id} is a scenario, and this cycle's squad keeps no scenario "
                "reader's vocabulary: no skillset it supplies the remote operation with holds "
                "one, so nothing could run the scenario",
            )
        ]
    try:
        declaration = read_declaration(c.scenario, vocabulary)
    except ScenarioRefused as refused:
        return [
            ProposalRefusal(
                RefusalKind.SCENARIO_OUTSIDE_VOCABULARY,
                f"criterion {c.id}'s scenario can't be run by {vocabulary.reader}: "
                + "; ".join(refused.defects),
            )
        ]
    refusals = []
    if declaration.scenario_id != c.id:
        refusals.append(
            ProposalRefusal(
                RefusalKind.SCENARIO_OUTSIDE_VOCABULARY,
                f"criterion {c.id}'s scenario names itself {declaration.scenario_id!r}: a "
                "scenario's id is its criterion's",
            )
        )
    named = next(a for a in declaration.assertions if a.assertion_id == declaration.named_assertion)
    observed = named.observe.arguments.get("path")
    if c.surface != observed:
        refusals.append(
            ProposalRefusal(
                RefusalKind.SCENARIO_OUTSIDE_VOCABULARY,
                f"criterion {c.id}'s surface is {c.surface!r}, and its named assertion "
                f"{declaration.named_assertion} observes {observed!r}: the surface is the path the "
                "criterion's assertion reads",
            )
        )
    if product.place_map is not None:
        refusals.extend(
            ProposalRefusal(_PLACE_REFUSALS[f.kind], f"criterion {c.id}: {f.detail}")
            for f in place_findings(declaration, product.place_map, adds)
        )
    # §24ej (#3338): the shapes that can't be checked on the baseline, beside the map's paths.
    refusals.extend(
        ProposalRefusal(RefusalKind(f.kind), f"criterion {c.id}: {f.detail}")
        for f in shape_findings(declaration, adds)
    )
    return refusals


_PLACE_REFUSALS = {
    "unmapped": RefusalKind.PATH_UNMAPPED,
    "mistyped": RefusalKind.VALUE_MISTYPED,
    "not_actionable": RefusalKind.NOT_ACTIONABLE,
}


def _adds_refusals(request: ChangeRequest, product: ProductContext) -> list[ProposalRefusal]:
    """SIP-0117 R5.39: an element the proposal says it adds that the place's map already holds.
    It isn't added, so a check that reads it as new would read the baseline's."""
    if product.place_map is None:
        return []
    states = product.place_map.states
    held = {(i.context, i.path) for s in states for i in s.instances}
    values = {(v.context, v.kind, v.path, v.name) for s in states for v in s.values}

    def there(a: AddedElement) -> bool:
        # In the context it's added in; one added in every context is there if any holds it.
        if a.is_value:
            return any(
                (k, p, n) == (a.kind, a.path, a.name) and a.reaches(c) for c, k, p, n in values
            )
        return any(p == a.path and a.reaches(c) for c, p in held)

    return [
        ProposalRefusal(
            RefusalKind.ADDS_WHAT_IS_THERE,
            f"adds names {a.kind + ' ' if a.is_value else ''}{a.path}"
            f"{f' {a.name!r}' if a.name else ''}"
            f"{f' in the {a.context}' if a.context else ''}, which the place's map already holds "
            "there. The check reads the whole map, which may hold what the selection you were "
            "shown doesn't list. Name only what the footprint adds, and the context it's added "
            "in when the map holds it in another",
        )
        for a in request.adds
        if there(a)
    ]


def _unserved(c: Criterion, product: ProductContext) -> str | None:
    if c.surface_kind is SurfaceKind.SCENARIO:
        # Its surface is checked against its own declaration (``_scenario_refusals``).
        return None
    if c.surface_kind is SurfaceKind.ENDPOINT:
        if not product.serves("http_base"):
            return "the product declares no HTTP base its start serves, so no endpoint is reached"
        if parse_method_path(c.surface) is None:
            return f'{c.surface!r} is no endpoint: write it as "METHOD /path"'
        return None
    if c.surface_kind is SurfaceKind.CLIENT_ROUTE:
        if not product.serves("ui_base"):
            return "the product declares no UI base its start serves, so no page is reached"
        return None if c.surface.startswith("/") else f"{c.surface!r} is no route path"
    declared = product.serves(str(c.surface_kind))
    joiner = " " if c.surface_kind is SurfaceKind.COMMAND else "."
    if any(c.surface == d or c.surface.startswith(d + joiner) for d in declared):
        return None
    return f"no {c.surface_kind} {c.surface!r} among the product's declared surfaces" + (
        f" ({', '.join(declared)})" if declared else " (it declares none of that kind)"
    )


def _criterion_identity_refusals(request: ChangeRequest, prior: set[str]) -> list[ProposalRefusal]:
    """§24cj, on every basis: each criterion is proven in its own test file (§8.1), named by its id
    kept to a module name (``scaffold.criterion_module_name``). So a request may name an id once,
    and no two of its ids, or one of its ids and a frozen one, may name one file: the second
    criterion's test would overwrite the first's, and one bundle would be frozen for both."""
    counts = Counter(c.id for c in request.criteria)
    refusals = [
        ProposalRefusal(
            RefusalKind.DUPLICATE_CRITERION,
            f"criterion {cid} is named {n} times; each criterion takes an id of its own (§8.1)",
        )
        for cid, n in sorted(counts.items())
        if n > 1
    ]
    named: dict[str, set[str]] = {}
    for cid in (*counts, *prior):
        named.setdefault(criterion_module_name(cid), set()).add(cid)
    for name, ids in sorted(named.items()):
        new = sorted(ids & set(counts))
        if len(ids) > 1 and new:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.CRITERION_FILE_COLLISION,
                    f"criteria {', '.join(sorted(ids))} would share one test file (each is named "
                    f"{name!r} there): rename {', '.join(new)} so its letters, digits and _ differ",
                )
            )
    return refusals


_IDENTITY_REFUSALS = frozenset(
    {RefusalKind.DUPLICATE_CRITERION, RefusalKind.CRITERION_FILE_COLLISION}
)


def _placed_collision_refusals(placed: list[PlacedCriterionFile]) -> list[ProposalRefusal]:
    """§24cj, on a product: no two criteria are placed at one path, whatever placed them there."""
    by_path: dict[str, set[str]] = {}
    for f in placed:
        by_path.setdefault(f.path, set()).add(f.criterion_id)
    return [
        ProposalRefusal(
            RefusalKind.CRITERION_FILE_COLLISION,
            f"criteria {', '.join(sorted(ids))} would all be placed at {path}; each criterion's test is a "
            "file of its own",
        )
        for path, ids in sorted(by_path.items())
        if len(ids) > 1
    ]


def _criteria_refusals(request: ChangeRequest, context: ProposalContext) -> list[ProposalRefusal]:
    refusals: list[ProposalRefusal] = []
    if request.kind is not ChangeKind.REFACTOR and not request.criteria:
        refusals.append(
            ProposalRefusal(
                RefusalKind.NO_CRITERIA,
                f"a {request.kind} adds behaviour, so it names at least one criterion (§8.2)",
            )
        )
    prior = set(context.prior_criteria)
    refusals.extend(_criterion_identity_refusals(request, prior))
    # §8.1: a criterion pins its own verifier bundle by id for the rest of the campaign, so a new
    # criterion under a frozen one's id would share its file and its bundle.
    reused = sorted({c.id for c in request.criteria} & prior)
    if reused:
        refusals.append(
            ProposalRefusal(
                RefusalKind.REUSED_CRITERION,
                f"{', '.join(reused)} already name criteria an earlier increment froze; a new "
                "criterion takes an id no earlier increment used (§8.1)",
            )
        )
    retired = {r.criterion_id for r in (*request.retires, *request.replaces_verifiers)}
    unknown = sorted((set(request.must_not_break) | retired) - prior)
    if unknown:
        refusals.append(
            ProposalRefusal(
                RefusalKind.UNKNOWN_PRIOR_CRITERION,
                f"no earlier increment froze {', '.join(unknown)}",
            )
        )
    both = sorted(set(request.must_not_break) & {r.criterion_id for r in request.retires})
    if both:
        refusals.append(
            ProposalRefusal(
                RefusalKind.KEEP_AND_RETIRE, f"{', '.join(both)} cannot be both kept and retired"
            )
        )
    return refusals


def _backlog_refusals(request: ChangeRequest, context: ProposalContext) -> list[ProposalRefusal]:
    """SIP-0115 §5.3 (§24cy): on a goal-set Campaign, the request names the next eligible backlog
    item, the first pending in the order, and only it; one item per increment. A request naming an
    item on a Campaign with no goal set names something nothing reads, and is refused too."""
    rail = context.backlog
    named = request.backlog_item
    if rail is None:
        if not named:
            return []
        return [
            ProposalRefusal(
                RefusalKind.NOT_THE_NEXT_ITEM,
                f"backlog_item {named!r}: this Campaign works from no goal set, so there is no "
                "backlog to serve. Leave backlog_item out",
            )
        ]
    if rail.next_item is None:
        return [
            ProposalRefusal(
                RefusalKind.NOT_THE_NEXT_ITEM,
                f"no backlog item is pending in goal-set revision {rail.revision}, so there is "
                "nothing for an increment to serve",
            )
        ]
    if named == rail.next_item:
        return []
    statuses = dict(rail.statuses)
    if not named:
        why = "names no backlog item"
    elif named not in statuses:
        why = f"names backlog_item {named!r}, which the backlog doesn't hold"
    else:
        why = f"names backlog_item {named!r}, which is {statuses[named]}"
    return [
        ProposalRefusal(
            RefusalKind.NOT_THE_NEXT_ITEM,
            f"this proposal {why}. Each increment serves the next item, and only it: "
            f"backlog_item: {rail.next_item}",
        )
    ]


def _item_sentence_refusals(
    request: ChangeRequest, context: ProposalContext
) -> list[ProposalRefusal]:
    """SIP-0116 §17af (#3482): the coverage rule a skill declares, held to its letter. Each
    sentence of the item is quoted after the skill's opening words by a criterion of the request
    or by a frozen one it keeps, or is quoted by a gap. One refusal names every sentence that
    isn't. A refactor adds no criteria, so it reads none."""
    coverage = context.coverage
    if coverage is None or request.kind is ChangeKind.REFACTOR:
        return []
    unread = coverage.unread(
        [c.observable for c in request.criteria],
        [f"{g.effect} {g.why}" for g in request.gaps],
        retired={r.criterion_id for r in request.retires},
    )
    if not unread:
        return []
    named = "; ".join(
        f"({n}) {u.sentence}"
        + (
            " [quoted nowhere: " + ", ".join(f"'{words}'" for words in u.unquoted) + "]"
            if u.quoted_in_part
            else ""
        )
        for n, u in enumerate(unread, start=1)
    )
    opening = " or ".join(f"`{o}`" for o in coverage.openings)
    return [
        ProposalRefusal(
            RefusalKind.ITEM_SENTENCE_UNREAD,
            f"no criterion quotes {len(unread)} of the {len(coverage.sentences)} sentences of the "
            f"item after {opening}, and no gap does: {named}. Quote each word for word after "
            f"{opening}, in the observable of a criterion whose test fails where the sentence is "
            "false. A sentence saying that something stays as it is holds today too: quote it in "
            "a criterion whose other half fails today. Where no check can read a sentence, "
            "declare a gap that quotes it in its effect",
        )
    ]


def _goal_refusals(request: ChangeRequest, context: ProposalContext) -> list[ProposalRefusal]:
    """SIP-0113 §10t ruling 4: a goal the proposal means to move is one it was shown. Naming one
    that already passes is not refused; the ledger reads it as ``already passing`` (ruling 5)."""
    unknown = [g for g in dict.fromkeys(request.moves_goals) if g not in set(context.shown_goals)]
    if not unknown:
        return []
    return [
        ProposalRefusal(
            RefusalKind.UNKNOWN_GOAL,
            f"moves_goals names {', '.join(unknown)}, which is not the id of a goal this proposal "
            "was shown; name only goals its evidence lists",
        )
    ]


def _normalized(text: str) -> str:
    return " ".join(text.casefold().split()).strip(" .;:,")


def _goal_copy_refusals(request: ChangeRequest, context: ProposalContext) -> list[ProposalRefusal]:
    """SIP-0113 §10t ruling 7: a goal's statement copied into what every role reads (a PRD
    section, a criterion's statement or observable) would show the framing and build roles the
    held-out goal the proposal was shown. Each copy is refused by the goal's id and where it is,
    never by its text.

    A goal whose every sentence is one the request has to quote (SIP-0116 §17af) is passed over:
    the owner's goal set says those words to every role already, and refusing the quotation the
    other rail asks for would leave no request that passes both (§10am)."""
    asked = {_normalized(s) for s in context.coverage.sentences} if context.coverage else set()
    places = [(f"prd_delta {s.id}", s.text) for s in request.prd_delta] + [
        (f"criterion {c.id}", f"{c.statement} {c.observable}") for c in request.criteria
    ]
    refusals = []
    for goal_id, statement in context.shown_goal_statements:
        if all(_normalized(s) in asked for s in sentences_of(statement)):
            continue
        goal = _normalized(statement)
        copied = [where for where, text in places if goal and goal in _normalized(text)]
        if copied:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.GOAL_TEXT_COPIED,
                    f"{', '.join(copied)} repeats goal {goal_id}'s statement word for word; every "
                    "role reads them, and the goal is the evaluator's. State what your change "
                    "does in your own words",
                )
            )
    return refusals


def _undefined_key_refusals(request: ChangeRequest) -> list[ProposalRefusal]:
    """#2205: a key the interface manifest does not define is refused by name. The parser drops
    it silently, so the footprint would be derived from a manifest without it, and a change that
    lived only there (2.2's `messages:` under an endpoint) would derive no file to build it in."""

    refusals = []
    for op in request.manifest_delta:
        unknown = undefined_manifest_keys(str(op.target), op.definition)
        if unknown:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.UNDEFINED_KEY,
                    f"{op.op} {op.target} {op.key!r}: {', '.join(unknown)} "
                    f"{'is not a key' if len(unknown) == 1 else 'are not keys'} the interface "
                    "manifest defines, so the build would never see "
                    f"{'it' if len(unknown) == 1 else 'them'}. An {op.target} declares "
                    f"{', '.join(sorted(MANIFEST_ELEMENT_KEYS[str(op.target)]))}",
                )
            )
    return refusals


def _unbuildable_surface_refusals(
    request: ChangeRequest, baseline: str, candidate: str, footprint: tuple[str, ...]
) -> list[ProposalRefusal]:
    """#2205: an endpoint criterion whose serving file the delta leaves alone cannot be met. The
    build may write only inside the footprint (``write_authorization``, and the plan gate), so
    the criterion would fail whatever the build did. The serving file comes from the contract's
    own ``endpoint_owners``, the relation every repair aims by.

    Client-route criteria are not checked: a view's behaviour can be served by the endpoints it
    calls, so a view outside the footprint does not show the criterion unbuildable.

    Nor is an endpoint that declares an error code whose contract the delta changes (gap 3): the
    frozen error module renders that code's status and declared message, and the scaffold
    regenerates it from the candidate manifest, so the change is built outside the serving
    file."""

    before, after = InterfaceManifest.from_yaml(baseline), InterfaceManifest.from_yaml(candidate)
    owners = VerificationContract.from_dict(emit_contract_dict(after)).endpoint_owners()
    rewritten = _error_codes_changed(before, after)
    errors_of = {f"{ep.method} {ep.path}": set(ep.errors) for ep in after.api.endpoints}
    buildable = set(footprint_product_files(footprint))
    refusals = []
    for c in request.criteria:
        if c.surface_kind is not SurfaceKind.ENDPOINT:
            continue
        parsed = parse_method_path(c.surface)
        surface = f"{parsed[0]} {parsed[1]}" if parsed else ""
        if errors_of.get(surface, set()) & rewritten:
            continue
        owner = owners.get(surface)
        if owner and owner not in buildable:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.SURFACE_OUTSIDE_FOOTPRINT,
                    f"criterion {c.id}: {c.surface} is served by {owner}, which this delta "
                    "leaves unchanged, so the build may not touch it and the criterion cannot be "
                    "met. Declare the change in the manifest element that file is built from, or "
                    "propose the criterion with the change that does",
                )
            )
    return refusals


def _error_codes_changed(before: Any, after: Any) -> set[str]:
    """The error codes whose contract entry (status or declared message) differs between the two
    manifests, an added or removed code included."""

    def entries(manifest: Any) -> dict[str, tuple[int, str | None]]:
        contract = manifest.api.error_contract
        return {c.code: (c.http, c.message) for c in (contract.codes if contract else ())}

    old, new = entries(before), entries(after)
    return {code for code in old.keys() | new.keys() if old.get(code) != new.get(code)}


def _surface_refusals(request: ChangeRequest, candidate: str) -> list[ProposalRefusal]:
    """Each criterion's public surface must exist in the manifest the delta produces."""
    manifest = yaml.safe_load(candidate)
    endpoints = {
        f"{str(e.get('method', '')).upper()} {e.get('path')}"
        for e in (manifest.get("api") or {}).get("endpoints") or ()
    }
    routes = {r.get("path") for r in (manifest.get("frontend") or {}).get("routes") or ()}
    refusals = []
    for c in request.criteria:
        surfaces = endpoints if c.surface_kind is SurfaceKind.ENDPOINT else routes
        if c.surface not in surfaces:
            refusals.append(
                ProposalRefusal(
                    RefusalKind.UNKNOWN_SURFACE,
                    f"criterion {c.id}: no {c.surface_kind} {c.surface!r} in the manifest the "
                    "delta produces",
                )
            )
    return refusals
