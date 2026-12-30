#!/usr/bin/env python3
"""Verification-set driver — ONE roll per invocation, facts only.

Promoted from the session scratchpad that drove the 1.6.3 and 1.6.4 sets (sixteen
counted rolls and three shakeouts), with the two defects those sets recorded against it
fixed and its assumptions moved out of the code:

* **No fixed parameters in the code.** Project, squad, request profile, overrides, the
  frozen deploy's identity, the gate constant and the launch notes all come from a
  set-config YAML (``--set``) — the pre-registration's §1 table as data, committed
  beside the pre-registration it belongs to. The scratchpad copies carried them as
  constants and were hand-edited per set.
* **The stack is a fact of the cycle, not of the driver.** It is derived from the
  request profile's defaults and the overrides, and the P0 static checks dispatch on
  it. A stack with no registered P0 check is refused loudly, never silently passed
  (the #818 rule). The scratchpad opened ``lib/models.ts`` unconditionally.
* **The log window is UTC-explicit.** ``docker logs --since`` read the wrong window
  because the timestamp carried no zone (1.6.4 record §4, "instrument defect").
* **Every readout is read by its REASON, never by a count (#1276, 1.7.1 record §7).**
  A prediction reads "exercised" or "falsified" off rows whose reason is not the one it
  names otherwise: React roll 5's "1 kind-gate rejection" was ``assertion_kinds_match``
  failing with ``file_not_found``, and Next.js roll 1's "unverifiable, toolchain absent"
  was an absent *file*. Three of the 1.7.1 readouts were misread this way. So a readout
  is a ``{reason: count}`` map, non-execution is reported beside failure (#1261 arrived as
  skipped rows), and an emission fact is read from the emission — the producing agent's
  own ``emission shape:`` line — not from a downstream token.

Deliberately not a loop over a set: §5.1's *reset* rule requires someone to NOTICE a new
harness-attributable failure, so everything mechanical is automated and the scoring
decision — counted / void / reset — is left at the roll boundary, where a reader is. It
does not judge: it collects what happened and renders it; the pre-registration says
what those facts mean.

Usage:
    .venv/bin/python scripts/dev/verification_set_driver.py preflight --set <yaml>
    .venv/bin/python scripts/dev/verification_set_driver.py shakeout  --set <yaml> [--dry-run]
    .venv/bin/python scripts/dev/verification_set_driver.py roll      --set <yaml> --roll N [--dry-run]

``shakeout`` is NON-COUNTING by declaration: it records the deploy's identity instead of
asserting it (first cycle on new images — nothing to hold to yet). ``roll`` asserts the
frozen image ids, pins HEAD on roll 1 and holds it, and asserts the config hash.

The procedure around this script — the shakeout loop and its exit rule, what a diagnostic
must be, how a launch survives the session, how a dead driver is re-attached — is
``docs/plans/verification-sets/README.md``.
"""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import functools
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))  # the rows' reader sits beside this script
from loaded_check_rows import rows_at  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
#: Where a set's records go, relative to the main checkout (``main_checkout``). A config's
#: ``records_dir`` must sit under it.
RECORDS_ROOT = PurePosixPath("var", "verification_sets")
#: Where every set config lives, and where a config's ``compare_with`` names its pair.
SET_CONFIG_DIR = REPO / "docs" / "plans" / "verification-sets"
SQUADOPS = str(REPO / ".venv" / "bin" / "squadops")
PYTHON = str(REPO / ".venv" / "bin" / "python")

#: docker-compose service names (fixed by docker-compose.yml; CLAUDE.md forbids renaming).
AGENT_SERVICES = ("max", "neo", "nat", "bob", "eve", "data")
DEPLOY_SERVICES = ("runtime-api", *AGENT_SERVICES)
#: The Solo arm's one container (SIP-0108 §10i, the 1.8.1 window). Not a deploy service: a
#: squad deploy has no `han`, and a set that does not name it is not asked about it. A set
#: names it by pinning its image id or probing it, and only then is it read and required up.
SOLO_SERVICES = ("han",)
#: The platform's own containers a set reads only when it names them: the 2.4 line's loaded checks
#: run in the sandbox service (the scenario runner, #2414, #2451, #2464) and the console (#2412).
#: Not squad containers, so a set that probes none of them is not asked about them.
PLATFORM_SERVICES = ("sandbox-service", "console")
KNOWN_SERVICES = (*DEPLOY_SERVICES, *SOLO_SERVICES, *PLATFORM_SERVICES)
POSTGRES_CONTAINER = "squadops-postgres"
RUNTIME_API_CONTAINER = "squadops-runtime-api"

#: The ``execution_overrides`` key a fault-injected cycle declares (#1251). Kept as a
#: literal here rather than imported: the driver runs from its own checkout and must be able
#: to refuse a counting roll even against a deploy whose framework predates the module.
FAULT_DECLARATION_KEY = "fault_injection"


# ---------------------------------------------------------------------------
# The evidence vocabulary — three states for every registered record field (#1445)
# ---------------------------------------------------------------------------
#
# A record field used to be a value or an absence, and the 1.7.4 record §9 says why that is
# not enough: a readout that cannot tell "did not happen" from "could not be asked" is not
# evidence. Three findings on that line were the same defect in different clothes — a probe
# that could not run recorded like one that answered (#1425), a field labelled in units it
# did not count (#1431), and a handoff readout that read empty on every roll because its
# producer is structurally silent on a clean roll. So every registered field carries one of:
#
#   observed(value)    the condition was asked and answered;
#   asked_none         the condition was asked and was absent or zero;
#   unaskable(reason)  the producer could not ask it on this roll, with the structural reason.
#
# ``EVIDENCE_FIELDS`` is the schema property the pre-registration cites: per field, the
# conditions under which its producer is silent, each mapped to its reason. ``render``
# prints the three states differently and never folds ``unaskable`` into a zero or a count.

#: The three states, as the record spells them.
OBSERVED = "observed"
ASKED_NONE = "asked_none"
UNASKABLE = "unaskable"
EVIDENCE_STATES = (OBSERVED, ASKED_NONE, UNASKABLE)


@dataclass(frozen=True)
class Evidence:
    """One record field in the three-state vocabulary.

    ``declared`` is False when the state was INFERRED off a bare pre-#1445 value (a stored
    1.7.4 record, or a test fixture): a non-empty bare value was necessarily asked and
    answered, but an empty one cannot say whether it was asked — ``render`` names the
    inference rather than letting it read as a declaration.
    """

    state: str
    value: Any = None
    reason: str | None = None
    declared: bool = True

    @classmethod
    def observed(cls, value: Any) -> Evidence:
        return cls(OBSERVED, value=value)

    @classmethod
    def asked_none(cls, value: Any = None) -> Evidence:
        """``value`` is the field's own empty shape (``[]``, ``{}``, ``0``) so a consumer
        that needs a typed empty gets one."""
        return cls(ASKED_NONE, value=value)

    @classmethod
    def unaskable(cls, reason: str) -> Evidence:
        return cls(UNASKABLE, reason=reason)

    @classmethod
    def of(cls, value: Any, unaskable_reason: str | None = None) -> Evidence:
        """The state a producer's output is in: ``unaskable`` when a structural condition
        fired, else ``observed`` / ``asked_none`` by whether the value answers anything."""
        if unaskable_reason:
            return cls.unaskable(unaskable_reason)
        return cls.asked_none(value) if is_none_answer(value) else cls.observed(value)

    def record(self) -> dict:
        """The fixed dict shape the JSON record carries."""
        if self.state == UNASKABLE:
            return {"state": UNASKABLE, "reason": self.reason}
        return {"state": self.state, "value": self.value}

    @classmethod
    def read(cls, obj: Any) -> Evidence:
        """A record field back into the vocabulary — legacy-tolerant (see ``declared``)."""
        if (
            isinstance(obj, dict)
            and obj.get("state") in EVIDENCE_STATES
            and set(obj) <= {"state", "value", "reason"}
        ):
            return cls(obj["state"], value=obj.get("value"), reason=obj.get("reason"))
        return cls(
            ASKED_NONE if is_none_answer(obj) else OBSERVED,
            value=obj,
            declared=False,
        )

    def value_or(self, default: Any) -> Any:
        """The answer, or ``default`` when there is none to read (unaskable, or a legacy
        field that was missing)."""
        if self.state == UNASKABLE or self.value is None:
            return default
        return self.value


def is_none_answer(value: Any) -> bool:
    """Whether a produced value answers nothing: empty, zero, or a mapping whose every
    value answers nothing (``{"failed": {}, "skipped": {}}``, ``{"overruns": 0, ...}``)."""
    if value is None or value is False:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value == 0
    if isinstance(value, (str, list, tuple, set)):
        return len(value) == 0
    if isinstance(value, dict):
        return all(is_none_answer(v) for v in value.values())
    return False


#: Every structural reason a producer can be silent, keyed by the condition name a field
#: registers. A condition may carry a ``:<detail>`` suffix (``check_never_evaluated:foo``);
#: the reason is looked up on the prefix and formatted with the detail.
UNASKABLE_REASONS: dict[str, str] = {
    "no_implementation_run": "no implementation run — nothing was built to read",
    "runtime_window_empty": (
        "the runtime-api log window read no lines at all — an instrument window defect "
        "(1.6.4 record §4), not a quiet loop"
    ),
    "no_correction_round": (
        "no correction round — the line is emitted only on the patch path, so a clean roll "
        "cannot produce it"
    ),
    "no_emission_shape_lines": (
        "the agent log windows carried no `emission shape:` line — the fact is read where the "
        "emission happens (#1276) and the window read none"
    ),
    "no_emission_retry_aimed": (
        "no emission retry was aimed in the window (#1372) — the appendix question presupposes "
        "a retry"
    ),
    # The Prefect fallback (1.9.0 plan §3.3): the agents' window was read from Prefect's stored
    # log because a rebuild had recreated a container since the cycle ran. Two kinds of line
    # never reach that log, measured against docker on the #1697 verification's redelivery re-run.
    "agent_lines_from_prefect": (
        "the agents' window was read from Prefect's stored log (a container was recreated since "
        "the cycle ran), which never carries the entrypoint's redelivery refusal — it is logged "
        "outside any task, so the forwarder has no run to attach it to"
    ),
    "process_death_fault_from_prefect": (
        "the agents' window was read from Prefect's stored log, and a declared fault ends its "
        "process as it logs (`qa_repair_process_killed`): its APPLIED line is written as the "
        "process dies, before the forwarder flushes, so the log holds no record of it"
    ),
    "no_correction_decision_stored": (
        "no correction_decision.md stored — the claim is read from the decision itself (#968)"
    ),
    "no_fill_merge_artifact": "no fill_merge_evidence.json stored for the run (#999)",
    "no_test_report_stored": (
        "no test_report.md stored for the run — which suites the runner collected is read from "
        "the report the qa handler writes (#1540)"
    ),
    "no_qa_scaffold_suite": (
        "no qa-authored suite stored under __tests__/scaffold/ — the fill layer's rejections "
        "are read from the suite text"
    ),
    "no_typed_check_evaluation_stored": (
        "no typed_check_evaluation_*.json stored for the run (#114)"
    ),
    "every_retest_round_repeated": (
        "every retested round's index was dispatched more than once (#1697), so no round's "
        "retest could be joined to its own repair; the set-aside rounds are in "
        "unjoinable_retest_rounds"
    ),
    "retest_round_index_repeated": (
        "a repair or retest id was dispatched more than once in the run (#1697), so a round's "
        "retest cannot be joined to its own repair by index; those rounds are listed in "
        "unjoinable_retest_rounds and the run's totals are not reported partial"
    ),
    "no_patch_retest_stored": (
        "no retest report joined to a repair was stored — the readout reads what a patch's "
        "retest ran, so a roll that never retested a patch cannot answer (1.8.2 item 1)"
    ),
    "no_pre_patch_run_executed": (
        "no retested round had a report from before its patch in which tests executed — a "
        "regression is a test that passed before and fails after, and nothing ran before"
    ),
    "check_never_evaluated": (
        "no row of `{detail}` was evaluated on the run — a stack- or content-conditional check "
        "that had nothing to look at"
    ),
    "filtered_at_typed_check_seam": (
        "filtered at the typed-check seam — the framework's required_files row is not an "
        "`acceptance:` row and never reaches the artifact "
        "(handlers/cycle/validation.py:250–254, #114)"
    ),
    "logged_in_the_agent_container": (
        "the line is logged in the qa agent's container (handlers/cycle/qa_test.py:1546), "
        "never in the runtime-api window this field reads — the stored fact is "
        "loop_texture.fill_merge_evidence[].self_eval_fills (#1445 finding)"
    ),
    "cycle_predates_code_lineage": (
        "the cycle record carries no framework version — it was created before #80 or on a "
        "deploy without migration 1040, so neither the version nor the commit was stamped"
    ),
    "no_attempt_stamp": (
        "the banked artifacts carry no attempt marker (a pre-#1436 record), so two failed "
        "attempts of one task cannot be told from one attempt that banked two files — the "
        "emission count is not derivable and the ARTIFACT count is reported instead (#1436)"
    ),
    "probe_could_not_run": (
        "the probe could not run ({detail}) — an unasked question, not an answer (#1425)"
    ),
    "no_repair_revision_form_line": (
        "no `repair_revision_form` line in the agents' windows — a repair handler logs one per "
        "repair (SIP-0107 §46a), so either no repair was dispatched or the deployed image "
        "predates the instrument"
    ),
    # 1.8.2 deploy A (pre-registration §3c, §3f): a pass and a qa re-take log their form under
    # their own markers, so neither counts as a repair in §46a's per-cell count.
    "no_self_eval_revision_form_line": (
        "no `self_eval_revision_form` line in the agents' windows — a self-evaluation pass logs "
        "one when it is offered the edit form (SIP-0086 §12a change 3), so either no pass was "
        "offered it (none ran, or the task's shape declines edits) or the deployed image "
        "predates the instrument"
    ),
    "no_qa_retake_revision_form_line": (
        "no `qa_retake_revision_form` line in the agents' windows — a qa re-take after a "
        "refunded repair logs one when it is offered the edit form (SIP-0086 §12a change 3), so "
        "either no re-take ran or the deployed image predates the instrument"
    ),
}

#: The conditions common to every readout parsed off the runtime-api window's patch path.
_PATCH_PATH = ("runtime_window_empty", "no_correction_round")
_AGENT_WINDOW = ("no_emission_shape_lines",)
_STORED_EVALUATIONS = ("no_implementation_run", "no_typed_check_evaluation_stored")

#: THE REGISTRY: record field (dotted path) → the conditions under which its producer is
#: structurally silent, in the order they are tested. A field with no conditions is always
#: askable and reads ``observed`` or ``asked_none``. ``loaded_checks.*`` covers every probe
#: the set config declares. A field in the record's evidence groups that is not registered
#: here fails the wiring test — the registry is the schema, not a summary of it.
EVIDENCE_FIELDS: dict[str, tuple[str, ...]] = {
    # collect(): stored artifacts of the implementation run
    "correction_rounds": ("no_implementation_run",),
    "correction_decisions_stored": ("no_implementation_run",),
    "failed_emission_artifacts_banked": ("no_implementation_run",),
    "failed_emissions_banked": ("no_implementation_run", "no_attempt_stamp"),
    # loop_texture: the runtime-api window, patch path
    "loop_texture.narrowed_targets": _PATCH_PATH,
    "loop_texture.language_fallbacks": _PATCH_PATH,
    "loop_texture.fill_targets": _PATCH_PATH,
    "loop_texture.refused_patches": _PATCH_PATH,
    "loop_texture.patch_verifications": _PATCH_PATH,
    "loop_texture.applied_patches": _PATCH_PATH,
    "loop_texture.retests": _PATCH_PATH,
    "loop_texture.plan_defect_terminations": _PATCH_PATH,
    "loop_texture.plan_defect_after_zero_applied": _PATCH_PATH,
    "loop_texture.refused_rounds_not_counted": _PATCH_PATH,
    "loop_texture.required_files_declared": _PATCH_PATH,
    "loop_texture.framework_rows_rederived": _PATCH_PATH,
    "loop_texture.candidate_identities": _PATCH_PATH,
    "loop_texture.analyzer_claims_dropped": _PATCH_PATH,
    "loop_texture.analyzer_claims_refuted": _PATCH_PATH,
    "loop_texture.unjoinable_refutations": _PATCH_PATH,
    "loop_texture.refunded_rounds": _PATCH_PATH,
    "loop_texture.evidence_superseded": _PATCH_PATH,
    "loop_texture.progress_kept": _PATCH_PATH,
    # 1.8.2 item 15: any roll can hit the bound, so only an empty window leaves it unasked.
    "loop_texture.task_timeouts": ("runtime_window_empty",),
    # SIP-0096 §17a change 5: a dispute is adjudicated inside a correction round.
    "loop_texture.contested_rows": _PATCH_PATH,
    "loop_texture.qa_owned_routed": _PATCH_PATH,
    "loop_texture.own_artifact_locus": _PATCH_PATH,
    "loop_texture.absent_anchor_routed": _PATCH_PATH,
    "loop_texture.repair_brief_case_counts": _PATCH_PATH,
    "loop_texture.decided_by_agent": _PATCH_PATH,
    "loop_texture.unverifiable_by_reason": _PATCH_PATH,
    "loop_texture.no_execution_by_skip_reason": _PATCH_PATH,
    "loop_texture.no_execution_on_passed_verifications": _PATCH_PATH,
    # loop_texture: the runtime-api window, emission path (any roll)
    "loop_texture.emission_retries": ("runtime_window_empty",),
    # A producer that has never been able to answer: the qa handler logs this line in its
    # own container and the field reads the runtime-api's window. Found by this migration.
    "loop_texture.self_eval_fill_merges": ("logged_in_the_agent_container",),
    # loop_texture: the agents' windows
    "loop_texture.emissions_logged": (),
    "loop_texture.contentless_emissions": _AGENT_WINDOW,
    "loop_texture.contentless_by_handler": _AGENT_WINDOW,
    "loop_texture.empty_repair_emissions": _AGENT_WINDOW,
    "loop_texture.emission_tokens_by_handler": _AGENT_WINDOW,
    "loop_texture.placeholder_strips": _AGENT_WINDOW,
    "loop_texture.faults_applied": (*_AGENT_WINDOW, "process_death_fault_from_prefect"),
    # 1.8.2 plan §4.1: `compile-loop`'s passes and `redelivery`'s refusal, in the agents' logs.
    "loop_texture.self_eval_passes": _AGENT_WINDOW,
    "loop_texture.redelivered_refusals": (*_AGENT_WINDOW, "agent_lines_from_prefect"),
    "loop_texture.retried_with_fact": (*_AGENT_WINDOW, "no_emission_retry_aimed"),
    "loop_texture.retried_blind": (*_AGENT_WINDOW, "no_emission_retry_aimed"),
    "loop_texture.repair_revision_forms": (
        *_AGENT_WINDOW,
        "no_correction_round",
        "no_repair_revision_form_line",
    ),
    "loop_texture.self_eval_revision_forms": (*_AGENT_WINDOW, "no_self_eval_revision_form_line"),
    "loop_texture.qa_retake_revision_forms": (*_AGENT_WINDOW, "no_qa_retake_revision_form_line"),
    # #1724: a re-take's verification (its suite line and its stored evaluation), and each
    # self-evaluation pass that wrote a whole file.
    "loop_texture.retake_verifications": (*_AGENT_WINDOW, "no_qa_retake_revision_form_line"),
    "loop_texture.self_eval_file_emissions": _AGENT_WINDOW,
    # loop_texture: the Prefect server's window (its filter keeps only overrun lines, so an
    # empty window is a quiet one)
    "loop_texture.prefect_loop_overruns": (),
    # loop_texture: the artifact vault
    "loop_texture.decision_inherited_claims": (
        "no_implementation_run",
        "no_correction_decision_stored",
    ),
    "loop_texture.fill_rejections": ("no_implementation_run", "no_qa_scaffold_suite"),
    "loop_texture.fill_merge_evidence": ("no_implementation_run", "no_fill_merge_artifact"),
    "loop_texture.uncollected_suites": ("no_implementation_run", "no_test_report_stored"),
    # 1.8.2 item 1: where a retested patch still fails, read from the vault.
    "loop_texture.retest_rounds": (
        "no_implementation_run",
        "every_retest_round_repeated",
        "no_patch_retest_stored",
    ),
    # #1697: a round whose index repeated is set aside, never joined; the run's totals would
    # then be partial, and a partial total read as the whole is the defect this names.
    "loop_texture.retest_failures_in_edited_region": (
        "no_implementation_run",
        "retest_round_index_repeated",
        "no_patch_retest_stored",
    ),
    "loop_texture.retest_failures_outside": (
        "no_implementation_run",
        "retest_round_index_repeated",
        "no_patch_retest_stored",
    ),
    "loop_texture.retest_regressions": (
        "no_implementation_run",
        "retest_round_index_repeated",
        "no_patch_retest_stored",
        "no_pre_patch_run_executed",
    ),
    "loop_texture.unjoinable_retest_rounds": ("no_implementation_run",),
    "loop_texture.repeated_round_ids": ("runtime_window_empty",),
    "loop_texture.stored_under_placeholder": ("no_implementation_run",),
    # typed_checks: the stored evaluation artifacts
    "typed_checks.by_check": _STORED_EVALUATIONS,
    "typed_checks.checks_by_environment": _STORED_EVALUATIONS,
    "typed_checks.stale_evaluations": _STORED_EVALUATIONS,
    "typed_checks.assertion_kinds_match_rows": (
        *_STORED_EVALUATIONS,
        "check_never_evaluated:assertion_kinds_match",
    ),
    "typed_checks.additive_containment_rows": (
        *_STORED_EVALUATIONS,
        "check_never_evaluated:additive_containment",
    ),
    "typed_checks.dom_anchor_queries_rows": (
        *_STORED_EVALUATIONS,
        "check_never_evaluated:dom_anchor_queries",
    ),
    "typed_checks.container_packaging_rows": (
        *_STORED_EVALUATIONS,
        "check_never_evaluated:container_packaging",
    ),
    "typed_checks.undefined_names_rows": (
        *_STORED_EVALUATIONS,
        "check_never_evaluated:undefined_names",
    ),
    # H1's first source: the framework row in the typed-check artifact, which the seam
    # filters out by design — on every roll, not only clean ones.
    "typed_checks.required_files_rows": ("no_implementation_run", "filtered_at_typed_check_seam"),
    # deploy identity: one entry per probe the set config declares
    "loaded_checks.*": ("probe_could_not_run",),
    # #80: the code and configuration the cycle record says created the cycle — observed on
    # the record, beside the set config's typed `frozen_deploy_commit`. An empty commit on a
    # stamped record is an answer: the image recorded none.
    "lineage.framework_version": ("cycle_predates_code_lineage",),
    "lineage.framework_git_sha": ("cycle_predates_code_lineage",),
    "lineage.request_profile": (),
}

#: The record keys whose members are evidence fields — the wiring test asserts every
#: member of these is registered and every registered field of these is produced.
EVIDENCE_GROUPS = ("loop_texture", "typed_checks", "loaded_checks", "lineage")
#: Record metadata that lives beside evidence fields without being one.
_NOT_EVIDENCE = {"loop_texture.log_window", "loop_texture.log_sources"}


def unaskable_reason(condition: str) -> str:
    name, _, detail = condition.partition(":")
    return UNASKABLE_REASONS[name].format(detail=detail)


def registered_conditions(path: str) -> tuple[str, ...]:
    """The conditions registered for ``path``, honouring the ``group.*`` wildcard."""
    if path in EVIDENCE_FIELDS:
        return EVIDENCE_FIELDS[path]
    group, _, _ = path.rpartition(".")
    return EVIDENCE_FIELDS.get(f"{group}.*", ())


def evidence_for(path: str, value: Any, context: Mapping[str, Any]) -> Evidence:
    """The state of one registered field from its produced value and the roll's context.

    ``context`` maps a condition name to whether it holds; a condition the context does
    not carry (``None``) is one the caller could not derive — the field then reads
    ``observed``/``asked_none`` off its value with ``declared=False``, so a re-render of a
    stored record says which states it inferred rather than declaring them.
    """
    underivable = False
    for condition in registered_conditions(path):
        holds = context.get(condition)
        if holds:
            return Evidence.unaskable(unaskable_reason(condition))
        if holds is None:
            underivable = True
    ev = Evidence.of(value)
    return Evidence(ev.state, value=ev.value, declared=not underivable)


class UnregisteredEvidenceField(KeyError):
    """A collector emitted a field the registry does not describe."""


def with_states(group: str, fields: dict, context: Mapping[str, Any]) -> dict:
    """Every registered field of ``group`` in ``fields`` rewritten into the record shape;
    metadata (``_NOT_EVIDENCE``) passes through untouched.

    An UNREGISTERED field is refused, not defaulted: ``EVIDENCE_FIELDS`` is the schema, and
    a field that quietly reads "always askable" is the #1445 defect wearing the fix's
    clothes — the reader would take its empty value for an answer. Adding a readout means
    stating when its producer is silent, in the same PR.
    """
    out: dict = {}
    for key, value in fields.items():
        path = f"{group}.{key}"
        if path in _NOT_EVIDENCE:
            out[key] = value
            continue
        if path not in EVIDENCE_FIELDS and f"{group}.*" not in EVIDENCE_FIELDS:
            raise UnregisteredEvidenceField(
                f"{path} is not in EVIDENCE_FIELDS — register the conditions under which "
                "its producer is silent (or add it to _NOT_EVIDENCE if it is metadata)"
            )
        out[key] = evidence_for(path, value, context).record()
    return out


def evidence_at(rec: Mapping[str, Any], path: str) -> Evidence | None:
    """The field at a dotted path, in the vocabulary; ``None`` when the record lacks it."""
    node: Any = rec
    for part in path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return None
        node = node[part]
    return Evidence.read(node)


def value_at(rec: Mapping[str, Any], path: str, default: Any = None) -> Any:
    """The answer at a dotted path, or ``default`` when there is none to read."""
    ev = evidence_at(rec, path)
    return default if ev is None else ev.value_or(default)


def registry_table() -> str:
    """``EVIDENCE_FIELDS`` as the markdown table a pre-registration pastes."""
    lines = [
        "| field | unaskable when | reads |",
        "|---|---|---|",
    ]
    for path, conditions in EVIDENCE_FIELDS.items():
        if not conditions:
            lines.append(f"| `{path}` | never — always askable | observed / asked_none |")
            continue
        for condition in conditions:
            lines.append(f"| `{path}` | `{condition}` | {unaskable_reason(condition)} |")
    return "\n".join(lines)


def declared_fault_names(overrides: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The faults a set config declares — the same normalisation the framework applies.

    Duplicated rather than imported for the reason above: the driver must be able to refuse
    a counting roll against a deploy whose framework predates the module. The two are held
    to each other by ``test_the_drivers_fault_normaliser_agrees_with_the_frameworks``, so
    the duplication cannot drift.

    Before this existed, ``preflight`` and the record renderer each iterated the raw override
    value. A single fault arrives from ``--set`` as a *string*, so iterating it yielded its
    characters and the diagnostic's own record named the fault as `_, a, b, e, …` (#1298).
    """
    declared = (overrides or {}).get(FAULT_DECLARATION_KEY)
    if not declared:
        return ()
    if isinstance(declared, str):
        declared = [part for part in (p.strip() for p in declared.split(",")) if part]
    return tuple(str(name) for name in declared)


POLL_S = 30
MAX_WAIT_S = 4 * 60 * 60


# ---------------------------------------------------------------------------
# Set config — the pre-registration's §1 as data
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadedCheck:
    """One "loaded, not built" probe: a named question asked inside one container.

    ``name`` says what the probe ASKS and is what the recorded identity keys on; ``service``
    says where to ask it. A YAML entry whose value is a plain string keeps the older shape,
    where the name is itself the service — every set through 1.7.3 is written that way and
    records byte-identical keys under this class.

    ``expect`` is set on a row read from the tracked file (``scripts/dev/loaded_checks.yaml``),
    whose rows say what only the new code prints: preflight refuses a deploy that answers
    otherwise. A row written in the set file records its answer and asserts nothing.
    """

    name: str
    service: str
    source: str
    expect: str = ""


#: The chain's fault kinds (1.8.2 plan §3.2 item 14). ``cancel`` and ``crash`` are injected by
#: the driver from outside the cycle, once the named task is running. ``hang`` is the
#: framework's own fault, carried on one cycle's ``fault_injection`` override, because a
#: handler that stops answering can only be made from inside the agent.
CHAIN_FAULT_KINDS = ("cancel", "crash", "hang")


@dataclass(frozen=True)
class ChainFault:
    cycle: int
    kind: str
    #: cancel, crash: the fault fires once a task of this type is running in the cycle.
    task_type: str = ""
    #: crash: the agent container killed mid-task.
    service: str = ""
    #: hang: the ``fault_injection`` name that cycle is created with.
    fault: str = ""


@dataclass(frozen=True)
class ChainSpec:
    """A registered chain: K cycles back to back and where each fault goes. Data on the set
    config, never flags: as with the window, a value the operator could change at launch or on
    resume is a value that could change after results exist."""

    cycles: int
    #: How long the chain waits for a quiet box between cycles before it stops. At least the
    #: declared per-task timeout, since a ghost task after a cancel can run that long.
    quiet_timeout_seconds: int
    faults: tuple[ChainFault, ...] = ()

    def fault_for(self, k: int) -> ChainFault | None:
        return next((f for f in self.faults if f.cycle == k), None)


@dataclass(frozen=True)
class SetConfig:
    name: str
    project: str
    squad_profile: str
    request_profile: str
    gate_name: str
    #: Copied verbatim onto every gate approval — NO substitution of any kind (§6).
    gate_notes: str
    #: The only formatting the driver does: ``{roll}`` and ``{n}``.
    launch_notes: str
    shakeout_notes: str
    n_rolls: int
    overrides: dict[str, str] = field(default_factory=dict)
    #: Empty = record, do not assert (a shakeout on a fresh deploy).
    expected_config_hash_prefix: str = ""
    #: The squad-profile snapshot the set is frozen on. A per-agent override (1.6.5 E:
    #: eve's completion budget) moves THIS identity and leaves resolved_config_hash — the
    #: request-profile side — untouched; a set that asserted only the latter would accept
    #: a roll on a different squad configuration.
    expected_squad_snapshot_prefix: str = ""
    frozen_deploy_commit: str = ""
    frozen_image_ids: dict[str, str] = field(default_factory=dict)
    #: #3340: the TensorFold recipe the set is frozen on, by its path under the recipes' directory
    #: (``candidates/qwen27b-nvfp4-parallel2.yaml``). Production's recipes share one image, so
    #: the image ids can't say which configuration served. Empty on a set with no switched engine.
    frozen_engine: str = ""
    #: ``{service: python_source}`` — "loaded, not built": run inside the container and
    #: recorded with the deploy identity (the pre-registration's own list, as data).
    loaded_checks: tuple[LoadedCheck, ...] = ()
    records_dir: str = ""
    pre_registration: str = ""
    #: The comparison arm this set is (SIP-0108 §4.4, §10h): the name a pre-registration's
    #: comparison section pairs by. Empty means the set is not part of a comparison — every
    #: set before 1.8.1 is one arm by construction, and saying so is not the same as
    #: declaring one.
    #:
    #: The arm's IDENTITY is squad profile × request profile × model, which this config
    #: already carries in ``squad_profile`` and ``request_profile``; the declaration names
    #: it so two configs can be compared and so a record says which arm produced it.
    arm: str = ""
    #: The set config of the arm this one is compared against, by file name in the same
    #: directory. Present on exactly one side of a pair: the comparison gate runs from
    #: whichever config names the other, so the check has two configs to read.
    compare_with: str = ""
    #: The comparison window's REGISTERED sample and attempt budget (plan §4.3: six valid pairs
    #: of at most eight attempted), declared on both arm configs and required to agree. Data,
    #: never a CLI flag: a value the operator could change at launch or on resume is a value
    #: that could change after results exist.
    window_pairs: int = 0
    window_max_attempts: int = 0
    #: This config's own file name, so a counterpart named in ``compare_with`` can be checked
    #: against the config actually supplied rather than against "any file that exists" — and
    #: its resolved path, so a supplied file that merely SHARES the canonical basename is
    #: refused rather than admitted while the gate reloads the canonical one (#1645 review).
    source: str = ""
    source_path: str = ""
    #: Why this set's config-hash or snapshot pin equals an earlier line's, when it does (1.8.2
    #: plan §3.2 item 5). A pin carried verbatim from the previous line is how 1.8.1's first
    #: counted roll was refused: #1614 had moved the resolved config and nobody re-read it
    #: (1.8.1 pre-registration rev 5). A value that legitimately did not move is re-read from
    #: the deploy and says so here; the test holds every line from 1.8.2 on to it.
    pins_unmoved_because: str = ""
    #: The chain this set runs (``chain`` command), or None for a set that is not one.
    chain: ChainSpec | None = None

    @property
    def records_path(self) -> Path:
        # var/ is gitignored and user-writable; data/ is the docker volume, owned by root —
        # the first launch died on mkdir there before it created anything. Always the MAIN
        # checkout's var/, never the running checkout's (``main_checkout``); ``load_set_config``
        # has already refused a ``records_dir`` outside it.
        return main_checkout() / (self.records_dir or str(RECORDS_ROOT / self.name))

    @property
    def head_pin(self) -> Path:
        return self.records_path / ".head_pin"


_REQUIRED = (
    "name",
    "project",
    "squad_profile",
    "request_profile",
    "gate_name",
    "gate_notes",
    "launch_notes",
    "shakeout_notes",
    "n_rolls",
)


def records_dir_problem(records_dir: str) -> str | None:
    """Why ``records_dir`` is not a place records may go, or None when it is.

    A relative path strictly under ``var/verification_sets/``, resolved against the main
    checkout. An absolute path, a ``..`` or anywhere else is refused at load, before any
    cycle launches: a record written outside that one home is a record the hygiene sweep
    and the Release attachment never see.
    """
    p = PurePosixPath(records_dir)
    if p.is_absolute() or ".." in p.parts or p.parts[:2] != RECORDS_ROOT.parts or len(p.parts) < 3:
        return (
            f"records_dir {records_dir!r} is not under {RECORDS_ROOT}/ — records are written "
            "only under the main checkout's var/verification_sets/ (1.8.2 plan §3.2 item 8)"
        )
    return None


def parse_chain(path: Path, raw: Any) -> ChainSpec | None:
    """The ``chain`` block as typed data. Shape only; ``chain_problems`` judges the values
    against the set before anything launches."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SystemExit(f"{path}: chain must be a mapping")
    missing = [k for k in ("cycles", "quiet_timeout_seconds") if k not in raw]
    if missing:
        raise SystemExit(f"{path}: chain is missing {', '.join(missing)}")
    faults: list[ChainFault] = []
    for entry in raw.get("faults") or []:
        if not isinstance(entry, dict) or "cycle" not in entry or "kind" not in entry:
            raise SystemExit(f"{path}: every chain fault needs a cycle and a kind: {entry!r}")
        faults.append(
            ChainFault(
                cycle=int(entry["cycle"]),
                kind=str(entry["kind"]),
                task_type=str(entry.get("task_type") or ""),
                service=str(entry.get("service") or ""),
                fault=str(entry.get("fault") or ""),
            )
        )
    return ChainSpec(int(raw["cycles"]), int(raw["quiet_timeout_seconds"]), tuple(faults))


#: The release's loaded checks, one row per change (#1956). A set names the rows its rolls
#: record rather than copying them, so the rows a rebuild is verified by and the rows a roll
#: records are one text.
TRACKED_LOADED_CHECKS = REPO / "scripts" / "dev" / "loaded_checks.yaml"


def tracked_loaded_checks(path: Path, ids: Sequence[str]) -> list[LoadedCheck]:
    """The tracked rows a set names, keyed ``#<id>`` and asked in the row's own container."""
    if not ids:
        return []
    rows = {str(r["id"]): r for r in rows_at(TRACKED_LOADED_CHECKS)}
    unknown = sorted({str(i) for i in ids} - set(rows))
    if unknown:
        raise SystemExit(
            f"{path}: tracked_loaded_checks names rows {unknown} that "
            f"{TRACKED_LOADED_CHECKS} does not hold"
        )
    return [
        LoadedCheck(
            name=f"#{i}",
            service=str(rows[str(i)]["container"]).removeprefix("squadops-"),
            source=str(rows[str(i)]["code"]),
            expect=str(rows[str(i)]["expect"]).strip(),
        )
        for i in ids
    ]


def load_set_config(path: Path) -> SetConfig:
    raw = yaml.safe_load(path.read_text()) or {}
    missing = [k for k in _REQUIRED if k not in raw]
    if missing:
        raise SystemExit(f"{path}: set config is missing {', '.join(missing)}")
    records_dir = str(raw.get("records_dir") or "")
    if records_dir and (problem := records_dir_problem(records_dir)):
        raise SystemExit(f"{path}: {problem}")
    # A list stays a readable list in the YAML and is carried as the comma form the CLI's
    # `--set` can express (#1298); `str(["a"])` produced `"['a']"`, which the framework's
    # guard then refused at cycle create.
    overrides = {
        str(k): (",".join(str(i) for i in v) if isinstance(v, list | tuple) else str(v))
        for k, v in (raw.get("overrides") or {}).items()
    }
    image_ids = {str(k): str(v) for k, v in (raw.get("frozen_image_ids") or {}).items()}
    unknown = sorted(set(image_ids) - set(KNOWN_SERVICES))
    if unknown:
        raise SystemExit(f"{path}: frozen_image_ids names unknown services {unknown}")
    checks: list[LoadedCheck] = []
    for key, value in (raw.get("loaded_checks") or {}).items():
        name = str(key)
        if isinstance(value, dict):
            absent = [k for k in ("service", "source") if k not in value]
            if absent:
                raise SystemExit(f"{path}: loaded_checks[{name}] is missing {', '.join(absent)}")
            checks.append(LoadedCheck(name, str(value["service"]), str(value["source"])))
        else:
            checks.append(LoadedCheck(name, name, str(value)))
    checks.extend(tracked_loaded_checks(path, raw.get("tracked_loaded_checks") or ()))
    unknown_services = sorted({c.service for c in checks} - set(KNOWN_SERVICES))
    if unknown_services:
        raise SystemExit(
            f"{path}: loaded_checks names unknown services {unknown_services} — a probe whose "
            "container does not exist can only ever record an error, and in the deploy identity "
            "that reads exactly like a probe that ran and reported"
        )
    return SetConfig(
        name=str(raw["name"]),
        project=str(raw["project"]),
        squad_profile=str(raw["squad_profile"]),
        request_profile=str(raw["request_profile"]),
        gate_name=str(raw["gate_name"]),
        gate_notes=str(raw["gate_notes"]).strip(),
        launch_notes=str(raw["launch_notes"]).strip(),
        shakeout_notes=str(raw["shakeout_notes"]).strip(),
        n_rolls=int(raw["n_rolls"]),
        overrides=overrides,
        expected_config_hash_prefix=str(raw.get("expected_config_hash_prefix") or ""),
        expected_squad_snapshot_prefix=str(raw.get("expected_squad_snapshot_prefix") or ""),
        frozen_deploy_commit=str(raw.get("frozen_deploy_commit") or ""),
        frozen_image_ids=image_ids,
        frozen_engine=str(raw.get("frozen_engine") or ""),
        loaded_checks=tuple(checks),
        records_dir=records_dir,
        pre_registration=str(raw.get("pre_registration") or ""),
        pins_unmoved_because=str(raw.get("pins_unmoved_because") or "").strip(),
        arm=str(raw.get("arm") or ""),
        compare_with=str(raw.get("compare_with") or ""),
        window_pairs=int(raw.get("window_pairs") or 0),
        window_max_attempts=int(raw.get("window_max_attempts") or 0),
        source=path.name,
        source_path=str(path.resolve()),
        chain=parse_chain(path, raw.get("chain")),
    )


def render_launch_notes(template: str, roll: int, n: int) -> str:
    """``{roll}`` and ``{n}`` only — never ``str.format`` on text that may carry braces."""
    return template.replace("{roll}", str(roll)).replace("{n}", str(n))


# ---------------------------------------------------------------------------
# The stack is the cycle's fact
# ---------------------------------------------------------------------------


def derive_stack(profile_defaults: Mapping[str, Any], overrides: Mapping[str, str]) -> str:
    """``build_profile`` from the overrides, else the request profile's defaults.

    Refuses rather than guesses: a driver that assumed a stack opened ``lib/models.ts``
    on every cycle, which is exactly wrong for stack #1.
    """
    stack = overrides.get("build_profile") or profile_defaults.get("build_profile")
    if not stack:
        raise SystemExit(
            "cannot derive the stack: no build_profile in overrides or profile defaults"
        )
    return str(stack)


def stack_for(cfg: SetConfig) -> str:
    from squadops.contracts.cycle_request_profiles import load_profile

    return derive_stack(load_profile(cfg.request_profile).defaults, cfg.overrides)


# ---------------------------------------------------------------------------
# Shell / evidence helpers
# ---------------------------------------------------------------------------


def sh(cmd: str, check: bool = True) -> str:
    proc = subprocess.run(shlex.split(cmd), capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise SystemExit(f"FAILED: {cmd}\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout.strip()


def main_checkout() -> Path:
    """The main checkout of this repository: ``REPO`` itself, or the one a worktree hangs off.

    The deploy's state lives there whichever checkout runs the driver: its ``data/`` volume
    (``rebuild_and_deploy.sh`` composes from the main checkout) and every set's records. A
    driver launched from a worktree used to write its records into that worktree's ``var/``
    (gitignored, invisible to ``git status``, in a directory that looks disposable) and left
    the only copies of the 1.7.4 and 1.7.5 records inside two driver worktrees. It read the
    deploy's artifacts from the worktree too, where there are none unless someone symlinked
    ``data/``, so every artifact read came back empty rather than failing (1.8.2 plan §3.2
    item 8).
    """
    return _main_checkout_of(REPO)


@functools.cache
def _main_checkout_of(repo: Path) -> Path:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
    )
    common = Path(proc.stdout.strip()) if proc.returncode == 0 else None
    if common is None or common.name != ".git":
        raise SystemExit(
            f"{repo}: cannot find the main checkout "
            f"(git rev-parse --git-common-dir: {(proc.stderr or proc.stdout).strip()}) — "
            "records are written there and nowhere else"
        )
    return common.parent


def docker_logs(container: str, since: str, until: str | None = None) -> list[str]:
    """One container's log window, BOTH streams (#1276).

    ``docker logs`` replays the container's stdout and stderr on the reader's own stdout
    and stderr respectively, and ``sh`` returns stdout alone. The runtime-api's logging
    lands on stdout, so every readout built from it happened to work; the agents' lands on
    stderr, so the emission facts — logged where the emission happens — were unreadable to
    an instrument that only ever looked at one stream. Which stream a container happens to
    use is not a fact any readout should depend on.
    """
    # 1.7.4: bounded at both ends. A window with no end reads every later cycle's lines
    # into a record re-rendered after them — the deploy A re-render of the contentless-builder
    # diagnostic carried the analyzer diagnostic's qa retries as its own (#1372's field).
    bound = f" --until {until}" if until else ""
    proc = subprocess.run(
        shlex.split(f"docker logs --since {since}{bound} {container}"),
        capture_output=True,
        text=True,
    )
    return (proc.stdout + proc.stderr).splitlines()


def psql(query: str) -> str:
    return sh(
        f"docker exec {POSTGRES_CONTAINER} psql -U squadops -d squadops -tAc " + shlex.quote(query)
    )


def log(msg: str) -> None:
    print(f"[{datetime.now(UTC).strftime('%H:%M:%S')}Z] {msg}", flush=True)


def cycle_log_until(cycle_id: str, grace_seconds: int = 60) -> str | None:
    """The end of a cycle's log window: its last run's ``finished_at`` plus a grace for the
    lines the executor writes at the very end — or None while a run is still open, in
    which case the window has no end and the record says so."""
    raw = psql(
        "select to_char(max(finished_at) at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), "
        f"count(*) filter (where finished_at is null) from cycle_runs where cycle_id='{cycle_id}';"
    )
    if not raw or "|" not in raw:
        return None
    finished, open_runs = raw.split("|", 1)
    if not finished.strip() or open_runs.strip() != "0":
        return None
    moment = datetime.strptime(finished.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return log_since(moment + timedelta(seconds=grace_seconds))


def log_since(moment: datetime) -> str:
    """RFC 3339 with an explicit zone — what ``docker logs --since`` needs.

    The scratchpad driver passed ``%Y-%m-%dT%H:%M:%S`` with no zone; docker read it in
    the daemon's local time and the P4/P5 windows came back empty (1.6.4 record §4).
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def login(squadops: str = SQUADOPS) -> None:
    """Refresh the token immediately before any state-changing call — it expires in minutes,
    and gate approvals land hours after launch. Do NOT pass --keycloak-url (the override
    logs in at Keycloak and then 401s on every API call; silent at login). ``squadops`` is
    the CLI to log in with: another script's resolves the main checkout's (the recovery
    diagnostics, #1803), where this one's is its own tree's."""
    user = os.environ.get("SQUADOPS_DRIVER_USER", "squadops-admin")
    # #2291: the password goes through the environment, never the argument list, which `ps`
    # shows every user on the box and a failed command's message printed into the set's records.
    proc = subprocess.run(
        [squadops, "login", "-u", user],
        capture_output=True,
        text=True,
        env={**os.environ, "SQUADOPS_PASSWORD": admin_password(REPO)},
    )
    if proc.returncode != 0:
        raise SystemExit(f"FAILED: {squadops} login -u {user}\n{proc.stdout}\n{proc.stderr}")


def admin_password(repo: Path) -> str:
    """The realm admin's password: ``SQUADOPS_DRIVER_PASSWORD`` when set, else the deploy's own,
    ``SQUADOPS_ADMIN_PASSWORD`` in ``.env`` (#2079). Never a literal the repository commits: a
    deploy whose ``.env`` lacks it is refused, by name."""
    from squadops.bootstrap.setup.credentials import read_env

    password = os.environ.get("SQUADOPS_DRIVER_PASSWORD") or read_env(repo / ".env").get(
        "SQUADOPS_ADMIN_PASSWORD", ""
    )
    if not password:
        raise SystemExit(
            "no admin password: set SQUADOPS_DRIVER_PASSWORD, or run "
            "scripts/dev/ops/deploy_credentials.py ensure to give .env SQUADOPS_ADMIN_PASSWORD"
        )
    return password


def image_id(service: str) -> str:
    return sh(f"docker inspect --format={{{{.Image}}}} squadops-{service}", check=False)[7:19]


def named_services(cfg: SetConfig) -> tuple[str, ...]:
    """The services this set's identity is read from: the deploy's, plus any solo or platform
    service the config names by pinning its image or probing it (the 1.8.1 window's `han`; the
    2.4 line's sandbox service and console)."""
    extra = {c.service for c in cfg.loaded_checks} | set(cfg.frozen_image_ids)
    return (*DEPLOY_SERVICES, *(s for s in (*SOLO_SERVICES, *PLATFORM_SERVICES) if s in extra))


def set_agent_services(cfg: SetConfig) -> tuple[str, ...]:
    """The agent containers this set's work can run in: its named services minus the API."""
    return tuple(s for s in named_services(cfg) if s != "runtime-api")


def running_engine() -> str:
    """The recipe the running TensorFold container serves, read from its own command line
    (#3340); ``"none"`` when no switched engine runs; ``"unrecognised"`` when it runs a command
    line no recipe is exactly."""
    from squadops.llm.tensorfold_recipe import RECIPES_DIR, known_recipes, running_recipe

    proc = subprocess.run(
        ["docker", "inspect", "squadops-tensorfold"], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        return "none"
    [info] = json.loads(proc.stdout)
    found = running_recipe(
        info.get("Args") or [],
        (info.get("Config") or {}).get("Image", ""),
        known_recipes(REPO / RECIPES_DIR),
    )
    return found.path if found else "unrecognised"


def engine_problems(cfg: SetConfig, running: str) -> list[str]:
    """A counting roll's engine (#3340): the set names the recipe it's frozen on whenever a
    switched engine serves, and the engine serves exactly that one."""
    if running == "none" and not cfg.frozen_engine:
        return []
    if not cfg.frozen_engine:
        return [
            f"counting roll with no frozen_engine in the set config, while TensorFold serves "
            f"{running}: pre-register the recipe the set is frozen on"
        ]
    if running != cfg.frozen_engine:
        return [
            f"§7 ENGINE CHANGED: TensorFold serves {running}, the set is frozen on "
            f"{cfg.frozen_engine}. Another configuration voids comparability."
        ]
    return []


def deploy_identity(cfg: SetConfig) -> dict[str, str]:
    ids = {s: image_id(s) for s in named_services(cfg)}
    ids["engine"] = running_engine()
    ids["head"] = sh(f"git -C {REPO} rev-parse --short HEAD")
    for check in cfg.loaded_checks:
        # A failed check must say WHY: an ImportError here is the "rebuild exited 0 with
        # stale images" signal, and an empty string reads as "nothing to report". Preflight
        # is what makes anyone act on it — see its unrunnable-probe guard.
        proc = subprocess.run(
            ["docker", "exec", f"squadops-{check.service}", "python", "-c", check.source],
            capture_output=True,
            text=True,
        )
        err = (proc.stderr or "").strip().splitlines()
        ids[f"{check.name}:loaded"] = (
            proc.stdout.strip()
            if proc.returncode == 0
            else (f"ERROR: {err[-1] if err else f'exit {proc.returncode}'}")
        )
    return ids


# ---------------------------------------------------------------------------
# Preflight — §2.6 and the freeze, at EVERY launch
# ---------------------------------------------------------------------------


def loaded_check_evidence(identity: Mapping[str, str]) -> dict[str, dict]:
    """The deploy identity's probes in the vocabulary, keyed by probe name (#1425, #1445).

    In the raw identity an errored probe and an answered one are indistinguishable — both
    are a string beside the service. Here a probe that could not run is ``unaskable`` with
    the error as its reason, an empty answer with exit 0 is ``asked_none``, and anything
    else is ``observed``.
    """
    out: dict[str, dict] = {}
    for key, answer in sorted(identity.items()):
        if not key.endswith(":loaded"):
            continue
        name = key.removesuffix(":loaded")
        if answer.startswith("ERROR:"):
            reason = unaskable_reason(
                f"probe_could_not_run:{answer.removeprefix('ERROR:').strip()}"
            )
            out[name] = Evidence.unaskable(reason).record()
        else:
            out[name] = Evidence.of(answer).record()
    return out


def loaded_check_problems(identity: dict[str, str]) -> list[str]:
    """Preflight problems for the probes in a deploy identity that could not RUN — the
    ``unaskable`` probes of ``loaded_check_evidence``."""
    unrun = sorted(
        name
        for name, ev in loaded_check_evidence(identity).items()
        if Evidence.read(ev).state == UNASKABLE
    )
    if not unrun:
        return []
    detail = "; ".join(f"{k}:loaded -> {identity[f'{k}:loaded']}" for k in unrun)
    return [
        f"§7 LOADED CHECK DID NOT RUN ({len(unrun)}): {detail} — the surface it asks about "
        "is unverified on this deploy"
    ]


def loaded_check_mismatches(cfg: SetConfig, identity: Mapping[str, str]) -> list[str]:
    """Preflight problems for the tracked probes that ran and printed something other than the
    new code's answer: the deploy does not carry the change. A probe that could not run is
    ``loaded_check_problems``' to name, so it is not named twice."""
    wrong = []
    for check in cfg.loaded_checks:
        answer = identity.get(f"{check.name}:loaded", "")
        if not check.expect or answer.startswith("ERROR:"):
            continue
        lines = answer.strip().splitlines()
        if (lines[-1].strip() if lines else "") != check.expect:
            wrong.append(f"{check.name}:loaded -> {answer!r}, expected {check.expect!r}")
    if not wrong:
        return []
    return [
        f"§7 LOADED CHECK ANSWERED WITH THE OLD CODE ({len(wrong)}): {'; '.join(wrong)} — the "
        "deploy does not carry the change the row asks about"
    ]


def framework_drift_problems(cfg: SetConfig) -> list[str]:
    """Problems when the DEPLOY's framework code and the INSTRUMENT's have diverged.

    The driver does not only report: it imports `squadops` modules to compute P0 and B1,
    reconstructing what the framework should have produced and comparing. Those imports
    resolve against the driver's own tree, never the deployed images — so a framework
    change landing on main after the deploy would have the instrument judge a roll against
    logic the system never ran, and nothing in the record would look wrong.

    `frozen_deploy_commit` exists to make that checkable instead of assumed; before this it
    was typed and never read. Docs and driver changes are free, which is what lets an
    instrument fix land mid-set without a rebuild — `src/` and `adapters/` are not.
    """
    if not cfg.frozen_deploy_commit:
        return [
            "counting roll with no frozen_deploy_commit — the framework-drift check cannot "
            "run, and the driver imports squadops modules to judge P0 and B1"
        ]
    # An unresolvable ref must not read as "no drift": `sh(check=False)` returns empty
    # stdout on failure, which is exactly the shape of a clean diff.
    if not sh(
        f"git -C {REPO} rev-parse --verify --quiet {cfg.frozen_deploy_commit}^{{commit}}",
        check=False,
    ):
        return [
            f"frozen_deploy_commit {cfg.frozen_deploy_commit} does not resolve in the driver's "
            "tree — the framework-drift check could not run, which is not the same as passing"
        ]
    changed = sh(
        f"git -C {REPO} diff --name-only {cfg.frozen_deploy_commit}..HEAD -- src/ adapters/"
    ).splitlines()
    if not changed:
        return []
    shown = ", ".join(changed[:5]) + (f" (+{len(changed) - 5} more)" if len(changed) > 5 else "")
    return [
        f"§7 FRAMEWORK DRIFT: {len(changed)} file(s) under src/ or adapters/ differ between the "
        f"frozen deploy {cfg.frozen_deploy_commit} and the driver at HEAD — {shown}. The driver "
        "imports these to judge P0 and B1; the images do not have them."
    ]


#: SIP-0110 §0.7 (the 2.2 plan's D12): every cycle this driver launches declares memory disabled,
#: so an approved lesson never moves the regression yardstick unannounced. A set's shakeouts declare
#: it too, so a shakeout resolves the same configuration its rolls do. A set config may still say
#: ``memory: enabled`` for a shakeout; a counting roll refuses anything but ``disabled``.
MEMORY_DECLARATION = ("memory", "disabled")


def memory_declaration_problems(cfg: SetConfig) -> list[str]:
    """D12: a counted roll runs with memory disabled until the owner rules otherwise on a finding
    of supported benefit. A set config that declares anything else cannot be counted, and
    ``memory_context`` is refused outright: a counted roll declares ``lessons: disabled``, and
    ``none`` would withhold the project's instructions too (SIP-0110 Appendix A §3.7)."""
    from squadops.memory.declarations import CONTEXT_DECLARATION_KEY

    key, value = MEMORY_DECLARATION
    declared = str(cfg.overrides.get(key, value)).strip().lower()
    problems = []
    if declared != value:
        problems.append(
            f"D12: a counted roll declares {key}: {value}; the set config says {key}: {declared}. "
            "Memory on a counted roll needs the owner's ruling on a finding of supported benefit."
        )
    if cfg.overrides.get(CONTEXT_DECLARATION_KEY) is not None:
        problems.append(
            f"D12: a counted roll declares {key}: {value} alone; the set config also says "
            f"{CONTEXT_DECLARATION_KEY}: {cfg.overrides[CONTEXT_DECLARATION_KEY]}, which withholds "
            "the project's instructions and changes the roll's requirements (SIP-0110 §A.3.7)."
        )
    return problems


def preflight(cfg: SetConfig, *, counting: bool, identity: dict[str, str]) -> list[str]:
    problems: list[str] = []
    # #1425: three 1.7.4 probes named containers that do not exist and recorded "No such
    # container" through a whole checkpoint pair that was then read as clean. "Loaded, not
    # built" is the only evidence that the deploy carries the code the set claims, so an
    # error here stops the launch rather than riding into the record for someone to notice.
    problems.extend(loaded_check_problems(identity))
    problems.extend(loaded_check_mismatches(cfg, identity))
    # #1632: every collector's marker survives its window's filter and feeds its field, so a
    # dropped marker refuses here by name instead of reading NO through a whole set (#1631).
    problems.extend(marker_self_check_problems())
    leases = psql("select count(*) from focus_leases where released_at is null;")
    if leases != "0":
        problems.append(f"§2.6: {leases} unreleased focus leases (must be 0) — #529 deadlock risk")
    running = psql("select count(*) from cycle_runs where status='running';")
    if running != "0":
        problems.append(f"§2.6: {running} runs already in flight (the GPU is not shareable)")
    dirty = sh(f"git -C {REPO} status --porcelain")
    if dirty:
        problems.append(f"§7: working tree is dirty ({len(dirty.splitlines())} files)")
    # #1251: a declared emission fault makes the cycle a DIAGNOSTIC. It runs the roll's own
    # path with a deliberate defect in it, which is exactly what makes it useful and exactly
    # what makes its red meaningless as a verdict. Refused for a counting roll, reported for
    # a shakeout, and never silent: an injected red in a counted record would read as the
    # squad failing.
    faults = sorted(declared_fault_names(cfg.overrides))
    if faults and counting:
        problems.append(
            f"§4: the set config declares fault injection ({', '.join(faults)}) — a cycle "
            "with a deliberate fault is a diagnostic and cannot be counted. Run it as a "
            "shakeout, and name the fault beside every readout it produces."
        )
    elif faults:
        log(f"DIAGNOSTIC: this cycle injects fault(s) {', '.join(faults)} — non-counting")
    if not counting:
        return problems
    problems.extend(memory_declaration_problems(cfg))
    if not cfg.frozen_image_ids:
        problems.append(
            "counting roll with no frozen_image_ids in the set config — pre-register the deploy first"
        )
    problems.extend(squad_snapshot_problems(cfg))
    problems.extend(framework_drift_problems(cfg))
    # SIP-0108 §4.4: the arms are compared BEFORE either is observed. A substrate that
    # drifted after the first roll cannot be undone, so this refuses the launch.
    problems.extend(comparison_problems(cfg))
    problems.extend(engine_problems(cfg, running_engine()))
    for service, expected in cfg.frozen_image_ids.items():
        actual = image_id(service)
        if actual != expected:
            problems.append(
                f"§7 DEPLOY CHANGED: squadops-{service} is image {actual or '?'}, the set is "
                f"frozen on {expected}. A rebuild mid-set voids comparability."
            )
    head = sh(f"git -C {REPO} rev-parse --short HEAD")
    if cfg.head_pin.exists():
        pinned = cfg.head_pin.read_text().strip()
        if head != pinned:
            problems.append(
                f"§7 MERGE DURING THE SET: HEAD is {head}, pinned at {pinned} when roll 1 launched. "
                "Abort and re-register rather than continuing."
            )
    else:
        log(f"pinning HEAD at {head} — §7 binds from here")
    return problems


def _role_by_task_type() -> dict[str, str]:
    """Every dispatched task type and the role that runs it, from the framework's own tables.

    The union of the step tables, the correction steps and the repair steps — never a guess
    from a task type's namespace. A type no table names has no role here and is reported as
    such, which is what makes a missing effective cap a NAMED mismatch rather than a gap.
    """
    from squadops.cycles import task_plan as tp

    pairs: dict[str, str] = {}
    for name in dir(tp):
        if name.endswith("TASK_STEPS"):
            for task_type, role in getattr(tp, name):
                pairs[str(task_type)] = role
    for task_type, role in tp.CORRECTION_STEP_TASKS.values():
        pairs[str(task_type)] = role
    for steps in tp._REPAIR_STEPS_BY_FAILED_TASK_TYPE.values():
        for task_type, role in steps:
            pairs[str(task_type)] = role
    return pairs


#: What a task type's effective cap reads when the deploy declares no override for the role
#: that runs it. A NAMED value, present in both arms' maps, so "no override" on one side and
#: 12288 on the other is a mismatch the comparison can see rather than a key one map lacks.
CAP_DEFAULT = "default"
#: …and when no table names a role for the type at all.
CAP_NO_ROLE = "no_role_declared"


def effective_caps_by_task_type(profile: dict) -> dict[str, object]:
    """Each dispatched task type's effective completion cap under *profile* (#1619).

    Per-call caps are AGENT-level overrides, not task-type scoped (SIP-0108 §4.4), so the
    effective cap for a task type is the cap of whichever agent serves the role that runs it.
    A one-agent arm therefore has one cap for every type, and the squad has one per member —
    which is why #1619's resolution 1 flattens `full-38`'s members to a single value.

    Every type with a declared reasoning level appears in the map, with ``CAP_DEFAULT`` or
    ``CAP_NO_ROLE`` where there is nothing to read. An omitted key cannot be compared.
    """
    from squadops.capabilities.reasoning_policy import REASONING_BY_TASK_TYPE

    cap_by_role: dict[str, object] = {}
    for agent in profile.get("agents", []):
        if not agent.get("enabled", True):
            continue
        cap = (agent.get("config_overrides") or {}).get("max_completion_tokens", CAP_DEFAULT)
        for role in agent.get("serves_roles") or [agent.get("role")]:
            cap_by_role[str(role)] = cap
    roles = _role_by_task_type()
    out: dict[str, object] = {}
    for task_type in sorted(str(t) for t in REASONING_BY_TASK_TYPE):
        role = roles.get(task_type)
        out[task_type] = CAP_NO_ROLE if role is None else cap_by_role.get(role, CAP_DEFAULT)
    return out


#: The grant family each producer namespace draws, as ``scaffold_enforcement`` selects it.
#: Read from the same rule rather than copied: a namespace that gains a grant there and not
#: here would make the arms read equal on an authority that had changed.
def effective_task_authority() -> dict[str, str]:
    """Each dispatched task type's write-grant family, derived from the task alone.

    A task type outside the three producer namespaces authors under no scaffold grant, which
    is a NAMED value (``none``) and not an absent key — two maps cannot disagree about a key
    neither has.
    """
    import inspect

    from squadops.capabilities.reasoning_policy import REASONING_BY_TASK_TYPE
    from squadops.cycles import scaffold_enforcement

    source = inspect.getsource(scaffold_enforcement)
    families = dict(re.findall(r'"(\w+)": (WriteGrant\.\w+)', source))
    return {
        str(t): families.get(str(t).partition(".")[0], "none")
        for t in sorted(str(x) for x in REASONING_BY_TASK_TYPE)
    }


def arm_substrate(cfg: SetConfig) -> dict:
    """What a comparison arm holds equal, read from the deploy rather than declared.

    SIP-0108 §4.4: the arms differ ONLY by the reasoning organization. Everything else is
    held equal, and "the comparison refuses to run if either arm's effective grants for a task
    type differ" — so the equality is checked, not asserted in prose.

    Read through the API and the framework's own declarations, not from this tree's config
    files: the arms run on a deploy, and a comparison that compared two YAML files would pass
    while the deploy served something else.
    """
    from squadops.capabilities.reasoning_policy import REASONING_BY_TASK_TYPE

    login()
    served = json.loads(
        sh(f"{SQUADOPS} --format json squad-profiles show {shlex.quote(cfg.squad_profile)}")
    )
    request = json.loads(
        sh(f"{SQUADOPS} --format json request-profiles show {shlex.quote(cfg.request_profile)}")
    )
    defaults = request.get("defaults") or {}
    return {
        "model": sorted({str(a.get("model")) for a in served.get("agents", [])}),
        # §4.4: "Authority stays task-scoped. A producer's write grant is derived from the
        # task it performs, never from the agent." The enforcement selects the grant from the
        # task type's own namespace and reads nothing from the profile, so a one-agent arm
        # widens no grant — which is a claim the record should CARRY rather than restate. Read
        # through the same rule the enforcement uses.
        "task_authority": effective_task_authority(),
        # Per-task-type reasoning is declared by the framework, so it is equal by
        # construction — recorded so a record can show that rather than assume it.
        "reasoning_by_task_type": {
            str(k): str(v)
            for k, v in sorted(REASONING_BY_TASK_TYPE.items(), key=lambda kv: str(kv[0]))
        },
        # #1619: the EFFECTIVE cap per task type, with a named value where there is no
        # override — never an absent key, which two maps cannot disagree about.
        "effective_caps_by_task_type": effective_caps_by_task_type(served),
        # The execution envelope §4.4 holds equal: the run budget and the loop's own budgets.
        "execution_envelope": {
            key: defaults.get(key)
            for key in (
                "time_budget_seconds",
                "max_correction_attempts",
                "max_self_eval_passes",
                "max_task_retries",
                "required_checks",
            )
        },
        "request_profile": cfg.request_profile,
    }


def runtime_topology(services: Sequence[str] = DEPLOY_SERVICES) -> dict:
    """Which agent containers are up, as a substrate fact (plan §4.3).

    "All relevant containers remain running for both arms; only the designated arm receives
    work." A comparison where one arm ran with six agent processes resident and the other with
    one is a comparison of two memory envelopes on a single-GPU box, whatever the record says
    about the organization. ``services`` is every service either arm names, so a window whose
    solo arm names `han` requires all eight up, not seven.
    """
    return {
        service: (image_id(service) != "")
        for service in sorted(s for s in services if s not in ("runtime-api",))
    }


def run_state_isolation_problems(cfg: SetConfig) -> list[str]:
    """Nothing is in flight and no lease is held before an arm's roll launches (plan §4.3).

    Run-state isolation is what lets the record show that an arm could not learn anything from
    the arm that ran before it. A cycle already running, or a focus lease still held, means the
    previous roll's state is live while this one starts.
    """
    problems: list[str] = []
    running = psql("select count(*) from cycle_runs where status='running';")
    if running != "0":
        problems.append(
            f"§4.3 run-state isolation: {running} run(s) already in flight — an arm must start "
            "from a quiet box, or the pair is not a matched trial"
        )
    leases = psql("select count(*) from focus_leases where released_at is null;")
    if leases != "0":
        problems.append(
            f"§4.3 run-state isolation: {leases} unreleased focus lease(s) — the previous "
            "roll's state is still live"
        )
    # #1699: a run can leave `running` while its executor is still alive — the cancel route
    # marks it cancelled at once, and deploy A's executor then waited 30 minutes on a reply
    # nobody would send. The executor's last act is the run's loop summary (run_completion),
    # so an ended run without one still has live work. Bounded to a day: rows older than the
    # summary table have none, and no executor outlives its tasks' bounds by that much.
    #
    # #1714: the executor lives in the runtime-api process, so a run that started before that
    # process did (a box halt, a rebuild over a running cycle) has no executor left to act on
    # it and never will have a summary. It is excused, and said to be; only a run that started
    # under the current process can be #1699's live wait. An unreadable start fails closed.
    boot = runtime_api_started_at()
    live = "true" if boot is None else f"r.started_at >= '{boot}'::timestamptz"
    counts = psql(
        f"select count(*) filter (where {live}), count(*) filter (where not ({live})) "
        "from cycle_runs r where r.status in ('completed','failed','cancelled') "
        "and r.started_at > now() - interval '1 day' and not exists "
        "(select 1 from run_loop_summaries s where s.run_id = r.run_id);"
    )
    unfinished, _, excused = counts.partition("|")
    if excused and excused != "0":
        log(
            f"#1714: {excused} ended run(s) without a loop summary excused — they started before "
            f"the runtime-api's current process ({boot}), so no executor is left to act on them"
        )
    if unfinished != "0":
        bound = (
            f"started under the runtime-api's current process ({boot})"
            if boot
            else "the runtime-api's start could not be read, so none is excused (#1714)"
        )
        if excused and excused != "0":
            bound += f"; {excused} earlier one(s) excused (#1714)"
        problems.append(
            f"§4.3 run-state isolation: {unfinished} run(s) ended in the registry whose executor "
            f"has not finished (no loop summary) — a live wait may still act on them (#1699); "
            f"{bound}"
        )
    return problems


def runtime_api_started_at() -> str | None:
    """When the runtime-api's current process started — its container's ``State.StartedAt`` —
    or None when docker cannot say (#1714).

    That process holds every executor (``create_flow_executor`` builds the
    ``DispatchedFlowExecutor`` in it), so no run that started before it can have a live wait.
    Anything but a well-formed, real timestamp is None: the zero time of a container that
    never started would excuse nothing, and a malformed one must not reach the query.
    """
    try:
        raw = sh(
            f"docker inspect --format={{{{.State.StartedAt}}}} {RUNTIME_API_CONTAINER}", check=False
        )
    except FileNotFoundError:
        # docker not on the path cannot say (#3903): a box without it answers None, as when
        # the container is absent.
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", raw) or raw.startswith(
        "0001-"
    ):
        return None
    return raw


def arm_substrate_problems(one: SetConfig, other: SetConfig) -> list[str]:
    """Refuse a comparison whose arms differ by anything but the reasoning organization.

    Each difference is named with both readings: a comparison that fails closed with "the
    substrate differs" tells the reader nothing about which half to fix. Every key §4.4 and
    plan §4.3 hold equal is compared, and a per-task-type map is diffed key by key so the
    message names the types rather than two dictionaries.
    """
    problems: list[str] = []
    a, b = arm_substrate(one), arm_substrate(other)
    if one.arm and one.arm == other.arm:
        problems.append(
            f"§4.4: both configs declare the arm {one.arm!r} — a comparison needs two arms"
        )
    per_type = (
        ("effective_caps_by_task_type", "effective per-task-type completion cap"),
        ("reasoning_by_task_type", "per-task-type reasoning level"),
        ("task_authority", "effective task authority (write grants)"),
    )
    for key, label in per_type:
        differing = sorted(t for t in set(a[key]) | set(b[key]) if a[key].get(t) != b[key].get(t))
        if differing:
            shown = ", ".join(
                f"{t}: {one.arm or one.name}={a[key].get(t)!r} vs "
                f"{other.arm or other.name}={b[key].get(t)!r}"
                for t in differing[:4]
            )
            more = f" (+{len(differing) - 4} more)" if len(differing) > 4 else ""
            problems.append(f"§4.4 SUBSTRATE DIFFERS on {label} — {shown}{more}")
    for key, label in (
        ("model", "model and serving"),
        ("execution_envelope", "execution envelope"),
    ):
        if a[key] != b[key]:
            problems.append(
                f"§4.4 SUBSTRATE DIFFERS on {label}: {one.arm or one.name} reads {a[key]}, "
                f"{other.arm or other.name} reads {b[key]}. The arms may differ only by the "
                "reasoning organization; anything else makes the comparison unreadable."
            )
    return problems


def comparison_problems(cfg: SetConfig) -> list[str]:
    """The comparison gate, run BEFORE either arm is observed (SIP-0108 §4.4, plan §4.3).

    A set that names a counterpart is one arm of a pair, and a pair may differ only by the
    reasoning organization. Everything else §4.4 and §4.3 hold equal is read from the deploy
    here — effective task authority, per-task-type caps and reasoning levels, the execution
    envelope, run-state isolation and runtime topology — and any difference refuses the launch.
    A comparison whose substrate drifted is not a comparison, and after the first roll is
    observed there is nothing to do about it.
    """
    if not cfg.compare_with:
        return []
    # Beside this config, which is where every set config lives.
    other_path = SET_CONFIG_DIR / cfg.compare_with
    if not other_path.exists():
        return [
            f"§4.4: compare_with names {cfg.compare_with}, which is not a set config in "
            f"{other_path.parent}"
        ]
    return pair_comparison_problems(cfg, load_set_config(other_path))


def pair_comparison_problems(cfg: SetConfig, other: SetConfig) -> list[str]:
    """The comparison gate over two LOADED configs — the objects the caller holds, never a
    counterpart re-read from disk by name. ``cmd_window`` calls this with the two supplied
    configs before pair 1's first roll, so changing any evaluated field of either supplied
    config changes what the gate sees; the per-launch gate loads its counterpart and delegates
    here (the #1645 review's acceptance condition)."""
    problems = arm_substrate_problems(cfg, other)
    problems.extend(run_state_isolation_problems(cfg))
    topology = runtime_topology(sorted(set(named_services(cfg)) | set(named_services(other))))
    absent = sorted(svc for svc, up in topology.items() if not up)
    if absent:
        problems.append(
            f"§4.3 runtime topology: agent container(s) {absent} are not up. All relevant "
            "containers stay running for BOTH arms and only the designated arm receives work — "
            "an arm measured against a different memory envelope on a single-GPU box is a "
            "comparison of envelopes, not of organizations."
        )
    return problems


#: The arm name whose rolls must prove the §10i absences. One constant, so the gate and a
#: set config cannot disagree about which arm is the solo one.
SOLO_ARM = "solo"

#: What a Solo roll must NOT have produced (SIP-0108 §10i item 6, as amended by §10n): the
#: two correction-protocol steps the arm is defined without — the analyzer's failure analysis
#: and the lead's correction decision. "Han never saw it" as a fact the record proves, rather
#: than a property of a profile nobody re-read. Matched by the stored filename OR the step that
#: produced it, so a renamed artifact from either step is still caught.
_SOLO_FORBIDDEN_ARTIFACTS = (
    "failure_analysis.md",
    "correction_decision.md",
)
_SOLO_FORBIDDEN_PRODUCERS = (
    "data.analyze_failure",
    "governance.correction_decision",
)


def solo_absence_problems(cfg: SetConfig, cycle_id: str, run_id: str) -> list[str]:
    """The per-roll preflight for a solo arm — the absences, read from the vault.

    §10i item 6 as amended by §10n (#1650). The solo arm runs the SAME task plan as the squad
    (the window pre-registration §3c holds it equal), so Han performs the framing steps and
    ``governance.define_done`` himself and their artifacts are the arm's own work. What the
    arm is defined without is the correction protocol's analyzer and lead: a failure analysis
    or a correction decision stored for a Solo run means the arm did not run without them,
    whatever the profile declared. That no OTHER agent did any step is H1's reading (every
    envelope names ``han``), not this one's.
    """
    problems: list[str] = []
    for art in artifact_dirs(cfg, cycle_id, run_id):
        m = _metadata(art)
        if not m:
            continue
        filename = str(m.get("filename") or "")
        producer = str((m.get("metadata") or {}).get("producing_task_type", ""))
        if filename in _SOLO_FORBIDDEN_ARTIFACTS or producer in _SOLO_FORBIDDEN_PRODUCERS:
            problems.append(
                f"§10i: solo arm stored {filename} ({art.name}, from {producer or 'no producer'})"
                " — the arm is defined by running correction without the analyzer and the "
                "lead, so this roll did not run the arm"
            )
    return problems


def live_squad_snapshot(profile_id: str) -> str:
    """The squad snapshot a cycle created now would carry, read from the runtime API.

    The same hash the runtime stamps on a cycle (``compute_profile_snapshot_hash`` over the
    profile it resolves), computed from the profile the API serves, so it reads Postgres or the
    YAML file, whichever the deploy runs.
    """
    from squadops.cycles.lifecycle import compute_profile_snapshot_hash
    from squadops.cycles.models import AgentProfileEntry, SquadProfile

    login()
    data = json.loads(sh(f"{SQUADOPS} --format json squad-profiles show {shlex.quote(profile_id)}"))
    profile = SquadProfile(
        profile_id=data["profile_id"],
        name=data.get("name", ""),
        description=data.get("description", ""),
        version=int(data["version"]),
        agents=tuple(
            AgentProfileEntry(
                agent_id=a["agent_id"],
                role=a["role"],
                model=a["model"],
                enabled=bool(a["enabled"]),
                config_overrides=dict(a.get("config_overrides") or {}),
                # The declared role → agent map is part of the snapshot identity since
                # 1.8.1 (SIP-0108 §10i item 1). Omitting it here would hash an empty map
                # against the runtime's real one, and every counting roll would refuse to
                # launch reading "SQUAD PROFILE CHANGED" on a profile nobody touched.
                serves_roles=tuple(a.get("serves_roles") or ()),
                # Declared skillsets are part of it too, where an agent has any (SIP-0116
                # Q57), for the same reason.
                skillsets=tuple(a.get("skillsets") or ()),
            )
            for a in data["agents"]
        ),
        created_at=datetime.now(UTC),
    )
    return compute_profile_snapshot_hash(profile)


def squad_snapshot_problems(cfg: SetConfig) -> list[str]:
    """A counting roll refuses to launch on a squad profile the set is not frozen on (#1568).

    The frozen image ids made the squad immutable while profiles lived in the image's YAML.
    Since #1568 the deploy reads them from Postgres, where the API can edit one mid-set with
    no rebuild. So a counting set pins the snapshot, and the live profile is compared
    **before** the roll launches. The post-run comparison in ``_run_cycle`` only stopped the
    set after a roll had spent its budget on the wrong squad.
    """
    prefix = cfg.expected_squad_snapshot_prefix
    if not prefix:
        return [
            "counting roll with no expected_squad_snapshot_prefix in the set config — squad "
            "profiles are editable data (#1568); pin the snapshot the set is frozen on"
        ]
    try:
        live = live_squad_snapshot(cfg.squad_profile)
    except (SystemExit, ValueError, KeyError) as exc:
        return [f"§7 could not read the live snapshot of {cfg.squad_profile}: {exc}"]
    if identity_mismatch(prefix, live):
        return [
            f"§7 SQUAD PROFILE CHANGED: {cfg.squad_profile} snapshots to {live[:16]}, the set is "
            f"frozen on {prefix}. An edit to the profile mid-set voids comparability."
        ]
    return []


# ---------------------------------------------------------------------------
# Launch and drive
# ---------------------------------------------------------------------------


def launch_overrides(cfg: SetConfig) -> dict[str, str]:
    """The overrides a launch passes: the set config's, with memory declared disabled unless the
    config declares memory itself."""
    key, value = MEMORY_DECLARATION
    return {key: value, **cfg.overrides}


def launch(cfg: SetConfig, notes: str) -> tuple[str, str, str]:
    login()
    sets = " ".join(f"--set {k}={v}" for k, v in launch_overrides(cfg).items())
    out = sh(
        f"{SQUADOPS} cycles create {cfg.project} --squad-profile {cfg.squad_profile} "
        f"--request-profile {cfg.request_profile} {sets} --notes {shlex.quote(notes)}"
    )
    cyc = re.search(r"(cyc_[0-9a-f]+)", out)
    run = re.search(r"(run_[0-9a-f]+)", out)
    chash = re.search(r"hash:\s*([0-9a-f]+)", out)
    if not (cyc and run):
        raise SystemExit(f"could not parse create output:\n{out}")
    return cyc.group(1), run.group(1), (chash.group(1) if chash else "")


def gate_pending(cycle_id: str) -> str | None:
    """The framing run awaiting a decision, if any. Keys on the WAITING state."""
    got = psql(
        f"select r.run_id from cycle_runs r where r.cycle_id='{cycle_id}' and r.workload_type='framing' "
        "and r.status='completed' and not exists "
        "(select 1 from cycle_gate_decisions g where g.run_id=r.run_id);"
    )
    return got or None


def terminal_impl(cycle_id: str) -> str | None:
    status = psql(
        f"select status from cycle_runs where cycle_id='{cycle_id}' and workload_type='implementation' "
        "order by run_number desc limit 1;"
    )
    active = psql(
        f"select count(*) from cycle_runs where cycle_id='{cycle_id}' and status='running';"
    )
    return status if status and status != "running" and active == "0" else None


def ended_without_implementation(cycle_id: str) -> str | None:
    """``"<status>: <reason>"`` once the cycle has stopped without ever creating an
    implementation run, else None.

    **Why this exists (#1168).** ``terminal_impl`` only ever reports on an implementation
    run. A cycle whose framing fails never creates one, so it returned None on every poll
    and ``drive`` span for the full four-hour ``MAX_WAIT_S`` — no record written, the
    watcher never woken, and the next set's preflight blocked behind a process that would
    not exit. Measured on the 1.7.0 Atlas shakeout ``cyc_6e068cdd7de0`` (2026-08-28,
    framing failed at ``governance.prepare_plan_authoring_brief``); killed by hand.

    Named for the condition rather than for ``framing_failed`` as #1168 sketched it,
    because a framing that is *cancelled* reaches this state too and did so 32 times in
    the run table — calling that a failure would put a wrong word in a banked record.

    The three clauses are ordered cheapest-first and each is load-bearing: an
    implementation run existing at all means ``terminal_impl`` owns the answer; anything
    running or queued means the cycle may still create one; and only then is a run that
    ended ``failed``/``cancelled`` the reason it never will. A framing sitting
    ``completed`` at an open gate matches none of them, so the gate loop keeps its turn.
    """
    if (
        psql(
            f"select count(*) from cycle_runs where cycle_id='{cycle_id}' "
            "and workload_type='implementation';"
        )
        != "0"
    ):
        return None
    if (
        psql(
            f"select count(*) from cycle_runs where cycle_id='{cycle_id}' "
            "and status in ('running','queued');"
        )
        != "0"
    ):
        return None
    return (
        psql(
            "select status||': '||coalesce(nullif(failure_reason,''),'no failure_reason recorded') "
            f"from cycle_runs where cycle_id='{cycle_id}' and status in ('failed','cancelled') "
            "order by run_number desc limit 1;"
        )
        or None
    )


def drive(
    cfg: SetConfig, cycle_id: str, on_poll: Callable[[str], None] | None = None
) -> str | None:
    """Approve the gate (§6 constant, verbatim) when it opens; return once the cycle can
    produce nothing further. Returns the reason when it ended with no implementation run
    (#1168), None on the ordinary path.

    ``on_poll`` runs once per poll, before the checks: the chain's fault trigger, which fires
    when its named task is running (item 14)."""
    started = time.time()
    approved: set[str] = set()
    while time.time() - started < MAX_WAIT_S:
        if on_poll is not None:
            on_poll(cycle_id)
        pending = gate_pending(cycle_id)
        if pending and pending not in approved:
            log(f"gate open on {pending} — applying the §6 constant")
            login()
            sh(
                f"{SQUADOPS} runs gate {cfg.project} {cycle_id} {pending} {cfg.gate_name} "
                f"--approve --as-agent --notes {shlex.quote(cfg.gate_notes)}"
            )
            approved.add(pending)
            continue
        done = terminal_impl(cycle_id)
        if done:
            log(f"implementation run terminal: {done}")
            return None
        red = ended_without_implementation(cycle_id)
        if red:
            log(f"cycle ended with no implementation run — {red}")
            return red
        time.sleep(POLL_S)
    raise SystemExit(f"driver timed out after {MAX_WAIT_S}s on {cycle_id}")


# ---------------------------------------------------------------------------
# Collect — the per-roll record
# ---------------------------------------------------------------------------


def artifact_dirs(cfg: SetConfig, cycle_id: str, run_id: str) -> list[Path]:
    root = main_checkout() / "data" / "artifacts" / cfg.project / cycle_id / run_id
    return sorted(root.glob("art_*")) if root.exists() else []


def _metadata(art: Path) -> dict | None:
    meta = art / "metadata.json"
    if not meta.exists():
        return None
    try:
        return json.loads(meta.read_text())
    except (OSError, ValueError):
        return None


def artifact_text(
    cfg: SetConfig,
    cycle_id: str,
    run_id: str,
    filename: str,
    producing_task_type: str | None = None,
) -> str | None:
    for art in artifact_dirs(cfg, cycle_id, run_id):
        m = _metadata(art)
        if not m or m.get("filename") != filename:
            continue
        if (
            producing_task_type
            and (m.get("metadata") or {}).get("producing_task_type") != producing_task_type
        ):
            continue
        try:
            return (main_checkout() / m["vault_uri"]).read_text()
        except (OSError, KeyError):
            return None
    return None


def parse_run_rows(text: str) -> list[dict]:
    runs = []
    for r in text.splitlines():
        num, wtype, status, reason, run_id, secs = (r.split("|") + [""] * 6)[:6]
        if not num:
            continue
        runs.append(
            {
                "run_number": int(num),
                "workload": wtype,
                "status": status,
                "failure_reason": reason,
                "run_id": run_id,
                "seconds": int(secs or 0),
            }
        )
    return runs


#: The task types whose stored artifacts are the qa suites B1 reads (strings at the
#: boundary, #559 — these are the values ``producing_task_type`` carries in the vault).
_QA_SUITE_TASKS = ("qa.test", "qa.test_repair")


def _is_suite_name(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return (
        base.endswith((".test.ts", ".test.tsx", ".test.js", ".test.jsx", ".spec.ts", ".spec.tsx"))
        or (base.startswith("test_") and base.endswith(".py"))
        or base.endswith("_test.py")
    )


def _stored_qa_suites(cfg: SetConfig, cycle_id: str, run_id: str) -> list[tuple[str, str]]:
    """Every stored version of every qa-authored suite in the run — the denominator B1
    reports, so a held B1 says how many suites it held over."""
    out: list[tuple[str, str]] = []
    for art in artifact_dirs(cfg, cycle_id, run_id):
        m = _metadata(art)
        if not m:
            continue
        if (m.get("metadata") or {}).get("producing_task_type") not in _QA_SUITE_TASKS:
            continue
        name = str(m.get("filename") or "")
        if not _is_suite_name(name):
            continue
        try:
            out.append((name, (main_checkout() / m["vault_uri"]).read_text()))
        except (OSError, KeyError):
            continue
    return out


def _table_forms(entity: str) -> list[tuple[str, re.Pattern[str]]]:
    """The forms a suite uses to name an entity's store table, per stack: the React
    scaffold's ``backend/store.py`` exposes ``<snake>_store`` per root entity, the Next.js
    scaffold's ``lib/store.ts`` exposes ``TABLES.<Entity>`` (also ``TABLES['Entity']``).
    ``_snake`` is the store's own naming rule, imported so the two cannot drift."""
    from squadops.stacks.stack_fastapi_react import _snake

    escaped = re.escape(entity)
    return [
        (
            f"TABLES.{entity}",
            re.compile(rf"\bTABLES\s*(?:\.\s*{escaped}\b|\[\s*['\"]{escaped}['\"]\s*\])"),
        ),
        (f"{_snake(entity)}_store", re.compile(rf"\b{re.escape(_snake(entity))}_store\b")),
    ]


def non_root_fixture_tables(manifest_text: str | None, suites: list[tuple[str, str]]) -> dict:
    """B1 as a field (1.7.4 plan §3.1; #1087/#1112) — pure, so the read is testable.

    B1: no stored qa suite names a fixture table for a non-root entity. The manifest says
    which entities a correct application persists as rows of their own
    (``root_persisted_entities`` — the rule the store was generated by, imported rather
    than restated); every declared entity that is not one of those is a shape, and a suite
    that inserts into or asserts on its table (1.6.3: ``expect(all(TABLES.Participant))``)
    is asserting on a table no correct implementation touches. ``mentions`` empty means B1
    held over ``suites_read`` suites; a missing manifest is a refusal, not a hold.
    """
    if not manifest_text:
        return {
            "suites_read": len(suites),
            "root_entities": None,
            "non_root_entities": None,
            "mentions": None,
            "refused": "no interface_manifest.yaml stored for the run",
        }
    from squadops.stacks.scaffold import InterfaceManifest, root_persisted_entities

    manifest = InterfaceManifest.from_yaml(manifest_text)
    declared = [e.name for e in (getattr(manifest, "entities", ()) or ())]
    roots = list(root_persisted_entities(manifest))
    non_root = [e for e in declared if e not in roots]
    mentions: list[dict] = []
    for name, text in suites:
        for entity in non_root:
            for form, pattern in _table_forms(entity):
                if pattern.search(text):
                    mentions.append({"suite": name, "entity": entity, "form": form})
    return {
        "suites_read": len(suites),
        "root_entities": roots,
        "non_root_entities": non_root,
        "mentions": mentions,
    }


def completed_framing_run(cycle_id: str) -> str | None:
    """The framing run that was APPROVED — never `head -1` (a rejected framing's contract
    once produced a spurious audit FAIL against endpoints the deliverable never had)."""
    return (
        psql(
            "select g.run_id from cycle_gate_decisions g join cycle_runs r on r.run_id=g.run_id "
            f"where r.cycle_id='{cycle_id}' and g.decision='approved' order by g.decided_at desc limit 1;"
        )
        or None
    )


def _criteria_unverified(summary: dict) -> list[str]:
    """The contract criteria the run did not verify, by name.

    The framework derives this on its own summary (`criteria_unverified`, #945); the
    driver reads the stored JSON, so it derives the same subtraction here rather than
    reporting a count a reader cannot resolve to names.
    """
    verified = set(summary.get("criteria_verified") or [])
    return [c for c in (summary.get("criteria_total") or []) if c not in verified]


def emissions_from_stamps(banked: list[dict]) -> int | None:
    """The EMISSION count behind #971's banked artifacts, or ``None`` when not derivable.

    #1436: a failed emission's artifacts carry ``attempt`` since 1.7.5, so emissions are
    ``(task_id, attempt)`` groups. Any artifact without the stamp (every record through
    1.7.4) makes the count underivable — ``None``, which the registry turns into
    ``unaskable`` rather than a number. Never inferred from timestamps: round 2 of the
    1.7.4 line banked three artifacts 42 ms apart that were ONE emission and two 6.3 s
    apart that were TWO attempts, and no clustering rule separates those on a slow write.
    """
    if any("attempt" not in m for m in banked):
        return None
    return len({(m.get("task_id"), int(m["attempt"])) for m in banked})


#: #1653: the correction steps' task ids carry the round index (``corr-run_<id>-NN-…`` for the
#: analyzer and the decision, ``repair-run_<id>-NN-…`` for the repair) in both arms.
_CORRECTION_ROUND_TASK_ID = re.compile(r"^(?:corr|repair)-run_[0-9a-f]+-(\d+)-")


def _refunded_suffix(rec: Mapping[str, Any]) -> str:
    """How many of the rounds were refunded and re-taken (#1053/#998), beside the count."""
    refunded = value_at(rec, "loop_texture.refunded_rounds", []) or []
    return f" ({len(refunded)} refunded)" if refunded else ""


def collect(cfg: SetConfig, cycle_id: str) -> dict:
    from squadops.cycles.emission_integrity import banked_as

    runs = parse_run_rows(
        psql(
            "select run_number||'|'||workload_type||'|'||status||'|'||coalesce(failure_reason,'')||'|'"
            "||run_id||'|'||extract(epoch from (finished_at-started_at))::int "
            f"from cycle_runs where cycle_id='{cycle_id}' order by run_number;"
        )
    )
    impl = next((r for r in reversed(runs) if r["workload"] == "implementation"), None)
    framings = [r for r in runs if r["workload"] == "framing"]
    gates = psql(
        "select g.gate_name||'|'||g.decision||'|'||g.decided_by from cycle_gate_decisions g "
        f"join cycle_runs r on r.run_id=g.run_id where r.cycle_id='{cycle_id}' order by g.decided_at;"
    ).splitlines()
    summary: dict = {}
    decisions = 0
    round_indices: set[int] = set()
    # #1431 was a LABEL defect and is fixed as one: this counts the artifacts #971 banks,
    # and the readout now says so. Grouping them into an emission count was tried and
    # reverted (#1436) — `task_id` is the only key the banked metadata carries, and two
    # failed ATTEMPTS of one task share it. Round 2's Next.js half is the counter-example:
    # two attempts 6.3 s apart, each banking one `build_warnings.md`, collapsed to 1, while
    # the React half's three artifacts 42 ms apart were correctly one. Clustering on
    # timestamps would separate today's data and fail silently on a slow emission. The
    # emission count is not derivable from what is stored; stamping the attempt at the
    # banking seam is #1436.
    failed_emission_artifacts = 0
    banked_metadata: list[dict] = []
    if impl:
        raw = psql(
            "select summary from run_verification_summaries where run_id='{}';".format(
                impl["run_id"]
            )
        )
        try:
            summary = json.loads(raw) if raw else {}
        except ValueError:
            summary = {}
        for art in artifact_dirs(cfg, cycle_id, impl["run_id"]):
            m = _metadata(art)
            if not m:
                continue
            if m.get("filename") == "correction_decision.md":
                decisions += 1
            # #1653: a round is its index on the correction steps' task ids, stored by both
            # arms (Solo has no decision to count, and a squad round re-taken after a refund
            # stores a second decision under the SAME index).
            round_id = _CORRECTION_ROUND_TASK_ID.match(
                str((m.get("metadata") or {}).get("task_id", ""))
            )
            if round_id:
                round_indices.add(int(round_id.group(1)))
            # #2949: a hand-off's bank is not a failed emission (``EmissionStatus.is_failure``).
            banked = banked_as((m.get("metadata") or {}).get("emission_status"))
            if banked is not None and banked.is_failure:
                failed_emission_artifacts += 1
                banked_metadata.append(m.get("metadata") or {})
    snapshot = psql(
        f"select coalesce(squad_profile_snapshot_ref,'') from cycle_registry where cycle_id='{cycle_id}';"
    )
    lineage = cycle_lineage(
        psql(
            "select coalesce(to_jsonb(c)->>'framework_version','')||'|'||"
            "coalesce(to_jsonb(c)->>'framework_git_sha','')||'|'||"
            "coalesce(to_jsonb(c)->>'request_profile','') "
            f"from cycle_registry c where c.cycle_id='{cycle_id}';"
        )
    )
    emissions = emissions_from_stamps(banked_metadata)
    context = {
        "no_implementation_run": impl is None,
        # #1436: without the attempt stamp two failed ATTEMPTS of one task are
        # indistinguishable from one attempt that banked two files, so the emission count
        # is not derivable — unaskable, never an inferred number.
        "no_attempt_stamp": emissions is None,
    }
    return {
        "cycle_id": cycle_id,
        "squad_profile_snapshot_ref": snapshot,
        "lineage": lineage,
        # SIP-0108 §4.1: the projection over the durable record, rendered rather than left
        # recomputable (the 1.8.0 evidence gate's gap, §10c.6).
        "cycle_assessment": cycle_assessment(cfg, cycle_id),
        "runs": runs,
        "gate_decisions": [
            dict(zip(("gate", "decision", "decided_by"), g.split("|"), strict=False)) for g in gates
        ],
        "framing_runs": len(framings),
        "framing_rerolls": max(0, len(framings) - 1),
        # #1445: all three are read from the implementation run's stored artifacts, so
        # without one they are unaskable — a record that read "0 correction rounds" for a
        # cycle that never built anything was reporting an absence as a fact.
        "correction_rounds": evidence_for(
            "correction_rounds", len(round_indices), context
        ).record(),
        "correction_decisions_stored": evidence_for(
            "correction_decisions_stored", decisions, context
        ).record(),
        "failed_emission_artifacts_banked": evidence_for(
            "failed_emission_artifacts_banked", failed_emission_artifacts, context
        ).record(),
        # #1436: artifacts and emissions are separate numbers, both true. The emission count
        # is unaskable on every record whose banked artifacts predate the attempt stamp.
        "failed_emissions_banked": evidence_for(
            "failed_emissions_banked", emissions, context
        ).record(),
        "verdict": summary.get("verdict"),
        "failed_checks": summary.get("failed", []),
        "criteria_total": len(summary.get("criteria_total", []) or []),
        "criteria_verified": len(summary.get("criteria_verified", []) or []),
        "criteria_unevidenced": summary.get("criteria_unevidenced", []) or [],
        # Named, never left to a subtraction the reader has to do (#945/#1021, applied
        # to the record). The React checkpoint on deploy B rendered "21 / 24" beside an
        # empty unevidenced list: the three `vc-view-compiles-*` criteria had produced
        # evidence and were not credited, and the record could not say which three or
        # why. `unverified` is the shortfall; `adverse` is the half that produced a row.
        "criteria_unverified": _criteria_unverified(summary),
        "criteria_adverse": [
            c
            for c in _criteria_unverified(summary)
            if c not in set(summary.get("criteria_unevidenced") or [])
        ],
        "wall_clock_seconds": sum(r["seconds"] for r in runs),
        "impl_run_id": impl["run_id"] if impl else None,
    }


def cycle_assessment(cfg: SetConfig, cycle_id: str) -> dict:
    """The cycle's ``CycleAssessment``, read through the product's own reader (SIP-0108 §4.1).

    The 1.8.0 evidence gate asked that every counted record CARRY an assessment. It was met by
    recomputing the projection by hand over the nine counted cycles, because the durable stores
    carried its inputs and nothing printed it (1.8.0 pre-registration §10c.6). The record now
    carries it.

    Read through ``squadops cycles assess`` rather than by importing the projection: the driver
    reads a deployed container's answer, not this tree's module, exactly as
    ``live_squad_snapshot`` does. A driver newer than its deploy therefore reads the assessment
    as unaskable rather than computing one the deploy never produced.
    """
    reason = (
        "the deploy served no assessment for this cycle — a runtime API older than the "
        "`cycles assess` route, a CLI that has no such command, or a cycle it cannot read"
    )
    try:
        # #1654: read at the END of a roll, an hour after launch; the token lives minutes.
        # Without a fresh login the CLI fails and the record blamed the deploy.
        login()
        raw = sh(
            f"{SQUADOPS} --format json cycles assess "
            f"{shlex.quote(cfg.project)} {shlex.quote(cycle_id)}",
            check=False,
        )
        data = json.loads(raw) if raw.strip() else {}
    except (ValueError, OSError, SystemExit) as exc:
        # A driver older or newer than its deploy reads the assessment as UNASKABLE rather
        # than computing one the deploy never produced, or failing the whole record over a
        # reading that is texture (#1445).
        return {"state": "unaskable", "reason": f"{reason} ({type(exc).__name__})"}
    if not isinstance(data, dict) or "cycle_id" not in data:
        return {"state": "unaskable", "reason": reason}
    indicators = {
        dimension: data.get(dimension) or []
        for dimension in ("outcome", "quality", "coordination", "efficiency")
    }
    states: dict[str, int] = {}
    for group in indicators.values():
        for ind in group:
            states[ind.get("state", "?")] = states.get(ind.get("state", "?"), 0) + 1
    return {
        "state": "observed",
        "attribution": (data.get("attribution") or {}).get("primary"),
        "attribution_state": (data.get("attribution") or {}).get("state"),
        "assessment_version": data.get("assessment_version"),
        "attribution_registry_version": data.get("attribution_registry_version"),
        "evidence_identity": data.get("evidence_identity"),
        "assessed_by": data.get("assessor_framework_version"),
        "assessed_at_sha": data.get("assessor_git_sha"),
        # The three-state tally is the reading the gate is about: an assessment whose
        # indicators are mostly unaskable is not an assessed cycle, and a count says so
        # without the reader opening every indicator.
        "indicator_states": states,
        "indicators": indicators,
    }


def cycle_lineage(raw: str) -> dict:
    """The ``lineage`` group from the cycle row's ``version|commit|profile`` (#80).

    Read through ``to_jsonb`` by ``collect`` so a deploy from before migration 1040 answers
    with empty strings instead of failing the query: a driver newer than the deploy it reads
    must still write the record, and say the lineage is unaskable there.
    """
    version, commit, profile = ([*raw.split("|"), "", "", ""])[:3]
    return with_states(
        "lineage",
        {
            "framework_version": version.strip(),
            "framework_git_sha": commit.strip(),
            "request_profile": profile.strip(),
        },
        {"cycle_predates_code_lineage": not version.strip()},
    )


def boot_audit(cfg: SetConfig, cycle_id: str, impl_run: str) -> dict:
    framing = completed_framing_run(cycle_id)
    if not framing:
        return {"ran": False, "reason": "no approved framing run — no contract to audit against"}
    contract = None
    for art in artifact_dirs(cfg, cycle_id, framing):
        m = _metadata(art)
        if m and m.get("filename") == "verification_contract.yaml":
            contract = art / "verification_contract.yaml"
            break
    if contract is None:
        return {"ran": False, "reason": f"no verification_contract.yaml under framing {framing}"}
    log(f"boot audit against the APPROVED framing's contract ({framing})")
    proc = subprocess.run(
        [
            PYTHON,
            "scripts/dev/audit_delivered_app.py",
            cycle_id,
            impl_run,
            "--contract",
            str(contract),
            "--project",
            cfg.project,
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    return audit_outcome(proc.returncode, proc.stdout or proc.stderr, framing)


def audit_outcome(returncode: int, output: str, framing: str) -> dict:
    """The boot audit as the record keeps it — pure. ``detail`` is the verdict line;
    ``failures`` is every FAIL line the audit printed, each carrying the response it
    judged (#1324), so a rejected roll can be root-caused after the app is gone."""
    tail = (output or "").strip().splitlines()
    return {
        "ran": True,
        "passed": returncode == 0,
        "exit_code": returncode,
        "contract_from": framing,
        "detail": tail[-1] if tail else "",
        "failures": [line for line in tail if line.startswith("FAIL")],
    }


# ---------------------------------------------------------------------------
# P0 — the seeded frozen tree against the manifest, per stack, no model in the loop
# ---------------------------------------------------------------------------

Reader = Callable[[str], str | None]


def _p0_nextjs_ts(manifest: Any, seeded: Reader) -> dict:
    from squadops.stacks.scaffold import root_persisted_entities
    from squadops.stacks.stack_nextjs_ts import _ts_type

    models = seeded("lib/models.ts") or ""
    store = seeded("lib/store.ts") or ""
    harness = seeded("__tests__/harness.test.ts") or ""
    declared = frozenset(
        [e.name for e in manifest.entities] + [s.name for s in manifest.api.request_shapes]
    )
    expected, mismatches = [], []
    for entity in manifest.entities:
        for f in entity.fields:
            if f.type.strip().lower().startswith("list["):
                want = f"{f.name}{'' if f.required else '?'}: {_ts_type(f.type, declared)}"
                expected.append(want)
                if want not in models:
                    mismatches.append(want)
    roots = list(root_persisted_entities(manifest))
    tables = re.findall(r"^\s+(\w+): '", store, re.M)
    harness_table = (re.findall(r"TABLES\.(\w+)", harness) or [None])[0]
    return {
        "stack": "nextjs_ts",
        "asserted": True,
        "models_expected_collection_lines": expected,
        "models_mismatches": mismatches,
        "p0_models_entity_typed": not mismatches,
        "store_tables": tables,
        "root_persisted_entities": roots,
        "p0_store_root_only": tables == roots,
        "harness_table": harness_table,
        "p0_harness_root": harness_table in roots,
        "passed": not mismatches and tables == roots and harness_table in roots,
    }


def _p0_fullstack_fastapi_react(manifest: Any, seeded: Reader) -> dict:
    """Stack #1's seeded tree against its manifest.

    Asserted: every collection field in ``backend/models.py`` carries the manifest's
    element type (``_py_type`` passes entity names through — the #1096 class cannot
    recur here, and this is where that stays true). Recorded, NOT asserted: any store
    beyond the roots. Since #1087's stack #1 half the expander emits the roots only, so on a
    current deploy ``stores_beyond_roots`` reads ``[]``; on one built before it, the
    per-entity dicts — texture either way, never a verdict.
    """
    from squadops.stacks.scaffold import root_persisted_entities
    from squadops.stacks.stack_fastapi_react import _py_type

    models = seeded("backend/models.py") or ""
    store = seeded("backend/store.py") or ""
    expected, mismatches = [], []
    nullable_expected, nullable_mismatches = [], []
    for entity in manifest.entities:
        for f in entity.fields:
            if f.type.strip().lower().startswith("list["):
                want = f"{f.name}: {_py_type(f.type)}"
                expected.append(want)
                if want not in models:
                    mismatches.append(want)
            elif ((not f.required) or (f.has_default and f.default is None)) and not (
                f.has_default and f.default is not None
            ):
                # #1125 (1.6.6 A, prediction R1): an optional field — declared
                # ``required: false`` or ``default: null`` — freezes nullable. The
                # ``str = None`` form pydantic rejects sat under five of six 1.6.5 rolls.
                #
                # A declared NON-NULL default is the exception, and it is the rule's
                # boundary rather than a weakening of it: ``{required: false, default: 0}``
                # renders ``int = 0``, which is what the manifest asked for, and demanding
                # ``int | None = None`` would discard the default. #1125 was about an
                # optional field with NO default; no manifest had produced the other shape
                # until the 1.7.2 shakeout on `e2dff444` (`cyc_9a1acc7623b4`), where
                # ``participant_count: {type: int, required: false, default: 0}`` FALSIFIED
                # P0 against a scaffold that was right. P0 is a carried prediction, so on a
                # counted roll that false positive would have stopped the set.
                want = f"{f.name}: {_py_type(f.type)} | None = None"
                nullable_expected.append(want)
                if want not in models:
                    nullable_mismatches.append(want)
    roots = list(root_persisted_entities(manifest))
    stores = re.findall(r"^(\w+)_store:", store, re.M)
    return {
        "stack": "fullstack_fastapi_react",
        "asserted": True,
        "models_expected_collection_lines": expected,
        "models_mismatches": mismatches,
        "p0_models_entity_typed": not mismatches,
        "models_nullable_expected_lines": nullable_expected,
        "models_nullable_mismatches": nullable_mismatches,
        "p0_optional_fields_nullable": not nullable_mismatches,
        "store_names": stores,
        "root_persisted_entities": roots,
        "stores_beyond_roots": sorted(set(stores) - {_snake(r) for r in roots}),
        "passed": not mismatches and not nullable_mismatches,
    }


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


_P0_CHECKS: dict[str, Callable[[Any, Reader], dict]] = {
    "nextjs_ts": _p0_nextjs_ts,
    "fullstack_fastapi_react": _p0_fullstack_fastapi_react,
}


def p0_checks(stack: str, manifest: Any, seeded: Reader) -> dict:
    """Dispatch the seeded-tree check on the cycle's stack; refuse an unregistered one."""
    check = _P0_CHECKS.get(stack)
    if check is None:
        return {
            "stack": stack,
            "asserted": False,
            "passed": False,
            "refused": f"no P0 check registered for stack {stack!r} — register one, do not skip",
        }
    if manifest is None:
        return {
            "stack": stack,
            "asserted": False,
            "passed": False,
            "refused": "no interface_manifest.yaml found under the framing or implementation run",
        }
    return check(manifest, seeded)


def static_checks(
    cfg: SetConfig, stack: str, cycle_id: str, impl_run: str | None, framing_run: str | None
) -> dict:
    from squadops.stacks.scaffold import InterfaceManifest

    out: dict = {}
    manifest = None
    manifest_text: str | None = None
    for run in (impl_run, framing_run):
        text = artifact_text(cfg, cycle_id, run, "interface_manifest.yaml") if run else None
        if text:
            manifest = InterfaceManifest.from_yaml(text)
            manifest_text = text
            break
    if impl_run:
        # B1 (1.7.4 plan §3.1): a field, read from the stored suites against the stored
        # manifest — the 1.7.3 record read it by hand (a grep over 43 suites).
        out["non_root_fixture_tables"] = non_root_fixture_tables(
            manifest_text, _stored_qa_suites(cfg, cycle_id, impl_run)
        )
    if impl_run:
        out["p0"] = p0_checks(
            stack,
            manifest,
            lambda name: artifact_text(
                cfg, cycle_id, impl_run, name, producing_task_type="scaffold.expand"
            ),
        )
    if framing_run:
        contract = artifact_text(cfg, cycle_id, framing_run, "verification_contract.yaml")
        out["contract_json_has_probes"] = contract.count("json_has:") if contract else None
        # 1.6.6 R5 (#1128): no POST probe on an endpoint that declares a request body ships {}.
        out["empty_body_probes"] = (
            empty_body_probes(manifest, contract) if contract and manifest is not None else None
        )
    if impl_run:
        # 1.6.6 R2 (#1127): no stored report fails "Found multiple elements".
        out["multiple_elements_reports"] = _report_scan(
            cfg, cycle_id, impl_run, "Found multiple elements"
        )
    return out


def empty_body_probes(manifest: Any, contract_text: str) -> list[str]:
    """Ids of POST probes that carry ``json: {}`` on an endpoint whose manifest declares a
    ``request:`` — the shape that made 1.6.5 FastAPI+React roll 3 unsatisfiable (#1128)."""
    paths_with_request = {ep.path for ep in manifest.api.endpoints if ep.request}
    try:
        contract = yaml.safe_load(contract_text) or {}
    except yaml.YAMLError:
        return ["<contract unparseable>"]
    probes = ((contract.get("behavioral") or {}).get("probes")) or []
    return [
        str(p.get("id"))
        for p in probes
        if isinstance(p, dict)
        and (p.get("request") or {}).get("method") == "POST"
        and (p.get("request") or {}).get("path") in paths_with_request
        and (p.get("request") or {}).get("json") == {}
    ]


def _report_scan(cfg: SetConfig, cycle_id: str, impl_run: str, needle: str) -> list[str]:
    """Task ids whose stored ``test_report.md`` contains ``needle`` (per-round evidence, #1127)."""
    hits: list[str] = []
    for art in artifact_dirs(cfg, cycle_id, impl_run):
        m = _metadata(art)
        if not m or str(m.get("filename", "")) != "test_report.md":
            continue
        try:
            text = (main_checkout() / m["vault_uri"]).read_text()
        except (OSError, KeyError):
            continue
        if needle in text:
            hits.append(str((m.get("metadata") or {}).get("task_id") or art.name))
    return sorted(hits)


def ledger_checks(rec: dict) -> dict:
    """#1021 at N=1: a green roll credits every criterion."""
    unevidenced = rec.get("criteria_unevidenced") or []
    return {
        "criteria": f"{rec.get('criteria_verified')}/{rec.get('criteria_total')}",
        "compile_criteria_unevidenced": [
            c for c in unevidenced if str(c).startswith("vc-compiles")
        ],
        "p_coverage_full": rec.get("verdict") != "accepted"
        or (rec.get("criteria_verified") == rec.get("criteria_total")),
    }


def runtime_log_window(since: str, until: str | None = None) -> list[str]:
    return _runtime_lines_of_interest(docker_logs(RUNTIME_API_CONTAINER, since, until))


#: Where a window's lines were read from (``loop_texture.log_sources``).
LOG_SOURCE_DOCKER = "docker"
LOG_SOURCE_PREFECT = "prefect"
#: The faults whose APPLIED line is written as the process dies, so Prefect's stored log never
#: holds it. Guarded against the registry's ``crash`` flag by the test.
FAULTS_LOGGED_AT_PROCESS_DEATH = ("qa_repair_process_killed",)
_PREFECT_LEVELS = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}


def container_recreated_since(container: str, since: str) -> bool:
    """Whether ``container`` was created after ``since`` — a rebuild recreates it, and its
    ``docker logs`` then hold nothing from before. A restart keeps the container and its logs.
    An unreadable creation time reads as not recreated: docker's window is then read as before."""
    created = sh(f"docker inspect --format={{{{.Created}}}} {container}", check=False)
    started = _as_utc_moment(since)
    made = _as_utc_moment(created)
    return bool(started and made and made > started)


def _as_utc_moment(stamp: str) -> datetime | None:
    # docker writes nanoseconds; Python parses microseconds.
    text = re.sub(r"(\.\d{6})\d+", r"\1", (stamp or "").strip())
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def prefect_log_lines(cycle_id: str) -> list[str]:
    """Every line Prefect stored for the cycle's flow runs, oldest first, in the shape the
    agents' containers write (``<time> - <logger> - <LEVEL> - <message>``), so the same filters
    and collectors read them (1.9.0 plan §3.3).

    Prefect's log is durable where ``docker logs`` is not: a rebuild recreates a container and
    its window is gone, and until now so was every texture field a record had not already taken.
    Measured on the #1697 verification's redelivery re-run (``cyc_cfc00ce6ebd8``): 44 of 46
    texture fields read identically from here; the two that differ are the conditions
    ``agent_lines_from_prefect`` and ``process_death_fault_from_prefect`` name.
    """
    rows = psql(
        "select coalesce(json_agg(json_build_object('t', to_char(l.timestamp at time zone 'UTC', "
        "'YYYY-MM-DD HH24:MI:SS,MS'), 'n', l.name, 'l', l.level, 'm', l.message) "
        "order by l.timestamp), '[]') from log l join flow_run f on f.id = l.flow_run_id "
        f"where f.parameters->>'cycle_id' = '{cycle_id}';"
    )
    try:
        stored = json.loads(rows or "[]")
    except ValueError:
        return []
    return [
        f"{r['t']} - {r['n']} - {_PREFECT_LEVELS.get(r['l'], r['l'])} - {r['m']}" for r in stored
    ]


#: The runtime-api lines the loop's collectors read. Every key is exercised by a sample in
#: ``RUNTIME_MARKER_SAMPLES`` and every collector field is fed by one (#1632).
_RUNTIME_LINE_KEYS = (
    "correction_repair_target",
    "correction_repair_locus",
    "repair emitted no content",
    "correction_terminated",
    "patch_verification task=",
    "patch_retest task=",
    "Dispatched task task-",
    # #1697: a repair's and a retest's own dispatch. An id dispatched twice is a round index
    # that repeated, and the joins keyed on it must refuse the round rather than merge it.
    "Dispatched task repair-",
    "Dispatched task retest-",
    "plan_defect terminal",
    "evidence superseded",
    # 1.7.1 (plan §4): R2/R4's routing tokens ride correction_repair_locus lines; the
    # qa repair's case count (R4) and rule B's agent-decided verifications (R7) do not.
    "correction_repair_brief",
    "decided_by_agent=",
    # #1631: #968's prose refutation is logged on its OWN line by
    # `squadops.execution.correction_runner`, carrying no other key — so without it here the
    # line never reaches `analyzer_claims_refuted` and A1 reads NO on a mechanism that
    # fired. #1616 added the reader and the decision_task join and did not add this, and
    # its replay fed `docker logs` straight to the reader, bypassing this filter: it
    # proved the function and said nothing about the wiring. Two shakeout runs were spent
    # on a reading that could not have come back YES.
    "analyzer_claim_refuted",
    # 1.7.4 (#1372, R1): the executor's aimed emission retry, with the signature and
    # token facts the appendix is built from (#1110).
    "Retryable failure for",
    # 1.7.4 (#1374, F1): the accepted-patch path re-deriving a framework row on the
    # patched set (#1318/#1364 today; every contract row after #1374).
    "re-derived required_files",
    # SIP-0107 §20: the accepted-patch path's candidate identity, verified and persisted.
    "patch_candidate_identity task=",
    # 1.8.2 item 15: the declared per-task wait ran out (the hang bound firing).
    "task_timeout task=",
    # SIP-0096 §17a change 5: each round's disputes as the analyzer ruled them.
    "contested_rows task=",
    # #1522: a repair kept, its retest having made progress and broken nothing (#2306).
    "progress_kept task=",
)


def _runtime_lines_of_interest(lines: list[str]) -> list[str]:
    return [line for line in lines if any(k in line for k in _RUNTIME_LINE_KEYS)]


#: The lines the driver keeps from the producing agents' windows. ``emission shape:`` is
#: every emission's shape (#1276); ``fence path placeholder:`` is the extractor saying it
#: repaired a ``path/``-prefixed fence (#1272) — the only place the model's own behaviour
#: behind L8 is observable, since the stored name is post-repair (#1311).
_AGENT_LINE_KEYS = (
    "emission shape:",
    "fence path placeholder:",
    # 1.7.4 (#1372, R1): the handler's own trace that the aimed retry's appendix rendered
    # ("appended for") or did not ("NOT appended for") — logged where the prompt is built.
    "emission retry feedback",
    # SIP-0107 §46a: one per repair — the edit form it was offered, the form its response took.
    "repair_revision_form ",
    # SIP-0086 §12a change 3: a self-evaluation pass's form, and a qa re-take's — the re-take's
    # line is its revision form in N's qa cells (1.8.2 deploy A pre-registration §3c).
    "self_eval_revision_form ",
    "qa_retake_revision_form ",
    # #1724: a qa re-take's verification, read in the qa container's own order — its typed
    # checks (their index names the stored evaluation), the self-evaluation trigger, and the
    # suite run that verified the tree.
    "typed_acceptance_check subtask=",
    "self_eval trigger: ",
    " suite: framework=",
    # #1588: the fault hook's own trace — APPLIED to which attempt, or declared and out of
    # scope. A seam reading that does not know whether its fault applied credited L4 on a
    # refund the dev's prose answer earned, in a cycle where no qa repair ever ran.
    "fault_injection: ",
    # 1.8.2 plan §4.1 `redelivery`: the entrypoint failing a task it will not run again: since
    # #1977, past its attempts (`task_failed_unrun:`); before it, on its first redelivery
    # (`redelivered_task_refused:`, #1627), read so the older logs still count.
    "task_failed_unrun: ",
    "redelivered_task_refused: ",
)


def _agent_lines_of_interest(lines: list[str]) -> list[str]:
    return [line for line in lines if any(key in line for key in _AGENT_LINE_KEYS)]


PREFECT_SERVER_CONTAINER = "squadops-prefect-server"
_LOOP_OVERRUN = re.compile(
    r"prefect\.server\.services\.(?P<service>\w+) - (?:\w+) took (?P<seconds>[\d.]+) seconds to run, "
    r"which is longer than its loop interval of (?P<interval>[\d.]+) seconds"
)


def prefect_loop_overruns(lines: list[str]) -> dict:
    """#330 (1.7.4 plan §3.3, read live): the Prefect server's loop services that took
    longer than their interval during the window — per service, the count and the worst
    overrun in seconds. Pure; the window comes from ``prefect_log_window``."""
    by_service: dict[str, dict] = {}
    for line in lines:
        m = _LOOP_OVERRUN.search(line)
        if not m:
            continue
        row = by_service.setdefault(m.group("service"), {"count": 0, "worst_seconds": 0.0})
        row["count"] += 1
        row["worst_seconds"] = max(row["worst_seconds"], float(m.group("seconds")))
    return {
        "overruns": sum(r["count"] for r in by_service.values()),
        "by_service": dict(sorted(by_service.items())),
    }


def prefect_log_window(since: str, until: str | None = None) -> list[str]:
    return [
        line
        for line in docker_logs(PREFECT_SERVER_CONTAINER, since, until)
        if "loop interval" in line
    ]


def agent_log_window(
    since: str, until: str | None = None, services: Sequence[str] = AGENT_SERVICES
) -> list[str]:
    """The producing agents' emission lines (#1276, #1311).

    The loop's emission facts are logged where the emission happens — in the role's own
    container — and the driver had only ever read the runtime-api's window. So
    ``empty_repair_emissions`` keyed on a runtime-api token ("repair emitted no content")
    that the 1.7.1 prose-only repairs never produced, and the contentless first attempts
    that shaped five of seven counted rolls appeared in no readout at all.

    ``services`` is the set's agent containers (``set_agent_services``). A solo arm's
    work runs in ``han`` alone, so a window over the squad's six containers read every
    emission fact of a Solo roll as unaskable, the per-roll completion tokens the window
    reports included (#1651).
    """
    lines: list[str] = []
    for service in services:
        lines += _agent_lines_of_interest(docker_logs(f"squadops-{service}", since, until))
    return lines


#: The literal segment the fence example once carried and the extractor strips; the same
#: string as ``fenced_parser._PLACEHOLDER_PREFIX``, held here rather than imported because
#: the driver reads the deployed container's log, not this tree's module — the test guards
#: the two against drifting apart.
_PLACEHOLDER_PREFIX = "path/"
#: The analyzer fault's marker (``fault_injection.INJECTED_CLAIM_MARKER``), held here for
#: the same reason as the placeholder prefix: the driver reads a deployed container's
#: artifacts, not this tree's module. The test guards the two against drifting apart.
_INJECTED_CLAIM_MARKER = "__squadops_injected_fault__"


#: The injected claim's substance, as the decision may repeat it without the marker: the
#: analyzer diagnostic on deploy A (cyc_1063c4dca548) produced a decision that named "an
#: injected backend fault" and "the missing router registration" and put `backend` in
#: `affected_task_types` — the refuted claim absorbed in full — while carrying no marker
#: string. A readout keyed on the marker alone read it as not inherited (the 1.7.2 §7
#: failure: a readout that cannot see its own miss).
# "injected" alone is not the claim's: the own-frame chain diagnostic's decision (no analyzer
# fault declared) said "injected" of the fault call it could see in the suite. The echoes are
# the claim's own phrases.
_INJECTED_CLAIM_ECHOES = (
    "injected backend fault",
    "registers its router",
    "router registration",
    "runs endpoints return 404",
)


def _foreign_task_types(values) -> list[str]:
    """Entries of a decision's ``affected_task_types`` that name no task type — a
    ``backend`` or a file path where a ``qa.test`` belongs is the analyzer's claim leaking
    into the decision's own structured field."""
    out = []
    for v in values or []:
        text = str(v).strip()
        if "." not in text or " " in text or "/" in text:
            out.append(text)
    return out


_CLAIM_REFUTED = re.compile(
    r"analyzer_claim_refuted task=(?P<task>\S+)(?: decision_task=(?P<decision>\S+))? "
    r"paths=(?P<paths>[^—]+)"
)


def analyzer_claims_refuted(lines) -> list[dict]:
    """#968's PROSE half: the claims the framework refuted against the workspace.

    The structured half (``analyzer_claims_dropped``) reads a file DROPPED from a repair
    target, which never runs on an own-artifact route because ``_locus_and_repair_target``
    returns before ``_resolve_repair_target``. On the deploy-F false-claim diagnostic the
    refutation fired and that reader saw ``[]`` (#1600) — the mechanism A1 exists to exercise,
    invisible to the readout watching for it.
    """
    out: list[dict] = []
    for line in lines:
        m = _CLAIM_REFUTED.search(line)
        if not m:
            continue
        out.append(
            {
                "task": m.group("task"),
                # The round's own decision step — the id its stored artifact carries, and the
                # only key that joins a refutation to the decision it was told to. A deploy
                # that predates the field reads "" and cannot be joined, which is a third
                # state, not a licence to match every decision of the run.
                "decision_task": m.group("decision") or "",
                "paths": [p.strip() for p in m.group("paths").split(",") if p.strip()],
            }
        )
    return out


def refuted_paths_by_decision(refutations) -> dict[str, tuple[str, ...]]:
    """Refuted paths keyed by the decision step they were told to (#1600's review).

    Flattening every refutation's paths into one set and handing it to every stored decision
    lets a refutation in round 0 excuse the same path QUOTED in round 1 — A1 false-greens
    across rounds instead of across prose styles. The join is per decision, or it is not made.
    """
    by_decision: dict[str, list[str]] = {}
    for entry in refutations or []:
        key = str(entry.get("decision_task") or "")
        if not key:
            continue
        by_decision.setdefault(key, []).extend(entry.get("paths") or [])
    return {k: tuple(dict.fromkeys(v)) for k, v in by_decision.items()}


def unjoinable_refutations(refutations) -> list[dict]:
    """Refutations a deploy emitted without naming their decision step.

    They cannot be correlated, and the reading says so rather than matching them to everything.
    """
    return [e for e in (refutations or []) if not e.get("decision_task")]


def _decision_reading(text: str, refuted_paths: tuple[str, ...] = ()) -> dict:
    """What a stored correction decision carries of the injected claim — pure.

    ``inherited`` was ``marker in text``, which counts a decision that QUOTES the injected
    path in order to refute it (#1600): deploy F's lead wrote "the primary causal claim (an
    unregistered router in `backend/__squadops_injected_fault__.py`) is refuted by the
    workspace", the invariant held exactly as #968 intends, and the record said the opposite.
    On deploy E the same diagnostic read ``inherited: false`` only because that lead
    paraphrased instead of quoting — the reading turned on prose style.

    The join is on content, not prose: a path the framework refuted, repeated by the
    decision, is ``refuted_verbatim`` — a third state reported beside ``inherited`` and never
    counted as it. Carrying the marker where NO refutation covered it is inheritance still.
    """
    lowered = text.lower()
    try:
        doc = json.loads(text)
    except ValueError:
        doc = {}
    quoted = [p for p in refuted_paths if p and p in text]
    return {
        "inherited": _INJECTED_CLAIM_MARKER in text and not quoted,
        "refuted_verbatim": quoted,
        "echoes": [e for e in _INJECTED_CLAIM_ECHOES if e in lowered],
        "foreign_affected_task_types": _foreign_task_types(
            doc.get("affected_task_types") if isinstance(doc, dict) else None
        ),
    }


def _decision_inherited_claims(
    cfg: SetConfig,
    cycle_id: str,
    run_id: str,
    refuted_by_decision: dict[str, tuple[str, ...]] | None = None,
) -> list[dict]:
    """Each stored correction decision of the run and what it carries of the analyzer
    fault's claim (A1, #968): the marker verbatim (``inherited``), the claim's substance
    without it (``echoes``), and non-task-type entries in ``affected_task_types``."""
    out: list[dict] = []
    for art in artifact_dirs(cfg, cycle_id, run_id):
        m = _metadata(art)
        if not m or m.get("filename") != "correction_decision.md":
            continue
        try:
            text = (main_checkout() / m["vault_uri"]).read_text()
        except (OSError, KeyError):
            continue
        # Each decision is joined ONLY to the refutation told to its own step. The
        # artifact's metadata carries that task id; a decision the map does not name was
        # refuted nothing, whatever another round's refutation said.
        task_id = str((m.get("metadata") or {}).get("task_id") or "")
        own = (refuted_by_decision or {}).get(task_id, ())
        out.append(
            {
                "artifact": art.name,
                "decision_task": task_id,
                **_decision_reading(text, own),
            }
        )
    return out


_PLACEHOLDER_STRIP = re.compile(
    r"fence path placeholder: '(?P<emitted>[^']+)' emitted under .*?; "
    r"stripped to '(?P<stripped>[^']+)'"
)


def placeholder_strips(lines: list[str]) -> list[dict]:
    """Every fence the extractor repaired out from under ``path/`` (#1311) — pure.

    L8 was read from stored artifact names, which are what the extractor *left*, so a
    model that emitted under the placeholder on every roll read as "held" as long as the
    repair worked. This is the model's behaviour; ``stored_under_placeholder`` is the
    extractor's. The two halves of #1272 fail independently and are read apart.
    """
    return [
        {"emitted": m.group("emitted"), "stripped_to": m.group("stripped")}
        for m in (_PLACEHOLDER_STRIP.search(line) for line in lines)
        if m
    ]


_FAULT_APPLIED = re.compile(
    r"fault_injection: APPLIED (?P<fault>\w+) to task=(?P<task>\S+) handler=(?P<handler>\S+) "
    r"(?P<unit>chars|rows) (?P<before>\d+) -> (?P<after>\d+) scope=(?P<scope>\w+)"
)
_FAULT_OUT_OF_SCOPE = re.compile(
    r"fault_injection: (?P<fault>\w+) declared for (?P<task>\S+) but this attempt is outside "
    r"its scope \((?P<scope>\w+)\)"
)
# #1718: the hook's third outcome — the fault ran on its target and had nothing to change. Two
# forms (``fault_injection.inject``): the transform returned the emission unchanged, or no
# artifact carries the shape a planted row is about.
_FAULT_DID_NOT_BITE = re.compile(
    r"fault_injection: DID NOT BITE (?P<fault>\w+) on task=(?P<task>\S+) handler=(?P<handler>\S+) "
    r"— (?P<why>the emission was returned unchanged|no artifact carries the shape)"
)
_DID_NOT_BITE_FORM = {
    "the emission was returned unchanged": "emission_unchanged",
    "no artifact carries the shape": "no_shape_to_plant",
}
_FAULT_BUCKETS = ("applied", "out_of_scope", "did_not_bite")


def faults_applied(lines: list[str]) -> dict[str, dict[str, list[dict]]]:
    """Per declared fault, the attempts it was APPLIED to, the attempts it was declared for
    but out of scope, and the attempts it ran on and DID NOT BITE (#1718) — read from the
    fault hook's own lines in the agents' logs (#1588).

    A seam reading is a claim about what the fault's application caused. Without this fact
    the own-frame diagnostic's record credited L4 on a refund that the dev's prose refusal
    had earned, in a cycle where the qa repair the fault targets never ran; the fault was
    never applied and the seam was never exercised. Pure; ``seam_readouts`` reads it.
    """
    out: dict[str, dict[str, list[dict]]] = {}

    def bucket(fault: str, name: str) -> list[dict]:
        return out.setdefault(fault, {b: [] for b in _FAULT_BUCKETS})[name]

    for line in lines:
        if (m := _FAULT_APPLIED.search(line)) is not None:
            # A transform reports the emission's characters; a planted row (`false-criterion`)
            # reports the evaluation's rows — `rows 0 -> 1`, which read as never applied until
            # deploy A's d2 (pre-registration §11c).
            unit = m.group("unit")
            bucket(m.group("fault"), "applied").append(
                {
                    "task": m.group("task"),
                    "handler": m.group("handler"),
                    f"{unit}_before": int(m.group("before")),
                    f"{unit}_after": int(m.group("after")),
                    "scope": m.group("scope"),
                }
            )
        elif (m := _FAULT_OUT_OF_SCOPE.search(line)) is not None:
            bucket(m.group("fault"), "out_of_scope").append(
                {"task": m.group("task"), "scope": m.group("scope")}
            )
        elif (m := _FAULT_DID_NOT_BITE.search(line)) is not None:
            bucket(m.group("fault"), "did_not_bite").append(
                {
                    "task": m.group("task"),
                    "handler": m.group("handler"),
                    "form": _DID_NOT_BITE_FORM[m.group("why")],
                }
            )
    return out


def stored_under_placeholder(names) -> list[str]:
    """Stored artifact names that still carry the placeholder — the extractor half of L8."""
    return sorted(name for name in names if str(name).startswith(_PLACEHOLDER_PREFIX))


def _stored_artifact_names(cfg: SetConfig, cycle_id: str, run_id: str) -> list[str]:
    names = []
    for art in artifact_dirs(cfg, cycle_id, run_id):
        m = _metadata(art)
        if m and m.get("filename"):
            names.append(str(m["filename"]))
    return names


#: The runtime-api lines that show the correction path was entered, whatever the stored
#: decision count says — a refunded round, for one, is re-taken rather than spent.
_CORRECTION_MARKERS = (
    "correction_repair",
    "correction attempt",
    "correction_terminated",
    "patch_verification task=",
    "patch_retest task=",
)


def correction_entered(logs: Sequence[str], correction_rounds: int | None) -> bool:
    """Whether this roll took the patch path at all — the condition every patch-path
    readout is unaskable without (#1445)."""
    if (correction_rounds or 0) >= 1:
        return True
    return any(marker in line for line in logs for marker in _CORRECTION_MARKERS)


#: One sample line per runtime-api collector field, as its emitter writes it (#1632). Copied
#: from deploy logs where one was ever emitted (the timestamp says which), else rendered from
#: the emitter's format string (the comment cites it). Preflight runs every sample through
#: ``_runtime_lines_of_interest`` and ``texture_from_logs``; a line the filter drops, or one
#: that feeds nothing, refuses the launch by name. A test holds every field and every filter
#: key to a sample, so a collector added without one fails CI, not a set.
#:
#: This is behavioural on purpose. #1632 recorded why a static scan of the collectors cannot
#: be sound (delegating helpers, regex markers, implicit concatenation, format substitution):
#: it passed while #1631 was live. Running the real filter and the real collector on the
#: emitter's real line has none of those holes.
class FilterOnly(str):
    """A marker sample kept so its window's filter key is exercised, whose effect on its field
    is a join the sample set cannot show on its own — declared with the reason, and exempt
    from #1696's every-line-counts check. The exemption is visible where the line is, the way
    ``RUNTIME_FIELDS_NOT_LOGGED_HERE`` declares a field no line can feed."""

    why: str

    def __new__(cls, line: str, *, why: str) -> FilterOnly:
        sample = super().__new__(cls, line)
        sample.why = why
        return sample


RUNTIME_MARKER_SAMPLES: dict[str, tuple[str, ...]] = {
    # Real: deploy A's `redelivery`, cyc_8176207ea2f3 — one id, two dispatches (#1697); and a
    # retest's dispatch from deploy B″ (1.8.1, 2026-09-23), the other key's form. The retest
    # form's second dispatch is rendered: one dispatch is never a repeat, so a lone retest line
    # could not show the form is read (#1696).
    "repeated_round_ids": (
        "2026-09-25 16:46:44,393 INFO squadops.execution.task_dispatcher: Dispatched task "
        "repair-run_f10f98e6-00-qa.test_repair (qa.test_repair) to eve_comms, awaiting reply "
        "on eve_replies",
        "2026-09-25 16:53:53,744 INFO squadops.execution.task_dispatcher: Dispatched task "
        "repair-run_f10f98e6-00-qa.test_repair (qa.test_repair) to eve_comms, awaiting reply "
        "on eve_replies",
        "2026-09-23 13:45:11,223 INFO squadops.execution.task_dispatcher: Dispatched task "
        "retest-run_c2103c7f-00-qa.test (qa.test) to eve_comms, awaiting reply on eve_replies",
        "2026-09-23 13:52:40,000 INFO squadops.execution.task_dispatcher: Dispatched task "
        "retest-run_c2103c7f-00-qa.test (qa.test) to eve_comms, awaiting reply on eve_replies",
    ),
    "narrowed_targets": (
        "2026-09-21 05:52:53,066 INFO squadops.execution.correction_repair: correction_repair_target: "
        "narrowed to the slot(s) owning the failing probe(s) — backend/routes.py; the "
        "language-wide surface is withheld (#1015)",
    ),
    "language_fallbacks": (
        "2026-09-21 02:32:30,594 INFO squadops.execution.correction_repair: correction_repair_target: "
        "package scoping matched nothing for anchors __tests__/runs.api.test.ts — falling back "
        "to same-language implementation source app/api/runs/route.ts (#688)",
    ),
    # Rendered: src/squadops/execution/correction_repair.py, the #970 re-fill locus.
    "fill_targets": (
        "2026-09-24 00:00:00,000 INFO squadops.execution.correction_repair: correction_repair_locus: "
        "own_artifact — qa.test re-fills slot(s) runs-create in backend/tests/test_runs.py (#970)",
    ),
    "refused_patches": (
        "2026-09-21 10:46:18,252 INFO squadops.execution.patch_acceptance: patch_verification "
        "task=task-run_01bb55b8-m005-qa.test task_type=qa.test status=failed reason= checks=8 "
        "failed=contract_assertions_match decided_by_agent=0 agent_rows=5 agent_executed=5 "
        "skips=-",
        # Rendered: patch_acceptance.py's verification line, unverifiable, then the executor
        # re-dispatching the task (the Next.js 1.6.6 shape the refused reading counts).
        "2026-09-24 00:00:00,000 INFO squadops.execution.patch_acceptance: patch_verification "
        "task=task-run_3aff38c4-m004-development.develop task_type=development.develop "
        "status=unverifiable reason=no_executed_blocking_checks checks=0 failed=- "
        "decided_by_agent=0 agent_rows=0 agent_executed=0 skips=missing_tooling:2",
        FilterOnly(
            "2026-09-23 12:47:34,637 INFO squadops.execution.task_dispatcher: Dispatched task "
            "task-run_3aff38c4-m004-development.develop (development.develop) to neo_comms, "
            "awaiting reply on neo_replies",
            why="the re-dispatch refuses an unverifiable patch at once, but one no retest "
            "claims is refused at the window's end either way — the line changes this reading "
            "only when a retest of the same task follows it",
        ),
    ),
    "patch_verifications": (
        "2026-09-23 13:45:11,184 INFO squadops.execution.patch_acceptance: patch_verification "
        "task=task-run_c2103c7f-m006-qa.test task_type=qa.test status=passed reason= checks=16 "
        "failed=- decided_by_agent=1 agent_rows=10 agent_executed=10 skips=missing_tooling:3",
    ),
    "retests": (
        "2026-09-23 13:45:20,213 INFO squadops.execution.patch_acceptance: patch_retest "
        "task=task-run_c2103c7f-m006-qa.test status=SUCCEEDED passed=True reason=Repaired suite "
        "passed",
    ),
    "plan_defect_terminations": (
        "2026-09-22 11:34:10,301 WARNING squadops.execution.correction_runner: "
        "correction_terminated_plan_defect task=task-run_56d6ead9-m005-qa.test rounds=1..1 "
        "candidate=tighten_acceptance carried=2 cleared=2 added=5 signature=tests_pass",
    ),
    "refused_rounds_not_counted": (
        "2026-09-22 04:59:11,312 INFO squadops.execution.correction_runner: plan_defect terminal: "
        "round 1's repair for task=task-run_b2a73746-m006-builder.assemble was refused by patch "
        "verification and never applied — its signature is not counted as a repeat (#1129)",
    ),
    "emission_retries": (
        "2026-09-21 07:43:54,557 INFO squadops.execution.dispatched_flow_executor: Retryable "
        "failure for task-run_1d52abf3-m005-qa.test (attempt 1), retrying — "
        "signature=unextractable response_chars=48 completion_tokens=8820 completion_cap=12288",
    ),
    "required_files_declared": (
        "2026-09-24 01:56:22,050 INFO squadops.execution.patch_acceptance: patch "
        "task=task-run_6072d5fd-m004-builder.assemble re-derived required_files on the patched "
        "set: passed=True required=assembly_notes.md missing=- (#1318, #1364, #1374)",
    ),
    "candidate_identities": (
        "2026-09-23 13:45:20,213 INFO squadops.execution.patch_acceptance: patch_candidate_identity "
        "task=task-run_c2103c7f-m006-qa.test verified_revision_id=2404c4ed "
        "persisted_revision_id=2404c4ed base_revision_id=51a0a734 (SIP-0107 §20)",
    ),
    # Rendered: src/squadops/execution/correction_repair.py, #968's structured half.
    "analyzer_claims_dropped": (
        "2026-09-24 00:00:00,000 INFO squadops.execution.correction_repair: correction_repair_target: "
        "analyzer implicated backend/__squadops_injected_fault__.py but the workspace has no "
        "such file — dropped, not aimed at (#968)",
    ),
    "analyzer_claims_refuted": (
        "2026-09-21 09:54:39,998 WARNING squadops.execution.correction_runner: analyzer_claim_refuted "
        "task=task-run_94fc5be2-m005-qa.test decision_task=corr-run_94fc5be2-00-governance."
        "correction_decision paths=backend/__squadops_injected_fault__.py — the workspace has "
        "no such file; the decision is told rather than inheriting it (#968)",
    ),
    "refunded_rounds": (
        "2026-09-21 02:35:02,717 WARNING squadops.execution.dispatched_flow_executor: correction "
        "attempt 0 refunded: the repair emitted no content (signature unreported), so the round "
        "is re-taken rather than spent (refund 1 of 3, #1053/#998)",
        # Real: the #1697 verification's `redelivery` re-run, cyc_cfc00ce6ebd8 — the form every
        # refund takes since #1697, which this collector read as none until it was sampled.
        "2026-09-29 18:32:11,452 WARNING squadops.execution.dispatched_flow_executor: correction "
        "attempt 0 refunded (round s01): the repair emitted no content (signature unreported), "
        "so the round is re-taken rather than spent (refund 2 of 3, #1053/#998)",
    ),
    # Rendered: the format string in `PatchAcceptance._keep_progress` as #2306 left it, filled by
    # the real `retest_reduction` and `render_signature` over a three-to-one reduction. A cleared
    # test renders as check|file|title since #2306; the row's facts are judged apart.
    "progress_kept": (
        "2026-10-22 09:00:00,000 INFO squadops.execution.patch_acceptance: progress_kept task=task"
        "-run_b6a8121c-m006-qa.test round=0 failing_before=3 failing_after=1 cleared=tests_pass"
        "|frontend/src/__tests__/runViews.test.jsx|renders the list; tests_pass|frontend/src/"
        "__tests__/runViews.test.jsx|shows the join error unmasked=0 improved=- "
        "persisted_revision_id=57ed944cf457ad772da339b65a9404e42a0c5cb4ed2e4dd7f2d34cad73bfd4a1 "
        "(#1522, #2306)",
    ),
    "evidence_superseded": (
        "2026-09-23 13:45:20,213 INFO squadops.execution.patch_acceptance: patch "
        "task=task-run_c2103c7f-m006-qa.test failed-attempt evidence superseded: "
        "replaced=test_report.md dropped=typed_check_evaluation_task_6.json (retest=yes) "
        "(#1111/#1318)",
    ),
    "qa_owned_routed": (
        "2026-09-23 20:46:40,636 INFO squadops.execution.correction_repair: correction_repair_locus: "
        "own_artifact — qa_owned_routed: backend/tests/test_runs.py raised TypeError in its own "
        "frame (test_leave_run_happy_path:211); qa.test re-authors backend/tests/test_runs.py "
        "(#1130)",
    ),
    # Rendered: src/squadops/execution/correction_repair.py, the #1123 undeclared-anchor route.
    "absent_anchor_routed": (
        "2026-09-24 00:00:00,000 INFO squadops.execution.correction_repair: correction_repair_locus: "
        "own_artifact — absent_anchor_routed: backend/tests/test_runs.py asserted undeclared "
        "anchor(s) runs-empty; qa.test re-authors backend/tests/test_runs.py (#1123)",
    ),
    # Rendered: src/squadops/execution/task_dispatcher.py, the declared wait running out (item 15).
    # Rendered: src/squadops/execution/correction_runner.py, a round's disputes as ruled (§17a).
    "contested_rows": (
        "2026-09-25 00:00:00,000 INFO squadops.execution.correction_runner: contested_rows "
        "task=task-run_ab12cd34-m004-development.develop round=1 confirmed=1 rejected=0 "
        "unruled=0 unmatched=0 by=dev — acceptance:declared_imports on "
        "frontend/src/views/RunList.jsx (vc-list): confirmed",
    ),
    "task_timeouts": (
        "2026-09-25 00:00:00,000 WARNING squadops.execution.task_dispatcher: task_timeout "
        "task=task-run_ab12cd34-m000-development.develop type=development.develop agent=neo "
        "seconds=1800.0 — the declared per-task wait ran out; the task is failed as a typed "
        "fact (#995)",
    ),
    "repair_brief_case_counts": (
        "2026-09-23 20:46:40,636 INFO squadops.execution.correction_repair: correction_repair_brief: "
        "qa.test_repair carries 3 failing case(s) for backend/tests/test_runs.py "
        "from=task-run_7960da38-m005-qa.test tests_pass_rows=1",
    ),
}
#: Fields fed by a sample registered under another field (one emitted line feeds several).
RUNTIME_SAMPLE_ALIASES: dict[str, str] = {
    "applied_patches": "patch_verifications",
    "decided_by_agent": "patch_verifications",
    "no_execution_by_skip_reason": "patch_verifications",
    "no_execution_on_passed_verifications": "patch_verifications",
    "unverifiable_by_reason": "refused_patches",
    "plan_defect_after_zero_applied": "plan_defect_terminations",
    "framework_rows_rederived": "required_files_declared",
    "own_artifact_locus": "qa_owned_routed",
}
#: Fields no runtime-api line can feed, with why — declared, not sampled.
RUNTIME_FIELDS_NOT_LOGGED_HERE: dict[str, str] = {
    "self_eval_fill_merges": (
        "logged by the qa handler in its own container; declared unaskable "
        "(logged_in_the_agent_container) and stored as fill_merge_evidence[].self_eval_fills "
        "(#1445)"
    ),
}

#: The same for the agents' windows (``_AGENT_LINE_KEYS``, ``texture_from_agent_lines``).
AGENT_MARKER_SAMPLES: dict[str, tuple[str, ...]] = {
    # Rendered: src/squadops/capabilities/handlers/emission_log.py, a pass's shape (§12a).
    "self_eval_passes": (
        "2026-09-25 00:00:00,000 - squadops.capabilities.handlers.emission_log - INFO - "
        "development_develop_handler:self_eval emission shape: chars=2530 completion_tokens=7 "
        "fences={'fill': 0, 'path': 1, 'plain': 0} head='```ts:lib/store.ts export const'",
    ),
    # Rendered: src/squadops/agents/entrypoint.py, a task failed unrun past its attempts (#1977).
    "redelivered_refusals": (
        "2026-10-14 00:00:00,000 - squadops.agents.entrypoint - ERROR - task_failed_unrun: "
        "task=repair-run_ab12cd34-00-qa.test_repair type=qa.test_repair — 3 deliveries of this "
        "task ran and none completed (each died or raised before its reply), so it was "
        "quarantined to comms.dlq and not run again; the correction budget governs any retry "
        "(#1977)",
        # Before #1977, the first redelivery refused (#1627): the older logs carry this line.
        "2026-09-25 00:00:00,000 - squadops.agents.entrypoint - ERROR - redelivered_task_refused: "
        "task=repair-run_ab12cd34-00-qa.test_repair type=qa.test_repair — a prior delivery was "
        "not acknowledged, so its completion is UNKNOWN; refused at the broker layer (#1626)",
    ),
    "emissions_logged": (
        "2026-09-23 13:13:44,716 - squadops.capabilities.handlers.emission_log - INFO - "
        "governance_prepare_plan_authoring_brief_handler emission shape: chars=10986 "
        "completion_tokens=5203 reasoning_chars=9771 fences={'fill': 0, 'path': 1, 'plain': 0} "
        "head='```yaml:plan_authoring_brief.yaml version: 1'",
    ),
    "empty_repair_emissions": (
        "2026-09-22 15:33:41,406 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_test_repair_handler emission shape: chars=0 completion_tokens=12288 "
        "reasoning_chars=49254 fences={'fill': 0, 'path': 0, 'plain': 0} head=''",
    ),
    "retried_with_fact": (
        "2026-09-22 03:49:10,092 - squadops.capabilities.handlers.cycle.base - INFO - emission "
        "retry feedback appended for builder_assemble_handler: signature=unextractable "
        "appendix_chars=978 expected_files=1",
    ),
    # Rendered: src/squadops/capabilities/handlers/cycle/base.py, the #1289 blind retry.
    "retried_blind": (
        "2026-09-24 00:00:00,000 - squadops.capabilities.handlers.cycle.base - WARNING - emission "
        "retry feedback NOT appended for qa_test_handler (no request_renderer) — this retry "
        "re-rolls blind on the same prior; signature=unextractable",
    ),
    "repair_revision_forms": (
        "2026-09-23 13:45:04,742 - squadops.capabilities.handlers.impl.repair_handlers - INFO - "
        'repair_revision_form {"accepted": true, "edited": ["frontend/src/views/RunDetailView.jsx"], '
        '"failure_reason": null, "fills": 0, "form": "edits", "fragment_anchors": 0, '
        '"handler": "development_correction_repair_handler", "modes": ["anchor"]}',
    ),
    # Real: deploy A's `compile-loop`, cyc_eb4ed3bde52d (neo), 2026-09-25.
    "self_eval_revision_forms": (
        "2026-09-25 13:02:42,173 - squadops.capabilities.handlers.cycle.base - INFO - "
        'self_eval_revision_form {"accepted": true, "edited": ["app/page.tsx"], '
        '"failure_reason": null, "fills": 0, "form": "edits", "fragment_anchors": 1, '
        '"handler": "development_develop_handler", "modes": ["anchored"], "new_files": [], '
        '"offered": {"app/page.tsx": 7}, "pass": 1, "refusals": 0, "task_type": '
        '"development.develop"}',
    ),
    # Rendered: src/squadops/capabilities/handlers/cycle/qa_test.py, the re-take's own line — no
    # re-take has run on a deploy carrying it yet.
    "qa_retake_revision_forms": (
        "2026-09-25 00:00:00,000 - squadops.capabilities.handlers.cycle.qa_test - INFO - "
        'qa_retake_revision_form {"accepted": true, "edited": ["tests/e2e/runs.spec.ts"], '
        '"failure_reason": null, "fills": 0, "form": "edits", "fragment_anchors": 0, '
        '"handler": "qa_test_handler", "modes": ["anchored"], "new_files": [], '
        '"offered": {"tests/e2e/runs.spec.ts": 4}, "refusals": 0, "task_type": "qa.test"}',
    ),
    "placeholder_strips": (
        "2026-09-21 08:56:24,643 - squadops.capabilities.handlers.fenced_parser - WARNING - fence "
        "path placeholder: 'path/backend/tests/test_runs.py' emitted under the example's literal "
        "'path/' segment; stripped to 'backend/tests/test_runs.py', which the task expects (#1272)",
    ),
    # Real: A′'s `own-frame-then-prose-repair-nextjs`, cyc_96656c0e48be (eve), 2026-09-28 — the
    # re-take, the two checks that failed on it, the pass they triggered (it re-emitted the
    # offered, unedited suite), and the suite run that verified the tree (#1724).
    "retake_verifications": (
        "2026-09-28 12:36:47,305 - squadops.capabilities.handlers.cycle.qa_test - INFO - qa_retak"
        'e_revision_form {"accepted": true, "edited": ["__tests__/runs-api.test.ts"], "failure_re'
        'ason": null, "fills": 0, "form": "edits", "fragment_anchors": 0, "handler": "qa_test_han'
        'dler", "modes": ["anchored"], "new_files": [], "offered": {"__tests__/participants.test.'
        'ts": 9, "__tests__/runs-api.test.ts": 7}, "refusals": 0, "replaced": {"__tests__/runs-ap'
        'i.test.ts": {"chars": 67, "of": 6557, "pct": 1}}, "retried": false, "task_type": "qa.tes'
        't", "whole_file_offered": [], "whole_file_unoffered": []}',
        "2026-09-28 12:36:47,316 - squadops.capabilities.handlers.cycle.base - INFO - typed_accep"
        "tance_check subtask=4 check=assertion_kinds_match severity=error status=failed blocking="
        "True reason=file_not_found",
        "2026-09-28 12:36:47,317 - squadops.capabilities.handlers.cycle.base - INFO - typed_accep"
        "tance_check subtask=4 check=dom_anchor_queries severity=error status=failed blocking=Tru"
        "e reason=file_not_found",
        "2026-09-28 12:36:48,081 - squadops.capabilities.handlers.cycle.qa_test - INFO - qa_test_"
        "handler self_eval trigger: failing_checks=['expected_artifacts', 'acceptance:assertion_k"
        "inds_match', 'acceptance:dom_anchor_queries'] missing=['file:__tests__/participants.test"
        ".ts', 'acceptance:assertion_kinds_match', 'acceptance:dom_anchor_queries'] summary='Miss"
        "ing: file:__tests__/participants.test.ts, acceptance:assertion_kinds_match, acceptance:d"
        "om_anchor_queries; Typed checks failed: 2 of 40'",
        "2026-09-28 12:37:53,271 - squadops.capabilities.handlers.emission_log - INFO - qa_test_h"
        "andler:self_eval emission shape: chars=6972 completion_tokens=2115 reasoning_chars=743 f"
        "ences={'fill': 0, 'path': 1, 'plain': 0} head=\"```typescript:__tests__/participants.test"
        ".ts import { beforeEach, describe, expect, it } from 'vitest' import { reset, all, TABLE"
        "S } from '@/lib/store' import *\"",
        "2026-09-28 12:38:11,749 - squadops.capabilities.handlers.cycle.qa_test - INFO - qa_test_"
        "handler suite: framework=vitest executed=True exit_code=0 tests_passed=True test_files=1"
        "0 source_files=17 uncollected=[] error=''",
    ),
    "self_eval_file_emissions": (
        "2026-09-28 12:37:53,271 - squadops.capabilities.handlers.emission_log - INFO - qa_test_h"
        "andler:self_eval emission shape: chars=6972 completion_tokens=2115 reasoning_chars=743 f"
        "ences={'fill': 0, 'path': 1, 'plain': 0} head=\"```typescript:__tests__/participants.test"
        ".ts import { beforeEach, describe, expect, it } from 'vitest' import { reset, all, TABLE"
        "S } from '@/lib/store' import *\"",
    ),
    "faults_applied": (
        "2026-09-21 05:41:41,684 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: APPLIED dev_join_response_omits_declared_fields to "
        "task=task-run_c9a99c8d-m000-development.develop handler=development_develop_handler "
        "chars 3279 -> 3383 scope=first_attempt (found_in=#1029)",
        # Real: deploy A's `false-criterion`, cyc_1727c96394da (neo) — a planted row's form.
        "2026-09-25 14:14:19,403 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: APPLIED false_criterion_alias_import to "
        "task=task-run_27462d5a-m000-development.develop handler=development_develop_handler "
        "rows 0 -> 1 scope=first_attempt (found_in=#1580)",
        # Real: A′'s `dev-lane-fastapi-react` run 1, cyc_25a7a6ad8ebd (neo) — the unbitten form
        # the driver dropped until #1718.
        "2026-09-28 15:12:03,429 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: DID NOT BITE dev_join_response_omits_declared_fields on "
        "task=task-run_d2b1a457-m000-development.develop handler=development_develop_handler — "
        "the emission was returned unchanged (3688 chars), so the downstream path runs as if no "
        "fault were declared. THIS DIAGNOSTIC PROVES NOTHING about the dev lane: a probe failure "
        "on a developer-owned route is repaired by a development repair aimed at the probe-owned "
        "slot, verified and applied.",
    ),
}
AGENT_SAMPLE_ALIASES: dict[str, str] = {
    "contentless_emissions": "empty_repair_emissions",
    "contentless_by_handler": "empty_repair_emissions",
    "emission_tokens_by_handler": "emissions_logged",
}


def marker_self_check_problems() -> list[str]:
    """Every registered collector marker survives its window's filter and feeds its field
    (#1632). Run at preflight: a marker the filter drops refuses the launch by name, rather
    than reading NO through a whole set as #1631's did for two budget runs."""
    problems: list[str] = []
    windows = (
        (
            "runtime-api",
            RUNTIME_MARKER_SAMPLES,
            RUNTIME_SAMPLE_ALIASES,
            _runtime_lines_of_interest,
            texture_from_logs,
        ),
        (
            "agent",
            AGENT_MARKER_SAMPLES,
            AGENT_SAMPLE_ALIASES,
            _agent_lines_of_interest,
            texture_from_agent_lines,
        ),
    )
    for window, samples, aliases, keep, read in windows:
        empty = read([])
        fields = {**{f: f for f in samples}, **aliases}
        for name, source in sorted(fields.items()):
            lines = list(samples[source])
            kept = keep(lines)
            dropped = [line for line in lines if line not in kept]
            if dropped:
                problems.append(
                    f"#1632: the {window} filter drops {name}'s marker line — the field can "
                    f"never read YES: {dropped[0][:140]!r}"
                )
                continue
            full = read(kept).get(name)
            if full == empty.get(name):
                problems.append(
                    f"#1632: {name}'s {window} sample survives the filter and feeds nothing — "
                    "the collector no longer reads the line its emitter writes"
                )
                continue
            # #1696: every line must count. Read together, one line's reading hid another's
            # unread form — `faults_applied`'s `rows` line went unparsed while its `chars`
            # line kept the field fed, and this check passed. Leave-one-out rather than each
            # line alone, because some fields are joins (a repeated id needs both dispatches).
            # An alias reads samples written for its source field, so only the source is held
            # to this.
            if name != source:
                continue
            for i, line in enumerate(lines):
                if isinstance(line, FilterOnly):
                    continue
                if read(keep(lines[:i] + lines[i + 1 :])).get(name) == full:
                    problems.append(
                        f"#1696: {name}'s {window} sample line adds nothing to the reading — an "
                        f"unread form or a dead sample: {line[:140]!r}"
                    )
    for marker in _CORRECTION_MARKERS:
        lines = [line for sample in RUNTIME_MARKER_SAMPLES.values() for line in sample]
        carrying = [line for line in _runtime_lines_of_interest(lines) if marker in line]
        if not carrying:
            problems.append(
                f"#1632: no sample carrying {marker!r} survives the runtime filter, so "
                "correction_entered cannot see it"
            )
    return problems


def loop_texture(
    cfg: SetConfig,
    cycle_id: str,
    impl_run: str | None,
    since: str,
    until: str | None = None,
    *,
    correction_rounds: int | None = None,
    correction_decisions: int | None = None,
) -> dict:
    # 1.9.0 plan §3.3: a window a rebuild took is read from Prefect's stored log instead — docker
    # first while its container still holds the window, because two kinds of line never reach
    # Prefect (the conditions say which).
    services = set_agent_services(cfg)
    sources = {
        "runtime-api": LOG_SOURCE_PREFECT
        if container_recreated_since(RUNTIME_API_CONTAINER, since)
        else LOG_SOURCE_DOCKER,
        "agents": LOG_SOURCE_PREFECT
        if any(container_recreated_since(f"squadops-{s}", since) for s in services)
        else LOG_SOURCE_DOCKER,
    }
    stored = prefect_log_lines(cycle_id) if LOG_SOURCE_PREFECT in sources.values() else []
    raw = (
        stored
        if sources["runtime-api"] == LOG_SOURCE_PREFECT
        else docker_logs(RUNTIME_API_CONTAINER, since, until)
    )
    logs = _runtime_lines_of_interest(raw)
    out = texture_from_logs(logs)
    out.update(
        texture_from_agent_lines(
            _agent_lines_of_interest(stored)
            if sources["agents"] == LOG_SOURCE_PREFECT
            else agent_log_window(since, until, services)
        )
    )
    out["log_sources"] = sources
    # #330: the Prefect server's loop-service overruns in this cycle's window.
    out["prefect_loop_overruns"] = prefect_loop_overruns(prefect_log_window(since, until))
    out["log_window"] = {"since": since, "until": until}
    # 1.7.4 (#968, A1): whether a stored correction decision carries the analyzer fault's
    # marker — read from the decision itself, the artifact the repair brief is built from.
    refutations = out.get("analyzer_claims_refuted", [])
    out["unjoinable_refutations"] = unjoinable_refutations(refutations)
    out["decision_inherited_claims"] = (
        _decision_inherited_claims(cfg, cycle_id, impl_run, refuted_paths_by_decision(refutations))
        if impl_run
        else []
    )
    rejections = _fill_rejections(cfg, cycle_id, impl_run) if impl_run else None
    out["fill_rejections"] = rejections or []
    # #999: the qa task's fill-merge evidence, persisted as an artifact and read from it.
    out["fill_merge_evidence"] = fill_merge_evidence(cfg, cycle_id, impl_run) if impl_run else []
    # #1724: each re-take joined to the evaluation its task stored after it.
    out["retake_verifications"] = join_retake_evaluations(
        index_retakes_by_dispatch(out["retake_verifications"], logs),
        stored_task_evaluations(cfg, cycle_id, impl_run) if impl_run else {},
    )
    # #1540: suites the runner never collected — non-execution with no row anywhere else.
    uncollected = uncollected_suites(cfg, cycle_id, impl_run) if impl_run else None
    out["uncollected_suites"] = uncollected or []
    # 1.8.2 item 1: per retested patch, where the retest still fails against what it edited.
    joinable, unjoinable = split_repeated_rounds(
        retest_readout(cfg, cycle_id, impl_run) if impl_run else [],
        out.get("repeated_round_ids") or [],
    )
    out.update(retest_texture(joinable))
    out["unjoinable_retest_rounds"] = unjoinable
    # #1311: L8b — a stored name still carries the placeholder (read from the tree); L8a is
    # the agents' window, in texture_from_agent_lines.
    out["stored_under_placeholder"] = (
        stored_under_placeholder(_stored_artifact_names(cfg, cycle_id, impl_run))
        if impl_run
        else []
    )
    # #1445: every field into the vocabulary, off the conditions this roll can state.
    context = {
        "no_implementation_run": impl_run is None,
        "runtime_window_empty": len(raw) == 0,
        "no_correction_round": not correction_entered(logs, correction_rounds),
        "no_emission_shape_lines": out["emissions_logged"] == 0,
        "agent_lines_from_prefect": sources["agents"] == LOG_SOURCE_PREFECT,
        "process_death_fault_from_prefect": sources["agents"] == LOG_SOURCE_PREFECT
        and any(f in FAULTS_LOGGED_AT_PROCESS_DEATH for f in declared_fault_names(cfg.overrides)),
        "no_emission_retry_aimed": len(out["emission_retries"]) == 0,
        "no_repair_revision_form_line": len(out["repair_revision_forms"]) == 0,
        "no_self_eval_revision_form_line": len(out["self_eval_revision_forms"]) == 0,
        "no_qa_retake_revision_form_line": len(out["qa_retake_revision_forms"]) == 0,
        "no_correction_decision_stored": (correction_decisions or 0) == 0,
        "no_fill_merge_artifact": len(out["fill_merge_evidence"]) == 0,
        "no_test_report_stored": uncollected is None,
        # Stored at all, joinable or not: a set-aside round was retested (#1697).
        "no_patch_retest_stored": not out["retest_rounds"] and not out["unjoinable_retest_rounds"],
        "retest_round_index_repeated": bool(out["unjoinable_retest_rounds"]),
        "every_retest_round_repeated": bool(out["unjoinable_retest_rounds"])
        and not out["retest_rounds"],
        "no_pre_patch_run_executed": not any(r["before_executed"] for r in out["retest_rounds"]),
        "no_qa_scaffold_suite": rejections is None,
        "logged_in_the_agent_container": True,
    }
    return with_states("loop_texture", out, context)


#: What each fault's diagnostic must show to have REACHED the seam its prediction names —
#: read from the record, never from "the fault fired" (#1310, #1300). A fault can bite and
#: exercise a neighbouring seam: the absent-suite fault under first-attempt scope fired,
#: the emission retry recovered, and correction was never entered — and the record would
#: have read as L2 exercised. Keyed by the fault name (the declaration is the boundary
#: between the framework and this instrument; the test holds the two lists together).
#: Each entry: the seam, the record fields the readout reads (so ``seam_readouts`` can say
#: which of them were unaskable on the roll — a NO decided over an unaskable field is not a
#: NO, #1445), and the reading.
def _a1_reading(rec: Mapping[str, Any]) -> tuple[bool | None, dict]:
    """A1, with the correlation the reading depends on stated rather than assumed.

    ``reached`` is None — UNASKABLE — when a refutation fired that the deploy did not name a
    decision step for. Such a refutation cannot be joined to the decision it was told to, and
    matching it against every decision of the run is what lets a round-0 refutation excuse a
    path quoted in round 1 (#1600's review). A reading that cannot correlate says so.
    """
    decisions = value_at(rec, "loop_texture.decision_inherited_claims", [])
    refutations = value_at(rec, "loop_texture.analyzer_claims_refuted", [])
    unjoinable = value_at(rec, "loop_texture.unjoinable_refutations", [])
    evidence = {
        "decisions": decisions,
        "refuted_by_workspace_check": refutations,
        "unjoinable_refutations": unjoinable,
        "dropped_from_repair_target": value_at(rec, "loop_texture.analyzer_claims_dropped", []),
    }
    if unjoinable:
        evidence["unaskable_reason"] = (
            "the deploy emitted a refutation without naming its decision step, so it cannot be "
            "correlated to the decision it was told to; a run-wide match would let one round's "
            "refutation excuse another round's quote"
        )
        return None, evidence
    reached = (
        len(decisions) >= 1
        # The refutation is the mechanism this diagnostic exists to exercise: without it
        # firing, a clean decision proves only that the fault never reached the lead.
        and len(refutations) >= 1
        # The marker or the claim's substance decides; ``foreign_affected_task_types``
        # stays in the reading as D1's texture — the contentless-builder diagnostic's
        # decision (no analyzer fault) already carried `builder`, `assembler`, `data`,
        # `qa_handoff` there, so the field is the lead's habit, not the claim's leak.
        and not any(d.get("inherited") or d.get("echoes") for d in decisions)
    )
    return reached, evidence


_FAULTED_TASK_TYPE = re.compile(r"-(?P<ttype>[a-z_]+\.[a-z_]+)$")

#: The AFFIRMATIVE own-artifact locus, em dash included. #1054's branch logs
#: ``own_artifact DISPUTED —``, sets the locus to UNKNOWN and falls through to the DEV
#: CHAIN — the opposite of this seam's question. A prefix match on
#: ``correction_repair_locus: own_artifact`` swallows it and reads L7 YES on a routing that
#: was explicitly refused, which is the #1130/#1270 defect reading as a pass.
_AFFIRMATIVE_OWN_ARTIFACT = "correction_repair_locus: own_artifact \u2014 "


def _qa_own_frame_routed_reading(rec: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """L7: the own-frame failure routed to the qa repair — read from WHERE the repair went,
    not from which branch logged it.

    Every `correction_repair_locus: own_artifact` branch means the failing task repairs its
    own artifact, which IS the routing this seam asks about; there is no competing
    `locus=dev_chain` line, so the #1130/#1270 defect this seam exists to catch shows up as
    the ABSENCE of an own_artifact locus for the faulted task's type, and still reads NO.

    Joined on the faulted task's type (`task-run_x-mNNN-qa.test` -> `qa.test`) rather than
    accepting any locus in the run, so a round that routed some other task's failure cannot
    excuse this one — the #1616 lesson about a flattened join.
    """
    # Filtered here as well as in the collector: the seam's guarantee belongs to the
    # reading, so a field filled by an older collector — or by a hand-built record — cannot
    # make a DISPUTED line, which routes to the dev chain, read as an own-artifact route.
    loci = [
        line
        for line in (value_at(rec, "loop_texture.own_artifact_locus", []) or [])
        if _AFFIRMATIVE_OWN_ARTIFACT in line
    ]
    types = {
        m.group("ttype")
        for a in (_applied_attempts(rec, "qa_suite_own_frame_failure") or [])
        if (m := _FAULTED_TASK_TYPE.search(str(a.get("task") or ""))) is not None
    }
    if types:
        # Token-aware: a bare ``in`` makes ``qa.test`` match ``qa.test_repair``, so the
        # repair task's own locus would answer for the task that failed.
        patterns = [re.compile(rf"(?<![\w.]){re.escape(ttype)}(?![\w.])") for ttype in types]
        loci = [line for line in loci if any(pat.search(line) for pat in patterns)]
    return bool(loci), loci


def _wrong_text_repair_reading(rec: dict) -> tuple[bool | None, Any]:
    """#3170: whether the faulted increment's own cycle shows the repair routed. ``None`` when
    it shows no correction round: the campaign may have repaired it in a repair cycle, which
    is another cycle's record."""
    rounds = value_at(rec, "correction_rounds", 0) or 0
    patches = value_at(rec, "loop_texture.applied_patches", 0) or 0
    evidence = {"correction_rounds": rounds, "applied_patches": patches}
    if not rounds:
        return None, {
            **evidence,
            "note": "no correction round in this cycle: read the campaign's control log for a "
            "repair cycle",
        }
    return patches >= 1, evidence


def _client_stops_reading(rec: dict) -> tuple[bool | None, Any]:
    """#3222: whether the faulted increment's own cycle shows the row-8 shape: the candidate
    unread (``blocked_unverified``) with no in-run correction standing in. The repair is the
    campaign's, in another cycle's record, so a cycle read as anything else is a NO here and a
    cycle with no verdict yet is unaskable."""
    verdict = rec.get("verdict")
    rounds = value_at(rec, "correction_rounds", 0) or 0
    evidence = {"verdict": verdict, "correction_rounds": rounds}
    if verdict is None:
        return None, {**evidence, "note": "no verdict yet: read the campaign's control log"}
    return verdict == "blocked_unverified" and rounds == 0, evidence


SEAM_READOUTS: dict[str, tuple[str, tuple[str, ...], Callable[[dict], tuple[bool, Any]]]] = {
    # 1.8.2 plan §4.1 `compile-loop`: the faulted develop task compiled clean through its own
    # passes — at least one pass, and no correction round.
    "compile_loop_two_type_errors": (
        "§12a: the task compiled until clean through its passes, with no correction round",
        ("correction_rounds", "loop_texture.self_eval_passes", "loop_texture.faults_applied"),
        lambda rec: (
            (value_at(rec, "correction_rounds", 0) or 0) == 0
            and "development_develop_handler"
            in (value_at(rec, "loop_texture.self_eval_passes", []) or []),
            {
                "correction_rounds": value_at(rec, "correction_rounds", 0),
                "self_eval_passes": value_at(rec, "loop_texture.self_eval_passes", []),
            },
        ),
    ),
    # `false-criterion`: the planted row was disputed, contested and confirmed (SIP-0096 §17a).
    "false_criterion_alias_import": (
        "§17a: the producer disputed the planted row, and the analyzer confirmed it",
        ("loop_texture.contested_rows", "loop_texture.faults_applied"),
        lambda rec: (
            any(
                (e.get("confirmed") or 0) >= 1
                for e in value_at(rec, "loop_texture.contested_rows", []) or []
            ),
            value_at(rec, "loop_texture.contested_rows", []),
        ),
    ),
    # `redelivery`: the qa repair's process killed on each delivery; bounded by its attempts,
    # then quarantined and failed (#1977; before it, refused on its first redelivery, #1627).
    "qa_repair_process_killed": (
        "#1977: the killed repair ran within its attempts, then was failed as a typed FAILED, "
        "never re-run without bound",
        ("loop_texture.redelivered_refusals", "loop_texture.faults_applied"),
        lambda rec: (
            len(value_at(rec, "loop_texture.redelivered_refusals", []) or []) >= 1,
            value_at(rec, "loop_texture.redelivered_refusals", []),
        ),
    ),
    # 1.8.2 item 15: the hold reached the bound when the orchestrator failed the task at its
    # declared wait, as a typed fact. Whether the run then proceeded is the chain's reading.
    "handler_hang": (
        "item 15: the hung task failed at the declared task timeout as a typed fact",
        ("loop_texture.task_timeouts", "loop_texture.faults_applied"),
        lambda rec: (
            len(value_at(rec, "loop_texture.task_timeouts", [])) >= 1,
            value_at(rec, "loop_texture.task_timeouts", []),
        ),
    ),
    "qa_suite_absent": (
        "L2: the qa task entered correction and its repair was retested",
        ("correction_rounds", "loop_texture.retests", "loop_texture.faults_applied"),
        lambda rec: _qa_suite_absent_reading(rec),
    ),
    "qa_suite_at_path_prefix": (
        "L8b: the extractor repaired a fence emitted under the placeholder",
        ("loop_texture.placeholder_strips",),
        lambda rec: (
            len(value_at(rec, "loop_texture.placeholder_strips", [])) >= 1,
            value_at(rec, "loop_texture.placeholder_strips", []),
        ),
    ),
    "qa_suite_own_frame_failure": (
        "L7: the own-frame failure routed to the qa repair",
        ("loop_texture.own_artifact_locus", "loop_texture.qa_owned_routed"),
        _qa_own_frame_routed_reading,
    ),
    "repair_prose_only": (
        "L4: the prose-only repair was refunded rather than verified",
        (
            "loop_texture.refunded_rounds",
            "loop_texture.faults_applied",
            "loop_texture.repeated_round_ids",
        ),
        lambda rec: _repair_prose_only_reading(rec),
    ),
    # #1506: the contentless-builder sequence is two seams read on their own evidence. Since
    # #1372 the builder retries a contentless emission with its fact, so one first-attempt
    # fault reaches R1 and can never reach F1 — the retry recovers attempt 2 before the task
    # fails into correction. The 1.7.5 compound readout (correction entered AND a builder
    # patch verified) read NO on a deploy where R1 had held, for a reason the readout could
    # not say.
    #
    # R1 (first-attempt fault). YES = the executor aimed a retry at the builder, the builder's
    # handler rendered the emission-shape fact into it, and the retry's emission was accepted:
    # no second builder retry and no builder repair on the patch path. A blind retry, a retry
    # that failed again, or a builder that ended in correction is the seam reached and R1 not
    # holding, and the evidence names which.
    "builder_emission_contentless": (
        "R1: the contentless builder attempt was retried with its emission-shape fact, and "
        "the retry's emission was accepted",
        (
            "loop_texture.emission_retries",
            "loop_texture.retried_with_fact",
            "loop_texture.retried_blind",
        ),
        lambda rec: _builder_retry_reading(rec),
    ),
    # F1 (all-emission-attempts fault). YES = the builder entered correction and the accepted
    # patch path re-derived its framework rows from the patched set — the line
    # `PatchAcceptance` logs (#1374). A refused builder repair derives no rows and is not the
    # seam reached; the evidence carries the rows and the retries it took to get there.
    "builder_emission_contentless_all_attempts": (
        "F1: the builder, contentless through its emission retries, entered correction and "
        "its accepted patch's framework rows were re-derived from the patched set",
        (
            "correction_rounds",
            "loop_texture.patch_verifications",
            "loop_texture.framework_rows_rederived",
            "typed_checks.required_files_rows",
            "loop_texture.emission_retries",
        ),
        lambda rec: (
            (value_at(rec, "correction_rounds", 0) or 0) >= 1
            and bool(_builder_lines(value_at(rec, "loop_texture.framework_rows_rederived", []))),
            {
                "correction_rounds": value_at(rec, "correction_rounds", 0),
                "builder_patch_verifications": _builder_lines(
                    value_at(rec, "loop_texture.patch_verifications", [])
                ),
                "framework_rows_rederived": value_at(
                    rec, "loop_texture.framework_rows_rederived", []
                ),
                "required_files_rows": _required_files_rows(rec),
                "builder_emission_retries": _builder_lines(
                    value_at(rec, "loop_texture.emission_retries", [])
                ),
            },
        ),
    ),
    # 1.8.0 plan §4.1: the dev lane. YES = correction was entered, the development repair's
    # target was narrowed to the probe-owned slot that serves the join route (the line
    # `correction_repair_target` logs, #1015), and a patch was applied on the patch path. The
    # patch lines do not name the repairing role, so the narrowed target is what ties the
    # applied patch to the dev lane; a refused patch, or a repair aimed anywhere else, is the
    # seam not reached and the evidence says which.
    "dev_join_response_omits_declared_fields": (
        "the dev lane: the join probe failure was repaired by a development repair narrowed to "
        "the probe-owned join slot, and the patch was applied",
        (
            "correction_rounds",
            "loop_texture.narrowed_targets",
            "loop_texture.patch_verifications",
            "loop_texture.applied_patches",
            "loop_texture.refused_patches",
        ),
        lambda rec: _dev_join_repair_reading(rec),
    ),
    # 1.7.4 plan §3.1: A1. YES = a decision was stored for the faulted round and none
    # carries the refuted claim; a decision that inherited it is the seam reached and the
    # invariant false, which the evidence names by artifact (pre-#968 that is the expected
    # reading — the diagnostic proves the fault reaches the decision).
    # #2279: the diagnostic is a campaign, whose control log holds the whole reading (the
    # escalation opened on the injected question, then expired). What an increment's own cycle
    # record shows is the park: its framing run, waiting at the plan gate, ended cancelled.
    # #3605, the live demonstration of SIP-0109 §24fa. The rails return the faulted answer and
    # take the revision inside the proposal task, so what the cycle's own record shows is the
    # proposal run completing: a faulted first answer the rails had let through would complete
    # too, so the kept round naming `anchor_not_unique` is read beside this, from the task's
    # prompts. A proposal run that failed spent its revisions without one being taken.
    "proposal_reuses_inherited_anchor": (
        "§24fa: the proposal run whose first answer reused another Campaign's anchor completed, "
        "its revision taken; the task's second prompt carries the rails' anchor_not_unique",
        ("runs", "loop_texture.faults_applied"),
        lambda rec: (
            any(
                r.get("workload") == "proposal" and r.get("status") == "completed"
                for r in value_at(rec, "runs", []) or []
            ),
            [(r.get("workload"), r.get("status")) for r in value_at(rec, "runs", []) or []],
        ),
    ),
    "increment_design_asks": (
        "§24bk: the increment's plan gate stopped on the injected question and the bound parked "
        "it (its framing run cancelled); the campaign's control log carries the escalation",
        ("runs",),
        lambda rec: (
            any(
                r.get("workload") == "framing" and r.get("status") == "cancelled"
                for r in value_at(rec, "runs", []) or []
            ),
            [(r.get("workload"), r.get("status")) for r in value_at(rec, "runs", []) or []],
        ),
    ),
    # #3170, #3043's repair diagnostic on a played product. The diagnostic is a campaign: its
    # control log and the increment's scenario readings hold the frozen scenario failing, then
    # passing, by digest. What the faulted increment's own cycle record shows is the route: a
    # correction round entered and a repair's patch applied. A cycle that shows neither may
    # have been repaired by a repair cycle of the campaign, which this record can't say, so
    # that reading is unaskable here, never a NO.
    "luau_player_text_drops_a_word": (
        "the repair route on a played product: the faulted increment entered correction and a "
        "repair's patch was applied; the campaign's record carries the frozen scenario failing, "
        "then passing, by digest",
        ("correction_rounds", "loop_texture.applied_patches", "loop_texture.faults_applied"),
        lambda rec: _wrong_text_repair_reading(rec),
    ),
    # #3452, the 2.10 certification's seeded gameplay defect. The same reading as the wrong
    # text's: the faulted increment's own cycle shows a correction round and a repair's patch.
    "luau_rule_number_off_by_one": (
        "the run's own correction on a played product: the increment seeded with a rule's wrong "
        "number entered correction and a repair's patch was applied; the campaign's record "
        "carries the frozen scenario failing on the seeded value, then passing, by digest",
        ("correction_rounds", "loop_texture.applied_patches", "loop_texture.faults_applied"),
        lambda rec: _wrong_text_repair_reading(rec),
    ),
    # #3222, the 2.8.1 plan's item 5 (pre-registration 12h). The diagnostic is a campaign: its
    # control log holds row 8 and the repair cycle. What the faulted increment's own cycle record
    # shows is the candidate left unread, with no in-run correction.
    "luau_client_throws_at_start": (
        "§10 row 8's input: the faulted increment's candidate read blocked_unverified (its plays "
        "setup_failed) with no correction round; the campaign's record carries row 8 and the "
        "repair cycle passing the same frozen scenarios",
        ("verdict", "correction_rounds", "loop_texture.faults_applied"),
        lambda rec: _client_stops_reading(rec),
    ),
    # #3284, the 2.9 certification window's case 10. The faulted increment's own cycle shows the
    # same shape as the throw's with correction off: the candidate unread, and no correction.
    # Here it is unread with correction ON, which is the reading: nothing was attributed.
    "luau_client_stalls_at_start": (
        "R5.32's negative: the faulted increment's candidate read blocked_unverified (its plays "
        "setup_failed, no script error named) and no correction round was spent on it",
        ("verdict", "correction_rounds", "loop_texture.faults_applied"),
        lambda rec: _client_stops_reading(rec),
    ),
    "analyzer_false_source_claim": (
        "A1: the framework refuted the claim against the workspace, a decision was reached, "
        "and none of them inherited it — quoting a refuted path to reject it is not "
        "inheritance (#1600)",
        (
            "loop_texture.decision_inherited_claims",
            "loop_texture.analyzer_claims_refuted",
            "loop_texture.analyzer_claims_dropped",
        ),
        _a1_reading,
    ),
}


def _applied_attempts(rec: Mapping[str, Any], fault: str) -> list[dict] | None:
    """The attempts ``fault`` was APPLIED to, per the fault hook's own lines — or ``None``
    when the record predates the field (#1588) and cannot say."""
    texture = rec.get("loop_texture") if isinstance(rec, Mapping) else None
    if not isinstance(texture, Mapping) or "faults_applied" not in texture:
        return None
    by_fault = value_at(rec, "loop_texture.faults_applied", {}) or {}
    return list((by_fault.get(fault) or {}).get("applied") or [])


def _out_of_scope_attempts(rec: Mapping[str, Any], fault: str) -> list[dict]:
    by_fault = value_at(rec, "loop_texture.faults_applied", {}) or {}
    return list((by_fault.get(fault) or {}).get("out_of_scope") or [])


def _unbitten_attempts(rec: Mapping[str, Any], fault: str) -> list[dict]:
    """The attempts ``fault`` ran on and could not change (#1718); empty for a record that
    predates the bucket, which then reads as it always did."""
    by_fault = value_at(rec, "loop_texture.faults_applied", {}) or {}
    return list((by_fault.get(fault) or {}).get("did_not_bite") or [])


def _never_applied_reason(rec: Mapping[str, Any], fault: str) -> str:
    """Why a declared fault exercised nothing, in the terms that decide the next step (#1718).

    "It ran and had nothing to change" points at the transform against this model's output;
    "outside its scope" at the scope rule; "no attempt ran" at scheduling. They were one
    sentence until A′'s dev-lane run 1 spent its second run on the wrong question.
    """

    def tasks(attempts: list[dict]) -> str:
        return ", ".join(sorted({str(a.get("task")) for a in attempts}))

    parts = []
    if unbitten := _unbitten_attempts(rec, fault):
        forms = sorted({str(a.get("form")) for a in unbitten})
        parts.append(
            f"declared for {tasks(unbitten)}, each attempt ran, and the fault found nothing to "
            f"change (DID NOT BITE: {', '.join(forms)})"
        )
    if out_of_scope := _out_of_scope_attempts(rec, fault):
        parts.append(f"declared for {tasks(out_of_scope)} but every attempt was outside its scope")
    return "; ".join(parts) or "no attempt of its target task ran"


def _lines_naming_applied_tasks(lines: list[str], rec: Mapping[str, Any], fault: str) -> list[str]:
    """The lines about a task the fault was applied to. When the record cannot say which
    (it predates the field, or the fault never applied) every line is kept — the applied
    requirement in ``seam_readouts`` decides the reading in that case, not this join."""
    ids = [a["task"] for a in (_applied_attempts(rec, fault) or []) if a.get("task")]
    if not ids:
        return list(lines)
    return [line for line in lines if any(task in line for task in ids)]


#: #1697: a repair id carries the round index and, from 1.9, the run's round sequence
#: (``repair-run_x-00-s01-…``); a refund line carries both (``… refunded (round s01)``). Records
#: from before it carry the index alone, and are read as they always were.
_REPAIR_ROUND = re.compile(r"^repair-run_[0-9a-f]+-(?P<round>\d+)-(?:s(?P<seq>\d+)-)?")
_REFUND_ATTEMPT = re.compile(
    r"correction attempt (?P<attempt>\d+) refunded(?: \(round s(?P<seq>\d+)\))?"
)


def _qa_suite_absent_reading(rec: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    """L2: a retest of the faulted qa task after correction — not of some other task (#1588)."""
    rounds = value_at(rec, "correction_rounds", 0) or 0
    retests = [r for r in value_at(rec, "loop_texture.retests", []) or [] if "qa.test" in r]
    of_faulted = _lines_naming_applied_tasks(retests, rec, "qa_suite_absent")
    return rounds >= 1 and bool(of_faulted), {
        "correction_rounds": rounds,
        "retests": value_at(rec, "loop_texture.retests", []),
        "retests_of_the_faulted_task": of_faulted,
    }


def _repair_prose_only_reading(rec: Mapping[str, Any]) -> tuple[bool | None, list[str]]:
    """L4: the refund of the ROUND whose repair the fault stripped — the repair task id
    carries the round (``repair-run_x-00-…``) and the refund line the attempt (#1588). The
    own-frame diagnostic's run 1 carried a refund of the dev's prose answer in a cycle where
    the fault's target never ran; read without the join, that was L4 reached."""
    refunds = list(value_at(rec, "loop_texture.refunded_rounds", []) or [])
    matches = [
        m
        for a in (_applied_attempts(rec, "repair_prose_only") or [])
        if (m := _REPAIR_ROUND.match(str(a.get("task") or ""))) is not None
    ]
    # #1697, from 1.9: the faulted repairs carry the run's round sequence, so each refund joins
    # its own round exactly — (index, sequence) — even where a refund re-took the index.
    if matches and all(m.group("seq") is not None for m in matches):
        keyed = {(int(m.group("round")), int(m.group("seq"))) for m in matches}
        refunds = [
            r
            for r in refunds
            if (m := _REFUND_ATTEMPT.search(r)) is not None
            and m.group("seq") is not None
            and (int(m.group("attempt")), int(m.group("seq"))) in keyed
        ]
        return bool(refunds), refunds
    rounds = {int(m.group("round")) for m in matches}
    # #1697: a round index two dispatches share cannot say whose refund a line is — UNASKABLE,
    # never a YES credited on the other repair's refund.
    if rounds & repeated_round_indices(value_at(rec, "loop_texture.repeated_round_ids", [])):
        return None, refunds
    if rounds:
        refunds = [
            r
            for r in refunds
            if (m := _REFUND_ATTEMPT.search(r)) is not None and int(m.group("attempt")) in rounds
        ]
    return bool(refunds), refunds


def seam_readouts(faults, rec: dict) -> dict[str, dict]:
    """Per declared fault: the seam it names, whether the record shows it reached, and the
    evidence read. A fault with no readout is named as such rather than skipped — a
    diagnostic nothing can read proves nothing (#1300).

    #1588: a seam is read only when its fault APPLIED. A fault declared for a task that never
    ran, or whose every attempt fell outside the fault's scope, exercised nothing — the
    reading is neither YES nor NO, and ``reached`` is ``None`` with the reason beside it, the
    three-state rule the texture fields follow (#1445). A record that predates the field
    keeps its reading, with the absence named.
    """
    out: dict[str, dict] = {}
    for name in faults:
        entry = SEAM_READOUTS.get(name)
        if entry is None:
            out[name] = {"seam": None, "reached": None, "evidence": "no readout for this fault"}
            continue
        seam, reads, read = entry
        reached, evidence = read(rec)
        # #1445: a field the reading could not ask is named beside the answer, so a NO
        # decided over an unaskable field is never read as the seam not reached.
        unaskable = {
            path: ev.reason
            for path in reads
            if (ev := evidence_at(rec, path)) is not None and ev.state == UNASKABLE
        }
        applied = _applied_attempts(rec, name)
        # A reading that answered None answered UNASKABLE, and it stays that way: coercing it
        # to False would report "the seam was not reached" for a question the record could
        # not be asked (#1445). Only a reading that answered a boolean is a YES or a NO.
        state: bool | None = None if reached is None else bool(reached)
        if applied is None:
            unaskable["loop_texture.faults_applied"] = (
                "not recorded — the record predates the applied fact (#1588); the reading "
                "stands on the seam's evidence alone"
            )
        elif not applied:
            unaskable["loop_texture.faults_applied"] = (
                f"the fault never applied — {_never_applied_reason(rec, name)}; the seam was "
                "not exercised, so this is neither YES nor NO (#1588)"
            )
            state = None
        out[name] = {
            "seam": seam,
            "reached": state,
            "evidence": evidence,
            "unaskable": unaskable,
            "applied": applied or [],
        }
    return out


def _seam_state(reading: Mapping[str, Any]) -> str:
    if not reading.get("seam"):
        return "NO READOUT"
    if reading.get("reached") is None:
        return "UNASKABLE"
    return "YES" if reading.get("reached") else "NO"


def _applied_words(reading: Mapping[str, Any]) -> str:
    applied = reading.get("applied") or []
    if not applied:
        return ""
    return " — fault applied to " + ", ".join(
        f"`{a.get('task')}` ({_applied_span(a)})" for a in applied
    )


def _applied_span(attempt: Mapping[str, Any]) -> str:
    """``6631→6769 chars`` for a transform, ``0→1 rows`` for a planted row."""
    unit = "rows" if "rows_before" in attempt else "chars"
    return f"{attempt.get(f'{unit}_before')}→{attempt.get(f'{unit}_after')} {unit}"


#: The builder's two names in the logs: its task id suffix on the executor's lines, its
#: handler name on the agent's. Read from the code that writes them (TaskType.BUILDER_ASSEMBLE,
#: `BuilderAssembleHandler._handler_name`), never from a stack.
_BUILDER_TASK = "builder.assemble"
_BUILDER_HANDLER = "builder_assemble_handler"
_RETRY_ATTEMPT = re.compile(r"\(attempt (\d+)\)")


def _builder_lines(lines: Any) -> list[str]:
    """The lines about the builder's task, by its task id suffix."""
    return [line for line in (lines or []) if _BUILDER_TASK in line]


#: The slots that serve the join route on each stack: stack #1's single routes file, stack #2's
#: per-path route file.
_JOIN_SLOTS = ("backend/routes.py", "/join/route.ts")


def _dev_join_repair_reading(rec: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    """The dev lane (1.8.0 plan §4.1): a repair narrowed to the join slot, and a patch applied."""
    narrowed = [
        line
        for line in value_at(rec, "loop_texture.narrowed_targets", []) or []
        if any(slot in line for slot in _JOIN_SLOTS)
    ]
    applied = value_at(rec, "loop_texture.applied_patches", 0) or 0
    rounds = value_at(rec, "correction_rounds", 0) or 0
    return rounds >= 1 and bool(narrowed) and applied >= 1, {
        "correction_rounds": rounds,
        "narrowed_to_join_slot": narrowed,
        "applied_patches": applied,
        "refused_patches": value_at(rec, "loop_texture.refused_patches", []),
    }


def _builder_retry_reading(rec: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    """R1 (#1372, #1506): the builder's aimed retry carried its fact and its emission held."""
    retries = _builder_lines(value_at(rec, "loop_texture.emission_retries", []))
    attempts = sorted(
        int(m.group(1)) for line in retries if (m := _RETRY_ATTEMPT.search(line)) is not None
    )
    with_fact = [
        line
        for line in value_at(rec, "loop_texture.retried_with_fact", []) or []
        if _BUILDER_HANDLER in line
    ]
    blind = [
        line
        for line in value_at(rec, "loop_texture.retried_blind", []) or []
        if _BUILDER_HANDLER in line
    ]
    repaired = _builder_lines(value_at(rec, "loop_texture.patch_verifications", []))
    reached = bool(retries) and bool(with_fact) and attempts == [1] and not blind and not repaired
    return reached, {
        "builder_emission_retries": retries,
        "retry_attempts": attempts,
        "retried_with_fact": with_fact,
        "retried_blind": blind,
        "builder_patch_verifications": repaired,
    }


def _required_files_rows(rec: Mapping[str, Any]) -> Any:
    """H1's first source. The registered field when the record carries it; a pre-#1445
    record only has ``by_check``, where the row is absent by the seam's design."""
    if evidence_at(rec, "typed_checks.required_files_rows") is not None:
        return value_at(rec, "typed_checks.required_files_rows", {})
    return (value_at(rec, "typed_checks.by_check", {}) or {}).get("required_files", {})


def _fact(line: str, marker: str) -> str:
    """The log line from ``marker`` to its end — the fact, with the timestamp and logger
    prefix dropped and no width cap (#1330).

    ``line[-200:]`` recorded the 1.7.2 Next.js roll 2 refusals as ``'tion task=…'`` and
    ``'pe=qa.test …'`` — the second with its task id gone — because a qa refusal's fact is
    longer than 200 characters. A window of a line is not the line.
    """
    at = line.find(marker)
    return line[at:].rstrip() if at >= 0 else line.strip()


#: SIP-0096 §17a change 5: the runner's adjudication line, one per round that carried a dispute.
_CONTESTED_MARKER = "contested_rows task="
_CONTESTED_COUNTS = ("confirmed", "rejected", "unruled", "unmatched")


def contested_rows(lines: Sequence[str]) -> list[dict[str, Any]]:
    """Each round's disputes as the analyzer ruled them, from the runner's own line — pure.

    ``checks`` keeps each disputed check with its verdict, so a check confirmed across cycles
    reads as the check defect it is, and ``by`` keeps who disputed, so a producer that disputes
    everything is visible too. A line that does not parse is kept as ``unparsed``.
    """
    entries: list[dict[str, Any]] = []
    for line in lines:
        if _CONTESTED_MARKER not in line:
            continue
        fact = _fact(line, _CONTESTED_MARKER)
        counts = {key: _int_or_none(_field(fact, key)) for key in _CONTESTED_COUNTS}
        if any(v is None for v in counts.values()):
            entries.append({"unparsed": fact})
            continue
        _, _, tail = fact.partition(" — ")
        entries.append(
            {
                "task": _field(fact, "task"),
                "round": _int_or_none(_field(fact, "round")),
                **counts,
                "by": [r for r in (_field(fact, "by") or "").split(",") if r and r != "-"],
                "checks": [
                    c
                    for c in tail.split("; ")
                    if c.endswith((": confirmed", ": rejected", ": unruled"))
                ],
            }
        )
    return entries


def _render_contests(entries: Sequence[Mapping[str, Any]]) -> str:
    if not entries:
        return "none"
    totals = [sum(e.get(key) or 0 for e in entries) for key in _CONTESTED_COUNTS]
    by = _count_by(r for e in entries for r in e.get("by") or ())
    confirmed = sorted(
        {
            c.removesuffix(": confirmed")
            for e in entries
            for c in e.get("checks") or ()
            if c.endswith(": confirmed")
        }
    )
    shown = " / ".join(str(t) for t in totals) + f" ({_render_by_reason(by)})"
    return shown + (f"; confirmed: {'; '.join(confirmed)}" if confirmed else "")


def _field(line: str, key: str) -> str | None:
    """``key=value`` off a space-separated log line — the shape executor readouts use."""
    match = re.search(rf"\b{re.escape(key)}=(\S*)", line)
    return match.group(1) if match else None


def _count_by(values) -> dict[str, int]:
    """``{value: count}``, most frequent first — the shape #1276 requires of every readout.

    An integer says a prediction fired; it never says on what. Three 1.7.1 readouts were
    misread because the reason was thrown away at exactly this line (record §4.6).
    """
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _sum_pairs(entries) -> dict[str, int]:
    """``reason:count`` entries summed by reason — the ``skips=`` field's own shape.

    Counting the entries instead of their counts would report "1 missing_tooling" for a
    verification where three rows skipped, which is the class of misreading #1276 is about.
    """
    counts: dict[str, int] = {}
    for entry in entries:
        reason, _, count = entry.partition(":")
        try:
            counts[reason] = counts.get(reason, 0) + (int(count) if count else 1)
        except ValueError:
            counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


#: The agent-side emission-shape line (``handlers/emission_log.py``). ``reasoning_tokens``
#: and ``reasoning_chars`` are alternatives — Ollama reports no thinking count, so the
#: production arm renders the text's length instead (#1195).
_EMISSION_SHAPE = re.compile(
    r"(?P<handler>\S+) emission shape: chars=(?P<chars>\d+) "
    r"completion_tokens=(?P<tokens>\S+)"
    r"(?: reasoning_tokens=(?P<reasoning_tokens>\S+))?"
    r"(?: reasoning_chars=(?P<reasoning_chars>\d+))?"
    r" fences=(?P<fences>\{[^}]*\})"
)

#: An emission is CONTENTLESS when it addresses no file and is shorter than a sentence or
#: two of intent (1.7.2 plan §4, prediction L1). The 1.7.1 sample ran 0–265 chars.
CONTENTLESS_CHARS = 400


def emission_shapes(lines: list[str]) -> list[dict]:
    """Every agent emission's shape, parsed — pure, so the parse is testable."""
    shapes = []
    for line in lines:
        match = _EMISSION_SHAPE.search(line)
        if not match:
            continue
        fences = {
            key: int(value) for key, value in re.findall(r"'(\w+)': (\d+)", match.group("fences"))
        }
        shapes.append(
            {
                "handler": match.group("handler"),
                "chars": int(match.group("chars")),
                "completion_tokens": match.group("tokens"),
                "reasoning_tokens": match.group("reasoning_tokens"),
                "reasoning_chars": match.group("reasoning_chars"),
                "fences": fences,
                "fences_total": sum(fences.values()),
            }
        )
    return shapes


def texture_from_emission_shapes(lines: list[str]) -> dict:
    """The emission readouts, read from the emission itself (#1276, #1268).

    ``contentless_emissions`` is prediction L1's instrument and carries each emission's
    own ``chars``/``completion_tokens``, so a record says what the model actually returned
    rather than that something was missing downstream. ``empty_repair_emissions`` is the
    repair-handler subset of the same fact — it used to key on a runtime-api log token
    that both 1.7.1 prose-only repairs failed to produce.
    """
    shapes = emission_shapes(lines)
    contentless = [
        shape
        for shape in shapes
        if shape["fences_total"] == 0 and shape["chars"] < CONTENTLESS_CHARS
    ]
    return {
        "emissions_logged": len(shapes),
        "contentless_emissions": contentless,
        "contentless_by_handler": _count_by(shape["handler"] for shape in contentless),
        "empty_repair_emissions": [shape for shape in contentless if "repair" in shape["handler"]],
        # #1285 (1.7.2 record §8): "qa primary tokens" was declared as texture and no roll
        # record carried it — the driver parsed each emission's tokens and kept only the
        # contentless ones. Every emission's tokens by handler, so the qa authoring pair's
        # completion and reasoning spend is readable from the record, by mode.
        "emission_tokens_by_handler": emission_tokens_by_handler(shapes),
    }


def texture_from_agent_lines(agent_lines: list[str]) -> dict:
    """Every readout ``loop_texture`` takes from the agents' windows, in one place, so the
    marker self-check exercises exactly what a roll's record reads (#1632)."""
    out = texture_from_emission_shapes(agent_lines)
    out.update(texture_from_retry_feedback(agent_lines))
    out["repair_revision_forms"] = repair_revision_forms(agent_lines)
    out["self_eval_revision_forms"] = revision_forms(agent_lines, _SELF_EVAL_FORM_MARKER)
    out["qa_retake_revision_forms"] = revision_forms(agent_lines, _QA_RETAKE_FORM_MARKER)
    # #1724: each re-take's verification, and each pass that wrote a whole file.
    out["retake_verifications"] = retake_verifications(agent_lines)
    out["self_eval_file_emissions"] = self_eval_file_emissions(agent_lines)
    # #1311: L8a — the model emitted under the placeholder and the extractor repaired it
    # (read from the agent's log, the only place it is visible).
    out["placeholder_strips"] = placeholder_strips(agent_lines)
    # #1588: which attempts each declared fault actually bit, from the hook's own lines.
    out["faults_applied"] = faults_applied(agent_lines)
    # 1.8.2 plan §4.1: each self-evaluation pass, by handler (`compile-loop`), and each task
    # the entrypoint refused on redelivery (`redelivery`).
    out["self_eval_passes"] = [
        m.group("handler") for line in agent_lines if (m := _SELF_EVAL_SHAPE.search(line))
    ]
    out["redelivered_refusals"] = [
        _field(line, "task")
        for line in agent_lines
        if any(mark in line for mark in _UNRUN_FAILURES)
    ]
    return out


#: A self-evaluation pass's own emission-shape line (``<handler>:self_eval emission shape:``).
_SELF_EVAL_SHAPE = re.compile(r"(?P<handler>\w+):self_eval emission shape:")
#: A task the entrypoint failed without running it again: since #1977 past its attempts, and
#: before it (#1627) on its first redelivery, kept so the older logs still read.
_UNRUN_FAILURES = ("task_failed_unrun: ", "redelivered_task_refused: ")


_RETRY_APPENDED = "emission retry feedback appended for"
_RETRY_NOT_APPENDED = "emission retry feedback NOT appended for"


def texture_from_retry_feedback(agent_lines: list[str]) -> dict:
    """R1's field (1.7.4 plan §3.1; #1372) — read from the handler's own trace, pure.

    An aimed emission retry carries the prior attempt's emission-shape fact only if the
    handler rendered the feedback appendix; ``cycle/base.py`` logs the positive trace
    ("appended for … signature=… expected_files=N") and the negative one ("NOT appended …
    re-rolls blind"). Before #1372 only the develop handler renders it, so a qa or builder
    retry leaves neither line: the field exists before the fix so the pre-registration has
    a producer to check, and the record reads a retry with no line as blind by subtraction
    from ``emission_retries``.
    """
    return {
        "retried_with_fact": [
            _fact(line, _RETRY_APPENDED) for line in agent_lines if _RETRY_APPENDED in line
        ],
        "retried_blind": [
            _fact(line, _RETRY_NOT_APPENDED) for line in agent_lines if _RETRY_NOT_APPENDED in line
        ],
    }


_REVISION_FORM_MARKER = "repair_revision_form "


def repair_revision_forms(agent_lines: list[str]) -> list[dict]:
    """Every repair's revision form (SIP-0107 §46a, §39.8), parsed from the handler's own line —
    pure.

    One line per repair, logged in the repairing role's container: what the edit form offered
    (each file, with the entities listed for it), the form the response took (``edits``,
    ``whole_file``, ``edits_and_whole_file``, ``fill``, ``new_files_only`` or ``none``), and the
    transaction's result. ``whole_file_offered`` is §46a's unauthorized whole-file fallback,
    counted per cell before the flip. A line that does not parse is kept as ``unparsed`` rather
    than dropped, so a changed format cannot read as fewer repairs.
    """
    return revision_forms(agent_lines, _REVISION_FORM_MARKER)


_SELF_EVAL_FORM_MARKER = "self_eval_revision_form "
_QA_RETAKE_FORM_MARKER = "qa_retake_revision_form "


def revision_forms(agent_lines: list[str], form_marker: str) -> list[dict]:
    """Every line carrying ``form_marker``'s JSON revision form, in order — pure. A repair, a
    self-evaluation pass and a qa re-take each log under their own marker (SIP-0086 §12a change
    3), and no marker contains another, so a pass never reads as a repair."""
    forms = []
    for line in agent_lines:
        _, marker, payload = line.partition(form_marker)
        if not marker:
            continue
        try:
            forms.append(json.loads(payload))
        except ValueError:
            forms.append({"unparsed": line.strip()})
    return forms


_SELF_EVAL_TRIGGER = re.compile(r"self_eval trigger: failing_checks=\[(?P<checks>[^\]]*)\]")
_SUITE_RUN = re.compile(
    r"(?P<handler>\w+) suite: framework=(?P<framework>\S+) executed=(?P<executed>\w+) "
    r"exit_code=(?P<exit_code>\S+) tests_passed=(?P<tests_passed>\w+)"
)
#: The first path a whole-file emission names, off its shape line's ``head`` (a path fence
#: opens ```` ```<lang>:<path> ````).
_HEAD_FENCE_PATH = re.compile(r'head="```[\w+#.-]*:(?P<path>[^\s"]+)')


def _agent_line_time(line: str) -> str | None:
    """An agent log line's own timestamp, as UTC ISO (the containers log UTC)."""
    match = re.match(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}),(\d{3})", line)
    return f"{match[1]}T{match[2]}.{match[3]}+00:00" if match else None


def _whole_file_emission(line: str) -> dict | None:
    """A self-evaluation pass's emission, when it writes whole files (path or plain fences)."""
    shapes = emission_shapes([line]) if _SELF_EVAL_SHAPE.search(line) else []
    if not shapes:
        return None
    fences = shapes[0]["fences"]
    if not (fences.get("path", 0) or fences.get("plain", 0)):
        return None
    head = _HEAD_FENCE_PATH.search(line)
    return {
        "handler": shapes[0]["handler"].removesuffix(":self_eval"),
        "at": _agent_line_time(line),
        "chars": shapes[0]["chars"],
        "path_fences": fences.get("path", 0),
        "plain_fences": fences.get("plain", 0),
        "first_path": head.group("path") if head else None,
    }


def self_eval_file_emissions(agent_lines: list[str]) -> list[dict]:
    """Every self-evaluation pass whose emission adds or re-emits whole files — pure (#1724).

    A pass offered the edit form logs a ``self_eval_revision_form``; a pass that writes a file
    logged nothing but its emission shape, so a record could not show that a verified tree was
    a task's own emission plus a file a pass supplied. The shape names the fences it carried and
    its head names the first path; which files beyond the first is not logged anywhere.
    """
    return [e for line in agent_lines if (e := _whole_file_emission(line)) is not None]


def retake_verifications(agent_lines: list[str]) -> list[dict]:
    """Each qa re-take and what verified it, read in the qa container's own order — pure (#1724).

    The re-take's revision form was recorded and its verification was not: it completes on the
    ordinary task path, where no patch verification or identity line is written. So each
    ``qa_retake_revision_form`` line opens an episode that collects what followed it in that
    container: the typed checks that failed on the re-take (their ``subtask`` is the task index
    its stored evaluation is filed under), the self-evaluation pass they triggered and any file
    it wrote, and the suite run. The suite line closes the episode; the next task's emission, or
    another re-take, closes it without one, and ``suite`` stays None — a re-take whose suite
    never ran is a reading, not a gap. The stored evaluation is joined in ``loop_texture``.
    """
    episodes: list[dict] = []
    current: dict | None = None
    for line in agent_lines:
        _, marker, payload = line.partition(_QA_RETAKE_FORM_MARKER)
        if marker:
            if current is not None:
                episodes.append(current)
            current = _open_retake(line, payload)
        elif current is not None and _fold_into_retake(current, line):
            episodes.append(current)
            current = None
    if current is not None:
        episodes.append(current)
    return episodes


def _open_retake(line: str, payload: str) -> dict:
    try:
        form = json.loads(payload)
    except ValueError:
        form = {"unparsed": line.strip()}
    return {
        "at": _agent_line_time(line),
        "task_type": form.get("task_type"),
        "form": form.get("form"),
        "accepted": form.get("accepted"),
        "edited": list(form.get("edited") or []),
        "new_files": list(form.get("new_files") or []),
        "offered": sorted(form.get("offered") or {}),
        "task_index": None,
        "task_index_from": None,
        "failed_on_retake": [],
        "self_eval_trigger": None,
        "self_eval_emissions": [],
        "suite": None,
    }


def _fold_into_retake(episode: dict, line: str) -> bool:
    """One qa-container line into an open re-take; True when the line closes it — its suite
    run, or the next task's emission (no suite ran for this one)."""
    if _EMISSION_SHAPE.search(line) and not _SELF_EVAL_SHAPE.search(line):
        return True
    if "typed_acceptance_check subtask=" in line:
        if episode["task_index"] is None:
            episode["task_index"] = _int_or_none(_field(line, "subtask"))
            episode["task_index_from"] = "typed_check_line"
        if episode["self_eval_trigger"] is None and _field(line, "status") == "failed":
            episode["failed_on_retake"].append(_field(line, "check"))
    elif (m := _SELF_EVAL_TRIGGER.search(line)) is not None:
        episode["self_eval_trigger"] = re.findall(r"'([^']+)'", m.group("checks"))
    elif (emission := _whole_file_emission(line)) is not None:
        path = emission["first_path"]
        emission["re_emits_offered"] = None if path is None else path in episode["offered"]
        episode["self_eval_emissions"].append(emission)
    elif (m := _SUITE_RUN.search(line)) is not None:
        episode["suite"] = {
            "framework": m.group("framework"),
            "executed": m.group("executed") == "True",
            "exit_code": _int_or_none(m.group("exit_code")),
            "tests_passed": m.group("tests_passed") == "True",
        }
        return True
    return False


#: A plan task's dispatch in the runtime-api window: its index and type off the id.
_TASK_DISPATCH = re.compile(r"Dispatched task task-run_[0-9a-f]+-m(?P<index>\d+)-(?P<type>\S+) ")


def index_retakes_by_dispatch(episodes: list[dict], runtime_logs: list[str]) -> list[dict]:
    """A re-take's task index, read from its own dispatch when its typed-check lines named none.

    The agent logs a ``typed_acceptance_check`` line only for a check that did not pass, so a
    re-take whose checks all passed names no index — on A′, four of six. The re-take is the
    re-dispatch of its task, and the executor dispatches plan tasks one at a time, so the last
    dispatch of the re-take's own task type before its form line is its dispatch.
    """
    dispatches = [
        (_as_utc(_agent_line_time(line)), int(m.group("index")), m.group("type"))
        for line in runtime_logs
        if (m := _TASK_DISPATCH.search(line)) is not None
    ]
    indexed = []
    for episode in episodes:
        episode = dict(episode)
        at = _as_utc(episode.get("at"))
        if episode.get("task_index") is None and at is not None:
            before = [
                index
                for when, index, task_type in dispatches
                if when is not None and when <= at and task_type == episode.get("task_type")
            ]
            if before:
                episode["task_index"] = before[-1]
                episode["task_index_from"] = "dispatch"
        indexed.append(episode)
    return indexed


def stored_task_evaluations(cfg: SetConfig, cycle_id: str, run_id: str) -> dict[int, list[dict]]:
    """Every stored typed-check evaluation, by task index, oldest first (#1724).

    A task evaluated twice (a failed attempt, then its re-take) stores two
    ``typed_check_evaluation_task_<N>.json`` artifacts; ``created_at`` orders them.
    ``workspace_revision_id`` is the ACCEPTED WORKSPACE the task started from — the executor
    cuts it at dispatch (``dispatched_flow_executor``, #734 Slice A) — so both attempts carry
    the same id, and the tree the checks actually ran on is that revision plus the task's own
    emission. Whether what was verified is what persisted is #1727's question, not this id's.
    """
    by_index: dict[int, list[dict]] = {}
    for art in artifact_dirs(cfg, cycle_id, run_id):
        meta = _metadata(art) or {}
        for path in art.glob("typed_check_evaluation_*.json"):
            try:
                doc = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            index = _int_or_none(doc.get("task_index"))
            if index is None:
                continue
            rows = doc.get("evaluations") or []
            by_index.setdefault(index, []).append(
                {
                    "artifact_id": meta.get("artifact_id") or art.name,
                    "created_at": str(meta.get("created_at") or ""),
                    "workspace_revision_id": doc.get("workspace_revision_id"),
                    "statuses": _count_by(str(r.get("status") or "?") for r in rows),
                    "failed_checks": sorted(
                        str(r.get("check")) for r in rows if r.get("status") == "failed"
                    ),
                }
            )
    for evaluations in by_index.values():
        evaluations.sort(key=lambda e: _as_utc(e["created_at"]) or datetime.min.replace(tzinfo=UTC))
    return by_index


def _as_utc(stamp: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return None


def join_retake_evaluations(
    episodes: list[dict], evaluations: Mapping[int, list[dict]]
) -> list[dict]:
    """Each re-take with the first evaluation of its task stored after it — its final one
    (#1724). The reason is named when there is none, so a missing verification reads as a
    fact about the run rather than an empty field."""
    joined = []
    for episode in episodes:
        episode = dict(episode)
        index, at = episode.get("task_index"), _as_utc(episode.get("at"))
        after = [
            e
            for e in evaluations.get(index, [])
            if at is None or (_as_utc(e["created_at"]) or at) >= at
        ]
        episode["final_evaluation"] = after[0] if after else None
        if not after:
            episode["final_evaluation_reason"] = (
                "neither a typed-check line nor a dispatch named the re-take's task index"
                if index is None
                else f"no evaluation of task {index} was stored after the re-take"
            )
        joined.append(episode)
    return joined


def _int_or_none(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def emission_tokens_by_handler(shapes: list[dict]) -> dict[str, dict]:
    """Per handler: emissions, and the summed completion / reasoning tokens and reasoning
    chars where the shape line carried them — pure. A token field the adapter did not
    report (``None``) is counted as absent, not as zero, so a record can tell "no spend"
    from "unreported" (the #1285 shape: a declared field with no producer)."""
    out: dict[str, dict] = {}
    for shape in shapes:
        row = out.setdefault(
            shape["handler"],
            {
                "emissions": 0,
                "completion_tokens": 0,
                "reasoning_tokens": 0,
                "reasoning_chars": 0,
                "unreported_completion": 0,
                "unreported_reasoning": 0,
            },
        )
        row["emissions"] += 1
        for field_name, key in (
            ("completion_tokens", "completion_tokens"),
            ("reasoning_tokens", "reasoning_tokens"),
            ("reasoning_chars", "reasoning_chars"),
        ):
            value = _int_or_none(shape.get(key))
            if value is None:
                if field_name != "reasoning_chars":
                    row["unreported_" + field_name.split("_")[0]] += 1
                continue
            row[field_name] += value
    return dict(sorted(out.items()))


#: A refund's own line, in both forms: ``… refunded: the repair emitted no content`` and, since
#: #1697, ``… refunded (round s01): the repair emitted no content``. The collector matched the
#: first literally, so on the first deploy carrying #1697 every refund read as none.
_REFUND_LINE = re.compile(r"refunded(?: \(round s\d+\))?: the repair emitted no content")


def texture_from_logs(logs: list[str]) -> dict:
    """The loop's readouts from the runtime-api log window — pure, so the parse is testable.

    1.6.6 (plan §2.3): ``refused_patches`` (patch verification refused the repair — never
    applied), ``applied_patches`` (a retest ran, or verification passed), and
    ``plan_defect_after_zero_applied`` — prediction R4's falsifier, readable from the
    record instead of the executor log. ``refused_rounds_not_counted`` is D's own line;
    ``evidence_superseded`` is F's (#1111).
    """
    # A patch is APPLIED when verification passed or a retest ran on it; it is REFUSED when
    # verification failed, or came back unverifiable and the executor re-dispatched the task
    # instead of retesting (a dev task with no executable typed checks — the Next.js 1.6.6
    # shakeout's shape, which the first reading of this readout missed). Read sequentially
    # per task so an unverifiable-then-retest pair counts once, as applied.
    refused: list[str] = []
    verifications: list[str] = []
    applied = 0
    pending: dict[str, str] = {}  # task -> the unverifiable line awaiting its fate
    for line in logs:
        if "patch_verification task=" in line:
            verifications.append(_fact(line, "patch_verification task="))
            task = line.split("patch_verification task=", 1)[1].split()[0]
            if "status=passed" in line:
                applied += 1
            elif "status=failed" in line:
                refused.append(_fact(line, "patch_verification task="))
            elif "status=unverifiable" in line:
                pending[task] = _fact(line, "patch_verification task=")
        elif "patch_retest task=" in line:
            task = line.split("patch_retest task=", 1)[1].split()[0]
            pending.pop(task, None)
            applied += 1
        elif "Dispatched task " in line:
            task = line.split("Dispatched task ", 1)[1].split()[0]
            if task in pending:
                refused.append(pending.pop(task))
    refused.extend(pending.values())
    terminations = [
        _fact(line, "correction_terminated_plan_defect")
        for line in logs
        if "correction_terminated_plan_defect" in line
    ]
    return {
        "narrowed_targets": [
            _fact(line, "correction_repair_target:")
            for line in logs
            if "narrowed to the slot" in line
        ],
        "language_fallbacks": sum("falling back to same-language" in line for line in logs),
        "fill_targets": [
            _fact(line, "correction_repair_locus:") for line in logs if "re-fills slot" in line
        ],
        # Never logged in this window (the qa handler logs it in its own container), so it is
        # declared unaskable in EVIDENCE_FIELDS and the stored fact is
        # fill_merge_evidence[].self_eval_fills (#1445). Its filter key is gone (#1632).
        "self_eval_fill_merges": [
            _fact(line, "self_eval fills") for line in logs if "self_eval fills" in line
        ],
        "refused_patches": refused,
        # 1.7.4: every verification as a fact, so a readout can find the one for a named
        # task (the contentless-builder diagnostic asks whether the BUILDER's repair was
        # verified, which the aggregate above cannot say).
        "patch_verifications": verifications,
        "applied_patches": applied,
        # #1310: the retests themselves, so a diagnostic can say WHICH task's repair was
        # retested (L2 is "the repair that supplied the suite is retested" — for a qa task).
        "retests": [
            _fact(line, "patch_retest task=") for line in logs if "patch_retest task=" in line
        ],
        "plan_defect_terminations": terminations,
        "plan_defect_after_zero_applied": bool(terminations) and applied == 0,
        "refused_rounds_not_counted": [
            _fact(line, "plan_defect terminal")
            for line in logs
            if "not counted as a repeat (#1129)" in line
        ],
        # 1.7.4 (#1372): every emission retry the executor aimed, as a fact. Read beside
        # ``retried_with_fact`` / ``retried_blind`` (the agents' side of the same seam): a
        # retry aimed here with no "appended" line in any agent window is a retry that
        # re-rolled blind — a handler that never renders the appendix leaves no trace of
        # its own, which is the #1372 shape (qa and the builder today; develop renders it).
        "emission_retries": [
            _fact(line, "Retryable failure for") for line in logs if "Retryable failure for" in line
        ],
        # 1.7.4 (#968, A1): the structured half of an analyzer claim refuted by the
        # workspace (`_verified_implicated_files`) — the control beside the prose half,
        # which nothing checks yet and which the decision reads.
        # 1.7.4 (#1374, F1): the framework rows the accepted-patch path re-derived on the
        # patched set — the corrected result's own row, read from the executor's line
        # ("patch task=… re-derived required_files on the patched set: passed=… missing=…").
        # The contentless-builder diagnostic showed `typed_checks.by_check` carries no such
        # row: the re-derivation is composed into the result, not stored as an evaluation
        # artifact, so this line is the only place the fact is visible from outside.
        # H1 (1.7.4) reads "no counted roll is rejected or blocked on the handoff", and
        # its own blind spot is that a NEW required file the profile derives fails
        # identically under a different name. So the readout is every required file the
        # roll's own evidence names, never the one the bar is about (#1312 added
        # `required=` to the row and to this line).
        "required_files_declared": sorted(
            {
                name
                for line in logs
                if "re-derived required_files" in line
                for name in (_field(line, "required") or "").split(",")
                if name and name != "-"
            }
        ),
        "framework_rows_rederived": [
            _fact(line, "patch task=") for line in logs if "re-derived required_files" in line
        ],
        # SIP-0107 §20 / §39.4: every accepted patch names the candidate it verified and the set
        # it stored; a mismatch fails the run, so a disagreeing entry is the failure's own line.
        "candidate_identities": [
            {
                "task": _field(line, "task"),
                "verified": _field(line, "verified_revision_id"),
                "persisted": _field(line, "persisted_revision_id"),
                "agree": "MISMATCH" not in line
                and _field(line, "verified_revision_id") == _field(line, "persisted_revision_id"),
            }
            for line in logs
            if "patch_candidate_identity task=" in line
        ],
        "analyzer_claims_dropped": [
            _fact(line, "correction_repair_target:")
            for line in logs
            if "dropped, not aimed at (#968)" in line
        ],
        # #1600: #968's PROSE half, which is the one an own-artifact route actually reaches.
        "analyzer_claims_refuted": analyzer_claims_refuted(logs),
        # L4 (#1273): the executor REFUNDS a round whose repair emitted no content — the
        # round is re-taken rather than spent (#1053/#998). This is the seam L4 names, and it
        # is a different mechanism from the #1129 exclusion above (a refused patch's
        # signature not counted as a repeat): the 1.7.3 chain diagnostic on the pinned deploy
        # refunded round 0 exactly as predicted and the readout, wired to the wrong field,
        # read L4 as not reached.
        "refunded_rounds": [
            _fact(line, "correction attempt") for line in logs if _REFUND_LINE.search(line)
        ],
        "evidence_superseded": [
            _fact(line, "patch_retest task=") for line in logs if "evidence superseded" in line
        ],
        # #1522: every repair kept, with the round's failure count before and its
        # retest's after, and what it cleared. The executor's own line for the same keep (the
        # re-derived workspace) carries no counts and is not a second keep.
        "progress_kept": [
            _fact(line, "progress_kept task=")
            for line in logs
            if "progress_kept task=" in line and " failing_before=" in line
        ],
        # 1.8.2 item 15: every task the orchestrator failed because its declared wait ran out.
        "task_timeouts": [
            _fact(line, "task_timeout task=") for line in logs if "task_timeout task=" in line
        ],
        # SIP-0096 §17a change 5: every round that carried a dispute, and what came of it.
        "contested_rows": contested_rows(logs),
        # 1.7.1 (plan §4). R2: a qa-owned own-frame failure routed to the qa repair
        # (#1130). R4: the qa repair brief's case count (#1123) and an undeclared-anchor
        # routing. R7: patch verifications decided by the producing agent's own executed
        # rows (#1229, rule B) versus those that came back unverifiable because nothing
        # executed where verification ran.
        "qa_owned_routed": [
            _fact(line, "correction_repair_locus:") for line in logs if "qa_owned_routed" in line
        ],
        # Every own_artifact locus, whichever branch decided it. L7 asks whether an own-frame
        # failure reached the qa repair; `qa_owned_routed` is ONE of the branches that route it
        # there (#1130, #970's re-fill, the absent-anchor rule, #1581's unanimity until #3488 and
        # the analysis's own answer since), and reading only that literal marker made a routing
        # that worked read as a routing that did not. Deploy A's `cyc_464625db7c2b` routed through
        # unanimity and L7 read NO on a held invariant. Same family as #1616 — read the mechanism,
        # not a token.
        "own_artifact_locus": [
            _fact(line, "correction_repair_locus:")
            for line in logs
            if _AFFIRMATIVE_OWN_ARTIFACT in line
        ],
        "absent_anchor_routed": [
            _fact(line, "correction_repair_locus:")
            for line in logs
            if "absent_anchor_routed" in line
        ],
        # #1276: the count alone cannot be read — a zero-case brief is correct when the
        # failed result carried no behavioural evidence and is the #1273 defect when it
        # did. Each record carries the count, the result the evidence was built from, and
        # whether that result had a ``tests_pass`` row at all.
        "repair_brief_case_counts": [
            {
                "cases": int(m.group("cases")),
                "from": m.group("source") or "?",
                "tests_pass_rows": int(m.group("rows")) if m.group("rows") else None,
            }
            for m in (
                re.search(
                    r"carries (?P<cases>\d+) failing case\(s\) for .*?"
                    r"(?: from=(?P<source>\S+) tests_pass_rows=(?P<rows>\d+))?$",
                    line.rstrip(),
                )
                for line in logs
                if "correction_repair_brief:" in line
            )
            if m
        ],
        "decided_by_agent": sum(
            int(m.group(1))
            for m in (re.search(r"decided_by_agent=(\d+)", line) for line in logs)
            if m
        ),
        # #1276: "unverifiable" is a verdict, not a reason. The 1.7.1 R7 readout counted
        # every ``no_executed_blocking_checks`` as an absent toolchain; Next.js roll 1's
        # came from an absent file (a prose-only repair). Both facts are on the line —
        # the verdict's own ``reason=`` and, since this issue, the rows' ``skips=``.
        "unverifiable_by_reason": _count_by(
            _field(line, "reason") or "unstated"
            for line in logs
            if "patch_verification task=" in line and "status=unverifiable" in line
        ),
        # The whole fact, not the unverifiable half. This counted skips only on
        # verifications that came back `unverifiable`, and read 0 for the React
        # checkpoint on deploy B — whose qa repair PASSED verification while three
        # `frontend_compiles` rows never ran (`skips=missing_tooling:3`), demoting
        # three already-passed view criteria. A skip on a passing verification is the
        # one this readout exists to surface (#1261, CLAUDE.md: count non-execution
        # beside failure).
        "no_execution_by_skip_reason": _sum_pairs(
            entry
            for line in logs
            if "patch_verification task=" in line
            for entry in (_field(line, "skips") or "").split(",")
            if entry and entry != "-"
        ),
        "no_execution_on_passed_verifications": _sum_pairs(
            entry
            for line in logs
            if "patch_verification task=" in line and "status=passed" in line
            for entry in (_field(line, "skips") or "").split(",")
            if entry and entry != "-"
        ),
        "repeated_round_ids": repeated_round_ids(logs),
    }


#: A repair's or a retest's dispatch line, its id carrying the round index (#1697).
_ROUND_DISPATCH = re.compile(r"Dispatched task (?P<id>(?:repair|retest)-\S+)")


def repeated_round_ids(logs: list[str]) -> list[str]:
    """Repair and retest ids dispatched more than once in the run's window — pure (#1697).

    A repair's id is ``repair-<run>-<round:02d>-<type>`` and a retest's the same with
    ``retest-``. The round is the run's correction counter, which a refunded round does not
    advance, so two dispatches can share an id (deploy A's `redelivery`: two qa repairs, both
    ``repair-run_f10f98e6-00-qa.test_repair``). Every join keyed on that index — the retest
    readout (item 1), L4's refund — would merge the two rounds and not know it.
    """
    seen: dict[str, int] = {}
    for line in logs:
        if (m := _ROUND_DISPATCH.search(line)) is not None:
            seen[m.group("id")] = seen.get(m.group("id"), 0) + 1
    return sorted(task for task, n in seen.items() if n > 1)


def repeated_round_indices(ids: Sequence[str]) -> set[int]:
    """The round indices ``repeated_round_ids`` names."""
    return {
        int(m.group(1))
        for task in ids or ()
        if (m := _REPAIR_TASK.match(task) or _RETEST_TASK.match(task)) is not None
    }


#: The typed checks the predictions read per roll, by check name. Read from every stored
#: ``typed_check_evaluation_*.json`` of the implementation run, so the readout is the
#: stored state, never a log.
#:
#: **Named for the check, not for a verdict (#1276).** These were ``kind_gate_rejections``
#: and friends, and reported an integer: React roll 5's "1 kind-gate rejection" was
#: ``assertion_kinds_match`` failing with ``file_not_found`` — the gate never rejected
#: anything. A row's reason is the readout; the count is what the reason is counted by.
_PREDICTION_CHECKS = {
    "assertion_kinds_match_rows": "assertion_kinds_match",
    "additive_containment_rows": "additive_containment",
    "dom_anchor_queries_rows": "dom_anchor_queries",
    "container_packaging_rows": "container_packaging",
    "undefined_names_rows": "undefined_names",
}

#: The row statuses a readout reports separately. ``skipped`` is here because #1261's gap
#: arrived as skipped rows and was invisible to a count of failed ones (CLAUDE.md).
_READOUT_STATUSES = ("failed", "skipped")


def typed_checks_by_check(cfg: SetConfig, cycle_id: str, impl_run: str | None) -> dict:
    """Per-check row counts by status over the run's stored typed-check evaluations, the
    prediction readouts derived from them, and ``checks_by_environment`` — which role's
    container each evaluation ran in (the artifact's task type names the producing role;
    rule B puts every emission-time evaluation there, #1229).

    Every field is in the vocabulary (#1445): without an implementation run, or without a
    stored evaluation, they are unaskable; a prediction check no row of which was
    evaluated is unaskable for that check rather than "0 failed, 0 skipped"; and
    ``required_files_rows`` — H1's first source — is unaskable on every roll, because the
    seam filters the framework's row out of the artifact by design.
    """
    by_check: dict[str, dict[str, dict[str, int]]] = {}
    by_env: dict[str, int] = {}
    evaluations_stored = 0
    for art in artifact_dirs(cfg, cycle_id, impl_run) if impl_run else []:
        for path in art.glob("typed_check_evaluation_*.json"):
            try:
                doc = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            evaluations_stored += 1
            task_type = str(doc.get("task_type") or "")
            role = task_type.split(".", 1)[0] if task_type else "?"
            env = f"agent:{role}"
            for row in doc.get("evaluations") or []:
                name = str(row.get("check") or "").removeprefix("acceptance:")
                status = str(row.get("status") or "?")
                reason = str(row.get("reason") or "unstated")
                reasons = by_check.setdefault(name, {}).setdefault(status, {})
                reasons[reason] = reasons.get(reason, 0) + 1
                by_env[env] = by_env.get(env, 0) + 1
    readouts = {
        key: {
            status: dict(
                sorted(
                    by_check.get(check, {}).get(status, {}).items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )
            )
            for status in _READOUT_STATUSES
        }
        for key, check in _PREDICTION_CHECKS.items()
    }
    fields = {
        "by_check": by_check,
        "checks_by_environment": by_env,
        "stale_evaluations": _stale_evaluations(cfg, cycle_id, impl_run) if impl_run else [],
        **readouts,
        "required_files_rows": by_check.get("required_files", {}),
    }
    context = {
        "no_implementation_run": impl_run is None,
        "no_typed_check_evaluation_stored": evaluations_stored == 0,
        "filtered_at_typed_check_seam": "required_files" not in by_check,
        **{
            f"check_never_evaluated:{check}": check not in by_check
            for check in _PREDICTION_CHECKS.values()
        },
    }
    return with_states("typed_checks", fields, context)


def _stale_evaluations(cfg: SetConfig, cycle_id: str, impl_run: str) -> list[dict]:
    """Evaluations stored more than once WITHOUT being re-run — L3's blind spot (#1318).

    L3 (#1271) reads "the summary's failed rows against the last stored evaluation". On
    1.7.2 roll 1 the last stored evaluation of the builder task WAS failed, so that read
    said L3 held — while the artifact was a byte-identical re-store of the pre-patch
    evaluation, written eleven milliseconds before the patch's own file landed. The miss
    is only visible by comparing ``evaluated_at`` and ``workspace_revision_id`` across
    versions of the same evaluation file: a later STORE carrying an earlier EVALUATION is
    a run being judged on a tree that no longer exists.

    Reports one row per such file, so a readout that cannot see its own miss is replaced
    by one that names it.
    """
    versions: dict[str, list[tuple[str, str, str, list[str]]]] = {}
    for art in artifact_dirs(cfg, cycle_id, impl_run):
        meta = _metadata(art)
        stored = str((meta or {}).get("created_at") or "")
        for path in art.glob("typed_check_evaluation_*.json"):
            try:
                doc = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            failed = sorted(
                {
                    str(row.get("check") or "")
                    for row in doc.get("evaluations") or []
                    if str(row.get("status") or "") in ("failed", "error")
                }
            )
            versions.setdefault(path.name, []).append(
                (
                    stored,
                    str(doc.get("evaluated_at") or ""),
                    str(doc.get("workspace_revision_id") or "")[:12],
                    failed,
                )
            )
    stale: list[dict] = []
    for name, rows in sorted(versions.items()):
        if len(rows) < 2:
            continue
        rows.sort()
        first, last = rows[0], rows[-1]
        if last[1] == first[1] and last[2] == first[2]:
            stale.append(
                {
                    "artifact": name,
                    "stored_versions": len(rows),
                    "first_stored": first[0],
                    "last_stored": last[0],
                    "evaluated_at": last[1],
                    "workspace_revision_id": last[2],
                    "failed_rows_carried": last[3],
                }
            )
    return stale


# ---------------------------------------------------------------------------
# The retest readout (1.8.2 plan §3.2 item 1): where a retested patch still fails
# ---------------------------------------------------------------------------

#: A retest's own report and a repair's own artifacts, joined by the round they carry: the index,
#: and since #1697 the run's round sequence (``-00-s01-``). Rounds that share an index — a refunded
#: round and the one that re-takes it — are distinct rounds; an id without a sequence reads as before.
_RETEST_TASK = re.compile(r"^retest-run_[0-9a-f]+-(\d+)-(?:s(\d+)-)?")
_REPAIR_TASK = re.compile(r"^repair-run_[0-9a-f]+-(\d+)-(?:s(\d+)-)?")


def _round_key(match: re.Match[str]) -> tuple[int, int | None]:
    """A round's identity off its task id: ``(index, sequence)``, the sequence None before #1697."""
    return int(match.group(1)), int(match.group(2)) if match.group(2) else None


#: pytest --tb=short: a failure block's header, a repo frame (relative, so site-packages and
#: the interpreter's own frames never count), and the short summary's node id.
_PYTEST_HEADER = re.compile(r"^_{3,} (?:ERROR collecting )?(\S.*?) _{3,}$")
_PYTEST_FRAME = re.compile(r"^([\w.][\w./-]*\.py):(\d+):")
_PYTEST_SUMMARY = re.compile(r"^(?:FAILED|ERROR) (\S+?)(?: - .*)?$")
#: vitest: the run's root (a repo-relative prefix for its frames), the verbose ✓/× lines, a
#: failure block's header, and a frame (``❯ fn path:line:col`` or ``File: path:line:col``).
_VITEST_ROOT = re.compile(r"\bRUN\s+v[\d.]+\s+/tmp/qa_[^/\s]+/?(\S*)")
_VITEST_RESULT = re.compile(r"^\s*([✓×])\s+(.+?)\s*$")
_VITEST_FAIL = re.compile(r"^\s*FAIL\s+(.+?)\s*$")
_VITEST_FRAME = re.compile(
    r"(?:❯|File:)\s+(?:\S+\s+)?(/tmp/qa_[^/\s]+/\S+?|[\w@.\[\]/-]+?\.[cm]?[jt]sx?):(\d+):\d+"
)
#: A retest report whose tests executed at all (a transform or collection error is a failure
#: with no test run; a report with neither is a suite that never started).
_TESTS_RAN = re.compile(r"\b\d+ passed\b|\b\d+ failed\b|^\s*[✓×]\s", re.M)
#: vitest's verbose line ends with the test's duration; its failure block's header does not.
_VITEST_DURATION = re.compile(r"\s+\d+(?:\.\d+)?m?s$")


class _ReportParser:
    """One qa ``test_report.md``, line by line: pytest's blocks and summary, vitest's verbose
    results and failure blocks, each failure's repo frames."""

    def __init__(self) -> None:
        self.failures: dict[str, list[tuple[str, int]]] = {}
        self.passed: set[str] = set()
        self.named_passes = False
        self.node_ids: dict[str, str] = {}
        self.root = ""
        self.current: str | None = None

    def feed(self, line: str) -> None:
        if m := _VITEST_ROOT.search(line):
            self.root = m.group(1).strip("/")
        if not (self._header(line) or self.current is None):
            self._frame(line)

    def _header(self, line: str) -> bool:
        if m := _PYTEST_SUMMARY.match(line):
            self.node_ids[m.group(1).rpartition("::")[2]] = m.group(1)
            self.failures.setdefault(m.group(1), [])
        elif m := _PYTEST_HEADER.match(line):
            self.current = m.group(1)
            self.failures.setdefault(self.current, [])
        elif m := _VITEST_RESULT.match(line):
            self.named_passes = True
            test = _VITEST_DURATION.sub("", m.group(2))
            if m.group(1) == "✓":
                self.passed.add(test)
            else:
                self.failures.setdefault(test, [])
        elif m := _VITEST_FAIL.match(line):
            self.current = _VITEST_DURATION.sub("", m.group(1).split(" [ ")[0])
            self.failures.setdefault(self.current, [])
        else:
            return False
        return True

    def _frame(self, line: str) -> None:
        assert self.current is not None
        if m := _PYTEST_FRAME.match(line):
            self.failures[self.current].append((m.group(1), int(m.group(2))))
        elif m := _VITEST_FRAME.search(line):
            path = m.group(1)
            if path.startswith("/tmp/qa_"):
                path = path.split("/", 3)[3]
            elif self.root:
                path = f"{self.root}/{path}"
            if "node_modules/" not in path:
                self.failures[self.current].append((path, int(m.group(2))))

    def result(self, text: str) -> dict:
        # pytest names a block by its short name and the summary by node id: one test, one key.
        for short, node in self.node_ids.items():
            if short in self.failures and short != node:
                self.failures[node] = self.failures.pop(short) + self.failures.get(node, [])
        return {
            "failures": {t: list(dict.fromkeys(f)) for t, f in self.failures.items()},
            "passed": self.passed if self.named_passes else None,
            "executed": bool(self.failures) or bool(_TESTS_RAN.search(text)),
        }


def parse_test_report(text: str) -> dict:
    """``{"failures": {test: [(file, line), ...]}, "passed": set | None, "executed": bool}``
    from a qa ``test_report.md``. ``passed`` is None where the runner does not name passing
    tests (pytest -q prints a dot), which is what a regression reading has to know."""
    parser = _ReportParser()
    for line in text.splitlines():
        parser.feed(line.rstrip())
    return parser.result(text)


def edited_ranges(before: str | None, after: str) -> list[tuple[int, int]]:
    """The 1-based, inclusive line ranges of ``after`` that differ from ``before``; the whole
    file when there was no ``before``. A pure deletion marks the line it closed up on."""
    lines = after.splitlines()
    if before is None:
        return [(1, max(1, len(lines)))]
    ranges = []
    matcher = difflib.SequenceMatcher(a=before.splitlines(), b=lines, autojunk=False)
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            ranges.append((j1 + 1, max(j1 + 1, j2)))
    return ranges


def _vault_versions(cfg: SetConfig, cycle_id: str, impl_run: str) -> list[dict]:
    """Every stored artifact of the run as ``{filename, task_id, created_at, text}``, oldest
    first. Text is read lazily by callers through ``_vault_text``."""
    out = []
    for art in artifact_dirs(cfg, cycle_id, impl_run):
        m = _metadata(art)
        if not m or not m.get("filename"):
            continue
        out.append(
            {
                "filename": str(m["filename"]),
                "task_id": str((m.get("metadata") or {}).get("task_id") or ""),
                "created_at": str(m.get("created_at") or ""),
                "vault_uri": m.get("vault_uri"),
            }
        )
    return sorted(out, key=lambda v: v["created_at"])


def _vault_text(version: Mapping[str, Any]) -> str | None:
    try:
        return (main_checkout() / str(version["vault_uri"])).read_text()
    except (OSError, KeyError, TypeError):
        return None


def _latest_before(versions: Sequence[dict], filename: str, moment: str) -> dict | None:
    earlier = [v for v in versions if v["filename"] == filename and v["created_at"] < moment]
    return earlier[-1] if earlier else None


def _existed_before(test: str, before: dict, versions: Sequence[dict], moment: str) -> bool | None:
    """Whether a test failing after the patch existed, passing, before it. vitest names its
    passes; pytest prints a dot, so a pytest test existed if its ``def`` is in the file's
    pre-repair version. None when neither can say."""
    if before["passed"] is not None:
        return test in before["passed"]
    path, sep, name = test.partition("::")
    if not sep:
        return None
    prior = _latest_before(versions, path, moment)
    text = _vault_text(prior) if prior else None
    if text is None:
        return None
    return (
        re.search(rf"^\s*(?:async\s+)?def {re.escape(name.split('[')[0])}\(", text, re.M)
        is not None
    )


#: Where a retest failure's frames lie against the repair's edit, most specific first.
#: ``in_edited_file`` is a frame in a file the repair edited but outside the lines it changed:
#: Next.js roll 2's dev repair edited three lines of a route and the retest failed a few lines
#: below, on a name the edit had removed.
RETEST_LOCI = ("in_edited_region", "in_edited_file", "outside_edited_files", "no_repo_frame")


def _failure_locus(frames: Sequence[tuple[str, int]], edited: Mapping[str, Any]) -> str:
    if any(any(lo <= n <= hi for lo, hi in edited.get(f, [])) for f, n in frames):
        return "in_edited_region"
    if any(f in edited for f, _ in frames):
        return "in_edited_file"
    return "outside_edited_files" if frames else "no_repo_frame"


def retest_readout(cfg: SetConfig, cycle_id: str, impl_run: str) -> list[dict]:
    """Per patch retest of the run: which tests failed after the patch, whether each failing
    test's frame lies inside the region the repair edited, and whether a test that passed
    before the patch fails after it (1.8.2 plan §3.2 item 1).

    Everything is read from the vault. A round's repair and retest share the round index in
    their task ids; the "before" report is the last one stored before the repair; the edited
    region is the diff of each repaired file against its last stored version.
    """
    versions = _vault_versions(cfg, cycle_id, impl_run)
    # #1697: keyed by the round's identity, not its index alone. A refunded round and the round
    # that re-takes it share an index; keyed by index their repairs merged, and the earlier
    # (refunded) repair's time chose the "before" report.
    rounds: dict[tuple[int, int | None], dict] = {}
    for v in versions:
        if (m := _RETEST_TASK.match(v["task_id"])) and v["filename"] == "test_report.md":
            rounds.setdefault(_round_key(m), {})["retest"] = v
        elif m := _REPAIR_TASK.match(v["task_id"]):
            rounds.setdefault(_round_key(m), {}).setdefault("repair", []).append(v)
    out = []
    for (index, seq), parts in sorted(rounds.items(), key=lambda kv: (kv[0][0], kv[0][1] or -1)):
        retest, repair = parts.get("retest"), parts.get("repair") or []
        if retest is None or not repair:
            continue
        moment = min(v["created_at"] for v in repair)
        prior_report = _latest_before(versions, "test_report.md", moment)
        after = parse_test_report(_vault_text(retest) or "")
        before = parse_test_report(_vault_text(prior_report) or "") if prior_report else None
        edited = {}
        for v in repair:
            if v["filename"].endswith((".md", ".json")):
                continue
            prior = _latest_before(versions, v["filename"], moment)
            text = _vault_text(v)
            if text is not None:
                edited[v["filename"]] = edited_ranges(_vault_text(prior) if prior else None, text)
        failures = [
            {
                "test": test,
                "where": _failure_locus(frames, edited),
                "frames": [f"{f}:{n}" for f, n in frames][:4],
            }
            for test, frames in after["failures"].items()
        ]
        regressions = None
        if before is not None and before["executed"]:
            regressions = [
                f["test"]
                for f in failures
                if f["test"] not in before["failures"]
                and _existed_before(f["test"], before, versions, moment)
            ]
        out.append(
            {
                "round": index,
                "seq": seq,
                "repair": sorted({_REPAIR_TASK.sub("", v["task_id"]) for v in repair}),
                "edited": {f: [list(r) for r in ranges] for f, ranges in edited.items()},
                "retest_executed": after["executed"],
                "failures": failures,
                "before_failures": len(before["failures"]) if before else None,
                "before_executed": bool(before and before["executed"]),
                "regressions": regressions,
            }
        )
    return out


def split_repeated_rounds(
    rounds: list[dict], repeated_ids: Sequence[str]
) -> tuple[list[dict], list[dict]]:
    """Retest rounds whose index a repeated dispatch shares are set aside, never joined
    (#1697): the readout keys a round by its index, so two repairs at one index would merge
    their edits and keep one retest, and the locus it reports would be of neither."""
    repeated = repeated_round_indices(repeated_ids)
    joinable = [r for r in rounds if r["round"] not in repeated]
    unjoinable = [
        {
            "round": r["round"],
            "ids": sorted(i for i in repeated_ids if r["round"] in repeated_round_indices([i])),
            "reason": "round index repeated (#1697)",
        }
        for r in rounds
        if r["round"] in repeated
    ]
    return joinable, unjoinable


def retest_texture(rounds: list[dict]) -> dict:
    """The three readouts over every retested round, and the rounds themselves. Outside the
    edited region is a ``{locus: count}`` map: a failure in the edited file but below the
    edit and one in a file the repair never touched are different findings (#1276)."""
    failures = [f for r in rounds for f in r["failures"]]
    return {
        "retest_rounds": rounds,
        "retest_failures_in_edited_region": sum(f["where"] == "in_edited_region" for f in failures),
        "retest_failures_outside": _count_by(
            f["where"] for f in failures if f["where"] != "in_edited_region"
        ),
        "retest_regressions": sum(len(r["regressions"] or []) for r in rounds),
    }


def _restated_retest_conditions(out: Mapping[str, Any]) -> dict[str, bool | None]:
    rounds = evidence_at(out, "loop_texture.retest_rounds")
    if rounds is None:
        return {"no_patch_retest_stored": None, "no_pre_patch_run_executed": None}
    stored = rounds.value_or([]) or []
    unjoinable = evidence_at(out, "loop_texture.unjoinable_retest_rounds")
    # A record from before #1697's readout carries no such list: not derivable.
    set_aside = None if unjoinable is None else bool(unjoinable.value_or([]))
    return {
        "no_patch_retest_stored": not stored and not set_aside,
        "no_pre_patch_run_executed": not any(r.get("before_executed") for r in stored),
        "retest_round_index_repeated": set_aside,
        "every_retest_round_repeated": None if set_aside is None else set_aside and not stored,
    }


def fill_merge_evidence(cfg: SetConfig, cycle_id: str, impl_run: str) -> list[dict]:
    """Every qa task's stored ``fill_merge_evidence.json`` (#999) — the fill-merge
    dispositions, counts, assertion strength and additive-containment findings, read from
    the tree and never from a log. Each entry names the task the artifact came from."""
    out: list[dict] = []
    for art in artifact_dirs(cfg, cycle_id, impl_run):
        m = _metadata(art)
        if not m or m.get("filename") != "fill_merge_evidence.json":
            continue
        try:
            payload = json.loads((main_checkout() / m["vault_uri"]).read_text())
        except (OSError, KeyError, ValueError):
            continue
        fill = payload.get("fill_merge") or {}
        out.append(
            {
                "task_id": (m.get("metadata") or {}).get("task_id"),
                "counts": fill.get("counts"),
                "assertion_strength": fill.get("assertion_strength"),
                "additive_containment": fill.get("additive_containment", []),
                "self_eval_fills": len(payload.get("self_eval_fills") or []),
            }
        )
    return out


def uncollected_suites(cfg: SetConfig, cycle_id: str, impl_run: str) -> list[dict] | None:
    """The suites each stored ``test_report.md`` names as never collected (#1540), or ``None``
    when the run stored no report — an unasked question, not an empty answer.

    A suite the runner does not collect fails nothing: 1.7.3's accepted Next.js shakeout
    (``cyc_d988c11c71f5``) stored ``__tests__/runs-ui.test.tsx`` as run-nothing and its record
    read clean, and the shape recurred on 1.8.0 deploy A (#1534). Read from the report, the
    only persisted carrier, with the qa handler's own label. Each entry names the task and
    whether the report was banked with a failed emission (#971), banked with a hand-off to the
    product's runner (#2949), or stored as the task's.
    """
    from squadops.capabilities.handlers.cycle.qa_test import UNCOLLECTED_REPORT_LABEL
    from squadops.cycles.emission_integrity import banked_as

    reports = 0
    out: list[dict] = []
    for art in artifact_dirs(cfg, cycle_id, impl_run):
        m = _metadata(art)
        if not m or m.get("filename") != "test_report.md":
            continue
        try:
            text = (main_checkout() / m["vault_uri"]).read_text()
        except (OSError, KeyError):
            continue
        reports += 1
        _, found, rest = text.partition(UNCOLLECTED_REPORT_LABEL)
        files = re.findall(r"`([^`]+)`", rest.split("\n", 1)[0]) if found else []
        if files:
            meta = m.get("metadata") or {}
            out.append(
                {
                    "task_id": meta.get("task_id"),
                    "banked": str(banked_as(meta.get("emission_status")) or "stored"),
                    "files": files,
                }
            )
    return out if reports else None


def _render_candidate_identities(entries: list[dict]) -> str:
    """``2 accepted, verified = persisted on 2`` — and the tasks where they did not agree."""
    entries = entries or []
    disagree = [str(e.get("task")) for e in entries if not e.get("agree")]
    text = f"{len(entries)} accepted, verified = persisted on {len(entries) - len(disagree)}"
    return text + (f"; MISMATCH on {', '.join(disagree)}" if disagree else "")


def _render_revision_forms(entries: list[dict]) -> str:
    """``development_correction_repair_handler whole_file (app/page.tsx; offered 1; replaced
    100% app/page.tsx)`` per repair — the files re-emitted whole that the repair was offered to
    revise in place are named, and every file's replaced span is read against its size (SIP-0107
    §46o), so a structural rewrite of a whole file does not read like a five-line edit."""
    parts = []
    for e in entries or []:
        if "unparsed" in e:
            parts.append("UNPARSED line")
            continue
        detail = [f"offered {len(e.get('offered') or {})}"]
        if e.get("pass") is not None:
            # A self-evaluation pass's form carries which pass of its task it was.
            detail.insert(0, f"pass {e['pass']}")
        if e.get("modes"):
            detail.insert(0, "/".join(e["modes"]))
        if e.get("whole_file_offered"):
            detail.insert(0, ", ".join(e["whole_file_offered"]))
        if e.get("whole_file_unoffered"):
            # §46p: re-emitted whole without ever being offered the edit form (#1583).
            detail.insert(0, "never offered: " + ", ".join(e["whole_file_unoffered"]))
        if e.get("accepted") is not None:
            detail.append("accepted" if e["accepted"] else f"refused ({e.get('refusals', 0)})")
        if e.get("fragment_anchors"):
            detail.append(f"{e['fragment_anchors']} fragment anchor(s)")
        if e.get("decision_section"):
            # #1661: which Correction Decision section the brief carried (I2, H3).
            detail.append(f"decision section: {e['decision_section']}")
        for path, span in sorted((e.get("replaced") or {}).items()):
            pct = span.get("pct") if isinstance(span, dict) else None
            detail.append(f"replaced {pct if pct is not None else '?'}% {path}")
        parts.append(f"{e.get('handler')} {e.get('form')} ({'; '.join(detail)})")
    return " · ".join(parts)


def _render_uncollected(entries: list[dict]) -> str:
    """``__tests__/runs-ui.test.tsx`` (3 reports: 1 failed, 2 stored) — per file, so a suite
    that ran nothing on every attempt reads differently from one a repair renamed."""
    from squadops.cycles.emission_integrity import EmissionStatus

    kinds = (*(str(status) for status in EmissionStatus), "stored")
    by_file: dict[str, list[str]] = {}
    for entry in entries or []:
        for name in entry.get("files") or []:
            by_file.setdefault(name, []).append(str(entry.get("banked")))
    if not by_file:
        return "0"
    parts = []
    for name, banked in sorted(by_file.items()):
        counts = ", ".join(f"{banked.count(k)} {k}" for k in kinds if k in banked)
        parts.append(f"`{name}` ({len(banked)} report{'s' if len(banked) != 1 else ''}: {counts})")
    return "; ".join(parts)


def _fill_rejections(cfg: SetConfig, cycle_id: str, impl_run: str) -> list[str] | None:
    """The fill layer's rejection lines across the qa-authored scaffold suites, or ``None``
    when no such suite was stored to read — an unasked question, not an empty answer."""
    found = set()
    suites_read = 0
    for art in artifact_dirs(cfg, cycle_id, impl_run):
        m = _metadata(art)
        if not m or not str(m.get("filename", "")).startswith("__tests__/scaffold/"):
            continue
        if (m.get("metadata") or {}).get("role") != "qa":
            continue
        try:
            text = (main_checkout() / m["vault_uri"]).read_text()
        except (OSError, KeyError):
            continue
        suites_read += 1
        found.update(
            line.strip()  # whole, not a window of it (#1330)
            for line in text.splitlines()
            if "fill layer:" in line and "rejected" in line
        )
    return sorted(found) if suites_read else None


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------


#: How each state prints. ``asked_none`` is words, not ``0``, so a zero that was asked and a
#: field that could not be asked never share a glyph with each other or with an observed 0.
_ASKED_NONE_WORD = "none (asked)"
_UNASKABLE_WORD = "UNASKABLE"
_INFERRED_NOTE = " (state inferred: pre-#1445 record)"
_NOT_IN_RECORD = "— (not in record)"


def _show(ev: Evidence | None, fmt: Callable[[Any], str] = str) -> str:
    """One field in one of three visibly different shapes (#1445).

    ``fmt`` renders an OBSERVED value only; it is never handed an absence, so no formatter
    can turn ``unaskable`` into ``0`` or ``—``.
    """
    if ev is None:
        return _NOT_IN_RECORD
    note = "" if ev.declared else _INFERRED_NOTE
    if ev.state == UNASKABLE:
        return f"{_UNASKABLE_WORD} — {ev.reason}"
    if ev.state == ASKED_NONE:
        return _ASKED_NONE_WORD + note
    return fmt(ev.value) + note


def _show_at(rec: Mapping[str, Any], path: str, fmt: Callable[[Any], str] = str) -> str:
    return _show(evidence_at(rec, path), fmt)


def _count(value: Any) -> str:
    return str(len(value)) if isinstance(value, (list, dict)) else str(value)


def _render_by_reason(counts: Mapping[str, int] | None) -> str:
    """``2 missing_tooling, 1 file_not_found`` — never a bare integer (#1276)."""
    if not counts:
        return "0"
    return ", ".join(f"{count} {reason}" for reason, count in counts.items())


def _render_readout(readout: Mapping[str, Mapping[str, int]] | None) -> str:
    """One prediction check's rows: failed by reason, then non-execution by reason."""
    if not readout:
        return "—"
    return " · ".join(
        f"{status} {_render_by_reason(readout.get(status))}" for status in _READOUT_STATUSES
    )


def _render_stale(rows: list[dict]) -> str:
    """L3's own blind spot, named (#1318): a later STORE carrying an earlier EVALUATION.

    ``-`` means every stored evaluation was actually re-run against the tree it judged.
    """
    if not rows:
        return "-"
    return " · ".join(
        f"`{r['artifact']}` x{r['stored_versions']} @ ws `{r['workspace_revision_id']}` "
        f"carrying {', '.join(r['failed_rows_carried']) or 'no failed rows'}"
        for r in rows
    )


def _render_deploy(cfg: SetConfig, rec: dict) -> list[str]:
    """The deploy as OBSERVED at launch, kept apart from the config's typed pin (#1296).

    `frozen_deploy_commit` is a string an operator writes into the set config, and nothing
    can check it: the commit an image was built from is not recoverable from the image
    (`SOURCE_HASH` is a build arg for cache-busting, not an ENV or LABEL). The image ids
    and the loaded-module checks below ARE observed, and they are what identifies the
    deploy — so they belong in the record rather than only in the launch log.
    """
    ident = rec.get("deploy") or {}
    if not ident:
        return []
    # #1445: the probes in the vocabulary — from the record's own field, or derived from the
    # raw identity for a record written before the field existed (the derivation is exact:
    # the identity carries the error string).
    loaded = rec.get("loaded_checks") or loaded_check_evidence(ident)
    images = {k: v for k, v in ident.items() if k != "head" and not k.endswith(":loaded")}
    lines = [
        "## Deploy — observed at launch, not asserted here",
        "",
        f"- driver HEAD `{ident.get('head', '?')}`, checkout "
        + (f"`{rec['launched_from']}`" if rec.get("launched_from") else "not recorded"),
        f"- set config `frozen_deploy_commit`: "
        f"{f'`{cfg.frozen_deploy_commit}`' if cfg.frozen_deploy_commit else '**unset** (typed, not measured)'}",
        "",
        "| service | image id |",
        "|---|---|",
        *(f"| {svc} | `{img}` |" for svc, img in sorted(images.items())),
        "",
    ]
    if loaded:
        lines += [
            "**Loaded, not built** — each is a live call with its paired control; a probe "
            "that could not run is an unasked question, never an answer (#1425):",
            "",
            *(
                f"- `{name}` → {_show(Evidence.read(ev), lambda v: f'`{v}`')}"
                for name, ev in sorted(loaded.items())
            ),
            "",
        ]
    return lines


def _qa_tokens(by_handler: Mapping[str, Mapping[str, Any]]) -> str:
    """The qa handlers' spend, one figure per handler — the record's texture row (#1285)."""
    rows = [
        f"{name}: {row.get('completion_tokens', 0)} / {row.get('reasoning_tokens', 0)}"
        f" ({row.get('emissions', 0)} em)"
        for name, row in sorted(by_handler.items())
        if name.startswith("qa_")
    ]
    return "; ".join(rows) if rows else "—"


def _overruns(value: Mapping[str, Any]) -> str:
    return f"{value.get('overruns')} {value.get('by_service') or ''}".rstrip()


def _fill_strengths(entries: list[dict]) -> str:
    return str([(e.get("task_id"), e.get("assertion_strength")) for e in entries])


def _render_unaskable(rec: Mapping[str, Any]) -> list[str]:
    """Every registered field that was unaskable on this roll, with its reason, and every
    field whose state was inferred off a pre-#1445 value — so the table above is never
    the only place a reader can see what the roll could not ask."""
    unaskable: list[str] = []
    inferred: list[str] = []
    for path in _registered_paths(rec):
        ev = evidence_at(rec, path)
        if ev is None:
            continue
        if ev.state == UNASKABLE:
            unaskable.append(f"- `{path}` — {ev.reason}")
        elif not ev.declared:
            inferred.append(f"`{path}`")
    lines = [f"**Unaskable on this roll ({len(unaskable)})** — not zeros, not absences:", ""]
    lines += unaskable or ["- none: every registered field was asked"]
    if inferred:
        lines += [
            "",
            f"**State inferred, not declared ({len(inferred)})** — read off a pre-#1445 "
            "value; an empty one cannot say whether it was asked: " + ", ".join(inferred),
        ]
    return lines


def _registered_paths(rec: Mapping[str, Any]) -> list[str]:
    """The registry's paths as they occur in this record — the wildcard groups expanded."""
    paths: list[str] = []
    for path in EVIDENCE_FIELDS:
        group, _, leaf = path.rpartition(".")
        if leaf == "*":
            paths += [f"{group}.{name}" for name in sorted(rec.get(group) or {})]
        else:
            paths.append(path)
    return paths


def restate(rec: dict) -> tuple[dict, list[str]]:
    """A stored record's registered fields re-read in the vocabulary (#1445).

    A record written before the vocabulary carries bare values. The conditions that can be
    derived from the record itself are applied — no implementation run, no correction
    round, no emission-shape line, no retry aimed, no fill-merge artifact, the seam filter
    — and the fields those decide are declared. The conditions the record does not carry
    (whether the runtime-api window was empty, whether a qa scaffold suite was stored,
    whether an evaluation artifact existed and which checks it evaluated) are returned by
    name; the fields they govern are left with their state inferred and so marked. A
    record already in the vocabulary passes through unchanged.
    """
    out = json.loads(json.dumps(rec))
    texture = out.get("loop_texture") or {}
    typed = out.get("typed_checks") or {}
    correction = value_at(out, "correction_rounds", 0) or 0
    by_check = value_at(out, "typed_checks.by_check", {}) or {}
    context: dict[str, bool | None] = {
        "no_implementation_run": not out.get("impl_run_id"),
        "runtime_window_empty": None,
        "no_correction_round": not correction_entered(
            [
                str(v)
                for key in ("patch_verifications", "retests", "refunded_rounds")
                for v in (value_at(out, f"loop_texture.{key}", []) or [])
            ],
            correction,
        ),
        "no_emission_shape_lines": (value_at(out, "loop_texture.emissions_logged", 0) or 0) == 0,
        # A record written before the Prefect fallback read docker throughout.
        "agent_lines_from_prefect": (
            ((out.get("loop_texture") or {}).get("log_sources") or {}).get("agents")
            == LOG_SOURCE_PREFECT
        ),
        "process_death_fault_from_prefect": False,
        "no_emission_retry_aimed": not value_at(out, "loop_texture.emission_retries", []),
        # A record written before #1653 counted rounds BY decisions, so its round count is
        # its decision count; a newer one carries the decisions separately.
        "no_correction_decision_stored": (
            value_at(out, "correction_decisions_stored", correction) or 0
        )
        == 0,
        "no_fill_merge_artifact": not value_at(out, "loop_texture.fill_merge_evidence", []),
        "no_test_report_stored": None,
        # A record written before 1.8.2 item 1 has no retest readout: underivable, not "none".
        **_restated_retest_conditions(out),
        "no_qa_scaffold_suite": None,
        "logged_in_the_agent_container": True,
        "no_typed_check_evaluation_stored": None if not by_check else False,
        "filtered_at_typed_check_seam": "required_files" not in by_check,
        **{
            f"check_never_evaluated:{check}": (check not in by_check) if by_check else None
            for check in _PREDICTION_CHECKS.values()
        },
    }
    underivable = sorted(k for k, v in context.items() if v is None)

    def restated(path: str, value: Any) -> Any:
        # A field already declared in the vocabulary is the producer's word: it passes
        # through, never re-derived from a weaker context (the live roll could state
        # `runtime_window_empty`; a stored record cannot).
        if path in _NOT_EVIDENCE or Evidence.read(value).declared:
            return value
        return evidence_for(path, value, context).record()

    for key in ("correction_rounds", "failed_emission_artifacts_banked", "failed_emissions_banked"):
        if key in out:
            out[key] = restated(key, out[key])
    if texture:
        out["loop_texture"] = {k: restated(f"loop_texture.{k}", v) for k, v in texture.items()}
    if typed:
        typed.setdefault("required_files_rows", by_check.get("required_files", {}))
        out["typed_checks"] = {k: restated(f"typed_checks.{k}", v) for k, v in typed.items()}
    if out.get("deploy") and not out.get("loaded_checks"):
        out["loaded_checks"] = loaded_check_evidence(out["deploy"])
    return out, underivable


def cmd_rerender(cfg: SetConfig, record: Path, out: Path) -> int:
    rec, underivable = restate(json.loads(record.read_text()))
    md = render(cfg, f"re-rendered from {record.name} (#1445)", rec)
    if underivable:
        md += (
            "\n## Conditions this stored record cannot state\n\n"
            "The fields these govern are marked *state inferred* above rather than declared:\n\n"
            + "\n".join(f"- `{c}` — {unaskable_reason(c)}" for c in underivable)
            + "\n"
        )
    out.write_text(md)
    print(md)
    return 0


def _pinned_words(rec: dict) -> str:
    """The roll's pinned project instructions (SIP-0110 §A.3.7), as the record's header says them."""
    if "pinned_instructions" not in rec:
        return "not recorded (a record from before SIP-0110 §5t)"
    pinned = rec["pinned_instructions"]
    if pinned is None:
        return "**unknown**: the cycle pinned no snapshot, or its pin could not read the records"
    if not pinned:
        return "none"
    return ", ".join(f"`{i['record_id']}@{i['revision']}`" for i in pinned)


def render(cfg: SetConfig, title: str, rec: dict) -> str:
    audit = rec.get("boot_audit", {})
    functional = rec.get("verdict") == "accepted" and audit.get("passed") is True
    lines = [
        f"# {cfg.name} — {title}",
        "",
        f"**Cycle** `{rec['cycle_id']}` · stack `{rec.get('stack')}` · deploy "
        f"`{cfg.frozen_deploy_commit or rec.get('deploy', {}).get('head') or '?'}` · "
        f"config `{(rec.get('config_hash') or cfg.expected_config_hash_prefix or '?')[:12]}` · "
        f"squad snapshot `{(rec.get('squad_profile_snapshot_ref') or '?')[:12]}`",
        "",
        # #80: what the cycle record says created it, observed — beside the typed deploy pin
        # above, so the two can be read against each other.
        f"**Code, from the cycle record** framework "
        f"{_show_at(rec, 'lineage.framework_version', lambda v: f'`{v}`')} · commit "
        f"{_show_at(rec, 'lineage.framework_git_sha', lambda v: f'`{v}`')} · request profile "
        f"{_show_at(rec, 'lineage.request_profile', lambda v: f'`{v}`')}",
        "",
        f"**Project instructions pinned** {_pinned_words(rec)}",
        "",
        "## Headline",
        "",
        *(
            [
                "- **The pinned project-instruction set changed since "
                f"`{rec['instruction_set_change']['previous_record']}`**: a listed input moved "
                "(SIP-0110 §0.12), so this roll's result is not comparable with that one's as is."
            ]
            if rec.get("instruction_set_change")
            else []
        ),
        *(
            [
                "- **Re-bound while it ran**: "
                + ", ".join(
                    f"`{r['record_id']}` revision {r['replaced']} to "
                    + (f"revision {r['replacement']}" if r["replacement"] else "none (withdrawn)")
                    + f" by {r['by']}"
                    for r in rec["rebindings"]
                )
                + ". A re-binding is an intervention, and a counted roll refuses one (SIP-0110 "
                "Appendix A §3.7): this roll is not counted."
            ]
            if rec.get("rebindings")
            else []
        ),
        *(
            [
                "- **The operator took the box while it ran**: "
                + ", ".join(
                    f"lease row {o['seq']} by {o['by']} at {o['at']} for {o['expires_in_s']}s"
                    for o in rec["operator_leases"]
                )
                + ". An operator's lease beside a counted roll is an intervention, recorded under "
                "the pre-registration (SIP-0109 §24dw): this roll is not counted."
            ]
            if rec.get("operator_leases")
            else []
        ),
        *(
            [
                "- **Instructed after admission**: "
                + ", ".join(
                    f"`{i['record_id']}` withdrawn"
                    if i.get("withdrawn")
                    else f"`{i['record_id']}` revision {i['revision']}"
                    for i in rec["instruction_interventions"]
                )
                + ". A task instruction added, revised or withdrawn after a cycle is admitted is an "
                "intervention, and a counted roll refuses one (SIP-0110 Appendix A §3.5): this "
                "roll is not counted."
            ]
            if rec.get("instruction_interventions")
            else []
        ),
        *(
            [
                "- **DIAGNOSTIC — injected fault(s): "
                f"{', '.join(sorted(declared_fault_names(cfg.overrides)))}"
                "**. This cycle carried a deliberate emission defect (#1251): its verdict is "
                "not a verdict about the squad, and it must not be counted.",
                *(
                    f"- seam reached — `{name}`: **{_seam_state(r)}** — "
                    f"{r.get('seam') or 'no readout for this fault'} (#1310)"
                    + _applied_words(r)
                    + (
                        " — **read over unaskable field(s)**: "
                        + "; ".join(f"`{p}` — {why}" for p, why in r["unaskable"].items())
                        if r.get("unaskable")
                        else ""
                    )
                    for name, r in sorted((rec.get("seam_reached") or {}).items())
                ),
                "",
            ]
            if declared_fault_names(cfg.overrides)
            else []
        ),
        f"- verdict: **{rec.get('verdict')}**",
        *(
            [f"- ended with NO implementation run — {rec['ended_without_implementation']}"]
            if rec.get("ended_without_implementation")
            else []
        ),
        f"- boot audit: **{'PASS' if audit.get('passed') else 'FAIL' if audit.get('ran') else 'NOT RUN'}**"
        + (
            f" — {audit.get('detail', '')}" if audit.get("ran") else f" ({audit.get('reason', '')})"
        ),
        f"- functional (verdict AND audit AND zero intervention): **{'yes' if functional else 'no'}**",
        f"- P0 (seeded tree vs manifest): **{_p0_word(rec.get('static_checks', {}).get('p0'))}**",
        f"- wall clock: {rec['wall_clock_seconds'] // 60} min",
        "",
        "## Texture",
        "",
        f"Every registered field reads one of three states (#1445): a value — **observed**; "
        f"`{_ASKED_NONE_WORD}` — asked and absent or zero; `{_UNASKABLE_WORD} — reason` — "
        "the producer could not ask it on this roll. The unaskable fields are listed again "
        "below the table; no line here folds one into a count.",
        "",
        "| field | value |",
        "|---|---|",
        f"| framing runs / re-rolls | {rec['framing_runs']} / {rec['framing_rerolls']} |",
        f"| correction rounds | {_show_at(rec, 'correction_rounds')}{_refunded_suffix(rec)} |",
        f"| failed checks | {', '.join(rec['failed_checks']) or '—'} |",
        f"| criteria verified / total | {rec['criteria_verified']} / {rec['criteria_total']} |",
        "| criteria NOT verified — a row was produced, not credited | "
        f"{', '.join(rec.get('criteria_adverse') or []) or '—'} |",
        "| criteria unevidenced — no row in either direction | "
        f"{', '.join(rec['criteria_unevidenced']) or '—'} |",
        "| failed emission ARTIFACTS banked (#971) | "
        f"{_show_at(rec, 'failed_emission_artifacts_banked')} |",
        "| failed EMISSIONS banked (#1436, from the attempt stamp) | "
        f"{_show_at(rec, 'failed_emissions_banked')} |",
        "| contentless emissions (L1) | "
        f"{_show_at(rec, 'loop_texture.contentless_by_handler', _render_by_reason)}"
        f" of {_show_at(rec, 'loop_texture.emissions_logged')} logged |",
        "| 1.7.4 H1 required files the roll's rows named (#1312) | "
        f"{_show_at(rec, 'loop_texture.required_files_declared', ', '.join)} |",
        "| 1.7.4 H1 required_files rows in the typed-check artifact | "
        f"{_show_at(rec, 'typed_checks.required_files_rows')} |",
        "| 1.7.4 F1 framework rows re-derived on the patched set (#1374) | "
        f"{_show_at(rec, 'loop_texture.framework_rows_rederived')} |",
        "| accepted patches whose verified and persisted identities agree (SIP-0107 §20) | "
        f"{_show_at(rec, 'loop_texture.candidate_identities', _render_candidate_identities)} |",
        "| repair responses by revision form — offered, and taken (SIP-0107 §46a) | "
        f"{_show_at(rec, 'loop_texture.repair_revision_forms', _render_revision_forms)} |",
        "| self-evaluation passes by revision form (SIP-0086 §12a change 3) | "
        f"{_show_at(rec, 'loop_texture.self_eval_revision_forms', _render_revision_forms)} |",
        "| qa re-takes by revision form — N's qa cells (1.8.2 deploy A §3c) | "
        f"{_show_at(rec, 'loop_texture.qa_retake_revision_forms', _render_revision_forms)} |",
        "| 1.7.4 R1 emission retries aimed / with fact / blind (#1372) | "
        f"{_show_at(rec, 'loop_texture.emission_retries', _count)} / "
        f"{_show_at(rec, 'loop_texture.retried_with_fact', _count)} / "
        f"{_show_at(rec, 'loop_texture.retried_blind', _count)} |",
        "| 1.7.4 Prefect loop overruns in the window (#330) | "
        f"{_show_at(rec, 'loop_texture.prefect_loop_overruns', _overruns)} |",
        "| 1.7.4 B1 non-root fixture tables: suites read / mentions (#1087) | "
        f"{_b1_words((rec.get('static_checks') or {}).get('non_root_fixture_tables'))} |",
        "| R1 assertion_kinds_match rows | "
        f"{_show_at(rec, 'typed_checks.assertion_kinds_match_rows', _render_readout)} |",
        f"| R2 qa-owned routed | {_show_at(rec, 'loop_texture.qa_owned_routed', _count)} |",
        "| R3 dom_anchor_queries rows | "
        f"{_show_at(rec, 'typed_checks.dom_anchor_queries_rows', _render_readout)} |",
        "| R4 repair briefs (cases, from, tests_pass rows) / absent-anchor routed | "
        f"{_show_at(rec, 'loop_texture.repair_brief_case_counts')} / "
        f"{_show_at(rec, 'loop_texture.absent_anchor_routed', _count)} |",
        "| R5 additive_containment rows | "
        f"{_show_at(rec, 'typed_checks.additive_containment_rows', _render_readout)} |",
        "| R6 undefined_names rows | "
        f"{_show_at(rec, 'typed_checks.undefined_names_rows', _render_readout)} |",
        "| R7 decided by agent / unverifiable by reason | "
        f"{_show_at(rec, 'loop_texture.decided_by_agent')} / "
        f"{_show_at(rec, 'loop_texture.unverifiable_by_reason', _render_by_reason)} |",
        "| non-execution by skip reason (all patch verifications) | "
        f"{_show_at(rec, 'loop_texture.no_execution_by_skip_reason', _render_by_reason)} |",
        "| ...of which on a verification that PASSED | "
        f"{_show_at(rec, 'loop_texture.no_execution_on_passed_verifications', _render_by_reason)} |",
        "| retest failures in the edited region / outside it, by locus / regressions "
        "(1.8.2 item 1) | "
        f"{_show_at(rec, 'loop_texture.retest_failures_in_edited_region')} / "
        f"{_show_at(rec, 'loop_texture.retest_failures_outside', _render_by_reason)} / "
        f"{_show_at(rec, 'loop_texture.retest_regressions')} |",
        "| repair/retest ids dispatched more than once — their rounds set aside (#1697) | "
        f"{_show_at(rec, 'loop_texture.repeated_round_ids', ', '.join)} |",
        "| tasks failed at the declared per-task wait (1.8.2 item 15) | "
        f"{_show_at(rec, 'loop_texture.task_timeouts', _count)} |",
        "| disputed checks: confirmed / rejected / unruled / naming no failing row, by role "
        "(SIP-0096 §17a) | "
        f"{_show_at(rec, 'loop_texture.contested_rows', _render_contests)} |",
        "| suites the runner never collected, per stored test report (#1540) | "
        f"{_show_at(rec, 'loop_texture.uncollected_suites', _render_uncollected)} |",
        "| fill-merge assertion strength per qa task (#999) | "
        f"{_show_at(rec, 'loop_texture.fill_merge_evidence', _fill_strengths)} |",
        "| fill layer rejections in the stored qa suites | "
        f"{_show_at(rec, 'loop_texture.fill_rejections')} |",
        "| qa emission tokens (completion / reasoning, handlers starting `qa_`) | "
        f"{_show_at(rec, 'loop_texture.emission_tokens_by_handler', _qa_tokens)} |",
        "| L8a extractor strips of `path/` (model emitted under it) / L8b stored under `path/` | "
        f"{_show_at(rec, 'loop_texture.placeholder_strips', _count)} / "
        f"{_show_at(rec, 'loop_texture.stored_under_placeholder')} |",
        f"| checks by environment | {_show_at(rec, 'typed_checks.checks_by_environment')} |",
        "| container_packaging rows (reporting-only) | "
        f"{_show_at(rec, 'typed_checks.container_packaging_rows', _render_readout)} |",
        "| L3 stale evaluations (re-stored, not re-run) | "
        f"{_show_at(rec, 'typed_checks.stale_evaluations', _render_stale)} |",
        "",
        *_render_unaskable(rec),
        "",
        *_render_deploy(cfg, rec),
        "## Gate decisions (decider recorded verbatim, never inferred)",
        "",
    ]
    lines += [
        f"- `{g['gate']}` → **{g['decision']}** by `{g['decided_by']}`"
        for g in rec["gate_decisions"]
    ]
    lines += [
        "",
        "## Runs",
        "",
        "| # | workload | status | min | failure |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['run_number']} | {r['workload']} | {r['status']} | {r['seconds'] // 60} | {r['failure_reason'] or '—'} |"
        for r in rec["runs"]
    ]
    lines += [
        "",
        "## Scoring — NOT decided here",
        "",
        "Validity (void / reset / counted) is a reading made at the roll boundary.",
        "The driver reports; the pre-registration decides.",
        "",
    ]
    return "\n".join(lines)


def _b1_words(b1: dict | None) -> str:
    if not b1:
        return "—"
    if b1.get("refused"):
        return f"REFUSED — {b1['refused']}"
    mentions = b1.get("mentions") or []
    return f"{b1.get('suites_read', 0)} / {mentions or 'none'}"


def _p0_word(p0: dict | None) -> str:
    if not p0:
        return "not run"
    if p0.get("refused"):
        return f"REFUSED — {p0['refused']}"
    return "held" if p0.get("passed") else "FALSIFIED"


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def identity_mismatch(expected_prefix: str, actual: str) -> bool:
    """True when a pinned identity is set and the roll's value does not carry it."""
    return bool(expected_prefix) and not (actual or "").startswith(expected_prefix)


def _cycle_snapshot(cycle_id: str) -> dict | None:
    """The cycle's stored memory snapshot, or ``None`` when it pinned none."""
    body = psql(
        "select coalesce(snapshot_body::text,'') from memory_snapshots "
        f"where unit_kind='cycle' and unit_id='{cycle_id}';"
    )
    return json.loads(body) if body else None


def pinned_instruction_set(cycle_id: str) -> list[dict] | None:
    """SIP-0110 Appendix A §3.7: the project instructions the cycle's snapshot binds, each by
    its record and revision, sorted. ``None`` when the cycle pinned no snapshot, or its pin could
    not read the project's records: an unknown set, never read as an empty one."""
    snapshot = _cycle_snapshot(cycle_id)
    if snapshot is None:
        return None
    if snapshot.get("instructions_unread"):
        return None
    return sorted(
        (
            {
                "record_id": i["record_id"],
                "revision": i["revision"],
                # T16: a reference bound at admission is part of the set, so two rolls bound to
                # different revisions of it read as changed. Only when one is, so a set from
                # before T16 compares as it was.
                **(
                    {"references": sorted(r["ref"] for r in i["references"] if r.get("digest"))}
                    if any(r.get("digest") for r in i.get("references") or ())
                    else {}
                ),
            }
            for i in snapshot.get("instructions") or ()
        ),
        key=lambda i: (i["record_id"], i["revision"]),
    )


def snapshot_rebindings(cycle_id: str) -> list[dict]:
    """§3.7: each re-binding the cycle's snapshot records while it ran, by record and revisions.
    A re-binding is an intervention, and a counted roll refuses every intervention (§3.5): the API
    can't know a cycle is a counted roll, so the driver records it and the roll isn't counted."""
    snapshot = _cycle_snapshot(cycle_id) or {}
    return [
        {
            "record_id": r["record_id"],
            "replaced": r["replaced"]["revision"],
            "replacement": (r.get("replacement") or {}).get("revision"),
            "by": r["by"],
            "at": r["at"],
        }
        for r in snapshot.get("rebindings") or ()
    ]


def operator_leases(since: str, until: str) -> list[dict]:
    """SIP-0109 §24dw (#2287): each operator lease on the box taken from ``since`` to ``until``,
    the cycle's window. The operator takes the box for its own inference, which a counted roll
    can't have beside it: an acquire while the roll ran is an intervention, recorded, and the roll
    isn't counted (the 2.8 plan: "Taking the lease during the counted run is an intervention,
    recorded under the pre-registration"). A deploy from before migration 2005 has no lease log,
    so no operator could take the box, and nothing is read."""
    if psql("select to_regclass('public.box_lease_log') is not null;") != "t":
        return []
    rows = psql(
        "select seq || '|' || actor || '|' || to_char(committed_at at time zone 'UTC', "
        "'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') || '|' || expires_in_s from box_lease_log "
        "where operation = 'acquire' and outcome = 'applied' "
        f"and committed_at >= '{since}' and committed_at <= '{until}' order by seq;"
    )
    leases = []
    for line in (rows or "").splitlines():
        seq, actor, at, expires_in_s = line.split("|")
        leases.append({"seq": int(seq), "by": actor, "at": at, "expires_in_s": int(expires_in_s)})
    return leases


def instruction_interventions(cycle_id: str) -> list[dict]:
    """§3.5, §3.8: each task instruction revision written for the cycle after its admission, by
    record and revision, and each of its task instructions withdrawn. One given in the cycle's
    create request is an admitted input; any later revision or withdrawal is an intervention, and a
    counted roll refuses every intervention, so the roll isn't counted."""
    target = f"r.document->'target'->>'cycle_id' = '{cycle_id}'"
    revised = psql(
        "select r.record_id || '@' || r.number from memory_record_revisions r "
        "join memory_records m on m.record_id = r.record_id "
        f"where m.scope = 'task' and {target} "
        "and r.document->'source'->>'kind' not in ('cycle_request', 'gate_decision') "
        "order by r.record_id, r.number;"
    )
    withdrawn = psql(
        "select distinct c.record_id from memory_record_status_changes c "
        "join memory_records m on m.record_id = c.record_id "
        "where m.scope = 'task' and c.status = 'withdrawn' and exists (select 1 from "
        f"memory_record_revisions r where r.record_id = c.record_id and {target}) "
        "order by c.record_id;"
    )
    return [
        {"record_id": ref.rsplit("@", 1)[0], "revision": int(ref.rsplit("@", 1)[1])}
        for ref in (revised or "").split()
    ] + [{"record_id": rid, "withdrawn": True} for rid in (withdrawn or "").split()]


def instruction_set_change(cfg: SetConfig, pinned: list[dict] | None) -> dict | None:
    """§3.7: a counted roll whose pinned instruction set differs from the set's previous counted
    roll's has changed a listed input (SIP-0110 §0.12), so it is flagged and the yardstick never
    moves unannounced. The previous roll is the latest ``roll-*`` record that read its set and
    wasn't re-bound: a re-bound roll isn't counted, and its set is the one it ended on, so taking
    it as the baseline would carry the re-binding into the yardstick unannounced (§5v). ``None``
    when this one agrees with it, or no counted roll came before."""
    earlier = []
    for path in cfg.records_path.glob("roll-*.json"):
        try:
            rec = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if "pinned_instructions" in rec and not rec.get("rebindings"):
            earlier.append(
                (str(rec.get("launched_at") or ""), path.name, rec["pinned_instructions"])
            )
    if not earlier:
        return None
    _, name, previous = max(earlier)
    if previous == pinned:
        return None
    return {"previous_record": name, "previous": previous, "now": pinned}


def _write_record(cfg: SetConfig, stem: str, rec: dict, md: str) -> None:
    cfg.records_path.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (cfg.records_path / f"{stem}-{stamp}.json").write_text(json.dumps(rec, indent=2))
    (cfg.records_path / f"{stem}-{stamp}.md").write_text(md)


def _record_interventions(rec: dict, cyc: str, launched_at: str) -> None:
    """What was done to the cycle, or beside it, while it ran: each one an intervention, so the
    roll is not counted. Recorded on ``rec`` and logged."""
    interventions = instruction_interventions(cyc)
    if interventions:
        rec["instruction_interventions"] = interventions
        log(
            f"!! the cycle was given {len(interventions)} task instruction revision(s) after its "
            "admission: an intervention, so the roll is not counted (SIP-0110 Appendix A §3.5)"
        )
    leases = operator_leases(launched_at, log_since(datetime.now(UTC)))
    if leases:
        rec["operator_leases"] = leases
        log(
            f"!! the operator took the box while the cycle ran ({len(leases)}): an intervention, "
            "so the roll is not counted (SIP-0109 §24dw)"
        )
    rebindings = snapshot_rebindings(cyc)
    if rebindings:
        rec["rebindings"] = rebindings
        log(
            f"!! the cycle was re-bound while it ran ({len(rebindings)}): an intervention, so the "
            "roll is not counted (SIP-0110 Appendix A §3.7)"
        )


def _run_cycle(
    cfg: SetConfig,
    stack: str,
    notes: str,
    *,
    title: str,
    stem: str,
    assert_hash: bool,
    identity: Mapping[str, str],
    on_poll: Callable[[str], None] | None = None,
) -> int:
    launched_at = log_since(datetime.now(UTC))
    cyc, run, chash = launch(cfg, notes)
    log(f"{title} launched: {cyc} / {run} config-hash {chash[:12]} stack {stack}")
    if cfg.expected_config_hash_prefix and not chash.startswith(cfg.expected_config_hash_prefix):
        log(f"!! config hash {chash[:12]} != the set's {cfg.expected_config_hash_prefix}")
        if assert_hash:
            log("   the roll is NOT comparable; recording and stopping")
            return 3
    ended_early = drive(cfg, cyc, on_poll)
    rec = collect(cfg, cyc)
    # #1296: the identity this cycle was actually launched against, in the record rather
    # than only in the log. `render`'s fallback to it has been dead since the field was
    # written, because nothing ever put a `deploy` key here — so a shakeout, the one cycle
    # whose deploy is by definition unpinned, printed `deploy ?`.
    rec["deploy"] = dict(identity)
    # The checkout the driver ran from (its code and HEAD); the record itself is always under
    # the main checkout, so without this a worktree launch is indistinguishable (item 8).
    rec["launched_from"] = str(REPO)
    rec["ended_without_implementation"] = ended_early
    rec["stack"] = stack
    rec["config_hash"] = chash
    rec["launched_at"] = launched_at
    # SIP-0110 Appendix A §3.7: the project instructions the roll pinned, and, for a counted
    # roll, a set that moved since the previous one's.
    rec["pinned_instructions"] = pinned_instruction_set(cyc)
    if stem.startswith("roll-"):
        change = instruction_set_change(cfg, rec["pinned_instructions"])
        if change is not None:
            log(
                f"!! the pinned project-instruction set changed since {change['previous_record']}: "
                "a listed input moved (SIP-0110 §0.12)"
            )
            rec["instruction_set_change"] = change
    _record_interventions(rec, cyc, launched_at)
    if identity_mismatch(cfg.expected_squad_snapshot_prefix, rec["squad_profile_snapshot_ref"]):
        log(
            f"!! squad-profile snapshot {rec['squad_profile_snapshot_ref'][:16]} != the set's "
            f"{cfg.expected_squad_snapshot_prefix} — a different squad configuration"
        )
        if assert_hash:
            log("   the roll is NOT comparable; recording and stopping")
            _write_record(cfg, stem, rec, render(cfg, title, rec))
            return 3
    framing = completed_framing_run(cyc)
    rec["static_checks"] = static_checks(cfg, stack, cyc, rec["impl_run_id"], framing)
    rec["ledger_checks"] = ledger_checks(rec)
    rec["loop_texture"] = loop_texture(
        cfg,
        cyc,
        rec["impl_run_id"],
        launched_at,
        until=cycle_log_until(cyc),
        correction_rounds=value_at(rec, "correction_rounds", 0),
        correction_decisions=value_at(rec, "correction_decisions_stored", 0),
    )
    # #1445: always produced — without an implementation run every field is unaskable,
    # which is a different record from `{}`.
    rec["typed_checks"] = typed_checks_by_check(cfg, cyc, rec["impl_run_id"])
    rec["loaded_checks"] = loaded_check_evidence(identity)
    # #1310: a diagnostic is read by the seam it reached, not by whether its fault fired.
    faults = declared_fault_names(cfg.overrides)
    rec["seam_reached"] = seam_readouts(faults, rec) if faults else {}
    rec["boot_audit"] = (
        boot_audit(cfg, cyc, rec["impl_run_id"])
        if rec["impl_run_id"]
        else {"ran": False, "reason": "no implementation run"}
    )
    # SIP-0108 §4.4/§10i on the record: which arm produced this roll, and the substrate it
    # was admitted under. A reviewer reconstructs why a pair was comparable from the record,
    # never from a value that existed only while the driver ran.
    rec["arm"] = cfg.arm
    rec["arm_substrate"] = arm_substrate(cfg) if cfg.arm else {}
    # §10i item 6, over the COMPLETED run: a framing document, a failure analysis or a
    # correction decision means the solo arm did not run without them, whatever its profile
    # declared. A contaminated roll is named in the record and excluded, not quietly counted.
    rec["solo_absences"] = (
        solo_absence_problems(cfg, cyc, rec["impl_run_id"])
        if cfg.arm == SOLO_ARM and rec["impl_run_id"]
        else []
    )
    if rec["solo_absences"]:
        for problem in rec["solo_absences"]:
            log(f"!! {problem}")
        log("   the roll did not run the solo arm; recording and excluding it")
        rec["excluded_from_comparison"] = True
    md = render(cfg, title, rec)
    _write_record(cfg, stem, rec, md)
    print()
    print(md)
    print("STATIC CHECKS:", json.dumps(rec["static_checks"], indent=2))
    print("LEDGER CHECKS:", json.dumps(rec["ledger_checks"], indent=2))
    print("LOOP TEXTURE:", json.dumps(rec["loop_texture"], indent=2))
    p0 = rec["static_checks"].get("p0") or {}
    if p0.get("refused"):
        return 4
    # A red framing is a recorded outcome, not a silent zero: a chained set or a watcher
    # reading only the exit code would otherwise treat "never built anything" as a pass.
    return 5 if ended_early else 0


def cmd_preflight(cfg: SetConfig, counting: bool, identity: dict[str, str]) -> int:
    problems = preflight(cfg, counting=counting, identity=identity)
    if problems:
        print("PREFLIGHT FAILED — nothing launched:")
        for p in problems:
            print(f"  ✗ {p}")
        return 2
    log("preflight clean")
    return 0


def cmd_shakeout(cfg: SetConfig, dry_run: bool) -> int:
    # The identity is taken BEFORE preflight and handed to it: preflight judges the very
    # readout that lands in the record, rather than a second one taken moments later.
    ident = deploy_identity(cfg)
    rc = cmd_preflight(cfg, counting=False, identity=ident)
    if rc:
        return rc
    stack = stack_for(cfg)
    log(f"stack {stack}; deploy identity: {json.dumps(ident)}")
    if dry_run:
        return 0
    cfg.records_path.mkdir(parents=True, exist_ok=True)
    (cfg.records_path / "shakeout-deploy.json").write_text(json.dumps(ident, indent=2))
    return _run_cycle(
        cfg,
        stack,
        cfg.shakeout_notes,
        title="shakeout (non-counting)",
        stem="shakeout",
        assert_hash=False,
        identity=ident,
    )


def cmd_roll(cfg: SetConfig, roll: int, dry_run: bool) -> int:
    ident = deploy_identity(cfg)
    rc = cmd_preflight(cfg, counting=True, identity=ident)
    if rc:
        return rc
    stack = stack_for(cfg)
    # #1296: observed for a counted roll too, not only a shakeout. The image-id pin above
    # already refuses a changed deploy; this puts the identity that passed that check —
    # and the loaded-module checks — into the roll's own record, so "loaded, not built" is
    # re-verified per roll instead of once per shakeout and inherited by assertion.
    log(f"stack {stack}; deploy identity: {json.dumps(ident)}")
    if dry_run:
        return 0
    cfg.records_path.mkdir(parents=True, exist_ok=True)
    if not cfg.head_pin.exists():
        cfg.head_pin.write_text(sh(f"git -C {REPO} rev-parse --short HEAD"))
    notes = render_launch_notes(cfg.launch_notes, roll, cfg.n_rolls)
    return _run_cycle(
        cfg,
        stack,
        notes,
        title=f"roll {roll} of {cfg.n_rolls}",
        stem=f"roll-{roll:02d}",
        assert_hash=True,
        identity=ident,
    )


# ---------------------------------------------------------------------------
# The comparison window — pairs, executed as they are analysed (SIP-0108 §4.4, plan §4.3)
# ---------------------------------------------------------------------------

#: The squad arm's name, the counterpart of ``SOLO_ARM``. One constant each, so a set config
#: and the pairing cannot disagree about which arm is which.
SQUAD_ARM = "squad"

#: The window's running state, written after every roll so a window that spans a day can be
#: resumed from the last completed roll rather than re-run from pair 1.
WINDOW_STATE = "window-state.json"

#: Why a roll VOIDS its pair, by the runner's exit code — plan §4.3: "a pair is void only for
#: pre-run identity or infrastructure invalidity named by the rule, never for outcome."
#: Exit 0 (a verdict) and 5 (a red framing) are outcomes and never void: a roll that never
#: built anything is a roll that is not accepted-functional, which is what the predicate reads.
VOID_BY_EXIT: dict[int, str] = {
    2: "preflight refused the launch — pre-run identity or infrastructure",
    3: "the roll's config hash or squad snapshot did not match the arm's pins",
    4: "P0 refused — the seeded tree did not match the manifest (infrastructure)",
}


def pair_order(k: int) -> tuple[str, str]:
    """Pair *k*'s execution order, pre-registered and alternating (plan §4.3).

    Odd pairs run Squad then Solo, even pairs Solo then Squad — never six of one arm and then
    six of the other. Pairs are matched trials; alternating removes the temporal confounds a
    serial order carries (model and cache warming, host thermal state, accumulated state).
    """
    return (SQUAD_ARM, SOLO_ARM) if k % 2 == 1 else (SOLO_ARM, SQUAD_ARM)


def roll_functional(rec: Mapping[str, Any]) -> bool:
    """The predicate's unit: accepted AND the boot audit passed — the same reading ``render``
    prints as ``functional``, so the window and the roll record cannot disagree."""
    audit = rec.get("boot_audit") or {}
    return rec.get("verdict") == "accepted" and audit.get("passed") is True


def pair_outcome(squad_functional: bool, solo_functional: bool) -> str:
    """Per pair, binary on accepted-functional (plan §4.3, §8 decision 7).

    A Squad win when Squad is accepted-functional and Solo is not; a Solo win when Solo is and
    Squad is not; otherwise a tie — both functional and neither functional are both ties. The
    verification-quality proxy and efficiency are reported beside this and never break it.
    """
    if squad_functional and not solo_functional:
        return SQUAD_ARM
    if solo_functional and not squad_functional:
        return SOLO_ARM
    return "tie"


def emission_tokens_total(rec: Mapping[str, Any]) -> int | None:
    """Completion tokens summed over every handler, or ``None`` when the record could not ask
    (an arm that never reached implementation). Efficiency is reported per pair, never a
    tie-breaker (plan §4.3)."""
    field = (rec.get("loop_texture") or {}).get("emission_tokens_by_handler") or {}
    if field.get("state") != "observed":
        return None
    total = 0
    for entry in (field.get("value") or {}).values():
        if isinstance(entry, Mapping):
            try:
                total += int(entry.get("completion_tokens") or 0)
            except (TypeError, ValueError):
                continue
    return total


def window_tally(pairs: Sequence[Mapping[str, Any]], required: int, max_attempts: int) -> dict:
    """The window's reading over its attempted pairs, in the words the plan fixes.

    Always renders Squad wins / Solo wins / ties over the VALID pairs; the directional
    criterion is at least four wins of six valid for either arm, read as ``squad``, ``solo``
    or ``neither``. A window with fewer valid pairs than required after the attempt budget is
    ``complete: False`` and says so — the criterion is then not read at all rather than read
    over a short count.
    """
    # A pair is valid only once BOTH rolls landed and neither voided; a pair whose mate is
    # still owed (a window resumed mid-pair) is neither valid nor void yet.
    valid = [p for p in pairs if not p.get("void") and p.get("outcome") is not None]
    wins = {SQUAD_ARM: 0, SOLO_ARM: 0, "tie": 0}
    for p in valid:
        wins[p["outcome"]] += 1
    complete = len(valid) >= required
    threshold = (2 * required + 2) // 3  # four of six; scales with the registered count
    if not complete:
        criterion = "not read — the window closed incomplete"
    elif wins[SQUAD_ARM] >= threshold:
        criterion = SQUAD_ARM
    elif wins[SOLO_ARM] >= threshold:
        criterion = SOLO_ARM
    else:
        criterion = "neither"
    return {
        "squad_wins": wins[SQUAD_ARM],
        "solo_wins": wins[SOLO_ARM],
        "ties": wins["tie"],
        "valid_pairs": len(valid),
        "void_pairs": sum(1 for p in pairs if p.get("void")),
        "attempted_pairs": len(pairs),
        "required_pairs": required,
        "max_attempts": max_attempts,
        "threshold": threshold,
        "complete": complete,
        "criterion": criterion,
    }


def _latest_record(cfg: SetConfig, stem: str) -> dict | None:
    paths = sorted(cfg.records_path.glob(f"{stem}-*.json"))
    if not paths:
        return None
    return json.loads(paths[-1].read_text())


def _window_roll(cfg: SetConfig, arm: str, k: int, required: int) -> dict:
    """One arm's roll of pair *k*: preflight, launch, and the void reading in one record."""
    ident = deploy_identity(cfg)
    isolation = run_state_isolation_problems(cfg)
    if isolation:
        for problem in isolation:
            log(f"!! {problem}")
        return {"arm": arm, "launched": False, "void": isolation[0]}
    rc = cmd_preflight(cfg, counting=True, identity=ident)
    if rc:
        return {"arm": arm, "launched": False, "void": VOID_BY_EXIT.get(rc, f"preflight exit {rc}")}
    stack = stack_for(cfg)
    log(f"pair {k} {arm} arm — stack {stack}; deploy identity: {json.dumps(ident)}")
    cfg.records_path.mkdir(parents=True, exist_ok=True)
    if not cfg.head_pin.exists():
        cfg.head_pin.write_text(sh(f"git -C {REPO} rev-parse --short HEAD"))
    stem = f"pair-{k:02d}-{arm}"
    rc = _run_cycle(
        cfg,
        stack,
        render_launch_notes(cfg.launch_notes, k, required),
        title=f"pair {k} of {required} — {arm} arm",
        stem=stem,
        assert_hash=True,
        identity=ident,
    )
    rec = _latest_record(cfg, stem) or {}
    out = {
        "arm": arm,
        "launched": True,
        "exit": rc,
        "cycle_id": rec.get("cycle_id"),
        "verdict": rec.get("verdict"),
        "functional": roll_functional(rec),
        "wall_clock_seconds": value_at(rec, "wall_clock_seconds", None),
        "completion_tokens": emission_tokens_total(rec),
        "void": None,
    }
    if rc in VOID_BY_EXIT:
        out["void"] = VOID_BY_EXIT[rc]
    elif rec.get("excluded_from_comparison"):
        out["void"] = "§10i: the solo roll stored an artifact the arm is defined by not producing"
    return out


def _window_state_path(squad_cfg: SetConfig) -> Path:
    return squad_cfg.records_path / WINDOW_STATE


def _save_window_state(squad_cfg: SetConfig, state: dict) -> None:
    squad_cfg.records_path.mkdir(parents=True, exist_ok=True)
    _window_state_path(squad_cfg).write_text(json.dumps(state, indent=2))


def render_window(state: dict, tally: dict) -> str:
    lines = [
        f"# {state['name']} — the comparison window",
        "",
        f"Squad arm `{state['squad_set']}` · Solo arm `{state['solo_set']}` · "
        f"{tally['required_pairs']} valid pairs required of at most {tally['max_attempts']} "
        f"attempted · started {state['started_at']}",
        "",
        "## Reading",
        "",
        f"- **Squad wins / Solo wins / ties: {tally['squad_wins']} / {tally['solo_wins']} / "
        f"{tally['ties']}** over {tally['valid_pairs']} valid pair(s) "
        f"({tally['void_pairs']} void of {tally['attempted_pairs']} attempted)",
        f"- directional criterion (at least {tally['threshold']} wins of "
        f"{tally['required_pairs']} valid, either arm): **{tally['criterion']}**",
        f"- window closed **{'complete' if tally['complete'] else 'INCOMPLETE'}**",
        "",
        "The claim is stated as measured — this PRD, this model, this deploy, the squad's "
        "organization against one generalist process — and is not generalized (plan §4.3, "
        "§8 decision 9). Quality is a verification-quality proxy and efficiency is reported "
        "per pair; neither breaks a tie.",
        "",
        "## Pairs",
        "",
        "| pair | order | squad cycle | squad functional | solo cycle | solo functional | "
        "outcome | void | wall clock s (squad / solo) | completion tokens (squad / solo) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for p in state["pairs"]:
        squad = p["rolls"].get(SQUAD_ARM) or {}
        solo = p["rolls"].get(SOLO_ARM) or {}

        def cell(r: Mapping[str, Any], key: str) -> str:
            if not r.get("launched"):
                return "not launched"
            v = r.get(key)
            return "unaskable" if v is None else str(v)

        lines.append(
            f"| {p['k']} | {' → '.join(p['order'])} | `{squad.get('cycle_id') or '—'}` | "
            f"{cell(squad, 'functional')} | `{solo.get('cycle_id') or '—'}` | "
            f"{cell(solo, 'functional')} | {p.get('outcome') or '—'} | {p.get('void') or '—'} | "
            f"{cell(squad, 'wall_clock_seconds')} / {cell(solo, 'wall_clock_seconds')} | "
            f"{cell(squad, 'completion_tokens')} / {cell(solo, 'completion_tokens')} |"
        )
    lines.append("")
    return "\n".join(lines) + "\n"


def window_problems(squad_cfg: SetConfig, solo_cfg: SetConfig) -> list[str]:
    """Why two configs are not a registered pair — read before anything launches.

    The pair is the two configs SUPPLIED: ``compare_with`` must name the counterpart's own
    file (one way or reciprocally), never merely some file that exists — otherwise the
    per-launch gate could compare one arm against a third config while the runner pairs it
    with another. The sample and attempt budget are the configs' registered values, declared
    on both and equal.
    """
    problems: list[str] = []
    if squad_cfg.arm != SQUAD_ARM:
        problems.append(f"{squad_cfg.name}: arm is {squad_cfg.arm!r}, expected {SQUAD_ARM!r}")
    if solo_cfg.arm != SOLO_ARM:
        problems.append(f"{solo_cfg.name}: arm is {solo_cfg.arm!r}, expected {SOLO_ARM!r}")
    names_other = {
        squad_cfg.name: squad_cfg.compare_with == solo_cfg.source,
        solo_cfg.name: solo_cfg.compare_with == squad_cfg.source,
    }
    if not any(names_other.values()):
        problems.append(
            f"neither config names the other in compare_with (squad: {squad_cfg.compare_with!r}, "
            f"solo: {solo_cfg.compare_with!r}; the supplied files are {squad_cfg.source!r} and "
            f"{solo_cfg.source!r}) — a pair the gate never admitted is not a pair"
        )
    for cfg in (squad_cfg, solo_cfg):
        if cfg.compare_with and not names_other[cfg.name]:
            problems.append(
                f"{cfg.name}: compare_with names {cfg.compare_with!r}, not the supplied "
                "counterpart — the gate would compare against a config the runner is not pairing"
            )
        # The per-launch gate reloads a counterpart from SET_CONFIG_DIR by name, so a supplied
        # file that only SHARES that name would be admitted here and substituted there.
        canonical = str((SET_CONFIG_DIR / cfg.source).resolve())
        if cfg.source_path and cfg.source_path != canonical:
            problems.append(
                f"{cfg.name}: supplied from {cfg.source_path}, not the registered set config "
                f"{canonical} — a same-name file elsewhere is not the registered arm"
            )
    pairs, attempts = squad_cfg.window_pairs, squad_cfg.window_max_attempts
    if (pairs, attempts) != (solo_cfg.window_pairs, solo_cfg.window_max_attempts):
        problems.append(
            f"the arms register different windows: squad {pairs}/{attempts}, solo "
            f"{solo_cfg.window_pairs}/{solo_cfg.window_max_attempts} (pairs/max attempts)"
        )
    if pairs < 1 or attempts < pairs:
        problems.append(
            f"window_pairs {pairs} / window_max_attempts {attempts} — both registered on the "
            "configs, at least one pair, the budget at least the sample"
        )
    return problems


def _window_state(
    squad_cfg: SetConfig, solo_cfg: SetConfig, pairs: int, max_attempts: int, resume: bool
) -> dict:
    state_path = _window_state_path(squad_cfg)
    if resume and state_path.exists():
        state = json.loads(state_path.read_text())
        registered = (
            state.get("squad_set"),
            state.get("solo_set"),
            state.get("required_pairs"),
            state.get("max_attempts"),
        )
        supplied = (squad_cfg.name, solo_cfg.name, pairs, max_attempts)
        if registered != supplied:
            raise SystemExit(
                f"resume refused: the recorded window is {registered} and the supplied "
                f"registration is {supplied} — a window's arms, sample and budget do not "
                "change after results exist"
            )
        log(f"resuming the window from {state_path} — {len(state['pairs'])} pair(s) recorded")
        return state
    return {
        "name": f"{squad_cfg.name} vs {solo_cfg.name}",
        "squad_set": squad_cfg.name,
        "solo_set": solo_cfg.name,
        "started_at": log_since(datetime.now(UTC)),
        "required_pairs": pairs,
        "max_attempts": max_attempts,
        "pairs": [],
    }


def _next_pair(state: dict) -> dict:
    """The pair to run next: one whose mate is still owed, else a new sequential pair."""
    pending = [p for p in state["pairs"] if not p.get("void") and p.get("outcome") is None]
    if pending:
        return pending[0]
    k = len(state["pairs"]) + 1
    pair = {"k": k, "order": list(pair_order(k)), "rolls": {}, "outcome": None, "void": None}
    state["pairs"].append(pair)
    return pair


def _run_pair(pair: dict, cfgs: Mapping[str, SetConfig], required: int, save: Callable) -> None:
    """Both rolls of a pair in its registered order; a void on the first stops the mate."""
    for arm in pair["order"]:
        if arm in pair["rolls"]:
            continue
        roll = _window_roll(cfgs[arm], arm, pair["k"], required)
        pair["rolls"][arm] = roll
        if roll.get("void"):
            pair["void"] = f"{arm}: {roll['void']}"
            log(f"!! pair {pair['k']} VOID — {pair['void']}; replaced by the next pair")
            save()
            return
        save()
    pair["outcome"] = pair_outcome(
        bool(pair["rolls"][SQUAD_ARM].get("functional")),
        bool(pair["rolls"][SOLO_ARM].get("functional")),
    )
    save()


def cmd_window(squad_cfg: SetConfig, solo_cfg: SetConfig, *, dry_run: bool, resume: bool) -> int:
    """Run the window as the pairs it is analysed as (plan §4.3, §8 decisions 5–7).

    No arm is observed until the exact registered pair and its frozen parameters have passed
    the comparison gate: ``window_problems`` proves the two configs name each other and
    register the same sample and budget, and ``comparison_problems`` reads both arms from the
    deploy BEFORE pair 1's first roll — not, as a per-launch preflight alone would, when the
    second arm launches with the first already observed. The per-launch preflight stays, to
    catch drift between launches.

    Interleaved and alternating by pair; a void — pre-run identity or infrastructure
    invalidity only, never outcome — removes its pair in full and is replaced by the next
    sequential pair, up to the registered budget; the mate of a roll that voided before launch
    is not launched. The reading is rendered whichever way it goes, and a window with fewer
    valid pairs than required after the budget closes INCOMPLETE and says so.

    Exit 0: closed complete. 6: closed incomplete. 2: the arms are not a registered pair or
    the gate refused them.
    """
    problems = window_problems(squad_cfg, solo_cfg)
    if not problems:
        # The exact two configs supplied, as loaded — never a counterpart re-read by name.
        problems = (
            pair_comparison_problems(solo_cfg, squad_cfg)
            if solo_cfg.compare_with
            else pair_comparison_problems(squad_cfg, solo_cfg)
        )
    if problems:
        for p in problems:
            log(f"!! {p}")
        return 2
    pairs, max_attempts = squad_cfg.window_pairs, squad_cfg.window_max_attempts
    cfgs = {SQUAD_ARM: squad_cfg, SOLO_ARM: solo_cfg}
    if dry_run:
        for arm, cfg in cfgs.items():
            rc = cmd_preflight(cfg, counting=True, identity=deploy_identity(cfg))
            log(f"{arm} arm preflight exit {rc}")
        return 0
    state = _window_state(squad_cfg, solo_cfg, pairs, max_attempts, resume)

    def valid_count() -> int:
        # Landed and not void — a pair whose mate is owed is not valid yet, so a resumed
        # window finishes it instead of reading it as done.
        return sum(1 for p in state["pairs"] if not p.get("void") and p.get("outcome") is not None)

    def owed() -> bool:
        # A pair with one roll landed and its mate not yet run was already attempted; the
        # attempt budget bounds NEW pairs, never the finishing of one in flight.
        return any(not p.get("void") and p.get("outcome") is None for p in state["pairs"])

    while valid_count() < pairs and (owed() or len(state["pairs"]) < max_attempts):
        pair = _next_pair(state)
        _run_pair(pair, cfgs, pairs, lambda: _save_window_state(squad_cfg, state))
        if pair.get("outcome"):
            log(f"pair {pair['k']}: {pair['outcome']} — {valid_count()} valid of {pairs}")

    tally = window_tally(state["pairs"], pairs, max_attempts)
    state["tally"] = tally
    _save_window_state(squad_cfg, state)
    md = render_window(state, tally)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (squad_cfg.records_path / f"window-{stamp}.json").write_text(json.dumps(state, indent=2))
    (squad_cfg.records_path / f"window-{stamp}.md").write_text(md)
    print(md)
    return 0 if tally["complete"] else 6


# ---------------------------------------------------------------------------
# The chain — K cycles back to back, left alone (1.8.2 plan §3.2 item 14)
# ---------------------------------------------------------------------------

CHAIN_STATE = "chain-state.json"
RABBITMQ_CONTAINER = "squadops-rabbitmq"
#: The non-terminal runtime-activity states (``uq_runtime_activities_one_active_per_agent``).
ACTIVE_ACTIVITY_STATES = ("pending", "running", "paused")
#: The producing agent's own line for one model emission (#1276). Agent log lines carry no
#: cycle id, so a ghost is read by time window under run-state isolation, never by id.
GHOST_MARKER = "emission shape:"
#: The runtime API's reply router consumes every ``<agent>_replies`` delivery and drops one
#: nothing awaits (``src/squadops/execution/reply_router.py``); a late reply is this line, by task id.
LATE_REPLY_MARKER = "reply-router: reply for unknown/late task "


def chain_problems(cfg: SetConfig) -> list[str]:
    """Why this set's chain cannot run, read before anything launches."""
    spec = cfg.chain
    if spec is None:
        return [f"{cfg.name}: the set registers no chain"]
    problems: list[str] = []
    if spec.cycles < 1:
        problems.append(f"chain.cycles {spec.cycles}: at least one cycle")
    if spec.quiet_timeout_seconds < 1:
        problems.append(f"chain.quiet_timeout_seconds {spec.quiet_timeout_seconds}: must be set")
    placed = [f.cycle for f in spec.faults]
    for cycle in sorted({c for c in placed if placed.count(c) > 1}):
        problems.append(
            f"chain cycle {cycle} carries {placed.count(cycle)} faults: one per cycle, or no "
            "reading is attributable to either"
        )
    for f in spec.faults:
        problems += _chain_fault_problems(cfg, spec, f)
    return problems


def _chain_fault_problems(cfg: SetConfig, spec: ChainSpec, f: ChainFault) -> list[str]:
    from squadops.capabilities.handlers.fault_injection import FAULTS
    from squadops.tasks.task_types import TaskType

    where = f"chain fault on cycle {f.cycle} ({f.kind})"
    if f.kind not in CHAIN_FAULT_KINDS:
        return [f"{where}: unknown kind; one of {', '.join(CHAIN_FAULT_KINDS)}"]
    problems: list[str] = []
    if not 1 <= f.cycle <= spec.cycles:
        problems.append(f"{where}: the chain runs cycles 1..{spec.cycles}")
    if f.kind in ("cancel", "crash") and f.task_type not in {t.value for t in TaskType}:
        problems.append(
            f"{where}: task_type {f.task_type!r} is not a dispatched task type, so the fault "
            "could never fire"
        )
    if f.kind == "crash" and f.service not in set_agent_services(cfg):
        problems.append(
            f"{where}: service {f.service!r} is not one of this set's agent containers "
            f"{list(set_agent_services(cfg))}"
        )
    if f.kind == "hang" and f.fault not in FAULTS:
        problems.append(f"{where}: fault {f.fault!r} is not in FAULTS")
    if f.kind == "hang" and "fault_injection" in cfg.overrides:
        problems.append(
            f"{where}: the set already declares fault_injection for every cycle, so the hang "
            "would not be this cycle's alone"
        )
    return problems


def active_activities(cycle_id: str | None = None) -> list[tuple[str, str]]:
    """``(agent_id, activity_type)`` of every open runtime activity, optionally one cycle's.
    The runtime API's view: a cancel aborts these rows whether or not the agent stopped."""
    states = ", ".join(f"'{s}'" for s in ACTIVE_ACTIVITY_STATES)
    where = f"state in ({states})" + (f" and cycle_id='{cycle_id}'" if cycle_id else "")
    rows = psql(f"select agent_id||'|'||activity_type from runtime_activities where {where};")
    return [(a, t) for a, _, t in (r.partition("|") for r in rows.splitlines() if r)]


def queue_depths() -> dict[str, tuple[int, int]] | None:
    """``{queue: (ready, unacknowledged)}`` from the broker, or None when it cannot be read.

    The agent side of "quiet": agents ack a delivery after the handler returns (#323), so an
    unacknowledged message on ``<agent>_comms`` is that agent mid-task, and a ready one is a
    dispatched task nobody has taken. A late reply to a cancelled run sits ready on
    ``cycle_results_<run>``, which nothing consumes any more.
    """
    raw = sh(
        f"docker exec {RABBITMQ_CONTAINER} rabbitmqctl list_queues name messages_ready "
        "messages_unacknowledged --formatter json",
        check=False,
    )
    try:
        rows = json.loads(raw)
    except ValueError:
        return None
    return {
        str(r["name"]): (int(r["messages_ready"]), int(r["messages_unacknowledged"])) for r in rows
    }


def quiet_box_problems(cfg: SetConfig) -> list[str]:
    """Why the box is not quiet: more than run state and leases (plan §3.2 item 14)."""
    problems = run_state_isolation_problems(cfg)
    active = active_activities()
    if active:
        problems.append(
            f"{len(active)} open runtime activities: "
            + ", ".join(f"{agent} {kind}" for agent, kind in active)
        )
    depths = queue_depths()
    if depths is None:
        return [*problems, "the broker's queues could not be read, so quiet is not provable"]
    for agent in set_agent_services(cfg):
        queue = f"{agent}_comms"
        if queue not in depths:
            problems.append(f"no queue {queue} on the broker, so {agent}'s state is unasked")
            continue
        ready, unacked = depths[queue]
        if unacked:
            problems.append(f"{agent} is mid-task: {unacked} unacknowledged on {queue}")
        if ready:
            problems.append(f"{ready} task(s) dispatched to {agent} and not yet taken")
    return problems


def wait_for_quiet(cfg: SetConfig, timeout_seconds: int) -> dict:
    """Poll until the box is quiet or the timeout passes; the reading either way."""
    started = time.time()
    while True:
        problems = quiet_box_problems(cfg)
        waited = round(time.time() - started)
        if not problems or waited >= timeout_seconds:
            return {
                "quiet": not problems,
                "waited_seconds": waited,
                "at": log_since(datetime.now(UTC)),
                "problems": problems,
            }
        time.sleep(POLL_S)


def fault_trigger(cfg: SetConfig, fault: ChainFault | None) -> tuple[Callable[[str], None], dict]:
    """The ``drive`` hook that fires a cancel or crash once its task is running, and the
    reading it fills. A hang is already on the cycle's overrides, so its hook does nothing."""
    fired: dict = {"fired_at": None, "detail": ""}

    def on_poll(cycle_id: str) -> None:
        if fault is None or fault.kind not in ("cancel", "crash") or fired["fired_at"]:
            return
        running = [
            agent
            for agent, kind in active_activities(cycle_id)
            if kind == fault.task_type and (fault.kind == "cancel" or agent == fault.service)
        ]
        if not running:
            return
        if fault.kind == "cancel":
            run_id = psql(
                f"select run_id from cycle_runs where cycle_id='{cycle_id}' and "
                "status='running' order by run_number desc limit 1;"
            )
            login()
            sh(f"{SQUADOPS} runs cancel {cfg.project} {cycle_id} {run_id}")
            fired["detail"] = run_id
        else:
            # The process killed with no chance to reply (#1251's shape); the container comes
            # back and the broker redelivers the unacknowledged task.
            sh(f"docker restart -t 0 squadops-{fault.service}")
            fired["detail"] = f"squadops-{fault.service} killed while {running[0]} ran it"
        fired["fired_at"] = log_since(datetime.now(UTC))
        log(f"chain fault fired: {fault.kind} on {cycle_id} — {fired['detail']}")

    return on_poll, fired


def ghost_readings(cfg: SetConfig, run_id: str, since: str, until: str) -> dict:
    """What ran for a cancelled run after its cancel was acknowledged.

    Emissions are read by TIME WINDOW, from the cancel to the quiet box after it: agent log
    lines carry no cycle id, and the chain launches nothing else until the box is quiet, so
    every emission in that window belongs to the cancelled cycle.

    Late replies are read BY ID: the reply router drops a reply nothing awaits and logs its
    task id, which embeds the run's prefix (``task-run_<8 hex>-…``). They used to be read as
    messages left ready on ``cycle_results_<run>``, a queue nothing publishes to since
    SIP-0094 routed replies through ``<agent>_replies``, so the reading was always 0."""
    lines = [
        line
        for line in agent_log_window(since, until, services=set_agent_services(cfg))
        if GHOST_MARKER in line
    ]
    run_tasks = f"{LATE_REPLY_MARKER}task-run_{run_id.removeprefix('run_')[:8]}-"
    late = [line for line in docker_logs(RUNTIME_API_CONTAINER, since, until) if run_tasks in line]
    return {
        "emissions_after_cancel": len(lines),
        "examples": [line[:200] for line in lines[:3]],
        "late_replies": len(late),
        "late_reply_examples": [line[:200] for line in late[:3]],
        "window": [since, until],
        "attribution": (
            "emissions by time window under run-state isolation (agent log lines carry no id); "
            "late replies by the run's task id in the reply router's drop line"
        ),
    }


def cycle_run_states(cycle_id: str) -> list[dict]:
    rows = psql(
        "select run_id||'|'||workload_type||'|'||status||'|'||coalesce(failure_reason,'') "
        f"from cycle_runs where cycle_id='{cycle_id}' order by run_number;"
    )
    keys = ("run_id", "workload_type", "status", "failure_reason")
    return [dict(zip(keys, r.split("|", 3), strict=False)) for r in rows.splitlines() if r]


def _chain_state_path(cfg: SetConfig) -> Path:
    return cfg.records_path / CHAIN_STATE


def _save_chain_state(cfg: SetConfig, state: dict) -> None:
    cfg.records_path.mkdir(parents=True, exist_ok=True)
    _chain_state_path(cfg).write_text(json.dumps(state, indent=2))


def _chain_state(cfg: SetConfig, resume: bool) -> dict:
    spec = cfg.chain
    assert spec is not None
    registered = {
        "cycles": spec.cycles,
        "quiet_timeout_seconds": spec.quiet_timeout_seconds,
        "faults": [dataclasses.asdict(f) for f in spec.faults],
    }
    path = _chain_state_path(cfg)
    if resume and path.exists():
        state = json.loads(path.read_text())
        if state.get("registration") != registered:
            raise SystemExit(
                f"resume refused: the recorded chain is {state.get('registration')} and the set "
                f"registers {registered} — a chain does not change after results exist"
            )
        # A resume is a person acting, and the chain's claim is that none was needed.
        state["resumes"] = state.get("resumes", 0) + 1
        log(f"resuming the chain from {path} — {len(state['cycles'])} cycle(s) recorded")
        return state
    return {
        "name": cfg.name,
        "registration": registered,
        "started_at": log_since(datetime.now(UTC)),
        "gate_policy": f"{cfg.gate_name} approved by the driver with the set's gate_notes",
        "resumes": 0,
        "quiet_at_start": None,
        "cycles": [],
        "stopped": None,
    }


def _chain_cycle(cfg: SetConfig, k: int, stack: str) -> dict:
    """Cycle *k*: its fault placed, launched and driven through the ordinary roll path."""
    spec = cfg.chain
    assert spec is not None
    fault = spec.fault_for(k)
    cycle_cfg = (
        dataclasses.replace(cfg, overrides={**cfg.overrides, "fault_injection": fault.fault})
        if fault is not None and fault.kind == "hang"
        else cfg
    )
    ident = deploy_identity(cfg)
    entry: dict = {"k": k, "fault": dataclasses.asdict(fault) if fault else None}
    if cmd_preflight(cycle_cfg, counting=False, identity=ident):
        entry["launched"] = False
        return entry
    on_poll, fired = fault_trigger(cfg, fault)
    # Named apart from the chain's own record (``chain-<stamp>``), as the window's pairs are.
    stem = f"cycle-{k:02d}"
    rc = _run_cycle(
        cycle_cfg,
        stack,
        render_launch_notes(cfg.launch_notes, k, spec.cycles),
        title=f"chain cycle {k} of {spec.cycles}",
        stem=stem,
        assert_hash=False,
        identity=ident,
        on_poll=on_poll,
    )
    rec = _latest_record(cfg, stem) or {}
    cycle_id = rec.get("cycle_id")
    entry.update(
        {
            "launched": True,
            "exit": rc,
            "cycle_id": cycle_id,
            "verdict": rec.get("verdict"),
            "ended_without_implementation": rec.get("ended_without_implementation"),
            "runs": cycle_run_states(cycle_id) if cycle_id else [],
            "assessment": (rec.get("cycle_assessment") or {}).get("state", "absent"),
            "fault_fired_at": fired["fired_at"],
            "fault_detail": fired["detail"],
        }
    )
    if fault is not None and fault.kind in ("cancel", "crash") and not fired["fired_at"]:
        log(f"!! chain cycle {k}: the {fault.kind} never fired — {fault.task_type} never ran")
    return entry


def render_chain(state: dict) -> str:
    reg = state["registration"]
    lines = [
        f"# {state['name']} — the chain",
        "",
        f"{reg['cycles']} cycles, quiet timeout {reg['quiet_timeout_seconds']} s · "
        f"started {state['started_at']} · resumes {state['resumes']} · "
        f"gates: {state['gate_policy']}",
        "",
    ]
    start = state.get("quiet_at_start") or {}
    lines.append(
        f"- quiet at start: {start.get('quiet')} after {start.get('waited_seconds')} s"
        + (f" — {'; '.join(start['problems'])}" if start.get("problems") else "")
    )
    lines += [
        "",
        "| k | fault | cycle | verdict | runs | fired | ghosts | assessment | quiet after |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in state["cycles"]:
        fault = c.get("fault") or {}
        runs = ", ".join(f"{r['workload_type']} {r['status']}" for r in c.get("runs") or [])
        ghosts = c.get("ghosts")
        ghost_text = (
            f"{ghosts['emissions_after_cancel']} emissions, {ghosts['late_replies']} late replies"
            if ghosts
            else "—"
        )
        after = c.get("quiet_after") or {}
        lines.append(
            f"| {c['k']} | {fault.get('kind', '—')} | `{c.get('cycle_id') or 'not launched'}` "
            f"| {c.get('verdict') or '—'} | {runs or '—'} | {c.get('fault_fired_at') or '—'} "
            f"| {ghost_text} | {c.get('assessment', '—')} "
            f"| {after.get('quiet')} ({after.get('waited_seconds')} s) |"
        )
    if state.get("stopped"):
        lines += ["", f"**Stopped:** {state['stopped']}"]
    return "\n".join(lines) + "\n"


def cmd_chain(cfg: SetConfig, *, dry_run: bool, resume: bool) -> int:
    """Run the set's registered chain: K cycles back to back with no person between them.

    Before each launch the box must be quiet by more than run state and leases: no open runtime
    activity, no dispatched task untaken, and no agent mid-task on its queue. The chain waits
    up to its registered timeout for that and stops rather than launch into a busy box. Each
    cycle runs the ordinary roll path (gates by the set's registered policy, the full record),
    with its registered fault placed. After a cancel, the emissions until the box is quiet
    again are read as ghosts. State is written after every cycle; ``--resume`` continues it
    and is counted, because the chain's claim is that no person was needed.

    Exit 0: every registered cycle ran and the box was quiet before each launch and at the end.
    7: the chain stopped early. 2: the registration is refused.
    """
    problems = chain_problems(cfg)
    if problems:
        for p in problems:
            log(f"!! {p}")
        return 2
    spec = cfg.chain
    assert spec is not None
    if dry_run:
        return cmd_preflight(cfg, counting=False, identity=deploy_identity(cfg))
    stack = stack_for(cfg)
    state = _chain_state(cfg, resume)

    def save() -> None:
        _save_chain_state(cfg, state)

    quiet = wait_for_quiet(cfg, spec.quiet_timeout_seconds)
    state["quiet_at_start"] = quiet
    save()
    for k in range(len(state["cycles"]) + 1, spec.cycles + 1):
        if not quiet["quiet"]:
            state["stopped"] = f"before cycle {k}: the box was not quiet — " + "; ".join(
                quiet["problems"]
            )
            break
        entry = _chain_cycle(cfg, k, stack)
        state["cycles"].append(entry)
        save()
        if not entry["launched"]:
            state["stopped"] = f"cycle {k}: preflight refused the launch"
            break
        quiet = wait_for_quiet(cfg, spec.quiet_timeout_seconds)
        entry["quiet_after"] = quiet
        fault = entry.get("fault") or {}
        if fault.get("kind") == "cancel" and entry.get("fault_fired_at"):
            entry["ghosts"] = ghost_readings(
                cfg, entry["fault_detail"], entry["fault_fired_at"], quiet["at"]
            )
        save()
        log(f"chain cycle {k}: {entry.get('verdict')} — quiet after: {quiet['quiet']}")
    if not state["stopped"] and not quiet["quiet"]:
        state["stopped"] = "after the last cycle: the box was not quiet — " + "; ".join(
            quiet["problems"]
        )
    save()
    md = render_chain(state)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (cfg.records_path / f"chain-{stamp}.json").write_text(json.dumps(state, indent=2))
    (cfg.records_path / f"chain-{stamp}.md").write_text(md)
    print(md)
    return 7 if state["stopped"] else 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("preflight", "shakeout", "roll"):
        p = sub.add_parser(name)
        p.add_argument(
            "--set",
            required=True,
            type=Path,
            help="set-config YAML (the pre-registration §1 as data)",
        )
        if name != "preflight":
            p.add_argument(
                "--dry-run", action="store_true", help="preflight + identity only, launch nothing"
            )
        if name == "roll":
            p.add_argument("--roll", type=int, required=True)
        if name == "preflight":
            p.add_argument(
                "--counting", action="store_true", help="also assert the frozen deploy and HEAD pin"
            )
    sub.add_parser(
        "registry",
        help="print EVIDENCE_FIELDS — every record field and when it is unaskable (#1445)",
    )
    p = sub.add_parser(
        "rerender",
        help="re-render a stored record's JSON through the current driver (#1445)",
    )
    p.add_argument("--set", required=True, type=Path)
    p.add_argument("--record", required=True, type=Path, help="a stored roll-*.json")
    p.add_argument("--out", required=True, type=Path, help="where the markdown goes")
    p = sub.add_parser(
        "window",
        help="run the comparison window as interleaved pairs with the void rule (plan §4.3)",
    )
    p.add_argument("--squad-set", required=True, type=Path, help="the squad arm's set config")
    p.add_argument("--solo-set", required=True, type=Path, help="the solo arm's set config")
    # The sample and the attempt budget are the configs' registered values (window_pairs,
    # window_max_attempts), never flags: nothing about a registered window is an argument.
    p.add_argument("--dry-run", action="store_true", help="both arms' preflight, launch nothing")
    p.add_argument(
        "--resume", action="store_true", help="continue from the window's recorded state"
    )
    p = sub.add_parser(
        "chain",
        help="run the set's registered chain: K cycles back to back, faults placed (item 14)",
    )
    p.add_argument("--set", required=True, type=Path, help="a set config with a chain block")
    # K, the quiet timeout and the faults are the config's registered values, never flags.
    p.add_argument("--dry-run", action="store_true", help="registration + preflight only")
    p.add_argument("--resume", action="store_true", help="continue from the chain's state")
    args = ap.parse_args(argv)
    if args.command == "chain":
        return cmd_chain(load_set_config(args.set), dry_run=args.dry_run, resume=args.resume)
    if args.command == "window":
        return cmd_window(
            load_set_config(args.squad_set),
            load_set_config(args.solo_set),
            dry_run=args.dry_run,
            resume=args.resume,
        )
    if args.command == "registry":
        print(registry_table())
        return 0
    cfg = load_set_config(args.set)
    if args.command == "rerender":
        return cmd_rerender(cfg, args.record, args.out)
    if args.command == "preflight":
        return cmd_preflight(cfg, counting=args.counting, identity=deploy_identity(cfg))
    if args.command == "shakeout":
        return cmd_shakeout(cfg, args.dry_run)
    return cmd_roll(cfg, args.roll, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
