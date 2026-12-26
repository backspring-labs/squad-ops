"""Deploy records in Postgres (#1720), over the runtime's one pool (#577)."""

from __future__ import annotations

import asyncpg

from squadops.cycles.deploy_record import (
    DeployRecord,
    DeployVerification,
    EngineIdentity,
    ModelWeights,
    ProfileVersion,
    ServiceImage,
    VerificationKeyReusedError,
    VerificationResult,
)
from squadops.ports.cycles.deploy_registry import DeployRegistryPort

_COLUMNS = (
    "deploy_id, recorded_at, recorded_by, source_revision, services, models, engine, squad_profiles"
)
_VERIFICATION_COLUMNS = (
    "deploy_id, result, verifier, verifier_role, verified_at, record, idempotency_key, "
    "recorded_by, recorded_at"
)


class PostgresDeployRegistry(DeployRegistryPort):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def record(self, record: DeployRecord) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                f"INSERT INTO deploy_records ({_COLUMNS}) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
                record.deploy_id,
                record.recorded_at,
                record.recorded_by,
                record.source_revision,
                [
                    {"service": s.service, "image_id": s.image_id, "revision": s.revision}
                    for s in record.services
                ],
                [{"model": m.model, "digest": m.digest, "served": m.served} for m in record.models],
                # #3340: the pool's codec encodes the object (never a json.dumps, #3346).
                _engine_document(record.engine),
                # #3504. None stays NULL: a record that doesn't say, never one that says "none".
                None
                if record.squad_profiles is None
                else [
                    {
                        "profile_id": p.profile_id,
                        "version": p.version,
                        "snapshot_ref": p.snapshot_ref,
                    }
                    for p in record.squad_profiles
                ],
            )

    async def latest(self) -> DeployRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_COLUMNS} FROM deploy_records ORDER BY recorded_at DESC LIMIT 1"
            )
        return _row_to_record(row) if row else None

    async def get(self, deploy_id: str) -> DeployRecord | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_COLUMNS} FROM deploy_records WHERE deploy_id = $1", deploy_id
            )
        return _row_to_record(row) if row else None

    async def record_verification(
        self, verification: DeployVerification
    ) -> tuple[DeployVerification, bool]:
        async with self._pool.acquire() as conn:
            # The key's own UNIQUE decides between two at once: the second writes nothing, and reads
            # the first's row, which has committed by then.
            row = await conn.fetchrow(
                f"INSERT INTO deploy_verifications ({_VERIFICATION_COLUMNS}) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (idempotency_key) DO NOTHING "
                f"RETURNING {_VERIFICATION_COLUMNS}",
                verification.deploy_id,
                verification.result.value,
                verification.verifier,
                verification.verifier_role,
                verification.verified_at,
                verification.record,
                verification.idempotency_key,
                verification.recorded_by,
                verification.recorded_at,
            )
            if row is not None:
                return _row_to_verification(row), False
            prior = _row_to_verification(
                await conn.fetchrow(
                    f"SELECT {_VERIFICATION_COLUMNS} FROM deploy_verifications "
                    "WHERE idempotency_key = $1",
                    verification.idempotency_key,
                )
            )
        if not verification.repeats(prior):
            raise VerificationKeyReusedError(verification.idempotency_key)
        return prior, True

    async def latest_verification(self, deploy_id: str) -> DeployVerification | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"SELECT {_VERIFICATION_COLUMNS} FROM deploy_verifications "
                "WHERE deploy_id = $1 ORDER BY seq DESC LIMIT 1",
                deploy_id,
            )
        return _row_to_verification(row) if row else None


def _row_to_record(row: asyncpg.Record) -> DeployRecord:
    return DeployRecord(
        deploy_id=row["deploy_id"],
        recorded_at=row["recorded_at"],
        recorded_by=row["recorded_by"],
        source_revision=row["source_revision"],
        services=tuple(ServiceImage(**s) for s in row["services"]),
        models=tuple(ModelWeights(**m) for m in row["models"]),
        engine=_engine(row["engine"]),
        squad_profiles=None
        if row["squad_profiles"] is None
        else tuple(ProfileVersion(**p) for p in row["squad_profiles"]),
    )


def _row_to_verification(row: asyncpg.Record) -> DeployVerification:
    return DeployVerification(**{**dict(row), "result": VerificationResult(row["result"])})


def _engine_document(engine: EngineIdentity | None) -> dict | None:
    if engine is None:
        return None
    return {
        "engine": engine.engine,
        "image": engine.image,
        "image_id": engine.image_id,
        "command_line": list(engine.command_line),
        "recipe": engine.recipe,
        "recipe_sha256": engine.recipe_sha256,
        "served_ids": list(engine.served_ids),
    }


def _engine(value: object) -> EngineIdentity | None:
    """A record written before #3340 has none."""
    if not isinstance(value, dict):
        return None
    return EngineIdentity(
        engine=value["engine"],
        image=value["image"],
        image_id=value["image_id"],
        command_line=tuple(value["command_line"]),
        recipe=value.get("recipe"),
        recipe_sha256=value.get("recipe_sha256"),
        served_ids=tuple(value.get("served_ids") or ()),
    )
