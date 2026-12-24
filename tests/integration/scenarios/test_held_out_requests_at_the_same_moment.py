"""Held-out requests that arrive at the same moment, from the routes to real Postgres (#3535; the
held-out design's §5, item 7).

Two runtimes over one database stand in for the two requests, so each carries its own identity.
"""

from __future__ import annotations

import asyncio

import pytest

from adapters.scenarios.postgres_scenario_store import PostgresScenarioStore
from squadops.auth.models import Role
from tests.integration.scenarios.test_postgres_scenario_store_integration import store  # noqa: F401
from tests.unit.api.test_scenario_play_evaluation_routes import (
    CAMPAIGN,
    EARLIER,
    INCREMENT,
    ONE,
    PROJECT,
    SETS,
    World,
    scenario,
)

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

OTHER = scenario("s-9", "quiet harbours")
ADMITTED, RUNNING, PROTECTED = "admitted", "EVALUATION_RUNNING", "SET_PROTECTED"


class _StillPlaying(PostgresScenarioStore):
    async def end_play_evaluation(self, evaluation_id, ended_at):
        """What was admitted goes on for as long as the test does."""


@pytest.fixture
async def runtimes(store):  # noqa: F811
    _, pool = store
    shared, worlds = _StillPlaying(pool=pool), (World(), World())
    for world in worlds:
        world.store = world.app.state.scenario_store = shared
        world.restart()
    yield pool, *worlds
    for world in worlds:
        await world.service.stop()


async def _at_once(pool, *requests) -> list[str]:
    """What each request was answered, the first of them being the first to reach its write.

    The tables can be read and not written until every request waits, so none has seen another's
    write, however much it had read by then."""
    waiting = (
        "SELECT count(*) FROM pg_locks WHERE NOT granted AND database = "
        "(SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    asked: list[asyncio.Task] = []
    async with asyncio.timeout(30):
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "LOCK TABLE scenario_play_evaluations, scenario_play_approvals IN SHARE MODE"
            )
            for request in requests:
                asked.append(asyncio.create_task(request))
                while await conn.fetchval(waiting) < len(asked):
                    await asyncio.sleep(0.005)
        answers = await asyncio.gather(*asked)
    return [
        ADMITTED if a.status_code == 201 else a.json()["detail"]["error"]["code"] for a in answers
    ]


@pytest.mark.parametrize("what", ["two trials", "one increment's play, twice"])
async def test_of_two_evaluations_at_once_one_is_admitted(runtimes, what):
    """Bug caught: both admitted on the count each had read, so two evaluations of a Project run
    side by side, and an increment's one play is used twice."""
    pool, here, there = runtimes
    if what == "two trials":
        mine, theirs = await here.registered(ONE), await there.registered(OTHER)
        asked = here.ask(mine, ONE, commit=EARLIER), there.ask(theirs, OTHER, commit=EARLIER)
    else:
        digest = await here.approved(ONE)
        counted = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT}
        asked = here.ask(digest, ONE, **counted), there.ask(digest, ONE, **counted)

    assert await _at_once(pool, *asked) == [ADMITTED, RUNNING]
    assert len(await here.store.play_evaluations(PROJECT)) == 1


@pytest.mark.parametrize("first", ["the trial", "the approval"])
async def test_a_trial_and_an_approval_at_once_never_both_stand(runtimes, first):
    """Bug caught: a trial admitted before the approval and recorded after it, which plays the set
    in the period that the approval protects."""
    pool, reviewers, owners = runtimes
    digest = await reviewers.registered(ONE)
    trial = reviewers.ask(digest, ONE, commit=EARLIER)
    body = {"campaign_id": CAMPAIGN, "exercise": "the exercise"}
    approval = owners.call("POST", f"{SETS}/{digest}/approvals", Role.ADMIN, body=body)

    if first == "the trial":
        assert await _at_once(pool, trial, approval) == [ADMITTED, RUNNING]
    else:
        assert await _at_once(pool, approval, trial) == [ADMITTED, PROTECTED]
    stands = (
        await owners.store.play_evaluations(PROJECT),
        await owners.store.play_approvals(PROJECT),
    )
    assert [len(rows) for rows in stands] == ([1, 0] if first == "the trial" else [0, 1])
