"""A reviewer's held-out play of a played product: what may be played, and what a play counts as
(SIP-0113 §10ag, §10ak; #3535; the held-out design §4.2 to §4.6).

- **Commissioning** evaluates an increment a Campaign accepted, with the set approved for it, and
  counts for the exercise. **Standalone** evaluates any commit, and never counts.
- **A play is substantive** when it completed, or recorded any assertion before it was interrupted.
  It uses one of the plays allowed, whatever it found. Any other is **the machine's**: it uses none,
  and is bounded too.
- **The runtime decides which it was,** from the worker's own result. No caller says.

Pure: ``squadops.execution.held_out_evaluations`` reads the stores and asks for the plays.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from squadops.remote_execution.models import (
    RAN_WITH_ASSERTIONS_RECORDED,
    AssertionOutcome,
    OperationStatus,
    RemoteOperationRequest,
    RemoteOperationResult,
    script_error_document,
)
from squadops.scenarios.play_sets import (
    PlayAllowance,
    PlayApproval,
    PlaySetRefused,
    evaluation_running,
)

#: What a set with no approval may be tried with: each scenario once, before it is approved.
TRIAL = PlayAllowance(per_increment=1, repeats=0)


class EvaluationKind(StrEnum):
    COMMISSIONING = "commissioning"
    STANDALONE = "standalone"


class PlayOutcome(StrEnum):
    PASSED = "passed"
    NOT_PASSED = "not_passed"
    #: Interrupted after an assertion was recorded: a play is used, and there is no verdict.
    INCOMPLETE = "incomplete"
    NOT_RUN = "not_run"


class NotRun(StrEnum):
    """Why the machine didn't run a play. A closed list: the result's own words can quote the
    scenario, so they are evidence and never an outcome's reason."""

    NO_WORKER = "no_worker"
    TOOL_UNREADY = "tool_unready"
    REFUSED = "refused"
    INTERRUPTED = "interrupted"
    RUNTIME_RESTARTED = "runtime_restarted"
    RUNTIME_ERROR = "runtime_error"


@dataclass(frozen=True)
class PlannedPlay:
    """A scenario the evaluation will play. ``assertions`` is how many it declares, so a result read
    after the scenario has left the queue is still held to all of them."""

    scenario_id: str
    digest: str
    assertions: int


@dataclass(frozen=True)
class HeldOutPlay:
    scenario_id: str
    outcome: PlayOutcome
    ended_at: datetime
    not_run: NotRun | None = None

    @property
    def substantive(self) -> bool:
        return self.outcome is not PlayOutcome.NOT_RUN


@dataclass(frozen=True)
class PlayEvaluation:
    """One request, as it was admitted, and each of its plays once it has ended. It is running until
    ``ended_at`` is set."""

    evaluation_id: str
    project_id: str
    kind: EvaluationKind
    set_digest: str
    commit: str
    tree_identity: str
    planned: tuple[PlannedPlay, ...]
    requested_by: str
    requested_at: datetime
    campaign_id: str | None = None
    increment_id: str | None = None
    retry_of: str | None = None
    reason: str = ""
    plays: tuple[HeldOutPlay, ...] = ()
    ended_at: datetime | None = None

    def __post_init__(self) -> None:
        bound = self.campaign_id is not None and self.increment_id is not None
        if bound != (self.kind is EvaluationKind.COMMISSIONING):
            raise ValueError(
                "a commissioning evaluation names its Campaign and increment, and no other does"
            )
        if self.retry_of is not None and not (bound and self.reason.strip()):
            raise ValueError("a repeat is a commissioning evaluation's, and says why")

    @property
    def running(self) -> bool:
        return self.ended_at is None

    @property
    def waiting(self) -> tuple[PlannedPlay, ...]:
        played = {p.scenario_id for p in self.plays}
        return tuple(p for p in self.planned if p.scenario_id not in played)


@dataclass(frozen=True)
class ScenarioCount:
    """The plays a scenario has had at an increment (or, standalone, with its set)."""

    substantive: int = 0
    repeats: int = 0
    machine: int = 0


def counted(
    evaluations: Sequence[PlayEvaluation], scenario_id: str, increment_id: str | None
) -> ScenarioCount:
    plays = [
        (e.retry_of is not None, p.substantive)
        for e in evaluations
        if e.increment_id == increment_id
        for p in e.plays
        if p.scenario_id == scenario_id
    ]
    return ScenarioCount(
        substantive=sum(1 for repeat, ran in plays if ran and not repeat),
        repeats=sum(1 for repeat, ran in plays if ran and repeat),
        machine=sum(1 for _, ran in plays if not ran),
    )


def repeats_used(evaluations: Sequence[PlayEvaluation]) -> int:
    """The repeats a Campaign has used: one whose every play was the machine's used none."""
    return sum(
        1 for e in evaluations if e.retry_of is not None and any(p.substantive for p in e.plays)
    )


def to_play(
    scenarios: Collection[str],
    evaluations: Sequence[PlayEvaluation],
    allowance: PlayAllowance | None,
    *,
    increment_id: str | None,
    retry_of: str | None,
) -> frozenset[str]:
    """The scenarios with a play left, or ``PLAYS_EXHAUSTED`` when none has. ``evaluations`` are
    the ones that count together: a Campaign's commissioning ones, or a set's standalone ones. One
    already played isn't played again when the machine failed the others. No ``allowance`` is no
    limit."""
    if allowance is None:
        return frozenset(scenarios)
    if retry_of is not None:
        _refuse_a_repeat(evaluations, allowance, increment_id=increment_id, retry_of=retry_of)
    left = set()
    for scenario_id in scenarios:
        count = counted(evaluations, scenario_id, increment_id)
        used = count.repeats if retry_of is not None else count.substantive
        allowed = 1 if retry_of is not None else allowance.per_increment
        if used < allowed and count.machine < allowance.machine_plays:
            left.add(scenario_id)
    if not left:
        raise PlaySetRefused(
            "PLAYS_EXHAUSTED",
            f"no play is left of any of the {len(scenarios)} scenarios: each has had the "
            f"{allowance.per_increment} allowed, or the {allowance.machine_plays} the machine may "
            "fail",
        )
    return frozenset(left)


def _refuse_a_repeat(
    evaluations: Sequence[PlayEvaluation],
    allowance: PlayAllowance,
    *,
    increment_id: str | None,
    retry_of: str,
) -> None:
    repeated = next((e for e in evaluations if e.evaluation_id == retry_of), None)
    if repeated is None or repeated.increment_id != increment_id or repeated.retry_of is not None:
        raise PlaySetRefused(
            "REPEAT_OF_NOTHING",
            f"{retry_of} isn't a first evaluation of this Campaign's increment, so it can't be "
            "repeated",
        )
    if repeats_used(evaluations) >= allowance.repeats:
        raise PlaySetRefused(
            "PLAYS_EXHAUSTED",
            f"the Campaign has used the {allowance.repeats} repeats it is allowed",
        )


def refuse_while_protected(protecting: Sequence[PlayApproval], project_id: str) -> None:
    """A standalone evaluation while a commissioning set is protected would be the way round every
    limit the owner approved, whatever it names (design §4.6)."""
    if protecting:
        raise PlaySetRefused(
            "SET_PROTECTED",
            f"Project {project_id} has a play set approved for Campaign "
            f"{', '.join(a.campaign_id for a in protecting)}: no standalone evaluation of the "
            "Project is accepted until the owner has ruled on its exercise",
        )


def refuse_a_stale_admission(
    evaluation: PlayEvaluation,
    *,
    counted: int,
    held: int,
    running: bool,
    approvals: Sequence[PlayApproval],
) -> None:
    """What a store checks as it records ``evaluation``, under its Project's lock: nothing its
    admission counted against has changed."""
    if evaluation.kind is EvaluationKind.STANDALONE:
        refuse_while_protected([a for a in approvals if a.protected], evaluation.project_id)
    if running or held != counted:
        raise evaluation_running(evaluation.project_id)


def play_of(planned: PlannedPlay, result: RemoteOperationResult, ended_at: datetime) -> HeldOutPlay:
    """What the worker's stored result makes the play."""
    if result.status is OperationStatus.COMPLETED:
        recorded = {r.assertion_id: r.outcome for r in result.records}
        passed = len(recorded) >= planned.assertions and all(
            outcome is AssertionOutcome.PASSED for outcome in recorded.values()
        )
        outcome = PlayOutcome.PASSED if passed else PlayOutcome.NOT_PASSED
        return HeldOutPlay(planned.scenario_id, outcome, ended_at)
    if _assertions_recorded(result):
        return HeldOutPlay(planned.scenario_id, PlayOutcome.INCOMPLETE, ended_at)
    return not_run(planned, _why_not(result), ended_at)


def not_run(planned: PlannedPlay, why: NotRun, ended_at: datetime) -> HeldOutPlay:
    return HeldOutPlay(planned.scenario_id, PlayOutcome.NOT_RUN, ended_at, why)


def _assertions_recorded(result: RemoteOperationResult) -> bool:
    """Whether a play that didn't complete had recorded an assertion. Its result can't carry the
    records (``result_defects``), so the provider says how many beside what it ran with. A result
    without the fact recorded none that reached the runtime: its worker went silent, or predates
    the fact."""
    return bool(result.records) or result.ran_with.get(RAN_WITH_ASSERTIONS_RECORDED, "0") != "0"


def _why_not(result: RemoteOperationResult) -> NotRun:
    if result.unavailable:
        return NotRun.NO_WORKER
    if result.tool_unready:
        return NotRun.TOOL_UNREADY
    if result.status is OperationStatus.INTERRUPTED:
        return NotRun.INTERRUPTED
    return NotRun.REFUSED


def evidence_of(
    request: RemoteOperationRequest,
    result: RemoteOperationResult,
    *,
    not_staged: Collection[str] | None,
) -> dict[str, Any]:
    """A play's evidence, as the evidence store holds it: what it recorded, and what it ran on. The
    scenario itself is named by its digest, and its holder has the rest."""
    return {
        "scenario_digest": request.scenario.digest,
        "contract": request.contract,
        "provider": request.provider,
        "operation": request.operation,
        "source_revision": request.source_revision,
        # ``None``: read after a restart, by a runtime that no longer held the tree.
        "not_staged": sorted(not_staged) if not_staged is not None else None,
        "place": request.place,
        "status": result.status.value,
        "reason": result.reason,
        "provider_version": result.provider_version,
        "ran_with": dict(result.ran_with),
        "assertions": [
            {
                "assertion_id": r.assertion_id,
                "outcome": r.outcome.value,
                "observed": r.observed,
                "expected": r.expected,
                "context": r.context,
            }
            for r in result.records
        ],
        "script_errors": [script_error_document(e) for e in result.script_errors],
        "evidence": [
            {"name": e.name, "media_type": e.media_type, "content": e.content}
            for e in result.evidence
        ],
    }


def verdict(evaluations: Sequence[PlayEvaluation], scenario_id: str, increment_id: str) -> str:
    """What a scenario reads as at an increment, over every play that counted. A repeat never
    replaces the first play: when the two disagree, it reads as not passed."""
    outcomes = [
        p.outcome
        for e in evaluations
        if e.kind is EvaluationKind.COMMISSIONING and e.increment_id == increment_id
        for p in e.plays
        if p.scenario_id == scenario_id and p.substantive
    ]
    if not outcomes:
        return PlayOutcome.NOT_RUN.value
    if all(o is PlayOutcome.PASSED for o in outcomes):
        return PlayOutcome.PASSED.value
    return PlayOutcome.NOT_PASSED.value


def play_task_id(evaluation_id: str, scenario_id: str) -> str:
    """The task a held-out play is asked for under: one per evaluation and scenario, so no two
    plays stop each other."""
    return f"evaluation:{evaluation_id}:{scenario_id}"


def plan_of(scenarios: Mapping[str, tuple[str, int]], playing: Collection[str]):
    """The plays to run, by id, from each scenario's digest and how many assertions it declares."""
    return tuple(
        PlannedPlay(scenario_id, digest, assertions)
        for scenario_id, (digest, assertions) in sorted(scenarios.items())
        if scenario_id in playing
    )
