"""_CycleTaskHandler — shared base for cycle task handlers (SIP-0066).
Split from cycle_tasks.py (#152).
"""

from __future__ import annotations

import dataclasses
import logging
import tempfile
import time
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from squadops.capabilities.handlers.base import (
    CapabilityHandler,
    HandlerEvidence,
    HandlerResult,
)
from squadops.capabilities.handlers.prompt_guard import _guard_prompt_size
from squadops.capabilities.prompt_budget import completion_reserve
from squadops.capabilities.reasoning_policy import resolve_reasoning_level
from squadops.cycles.acceptance_check_spec import (
    CHECK_SPECS,
    INJECTION_SCOPE_FILE,
    INJECTION_SCOPE_PAGE,
    INJECTION_SCOPE_RECIPE,
    INJECTION_SCOPE_SUITE,
    framework_injected_checks,
    is_check_applicable,
    is_container_recipe,
)
from squadops.cycles.acceptance_checks import CheckOutcome
from squadops.cycles.acceptance_evaluation import (
    acceptance_check_record,
    apply_blocking_matrix,
    evaluate_criterion,
    resolve_check_stack,
    split_acceptance_criteria,
)
from squadops.cycles.emission_integrity import (
    SIGNATURE_CAP_TRUNCATED,
    emission_stats,
    reached_cap,
)
from squadops.cycles.implementation_plan import TypedCheck
from squadops.cycles.models import NEVER_IN_A_TREE_ARTIFACT_TYPES
from squadops.cycles.page_links import DECLARED_PAGE_ROUTES_KEY
from squadops.cycles.patch_verification import materialize_artifacts
from squadops.cycles.verification_integrity import ResultStatus
from squadops.llm.exceptions import (
    MODEL_SERVER_AWAY,
    LLMContextOverflowError,
    LLMError,
    LLMServerAwayError,
)
from squadops.llm.model_registry import get_model_spec, thinking_headroom
from squadops.llm.models import ChatMessage, Termination
from squadops.llm.server_absence import GIVE_UP_SECONDS, asked_through_an_absence
from squadops.stacks.app_invocation import JS_SUITE_SUFFIXES
from squadops.stacks.scaffold import scaffold_stack_for
from squadops.tasks.task_types import first_call_keeps_reasoning_short

if TYPE_CHECKING:
    from squadops.capabilities.handlers.context import ExecutionContext
    from squadops.telemetry.models import PromptLayerMetadata

from squadops.capabilities.anchored_edits import (
    apply_anchored_edits,
    editable_file_lines,
    parse_anchored_edits,
    revision_form_reading,
    strip_edit_blocks,
    verbatim_block,
)
from squadops.capabilities.context_assembly import authoring_seam_of
from squadops.capabilities.disputed_checks import (
    failing_row_identities,
    row_file,
    split_disputed_checks,
)
from squadops.capabilities.handlers.cycle.validation import (
    ValidationResult,
    _build_typed_check_evaluation_artifact,
    _classify_file,
)
from squadops.capabilities.handlers.emission_log import log_emission_shape
from squadops.capabilities.handlers.fault_injection import held_through_pass, planted_rows
from squadops.capabilities.handlers.fault_injection import hold as hold_fault
from squadops.capabilities.handlers.fault_injection import inject as inject_fault
from squadops.capabilities.handlers.fenced_parser import (
    cut_final_block,
    extract_fenced_deletions,
    extract_fenced_files,
)
from squadops.capabilities.skill_stops import SkillStop, SkillStopped, read_stop
from squadops.capabilities.skillsets import SKILLS_INPUT
from squadops.cycles.deletions import DELETIONS_KEY, DELETIONS_REFUSED_KEY
from squadops.cycles.emission_integrity import (
    SIGNATURE_CAP_EXHAUSTED,
    classify_empty_emission,
    emission_retry_reason_line,
    no_fenced_blocks_failure,
)
from squadops.cycles.task_outcome import FailureClassification, TaskOutcome
from squadops.cycles.verification_normalize import row_is_blocking_failure
from squadops.memory.authoring_envelope import capture_envelope
from squadops.stacks.development_profiles import get_development_profile
from squadops.telemetry.llm_metrics import record_llm_call
from squadops.telemetry.models import PromptLayer, PromptLayerMetadata, build_generation_record

logger = logging.getLogger(__name__)

#: #3494: what a larger re-ask leaves of the window beside the prompt and its own budget: the
#: re-ask's fact, which the first call's prompt count doesn't hold, and the count's own error.
_REASK_FACT_TOKENS = 512


#: Which emitted artifacts a framework-injected ``file`` check applies to, by the scope
#: the spec declares (``CheckSpec.injection_scope``): a table, so a new scope is a row
#: here and a constant there, never a third loop. ``file``: every artifact whose
#: extension the check parses. ``recipe``: every container recipe, which has no
#: extension for the file rule to see (#598). ``suite``: every JS/TS suite file the
#: harness collects (``JS_SUITE_SUFFIXES``), never the source beside it (#1022).
#: ``page``: the source beside it, every JS/TS file that isn't a suite file (#3935).
_INJECTION_SCOPE_APPLIES: dict[str, Callable[[str, str], bool]] = {
    INJECTION_SCOPE_FILE: is_check_applicable,
    INJECTION_SCOPE_RECIPE: lambda _check, name: is_container_recipe(name),
    INJECTION_SCOPE_SUITE: lambda check, name: (
        name.endswith(JS_SUITE_SUFFIXES) and is_check_applicable(check, name)
    ),
    INJECTION_SCOPE_PAGE: lambda check, name: (
        not name.endswith(JS_SUITE_SUFFIXES) and is_check_applicable(check, name)
    ),
}


def _framework_injected_criteria(
    artifacts: list[dict],
    authored: tuple[TypedCheck, ...],
    *,
    scaffold_stack: str = "",
    page_routes: Mapping[str, Any] | None = None,
) -> list[TypedCheck]:
    """Checks the framework applies to this emission regardless of what was authored (#689).

    Today that is ``undefined_names`` on every ``.py`` file emitted by a handler that
    routes through this seam: dev, builder, and — since #670 (ruled fork 1, landed
    v1.5) — ``qa.test``, whose override now calls the seam like the others, so
    authored checks and framework injections alike reach qa emissions. Injection —
    rather than adding the check to the contract's per-slot criteria — is what makes
    it reach a BIND-mode cycle at all: bind mode loads the pinned contract from
    ``contract_ref`` instead of regenerating it, so a criterion added to the expander
    would not appear until a re-seed, and the check would ship unverified.

    Scoped to the producer's own emitted artifacts, so it can never indict a file this
    task did not write. An authored row for the same check and file wins — the author
    may have set a different severity, and two rows for one file would double-count in
    the evidence. The checks and their scopes are read from the specs (#1082 added the
    second injected check, and a hand-kept list is how the menu and the injector would
    drift); ``scaffold_stack`` rides a suite-scoped check as a self-contained param, the
    stack's own definition of "invokes the application" being what it judges by (#1022).
    ``page_routes`` rides a page-scoped check the same way: the pages and endpoints the
    run's manifest declares (#3935). Without them the row is still made, and skips.
    """
    already = {(c.check, str(c.params.get("file", ""))) for c in authored}
    injected: list[TypedCheck] = []
    for scope, applies in _INJECTION_SCOPE_APPLIES.items():
        for check_name in framework_injected_checks(scope):
            spec = CHECK_SPECS[check_name]
            for art in artifacts:
                name = art.get("name") if art.get("name") is not None else art.get("path")
                if not isinstance(name, str) or not applies(check_name, name):
                    continue
                if (check_name, name) in already:
                    continue
                already.add((check_name, name))
                params: dict[str, Any] = {"file": name}
                if scope == INJECTION_SCOPE_SUITE and scaffold_stack:
                    params["stack"] = scaffold_stack
                if scope == INJECTION_SCOPE_PAGE:
                    params.update(page_routes or {})
                injected.append(
                    TypedCheck(check=check_name, params=params, severity=spec.blocking_default)
                )
    return injected


def failing_check_lines(checks: Any) -> list[str]:
    """Every blocking-failed row as a pass is shown it (SIP-0086 §12a changes 2–3): its
    identity and reason, then every type error it carried — or, when it carried none, the tail
    of what the build printed. The summary a pass was shown before ("Typed checks failed: N of
    M") named no check and no error."""

    lines: list[str] = []
    for row in checks or ():
        (identity,) = failing_row_identities([row]) or (None,)
        if identity is None:
            continue
        lines.append(identity)
        actual = row.get("actual") if isinstance(row.get("actual"), dict) else row
        diagnostics = actual.get("diagnostics") or []
        if diagnostics:
            lines.extend(f"  - {d}" for d in diagnostics)
            more = int(actual.get("diagnostic_count") or 0) - len(diagnostics)
            if more > 0:
                lines.append(f"  - (+{more} more)")
        elif actual.get("stderr_tail"):
            lines.append(verbatim_block("build output", str(actual["stderr_tail"])))
    return lines


def build_context_errors(inputs: dict[str, Any], task_kind: str) -> list[str]:
    """A build task needs something to build on: the upstream documents the executor resolved
    (D3), the vault to read them from, or (SIP-0112 E.4.3) a source-backed run's bounded view of
    the product's repository. A source-backed run from an operator's plan has no framing
    documents, so the view is the whole of its context."""
    if any(key in inputs for key in ("artifact_contents", "artifact_vault", "source_repository")):
        return []
    return [
        f"'artifact_contents', 'artifact_vault' or 'source_repository' is required for {task_kind}"
    ]


class SelfEvalFollowup:
    """What a self-evaluation follow-up emission means to the handler that asked for it (#1444).

    The default is whole-file emission: nothing is added to the follow-up prompt, the
    response is extracted as fenced files, and every file is kept, typed by its name. A
    handler whose output has another shape overrides only the steps that differ — the qa
    handler's scaffold fill folds fills into its merged shells and refuses a rewrite of one —
    so ``_CycleTaskHandler._self_evaluate`` is one loop, not a copy per handler.
    """

    #: SIP-0086 §12a change 3: whether a pass may revise the files it is shown by edit fence. A
    #: shape that folds its own emission form into the artifacts — the qa scaffold's fills into
    #: frozen shells — answers False: its shells are filled by slot, never edited.
    edits_offered: bool = True

    async def prompt_suffix(self, context: ExecutionContext, evidence_extra: dict[str, Any]) -> str:
        """Text appended to the follow-up prompt; empty for whole-file emission."""
        return ""

    def absorb(
        self,
        content: str,
        artifacts: list[dict],
        evidence_extra: dict[str, Any],
        pass_number: int,
    ) -> tuple[str, list[dict]]:
        """Take what this shape handles out of the follow-up, returning the text left for
        file extraction and the artifact set after it."""
        return content, artifacts

    def after_merge(self, artifacts: list[dict], evidence_extra: dict[str, Any]) -> None:
        """Bring the shape's banked evidence up to the merged artifact set, once per pass.

        ``absorb`` runs before the pass's extracted files are merged, so evidence it computes
        describes the set without them (#1535: a fill-less pass added a suite, and the
        fill-merge evidence kept describing the primary emission). Nothing to do for
        whole-file emission."""

    def artifact_for(self, file_rec: dict[str, str]) -> dict[str, Any] | None:
        """The artifact one extracted file becomes, or None to discard it."""
        artifact_type, media_type = _classify_file(file_rec["filename"])
        return {
            "name": file_rec["filename"],
            "content": file_rec["content"],
            "media_type": media_type,
            "type": artifact_type,
        }


class _CycleTaskHandler(CapabilityHandler):
    """Base class for cycle task handlers.

    Provides shared validate_inputs (requires 'prd') and a template
    handle() that calls ``context.ports.llm.chat()`` with system prompts
    assembled via ``context.ports.prompt_service`` (SIP-0057).
    Subclasses set ``_role`` and ``_artifact_name``.
    """

    _handler_name: str = ""
    _task_type: str = ""
    _role: str = ""
    _artifact_name: str = ""
    _request_template_id: str = "request.cycle_task_base"
    #: #2813: whether this generic path refuses a prompt over the model's window by name
    #: (``_guard_prompt_size``), as ``development.develop`` and ``qa.test`` do on their own
    #: paths. The correction repairs set it: a repair's anchored-edit retry adds refusal lines
    #: its binding budget never counted, so the composer's estimate alone doesn't bound the call.
    _guards_prompt_window: bool = False

    @property
    def name(self) -> str:
        return self._handler_name

    @property
    def task_type(self) -> str:
        return self._task_type

    @property
    def description(self) -> str:
        return f"Cycle task handler for {self._role} role ({self._task_type})"

    # Issue #114: thin instance binding so subclass handlers can call
    # `self._build_typed_check_evaluation_artifact(...)` without importing
    # the module-level function. Real implementation is module-scoped so
    # handlers that don't extend this base (or future module-level
    # callers) can use it directly.
    @staticmethod
    def _build_typed_check_evaluation_artifact(
        validation_checks: list[dict],
        task_index: Any,
        task_type: str,
        workspace_revision_id: str | None = None,
    ) -> dict | None:
        return _build_typed_check_evaluation_artifact(
            validation_checks, task_index, task_type, workspace_revision_id
        )

    def validate_inputs(
        self,
        inputs: dict[str, Any],
        contract=None,
    ) -> list[str]:
        errors = super().validate_inputs(inputs, contract)
        if "prd" not in inputs:
            errors.append("'prd' is required")
        return errors

    def _build_user_prompt(
        self,
        prd: str,
        prior_outputs: dict[str, Any] | None,
        inputs: dict[str, Any] | None = None,
    ) -> str:
        """Assemble user prompt from PRD and upstream handler outputs.

        ``inputs`` is the full task inputs dict; the default implementation
        ignores it but subclasses (notably the correction-loop repair
        handlers) consume it to surface failure context, expected
        artifacts, and acceptance criteria that aren't reachable from
        ``prd`` or ``prior_outputs`` alone.
        """
        parts = [f"## Product Requirements Document\n\n{prd}"]
        if prior_outputs:
            parts.append("\n\n## Prior Analysis from Upstream Roles\n")
            for role, summary in prior_outputs.items():
                parts.append(f"### {role}\n{summary}\n")
        parts.append(f"\nPlease provide your {self._role} analysis and deliverables.")
        return "\n".join(parts)

    @staticmethod
    def _format_prior_outputs(prior_outputs: dict[str, Any] | None) -> str:
        """Format prior outputs dict as a prompt section string for template injection.

        #657: ``artifact_contents`` (executor-threaded upstream documents, RC-22)
        renders as full named sections; role entries render their ``summary``
        field — the raw outputs dict carries provenance hashes and wire keys
        that are noise as prompt context.
        """
        if not prior_outputs:
            return ""
        parts = ["\n\n## Prior Analysis from Upstream Roles\n"]
        contents = prior_outputs.get("artifact_contents")
        if isinstance(contents, dict):
            for name, content in contents.items():
                parts.append(f"### {name}\n{content}\n")
        for role, value in prior_outputs.items():
            if role == "artifact_contents":
                continue
            summary = value.get("summary", "") if isinstance(value, dict) else value
            parts.append(f"### {role}\n{summary}\n")
        return "\n".join(parts)

    def _build_render_variables(
        self,
        prd: str,
        prior_outputs: dict[str, Any] | None,
        inputs: dict[str, Any],
    ) -> dict[str, str]:
        """Build template variables for request rendering. Override for custom variables."""
        return {
            "prd": prd,
            "role": self._role,
            "prior_outputs": self._format_prior_outputs(prior_outputs),
        }

    def _artifacts_from_response(
        self, content: str, inputs: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The artifacts a response yields, and any outputs the reading itself produced.

        A handler whose reading needs the task's inputs — the repair handlers apply anchored
        edits to the workspace the task was handed (SIP-0107 §9.2) — overrides this. An
        ``emission_failure`` in the returned outputs is the reading's own verdict and is not
        replaced by the generic no-file marker.
        """
        return self._build_artifacts_from_content(content), {}

    def _build_artifacts_from_content(self, content: str) -> list[dict[str, Any]]:
        """Build artifact list from LLM response content.

        Default wraps the full response as a single markdown document under
        ``self._artifact_name``. Handlers whose LLM emits multi-file source
        output (fenced code blocks, e.g. development.develop and
        development.correction_repair) override this to extract per-file
        artifacts via ``extract_fenced_files``. The default exists so the
        majority of handlers (that produce narrative deliverables) keep
        working without each one re-implementing the wrap.
        """
        return [
            {
                "name": self._artifact_name,
                "content": content,
                "media_type": "text/markdown",
                "type": "document",
            },
        ]

    def _fail_result(
        self,
        start_time: float,
        inputs: dict[str, Any],
        error: str,
        outputs: dict[str, Any] | None = None,
        outcome_class: str | None = None,
        failure_classification: str | None = None,
    ) -> HandlerResult:
        """Build a failure HandlerResult with evidence.

        When ``outcome_class`` is provided (SIP-0086 Stage B), it is written
        to ``outputs["outcome_class"]`` so the executor's correction-routing
        path in ``_handle_task_outcome`` uses the semantic classification
        instead of falling through to the D5 retry-then-SEMANTIC_FAILURE
        fallback. Handlers with structural validation (e.g., missing
        required artifacts) should emit ``TaskOutcome.SEMANTIC_FAILURE``
        with ``FailureClassification.WORK_PRODUCT`` so analysis runs
        against a known classification rather than "unknown".
        """
        duration_ms = (time.perf_counter() - start_time) * 1000
        evidence = HandlerEvidence.create(
            handler_name=self._handler_name,
            task_type=self._task_type,
            duration_ms=duration_ms,
            inputs_hash=self._hash_dict(inputs),
        )
        merged_outputs = dict(outputs or {})
        if outcome_class is not None:
            merged_outputs["outcome_class"] = outcome_class
        if failure_classification is not None:
            merged_outputs["failure_classification"] = failure_classification
        return HandlerResult(
            success=False,
            outputs=merged_outputs,
            _evidence=evidence,
            error=error,
        )

    def _log_no_fenced_blocks(self, content: str, *, excerpt: int = 1000) -> None:
        """Log the truncated raw LLM response when fenced extraction found
        nothing (#130).

        The build/QA handlers otherwise only persist the raw into a
        ``build_warnings.md`` artifact, so a zero-extraction failure leaves no
        signal in the agent logs. The raw is the only way to distinguish a
        thinking-mode token blowout from a prompt/scope formatting failure.
        """
        logger.warning(
            "%s: no fenced code blocks extracted from a %d-char response; raw[:%d]=%r",
            self._handler_name,
            len(content),
            excerpt,
            content[:excerpt],
        )

    async def _apply_emission_retry_feedback(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        user_prompt: str,
    ) -> str:
        """#566: append the parse-failure feedback appendix to a retry prompt.

        The executor sets ``inputs["emission_retry_feedback"]`` (the prior
        attempt's ``emission_failure`` marker) when re-dispatching after a
        zero-extraction failure — without it the retry re-rolls blind on the
        same prior. All instruction prose renders from the managed template
        asset; this method only supplies the data lines. No renderer or no
        marker → prompt unchanged.
        """
        marker = inputs.get("emission_retry_feedback")
        if not isinstance(marker, dict):
            return user_prompt
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            # #1110: loud, because this is the case that makes a retry blind. The executor
            # classified the failure and attached a remedy; with no renderer the appendix
            # is silently dropped and the model re-rolls on the same prior with nothing
            # said. #1289 was this shape — a block computed, threaded, and never rendered —
            # and it went five weeks unnoticed because the only trace was its absence.
            logger.warning(
                "emission retry feedback NOT appended for %s (no request_renderer) — this "
                "retry re-rolls blind on the same prior; signature=%s",
                self._handler_name,
                marker.get("signature") or "none",
            )
            return user_prompt

        expected = [
            str(e)
            for e in (marker.get("expected_artifacts") or inputs.get("expected_artifacts") or [])
            if e
        ]
        expected_files = "\n".join(f"  - `{e}`" for e in expected) or "  - (as named in the task)"
        rendered = await renderer.render(
            "request.cycle_emission_retry_feedback",
            {
                "reason_line": emission_retry_reason_line(marker),
                "expected_files": expected_files,
            },
        )
        # #1110: the positive trace. The pair of lines — the executor's signature and this
        # one — is what makes "the remedy reached the prompt" readable from stored state
        # rather than inferred from the retry having happened at all.
        logger.info(
            "emission retry feedback appended for %s: signature=%s appendix_chars=%d "
            "expected_files=%d",
            self._handler_name,
            marker.get("signature") or "none",
            len(rendered.content or ""),
            len(expected),
        )
        return f"{user_prompt}\n\n{rendered.content}"

    def _resolve_model_budget(
        self,
        inputs: dict[str, Any],
        capability_max_tokens: int,
        default_model: str,
    ) -> tuple[str, int, int | None]:
        """Resolve model name, token budget, and context window from inputs.

        Returns (model_name, max_tokens, context_window).
        """
        agent_model = inputs.get("agent_model") or None
        model_name = agent_model or default_model
        model_spec = get_model_spec(model_name)
        # #2681: one reserve, the composer's and this guard's, so a binding the composer admits is
        # one the guard passes. It clamps the capability's ceiling to the model's completion
        # budget, then adds the thinking its reasoning level buys (#1173).
        max_tokens = completion_reserve(
            self._task_type,
            model_name=model_name,
            agent_model=agent_model,
            agent_overrides=inputs.get("agent_config_overrides", {}),
            capability_max_tokens=capability_max_tokens,
        )
        context_window = model_spec.context_window if model_spec is not None else None
        return model_name, max_tokens, context_window

    def _capability_ceiling(self) -> int | None:
        """This capability's declared completion ceiling, or None if unresolvable.

        Used as the fallback bound for a model with no MODEL_SPECS entry (#1145), so
        the two budget paths agree. Returns None rather than raising: a handler whose
        capability id does not resolve should not lose its LLM call over a budget
        lookup, and None reproduces exactly the old unbounded behaviour for that case
        instead of inventing a number.
        """
        try:
            return get_development_profile(self._task_type).max_completion_tokens
        except Exception:
            return None

    def _output_shape(self, inputs: dict[str, Any]) -> str | None:
        """Which of this capability's outputs this generation produces, or ``None`` (#1285).

        ``None`` for every capability with one output shape, which is all but one — and
        the reasoning declaration then resolves exactly as it did. A capability that has
        two answers this itself rather than letting shared code sniff its inputs: the
        manifest-authoring stage's input contract is enforced
        (``test_the_author_reads_nothing_outside_its_declared_input_contract``), and
        reading `verification_scaffold` here for everyone broke it — correctly, because
        which output a capability produces is the capability's own fact.
        """
        return None

    def _build_chat_kwargs(self, inputs: dict[str, Any]) -> dict[str, Any]:
        """Build chat() kwargs from agent config overrides (SIP-0075 §3.2).

        #1011: without an explicit ``max_completion_tokens`` override, the
        registry's per-model completion clamp applies — previously ``max_tokens``
        was simply omitted here, so every handler riding the base path
        (correction repairs foremost) ran at capability ceilings the clamped
        develop/qa handlers never see (a dev repair emitted 12,314 tokens under
        an 8,192-clamped model, V38 shakedown #2). An explicit override still
        wins, and a model without a registry entry keeps the old behavior —
        the clamp cannot invent a budget for a model it does not know.
        """
        overrides = inputs.get("agent_config_overrides", {})
        agent_model = inputs.get("agent_model") or None
        kwargs: dict[str, Any] = {}
        if agent_model:
            kwargs["model"] = agent_model
        if "temperature" in overrides:
            kwargs["temperature"] = overrides["temperature"]
        if "top_p" in overrides:
            kwargs["top_p"] = overrides["top_p"]
        # #927: keyed on the agent's model exactly as the completion clamp is — a
        # task dispatched without one sends no level, as it gets no clamp.
        reasoning = resolve_reasoning_level(
            self._task_type,
            agent_overrides=overrides,
            model_name=agent_model,
            output_shape=self._output_shape(inputs),
        )
        if "max_completion_tokens" in overrides:
            kwargs["max_tokens"] = overrides["max_completion_tokens"]
        elif agent_model and (spec := get_model_spec(agent_model)) is not None:
            # #1173: output budget plus room for the declared thinking. These two were
            # computed four lines apart and never combined, so a HIGH capability paid
            # for its reasoning out of the document's allowance.
            kwargs["max_tokens"] = spec.default_max_completion + thinking_headroom(reasoning, spec)
        else:
            # #1145: an unregistered model previously fell through with NO max_tokens at
            # all, so the adapter omitted num_predict and the provider's own default
            # applied — the one path with no framework-side bound. Path A
            # (_resolve_model_budget) already falls back to the capability ceiling; this
            # path now agrees with it instead of having no opinion. Deliberately the
            # ceiling and not an invented per-model clamp: guessing a budget for an
            # unknown model is the fallback-that-masks-missing-config this repo bans, and
            # the preflight check added alongside is what stops the model being unknown.
            ceiling = self._capability_ceiling()
            if ceiling is not None:
                kwargs["max_tokens"] = ceiling
        if "timeout_seconds" in overrides:
            kwargs["timeout_seconds"] = overrides["timeout_seconds"]
        if reasoning is not None:
            kwargs["reasoning"] = reasoning
        return kwargs

    # SIP-0086: Output validation and self-evaluation (Stage B)

    async def _validate_output(
        self,
        inputs: dict[str, Any],
        artifacts: list[dict],
        *,
        typed_error_counts: dict[str, int] | None = None,
    ) -> ValidationResult:
        """Validate handler output. Override in build handler subclasses.

        SIP-0092 M1.3: typed-acceptance evaluation may run async work
        (subprocess execution for command_exit_zero); the base method is
        async so subclasses can await without restructuring.
        """
        return ValidationResult(passed=True, summary="No validation configured")

    # ---- SIP-0092 M1.3 typed acceptance (shared seam, #419/#420) ----------
    #
    # Hoisted from DevelopmentDevelopHandler so every cycle handler whose
    # plan task carries typed acceptance criteria enforces them identically
    # (#419: the builder seam silently ignored its contract). Criteria arrive
    # as wire-shape dicts after distributed dispatch; coercion happens in
    # split_acceptance_criteria (#420), never via isinstance filtering here.

    async def _evaluate_typed_acceptance(
        self,
        inputs: dict[str, Any],
        artifacts: list[dict],
        checks: list[dict],
        missing: list[str],
        typed_error_counts: dict[str, int],
    ) -> None:
        """Evaluate typed acceptance criteria, mutating ``checks`` and ``missing`` in place.

        Implements RC-9 (severity × status blocking matrix), RC-9a (error-vs-
        failed wording distinction), RC-9b (per-criterion error count with
        2-strikes escalation), RC-12a (skipped-not-error for unset stack).
        """
        # #1884, SIP-0118 R5.19: an artifact stored for the run and never a file of a tree is
        # neither written into the tree the checks read nor given a check of its own.
        artifacts = [a for a in artifacts if a.get("type") not in NEVER_IN_A_TREE_ARTIFACT_TYPES]
        split = split_acceptance_criteria(inputs.get("acceptance_criteria", []))

        # Prose strings stay informational, evidence-only — same as Rev 1's
        # included_in_evidence behavior. They never block.
        if split.prose:
            checks.append(
                {
                    "check": "acceptance_criteria_prose",
                    "criteria": list(split.prose),
                    "evaluation": "included_in_evidence",
                    "passed": True,
                }
            )

        # #420: disclosed, non-blocking. The parser enforces vocabulary at
        # plan-authoring time, so a row landing here is a transport-shape
        # bug — surface it in evidence rather than misfiling it as prose.
        if split.unparseable:
            checks.append(
                {
                    "check": "acceptance_criteria_unparseable",
                    "criteria": [repr(c) for c in split.unparseable],
                    "evaluation": "unparseable_not_evaluated",
                    "passed": True,
                }
            )

        authored_criteria = list(split.typed)
        resolved_config = inputs.get("resolved_config", {})
        typed_criteria = authored_criteria + _framework_injected_criteria(
            artifacts,
            split.typed,
            scaffold_stack=scaffold_stack_for(resolved_config),
            page_routes=inputs.get(DECLARED_PAGE_ROUTES_KEY),
        )
        if not typed_criteria:
            return

        typed_acceptance_enabled = resolved_config.get("typed_acceptance", True)
        command_acceptance_enabled = resolved_config.get("command_acceptance_checks", True)
        stack = resolve_check_stack(resolved_config)

        with tempfile.TemporaryDirectory(prefix="squadops-typed-acc-") as tmpdir_str:
            workspace_root = Path(tmpdir_str)
            # #643: materialize the accepted workspace tree first (executor
            # threads it — scaffold siblings included), then this task's own
            # artifacts on top so the candidate supersedes its own slots.
            # Runtime-level checks (module_imports) false-fail contract-
            # mandated sibling imports in a task-artifacts-only workspace.
            workspace_files = inputs.get("acceptance_workspace_files") or {}
            if workspace_files:
                self._materialize_artifacts(
                    [
                        {"name": name, "content": content}
                        for name, content in workspace_files.items()
                    ],
                    workspace_root,
                )
            self._materialize_artifacts(artifacts, workspace_root)

            for check_index, criterion in enumerate(typed_criteria):
                outcome = await evaluate_criterion(
                    criterion,
                    workspace_root,
                    stack=stack,
                    typed_acceptance_enabled=typed_acceptance_enabled,
                    command_acceptance_enabled=command_acceptance_enabled,
                )
                check_record = acceptance_check_record(
                    criterion,
                    outcome,
                    check_index,
                    check_index < len(authored_criteria),
                    inputs.get("subtask_index"),
                )
                checks.append(check_record)

                # Issue #83: per-check observability. Without these the M1.3
                # path is invisible to operators — see issue body for context.
                blocking = criterion.severity == "error" and outcome.status in {"failed", "error"}
                log_fn = logger.info if blocking else logger.debug
                log_fn(
                    "typed_acceptance_check subtask=%s check=%s severity=%s status=%s blocking=%s reason=%s",
                    inputs.get("subtask_index"),
                    criterion.check,
                    criterion.severity,
                    outcome.status,
                    blocking,
                    outcome.reason or "",
                )

                if apply_blocking_matrix(criterion, outcome, missing, typed_error_counts):
                    self._escalate_persistent_evaluator_error(criterion, outcome)

    # Shared with the executor-side patch verification (#389) — one
    # materializer, one safety policy.
    _materialize_artifacts = staticmethod(materialize_artifacts)

    @staticmethod
    def _escalate_persistent_evaluator_error(criterion: TypedCheck, outcome: CheckOutcome) -> None:
        """RC-9b: surface a persistent evaluator error outside the self-eval feedback loop.

        Logged at WARNING with structured fields; the correction protocol
        and operator-facing surfaces consume the log. A first-class
        escalation channel is a follow-up if/when the prompt-feedback
        suppression proves insufficient.
        """
        logger.warning(
            "typed_check_evaluator_error_escalated",
            extra={
                "check": criterion.check,
                "severity": criterion.severity,
                "fingerprint": criterion.fingerprint(),
                "reason": outcome.reason,
                "actual": outcome.actual,
            },
        )

    @staticmethod
    def _build_self_eval_prompt(
        validation: ValidationResult,
        artifacts: list[dict],
    ) -> str:
        """Build follow-up prompt for self-evaluation after validation failure."""
        artifact_names = [a.get("name", "") for a in artifacts]
        parts = [
            "Your previous response was incomplete. Here is what's missing:\n\n",
            f"**Validation Summary:** {validation.summary}\n\n",
        ]
        if validation.missing_components:
            parts.append(f"**Missing Components:** {', '.join(validation.missing_components)}\n\n")
        parts.append(f"**Files You Already Produced:** {', '.join(artifact_names)}\n\n")
        parts.append(
            "Please produce ONLY the missing files. Use the same fenced code block format "
            "(```language:path/to/file```). Do not reproduce files you already generated."
        )
        return "".join(parts)

    @staticmethod
    def _pass_shown_files(validation: ValidationResult, artifacts: list[dict]) -> list[str]:
        """The files a pass is shown and may edit (SIP-0086 §12a change 3): each file a
        blocking-failed row names that the task already produced. A missing file has no current
        content to show; it is emitted whole."""

        produced = {str(a.get("name")) for a in artifacts if a.get("name")}
        named = [
            str(row_file(row))
            for row in validation.checks or ()
            if isinstance(row, dict) and row_is_blocking_failure(row) and row_file(row)
        ]
        return sorted({path for path in named if path in produced})

    async def _build_pass_prompt(
        self,
        renderer: Any,
        validation: ValidationResult,
        artifacts: list[dict],
        shown: list[str],
    ) -> tuple[str, dict[str, int]]:
        """A pass's follow-up and the edit form it offered (SIP-0086 §12a change 3): every failing
        row with what it reported, the current content of the files it may edit, how to edit
        them, and how to dispute a check — from assets. Without a renderer, the prompt a pass
        always had, and no edit form."""
        if renderer is None:
            return self._build_self_eval_prompt(validation, artifacts), {}

        names = [str(a.get("name")) for a in artifacts if a.get("name")]
        variables = {
            "validation_summary": validation.summary or "(none)",
            "failing_checks": "\n".join(failing_check_lines(validation.checks))
            or "- (no check row)",
            "produced_files": ", ".join(f"`{n}`" for n in names) or "(none)",
        }
        if validation.missing_components:
            variables["missing_components"] = "**Missing components:** " + ", ".join(
                f"`{m}`" for m in validation.missing_components
            )
        offered: dict[str, int] = {}
        if shown:
            base = {str(a["name"]): str(a.get("content") or "") for a in artifacts if a.get("name")}
            blocks = "\n\n".join(verbatim_block(path, base[path]) for path in shown)
            current = await renderer.render(
                "request.cycle_repair_current_files", {"current_files": blocks}
            )
            lines, offered = editable_file_lines(shown, base)
            form = await renderer.render(
                "request.cycle_repair_anchored_edit_appendix", {"editable_files": "\n".join(lines)}
            )
            variables["current_files_section"] = current.content
            variables["anchored_edit_section"] = form.content
        disputes = await self._disputed_checks_section(
            renderer, failing_row_identities(validation.checks)
        )
        if disputes:
            variables["disputed_checks_section"] = disputes
        closing = (
            "request.cycle_self_eval_closing_edits"
            if offered
            else "request.cycle_self_eval_closing_whole_file"
        )
        variables["closing_instruction"] = (await renderer.render(closing, {})).content
        rendered = await renderer.render("request.cycle_self_eval_followup", variables)
        return rendered.content, offered

    def _pass_edits(
        self,
        context: ExecutionContext,
        source: str,
        artifacts: list[dict],
        offered: dict[str, int],
        followup: SelfEvalFollowup,
    ) -> tuple[list[dict], dict[str, Any] | None]:
        """A pass's files: its edits applied to the files it was shown, in one transaction
        (SIP-0107 §14), beside the files it emitted whole — or nothing from it when the
        transaction is refused. A response with no edit fence is read as it always was."""

        parse = parse_anchored_edits(source)
        body = strip_edit_blocks(source) if parse.found else source
        whole = [
            artifact
            for f in extract_fenced_files(body)
            if (artifact := followup.artifact_for(f)) is not None
        ]
        if not parse.found:
            return whole, None
        base = {str(a["name"]): str(a.get("content") or "") for a in artifacts if a.get("name")}
        application = apply_anchored_edits(
            parse,
            base,
            writable=list(offered),
            producer=str(self._task_type),
            task_id=str(getattr(context, "task_id", "") or ""),
            whole_file_paths=[str(a.get("name") or "") for a in whole],
        )
        record = application.record()
        if not application.accepted:
            return [], record
        # #1897: an edit keeps the type of the file it edits. Typed by path, a qa suite's file
        # read "source" and left the suite the pass had just repaired.
        types = {str(a["name"]): a.get("type") for a in artifacts if a.get("name")}
        edited = []
        for path, text in sorted(application.outcome.changed_files().items()):
            artifact_type, media_type = _classify_file(path)
            edited.append(
                {
                    "name": path,
                    "content": text,
                    "media_type": media_type,
                    "type": types.get(path) or artifact_type,
                }
            )
        return edited + whole, record

    def _record_pass_form(
        self,
        offered: dict[str, int],
        new_artifacts: list[dict],
        edit_record: dict[str, Any] | None,
        artifacts: list[dict],
        pass_number: int,
        evidence_extra: dict[str, Any],
    ) -> None:
        """One line per pass offered the edit form: the form its response took, beside what it
        was offered (SIP-0086 §12a change 3, recorded like a repair's — SIP-0107 §46k, §46o). Its
        own marker, so a pass never counts as a repair in §46a's per-cell count."""
        import json

        outputs: dict[str, Any] = {"artifacts": new_artifacts}
        if edit_record is not None:
            outputs["anchored_edits"] = edit_record
        base_chars = {
            str(a["name"]): len(str(a.get("content") or "")) for a in artifacts if a.get("name")
        }
        reading = {"pass": pass_number, **revision_form_reading(offered, outputs, base_chars)}
        evidence_extra.setdefault("self_eval_revision_forms", []).append(reading)
        logger.info(
            "self_eval_revision_form %s",
            json.dumps(
                {"handler": self._handler_name, "task_type": str(self._task_type), **reading},
                sort_keys=True,
            ),
        )

    @staticmethod
    def _merge_artifacts(
        existing: list[dict],
        new: list[dict],
        evidence: dict,
    ) -> list[dict]:
        """Merge new artifacts into existing, replacing files with same name.

        RC-7: The merged set is the authoritative candidate for revalidation.
        All additions and replacements are recorded in evidence.
        """
        by_name = {a["name"]: a for a in existing}
        merge_log: list[dict] = []

        for art in new:
            name = art["name"]
            if name in by_name:
                merge_log.append(
                    {
                        "action": "replaced",
                        "name": name,
                        "old_size": len(by_name[name].get("content", "")),
                        "new_size": len(art.get("content", "")),
                    }
                )
            else:
                merge_log.append(
                    {
                        "action": "added",
                        "name": name,
                        "size": len(art.get("content", "")),
                    }
                )
            by_name[name] = art

        evidence.setdefault("self_eval_merge_log", []).extend(merge_log)
        return list(by_name.values())

    async def _validated(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        artifacts: list[dict],
        *,
        typed_error_counts: dict[str, int],
    ) -> ValidationResult:
        """``_validate_output``, with any row a declared fault plants into this task's own
        evaluation (1.8.2 plan §4.1 ``false-criterion``). The row is judged like any other —
        the pass that follows sees it, and may dispute it — and the summary is recounted, so a
        planted failure reads as the check failure it imitates."""

        validation = await self._validate_output(
            inputs, artifacts, typed_error_counts=typed_error_counts
        )
        planted = planted_rows(
            artifacts,
            handler_name=self._handler_name,
            task_id=str(getattr(context, "task_id", "") or ""),
            resolved_config=inputs.get("resolved_config"),
            inputs=inputs,
        )
        if not planted:
            return validation
        checks = [*validation.checks, *planted]
        typed = [c for c in checks if str(c.get("check", "")).startswith("acceptance:")]
        failed = sum(
            1 for c in typed if c.get("status") in (ResultStatus.FAILED, ResultStatus.ERROR)
        )
        kept = [
            part
            for part in (validation.summary or "").split("; ")
            if part and part != "All checks passed" and not part.startswith("Typed checks failed")
        ]
        summary = "; ".join([*kept, f"Typed checks failed: {failed} of {len(typed)}"])
        return dataclasses.replace(validation, passed=False, checks=checks, summary=summary)

    async def _self_evaluate(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        *,
        validation: ValidationResult,
        artifacts: list[dict],
        evidence_extra: dict[str, Any],
        typed_error_counts: dict[str, int],
        transcript: tuple[str, str, str],
        chat_kwargs: dict[str, Any],
        started: float,
        rendered: object | None,
        followup: SelfEvalFollowup,
    ) -> tuple[ValidationResult, list[dict]]:
        """Re-ask until validation passes or the passes run out (SIP-0086; register entry 39).

        Called on a failed validation. Each pass replays the whole transcript — system,
        the original user prompt, the first response, the follow-up — with the first
        call's kwargs, lets ``followup`` take what its output shape handles, merges the
        extracted files and re-validates the MERGED set (RC-7). ``typed_error_counts`` is
        the caller's, shared across passes and dropped with the ``handle()`` that owns it
        (#670 / RC-9b). Returns the final validation and artifact set; banks the pass
        count as ``self_eval_passes``.
        """

        system_prompt, user_prompt, content = transcript
        # SIP-0086 §12a change 1: the depth is the request profile's, required. It was read
        # with a default of 1 here, so a profile that never said how deep its loop runs got
        # one pass by accident.
        resolved = inputs.get("resolved_config") or {}
        if "max_self_eval_passes" not in resolved:
            raise ValueError(
                "resolved_config.max_self_eval_passes is required: the cycle's request profile "
                "declares how many self-evaluation passes a task gets (SIP-0086 §12a)"
            )
        max_self_eval = int(resolved["max_self_eval_passes"])
        self_eval_count = 0

        renderer = getattr(context.ports, "request_renderer", None)
        while not validation.passed and self_eval_count < max_self_eval:
            self_eval_count += 1
            shown = self._pass_shown_files(validation, artifacts) if followup.edits_offered else []
            followup_prompt, offered = await self._build_pass_prompt(
                renderer, validation, artifacts, shown
            )
            followup_prompt += await followup.prompt_suffix(context, evidence_extra)

            try:
                _, followup_content = await self._llm_call(
                    context,
                    [
                        ChatMessage(role="system", content=system_prompt),
                        ChatMessage(role="user", content=user_prompt),
                        ChatMessage(role="assistant", content=content),
                        ChatMessage(role="user", content=followup_prompt),
                    ],
                    chat_kwargs,
                    inputs=inputs,
                    started=started,
                    shape_label=f"{self._handler_name}:self_eval",
                    rendered=rendered,
                    attempt=self_eval_count + 1,
                    # SIP-0086 §12a change 1: booked under its own key in the usage ledger.
                    self_eval_pass=True,
                )
            except LLMError as exc:
                logger.warning(
                    "Self-eval LLM call failed for %s: %s",
                    self._handler_name,
                    exc,
                )
                break

            source, artifacts = followup.absorb(
                followup_content, artifacts, evidence_extra, self_eval_count
            )
            # #2612: a pass revises the files it was shown, and its removals are refused by name:
            # the task's first emission is where a removal is read and judged.
            refused = extract_fenced_deletions(source)
            if refused.found:
                evidence_extra.setdefault(DELETIONS_REFUSED_KEY, []).extend(
                    {"path": path, "reason": "self_eval_pass", "pass": self_eval_count + 1}
                    for path in (*refused.paths, *(m[0] for m in refused.malformed))
                )
            if offered:
                new_artifacts, edit_record = self._pass_edits(
                    context, source, artifacts, offered, followup
                )
                self._record_pass_form(
                    offered, new_artifacts, edit_record, artifacts, self_eval_count, evidence_extra
                )
            else:
                new_artifacts = [
                    artifact
                    for f in extract_fenced_files(source)
                    if (artifact := followup.artifact_for(f)) is not None
                ]
            artifacts = self._merge_artifacts(artifacts, new_artifacts, evidence_extra)
            # #1716: a declared fault whose seam lies downstream of this loop is held through
            # the pass, so the task hands on the defect the diagnostic declared. A no-op for a
            # cycle that declares none.
            artifacts = held_through_pass(
                artifacts,
                handler_name=self._handler_name,
                task_id=str(getattr(context, "task_id", "") or ""),
                resolved_config=inputs.get("resolved_config"),
                inputs=inputs,
                pass_index=self_eval_count,
            )
            followup.after_merge(artifacts, evidence_extra)
            validation = await self._validated(
                context, inputs, artifacts, typed_error_counts=typed_error_counts
            )

        evidence_extra["self_eval_passes"] = self_eval_count
        return validation, artifacts

    def _no_fenced_blocks_result(
        self,
        start_time: float,
        inputs: dict[str, Any],
        content: str,
        response: ChatMessage,
        chat_kwargs: dict[str, Any],
    ) -> HandlerResult:
        """The failure for a response with nothing extractable (#566, #1372; entry 45).

        The raw response is logged and stored as ``build_warnings.md``, and
        ``emission_failure`` carries what was written, so the executor's retry tells the
        model its own output instead of re-rolling blind and the locus classifier reads a
        producing-side signal.
        """

        self._log_no_fenced_blocks(content)
        return self._fail_result(
            start_time,
            inputs,
            "No valid fenced code blocks found",
            outputs={
                "artifacts": [
                    {
                        "name": "build_warnings.md",
                        "content": content,
                        "media_type": "text/markdown",
                        "type": "document",
                    }
                ],
                "emission_failure": no_fenced_blocks_failure(
                    len(content),
                    inputs.get("expected_artifacts"),
                    completion_tokens=response.completion_tokens,
                    completion_cap=chat_kwargs.get("max_tokens"),
                    content=content,
                    termination=response.termination,
                ),
            },
        )

    @staticmethod
    def _validation_record(validation: ValidationResult) -> dict[str, Any]:
        """The validation as banked evidence: the same five fields on every producer."""
        return {
            "passed": validation.passed,
            "checks": validation.checks,
            "missing_components": validation.missing_components,
            "coverage_ratio": validation.coverage_ratio,
            "summary": validation.summary,
        }

    @staticmethod
    def _prompt_provenance(assembled: Any, rendered: Any) -> dict[str, Any]:
        """Prompt provenance for artifact traceability (SIP-0084 §10)."""
        provenance: dict[str, Any] = {
            "system_prompt_bundle_hash": assembled.assembly_hash,
        }
        if rendered is not None:
            provenance["request_template_id"] = rendered.template_id
            provenance["request_template_version"] = rendered.template_version
            provenance["request_render_hash"] = rendered.render_hash
            provenance["prompt_environment"] = "production"
        return provenance

    @staticmethod
    def _attach_outcome(
        outputs: dict[str, Any],
        validation: ValidationResult,
        evidence_extra: dict[str, Any],
    ) -> None:
        """Classify the outcome and attach the validation evidence on BOTH branches.

        A validation failure is a SEMANTIC_FAILURE of the work product (SIP-0086 Phase 6).
        ``validation_result`` rides the passing branch too (#597, #1271; entry 46): the
        ledger supersedes per ``(check_id, subject)``, so a check that only ever appears
        when it fails can never be superseded by its own later pass.
        """

        if validation.passed:
            outputs["outcome_class"] = TaskOutcome.SUCCESS
        else:
            outputs["outcome_class"] = TaskOutcome.SEMANTIC_FAILURE
            outputs["failure_classification"] = FailureClassification.WORK_PRODUCT
        if "validation_result" in evidence_extra:
            outputs["validation_result"] = evidence_extra["validation_result"]
        # #1710: the revision forms a task's own passes took are its record, carried in its
        # outputs on both branches so the run keeps them; a log line dies with the container.
        for key in ("self_eval_revision_forms", "qa_retake_revision_form"):
            if key in evidence_extra:
                outputs[key] = evidence_extra[key]

    def _finish(
        self,
        start_time: float,
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        validation: ValidationResult,
        evidence_extra: dict[str, Any],
    ) -> HandlerResult:
        """The result of a generation that produced something: evidence, then the verdict."""
        duration_ms = (time.perf_counter() - start_time) * 1000
        evidence = HandlerEvidence.create(
            handler_name=self._handler_name,
            task_type=self._task_type,
            duration_ms=duration_ms,
            inputs_hash=self._hash_dict(inputs),
            outputs_hash=self._hash_dict(outputs),
            metadata=evidence_extra if evidence_extra else None,
        )
        return HandlerResult(
            success=validation.passed,
            outputs=outputs,
            _evidence=evidence,
            error=validation.summary if not validation.passed else None,
        )

    async def handle(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
    ) -> HandlerResult:
        start_time = time.perf_counter()

        prd = inputs.get("prd", "")
        prior_outputs = inputs.get("prior_outputs")

        # SIP-0084: dual-path — use request renderer when available
        rendered = None
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is not None:
            variables = self._build_render_variables(prd, prior_outputs, inputs)
            rendered = await renderer.render(self._request_template_id, variables)
            user_prompt = rendered.content
        else:
            user_prompt = self._build_user_prompt(prd, prior_outputs, inputs)

        # #1372: one path, every subclass. `develop` and `qa.test` applied the aimed
        # retry feedback in their own overrides; every handler riding this generic path —
        # each repair handler among them — re-rolled blind on the same prior, because the
        # executor threaded a marker nobody rendered. Presence-keyed, so a first attempt
        # is byte-for-byte what it was.
        user_prompt = await self._apply_emission_retry_feedback(context, inputs, user_prompt)

        # SIP-0108 §10i: the identity layer is what this process IS (``context.role_id``,
        # resolved by the entrypoint), not the handler's step role. On a squad container the
        # two coincide for every registered handler; on a generalist process they do not.
        assembled = context.ports.prompt_service.get_system_prompt(context.role_id)
        system_prompt = assembled.content

        chat_kwargs = self._build_chat_kwargs(inputs)
        if self._guards_prompt_window:
            model_name = chat_kwargs.get("model") or context.ports.llm.default_model
            spec = get_model_spec(model_name)
            try:
                user_prompt = _guard_prompt_size(
                    system_prompt,
                    user_prompt,
                    int(chat_kwargs.get("max_tokens") or 0),
                    spec.context_window if spec is not None else None,
                    model_name,
                    truncatable=False,
                )
            except ValueError as exc:
                return self._fail_result(start_time, inputs, str(exc))

        messages = [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]

        # #929: the call and everything that must follow it. The generic path's
        # prompt-layer identity is passed rather than derived — its system layer is
        # `{role}-system`, not `{role}-cycle-system`, and #929 named re-grouping these
        # traces a data decision rather than a refactor.

        try:
            response, content = await self._llm_call(
                context,
                messages,
                chat_kwargs,
                inputs=inputs,
                started=start_time,
                apply_fault=True,
                fault_config=inputs.get("resolved_config"),
                rendered=rendered,
                layers=PromptLayerMetadata(
                    prompt_layer_set_id=f"{self._role}-cycle",
                    layers=(
                        PromptLayer(layer_type="system", layer_id=f"{self._role}-system"),
                        PromptLayer(layer_type="user", layer_id=f"cycle-{self._task_type}"),
                    ),
                ),
            )
        except LLMError as exc:
            logger.warning(
                "LLM call failed for %s: %s",
                self._handler_name,
                exc,
            )
            return self._fail_result(start_time, inputs, str(exc))

        prd_summary = str(prd)[:80] if prd else "(no PRD)"

        # SIP-0084 §10: build prompt provenance for artifact traceability
        provenance = self._prompt_provenance(assembled, rendered)

        artifacts, response_outputs = self._artifacts_from_response(content, inputs)
        outputs = {
            "summary": f"[{self._role}] {prd_summary}",
            "role": self._role,
            "artifacts": artifacts,
            # #431: generated-vs-stored accounting — repair emissions route
            # through this base handle, and the repair path is where the
            # production exhibit burned its budget regenerating into a loss
            "emission_stats": emission_stats(len(content), artifacts),
            "prompt_provenance": provenance,
            **response_outputs,
        }
        self._mark_contentless(outputs, content, artifacts, inputs, response, chat_kwargs)

        duration_ms = (time.perf_counter() - start_time) * 1000

        evidence = HandlerEvidence.create(
            handler_name=self._handler_name,
            task_type=self._task_type,
            duration_ms=duration_ms,
            inputs_hash=self._hash_dict(inputs),
            outputs_hash=self._hash_dict(outputs),
        )

        return HandlerResult(
            success=True,
            outputs=outputs,
            _evidence=evidence,
        )

    @staticmethod
    def _mark_contentless(
        outputs: dict[str, Any],
        content: str,
        artifacts: list[dict],
        inputs: dict[str, Any],
        response: ChatMessage,
        chat_kwargs: dict[str, Any],
    ) -> None:
        """Mark an empty or contentless emission on the generic path, mutating ``outputs``.

        Moved from ``handle`` (#1994).
        """
        # #2612: a response whose one act is a removal emitted no file, and is not contentless.
        if (
            (not content.strip() or not artifacts)
            and "emission_failure" not in outputs
            and not outputs.get(DELETIONS_KEY)
        ):
            # #998: an EMPTY emission on the generic path — which every repair handler
            # rides — carried no marker at all, so the correction loop could refund the
            # round (#1053) but never say what kind of nothing it was. Three of the
            # eleven repair rounds in the 1.6.3 set's reds were exactly this.
            #
            # #1372 widens it from empty to CONTENTLESS. `not artifacts` is the precise
            # discriminator and not a guess: the default `_build_artifacts_from_content`
            # wraps any prose into one document artifact, so an empty list can only come
            # from a handler that overrides it to extract fences — and for those,
            # extracting nothing IS the failure. The old comment's carve-out ("a
            # document-producing handler legitimately emits no fences") is preserved by
            # construction rather than by the `content.strip()` proxy, which flagged a
            # paragraph of intent as a success and sent it to the correction loop with no
            # marker and therefore no retry.

            outputs["emission_failure"] = no_fenced_blocks_failure(
                len(content),
                inputs.get("expected_artifacts"),
                completion_tokens=response.completion_tokens,
                completion_cap=chat_kwargs.get("max_tokens"),
                content=content,
                termination=response.termination,
            )

    def _resolve_artifact_content(
        self,
        inputs: dict[str, Any],
        filename_substring: str,
    ) -> str | None:
        """Resolve artifact content by filename substring from inputs."""
        contents = inputs.get("artifact_contents", {})
        for key, value in contents.items():
            if filename_substring in key:
                return value
        return None

    async def _resolve_with_vault_fallback(
        self,
        inputs: dict[str, Any],
        filename_substring: str,
    ) -> str | None:
        """Resolve artifact content with vault fallback (D3).

        Tries ``artifact_contents`` first, falls back to
        ``artifact_vault.retrieve()`` using ``artifact_refs`` when
        the content was not pre-resolved (e.g., 512KB limit exceeded).
        """
        result = self._resolve_artifact_content(inputs, filename_substring)
        if result is not None:
            return result

        vault = inputs.get("artifact_vault")
        refs = inputs.get("artifact_refs", [])
        if not vault or not refs:
            return None

        for ref_id in refs:
            try:
                ref, content_bytes = await vault.retrieve(ref_id)
                if filename_substring in ref.filename:
                    return content_bytes.decode(errors="replace")
            except Exception:
                logger.debug(
                    "Vault fallback: failed to retrieve %s",
                    ref_id,
                    exc_info=True,
                )
        return None

    async def _llm_call(
        self,
        context: ExecutionContext,
        messages: list[ChatMessage],
        chat_kwargs: dict[str, Any],
        *,
        inputs: dict[str, Any],
        started: float,
        shape_label: str | None = None,
        apply_fault: bool = False,
        fault_config: dict[str, Any] | None = None,
        record: bool = True,
        rendered: object | None = None,
        layers: PromptLayerMetadata | None = None,
        attempt: int | None = None,
        self_eval_pass: bool = False,
    ) -> tuple[ChatMessage, str]:
        """One LLM call and the sequence that must follow it (#929).

        Seventeen call sites is not the problem — each builds a different prompt,
        parses a different response and fails differently, which is what the port is
        for. The ~10 lines *wrapped around* each call were the problem: read the
        content, apply a declared fault, log the emission shape, measure, record the
        generation. Copy-pasted, so a cross-cutting concern added to the sequence had
        to be added seventeen times or go dark in sixteen. That is exactly how #924's
        emission capture ended up covering one seam of thirteen, and how ten of the
        seventeen seams came to record no generation at all (#1206) — including both
        self-eval second calls and every impl handler, two of them declared
        ``ReasoningLevel.HIGH``.

        What stays with the caller: building ``messages`` and ``chat_kwargs``, the
        prompt-size guard (only develop and qa_test guard, and only their primary
        call), parsing the response, and ``except LLMError`` — every site returns a
        different failure (``NEEDS_REPLAN`` outputs, a bare failure, ``None`` so the
        caller fails the task), so folding the error path in would have to pick one.
        This owns the success sequence and nothing else; ``LLMError`` propagates.

        ``started`` is the *handler's* start, not the call's: today's latency figures
        measure from ``handle()`` and this preserves that rather than quietly narrowing
        what ``latency_ms`` means.

        ``record=False`` has exactly one caller, and it is not an exemption: the
        manifest-authoring loop records the same generation through the same
        ``_record_generation``, only *after* its validator has ruled, so the record can
        carry the verdict (#1172). Recording at call time as well would double-count
        it. Defaulting to True is the point — a new seam records unless someone opts
        out in writing, which is the inverse of how ten of them went dark.

        The recorded prompt is the caller's last message — the user turn at every
        primary (D12's note, appended after it, is not the prompt) and the corrective
        feedback at every re-ask, which is what
        ``prompt_text`` meant at each of the seven sites that already recorded one.
        Reading it off ``messages`` rather than taking it as an argument is what stops
        the two drifting apart.
        """
        # D12 (#2253): a step declared ``first_call_keeps_reasoning_short`` is sent the note on its
        # first call, after the caller's messages. A self-evaluation pass is a later call. The
        # envelope captures what the model is sent, note included.
        if isinstance(context.skill_stop, SkillStop):
            # SIP-0116 §17o: an earlier answer of this task was a declared stop. A seam whose
            # own loop asks again is ended here, before the model is called.
            raise SkillStopped(context.skill_stop)
        first_messages = (
            messages if self_eval_pass else await self._first_call_messages(context, messages)
        )
        self._capture_authoring_envelope(context, first_messages, chat_kwargs, rendered)
        # 1.8.2 item 2: a call that spent its whole completion budget and wrote nothing is
        # asked again once, with that fact. The loop keeps ONE call and one sequence: every
        # call — the discarded one included — is accounted, shape-logged and recorded here,
        # and the declared fault applies only to the emission this returns.
        call_messages = first_messages
        # #3494: the re-ask of an exhausted call may carry a larger budget than the first call's.
        call_kwargs = chat_kwargs
        retried = False
        label = shape_label or self._handler_name
        while True:
            # SIP-0108 §4.1: every invocation is accounted exactly once, including one that
            # raises before any usage exists — undercounting failed calls makes the worse arm
            # cheaper.
            response, took_ms = await self._answer(
                context, call_messages, call_kwargs, label=label, self_eval_pass=self_eval_pass
            )
            context.llm_usage.record_generation(
                response,
                took_ms,
                self_eval_pass=self_eval_pass,
                ended_at_budget=reached_cap(
                    response.completion_tokens, call_kwargs.get("max_tokens"), response.termination
                ),
            )
            # SIP-0096 §17a: a dispute block is the producer's voice, never a file. Stripped
            # before anything reads the response, so no extractor can store it as one.
            content, disputes = split_disputed_checks(response.content)
            context.disputed_checks.extend(d for d in disputes if d not in context.disputed_checks)
            exhausted = (
                None
                if retried
                else await self._cap_exhausted_retry(context, response, content, chat_kwargs, label)
            )
            retry_fact, retry_cap = exhausted if exhausted is not None else (None, None)
            # #2149: a call the budget stopped mid-block. The cut block is dropped here, before
            # any parser can take it as written (#431's close at EOF would), and the call is asked
            # again once, as an exhausted one is. ``cut`` is what was dropped, for the shape log.
            cut: str | None = None
            if retry_fact is None:
                content, cut, retry_fact, retry_cap = await self._cap_truncated(
                    context, response, content, call_kwargs, label, retried
                )

            # #1251: a declared fault transforms the emission HERE, before the shape is
            # logged, so every readout downstream reads one consistent emission and the log
            # records what the handler actually got. A normal cycle declares none and this
            # returns the emission unchanged. The seams ``INJECTED_TASKS`` names are wired for
            # it; the rest pass ``apply_fault=False`` and stay unreachable by a declaration. A
            # discarded cap-exhausted emission is not the one the handler gets.
            if apply_fault and retry_fact is None:
                content = inject_fault(
                    content,
                    handler_name=self._handler_name,
                    task_id=context.task_id,
                    resolved_config=fault_config,
                    inputs=inputs,
                )
                # 1.8.2 item 15: a declared hold stops answering here, after the model returned.
                await hold_fault(
                    content,
                    handler_name=self._handler_name,
                    task_id=context.task_id,
                    resolved_config=fault_config,
                    inputs=inputs,
                )

            # #924: unconditional, and deliberately NOT inside the observability gate below
            # — that gate is ``llm_obs and correlation_context``, so a capture placed there
            # would go missing in exactly the setups where the emission is unexplained. The
            # discarded emission is logged under its own label, so a record counts it.
            log_emission_shape(
                label
                if retry_fact is None and cut is None
                else f"{label}:{SIGNATURE_CAP_TRUNCATED if cut is not None else 'cap_exhausted'}",
                content,
                response.completion_tokens,
                response.reasoning_tokens,
                response.reasoning_text,
            )

            # #1206: every seam, not the seven that happened to have the line. A record
            # subset that does not announce itself is worse than an absent one — LangFuse
            # read 26 of 35 calls on the 2026-08-31 pair and ``gens_per_task`` read exactly
            # 1.00, which looks like an invariant and was the second call dropped each time.
            if record:
                self._record_generation(
                    context,
                    # The caller's last message, or the re-ask's fact: never D12's note.
                    call_messages[-1].content if retried else messages[-1].content,
                    content,
                    (time.perf_counter() - started) * 1000,
                    chat_kwargs.get("model"),
                    rendered=rendered,
                    chat_response=response,
                    reasoning=chat_kwargs.get("reasoning"),
                    layers=layers,
                    attempt=attempt,
                )
            if retry_fact is None:
                # SIP-0116 §17o: an answer that is a stop one of the task's skills declares
                # ends the task here, after the call was accounted, logged and recorded as any
                # other, and before any parser reads it.
                stop = read_stop(inputs.get(SKILLS_INPUT), content)
                if stop is not None:
                    context.skill_stop = stop
                    if not record:
                        # The one caller that records after its validator rules (#1172) never
                        # gets that far with a stop, so the generation is recorded here.
                        self._record_generation(
                            context,
                            call_messages[-1].content if retried else messages[-1].content,
                            content,
                            (time.perf_counter() - started) * 1000,
                            chat_kwargs.get("model"),
                            rendered=rendered,
                            chat_response=response,
                            reasoning=chat_kwargs.get("reasoning"),
                            layers=layers,
                            attempt=attempt,
                        )
                    raise SkillStopped(stop)
                return response, content
            retried = True
            call_messages = [*first_messages, ChatMessage(role="user", content=retry_fact)]
            if retry_cap is not None:
                call_kwargs = {**chat_kwargs, "max_tokens": retry_cap}

    @staticmethod
    async def _answer(
        context: ExecutionContext,
        messages: list[ChatMessage],
        kwargs: dict[str, Any],
        *,
        label: str,
        self_eval_pass: bool,
    ) -> tuple[ChatMessage, float]:
        """The model's answer to one call and the milliseconds it took, waited for while the
        server is away (#3799), with each failed call in the task's usage.

        A failure of the infrastructure is left on ``context.infrastructure_block``: a prompt that
        did not fit the served window (SIP-0111 §5.2), or a server that stayed away. Every site's
        own ``except LLMError`` still runs, and the executor ends the task on the block. A task
        waits out one absence: its later calls ask an absent server once.
        """

        async def ask() -> ChatMessage:
            return await context.ports.llm.chat_stream_with_usage(messages, **kwargs)

        away = (context.infrastructure_block or {}).get("reason") == MODEL_SERVER_AWAY
        try:
            answered = await asked_through_an_absence(
                ask,
                failed=partial(context.llm_usage.record_failed_call, self_eval_pass=self_eval_pass),
                who=f"{label} task={context.task_id}",
                patience=0.0 if away else GIVE_UP_SECONDS,
            )
        except LLMServerAwayError as exc:
            if not away:  # the first call's evidence holds the wait, and a later one didn't wait
                context.infrastructure_block = exc.evidence()
            raise
        except LLMContextOverflowError as exc:
            context.infrastructure_block = exc.evidence()
            raise
        if away:
            context.infrastructure_block = None  # it came back, so the task's end is its own
        return answered

    def _capture_authoring_envelope(
        self,
        context: ExecutionContext,
        messages: list[ChatMessage],
        chat_kwargs: dict[str, Any],
        rendered: object | None,
    ) -> None:
        """Capture this task's authoring replay envelope before its first model call, once.

        Moved from ``_llm_call`` (#1994): it runs once before the call loop, and changes for its
        own reason.
        """
        # SIP-0110 §0.11 (#2105): an authoring seam's first call is captured before the model is
        # asked, once per task, and its capture time is the task's pre-authoring cutoff. A
        # re-ask or a self-eval call is the same authoring: the envelope already holds what it
        # was given.
        # Beside the authoring, never in its way: a capture that fails is logged, the call goes
        # ahead, and the reconstruction proof is what finds the missing envelope.
        if isinstance(context.authoring_inputs, dict) and context.authoring_envelope is None:
            try:
                context.authoring_envelope = self._authoring_envelope(
                    context, messages, chat_kwargs, rendered
                )
            except Exception:
                logger.warning(
                    "authoring_envelope_not_captured",
                    extra={"task_id": context.task_id, "handler": self._handler_name},
                    exc_info=True,
                )

    def _authoring_envelope(
        self,
        context: ExecutionContext,
        messages: list[ChatMessage],
        chat_kwargs: dict[str, Any],
        rendered: object | None,
    ) -> dict[str, Any]:
        """The authoring replay envelope for this task's first call (SIP-0110 §0.11), as a dict."""
        from datetime import UTC, datetime

        task_type = context.authoring_task_type or str(self._task_type)
        seam = authoring_seam_of(task_type)
        if seam is None:  # the executor sets the inputs only for a seam; never guess one
            raise ValueError(f"{task_type} is not an authoring seam, so it has no envelope")
        template = None
        template_id = getattr(rendered, "template_id", None)
        if template_id:
            template = {
                "template_id": str(template_id),
                "template_version": str(getattr(rendered, "template_version", "")),
                "render_hash": str(getattr(rendered, "render_hash", "")),
            }
        return capture_envelope(
            seam=seam,
            task_type=task_type,
            task_id=context.task_id,
            cycle_id=context.cycle_id,
            project_id=context.project_id,
            agent_id=context.agent_id,
            role=context.role_id,
            handler_name=self._handler_name,
            captured_at=datetime.now(UTC).isoformat(),
            messages=[(m.role, m.content) for m in messages],
            chat_kwargs=chat_kwargs,
            inputs=context.authoring_inputs or {},
            inputs_not_captured=context.authoring_inputs_not_captured,
            request_template=template,
        ).to_dict()

    @staticmethod
    async def _disputed_checks_section(renderer: Any, checks: list[str]) -> str:
        """How a build or repair task disputes one of ``checks`` (SIP-0096 §17a), from its one
        asset — or "" for a task judged by no check it could name, which has nothing to dispute.
        """
        if renderer is None or not checks:
            return ""
        rendered = await renderer.render(
            "request.disputed_checks_appendix", {"checks": "\n".join(checks)}
        )
        return rendered.content

    async def _cap_truncated(
        self,
        context: ExecutionContext,
        response: ChatMessage,
        content: str,
        chat_kwargs: dict[str, Any],
        label: str,
        retried: bool,
    ) -> tuple[str, str | None, str | None, int | None]:
        """A call the completion budget stopped mid-block (#2149): ``(content, cut, retry fact,
        the retry's larger budget)``.

        At the cap with text, the response's final block may have no close. #431 closes such a
        block at EOF, since a model sometimes drops only its closing fence. Under the cap that
        reading stands. At the cap it does not: the block was cut, and taking it would hand on
        half a file as written. So the cut block is dropped (``cut`` names its opening line), the
        closed blocks before it are kept, and, once per call, the call is asked again with the
        fact. A call at the cap whose blocks all closed was not cut, and is returned as it is.

        The second ask has a larger budget where an exhausted call's would (``_regrown_budget``,
        #3602). At the same budget it ended at the budget again in 7 of 29 builds on the served
        model: a file that needs most of the budget fits only when the reasoning before it is
        short, and the second ask's odds were the first's. None where it is asked again as it
        was."""

        cap = chat_kwargs.get("max_tokens")
        if not content or not reached_cap(response.completion_tokens, cap, response.termination):
            return content, None, None, None
        start = cut_final_block(content)
        if start is None:
            return content, None, None, None
        cut = content[start:].split("\n", 1)[0]
        kept = content[:start]
        logger.warning(
            "cap_truncated handler=%s tokens=%s cap=%s — the budget ran out inside %r; the cut "
            "block is dropped, never taken as written (#2149)",
            label,
            response.completion_tokens,
            cap,
            cut,
        )
        renderer = getattr(context.ports, "request_renderer", None)
        if retried or renderer is None:
            return kept, cut, None, None
        retry_cap = self._regrown_budget(
            response,
            # A call that names no model is answered by the provider's default one.
            {"model": getattr(context.ports.llm, "default_model", None), **chat_kwargs},
        )
        fact = await renderer.render(
            "request.cycle_cap_truncated_retry",
            {
                "completion_cap": str(cap),
                "completion_tokens": str(response.completion_tokens),
                "cut_block": cut,
                "keep_reasoning_short": await self._keep_reasoning_short(renderer),
                "retry_cap": str(cap if retry_cap is None else retry_cap),
            },
        )
        logger.warning(
            "cap_truncated_retry handler=%s cap=%s retry_cap=%s — asked again once with the fact "
            "(#3602)",
            label,
            cap,
            retry_cap,
        )
        return kept, cut, fact.content, retry_cap

    @staticmethod
    async def _keep_reasoning_short(renderer: Any) -> str:
        """The clause the cut-off re-ask ends with, from its one asset: the same words a qa first
        call is sent (D12, #2253)."""
        return (await renderer.render("request.keep_reasoning_short", {})).content.strip()

    async def _first_call_messages(
        self, context: ExecutionContext, messages: list[ChatMessage]
    ) -> list[ChatMessage]:
        """A task's first call, with the note its step is declared to be sent (the 2.5 plan's D12).

        A step declaring ``first_call_keeps_reasoning_short`` is sent the cut-off re-ask's clause
        as a last user message, as the re-ask delivers its fact and as #2253's two checks sent it:
        on 46 cut qa calls it finished 39 against 14, and on 80 that were not cut it cost no pass
        the sample could see and about a third of the tokens. Any other step's call is returned as
        it is. A handler with no renderer can't state it, so it is sent none, as the re-ask isn't.
        """
        if not first_call_keeps_reasoning_short(self._task_type):
            return messages
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            logger.warning(
                "keep_reasoning_short: %s has no request renderer to state it, so its first call "
                "is sent without it (D12, #2253)",
                self._handler_name,
            )
            return messages
        note = await self._keep_reasoning_short(renderer)
        return [*messages, ChatMessage(role="user", content=note)]

    async def _cap_exhausted_retry(
        self,
        context: ExecutionContext,
        response: ChatMessage,
        content: str,
        chat_kwargs: dict[str, Any],
        label: str,
    ) -> tuple[str, int | None] | None:
        """The re-ask of a call that spent its whole budget and wrote nothing: its fact and the
        budget it is asked again with, or None (1.8.2 plan §3.2 item 2, the R1 shape of #1372;
        #3494).

        The provider's completion limit counts reasoning tokens: 1.8.1's cap-exhausted
        emissions each report ``completion_tokens=12288`` (the squad profile's flat cap) with
        ``chars=0`` and 44–49k reasoning characters — a qa self-eval pass, a qa repair and a
        dev repair. The budget cannot be separated on this provider, so the call is asked
        again once with what happened, and with a larger budget where one can be given
        (``_regrown_budget``). Content that did come back, or a response under the cap, is not
        a cap exhaustion and answers None; so does a handler with no renderer to state the
        fact from its asset.
        """

        cap = chat_kwargs.get("max_tokens")
        if (
            classify_empty_emission(
                len(content or ""), response.completion_tokens, cap, response.termination
            )
            != SIGNATURE_CAP_EXHAUSTED
        ):
            return None
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            logger.warning(
                "cap_exhausted: %s spent its %s-token budget and wrote nothing; there is no "
                "request renderer to state the fact, so it is not asked again (1.8.2 item 2)",
                label,
                cap,
            )
            return None
        retry_cap = self._regrown_budget(
            response,
            # A call that names no model is answered by the provider's default one.
            {"model": getattr(context.ports.llm, "default_model", None), **chat_kwargs},
        )
        fact = await renderer.render(
            "request.cycle_cap_exhausted_retry",
            {
                "completion_cap": str(cap),
                "completion_tokens": str(response.completion_tokens),
                "retry_cap": str(cap if retry_cap is None else retry_cap),
            },
        )
        logger.warning(
            "cap_exhausted_retry handler=%s tokens=%s cap=%s retry_cap=%s — the whole budget "
            "went to reasoning and nothing was written; asked again once with the fact "
            "(1.8.2 item 2, #3494)",
            label,
            response.completion_tokens,
            cap,
            retry_cap,
        )
        return fact.content, retry_cap

    @staticmethod
    def _regrown_budget(response: ChatMessage, chat_kwargs: dict[str, Any]) -> int | None:
        """The larger budget a call the budget stopped is asked again with, whether it wrote
        nothing (#3494) or was cut while writing (#3602): twice the one it spent, within what the
        model's window leaves after the prompt it was sent. None where it is asked again as it
        was.

        The same call with the same budget and a note to reason less wrote something 2 times in 10
        on the 2.10 certification's counted Campaign; replayed at twice the budget, both calls
        finished reasoning. It grows only where both bounds are known:
        - the provider said the generation ended at its limit. Where it reports no ending, the
          token count against the requested budget is how a cap is read (``reached_cap``), by
          this call's caller too, and a second budget would make that reading wrong;
        - the model's window and the prompt's size are known, so the larger budget still fits.
        """
        cap = chat_kwargs.get("max_tokens")
        spec = get_model_spec(str(chat_kwargs.get("model") or ""))
        if (
            response.termination != Termination.LENGTH
            or spec is None
            or not isinstance(cap, int)
            or not isinstance(response.prompt_tokens, int)
        ):
            return None
        grown = min(2 * cap, spec.context_window - response.prompt_tokens - _REASK_FACT_TOKENS)
        return grown if grown > cap else None

    # Prompt-layer naming for _record_generation; BuilderAssembleHandler
    # overrides with "assemble" (its layer set is {role}-assemble).
    _prompt_layer_kind = "build"

    def _record_generation(
        self,
        context: ExecutionContext,
        prompt: str,
        response: str,
        duration_ms: float,
        resolved_model: str | None = None,
        rendered: object | None = None,
        chat_response: ChatMessage | None = None,
        reasoning: str | None = None,
        layers: PromptLayerMetadata | None = None,
        attempt: int | None = None,
        outcome: str | None = None,
    ) -> None:
        """Record LLM generation for LangFuse tracing (SIP-0061).

        Every cycle handler routes here. GovernanceReviewHandler kept a private copy
        until 2026-08-16, justified by a call shape it no longer had — the note said it
        "has no ChatMessage", but its call site has held the response object since the
        streaming seam landed. The copy cost it token accounting, prompt-version
        linkage and the configurable layer kind, silently, on every governance
        generation. Add a keyword argument here rather than a second implementation.

        ``layers`` is that rule applied to itself. The generic cycle path names its
        system layer ``{role}-system``, not ``{role}-cycle-system``, so it cannot be
        derived from ``_prompt_layer_kind`` the way every other path's is — and #929
        named re-grouping those traces a data decision rather than a refactor. Passing
        the identity in preserves it exactly; a second implementation would not have.

        ``attempt`` distinguishes a retry from a first attempt (#1172, #1206). The
        re-ask and self-eval second calls carry it; a primary that does not retry
        leaves it ``None`` rather than claiming to be attempt 1 of something.
        ``outcome`` is what a validator said about the attempt, which only a caller
        that records *after* validating can know — the manifest-authoring loop is the
        one such caller, and it had grown a fourth copy of this block to say it.
        """
        if chat_response and chat_response.tokens_per_second:
            logger.info(
                "%s LLM throughput: %.1f t/s (%s tokens)",
                self._handler_name,
                chat_response.tokens_per_second,
                chat_response.completion_tokens,
            )
        metrics = getattr(context.ports, "metrics", None)
        if metrics is not None and chat_response is not None:
            # #2204: the same numbers as metrics, so they are kept over time, not only logged.
            # Telemetry never fails the task it measures (MetricsPort's non-blocking contract).

            try:
                record_llm_call(
                    metrics,
                    chat_response,
                    role=self._role,
                    task_type=str(self._task_type),
                    model=str(resolved_model or context.ports.llm.default_model),
                    engine=context.ports.llm.engine_for(
                        resolved_model or context.ports.llm.default_model
                    ),
                    duration_ms=duration_ms,
                )
            except Exception:
                logger.debug("llm call metrics not recorded", exc_info=True)
        llm_obs = getattr(context.ports, "llm_observability", None)
        if llm_obs and context.correlation_context:
            gen_record = build_generation_record(
                model=resolved_model or context.ports.llm.default_model,
                prompt_text=prompt,
                response_text=response,
                latency_ms=duration_ms,
                usage=chat_response,
                prompt_name=getattr(rendered, "template_id", None),
                prompt_version=(
                    int(rendered.template_version)
                    if rendered and getattr(rendered, "template_version", None)
                    else None
                ),
                reasoning=reasoning,
                attempt=attempt,
                outcome=outcome,
            )
            layers = layers or PromptLayerMetadata(
                prompt_layer_set_id=f"{self._role}-{self._prompt_layer_kind}",
                layers=(
                    PromptLayer(
                        layer_type="system",
                        layer_id=f"{self._role}-{self._prompt_layer_kind}-system",
                    ),
                    PromptLayer(
                        layer_type="user",
                        layer_id=f"{self._prompt_layer_kind}-{self._task_type}",
                    ),
                ),
            )
            llm_obs.record_generation(context.correlation_context, gen_record, layers)
