"""What an API client's replay request becomes before anything runs (SIP-0110 §5av; #3205).

A request names its cases by envelope id, its lessons by revision id, a held rubric and its
generations. Everything else is read from the stores: a lesson's text and the evidence it cites
are never pasted in, so what is replayed is what was drafted. The plan is the frozen manifest
(§0.12) and, for each role, what its agent is sent.

Pure: the service that calls this reads the stores and hands their rows in.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from squadops.memory.authoring_envelope import envelope_id
from squadops.memory.lessons import PatternRevision
from squadops.memory.observations import Observation
from squadops.memory.replay import (
    Arm,
    CitedEvidence,
    ReplayLesson,
    manifest,
    schedule,
    temporal_validity,
)

#: A replay spends the deploy's model time, so a request is bounded. Each scheduled authoring
#: is one model-backed task: cases x arms x generations of them.
MAX_CASES = 12
MAX_LESSONS = 8
MAX_GENERATIONS = 5

_EXPERIMENT_ID = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")


class ReplayPlanRefused(ValueError):
    """A request that can't be planned as asked. Every defect is named, not the first."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("; ".join(self.errors))


@dataclass(frozen=True)
class ReplayRequest:
    experiment_id: str
    envelope_ids: tuple[str, ...]
    revision_ids: tuple[str, ...]
    rubric: str
    generations: int = 1
    seed: int = 0


@dataclass(frozen=True)
class ReplayPlan:
    #: ``ExperimentManifest.to_dict()``: what the replay is recorded with.
    manifest: Mapping[str, Any]
    #: Every scheduled authoring, in order: ``(envelope_id, arm, generation)``.
    schedule: tuple[tuple[str, str, int], ...]
    #: The role of each case's envelope: its agent is the one sent the case.
    role_of: Mapping[str, str]
    #: Each role's agent: the one its envelopes say authored them (§5ay). A case is replayed on
    #: the agent it was captured on, with the model its captured inputs name.
    agent_of: Mapping[str, str] = field(default_factory=dict)
    _cases: Mapping[str, Mapping[str, Any]] = field(repr=False, default_factory=dict)
    _lessons: tuple[Mapping[str, str], ...] = field(repr=False, default=())
    _case_lessons: Mapping[str, tuple[str, ...]] = field(repr=False, default_factory=dict)

    @property
    def roles(self) -> tuple[str, ...]:
        return tuple(sorted(set(self.role_of.values())))

    def experiment(
        self,
        role: str,
        *,
        scheduled: Sequence[tuple[str, str, int]] = (),
        validity_only: bool = False,
    ) -> dict[str, Any]:
        """What ``role``'s agent is sent (``authoring_replay.replay``'s payload): its cases,
        their eligible lessons, and the scheduled authorings among ``scheduled`` that are its
        own. With ``validity_only`` it checks each case's instrument and authors nothing."""
        ids = [e for e, r in self.role_of.items() if r == role]
        if scheduled:
            # A scheduled part carries only the cases it authors: the agent checks a case's
            # instrument before each authoring, and the others' aren't its to check again.
            ids = [e for e in ids if any(e == s[0] for s in scheduled)]
        return {
            "experiment_id": self.manifest["experiment_id"],
            "cases": [dict(self._cases[e]) for e in ids],
            "lessons": [dict(lesson) for lesson in self._lessons],
            "case_lessons": {e: list(self._case_lessons.get(e, ())) for e in ids},
            "static_guidance": "",
            "arms": list(self.manifest["arms"]),
            "schedule": [[e, arm, g] for e, arm, g in scheduled if e in ids],
            "validity_only": validity_only,
        }


def _shape_errors(request: ReplayRequest, rubric_text: str | None) -> list[str]:
    errors = []
    if not _EXPERIMENT_ID.fullmatch(request.experiment_id or ""):
        errors.append(
            "experiment_id is 3 to 64 of a-z, 0-9, '.', '_' and '-', starting with a letter or digit"
        )
    if not 1 <= request.generations <= MAX_GENERATIONS:
        errors.append(f"generations is 1 to {MAX_GENERATIONS}")
    for what, ids, most in (
        ("envelope_ids", request.envelope_ids, MAX_CASES),
        ("revision_ids", request.revision_ids, MAX_LESSONS),
    ):
        if not 1 <= len(ids) <= most:
            errors.append(f"{what} names 1 to {most} ids")
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            errors.append(f"{what} names {', '.join(twice)} more than once")
    if rubric_text is None:
        errors.append(f"no held rubric is named {request.rubric or '(none)'}")
    return errors


def _cases(
    request: ReplayRequest, envelopes: Sequence[Mapping[str, Any]], project_id: str
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """The stored envelopes by id, each carrying its id as the store computed it, and what's
    wrong with the ids asked for: absent, another project's, naming no role or no agent, or
    one role's captured by more than one agent."""
    cases: dict[str, dict[str, Any]] = {}
    for stored in envelopes:
        case = {**stored, "envelope_id": envelope_id(stored)}
        cases[case["envelope_id"]] = case
    asked = [e for e in request.envelope_ids if e in cases]
    errors = []
    absent = sorted(e for e in request.envelope_ids if e not in cases)
    if absent:
        errors.append(f"no stored envelope is {', '.join(absent)}")
    elsewhere = sorted(e for e in asked if cases[e].get("project_id") != project_id)
    if elsewhere:
        errors.append(f"not this project's envelopes: {', '.join(elsewhere)}")
    unroled = sorted(e for e in asked if not cases[e].get("role"))
    if unroled:
        errors.append(f"envelopes that name no role: {', '.join(unroled)}")
    unauthored = sorted(e for e in asked if cases[e].get("role") and not cases[e].get("agent_id"))
    if unauthored:
        errors.append(f"envelopes that name no agent: {', '.join(unauthored)}")
    agents: dict[str, set[str]] = {}
    for e in asked:
        if cases[e].get("role") and cases[e].get("agent_id"):
            agents.setdefault(str(cases[e]["role"]), set()).add(str(cases[e]["agent_id"]))
    for role, named in sorted(agents.items()):
        if len(named) > 1:
            errors.append(
                f"role {role}'s envelopes were authored by more than one agent "
                f"({', '.join(sorted(named))}): a replay sends a role's cases to one"
            )
    return cases, errors


def _lessons(
    request: ReplayRequest,
    revisions: Sequence[PatternRevision],
    observations: Sequence[Observation],
    project_id: str,
) -> tuple[list[ReplayLesson], list[str]]:
    """Each revision asked for as the replay hands it: its stored text and, for every
    observation it cites, when and in which cycle that was observed."""
    held = {r.revision_id: r for r in revisions if r.applicability.project_id == project_id}
    observed = {o.source_id: o for o in observations}
    errors = []
    unknown = sorted(r for r in request.revision_ids if r not in held)
    if unknown:
        errors.append(f"not this project's lesson revisions: {', '.join(unknown)}")
    lessons = []
    for revision_id in request.revision_ids:
        revision = held.get(revision_id)
        if revision is None:
            continue
        missing = sorted(o for o in revision.cited_observations if o not in observed)
        if missing:
            errors.append(
                f"{revision_id} cites observations the store doesn't hold: {', '.join(missing)}"
            )
            continue
        cited = tuple(
            CitedEvidence(o, observed[o].observed_at, observed[o].cycle_id)
            for o in revision.cited_observations
        )
        lessons.append(ReplayLesson(revision_id, revision.text, cited))
    return lessons, errors


def _eligibility(
    ordered: Sequence[Mapping[str, Any]], lessons: Sequence[ReplayLesson]
) -> tuple[dict[str, tuple[str, ...]], list[dict[str, str]]]:
    """Each case's lessons by evidence time (§0.15), and every pair left out, with why."""
    case_lessons: dict[str, tuple[str, ...]] = {}
    excluded: list[dict[str, str]] = []
    for case in ordered:
        cutoff = datetime.fromisoformat(str(case["captured_at"]))
        eligible = []
        for lesson in lessons:
            verdict = temporal_validity(lesson, cutoff=cutoff, target_cycle_id=case.get("cycle_id"))
            if verdict.valid:
                eligible.append(lesson.revision_id)
            else:
                excluded.append(
                    {
                        "envelope_id": case["envelope_id"],
                        "revision_id": lesson.revision_id,
                        "reason": verdict.reason,
                    }
                )
        case_lessons[case["envelope_id"]] = tuple(eligible)
    return case_lessons, excluded


def plan_replay(
    request: ReplayRequest,
    *,
    project_id: str,
    envelopes: Sequence[Mapping[str, Any]],
    revisions: Sequence[PatternRevision],
    observations: Sequence[Observation],
    rubric_text: str | None,
    framework_git_sha: str,
    now: datetime,
) -> ReplayPlan:
    """The plan for ``request`` in ``project_id``, or :class:`ReplayPlanRefused`.

    ``envelopes`` are the stored envelopes among the ids asked for, ``revisions`` and
    ``observations`` the project's own, and ``rubric_text`` the held text the rubric's id names
    (``None`` when no rubric file holds it). A lesson is handed to a case only when every
    observation it cites was observed before that case's capture (§0.15); a pair that fails is
    recorded in the manifest as excluded, and a request none of whose lessons any case could
    have seen is refused, since it would replay nothing."""
    cases, case_errors = _cases(request, envelopes, project_id)
    lessons, lesson_errors = _lessons(request, revisions, observations, project_id)
    errors = [*_shape_errors(request, rubric_text), *case_errors, *lesson_errors]
    if errors:
        raise ReplayPlanRefused(errors)

    ordered = [cases[e] for e in request.envelope_ids]
    case_lessons, excluded = _eligibility(ordered, lessons)
    if not any(case_lessons.values()):
        reasons = sorted({f"{x['revision_id']}: {x['reason']}" for x in excluded})
        raise ReplayPlanRefused(
            ["no case could have been handed any of these lessons (" + "; ".join(reasons) + ")"]
        )

    arms = [Arm.BASELINE, Arm.SCOPED_MEMORY]
    frozen = manifest(
        experiment_id=request.experiment_id,
        created_at=now,
        envelopes=ordered,
        arms=arms,
        generations=request.generations,
        seed=request.seed,
        lessons=lessons,
        static_guidance="",
        rubric=request.rubric,
        rubric_text=rubric_text,
        framework_git_sha=framework_git_sha,
        excluded=excluded,
    )
    order = schedule([c["envelope_id"] for c in ordered], arms, request.generations, request.seed)
    return ReplayPlan(
        manifest=frozen.to_dict(),
        schedule=tuple((e, arm.value, g) for e, arm, g in order),
        role_of={c["envelope_id"]: str(c["role"]) for c in ordered},
        agent_of={str(c["role"]): str(c["agent_id"]) for c in ordered},
        _cases={c["envelope_id"]: c for c in ordered},
        _lessons=tuple({"revision_id": x.revision_id, "text": x.text} for x in lessons),
        _case_lessons=case_lessons,
    )
