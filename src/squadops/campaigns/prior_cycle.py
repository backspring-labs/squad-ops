"""The prior-cycle brief (#1692; SIP-0109 §10a).

A retry or a repair is launched to recover from a failed cycle of the same increment. Without
this, it starts as blind as the cycle that failed. The brief is that cycle's own record, carried
to the next: derived from its typed assessment only (SIP-0096's integrity rule applied to what the
next cycle reads) — never an LLM's narrative of what went wrong — and rendered through a managed
prompt asset. It is an input to the next cycle's authoring, never to the continuation decision.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from squadops.campaigns.acceptance import Held
from squadops.capabilities.anchored_edits import verbatim_block
from squadops.cycles.cycle_assessment import CycleAssessment, IndicatorState
from squadops.cycles.run_loop_summary import RunLoopSummary
from squadops.cycles.verification_integrity import FailedCheck, RunVerdict
from squadops.remote_execution.models import ReadingSide
from squadops.remote_execution.setup_attribution import setup_failed

_UNASKABLE = "unaskable: "

#: A failure's reason is shown up to this many characters, and says when it was cut: a test
#: runner's output can be the whole log.
REASON_LIMIT = 1500

#: What the next cycle is told, by indicator, in this order.
BRIEF_INDICATORS = (
    "verdict",
    "failed_checks",
    "unverified_by_reason",
    "criteria_coverage",
    "correction_movements",
    "refunded_rounds",
)


#: A run's task id carries its task type after the step index (``task-run_x-m007-qa.test``); a
#: correction task's carries the round index right after the run id (``adapters/cycles/
#: correction_ids.py``: ``repair-run_x-00-s00-qa.test_repair``, older ids without ``-sNN``).
_TASK_TYPE = re.compile(r"^task-run_[0-9a-f]+-m?\d+-(?P<type>.+)$")
_ROUND = re.compile(r"^[a-z]+-run_[0-9a-f]+-(?P<round>\d{2})(?:-s\d{2})?-")


def correction_rounds(summaries: Iterable[RunLoopSummary]) -> list[dict[str, Any]]:
    """The failed cycle's correction chain, round by round (#1692's remainder: "what each round
    tried, and the patches it refused"). From each run's loop summary (SIP-0108 §4.1), never a
    narrative: the task that failed and the checks that failed it; each repair of that round,
    whether it was kept, what it edited and, when refused, why; how the task moved after."""
    rounds: list[dict[str, Any]] = []
    for summary in summaries:
        repairs: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for form in summary.revision_forms or ():
            found = _ROUND.match(str(form.get("task_id") or ""))
            if found is None:
                continue
            repairs[int(found["round"])].append(
                {
                    "task_type": form.get("task_type"),
                    "kept": bool(form.get("accepted")),
                    "edited": list(form.get("edited") or ()) + list(form.get("new_files") or ()),
                    "refused_because": form.get("failure_reason") or None,
                }
            )
        moved = {(m.task_id, m.round_index): m.movement for m in summary.movements}
        for failure in summary.round_failures or ():
            typed = _TASK_TYPE.match(failure.task_id)
            rounds.append(
                {
                    "round": failure.round_index,
                    "task_type": typed["type"] if typed else failure.task_id,
                    "failed_checks": list(failure.failed_checks),
                    "category": failure.category,
                    "repairs": repairs.get(failure.round_index, []),
                    "movement": moved.get((failure.task_id, failure.round_index)),
                }
            )
    return rounds


def prior_cycle_brief(
    assessment: CycleAssessment,
    failures: Iterable[FailedCheck] = (),
    loop_summaries: Iterable[RunLoopSummary] = (),
) -> dict[str, Any]:
    """The failed cycle's brief, as plain data for its successor's launch: each indicator it
    observed; ``unaskable: <reason>`` for one it could not ask, so an absence is never read as
    "nothing failed"; the cause its attribution names; and why each failed check failed, from
    the runs' stored verification summaries (``failed_detail``, #500) — the latest run's reason
    for a check, and only for a check the assessment counts as failed; and the correction chain
    round by round, from the runs' loop summaries (``correction_rounds``)."""
    brief: dict[str, Any] = {"cycle_id": assessment.cycle_id}
    for name in BRIEF_INDICATORS:
        try:
            indicator = assessment.indicator(name)
        except KeyError:
            continue
        if indicator.state is IndicatorState.OBSERVED:
            brief[name] = indicator.value
        elif indicator.state is IndicatorState.ASKED_NONE:
            brief[name] = []  # asked, and there were none: shown as "none", never dropped
        elif indicator.state is IndicatorState.UNASKABLE:
            brief[name] = f"{_UNASKABLE}{indicator.reason}"
    reading = assessment.attribution
    if reading.state is IndicatorState.OBSERVED and reading.attribution is not None:
        brief["primary_cause"] = str(reading.attribution.primary)
    failed = set(brief.get("failed_checks") or ())
    why = {f.check_id: f for f in failures if f.check_id in failed}
    if why:
        brief["why_failed"] = [
            {
                "check_id": f.check_id,
                "reason": _bounded(f.reason),
                "contested": f.contested is not None,
            }
            for f in why.values()
        ]
    summaries = list(loop_summaries)
    rounds = correction_rounds(summaries)
    if rounds:
        brief["correction_rounds"] = rounds
    ended = [s.terminal.termination_reason for s in summaries if s.terminal is not None]
    if any(ended):
        brief["correction_ended"] = next(r for r in reversed(ended) if r)
    # §24dz (SIP-0116 §17o): the stop a ``skill_stopped`` run ended on, read from its terminal
    # decision, never from the failure reason's text. The last one, when more than one run stopped.
    stops = [s.terminal.skill_stop for s in summaries if s.terminal and s.terminal.skill_stop]
    if stops:
        brief["skill_stop"] = {**stops[-1], "line": _bounded(stops[-1]["line"])}
    return brief


def evaluation_findings(
    evaluation: Mapping[str, Any] | None, stated: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any] | None:
    """#2318: why the increment's own evaluation (§8) rejected it, for the brief. The cycle's
    checks are the build's verdict; the evaluation is the increment's, and it can reject a build
    that passed every one of them: a frozen criterion broken, a new one unmet, a route that did
    not render. The brief read only the checks, so a repair launched for such a rejection was told
    the cycle passed. ``None`` when there is no evaluation, or it accepted.

    ``stated`` gives each criterion's statement and surface, by id: the approved change request's
    for the new ones, the promotion's for the frozen ones."""
    if not evaluation or evaluation.get("verdict") == str(RunVerdict.ACCEPTED):
        return None

    def described(criterion_id: str) -> dict[str, Any]:
        known = stated.get(criterion_id) or {}
        return {
            "criterion_id": criterion_id,
            **{k: known[k] for k in ("statement", "surface") if known.get(k)},
        }

    held = str(Held.HELD)
    findings: dict[str, Any] = {"verdict": str(evaluation.get("verdict"))}
    broken = [
        {
            **described(str(f.get("criterion_id"))),
            "held": str(f.get("held")),
            "detail": _bounded(str(f.get("detail") or "")),
        }
        for f in evaluation.get("frozen") or ()
        if f.get("held") != held
    ]
    unmet = [
        {**described(str(d.get("criterion_id"))), "reason": str(d.get("reason"))}
        for d in evaluation.get("discriminations") or ()
        if not d.get("met")
    ]
    routes = [
        {
            "path": str(r.get("path")),
            "held": str(r.get("held")),
            "missing": [str(m) for m in r.get("missing") or ()],
        }
        for r in evaluation.get("routes") or ()
        if r.get("held") != held
    ]
    blocked = [str(b) for b in evaluation.get("blocked") or ()]
    for key, rows in (
        ("frozen_broken", broken),
        ("unmet", unmet),
        ("routes_not_held", routes),
        ("blocked", blocked),
    ):
        if rows:
            findings[key] = rows
    return findings


def blocked_plays(
    readings: Iterable[Mapping[str, Any]], attributions: Iterable[Mapping[str, Any]] = ()
) -> list[dict[str, Any]]:
    """#3272: what stopped the failed cycle's plays at setup, for its successor. Per scenario:
    the script errors its own reading named (the tool's log, SIP-0117 R5.32) and, when the run
    attributed the failure, whether the attribution held and each condition that didn't.

    ``readings`` and ``attributions`` are the cycle's stored documents, oldest first. A
    scenario's newest candidate reading is the one read, and it is shown only when its setup
    failed: a play a correction later got past isn't a failure to repair. An attribution is its
    scenario's only when it was read on that reading's revision. A cycle whose checks read
    ``evaluator_gap:setup_failed`` told its successor that much and no more: the repair was
    never shown what broke."""
    newest: dict[str, Mapping[str, Any]] = {}
    for reading in readings:
        scenario = reading.get("scenario") if isinstance(reading, Mapping) else None
        if not isinstance(scenario, Mapping) or not scenario.get("scenario_id"):
            continue
        if reading.get("side") == ReadingSide.CANDIDATE.value:
            newest[str(scenario["scenario_id"])] = reading
    attributed: dict[tuple[str, str], Mapping[str, Any]] = {}
    for document in attributions:
        if isinstance(document, Mapping) and document.get("scenario_id"):
            key = (str(document["scenario_id"]), str(document.get("candidate_revision") or ""))
            attributed[key] = document
    plays = []
    for scenario_id, reading in sorted(newest.items()):
        if not setup_failed(reading):
            continue
        play: dict[str, Any] = {
            "scenario_id": scenario_id,
            "errors": [
                {
                    "path": str(error.get("path") or ""),
                    "line": error.get("line"),
                    "message": _bounded(error.get("message") or ""),
                }
                for error in reading.get("script_errors") or ()
                if isinstance(error, Mapping)
            ],
        }
        kept = attributed.get((scenario_id, str(reading.get("source_revision") or "")))
        if kept is not None:
            play["attribution"] = {
                "attributed": kept.get("attributed") is True,
                "not_held": [
                    {
                        "condition": str(c.get("condition")),
                        "evidence": _bounded(c.get("evidence") or ""),
                    }
                    for c in kept.get("conditions") or ()
                    if isinstance(c, Mapping) and c.get("holds") is not True
                ],
            }
            if kept.get("repair_not_applied"):
                # #3309: what became of the run's own correction of it, when it left the tree as it was.
                play["attribution"]["repair_not_applied"] = _bounded(kept["repair_not_applied"])
        plays.append(play)
    return plays


def _bounded(reason: str) -> str:
    reason = str(reason or "").strip()
    if len(reason) <= REASON_LIMIT:
        return reason
    return f"{reason[:REASON_LIMIT]}\n… (cut at {REASON_LIMIT} of {len(reason)} characters)"


def brief_lines(brief: Any) -> str:
    """The brief as the lines its appendix shows, or ``""`` when there is none."""
    if not isinstance(brief, dict) or not brief.get("cycle_id"):
        return ""
    lines = [f"- the cycle: `{brief['cycle_id']}`"]
    for name in (*BRIEF_INDICATORS, "primary_cause"):
        if name in brief:
            lines.append(f"- {name.replace('_', ' ')}: {_value(brief[name])}")
    lines.extend(_stop_lines(brief.get("skill_stop")))
    met = brief.get("already_met") or ()
    if met:
        # #2315: its evaluation found these already met. Each one's test passed on the accepted
        # application before the change, so it could show nothing the change did.
        lines.append("\nAlready met by the accepted application, before this change:")
    for criterion in met:
        surface = f" on `{criterion['surface']}`" if criterion.get("surface") else ""
        statement = criterion.get("statement") or "(no statement recorded)"
        lines.append(f"- `{criterion['criterion_id']}`{surface}: {statement}")
    lines.extend(_evaluation_lines(brief.get("evaluation"), {c["criterion_id"] for c in met}))
    lines.extend(_blocked_play_lines(brief.get("blocked_plays")))
    why = brief.get("why_failed") or ()
    if why:
        lines.append("\nWhy each failed, as its run recorded it:")
    for failure in why:
        lines.append("")
        lines.append(verbatim_block(failure["check_id"], failure.get("reason") or "(no reason)"))
        if failure.get("contested"):
            lines.append(f"Its producer disputed `{failure['check_id']}`.")
    rounds = brief.get("correction_rounds") or ()
    if rounds:
        lines.append("\nWhat each correction round tried:")
    for r in rounds:
        lines.append(_round_line(r))
    if brief.get("correction_ended"):
        lines.append(f"- the chain ended: `{brief['correction_ended']}`")
    return "\n".join(lines)


def _error_line(error: Mapping[str, Any]) -> str:
    where = f"{error.get('path') or '(no file named)'}"
    if error.get("line"):
        where += f" line {error['line']}"
    return f"{where}: {error.get('message') or '(no message)'}"


def _attribution_line(attribution: Any) -> str:
    """What the run's attribution says of a play, in the record's own terms. One that didn't
    hold is shown as not holding, with each condition: the successor is told what was read,
    and never that this change is at fault when the record doesn't say so."""
    if not isinstance(attribution, Mapping):
        return "The run recorded no attribution for it, so the record doesn't say what caused it."
    if attribution.get("attributed"):
        held = "The run attributed it to this change: every condition of the attribution held."
        unapplied = str(attribution.get("repair_not_applied") or "")
        if not unapplied:
            return held
        return (
            f"{held} The run's own correction of it left the candidate's files as they were. "
            f"What the run recorded of that repair: {unapplied}"
        )
    missed = "; ".join(
        f"`{c.get('condition')}` ({c.get('evidence') or 'no evidence recorded'})"
        for c in attribution.get("not_held") or ()
    )
    return (
        f"The run did not attribute it to this change. Didn't hold: {missed or 'not recorded'}. "
        "The record doesn't say this change caused it."
    )


def _blocked_play_lines(plays: Any) -> list[str]:
    """#3272: each play that stopped at setup, with every script error its log named, shown
    verbatim, and what the attribution read. Plays that named the same errors and read the same
    attribution are shown once, under all their scenarios."""
    if not isinstance(plays, list) or not plays:
        return []
    lines = [
        "\nPlays that stopped at setup, before any assertion was read, and what the tool's "
        "log named for each. A check these plays would have read shows above as unverified, "
        "not failed:"
    ]
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for play in plays:
        if not isinstance(play, Mapping):
            continue
        errors = "\n".join(_error_line(e) for e in play.get("errors") or ())
        grouped[(errors, _attribution_line(play.get("attribution")))].append(
            str(play.get("scenario_id"))
        )
    for (errors, attribution), scenarios in grouped.items():
        named = ", ".join(f"`{s}`" for s in scenarios)
        lines.append("")
        if errors:
            lines.append(verbatim_block(", ".join(scenarios), errors))
        else:
            lines.append(f"{named}: its log named no script error.")
        lines.append(attribution)
    return lines


def _stop_lines(stop: Any) -> list[str]:
    """§24dz (SIP-0116 §17o): the skill's own line, as the model wrote it, under the skill that
    declares it. None when the cycle wasn't stopped by a skill."""
    if not isinstance(stop, dict) or not stop.get("line"):
        return []
    return [
        "\nStopped by a skill, with this line:",
        verbatim_block(f"{stop['skillset']}/{stop['skill']}", stop["line"]),
    ]


def _evaluation_lines(findings: Any, already_shown: set[str]) -> list[str]:
    """#2318: the increment's evaluation, after the cycle's own checks, so a reader whose checks all
    passed is told what rejected the increment. A criterion already listed as met is not repeated."""
    if not isinstance(findings, dict):
        return []
    lines = [
        f"\nThe increment's own evaluation rejected it (`{findings.get('verdict')}`), "
        "whatever the checks above say:"
    ]
    for f in findings.get("frozen_broken") or ():
        lines.append(
            f"- frozen `{f['criterion_id']}`{_on(f)}: {_said(f)} — `{f.get('held')}`; "
            f"failing: {f.get('detail') or '(no detail recorded)'}"
        )
    for d in findings.get("unmet") or ():
        if d["criterion_id"] not in already_shown:
            lines.append(
                f"- new `{d['criterion_id']}`{_on(d)}: {_said(d)} — not met: `{d['reason']}`"
            )
    for r in findings.get("routes_not_held") or ():
        lines.append(
            f"- route `{r['path']}` — `{r.get('held')}`; missing: {_value(r.get('missing') or [])}"
        )
    for b in findings.get("blocked") or ():
        lines.append(f"- blocked: {b}")
    return lines


def _on(criterion: dict[str, Any]) -> str:
    return f" on `{criterion['surface']}`" if criterion.get("surface") else ""


def _said(criterion: dict[str, Any]) -> str:
    return criterion.get("statement") or "(no statement recorded)"


def _round_line(r: dict[str, Any]) -> str:
    checks = _value(r.get("failed_checks") or [])
    line = f"- round {r['round']}: `{r['task_type']}` failed {checks}"
    for repair in r.get("repairs") or ():
        edited = _value(repair.get("edited") or [])
        if repair.get("kept"):
            line += f"; `{repair['task_type']}` edited {edited}, and it was kept"
        else:
            why = repair.get("refused_because") or "no reason recorded"
            line += f"; `{repair['task_type']}` edited {edited}, and it was refused ({why})"
    if r.get("movement"):
        line += f"; afterwards: `{r['movement']}`"
    return line


def _value(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(f"`{v}`" for v in value) if value else "none"
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_value(v)}" for k, v in value.items()) if value else "none"
    if str(value).startswith(_UNASKABLE):
        # The reader is a model, not an assessor: say what the absence means.
        return f"not recorded ({str(value)[len(_UNASKABLE) :]})"
    return f"`{value}`"
