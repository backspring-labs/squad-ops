"""#1720 against real Postgres: migration 1050's table takes a deploy record and gives it back, and
2306's takes its verifications (#3532).

The unit tests run the memory twin; only this proves the adapter's column list, the JSONB round
trip of the services and models, the newest-first read and the write-once key agree with the
table the migration creates.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pytest
import pytest_asyncio

from adapters.cycles.postgres_deploy_registry import PostgresDeployRegistry
from adapters.persistence.pool import create_pool
from squadops.cycles.deploy_record import (
    DeployRecord,
    DeployVerification,
    ModelWeights,
    ServiceImage,
    VerificationKeyReusedError,
    VerificationResult,
)
from tests.integration.at_once import at_once
from tests.integration.conftest import integration_postgres_dsn

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB

asyncpg = pytest.importorskip("asyncpg")


def _pg_available() -> bool:
    import socket

    url = urlparse(POSTGRES_URL)
    try:
        with socket.create_connection((url.hostname or "localhost", url.port or 5432), timeout=2):
            return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip("Postgres not reachable at the integration DSN", allow_module_level=True)

_NOW = datetime(2026, 9, 29, 23, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def registry():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=4)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE TABLE deploy_records, deploy_verifications")
    yield PostgresDeployRegistry(pool=pool)
    await pool.close()


def _record(deploy_id: str, hours: int) -> DeployRecord:
    return DeployRecord(
        deploy_id=deploy_id,
        recorded_at=_NOW + timedelta(hours=hours),
        recorded_by="rebuild_and_deploy.sh all",
        source_revision=None,
        services=(
            ServiceImage("neo", "sha256:neo", "7acc2bc1-dirty"),
            ServiceImage("postgres", "sha256:pg", None),
        ),
        # #2561: whether each was served round-trips too.
        models=(
            ModelWeights("qwen3.8:27b", "22130167c4c2", served=True),
            ModelWeights("llama3.1:8b", None, served=False),
        ),
    )


async def test_the_newest_record_reads_back_whole(registry):
    await registry.record(_record("dep_earlier00000", 0))
    await registry.record(_record("dep_latest000000", 2))

    assert await registry.latest() == _record("dep_latest000000", 2)
    assert await registry.get("dep_earlier00000") == _record("dep_earlier00000", 0)
    assert await registry.get("dep_absent0000000") is None


async def test_a_deploy_id_is_written_once(registry):
    await registry.record(_record("dep_once00000000", 0))

    with pytest.raises(asyncpg.UniqueViolationError):
        await registry.record(_record("dep_once00000000", 1))

    assert (await registry.latest()).recorded_at == _NOW


async def test_the_profile_versions_read_back_whole_and_an_older_record_reads_none(registry):
    """#3504, through migration 1054's column. Bugs caught: the versions stored as a JSON string;
    a record that names no profile reading back as one written before the column (``None``), or
    the reverse, so "the registry was empty" and "nobody recorded it" can't be told apart."""
    import dataclasses

    from squadops.cycles.deploy_record import ProfileVersion

    versions = (ProfileVersion("lite", 1, "a" * 64), ProfileVersion("roblox", 3, "b" * 64))
    named = dataclasses.replace(_record("dep_profiles0000", 0), squad_profiles=versions)
    empty = dataclasses.replace(_record("dep_noprofiles00", 1), squad_profiles=())
    await registry.record(named)
    await registry.record(empty)
    await registry.record(_record("dep_before000000", 2))

    assert (await registry.get("dep_profiles0000")).squad_profiles == versions
    assert (await registry.get("dep_noprofiles00")).squad_profiles == ()
    assert (await registry.get("dep_before000000")).squad_profiles is None


async def test_the_engine_reads_back_whole_and_a_record_without_one_reads_none(registry):
    """#3340, through the pool's JSONB codec. Bug caught: the engine stored as a JSON string (the
    #3346 shape) or read back as a list where the record holds a tuple."""
    from squadops.cycles.deploy_record import EngineIdentity

    engine = EngineIdentity(
        engine="tensorfold",
        image="squadops-tensorfold:0.6.6-cb2ebf05",
        image_id="sha256:tf",
        command_line=("serve", "/cache/ckpt", "--parallel", "2"),
        recipe="candidates/qwen27b-nvfp4-parallel2.yaml",
        recipe_sha256="ab" * 32,
        served_ids=("qwen3.8-27b-tf-nvfp4",),
    )
    import dataclasses

    with_engine = dataclasses.replace(_record("dep_engine000000", 3), engine=engine)
    await registry.record(_record("dep_noengine0000", 1))
    await registry.record(with_engine)

    assert await registry.get("dep_engine000000") == with_engine
    assert (await registry.get("dep_noengine0000")).engine is None
    async with registry._pool.acquire() as conn:
        assert (
            await conn.fetchval(
                "SELECT jsonb_typeof(engine) FROM deploy_records WHERE deploy_id = 'dep_engine000000'"
            )
            == "object"
        )


def _verified(key: str, result: str, *, hours: int = 0, deploy_id: str = "dep_verified0000"):
    return DeployVerification(
        deploy_id=deploy_id,
        result=VerificationResult(result),
        verifier="grace",
        verifier_role="deploy-verifier",
        verified_at=_NOW + timedelta(hours=hours),
        record="deploy-7",
        idempotency_key=key,
        recorded_by="svc",
        recorded_at=_NOW + timedelta(hours=hours, minutes=1),
    )


async def test_the_newest_verification_is_the_last_one_recorded(registry):
    """Bugs caught: the newest read by the verifier's own clock; another record's verification served
    for this one; a retry's later arrival read as another reading; and a reused key overwriting what
    was recorded."""
    first, second = _verified("a", "not_matched", hours=5), _verified("b", "matched")
    other = _verified("c", "not_matched", deploy_id="dep_another00000")
    assert await registry.record_verification(first) == (first, False)
    assert await registry.record_verification(second) == (second, False)
    assert await registry.record_verification(other) == (other, False)

    later = dataclasses.replace(second, recorded_at=_NOW + timedelta(hours=9))
    assert await registry.record_verification(later) == (second, True)
    with pytest.raises(VerificationKeyReusedError):
        await registry.record_verification(_verified("b", "not_matched"))

    assert await registry.latest_verification("dep_verified0000") == second
    assert await registry.latest_verification("dep_absent0000000") is None


async def test_one_verification_sent_twice_at_once_is_recorded_once(registry):
    """Bug caught: a retry that overlaps its first send failing at the key's constraint, so the deploy
    service reads a recorded verification as a failure."""
    one = _verified("a", "matched")

    answers = await at_once(
        registry._pool,
        "deploy_verifications",
        registry.record_verification(one),
        registry.record_verification(one),
    )

    assert sorted(answers, key=lambda a: a[1]) == [(one, False), (one, True)]
