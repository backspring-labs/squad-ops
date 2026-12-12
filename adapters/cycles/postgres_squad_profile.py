"""Postgres-backed squad profile adapter (SIP-0075).

Implements SquadProfilePort with durable persistence via asyncpg.
Replaces ConfigSquadProfile for production use with full CRUD support.
"""

from __future__ import annotations

import dataclasses
import logging

import asyncpg

from squadops.cycles.lifecycle import compute_profile_snapshot_hash
from squadops.cycles.models import (
    ActiveProfileDeletionError,
    AgentProfileEntry,
    ProfileNotFoundError,
    ProfileValidationError,
    SquadProfile,
)
from squadops.cycles.profile_utils import (
    FileChange,
    ProfileSeeding,
    declared_skillsets,
    file_change,
    profile_differences,
)
from squadops.ports.cycles.squad_profile import SquadProfilePort

logger = logging.getLogger(__name__)


def _require_serves_roles(profile_id: str, agent: dict) -> tuple[str, ...]:
    """The stored agent's declared served roles, refused when an enabled agent has none.

    SIP-0108 §10i item 1. Rows seeded before 1.8.1 carry no key and are backfilled by
    ``infra/migrations/1510_squad_profile_serves_roles.sql``, which the runtime API applies at
    start-up — so a row reaching here without one means the migration did not run, which is a
    deployment fault to read rather than a shape to interpret.
    """
    declared = tuple(agent.get("serves_roles") or ())
    if declared or not agent.get("enabled", True):
        return declared
    raise ValueError(
        f"squad profile {profile_id!r}: stored agent {agent.get('agent_id')!r} has no "
        "`serves_roles`. Migration 1510_squad_profile_serves_roles.sql backfills it from "
        "`role`; the runtime API applies migrations at start-up."
    )


class PostgresSquadProfile(SquadProfilePort):
    """Postgres-backed SquadProfilePort implementation."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    # --- Read ---

    async def list_profiles(self) -> list[SquadProfile]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM squad_profiles ORDER BY created_at ASC")
        return [self._row_to_profile(row) for row in rows]

    async def get_profile(self, profile_id: str) -> SquadProfile:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM squad_profiles WHERE profile_id = $1", profile_id
            )
        if row is None:
            raise ProfileNotFoundError(f"Squad profile not found: {profile_id}")
        return self._row_to_profile(row)

    async def get_active_profile(self) -> SquadProfile:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM squad_profiles WHERE is_active = TRUE")
        if row is None:
            raise ProfileNotFoundError("No active squad profile configured")
        return self._row_to_profile(row)

    async def set_active_profile(self, profile_id: str) -> None:
        await self.activate_profile(profile_id)

    async def resolve_snapshot(self, profile_id: str) -> tuple[SquadProfile, str]:
        profile = await self.get_profile(profile_id)
        snapshot_hash = compute_profile_snapshot_hash(profile)
        return profile, snapshot_hash

    # --- CRUD ---

    async def create_profile(self, profile: SquadProfile) -> SquadProfile:
        agents_json = self._agents_to_dicts(profile.agents)
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO squad_profiles "
                    "(profile_id, name, description, version, is_active, agents, "
                    "created_at, updated_at) "
                    "VALUES ($1, $2, $3, $4, FALSE, $5, $6, $6)",
                    profile.profile_id,
                    profile.name,
                    profile.description,
                    profile.version,
                    agents_json,
                    profile.created_at,
                )
        except asyncpg.UniqueViolationError as err:
            raise ProfileValidationError(f"Profile already exists: {profile.profile_id}") from err
        return profile

    async def update_profile(
        self,
        profile_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        agents: tuple | None = None,
    ) -> SquadProfile:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM squad_profiles WHERE profile_id = $1", profile_id
            )
            if row is None:
                raise ProfileNotFoundError(f"Squad profile not found: {profile_id}")

            new_name = name if name is not None else row["name"]
            new_desc = description if description is not None else row["description"]
            new_agents = self._agents_to_dicts(agents) if agents is not None else row["agents"]
            new_version = row["version"] + 1

            updated_row = await conn.fetchrow(
                "UPDATE squad_profiles "
                "SET name = $2, description = $3, agents = $4, "
                "version = $5, updated_at = NOW() "
                "WHERE profile_id = $1 "
                "RETURNING *",
                profile_id,
                new_name,
                new_desc,
                new_agents,
                new_version,
            )
        return self._row_to_profile(updated_row)

    async def delete_profile(self, profile_id: str) -> None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT is_active FROM squad_profiles WHERE profile_id = $1",
                profile_id,
            )
            if row is None:
                raise ProfileNotFoundError(f"Squad profile not found: {profile_id}")
            if row["is_active"]:
                raise ActiveProfileDeletionError(f"Cannot delete active profile: {profile_id}")
            await conn.execute("DELETE FROM squad_profiles WHERE profile_id = $1", profile_id)

    async def activate_profile(self, profile_id: str) -> SquadProfile:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    "SELECT * FROM squad_profiles WHERE profile_id = $1", profile_id
                )
                if row is None:
                    raise ProfileNotFoundError(f"Squad profile not found: {profile_id}")
                await conn.execute(
                    "UPDATE squad_profiles SET is_active = FALSE WHERE is_active = TRUE"
                )
                updated_row = await conn.fetchrow(
                    "UPDATE squad_profiles SET is_active = TRUE WHERE profile_id = $1 RETURNING *",
                    profile_id,
                )
        return self._row_to_profile(updated_row)

    async def get_active_profile_id(self) -> str | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT profile_id FROM squad_profiles WHERE is_active = TRUE"
            )
        return row["profile_id"] if row else None

    async def seed_profiles(
        self, profiles: list[SquadProfile], active_id: str | None = None
    ) -> ProfileSeeding:
        seeded: list[str] = []
        applied: list[str] = []
        left: dict[str, tuple[str, ...]] = {}
        async with self._pool.acquire() as conn:
            for profile in profiles:
                async with conn.transaction():
                    log = await conn.fetchrow(
                        "SELECT seeded_agents FROM squad_profiles_seed_log "
                        "WHERE profile_id = $1 FOR UPDATE",
                        profile.profile_id,
                    )
                    if log is not None:
                        # #3504: seeded on an earlier start. The file may have changed since.
                        outcome, differences = await self._follow_file(
                            conn, profile, log["seeded_agents"]
                        )
                        if outcome is FileChange.APPLIED:
                            applied.append(profile.profile_id)
                            logger.info(
                                "Squad profile %s: the config file's change applied (%s)",
                                profile.profile_id,
                                ", ".join(differences),
                            )
                        elif differences:
                            left[profile.profile_id] = differences
                        continue
                    await conn.execute(
                        "INSERT INTO squad_profiles_seed_log (profile_id, seeded_agents) "
                        "VALUES ($1, $2) ON CONFLICT DO NOTHING",
                        profile.profile_id,
                        self._agents_to_dicts(profile.agents),
                    )
                    await conn.execute(
                        "INSERT INTO squad_profiles "
                        "(profile_id, name, description, version, is_active, agents, "
                        "created_at, updated_at) "
                        "VALUES ($1, $2, $3, $4, FALSE, $5, $6, $6) "
                        "ON CONFLICT DO NOTHING",
                        profile.profile_id,
                        profile.name,
                        profile.description,
                        profile.version,
                        self._agents_to_dicts(profile.agents),
                        profile.created_at,
                    )
                    seeded.append(profile.profile_id)
                    logger.info("Seeded squad profile: %s", profile.profile_id)

            if active_id and seeded:
                exists = await conn.fetchval(
                    "SELECT 1 FROM squad_profiles WHERE profile_id = $1", active_id
                )
                if exists:
                    current_active = await conn.fetchval(
                        "SELECT profile_id FROM squad_profiles WHERE is_active = TRUE"
                    )
                    if current_active is None:
                        await conn.execute(
                            "UPDATE squad_profiles SET is_active = TRUE WHERE profile_id = $1",
                            active_id,
                        )
                        logger.info("Set active profile from seed: %s", active_id)

        return ProfileSeeding(tuple(seeded), tuple(applied), left)

    async def _follow_file(
        self, conn: asyncpg.Connection, declared: SquadProfile, seeded_agents: list[dict] | None
    ) -> tuple[FileChange, tuple[str, ...]]:
        """One seeded profile against its config file (#3504, ``profile_utils.file_change``):
        the file's change applied to a profile nobody edited in the registry, as a new version,
        and an edited one left. Returns what was done and where the registered agents differed
        from the file's. A profile deleted from the registry on purpose stays deleted."""
        row = await conn.fetchrow(
            "SELECT * FROM squad_profiles WHERE profile_id = $1 FOR UPDATE", declared.profile_id
        )
        if row is None:
            return FileChange.IN_STEP, ()
        registered = self._row_to_profile(row)
        as_seeded = (
            dataclasses.replace(
                registered, agents=self._agents_from_dicts(declared.profile_id, seeded_agents)
            )
            if seeded_agents is not None
            else None
        )
        outcome = file_change(registered, declared, as_seeded)
        differences = profile_differences(registered, declared)
        if outcome in (FileChange.LEFT_EDITED, FileChange.LEFT_UNRECORDED):
            return outcome, differences
        if outcome is FileChange.APPLIED:
            await conn.execute(
                "UPDATE squad_profiles SET agents = $2, version = version + 1, "
                "updated_at = NOW() WHERE profile_id = $1",
                declared.profile_id,
                self._agents_to_dicts(declared.agents),
            )
        # In step, or just brought into step: the file's agents are what the registry last took.
        await conn.execute(
            "UPDATE squad_profiles_seed_log SET seeded_agents = $2 WHERE profile_id = $1",
            declared.profile_id,
            self._agents_to_dicts(declared.agents),
        )
        return outcome, differences

    # --- Helpers ---

    @staticmethod
    def _agents_to_dicts(agents: tuple[AgentProfileEntry, ...]) -> list[dict]:
        """Serialize AgentProfileEntry tuples to list of dicts for JSONB."""
        return [
            {
                "agent_id": a.agent_id,
                "role": a.role,
                "model": a.model,
                "enabled": a.enabled,
                "config_overrides": a.config_overrides,
                "serves_roles": list(a.serves_roles),
                # SIP-0116 Q57: absent when empty, as the snapshot hash reads it.
                **({"skillsets": list(a.skillsets)} if a.skillsets else {}),
            }
            for a in agents
        ]

    @staticmethod
    def _agents_from_dicts(profile_id: str, agents: list[dict]) -> tuple[AgentProfileEntry, ...]:
        """A stored agents list as entries: a profile's row, or the seed log's record of it."""
        return tuple(
            AgentProfileEntry(
                agent_id=a["agent_id"],
                role=a["role"],
                model=a["model"],
                enabled=a.get("enabled", True),
                config_overrides=a.get("config_overrides", {}),
                serves_roles=_require_serves_roles(profile_id, a),
                skillsets=declared_skillsets(profile_id, a),
            )
            for a in agents
        )

    def _row_to_profile(self, row: asyncpg.Record) -> SquadProfile:
        """Reconstruct SquadProfile from asyncpg Record."""
        return SquadProfile(
            profile_id=row["profile_id"],
            name=row["name"],
            description=row["description"],
            version=row["version"],
            agents=self._agents_from_dicts(row["profile_id"], row["agents"]),
            created_at=row["created_at"],
        )
