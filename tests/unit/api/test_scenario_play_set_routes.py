"""``/api/v1/scenario-play-sets`` (SIP-0113 §10ai; #3535): who registers a held-out play set, who
approves it, and how long it stays protected. Entered at the routes with each identity's token."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.scenarios.memory_scenario_store import MemoryScenarioStore
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.scenario_play_sets import router
from squadops.auth.models import ROLE_SCOPES, Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.models import CampaignNotFoundError, CampaignOutcome, CampaignState
from squadops.cycles.models import ProjectNotFoundError
from squadops.scenarios.play_sets import play_set, play_set_of, protecting
from tests.unit.campaigns.builders import campaign

pytestmark = pytest.mark.auth

SETS = "/api/v1/scenario-play-sets"
CAMPAIGN = "cmp_exercise0001"
D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
BODY = {"project_id": "prj-one", "scenarios": {"s-2": D2, "s-1": D1}}


class _Campaigns:
    def __init__(self) -> None:
        self.held = {
            CAMPAIGN: campaign(CAMPAIGN, project_id="prj-one"),
            "cmp_another00001": campaign("cmp_another00001", project_id="prj-two"),
        }

    async def get_campaign(self, campaign_id):
        if campaign_id not in self.held:
            raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
        return self.held[campaign_id]

    def end(self) -> None:
        self.held[CAMPAIGN] = replace(
            self.held[CAMPAIGN], state=CampaignState.COMPLETED, outcome=CampaignOutcome.SUCCESS
        )


class _Projects:
    async def get_project(self, project_id):
        if project_id not in ("prj-one", "prj-two"):
            raise ProjectNotFoundError(f"Project not found: {project_id}")


class _World:
    def __init__(self) -> None:
        self.store, self.campaigns = MemoryScenarioStore(), _Campaigns()
        self.identity: Identity | None = None
        world, app = self, FastAPI()

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                request.state.identity = world.identity
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(router)
        register_domain_error_handlers(app)
        app.state.scenario_store = self.store
        app.state.authz_port = KeycloakAuthzAdapter()
        app.state.campaign_registry, app.state.project_registry = self.campaigns, _Projects()
        self.client = TestClient(app)

    def as_(self, *roles: str) -> TestClient:
        name = roles[0]
        scopes = tuple(sorted(scopes_for_roles(roles)))
        self.identity = Identity(name, name, roles, scopes, IdentityType.SERVICE)
        return self.client

    def registered(self) -> str:
        return self.as_(Role.OUTCOME_REVIEWER).post(SETS, json=BODY).json()["digest"]

    def approve(self, digest: str, **body) -> object:
        asked = {"campaign_id": CAMPAIGN, "exercise": "the exercise"} | body
        return self.as_(Role.ADMIN).post(f"{SETS}/{digest}/approvals", json=asked)

    def protected(self) -> list[str]:
        return [a.campaign_id for a in asyncio.run(protecting(self.store, "prj-one"))]


def _code(response) -> str:
    body = response.json()
    return body.get("detail", body)["error"]["code"]


def test_a_set_is_registered_by_the_reviewer_approved_by_the_owner_and_protected_until_ruled():
    """The whole life of a set. Bug caught: a set the reviewer approves for itself, or one freed
    while its Campaign still runs, after which a standalone play could learn what it asks."""
    w = _World()
    registered = w.as_(Role.OUTCOME_REVIEWER).post(SETS, json=BODY)
    digest = registered.json()["digest"]
    self_approved = w.client.post(
        f"{SETS}/{digest}/approvals", json={"campaign_id": CAMPAIGN, "exercise": "the exercise"}
    )
    before = w.protected()
    approved = w.approve(digest)
    ruling = f"{SETS}/{digest}/approvals/{CAMPAIGN}/ruling"
    early = w.client.post(ruling)
    during = w.protected()
    w.campaigns.end()
    by_reviewer = w.as_(Role.OUTCOME_REVIEWER).post(ruling)
    ruled = w.as_(Role.ADMIN).post(ruling)

    assert (registered.status_code, registered.json()["scenarios"]) == (201, {"s-1": D1, "s-2": D2})
    assert digest == play_set("prj-one", BODY["scenarios"]).digest
    assert (self_approved.status_code, before) == (403, [])
    assert approved.status_code == 201
    assert {k: approved.json()[k] for k in ("plays_per_increment", "repeats", "machine_plays")} == {
        "plays_per_increment": 1,
        "repeats": 1,
        "machine_plays": 3,
    }
    assert (early.status_code, _code(early), during) == (409, "CAMPAIGN_RUNNING", [CAMPAIGN])
    assert by_reviewer.status_code == 403
    assert (ruled.json()["ruled_by"], ruled.json()["protected"], w.protected()) == (
        Role.ADMIN,
        False,
        [],
    )
    [shown] = w.as_(Role.OUTCOME_REVIEWER).get(SETS, params={"project_id": "prj-one"}).json()
    assert [a["campaign_id"] for a in shown["approvals"]] == [CAMPAIGN]


def test_a_campaign_has_one_set_and_a_retried_approval_is_the_first_ones():
    """Bug caught: a second set approved for the same Campaign, which brings a second round of
    plays; or a retried approval that moves the time protection began."""
    w = _World()
    digest = w.registered()
    other = w.as_(Role.OUTCOME_REVIEWER).post(SETS, json=BODY | {"scenarios": {"s-1": D2}}).json()
    first, again = w.approve(digest), w.approve(digest)

    second = w.approve(other["digest"])
    renamed = w.approve(digest, exercise="another exercise")

    assert again.json() == first.json()
    assert [(r.status_code, _code(r)) for r in (second, renamed)] == [
        (409, "CAMPAIGN_HAS_A_PLAY_SET")
    ] * 2


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"campaign_id": "cmp_another00001"}, 409, "PLAY_SET_OF_ANOTHER_PROJECT"),
        ({"campaign_id": "cmp_nothing00000"}, 404, "CAMPAIGN_NOT_FOUND"),
        ({"exercise": ""}, 422, None),
    ],
    ids=["another-projects", "no-such-campaign", "no-exercise"],
)
def test_an_approval_that_names_the_wrong_thing_protects_nothing(body, status, code):
    w = _World()
    refused = w.approve(w.registered(), **body)

    assert refused.status_code == status
    assert code is None or _code(refused) == code
    assert w.protected() == []


def test_a_set_is_not_approved_for_a_campaign_that_has_ended_or_when_nothing_is_registered():
    """Bug caught: a set approved after the work it judges, once its results could be known."""
    w = _World()
    digest = w.registered()
    missing = w.approve("0" * 64)
    w.campaigns.end()
    late = w.approve(digest)

    assert (missing.status_code, _code(missing)) == (404, "PLAY_SET_NOT_FOUND")
    assert (late.status_code, _code(late)) == (409, "CAMPAIGN_ENDED")


@pytest.mark.parametrize(
    "role", sorted(set(ROLE_SCOPES) - {Role.ADMIN, Role.OUTCOME_REVIEWER, Role.VIEWER})
)
def test_no_role_that_builds_or_triages_sees_that_a_set_exists(role):
    """Bug caught: a set's scenario ids or its Campaign read by a role whose work it judges, with
    its own token or beside the reviewer's."""
    w = _World()
    digest = w.registered()
    client = w.as_(role)
    answers = [client.get(SETS), client.get(f"{SETS}/{digest}"), client.post(SETS, json=BODY)]

    assert [a.status_code for a in answers] == [403, 403, 403]
    assert not any("s-1" in a.text for a in answers)
    if role != Role.CAMPAIGN_TRIAGE:
        both = w.as_(role, Role.OUTCOME_REVIEWER).get(f"{SETS}/{digest}")
        assert (both.status_code, _code(both)) == (403, "REVIEWER_ALSO_IMPLEMENTS")


@pytest.mark.parametrize(
    ("scenarios", "says"),
    [
        ({}, "1 to 64 scenarios"),
        ({"s-1": "1" * 64}, "scenario 1: a digest"),
        ({"s-1": D1, "press the red lever": D2}, "scenario 2: an id"),
        ({"s-1": D1, "red-lever": D2}, "scenario 2: an id"),
        ({"7.lever_2": D1}, "scenario 1: an id"),
        ({"s-1": D1, "LEVER": D2}, "scenario 2: an id"),
        ({f"s-{n}": D1 for n in range(65)}, "this has 65"),
    ],
    ids=[
        "none",
        "a-bare-digest",
        "an-id-that-is-a-sentence",
        "an-id-that-is-words",
        "a-word-among-numbers",
        "a-word-in-capitals",
        "too-many",
    ],
)
def test_a_set_that_cant_be_read_is_refused_without_repeating_it(scenarios, says):
    """Bug caught: an id that says what its scenario checks stored, listed and logged (#3662)."""
    w = _World()
    refused = w.as_(Role.OUTCOME_REVIEWER).post(SETS, json=BODY | {"scenarios": scenarios})

    assert (refused.status_code, _code(refused)) == (422, "PLAY_SET_INVALID")
    assert says in refused.text and "lever" not in refused.text.lower()
    unknown = w.client.post(SETS, json=BODY | {"project_id": "prj-none"})
    assert (unknown.status_code, _code(unknown)) == (404, "PROJECT_NOT_FOUND")
    assert w.client.get(SETS).json() == []


@pytest.mark.parametrize("code", ["1", "s-01", "hc-07", "2.3", "h2_07", "A1b2"])
def test_a_code_is_an_id(code):
    """Bug caught: a rule against words that also refuses the numbers it asks for."""
    assert play_set("prj-one", {code: D1}).scenarios == ((code, D1),)


def test_a_set_computed_from_the_scenarios_is_the_one_a_play_checks_them_by():
    """The owner approves from the files. Bug caught: a digest of the file's own text, which differs
    with its spacing and key order, so what the owner read is never the set registered."""
    from squadops.remote_execution.scenario import canonical_text, scenario_digest

    one = {"scenario_id": "s-1", "steps": [{"wait": 1.5}], "reader": "r"}
    reordered = dict(reversed(one.items()))
    changed = one | {"steps": [{"wait": 1.6}]}

    assert play_set_of("prj-one", [reordered]) == play_set_of("prj-one", [one])
    assert play_set_of("prj-one", [one]).scenarios == (
        ("s-1", scenario_digest(canonical_text(one))),
    )
    assert play_set_of("prj-one", [changed]).digest != play_set_of("prj-one", [one]).digest
    assert play_set_of("prj-two", [one]).digest != play_set_of("prj-one", [one]).digest
