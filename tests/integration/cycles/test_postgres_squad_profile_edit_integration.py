"""An operator's change to a squad profile, from the HTTP route to real Postgres.

A profile's version names what a cycle's record says it ran on, so two edits must never share one.
The statement that numbers an edit runs in the database, and a mocked connection answers whatever
the test gave it, so only this proves it.
"""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from adapters.cycles.postgres_squad_profile import PostgresSquadProfile
from adapters.persistence.pool import create_pool
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles import profiles as profile_routes
from squadops.cycles.lifecycle import compute_profile_snapshot_hash
from squadops.cycles.models import AgentProfileEntry, SquadProfile
from tests.integration.at_once import at_once
from tests.integration.conftest import integration_postgres_dsn

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB

pytest.importorskip("asyncpg")

_ID = "edited-squad"
_SECOND, _THIRD = "second-squad", "third-squad"
_CREATED = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)


def _pg_available() -> bool:
    import socket

    try:
        with socket.create_connection(("localhost", 5432), timeout=2):
            return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip("Postgres not reachable on localhost:5432", allow_module_level=True)


def _agent(agent_id: str, role: str, model: str = "qwen2.5:7b") -> AgentProfileEntry:
    return AgentProfileEntry(
        agent_id=agent_id, role=role, model=model, enabled=True, serves_roles=(role,)
    )


SQUAD = SquadProfile(
    profile_id=_ID,
    name="Edited Squad",
    description="a profile for the edit's tests",
    version=1,
    agents=(_agent("nat", "strat"), _agent("neo", "dev")),
    created_at=_CREATED,
)


def _agents_body(model: str) -> list[dict]:
    return [
        {"agent_id": a.agent_id, "role": a.role, "model": model, "serves_roles": [a.role]}
        for a in SQUAD.agents
    ]


@pytest_asyncio.fixture
async def deploy():
    """The profile routes over a stored profile. No sign-in is configured: who may edit one is
    ``test_route_scopes``'s question, not this file's."""
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=6)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")

    async def forget() -> None:
        async with pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM squad_profiles WHERE profile_id = ANY($1::text[])",
                [_ID, _SECOND, _THIRD],
            )

    await forget()
    registry = PostgresSquadProfile(pool=pool)
    await registry.create_profile(SQUAD)
    app = FastAPI()
    app.include_router(profile_routes.router)
    register_domain_error_handlers(app)
    app.state.squad_profile = registry
    app.state.config = SimpleNamespace(
        agent=SimpleNamespace(
            instances_file=Path(__file__).parents[3] / "agents" / "instances" / "instances.yaml"
        )
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://runtime") as client:
        yield SimpleNamespace(client=client, registry=registry, pool=pool)
    await forget()
    await pool.close()


async def _waiting_on_a_lock(conn) -> int:
    """Asked outside the holder's transaction, inside which the answer stays the first one."""
    return await conn.fetchval(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
        "AND wait_event_type = 'Lock' AND query LIKE 'UPDATE squad_profiles %'"
    )


async def test_two_edits_made_at_once_are_two_versions_and_keep_each_others_change(deploy):
    """Both edits are held at the row until both have arrived, so the order they run in decides
    nothing. Bugs caught: the version read first and written after, which gives both edits version
    2 and so one name to two squads; and the later edit writing back the field it didn't name,
    which drops the other's change without a word."""
    path = f"/api/v1/squad-profiles/{_ID}"
    async with deploy.pool.acquire() as holder, deploy.pool.acquire() as watcher:
        async with holder.transaction():
            await holder.execute(
                "SELECT 1 FROM squad_profiles WHERE profile_id = $1 FOR UPDATE", _ID
            )
            edits = [
                asyncio.create_task(deploy.client.put(path, json=body))
                for body in ({"name": "Renamed"}, {"agents": _agents_body("qwen2.5:14b")})
            ]
            for _ in range(200):
                if await _waiting_on_a_lock(watcher) == 2:
                    break
                await asyncio.sleep(0.02)
            else:
                pytest.fail("both edits should be waiting for the row")
        answers = [await edit for edit in edits]

    assert sorted(a.json()["version"] for a in answers) == [2, 3]
    held = await deploy.registry.get_profile(_ID)
    assert (held.version, held.name) == (3, "Renamed")
    assert {a.model for a in held.agents} == {"qwen2.5:14b"}


async def test_an_edit_changes_only_what_it_names_and_is_dated(deploy):
    """Bugs caught: a field left out written as empty; an emptied description read as one left
    out, so it can never be cleared; the date of the last change never served, which is how the
    response read since SIP-0075; and the date entering the profile's reference, which would
    make every stored profile a different squad from its file's."""
    path = f"/api/v1/squad-profiles/{_ID}"
    before = (await deploy.client.get(path)).json()

    after = (await deploy.client.put(path, json={"description": ""})).json()

    created = datetime.fromisoformat(before["created_at"])
    assert (created, datetime.fromisoformat(before["updated_at"])) == (_CREATED, _CREATED)
    assert (after["name"], after["description"], after["version"]) == ("Edited Squad", "", 2)
    assert after["agents"] == before["agents"]
    assert datetime.fromisoformat(after["updated_at"]) > created
    assert (await deploy.client.get(path)).json()["updated_at"] == after["updated_at"]

    held = await deploy.registry.get_profile(_ID)
    assert compute_profile_snapshot_hash(held) == compute_profile_snapshot_hash(
        dataclasses.replace(SQUAD, version=2)
    )


async def test_an_edit_of_a_profile_nobody_has_is_not_found_and_creates_none(deploy):
    reply = await deploy.client.put("/api/v1/squad-profiles/no-such-squad", json={"name": "X"})

    body = reply.json()
    code = body.get("detail", body)["error"]["code"]
    assert (reply.status_code, code) == (404, "PROFILE_NOT_FOUND")
    assert "no-such-squad" not in {p.profile_id for p in await deploy.registry.list_profiles()}


@pytest.mark.parametrize(
    "first, second, answers, active",
    [
        (("POST", f"{_SECOND}/activate"), ("POST", f"{_THIRD}/activate"), [200, 200], _THIRD),
        (("POST", f"{_SECOND}/activate"), ("DELETE", _SECOND), [200, 409], _SECOND),
        (("DELETE", _SECOND), ("POST", f"{_SECOND}/activate"), [409, 200], _SECOND),
    ],
    ids=["two activations", "activated, then deleted", "deleted, then activated"],
)
async def test_an_activation_and_another_call_at_once_leave_one_active_squad(
    deploy, first, second, answers, active
):
    """Bugs caught: a delete that read "not active", and then deleted the squad an activation had
    just chosen; and an activation of a squad deleted under it, which had already turned the active
    one off. Each left no active squad, the default that a new cycle's form selects. And a server
    error for the second of two activations."""
    for squad in (_SECOND, _THIRD):
        await deploy.registry.create_profile(dataclasses.replace(SQUAD, profile_id=squad))
    await deploy.registry.activate_profile(_ID)

    given = await at_once(
        deploy.pool,
        "squad_profiles",
        *(
            deploy.client.request(method, f"/api/v1/squad-profiles/{path}")
            for method, path in (first, second)
        ),
    )

    assert [getattr(answer, "status_code", answer) for answer in given] == answers
    assert await deploy.registry.get_active_profile_id() == active
