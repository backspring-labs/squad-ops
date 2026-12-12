"""Tests for PostgresSquadProfile adapter (SIP-0075 §1.5)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from squadops.cycles.models import (
    ActiveProfileDeletionError,
    AgentProfileEntry,
    ProfileNotFoundError,
    ProfileValidationError,
    SquadProfile,
)
from squadops.cycles.profile_utils import ProfileSeeding

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

_AGENTS = (
    AgentProfileEntry(
        agent_id="neo", role="dev", model="qwen2.5:7b", enabled=True, serves_roles=("dev",)
    ),
    AgentProfileEntry(
        agent_id="eve", role="qa", model="qwen2.5:7b", enabled=True, serves_roles=("qa",)
    ),
)


def _make_profile(profile_id: str = "full", name: str = "Full Squad") -> SquadProfile:
    return SquadProfile(
        profile_id=profile_id,
        name=name,
        description="Test profile",
        version=1,
        agents=_AGENTS,
        created_at=NOW,
    )


def _make_row(
    profile_id: str = "full",
    name: str = "Full Squad",
    is_active: bool = False,
    version: int = 1,
) -> MagicMock:
    agents_json = [
        {
            "agent_id": "neo",
            "role": "dev",
            "model": "qwen2.5:7b",
            "enabled": True,
            "config_overrides": {},
            "serves_roles": ["dev"],
        },
        {
            "agent_id": "eve",
            "role": "qa",
            "model": "qwen2.5:7b",
            "enabled": True,
            "config_overrides": {},
            "serves_roles": ["qa"],
        },
    ]

    row = MagicMock()
    row.__getitem__ = lambda self, key: {
        "profile_id": profile_id,
        "name": name,
        "description": "Test profile",
        "version": version,
        "is_active": is_active,
        "agents": agents_json,
        "created_at": NOW,
        "updated_at": NOW,
    }[key]
    return row


@pytest.fixture()
def mock_pool():
    return MagicMock()


@pytest.fixture()
def adapter(mock_pool):
    from adapters.cycles.postgres_squad_profile import PostgresSquadProfile

    return PostgresSquadProfile(pool=mock_pool)


class _FakeTransaction:
    """Fake async context manager for conn.transaction()."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def _setup_conn(mock_pool):
    conn = AsyncMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=_FakeTransaction())
    mock_pool.acquire.return_value = conn
    return conn


class TestListProfiles:
    async def test_returns_profiles(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetch = AsyncMock(return_value=[_make_row()])
        result = await adapter.list_profiles()
        assert len(result) == 1
        assert result[0].profile_id == "full"

    async def test_empty_list(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetch = AsyncMock(return_value=[])
        result = await adapter.list_profiles()
        assert result == []


class TestGetProfile:
    async def test_found(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=_make_row())
        profile = await adapter.get_profile("full")
        assert profile.profile_id == "full"

    async def test_not_found(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)
        with pytest.raises(ProfileNotFoundError):
            await adapter.get_profile("nonexistent")


class TestGetActiveProfile:
    async def test_found(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=_make_row(is_active=True))
        profile = await adapter.get_active_profile()
        assert profile.profile_id == "full"

    async def test_none_active(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)
        with pytest.raises(ProfileNotFoundError):
            await adapter.get_active_profile()


class TestCreateProfile:
    async def test_success(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.execute = AsyncMock()
        profile = _make_profile()
        result = await adapter.create_profile(profile)
        assert result.profile_id == "full"
        conn.execute.assert_awaited_once()

    async def test_duplicate_raises(self, adapter, mock_pool):
        import asyncpg

        conn = _setup_conn(mock_pool)
        conn.execute = AsyncMock(side_effect=asyncpg.UniqueViolationError("dup"))
        with pytest.raises(ProfileValidationError, match="already exists"):
            await adapter.create_profile(_make_profile())


class TestUpdateProfile:
    async def test_updates_version(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(side_effect=[_make_row(), _make_row(version=2)])
        result = await adapter.update_profile("full", name="Updated Name")
        assert result.version == 2

    async def test_not_found(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)
        with pytest.raises(ProfileNotFoundError):
            await adapter.update_profile("nonexistent", name="New Name")


class TestDeleteProfile:
    async def test_success(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        row = MagicMock()
        row.__getitem__ = lambda self, key: {"is_active": False}[key]
        conn.fetchrow = AsyncMock(return_value=row)
        conn.execute = AsyncMock()
        await adapter.delete_profile("full")
        conn.execute.assert_awaited_once()

    async def test_not_found(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)
        with pytest.raises(ProfileNotFoundError):
            await adapter.delete_profile("nonexistent")

    async def test_active_profile_rejected(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        row = MagicMock()
        row.__getitem__ = lambda self, key: {"is_active": True}[key]
        conn.fetchrow = AsyncMock(return_value=row)
        with pytest.raises(ActiveProfileDeletionError):
            await adapter.delete_profile("full")


class TestActivateProfile:
    async def test_atomic_activation(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(side_effect=[_make_row(), _make_row(is_active=True)])
        conn.execute = AsyncMock()

        result = await adapter.activate_profile("full")
        assert result.profile_id == "full"
        conn.execute.assert_awaited_once()

    async def test_not_found(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)
        with pytest.raises(ProfileNotFoundError):
            await adapter.activate_profile("nonexistent")


class TestGetActiveProfileId:
    async def test_with_active(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        row = MagicMock()
        row.__getitem__ = lambda self, key: {"profile_id": "full"}[key]
        conn.fetchrow = AsyncMock(return_value=row)
        result = await adapter.get_active_profile_id()
        assert result == "full"

    async def test_no_active(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)
        result = await adapter.get_active_profile_id()
        assert result is None


class TestSeedProfiles:
    """The seed's branches on a faked connection. What it does to real rows (a file's change
    applied, an operator's edit left) is in
    ``tests/integration/cycles/test_postgres_squad_profile_seed_integration.py`` (#3504)."""

    async def test_seeds_new_profile(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)  # not in the seed log
        conn.execute = AsyncMock()

        result = await adapter.seed_profiles([_make_profile()])

        assert result == ProfileSeeding(seeded=("full",))
        log_insert, profile_insert = (call.args for call in conn.execute.await_args_list)
        # The seed log records the agents the file declared, which a later start compares with.
        assert log_insert[1:] == ("full", adapter._agents_to_dicts(_AGENTS))
        assert profile_insert[1] == "full"

    async def test_a_seeded_profile_deleted_from_the_registry_is_not_seeded_again(
        self, adapter, mock_pool
    ):
        conn = _setup_conn(mock_pool)
        # In the seed log, and no row: deleted on purpose.
        conn.fetchrow = AsyncMock(side_effect=[{"seeded_agents": None}, None])
        conn.execute = AsyncMock()

        result = await adapter.seed_profiles([_make_profile()])

        assert result == ProfileSeeding()
        conn.execute.assert_not_awaited()

    async def test_sets_active_on_seed(self, adapter, mock_pool):
        conn = _setup_conn(mock_pool)
        conn.fetchrow = AsyncMock(return_value=None)  # not in the seed log
        # fetchval: the active profile exists (1), and none is active yet (None).
        conn.fetchval = AsyncMock(side_effect=[1, None])
        conn.execute = AsyncMock()

        result = await adapter.seed_profiles([_make_profile()], active_id="full")

        assert result.seeded == ("full",)
        assert conn.execute.await_args_list[-1].args == (
            "UPDATE squad_profiles SET is_active = TRUE WHERE profile_id = $1",
            "full",
        )
