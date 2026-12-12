"""Candidate acceptance — turn a proposed repair into an accepted or rejected patch.

The accepted-patch path, lifted out of ``DispatchedFlowExecutor`` by step 2 of the 1.7.5
recovery extraction map. One sentence of responsibility: *turn a proposed repair into an
accepted or rejected candidate under grants, verification, retest and evidence rules.*

**The authority split this seam is one half of.** Two authorisation moments exist and
they stay distinct. *Repair authority* — what the repairing producer is permitted to
attempt — is a ``WriteGrant`` (``write_authorization.py``) resolved before generation by
``scaffold_enforcement``. *Candidate authorisation* — whether the emitted candidate lies
inside that authority — is what block 1 here checks, with the REPAIRING step's grants
(#1323, #1350). This module consumes the grant the repair resolved; it does not re-derive
one, and a second derivation of the same rule is the inconsistency Scoped Code Revision
exists to remove.

**The name.** ``PatchAcceptance`` is the current domain vocabulary — the thing accepted is
a patch everywhere the code and the records speak of it. When Scoped Code Revision lands
the accepted thing will not always originate as a file patch and ``CandidateAcceptance``
will age better; the name is not changed speculatively here, and the pressure is recorded
so the 1.8 plan renames it deliberately or explains why not (map §4 step 2).
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from squadops.capabilities.handlers.source_repository import source_backed
from squadops.capabilities.qa_run_tree import product_runners
from squadops.cycles.acceptance_check_spec import CHECK_SPECS
from squadops.cycles.acceptance_evaluation import resolve_check_stack
from squadops.cycles.check_registry import (
    CHECK_TESTS_PASS,
    OWED_DERIVED,
    OWED_PRODUCED,
    OWED_UNDECLARED,
    compose_owed_framework_rows,
)
from squadops.cycles.correction_signature import (
    OPERATION_REPAIR_REFUSED_MARKER,
    REPAIR_REFUSED_MARKER,
    REPAIR_SUITE_PASSES_ON_HEAD_MARKER,
    RetestReduction,
    criterion_identity,
    failure_signature,
    render_signature,
    retest_reduction_or_refusal,
)
from squadops.cycles.deletions import DELETIONS_KEY
from squadops.cycles.failure_evidence import build_failure_evidence
from squadops.cycles.implementation_plan import resolve_criteria_for_files
from squadops.cycles.patch_verification import (
    EXECUTED_IN_RUNTIME_API,
    FILE_ABSENT_REASONS,
    PATCH_PASSED,
    PATCH_UNVERIFIABLE,
    RETAKE_EVALUATED_REVISION_KEY,
    STRUCTURALLY_UNEVALUABLE_REASONS,
    candidate_revision_id,
    overlay_artifacts,
    skip_reasons,
    supersede_evidence_artifacts,
    verify_patched_artifacts,
)
from squadops.cycles.scaffold_enforcement import carry_named_producers, named_producer
from squadops.cycles.scaffold_integrity_evidence import STAGE_PATCH_VERIFICATION
from squadops.cycles.verification_contract import VerificationContract
from squadops.cycles.verification_integrity import ResultStatus
from squadops.cycles.verification_normalize import row_is_blocking_failure
from squadops.execution.execution_errors import _ExecutionError
from squadops.execution.setup_failure_correction import setup_correction_progress
from squadops.projects.derived_profile import runner_holds
from squadops.stacks.development_profiles import (
    collected_test_patterns_for,
    matches_test_file_patterns,
)
from squadops.stacks.scaffold_contract import emit_contract_dict
from squadops.tasks.models import TaskResultStatus
from squadops.tasks.task_types import authors_qa_suite, emits_required_files, runs_an_operation

if TYPE_CHECKING:
    from squadops.cycles.models import ArtifactRef, Cycle
    from squadops.tasks.models import TaskEnvelope, TaskResult

logger = logging.getLogger(__name__)

#: The action for a repair whose progress is kept (#1522): its retest made progress on the round's
#: failures and broke nothing (``retest_reduction``, #2306). The executor stores the kept set as accepted state, re-derives the
#: task's workspace from it, and routes the retest's failure as the next round's: the retest
#: already ran the task on the kept tree, so nothing is re-dispatched.
KEEP_PROGRESS = "keep_progress"
#: The holder keys a kept repair travels under, from ``_keep_progress`` to the executor.
KEPT_ARTIFACTS_KEY = "kept_artifacts"
KEPT_OUTPUTS_KEY = "kept_outputs"
KEPT_NEXT_FAILURE_KEY = "kept_next_failure"


def correction_is_deadlocked(
    verification_status: str, verification_reason: str | None, *, retest_decides: bool
) -> bool:
    """True when no further round could ever produce a verdict (#1221).

    The invariant: **a repair loop must never re-dispatch a task whose verification
    cannot, even in principle, return a verdict.** pf-47/pf-49 asserted exactly that and
    implemented it for one task type — its `retest_decides` escape needs a `test_result`,
    which only ``qa.test`` produces. A ``development.develop`` repair has none, so on a
    stack whose criteria cannot execute in this environment (runtime-api has no node, so
    stack #2's compile checks skip) every dev repair is refused unheard and the loop
    spends its whole budget learning nothing. `cyc_05abfc7c1f00` burned all three rounds
    on `app/api/runs/route.ts`, re-dispatching an identical task after two identical
    unverifiable verdicts.

    Terminating does not fix the inability to verify — the checks belong where their
    toolchain exists, which is a larger change deliberately taken after the 1.7.0 cut.
    It replaces three rounds of silence with one named reason.
    """
    return (
        verification_status == PATCH_UNVERIFIABLE
        and verification_reason in STRUCTURALLY_UNEVALUABLE_REASONS
        and not retest_decides
    )


#: #870: the rejected-repair carry is bounded — three entries per task, 500 characters
#: each. An unbounded carry would put a whole rejected emission into the next repair's
#: prompt, which is how a "tell the next round why" fact becomes the round's whole budget.
_REPAIR_REJECTION_ENTRY_LIMIT = 3
_REPAIR_REJECTION_CHAR_LIMIT = 500


def _record_repair_rejection(carry: dict[str, list[str]] | None, task_id: str, entry: str) -> None:
    """Append a rejected-repair fact to the run-lived carry (#870), bounded.

    ``None`` carry (legacy call paths, tests) is a no-op — recording evidence is
    additive and must never fail the acceptance path it documents.
    """
    if carry is None:
        return
    entries = carry.setdefault(task_id, [])
    entries.append(entry[:_REPAIR_REJECTION_CHAR_LIMIT])
    del entries[:-_REPAIR_REJECTION_ENTRY_LIMIT]


def _prove_candidate_identity(
    envelope: TaskEnvelope, subject: _PatchSubject, verification: Any, artifacts: list[dict]
) -> str:
    """The stored set's identity, proven equal to the verified candidate's, or the run fails.

    SIP-0107 §20: ``verified_revision_id == persisted_revision_id``, or nothing is accepted.
    The verifier took the candidate's identity; this recomputes it over the base and the
    artifacts about to be stored, after every step between them (the retest, evidence
    supersession, the owed-row derivation) has run. A mismatch is a framework integrity failure
    whatever the checks said — a verdict about one tree cannot accept another — so it fails the
    run loudly rather than re-dispatching, which would bury a framework defect under an ordinary
    correction round (the #1350 precedent).
    """
    verified_revision_id = verification.candidate_revision_id
    persisted_revision_id = candidate_revision_id(subject.workspace_files, artifacts)
    if verified_revision_id != persisted_revision_id:
        logger.error(
            "patch_candidate_identity task=%s MISMATCH verified_revision_id=%s "
            "persisted_revision_id=%s base_revision_id=%s (SIP-0107 §20)",
            envelope.task_id,
            verified_revision_id,
            persisted_revision_id,
            verification.workspace_revision_id,
        )
        raise _ExecutionError(
            f"patch acceptance task={envelope.task_id}: the set about to be stored is not the "
            f"candidate that was verified (verified_revision_id={verified_revision_id}, "
            f"persisted_revision_id={persisted_revision_id}) — SIP-0107 §20"
        )
    logger.info(
        "patch_candidate_identity task=%s verified_revision_id=%s persisted_revision_id=%s "
        "base_revision_id=%s (SIP-0107 §20)",
        envelope.task_id,
        verified_revision_id,
        persisted_revision_id,
        verification.workspace_revision_id,
    )
    return persisted_revision_id


def _verified_criteria(verification: Any) -> frozenset[tuple[str, str]]:
    """The typed criteria the patch's verification executed and passed (#2306), each as
    ``criterion_identity``: its check and params. A criterion verification skipped, such as one on
    a file the patch doesn't carry, or failed at warning severity, isn't among them."""
    rows = (record.to_check_row() for record in getattr(verification, "checks", ()) or ())
    return frozenset(
        criterion_identity(str(row["check"]), row.get("params"))
        for row in rows
        if row["status"] == ResultStatus.PASSED
    )


def _executed(row: Mapping[str, Any]) -> bool:
    """Whether a retest row is evidence its check was evaluated: not one that skipped (#2306). A
    probe skipped because its subject never launched looked at nothing."""
    status = row.get("status")
    return status != ResultStatus.SKIPPED if status is not None else "passed" in row


def _progress_made(reduction: RetestReduction) -> str:
    """What a kept repair's retest did, for the next round's carry (#1522, #2306)."""
    said = f"cleared {len(reduction.cleared)} of {len(reduction.before)} failure(s) and added none"
    if reduction.unmasked:
        said += f", and ran {len(reduction.unmasked)} failing test(s) the round never reached"
    if reduction.improved:
        said += f" ({', '.join(reduction.improved)} got better)"
    return said


def _retest_reduction_of(
    envelope: TaskEnvelope,
    result: TaskResult,
    retest_result: TaskResult,
    verified_criteria: frozenset[tuple[str, str]] = frozenset(),
) -> RetestReduction | None:
    """The round's failures against its retest's, both read through the evidence builder the
    correction runner's own signature reads (#1522). A check counts as evaluated by the retest
    when one of its rows names it, and ``tests_pass`` also when its suite executed, since a
    passing suite leaves no failure row.

    #2306: a row that skipped is no evidence, so it doesn't count. And a typed criterion the
    patch's verification ran and passed counts (``verified_criteria``), criterion by criterion.
    The retest runs only the suite and its rows, so a round that also failed a typed check was
    refused as unevaluated, although the candidate the retest ran had already passed it."""
    retest_outputs = retest_result.outputs or {}
    rows = (retest_outputs.get("validation_result") or {}).get("checks") or []
    evaluated = {
        str(row["check"])
        for row in rows
        if isinstance(row, dict) and row.get("check") and _executed(row)
    }
    test_result = retest_outputs.get("test_result")
    if isinstance(test_result, dict) and test_result.get("executed") is True:
        evaluated.add(CHECK_TESTS_PASS)
    # #2340: the task's contract probes are compared without their reason.
    probe_ids = frozenset(
        str(probe["id"])
        for probe in (envelope.inputs or {}).get("contract_probes") or []
        if isinstance(probe, Mapping) and probe.get("id")
    )
    round_evidence = build_failure_evidence(envelope, result, prior_plan_deltas_count=0)
    retest_evidence = build_failure_evidence(envelope, retest_result, prior_plan_deltas_count=0)
    reduction, refusal = retest_reduction_or_refusal(
        round_evidence, retest_evidence, frozenset(evaluated), probe_ids, verified_criteria
    )
    if reduction is None:
        # #2340: why a retest that failed was not taken as progress, readable without a replay.
        logger.info(
            "progress_not_kept task=%s why=%s round=[%s] retest=[%s] evaluated=%s "
            "verified_criteria=%d (#1522, #2306)",
            envelope.task_id,
            refusal,
            "; ".join(render_signature(failure_signature(round_evidence) or frozenset())),
            "; ".join(render_signature(failure_signature(retest_evidence) or frozenset())),
            ",".join(sorted(evaluated)),
            len(verified_criteria),
        )
    return reduction


#: The runners a repaired suite is read by, each as ``(roots, file_pattern)``
#: (``qa_run_tree.product_runners``).
SuiteRunners = tuple[tuple[tuple[str, ...], str], ...]


def suite_runners(inputs: Mapping[str, Any]) -> SuiteRunners:
    """The product's own runners when the task is a repository-backed product's, else ``()``, which
    reads a repaired suite by its stack (SIP-0112 H.29).

    A product's tests are where its runners collect them, and a stack's collected-test vocabulary
    can place them: ``nextjs_ts``'s is the scaffold's ``__tests__/`` rule (#1534), which a product
    made from that blueprint needn't keep. A product with no runner to read keeps its stack's
    reading, since the qa image's run is then the only one there is."""
    return product_runners(inputs) if source_backed(inputs) else ()


def _repaired_suite_files(
    patched_artifacts: Sequence[Mapping[str, Any]],
    resolved_config: Mapping[str, Any],
    runners: SuiteRunners,
) -> list[str]:
    """The patched files a runner would collect as a suite (#1269).

    A repository-backed product's are the files one of its own ``runners`` holds: under that
    runner's roots, named by its pattern (``runner_holds``, SIP-0112 H.29). A sample application's,
    or a product's with no runner, are read through what the stack's runner collects
    (``collected_test_patterns_for``/``matches_test_file_patterns``, #846, #1534). Neither reads the
    artifact's ``type``: a repair's files are typed by extension, so a repaired
    ``backend/tests/test_runs.py`` arrives as ``code`` and a ``type``-keyed rule would
    miss exactly the case this exists for.
    """

    names = [
        name
        for artifact in patched_artifacts
        if isinstance(artifact, Mapping) and (name := str(artifact.get("name") or ""))
    ]
    if runners:
        return [
            name
            for name in names
            if any(runner_holds(roots, pattern, name) for roots, pattern in runners)
        ]
    patterns = collected_test_patterns_for(resolved_config)
    if not patterns:
        return []
    return [name for name in names if matches_test_file_patterns(name, patterns)]


#: The values the accepted-patch path hands from one of its steps to the next (the 1.7.5
#: recovery extraction map §4 step 1). A 511-line method carried these as locals; naming
#: them is what makes the step boundaries checkable — each step declares what it consumes
#: rather than reading whatever the one before happened to leave behind.


@dataclasses.dataclass(frozen=True)
class _PatchSubject:
    """What the patch verification runs against.

    ``patched_artifacts`` is what an accepted patch RE-STORES; ``workspace_files`` rides
    as a separate base and is never re-stored under the repaired task's type (#643).
    """

    resolved_config: dict[str, Any]
    criteria: list[Any]
    patched_artifacts: list[dict[str, Any]]
    workspace_files: dict[str, Any]
    file_owned: list[Any]
    #: What a repaired suite is read by: the product's runners, or ``()`` for the stack's
    #: vocabulary (``suite_runners``).
    runners: SuiteRunners


def _refusal_detail(record: Any) -> str:
    """A failed row as the next round is told it: the check and its reason, and, for a check
    that holds a repair to its own files (#3430), every finding it carried. Such a row's reason
    is only the stage that failed, and the finding is the file and line."""
    said = f"{record.check}: {record.reason or 'failed'}"
    spec = CHECK_SPECS.get(record.check)
    found = record.actual.get("diagnostics") if isinstance(record.actual, dict) else None
    if spec is None or not spec.repair_gate or not found:
        return said
    return f"{said} ({'; '.join(str(line) for line in found)})"


@dataclasses.dataclass(frozen=True)
class _PatchVerdict:
    """What the verification said, plus the two readings the not-passed path turns on.

    ``retest_decides``: structurally unevaluable checks with behavioural evidence to
    re-run instead (pf-47/pf-49). ``unrepairable_here``: no further round can produce a
    verdict at all, which is terminated with a named reason rather than rejected
    unheard (#1221).
    """

    verification: Any
    failed_records: list[Any]
    retest_decides: bool
    unrepairable_here: bool


@dataclasses.dataclass(frozen=True)
class _RetestOutcome:
    """The corrected outputs after the retest, and what it produced.

    ``evidence is None`` means no retest ran — distinct from a retest that produced no
    artifacts, which ``supersede_evidence_artifacts`` treats the same way (drop).
    """

    corrected_outputs: dict[str, Any]
    rows: list[dict[str, Any]]
    evidence: list[dict[str, Any]] | None
    #: #1522: set when the retest did not pass but made progress and broke nothing
    #: (``retest_reduction``, #2306). The repair is kept, whole, rather than discarded, and
    #: ``failed_retest`` (the retest's own result) is the next round's failure.
    reduction: RetestReduction | None = None
    failed_retest: TaskResult | None = None


class PatchAcceptance:
    """The accepted-patch path (map §4 step 2).

    Holds no ports. Four late-bound callables, following the ``store_artifact=lambda …``
    precedent already on ``CorrectionRunner`` (SIP-0097 §6.3, "executor residual,
    residual-but-watched"): three SIP-0100 enforcement helpers the executor also calls
    from two other seams — one of which, ``_emit_scaffold_integrity_evidence``, is
    already duplicated on ``CorrectionRunner``, so a third copy here is the obvious wrong
    move — and ``reexecute_repaired_suite``, which map §4 step 4 leaves on
    ``CorrectionRunner`` untouched.

    Run-lived records (the bound scaffold record, the rejected-repair carry, the
    compliance counter) arrive at call time, never on the instance: this object is built
    once per executor and a run's state must not outlive its run.
    """

    def __init__(
        self,
        *,
        reexecute_repaired_suite: Callable[..., Any],
        reexecute_operation: Callable[..., Any],
        enforce_frozen_ownership: Callable[..., tuple[list[dict], list[Any]]],
        emit_integrity_evidence: Callable[[Any, Any], None],
        enforce_compliance_budget: Callable[..., None],
        read_repaired_suite_on_head: Callable[..., Any],
    ) -> None:
        self._read_repaired_suite_on_head = read_repaired_suite_on_head
        self._reexecute_repaired_suite = reexecute_repaired_suite
        self._reexecute_operation = reexecute_operation
        self._enforce_frozen_ownership = enforce_frozen_ownership
        self._emit_integrity_evidence = emit_integrity_evidence
        self._enforce_compliance_budget = enforce_compliance_budget

    async def accept(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        repair_artifacts: list[dict[str, Any]],
        patched_result_holder: dict[str, Any] | None,
        *,
        run_id: str = "",
        cycle: Cycle | None = None,
        correction_attempts: int = 0,
        round_seq: int = 0,
        prior_outputs: dict[str, Any] | None = None,
        all_artifact_refs: list[str] | None = None,
        stored_artifacts: list[tuple[str, ArtifactRef]] | None = None,
        completed_task_ids: list[str] | None = None,
        plan_delta_refs: list[str] | None = None,
        profile: Any = None,
        flow_run_id: str | None = None,
        enriched_envelope: TaskEnvelope | None = None,
        budget_guard: Callable[[], None] | None = None,
        interface_manifest: Any = None,
        repair_rejection_carry: dict[str, list[str]] | None = None,
        repair_typed_checks: Sequence[dict[str, Any]] = (),
        bound_record: Any = None,
        compliance_counter: dict[str, int] | None = None,
    ) -> str:
        """Behaviorally verify a patch (#389); return "accept_patch", "continue", or
        ``KEEP_PROGRESS`` for a repair whose retest made progress and broke nothing (#1522, #2306).

        Verification itself is the pure ``patch_verification`` module; this
        method only assembles its inputs from the failed task and renders the
        corrected result. Any non-pass (failed, unverifiable, no repair
        artifacts, no holder) falls back to the pre-#389 re-dispatch path —
        conservative by construction, never a false accept.

        #456: typed criteria are necessary but not sufficient when the failed
        task carries behavioral evidence — ``tests_pass`` is synthesized from
        the task's executed ``test_result``, so a patched result that keeps the
        stale pre-repair ``test_result`` records the failure as the check's
        final state no matter what the typed rows say. When the failed outputs
        carry a ``test_result``, the repaired suite is re-executed in the QA
        agent's environment (via the correction runner) and the corrected
        result takes the retest's fresh behavioral evidence. A retest that
        fails — or can't run — falls back to "continue", same as a typed miss.
        """
        if not repair_artifacts or patched_result_holder is None:
            return "continue"

        # The seven steps this path has always run, in order. They were the comment
        # headers of a 511-line method on the executor until #1152 step 1 made each a
        # method, and step 2 moved the set here. The data crossing each boundary is
        # declared (the three carriers above) rather than left in a shared local, which
        # is what makes a step's inputs checkable rather than merely conventional.
        authorized = self._authorize_repair_artifacts(
            repair_artifacts,
            envelope,
            bound_record=bound_record,
            cycle=cycle,
            compliance_counter=compliance_counter,
        )
        if authorized is None:
            return "continue"
        repair_artifacts = authorized

        subject = self._build_patch_subject(
            envelope,
            result,
            repair_artifacts,
            enriched_envelope=enriched_envelope,
            interface_manifest=interface_manifest,
        )

        verdict = await self._verify_patch(
            envelope, result, repair_artifacts, subject, repair_typed_checks=repair_typed_checks
        )

        refusal = self._refuse_unpassed_patch(
            envelope,
            verdict,
            correction_attempts=correction_attempts,
            repair_rejection_carry=repair_rejection_carry,
        )
        if refusal is not None:
            return refusal

        retest = await self._retest_patched_suite(
            envelope,
            result,
            subject,
            run_id=run_id,
            cycle=cycle,
            correction_attempts=correction_attempts,
            round_seq=round_seq,
            prior_outputs=prior_outputs,
            all_artifact_refs=all_artifact_refs,
            stored_artifacts=stored_artifacts,
            completed_task_ids=completed_task_ids,
            plan_delta_refs=plan_delta_refs,
            profile=profile,
            flow_run_id=flow_run_id,
            enriched_envelope=enriched_envelope,
            budget_guard=budget_guard,
            repair_rejection_carry=repair_rejection_carry,
            verified_criteria=_verified_criteria(verdict.verification),
        )
        if retest is None:
            return "continue"
        if retest.reduction is not None and retest.failed_retest is not None:
            return self._keep_progress(
                envelope,
                subject,
                verdict,
                retest.reduction,
                retest.failed_retest,
                patched_result_holder,
                correction_attempts=correction_attempts,
                deletions=(result.outputs or {}).get(DELETIONS_KEY) or (),
            )

        if await self._suite_passes_on_head(
            envelope,
            repair_artifacts,
            run_id=run_id,
            cycle=cycle,
            correction_attempts=correction_attempts,
            stored_artifacts=stored_artifacts,
            enriched_envelope=enriched_envelope,
            repair_rejection_carry=repair_rejection_carry,
        ):
            return "continue"

        patched_artifacts, spine_rows = self._settle_patch_evidence(
            envelope, subject, verdict, retest
        )

        return self._accept_patch(
            envelope,
            result,
            patched_result_holder,
            subject,
            verdict,
            retest,
            patched_artifacts,
            spine_rows,
        )

    def _authorize_repair_artifacts(
        self,
        repair_artifacts: list[dict[str, Any]],
        envelope: TaskEnvelope,
        *,
        bound_record: Any,
        cycle: Cycle | None,
        compliance_counter: dict[str, int] | None,
    ) -> list[dict[str, Any]] | None:
        """Block 1 — the repairing step's grants, before the overlay.

        Returns the artifacts that may be verified, or ``None`` when nothing survives
        and the caller must fall back to re-dispatch. Raises ``_ExecutionError`` on an
        artifact naming no producer: judged under the failed task's grants that would be
        the #1350 defect again, silently.
        """
        # #1323: the verified set must be the set that will be stored. Storage enforces the
        # producer's grants (``_collect_artifacts_and_checkpoint``); verification did not,
        # so a repair that rewrote a path the producer may not write was verified on the
        # overlay WITH the file, reported passed, and had the file dropped at storage —
        # the failing row superseded, the defect still in the tree (1.7.2 React roll 1,
        # ``docker/serve.py``). Enforce here with the same grants, before the overlay.
        #
        # #1350: "the same grants" are the REPAIRING step's, which every repair artifact
        # names for itself (``name_producer`` in the correction runner) — the failed task's
        # grants judged a dev repair of a dev slot as a QA write to it and refused the
        # patch (``cyc_375bdea6e140``). An artifact naming no producer is refused loudly:
        # judged under the failed task's grants it would be that defect again, silently.
        if bound_record is not None:
            unnamed = [
                str(a.get("name") or a.get("path") or "(unnamed)")
                for a in repair_artifacts
                if named_producer(a) is None
            ]
            if unnamed:
                raise _ExecutionError(
                    f"patch authorization task={envelope.task_id}: {len(unnamed)} repaired "
                    f"path(s) name no producer ({', '.join(unnamed)}) — a repair's grants are "
                    "the repairing step's, and the correction runner names that step on every "
                    "repair emission (#1350)"
                )
            repair_artifacts, dropped = self._enforce_frozen_ownership(
                repair_artifacts, bound_record, envelope, stage=STAGE_PATCH_VERIFICATION
            )
            for record in dropped:
                self._emit_integrity_evidence(record, envelope)
            if dropped:
                logger.warning(
                    "patch authorization task=%s: %d repaired path(s) dropped before "
                    "verification, %d retained — %s (#1323)",
                    envelope.task_id,
                    len(dropped),
                    len(repair_artifacts),
                    ", ".join(str(r.normalized_path) for r in dropped),
                )
                if compliance_counter is not None and cycle is not None:
                    self._enforce_compliance_budget(dropped, cycle, envelope, compliance_counter)
            if not repair_artifacts:
                logger.warning(
                    "patch_verification task=%s refused: every repaired path was one the "
                    "producer may not write — nothing to verify (#1323)",
                    envelope.task_id,
                )
                return None

        return repair_artifacts

    def _build_patch_subject(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        repair_artifacts: list[dict[str, Any]],
        *,
        enriched_envelope: TaskEnvelope | None,
        interface_manifest: Any,
    ) -> _PatchSubject:
        """Block 2 — what the verification runs against: the overlay, the accepted
        workspace tree beside it, and the criteria the repaired files own."""
        resolved_config = (envelope.inputs or {}).get("resolved_config") or {}
        criteria = (envelope.inputs or {}).get("acceptance_criteria") or []
        patched_artifacts = overlay_artifacts(
            (result.outputs or {}).get("artifacts") or [], repair_artifacts
        )
        # #643: verify against the accepted workspace tree, not just the task's
        # own files — module_imports and the #591 import pre-gate need the
        # scaffold siblings present or a correct repair can never be accepted
        # (fay-1: both candidates rejected in a routes.py-only workspace).
        # Workspace rides as a separate base: patched_artifacts is what an
        # accepted patch RE-STORES (#389 swap below), and the tree must never
        # be re-stored under the repaired task's type.
        workspace_files = ((enriched_envelope or envelope).inputs or {}).get(
            "acceptance_workspace_files"
        ) or {}
        # #870: the criteria OWNED by the files the repair rewrote, derived from the
        # canonical contract emission (M0a: emission equals the pinned artifact).
        # Presence-keyed on the manifest like every other manifest surface; a
        # derivation failure disables the gate rather than the verification.
        file_owned: list[Any] = []
        if interface_manifest is not None:
            try:
                file_owned = resolve_criteria_for_files(
                    VerificationContract.from_dict(emit_contract_dict(interface_manifest)),
                    [a.get("name") for a in patched_artifacts if isinstance(a, dict)],
                )
            except Exception as exc:
                logger.warning("patch file-owned gate unavailable: %s", exc)
        if file_owned:
            logger.info(
                "patch file-owned gate: %d criteria own the repaired files (task=%s)",
                len(file_owned),
                envelope.task_id,
            )
        return _PatchSubject(
            resolved_config=resolved_config,
            criteria=criteria,
            patched_artifacts=patched_artifacts,
            workspace_files=workspace_files,
            file_owned=file_owned,
            # The dispatched task's view: only the enriched envelope carries ``source_repository``.
            runners=suite_runners((enriched_envelope or envelope).inputs or {}),
        )

    async def _verify_patch(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        repair_artifacts: list[dict[str, Any]],
        subject: _PatchSubject,
        *,
        repair_typed_checks: Sequence[dict[str, Any]],
    ) -> _PatchVerdict:
        """Block 3 — verify, and say why nothing executed rather than only that nothing
        did. Carries the two derived readings the not-passed path turns on: whether the
        retest decides alone, and whether further rounds can produce a verdict at all."""
        verification = await verify_patched_artifacts(
            subject.criteria,
            subject.patched_artifacts,
            workspace_files=subject.workspace_files,
            stack=resolve_check_stack(subject.resolved_config),
            typed_acceptance_enabled=subject.resolved_config.get("typed_acceptance", True),
            command_acceptance_enabled=subject.resolved_config.get(
                "command_acceptance_checks", True
            ),
            file_owned_criteria=subject.file_owned,
            # #1229: what the repair executed on its own patch, in its own container —
            # carried on the protocol result (#1256). ``result`` here is the FAILED task's;
            # reading the rows off it found none in every live round (cyc_c6db3ffc1f4e).
            agent_checks=repair_typed_checks,
            # #1264: the repair's own files, not the overlay's (which carries the failed
            # task's artifacts too) — what #1259's absent-file rule is keyed on.
            repaired=[a.get("name") for a in repair_artifacts if isinstance(a, dict)],
            # #1312: the deliverable set is the BUILDER repair's blocking criterion, now
            # that the handoff's `sections_present` row is gone. Guarded by the same
            # predicate the spine row uses — a dev or qa repair is judged by its contract
            # criteria, and handing it a file list would charge it for files another role
            # owns (the #1259 class).
            required_files=(
                (envelope.inputs or {}).get("expected_artifacts") or []
                if emits_required_files(envelope.task_type)
                else []
            ),
        )
        # pf-33: name the failed checks — "status=failed reason= checks=7" forced
        # a by-hand artifact replay to learn WHICH check rejected the patch.
        # (#870: the rows are PatchCheckRecord dataclasses; the original dict-shaped
        # comprehension matched nothing and logged "failed=-" on every rejection.)
        failed_records = [
            record
            for record in verification.checks
            if record.severity == "error" and record.status in ("failed", "error")
        ]
        failed_checks = [record.check for record in failed_records]
        agent_rows = [r for r in verification.checks if r.executed_in != EXECUTED_IN_RUNTIME_API]
        # #1276: why nothing executed, not just that nothing did. "unverifiable /
        # no_executed_blocking_checks" reads as an absent toolchain and is equally
        # produced by an absent FILE — the 1.7.1 Next.js roll 1 shape, where the R7
        # readout could not tell the two apart because the line carried neither reason.
        logger.info(
            "patch_verification task=%s task_type=%s status=%s reason=%s checks=%d failed=%s "
            "decided_by_agent=%d agent_rows=%d agent_executed=%d skips=%s",
            envelope.task_id,
            envelope.task_type,
            verification.status,
            verification.reason or "",
            len(verification.checks),
            ",".join(failed_checks) or "-",
            verification.decided_by_agent,
            len(agent_rows),
            sum(1 for r in agent_rows if r.status in ("passed", "failed")),
            skip_reasons(verification.checks) or "-",
        )
        # pf-47/pf-49: when a task's checks are structurally unevaluable (a frontend
        # test file — every AST check skips by design), "unverifiable" is not caution,
        # it is a deterministic repair deadlock: no repair can EVER produce an executed
        # verdict, so the loop burns its whole budget rejecting repairs unheard. The
        # behavioral retest below re-runs the actual failing suite against the patched
        # workspace — stronger evidence than the checks it stands in for — so for
        # exactly these reasons, and only with behavioral evidence to re-run, the
        # retest verdict decides alone. Evaluator errors, parse failures, and real
        # check failures keep failing closed, unchanged.
        #
        # #1586: the behavioral evidence is the SUITE, not the failed result's memory of
        # having run one. A qa.test that failed at EMISSION never carried a `test_result`
        # (#1269 said so for the accept path and re-keyed its retest on what the patch
        # contains); keyed only on `result.outputs` here, the repair that finally supplied
        # the suite was refused unheard as `no_typed_criteria` and the round terminated as
        # a deadlock — with the retest one step downstream, able to run exactly that suite
        # (1.8.0 absent-suite diagnostic, cyc_53d6ff52c989: the plan carried no typed row
        # on the qa task). Same key as block 5: a repair carrying a suite the stack's runner
        # collects has something to run, so the retest decides.
        repaired_suites = (
            _repaired_suite_files(
                subject.patched_artifacts, subject.resolved_config, subject.runners
            )
            if authors_qa_suite(envelope.task_type)
            else []
        )
        retest_decides = (
            verification.status == PATCH_UNVERIFIABLE
            and verification.reason in STRUCTURALLY_UNEVALUABLE_REASONS
            and (
                isinstance((result.outputs or {}).get("test_result"), dict)
                or bool(repaired_suites)
                # SIP-0117 R4.4: a remote operation's behavioural evidence is the operation.
                # Its task carries no typed criterion, so without this its every repair
                # would be refused unheard and the round would end as a deadlock.
                or runs_an_operation(envelope.task_type)
            )
        )
        if retest_decides:
            logger.info(
                "patch_verification task=%s structurally unevaluable (%s) — "
                "behavioral retest decides",
                envelope.task_id,
                verification.reason,
            )
        # #1221: structurally unevaluable AND no behavioral evidence to stand in for the
        # checks is a deadlock, not a rejection. pf-47/pf-49 named this exactly — "no
        # repair can EVER produce an executed verdict, so the loop burns its whole budget
        # rejecting repairs unheard" — and answered it with `retest_decides`, which needs
        # a `test_result` only `qa.test` produces. A `development.develop` repair has
        # none, so on a stack whose criteria cannot execute here (runtime-api has no node,
        # so stack #2's compile checks skip) every dev repair is refused unheard.
        # cyc_05abfc7c1f00 spent all three rounds on `app/api/runs/route.ts` this way,
        # re-dispatching an identical task after two identical unverifiable verdicts.
        #
        # Terminating is not a fix for the inability to verify — the toolchain belongs
        # where the checks can run, which is #1221's option C and deliberately after the
        # cut. It stops the waste and, more importantly, replaces three rounds of silence
        # with one named reason a reader can act on.
        unrepairable_here = correction_is_deadlocked(
            verification.status, verification.reason, retest_decides=retest_decides
        )
        return _PatchVerdict(
            verification=verification,
            failed_records=failed_records,
            retest_decides=retest_decides,
            unrepairable_here=unrepairable_here,
        )

    def _refuse_unpassed_patch(
        self,
        envelope: TaskEnvelope,
        verdict: _PatchVerdict,
        *,
        correction_attempts: int,
        repair_rejection_carry: dict[str, list[str]] | None,
    ) -> str | None:
        """Block 4 — a rejected patch is recorded with its reason, never discarded.

        Returns the action the caller must take (``"continue"``, or
        ``"break_correction"`` when no further round can produce a verdict), or ``None``
        when the patch passed and acceptance proceeds.
        """
        verification = verdict.verification
        failed_records = verdict.failed_records
        retest_decides = verdict.retest_decides
        unrepairable_here = verdict.unrepairable_here
        if verification.status != PATCH_PASSED and not retest_decides:
            # #870: tell the next round WHY this repair was rejected — the named
            # failed checks with reasons, not just a status in the log.
            failed_detail = "; ".join(_refusal_detail(record) for record in failed_records)
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {correction_attempts}: {REPAIR_REFUSED_MARKER} "
                f"({verification.reason or 'failed checks'})"
                + (f" — {failed_detail}" if failed_detail else ""),
            )
            if unrepairable_here:
                # #1273: say WHICH absence this was. `no_executed_blocking_checks` is
                # produced by an absent toolchain AND by an absent file — every row
                # skipping `file_not_found` because the repair wrote prose instead of the
                # file — and the two have opposite remedies. Next.js roll 1 terminated
                # under the toolchain wording for a file that was never written.
                absent_files = sorted(
                    {
                        str((record.params or {}).get("file"))
                        for record in verification.checks
                        if record.reason in FILE_ABSENT_REASONS
                        and (record.params or {}).get("file")
                    }
                )
                logger.warning(
                    "correction_terminated_unverifiable task=%s task_type=%s reason=%s — %s; "
                    "further rounds cannot produce a verdict (#1221, #1273)",
                    envelope.task_id,
                    envelope.task_type,
                    verification.reason,
                    (
                        "every check that could decide names a file the repair did not "
                        f"write ({', '.join(absent_files)})"
                        if absent_files
                        else "no check owning the repaired files can execute in this "
                        "environment and the task carries no behavioral evidence to "
                        "decide instead"
                    ),
                )
                return "break_correction"
            return "continue"
        return None

    async def _retest_patched_suite(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        subject: _PatchSubject,
        *,
        run_id: str,
        cycle: Cycle | None,
        correction_attempts: int,
        round_seq: int,
        prior_outputs: dict[str, Any] | None,
        all_artifact_refs: list[str] | None,
        stored_artifacts: list[tuple[str, ArtifactRef]] | None,
        completed_task_ids: list[str] | None,
        plan_delta_refs: list[str] | None,
        profile: Any,
        flow_run_id: str | None,
        enriched_envelope: TaskEnvelope | None,
        budget_guard: Callable[[], None] | None,
        repair_rejection_carry: dict[str, list[str]] | None,
        verified_criteria: frozenset[tuple[str, str]] = frozenset(),
    ) -> _RetestOutcome | None:
        """Block 5 — the retest, keyed on what the patch contains.

        Returns the corrected outputs with the retest's fresh evidence folded in, or
        ``None`` when the caller must fall back to re-dispatch (no retest context, or a
        retest that did not pass). ``_RetestOutcome.evidence`` is ``None`` when no retest
        ran — distinct from a retest that produced no artifacts.
        """
        resolved_config = subject.resolved_config
        patched_artifacts = subject.patched_artifacts
        corrected_outputs = dict(result.outputs or {})
        if runs_an_operation(envelope.task_type):
            return await self._rerun_operation(
                envelope,
                result,
                subject,
                run_id=run_id,
                cycle=cycle,
                correction_attempts=correction_attempts,
                round_seq=round_seq,
                prior_outputs=prior_outputs,
                all_artifact_refs=all_artifact_refs,
                stored_artifacts=stored_artifacts,
                completed_task_ids=completed_task_ids,
                plan_delta_refs=plan_delta_refs,
                profile=profile,
                flow_run_id=flow_run_id,
                enriched_envelope=enriched_envelope,
                budget_guard=budget_guard,
                repair_rejection_carry=repair_rejection_carry,
            )

        # #456: behavioral-evidence-backed task — re-execute the repaired
        # suite before accepting; fresh test_result supersedes the stale one.
        #
        # #1269: keyed on what the PATCH CONTAINS, not on the failed result already
        # carrying a `test_result`. A qa.test that failed at EMISSION never had one — it
        # emitted a preamble and no fenced block — so the repair that finally produced the
        # suite was accepted on typed rows alone, no retest ran, and `tests_pass` and
        # `frontend_build` ended `subject_missing`: the run blocked with the delivered app
        # booting fine (React roll 2, cyc_9c085ec2e9e5). The evidence families synthesised
        # from `test_result` can only ever be produced by running the suite, so the
        # question is whether there IS a suite to run — which the patch answers.
        #
        # Owner's ruling (2026-09-03): key on the patch rather than on a per-task-type
        # evidence-contract table. The artifacts already carry the fact, and a table would
        # be a second home for it. "Will the runner discover this?" is the stack's own
        # question, asked through the stack's own declared conventions (#846).
        retest_rows: list[dict[str, Any]] = []
        # None means "no retest ran" — distinct from a retest that produced no
        # artifacts, which supersede_evidence_artifacts treats the same way (drop).
        retest_evidence: list[dict[str, Any]] | None = None
        repaired_suites = _repaired_suite_files(patched_artifacts, resolved_config, subject.runners)
        if isinstance(corrected_outputs.get("test_result"), dict) or repaired_suites:
            if cycle is None:
                logger.warning(
                    "patch_verification task=%s carries test_result but no retest "
                    "context — falling back to re-dispatch",
                    envelope.task_id,
                )
                return None
            # The retest needs the dispatch-time workspace: artifact_contents
            # is added by _enrich_envelope and never exists on the base
            # envelope (3.11: the retest instant-failed input validation
            # because it was built from the un-enriched envelope).
            retest_result = await self._reexecute_repaired_suite(
                run_id,
                cycle,
                enriched_envelope if enriched_envelope is not None else envelope,
                patched_artifacts,
                correction_attempts,
                round_seq=round_seq,
                prior_outputs=prior_outputs if prior_outputs is not None else {},
                all_artifact_refs=all_artifact_refs if all_artifact_refs is not None else [],
                stored_artifacts=stored_artifacts if stored_artifacts is not None else [],
                completed_task_ids=completed_task_ids if completed_task_ids is not None else [],
                plan_delta_refs=plan_delta_refs if plan_delta_refs is not None else [],
                profile=profile,
                flow_run_id=flow_run_id,
                budget_guard=budget_guard,
                # #2881: the failed task's own suite, which the product's runner judges.
                failed_suite=(result.outputs or {}).get("artifacts") or (),
            )
            retest_outputs = (retest_result.outputs or {}) if retest_result else {}
            fresh_test_result = retest_outputs.get("test_result")
            retest_passed = (
                retest_result is not None
                and retest_result.status == TaskResultStatus.SUCCEEDED
                and isinstance(fresh_test_result, dict)
                and fresh_test_result.get("tests_passed") is True
            )
            # #870: the retest's own verdict text — previously only a bare
            # status; roll 12's non-compiling repair died as "status=FAILED
            # passed=False" and nothing downstream ever learned it didn't build.
            retest_validation_rows = (retest_outputs.get("validation_result") or {}).get(
                "checks"
            ) or []
            # #2341: judged as every other reader judges a row, so a contract probe's row, which
            # carries a status and no ``passed``, is named too.
            failing_rows = "; ".join(
                f"{row.get('check', '?')}: {row.get('reason') or 'failed'}"
                for row in retest_validation_rows
                if isinstance(row, dict) and row_is_blocking_failure(row)
            )
            retest_reason = str(
                (retest_outputs.get("validation_result") or {}).get("summary")
                or (fresh_test_result or {}).get("summary")
                or (retest_result.error if retest_result else "")
                or ""
            )
            if failing_rows:
                retest_reason = (
                    f"{retest_reason} [{failing_rows}]" if retest_reason else failing_rows
                )
            logger.info(
                "patch_retest task=%s status=%s passed=%s reason=%s",
                envelope.task_id,
                retest_result.status if retest_result else "not_dispatched",
                retest_passed,
                retest_reason or "-",
            )
            if not retest_passed:
                # #1522: a retest that made progress and broke nothing (#2306's comparison) is
                # progress the next round must build on, not a repair to throw away.
                reduction = (
                    _retest_reduction_of(envelope, result, retest_result, verified_criteria)
                    if retest_result is not None
                    else None
                )
                if reduction is not None:
                    _record_repair_rejection(
                        repair_rejection_carry,
                        envelope.task_id,
                        f"correction attempt {correction_attempts}: repaired suite retest "
                        f"{_progress_made(reduction)} — the repair is kept, and the next round "
                        f"starts from its retest (#1522): {retest_reason or 'no verdict detail'}",
                    )
                    return _RetestOutcome(
                        corrected_outputs=corrected_outputs,
                        rows=[],
                        evidence=None,
                        reduction=reduction,
                        failed_retest=retest_result,
                    )
                _record_repair_rejection(
                    repair_rejection_carry,
                    envelope.task_id,
                    f"correction attempt {correction_attempts}: repaired suite retest "
                    f"FAILED — {retest_reason or 'no verdict detail'}",
                )
                return None
            corrected_outputs["test_result"] = fresh_test_result
            retest_validation = retest_outputs.get("validation_result")
            if isinstance(retest_validation, dict):
                retest_rows = [
                    row for row in retest_validation.get("checks", []) if isinstance(row, dict)
                ]
            # #1111: the passing retest is what the task stores. Without this the
            # failed run's test_report.md and typed-check evaluation were re-stored
            # under the task id seconds AFTER the retest banked its passing report —
            # and the next analysis read the failure (1.6.5 FastAPI+React roll 1).
            retest_evidence = retest_outputs.get("artifacts")
        return _RetestOutcome(
            corrected_outputs=corrected_outputs,
            rows=retest_rows,
            evidence=retest_evidence,
        )

    async def _rerun_operation(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        subject: _PatchSubject,
        *,
        run_id: str,
        cycle: Cycle | None,
        correction_attempts: int,
        round_seq: int,
        prior_outputs: dict[str, Any] | None,
        all_artifact_refs: list[str] | None,
        stored_artifacts: list[tuple[str, ArtifactRef]] | None,
        completed_task_ids: list[str] | None,
        plan_delta_refs: list[str] | None,
        profile: Any,
        flow_run_id: str | None,
        enriched_envelope: TaskEnvelope | None,
        budget_guard: Callable[[], None] | None,
        repair_rejection_carry: dict[str, list[str]] | None,
    ) -> _RetestOutcome | None:
        """Block 5 for a remote operation (SIP-0117 R4.4): the repair is accepted only when
        the operation, re-run on the repaired tree, executes every assertion and passes it.

        ``None`` refuses the repair, and the reason is recorded for the next round. A re-run
        that passes some assertions and leaves others failed or unexecuted is not a pass: a
        repair is the claim that the scenario now holds, and the scenario is all of its
        assertions. A re-run that executed nothing proves nothing about the repair either
        way, and is refused as that, never read as the repair failing.
        """
        if cycle is None:
            logger.warning(
                "patch_verification task=%s is a remote operation with no retest context — "
                "falling back to re-dispatch",
                envelope.task_id,
            )
            return None
        if enriched_envelope is None:
            # #3519: what the operation runs on is laid in at dispatch, on the enriched envelope
            # only (the candidate tree, the staged scenario, the place the cycle pins). Re-run on
            # the base envelope, it would run without them, and a worker holding a place refuses
            # a request that pins none (#3511). Refused by name, never re-run on less.
            why = (
                "the operation can't be re-run: the dispatched envelope it ran with wasn't handed "
                "to the repair's acceptance"
            )
            logger.error("patch_operation_rerun task=%s refused: %s", envelope.task_id, why)
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {correction_attempts}: {why}",
            )
            return None
        rerun = await self._reexecute_operation(
            run_id,
            cycle,
            enriched_envelope,
            subject.patched_artifacts,
            correction_attempts,
            round_seq=round_seq,
            prior_outputs=prior_outputs if prior_outputs is not None else {},
            all_artifact_refs=all_artifact_refs if all_artifact_refs is not None else [],
            stored_artifacts=stored_artifacts if stored_artifacts is not None else [],
            completed_task_ids=completed_task_ids if completed_task_ids is not None else [],
            plan_delta_refs=plan_delta_refs if plan_delta_refs is not None else [],
            profile=profile,
            flow_run_id=flow_run_id,
            budget_guard=budget_guard,
        )
        outputs = (rerun.outputs or {}) if rerun is not None else {}
        validation = outputs.get("validation_result")
        rows = [
            row
            for row in (validation.get("checks") if isinstance(validation, dict) else None) or []
            if isinstance(row, dict)
        ]
        failing = [row for row in rows if row_is_blocking_failure(row)]
        unexecuted = [row for row in rows if row.get("status") == ResultStatus.SKIPPED]
        passed = (
            rerun is not None
            and rerun.status == TaskResultStatus.SUCCEEDED
            and bool(rows)
            and not failing
            and not unexecuted
        )
        logger.info(
            "patch_operation_rerun task=%s status=%s rows=%d failing=%d unexecuted=%d passed=%s",
            envelope.task_id,
            rerun.status if rerun is not None else "not_dispatched",
            len(rows),
            len(failing),
            len(unexecuted),
            passed,
        )
        if not passed and rerun is not None:
            # R5.32 (#3312): a setup-failure correction is judged by what it was sent to fix.
            # It established the setup and its error no longer raises, so it is kept, and what
            # the newly executed assertions show is the next round's failure.
            reduction = setup_correction_progress(result.outputs, rerun)
            if reduction is not None:
                _record_repair_rejection(
                    repair_rejection_carry,
                    envelope.task_id,
                    f"correction attempt {correction_attempts}: the setup-failure repair "
                    "established the setup, every assertion executed and the attributed error no "
                    "longer raises — the repair is kept, and the next round starts from its "
                    "re-run (SIP-0117 R5.32, #3312): "
                    + (
                        "; ".join(
                            f"{row.get('check', '?')}: {row.get('reason') or 'failed'}"
                            for row in failing
                        )
                        or rerun.error
                        or "no verdict detail"
                    ),
                )
                return _RetestOutcome(
                    corrected_outputs=dict(result.outputs or {}),
                    rows=[],
                    evidence=None,
                    reduction=reduction,
                    failed_retest=rerun,
                )
        if not passed:
            if rerun is None:
                why = "the operation could not be re-run on the repaired tree"
            elif failing:
                why = "the operation still fails on the repaired tree: " + "; ".join(
                    f"{row.get('check', '?')}: {row.get('reason') or 'failed'}" for row in failing
                )
            elif unexecuted:
                why = (
                    "the operation's re-run did not execute, so the repair is unverified: "
                    + "; ".join(
                        f"{row.get('check', '?')}: {row.get('reason') or 'not executed'}"
                        for row in unexecuted
                    )
                )
            else:
                why = f"the operation's re-run produced no assertion rows: {rerun.error or '-'}"
            _record_repair_rejection(
                repair_rejection_carry,
                envelope.task_id,
                f"correction attempt {correction_attempts}: {OPERATION_REPAIR_REFUSED_MARKER}: {why}",
            )
            return None
        corrected_outputs = dict(result.outputs or {})
        if outputs.get("summary"):
            corrected_outputs["summary"] = outputs["summary"]
        return _RetestOutcome(
            corrected_outputs=corrected_outputs,
            rows=rows,
            evidence=outputs.get("artifacts") or [],
        )

    async def _suite_passes_on_head(
        self,
        envelope: TaskEnvelope,
        repair_artifacts: Sequence[Mapping[str, Any]],
        *,
        run_id: str,
        cycle: Cycle | None,
        correction_attempts: int,
        stored_artifacts: list[tuple[str, ArtifactRef]] | None,
        enriched_envelope: TaskEnvelope | None,
        repair_rejection_carry: dict[str, list[str]] | None,
    ) -> bool:
        """SIP-0109 §24dh (#2933): whether a repair rewrote a criterion's test into one that passes
        on the head, which refuses it.

        The retest passing is the repair's own claim, on the tree holding this run's work. The head
        is the same product without that work, and it hasn't moved since the suite failed, so a
        pass there came from the test changing. BT-2's did: its fixture lost a field, the
        controller answered with no units, and every assertion sat in a loop over nothing. The
        round is spent and the next one is told, as #2664's is. A repair that left the criterion
        files alone reads ``None`` here, and the task's head check judges the test qa wrote."""
        if cycle is None:
            return False
        check = await self._read_repaired_suite_on_head(
            envelope,
            enriched_envelope if enriched_envelope is not None else envelope,
            cycle,
            run_id,
            stored_artifacts if stored_artifacts is not None else [],
            {
                str(artifact.get("name")): str(artifact.get("content") or "")
                for artifact in repair_artifacts
            },
        )
        if check is None or not check.already_met:
            return False
        _record_repair_rejection(
            repair_rejection_carry,
            envelope.task_id,
            f"correction attempt {correction_attempts}: {REPAIR_SUITE_PASSES_ON_HEAD_MARKER} ("
            + check.passing_files()
            + f") — {check.head_commit[:12]} is the product before this run's work, so these "
            "tests can't tell the work from its absence, and nothing was applied. Keep the "
            "suite's own fixtures and setup, and make a test fail on the head for the reason "
            "the criterion states",
        )
        return True

    def _settle_patch_evidence(
        self,
        envelope: TaskEnvelope,
        subject: _PatchSubject,
        verdict: _PatchVerdict,
        retest: _RetestOutcome,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Block 6 — the failed attempt's evidence never survives beside the accepted
        patch's, and every framework row the task type owes by contract is re-derived
        from the patched set.

        Returns ``(artifacts, spine_rows)``. Pure with respect to the caller's corrected
        outputs: the artifacts assignment the old block made in the middle is the
        caller's, made after this returns — nothing between it and the spine derivation
        read it.
        """
        verification = verdict.verification
        patched_artifacts = subject.patched_artifacts
        corrected_outputs = retest.corrected_outputs
        retest_rows = retest.rows
        retest_evidence = retest.evidence
        # #1111, generalized by #1318: the failed attempt's own evidence must never be
        # re-stored under the repaired task, whether or not a behavioral retest ran. Gated
        # inside the retest branch it only covered tasks with a suite; a builder task has
        # none, so 1.7.2 roll 1 re-stored the pre-patch typed-check evaluation eleven
        # milliseconds before the patch's own file landed — same evaluated_at, same
        # workspace revision, and the triage read the failure. A retest's fresh evidence
        # replaces; with no retest the stale file is dropped, because the corrected result
        # already carries the patch verification's rows.
        supersession = supersede_evidence_artifacts(patched_artifacts, retest_evidence)
        patched_artifacts = supersession.artifacts
        if supersession.replaced or supersession.dropped:
            logger.info(
                "patch task=%s failed-attempt evidence superseded: replaced=%s dropped=%s "
                "(retest=%s) (#1111/#1318)",
                envelope.task_id,
                ",".join(supersession.replaced) or "-",
                ",".join(supersession.dropped) or "-",
                "yes" if retest_evidence is not None else "no",
            )

        # #1318: the ledger supersedes on ``(check_id, subject, criterion_id)``, so a
        # framework-spine row the patch verification never reproduces keeps the FAILED
        # attempt's value as the run's final state. Nothing but the builder handler writes
        # ``required_files``, so on 1.7.2 roll 1 the patch supplied ``qa_handoff.md``,
        # ``patch_verification`` passed, and the run was still rejected on the pre-patch row.
        # Re-derive it from the PATCHED set through the handler's own rule — for the task
        # types whose emission carries the row by contract (``emits_required_files``: the
        # builder's), or when the failed attempt actually emitted it. Never invent evidence
        # for a task type that never carries the check. #1364: a CONTENTLESS builder attempt
        # carries no rows at all, so "only when it carried one" left the required check with
        # no executed row anywhere — the accepted patch supplied the files, the app booted,
        # and the roll-up read ``subject_missing`` → ``blocked_unverified`` (1.7.3 roll 1).
        # #1374: every framework row this task type owes BY CONTRACT is present in the
        # corrected result, or the patch is not accepted. Two void counted rolls on two
        # lines were one mechanism patched twice: this seam composed the corrected result
        # from the failed attempt's rows plus whatever the verifier produced, so a
        # framework row survived only if some earlier stage happened to write one. #1318
        # re-derived `required_files` when the attempt HAD carried it (1.7.2 roll 1: a
        # booting app rejected on the pre-patch row); #1364 found the next shape, a
        # contentless attempt carrying no rows at all (1.7.3 roll 1: a booting app read
        # `blocked_unverified`). The contract says what a task owes; its attempt's history
        # does not.
        # #1374/#1318/#1364: every framework row this task type owes BY CONTRACT is
        # present in the corrected result, or the patch is not accepted. The composition
        # lives beside ``framework_rows_owed`` in ``check_registry`` — that module already
        # owned the owed/producer half of the same concept, and the other candidate,
        # ``patch_verification``, is 863 lines and on the plan's growth watch list.
        # This seam keeps the logging, because the log lines name the task and the seam.
        produced = {
            str(row.get("check"))
            for row in (verification.check_rows() + retest_rows)
            if isinstance(row, Mapping) and row.get("check")
        }
        # `tests_pass` is the one owed row that is never a check ROW on a passing result:
        # `verification_normalize` skips the failure-only row and synthesizes the check
        # from `test_result`, which is richer and present on a green run. Presence here
        # means "the evidence the roll-up reads exists", not "a dict with this key" — a
        # readout keyed on the key alone would refuse every retested qa patch.
        if corrected_outputs.get("test_result"):
            produced.add(CHECK_TESTS_PASS)
        spine_rows: list[dict[str, Any]] = []
        for owed in compose_owed_framework_rows(
            envelope.task_type,
            produced=produced,
            expected_artifacts=(envelope.inputs or {}).get("expected_artifacts") or [],
            patched_names=[a.get("name") for a in patched_artifacts if isinstance(a, dict)],
        ):
            if owed.disposition == OWED_PRODUCED:
                logger.info(
                    "patch task=%s owes %s and %s produced it (#1374)",
                    envelope.task_id,
                    owed.check_id,
                    owed.producer,
                )
            elif owed.disposition == OWED_UNDECLARED:
                # Nothing declared: there is no set to check the patched tree against,
                # and inventing a passing row would credit a deliverable nobody named.
                logger.warning(
                    "patch task=%s owes %s but declares no expected_artifacts — the "
                    "row cannot be derived and the pre-patch state decides (#1318)",
                    envelope.task_id,
                    owed.check_id,
                )
            elif owed.disposition == OWED_DERIVED and owed.row is not None:
                spine_rows.append(owed.row)
                logger.info(
                    "patch task=%s re-derived %s on the patched set: passed=%s required=%s "
                    "missing=%s (#1318, #1364, #1374)",
                    envelope.task_id,
                    owed.check_id,
                    owed.row["passed"],
                    ",".join(owed.row["required"]) or "-",
                    ",".join(owed.row["missing"]) or "-",
                )
            else:
                # Owed, not produced by its stage, and not derivable at this seam. That is
                # the state SIP-0096 reads as `subject_missing`, and it is what put #1364's
                # booting app at `blocked_unverified`.
                #
                # **Reported, not refused.** Every measured instance of this defect is a
                # `required_files` row, which is derived unconditionally above; refusing on
                # the unmeasured half would change what a verdict MEANS in the middle of a
                # measurement window, on a class no roll has yet exhibited. The gap is
                # named on the line so a record can count it, and promoting it to a
                # refusal is a separate, deliberate call with evidence behind it.
                logger.warning(
                    "patch task=%s owes %s and has none: %s produced no row and it cannot "
                    "be derived here — the roll-up will read subject_missing (#1374, "
                    "reporting-only)",
                    envelope.task_id,
                    owed.check_id,
                    owed.producer,
                )
        return patched_artifacts, spine_rows

    def _accept_patch(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
        patched_result_holder: dict[str, Any],
        subject: _PatchSubject,
        verdict: _PatchVerdict,
        retest: _RetestOutcome,
        patched_artifacts: list[dict[str, Any]],
        spine_rows: list[dict[str, Any]],
    ) -> str:
        """Block 7 — prove the set about to be stored is the candidate that was verified, then
        render the corrected result and accept it.

        SIP-0107 §20: ``verified_revision_id == persisted_revision_id``, or nothing is accepted.
        The verifier took the candidate's identity; this recomputes it over the base and the
        artifacts the corrected result will carry, after every step between them (the retest,
        evidence supersession, the owed-row derivation) has run. A mismatch is a framework
        integrity failure whatever the checks said — a verdict about one tree cannot accept
        another — so it fails the run loudly rather than re-dispatching, which would bury a
        framework defect under an ordinary correction round (the #1350 precedent).
        """
        verification = verdict.verification
        verified_revision_id = verification.candidate_revision_id
        persisted_revision_id = _prove_candidate_identity(
            envelope, subject, verification, patched_artifacts
        )
        corrected_outputs = retest.corrected_outputs
        retest_rows = retest.rows
        corrected_outputs["artifacts"] = patched_artifacts
        # The failed attempt may have been a re-take, whose outputs name the set it evaluated. The
        # patch replaced that set, so its identity is the candidate's below, not the re-take's.
        corrected_outputs.pop(RETAKE_EVALUATED_REVISION_KEY, None)
        prior_validation = corrected_outputs.get("validation_result")
        corrected_outputs["validation_result"] = {
            **(prior_validation if isinstance(prior_validation, dict) else {}),
            "passed": True,
            "patch_verified": True,
            # #734 Slice A: the repair-acceptance verdict names the workspace
            # tree it verified against (verify_patched_artifacts computes it
            # from the exact mapping it materialized).
            "workspace_revision_id": verification.workspace_revision_id,
            # SIP-0107 §20, §39.4: the candidate that was verified and the set that is stored,
            # both in the evidence — equal, or this line is never reached.
            "candidate_revision_id": verified_revision_id,
            "persisted_revision_id": persisted_revision_id,
            "checks": verification.check_rows() + retest_rows + spine_rows,
        }
        corrected_outputs.pop("outcome_class", None)
        patched_result_holder["patched_result"] = dataclasses.replace(
            result,
            status=TaskResultStatus.SUCCEEDED,
            outputs=corrected_outputs,
            error=None,
            outcome_class=None,
        )
        return "accept_patch"

    def _keep_progress(
        self,
        envelope: TaskEnvelope,
        subject: _PatchSubject,
        verdict: _PatchVerdict,
        reduction: RetestReduction,
        failed_retest: TaskResult,
        patched_result_holder: dict[str, Any],
        *,
        correction_attempts: int,
        deletions: Sequence[str] = (),
    ) -> str:
        """#1522: keep a repair whose retest made progress on its round and broke nothing (#2306).

        ``deletions`` are the failed task's own removals (#2612): part of the candidate kept, and
        stored with it, since the next round starts from the retest's result, which carries none.

        The kept set is the candidate that was verified, proven as an accepted patch is
        (SIP-0107 §20), less the failed attempt's evidence: the re-dispatch writes its own, and a
        stale report stored under the task would be read as the task's state (#1111, #1318).
        Nothing here renders a passing result. The task still fails. pf-31 Fix E stands: a
        candidate that added a failure, failed its typed verification or could not be compared
        never reaches this method.

        **The next round starts from the retest, not from a re-dispatch.** The retest already ran
        the task's suite on the kept tree, so its failure is the one the next round must repair,
        and its artifacts (the suite it ran) are the next repair's base. A re-dispatch would
        re-author the suite instead: a kept suite repair would be overwritten by the next
        emission, and a kept app repair re-measured by a suite written against it from scratch.
        1.7.5 React roll 3 is that churn, qa re-authoring against an app that never changed. It is
        also the issue's option 1 as written: the round's signature taken from the retest.
        """
        artifacts = supersede_evidence_artifacts(subject.patched_artifacts, None).artifacts
        persisted_revision_id = _prove_candidate_identity(
            envelope, subject, verdict.verification, artifacts
        )
        logger.info(
            "progress_kept task=%s round=%d failing_before=%d failing_after=%d cleared=%s "
            "unmasked=%d improved=%s persisted_revision_id=%s (#1522, #2306)",
            envelope.task_id,
            correction_attempts,
            len(reduction.before),
            len(reduction.after),
            "; ".join(render_signature(reduction.cleared)),
            len(reduction.unmasked),
            ",".join(reduction.improved) or "-",
            persisted_revision_id,
        )
        patched_result_holder[KEPT_ARTIFACTS_KEY] = artifacts
        # What the storing step's §5.5 guard reads: an accepted set carries its identity.
        patched_result_holder[KEPT_OUTPUTS_KEY] = {
            "artifacts": artifacts,
            "validation_result": {"persisted_revision_id": persisted_revision_id},
            DELETIONS_KEY: list(deletions),
        }
        # The retest ran as its own task id; the next round is about the failed task. Its
        # artifacts are the next round's base, and its copies of the kept files keep their
        # producers: a copy of the developer's file is not a qa write (#2379).
        next_outputs = dict(failed_retest.outputs or {})
        if isinstance(next_outputs.get("artifacts"), list):
            next_outputs["artifacts"] = carry_named_producers(next_outputs["artifacts"], artifacts)
        patched_result_holder[KEPT_NEXT_FAILURE_KEY] = dataclasses.replace(
            failed_retest, task_id=envelope.task_id, outputs=next_outputs
        )
        return KEEP_PROGRESS
