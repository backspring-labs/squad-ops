"""The proposal run's one task: the strategy role proposes the next increment (SIP-0109 §9.1; #1706).

``strategy.propose_increment`` is the only task that authors a change request (§3: only the
strategy role proposes). It is shown the accepted manifest verbatim, the objective and its
allowed scope, and the criteria earlier increments froze; it emits ``change_request.yaml``; and
the rails (``squadops.campaigns.change_request.validate_proposal``) judge it inside the task. A
refusal returns every reason to the model for a revision, up to ``proposal_max_attempts``. A
proposal still refused after them fails the task, and the run's ordinary retry follows (§9.1:
then ``proposal_failed``). A refused proposal is never trimmed into an accepted one.

The proposal's context is persisted as the run's inputs (§9.1): the cycle's configuration
carries a ``campaign_proposal`` block holding the accepted manifest's text, with its artifact id
as provenance. The agent's container has no artifact vault — the first live proposal run
(``cyc_a06843b58e4f``, 2026-10-02) refused for exactly that — and the runtime resolves only a
run's own artifacts into task inputs, so the inputs carry the manifest itself.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING, Any

import yaml

from squadops.campaigns.change_request import (
    INCREMENT_REVIEW_FILENAME,
    PRODUCT_PROPOSAL_INPUT,
    SCENARIO_REVIEW_FILENAME,
    BacklogRail,
    IncrementBasis,
    ProductContext,
    ProposalContext,
    ProposalVerdict,
    increment_review,
    scenario_review,
    stored_change_request,
    validate_proposal,
)
from squadops.campaigns.criterion_placement import RunnerPlacement
from squadops.campaigns.item_coverage import ItemCoverage
from squadops.campaigns.prior_cycle import brief_lines
from squadops.campaigns.product_routes import (
    ACCEPTED_PAGES,
    inherited_inventory,
    page_inventory,
)
from squadops.campaigns.proposed_behaviours import proposal_lines
from squadops.campaigns.unapproved_proposals import unapproved_lines
from squadops.capabilities.handlers._plan_authoring import (
    CallFailed,
    NothingWritten,
    retry_yaml_call,
)
from squadops.capabilities.handlers.base import HandlerEvidence, HandlerResult
from squadops.capabilities.handlers.context_sections import instruction_sections
from squadops.capabilities.handlers.item_sentences import item_coverage, item_sentences_section
from squadops.capabilities.handlers.planning.base import _PlanningTaskHandler
from squadops.outcomes.proposal_evidence import (
    PROPOSAL_EVIDENCE_INPUT,
    accepted_prd_lines,
    goal_lines,
    quality_lines,
    shown_goal_ids,
    shown_goal_statements,
)
from squadops.projects.derived_profile import SURFACES
from squadops.remote_execution.place_map import (
    MapView,
    PlaceMap,
    PlaceMapError,
    map_view,
    state_lines,
)
from squadops.remote_execution.scenario import ScenarioVocabulary
from squadops.stacks.scaffold import InterfaceManifest, frozen_conventions_for
from squadops.tasks.task_types import TaskType

if TYPE_CHECKING:
    from squadops.capabilities.handlers.context import ExecutionContext

logger = logging.getLogger(__name__)

CHANGE_REQUEST_FILENAME = "change_request.yaml"
CHANGE_REQUEST_ARTIFACT_TYPE = "change_request"

#: The authoring stages' shared default: the manifest author spends the same two attempts when a
#: profile configures neither.
_PROPOSAL_MAX_ATTEMPTS_DEFAULT = 2


class ProposalContextMissing(ValueError):
    """The cycle's configuration does not carry the campaign's proposal context."""


def proposal_context_from(
    resolved_config: dict,
    baseline_manifest: str,
    *,
    shown_goals: tuple[str, ...],
    shown_goal_statements: tuple[tuple[str, str], ...],
    product: dict | None = None,
    coverage: ItemCoverage | None = None,
) -> ProposalContext:
    """The rails' context from the cycle's ``campaign_proposal`` block and the fetched manifest,
    and the goals the task's evidence showed it (SIP-0113 §4.5), which its ``moves_goals`` may
    name.

    On a campaign branch (§24bv point 5) there is no manifest: the rails read the product's
    surfaces and runners from ``product``, the ``product_proposal`` input its run composed. A
    branch proposal without it is refused, never read as a sample application's."""
    block = resolved_config.get("campaign_proposal")
    if not isinstance(block, dict):
        raise ProposalContextMissing(
            "the cycle carries no campaign_proposal block: a proposal run is launched by a "
            "campaign, which names the accepted tree and the objective it proposes against"
        )
    try:
        basis = IncrementBasis(str(block.get("basis") or IncrementBasis.MANIFEST))
    except ValueError as e:
        raise ProposalContextMissing(f"campaign_proposal names an unknown basis: {e}") from e
    if basis.has_manifest and not baseline_manifest.strip():
        raise ProposalContextMissing(
            "campaign_proposal carries no baseline_manifest: the accepted manifest is the run's "
            "input (§9.1), persisted with it, not fetched"
        )
    if not basis.has_manifest and not isinstance(product, dict):
        raise ProposalContextMissing(
            f"the proposal is on a campaign branch and was given no {PRODUCT_PROPOSAL_INPUT}: "
            "the product's head, profile and requirements are the run's input (§24bv point 5)"
        )
    if isinstance(product, dict) and ("requirements" in product) == ("goals" in product):
        raise ProposalContextMissing(
            f"the {PRODUCT_PROPOSAL_INPUT} input carries "
            + ("both requirements and goals" if "goals" in product else "no requirements")
            + ": a repository-backed proposal reads its requirements source or its goal set, "
            "exactly one (SIP-0115 §5.1)"
        )
    try:
        objective = block["objective"]
        return ProposalContext(
            proposal_id=str(block["proposal_id"]),
            version=int(block["version"]),
            baseline_tree=str(block["baseline_tree"]),
            baseline_manifest=baseline_manifest,
            expected_stack=str(resolved_config.get("build_profile") or ""),
            allowed_scope=tuple(str(s) for s in objective["allowed_scope"]),
            prior_criteria=tuple(str(c) for c in block.get("prior_criteria") or ()),
            shown_goals=shown_goals,
            shown_goal_statements=shown_goal_statements,
            product=None
            if basis.has_manifest
            else product_context(
                product or {},
                block.get(ACCEPTED_PAGES),
                required=True,
                # §24fa: both keys required and read as what they are, so a block launched
                # before it, or one whose pages are null, is refused and never read as empty.
                inherited_pages=inherited_inventory(block)[0],
            ),
            backlog=backlog_rail((product or {}).get("goals")),
            coverage=coverage,
        )
    except (KeyError, TypeError, ValueError) as e:
        raise ProposalContextMissing(f"campaign_proposal is incomplete: {e!r}") from e


def _product_paths(inputs: dict[str, Any]) -> list[str] | None:
    """#3181: every path at the head the proposal was shown (its ``source_repository`` view),
    or ``None`` for a proposal shown no tree."""
    repository = inputs.get("source_repository")
    if not isinstance(repository, dict) or not isinstance(repository.get("paths"), list):
        return None
    return [str(p) for p in repository["paths"]]


def _backlog_item(inputs: dict[str, Any], request: Any) -> dict[str, Any] | None:
    """The goal set's backlog item the request names, as its proposal was shown it, or ``None``
    on a Campaign without a goal set (§24ek)."""
    goals = (inputs.get(PRODUCT_PROPOSAL_INPUT) or {}).get("goals") or {}
    return next(
        (i for i in goals.get("backlog") or () if i.get("id") == request.backlog_item), None
    )


def product_context(
    product: dict,
    accepted_pages: Any = None,
    *,
    required: bool = False,
    inherited_pages: Mapping[str, tuple[str, ...]] | None = None,
) -> ProductContext:
    """The rails' reading of a ``product_proposal`` input: each public surface as ``(kind,
    value)``, each runner's placement, and the client routes acceptance already judges (§24cp).
    An input composed before §24cp names no routes, so every page criterion reads as adding one,
    and must name its anchor: stricter, never looser.

    ``accepted_pages`` is the inventory the launch block pinned (§24dq): the pages earlier
    increments added, each judged by the anchor it was accepted with. ``required``: the block is a
    repository-backed increment's, which carries one since §24dr item 4, so a block without it was
    launched by a runtime-api from before §24dq, and is refused rather than read as empty.

    Raises:
        ValueError: A page of the inventory names no route or no anchor, or a ``required`` one is
            absent (``product_routes.page_inventory``)."""
    profile = product["profile"]
    # #3044: present only where the cycle's operation supplier keeps a vocabulary. Without one, a
    # scenario criterion is refused as unverifiable: stricter, never looser.
    vocabulary = (
        ScenarioVocabulary.from_document(product["scenario_vocabulary"])
        if "scenario_vocabulary" in product
        else None
    )
    return ProductContext(
        surfaces=tuple(
            (str(s["kind"]), _surface_value(s)) for s in profile.get("public_surfaces") or ()
        ),
        placements=tuple(RunnerPlacement.from_dict(p) for p in profile.get("placements") or ()),
        test_files=tuple(str(g) for g in profile.get("test_files") or ()),
        # SIP-0112 H.35 (#3155): absent from an input composed before it, or for a product
        # that reserves none; then nothing is reserved, as before.
        reserved_paths=tuple(str(e) for e in profile.get("reserved_paths") or ()),
        judged_routes=tuple(str(r) for r in profile.get("client_routes") or ()),
        route_anchors=_route_anchors(product.get("approved_manifest")),
        accepted_pages=tuple(page_inventory(accepted_pages, required=required).items()),
        inherited_pages=tuple((inherited_pages or {}).items()),
        scenario_vocabulary=vocabulary,
        place_map=_place_map(product, vocabulary),
    )


def _place_map(product: dict, vocabulary: ScenarioVocabulary | None) -> PlaceMap | None:
    """SIP-0117 R5.39 (#3332): the place's map the input carries, read on the tree the proposal
    changes by the reader that runs its scenarios, or ``None`` when it carries none.

    Raises:
        ValueError: The map can't be read, was read on another tree, or by another reader than
            the cycle's scenarios are run by (``PlaceMapError``); or the input carries a map and no
            scenario reader to run what it maps."""
    if "place_map" not in product:
        return None
    if vocabulary is None:
        raise PlaceMapError(
            "the proposal's input carries a place map, and no scenario reader's vocabulary: "
            "nothing could run a scenario against it"
        )
    tree = str((product.get("head") or {}).get("tree") or "")
    return PlaceMap.from_document(product["place_map"]).require_current(tree, vocabulary.reader)


def backlog_rail(goals: Any) -> BacklogRail | None:
    """The one-item rail's reading of a goal-set Campaign's ``goals`` input (SIP-0115 §5.3): the
    revision the proposal read, the next item, each item's status. ``None`` for every other."""
    if not isinstance(goals, dict):
        return None
    return BacklogRail(
        revision=int(goals["revision"]),
        next_item=goals.get("next_item"),
        statuses=tuple((str(i["id"]), str(i["status"])) for i in goals.get("backlog") or ()),
    )


def _route_anchors(approved: Any) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """§24cp: each route of the approved manifest the product was initialized from, with the test
    ids its view carries, as acceptance reads them (``increment_tree.declared_routes``). A product
    initialized from none has none. Nor does one whose manifest acceptance can't read: acceptance
    then blocks every pinned route, naming it (``product_routes.NO_MANIFEST``), and reads no
    anchor of it, so there's none to hold an added page against beyond the request's own."""
    if not isinstance(approved, dict):
        return ()
    # deferred (cycle): campaigns.increment_tree imports this module at load
    from squadops.campaigns.increment_tree import declared_routes

    try:
        manifest = InterfaceManifest.from_yaml(str(approved.get("content") or ""))
    except (ValueError, TypeError, KeyError, yaml.YAMLError):
        return ()
    return tuple(declared_routes(manifest).items())


#: SIP-0113 §4.5 (§10t step 4): what the proposal is shown of its accepted tree's outcomes, each
#: part in its own asset, by the request template's variable. A part with nothing in it renders none.
_EVIDENCE_SECTIONS = (
    ("goals", "request.proposal_outcome_goals", "goal_lines", goal_lines, "outcome_goals_section"),
    (
        "quality",
        "request.proposal_quality_moves",
        "quality_lines",
        quality_lines,
        "quality_moves_section",
    ),
    (
        "accepted_prd",
        "request.proposal_accepted_prd",
        "accepted_prd_lines",
        accepted_prd_lines,
        "accepted_prd_section",
    ),
)


async def _evidence_sections(renderer: Any, evidence: dict[str, Any]) -> dict[str, str]:
    """Each part's section, set apart as the template's other spliced sections are: the renderer
    strips an asset's edges, and the template places these side by side."""
    out: dict[str, str] = {}
    for key, template_id, variable, lines, section in _EVIDENCE_SECTIONS:
        if evidence.get(key):
            rendered = await renderer.render(template_id, {variable: lines(evidence)})
            out[section] = "\n\n" + rendered.content.strip("\n") + "\n"
    return out


async def _context_sections(
    renderer: Any, inputs: dict[str, Any], block: dict[str, Any], proposal_context: ProposalContext
) -> dict[str, str]:
    """The proposal request's optional sections, each rendered through its own managed asset
    (#448), keyed by the request template's variable. Absent context renders no section."""
    out: dict[str, str] = {}
    conventions = frozen_conventions_for(proposal_context.expected_stack)
    if conventions:
        # #1962: what the stack's frozen bytes decide. Shakeout 9's first proposal asserted
        # an optional field absent against a frozen null (#1948), and the 2.0 set's asserted
        # name trimming the frozen request models already did; each cost a revision round.
        sections = [
            (
                await renderer.render(f"request.proposal_convention_{c.kind.value}", dict(c.values))
            ).content
            for c in conventions
        ]
        section = await renderer.render(
            "request.proposal_frozen_conventions",
            {"convention_sections": "\n\n".join(sections)},
        )
        out["frozen_conventions_section"] = section.content
    prd = str(inputs.get("prd") or "").strip()
    if prd:
        # The objective points into the product's requirements (its expansion scope, say);
        # the model is shown them rather than asked to recall them.
        section = await renderer.render("request.proposal_prd_section", {"prd": prd})
        out["prd_section"] = section.content
    out.update(await _evidence_sections(renderer, inputs.get(PROPOSAL_EVIDENCE_INPUT) or {}))
    note = str(block.get("supervisor_note") or "").strip()
    if note:
        # SIP-0109 §9.2: a revision run is shown the note and the version it revises.
        section = await renderer.render(
            "request.proposal_supervisor_revision",
            {
                "prior_version": str(proposal_context.version - 1),
                "supervisor_note": note,
                "prior_change_request": str(block.get("prior_change_request") or "").strip(),
            },
        )
        out["supervisor_note_section"] = section.content
    unapproved = block.get("unapproved_proposals") or []
    if unapproved:
        # #2593: a fresh proposal is shown each proposal the campaign never approved, with the
        # ruling's reason, as a revision is shown its note.
        section = await renderer.render(
            "request.proposal_unapproved_proposals",
            {"unapproved_lines": unapproved_lines(unapproved)},
        )
        out["unapproved_proposals_section"] = section.content
    proposed = block.get("qa_proposed_behaviours") or []
    if proposed:
        # #1884: what the last increment's qa author proposed instead of testing.

        section = await renderer.render(
            "request.proposal_qa_proposed_behaviours",
            {"proposed_lines": proposal_lines(proposed)},
        )
        out["qa_proposed_behaviours_section"] = section.content
    brief = block.get("abandoned_increment")
    abandoned = brief_lines(brief)
    if abandoned:
        # SIP-0109 §7, row 13 (#1692): a fresh proposal is shown why the last increment was
        # abandoned, so it does not propose the same failure again unchanged. §24dz, row 20: one
        # a skill stopped is shown as stopped, with the skill's line, since nothing was built.
        stopped = isinstance(brief, dict) and bool(brief.get("skill_stop"))
        section = await renderer.render(
            "request.proposal_stopped_by_skill"
            if stopped
            else "request.proposal_abandoned_increment",
            {"brief_lines": abandoned},
        )
        out["abandoned_increment_section"] = section.content
    return out


class StrategyProposeIncrementHandler(_PlanningTaskHandler):
    """Proposal handler: author the typed change request for the next increment."""

    _handler_name = "strategy_propose_increment_handler"
    _task_type = TaskType.STRATEGY_PROPOSE_INCREMENT
    _role = "strat"
    _artifact_name = CHANGE_REQUEST_FILENAME
    _request_template_id = "request.strategy_propose_increment"

    async def handle(self, context: ExecutionContext, inputs: dict[str, Any]) -> HandlerResult:

        start_time = time.perf_counter()
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return self._failure(
                start_time, inputs, f"{self._handler_name} requires request_renderer"
            )
        resolved_config = inputs.get("resolved_config") or {}
        block = resolved_config.get("campaign_proposal") or {}
        product = inputs.get(PRODUCT_PROPOSAL_INPUT)
        try:
            proposal_context = proposal_context_from(
                resolved_config,
                str(block.get("baseline_manifest") or ""),
                shown_goals=shown_goal_ids(inputs.get(PROPOSAL_EVIDENCE_INPUT)),
                shown_goal_statements=shown_goal_statements(inputs.get(PROPOSAL_EVIDENCE_INPUT)),
                product=product if isinstance(product, dict) else None,
                coverage=item_coverage(inputs),
            )
        except ProposalContextMissing as e:
            return self._failure(start_time, inputs, str(e))

        variables = _render_variables(block, proposal_context)
        variables.update(await _context_sections(renderer, inputs, block, proposal_context))
        template_id = self._request_template_id
        if proposal_context.product is not None:
            # §24bv point 5: the product's head, tree, profile, verification and requirements,
            # in place of the accepted manifest.
            assert isinstance(product, dict)
            variables.pop("baseline_manifest")
            variables.update(await product_sections(renderer, inputs, product))
            # SIP-0116 §17ag (#3482): the sentences its skills hold it to, as the rails read them.
            variables["item_sentences_section"] = await item_sentences_section(renderer, inputs)
            template_id = PRODUCT_REQUEST_TEMPLATE
        # SIP-0110 §0.9: the lessons approved for this task, in a slot of their own, apart from a
        # revision's note (SIP-0109 §9.2).
        # SIP-0110 Appendix A §3.6 (#2178), SIP-0116 §7: this task's instructions, its project's
        # and its skills, before the lessons.
        variables.update(await instruction_sections(renderer, inputs))
        rendered = await renderer.render(template_id, variables)
        assembled = context.ports.prompt_service.assemble(
            role=context.role_id,  # SIP-0108 §10m: the identity layer is what the process IS
            hook="agent_start",
            task_type=self._task_type,
        )

        verdicts: list[ProposalVerdict] = []

        async def parse_and_validate(text: str | None) -> tuple[Any, str | None]:
            if not text or not text.strip():
                return None, (
                    f"No `{CHANGE_REQUEST_FILENAME}` block was found in your response. Emit "
                    "exactly one fenced block whose header carries that filename."
                )
            try:
                authored = yaml.safe_load(text)
            except yaml.YAMLError as e:
                return None, f"`{CHANGE_REQUEST_FILENAME}` is not valid YAML: {e}"
            verdict = validate_proposal(authored, proposal_context)
            verdicts.append(verdict)
            if verdict.accepted:
                return verdict, None
            feedback = await renderer.render(
                "request.change_request_revision_feedback",
                {"refusals": "\n".join(f"- [{r.kind}] {r.detail}" for r in verdict.refusals)},
            )
            return None, feedback.content

        ask = partial(self._llm_call, context, inputs=inputs, started=start_time)

        async def call(
            messages: list[Any],
            chat_kwargs: dict[str, Any],
            *,
            shape_label: str,
            attempt: int,
        ) -> tuple[Any, str]:
            """One answer. #3605: a declared fault acts on the task's first answer only, before
            the rails read it; the revision the rails' refusal buys is asked for clean, because
            that recovery is what the diagnostic watches. A cycle declares none but a
            diagnostic's."""
            if attempt == 1:
                return await ask(
                    messages,
                    chat_kwargs,
                    shape_label=shape_label,
                    attempt=attempt,
                    apply_fault=True,
                    fault_config=resolved_config,
                )
            return await ask(messages, chat_kwargs, shape_label=shape_label, attempt=attempt)

        accepted, _last_yaml, last_error = await retry_yaml_call(
            call=call,
            chat_kwargs=self._build_chat_kwargs(inputs),
            system_prompt=assembled.content,
            user_prompt=rendered.content,
            parse_and_validate=parse_and_validate,
            max_attempts=int(
                resolved_config.get("proposal_max_attempts", _PROPOSAL_MAX_ATTEMPTS_DEFAULT)
            ),
            handler_name=self._handler_name,
        )
        if accepted is None:
            if isinstance(last_error, NothingWritten | CallFailed):
                # #3494, #3695: the run ended on answers with nothing in them, or on a call that
                # was never answered, whatever an earlier attempt was refused for.
                return self._failure(start_time, inputs, f"no proposal was written: {last_error}")
            refused = verdicts[-1].refusals if verdicts else ()
            reasons = "; ".join(f"[{r.kind}] {r.detail}" for r in refused) or last_error
            return self._failure(
                start_time,
                inputs,
                f"the proposal was refused after its revision budget (§9.1): {reasons}",
            )
        return self._success(
            start_time, inputs, accepted, assembled, rendered, proposal_context.product
        )

    def _success(
        self,
        start_time: float,
        inputs: dict[str, Any],
        verdict: ProposalVerdict,
        assembled: Any,
        rendered: Any,
        product: ProductContext | None,
    ) -> HandlerResult:
        request = verdict.change_request
        assert request is not None  # an accepted verdict carries its request
        document = stored_change_request(request)
        outputs: dict[str, Any] = {
            "summary": (
                f"[{self._role}] proposed {request.proposal_id} v{request.version} "
                f"({request.kind}, {len(request.criteria)} criteria, "
                f"{len(request.footprint)} footprint entries) — hash {request.content_hash[:12]}"
            ),
            "role": self._role,
            "artifacts": [
                {
                    "name": CHANGE_REQUEST_FILENAME,
                    "content": document,
                    "media_type": "text/yaml",
                    "type": CHANGE_REQUEST_ARTIFACT_TYPE,
                },
                # #3044: what each scenario observes, for whoever rules on the increment.
                *(
                    [
                        {
                            "name": SCENARIO_REVIEW_FILENAME,
                            "content": review,
                            "media_type": "text/markdown",
                            "type": "document",
                        }
                    ]
                    if (review := scenario_review(request, product))
                    else []
                ),
                # §24ek (#3335): the main outcome first, then each gap the approval accepts.
                *(
                    [
                        {
                            "name": INCREMENT_REVIEW_FILENAME,
                            "content": outcome,
                            "media_type": "text/markdown",
                            "type": "document",
                        }
                    ]
                    if (
                        outcome := increment_review(
                            request, _backlog_item(inputs, request), _product_paths(inputs)
                        )
                    )
                    else []
                ),
            ],
            "change_request": {
                "proposal_id": request.proposal_id,
                "version": request.version,
                "content_hash": request.content_hash,
                "baseline_tree": request.baseline_tree,
            },
            "prompt_provenance": {
                "system_prompt_bundle_hash": assembled.assembly_hash,
                "request_template_id": rendered.template_id,
                "request_template_version": rendered.template_version,
                "request_render_hash": rendered.render_hash,
                "prompt_environment": "production",
            },
        }
        return HandlerResult(
            success=True,
            outputs=outputs,
            _evidence=HandlerEvidence.create(
                handler_name=self._handler_name,
                task_type=self._task_type,
                duration_ms=(time.perf_counter() - start_time) * 1000,
                inputs_hash=self._hash_dict(inputs),
                outputs_hash=self._hash_dict(outputs),
            ),
        )

    def _failure(self, start_time: float, inputs: dict[str, Any], error: str) -> HandlerResult:
        logger.warning("%s: %s", self._handler_name, error)
        return HandlerResult(
            success=False,
            outputs={},
            _evidence=HandlerEvidence.create(
                handler_name=self._handler_name,
                task_type=self._task_type,
                duration_ms=(time.perf_counter() - start_time) * 1000,
                inputs_hash=self._hash_dict(inputs),
            ),
            error=error,
        )


#: §24bv point 5: the request a repository-backed Project's proposal is sent, in place of
#: ``request.strategy_propose_increment``'s manifest.
PRODUCT_REQUEST_TEMPLATE = "request.strategy_propose_product_increment"


async def product_sections(
    renderer: Any, inputs: dict[str, Any], product: dict[str, Any]
) -> dict[str, str]:
    """The product's parts of the request (§24bv point 5), each through its own managed asset
    (#448), keyed by the product template's variables. The lines are data; the prose is the
    assets'."""
    profile = product["profile"]
    verification = product["previous_verification"]
    profile_variables = {
        "surface_lines": "\n".join(_surface_line(s) for s in profile.get("public_surfaces") or ())
        or "- none: the product declares no start, command or package",
        "placement_lines": "\n".join(_placement_line(p) for p in profile.get("placements") or ())
        or "- none: the product declares no test runner",
    }
    judged = [f"- `{r}`" for r in profile.get("client_routes") or []]
    # SIP-0109 §24dq: and each page an earlier increment added, with the ids it was accepted by.
    earlier = page_inventory(
        ((inputs.get("resolved_config") or {}).get("campaign_proposal") or {}).get(ACCEPTED_PAGES)
    )
    judged += [
        f"- `{r}`, added by an earlier increment: its page carries "
        + ", ".join(f"`{t}`" for t in ids)
        for r, ids in earlier.items()
        if r not in (profile.get("client_routes") or [])
    ]
    if judged:
        # SIP-0109 §24cp: a page criterion on one of these names no anchor; on any other, one.
        rendered = await renderer.render(
            "request.proposal_judged_routes", {"route_lines": "\n".join(judged)}
        )
        profile_variables["judged_routes_section"] = rendered.content
    # SIP-0109 §24fa (#2997): and each page another Campaign added, whose ids are taken and whose
    # route acceptance doesn't pin. One the Campaign's own inventory names is listed above.
    inherited, unrecorded = inherited_inventory(
        (inputs.get("resolved_config") or {}).get("campaign_proposal") or {}
    )
    inherited_lines = [
        f"- `{r}`: its page carries " + ", ".join(f"`{t}`" for t in ids)
        for r, ids in inherited.items()
        if r not in earlier and r not in (profile.get("client_routes") or [])
    ]
    if inherited_lines or unrecorded:
        variables = {"page_lines": "\n".join(inherited_lines) or "- none recorded"}
        if unrecorded:
            # Promotions from before pages were recorded: the list may be short, and says so.
            incomplete = await renderer.render(
                "request.proposal_inherited_pages_incomplete",
                {"unrecorded_count": str(unrecorded)},
            )
            variables["incomplete_section"] = incomplete.content
        rendered = await renderer.render("request.proposal_inherited_pages", variables)
        profile_variables["inherited_pages_section"] = rendered.content
    gaps = profile.get("gaps") or []
    if gaps:
        lines = "\n".join(
            f"- {g['id']}"
            + (f" ({g['subject']})" if g.get("subject") else "")
            + f", on `{', '.join(g['paths'])}`: {g['reason']}"
            for g in gaps
        )
        rendered = await renderer.render("request.proposal_product_gaps", {"gap_lines": lines})
        profile_variables["gaps_section"] = rendered.content
    reserved = profile.get("reserved_paths") or []
    if reserved:
        # SIP-0112 H.35 (#3155): shown before the rails refuse a footprint that names one.
        rendered = await renderer.render(
            "request.proposal_reserved_paths",
            {"reserved_lines": "\n".join(f"- `{entry}`" for entry in reserved)},
        )
        # On the gaps' own line in the template, so a product that reserves nothing renders the
        # request it always did, to the byte. Its paragraph break is carried here.
        profile_variables["reserved_paths_section"] = "\n\n" + rendered.content.strip("\n")
    head = str(product["head"]["commit"])
    approved = product.get("approved_manifest")
    sections: dict[str, str] = {}
    if approved:
        # §24bv point 5: a greenfield product's approved manifest (SIP-0112 H.1), beside the rest.
        rendered = await renderer.render(
            "request.proposal_approved_manifest",
            {
                "stack": str(approved["stack"]),
                "commit": str(approved["commit"]),
                "manifest": str(approved["content"]).strip(),
            },
        )
        sections["approved_manifest_section"] = rendered.content
    if "place_map" in product:
        # SIP-0117 R5.39 (#3332): on the tree's own line in the template, so a product given no
        # map renders the request it always did, to the byte. Its paragraph break is carried here.
        place_map = PlaceMap.from_document(product["place_map"])
        # Part 3: a whole place's map is far past a request's room, so the proposer is shown a
        # selection, told what it leaves out. The check still reads the whole map.
        view = map_view(place_map)
        rendered = await renderer.render(
            "request.proposal_place_map",
            {
                "baseline_tree": place_map.baseline_tree,
                "reader": place_map.reader,
                "state_lines": "\n".join(state_lines(place_map)),
                "instance_lines": "\n".join(view.instance_lines) or "- none",
                "value_lines": "\n".join(view.value_lines) or "- none",
                "reads_as_section": _reads_as_section(place_map),
                "omitted_section": _omitted_section(view),
            },
        )
        sections["place_map_section"] = "\n\n" + rendered.content.strip("\n")
    return {
        **sections,
        "head_commit": head,
        "product_tree_section": await _tree_section(renderer, inputs, head),
        "product_profile_section": (
            await renderer.render("request.proposal_product_profile", profile_variables)
        ).content,
        "previous_verification_section": (
            await renderer.render(
                "request.proposal_previous_verification",
                {
                    "verification_source": str(verification["source"]),
                    "verification_commit": str(verification["commit"]),
                    "check_lines": "\n".join(
                        _check_line(c) for c in verification.get("checks") or ()
                    )
                    or "- no check ran",
                },
            )
        ).content,
        **await _source_section(renderer, product),
    }


def _reads_as_section(place_map: PlaceMap) -> str:
    """#3480 (SIP-0117 R5.61): each observation the map's reader says reads a value listed under
    another, as data for the map's asset: nothing for a reader that declares none. The proposer
    is told before it writes what the seam's check would otherwise return to it."""
    if not place_map.reads_as:
        return ""
    lines = [
        f"- `{r.kind}`"
        + (" with " + ", ".join(f"`{k}: {v}`" for k, v in r.arguments) if r.arguments else "")
        + f" reads what is listed as `{r.value_kind}`"
        + (f" `{r.value_name}`" if r.value_name else "")
        for r in place_map.reads_as
    ]
    return (
        "\n\n**Read by another observation.** Each of these reads a value listed above, at the "
        "path it names. Where the map lists no such value at a path, there is nothing for it to "
        "read there, and a scenario that asks is refused, told which paths under it hold one:"
        "\n\n" + "\n".join(lines)
    )


def _omitted_section(view: MapView) -> str:
    """What the view of the place's map leaves out, as data for its asset: nothing for a map
    shown whole."""
    if not view.omitted_lines:
        return ""
    return (
        f"\n\n**What this selection leaves out:** {view.omitted_instances} instances and "
        f"{view.omitted_values} values, counted below by the container that holds them. The check "
        "reads the whole map, so a path this selection doesn't list may still be there:\n\n"
        + "\n".join(view.omitted_lines)
    )


async def _source_section(renderer: Any, product: dict[str, Any]) -> dict[str, str]:
    """The product's requirements as the proposal is shown them: its goal set (SIP-0115 §5.2), or
    its requirements source (§24bv point 5), whichever the Campaign names."""
    goals = product.get("goals")
    if goals is not None:
        return {"goal_set_section": await goal_set_section(renderer, goals)}
    requirements = product["requirements"]
    rendered = await renderer.render(
        "request.proposal_requirements_source",
        {
            "requirements_ref": str(requirements["ref"]),
            "requirements": str(requirements["content"]).strip(),
        },
    )
    return {"requirements_section": rendered.content}


async def goal_set_section(renderer: Any, goals: dict[str, Any]) -> str:
    """SIP-0115 §5.2: the goal, its expected results, the constraints and out of scope, and the
    backlog with each item's status in this Campaign and why any was abandoned, then the next item
    the proposal must name. The lines are data; the prose is the assets'."""
    results = {str(r["id"]): r for r in goals.get("expected_results") or ()}
    following = next(
        (i for i in goals.get("backlog") or () if i["id"] == goals.get("next_item")), None
    )
    next_section = ""
    if following is not None:
        next_section = (
            await renderer.render(
                "request.proposal_next_backlog_item",
                {
                    "item_id": str(following["id"]),
                    "item_title": str(following["title"]),
                    "item_description": str(following.get("description") or "").strip(),
                    "serves_lines": "\n".join(
                        _result_line(results[s]) if s in results else f"- `{s}`"
                        for s in following.get("serves") or ()
                    ),
                },
            )
        ).content
    readings_section = ""
    readings = goals.get("latest_readings") or ()
    if readings:
        # §24dk: the product's own measure of the last accepted increment, as it was read.
        readings_section = (
            await renderer.render(
                "request.proposal_latest_readings",
                {"reading_lines": "\n".join(f"- {r}" for r in readings)},
            )
        ).content
    assessments_section = ""
    assessments = goals.get("assessments") or ()
    if assessments:
        # #2954: the operator's latest assessment of each expected result, with its standing.
        assessments_section = (
            await renderer.render(
                "request.proposal_latest_assessments",
                {"assessment_lines": "\n".join(f"- {a}" for a in assessments)},
            )
        ).content
    rendered = await renderer.render(
        "request.proposal_goal_set",
        {
            "revision": str(goals["revision"]),
            "goal": str(goals["goal"]),
            "expected_result_lines": "\n".join(_result_line(r) for r in results.values())
            or "- none written",
            "constraint_lines": "\n".join(f"- {c}" for c in goals.get("constraints") or ())
            or "- none",
            "out_of_scope_lines": "\n".join(f"- {c}" for c in goals.get("out_of_scope") or ())
            or "- none",
            "backlog_lines": "\n".join(
                _backlog_line(n, i) for n, i in enumerate(goals.get("backlog") or (), start=1)
            )
            or "- empty",
            "latest_readings_section": readings_section,
            "latest_assessments_section": assessments_section,
            "next_item_section": next_section,
        },
    )
    return rendered.content


def _result_line(result: dict[str, Any]) -> str:
    surface = result.get("surface") or {}
    where = (
        f"not observed: {surface.get('reason')}"
        if surface.get("kind") == "none"
        else f"{surface.get('kind')} `{surface.get('ref')}`"
    )
    return f"- `{result['id']}`: {result['statement']} ({where})"


def _backlog_line(n: int, item: dict[str, Any]) -> str:
    line = f"{n}. `{item['id']}` {item['title']}: **{item['status']}**"
    line += f" (serves {', '.join(item.get('serves') or ())})"
    if item.get("reason"):
        line += f". {item['reason']}"
    return line


async def _tree_section(renderer: Any, inputs: dict[str, Any], head: str) -> str:
    """The head's tree, from the task's bounded ``source_repository`` view (SIP-0112 E.4.3): its
    map and the product's own instruction files. Not the view's whole appendix, which tells a
    build task how to emit files: the proposal emits none. ``""`` for a task given no view."""
    repository = inputs.get("source_repository")
    if not isinstance(repository, dict):
        return ""
    variables = {"head_commit": head, "repository_map": str(repository["map"])}
    instructions = repository.get("instructions") or {}
    if instructions:
        files = "\n\n".join(f"**{p}:**\n```\n{c}\n```" for p, c in instructions.items())
        block = await renderer.render(
            "request.source_repository_instructions_block", {"files": files}
        )
        variables["instructions"] = block.content
    return (await renderer.render("request.proposal_product_tree", variables)).content


def _surface_value(surface: dict) -> str:
    """A contract 8 surface's one value (``SURFACES``): its URL, its argv joined, or its name."""
    value = surface.get(SURFACES.get(str(surface["kind"]), "url"))
    return " ".join(str(a) for a in value) if isinstance(value, list) else str(value)


def _surface_line(surface: dict) -> str:
    return f"- {surface['kind']}: `{_surface_value(surface)}`"


def _placement_line(placement: dict) -> str:
    covers = ", ".join(f"`{c}`" for c in placement.get("covers") or ())
    if placement.get("template"):
        return (
            f"- `{placement['runner']}` tests {covers}: a criterion's test is placed at "
            f"`{placement['template']}`"
        )
    return f"- `{placement['runner']}` tests {covers}: hosts no criterion ({placement['refused']})"


def _check_line(check: dict) -> str:
    line = f"- `{check['id']}`: {check['result']}"
    if check.get("reason"):
        line += f" ({check['reason']})"
    findings = check.get("findings")
    if findings:
        keys = ", ".join(f"`{k}`" for k in findings["keys"])
        more = findings["count"] - len(findings["keys"])
        line += f"; {findings['count']} finding keys: {keys}" + (
            f" and {more} more" if more else ""
        )
    return line


def _render_variables(block: dict, context: ProposalContext) -> dict[str, str]:
    objective = block.get("objective") or {}
    variables = {
        "objective_statement": str(objective.get("statement", "")),
        "objective_measurement": str(objective.get("measurement", "")),
        "allowed_scope_lines": "\n".join(f"- `{s}`" for s in context.allowed_scope),
        "baseline_manifest": context.baseline_manifest.strip(),
        "prior_criteria_lines": (
            "\n".join(_frozen_line(c) for c in _frozen(block, context))
            or "- none yet: this is the first increment after calibration"
        ),
    }
    return variables


def _frozen(block: dict, context: ProposalContext) -> list[dict]:
    """Each frozen criterion's record, or its id alone where the block carries no records."""
    records = [c for c in block.get("frozen_criteria") or () if isinstance(c, dict)]
    return records or [{"criterion_id": c} for c in context.prior_criteria]


def _frozen_line(criterion: dict) -> str:
    """A frozen criterion as the proposal sees it: what it asserts, where (#1938). An id alone
    told the strategy role "do not break T3" without saying T3 was the feature it then
    re-proposed. A record frozen before statements were kept shows its id only."""
    line = f"- `{criterion['criterion_id']}`"
    statement = str(criterion.get("statement") or "").strip()
    if not statement:
        return line
    surface = str(criterion.get("surface") or "").strip()
    return f"{line}: {statement}" + (f" (on `{surface}`)" if surface else "")
