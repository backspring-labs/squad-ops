"""Failure-evidence assembly for the correction protocol (pure formatting).

Hoisted verbatim from ``DispatchedFlowExecutor`` (SIP-0097 §6.5 slice 1):
these build the structured payloads the correction chain reasons over and
have no adapter dependencies.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from squadops.capabilities.disputed_checks import mark_contested
from squadops.cycles.acceptance_check_spec import (
    CHECK_ADDITIVE_CONTAINMENT,
    CHECK_ASSERTION_KINDS,
    CHECK_CONTRACT_ASSERTIONS,
    CHECK_DOM_ANCHOR_QUERIES,
)
from squadops.cycles.check_registry import (
    CHECK_NO_SELF_MOCKING_TESTS,
    CHECK_NO_STUB_FALLBACK_TESTS,
)
from squadops.cycles.emission_integrity import extraction_loss_suspected
from squadops.cycles.models import NEVER_IN_A_TREE_ARTIFACT_TYPES
from squadops.cycles.scaffold_evidence import (
    CLASS_APP_CONTRACT,
    CLASS_FILL,
    CLASS_INFRASTRUCTURE,
    CLASS_SCAFFOLD_INVALID,
)
from squadops.cycles.verification_integrity import ResultStatus
from squadops.cycles.verification_normalize import row_is_blocking_failure
from squadops.cycles.write_authorization import normalize_ws_path
from squadops.remote_execution.models import (
    ASSERTION_RECORDS_ARTIFACT_TYPE,
    OPERATION_EVIDENCE_ARTIFACT_TYPE,
    reading_for_diagnosis,
)
from squadops.tasks.task_types import runs_an_operation

#: Check rows whose failure means the suite contradicts a declaration (the contract's
#: pinned statuses, the manifest's field kinds, the manifest's DOM anchors — #668) — the
#: suite's own defect, by construction.
_DECLARATION_OWNED_SUITE_CHECKS: frozenset[str] = frozenset(
    {
        f"acceptance:{CHECK_CONTRACT_ASSERTIONS}",
        f"acceptance:{CHECK_ASSERTION_KINDS}",
        f"acceptance:{CHECK_DOM_ANCHOR_QUERIES}",
    }
)

#: Check rows whose failure means the suite never verified the application — read off the
#: suite's own source, so no app defect can produce one. The names are the ROWS' names, and
#: the rows come from two producers: the qa handler's framework rows carry the bare check
#: name, and a typed acceptance check's row carries the ``acceptance:`` prefix the
#: typed-acceptance seam gives it (``handlers/cycle/base.py``). #1532: containment sat
#: here under its bare name from #1022 on, which no row ever carries — its failure alone
#: routed to the dev chain, and it only reached the qa author when another row co-fired.
_STRUCTURAL_SUITE_CHECKS: frozenset[str] = frozenset(
    {
        CHECK_NO_SELF_MOCKING_TESTS,
        CHECK_NO_STUB_FALLBACK_TESTS,
        f"acceptance:{CHECK_ADDITIVE_CONTAINMENT}",
    }
)


#: SIP-0109 §24do (#2933): the outputs key, and the evidence key, of a qa emission the executor
#: refused because a criterion's test in it passes on the campaign branch's head, without this
#: run's work: ``{"head_commit": str, "criteria": [{"criterion_id", "path", "tests_passed"}]}``.
#: Diagnostic, not a verification check, so it never enters ``validation_result.checks``: a row
#: there would be aggregated as a failed check that no repaired result supersedes (the lesson
#: ``scaffold_evidence`` records below).
CRITERIA_PASS_ON_HEAD_KEY = "criteria_pass_on_head"


if TYPE_CHECKING:
    from squadops.tasks.models import TaskEnvelope, TaskResult


def criteria_passing_on_head(failure_evidence: Any) -> list[dict[str, Any]]:
    """The criteria whose tests passed on the head, from a refusal's evidence (§24do), in order.
    Empty for any other failure."""
    if not isinstance(failure_evidence, dict):
        return []
    refusal = failure_evidence.get(CRITERIA_PASS_ON_HEAD_KEY)
    if not isinstance(refusal, dict):
        return []
    return [
        row for row in refusal.get("criteria") or () if isinstance(row, dict) and row.get("path")
    ]


def prior_emission_history(
    task_id: str, stored_artifacts: Iterable[tuple[str, Any]]
) -> list[dict[str, Any]]:
    """What this task had already emitted before the round being analysed (#995).

    A task that dies on the clock has a history, and the result the executor holds is
    only its last read. V7 roll 1 banked two emissions of 7,516 and 5,322 completion
    tokens, three path fences each, both rejected by `frontend_compiles` for the same
    real defect — and the analysis handed to the correction chain described none of it.

    Read from the banked artifacts (#971 banks failed emissions precisely so this is
    possible), newest last, one entry per stored emission: its name, size, and how the bank
    marked it (``failed``, or ``handed_off`` to the product's runner, #2949), else ``stored``. The analyzer is then told "N rounds happened and here
    is what they were", instead of inferring a mechanism from an absence.
    """
    history: list[dict[str, Any]] = []
    for _art_id, ref in stored_artifacts or ():
        meta = getattr(ref, "metadata", None) or {}
        if str(meta.get("producing_task_id") or "") != task_id:
            continue
        history.append(
            {
                "filename": getattr(ref, "filename", ""),
                "size_bytes": getattr(ref, "size_bytes", 0),
                "emission_status": str(meta.get("emission_status") or "stored"),
            }
        )
    return history


#: How much of each rejected artifact the analysis is shown.
SNIPPET_CHARS = 1500
#: How much of an operation's plain-text evidence (its console) is shown, as a head and a tail of
#: ``SNIPPET_CHARS`` each, after its repeated lines are collapsed (#3521).
TEXT_EVIDENCE_CHARS = 2 * SNIPPET_CHARS
#: A line's varying parts, masked to tell whether two lines say the same thing: a number, or a run
#: of eight or more hex digits (an id, a hash).
_VARYING = re.compile(r"\b[0-9a-fA-F]{8,}\b|\d+")
#: How often a line's form must occur to be collapsed. Two frames of one script at two lines differ
#: only in a number, and are kept.
_COLLAPSE_AT = 3


def collapse_repeated_lines(text: str) -> str:
    """``text`` with each line whose form (its numbers and long hex runs masked) occurs
    ``_COLLAPSE_AT`` times or more kept once, at its first place, with how many more there were.

    A tool's log repeats one line with a different id hundreds of times (an asset it couldn't
    fetch, say), and those runs filled the window the analysis read. In both first-round consoles
    of the 2.10 certification's second rehearsal they were most of the text and all of its last
    1500 characters, and the candidate's own lines sat between them (#3521's replay)."""
    lines = text.splitlines()
    forms = [_VARYING.sub("#", line.strip()) for line in lines]
    counts: dict[str, int] = {}
    for form in forms:
        counts[form] = counts.get(form, 0) + 1
    kept = []
    seen: set[str] = set()
    for line, form in zip(lines, forms, strict=True):
        if counts[form] < _COLLAPSE_AT or not form:
            kept.append(line)
        elif form not in seen:
            seen.add(form)
            kept.append(f"{line}  [and {counts[form] - 1} more like it]")
    return "\n".join(kept) + ("\n" if text.endswith("\n") else "")


def evidence_snippet(art: Mapping[str, Any], content: str) -> str:
    """The part of an artifact's text the analysis is shown.

    - **A play's assertion records** lead with what a diagnosis reads and leave the play's
      provenance out (#3515), within ``SNIPPET_CHARS``.
    - **An operation's plain-text evidence** (its console, a log) is shown with its repeated lines
      collapsed (``collapse_repeated_lines``), and then whole within ``TEXT_EVIDENCE_CHARS``, or
      as its head and its tail with how much between them isn't shown (#3521). Its head holds a
      tool's start-up and the operation's first lines, and its tail what was written last.
    - **Encoded bytes** (an image, or anything stored as base64) aren't shown, only named with
      their media type and size. Every analysis of a failed play in the 2.10 certification was
      shown 1500 characters of a screenshot's base64 per screenshot, one to five of them (#3557).
    - **Anything else** is shown by its head, within ``SNIPPET_CHARS``.

    The size the evidence reports is still the stored text's.
    """
    kind = art.get("type", "")
    media_type = str(art.get("media_type") or "")
    if media_type.startswith("image/") or media_type.endswith("+base64"):
        return f"[{media_type}, {len(content)} characters: not shown]"
    if kind == ASSERTION_RECORDS_ARTIFACT_TYPE:
        return reading_for_diagnosis(content)[:SNIPPET_CHARS]
    if kind == OPERATION_EVIDENCE_ARTIFACT_TYPE and media_type == "text/plain":
        text = collapse_repeated_lines(content)
        if len(text) <= TEXT_EVIDENCE_CHARS:
            return text
        hidden = len(text) - 2 * SNIPPET_CHARS
        return (
            f"{text[:SNIPPET_CHARS]}\n[… {hidden} characters not shown …]\n{text[-SNIPPET_CHARS:]}"
        )
    return content[:SNIPPET_CHARS]


#: The most of the candidate's own source the analysis of a failed operation is shown (#3521).
CANDIDATE_SOURCE_CHARS = 48_000
#: The least room worth showing a file cut into: below it the file is named only.
CANDIDATE_CUT_MIN_CHARS = 4_000


def _named_by(path: str, evidence_text: str) -> bool:
    """Whether the evidence names a file: its path, or its stem (the name before its first dot)
    as a whole word, as a tool's log or a stack names a script."""
    if path in evidence_text:
        return True
    stem = path.rsplit("/", 1)[-1].split(".", 1)[0]
    return (
        bool(stem)
        and re.search(rf"(?<![\w-]){re.escape(stem)}(?![\w-])", evidence_text) is not None
    )


def operation_candidate_sources(
    failed_task_type: str, failed_inputs: Mapping[str, Any], evidence_text: str = ""
) -> list[dict[str, Any]]:
    """The plan's implementation files as the candidate tree the failed operation ran on holds
    them (#3521): the ones ``evidence_text`` names first, then the rest, each group smallest first. Empty for a
    task that doesn't run an operation, or one whose envelope carries no tree or no
    implementation.

    An operation authors nothing, so the cause of its failed assertion is in the application, and
    the repair is aimed at the plan's implementation for that reason
    (``correction_repair._locus_and_repair_target``). The analysis that steers the repair is
    shown the same files, within ``CANDIDATE_SOURCE_CHARS``. The order decides which files fit: a
    budget filled in path order showed two files of four in the replay, and the analysis named one
    it hadn't been shown.

    Each entry is one of:
    - ``{"path", "content"}``: shown whole;
    - ``{"path", "content", "chars"}``: shown cut, its first ``len(content)`` of ``chars``, when at
      least ``CANDIDATE_CUT_MIN_CHARS`` were left;
    - ``{"path", "chars", "shown": False}``: named, and not shown;
    - ``{"path", "in_tree": False}``: the plan names it and the candidate tree doesn't hold it,
      which is itself a fact about the failure.
    """
    if not runs_an_operation(failed_task_type):
        return []
    tree = failed_inputs.get("acceptance_workspace_files")
    surface = [str(p) for p in (failed_inputs.get("implementation_artifacts") or ()) if p]
    if not isinstance(tree, Mapping) or not surface:
        return []
    paths = list(dict.fromkeys(surface))
    held = [p for p in paths if isinstance(tree.get(p), str)]
    # Smallest first within each group, so a small named file isn't left unshown by the cut of
    # a large one (the replay's round B: a 785-character named file lost its place so).
    named = sorted(
        (p for p in held if _named_by(p, evidence_text)), key=lambda p: (len(tree[p]), p)
    )
    rest = sorted((p for p in held if p not in named), key=lambda p: (len(tree[p]), p))
    sources: list[dict[str, Any]] = []
    left = CANDIDATE_SOURCE_CHARS
    for path in [*named, *rest]:
        content = tree[path]
        if len(content) <= left:
            sources.append({"path": path, "content": content})
            left -= len(content)
        elif left >= CANDIDATE_CUT_MIN_CHARS:
            sources.append({"path": path, "content": content[:left], "chars": len(content)})
            left = 0
        else:
            sources.append({"path": path, "chars": len(content), "shown": False})
    sources.extend({"path": p, "in_tree": False} for p in paths if p not in held)
    return sources


def unread_sources(sources: Iterable[Mapping[str, Any]]) -> set[str]:
    """The paths of the candidate's files the analysis wasn't shown any of."""
    return {str(s.get("path")) for s in sources if "content" not in s}


def candidate_source_blocks(sources: Iterable[Mapping[str, Any]]) -> str:
    """The candidate's source as the analysis prompt shows it: a heading per file, and the file
    in a fence, cut with how much is shown, or why it isn't shown."""
    blocks = []
    for source in sources:
        path = source.get("path", "")
        if "content" in source and "chars" in source:
            blocks.append(
                f"### {path} [the first {len(source['content'])} of {source['chars']} "
                f"characters]\n\n```\n{source['content']}\n```"
            )
        elif "content" in source:
            blocks.append(f"### {path}\n\n```\n{source['content']}\n```")
        elif source.get("in_tree") is False:
            blocks.append(
                f"### {path}\n\n(The plan names this file. The candidate tree doesn't hold it.)"
            )
        else:
            blocks.append(
                f"### {path}\n\n({source.get('chars', 0)} characters, not shown. You haven't "
                "read this file: don't describe its code, and don't name it as the cause unless "
                "the evidence names it.)"
            )
    return "\n\n".join(blocks)


def build_failure_evidence(
    envelope: TaskEnvelope,
    result: TaskResult,
    *,
    prior_plan_deltas_count: int,
) -> dict[str, Any]:
    """Assemble the failure-evidence payload handed to data.analyze_failure.

    Issue #84 follow-up: the data role was previously handed only
    `error` + `outcome_class` and had to guess at the failure shape;
    downstream
    correction-decision then picked rewind on content failures because
    it had no indication that a patch would suffice. Pull through the
    failed handler's structured `validation_result` + preliminary
    `failure_classification` + rejected artifact summaries so the
    analyzer reasons about concrete checks instead of free-text
    error strings. Each rejected-artifact content snippet is capped
    at ``SNIPPET_CHARS`` so a multi-file failure doesn't bloat the prompt (``evidence_snippet`` says
    which part is shown).
    """
    result_outputs = result.outputs or {}
    validation_result = result_outputs.get("validation_result") or {}
    rejected_artifacts: list[dict[str, Any]] = []
    for art in result_outputs.get("artifacts", []) or []:
        # An artifact stored for the run and never a file of a tree (the qa author's outlet, a
        # client spec) wasn't judged, so it wasn't rejected: the analyzer and the repair it
        # steers are shown the suite's files only (SIP-0118 R5.19).
        if art.get("type") in NEVER_IN_A_TREE_ARTIFACT_TYPES:
            continue
        content = art.get("content", "")
        if isinstance(content, str):
            size = len(content)
            snippet = evidence_snippet(art, content)
        else:
            size = 0
            snippet = ""
        rejected_artifacts.append(
            {
                "name": art.get("name", ""),
                "type": art.get("type", ""),
                "size": size,
                "content_snippet": snippet,
            }
        )
    evidence = {
        "failed_task_id": envelope.task_id,
        "failed_task_type": envelope.task_type,
        "error": result.error or "",
        "outcome_class": result_outputs.get("outcome_class", ""),
        "preliminary_failure_classification": result_outputs.get("failure_classification", ""),
        "validation_result": {
            "passed": validation_result.get("passed"),
            "summary": validation_result.get("summary", ""),
            "missing_components": validation_result.get("missing_components", []),
            "checks": validation_result.get("checks", []),
        },
        "rejected_artifacts": rejected_artifacts,
        "prior_plan_deltas_count": prior_plan_deltas_count,
    }
    # #995: a task killed by the wall clock says so, as a fact, at the top of its own
    # evidence. Without it the analyzer reads an empty result and describes the empty
    # FINAL read as the task's behaviour — V7 roll 1's two substantive emissions, each
    # with a real rejection, were erased and replaced by "a complete generation drop".
    # The timeout says what actually ended the task; `prior_emissions` below says what it
    # had done before the clock ran out.
    task_timeout = result_outputs.get("task_timeout")
    if isinstance(task_timeout, dict):
        evidence["task_timeout"] = task_timeout

    # #566/#568: the zero-extraction marker travels into evidence so the locus
    # classifier (and the analyzer) see "no artifact was ever produced" as a
    # machine fact instead of inferring a work-product story from its absence.
    emission_failure = result_outputs.get("emission_failure")
    if isinstance(emission_failure, dict):
        evidence["emission_failure"] = emission_failure
    # SIP-0109 §24do: a qa emission refused for a criterion's test passing on the head. The
    # locus classifier routes it to the suite's author from this fact alone.
    passes_on_head = result_outputs.get(CRITERIA_PASS_ON_HEAD_KEY)
    if isinstance(passes_on_head, dict):
        evidence[CRITERIA_PASS_ON_HEAD_KEY] = passes_on_head
    # #431: generated-vs-stored accounting + the gap rule. The flag is the
    # machine fact that the diagnostic inputs themselves are suspect — a
    # partial extraction loss must never be diagnosed as a work-product
    # failure from the fraction that survived.
    emission_stats = result_outputs.get("emission_stats")
    if isinstance(emission_stats, dict):
        evidence["emission_stats"] = emission_stats
        if extraction_loss_suspected(emission_stats):
            evidence["extraction_loss"] = True
    # #687: hoist app-side tracebacks off the probe rows to the evidence top
    # level — the analyzer's prompt renders the evidence dict, and the stack
    # trace is THE diagnosis for a behavioral failure (shk-2: two attempts
    # burned on guessed causes while the NameError sat unread).
    app_tracebacks = [
        {"check": row.get("check", ""), "traceback": row["app_traceback"]}
        for row in (validation_result.get("checks") or [])
        if isinstance(row, dict) and row.get("app_traceback")
    ]
    if app_tracebacks:
        evidence["app_tracebacks"] = app_tracebacks[:_MAX_APP_TRACEBACKS]
    # SIP-0104 P5: the scaffold evidence summary rides the same transport as the two
    # markers above — it is diagnostic, not a verification check, so it must never
    # enter validation_result.checks (roll 1 measured that mistake: an informational
    # row aggregated as an unverified check). The locus classifier reads the classes
    # from here, and the analyzer's prompt renders the whole evidence dict, so the
    # per-failure owner/route rows reach the diagnosis too.
    scaffold_evidence = result_outputs.get("scaffold_evidence")
    if isinstance(scaffold_evidence, dict):
        evidence["scaffold_evidence"] = scaffold_evidence
    # #1055: the dev-side sibling. Carried explicitly for the same reason
    # scaffold_evidence is — the analyzer renders the whole evidence dict, so a finding
    # that never enters it is one the diagnosis cannot use. Arm A's lead had to invent
    # a mechanism ("a local shadow store") because nothing told it what the handlers
    # actually did wrong.
    source_containment = result_outputs.get("source_containment")
    if isinstance(source_containment, list) and source_containment:
        evidence["source_containment"] = list(source_containment)
    mark_contested_rows(evidence, result_outputs.get("disputed_checks"))
    evidence["failure_category"] = derive_failure_category(evidence)
    return evidence


def mark_contested_rows(evidence: dict[str, Any], disputes: Any) -> None:
    """SIP-0096 §17a changes 2–3: ``disputes`` mark the failing rows they name, and the
    evidence carries the contested rows in their own block — the analyzer is asked one question
    of each — and the disputes that named no failing row as ``unmatched_disputes``, which are
    recorded and read as nothing.

    Called for the failed task's own disputes here, and again by the correction runner for the
    previous round's repair's, which a round only reads through its evidence. A row keeps the
    first contest that named it.
    """
    if not disputes:
        return

    validation = evidence["validation_result"]
    checks, unmatched = mark_contested(validation.get("checks"), disputes)
    validation["checks"] = checks
    contested = [row for row in checks if isinstance(row, dict) and row.get("contested")]
    if contested:
        evidence["contested_rows"] = contested
    if unmatched:
        evidence["unmatched_disputes"] = [*evidence.get("unmatched_disputes", []), *unmatched]


# Bounded: distinct failing probes usually share one root cause; three
# tracebacks names it without turning the evidence into a log dump.
_MAX_APP_TRACEBACKS = 3


class FailureEvidenceCategory:
    """What kind of fact the failure evidence carries (1.5 A3 taxonomy).

    The shared vocabulary of the #687+#431 pair — deterministic, derived from
    machine signals already in the evidence, never from prose. The analyzer,
    the locus classifier, and (via evidence persistence) replay all read the
    same answer to "what actually failed here?", so an infrastructure failure
    can never masquerade as a work-product failure just because the diagnostic
    inputs sat downstream of the infrastructure that failed.

    Constants-class pattern (``TaskOutcome``). Categories with no detectable
    signal yet are declared, not guessed: ``EXTRACTION_LOSS`` gains its signal
    with #431's emission stats; ``VERIFICATION_INFRA_FAILURE`` with the
    runner-side reasons already in evidence rows.
    """

    # The app/product executed its checks and failed them — the ordinary case.
    EXECUTED_AND_FAILED = "executed_and_failed"
    # The app executed and errored — an app_traceback names the cause (#687).
    APP_ERROR = "app_error"
    # The emission was extracted but materially truncated (#431 gap rule).
    EXTRACTION_LOSS = "extraction_loss"
    # Zero extraction — no artifact was ever produced (#566 marker).
    EMISSION_ABSENT = "emission_absent"
    # The subject never booted; behavioral checks never ran.
    SANDBOX_PREEXEC_FAILURE = "sandbox_preexec_failure"
    # The verification machinery itself failed (runner/env), not the product.
    VERIFICATION_INFRA_FAILURE = "verification_infra_failure"
    # Nothing machine-readable survived to classify from.
    EVIDENCE_UNAVAILABLE = "evidence_unavailable"


def derive_failure_category(evidence: dict[str, Any]) -> str:
    """Deterministic category from the evidence's machine signals (A3).

    Precedence is the diagnosis-integrity order: infrastructure/emission facts
    first (they invalidate downstream product signals — the #431 lesson),
    then the app's own error, then ordinary check failures.
    """
    if isinstance(evidence.get("emission_failure"), dict):
        return FailureEvidenceCategory.EMISSION_ABSENT
    if evidence.get("extraction_loss") is True:
        return FailureEvidenceCategory.EXTRACTION_LOSS
    checks = (evidence.get("validation_result") or {}).get("checks") or []
    rows = [r for r in checks if isinstance(r, dict)]
    if evidence.get("app_tracebacks"):
        return FailureEvidenceCategory.APP_ERROR
    skipped_boot = [
        r
        for r in rows
        if r.get("status") == ResultStatus.SKIPPED
        and "subject did not boot" in str(r.get("reason", ""))
    ]
    if skipped_boot:
        return FailureEvidenceCategory.SANDBOX_PREEXEC_FAILURE
    if any(row_is_blocking_failure(r) for r in rows):
        return FailureEvidenceCategory.EXECUTED_AND_FAILED
    return FailureEvidenceCategory.EVIDENCE_UNAVAILABLE


class FailureLocus:
    """Where a failed task's defect lives, relative to the task itself (#568).

    Constants-class pattern like ``TaskOutcome``. Drives repair routing: a task
    whose OWN emitted artifact is missing/unparseable/uncollectable should be
    repaired by its own role (re-produce the artifact); only a failure in the
    SUBJECT under test/verification belongs to the subject's producing role.
    For ``qa.test``: OWN_ARTIFACT = the test suite itself is broken (eve
    re-authors); SUBJECT = the suite ran and the app failed it (dev repairs).
    """

    OWN_ARTIFACT = "own_artifact"
    SUBJECT = "subject"
    UNKNOWN = "unknown"


# pytest exit codes that mean the SUITE ITSELF is the defect — collection
# errors in the test files (2), no tests collected (5). Exit 1 (tests ran,
# some failed) is the subject's failure. Exit 3 (pytest internal error) stays
# UNKNOWN. Exit 4 (usage error) ALSO stays UNKNOWN → default dev chain:
# pf-35 corr-01/02 proved it ambiguous — conftest/app-import failures (an
# accepted routes.py importing names the frozen models.py never defined)
# surface as exit 4, and classifying that own-artifact sent the qa role to
# re-author a suite that could never fix the app's broken import. Ambiguity
# falls toward the dev chain, per the same guard rationale as test-gaming.
_SUITE_DEFECT_EXIT_CODES = frozenset({2, 5})


#: Tokens that mark a label as naming the SUITE's side of the work. Matched as substrings
#: on a lowercased label, because the field is model-authored prose-ish data: the lead
#: writes `testing`, `qa_test_authoring`, `test_suite_isolation` — never a `TaskType`
#: value. #1054's own arm A wrote `backend_route_implementation` and
#: `store_module_integration`, and the 1.7.4 React checkpoint wrote `frontend`, `testing`.
# #1596: "verification" is this platform's own word for the qa role's work (the verification
# contract, verification-only tasks, the verification scaffold), and the lead uses it as such —
# 1.8.0 React roll 6 named a test-isolation defect `["test", "verification"]` and the branch
# below abstained on the second label, sending the suite's defect to the dev.
_SUITE_SIDE_TOKENS = ("test", "spec", "qa", "suite", "assertion", "fixture", "mock", "verif")


def decision_disputes_own_artifact(decision_outputs: Any) -> bool:
    """True when the correction decision names work that is UNANIMOUSLY not the suite's.

    #1054: arm A of the 2026-08-23 paired validation exhausted its budget without the
    application ever being repaired. Round 0's decision was unambiguous — *"route handlers
    instantiating a local shadow store instead of importing the scaffold-provided global"*,
    `affected_task_types: ["backend_route_implementation", "store_module_integration"]` —
    and all three repairs dispatched `qa.test_repair` against the same suite file. The
    route handlers were never emitted; the suite was rewritten three times; the real,
    correctly diagnosed application defect survived the whole arc.

    **Unanimity is the whole safety argument.** `affected_task_types` is model-authored,
    which is why #1015 part A was deferred on the #968/#788 caveat, and the locus
    classifier is conservative BY DESIGN so a qa repair can never "fix" an app bug by
    rewriting the tests. A single suite-side token is enough to abstain: the 1.7.4 React
    checkpoint's decision wrote `["frontend", "testing"]` for a genuine test-mock defect,
    and a rule that fired on "any non-suite label" would have misrouted it. Only a decision
    that mentions the suite NOWHERE disputes a suite-side read.

    Empty or unparseable input disputes nothing — absence is not disagreement.
    """
    if not isinstance(decision_outputs, dict):
        return False
    labels = [str(t).strip().lower() for t in (decision_outputs.get("affected_task_types") or [])]
    labels = [label for label in labels if label]
    if not labels:
        return False
    return not any(token in label for label in labels for token in _SUITE_SIDE_TOKENS)


def suite_files_named_unanimously(
    failure_analysis: Any, decision_outputs: Any, own_files: Iterable[str]
) -> list[str]:
    """The failed qa task's own suite files that BOTH model readings name, and nothing else —
    or ``[]`` (abstain). The mirror of :func:`decision_disputes_own_artifact` (#1054), in the
    one direction the classifier's conservative default cannot take on its own (#1581).

    #1581: deploy C's React shakeout failed one assertion — the suite read ``participants``
    off a 409 error envelope. The analyzer wrote "the backend behavior is correct; the test's
    assertion logic is wrong", ``implicated_files: ["tests/test_runs.py"]``; the lead chose
    ``patch`` with ``affected_task_types: ["testing"]``. The ``tests_pass`` row's exit code 1
    is the classifier's default guess that the app is wrong, so the round went to the dev
    chain, the suite was vetoed off the target (#884), and the dev was dispatched to repair a
    file everyone had just agreed was correct. It said so, in prose nothing reads.

    **Unanimity is the safety argument, as in #1054, doubled.** The analyzer's implicated
    files must all be the failed task's own files, and every label the lead wrote must carry
    a suite-side token: one app file, or one non-suite label, and this abstains. Both fields
    are model-authored, which is why the classifier ignores them alone (#568's test-gaming
    guard); two independent readings agreeing, a target limited to the files the analyzer
    named, and the retest of the rewritten suite against the unchanged app under the
    contract-binding suite checks (#629, #668, #1153) that did not exist when #568 chose its
    default, are what make this route safe to take. Empty or unparseable input abstains.
    """
    if not isinstance(failure_analysis, dict) or not isinstance(decision_outputs, dict):
        return []

    implicated = [
        normalize_ws_path(str(f)) for f in (failure_analysis.get("implicated_files") or []) if f
    ]
    implicated = [f for f in implicated if f]
    own = {normalize_ws_path(str(f)): str(f) for f in own_files if f}
    # #1587: the analyzer reads pytest's output, which prints nodeids relative to rootdir —
    # `test_runs.py:35`, not `tests/test_runs.py:35` — and wrote the basename. A bare name
    # that is the basename of exactly one own file is that file; an ambiguous one abstains.
    by_basename: dict[str, list[str]] = {}
    for key in own:
        by_basename.setdefault(key.rsplit("/", 1)[-1], []).append(key)
    resolved: list[str] = []
    for f in implicated:
        if f in own:
            resolved.append(f)
        elif "/" not in f and len(by_basename.get(f, ())) == 1:
            resolved.append(by_basename[f][0])
        else:
            return []
    implicated = resolved
    if not implicated:
        return []
    labels = [str(t).strip().lower() for t in (decision_outputs.get("affected_task_types") or [])]
    labels = [label for label in labels if label]
    if not labels or not all(any(tok in label for tok in _SUITE_SIDE_TOKENS) for label in labels):
        return []
    named = set(implicated)
    return [original for key, original in own.items() if key in named]


#: The own-artifact signal that came from the failed ``tests_pass`` row's exit code or
#: suite verdict, as opposed to a signal that named the suite outright. #1054's dispute
#: rule is allowed to question ONLY this one: every other own-artifact signal is a machine
#: fact about the suite itself (it produced nothing, it lost bytes in extraction, it
#: contradicted the contract, it raised in its own frame, it asserted an anchor nothing
#: declares), and none of them becomes less true because a decision named something else.
OWN_ARTIFACT_FROM_TESTS_PASS_ROW = "tests_pass_row"


def own_artifact_signal(failure_evidence: Any) -> str | None:
    """WHICH signal produced an ``OWN_ARTIFACT`` read, or ``None`` (#1054).

    The classifier below answers "where is the defect"; this answers "on what evidence",
    which is what a caller needs before it may weigh that read against anything else.
    Same order, one source — a second copy of the order would drift from the answer it
    is meant to explain.
    """
    if classify_failure_locus(failure_evidence) != FailureLocus.OWN_ARTIFACT:
        return None
    evidence = failure_evidence if isinstance(failure_evidence, dict) else {}
    if isinstance(evidence.get("emission_failure"), dict):
        return "emission_failure"
    if evidence.get("extraction_loss") is True:
        return "extraction_loss"
    if criteria_passing_on_head(evidence):
        return CRITERIA_PASS_ON_HEAD_KEY
    checks = [
        row
        for row in (evidence.get("validation_result") or {}).get("checks") or []
        if isinstance(row, dict)
    ]
    if any(_own_artifact_row(row) for row in checks):
        return "contract_contradicted"
    if absent_anchor_cases(evidence):
        return "absent_anchor"
    if _locus_from_scaffold_classification(evidence) is not None:
        return "scaffold_classification"
    return OWN_ARTIFACT_FROM_TESTS_PASS_ROW


def classify_failure_locus(failure_evidence: Any) -> str:
    """Deterministic failure-locus classification from evidence alone (#568).

    Conservative by design (the test-gaming guard): only explicit machine
    signals produce ``OWN_ARTIFACT``; ambiguity returns ``UNKNOWN``, which
    routes to the default (dev) repair chain — never toward a qa re-author
    that could "fix" an app bug by rewriting the tests.
    """
    if not isinstance(failure_evidence, dict):
        return FailureLocus.UNKNOWN

    # Zero-extraction marker (#566): the task produced no artifact at all.
    if isinstance(failure_evidence.get("emission_failure"), dict):
        return FailureLocus.OWN_ARTIFACT

    # #431: partial extraction loss — the emission never arrived whole, so the
    # defect belongs to the producing task's own re-emission (with #528's
    # parser fixes, a re-emit can succeed), NEVER to behavioral repair of the
    # subject: repairing app source against evidence derived from a truncated
    # artifact is exactly the budget burn this flag exists to stop.
    if failure_evidence.get("extraction_loss") is True:
        return FailureLocus.OWN_ARTIFACT

    # SIP-0109 §24do (#2933): a criterion's test passes on the head, the product before this
    # run's work, so the test can't tell the work from its absence. Safe from the test-gaming
    # guard: the reading is the test's run on a tree without the app's change, never the app's
    # verdict, so no app defect can produce it.
    if criteria_passing_on_head(failure_evidence):
        return FailureLocus.OWN_ARTIFACT

    validation_result = failure_evidence.get("validation_result") or {}
    checks = [row for row in validation_result.get("checks") or [] if isinstance(row, dict)]
    # Own-artifact signals scan FIRST, regardless of row order (#629 D4): when the
    # suite both contradicts the contract AND fails, repairing the app against a
    # contract-contradicting suite is exactly the pf-54 budget burn — the
    # tests_pass row must not route to the dev chain before these are consulted.
    if any(_own_artifact_row(row) for row in checks):
        return FailureLocus.OWN_ARTIFACT
    # #1123: a failing case that could not find an anchor NO view declares is a qa-side
    # defect no application can satisfy — read from the suite's source (the anchor row's
    # unknown_anchors, #668) and only then matched to the runner's failing case, so the
    # verdict alone never routes.
    if absent_anchor_cases(failure_evidence):
        return FailureLocus.OWN_ARTIFACT
    scaffold_locus = _locus_from_scaffold_classification(failure_evidence)
    if scaffold_locus is not None:
        return scaffold_locus
    for row in checks:
        if row.get("check") == "tests_pass" and row.get("passed") is False:
            locus = _locus_from_tests_pass_row(row)
            if locus is not None:
                return locus
    return FailureLocus.UNKNOWN


def failing_cases_from_evidence(failure_evidence: Any) -> list[dict[str, Any]]:
    """The runner's failing cases on the failed task's ``tests_pass`` row(s), in order."""
    if not isinstance(failure_evidence, dict):
        return []
    rows = (failure_evidence.get("validation_result") or {}).get("checks") or []
    return [
        case
        for row in rows
        if isinstance(row, dict) and row.get("check") == "tests_pass"
        for case in row.get("failing_cases") or []
        if isinstance(case, dict)
    ]


def failing_case_lines(cases: list[dict[str, Any]]) -> list[str]:
    r"""One brief line per failing case: ``\`file:line\` › title — message``.

    Shared because two prompts render the same fact — the qa repair's brief (#1123) and the
    re-dispatch's retained cases (#1260) — and a case formatted two ways is a case a reader
    cannot match across the two suites.
    """
    lines = []
    for case in cases:
        # The line the case FAILED on where the evidence carries it (1.8.2 item 6), else the
        # runner's own line — for vitest the test's declaration, not its failing assertion.
        at = case.get("failing_line") or case.get("line")
        where = str(case.get("file", "")) + (f":{at}" if at else "")
        title = str(case.get("title") or "") or "(suite-level)"
        message = f" — {case['message']}" if case.get("message") else ""
        lines.append(f"`{where}` › {title}{message}")
    return lines


_TESTID_IN_MESSAGE = re.compile(r"""data-testid=["']([^"']+)["']""")


def absent_anchor_cases(failure_evidence: Any) -> list[dict[str, Any]]:
    """The runner's failing cases whose message names an anchor no view declares (#1123).

    Two rows meet: the ``dom_anchor_queries`` row (#668) banks ``unknown_anchors`` off the
    suite's own bytes; the ``tests_pass`` row carries ``failing_cases`` from the runner.
    A case that says ``Unable to find an element by: [data-testid="x"]`` for an ``x`` in
    that set asserts a surface the manifest never promised — the suite's defect, never
    the view's. A declared anchor the view failed to render stays the dev chain's.
    """
    if not isinstance(failure_evidence, dict):
        return []
    rows = [
        r
        for r in (failure_evidence.get("validation_result") or {}).get("checks") or []
        if isinstance(r, dict)
    ]
    unknown: set[str] = set()
    for row in rows:
        if row.get("check") == f"acceptance:{CHECK_DOM_ANCHOR_QUERIES}":
            unknown.update(str(a) for a in (row.get("actual") or {}).get("unknown_anchors") or [])
    if not unknown:
        return []
    cases: list[dict[str, Any]] = []
    for row in rows:
        if row.get("check") != "tests_pass" or row.get("passed") is not False:
            continue
        for case in row.get("failing_cases") or []:
            if not isinstance(case, dict):
                continue
            named = set(_TESTID_IN_MESSAGE.findall(str(case.get("message") or "")))
            if named & unknown:
                cases.append({**case, "absent_anchors": sorted(named & unknown)})
    return cases


def _own_artifact_row(row: dict[str, Any]) -> bool:
    """A check row that names the task's OWN emission as the defect (#568's own-artifact
    signals), each safe from the test-gaming guard because none is the app's verdict."""
    check = row.get("check")
    if check == "expected_artifacts" and row.get("passed") is False:
        # The task's own named output files are missing from its emission.
        return True
    # #629: the frozen contract says the suite's own assertions are wrong (status pinned
    # by a probe, asserted differently — or a pinned path requested through an undeclared
    # prefix). #1153: the manifest says the suite's own literal cannot be the declared
    # kind. Both safe from the test-gaming guard: the signal comes from a declaration, not
    # from the app failing the suite — for qa.test, OWN_ARTIFACT = the qa role re-authors.
    if check in _DECLARATION_OWNED_SUITE_CHECKS and row.get("passed") is False:
        return True
    # #988: the suite never invoked the application — it mocked the route module, or
    # replaced the fetch seam and imported no route at all (#915), or hid the entrypoint
    # behind an ImportError stub and tested the reconstruction (#276). Such a suite's
    # verdict on the app carries no information about the app, so routing its failure to
    # the dev chain spends the repair budget rewriting working code against evidence
    # produced by a test of itself. The pre-V7 shakedown did exactly that and exhausted
    # its attempts; roll 6's delivered app passed a hand boot audit while the cycle
    # rejected it. Structural — read off the suite's own source — so it cannot be
    # produced BY an app defect.
    # #1022 joins them at the emission seam: the suite fetched a live server or invoked
    # nothing of the application — read off its bytes against the stack's declaration.
    if check in _STRUCTURAL_SUITE_CHECKS and row.get("passed") is False:
        return True
    # #1130: the runner says the suite raised in its own frame before any application
    # code ran (a NameError in the test module, an argument-binding TypeError at a call
    # into the harness) and the stack says the file is the qa role's. 1.6.5 roll 3
    # carried exactly this — three tests dying on ``TestClient.delete(json=…)`` — and
    # every repair went to backend/routes.py because an executed pytest exit 1 reads as
    # "the app failed the suite". A machine fact about where the exception was raised,
    # not the app's verdict.
    return check == "tests_pass" and bool(_qa_owned_defects(row))


def _qa_owned_defects(tests_pass_row: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        d
        for d in tests_pass_row.get("suite_defects") or []
        if isinstance(d, dict) and d.get("qa_owned") is True
    ]


def qa_owned_suite_defects(failure_evidence: Any) -> list[dict[str, Any]]:
    """The suite's own-frame failures the stack attributes to the qa role (#1130).

    Read from the ``tests_pass`` rows the runner built (``failed_tests_pass_row``); each
    entry is ``{file, title, line, exception, message, qa_owned}``. The repair router
    targets their files; the classifier routes on their presence.
    """
    if not isinstance(failure_evidence, dict):
        return []
    rows = (failure_evidence.get("validation_result") or {}).get("checks") or []
    return [
        d
        for row in rows
        if isinstance(row, dict) and row.get("check") == "tests_pass"
        for d in _qa_owned_defects(row)
    ]


def _locus_from_scaffold_classification(failure_evidence: dict[str, Any]) -> str | None:
    """SIP-0104 P5: the scaffold classification is finer than tests_pass semantics —
    consulted first when present. app_contract wins over fill (the shell's frozen
    assertion says the APP violated the contract; repairing the app is the §5 route and
    the conservative direction); all-fill routes to the fill author. The generator
    (scaffold_invalid) and infrastructure classes deliberately return None — neither is
    an LLM-repairable locus, so the legacy signals (or UNKNOWN) decide."""
    summary = failure_evidence.get("scaffold_evidence")
    if not isinstance(summary, dict):
        return None

    classes = summary.get("failure_classes") or {}
    if classes.get(CLASS_APP_CONTRACT):
        return FailureLocus.SUBJECT
    if (
        classes.get(CLASS_FILL)
        and not classes.get(CLASS_SCAFFOLD_INVALID)
        and not classes.get(CLASS_INFRASTRUCTURE)
    ):
        return FailureLocus.OWN_ARTIFACT
    return None


def _locus_from_tests_pass_row(row: dict[str, Any]) -> str | None:
    """Locus signal from a failed ``tests_pass`` row, or None (keep scanning).

    #626: prefer the runner's OWN suite-health verdict (test_runner owns
    test-framework knowledge; vitest cannot express suite-broken through exit
    codes, so pytest exit semantics misrouted every frontend suite defect to
    the dev chain — pf-53). Absent/None falls back to the legacy pytest
    exit-code table.

    #665: the verdict is read BEFORE the executed guard. A suite that never
    ran because it does not exist (zero collectable files) is the producing
    role's own artifact, but the old executed gate skipped every own-artifact
    signal for exactly that case — fay-13's missing suite (executed:false,
    exit -1) fell to UNKNOWN and five dev-chain repairs churned on files only
    the qa role could author.
    """
    suite_broken = row.get("suite_broken")
    if suite_broken is True:
        return FailureLocus.OWN_ARTIFACT
    if not row.get("executed"):
        # Every other never-executed case (env/runner errors, timeouts,
        # legacy rows with no verdict) stays ambiguous → dev chain.
        return None
    if suite_broken is False:
        return FailureLocus.SUBJECT
    exit_code = row.get("exit_code")
    if exit_code in _SUITE_DEFECT_EXIT_CODES:
        return FailureLocus.OWN_ARTIFACT
    if exit_code == 1:
        return FailureLocus.SUBJECT
    return None


def compose_failure_trigger(
    envelope: TaskEnvelope,
    failure_evidence: dict[str, Any],
) -> str:
    """Issue #114: compose the plan_delta `trigger` string.

    When the failure traces to a blocking typed-acceptance check trip
    (an evaluation row with check prefix ``acceptance:``, severity
    ``error``, and ``passed: False``), emit the extended shape
    ``typed_check_failed:<task_type>:<task_index>:<check_index>`` so
    the SIP-0092 gate evaluator can attribute corrections to specific
    check failures without re-deriving them from prose.

    Otherwise returns the legacy shape ``task_failure:<task_type>``
    (e.g. development.develop returned no valid code, RabbitMQ
    timeout, JSON parse error — none of which are typed-check trips).
    Both shapes coexist and consumers must handle both.
    """
    legacy = f"task_failure:{envelope.task_type}"
    validation_result = failure_evidence.get("validation_result") or {}
    checks = validation_result.get("checks") or []
    for row in checks:
        if not isinstance(row, dict):
            continue
        check_name = row.get("check", "")
        if not isinstance(check_name, str) or not check_name.startswith("acceptance:"):
            continue
        if row.get("passed", True):
            continue
        if row.get("severity") != "error":
            continue
        task_index = row.get("task_index")
        check_index = row.get("check_index")
        if task_index is None or check_index is None:
            # Identity fields missing (legacy data, monolithic flow).
            # Fall back to legacy shape rather than emit a malformed
            # trigger downstream consumers would have to special-case.
            continue
        return f"typed_check_failed:{envelope.task_type}:{task_index}:{check_index}"
    return legacy
