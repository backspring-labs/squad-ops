"""QATestHandler — test generation + execution against build artifacts (D1).
Split from cycle_tasks.py (#152).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from squadops.campaigns.proposed_behaviours import (
    OUTLET_CHECK,
    PROPOSED_BEHAVIOURS_FILENAME,
    QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE,
    ProposedBehavioursError,
    is_outlet_file,
    parse_proposed_behaviours,
    stored_form,
)
from squadops.capabilities.disputed_checks import criterion_identities
from squadops.capabilities.handlers.base import (
    HandlerEvidence,
    HandlerResult,
)
from squadops.capabilities.handlers.cross_cycle_lessons import cross_cycle_lessons_section
from squadops.capabilities.handlers.increment_test_scope import increment_test_scope_section
from squadops.capabilities.handlers.prior_cycle import prior_cycle_section
from squadops.capabilities.handlers.prompt_guard import _guard_prompt_size
from squadops.capabilities.handlers.skills import skills_section
from squadops.capabilities.handlers.source_repository import (
    product_conventions_template,
    qa_test_prompt_variant,
    source_backed,
    source_repository_section,
)
from squadops.capabilities.handlers.task_instructions import (
    project_instructions_section,
    task_instructions_section,
)
from squadops.cycles.check_registry import (
    CHECK_FRONTEND_BUILD,
    CHECK_NO_SELF_MOCKING_TESTS,
    CHECK_NO_STUB_FALLBACK_TESTS,
)
from squadops.cycles.emission_integrity import emission_stats as _emission_stats
from squadops.cycles.verification_integrity import NotExecutedReason, ResultStatus
from squadops.llm.exceptions import LLMError
from squadops.llm.models import ChatMessage
from squadops.stacks.app_invocation import AppInvocation
from squadops.stacks.development_profiles import (
    DEFAULT_DEVELOPMENT_PROFILE,
    DevelopmentProfile,
    effective_development_profile,
    get_development_profile,
)
from squadops.tasks.task_types import TaskType

if TYPE_CHECKING:
    from squadops.capabilities.handlers.context import ExecutionContext

from squadops.capabilities.additive_containment import assess_additive_suite
from squadops.capabilities.anchored_edits import (
    EMISSION_FAILURE_ANCHORED_EDIT_REFUSED,
    apply_anchored_edits,
    editable_file_lines,
    parse_anchored_edits,
    revision_form_reading,
    strip_edit_blocks,
    verbatim_block,
)
from squadops.capabilities.context_assembly import (
    PRIOR_SLOT_FAILURES_KEY,
    RETAKE_CURRENT_FILES_KEY,
    scaffold_shell_paths,
)
from squadops.capabilities.delivered_lint import LINT_READING_VERSION, lint_delivered
from squadops.capabilities.handlers.cycle.base import (
    SelfEvalFollowup,
    _CycleTaskHandler,
    build_context_errors,
)
from squadops.capabilities.handlers.cycle.fill_mode_brief import (
    render_fill_mode_section,
    render_self_eval_fill_section,
)
from squadops.capabilities.handlers.cycle.validation import (
    _STUB_THRESHOLD_BYTES,
    ValidationResult,
    _classify_file,
    _detect_stubs,
)
from squadops.capabilities.handlers.emitted_deletions import (
    DeletionReading,
    read_deletions,
    without_removed,
)
from squadops.capabilities.handlers.fenced_parser import extract_fenced_files, fence_language
from squadops.capabilities.handlers.probe_runner import probe_check_rows, run_probes
from squadops.capabilities.handlers.stub_detection import (
    detect_self_mocking_tests,
    detect_stub_fallback_tests,
    inspected_js_test_paths,
    inspected_python_test_paths,
)
from squadops.capabilities.handlers.test_runner import (
    RunTestsResult,
    failed_tests_pass_row,
    run_build_validation,
)
from squadops.capabilities.qa_prompt_contents import (
    VALIDATION_PLAN,
    qa_test_prompt_contents,
    source_files,
    validation_plan,
)
from squadops.capabilities.qa_run_tree import suite_run_tree
from squadops.capabilities.reasoning_policy import reasoning_kwargs, resolve_reasoning_level
from squadops.capabilities.verification_scaffold_fill import (
    SLOT_SUBJECT_DROPPED_KEY,
    SlotSubjectGuard,
    apply_followup_fills,
    measure_assertion_strength,
    merge_fills,
    parse_fill_emission,
    slot_subject_guard,
    strip_fill_blocks,
)
from squadops.cycles.contract_expectations import expectation_lines, prose_criteria
from squadops.cycles.failure_evidence import failing_case_lines
from squadops.cycles.luau_client_spec import is_client_spec_file
from squadops.cycles.models import NEVER_IN_A_TREE_ARTIFACT_TYPES, ArtifactType
from squadops.cycles.patch_verification import (
    RETAKE_EVALUATED_REVISION_KEY,
    candidate_revision_id,
    materialize_artifacts,
)
from squadops.cycles.scaffold_evidence import (
    build_scaffold_evidence_summary,
    classify_shell_failures,
    correlate,
)
from squadops.cycles.task_outcome import FailureClassification, TaskOutcome
from squadops.cycles.verification_contract import Probe
from squadops.cycles.write_authorization import normalize_ws_path
from squadops.stacks.scaffold import (
    app_invocation_for,
    is_qa_test_path_for_stack,
    scaffold_stack_for,
)
from squadops.stacks.verification_scaffold import VerificationScaffoldManifest

logger = logging.getLogger(__name__)

#: The test report's label for suites the runner never collected. One statement, because
#: the verification-set driver reads it back out of the stored report (#1540) — the report is
#: the only persisted carrier of which suites ran nothing.
UNCOLLECTED_REPORT_LABEL = "NOT COLLECTED (these ran nothing):"


def failing_check_names(checks: list[dict]) -> list[str]:
    """Which checks actually opened the self-eval branch (#946).

    Evidence-gap rows are excluded deliberately. They are honest non-passes that
    ``_validate_output`` already refuses to fail the task on — a correction cannot repair
    an evaluator limitation — so naming one as the trigger would send a reader chasing a
    check that did not cause anything.
    """
    return [
        str(c.get("check", "unnamed"))
        for c in checks
        if not c.get("passed", True) and not c.get("evidence_gap", False)
    ]


def _frontend_skip_reason(error: str) -> str:
    """Map a frontend-build skip error to a §7 not-executed reason (#407).

    ``run_frontend_build`` skips (``ran=False``) with the cause in ``error``: an
    absent Node toolchain (``npm/npx not found``) is ``missing_tooling`` — the
    #306 case a required frontend_build must block on; anything else (no frontend
    source) is ``subject_missing``.
    """
    e = (error or "").lower()
    if "not found" in e or "not installed" in e:
        return NotExecutedReason.MISSING_TOOLING
    return NotExecutedReason.SUBJECT_MISSING


#: How much of a failed build's stderr rides on the row. Bounded because it is evidence for
#: a reader, not a signature input — the whole point of keeping it out of ``reason``.
_BUILD_STDERR_TAIL = 2048


def _frontend_build_row(fb: Any) -> dict[str, Any]:
    """The ``frontend_build`` check row, for both the failure and the accept path (#1468).

    Single-sourced because it existed twice and BOTH copies dropped the same evidence: a
    build that RAN AND FAILED recorded only ``passed: False`` — no reason, no exit code, no
    stderr — while a build that was SKIPPED recorded why. The failure's cause was therefore
    unrecoverable from any store: the row, the agent log and the vault each had only
    "frontend build failed (exit 1)" or less.

    Two consequences, measured on the 1.7.5 deploy-A React shakeout (cyc_a20d0a02be67):

    * the run was rejected with ``failed_detail[].reason == ""`` on an application the boot
      audit then installed, built and booted — a required check refusing a roll for a reason
      nobody can read;
    * ``correction_signature._reason_token`` falls back to the bare status when ``reason`` is
      absent, so every frontend_build failure rendered the identical element
      ``frontend_build||failed``. An element that cannot vary can never show PROGRESS, so it
      pins the round-over-round movement at REPEAT however much a repair actually fixed —
      and the run terminated ``plan_defect`` at round 1 on exactly that signature. It is the
      #878/#761 collapse, on the one check those fixes did not reach.

    ``reason`` carries the deterministic summary and NOT the stderr, matching ``tests_pass``
    and the module's rule that evidence text never alters a signature; over-discrimination
    is the expensive direction (a genuine repeat reading as a shift burns the whole budget).
    ``exit_code`` is a field ``_reason_token`` already consumes. The stderr rides in
    ``detail``, which no signature reads.

    ``passed`` stays on every ran-row: ``_frontend_build_failed`` and the #650 target
    widening key on ``passed is False``, and ``row_is_blocking_failure`` judges by it.
    """
    if not fb.ran:
        return {
            "check": CHECK_FRONTEND_BUILD,
            "executed": False,
            "reason": _frontend_skip_reason(fb.error),
        }
    row: dict[str, Any] = {"check": CHECK_FRONTEND_BUILD, "passed": fb.ok}
    if not fb.ok:
        row["reason"] = fb.error or f"frontend build failed (exit {fb.exit_code})"
        row["exit_code"] = fb.exit_code
        if fb.stderr:
            tail = fb.stderr[-_BUILD_STDERR_TAIL:]
            row["detail"] = tail if len(fb.stderr) <= _BUILD_STDERR_TAIL else "..." + tail
    return row


def _authenticity_row(check: str, offenders: list[str], inspected: list[str]) -> dict[str, Any]:
    """Build a suite-authenticity check row that is banked pass OR fail (#986).

    The two authenticity detectors used to append a row only when they found
    something, so a clean suite left no trace and an absent row meant either "looked
    and found nothing" or "never looked" — an ambiguity that cost an hour of
    archaeology on `cyc_6651d552e06a` and still did not resolve. ``inspected`` names
    the files the detector actually read, so an empty inventory beside an executed
    suite reads as the defect it is instead of as a pass.
    """
    row: dict[str, Any] = {"check": check, "passed": not offenders, "inspected": inspected}
    if offenders:
        row["offenders"] = offenders
    return row


def _drop_unowned_overwrites(
    artifacts: list[dict], inputs: dict[str, Any]
) -> tuple[list[dict], list[str]]:
    """#1913: the files a qa author may not write, dropped before its suite and typed checks.

    A qa emission outside its stack's test namespace of a path the accepted workspace already
    holds belongs to another producer (a fill slot, a frozen file, the source under test), and
    storage drops it (SIP-0100 3.1, #1323). Run on, the suite and the checks read a tree the
    record never keeps: #1912's run evaluated a quoted ``backend/routes.py`` excerpt, then had it
    dropped as unauthorized half a second later. So it is dropped here first, the same way, and
    both read the tree that will be stored. A new path outside the namespace (a deliverable such
    as ``test_report.md``) passes, as storage passes it. Returns ``(kept, dropped paths)``."""

    owned = _qa_owned_for(inputs)
    held = {
        n for p in (inputs.get("acceptance_workspace_files") or {}) if (n := normalize_ws_path(p))
    }
    kept: list[dict] = []
    dropped: list[str] = []
    for art in artifacts:
        name = normalize_ws_path(str(art.get("name") or ""))
        if name is not None and name in held and not owned(name):
            dropped.append(name)
        else:
            kept.append(art)
    return kept, dropped


def _qa_owned_for(inputs: dict[str, Any]) -> Callable[[str], bool]:
    """The stack's own test-namespace predicate, bound to this cycle's stack (#1130).

    Ownership of a failing file is the stack's fact (``is_qa_test_path_for_stack``), read
    from the same ``resolved_config`` the boot and self-mocking seams read (#822, #1126);
    an unknown stack owns nothing, so no defect is stamped qa-owned.
    """

    stack = scaffold_stack_for(inputs.get("resolved_config"))
    return lambda path: is_qa_test_path_for_stack(path, stack)


class _WholeFileTests(SelfEvalFollowup):
    """``qa.test`` authoring whole suite files — its output with no verification scaffold.

    Every step here is the identity or nothing, and that is the point (#1444): the fill
    shape below overrides exactly the steps where fill mode differs, so those differences
    live in one unit instead of as branches on ``verification_scaffold`` through
    ``handle()``. The selector is ``QATestHandler._output_shape`` — the same answer the
    reasoning declaration reads (register entry 44).
    """

    scaffold_bound = False

    def __init__(self, handler: QATestHandler, inputs: dict[str, Any]) -> None:
        self._handler = handler
        self._inputs = inputs

    async def prompt_section(self, context: ExecutionContext) -> str:
        """The block this shape adds to the user prompt; none for whole files."""
        return ""

    def split(self, content: str) -> str:
        """The part of the emission that file extraction reads."""
        return content

    @property
    def fill_count(self) -> int:
        return 0

    @property
    def duplicate_count(self) -> int:
        return 0

    def has_fills(self) -> bool:
        return False

    def merge(self, artifacts: list[dict], evidence_extra: dict[str, Any]) -> list[dict]:
        """The artifact set after this shape's merge; unchanged for whole files."""
        return artifacts

    def artifact_for(self, file_rec: dict[str, str]) -> dict[str, Any] | None:
        # Every file a qa emission extracts is a test, whatever its name, but the proposal
        # outlet's block (#1884), which is never run.
        return {
            "name": file_rec["filename"],
            "content": file_rec["content"],
            "media_type": _classify_file(file_rec["filename"])[1],
            "type": _extracted_type(file_rec["filename"]),
        }

    def append_evidence(
        self, outputs: dict[str, Any], test_result: Any, artifacts: list[dict]
    ) -> None:
        """Evidence this shape banks after the probes; none for whole files."""
        return None


class _ScaffoldFill(_WholeFileTests):
    """``qa.test`` under a verification scaffold: fills merged into frozen shells (SIP-0104).

    Its shells are filled by slot, never edited, so a pass is not offered the edit form
    (SIP-0086 §12a change 3).

    Holds the fill state one ``handle()`` accumulates — the fill emission, the merged
    shells, the merge evidence — so a self-evaluation pass folds into the state the
    primary merge left and the scaffold evidence reads the final merge (register entries
    41–43). The steps it delegates stay on the handler, where their own tests reach them.
    """

    edits_offered = False

    scaffold_bound = True

    def __init__(self, handler: QATestHandler, inputs: dict[str, Any]) -> None:
        super().__init__(handler, inputs)
        self._scaffold = inputs["verification_scaffold"]
        self._emission: Any = None
        self._merged_suite_files: list[dict[str, Any]] = []
        self._merge_evidence: dict[str, Any] = {}
        self._shell_paths: set[str] = set()
        # SIP-0104 §13f (#2664): a re-dispatched qa.test re-fills slots that have open
        # failures, so its merge is gated against the shells those failures were observed on.
        prior = inputs.get(PRIOR_SLOT_FAILURES_KEY) or {}
        self._subject_guard = slot_subject_guard(
            self._scaffold, prior.get("failures") or (), prior.get("current_files") or ()
        )

    async def prompt_section(self, context: ExecutionContext) -> str:
        # SIP-0104 P3: the FILL MODE block rides both prompt paths.
        return await self._handler._fill_mode_section(context, self._inputs)

    def split(self, content: str) -> str:

        # Fill fences would otherwise extract as files named "slot-…" — the fill
        # protocol and the additive-file surface must not compete for bytes.
        self._emission = parse_fill_emission(content)
        return strip_fill_blocks(content)

    @property
    def fill_count(self) -> int:
        return len(self._emission.fills) if self._emission else 0

    @property
    def duplicate_count(self) -> int:
        return len(self._emission.duplicates) if self._emission else 0

    def has_fills(self) -> bool:
        return bool(self._emission and self._emission.fills)

    def _merge_into(self, artifacts: list[dict], evidence_extra: dict[str, Any]) -> list[dict]:
        artifacts, self._merged_suite_files, self._merge_evidence = (
            self._handler._merge_fill_artifacts(
                self._scaffold,
                self._emission,
                artifacts,
                self._handler._app_invocation(self._inputs),
                subject_guard=self._subject_guard,
            )
        )
        self._shell_paths = {m["filename"] for m in self._merged_suite_files}
        evidence_extra["fill_merge"] = self._merge_evidence
        return artifacts

    def merge(self, artifacts: list[dict], evidence_extra: dict[str, Any]) -> list[dict]:
        # SIP-0104 P3: merge fills into the scaffold. The merged shells join the stored
        # artifacts, which is also the set the suite runs on (#1109); shell-path rewrites
        # are dropped and recorded, and the merged shell paths guard the self-eval pass.
        return self._merge_into(artifacts, evidence_extra)

    async def prompt_suffix(self, context: ExecutionContext, evidence_extra: dict[str, Any]) -> str:
        return await self._handler._self_eval_fill_section(
            context, self._scaffold, evidence_extra.get("fill_merge")
        )

    def absorb(
        self,
        content: str,
        artifacts: list[dict],
        evidence_extra: dict[str, Any],
        pass_number: int,
    ) -> tuple[str, list[dict]]:
        # 1.6.5 C (#947): the self-eval's fills go through the SAME merge gate as the
        # primary's — phantom tables (#1087) and element kinds (#1094) included — instead
        # of extracting as files named "slot-…" that the shell guard then discards.

        followup_fills = parse_fill_emission(content)
        source = strip_fill_blocks(content)
        if followup_fills.fills:
            folded = apply_followup_fills(
                self._emission or parse_fill_emission(""),
                followup_fills,
                (evidence_extra.get("fill_merge") or {}).get("dispositions", []),
            )
            self._emission = folded.emission
            artifacts = self._merge_into(artifacts, evidence_extra)
            evidence_extra.setdefault("self_eval_fills", []).append(
                {
                    "pass": pass_number,
                    "applied": list(folded.applied),
                    "skipped_filled": list(folded.skipped_filled),
                }
            )
            logger.info(
                "%s self_eval fills: applied=%s skipped_filled=%s counts=%s",
                self._handler._handler_name,
                list(folded.applied),
                list(folded.skipped_filled),
                self._merge_evidence["counts"],
            )
        return source, artifacts

    def after_merge(self, artifacts: list[dict], evidence_extra: dict[str, Any]) -> None:
        # #1535: a pass's path-addressed files join the artifacts after ``absorb``; the
        # additive half of the evidence is re-read over the merged set on every pass.
        if not self._merge_evidence:
            return
        kept = [a for a in artifacts if a.get("name") not in self._shell_paths]
        self._handler._bank_additive_surface(
            self._merge_evidence, kept, self._handler._app_invocation(self._inputs)
        )
        evidence_extra["fill_merge"] = self._merge_evidence

    def artifact_for(self, file_rec: dict[str, str]) -> dict[str, Any] | None:
        # SIP-0104 P3: a self-eval pass must not rewrite merged shells either — the slot
        # protocol is the only shell surface.
        if file_rec["filename"] in self._shell_paths:
            return None
        return super().artifact_for(file_rec)

    def append_evidence(
        self, outputs: dict[str, Any], test_result: Any, artifacts: list[dict]
    ) -> None:
        # SIP-0104 P5: classify shell failures, correlate them with the probe rows just
        # appended, and bank the summary. After the probes on purpose — correlation joins
        # on the shared criterion id.
        self._handler._append_scaffold_evidence(
            outputs,
            test_result,
            self._merged_suite_files,
            self._merge_evidence,
            self._scaffold,
            artifacts,
            self._handler._app_invocation(self._inputs),
        )
        # #2664: a refused slot revision kept its accepted body; the executor tells the next
        # correction round which subject this emission tried to drop.
        refused = self._merge_evidence.get("refused")
        if refused:
            outputs[SLOT_SUBJECT_DROPPED_KEY] = list(refused)


def _extracted_type(filename: str) -> str:
    """An extracted file's artifact type: a test, the proposal outlet's block (#1884), or a
    client spec (SIP-0118 R5.19). The last two are stored and never files of a tree."""
    if is_outlet_file(filename):
        return QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE
    return ArtifactType.CLIENT_SPEC if is_client_spec_file(filename) else "test"


def _outlet_error(outlet: list[dict]) -> str | None:
    """Why the latest outlet block does not parse, or ``None`` (none emitted, or it parses)."""
    if not outlet:
        return None
    try:
        parse_proposed_behaviours(str(outlet[-1].get("content") or ""))
    except ProposedBehavioursError as e:
        return str(e)
    return None


def _settle_outlet(
    artifacts: list[dict], validation: ValidationResult, evidence_extra: dict[str, Any]
) -> tuple[list[dict], ValidationResult]:
    """#1884: what the proposal outlet leaves once the self-evaluation passes are spent.

    A block that parses is stored once, normalized, as ``qa_proposed_behaviours``. One still
    malformed is dropped, and the evidence says why. Either way its validation row goes: an
    optional proposal never fails the task that wrote it, so the verdict is the tests'."""
    outlet = [a for a in artifacts if a.get("type") == QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE]
    if not outlet:
        return artifacts, validation
    kept = [a for a in artifacts if a not in outlet]
    try:
        entries = parse_proposed_behaviours(str(outlet[-1].get("content") or ""))
    except ProposedBehavioursError as e:
        evidence_extra["proposed_behaviours_dropped"] = str(e)
    else:
        evidence_extra["proposed_behaviours"] = len(entries)
        kept.append(
            {
                "name": PROPOSED_BEHAVIOURS_FILENAME,
                "content": stored_form(entries),
                "media_type": "application/yaml",
                "type": QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE,
            }
        )
    checks = [c for c in validation.checks if c.get("check") != OUTLET_CHECK]
    if len(checks) == len(validation.checks):
        return kept, validation
    passed = (
        all(c.get("passed", True) or c.get("evidence_gap", False) for c in checks)
        and not validation.missing_components
    )
    error = evidence_extra.get("proposed_behaviours_dropped")
    summary = "; ".join(p for p in validation.summary.split("; ") if p != error)
    return kept, dataclasses.replace(
        validation, passed=passed, checks=checks, summary=summary or "All checks passed"
    )


@dataclasses.dataclass(frozen=True)
class _QAPrompt:
    """What step 1a composes (#1994): the user prompt so far, the template it rendered (``None`` on
    the focused path), the tree the suite runs on, and what a re-take after a refunded repair was
    shown."""

    user_prompt: str
    rendered: Any
    #: The files the suite is built and run against (``qa_run_tree``, #2815), never what the
    #: prompt shows: on a repository-backed product the run holds the product's whole tree.
    run_tree: dict[str, str]
    retake_offered: dict[str, int]


@dataclasses.dataclass(frozen=True)
class _QARequest:
    """The one generation request step 1c builds (#1994). The self-evaluation pass reads the same
    ``chat_kwargs`` and the same transcript."""

    assembled: Any
    system_prompt: str
    user_prompt: str
    messages: list[ChatMessage]
    chat_kwargs: dict[str, Any]


@dataclasses.dataclass(frozen=True)
class _QAEmission:
    """What step 1d settles (#1994). Frozen in its binding, not its contents: the verdict half
    adds to ``evidence_extra`` and marks ``retake_form``, as ``RunState``'s lists are (1.7.5 §4
    step 6). ``artifacts`` is the list as 1d settled it. Step 1e reads it, and the steps after it
    take the list 1e returns, since self-evaluation and the outlet replace it."""

    content: str
    artifacts: list[dict[str, Any]]
    evidence_extra: dict[str, Any]
    retake_form: dict[str, Any] | None
    #: #2612: the removals the emission makes, each judged against the view and the qa grant.
    removals: DeletionReading = DeletionReading()


def _test_report_lines(test_result: RunTestsResult) -> list[str]:
    """``test_report.md``. A suite left to the product's runner has no result of its own to report: an
    exit code of -1 and an error read as a failure it hasn't had (#2949)."""
    report_lines = [
        "# Test Execution Report\n",
        f"**Result:** {test_result.summary}\n",
        *(
            ()
            if test_result.left_to_the_product_runner
            else (f"**Exit code:** {test_result.exit_code}\n",)
        ),
        f"**Test files:** {test_result.test_file_count}\n",
        f"**Source files:** {test_result.source_file_count}\n",
    ]
    if test_result.uncollected_test_files:
        # SIP-0104 roll 1: a suite the runner never collected verifies nothing while
        # the collected ones read green. Named in the report a human actually reads.
        report_lines.append(
            f"\n**{UNCOLLECTED_REPORT_LABEL}** "
            + ", ".join(f"`{p}`" for p in test_result.uncollected_test_files)
            + "\n"
        )
    if test_result.stdout:
        report_lines.append(f"\n## stdout\n\n```\n{test_result.stdout}\n```\n")
    if test_result.stderr:
        report_lines.append(f"\n## stderr\n\n```\n{test_result.stderr}\n```\n")
    if test_result.error and not test_result.left_to_the_product_runner:
        report_lines.append(f"\n## Error\n\n{test_result.error}\n")
    return report_lines


class QATestHandler(_CycleTaskHandler):
    """Build handler: generates test files from validation plan + source (D1).

    Reads the validation plan and source artifacts from
    ``inputs["artifact_contents"]`` and instructs the LLM to produce
    pytest test files.
    """

    _handler_name = "qa_test_handler"
    _task_type = TaskType.QA_TEST
    _role = "qa"
    _artifact_name = "test_output"  # overridden by multi-file output

    #: This capability's outputs by ``_output_shape`` — whole suite files, or fills under
    #: a verification scaffold. A table, so a third shape is a row (#1444; entry 44).
    _SHAPES: ClassVar[dict[str | None, type[_WholeFileTests]]] = {
        None: _WholeFileTests,
        "fill": _ScaffoldFill,
    }

    def _output_shape(self, inputs: dict[str, Any]) -> str | None:
        """#1285: which of ``qa.test``'s two outputs this generation produces.

        ``verification_scaffold`` is what puts the author in fill mode. The capability
        answers this itself rather than shared code reading the input for everyone (the
        manifest-authoring stage's enforced input contract is why), and the same answer
        selects the reasoning declaration and the shape that parses the emission.
        """
        return "fill" if inputs.get("verification_scaffold") else None

    def validate_inputs(self, inputs: dict[str, Any], contract=None) -> list[str]:
        errors = super().validate_inputs(inputs, contract)
        errors.extend(build_context_errors(inputs, "build tasks"))
        return errors

    async def _validate_output(
        self,
        inputs: dict[str, Any],
        artifacts: list[dict],
        *,
        typed_error_counts: dict[str, int] | None = None,
    ) -> ValidationResult:
        """Validate QA handler output (SIP-0086 §6.4; #670 typed acceptance).

        #670 (owner-ruled fork 1, 2026-08-04): qa joins the shared
        typed-acceptance seam, retiring M1.3's dev-only scope note. Authored
        checks on qa.test tasks — including the SIP-0100 ``harness_boundary``
        bindings that were render-only until this change — AND framework
        injections (#689 ``undefined_names`` on ``.py`` emissions) both
        evaluate here, with the same RC-9 blocking matrix and #423
        evidence-gap accounting as the dev/builder surfaces.
        """
        if typed_error_counts is None:
            typed_error_counts = {}
        checks: list[dict] = []
        missing: list[str] = []

        # The files of the suite: never the outlet's block or a client spec, which no tree
        # holds (SIP-0118 R5.19). A client spec's name holds "test", and an emission of one and
        # nothing else has no suite.
        suite = [a for a in artifacts if a.get("type") not in NEVER_IN_A_TREE_ARTIFACT_TYPES]
        if inputs.get("subtask_focus") is not None:
            # Focused mode: check expected artifacts
            expected = inputs.get("expected_artifacts", [])
            artifact_names = [a.get("name", "") for a in suite]
            missing_files = [f for f in expected if f not in artifact_names]
            checks.append(
                {
                    "check": "expected_artifacts",
                    "expected": expected,
                    "present": [f for f in expected if f in artifact_names],
                    "missing": missing_files,
                    "passed": len(missing_files) == 0,
                }
            )
            if missing_files:
                missing.extend(f"file:{f}" for f in missing_files)
        else:
            # Legacy mode: at least one test file with content
            test_files = [
                a
                for a in suite
                if "test" in a.get("name", "").lower()
                and len(a.get("content", "")) > _STUB_THRESHOLD_BYTES
            ]
            checks.append(
                {
                    "check": "test_file_presence",
                    "test_files_found": len(test_files),
                    "passed": len(test_files) > 0,
                }
            )
            if not test_files:
                missing.append("test_files")

        # #1884: the proposal outlet's block is not a test. A malformed one is a row, so a
        # self-evaluation pass returns it to the author; ``_settle_outlet`` removes the row after
        # the loop, so the block never decides the task.
        outlet = [a for a in artifacts if a.get("type") == QA_PROPOSED_BEHAVIOURS_ARTIFACT_TYPE]
        outlet_error = _outlet_error(outlet)
        if outlet_error is not None:
            checks.append({"check": OUTLET_CHECK, "passed": False, "reason": outlet_error})

        # Non-stub check (both modes), on the files of the suite.
        stubs = _detect_stubs(suite)
        checks.append(
            {
                "check": "non_stub_files",
                "stubs_found": stubs,
                "passed": len(stubs) == 0,
            }
        )

        # #670: typed acceptance on the qa surface — same seam as dev/builder.
        await self._evaluate_typed_acceptance(
            inputs, artifacts, checks, missing, typed_error_counts
        )

        # #423 parity with dev: evidence-gap rows are honest non-passes that
        # must not fail the task (a correction cannot repair an evaluator
        # limitation) — they block at the SIP-0096 roll-up instead.
        passed = (
            all(c.get("passed", True) or c.get("evidence_gap", False) for c in checks)
            and not missing
        )
        passed_count = sum(1 for c in checks if c.get("passed", True))
        coverage = passed_count / len(checks) if checks else 1.0

        summary_parts = []
        if missing:
            summary_parts.append(f"Missing: {', '.join(missing)}")
        if stubs:
            summary_parts.append(f"Stub files: {', '.join(stubs)}")
        if outlet_error is not None:
            summary_parts.append(outlet_error)
        # #670 diagnosability parity with dev (pf-33: name what failed)
        typed_failed = [
            c
            for c in checks
            if c.get("check", "").startswith("acceptance:")
            and c.get("status") in {ResultStatus.FAILED, ResultStatus.ERROR}
        ]
        if typed_failed:
            total_typed = sum(1 for c in checks if c.get("check", "").startswith("acceptance:"))
            summary_parts.append(f"Typed checks failed: {len(typed_failed)} of {total_typed}")

        return ValidationResult(
            passed=passed,
            checks=checks,
            missing_components=missing,
            coverage_ratio=coverage,
            summary="; ".join(summary_parts) or "All checks passed",
        )

    def _get_source_artifacts(self, inputs: dict[str, Any]) -> dict[str, str]:
        """The cycle's source and build-support files (D4, D9), by its development profile: the
        monolithic prompt's source files (``qa_prompt_contents.source_files``, which the
        composer's budget counts too, #2805). The tree the suite runs against is
        ``qa_run_tree.suite_run_tree``'s, which is these files on a sample application only
        (#2815)."""
        capability = get_development_profile(
            effective_development_profile(inputs.get("resolved_config"))
        )
        return source_files(inputs.get("artifact_contents", {}), capability)

    def _build_user_prompt(
        self,
        prd: str,
        prior_outputs: dict[str, Any] | None,
        val_plan: str | None = None,
        sources: dict[str, str] | None = None,
        capability_name: str = DEFAULT_DEVELOPMENT_PROFILE,
    ) -> str:
        """Build prompt with validation plan + source code for test generation."""
        capability = get_development_profile(capability_name)
        parts = [f"## Product Requirements Document\n\n{prd}"]

        if val_plan:
            parts.append(f"\n\n## Validation Plan\n\n{val_plan}")

        if sources:
            parts.append("\n\n## Source Files to Test\n")
            for path, code in sources.items():
                lang = fence_language(path)
                parts.append(f"\n### {path}\n```{lang}\n{code}\n```\n")

        parts.append(capability.test_prompt_supplement)

        # Prior analysis last — prompt guard truncates from this heading onward
        if prior_outputs:
            parts.append("\n\n## Prior Analysis from Upstream Roles\n")
            for role, summary in prior_outputs.items():
                parts.append(f"### {role}\n{summary}\n")

        return "\n".join(parts)

    @staticmethod
    async def _record_lint(outputs: dict[str, Any], tree: dict[str, str]) -> None:
        """#1937: the evaluated tree's lint and complexity findings, as evidence only. Nothing
        reads them to judge this task: they never touch ``validation_result`` or the outcome,
        and a lint that cannot run is recorded as such, never a failure."""

        try:
            outputs["lint_findings"] = await asyncio.to_thread(lint_delivered, tree)
        except Exception as e:  # noqa: BLE001 — evidence must never fail the task
            outputs["lint_findings"] = {
                "version": LINT_READING_VERSION,
                "unavailable": {"lint": f"{type(e).__name__}: {e}"},
            }

    @staticmethod
    def _fail_task_on_failing_probes(outputs: dict[str, Any]) -> str | None:
        """A failing contract probe fails this task, so the correction loop engages (#1223).

        Returns the failure, for the task's result, or ``None`` when every probe passed. The
        executor routes a task by its result's ``success``, never by these outputs, so marking
        only the outputs left the task successful and the run rejected with no correction round
        (#2308: ``cyc_1aeaea1c304d``'s declared list order, unrepaired). Both paths fold the
        returned failure into the result they return.

        Probes execute here but their rows were appended as evidence only: ``passed`` is
        computed from ``test_result`` alone, so a suite that passes while the delivered
        app violates its contract left the task SUCCESSFUL. The run was then rejected by
        the verdict roll-up with **zero correction rounds** — a diagnosis nobody was asked
        to act on (cyc_d0392c0a9c3d: the app answered 400 where the contract expects 422).

        Failing the task is what routes it, not what assigns blame. ``FailureLocus``
        already draws the line for this handler — "OWN_ARTIFACT = the test suite itself is
        broken (eve re-authors); SUBJECT = the suite ran and the app failed it (dev
        repairs)" — and a probe failure is the SUBJECT case by that definition. From there
        ``data.analyze_failure`` and ``governance.correction_decision`` decide ownership on
        the evidence, which matters because the evidence is genuinely ambiguous: 400 vs 422
        is either a route contradicting the contract or a contract declaring a status the
        design never meant, and those have opposite repairs. A constant routing every probe
        failure to dev would send half of them to rewrite code that was already correct.
        """

        vr = outputs.get("validation_result") or {}
        failing = [
            row
            for row in (vr.get("checks") or [])
            if isinstance(row, dict)
            and row.get("criterion_id")
            and row.get("status") in {ResultStatus.FAILED, ResultStatus.ERROR}
        ]
        if not failing:
            return None
        vr["passed"] = False
        outputs["outcome_class"] = TaskOutcome.SEMANTIC_FAILURE
        outputs.setdefault("failure_classification", FailureClassification.WORK_PRODUCT)
        logger.info(
            "qa.test: %d contract probe(s) failed — failing the task so correction "
            "engages (#1223): %s",
            len(failing),
            ", ".join(str(r.get("criterion_id")) for r in failing),
        )
        return "contract probe(s) failed: " + "; ".join(
            f"{r.get('criterion_id')}: {r.get('reason') or r.get('status')}" for r in failing
        )

    async def _append_contract_probe_rows(
        self,
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        patched_files: list[dict[str, Any]] | None = None,
    ) -> None:
        """Execute the seeded contract's behavioral probes (SIP-0098 §6.4, phase 98.5).

        Bind mode injects the contract's probe specs into this task's inputs
        (``contract_probes``, serialized ``Probe`` dicts). The app workspace is
        materialized from the same source artifacts the suite ran against, the
        runner boots it per the default execution profile, and each outcome lands
        as its own criterion-ID-stamped check row in ``validation_result`` — the
        rollup's contract-coverage accounting counts it like any other criterion.

        Additive evidence only, on both verdict paths (the #407 frontend_build
        pattern): a failed probe surfaces at the run verdict/rollup, not as a task
        failure here. A malformed entry is logged and skipped — the rollup then
        reports that criterion not-executed, never a silent pass.
        """
        raw = inputs.get("contract_probes")
        if not raw:
            return

        probes = []
        for entry in raw:
            try:
                probes.append(Probe.from_dict(entry))
            except ValueError:
                logger.warning("Skipping malformed contract_probes entry: %r", entry)
        if not probes:
            return

        # #2815: the tree the suite ran on, whose app the probes boot.
        run_tree = suite_run_tree(inputs)
        artifacts = [{"name": path, "content": content} for path, content in run_tree.items()]
        if patched_files:
            # #639: on the retest path the PATCHED tree must be under probe.
            # Sources are the dispatch-time workspace — probing only them
            # re-verifies the pre-repair app, and an accepted repair that
            # regresses probed behavior sails through (pf-50 shipped 200
            # against a pinned 201). materialize is last-wins, so the repaired
            # files overwrite their dispatch-time versions — the same overlay
            # order the retest suite run uses.
            artifacts.extend(
                {"name": f["filename"], "content": f.get("content", "")}
                for f in patched_files
                if isinstance(f, dict) and f.get("filename")
            )
        with tempfile.TemporaryDirectory(prefix="qa_probes_") as tmp:
            workspace = Path(tmp)
            materialize_artifacts(artifacts, workspace)
            # #822: boot the stack this cycle actually builds. Before this, `run_probes`
            # took the FastAPI profile as a default argument and nothing overrode it, so
            # every stack was booted with `uvicorn backend.main:app`.
            stack = scaffold_stack_for(inputs.get("resolved_config"))
            outcomes = await asyncio.to_thread(run_probes, workspace, probes, stack=stack)

        vr = outputs.setdefault("validation_result", {})
        vr.setdefault("checks", []).extend(probe_check_rows(outcomes))

    @staticmethod
    async def _run_test_suite(
        capability: Any,
        run_tree: dict[str, str],
        extracted: list[dict],
    ) -> tuple[Any, dict]:
        """Run the build-validation suite on ``run_tree`` (``qa_run_tree``) and return (result,
        report_artifact).

        Framework dispatch (pytest/vitest/both) and the #276 frontend build check
        live in ``test_runner`` (which owns test-framework knowledge). This handler
        stays framework-agnostic — it passes ``capability.test_framework`` through
        and reads only the generic ``RunTestsResult``.
        """

        source_file_records = [{"path": p, "content": c} for p, c in run_tree.items()]
        test_file_records = [
            {"path": rec["filename"], "content": rec["content"]} for rec in extracted
        ]

        test_result = await run_build_validation(
            capability.test_framework,
            source_file_records,
            test_file_records,
            timeout_seconds=capability.test_timeout_seconds,
        )

        # #935: whether the suite actually RAN was recoverable only from an artifact a
        # human had to open. `tests_pass` is exit-code driven, so "did not execute" and
        # "executed and passed" are one keystroke apart in the record and neither leaves
        # a log line. This is the same class as #926's emission capture: when a window
        # roll needs triage, the first question is what the runner did, and the answer
        # should not require archaeology.
        #
        # `uncollected` is logged beside the counts on purpose. A file the runner never
        # collected verifies nothing while the collected ones read green — SIP-0104 roll 1
        # shipped exactly that, and a count of test FILES cannot distinguish the two.
        logger.info(
            "qa_test_handler suite: framework=%s executed=%s exit_code=%s tests_passed=%s "
            "test_files=%s source_files=%s uncollected=%s error=%r",
            capability.test_framework,
            test_result.executed,
            test_result.exit_code,
            test_result.tests_passed,
            test_result.test_file_count,
            test_result.source_file_count,
            list(test_result.uncollected_test_files or ()),
            test_result.error,
        )

        report_lines = _test_report_lines(test_result)

        report_artifact = {
            "name": "test_report.md",
            "content": "\n".join(report_lines),
            "media_type": "text/markdown",
            "type": "test_report",
        }
        return test_result, report_artifact

    @staticmethod
    def _app_invocation(inputs: dict[str, Any]) -> AppInvocation | None:
        """The stack's own definition of "invokes the application" (#1126), resolved
        through the scaffold registry from the cycle's build profile. ``None`` for an
        unknown stack: the self-mocking detector then judges nothing and its row is
        banked with an EMPTY inspected inventory (#986) — "did not look", never "clean".
        """

        return app_invocation_for(scaffold_stack_for(inputs.get("resolved_config")))

    async def _behavior_contract_section(
        self, context: ExecutionContext, inputs: dict[str, Any]
    ) -> str:
        """Render the API BEHAVIOR CONTRACT block from executor-threaded lines, or "".

        #629 / pf-54: the contract pinned POST /runs → 201 and the error-code→status
        map, but only probes and repair prompts ever saw them — the INITIAL suite
        generation did not, and all five authored suite versions asserted 200-on-create
        (three added an undeclared /api prefix). The lines are contract-derived data
        (``VerificationContract.behavior_expectation_lines``); all instruction prose
        lives in the appendix asset (CLAUDE.md #448).
        """
        lines = [str(line).strip() for line in (inputs.get("api_behavior_contract") or [])]
        lines = [line for line in lines if line]
        if not lines:
            return ""
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return ""
        rendered = await renderer.render(
            "request.qa_test_behavior_contract_appendix",
            {"behavior_lines": "\n".join(f"- {line}" for line in lines)},
        )
        return rendered.content

    async def _dom_anchor_section(self, context: ExecutionContext, inputs: dict[str, Any]) -> str:
        """Render the DOM ANCHOR CONTRACT block from executor-threaded lines, or "".

        #659 / fay-6, fay-12: frontend suites churned every correction round on
        invented render details (roles, text, structure) because nothing
        arbitrates the DOM the way the api_behavior_contract arbitrates
        statuses. The lines are manifest-derived data
        (``scaffold.testid_surface_instructions``) and the view author receives
        the same inventory with an attach-and-preserve instruction; all prose
        lives in the appendix asset (CLAUDE.md #448).
        """
        lines = [str(line).strip() for line in (inputs.get("dom_testid_surface") or [])]
        lines = [line for line in lines if line]
        if not lines:
            return ""
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return ""
        rendered = await renderer.render(
            "request.qa_test_dom_anchor_appendix",
            {"testid_lines": "\n".join(f"- {line}" for line in lines)},
        )
        return rendered.content

    async def _client_surface_section(
        self, context: ExecutionContext, inputs: dict[str, Any]
    ) -> str:
        """Render the FROZEN API CLIENT block from executor-threaded lines, or "" (#668).

        Anchors arbitrate where the suite looks; this arbitrates what its mock of the
        client must honour — fay-14's suite stubbed a client shaped by imagination. The
        lines are stack-derived data (``scaffold.client_surface_instructions``); the
        prose lives in the appendix asset (CLAUDE.md #448).
        """
        lines = [str(line).strip() for line in (inputs.get("frozen_client_surface") or [])]
        lines = [line for line in lines if line]
        if not lines:
            return ""
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return ""
        rendered = await renderer.render(
            "request.qa_test_client_surface_appendix",
            {"client_lines": "\n".join(f"- {line}" for line in lines)},
        )
        return rendered.content

    async def _retained_cases_section(
        self, context: ExecutionContext, inputs: dict[str, Any]
    ) -> str:
        """Render the cases a previous attempt exposed, or "" (#1260).

        A re-dispatched ``qa.test`` is a fresh emission with no memory of the suite it
        replaces. The Next.js shakeout `cyc_9c379355b5e8` found a real defect — a route
        that drops a numeric ``capacity`` — had its correct fix refused for an unrelated
        reason, re-authored the suite without the case, and shipped the defect on a green
        verdict. #1123 already carries this fact to a qa *repair*; the executor now threads
        the same rows onto the re-dispatch (``prior_failing_cases``), and this renders them.

        Same fact and same line format as the repair brief (``failing_case_lines``); the
        instruction differs, because a re-author is not a repair — it must still COVER the
        behaviour rather than edit the case in place. The prose lives in the appendix asset
        (CLAUDE.md #448).
        """
        cases = [c for c in (inputs.get("prior_failing_cases") or []) if isinstance(c, dict)]
        if not cases:
            return ""
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return ""
        lines = failing_case_lines(cases)
        rendered = await renderer.render(
            "request.qa_test_retained_cases_appendix",
            {"case_lines": "\n".join(f"- {line}" for line in lines), "case_count": str(len(lines))},
        )
        return rendered.content

    async def _retake_section(
        self, context: ExecutionContext, inputs: dict[str, Any]
    ) -> tuple[str, dict[str, int]]:
        """The re-take's edit request (SIP-0086 §12a change 3, 1.8.2 plan §3.3), or "" — the
        suite the task already wrote, verbatim, and the edit form for it, with what it offered.

        Set only on the re-dispatch after a refunded repair round (``RETAKE_CURRENT_FILES_KEY``).
        A scaffold shell is filled by slot, never edited (the repair's own rule, #1583), so a
        fill-mode re-take is offered only the suite files it wrote beside its shells.
        """

        suite = inputs.get(RETAKE_CURRENT_FILES_KEY) or {}
        renderer = getattr(context.ports, "request_renderer", None)
        editable = sorted(set(suite) - scaffold_shell_paths(inputs))
        if not editable or renderer is None:
            return "", {}
        blocks = "\n\n".join(verbatim_block(path, suite[path]) for path in editable)
        current = await renderer.render(
            "request.cycle_repair_current_files", {"current_files": blocks}
        )
        lines, offered = editable_file_lines(editable, suite)
        form = await renderer.render(
            "request.cycle_repair_anchored_edit_appendix", {"editable_files": "\n".join(lines)}
        )
        rendered = await renderer.render(
            "request.qa_test_retake_appendix",
            {"current_files_section": current.content, "anchored_edit_section": form.content},
        )
        return rendered.content, offered

    def _apply_retake_edits(
        self,
        context: ExecutionContext,
        content: str,
        inputs: dict[str, Any],
        shape: _WholeFileTests,
        offered: dict[str, int],
    ) -> tuple[str, list[dict], dict[str, Any] | None, dict[str, Any] | None]:
        """A re-take's edits applied to the suite it was shown, in one transaction (SIP-0107 §14):
        ``(the response for file extraction, the suite's files it yields, the failure's outputs if
        refused, the form the re-take took)``. The form is the task's record (#1710), carried in
        its outputs whether the re-take was refused or not.

        The files it yields are the edited ones and, once the response produced anything, every
        offered file it neither edited nor re-emitted, byte for byte (§17's preservation, #1755).
        The transaction is over the suite it was shown: an untouched file is part of its
        candidate, not dropped from the tree the checks read, to be regenerated unverified.

        Every re-take offered the form records the form it took (``qa_retake_revision_form``,
        read like a repair's, SIP-0107 §46a/§46o): an edit, or the whole-suite re-emission deploy
        A saw on every such re-take, and the files it carried unchanged.
        """
        if not offered:
            return content, [], None, None
        import json

        suite = dict(inputs.get(RETAKE_CURRENT_FILES_KEY) or {})
        parse = parse_anchored_edits(content)
        body = strip_edit_blocks(content) if parse.found else content
        whole = [
            art
            for f in extract_fenced_files(shape.split(body), deletions_taken=True)
            if (art := shape.artifact_for(f)) is not None
        ]
        edited: list[dict] = []
        record: dict[str, Any] | None = None
        refused: dict[str, Any] | None = None
        if parse.found:
            application = apply_anchored_edits(
                parse,
                suite,
                writable=list(offered),
                producer=str(self._task_type),
                task_id=str(getattr(context, "task_id", "") or ""),
                whole_file_paths=[str(a.get("name") or "") for a in whole],
            )
            record = application.record()
            if application.accepted:
                edited = [
                    {
                        "name": path,
                        "content": text,
                        "media_type": _classify_file(path)[1],
                        "type": "test",
                    }
                    for path, text in sorted(application.outcome.changed_files().items())
                ]
            else:
                refused = {
                    "retake_edits": record,
                    "emission_failure": {
                        "reason": EMISSION_FAILURE_ANCHORED_EDIT_REFUSED,
                        "refusals": record["refusals"],
                        "expected_artifacts": list(inputs.get("expected_artifacts") or []),
                    },
                }
        # The form reads what the response produced; the carried files are not part of it.
        outputs: dict[str, Any] = {"artifacts": [] if refused else edited + whole}
        if record is not None:
            outputs["anchored_edits"] = record
        reading = revision_form_reading(
            offered, outputs, {path: len(text) for path, text in suite.items()}
        )
        # What ``handle`` will extract from the response, read the way it reads it (#566 maps a
        # lone filename-less fence onto the expected artifact), so a carried file never shadows
        # or duplicates one the response re-emitted.
        produced = {str(a["name"]) for a in edited} | {
            f["filename"]
            for f in extract_fenced_files(
                shape.split(body),
                expected_artifacts=inputs.get("expected_artifacts"),
                deletions_taken=True,
            )
        }
        carried = (
            [
                {
                    "name": path,
                    "content": suite[path],
                    "media_type": _classify_file(path)[1],
                    "type": "test",
                }
                for path in sorted(offered)
                if path not in produced and path in suite
            ]
            if produced and refused is None
            else []
        )
        form = {
            "handler": self._handler_name,
            "task_type": str(self._task_type),
            **reading,
            "carried": [a["name"] for a in carried],
        }
        logger.info("qa_retake_revision_form %s", json.dumps(form, sort_keys=True))
        if refused is not None:
            refused["qa_retake_revision_form"] = form
        return body, edited + carried, refused, form

    async def _assembly_notes_section(
        self, context: ExecutionContext, inputs: dict[str, Any]
    ) -> str:
        """Render the builder's assembly notes, or "" (#1312).

        The consumer half of the contract that replaced `qa_handoff.md`. The handoff was
        required of the builder, checked by four surfaces, and read by nothing — so the
        builder was asked every cycle for a document whose only effect was to fail. Its
        replacement is optional and is READ: what the builder alone knows about assembling
        the application reaches the author of its tests.

        Presence-keyed, like every appendix here: absent notes render nothing, and nothing
        is the expected case. The executor decides WHICH notes (`_resolve_assembly_notes`
        — never a failed emission, never a repair candidate, latest accepted wins); this
        renders what it was handed and names the artifact it came from, so a reader of the
        record can tell which emission the suite was written against.
        """
        notes = inputs.get("assembly_notes")
        if not isinstance(notes, dict):
            return ""
        content = str(notes.get("content") or "").strip()
        artifact_id = str(notes.get("artifact_id") or "").strip()
        if not content or not artifact_id:
            # Both halves or neither: notes with no provenance are exactly the stale-file
            # risk H2 exists to exclude, and an id with no content is a heading over
            # nothing.
            return ""
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return ""
        rendered = await renderer.render(
            "request.qa_test_assembly_notes_appendix",
            {"notes": content, "artifact_id": artifact_id},
        )
        return rendered.content

    async def _frozen_surface_section(
        self, context: ExecutionContext, inputs: dict[str, Any]
    ) -> str:
        """Render the APPLICATION TREE block from executor-threaded lines, or "".

        Roll 9 (cyc_a92eaa4f4052): the suite author imports app modules and packages,
        but its prompt-scoped artifact view is cut to the suite's own package prefix —
        so the tree it imports FROM is exactly what it cannot see. The emitted suite
        opened with `import request from 'supertest'` against a package.json declaring
        no such package, and V2's wrote `from .store import reset` against a module
        reachable only as `backend.store` (#787). The lines are manifest-derived data
        (``scaffold.frozen_surface_index_lines``), the same index dev receives (#861);
        all instruction prose lives in the appendix asset (CLAUDE.md #448).
        """
        lines = [str(line).strip() for line in (inputs.get("frozen_surface") or [])]
        lines = [line for line in lines if line]
        if not lines:
            return ""
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is None:
            return ""
        rendered = await renderer.render(
            "request.qa_test_frozen_surface_appendix",
            {"frozen_lines": "\n".join(lines)},
        )
        return rendered.content

    async def _fill_mode_section(self, context: ExecutionContext, inputs: dict[str, Any]) -> str:
        """Render the FILL MODE block when the envelope carries the scaffold, or "".

        One composition seam for every qa-role dispatch (#969): the brief is built in
        ``fill_mode_brief`` and shared with the self-eval pass and ``qa.test_repair``.
        """
        return await render_fill_mode_section(
            getattr(context.ports, "request_renderer", None),
            inputs.get("verification_scaffold"),
            inputs.get("expected_artifacts") or [],
        )

    async def _self_eval_fill_section(
        self,
        context: ExecutionContext,
        scaffold_input: dict[str, Any],
        fill_merge_evidence: dict[str, Any] | None,
    ) -> str:
        """The fill-mode addendum to the self-eval prompt, or "" (1.6.5 C, #947)."""
        if not scaffold_input:
            return ""
        return await render_self_eval_fill_section(
            getattr(context.ports, "request_renderer", None), fill_merge_evidence
        )

    #: The fill-merge evidence's home beside ``test_report.md`` (#999).
    FILL_MERGE_EVIDENCE_FILENAME = "fill_merge_evidence.json"

    @classmethod
    def _fill_merge_evidence_artifact(cls, evidence_extra: dict[str, Any]) -> dict | None:
        """The fill-merge evidence as a stored artifact, or None when the task ran in no
        fill mode (#999).

        #982 measures assertion strength at the merge seam and placed it in
        ``execution_evidence`` — which nothing persists: not the verification summary, not
        the checkpoint, not an artifact. So the instrument added *because* a 7x drop had
        been visible in data nobody read measured correctly at runtime and then
        evaporated, and the 1.6 window had to recompute it from the stored shells. This
        artifact is what the closing-claim reader — the verification-set driver's texture —
        reaches without container logs. Typed ``evidence`` so the suite runner
        (``_suite_files``, ``type == "test"``) never treats it as a suite.
        """
        fill_merge = evidence_extra.get("fill_merge")
        if not fill_merge:
            return None
        payload = {
            "fill_merge": fill_merge,
            "self_eval_fills": evidence_extra.get("self_eval_fills", []),
            "self_eval_passes": evidence_extra.get("self_eval_passes"),
        }
        return {
            "name": cls.FILL_MERGE_EVIDENCE_FILENAME,
            "content": json.dumps(payload, indent=2, sort_keys=True, default=str),
            "media_type": "application/json",
            "type": "evidence",
        }

    @staticmethod
    def _suite_files(artifacts: list[dict]) -> list[dict]:
        """The files the suite runs on: every test artifact the task will store.

        #1109 (1.6.5 B): the suite used to run on the file set computed BEFORE the
        self-eval loop, so a self-eval re-emission that fixed a blocking typed check
        was stored and never tested — roll 8 of the 1.6.4 set failed on a truncated
        file whose replacement was already in ``artifacts``, and a correction round
        was spent rediscovering it. Deriving the set from ``artifacts`` at the moment
        of the run makes "what ran" and "what was stored" the same thing.
        """
        return [
            {"filename": a["name"], "content": a["content"]}
            for a in artifacts
            if a.get("type") == "test"
        ]

    @staticmethod
    def _bank_additive_surface(
        evidence: dict[str, Any], kept: list[dict], invocation: AppInvocation | None
    ) -> None:
        """Write the additive half of the fill-merge evidence for ``kept`` — the artifacts at
        no shell path — into ``evidence``, in place.

        One statement for the merge and for every self-evaluation pass after it (#1535). The
        merge computed it only when fills arrived, so a pass that added a suite and no fill
        left the evidence describing the primary emission: 1.8.0 deploy A's Next.js
        checkpoint banked ``additive_containment: []`` beside a failed containment row.
        """

        # The retreat had TWO halves and the fills are only one. Shakedown #1's passing
        # attempt also dropped an entire additive suite — 81 store calls through TABLES, no
        # mocking — and ran 8 test files where the failing attempt ran 9. `extracted_files`
        # went 1 -> 0 in a log line nobody read.
        evidence.setdefault("assertion_strength", {})["additive_files"] = sorted(
            a["name"] for a in kept
        )
        # #1022: the containment findings for the additive surface, banked here for the
        # per-round record as #1052 first shipped them — and since 1.7.1 ALSO enforced, as
        # the typed check `additive_containment` on every suite file at the typed-acceptance
        # seam. Same function, so the record and the verdict cannot disagree.
        evidence["additive_containment"] = [str(f) for f in assess_additive_suite(kept, invocation)]

    def _merge_fill_artifacts(
        self,
        scaffold_input: dict[str, Any],
        fill_emission: Any,
        artifacts: list[dict],
        invocation: AppInvocation | None,
        *,
        subject_guard: SlotSubjectGuard | None = None,
    ) -> tuple[list[dict], list[dict], dict[str, Any]]:
        """Merge parsed fills into the scaffold and bound the additive surface.

        Returns ``(artifacts, merged_suite_files, fill_merge_evidence)``. A
        path-addressed emission at a scaffold shell path is DROPPED and recorded — in
        fill mode the slot protocol is the only way to touch a shell (the SIP §4.3
        posture; region-level enforcement itself lands in P4). Every declared slot ends
        in exactly one disposition; missing and rejected slots render as failing states
        inside the merged shells, attributed to the fill layer.
        """

        record = VerificationScaffoldManifest.from_dict(scaffold_input["manifest"])
        shell_paths = {f.path for f in record.files}
        dropped = sorted(a["name"] for a in artifacts if a["name"] in shell_paths)
        kept = [a for a in artifacts if a["name"] not in shell_paths]
        merged = merge_fills(
            list(scaffold_input["files"]),
            record,
            fill_emission,
            store_tables=scaffold_input.get("store_tables"),
            slot_element_kinds=scaffold_input.get("slot_element_kinds"),
            producer=TaskType.QA_TEST,
            subject_guard=subject_guard,
        )
        merged_artifacts = [
            {
                "name": f.path,
                "content": f.content,
                "media_type": _classify_file(f.path)[1],
                "type": "test",
            }
            for f in merged.files
        ]
        evidence = {
            "dispositions": [
                {"slot_id": d.slot_id, "disposition": d.disposition, "detail": d.detail}
                for d in merged.dispositions
            ],
            "counts": merged.disposition_counts(),
            "misaddressed": [
                {"slot_id": d.slot_id, "detail": d.detail} for d in merged.misaddressed
            ],
            "dropped_shell_rewrites": dropped,
            # #980: what the fills ASSERT, not just that slots were filled. The shakedown
            # banked a retreat as a clean success because the record could not tell 8 rich
            # fills from 8 that had dropped every store assertion. Banked rather than logged
            # so the per-roll record reads it from stored state.
            "assertion_strength": measure_assertion_strength(fill_emission),
        }
        # SIP-0104 §13f (#2664): each gated slot revision's verdict, and the refused ones.
        if merged.subject_verdicts:
            evidence["subject_gate"] = [v.to_dict() for v in merged.subject_verdicts]
        if merged.refused:
            evidence["refused"] = [v.to_dict() for v in merged.refused]
        self._bank_additive_surface(evidence, kept, invocation)
        merged_suite_files = [{"filename": f.path, "content": f.content} for f in merged.files]
        return kept + merged_artifacts, merged_suite_files, evidence

    def _append_scaffold_evidence(
        self,
        outputs: dict[str, Any],
        test_result: Any,
        merged_suite_files: list[dict[str, Any]],
        fill_merge_evidence: dict[str, Any],
        scaffold_input: dict[str, Any],
        artifacts: list[dict],
        invocation: AppInvocation | None,
    ) -> None:
        """Run the P5 pipeline and land its summary (SIP-0104 §5/§6).

        ONE landing: ``outputs["scaffold_evidence"]`` — the full summary, which
        ``build_failure_evidence`` threads into the correction loop's evidence (the same
        transport ``emission_failure`` and ``app_tracebacks`` ride) and the locus
        classifier reads from there.

        Deliberately NOT a ``validation_result.checks`` row. Roll 1 (cyc_04d36309d793)
        measured the cost of that: ``normalize_task_checks`` records any row carrying a
        ``status`` key, so an informational row aggregated as a verification check and
        surfaced in the cycle outcome's ``unverified`` list with reason ``unspecified``.
        Non-blocking, but a diagnostic is not evidence and must not be counted as one
        (SIP-0096 §6.1).
        """

        record = VerificationScaffoldManifest.from_dict(scaffold_input["manifest"])
        dispositions = {
            d["slot_id"]: d["disposition"]
            for d in fill_merge_evidence.get("dispositions", [])
            if isinstance(d, dict)
        }
        merged_contents = {m["filename"]: m["content"] for m in merged_suite_files}
        observations = classify_shell_failures(
            list(getattr(test_result, "test_failures", ()) or ()),
            merged_contents,
            record,
            dispositions,
            runner_executed=bool(getattr(test_result, "executed", False)),
        )
        probe_rows = [
            row
            for row in (outputs.get("validation_result") or {}).get("checks") or []
            if isinstance(row, dict) and row.get("criterion_id")
        ]
        correlations = correlate(observations, probe_rows)
        shell_paths = set(merged_contents)
        additive_count = sum(
            1
            for a in artifacts
            if a.get("type") == "test"
            and invocation is not None
            and invocation.is_suite(str(a.get("name", "")))
            and a.get("name") not in shell_paths
        )
        summary = build_scaffold_evidence_summary(
            record,
            dispositions,
            observations,
            correlations,
            additive_count,
            tuple(getattr(test_result, "uncollected_test_files", ()) or ()),
            # The containment findings' landing. Computed at the merge seam and, until
            # now, placed only in `execution_evidence` — which nothing persists (#999),
            # so "banked on every qa emission" was not true of the change that claimed
            # it. `scaffold_evidence` is in `outputs`, which reaches `failure_evidence`
            # and therefore the analyzer and the locus classifier.
            tuple(fill_merge_evidence.get("additive_containment", ()) or ()),
        )
        outputs["scaffold_evidence"] = summary.to_dict()

    def _build_focused_prompt(self, inputs: dict[str, Any], stack_notes: str = "") -> str:
        """Build a focused prompt for manifest-driven QA subtasks (SIP-0086).

        RC-6: When subtask_focus is present, this path is used exclusively.

        ``stack_notes`` is the stack's test notes (its development profile's test supplement,
        #3147), shown before the closing directive as the monolithic prompt shows them. Every
        plan's ``qa.test`` takes this path, and the shared fragment states no stack's runner.
        """
        prd = inputs.get("prd", "")
        focus = inputs["subtask_focus"]
        description = inputs.get("subtask_description", "")
        expected_files = inputs.get("expected_artifacts", [])
        acceptance_criteria = inputs.get("acceptance_criteria", [])
        # pf-33's package scoping, through the one function the composer counts it with (#2805).
        artifact_contents = qa_test_prompt_contents(inputs)

        # SIP-0104 (#933): in fill mode the deliverable is fills, and the appendix —
        # a managed asset — is the sole owner of the emission contract. Rendering an
        # authored filename here as "Expected Output Files" states a SECOND, competing
        # deliverable, and the closing directive below then makes it exclusive.
        fill_mode = bool(inputs.get("verification_scaffold"))

        parts = [f"## QA Task: {focus}\n\n{description}\n"]

        if not fill_mode:
            parts.append("### Expected Output Files\n")
            parts.extend(f"- `{f}`\n" for f in expected_files)

        # pf-36: typed criteria render ONLY through the authoritative expectations
        # block; the narrative section carries prose alone. The raw dump rendered
        # TypedChecks as dict-repr soup, so the corrected harness_boundary line
        # (and every other exact expectation) never reached the INITIAL suite
        # generation — eve self-built TestClient(app) on every fresh roll and only
        # her repairs (which get the block) complied. Same A2 treatment the repair
        # prompt received in pf-31 Fix A / pf-33.

        typed_lines = expectation_lines(acceptance_criteria)
        if typed_lines:
            parts.append("\n### Contract Expectations (authoritative — apply exactly)\n")
            parts.extend(f"- {line}\n" for line in typed_lines)
            acceptance_criteria = prose_criteria(acceptance_criteria)
        if acceptance_criteria:
            parts.append("\n### Acceptance Criteria (narrative)\n")
            parts.extend(f"- {c}\n" for c in acceptance_criteria)

        parts.append(f"\n### Context\nPRD:\n{prd}\n")

        if artifact_contents:
            parts.append("\n### Source Artifacts to Test\n")
            for name, content in artifact_contents.items():
                lang = fence_language(name)
                parts.append(f"**{name}:**\n```{lang}\n{content}\n```\n")

        if stack_notes.strip():
            parts.append(f"\n### This stack's tests\n\n{stack_notes.strip()}\n")

        # The "ONLY" clause is the direct negation of fill mode: it forbids emitting
        # anything but the authored file, and the fill appendix is appended AFTER it.
        # Roll 6 obeyed it exactly — one path-addressed file, zero fills, 8,192
        # completion tokens spent on the wrong deliverable. The rest of this
        # directive is orthogonal to fill mode and stays: the fence format is how
        # additive files are emitted, and the source-artifact guard has no
        # equivalent in the appendix.
        if not fill_mode:
            parts.append("\nProduce ONLY the files listed in Expected Output Files. ")
        else:
            parts.append("\n")
        # #1272: the example names THIS task's own expected file. React roll 5 copied the
        # literal `path/to/file` placeholder and emitted a correct suite at
        # `path/backend/tests/test_runs.py`; nothing expected that path, every criterion
        # naming the real one failed `file_not_found`, and a whole round was spent on a
        # suite that was already right. A placeholder in an example is an invitation to
        # copy it, and one token of it cost a round.
        # In FILL mode the authored filename belongs only to the appendix, where it is
        # marked additive — naming it here restores the second deliverable the slot table
        # competes with — so the concrete example is the non-fill path's alone.
        expected = [str(e) for e in (inputs.get("expected_artifacts") or []) if str(e).strip()]
        example = (
            f"```{fence_language(expected[0])}:{expected[0]}```"
            if expected and not fill_mode
            else "```<language>:<that file's own path>```"
        )
        parts.append(
            f"Use fenced code blocks whose header carries the file's own path — {example} — "
            "never a placeholder and never a prefixed variant of it. "
            "Do not reproduce source artifacts."
        )
        return "".join(parts)

    async def _handle_retest(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        capability: Any,
        start_time: float,
        retest_files: list[dict[str, Any]],
    ) -> HandlerResult:
        """Execute-only mode (#456): re-run a repaired test suite as-is.

        The correction loop's patch verification covers typed criteria only;
        ``tests_pass`` evidence is behavioral and must come from an actual
        execution of the repaired suite in this (the QA agent's) environment.
        No LLM is involved — the suite is provided in ``retest_files``, the
        source workspace comes from ``artifact_contents`` exactly as the
        original run saw it (``qa_run_tree``: the product's tree on a product's run, whose
        marker the retest forwards, #2815), and success is exactly "the suite passed".
        """
        del context  # no LLM/prompt ports in execute-only mode

        extracted = []
        for f in retest_files:
            if not isinstance(f, dict):
                continue
            filename = f.get("filename") or f.get("name") or f.get("path")
            if isinstance(filename, str) and filename:
                extracted.append({"filename": filename, "content": f.get("content", "")})
        if not extracted:
            return self._fail_result(start_time, inputs, "retest_files contained no usable files")

        run_tree = suite_run_tree(inputs)
        test_result, test_report_artifact = await self._run_test_suite(
            capability, run_tree, extracted
        )

        artifacts = [
            {
                "name": f["filename"],
                "content": f["content"],
                "media_type": _classify_file(f["filename"])[1],
                "type": "test",
            }
            for f in extracted
        ]
        artifacts.append(test_report_artifact)

        checks: list[dict[str, Any]] = []
        missing: list[str] = []
        passed = bool(test_result.executed and test_result.tests_passed)
        if not passed:
            if test_result.executed:
                detail = f"tests_failed:exit_{test_result.exit_code}"
                summary = f"Repaired suite still fails (exit {test_result.exit_code})"
            else:
                reason = test_result.error or "runner_error"
                detail = f"tests_not_executed:{reason}"
                summary = f"Repaired suite not executed: {reason}"

            checks.append(failed_tests_pass_row(test_result, qa_owned=_qa_owned_for(inputs)))
            missing.append(detail)
        else:
            summary = "Repaired suite passed"

        # #276 guard holds on the retest path too: a repair must not smuggle a
        # stub-fallback past the correction loop.

        stub_offenders = detect_stub_fallback_tests(artifacts)
        checks.append(
            _authenticity_row(
                CHECK_NO_STUB_FALLBACK_TESTS, stub_offenders, inspected_python_test_paths(artifacts)
            )
        )
        if stub_offenders:
            passed = False
            missing.append(f"stub_fallback_tests:{','.join(stub_offenders)}")
            summary = f"{summary}; repaired test masks the entrypoint: {', '.join(stub_offenders)}"

        # #915 on the retest path for the same reason: a repair told to make the suite
        # pass can satisfy that instruction by mocking the subject, and mocking is the
        # cheapest way to make any assertion true.
        invocation = self._app_invocation(inputs)
        mock_offenders = detect_self_mocking_tests(artifacts, invocation)
        mock_paths = [path for path, _ in mock_offenders]
        checks.append(
            _authenticity_row(
                CHECK_NO_SELF_MOCKING_TESTS,
                mock_paths,
                inspected_js_test_paths(artifacts, invocation),
            )
        )
        if mock_offenders:
            passed = False
            missing.append(f"self_mocking_tests:{','.join(mock_paths)}")
            summary = (
                f"{summary}; repaired test never invokes the application: {', '.join(mock_paths)}"
            )

        passed_count = sum(1 for c in checks if c.get("passed"))
        outputs: dict[str, Any] = {
            "summary": f"[qa] Re-executed repaired suite ({len(extracted)} file(s)): {summary}",
            "role": self._role,
            "artifacts": artifacts,
            "test_result": {
                "executed": test_result.executed,
                "exit_code": test_result.exit_code,
                "tests_passed": test_result.tests_passed,
                "test_file_count": test_result.test_file_count,
                "source_file_count": test_result.source_file_count,
                "summary": test_result.summary,
                "error": test_result.classifiable_error,
            },
            "validation_result": {
                "passed": passed,
                "checks": checks,
                "missing_components": missing,
                "coverage_ratio": (passed_count / len(checks)) if checks else 1.0,
                "summary": summary,
            },
        }

        if passed:
            outputs["outcome_class"] = TaskOutcome.SUCCESS
        else:
            outputs["outcome_class"] = TaskOutcome.SEMANTIC_FAILURE
            outputs["failure_classification"] = FailureClassification.WORK_PRODUCT

        # #407: frontend build is first-class evidence on this path too.
        fb = test_result.frontend_build
        if fb is not None:
            outputs["validation_result"]["checks"].append(_frontend_build_row(fb))

        # SIP-0098 98.5: probe evidence rides the retest path too — a repaired
        # suite's run must not under-count contract-criterion coverage. The
        # patched files overlay the dispatch-time sources (#639).
        await self._append_contract_probe_rows(inputs, outputs, patched_files=extracted)
        probe_failure = self._fail_task_on_failing_probes(outputs)
        if probe_failure:
            summary = probe_failure if passed else f"{summary}; {probe_failure}"
            passed = False
        # #1937: the tree this retest evaluated, the patched files over the sources (#639).
        await self._record_lint(
            outputs, {**run_tree, **{f["filename"]: f["content"] for f in extracted}}
        )

        duration_ms = (time.perf_counter() - start_time) * 1000
        evidence = HandlerEvidence.create(
            handler_name=self._handler_name,
            task_type=self._task_type,
            duration_ms=duration_ms,
            inputs_hash=self._hash_dict(inputs),
            outputs_hash=self._hash_dict(outputs),
            metadata={"retest": True},
        )
        return HandlerResult(
            success=passed,
            outputs=outputs,
            _evidence=evidence,
            error=None if passed else summary,
        )

    async def handle(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
    ) -> HandlerResult:

        start_time = time.perf_counter()

        prd = inputs.get("prd", "")
        prior_outputs = inputs.get("prior_outputs")
        resolved_config = inputs.get("resolved_config", {})
        capability_name = effective_development_profile(resolved_config)

        # Resolve capability (fail fast on unknown development_profile)
        try:
            capability = get_development_profile(capability_name)
        except ValueError as exc:
            return self._fail_result(start_time, inputs, str(exc))

        # #456 execute-only mode: the correction loop re-runs a repaired suite
        # verbatim — no generation, no LLM. The verdict is the execution.
        if inputs.get("retest_files"):
            return await self._handle_retest(
                context, inputs, capability, start_time, inputs["retest_files"]
            )

        prompt = await self._compose_user_prompt(
            context, inputs, capability, capability_name, prd, prior_outputs, start_time
        )
        if isinstance(prompt, HandlerResult):
            return prompt
        rendered, run_tree = prompt.rendered, prompt.run_tree
        shape, user_prompt = await self._shape_and_sections(context, inputs, prompt.user_prompt)
        request = await self._generation_request(
            context, inputs, capability, resolved_config, user_prompt, start_time
        )
        if isinstance(request, HandlerResult):
            return request
        messages, chat_kwargs = request.messages, request.chat_kwargs

        try:
            response, content = await self._llm_call(
                context,
                messages,
                chat_kwargs,
                inputs=inputs,
                started=start_time,
                apply_fault=True,
                fault_config=resolved_config,
                rendered=rendered,
            )
        except LLMError as exc:
            logger.warning("LLM call failed for %s: %s", self._handler_name, exc)
            return self._fail_result(start_time, inputs, str(exc))

        emission = self._settle_emission(
            context,
            inputs,
            content,
            response,
            chat_kwargs,
            shape,
            prompt.retake_offered,
            start_time,
        )
        if isinstance(emission, HandlerResult):
            return emission
        evidence_extra = emission.evidence_extra
        inputs = without_removed(inputs, emission.removals.accepted)

        # SIP-0086: Output validation + self-evaluation
        output_validation_enabled = resolved_config.get("output_validation", False)

        validation, artifacts = await self._validate_suite(
            context, inputs, prompt, request, emission, shape, output_validation_enabled, start_time
        )

        # Run generated tests and build report — on what the task will store (#1109).
        extracted = self._suite_files(artifacts)
        test_result, test_report_artifact = await self._run_test_suite(
            capability, run_tree, extracted
        )
        artifacts.append(test_report_artifact)
        evidence_artifact = self._fill_merge_evidence_artifact(evidence_extra)
        if evidence_artifact is not None:
            artifacts.append(evidence_artifact)

        # Fold test-execution outcome into validation. The qa.test handler's
        # objective is "produce tests that pass against the dev artifacts";
        # artifacts-present-and-non-stub is necessary but not sufficient. A
        # passing test file count with exit_code != 0 (e.g., import errors
        # causing pytest to collect 0 tests) must surface as SEMANTIC_FAILURE
        # so the correction protocol activates.
        if output_validation_enabled and not (test_result.executed and test_result.tests_passed):
            self._fold_suite_outcome(validation, test_result, inputs)

        if output_validation_enabled:
            tce_artifact = self._authenticity_rows(validation, artifacts, inputs, evidence_extra)
            if tce_artifact is not None:
                artifacts.append(tce_artifact)

        outputs, validation = await self._suite_outputs(
            inputs, prompt, request, emission, shape, validation, artifacts, test_result
        )
        return self._finish(start_time, inputs, outputs, validation, evidence_extra)

    async def _compose_user_prompt(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        capability: DevelopmentProfile,
        capability_name: str,
        prd: str,
        prior_outputs: dict | None,
        start_time: float,
    ) -> _QAPrompt | HandlerResult:
        """Step 1a (#1994): the user prompt on the focused or the monolithic path, the template it
        rendered, the source artifacts and what a re-take was shown; or the failure when the plan's
        artifacts are missing."""
        # SIP-0086 §12a change 3: what a re-take after a refunded repair was shown, if it is one.
        retake_offered: dict[str, int] = {}
        # SIP-0086 RC-6: focused prompt path for manifest-driven subtasks
        if inputs.get("subtask_focus") is not None:
            # #3147: the stack's runner, discovery and worked example are its notes, and the
            # shared fragment states none. A product's own repository shows its conventions
            # instead, as on the monolithic path (SIP-0112 H.29).
            user_prompt = self._build_focused_prompt(
                inputs,
                stack_notes=(
                    ""
                    if product_conventions_template(inputs)
                    else capability.test_prompt_supplement
                ),
            )
            behavior_section = await self._behavior_contract_section(context, inputs)
            if behavior_section:
                user_prompt = f"{user_prompt}\n{behavior_section}"
            dom_anchor_section = await self._dom_anchor_section(context, inputs)
            if dom_anchor_section:
                user_prompt = f"{user_prompt}\n{dom_anchor_section}"
            client_surface_section = await self._client_surface_section(context, inputs)
            if client_surface_section:
                user_prompt = f"{user_prompt}\n{client_surface_section}"
            retained_cases_section = await self._retained_cases_section(context, inputs)
            if retained_cases_section:
                user_prompt = f"{user_prompt}\n{retained_cases_section}"
            frozen_section = await self._frozen_surface_section(context, inputs)
            if frozen_section:
                user_prompt = f"{user_prompt}\n{frozen_section}"
            assembly_notes_section = await self._assembly_notes_section(context, inputs)
            if assembly_notes_section:
                user_prompt = f"{user_prompt}\n{assembly_notes_section}"
            disputes_section = await self._disputed_checks_section(
                getattr(context.ports, "request_renderer", None),
                criterion_identities(inputs.get("acceptance_criteria")),
            )
            if disputes_section:
                user_prompt = f"{user_prompt}\n{disputes_section}"
            # #1692: a bound cycle's test author is shown the failed cycle it continues.
            prior_section = await prior_cycle_section(
                getattr(context.ports, "request_renderer", None), inputs
            )
            if prior_section:
                user_prompt = f"{user_prompt}\n{prior_section}"
            # SIP-0112 E.4.3: a source-backed run's test author is shown the product it changes.
            repository_section = await source_repository_section(
                getattr(context.ports, "request_renderer", None), inputs, task_type=self._task_type
            )
            if repository_section:
                user_prompt = f"{user_prompt}\n{repository_section}"
            # SIP-0110 Appendix A §3.6 (#2178): this task's instructions, before the lessons.
            instructions_section = await task_instructions_section(
                getattr(context.ports, "request_renderer", None), inputs
            )
            if instructions_section:
                user_prompt = f"{user_prompt}{instructions_section}"
            project_section = await project_instructions_section(
                getattr(context.ports, "request_renderer", None), inputs
            )
            if project_section:
                user_prompt = f"{user_prompt}{project_section}"
            # SIP-0116 §7: this task's skills, after its project's instructions and before the lessons.
            equipment_section = await skills_section(
                getattr(context.ports, "request_renderer", None), inputs
            )
            if equipment_section:
                user_prompt = f"{user_prompt}{equipment_section}"
            # SIP-0110 §0.9: the lessons approved for this task, in a slot of their own. The
            # section opens with its own paragraph break.
            lessons_section = await cross_cycle_lessons_section(
                getattr(context.ports, "request_renderer", None), inputs
            )
            if lessons_section:
                user_prompt = f"{user_prompt}{lessons_section}"
            retake_section, retake_offered = await self._retake_section(context, inputs)
            if retake_section:
                user_prompt = f"{user_prompt}\n{retake_section}"
            rendered = None
        else:
            # Legacy monolithic prompt path (unchanged)

            # The plan the budget counted (#2809), else the vault's when the resolution didn't
            # select it (D3).
            val_plan = validation_plan(inputs.get("artifact_contents") or {})
            if val_plan is None:
                val_plan = await self._resolve_with_vault_fallback(inputs, VALIDATION_PLAN)
            # What the prompt shows, apart from the tree the suite runs on (#2815).
            sources = self._get_source_artifacts(inputs)

            # Check required artifacts (fail only when vault was available but empty)
            if val_plan is None and inputs.get("artifact_vault") is not None:
                return self._fail_result(
                    start_time, inputs, "Required plan artifacts not available"
                )

            rendered, user_prompt = await self._build_qa_prompt(
                context,
                prd,
                prior_outputs,
                capability,
                val_plan,
                sources,
                capability_name,
                inputs,
            )
        return _QAPrompt(
            user_prompt=user_prompt,
            rendered=rendered,
            run_tree=suite_run_tree(inputs),
            retake_offered=retake_offered,
        )

    async def _shape_and_sections(
        self, context: ExecutionContext, inputs: dict[str, Any], user_prompt: str
    ) -> tuple[_WholeFileTests, str]:
        """Step 1b (#1994): the output shape, and the prompt with the increment's test scope, the
        outlet's appendix and the shape's fill section."""
        # The output this generation produces (#1285, #1444): whole suite files, or fills
        # under a verification scaffold. Every step where the two differ is the shape's.
        shape = self._SHAPES[self._output_shape(inputs)](self, inputs)

        # #1884 (the owner's rule): what an increment's tests may assert, on both prompt paths,
        # before the fill appendix so the output form stays the last instruction.
        scope_section = await increment_test_scope_section(
            getattr(context.ports, "request_renderer", None), inputs
        )
        if scope_section:
            user_prompt = f"{user_prompt}\n{scope_section}"
            # The rule's other half: where unsupported behaviour goes instead of a test. The
            # suite's author alone is given the outlet; its repair is not (``repair_handlers``).
            renderer = getattr(context.ports, "request_renderer", None)
            if renderer is not None:
                outlet = await renderer.render("request.qa_test_proposed_behaviours_appendix", {})
                user_prompt = f"{user_prompt}\n{outlet.content}"

        # SIP-0104 P3: fill mode rides both prompt paths; a whole-file task adds nothing.
        fill_section = await shape.prompt_section(context)
        if fill_section:
            user_prompt = f"{user_prompt}\n{fill_section}"
        return shape, user_prompt

    async def _generation_request(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        capability: DevelopmentProfile,
        resolved_config: dict[str, Any],
        user_prompt: str,
        start_time: float,
    ) -> _QARequest | HandlerResult:
        """Step 1c (#1994): the assembled system prompt, the prompt after the retry feedback and the
        size guard, the messages and the chat kwargs; or the guard's failure."""
        # #448: include the qa.test task_type fragment (dependency constraint,
        # scope discipline) in the assembled system prompt. The fragment is the
        # externalized owner of task-content guidance — not inline literals.
        # SIP-0108 §10m: the identity layer is what the process IS (``context.role_id``); the
        # task-type fragment is the step's and is unchanged.
        # #3147: a product that tests only with Luau runners is given the fragment written for
        # its runner. Every other run keeps the task type's own, byte for byte.
        assembled = context.ports.prompt_service.assemble(
            context.role_id,
            "agent_start",
            task_type=TaskType.QA_TEST,
            variant=qa_test_prompt_variant(inputs),
        )
        system_prompt = assembled.content

        # Resolve model, token budget, and prompt guard
        model_name, max_tokens, context_window = self._resolve_model_budget(
            inputs, capability.max_completion_tokens, context.ports.llm.default_model
        )

        # #566: a re-dispatch after a zero-extraction failure carries the prior
        # marker — tell the model exactly what was discarded and the required
        # fence format instead of re-rolling blind.
        user_prompt = await self._apply_emission_retry_feedback(context, inputs, user_prompt)

        try:
            user_prompt = _guard_prompt_size(
                system_prompt,
                user_prompt,
                max_tokens,
                context_window,
                model_name,
            )
        except ValueError as exc:
            return self._fail_result(start_time, inputs, str(exc))

        generation_timeout = resolved_config.get("generation_timeout", 300)
        agent_overrides = inputs.get("agent_config_overrides", {})
        agent_model = inputs.get("agent_model") or None

        chat_kwargs: dict[str, Any] = {
            "max_tokens": max_tokens,
            "timeout_seconds": generation_timeout,
        }
        if agent_model:
            chat_kwargs["model"] = agent_model
        if "temperature" in agent_overrides:
            chat_kwargs["temperature"] = agent_overrides["temperature"]
        # #1285: which of this capability's two outputs this generation produces. The
        # handler already knows — `verification_scaffold` is what puts it in fill mode —
        # and the declaration is about the output, so it is told rather than inferring
        # from the id alone.
        reasoning = resolve_reasoning_level(
            self._task_type,
            agent_overrides=agent_overrides,
            model_name=model_name,
            output_shape=self._output_shape(inputs),
        )
        chat_kwargs.update(reasoning_kwargs(reasoning))

        messages = [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ]
        return _QARequest(
            assembled=assembled,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            messages=messages,
            chat_kwargs=chat_kwargs,
        )

    def _settle_emission(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        content: str,
        response: ChatMessage,
        chat_kwargs: dict[str, Any],
        shape: _WholeFileTests,
        retake_offered: dict[str, int],
        start_time: float,
    ) -> _QAEmission | HandlerResult:
        """Step 1d (#1994): the response after the re-take's edits, its files merged and authorized,
        and the evidence it starts; or the refusal, or the failure for a response with nothing to
        extract."""
        # SIP-0086 §12a change 3: a re-take's edits apply to the suite it was shown, in one
        # transaction; a refused one fails the task with the refusal, as a repair's does.
        content, retake_edited, retake_refused, retake_form = self._apply_retake_edits(
            context, content, inputs, shape, retake_offered
        )
        if retake_refused is not None:
            return self._fail_result(
                start_time, inputs, "the re-take's edits were refused", outputs=retake_refused
            )
        extracted = extract_fenced_files(
            shape.split(content),
            expected_artifacts=inputs.get("expected_artifacts"),
            deletions_taken=True,
        )
        # #2612: a qa step removes only a test the product's runners hold; one refused fails the
        # emission, named.
        removals = read_deletions(
            shape.split(content), inputs, self._task_type, (f["filename"] for f in extracted)
        )
        if removals.refused:
            return self._fail_result(
                start_time, inputs, removals.error(), outputs=removals.outputs()
            )
        # #924: the three outcomes below are indistinguishable afterwards, and P3 renders
        # a REJECTED fill as the same failing state as a MISSING one — so "the author
        # emitted nothing", "the author emitted fills that were refused", and "the author
        # emitted a file instead of fills" all present identically as unfilled slots.
        # Window rolls 3 and 5 were each diagnosed twice from the result rather than the
        # emission, wrongly, for exactly this reason.
        logger.info(
            "%s emission parse: fills=%d duplicate_slots=%d extracted_files=%d "
            "expected=%s scaffold_bound=%s",
            self._handler_name,
            shape.fill_count,
            shape.duplicate_count,
            len(extracted),
            inputs.get("expected_artifacts"),
            shape.scaffold_bound,
        )
        if not extracted and not shape.has_fills() and not retake_edited and not removals.found:
            return self._no_fenced_blocks_result(start_time, inputs, content, response, chat_kwargs)

        artifacts = [
            {
                "name": f["filename"],
                "content": f["content"],
                "media_type": _classify_file(f["filename"])[1],
                "type": _extracted_type(f["filename"]),
            }
            for f in extracted
        ] + retake_edited

        evidence_extra: dict[str, Any] = {}
        if retake_form is not None:
            # #1710: the form the re-take took is the task's record, not only a log line.
            evidence_extra["qa_retake_revision_form"] = retake_form

        artifacts = shape.merge(artifacts, evidence_extra)
        artifacts = self._authorized(artifacts, inputs, evidence_extra)
        return _QAEmission(
            content=content,
            artifacts=artifacts,
            evidence_extra=evidence_extra,
            retake_form=retake_form,
            removals=removals,
        )

    async def _validate_suite(
        self,
        context: ExecutionContext,
        inputs: dict[str, Any],
        prompt: _QAPrompt,
        request: _QARequest,
        emission: _QAEmission,
        shape: _WholeFileTests,
        output_validation_enabled: bool,
        start_time: float,
    ) -> tuple[ValidationResult, list[dict[str, Any]]]:
        """Step 1e (#1994): the emission's validation, the self-evaluation pass it opens when a check
        fails, and the outlet settled; returns the validation and the artifacts the suite runs on.
        """
        content, artifacts = emission.content, emission.artifacts
        evidence_extra, retake_form = emission.evidence_extra, emission.retake_form
        system_prompt, user_prompt = request.system_prompt, request.user_prompt
        chat_kwargs, rendered = request.chat_kwargs, prompt.rendered

        # #670 / RC-9b: shared across self-eval passes so per-criterion
        # evaluator-error counts accumulate (2-strikes escalation), dev parity
        typed_error_counts: dict[str, int] = {}

        if output_validation_enabled:
            validation = await self._validated(
                context, inputs, artifacts, typed_error_counts=typed_error_counts
            )

            # Self-evaluation loop
            if not validation.passed:
                # #946: this branch is the SOLE trigger for a second model call, and
                # nothing recorded which check opened it. The run summary afterwards
                # showed 29/29 accepted, so the failure was unreadable from stored state
                # — a whole extra generation, invisible in the record it produced. Roll 1
                # burned 3,574 tokens here (68% of the qa task's wall clock) and the only
                # way to learn why was to reconstruct it by hand from artifacts.
                #
                # Log the failing checks by name, not the count. "1 check failed" sends a
                # reader back to the artifacts, which is the state this exists to end.
                # `expected_artifacts` in particular fails for a reason fill mode makes
                # invisible (#947): the plan's chosen filename is demoted while the check
                # still hard-requires it.
                failing = failing_check_names(validation.checks)
                logger.info(
                    "qa_test_handler self_eval trigger: failing_checks=%s missing=%s summary=%r",
                    failing or ["<none named>"],
                    validation.missing_components,
                    validation.summary,
                )
                before_passes = {str(a.get("name")) for a in artifacts}
                validation, artifacts = await self._self_evaluate(
                    context,
                    inputs,
                    validation=validation,
                    artifacts=artifacts,
                    evidence_extra=evidence_extra,
                    typed_error_counts=typed_error_counts,
                    transcript=(system_prompt, user_prompt, content),
                    chat_kwargs=chat_kwargs,
                    started=start_time,
                    rendered=rendered,
                    followup=shape,
                )
                artifacts = self._authorized(artifacts, inputs, evidence_extra)
                if retake_form is not None:
                    # #1727 (the owner's ruling): the transaction is the re-take plus the pass
                    # that completed it, each part named — the edit above, and what the pass
                    # added, so an edit-only count stays derivable.
                    retake_form["completed_by_self_eval"] = sorted(
                        {str(a.get("name")) for a in artifacts} - before_passes
                    )
        else:
            validation = ValidationResult(passed=True, summary="Validation disabled")
        artifacts, validation = _settle_outlet(artifacts, validation, evidence_extra)
        return validation, artifacts

    def _fold_suite_outcome(
        self, validation: ValidationResult, test_result: RunTestsResult, inputs: dict[str, Any]
    ) -> None:
        """Step 1f (#1994): a suite that failed, or never ran, folded into the validation, which it
        mutates."""
        if test_result.executed:
            detail = f"tests_failed:exit_{test_result.exit_code}"
            fail_note = f"Tests failed (exit {test_result.exit_code})"
        else:
            reason = test_result.error or "runner_error"
            detail = f"tests_not_executed:{reason}"
            fail_note = f"Tests not executed: {reason}"

        validation.checks.append(failed_tests_pass_row(test_result, qa_owned=_qa_owned_for(inputs)))
        validation.passed = False
        validation.missing_components.append(detail)
        validation.summary = (
            fail_note
            if validation.summary in ("", "All checks passed")
            else f"{validation.summary}; {fail_note}"
        )
        if validation.checks:
            passed_count = sum(1 for c in validation.checks if c["passed"])
            validation.coverage_ratio = passed_count / len(validation.checks)

    def _authenticity_rows(
        self,
        validation: ValidationResult,
        artifacts: list[dict[str, Any]],
        inputs: dict[str, Any],
        evidence_extra: dict[str, Any],
    ) -> dict | None:
        """Step 1g (#1994): the two authenticity rows (stub fallbacks, self-mocking suites) and the
        coverage ratio, folded into the validation, which it mutates; the validation recorded as
        evidence; and the typed-check evaluation artifact, if there is one."""
        # #276: a generated test that hides a broken entrypoint import behind
        # an ImportError fallback validates a stub app, not the deliverable —
        # so `tests_passed` above can be falsely green (the stub collects and
        # passes). Flag it so acceptance fails and the correction loop
        # regenerates the test against the real module.

        stub_offenders = detect_stub_fallback_tests(artifacts)
        validation.checks.append(
            _authenticity_row(
                CHECK_NO_STUB_FALLBACK_TESTS,
                stub_offenders,
                inspected_python_test_paths(artifacts),
            )
        )
        if stub_offenders:
            validation.passed = False
            validation.missing_components.append(f"stub_fallback_tests:{','.join(stub_offenders)}")
            note = (
                "Generated test masks the real entrypoint behind an "
                f"ImportError stub: {', '.join(stub_offenders)}"
            )
            validation.summary = (
                note
                if validation.summary in ("", "All checks passed")
                else f"{validation.summary}; {note}"
            )

        # #915: the TypeScript sibling, and worse — a stub-fallback suite fails
        # loudly because a reconstruction misbehaves, while a self-mocking suite
        # asserts what it told its own mock to return and therefore PASSES. Fills
        # cannot do this (the frozen spine invokes the handler and enforcement
        # rejects edits to it); additive files carried the rule only as prose.
        invocation = self._app_invocation(inputs)
        mock_offenders = detect_self_mocking_tests(artifacts, invocation)
        mock_paths = [path for path, _ in mock_offenders]
        validation.checks.append(
            _authenticity_row(
                CHECK_NO_SELF_MOCKING_TESTS,
                mock_paths,
                inspected_js_test_paths(artifacts, invocation),
            )
        )
        if mock_offenders:
            validation.passed = False
            validation.missing_components.append(f"self_mocking_tests:{','.join(mock_paths)}")
            note = "Generated test never invokes the application: " + "; ".join(
                f"{path} {reason}" for path, reason in mock_offenders
            )
            validation.summary = (
                note
                if validation.summary in ("", "All checks passed")
                else f"{validation.summary}; {note}"
            )

        # Both authenticity rows now bank unconditionally, so the ratio moves on a
        # clean pass too — recompute once here rather than only on the failure legs.
        if validation.checks:
            passed_count = sum(1 for c in validation.checks if c.get("passed"))
            validation.coverage_ratio = passed_count / len(validation.checks)

        evidence_extra["validation_result"] = self._validation_record(validation)

        # Issue #114: emit per-task typed-check evaluation artifact for
        # the gate evaluator. Same shape/semantics as the dev handler.
        tce_artifact = self._build_typed_check_evaluation_artifact(
            validation.checks,
            inputs.get("subtask_index"),
            self._task_type,
            inputs.get("workspace_revision_id"),
        )
        return tce_artifact

    async def _suite_outputs(
        self,
        inputs: dict[str, Any],
        prompt: _QAPrompt,
        request: _QARequest,
        emission: _QAEmission,
        shape: _WholeFileTests,
        validation: ValidationResult,
        artifacts: list[dict[str, Any]],
        test_result: RunTestsResult,
    ) -> tuple[dict[str, Any], ValidationResult]:
        """Step 1h (#1994): the task's outputs, with the outcome, the frontend build's row, the
        contract probes, the lint and the scaffold evidence; returns them, and the validation after
        a failing probe is folded in."""
        rendered, run_tree = prompt.rendered, prompt.run_tree
        content, evidence_extra = emission.content, emission.evidence_extra
        assembled, retake_form = request.assembled, emission.retake_form

        if test_result.tests_passed:
            test_suffix = ", all tests passed"
        elif test_result.left_to_the_product_runner:
            test_suffix = f", {test_result.summary}"
        elif test_result.executed:
            test_suffix = f", tests failed (exit code {test_result.exit_code})"
        else:
            test_suffix = f", tests not run: {test_result.error}" if test_result.error else ""

        outputs: dict[str, Any] = {
            "summary": f"[qa] Generated {len(artifacts) - 1} test file(s){test_suffix}",
            "role": self._role,
            "artifacts": artifacts,
            # #431: generated-vs-stored accounting for extraction-loss diagnosis
            "emission_stats": _emission_stats(len(content), artifacts),
            "test_result": {
                "executed": test_result.executed,
                "exit_code": test_result.exit_code,
                "tests_passed": test_result.tests_passed,
                "test_file_count": test_result.test_file_count,
                "source_file_count": test_result.source_file_count,
                "summary": test_result.summary,
                "error": test_result.classifiable_error,
            },
            "prompt_provenance": self._prompt_provenance(assembled, rendered),
            **emission.removals.outputs(),
        }

        # Phase 6: outcome classification, and the validation evidence on BOTH branches
        # (#597, #1271 — register entry 46).
        self._attach_outcome(outputs, validation, evidence_extra)

        # #407: record the fullstack frontend build as a first-class SIP-0096
        # check on BOTH the pass and fail paths. run_build_validation folds a
        # frontend skip/failure into the combined result, so without this a
        # required frontend_build that never executed (Node absent, #306) would
        # read green — the SIP-0070 D13 false-green. A *passing* fullstack run
        # must record frontend_build=passed too, or requiring it would false-block.
        # Runs after the classification above so it isn't overwritten by the
        # failure-path validation_result assignment.
        fb = test_result.frontend_build
        if fb is not None:
            vr = outputs.setdefault("validation_result", {})
            vr.setdefault("checks", []).append(_frontend_build_row(fb))

        # SIP-0098 98.5: execute seeded behavioral probes and append their rows
        # (both verdict paths, like frontend_build above — additive evidence).
        await self._append_contract_probe_rows(inputs, outputs)
        probe_failure = self._fail_task_on_failing_probes(outputs)
        if probe_failure:
            validation = dataclasses.replace(
                validation,
                passed=False,
                summary=(
                    probe_failure if validation.passed else f"{validation.summary}; {probe_failure}"
                ),
            )
        # #1937: the tree the suite ran on (#2815).
        await self._record_lint(outputs, run_tree)

        # SIP-0104 P5: the scaffold evidence, after the probes (register entry 43).
        shape.append_evidence(outputs, test_result, artifacts)

        if retake_form is not None:
            # SIP-0107 §20 on the re-take path (#1727): the identity of exactly the set this
            # re-take's suite and checks read, which storage proves it stores.

            outputs[RETAKE_EVALUATED_REVISION_KEY] = candidate_revision_id(None, artifacts)
        return outputs, validation

    def _authorized(
        self, artifacts: list[dict], inputs: dict[str, Any], evidence_extra: dict[str, Any]
    ) -> list[dict]:
        """``_drop_unowned_overwrites``, with what it dropped named in the task's evidence."""
        kept, dropped = _drop_unowned_overwrites(artifacts, inputs)
        if dropped:
            logger.warning(
                "%s dropped %d file(s) outside its namespace that another producer owns, before "
                "its suite and checks run: %s (#1913)",
                self._handler_name,
                len(dropped),
                ", ".join(dropped),
            )
            evidence_extra.setdefault("qa_unowned_dropped", []).extend(dropped)
        return kept

    async def _build_qa_prompt(
        self,
        context: ExecutionContext,
        prd: str,
        prior_outputs: dict | None,
        capability: Any,
        val_plan: str | None,
        sources: dict[str, str],
        capability_name: str,
        inputs: dict[str, Any] | None = None,
    ) -> tuple[Any, str]:
        """Build the QA prompt via renderer or fallback. Returns (rendered, user_prompt).

        SIP-0112 H.29: a plan-less task of a repository-backed product is shown the product as a
        plan's task is (``source_repository_section``: its map, its conventions, how it is checked
        and where its runners find a test), and none of the prose a sample application's skeleton
        is described by: the scaffold's harness, and the profile's test supplement where the view
        shows the stack's conventions for a product in its place."""
        rendered = None
        renderer = getattr(context.ports, "request_renderer", None)
        if renderer is not None:
            task_inputs = inputs or {}
            variables: dict[str, str] = {
                "prd": prd,
                "test_supplement": (
                    ""
                    if product_conventions_template(task_inputs)
                    else capability.test_prompt_supplement
                ),
            }
            if val_plan:
                variables["validation_plan"] = f"\n\n## Validation Plan\n\n{val_plan}"
            if sources:
                source_parts = ["\n\n## Source Files to Test\n"]
                for path, code in sources.items():
                    lang = fence_language(path)
                    source_parts.append(f"\n### {path}\n```{lang}\n{code}\n```\n")
                variables["source_files"] = "\n".join(source_parts)
            # #3147: the harness block is a pytest scaffold's (a root conftest.py and its
            # ``client`` fixture); a vitest stack's author is shown its own harness in its notes.
            if not source_backed(task_inputs) and capability.runs_pytest:
                harness = await renderer.render("request.qa_test_scaffold_harness_block", {})
                variables["scaffold_harness_section"] = harness.content
            repository = await source_repository_section(
                renderer, task_inputs, task_type=self._task_type
            )
            if repository:
                variables["source_repository_section"] = repository
            variables["prior_outputs"] = self._format_prior_outputs(prior_outputs)
            # SIP-0110 Appendix A §3.6 (#2674): this task's instructions and its project's, before
            # the lessons, as the focused path shows them. None handed renders the prompt unchanged.
            instructions = await task_instructions_section(renderer, inputs or {})
            if instructions:
                variables["task_instructions_section"] = instructions
            project = await project_instructions_section(renderer, inputs or {})
            if project:
                variables["project_instructions_section"] = project
            # SIP-0116 §7: this task's skills, after its project's instructions and before the lessons.
            skills = await skills_section(renderer, inputs or {})
            if skills:
                variables["skills_section"] = skills
            # SIP-0110 §0.9 (#2509): the lessons approved for this task, in a slot of their own, as
            # the other build-authoring seams show them. None supplied renders the prompt unchanged.
            lessons = await cross_cycle_lessons_section(renderer, inputs or {})
            if lessons:
                variables["cross_cycle_lessons_section"] = lessons
            rendered = await renderer.render(
                "request.qa_test.test_validate",
                variables,
            )
            return rendered, rendered.content

        user_prompt = self._build_user_prompt(
            prd,
            prior_outputs,
            val_plan=val_plan,
            sources=sources,
            capability_name=capability_name,
        )
        return None, user_prompt
