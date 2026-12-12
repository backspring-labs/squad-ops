"""#3504 against real Postgres: a seeded squad profile follows its config file until an operator
edits it in the registry.

The decision is ``profile_utils.file_change``, unit-tested. Only this proves the adapter around
it: that migration 1053's column takes and gives back the agents a profile was seeded with, that
the stored agents compare equal to the file's after their JSONB round trip (a difference there
would read every profile as edited, and no change would ever be applied), and that an applied
change is a new version of the row a cycle reads.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio

from adapters.cycles.config_squad_profile import ConfigSquadProfile
from adapters.cycles.postgres_squad_profile import PostgresSquadProfile
from adapters.persistence.pool import create_pool
from squadops.cycles.models import AgentProfileEntry, SquadProfile
from squadops.cycles.profile_utils import ProfileSeeding
from tests.integration.conftest import integration_postgres_dsn

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB

asyncpg = pytest.importorskip("asyncpg")


def _pg_available() -> bool:
    import socket

    try:
        with socket.create_connection(("localhost", 5432), timeout=2):
            return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip("Postgres not reachable on localhost:5432", allow_module_level=True)

_NOW = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
_ID = "seed-follow-squad"


def _agent(agent_id: str, role: str, **overrides) -> AgentProfileEntry:
    return AgentProfileEntry(
        agent_id=agent_id,
        role=role,
        model="qwen2.5:7b",
        enabled=True,
        config_overrides=overrides,
        serves_roles=(role,),
    )


#: The file as first merged, and after a merged change to one agent's output budget.
FILE = SquadProfile(
    profile_id=_ID,
    name="Seed Follow Squad",
    description="a profile for the seed's tests",
    version=1,
    agents=(_agent("nat", "strat", max_completion_tokens=4000), _agent("neo", "dev")),
    created_at=_NOW,
)
CHANGED = dataclasses.replace(
    FILE, agents=(_agent("nat", "strat", max_completion_tokens=9000), _agent("neo", "dev"))
)


@pytest_asyncio.fixture
async def registry():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=4)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM squad_profiles WHERE profile_id = $1", _ID)
        await conn.execute("DELETE FROM squad_profiles_seed_log WHERE profile_id = $1", _ID)
    adapter = PostgresSquadProfile(pool=pool)
    yield adapter
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM squad_profiles WHERE profile_id = $1", _ID)
        await conn.execute("DELETE FROM squad_profiles_seed_log WHERE profile_id = $1", _ID)
    await pool.close()


def _budget(profile: SquadProfile) -> int:
    [nat] = [a for a in profile.agents if a.agent_id == "nat"]
    return nat.config_overrides["max_completion_tokens"]


async def test_a_merged_change_to_a_seeded_profile_is_applied_as_a_new_version(registry):
    """The issue's case: the file's budget changed after the registry seeded the profile. Bugs
    caught: the change skipped because the id is in the seed log (the defect); the stored agents
    reading as edited after their JSONB round trip, so nothing is ever applied; the change
    applied again at every later start, running the version up."""
    assert await registry.seed_profiles([FILE]) == ProfileSeeding(seeded=(_ID,))
    assert await registry.seed_profiles([FILE]) == ProfileSeeding()

    assert await registry.seed_profiles([CHANGED]) == ProfileSeeding(applied=(_ID,))

    held = await registry.get_profile(_ID)
    assert (held.version, _budget(held)) == (2, 9000)
    assert await registry.seed_profiles([CHANGED]) == ProfileSeeding()
    assert (await registry.get_profile(_ID)).version == 2


async def test_a_profile_an_operator_edited_is_left_and_named_until_it_matches_the_file(registry):
    """The registry is what an operator may edit on purpose. Bugs caught: a start overwriting an
    operator's edit with the file's; a left profile not named, so nobody learns the file's change
    didn't land; a profile brought back into step by hand staying frozen for good."""
    await registry.seed_profiles([FILE])
    edited = (_agent("nat", "strat", max_completion_tokens=6000), _agent("neo", "dev"))
    await registry.update_profile(_ID, agents=edited)

    left = await registry.seed_profiles([CHANGED])

    assert left == ProfileSeeding(left={_ID: ("nat.config_overrides",)})
    held = await registry.get_profile(_ID)
    assert (held.version, _budget(held)) == (2, 6000)

    # The operator sends the file's agents (`squadops squad-profiles update`): in step again, and
    # the next merged change is applied.
    await registry.update_profile(_ID, agents=CHANGED.agents)
    assert await registry.seed_profiles([CHANGED]) == ProfileSeeding()
    later = dataclasses.replace(
        FILE, agents=(_agent("nat", "strat", max_completion_tokens=12000), _agent("neo", "dev"))
    )
    assert await registry.seed_profiles([later]) == ProfileSeeding(applied=(_ID,))
    assert _budget(await registry.get_profile(_ID)) == 12000


async def test_a_profile_seeded_before_the_record_is_left_while_it_differs(registry):
    """A deploy that seeded before migration 1053 has no record of what the file said, so nothing
    says whether a difference is an operator's edit. Bugs caught: the file applied over what may
    be an edit; an agreeing profile never getting its record, so no later change is applied."""
    await registry.seed_profiles([FILE])
    async with registry._pool.acquire() as conn:
        await conn.execute(
            "UPDATE squad_profiles_seed_log SET seeded_agents = NULL WHERE profile_id = $1", _ID
        )

    assert await registry.seed_profiles([CHANGED]) == ProfileSeeding(
        left={_ID: ("nat.config_overrides",)}
    )
    assert _budget(await registry.get_profile(_ID)) == 4000

    # A start that finds them agreeing records the file's agents, and then a change is applied.
    assert await registry.seed_profiles([FILE]) == ProfileSeeding()
    assert await registry.seed_profiles([CHANGED]) == ProfileSeeding(applied=(_ID,))


async def test_a_profile_deleted_from_the_registry_stays_deleted(registry):
    """The seed log's first purpose (migration 003). Bug caught: the new path re-creating, or
    failing on, a profile an operator deleted."""
    await registry.seed_profiles([FILE])
    await registry.delete_profile(_ID)

    assert await registry.seed_profiles([CHANGED]) == ProfileSeeding()
    assert _ID not in {p.profile_id for p in await registry.list_profiles()}


async def test_every_profile_the_config_file_declares_seeds_and_reads_in_step(registry):
    """The real file through the real loader, as the runtime's start passes it. Bug caught: a
    field of a real profile (a skillset, a reasoning level) that doesn't survive the round trip,
    so a deploy's second start reports its own profiles as edited."""
    declared = [
        dataclasses.replace(p, profile_id=f"{_ID}-{i}")
        for i, p in enumerate(await ConfigSquadProfile().list_profiles())
    ]
    ids = tuple(p.profile_id for p in declared)
    try:
        assert await registry.seed_profiles(declared) == ProfileSeeding(seeded=ids)
        assert await registry.seed_profiles(declared) == ProfileSeeding()
    finally:
        async with registry._pool.acquire() as conn:
            await conn.execute("DELETE FROM squad_profiles WHERE profile_id = ANY($1)", list(ids))
            await conn.execute(
                "DELETE FROM squad_profiles_seed_log WHERE profile_id = ANY($1)", list(ids)
            )
