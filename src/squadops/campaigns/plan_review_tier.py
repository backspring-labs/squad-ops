"""The plan-review tier: who decides a campaign cycle's plan gate when the campaign declares it
(SIP-0109 §24bj, #1708; the policy ruled by the owner 2026-10-08).

The tier may approve, and nothing else. It approves when every condition holds and escalates
otherwise; it never rejects, returns, or answers a question. It is reached only after plan
validation passed at the gate, the manifest's schema and winnability gates included
(``framing_gate_check``), so its conditions are the rest of §24bj's:

- **no open question** remains once §24ad's answers are applied, and the cycle has a design to read
  (a cycle with no manifest has nothing the tier can establish);
- **the plan's footprint is inside the objective's allowed scope**: the union of its tasks'
  ``expected_artifacts``. A calibration is not held to it: it builds the baseline the scope is read
  against, and its plan names the builder's own notes at the root;
- **the framing ran once**: a framing that plan validation refused and re-rolled escalates;
- **the merge escalated no brief conflict** (§24ee, #3164): a proposer's disagreement with the brief
  that the plan's merge escalated to the operator (SIP-0093 §5.8 rule 1, §15d) is the operator's to
  answer, so the tier doesn't approve past it. Merge decisions that are absent or unreadable
  establish nothing, and escalate;
- **the squad's proposers authored the plan** (#3618, the owner's ruling of 2026-12-13): a plan one
  role wrote because every other role's proposal failed (SIP-0093 §9 item 9's degradation) always
  waits for a person. A squad that configures no proposer authors alone by design, and holds.

Pure: it reads the gate's evidence and the campaign's record, never mutable memory (SIP-0110 §7,
§0.8).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from squadops.campaigns.change_request import outside_allowed_scope, qa_namespace_paths
from squadops.campaigns.models import CycleKind
from squadops.cycles.implementation_plan import ImplementationPlan
from squadops.cycles.merge_decisions import MergeDecisions

#: The decider a tier approval records (§24bj), in the machine deciders' vocabulary (#812).
GATE_DECIDED_BY_PLAN_REVIEW_TIER = "system:plan_review_tier"


class TierCondition(StrEnum):
    """One condition of §24bj the tier reads, beyond the plan validation that precedes it."""

    NO_OPEN_QUESTION = "no_open_question"
    INSIDE_SCOPE = "inside_scope"
    FRAMED_ONCE = "framed_once"
    NO_ESCALATED_CONFLICT = "no_escalated_conflict"
    SQUAD_AUTHORED = "squad_authored"


@dataclass(frozen=True)
class TierCheck:
    """One condition, whether it held, and what it read, in words."""

    condition: TierCondition
    held: bool
    reading: str


@dataclass(frozen=True)
class TierVerdict:
    """Every condition's check, in §24bj's order. The tier approves only when all held."""

    checks: tuple[TierCheck, ...]

    @property
    def approves(self) -> bool:
        return all(c.held for c in self.checks)

    @property
    def failed(self) -> tuple[TierCheck, ...]:
        return tuple(c for c in self.checks if not c.held)

    def notes(self) -> str:
        """The decision's notes: why, not only who (§24bj)."""
        lines = [
            "Plan validation passed at this gate, the manifest's schema and winnability gates "
            "included."
        ]
        lines += [
            f"{c.condition}: {'held' if c.held else 'FAILED'}: {c.reading}" for c in self.checks
        ]
        return "\n".join(lines)


#: The most of a parser's message the tier's reading carries. A YAML error quotes the lines
#: around it, and the reading goes to a supervisor's gate and its control-log row.
UNREAD_REASON_CHARS = 600


@dataclass(frozen=True)
class PlanFootprint:
    """What the tier could read of a framing run's implementation plan (#3513).

    ``paths`` is the union of the plan's tasks' ``expected_artifacts``, in first-seen order.
    ``unread`` says why there is none to read, when the run stored no plan or the plan doesn't
    parse, in the parser's own words. The three cases were one empty tuple, and the tier told a
    supervisor that a plan naming five files "names no file" when one of its tasks depended on a
    later one (the 2.10 certification's second rehearsal, 2026-12-08)."""

    paths: tuple[str, ...]
    unread: str | None = None


def plan_footprint(plan_yaml: str | None) -> PlanFootprint:
    """The plan's footprint, or why it can't be read. Either way the tier escalates rather than
    read scope from nothing; what differs is what the supervisor is told."""
    if not plan_yaml:
        return PlanFootprint((), "the framing run stored no implementation plan")
    try:
        plan = ImplementationPlan.from_yaml(plan_yaml)
    except ValueError as e:
        reason = " ".join(str(e).split())
        if len(reason) > UNREAD_REASON_CHARS:
            reason = reason[:UNREAD_REASON_CHARS].rstrip() + " …"
        return PlanFootprint((), f"the implementation plan doesn't parse: {reason}")
    return PlanFootprint(
        tuple(dict.fromkeys(path for task in plan.tasks for path in task.expected_artifacts))
    )


#: The disposition the plan's merge gives a brief conflict it doesn't settle (SIP-0093 §5.7).
_ESCALATED = "escalated_to_operator"


def conflict_check(merge_decisions_yaml: str | None) -> TierCheck:
    """§24ee: whether the plan's merge escalated a brief conflict to the operator, read from the
    ``merge_decisions.yaml`` the framing wrote. An escalated conflict fails the condition with
    each conflict's field and reason, which the escalation then carries to whoever rules the
    gate. A framing with no merge decisions, or ones that can't be read, fails it too: every
    framing that reaches this gate ran the merge, so their absence is nothing to approve on."""
    condition = TierCondition.NO_ESCALATED_CONFLICT
    if not merge_decisions_yaml:
        return TierCheck(
            condition,
            False,
            "the framing wrote no merge decisions, so the tier can establish nothing about a "
            "conflict a proposer raised with the brief",
        )
    try:
        decisions = MergeDecisions.from_yaml(merge_decisions_yaml)
    except ValueError as e:
        return TierCheck(condition, False, f"the merge decisions can't be read: {e}")
    dispositions = decisions.brief_conflicts_disposition
    escalated = [d for d in dispositions if d.disposition == _ESCALATED]
    if escalated:
        return TierCheck(
            condition,
            False,
            f"{len(escalated)} escalated to the operator: "
            + "; ".join(f"{d.brief_field}: {d.reason}" for d in escalated),
        )
    settled = len(dispositions)
    return TierCheck(
        condition,
        True,
        "the merge escalated no brief conflict"
        + (f" ({settled} raised and settled by the merge)" if settled else ""),
    )


def every_proposal_failed(merge_decisions_yaml: str | None) -> str | None:
    """#3618: what the gate tells a person when one role authored the plan alone because every
    other role's proposal failed, or ``None`` when the merge decisions say otherwise.

    Merge decisions that are absent or can't be read say nothing either way, so this reads
    ``None`` of them. The tier fails its condition on them (``authorship_check``). The
    pass-through, which never read them, approves as it did, and the gate's
    ``workload.plan_authored`` event and the review packet already name them unread."""
    if not merge_decisions_yaml:
        return None
    try:
        decisions = MergeDecisions.from_yaml(merge_decisions_yaml)
    except ValueError:
        return None
    return _alone_because_every_proposal_failed(decisions)


def _alone_because_every_proposal_failed(decisions: MergeDecisions) -> str | None:
    if not decisions.every_proposal_failed:
        return None
    return (
        "every role's proposal failed, so one role authored the plan alone "
        f"(sole_author_reason: {decisions.sole_author_reason}). "
        f"Failed: {decisions.failed_proposers()}"
    )


def authorship_check(merge_decisions_yaml: str | None) -> TierCheck:
    """#3618: whether the squad's proposers authored the plan, read from the framing's
    ``merge_decisions.yaml``. A plan one role wrote because every other proposal failed fails
    it, with each failure; absent or unreadable merge decisions fail it too, since they establish
    nothing about who wrote the plan."""
    condition = TierCondition.SQUAD_AUTHORED
    if not merge_decisions_yaml:
        return TierCheck(
            condition,
            False,
            "the framing wrote no merge decisions, so the tier can establish nothing about who "
            "authored the plan",
        )
    try:
        decisions = MergeDecisions.from_yaml(merge_decisions_yaml)
    except ValueError as e:
        return TierCheck(condition, False, f"the merge decisions can't be read: {e}")
    alone = _alone_because_every_proposal_failed(decisions)
    if alone is not None:
        return TierCheck(condition, False, alone)
    if decisions.sole_author_reason is not None:
        return TierCheck(
            condition,
            True,
            "the squad configures no proposer, so one role authored the plan alone as configured "
            f"(sole_author_reason: {decisions.sole_author_reason})",
        )
    return TierCheck(
        condition, True, f"the squad's proposers authored the plan ({decisions.authoring_mode})"
    )


def plan_review_tier(
    *,
    kind: CycleKind,
    open_questions: Sequence[str] | None,
    footprint: Sequence[str],
    plan_unread: str | None,
    allowed_scope: Sequence[str],
    stack: str,
    refused_framing_runs: Sequence[str],
    answered_on_record: Mapping[str, str],
    merge_decisions: str | None,
    placed: Sequence[str] = (),
    design_is_the_change_request: bool = False,
) -> TierVerdict:
    """The tier's verdict on one plan gate.

    ``open_questions`` is the design's open questions, with any decision whose plan cites a late
    answer it no longer carries, or ``None`` for a cycle with no manifest. ``answered_on_record``
    names each decision the plan carries a late answer for, with the escalation it was recorded
    against (§24bm): carried into the manifest at the proposal launch, and still its choice.
    ``refused_framing_runs`` are this cycle's earlier framing runs that plan validation refused,
    each one a re-roll. ``stack`` is the manifest's: the files the plan names in its qa test
    namespace are the framework's, and the scope does not read them (#2743). ``plan_unread`` is
    ``PlanFootprint.unread``: why the plan gave no footprint, or ``None`` when it was read. On a
    repository-backed increment, ``placed`` are its criterion test files the framework placed,
    the only ones of a product's tests that are the framework's (SIP-0109 §24cj).

    ``design_is_the_change_request`` (#2796, SIP-0109 §24cs): a repository-backed increment has no
    interface manifest; its design is its approved change request, which the supervisor ruled at
    the increment gate, and which carries no open question. The scope and the framing are still
    read, so a plan that strays from that request still escalates.

    ``merge_decisions`` is the framing run's ``merge_decisions.yaml``, or ``None`` when it wrote
    none (``conflict_check``, §24ee; ``authorship_check``, #3618). Required: a caller that has none says so, and the tier
    escalates."""
    if open_questions is None and design_is_the_change_request:
        questions = TierCheck(
            TierCondition.NO_OPEN_QUESTION,
            True,
            "a repository-backed increment's design is its approved change request, ruled at the "
            "increment gate, which leaves no question open",
        )
    elif open_questions is None:
        questions = TierCheck(
            TierCondition.NO_OPEN_QUESTION,
            False,
            "the cycle has no interface manifest, so the tier can establish nothing about its design",
        )
    elif open_questions:
        questions = TierCheck(
            TierCondition.NO_OPEN_QUESTION,
            False,
            f"{len(open_questions)} open: " + "; ".join(open_questions),
        )
    elif answered_on_record:
        questions = TierCheck(
            TierCondition.NO_OPEN_QUESTION,
            True,
            "every question the design asked is answered in the plan, by a late answer on record: "
            + ", ".join(f"{d} ({e})" for d, e in sorted(answered_on_record.items())),
        )
    else:
        questions = TierCheck(TierCondition.NO_OPEN_QUESTION, True, "the design asks nothing")

    if kind is CycleKind.CALIBRATION:
        scope = TierCheck(
            TierCondition.INSIDE_SCOPE,
            True,
            "a calibration builds the baseline the scope is read against, and is not held to it",
        )
    elif plan_unread is not None:
        scope = TierCheck(
            TierCondition.INSIDE_SCOPE,
            False,
            f"{plan_unread}, so its footprint can't be read",
        )
    elif not footprint:
        scope = TierCheck(
            TierCondition.INSIDE_SCOPE,
            False,
            "the plan names no file, so it has no footprint to read",
        )
    else:
        outside = outside_allowed_scope(footprint, allowed_scope, stack=stack, placed=placed)
        tests = (
            *qa_namespace_paths(footprint, stack),
            *(p for p in footprint if p in set(placed)),
        )
        product = len(footprint) - len(tests)
        scope = TierCheck(
            TierCondition.INSIDE_SCOPE,
            not outside,
            (
                f"outside ({', '.join(allowed_scope)}): {', '.join(outside)}"
                if outside
                else (
                    f"the {product} product file{'' if product == 1 else 's'} inside "
                    f"({', '.join(allowed_scope)})"
                    if tests
                    else f"all {len(footprint)} files inside ({', '.join(allowed_scope)})"
                )
            )
            + (
                f"; {len(tests)} in the qa test namespace, the framework's: {', '.join(tests)}"
                if tests
                else ""
            ),
        )

    once = TierCheck(
        TierCondition.FRAMED_ONCE,
        not refused_framing_runs,
        (
            "plan validation refused and re-rolled " + ", ".join(refused_framing_runs)
            if refused_framing_runs
            else "the framing ran once"
        ),
    )
    return TierVerdict(
        (
            questions,
            scope,
            once,
            conflict_check(merge_decisions),
            authorship_check(merge_decisions),
        )
    )
