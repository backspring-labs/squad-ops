"""What an API client's replay request becomes before anything runs (SIP-0110 §5av; #3205).

What bugs would these catch? A lesson handed to a case whose capture its evidence postdates,
scored as if the case could have seen it; another project's envelope or lesson replayed under
this project's name; a lesson's text taken from the request instead of the store; a refusal that
names the first defect and hides the rest; an agent sent another role's cases; and a request that
would replay nothing recorded as a replay.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from squadops.memory.authoring_envelope import AuthoringSeam, capture_envelope, envelope_id
from squadops.memory.lessons import Applicability, PatternRevision
from squadops.memory.observations import Classification, Observation, ObservationSource
from squadops.memory.replay_plan import (
    MAX_CASES,
    MAX_GENERATIONS,
    ReplayPlanRefused,
    ReplayRequest,
    plan_replay,
)

pytestmark = [pytest.mark.domain_memory]

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
RUBRIC = "# Rubric `lesson.check@1`\n\nRead it.\n"


def _envelope(task_id: str, *, role: str, at: datetime, project_id: str = "group_run") -> dict:
    return capture_envelope(
        seam=AuthoringSeam.PROPOSAL_WRITING,
        task_type="strategy.propose_increment",
        task_id=task_id,
        cycle_id=f"cyc_{task_id}",
        project_id=project_id,
        agent_id="nat" if role == "strat" else "eve",
        role=role,
        handler_name="h",
        captured_at=at.isoformat(),
        messages=[("system", "s"), ("user", f"write {task_id}")],
        chat_kwargs={"model": "m", "max_tokens": 100},
        inputs={"n": task_id},
    ).to_dict()


def _revision(pattern: str, cited: tuple[str, ...], project_id: str = "group_run"):
    return PatternRevision(
        pattern_id=pattern,
        revision=1,
        target_behavior="name the element",
        text=f"The stored text of {pattern}.",
        applicability=Applicability(project_id, ("*",), ("*",), ("*",), ("*",)),
        template_id="t",
        template_version="1",
        drafter_model="m",
        drafter_version="1",
        cited_observations=cited,
        created_at=T0,
    )


def _observation(source_id: str, at: datetime) -> Observation:
    return Observation(
        source=ObservationSource.PROPOSAL_RULING,
        source_id=source_id,
        project_id="group_run",
        observed_at=at,
        classification=Classification("proposal_classification", ("scope_too_large",), None),
        cycle_id="cyc_elsewhere",
    )


EARLY = _envelope("early", role="strat", at=T0)
LATE = _envelope("late", role="qa", at=T0 + timedelta(days=2))
BEFORE_BOTH = _observation("obs_a", T0 - timedelta(days=1))
BETWEEN = _observation("obs_b", T0 + timedelta(days=1))
OLD = _revision("pat_old", ("obs_a",))
NEWER = _revision("pat_newer", ("obs_a", "obs_b"))


def _request(**change) -> ReplayRequest:
    asked = {
        "experiment_id": "lesson-check-1",
        "envelope_ids": (envelope_id(LATE), envelope_id(EARLY)),
        "revision_ids": ("pat_old@1", "pat_newer@1"),
        "rubric": "lesson.check@1",
        "generations": 2,
        "seed": 7,
        **change,
    }
    return ReplayRequest(**asked)


def _plan(request=None, **change):
    given = {
        "project_id": "group_run",
        "envelopes": [EARLY, LATE],
        "revisions": [OLD, NEWER],
        "observations": [BEFORE_BOTH, BETWEEN],
        "rubric_text": RUBRIC,
        "framework_git_sha": "afdc2be48",
        "now": T0 + timedelta(days=3),
        **change,
    }
    return plan_replay(request or _request(), **given)


def test_a_plan_freezes_the_experiment_from_the_stores_in_the_requests_order():
    plan = _plan()
    frozen = plan.manifest

    assert [c["envelope_id"] for c in frozen["cases"]] == [envelope_id(LATE), envelope_id(EARLY)]
    assert (frozen["experiment_id"], frozen["arms"], frozen["generations"], frozen["seed"]) == (
        "lesson-check-1",
        ["baseline", "scoped_memory"],
        2,
        7,
    )
    assert frozen["lessons"] == [
        {"revision_id": r.revision_id, "text_sha256": hashlib.sha256(r.text.encode()).hexdigest()}
        for r in (OLD, NEWER)
    ]
    assert frozen["rubric_sha256"] == hashlib.sha256(RUBRIC.encode()).hexdigest()
    assert (frozen["rubric"], frozen["framework_git_sha"]) == ("lesson.check@1", "afdc2be48")
    assert len(plan.schedule) == 2 * 2 * 2
    assert {(e, g) for e, _arm, g in plan.schedule} == {
        (e, g) for e in (envelope_id(LATE), envelope_id(EARLY)) for g in (0, 1)
    }
    assert plan.role_of == {envelope_id(LATE): "qa", envelope_id(EARLY): "strat"}
    assert plan.roles == ("qa", "strat")
    # §5ay: each role's cases go to the agent their envelopes say captured them.
    assert plan.agent_of == {"qa": "eve", "strat": "nat"}


def test_a_lesson_reaches_only_the_cases_its_evidence_predates_and_the_rest_is_recorded():
    """§0.15: by evidence time. ``pat_newer`` cites an observation made between the two
    captures, so the earlier case could never have seen it."""
    plan = _plan()

    early = plan.experiment("strat")
    late = plan.experiment("qa")

    assert early["case_lessons"] == {envelope_id(EARLY): ["pat_old@1"]}
    assert late["case_lessons"] == {envelope_id(LATE): ["pat_old@1", "pat_newer@1"]}
    assert plan.manifest["excluded"] == [
        {
            "envelope_id": envelope_id(EARLY),
            "revision_id": "pat_newer@1",
            "reason": "evidence observed at or after the target's cutoff: ['obs_b']",
        }
    ]


def test_an_agent_is_sent_its_own_roles_cases_the_stored_lesson_texts_and_its_part_of_the_schedule():
    plan = _plan()
    first_three = plan.schedule[:3]

    sent = plan.experiment("strat", scheduled=first_three)
    check = plan.experiment("qa", validity_only=True)

    assert [c["envelope_id"] for c in sent["cases"]] == [envelope_id(EARLY)]
    assert sent["cases"][0]["messages"] == EARLY["messages"]
    assert sent["lessons"] == [
        {"revision_id": "pat_old@1", "text": "The stored text of pat_old."},
        {"revision_id": "pat_newer@1", "text": "The stored text of pat_newer."},
    ]
    assert sent["schedule"] == [[e, a, g] for e, a, g in first_three if e == envelope_id(EARLY)]
    assert (sent["validity_only"], sent["static_guidance"], sent["arms"]) == (
        False,
        "",
        ["baseline", "scoped_memory"],
    )
    assert (check["validity_only"], check["schedule"]) == (True, [])
    assert [c["envelope_id"] for c in check["cases"]] == [envelope_id(LATE)]


@pytest.mark.parametrize(
    ("request_change", "given_change", "says"),
    [
        ({"experiment_id": "Lesson Check"}, {}, "experiment_id is 3 to 64 of"),
        ({"generations": 0}, {}, f"generations is 1 to {MAX_GENERATIONS}"),
        ({"generations": MAX_GENERATIONS + 1}, {}, f"generations is 1 to {MAX_GENERATIONS}"),
        ({"envelope_ids": ()}, {}, f"envelope_ids names 1 to {MAX_CASES} ids"),
        (
            {"revision_ids": ("pat_old@1", "pat_old@1")},
            {},
            "revision_ids names pat_old@1 more than once",
        ),
        ({}, {"rubric_text": None}, "no held rubric is named lesson.check@1"),
        ({}, {"envelopes": [LATE]}, f"no stored envelope is {envelope_id(EARLY)}"),
        (
            {},
            {"project_id": "other_project"},
            "not this project's envelopes",
        ),
        ({}, {"revisions": [OLD]}, "not this project's lesson revisions: pat_newer@1"),
        (
            {},
            {"revisions": [OLD, _revision("pat_newer", ("obs_a", "obs_b"), "other_project")]},
            "not this project's lesson revisions: pat_newer@1",
        ),
        (
            {},
            {"observations": [BEFORE_BOTH]},
            "pat_newer@1 cites observations the store doesn't hold: obs_b",
        ),
        (
            {},
            {"envelopes": [EARLY, {**LATE, "role": ""}]},
            "envelopes that name no role",
        ),
        (
            {},
            {"envelopes": [EARLY, {**LATE, "agent_id": ""}]},
            f"envelopes that name no agent: {envelope_id(LATE)}",
        ),
        (
            {},
            {"envelopes": [EARLY, {**LATE, "role": "strat"}]},
            "role strat's envelopes were authored by more than one agent (eve, nat): a replay "
            "sends a role's cases to one",
        ),
    ],
)
def test_a_request_that_cant_be_planned_as_asked_is_refused_with_why(
    request_change, given_change, says
):
    with pytest.raises(ReplayPlanRefused, match=says.replace("(", r"\(").replace(")", r"\)")):
        _plan(_request(**request_change), **given_change)


def test_every_defect_of_a_request_is_named_at_once():
    with pytest.raises(ReplayPlanRefused) as refused:
        _plan(
            _request(generations=9, revision_ids=("pat_none@1",)),
            envelopes=[LATE],
            rubric_text=None,
        )

    assert len(refused.value.errors) == 4
    assert [e.split(" ")[0] for e in refused.value.errors] == ["generations", "no", "no", "not"]


def test_a_request_none_of_whose_lessons_any_case_could_have_seen_is_refused():
    """Bug caught: a replay recorded and run that authors only baselines, which an approval could
    then cite as the lesson's check."""
    with pytest.raises(ReplayPlanRefused, match="no case could have been handed any of these"):
        _plan(_request(envelope_ids=(envelope_id(EARLY),), revision_ids=("pat_newer@1",)))
