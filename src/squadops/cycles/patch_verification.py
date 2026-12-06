"""Behavioral verification of correction-loop patches (#389).

After a ``patch`` correction, the executor used to re-dispatch the failed
task to "re-run the check" (#374). For generative tasks that re-dispatch
does not re-run the *check* — it re-runs the *generator*, which re-rolls
the artifacts from scratch and discards the repair. Field evidence
(cyc_6841d75f167c, #389): every repair passed validation, every re-roll
reintroduced the defect, and the correction budget starved on one task.

This module keeps #374's principle — the verdict is the re-executed check,
never an LLM judgment — but re-runs the failed task's typed acceptance
criteria directly against the repaired artifacts. Pure evaluation
(criteria + artifacts → verdict); no dispatch, no I/O beyond a temp
workspace for the check evaluators.

The executor treats the three verdicts as:
    PASSED       — accept the patched artifacts as the task's outputs.
    FAILED       — repair didn't satisfy the contract; re-enter correction.
    UNVERIFIABLE — checks can't run here (no typed criteria, evaluator
                   error, malformed criterion); fall back to the pre-#389
                   re-dispatch path. Conservative: worst case is the old
                   behavior, never a false accept.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from squadops.cycles.acceptance_check_spec import CHECK_SPECS
from squadops.cycles.acceptance_evaluation import (
    evaluate_criterion,
    split_acceptance_criteria,
)
from squadops.cycles.bound_scaffold_record import BoundScaffoldRecord
from squadops.cycles.check_registry import CHECK_REQUIRED_FILES, required_files_row
from squadops.cycles.emission_integrity import (
    unresolved_import_summary,
    unresolved_imports,
)
from squadops.cycles.implementation_plan import TypedCheck
from squadops.cycles.models import NEVER_IN_A_TREE_ARTIFACT_TYPES
from squadops.cycles.verification_integrity import ResultStatus
from squadops.cycles.write_authorization import WriteAuthorization
from squadops.remote_execution.models import OPERATION_ARTIFACT_TYPES

logger = logging.getLogger(__name__)

# Verdict vocabulary (module constants, not an enum — matches the
# correction_path string convention of the surrounding loop).
PATCH_PASSED = "passed"
PATCH_FAILED = "failed"
PATCH_UNVERIFIABLE = "unverifiable"

# Unverifiable *reasons* that mean "no structural evidence is possible for this
# task" — as opposed to "an evaluator broke". The distinction is load-bearing at
# patch acceptance: a frontend test task's checks all skip by design (Python-AST
# checks, non-Python file), so structural verification can never speak, and the
# behavioral retest (#456) is the only evidence there will ever be. Fail-closed
# on THESE reasons is not caution — it is a deterministic repair deadlock
# (pf-47: 4 repairs rejected unheard; pf-49: same signature).
REASON_NO_EXECUTED_BLOCKING_CHECKS = "no_executed_blocking_checks"
REASON_NO_TYPED_CRITERIA = "no_typed_criteria"
#: #1259: a criterion's file is neither in the patch nor in the tree it was verified on. A
#: dev repair of a qa failure is judged against the qa task's suite-bound checks
#: (#1240/#1246); the failed suite is not in the accepted workspace and the dev never emits
#: it, so both environments returned ``failed(file_not_found)`` and the verifier read that as
#: an executed failure — the Next.js shakeout on dfe466ab (cyc_9c379355b5e8, round 0) refused
#: a correct route fix on it. Such a row says nothing about the patch: it is recorded as
#: skipped with this reason, in both environments, and the retest decides as it did before
#: those checks existed.
REASON_FILE_NOT_IN_PATCH = "file_not_in_patch"
#: #3430: a check that holds a repair to its own files (``CheckSpec.repair_gate``) failed where
#: the repair ran it. The verdict's rows say what it found.
REASON_REPAIRED_FILE_CHECK = "repaired_file_check"

#: Every reason that means "the file this criterion names is not there" (#1273). Two
#: producers say it differently — the verifier skips a row whose file the patch does not
#: carry, and an evaluator running where the file is genuinely absent fails with
#: ``file_not_found`` — and a reader deciding what to do about an unverifiable verdict
#: needs the class, not the spelling. The distinction that matters downstream is
#: absent FILE versus absent TOOLCHAIN, which have opposite remedies.
FILE_ABSENT_REASONS = frozenset({REASON_FILE_NOT_IN_PATCH, "file_not_found"})
STRUCTURALLY_UNEVALUABLE_REASONS = frozenset(
    {REASON_NO_EXECUTED_BLOCKING_CHECKS, REASON_NO_TYPED_CRITERIA}
)


#: Where a verification row was executed. The verifier runs in runtime-api; a row the
#: repair evaluated in its own container arrives with ``agent:<role>`` (#1229).
EXECUTED_IN_RUNTIME_API = "runtime-api"


@dataclass(frozen=True)
class PatchCheckRecord:
    """One typed criterion's outcome against the patched workspace."""

    check: str
    severity: str
    status: str  # CheckOutcome status: passed | failed | error | skipped
    description: str = ""
    reason: str | None = None
    actual: Any = None
    #: The criterion's params — the identity a row from another environment is matched on.
    params: dict[str, Any] | None = None
    #: Which environment executed this row (#1229).
    executed_in: str = EXECUTED_IN_RUNTIME_API
    #: The contract criterion this row evidences (SIP-0098 98.3), carried so the ledger can
    #: supersede the failed attempt. #1021 made the criterion part of the supersession
    #: identity ``(check_id, subject, criterion_id)``; this row shape never carried it, so a
    #: patch-verified PASS landed under ``criterion_id=None`` and superseded nothing — the
    #: failed attempt's row stayed the final state and rejected the run (#1318).
    criterion_id: str | None = None

    def to_check_row(self) -> dict[str, Any]:
        """Render in the handler-emitted ``checks`` row shape.

        The ``acceptance:`` prefix and ``status`` key are what
        ``normalize_task_checks`` (§6.1) keys on, so a patch-verified task
        records the same executed evidence a first-try pass would.
        """
        return {
            "check": f"acceptance:{self.check}",
            "severity": self.severity,
            "description": self.description,
            "status": self.status,
            "reason": self.reason,
            "params": self.params,
            "executed_in": self.executed_in,
            "actual": self.actual,
            "criterion_id": self.criterion_id,
            "passed": not (self.severity == "error" and self.status in {"failed", "error"}),
            "patch_verified": True,
        }


def skip_reasons(checks: Sequence[PatchCheckRecord]) -> str:
    """``reason:count`` for every row that did not execute, most frequent first.

    **Why (#1276).** A verification that ends ``unverifiable /
    no_executed_blocking_checks`` says only that nothing executed. Two different
    facts produce it — the toolchain is absent from this environment, or the file
    the criterion names is not in the tree — and they have opposite fixes. The
    1.7.1 R7 readout counted every such verdict as "toolchain absent" and the
    Next.js roll 1 case (a prose-only repair, so the file was missing) was
    indistinguishable in the record. The reasons are on the rows already; only the
    line that a reader greps was missing them.

    A row that ran and failed is not a skip: ``error`` is an outcome of execution.
    """
    counts: dict[str, int] = {}
    for record in checks:
        if record.status != ResultStatus.SKIPPED:
            continue
        reason = record.reason or "unstated"
        counts[reason] = counts.get(reason, 0) + 1
    return ",".join(
        f"{reason}:{count}"
        for reason, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    )


@dataclass(frozen=True)
class PatchVerification:
    """Aggregate verdict over all typed criteria.

    ``workspace_revision_id`` (#734 Slice A): the content-addressed id of the accepted
    workspace tree the patch lands on — the BASE. None only on the early returns that never
    materialized a workspace.

    ``candidate_revision_id`` (SIP-0107 §20): the id of the candidate itself — that base with
    the patch's work product applied (:func:`candidate_files`), the tree the criteria
    evaluated. The base alone named the wrong tree (SIP-0107 §3.6). The accepted-patch path
    recomputes it over the set it is about to store and refuses a mismatch, so a verdict is
    evidence about the state that is persisted and no other.
    """

    status: str  # PATCH_PASSED | PATCH_FAILED | PATCH_UNVERIFIABLE
    checks: tuple[PatchCheckRecord, ...] = ()
    reason: str | None = None
    workspace_revision_id: str | None = None
    candidate_revision_id: str | None = None
    #: #1229: blocking criteria whose verdict came from the repair's own execution,
    #: because this environment could not execute them. Zero when everything that
    #: decided ran here.
    decided_by_agent: int = 0

    def check_rows(self) -> list[dict[str, Any]]:
        """The rows the ledger banks for the patched task, in the order it needs (#2381).

        Every row here is banked under the failed task's subject, and the ledger keeps the
        **last** row per ``(check, subject, criterion)``, whatever its status. This
        environment's rows are evaluated after the repair's are collected, so a criterion the
        runtime API could not execute (no npm for ``frontend_compiles``) and the repair
        executed in its own container ended on the skip: 17 of 20 on the 2.3 cut shakeout's
        second increment, with three passes recorded as not verified. So a row that did not
        execute, for a criterion another row executed, is banked first, and the criterion's
        final state is the execution. The verdict never depended on this order
        (``_task_verdict`` reads both environments); the record did.
        """
        executed = {_criterion_key(r.check, r.params) for r in self.checks if r.status in _EXECUTED}

        def overtaken(r: PatchCheckRecord) -> bool:
            return r.status not in _EXECUTED and _criterion_key(r.check, r.params) in executed

        first = [r for r in self.checks if overtaken(r)]
        rest = [r for r in self.checks if not overtaken(r)]
        return [r.to_check_row() for r in (*first, *rest)]


def rebase_artifact_paths(
    artifacts: list[dict[str, Any]], expected_paths: list[str] | tuple[str, ...]
) -> list[dict[str, Any]]:
    """Deterministically re-home a repair artifact onto its expected path (#507).

    Repair handlers re-derive the layout from prose and can emit the right file
    under the wrong directory (roll cyc_22b14aeda70f: every repair landed
    ``app/routes.py`` while the scaffold, contract, and typed checks target
    ``backend/routes.py``) — the overlay then appends a net-new file instead of
    superseding, typed patch verification runs against the un-patched original,
    and a content-correct, QA-validated repair is discarded by re-dispatch. The
    target path is not the model's to choose: when an emitted ``name`` is not an
    expected path and exactly one expected path shares its basename, the entry
    is rewritten to that path. Ambiguous or unmatched names pass through
    unchanged (conservative — never a false re-home).
    """
    expected = [p for p in expected_paths if isinstance(p, str) and p]
    by_base: dict[str, list[str]] = {}
    for p in expected:
        by_base.setdefault(Path(p).name, []).append(p)
    out: list[dict[str, Any]] = []
    for art in artifacts:
        name = art.get("name")
        if isinstance(name, str) and name and name not in expected:
            candidates = by_base.get(Path(name).name, [])
            if len(candidates) == 1 and candidates[0] != name:
                logger.info("patch_rebase: repair artifact %r re-homed to %r", name, candidates[0])
                art = {**art, "name": candidates[0]}
        out.append(art)
    return out


def overlay_artifacts(
    base: list[dict[str, Any]] | None, patches: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Merge artifact dicts by ``name``; a patch supersedes the base entry.

    Order: base order preserved, net-new patch files appended in patch order.
    Entries without a usable ``name`` are dropped (they can't land in a
    workspace anyway).
    """
    merged: dict[str, dict[str, Any]] = {}
    for art in list(base or []) + list(patches or []):
        name = art.get("name")
        if isinstance(name, str) and name:
            merged[name] = art
    return list(merged.values())


#: Artifact types that are EVIDENCE about a task's own run — a report of what the
#: suite did, a typed-check evaluation — rather than work product. They describe one
#: execution and are wrong the moment a later execution of the same task supersedes it.
#:
#: A remote operation's assertion records and provider evidence are the same kind
#: (SIP-0117 R4.4): superseded by the operation's re-run, and never the product's files.
EVIDENCE_ARTIFACT_TYPES: frozenset[str] = (
    frozenset({"test_report", "typed_check_evaluation"}) | OPERATION_ARTIFACT_TYPES
)


@dataclass(frozen=True)
class EvidenceSupersession:
    """What :func:`supersede_evidence_artifacts` did, for the log line."""

    artifacts: list[dict[str, Any]]
    replaced: tuple[str, ...] = ()
    dropped: tuple[str, ...] = ()


def supersede_evidence_artifacts(
    patched: list[dict[str, Any]] | None, retest_artifacts: list[dict[str, Any]] | None
) -> EvidenceSupersession:
    """After a PASSING retest, the failed task's own evidence must not be re-stored (#1111).

    An accepted patch re-stores ``patched`` under the repaired task's id. That list is the
    failed result's artifacts overlaid with the repair — so it still carries the failed run's
    ``test_report.md`` and ``typed_check_evaluation_*.json``, written seconds after the retest
    stored its passing report under its own id. Last-writer-wins: the first artifact a triage
    opens for the task says the tests failed on a run whose verdict is ``accepted``, and on
    1.6.5 FastAPI+React roll 1 the next round's analyzer read exactly that and re-diagnosed a
    defect the repair had already fixed.

    Evidence artifacts (:data:`EVIDENCE_ARTIFACT_TYPES`) in ``patched`` are replaced by the
    retest's same-named artifact when it produced one, and dropped otherwise — the corrected
    result carries the retest's fresh ``test_result`` and validation rows, so a stale
    evaluation file adds nothing but the wrong answer. Work product is untouched, and the
    retest's own suite files are never added here: they are stored under the retest's id.
    """
    fresh: dict[str, dict[str, Any]] = {}
    for art in retest_artifacts or []:
        name = art.get("name")
        if isinstance(name, str) and name and art.get("type") in EVIDENCE_ARTIFACT_TYPES:
            fresh[name] = art
    kept: list[dict[str, Any]] = []
    replaced: list[str] = []
    dropped: list[str] = []
    for art in patched or []:
        if art.get("type") not in EVIDENCE_ARTIFACT_TYPES:
            kept.append(art)
            continue
        name = art.get("name")
        if isinstance(name, str) and name in fresh:
            kept.append(fresh[name])
            replaced.append(name)
        else:
            dropped.append(str(name))
    return EvidenceSupersession(kept, tuple(replaced), tuple(dropped))


def _materializable(name: Any) -> bool:
    """Whether :func:`materialize` would write ``name`` — a non-empty relative path that stays
    inside the workspace. Read lexically, so a candidate's identity is computable wherever its
    mapping is, without a workspace on disk."""
    if not isinstance(name, str) or not name or Path(name).is_absolute():
        return False
    normalized = os.path.normpath(name)
    return normalized != ".." and not normalized.startswith("../")


def candidate_files(
    workspace_files: Mapping[str, Any] | None, artifacts: Sequence[Mapping[str, Any]] | None
) -> dict[str, str]:
    """The candidate a patch produces, as the mapping its identity is taken over (SIP-0107 §20).

    The accepted workspace with the patch's work product applied, each artifact superseding
    the base file of its name — the tree :func:`verify_patched_artifacts` materializes.
    Evidence artifacts (:data:`EVIDENCE_ARTIFACT_TYPES`) are not repository state: they
    describe one execution, and the accepted-patch path supersedes them after verification by
    design (#1111, #1318), so an identity that counted them would change between the verdict
    and storage on every retested patch. An artifact stored for the run and never a file of a
    tree (``NEVER_IN_A_TREE_ARTIFACT_TYPES``) isn't the candidate's either. Only paths
    :func:`materialize` would write are counted. Bytes content maps through latin-1, which is
    one-to-one.
    """
    files: dict[str, str] = {}
    for name, content in (workspace_files or {}).items():
        if _materializable(name):
            files[name] = content.decode("latin-1") if isinstance(content, bytes) else str(content)
    for art in artifacts or []:
        name = _artifact_name(art)
        if not _materializable(name) or art.get("type") in EVIDENCE_ARTIFACT_TYPES:
            continue
        if art.get("type") in NEVER_IN_A_TREE_ARTIFACT_TYPES:
            continue
        content = art.get("content", "")
        files[name] = content.decode("latin-1") if isinstance(content, bytes) else str(content)
    return files


def candidate_revision_id(
    workspace_files: Mapping[str, Any] | None, artifacts: Sequence[Mapping[str, Any]] | None
) -> str:
    """The candidate's identity: ``compute_revision_id`` over :func:`candidate_files`."""
    # deferred (pair): cycles and sandbox would import each other at load
    from squadops.sandbox.models import compute_revision_id

    return compute_revision_id(candidate_files(workspace_files, artifacts))


def storage_altered_accepted_patch(
    outputs: Mapping[str, Any] | None,
    before: Sequence[Mapping[str, Any]],
    after: Sequence[Mapping[str, Any]],
) -> tuple[str, str] | None:
    """``(before_id, after_id)`` when storage-time enforcement changed an ACCEPTED patch's set,
    else ``None`` (SIP-0107 §5.5: persistence proves the verified identity was stored).

    The accepted-patch path compares the candidate's identity against the set it hands to
    storage, but storage enforces the producers' grants once more before writing. Main keeps
    the two sets equal by call order — the repair was enforced under the same grants before
    it was verified (#1323, #1332) — and this makes that property evidence-bearing: the stored
    work product's identity is taken on both sides of the enforcement, and the base, which is
    never re-stored, cannot change between them. Only a result the accepted-patch path
    rendered (it carries ``persisted_revision_id``) is judged.
    """
    validation = (outputs or {}).get("validation_result")
    if not isinstance(validation, Mapping) or not validation.get("persisted_revision_id"):
        return None
    before_id = candidate_revision_id(None, before)
    after_id = candidate_revision_id(None, after)
    return None if before_id == after_id else (before_id, after_id)


#: SIP-0107 §20 on the qa re-take path (#1727): the identity of the set a re-take evaluated (its
#: suite and its typed checks), recorded by the handler on its outputs and proven at storage.
RETAKE_EVALUATED_REVISION_KEY = "qa_retake_evaluated_revision_id"


def retake_identity_mismatch(
    outputs: Mapping[str, Any] | None, stored: Sequence[Mapping[str, Any]]
) -> tuple[str, str] | None:
    """``(evaluated_id, stored_id)`` when a qa re-take's stored set is not the set it evaluated,
    else ``None`` (SIP-0107 §20, #1727: ``verified_revision_id == persisted_revision_id`` on the
    re-take path, as on the patch path). Taken after storage enforces the producer's grants, so it
    catches both a set changed in transit and a file the agent evaluated that storage then drops
    (#1913's class). Only a result that recorded its evaluated identity is judged.

    A re-take a repair then patched is not the set the re-take evaluated, and isn't meant to be:
    the accepted patch is a new candidate, proven by its own identity (``persisted_revision_id``,
    which the §5.5 guard holds storage to). Judged against the re-take's, it failed a run whose
    repair had verified and passed (the 2.4 Next.js shakeout's round 4, ``run_4809753cdacd``)."""
    validation = (outputs or {}).get("validation_result")
    if isinstance(validation, Mapping) and validation.get("persisted_revision_id"):
        return None
    evaluated = (outputs or {}).get(RETAKE_EVALUATED_REVISION_KEY)
    if not evaluated:
        return None
    stored_id = candidate_revision_id(None, stored)
    return None if stored_id == evaluated else (str(evaluated), stored_id)


@dataclass(frozen=True)
class MaterializeResult:
    """Outcome of a unified ``materialize`` (SIP-0100 2.2)."""

    written: tuple[str, ...] = ()
    # (original path, reason code) when a bound authorization rejected the response.
    rejected: tuple[tuple[str, str], ...] = ()
    authorized: bool = True  # False only when a passed authorization forbade the response


def _artifact_name(art: dict) -> Any:
    """The workspace-relative path from either artifact shape — ``{name}``
    (materialize_artifacts) or ``{path}`` (test_runner). SIP-0100 0.1 found the two
    materializers used different shapes; 2.2 unifies them here."""
    return art.get("name") if art.get("name") is not None else art.get("path")


def materialize(
    artifacts: list[dict],
    workspace_root: Path | str,
    *,
    authorization: WriteAuthorization | None = None,
) -> MaterializeResult:
    """The single workspace materializer for BOTH artifact shapes (SIP-0100 2.2 — the one seam
    0.1's inventory said must exist).

    When ``authorization`` is given, the COMPLETE emitted set is authorized BEFORE any write
    (response-atomic, D5): a forbidden or ambiguous path rejects the whole response and writes
    nothing (authorize→materialize, never materialize→restore — plan §3). Without authorization
    (unbound/legacy) it writes everything with path-safety only, byte-identical to the pre-SIP
    behavior. Path-safety (absolute / workspace-escape) always applies; the typed-check
    evaluators keep their own ``_safe_resolve`` chroot on top.
    """
    workspace_root = Path(workspace_root)
    if authorization is not None:
        names = [n for a in artifacts if isinstance((n := _artifact_name(a)), str) and n]
        decision = authorization.authorize_response(names)
        if not decision.allowed:
            return MaterializeResult(
                rejected=tuple((p, str(d)) for p, d in decision.violations), authorized=False
            )

    root_resolved = workspace_root.resolve()
    written: list[str] = []
    for art in artifacts:
        name = _artifact_name(art)
        content = art.get("content", "")
        if not isinstance(name, str) or not name:
            continue
        if Path(name).is_absolute():
            continue
        target = (workspace_root / name).resolve()
        try:
            target.relative_to(root_resolved)
        except ValueError:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(str(content), encoding="utf-8")
        written.append(name)
    return MaterializeResult(written=tuple(written))


def materialize_artifacts(artifacts: list[dict], workspace_root: Path) -> None:
    """Backward-compatible ``{name}``-shape entry point — delegates to ``materialize`` with no
    authorization (today's write-everything-with-path-safety behavior). Ownership-enforcing
    callers call ``materialize(..., authorization=...)`` directly (SIP-0100 2.4)."""
    materialize(artifacts, workspace_root)


def verify_frozen_integrity(
    workspace_root: Path | str, record: BoundScaffoldRecord
) -> tuple[str, ...]:
    """SIP-0100 D4: after materialization, every frozen path's on-disk bytes MUST equal the
    bound record's bytes. Returns the frozen paths whose bytes changed or vanished (empty ⇒
    intact). A non-empty result is a **high-severity system fault** (a producer bypass /
    concurrent writer / bug — plan D4/§16), NOT a producer correction — the caller restores and
    stops the attempt."""
    workspace_root = Path(workspace_root)
    faults: list[str] = []
    for fa in record.frozen:
        target = workspace_root / fa.path
        try:
            on_disk = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            faults.append(fa.path)
            continue
        if on_disk != fa.content:
            faults.append(fa.path)
    return tuple(faults)


def restore_frozen_files(
    workspace_root: Path | str, record: BoundScaffoldRecord
) -> tuple[str, ...]:
    """SIP-0100 D2: rewrite every frozen path from the bound record's persisted bytes — the
    restoration authority is the bound instance, NEVER a re-run of the (possibly newer) expander.
    Returns the restored paths."""
    workspace_root = Path(workspace_root)
    restored: list[str] = []
    for fa in record.frozen:
        target = workspace_root / fa.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fa.content, encoding="utf-8")
        restored.append(fa.path)
    return tuple(restored)


def _coerce_typed_criteria(criteria: list[Any]) -> list[TypedCheck] | None:
    """Extract TypedCheck entries via the shared seam (#420).

    Prose strings are informational and never block — dropped. Returns None
    when any row fails to parse: an unintelligible contract must fall
    back to re-dispatch, not silently verify against a subset of itself.
    """
    split = split_acceptance_criteria(criteria)
    if split.unparseable:
        logger.warning(
            "patch_verification: %d unparseable criteria — unverifiable",
            len(split.unparseable),
        )
        return None
    return list(split.typed)


def _dedupe_file_owned(
    file_owned_criteria: list[TypedCheck] | None, typed: list[TypedCheck]
) -> list[TypedCheck]:
    """Drop file-owned criteria the failed task already carries (by contract id).

    A dev-task repair's task criteria ARE its file's criteria — without this the
    same check evaluates and reports twice on every dev patch.
    """
    task_criterion_ids = {check.id for check in typed if check.id}
    return [
        check
        for check in (file_owned_criteria or [])
        if not (check.id and check.id in task_criterion_ids)
    ]


async def _evaluate_file_owned_gate(
    gate: list[TypedCheck],
    workspace_root: Path,
    *,
    stack: str | None,
    typed_acceptance_enabled: bool,
    command_acceptance_enabled: bool,
) -> tuple[list[PatchCheckRecord], bool]:
    """Evaluate the #870 file-owned criteria; returns (records, any executed blocking failure).

    Monotone by design (see ``verify_patched_artifacts``): only ``severity=error``
    + ``status=failed`` counts as a gate failure — evaluator errors and skips are
    recorded and change nothing, because this environment may lack the stack's
    toolchain and the behavioral retest still covers those checks where it runs.
    """
    records: list[PatchCheckRecord] = []
    failed = False
    for criterion in gate:
        outcome = await evaluate_criterion(
            criterion,
            workspace_root,
            stack=stack,
            typed_acceptance_enabled=typed_acceptance_enabled,
            command_acceptance_enabled=command_acceptance_enabled,
        )
        records.append(
            PatchCheckRecord(
                check=criterion.check,
                severity=criterion.severity,
                status=outcome.status,
                description=criterion.description or "file-owned criterion (#870)",
                reason=outcome.reason,
                actual=outcome.actual,
                params=dict(criterion.params or {}),
                criterion_id=criterion.id or None,
            )
        )
        if criterion.severity == "error" and outcome.status == "failed":
            failed = True
    return records, failed


def _patched_names(artifacts: list[dict[str, Any]]) -> frozenset[str]:
    """The workspace-relative names the patch carries, normalised like the checks' params."""
    return frozenset(
        _relname(a.get("name")) for a in artifacts if isinstance(a, dict) and a.get("name")
    )


def _relname(name: Any) -> str:
    return str(name or "").replace("\\", "/").lstrip("./")


def _absent_file_is_not_evidence(
    record: PatchCheckRecord, patched: frozenset[str]
) -> PatchCheckRecord:
    """#1259: a ``file_not_found`` failure on a file the patch does not carry becomes a skip."""
    if record.status != ResultStatus.FAILED or record.reason != "file_not_found":
        return record
    target = _relname((record.params or {}).get("file"))
    if not target or target in patched:
        return record
    return dataclasses.replace(record, status=ResultStatus.SKIPPED, reason=REASON_FILE_NOT_IN_PATCH)


async def _evaluate_task_criteria(
    typed: list[TypedCheck],
    workspace_root: Path,
    records: list[PatchCheckRecord],
    *,
    stack: str | None,
    typed_acceptance_enabled: bool,
    command_acceptance_enabled: bool,
    patched: frozenset[str] = frozenset(),
) -> list[tuple[TypedCheck, str]]:
    """Evaluate the failed task's own criteria here, appending rows to *records*.

    Returns ``(criterion, local status)`` per criterion; the verdict is ``_task_verdict``'s,
    over these and whatever the repair executed in its own container (#1229).
    """
    statuses: list[tuple[TypedCheck, str]] = []
    for criterion in typed:
        outcome = await evaluate_criterion(
            criterion,
            workspace_root,
            stack=stack,
            typed_acceptance_enabled=typed_acceptance_enabled,
            command_acceptance_enabled=command_acceptance_enabled,
        )
        record = _absent_file_is_not_evidence(
            PatchCheckRecord(
                check=criterion.check,
                severity=criterion.severity,
                status=outcome.status,
                description=criterion.description or "",
                reason=outcome.reason,
                actual=outcome.actual,
                params=dict(criterion.params or {}),
                criterion_id=criterion.id or None,
            ),
            patched,
        )
        records.append(record)
        statuses.append((criterion, record.status))
    return statuses


_EXECUTED = frozenset({ResultStatus.PASSED, ResultStatus.FAILED})


def _criterion_key(check: str, params: Any) -> tuple[str, str]:
    return check, json.dumps(params or {}, sort_keys=True, default=str)


def agent_check_records(agent_checks: Any) -> list[PatchCheckRecord]:
    """The rows a repair evaluated in its own container, as verification records (#1229).

    ``agent_checks`` is the handler's ``repair_typed_checks`` output: ``environment`` and
    the ``acceptance:``-prefixed rows ``_evaluate_typed_acceptance`` banks. Anything that
    is not such a row is ignored — the shape is the handler's, not the transport's.
    """
    # #1256: one entry per repair step of the round (a dev step and a qa step each
    # evaluate in their own environment) — the executor hands the protocol result's
    # sequence; a single handler output still reads as before.
    if isinstance(agent_checks, (list, tuple)):
        return [record for step in agent_checks for record in agent_check_records(step)]
    if not isinstance(agent_checks, dict):
        return []
    environment = str(agent_checks.get("environment") or "agent")
    records: list[PatchCheckRecord] = []
    for row in agent_checks.get("checks") or ():
        if not isinstance(row, dict):
            continue
        name = str(row.get("check") or "")
        if not name.startswith("acceptance:"):
            continue
        records.append(
            PatchCheckRecord(
                check=name[len("acceptance:") :],
                severity=str(row.get("severity") or "error"),
                status=str(row.get("status") or ""),
                description=str(row.get("description") or ""),
                reason=row.get("reason"),
                actual=row.get("actual"),
                params=dict(row.get("params") or {}),
                executed_in=environment,
                criterion_id=(str(row["criterion_id"]) if row.get("criterion_id") else None),
            )
        )
    return records


def _task_verdict(
    local: list[tuple[TypedCheck, str]], agent: list[PatchCheckRecord]
) -> tuple[bool, int, str | None, int]:
    """RC-9 over both environments: ``(blocking_failure, blocking_passed, evaluator_error,
    decided_by_agent)``.

    Per blocking criterion: an executed failure anywhere rejects — an agent pass never
    overrides a failure that executed here, and vice versa. An executed pass anywhere
    counts as positive evidence. A local evaluator error aborts the verification, as it
    always did, unless the repair executed that very criterion — then the error was this
    environment's, not the patch's. Rows are matched on ``(check, params)``; an agent row
    for another file or another check says nothing about this criterion.
    """
    executed_by_agent = {
        _criterion_key(r.check, r.params): r.status for r in agent if r.status in _EXECUTED
    }
    blocking_failure = False
    blocking_passed = 0
    evaluator_error: str | None = None
    decided_by_agent = 0
    for criterion, status in local:
        if criterion.severity != "error":
            continue
        remote = executed_by_agent.get(_criterion_key(criterion.check, criterion.params))
        if ResultStatus.FAILED in (status, remote):
            blocking_failure = True
        elif ResultStatus.PASSED in (status, remote):
            blocking_passed += 1
        if status not in _EXECUTED and remote in _EXECUTED:
            decided_by_agent += 1
        if status == ResultStatus.ERROR and remote not in _EXECUTED and evaluator_error is None:
            evaluator_error = criterion.check
    return blocking_failure, blocking_passed, evaluator_error, decided_by_agent


def _gate_failed_by_agent(gate: list[TypedCheck], agent: list[PatchCheckRecord]) -> bool:
    """#870's rejection power, extended to what the repair executed: a file-owned criterion
    this environment could not run, that failed where it did run, rejects the patch."""
    failed = {
        _criterion_key(r.check, r.params)
        for r in agent
        if r.status == ResultStatus.FAILED and r.severity == "error"
    }
    return any(_criterion_key(c.check, c.params) in failed for c in gate if c.severity == "error")


def repair_gate_failures(
    agent: Sequence[PatchCheckRecord], patched: frozenset[str]
) -> list[PatchCheckRecord]:
    """Each row the repair executed and failed, of a check that holds a repair to its own files
    (``CheckSpec.repair_gate``), on a file the repair itself wrote (#3430).

    A framework-injected check is no criterion of the failed task and no file-owned contract
    criterion, so neither ``_task_verdict`` nor the gate reads its row. For most of them that is
    right: the retest finds the fault at no greater cost. A script that doesn't compile is found
    by a play. The rule is monotone, as the file-owned gate's is: an executed failure rejects,
    and a pass, a skip or an evaluator error changes nothing. A row for a file the repair didn't
    write says nothing about the patch (#1259)."""
    return [
        record
        for record in agent
        if record.status == ResultStatus.FAILED
        and record.severity == "error"
        and (spec := CHECK_SPECS.get(record.check)) is not None
        and spec.repair_gate
        and _relname((record.params or {}).get("file")) in patched
    ]


def _decided_on_the_repairs_rows(
    agent_records: list[PatchCheckRecord],
    patched: frozenset[str],
    candidate_id: str,
    *,
    anything_to_evaluate: bool,
) -> PatchVerification | None:
    """The verdict that needs no tree: read from the rows the repair executed, before the
    candidate is materialized. None when the criteria have to be evaluated."""
    # #3430: before anything can hand the decision to the retest. A play's task carries no
    # typed criterion, so its repair would return below as structurally unevaluable and be
    # replayed, on a script the repair's own compile already failed.
    if repair_gate_failures(agent_records, patched):
        return PatchVerification(
            status=PATCH_FAILED,
            checks=tuple(agent_records),
            reason=REASON_REPAIRED_FILE_CHECK,
            candidate_revision_id=candidate_id,
        )
    if not anything_to_evaluate:
        # #1255: carry the rows the repair executed so the verdict — and the executor's
        # ``agent_rows=`` log line — say what the agent did. The builder repair in
        # cyc_c6db3ffc1f4e reported one executed row and this returned none.
        return PatchVerification(
            status=PATCH_UNVERIFIABLE,
            reason=REASON_NO_TYPED_CRITERIA,
            checks=tuple(agent_records),
            candidate_revision_id=candidate_id,
        )
    return None


def _required_files_record(
    required_files: Sequence[str] | None, patched: frozenset[str]
) -> PatchCheckRecord | None:
    """The deliverable-completeness row for a repair whose task declares required files.

    #1312: with the handoff retired, a builder repair reaches verification with no
    blocking typed criterion of its own — the shape #1255 fixed and this removal would
    otherwise re-open. The task's own declared deliverable is the honest criterion: it is
    derived from the build profile rather than authored, and it is evaluated by
    ``required_files_row`` — the one rule the emission seam and the accepted-patch path
    already share, so three seams cannot disagree about whether a file was supplied.

    ``None`` when the task declares no required files, which is every non-builder task:
    a qa or dev repair is judged by its contract criteria, not by a file list.
    """
    from pathlib import PurePosixPath

    names = [str(name) for name in (required_files or []) if str(name)]
    if not names:
        return None
    row = required_files_row(names, [PurePosixPath(n).name for n in patched])
    return PatchCheckRecord(
        check=CHECK_REQUIRED_FILES,
        severity="error",
        status=ResultStatus.PASSED if row["passed"] else ResultStatus.FAILED,
        reason="ok" if row["passed"] else f"missing: {', '.join(row['missing'])}",
    )


def _materialize_candidate(
    workspace_files: Mapping[str, Any] | None,
    artifacts: Sequence[Mapping[str, Any]],
    workspace_root: Path,
) -> list[str]:
    """Write the base, then the patch over it; return the candidate files that were NOT
    written (empty = the tree on disk holds every file the identity counts).

    SIP-0107 §5.5: the identity is taken over the candidate, and this is the proof that the
    tree the criteria are about to read is that candidate. A file counted and not written
    would make the verdict evidence about a tree nobody built.
    """
    written: set[str] = set()
    if workspace_files:
        base = [{"name": name, "content": content} for name, content in workspace_files.items()]
        written.update(materialize(base, workspace_root).written)
    # A stored-only artifact (the qa author's outlet, a client spec) is no file of this tree.
    laid = [dict(a) for a in artifacts if a.get("type") not in NEVER_IN_A_TREE_ARTIFACT_TYPES]
    written.update(materialize(laid, workspace_root).written)
    return sorted(set(candidate_files(workspace_files, artifacts)) - written)


async def verify_patched_artifacts(
    criteria: list[Any],
    artifacts: list[dict[str, Any]],
    *,
    workspace_files: dict[str, str] | None = None,
    stack: str | None = None,
    typed_acceptance_enabled: bool = True,
    command_acceptance_enabled: bool = True,
    file_owned_criteria: list[TypedCheck] | None = None,
    agent_checks: Any = None,
    repaired: Sequence[str] | None = None,
    required_files: Sequence[str] | None = None,
) -> PatchVerification:
    """Re-run the failed task's typed acceptance criteria against *artifacts*.

    ``agent_checks`` (#1229, the owner's rule B) are the rows the repair evaluated on its
    own patched tree in the agent container — where the stack's toolchain lives. This
    environment re-runs what it can as a cross-check and takes the repair's executed rows
    as the verdict for what it cannot run; ``no_executed_blocking_checks`` fires only when
    neither environment executed a blocking criterion. Before this, runtime-api — which
    has no node — was the only judge, so on the Next.js stack a dev repair could never
    earn a verdict (``cyc_05abfc7c1f00``, three rounds of ``unverifiable``).

    Mirrors the handler-side RC-9 blocking matrix: only ``severity=error``
    criteria can block; ``skipped`` never blocks. Any evaluator ``error`` on
    a blocking criterion makes the whole patch UNVERIFIABLE (the executor
    environment may lack tooling the agent container has — never guess).

    ``workspace_files`` (#643) is the accepted workspace tree the patch lands
    in, materialized FIRST so *artifacts* supersede their own slots. It is a
    verification substrate only — never part of what an accepted patch stores.
    Runtime-level checks (module_imports, the #591 import pre-gate) are
    meaningless without the scaffold siblings the patched file imports.

    ``required_files`` (#1312) is the failed task's declared deliverable set, and it is
    the BUILDER repair's blocking criterion. A builder task's typed criteria used to be
    the handoff's `sections_present` row; with the handoff retired, a builder repair would
    otherwise arrive here with no blocking criterion at all and be discarded as
    ``no_typed_criteria`` — precisely the #1255 defect, re-opened by the removal. The
    deliverable's own completeness is the right criterion for a task whose job is to
    produce files: it is derived from the profile (never authored), evaluated on the
    patched tree by the same ``required_files_row`` rule the emission seam and the
    accepted-patch path use, and it fails only when the repair did not supply what the
    task was asked for.

    ``file_owned_criteria`` (#870) are the contract criteria owned by the files
    the repair rewrote (``resolve_criteria_for_files``) — a repair for a
    qa.test failure is otherwise judged against nothing structural at all
    (roll 12: four re-emitted routes that no longer compiled sailed to the
    retest). The gate is deliberately MONOTONE: an executed blocking failure
    rejects the patch — executed here or, since #1229, in the repair's own
    container — and an evaluator error or skip changes nothing. Gate rows never
    count as positive acceptance evidence — compiling is necessary, not sufficient.
    """
    # SIP-0107 §20: the candidate's identity, over the composed candidate — every verdict below
    # is about this tree, including the ones that return before materializing it (a
    # structurally unevaluable verdict hands the decision to the retest, which runs the same
    # candidate). The materialization further down proves it wrote every file counted here.
    candidate_id = candidate_revision_id(workspace_files, artifacts)
    typed = _coerce_typed_criteria(criteria)
    if typed is None:
        return PatchVerification(
            status=PATCH_UNVERIFIABLE,
            reason="unparseable_criteria",
            candidate_revision_id=candidate_id,
        )
    gate = _dedupe_file_owned(file_owned_criteria, typed)
    # #1264: "the files the patch carries" are the REPAIR's own emissions. ``artifacts`` is
    # the overlay — it also carries the failed task's files (the qa suite rides the qa
    # failure), which is exactly what the repairing agent's tree lacks; keyed on the
    # overlay, #1259's rule kept every one of the agent's absent-suite rows as a failure.
    patched = (
        frozenset(_relname(n) for n in repaired if n)
        if repaired is not None
        else _patched_names(artifacts)
    )
    agent_records = [
        _absent_file_is_not_evidence(record, patched)
        for record in agent_check_records(agent_checks)
    ]
    # #1312: derived first, so it counts toward "is there anything blocking here at all".
    # Evaluated on the OVERLAY, never on ``patched`` — the repair's own files are what
    # #1259's absent-file rule is keyed on, but deliverable completeness is a fact about
    # the whole tree the patch lands in. A repair that fixes one of two required files
    # would otherwise be rejected for the file its own attempt already supplied, which is
    # the same shape as charging a dev repair for a qa suite it never wrote.
    deliverable = _required_files_record(required_files, _patched_names(artifacts))
    decided = _decided_on_the_repairs_rows(
        agent_records,
        patched,
        candidate_id,
        anything_to_evaluate=bool(typed or gate or deliverable),
    )
    if decided is not None:
        return decided

    records: list[PatchCheckRecord] = []
    # #734 Slice A: name the exact workspace mapping evaluated below — computed
    # from the parameter (the post-filter mapping handed in), never store state.
    # deferred (pair): cycles and sandbox would import each other at load
    from squadops.sandbox.models import compute_revision_id

    revision_id = compute_revision_id(workspace_files or {})
    with tempfile.TemporaryDirectory(prefix="squadops-patch-verify-") as tmpdir:
        workspace_root = Path(tmpdir)
        unwritten = _materialize_candidate(workspace_files, artifacts, workspace_root)
        if unwritten:
            return PatchVerification(
                status=PATCH_UNVERIFIABLE,
                reason=f"candidate_not_materialized:{','.join(unwritten)}",
                workspace_revision_id=revision_id,
                candidate_revision_id=candidate_id,
            )

        # #591: typed criteria read one file at a time, so a patch whose imports
        # cannot resolve passes every one of them and is accepted — then the
        # suite fails to collect. pf-37: the repair emitted a coherent
        # models.py/routes.py pair, SIP-0100 restored the frozen models.py, and
        # the surviving routes.py imported seven names it never defined.
        # Deliberately BEFORE the criteria loop: an unimportable workspace makes
        # every downstream verdict meaningless, and this is the one place the
        # restored-plus-repaired combination actually exists.
        unresolved = unresolved_imports(workspace_root)
        if unresolved:
            summary = unresolved_import_summary(unresolved)
            logger.info("patch_verification: unresolved intra-package imports — %s", summary)
            return PatchVerification(
                status=PATCH_FAILED,
                reason=f"unresolved_imports:{summary}",
                workspace_revision_id=revision_id,
                candidate_revision_id=candidate_id,
            )

        # #870 file-owned gate, BEFORE the task-criteria loop: an executed blocking
        # failure rejects the patch outright; anything else (pass / skip / evaluator
        # error) falls through to the existing logic unchanged, and gate rows never
        # feed ``blocking_passed`` — rejection power only, per the docstring.
        gate_records, gate_failed = await _evaluate_file_owned_gate(
            gate,
            workspace_root,
            stack=stack,
            typed_acceptance_enabled=typed_acceptance_enabled,
            command_acceptance_enabled=command_acceptance_enabled,
        )
        records.extend(gate_records)
        records.extend(agent_records)
        if gate_failed or _gate_failed_by_agent(gate, agent_records):
            return PatchVerification(
                status=PATCH_FAILED,
                checks=tuple(records),
                reason="file_owned_criteria",
                workspace_revision_id=revision_id,
                candidate_revision_id=candidate_id,
            )
        if not typed and deliverable is None:
            # The gate could not reject and the failed task itself has no typed
            # criteria — same structurally-unevaluable verdict as before the gate
            # existed, so the behavioral retest still decides (pf-47/pf-49).
            return PatchVerification(
                status=PATCH_UNVERIFIABLE,
                checks=tuple(records),
                reason=REASON_NO_TYPED_CRITERIA,
                workspace_revision_id=revision_id,
                candidate_revision_id=candidate_id,
            )

        local = await _evaluate_task_criteria(
            typed,
            workspace_root,
            records,
            stack=stack,
            typed_acceptance_enabled=typed_acceptance_enabled,
            command_acceptance_enabled=command_acceptance_enabled,
            patched=patched,
        )
        blocking_failure, blocking_passed, evaluator_error, decided_by_agent = _task_verdict(
            local, agent_records
        )
        # #1312: the deliverable row is executed evidence like any other — it can reject
        # a repair that did not supply the file, and it can be the only blocking row that
        # ran, which is the builder case this exists for.
        if deliverable is not None:
            records.append(deliverable)
            if deliverable.status == ResultStatus.FAILED:
                blocking_failure = True
            else:
                blocking_passed += 1
        if evaluator_error is not None:
            # Evaluator couldn't run in this environment and the repair did not run it
            # either — the whole verification is untrustworthy, not just this row.
            return PatchVerification(
                status=PATCH_UNVERIFIABLE,
                checks=tuple(records),
                reason=f"evaluator_error:{evaluator_error}",
                workspace_revision_id=revision_id,
                candidate_revision_id=candidate_id,
            )

    if blocking_failure:
        return PatchVerification(
            status=PATCH_FAILED,
            checks=tuple(records),
            workspace_revision_id=revision_id,
            candidate_revision_id=candidate_id,
            decided_by_agent=decided_by_agent,
        )
    if blocking_passed == 0:
        # Every blocking criterion was skipped in BOTH environments (disabled config,
        # unset stack, a toolchain no role provisions). Accepting a patch requires
        # positive executed evidence — "nothing failed because nothing ran" is the
        # false-green shape (§6.2).
        return PatchVerification(
            status=PATCH_UNVERIFIABLE,
            checks=tuple(records),
            reason=REASON_NO_EXECUTED_BLOCKING_CHECKS,
            workspace_revision_id=revision_id,
            candidate_revision_id=candidate_id,
        )
    return PatchVerification(
        status=PATCH_PASSED,
        checks=tuple(records),
        workspace_revision_id=revision_id,
        candidate_revision_id=candidate_id,
        decided_by_agent=decided_by_agent,
    )
