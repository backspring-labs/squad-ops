"""
Cycle Create Preflight — pure create-time decisions (SIP-0095).

A deterministic validation gate applied *before* a cycle is persisted or
dispatched. Each check is a pure function over the resolved squad-profile snapshot
and the requested workloads; it returns a :class:`PreflightDecision` aggregating
``block`` and ``warning`` findings. The route calls :func:`combine` over the
checks: **if any check blocks, the cycle is rejected — even if other checks are
unverifiable; warnings ride alongside but do not alter the rejection** (SIP §6).

Pure by design (mirrors ``runtime.recruitment.reserve_buffer_decision``): callers
fetch the I/O (the profile snapshot, the backend's pulled-model list) and pass it
in, so the decisions stay unit-testable and this module imports no adapters (D26).

This module holds both halves so they share ``combine`` and the
``Finding``/``PreflightDecision`` shapes: the **capability** half
(:func:`required_roles_decision`, Macbook lane) and the **model-availability**
half (:func:`model_availability_decision`, pure over ``(profile, pulled_models)``,
Spark lane — SIP §12).

Scope (SIP-0095, option A): the capability check is **static workload→role
satisfiability only**. The materialized-plan / ``builder.assemble`` mismatch
(#172's live case) has no plan at create time and is validated at dispatch
(``task_plan.validate_against_profile``); hoisting it to the plan-review gate is
#295, out of scope here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from squadops.capabilities.handlers.build_profiles import BUILD_PROFILES
from squadops.capabilities.handlers.fault_injection import (
    FAULTS,
    UnknownFault,
    UnreachableFault,
    declared_faults,
    validate_declaration,
)
from squadops.cycles.agent_config import served_roles
from squadops.cycles.agent_llm import AgentLLMReport
from squadops.cycles.check_registry import get_framework_check
from squadops.cycles.models import (
    REQUIRED_PLAN_ROLES,
    VALID_PLAN_AUTHORING_CONTRIBUTORS,
    WORKLOAD_REQUIRED_ROLES,
    WorkloadType,
)
from squadops.cycles.skillset_coverage import cycle_coverage, finding_code
from squadops.cycles.task_plan import builder_assembles
from squadops.llm.model_registry import get_model_spec
from squadops.llm.script import (
    LLM_SCRIPT_KEY,
    SCRIPTED_MODEL,
    LLMScriptError,
    ScriptLibrary,
    ScriptReference,
)
from squadops.stacks.development_profiles import (
    DEFAULT_DEVELOPMENT_PROFILE,
    DEVELOPMENT_PROFILES,
    effective_development_profile,
)
from squadops.stacks.scaffold import development_profile_for, resolve_development_profile

if TYPE_CHECKING:
    from squadops.capabilities.capability_contracts import CapabilityContractDeclaration
    from squadops.capabilities.skillsets import Skillset
    from squadops.cycles.models import SquadProfile


@dataclass(frozen=True)
class Finding:
    """One preflight check outcome (SIP §7).

    ``severity`` is ``"block"`` (rejects the request) or ``"warning"`` (surfaced
    to the operator but does not reject). ``code`` is a stable machine label
    (``missing_role`` / ``model_unavailable`` / ``model_unverifiable``);
    ``message`` is the standardized, actionable operator text.
    """

    code: str
    severity: str
    message: str


@dataclass(frozen=True)
class PreflightDecision:
    """The aggregate decision summary for a set of checks (SIP §6)."""

    blocking: tuple[Finding, ...] = field(default_factory=tuple)
    warnings: tuple[Finding, ...] = field(default_factory=tuple)

    @property
    def rejected(self) -> bool:
        """True iff any check blocked — the cycle must not be created."""
        return bool(self.blocking)

    def summary(self) -> str:
        """The joined blocking messages, for the error raised at the route."""
        return " ".join(f.message for f in self.blocking)


def combine(*decisions: PreflightDecision) -> PreflightDecision:
    """Aggregate check decisions: any block ⇒ rejected; warnings ride alongside."""
    return PreflightDecision(
        blocking=tuple(f for d in decisions for f in d.blocking),
        warnings=tuple(f for d in decisions for f in d.warnings),
    )


def required_roles_decision(profile: SquadProfile, config: Mapping[str, Any]) -> PreflightDecision:
    """Block when the squad can't satisfy the roles the requested workloads statically require.

    Reads the same inputs dispatch uses — the EFFECTIVE config's
    ``workload_sequence`` (a list of ``{"type": ...}`` entries) or, when
    absent, the legacy ``plan_tasks`` / ``build_tasks`` flags — and the same
    :data:`WORKLOAD_REQUIRED_ROLES` map, so create-time and dispatch never
    drift. ``config`` is the #426 single merge (``models.resolve_config``,
    #724): dispatch honors ``execution_overrides``, so preflight must
    evaluate the same merged view or the two diverge.
    Emits one ``block`` finding per (workload, missing-role). Never warns (role
    satisfiability is always verifiable from the profile).
    """
    profile_roles = served_roles(profile)
    provided = ", ".join(f"`{r}`" for r in sorted(profile_roles)) or "(none)"
    findings: list[Finding] = []
    for label, required in _required_roles_by_workload(config).items():
        for role in sorted(required - profile_roles):
            findings.append(
                Finding(
                    code="missing_role",
                    severity="block",
                    message=(
                        f"workload `{label}` requires role `{role}`, but squad profile "
                        f"`{profile.profile_id}` provides {provided}. Choose a profile with a "
                        f"`{role}` agent or adjust the requested workloads."
                    ),
                )
            )
    return PreflightDecision(blocking=tuple(findings))


def skillset_coverage_decision(
    profile: SquadProfile,
    config: Mapping[str, Any],
    catalog: Mapping[str, Skillset],
    contracts: Mapping[str, CapabilityContractDeclaration] | None = None,
) -> PreflightDecision:
    """Block when the squad doesn't supply the skillsets the cycle's work requires (SIP-0116
    §9), before framing or any model work.

    Each requirement is checked on the agent its responsibility routes to. A refusal is a
    ``skillset_coverage`` finding (the squad lacks it: select another) or a
    ``skillset_declaration`` finding (what is written can't be met by any squad: its author
    fixes it), and every one is reported. A profile that requires nothing, which is every
    registered profile today, yields no finding. Never warns: coverage is always decidable
    from the declarations.
    """
    if effective_development_profile(config) not in DEVELOPMENT_PROFILES:
        # ``development_profile_known_decision`` blocks this cycle and names the profile. It
        # has no requirements to compare, and the cycle is refused either way.
        return PreflightDecision()
    coverage = cycle_coverage(profile, config, catalog, contracts)
    return PreflightDecision(
        blocking=tuple(
            Finding(code=finding_code(f.kind), severity="block", message=f.message)
            for f in coverage.findings
        )
    )


def _required_roles_by_workload(config: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """Map each requested workload label → its required role set (create-time static).

    Workloads/toggles with no static requirement (``implementation``,
    ``build_tasks``) contribute nothing — a builder-less squad is a valid graceful
    fallback, not a block (SIP §6.1). Unknown workload types are ignored here (the
    executor rejects them at dispatch).
    """
    sequence = config.get("workload_sequence") or []
    if sequence:
        result: dict[str, frozenset[str]] = {}
        for entry in sequence:
            wtype = entry.get("type") if isinstance(entry, Mapping) else None
            roles = WORKLOAD_REQUIRED_ROLES.get(wtype) if wtype else None
            if roles:  # skip unknown + no-requirement workloads (implementation)
                result[wtype] = roles
        return result
    # Legacy path: plan_tasks (default true) requires the plan roles; build_tasks requires none.
    if config.get("plan_tasks", True):
        return {"plan_tasks": REQUIRED_PLAN_ROLES}
    return {}


def _authors_a_plan(config: Mapping[str, Any]) -> bool:
    """True iff this cycle's requested workloads will actually author a plan.

    Mirrors :func:`_required_roles_by_workload`'s reading of the same surface,
    including its legacy fallback, so the two never disagree about whether
    planning happens.
    """
    sequence = config.get("workload_sequence") or []
    if sequence:
        return any(
            (entry.get("type") if isinstance(entry, Mapping) else None) == WorkloadType.FRAMING
            for entry in sequence
        )
    return bool(config.get("plan_tasks", True))


def bind_mode_authoring_decision(config: Mapping[str, Any]) -> PreflightDecision:
    """Block a bind-mode cycle whose framing cannot produce a bindable plan (#762).

    In bind mode (``contract_ref`` present) the plan is validated to *bind* the
    contract's criteria by id. Only the proposer task types carry the criteria
    index — ``bind_criteria_index`` is set on ``development.propose_plan_tasks`` and
    ``qa.propose_plan_tasks`` in ``capabilities.context_assembly``, and
    ``governance.merge_plan`` is deliberately excluded there. So with no
    ``plan_authoring_contributors`` there are no proposers, *nothing* in the framing
    workload ever receives the index, and every plan the sole-author merger can
    produce (frozen-surface claims, zero ``criteria_refs``) is rejected by bind-mode
    validation. The configuration is unwinnable by construction, and it costs a full
    framing workload per attempt to discover — shk-6 rolls 1-3 burned three.

    **Scoped to configurations that actually author a plan.** An implementation-only
    bind-mode cycle is legitimate and used: the SIP-0101 replay demonstration
    (``cyc_cfe6962e8fc8``) skipped framing via a ``workload_sequence`` override to
    resume from a checkpoint. Blocking on ``contract_ref`` alone would have rejected
    it, and a net that false-positives on a working configuration is worse than the
    gap it closes.

    Blocks rather than warns: every input is present in the resolved config at create
    time (knowable, per this module's block-vs-warn rule), and the downstream
    rejection is deterministic rather than probable — warning would spend a framing
    workload to reach a certain failure.
    """
    if not config.get("contract_ref"):
        return PreflightDecision()
    if config.get("plan_authoring_contributors"):
        return PreflightDecision()
    if not _authors_a_plan(config):
        return PreflightDecision()

    roles = ", ".join(f"`{r}`" for r in sorted(VALID_PLAN_AUTHORING_CONTRIBUTORS))
    return PreflightDecision(
        blocking=(
            Finding(
                code="bind_mode_without_authoring_contributors",
                severity="block",
                message=(
                    "this cycle is in bind mode (`contract_ref` is set) but "
                    "`plan_authoring_contributors` is empty, so plan authoring would run "
                    "sole-author — a path that never receives the contract's criteria "
                    "index and therefore cannot produce a plan that binds it. Every "
                    "framing attempt would be rejected. Set "
                    f"`plan_authoring_contributors` (any of {roles}) in the request "
                    "profile or `execution_overrides`, or drop `contract_ref` to run in "
                    "author mode."
                ),
            ),
        )
    )


def builder_build_profile_decision(
    profile: SquadProfile, config: Mapping[str, Any], *, source_backed: bool = False
) -> PreflightDecision:
    """Block a cycle whose builder would assemble with no ``build_profile`` (#2437).

    A squad serving the builder role gets ``builder.assemble`` in every implementation workload,
    and plan generation refuses that task without a ``build_profile`` (#392: a builder must not
    assemble for an assumed stack). Without this check the refusal came at the start of the
    implementation run, after a whole framing workload and a gate approval: ``cyc_68e254dcf2b7``
    spent 7m21s framing on ``lite-14b`` under the ``build`` request profile, which sets none,
    then failed in 0 s.

    Blocks rather than warns, per this module's rule: the squad's roles, the requested workloads
    and ``build_profile`` are all in the resolved config at create time, and whether the builder
    assembles is the step selection's own reading (``task_plan.builder_assembles``).
    """
    if config.get("build_profile") or not builder_assembles(
        profile, config, source_backed=source_backed
    ):
        return PreflightDecision()
    known = ", ".join(f"`{name}`" for name in sorted(BUILD_PROFILES))
    return PreflightDecision(
        blocking=(
            Finding(
                code="builder_without_build_profile",
                severity="block",
                message=(
                    f"squad profile `{profile.profile_id}` serves the builder role and this "
                    "cycle has a build step, so its builder would assemble, but no "
                    "`build_profile` is set. The implementation run would fail at its start, "
                    "after the whole framing workload (#392: a builder does not assemble for an "
                    f"assumed stack). Set `build_profile` (one of {known}) in the request "
                    "profile or with `--set build_profile=<profile>`, or choose a squad "
                    "without a builder."
                ),
            ),
        )
    )


#: What names a stack's starting tree: its skeleton and authored manifest (``build_profile``)
#: and a seeded verification contract (``contract_ref``).
_STACK_TREE_KEYS = ("build_profile", "contract_ref")


def seeds_skeleton(config: Mapping[str, Any]) -> bool:
    """Whether a cycle of ``config`` would lay a stack's starting tree beside a product's files:
    a skeleton and its authored manifest (``build_profile``), or a seeded contract
    (``contract_ref``). SIP-0112 H.4 point 3's rule, the one both lanes call: E.4.3's guard
    refuses a source-backed cycle that would, and a repository-backed Campaign's increment profile
    must not (SIP-0109 §24bv point 1). ``development_profile`` alone shapes the prompts and
    seeds nothing. A manifest seeded in ``plan_artifact_refs`` would derive a contract too; that
    is read from the vault at create (``_seed_derived_contract``), not from the config."""
    return any(config.get(k) for k in _STACK_TREE_KEYS)


def source_backed_stack_decision(
    config: Mapping[str, Any], *, source_backed: bool
) -> PreflightDecision:
    """Block a source-backed cycle that would seed a skeleton (SIP-0112 E.4.3, H.4 point 3).

    A Cycle that pins an external Project's source starts from that product's tree at the
    pinned commit. A ``build_profile`` would also have framing author an interface manifest and
    seed that stack's skeleton beside the product's files, and a ``contract_ref`` would bind a
    stack's seeded contract. Neither describes the product, so the cycle is refused at create.
    ``development_profile`` alone only shapes the developer's prompt, and stays allowed.
    """
    if not source_backed or not seeds_skeleton(config):
        return PreflightDecision()
    named = [k for k in _STACK_TREE_KEYS if config.get(k)]
    return PreflightDecision(
        blocking=(
            Finding(
                code="source_backed_stack",
                severity="block",
                message=(
                    "this cycle develops an external product from its own tree at the pinned "
                    f"commit, and it also names a stack ({', '.join(f'`{k}`' for k in named)}), "
                    "whose skeleton or contract would be set beside the product's files. Omit "
                    "them for a cycle of an external Project: its own declared commands build "
                    "and check it."
                ),
            ),
        )
    )


def stack_development_profile_decision(config: Mapping[str, Any]) -> PreflightDecision:
    """Block a cycle whose two stack declarations contradict each other (#832).

    A cycle names its stack twice: ``build_profile`` selects the expander, fill slots,
    criteria pack and probe profile; ``development_profile`` selects the dev agent's prompt text,
    ``source_filter`` and ``test_framework``. The CRP sets both to
    the same literal on adjacent lines, and until this check nothing verified that.

    The failure it prevents is not a crash. The skeleton expands for one stack while the dev
    agent is instructed to write another's files, so every emission lands outside the fill
    slots and the cycle surfaces as *"the plan claims no slots"* — a symptom several layers
    from its cause, after a full framing workload has been spent.

    Blocks rather than warns, per this module's rule: both inputs are present in the resolved
    config at create time, and the outcome is deterministic rather than probable. Blocks
    rather than silently deriving, because overriding an explicit config value hides the drift
    instead of ending it — the operator should fix the profile.
    """

    if resolve_development_profile(config) is not None:
        return PreflightDecision()

    build_profile = str(config.get("build_profile") or "")
    required = development_profile_for(build_profile)
    declared = str(config.get("development_profile") or "")
    return PreflightDecision(
        blocking=(
            Finding(
                code="stack_development_profile_mismatch",
                severity="block",
                message=(
                    f"this cycle declares its stack twice and the two disagree: "
                    f"`build_profile` is `{build_profile}`, whose scaffold requires "
                    f"development profile `{required}`, but `development_profile` is `{declared}`. "
                    "The skeleton would expand for one stack while the dev agent is "
                    "instructed to write the other's files, so every emission would land "
                    "outside the fill slots and the plan would claim nothing. Set "
                    f"`development_profile: {required}` in the request profile or "
                    "`execution_overrides`, or omit it — a scaffoldable `build_profile` "
                    "derives it."
                ),
            ),
        )
    )


def development_profile_known_decision(config: Mapping[str, Any]) -> PreflightDecision:
    """Block a cycle whose development profile isn't one this deployment holds (SIP-0116 §10).

    The profile a cycle runs under is recorded at creation, with its fingerprint and what its
    work requires of the squad, so a name nothing resolves has no record to write. Before this
    check the name was accepted and the cycle failed at its first develop or test task, after
    framing; ``_pin_development_profile`` already left an unknown name "to the create
    preflight", which had no such check. A contradiction between ``build_profile`` and
    ``development_profile`` is ``stack_development_profile_decision``'s, and is skipped here.
    """
    declared = resolve_development_profile(config)
    if declared is None:
        return PreflightDecision()
    name = declared or DEFAULT_DEVELOPMENT_PROFILE
    if name in DEVELOPMENT_PROFILES:
        return PreflightDecision()
    known = ", ".join(f"`{n}`" for n in sorted(DEVELOPMENT_PROFILES))
    return PreflightDecision(
        blocking=(
            Finding(
                code="development_profile_unknown",
                severity="block",
                message=(
                    f"`development_profile` is `{name}`, which this deployment doesn't hold. "
                    f"Known profiles: {known}. Name one of them, or omit it."
                ),
            ),
        )
    )


def _canonical_model(name: str) -> str:
    """Ollama canonical model tag: a tagless reference defaults to ``:latest``.

    So ``llama3.2`` and ``llama3.2:latest`` compare equal — but NO prefix/family
    inference: ``qwen3:7b`` never matches ``qwen3:27b`` (SIP §137, decided).
    """
    return name if ":" in name else f"{name}:latest"


def model_registration_decision(profile: SquadProfile) -> PreflightDecision:
    """Warn when a profile's enabled agents name a model absent from ``MODEL_SPECS``.

    A model can be *pulled* and still unknown to the budget system, and the two are
    checked separately because they fail differently:
    ``model_availability_decision`` catches "the backend cannot serve this"; this
    catches "the framework cannot bound this".

    **What an unregistered model actually costs (#1145).** ``get_model_spec`` returns
    ``None`` and three paths then diverge:

    * ``_resolve_model_budget`` keeps the capability ceiling but loses the context
      window, which disables the SIP-0073 overflow guard outright — a correctness
      gap, not a cost one.
    * ``_build_chat_kwargs`` fell through with no ``max_tokens`` at all, so the
      provider's own default applied (now aligned to the ceiling, also #1145).
    * Nothing anywhere required registration, so a cycle could be admitted,
      dispatched and completed on a model the budget system knew nothing about.

    The registry's own comments record this biting twice in opposite directions: a
    missing entry once silently *capped* React work at a 4,000-token fallback, and an
    unclamped ``qwen3.8`` once "would hand arm B a 12,000-token dev ceiling arm A
    never had" — two arms of a comparison running under different budgets, which
    quietly invalidates the comparison.

    **Warning, not blocking.** A blocking check would make every new model a
    create-time hard stop, including on a box exploring one deliberately; the
    measured harm is silence rather than the absence itself. A counting run should
    treat this as fatal, but that judgment belongs to the pre-registration, which can
    read the finding — not to this function, which cannot know it is a counting run.
    """
    required = sorted({a.model for a in profile.agents if a.enabled and a.model})
    unregistered = [m for m in required if get_model_spec(m) is None]
    if not unregistered:
        return PreflightDecision()

    listed = ", ".join(f"`{m}`" for m in unregistered)
    return PreflightDecision(
        warnings=(
            Finding(
                code="model_unregistered",
                severity="warning",
                message=(
                    f"Model(s) {listed} have no MODEL_SPECS entry. The completion clamp "
                    f"falls back to the capability ceiling and the context-window "
                    f"overflow guard is DISABLED for them, so budgets will differ from a "
                    f"registered model on the same capability. Register them in "
                    f"src/squadops/llm/model_registry.py before running a measured set."
                ),
            ),
        )
    )


def model_availability_decision(
    profile: SquadProfile, pulled_models: Iterable[str] | None
) -> PreflightDecision:
    """Block when a profile's enabled agents name a model definitively not pulled.

    ``pulled_models`` is the backend's set of available model *names* — the caller
    fetches it (e.g. from ``OllamaAdapter.list_pulled_models``) and passes names
    in, keeping this decision pure and adapter-free (D26).

    Per SIP §6.2/§6.3:
    - ``pulled_models is None`` ⇒ the backend couldn't be queried: availability is
      *unverifiable*, so **warn and allow** — never block on missing evidence.
    - A reachable-but-empty list is *verifiable* and blocks every required model.
    - Matching is exact on the canonical tag (tagless ⇒ ``:latest``); no
      prefix/family inference (§137). Only enabled agents' models are checked.
    """
    required = sorted({a.model for a in profile.agents if a.enabled and a.model})
    if not required:
        return PreflightDecision()

    if pulled_models is None:
        listed = ", ".join(f"`{m}`" for m in required)
        return PreflightDecision(
            warnings=(
                Finding(
                    code="model_unverifiable",
                    severity="warning",
                    message=(
                        f"could not verify model availability for squad profile "
                        f"`{profile.profile_id}` (LLM backend unreachable) — required "
                        f"models {listed} were not checked and may fail fast at "
                        f"runtime. Verify the backend has them pulled."
                    ),
                ),
            )
        )

    pulled = sorted(pulled_models)
    pulled_canonical = {_canonical_model(m) for m in pulled}
    have = ", ".join(f"`{m}`" for m in pulled[:10]) or "(none)"
    if len(pulled) > 10:
        have += f" (+{len(pulled) - 10} more)"

    findings = [
        Finding(
            code="model_unavailable",
            severity="block",
            message=(
                f"squad profile `{profile.profile_id}` requires model `{model}`, but "
                f"the LLM backend has {have}. Pull `{model}` on the backend or choose "
                f"a profile whose models are available."
            ),
        )
        for model in required
        if _canonical_model(model) not in pulled_canonical
    ]
    return PreflightDecision(blocking=tuple(findings))


def agent_model_decision(
    profile: SquadProfile, reports: Mapping[str, AgentLLMReport | None]
) -> PreflightDecision:
    """Block when an enabled agent's own LLM port lists models and not the one its squad profile
    gives it; warn when the agent's report can't say (#3261).

    ``reports`` holds each enabled agent's report by its id, as the caller read them. The rule
    on evidence is :func:`model_availability_decision`'s (SIP-0095 §6.2): only a definitive
    listing blocks. So a fresh report whose listing lacks the model blocks, and an agent that
    hasn't reported, isn't being heard from, names no LLM or couldn't list its models warns and
    allows, naming which. Matching is exact on the canonical tag, as there."""
    blocking: list[Finding] = []
    warnings: list[Finding] = []
    for agent in profile.agents:
        if not agent.enabled or not agent.model:
            continue
        report = reports.get(agent.agent_id)
        unchecked = _agent_model_unchecked(agent.agent_id, report)
        if unchecked is not None:
            warnings.append(
                Finding(
                    code="agent_model_unverifiable",
                    severity="warning",
                    message=(
                        f"agent {agent.agent_id}'s model `{agent.model}` (squad profile "
                        f"`{profile.profile_id}`) wasn't checked against the LLM the agent binds: "
                        f"{unchecked}"
                    ),
                )
            )
            continue
        assert report is not None and report.models is not None
        if _canonical_model(agent.model) in {_canonical_model(m) for m in report.models}:
            continue
        listed = ", ".join(f"`{m}`" for m in report.models[:10]) or "(none)"
        if len(report.models) > 10:
            listed += f" (+{len(report.models) - 10} more)"
        blocking.append(
            Finding(
                code="agent_model_unavailable",
                severity="block",
                message=(
                    f"squad profile `{profile.profile_id}` gives agent {agent.agent_id} model "
                    f"`{agent.model}`, and the LLM that agent binds ({_bound(report)}) lists "
                    f"{listed}. Recreate the agent on the engine that serves `{agent.model}`, or "
                    "choose a profile whose models it serves."
                ),
            )
        )
    return PreflightDecision(blocking=tuple(blocking), warnings=tuple(warnings))


def _agent_model_unchecked(agent_id: str, report: AgentLLMReport | None) -> str | None:
    if report is None:
        return f"agent {agent_id} has sent this runtime no heartbeat"
    said = f"build {report.revision or 'unrecorded'}, at {report.reported_at:%Y-%m-%d %H:%M:%S}Z"
    if not report.fresh:
        return f"agent {agent_id} isn't being heard from (it last said so with {said})"
    if report.provider is None:
        return f"agent {agent_id} doesn't say what LLM it binds ({said}): a build from before agents reported it"
    if report.models is None:
        return (
            f"agent {agent_id}'s own LLM port ({_bound(report)}) couldn't list its models: "
            f"{report.listing_error or 'no reason given'}"
        )
    return None


def _bound(report: AgentLLMReport) -> str:
    at = f" at {report.endpoint}" if report.endpoint else ""
    return (
        f"{report.provider}{at}, build {report.revision or 'unrecorded'}, said at "
        f"{report.reported_at:%Y-%m-%d %H:%M:%S}Z"
    )


def fault_injection_decision(config: Mapping[str, Any]) -> PreflightDecision:
    """Block an unusable fault declaration; announce a usable one (#1251).

    A cycle may declare deliberate emission faults so a loop prediction can be exercised on
    demand instead of waiting for a roll to break the right way. Two create-time-knowable
    ways for that to be useless, both blocking here rather than at runtime:

    - a fault name the framework does not define;
    - a defined fault whose task's emission seam does not call the injector, so the fault
      would never fire.

    Either would produce a *green diagnostic* — a cycle that reads as evidence the loop
    handled the fault when the fault never happened, which is worse than no diagnostic.

    A valid declaration warns, loudly, because the one thing a fault-injected cycle must
    never do is be mistaken for a counted roll.
    """

    names = declared_faults(config)
    if not names:
        return PreflightDecision()
    try:
        validate_declaration(config)
    except (UnknownFault, UnreachableFault) as exc:
        return PreflightDecision(
            blocking=(
                Finding(
                    code="fault_injection_unusable",
                    severity="block",
                    message=str(exc),
                ),
            )
        )
    return PreflightDecision(
        warnings=tuple(
            Finding(
                code="fault_injection_declared",
                severity="warning",
                message=(
                    f"fault `{name}` is injected into the first `{FAULTS[name].task}` "
                    f"emission — this cycle is a DIAGNOSTIC and must not be counted as a "
                    f"roll (exercises {FAULTS[name].exercises}; shape found in "
                    f"{FAULTS[name].found_in})"
                ),
            )
            for name in names
        )
    )


def scripted_squad_decision(
    profile: SquadProfile, config: Mapping[str, Any], library: ScriptLibrary
) -> PreflightDecision:
    """Block a scripted squad that would fail at its first call, or a script nobody reads (#2495).

    A squad whose agents name the model ``scripted`` is answered from the script the cycle names
    in ``llm_script`` (``<name>@<version>``). Each way that can go wrong is knowable here, at
    create, rather than one task into the run:

    - a scripted squad with no script, or a script name with no version (the message gives the
      exact value the deploy holds, so the record always says which answers the cycle ran on);
    - a script the deploy does not hold, a file that does not parse, or a pinned version that
      differs from the deploy's copy;
    - a squad that mixes scripted and model agents: its evidence would be neither, and a reader
      could take its model half as a model run;
    - a script named on a squad with no scripted agent: nothing reads it, and the record would
      label a model run as scripted.

    A valid declaration warns, so the create response says the cycle is scripted. ``library`` is
    read for the named script only, and never written.
    """
    named = config.get(LLM_SCRIPT_KEY)
    enabled = [a for a in profile.agents if a.enabled and a.model]
    scripted = [a for a in enabled if a.model == SCRIPTED_MODEL]
    if not scripted and named is None:
        return PreflightDecision()

    def _block(code: str, message: str) -> PreflightDecision:
        return PreflightDecision(blocking=(Finding(code=code, severity="block", message=message),))

    if not scripted:
        return _block(
            "llm_script_unread",
            f"{LLM_SCRIPT_KEY} is set, but squad profile `{profile.profile_id}` has no agent on "
            f"the `{SCRIPTED_MODEL}` model, so nothing would read the script and the record "
            "would label a model run as scripted. Use the `machinery` squad profile, or drop "
            f"{LLM_SCRIPT_KEY}.",
        )
    if len(scripted) != len(enabled):
        models = sorted({a.model for a in enabled if a.model != SCRIPTED_MODEL})
        return _block(
            "scripted_squad_mixed",
            f"squad profile `{profile.profile_id}` puts some agents on `{SCRIPTED_MODEL}` and "
            f"others on {models}: a scripted squad is scripted throughout, so its evidence is "
            "never read as a model's.",
        )
    if named is None:
        return _block(
            "llm_script_missing",
            f"squad profile `{profile.profile_id}` is scripted, so the cycle must name its "
            f"script: --set {LLM_SCRIPT_KEY}=<name>@<version>. This deploy holds "
            f"{library.names() or 'no scripts'}.",
        )
    if isinstance(named, str) and "@" not in named:
        try:
            held = library.get(named).reference
        except LLMScriptError as exc:
            return _block("llm_script_unusable", str(exc))
        return _block(
            "llm_script_unversioned",
            f"{LLM_SCRIPT_KEY} `{named}` names no version, so the record could not say which "
            f"answers the cycle ran on. This deploy holds {held}: set {LLM_SCRIPT_KEY}={held}.",
        )
    try:
        script = library.resolve(ScriptReference.parse(named))
    except LLMScriptError as exc:
        return _block("llm_script_unusable", str(exc))
    return PreflightDecision(
        warnings=(
            Finding(
                code="llm_script_declared",
                severity="warning",
                message=(
                    f"this cycle is SCRIPTED: every call is answered from {script.reference} "
                    f"({len(script.answers)} answers), no model. It checks the machinery and is "
                    "never evidence about a model or a prompt."
                ),
            ),
        )
    )


def memory_declaration_decision(
    config: Mapping[str, Any], *, campaign_cycle: bool
) -> PreflightDecision:
    """Block a ``memory`` declaration that is neither ``disabled`` nor ``enabled`` (SIP-0110 §0.7),
    and a ``memory_context`` that is not ``none`` or sits beside ``memory: enabled`` (Appendix A
    §3.7). A campaign's cycle that withholds either is blocked too: it uses its campaign's snapshot,
    so the declaration would be recorded and never applied.

    A typo is refused rather than read either way: read as enabled, it would hand a counted roll
    its lessons (D12); read as disabled, it would leave a memory arm without memory.
    """
    # deferred (pair): cycles and memory would import each other at load
    from squadops.memory.declarations import ARM_LESSONS_ON, arm_of

    try:
        arm = arm_of(config)
    except ValueError as exc:
        return PreflightDecision(
            blocking=(
                Finding(code="memory_declaration_unknown", severity="block", message=str(exc)),
            )
        )
    if campaign_cycle and arm != ARM_LESSONS_ON:
        why = (
            f"a campaign's cycle uses its campaign's snapshot, so declaring {arm} on it would be "
            "recorded and never applied"
        )
        return PreflightDecision(
            blocking=(Finding(code="memory_declaration_unapplied", severity="block", message=why),)
        )
    return PreflightDecision()


def required_check_tooling_decision(
    required_check_ids: Iterable[str],
    available_tooling: Iterable[str] | None,
) -> PreflightDecision:
    """Block when a profile requires a framework check whose tooling is knowably absent.

    SIP-0096 §6.5 *create-time-knowable* routing: a required check that cannot
    execute in the target deployment (e.g. the frontend build check on a squad
    whose image lacks Node) must be caught here — a create-time reject — never a
    mid-run ``not-executed → blocked_unverified`` surprise.

    Mirrors :func:`model_availability_decision` on evidence:
    - ``available_tooling is None`` ⇒ provisioning couldn't be resolved:
      *unverifiable*, so **warn and allow** — never block on missing evidence.
    - a resolved set blocks any required check whose ``required_tooling`` isn't a
      subset. Checks with no external tooling (the test spine, pure-Python diffs)
      never block.

    ``required_check_ids`` come from the effective config's ``required_checks``
    (the #426 single merge, #724); every
    id is a registered framework check (unknown ids are rejected at CRP load, #395),
    so an unregistered id here simply contributes no tooling requirement.
    """
    needing: list[tuple[str, tuple[str, ...]]] = []
    for cid in required_check_ids:
        check = get_framework_check(cid)
        if check and check.required_tooling:
            needing.append((cid, check.required_tooling))
    if not needing:
        return PreflightDecision()

    if available_tooling is None:
        return PreflightDecision(
            warnings=tuple(
                Finding(
                    code="check_tooling_unverifiable",
                    severity="warning",
                    message=(
                        f"could not verify tooling for required check `{cid}` "
                        f"(needs {', '.join(f'`{t}`' for t in tools)}) — the deployment's "
                        f"provisioning could not be resolved; it may fail to execute at "
                        f"runtime. Verify the tooling is provisioned."
                    ),
                )
                for cid, tools in needing
            )
        )

    have = frozenset(available_tooling)
    findings = [
        Finding(
            code="check_tooling_unavailable",
            severity="block",
            message=(
                f"required check `{cid}` needs {', '.join(f'`{t}`' for t in missing)}, "
                f"which the target deployment does not provision. Add the package to the "
                f"role's `system-packages.txt` and rebuild, or drop `{cid}` from "
                f"`required_checks`."
            ),
        )
        for cid, tools in needing
        if (missing := [t for t in tools if t not in have])
    ]
    return PreflightDecision(blocking=tuple(findings))
