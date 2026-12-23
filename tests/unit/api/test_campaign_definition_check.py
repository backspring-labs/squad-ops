"""A definition is checked without creating its Campaign (SIP-0109 §24fj, #3549).

Entered at ``POST /api/v1/campaigns/validate``, the route ``squadops campaigns create
--validate-only`` calls, and beside it at ``POST /api/v1/campaigns``, the creation it answers for.
Both run over the development-profile tests' world: Tally is a repository-backed Project,
group_run a sample application.
"""

from __future__ import annotations

import asyncio
import dataclasses

import pytest

from adapters.scenarios.memory_scenario_store import MemoryScenarioStore
from squadops.auth.models import Role
from squadops.projects.models import ProjectLifecycleStatus
from tests.unit.api.test_campaign_development_profile import PROFILE, world  # noqa: F401
from tests.unit.api.test_campaign_repository_creation import _REQUIREMENTS, _goals, _objective
from tests.unit.api.test_campaign_routes import _POLICY, _definition, _identity, _World
from tests.unit.api.test_campaign_scenario_suite import _world as _world_with_a_suite

pytestmark = pytest.mark.auth

CREATE = "/api/v1/campaigns"
CHECK = f"{CREATE}/validate"
_TALLY_POLICY = {**_POLICY, "proposal_profile": "campaign-increment-source"}


def _tally(*, objective: dict | None = None, policy: dict | None = None, **rest) -> dict:
    return _definition(
        project_id="prj-tally",
        objective=objective or _objective(requirements=_REQUIREMENTS),
        policy=policy or _TALLY_POLICY,
        **rest,
    )


def _without(fields: dict, name: str) -> dict:
    return {key: value for key, value in fields.items() if key != name}


#: The seven that an operator's own check passed and SquadOps refused (reported 2026-12-23).
_REPORTED = {
    "no work class": (
        _tally(objective=_without(_objective(requirements=_REQUIREMENTS), "work_class")),
        "objective.work_class is required",
    ),
    "a misspelled bound": (
        _tally(policy={**_without(_TALLY_POLICY, "max_elapsed_s"), "max_elapsd_s": 14400}),
        "policy.max_elapsed_s: Field required; policy.max_elapsd_s: Extra inputs",
    ),
    "a plan gate that does not exist": (
        _tally(policy={**_TALLY_POLICY, "plan_gate": "loose"}),
        "policy.plan_gate: Input should be 'supervised' or 'tier'",
    ),
    "a profile that does not exist": (
        _tally(policy={**_TALLY_POLICY, "proposal_profile": "campaign-incremnt"}),
        "policy.proposal_profile: CRP profile 'campaign-incremnt' not found",
    ),
    "no squad profile": (
        _tally(policy=_without(_TALLY_POLICY, "squad_profile")),
        "policy.squad_profile: Field required",
    ),
    "neither requirements nor a goal set": (
        _tally(objective=_objective()),
        "objective.requirements or objective.goals is required",
    ),
    "another product's goal set": (
        _tally(objective=_objective(goals=_goals(goal_set="group_run"))),
        "is not this Campaign's",
    ),
}
_FURTHER = {
    # Dropped in silence before §24fj: the campaign was created without what it declared.
    "a misspelled optional policy field": (
        _tally(policy={**_TALLY_POLICY, "unattended_resumes": ["launch_blocked"]}),
        "policy.unattended_resumes: Extra inputs",
    ),
    "a misspelled optional objective field": (
        _tally(objective=_objective(goals=_goals(), stop_wen="backlog_done")),
        "objective.stop_wen: Extra inputs",
    ),
    "a class nothing may resume": (
        _tally(policy={**_TALLY_POLICY, "unattended_resume": ["security_finding"]}),
        "not an escalation class",
    ),
    "a script the deploy lacks": (
        _tally(policy={**_TALLY_POLICY, "llm_scripts": ["shelf-gone@0123456789ab"]}),
        "policy.llm_scripts entry 1",
    ),
    "a squad without the profile's skills": (
        _tally(
            policy={
                **_TALLY_POLICY,
                "development_profile": PROFILE,
                "squad_profile": "full-38-tf",
            }
        ),
        "Squad skillset requirements not met",
    ),
    "a digest that is none": (
        _tally(definition={"path": "set-1.yaml", "sha256": "not-a-hash"}),
        "definition.sha256",
    ),
    "a blank reason": (_tally(reason=" "), "reason is required"),
}
_REFUSED = {**_REPORTED, **_FURTHER}


@pytest.mark.parametrize(("definition", "named"), _REFUSED.values(), ids=_REFUSED)
def test_a_definition_the_creation_refuses_is_refused_by_its_check_in_the_same_words(
    world,  # noqa: F811
    definition,
    named,
):
    """Bug caught: a definition the check passes and the creation refuses, so an owner approves
    one that can't run; or one refused in other words, so the reason has to be found again."""
    checked = world.client.post(CHECK, json=definition)
    created = world.client.post(CREATE, json=definition)

    error = checked.json()["detail"]["error"]
    assert (checked.status_code, error["code"]) == (422, "VALIDATION_ERROR")
    assert named in error["message"]
    assert (created.status_code, created.json()) == (422, checked.json())


def test_a_definition_that_passes_is_stored_nowhere_and_created_as_it_was_read(world):  # noqa: F811
    """Bugs caught: the check leaving a draft, a row or an audit record behind; or a reading that
    isn't the campaign's, so a field that was sent and not kept still looks declared."""
    definition = _tally(objective=_objective(goals=_goals(2), stop_when="backlog_done"))

    checked = world.client.post(CHECK, json=definition)

    assert checked.status_code == 200, checked.json()
    assert world.client.get(CREATE, params={"project_id": "prj-tally"}).json() == []
    assert world.audit.events == []
    read = checked.json()
    assert read["objective"]["goals"] == {"goal_set": "prj-tally", "revision": 2}
    # Not in the definition: at the value the campaign would have.
    assert read["policy"]["unattended_resume"] == []
    created = world.client.post(CREATE, json=definition).json()["campaign"]
    assert read == {part: created[part] for part in ("project_id", "objective", "policy")}


def test_the_check_answers_for_an_id_another_creation_holds(world):  # noqa: F811
    """The registry refuses it as it stores, and the check never stores. Bugs caught: a taken id
    passed by the check, or a creation's own repeat refused by it."""
    first = _tally()
    assert world.client.post(CREATE, json=first).status_code == 201
    other = _tally(idempotency_key="create-2")

    refused = world.client.post(CHECK, json=other)

    assert (refused.status_code, refused.json()["detail"]["error"]["code"]) == (
        409,
        "CAMPAIGN_EXISTS",
    )
    assert world.client.post(CREATE, json=other).json() == refused.json()
    assert world.client.post(CHECK, json=first).status_code == 200


def test_a_definition_on_an_archived_project_is_refused_by_its_check(world):  # noqa: F811
    """Refused through the cycle errors' own table, not as a 422. Bug caught: the check reading
    the definition alone, and the Project's state found out at the creation."""
    projects = world.client.app.state.project_registry.projects
    projects["prj-tally"] = dataclasses.replace(
        projects["prj-tally"], lifecycle_status=ProjectLifecycleStatus.ARCHIVED
    )

    checked = world.client.post(CHECK, json=_tally())

    assert (checked.status_code, checked.json()["detail"]["error"]["code"]) == (
        409,
        "PROJECT_NOT_READY",
    )
    assert world.client.post(CREATE, json=_tally()).json() == checked.json()


@pytest.mark.parametrize(("approved", "status"), [(True, 200), (False, 422)])
def test_a_scenario_suite_is_read_and_never_pinned(approved, status):
    """Bugs caught: a draft suite passed by the check, or the check pinning the suite it read, on
    an id no campaign holds."""
    world, store, digest = _world_with_a_suite(approve=approved)  # noqa: F811

    checked = world.client.post(CHECK, json=_definition(scenario_suite=digest))

    assert checked.status_code == status, checked.json()
    assert asyncio.run(store.get_pin("cmp_api000000001")) is None
    if not approved:
        assert checked.json()["detail"]["error"]["code"] == "SUITE_NOT_APPROVED"


@pytest.mark.parametrize(
    "later",
    [
        {"project_id": "prj-unknown"},
        {"policy": {**_TALLY_POLICY, "squad_profile": "no-such-squad"}},
    ],
    ids=["a project the registry doesn't hold", "a squad no launch will find"],
)
def test_what_the_creation_leaves_to_the_start_passes_the_check_too(world, later):  # noqa: F811
    """The edges §24fj states: the start and the launches refuse these (§24cc, §24ed). Bug caught:
    the check refusing what the creation takes, or the statement no longer true."""
    definition = {**_tally(), **later}

    assert world.client.post(CHECK, json=definition).status_code == 200
    assert world.client.post(CREATE, json=definition).status_code == 201


@pytest.mark.parametrize(
    ("role", "status"),
    [
        (Role.ADMIN, 200),
        (Role.CAMPAIGN_SUPERVISOR, 200),
        (Role.CAMPAIGN_TRIAGE, 403),
        (Role.OUTCOME_REVIEWER, 403),
        (Role.OPERATOR, 403),
    ],
)
def test_only_the_seats_that_may_create_a_campaign_may_check_one(role, status):
    """Bug caught: the check open to a seat the creation refuses. Its answers say which suites,
    scripts and goal-set revisions the deploy holds."""
    world = _World().as_(_identity(role, user="x"))  # noqa: F811
    world.client.app.state.scenario_store = MemoryScenarioStore()

    assert world.client.post(CHECK, json=_definition()).status_code == status
