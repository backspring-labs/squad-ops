"""The writable Project registry against real Postgres (SIP-0112 FR-03, IR-1, IR-8; #2408).

The unit tests hold the cutover's decisions over a recorder. Only a database proves what the
cutover claims of the store: the config file's projects read back as the config registry reads
them, in its order; a seed is applied once, so an edit to the file after the cutover is not; a
registered Project keeps its ID against the seed; and every read goes to the database, so a
Project written by anyone is seen at once.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import pytest
import pytest_asyncio

from adapters.cycles.config_project_registry import ConfigProjectRegistry
from adapters.cycles.postgres_project_registry import (
    PostgresProjectRegistry,
    writable_registry_provenances,
)
from adapters.persistence.pool import create_pool
from squadops.cycles.models import ProjectNotFoundError
from squadops.projects.cutover import problems_after_seeding
from squadops.projects.models import ProjectLifecycleStatus, ProjectProvenance
from tests.integration.at_once import at_once
from tests.integration.conftest import integration_postgres_dsn

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB
CONFIG_YAML = Path(__file__).parents[3] / "config" / "projects.yaml"
REFERENCED = "registry_it_cycle_project"
RECORD_TABLES = "project_records, project_record_events"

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


@pytest_asyncio.fixture
async def pool():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=4)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE TABLE project_record_events, project_records, project_seed_log CASCADE"
        )
        await conn.execute("DELETE FROM cycle_registry WHERE project_id = $1", REFERENCED)
    yield pool
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM cycle_registry WHERE project_id = $1", REFERENCED)
    await pool.close()


async def _config_projects():
    return await ConfigProjectRegistry(CONFIG_YAML).list_projects()


async def _insert_registered(pool, project_id: str) -> None:
    now = datetime.now(UTC)
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO project_records (project_id, name, description, tags, lifecycle_status, "
            "record_version, provenance, repo_uri, base_ref, contribution_mode, repository_root, "
            "ownership, created_at, updated_at) VALUES ($1, 'Registered', '', '{}', "
            "'REGISTERING', 1, 'registered', 'https://code.example.invalid/x.git', "
            "'refs/heads/main', 'review_request', '.', $2, $3, $3)",
            project_id,
            {
                "owner": "Owner",
                "delegated_actions": ["contribution"],
                "acceptance_policy_ref": None,
            },
            now,
        )


async def test_the_seeded_registry_reads_as_the_config_file_reads(pool):
    """IR-1 at the registry. Bugs caught: a field dropped or re-typed in the seed (tags as a
    string, a lost prd_path), the listing reordered, or a sample application read as anything
    but READY at version 1 with no source."""
    config = await _config_projects()
    registry = PostgresProjectRegistry(pool)

    seeded = await registry.seed_from_config(config, source="config/projects.yaml")
    listed = await registry.list_projects()

    assert seeded == [p.project_id for p in config]
    for before, after in zip(config, listed, strict=True):
        assert dataclasses.replace(after, created_at=before.created_at) == before
        assert after.lifecycle_status is ProjectLifecycleStatus.READY
    assert [await registry.get_project(p.project_id) for p in config] == listed
    assert (
        problems_after_seeding([p.project_id for p in config], await registry.provenances()) == []
    )


async def test_a_second_seed_applies_nothing_and_a_file_edit_after_it_is_not_applied(pool):
    """FR-03: after the cutover the writable registry is the authority. Bug caught: every
    restart re-applying the config file, so an edit to it silently rewrites a Project."""
    config = await _config_projects()
    registry = PostgresProjectRegistry(pool)
    await registry.seed_from_config(config, source="config/projects.yaml")

    edited = [dataclasses.replace(config[0], name="Renamed in the file"), *config[1:]]
    again = await registry.seed_from_config(edited, source="config/projects.yaml")

    assert again == []
    assert (await registry.get_project(config[0].project_id)).name == config[0].name


async def test_a_registered_project_keeps_its_id_against_the_seed_and_is_named(pool):
    """Bug caught: the seed overwriting a registered Project that shares a sample's ID, or the
    conflict passing unnamed so the registered Project silently answers for the sample."""
    config = await _config_projects()
    taken = config[1].project_id
    await _insert_registered(pool, taken)
    registry = PostgresProjectRegistry(pool)

    await registry.seed_from_config(config, source="config/projects.yaml")
    held = await registry.get_project(taken)
    problems = problems_after_seeding([p.project_id for p in config], await registry.provenances())

    assert (held.name, held.lifecycle_status) == ("Registered", ProjectLifecycleStatus.REGISTERING)
    assert held.source.repo_uri == "https://code.example.invalid/x.git"
    assert held.ownership.delegated_actions == ("contribution",)
    assert [p.project_id for p in problems] == [taken]
    assert (await writable_registry_provenances(pool))[taken] is ProjectProvenance.REGISTERED


async def test_a_project_written_after_the_first_read_is_read_at_once(pool):
    """IR-8. Bug caught: a registry that caches its first read, so a Project registered while
    the runtime API runs stays invisible to every reader until a restart."""
    registry = PostgresProjectRegistry(pool)
    assert await registry.list_projects() == []

    await _insert_registered(pool, "prj-tally")

    assert [p.project_id for p in await registry.list_projects()] == ["prj-tally"]
    assert (await registry.get_project("prj-tally")).project_id == "prj-tally"


async def test_an_unknown_project_is_not_found(pool):
    with pytest.raises(ProjectNotFoundError, match="prj-nowhere"):
        await PostgresProjectRegistry(pool).get_project("prj-nowhere")


async def test_the_projects_cycles_hold_are_read_from_the_cycle_table(pool):
    """FR-03's report. Bug caught: the query reading the wrong column or table, so a cycle's
    unknown project is never reported."""
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO cycle_registry (cycle_id, project_id, created_by, squad_profile_id, "
            "squad_profile_snapshot_ref, task_flow_policy, build_strategy) "
            "VALUES ('cyc_registry_it', $1, 'it', 'full', 'sha256:x', '{}', 'fresh')",
            REFERENCED,
        )

    assert REFERENCED in await PostgresProjectRegistry(pool).referenced_project_ids()


def _registration(key="import-1", **overrides):
    from squadops.projects.registration import LocatorPolicy, prepare_registration

    fields = {
        "idempotency_key": key,
        "name": "Tally",
        "repo_uri": "https://code.example.invalid/tally/tally.git",
        "base_ref": "refs/heads/main",
        "contribution_mode": "review_request",
        "owner": "Tally Maintainer",
        "delegated_actions": ["contribution"],
        "policy": LocatorPolicy(),
        **overrides,
    }
    return prepare_registration(**fields)


async def test_a_registration_is_written_registering_and_read_back_whole(pool):
    """E.4.1, IR-8. Bugs caught: a field lost between the registration and the record; the
    record written READY before its source is proven; the event missing its key, so a retry
    could not replay."""
    registry = PostgresProjectRegistry(pool)
    await registry.seed_from_config(await _config_projects(), source="config/projects.yaml")

    project, replayed = await registry.register_project(_registration(), actor="owner")

    assert replayed is False
    assert (project.project_id, project.lifecycle_status) == (
        "prj-tally",
        ProjectLifecycleStatus.REGISTERING,
    )
    assert project.source.base_ref == "refs/heads/main"
    assert project.ownership.owner == "Tally Maintainer"
    assert [p.project_id for p in await registry.list_projects()][-1] == "prj-tally"
    assert await registry.get_project("prj-tally") == project
    async with pool.acquire() as conn:
        event = await conn.fetchrow(
            "SELECT operation, actor, idempotency_key, record_version FROM project_record_events "
            "WHERE project_id = 'prj-tally'"
        )
    assert dict(event) == {
        "operation": "register",
        "actor": "owner",
        "idempotency_key": "import-1",
        "record_version": 1,
    }


async def test_a_retry_replays_and_another_body_under_its_key_is_refused(pool):
    from squadops.cycles.models import RegistrationKeyConflictError

    registry = PostgresProjectRegistry(pool)
    first, _ = await registry.register_project(_registration(), actor="owner")

    again, replayed = await registry.register_project(_registration(), actor="owner")
    with pytest.raises(RegistrationKeyConflictError, match="import-1"):
        await registry.register_project(_registration(base_ref="refs/heads/dev"), actor="owner")

    assert (again, replayed) == (first, True)
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM project_record_events") == 1


async def test_two_retries_racing_under_one_key_register_once(pool):
    """Bug caught: a retry racing its original, both past the key check, so the loser fails
    on the unique index as a 500 instead of replaying."""
    registry = PostgresProjectRegistry(pool)

    first, retried = await at_once(
        pool,
        RECORD_TABLES,
        *(registry.register_project(_registration(), actor="owner") for _ in range(2)),
    )

    assert (first[1], retried) == (False, (first[0], True))


async def test_a_taken_id_and_a_closed_gate_write_nothing(pool):
    from squadops.cycles.models import ProjectIdTakenError, ProjectRegistryReadOnlyError

    registry = PostgresProjectRegistry(pool)
    await registry.seed_from_config(await _config_projects(), source="config/projects.yaml")

    with pytest.raises(ProjectIdTakenError, match="play_game"):
        await registry.register_project(_registration(project_id="play_game"), actor="owner")
    with pytest.raises(ProjectRegistryReadOnlyError, match="gated off"):
        await PostgresProjectRegistry(pool, writable=False).register_project(
            _registration(), actor="owner"
        )

    assert (await registry.get_project("play_game")).name != "Tally"
    async with pool.acquire() as conn:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM project_record_events WHERE operation = 'register'"
            )
            == 0
        )


async def test_a_validation_moves_a_registration_ready_or_failed_and_a_retry_recovers(pool):
    """E.4.2, §B.6; E.4.4's re-validation. Bugs caught: READY written without the commit
    contract 1 pins; a failure's diagnostic surviving the retry that fixed it; a validation
    applied twice under one key; a READY Project refused its upstream's commit, so a drift can
    never be reconciled, or demoted by a failed re-validation."""
    from squadops.cycles.models import ProjectStateConflictError

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    commit = "c" * 40

    failed, _ = await registry.record_validation(
        "prj-tally", commit=None, diagnostic="clone: denied", actor="owner", idempotency_key="v-1",
        expected_baseline=None,
    )  # fmt: skip
    ready, replayed = await registry.record_validation(
        "prj-tally", commit=commit, diagnostic=None, actor="owner", idempotency_key="v-2",
        expected_baseline=None,
    )  # fmt: skip
    again, again_replayed = await registry.record_validation(
        "prj-tally", commit=commit, diagnostic=None, actor="owner", idempotency_key="v-2",
        expected_baseline=None,
    )  # fmt: skip
    with pytest.raises(ProjectStateConflictError, match="READY"):
        await registry.record_validation(
            "prj-tally", commit=None, diagnostic="fetch: denied", actor="owner",
            idempotency_key="v-3", expected_baseline=commit,
        )  # fmt: skip
    upstream = "d" * 40
    moved, _ = await registry.record_validation(
        "prj-tally", commit=upstream, diagnostic=None, actor="owner", idempotency_key="v-4",
        expected_baseline=commit,
    )  # fmt: skip

    assert (failed.lifecycle_status, failed.validation_diagnostic, failed.record_version) == (
        ProjectLifecycleStatus.FAILED_REGISTRATION,
        "clone: denied",
        2,
    )
    assert (ready.lifecycle_status, ready.record_version, replayed) == (
        ProjectLifecycleStatus.READY,
        3,
        False,
    )
    assert (ready.development_baseline_commit, ready.integrated_upstream_commit) == (commit, commit)
    assert ready.validation_diagnostic is None
    assert (again, again_replayed) == (ready, True)
    assert (moved.lifecycle_status, moved.development_baseline_commit, moved.record_version) == (
        ProjectLifecycleStatus.READY, upstream, 4,
    )  # fmt: skip
    async with pool.acquire() as conn:
        events = await conn.fetch(
            "SELECT operation, record_version, detail FROM project_record_events "
            "WHERE project_id = 'prj-tally' ORDER BY record_version"
        )
    assert [(e["operation"], e["record_version"]) for e in events] == [
        ("register", 1),
        ("validate", 2),
        ("validate", 3),
        ("validate", 4),
    ]
    assert events[2]["detail"] == {"from": "FAILED_REGISTRATION", "commit": commit}
    assert events[3]["detail"] == {"from": "READY", "commit": upstream, "previous": commit}


async def test_configuration_revisions_follow_one_another_and_read_back_as_recorded(pool):
    """E.4.2, §B.5. Bugs caught: a revision overwritten instead of added; a recording against a
    stale revision accepted, losing the other; a document that doesn't read back as written,
    its place's declared states among it (H.40): they are kept nowhere else."""
    import dataclasses

    from squadops.cycles.models import (
        DevelopmentConfigurationNotFoundError,
        StaleConfigurationRevisionError,
    )
    from squadops.projects.development_configuration import parse_configuration

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    with pytest.raises(DevelopmentConfigurationNotFoundError):
        await registry.get_development_configuration("prj-tally")
    first = dataclasses.replace(
        parse_configuration(recorded_configuration()), project_id="prj-tally", revision=1
    )

    _, replayed = await registry.record_development_configuration(
        first, actor="owner", idempotency_key="c-1", request_hash="h1"
    )
    again, again_replayed = await registry.record_development_configuration(
        first, actor="owner", idempotency_key="c-1", request_hash="h1"
    )
    with pytest.raises(StaleConfigurationRevisionError, match="revision 1"):
        await registry.record_development_configuration(
            first, actor="owner", idempotency_key="c-2", request_hash="h2"
        )
    states = {
        "schema": "squadops.place_states/1",
        "states": [
            {
                "id": "crate_open",
                "reading": {
                    "observe": {"kind": "gui_state", "path": "PlayerGui.Deck.Crate"},
                    "expect": {"op": "equals", "value": True},
                },
                "route": [{"action": "click_gui", "path": "PlayerGui.Deck.Lever"}],
            }
        ],
    }
    second = dataclasses.replace(first, revision=2, target="python3", place_states=states)
    await registry.record_development_configuration(
        second, actor="owner", idempotency_key="c-3", request_hash="h3"
    )

    assert (replayed, again_replayed, again) == (False, True, first)
    assert await registry.get_development_configuration("prj-tally") == second
    assert await registry.get_development_configuration("prj-tally", 1) == first
    assert (first.place_states, second.place_states) == (None, states)
    project = await registry.get_project("prj-tally")
    assert (project.development_configuration_revision, project.record_version) == (2, 3)


def recorded_configuration():
    from tests.fixtures.shared_contract.repository import recorded

    return recorded("development_configuration", "valid")


async def test_mappings_resolve_both_ways_and_baselines_read_back(pool):
    """Contract 3's mapping, and FR-20's record. Bugs caught: a seed recorded twice making two
    rows; a mapping that can't be read back by commit, revision or tree; a baseline replay that
    captures again; the evidence lost or mixed into the document."""
    from squadops.cycles.models import InheritedBaselineNotFoundError
    from squadops.projects.baseline import parse_baseline
    from squadops.projects.workspaces import SourceMapping
    from tests.fixtures.shared_contract.repository import recorded

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    entry = recorded("workspace_commit_mapping", "valid")["entries"][1]
    mapping = SourceMapping(
        project_id="prj-tally",
        workspace_id="baseline-prj-tally-962858eb0e32",
        direction="seeded",
        commit=entry["commit"],
        sandbox_revision_id=entry["sandbox_revision_id"],
        tree_identity=entry["tree_identity"],
    )

    await registry.record_source_mapping(mapping)
    await registry.record_source_mapping(mapping)
    mappings = await registry.source_mappings("prj-tally")

    assert mappings == [mapping]
    by = {m.commit: m for m in mappings}, {m.sandbox_revision_id: m for m in mappings}
    assert by[0][entry["commit"]].sandbox_revision_id == entry["sandbox_revision_id"]
    assert by[1][entry["sandbox_revision_id"]].commit == entry["commit"]

    with pytest.raises(InheritedBaselineNotFoundError):
        await registry.get_inherited_baseline("prj-tally")
    baseline = parse_baseline(recorded("inherited_baseline", "valid"))
    baseline = dataclasses.replace(baseline, project_id="prj-tally")
    _, replayed = await registry.record_inherited_baseline(
        baseline, actor="owner", idempotency_key="b-1", request_hash="h"
    )
    again, again_replayed = await registry.record_inherited_baseline(
        baseline, actor="owner", idempotency_key="b-1", request_hash="h"
    )

    assert (replayed, again_replayed, again) == (False, True, baseline)
    assert await registry.get_inherited_baseline("prj-tally") == baseline
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM project_inherited_baselines") == 1


async def test_a_captures_derived_profile_reads_back_and_one_captured_without_reads_absent(pool):
    """H.4, contract 8, recorded beside each capture. Bugs caught: the profile not stored with its
    capture; a capture recorded before profiles (NULL) read as an empty profile rather than
    absent; an older capture's profile read in place of the latest one's."""
    from squadops.cycles.models import DerivedProfileNotFoundError
    from squadops.projects.baseline import parse_baseline
    from squadops.projects.derived_profile import parse_profile
    from tests.fixtures.shared_contract.repository import recorded

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    baseline = dataclasses.replace(
        parse_baseline(recorded("inherited_baseline", "valid")), project_id="prj-tally"
    )
    profile = parse_profile(recorded("derived_profile", "valid"))

    with pytest.raises(DerivedProfileNotFoundError):
        await registry.get_derived_profile("prj-tally")
    await registry.record_inherited_baseline(
        baseline, actor="owner", idempotency_key="b-1", request_hash="h1"
    )
    with pytest.raises(DerivedProfileNotFoundError):
        await registry.get_derived_profile("prj-tally")
    await registry.record_inherited_baseline(
        baseline, actor="owner", idempotency_key="b-2", request_hash="h2", derived_profile=profile
    )

    assert await registry.get_derived_profile("prj-tally") == profile


async def test_a_cycles_pinned_source_context_round_trips_and_a_sample_apps_stays_null(pool):
    """Contract 1's persistence (§D.3: persisted before dispatch). Bugs caught: the context
    dropped by the cycle registry's insert or read; a sample application's cycle given one."""
    import uuid
    from datetime import UTC, datetime

    from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry
    from adapters.persistence.transient import TransientRetry
    from squadops.cycles.models import Cycle, TaskFlowPolicy
    from squadops.projects.source_context import parse_source_context
    from tests.fixtures.shared_contract.repository import recorded

    cycles = PostgresCycleRegistry(pool=pool, retry=TransientRetry(attempts=1, backoff_seconds=0.0))
    context = parse_source_context(recorded("project_source_context", "valid"))

    def cycle(source_context):
        return Cycle(
            cycle_id=f"cyc_{uuid.uuid4().hex[:12]}",
            project_id=REFERENCED,
            created_at=datetime.now(UTC),
            created_by="it",
            prd_ref=None,
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            source_context=source_context,
        )

    external, sample = cycle(context), cycle(None)
    await cycles.create_cycle(external)
    await cycles.create_cycle(sample)

    assert (await cycles.get_cycle(external.cycle_id)).source_context == context
    assert (await cycles.get_cycle(sample.cycle_id)).source_context is None


async def test_a_contribution_is_recorded_once_and_its_key_names_one_run(pool):
    """FR-06's record (E.4.3). Bugs caught:
    - a retried contribution making a second row, or bumping the record version again;
    - a key reused for another run accepted;
    - a review request recorded without its branch and URL, which the table refuses."""
    from squadops.cycles.models import RegistrationKeyConflictError
    from squadops.projects.contribution import Contribution

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    contribution = Contribution(
        project_id="prj-tally",
        cycle_id="cyc_1",
        run_id="run_1",
        commit="a" * 40,
        parent_commit="b" * 40,
        mode="review_request",
        state="pending",
        branch="squadops/cyc_1",
        review_url="https://github.com/owner/tally/pull/7",
        contributed_by="owner",
        contributed_at=datetime(2026, 10, 18, tzinfo=UTC),
    )

    _, replayed = await registry.record_contribution(
        contribution, idempotency_key="c-1", request_hash="h"
    )
    again, again_replayed = await registry.record_contribution(
        contribution, idempotency_key="c-2", request_hash="h2"
    )
    with pytest.raises(RegistrationKeyConflictError):
        await registry.record_contribution(
            dataclasses.replace(contribution, run_id="run_2"), idempotency_key="c-1",
            request_hash="other",
        )  # fmt: skip
    with pytest.raises(asyncpg.CheckViolationError):
        await registry.record_contribution(
            dataclasses.replace(contribution, run_id="run_3", review_url=None),
            idempotency_key="c-3",
            request_hash="h3",
        )

    assert (replayed, again_replayed, again) == (False, True, contribution)
    assert await registry.contributions("prj-tally") == [contribution]
    async with pool.acquire() as conn:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM project_record_events WHERE operation = 'contribute'"
            )
            == 1
        )


async def test_a_sync_is_recorded_once_and_a_contribution_moves_to_integrated(pool):
    """FR-21's drift findings and FR-06's integration (E.4.4). Bugs caught:
    - a retried sync recording a second finding;
    - the integrated commit lost when a contribution's state moves;
    - an integrated commit the table can't hold.
    """
    from squadops.projects.contribution import Contribution

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    contribution = Contribution(
        project_id="prj-tally",
        cycle_id="cyc_1",
        run_id="run_1",
        commit="a" * 40,
        parent_commit="b" * 40,
        mode="review_request",
        state="pending",
        branch="squadops/cyc_1",
        review_url="https://github.com/owner/tally/pull/7",
        contributed_by="owner",
        contributed_at=datetime(2026, 10, 19, tzinfo=UTC),
    )
    await registry.record_contribution(contribution, idempotency_key="c-1", request_hash="h")
    document = {
        "schema": "source-sync/v1",
        "project_id": "prj-tally",
        "baseline_commit": "b" * 40,
        "upstream_commit": "c" * 40,
        "drift": {"changed": {"instructions": ["CONTRIBUTING.md"]}, "relevant": ["instructions"]},
        "contributions": [],
    }

    integrated = await registry.record_contribution_state(
        "prj-tally", "cyc_1", "run_1", state="integrated", integrated_commit="c" * 40,
        actor="owner",
    )  # fmt: skip
    _, replayed = await registry.record_sync(
        document, actor="owner", idempotency_key="s-1", request_hash="h"
    )
    again, again_replayed = await registry.record_sync(
        document, actor="owner", idempotency_key="s-1", request_hash="h"
    )

    assert (integrated.state, integrated.integrated_commit) == ("integrated", "c" * 40)
    assert await registry.contributions("prj-tally") == [integrated]
    assert (replayed, again_replayed, again) == (False, True, document)
    assert await registry.source_syncs("prj-tally") == [document]


async def test_an_initialization_is_recorded_once_and_reads_back_whole(pool):
    """E.4.6's record. Bugs caught: a second initialization of one Project recorded beside the
    first; the manifest or the file list lost in the round trip; an initialize event the
    operation check refuses."""
    from squadops.projects.initialization import ProjectInitialization

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    first = ProjectInitialization(
        project_id="prj-tally",
        commit="a" * 40,
        branch="main",
        stack="fullstack_fastapi_react",
        manifest_digest="sha256:" + "1" * 64,
        manifest="version: 1\nkind: interface_manifest\n",
        files=("backend/main.py", "start.sh"),
        initialized_by="owner",
        initialized_at=datetime(2026, 10, 20, tzinfo=UTC),
    )
    other = dataclasses.replace(first, commit="b" * 40, manifest_digest="sha256:" + "2" * 64)

    recorded, replayed = await registry.record_initialization(
        first, idempotency_key="i-1", request_hash="h1"
    )
    kept, kept_replayed = await registry.record_initialization(
        other, idempotency_key="i-2", request_hash="h2"
    )

    assert (recorded, replayed) == (first, False)
    assert (kept, kept_replayed) == (first, True)
    assert await registry.get_initialization("prj-tally") == first
    assert await registry.get_initialization("prj-other") is None
    async with pool.acquire() as conn:
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM project_record_events WHERE operation = 'initialize'"
            )
            == 1
        )


async def test_the_validation_record_contract_holds_on_postgres(pool):
    """H.30, the outside review's items 1 and 2: the contract the unit tests' stand-in keeps, on
    the store. Bugs caught: a replay that adopts; a stale validation that moves a newer adoption
    back; a spent key read as an adoption."""
    from tests.fixtures.project_writes import validation_record_contract

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    base = "b" * 40
    await registry.record_validation(
        "prj-tally", commit=base, diagnostic=None, actor="owner", idempotency_key="base",
        expected_baseline=None,
    )  # fmt: skip

    await validation_record_contract(registry, "prj-tally", baseline=base)


async def test_two_validations_racing_from_one_baseline_adopt_once(pool):
    """The outside review's item 1, under the row lock: two validations read the same baseline and
    record different commits at once. Bug caught: the later write moving the baseline back over
    the earlier adoption, as an unfenced update does."""
    from squadops.cycles.models import ProjectBaselineMovedError

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    base = "b" * 40
    await registry.record_validation(
        "prj-tally", commit=base, diagnostic=None, actor="owner", idempotency_key="base",
        expected_baseline=None,
    )  # fmt: skip

    adopted, refused = await at_once(
        pool,
        RECORD_TABLES,
        *(
            registry.record_validation(
                "prj-tally",
                commit=c * 40,
                diagnostic=None,
                actor="owner",
                idempotency_key=f"race-{c}",
                expected_baseline=base,
            )  # fmt: skip
            for c in "12"
        ),
    )

    held = await registry.get_project("prj-tally")
    assert isinstance(refused, ProjectBaselineMovedError)
    assert adopted == (held, False)
    assert held.development_baseline_commit == held.integrated_upstream_commit == refused.held
    assert refused.held == "1" * 40


@pytest.mark.parametrize("first", ["the update", "the archive"])
async def test_of_two_changes_asked_from_one_version_the_second_is_stale(pool, first):
    """#3767 (E.4.5's precondition, under the row lock). Bug caught: both changes read the version
    each was asked from, so the later one is written over what its caller never saw."""
    from squadops.cycles.models import StaleProjectVersionError

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    await registry.record_validation(
        "prj-tally", commit="c" * 40, diagnostic=None, actor="owner", idempotency_key="v-1",
        expected_baseline=None,
    )  # fmt: skip
    asked = {
        "the update": registry.record_update(
            "prj-tally", changes={"name": "Tally Two"}, expected_version=2, actor="owner",
            idempotency_key="u-1", request_hash="hu",
        ),
        "the archive": registry.record_archive(
            "prj-tally", expected_version=2, actor="owner", reason="retired",
            idempotency_key="a-1", request_hash="ha",
        ),
    }  # fmt: skip

    applied, stale = await at_once(
        pool, RECORD_TABLES, asked.pop(first), next(iter(asked.values()))
    )

    assert isinstance(stale, StaleProjectVersionError) and stale.current == 3
    assert await registry.get_project("prj-tally") == applied[0]
    assert [e.operation for e in await registry.project_history("prj-tally")] == [
        "register", "validate", first.removeprefix("the "),
    ]  # fmt: skip


async def test_a_projects_history_reads_back_every_change_in_the_order_applied(pool):
    """SIP-0112 E.4.5 (#2709). Bugs caught: the events read in another order than the versions
    they left, so a writer refused for a stale version reads the changes out of order; an event's
    actor or key lost; another Project's events mixed in; or a sample application's history
    raising instead of reading empty."""
    from squadops.projects.contribution import Contribution

    registry = PostgresProjectRegistry(pool)
    await registry.seed_from_config(await _config_projects(), source="config/projects.yaml")
    await registry.register_project(_registration(), actor="owner")
    await registry.register_project(
        _registration(key="import-2", name="Other", repo_uri="https://code.example.invalid/o.git"),
        actor="owner",
    )
    await registry.record_contribution(
        Contribution(
            project_id="prj-tally",
            cycle_id="cyc_1",
            run_id="run_1",
            commit="a" * 40,
            parent_commit="b" * 40,
            mode="review_request",
            state="pending",
            branch="squadops/cyc_1",
            review_url="https://github.com/owner/tally/pull/7",
            contributed_by="supervisor",
            contributed_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        idempotency_key="c-1",
        request_hash="h",
    )

    history = await registry.project_history("prj-tally")

    assert [(e.operation, e.record_version, e.idempotency_key) for e in history] == [
        ("register", 1, "import-1"),
        ("contribute", 2, "c-1"),
    ]
    assert history[0].actor == "owner"
    assert (await registry.get_project("prj-tally")).record_version == 2
    assert await ConfigProjectRegistry(CONFIG_YAML).project_history("x") == []


async def test_archive_and_restore_are_version_preconditioned_keyed_and_on_the_history(pool):
    """SIP-0112 E.4.5 (#2709). Bugs caught: an archive applied over a change its caller never
    read; a retried archive applied twice; a restore of a Project that isn't archived; the
    restore's commit not becoming the baseline when the source moved while it was archived; or
    either act missing from the history, or written as an operation the table refuses."""
    from squadops.cycles.models import ProjectStateConflictError, StaleProjectVersionError

    registry = PostgresProjectRegistry(pool)
    await registry.register_project(_registration(), actor="owner")
    await registry.record_validation(
        "prj-tally",
        commit="c" * 40,
        diagnostic=None,
        actor="owner",
        idempotency_key="v-1",
        expected_baseline=None,
    )

    archived, replayed = await registry.record_archive(
        "prj-tally", expected_version=2, actor="owner", reason="retired",
        idempotency_key="a-1", request_hash="ha",
    )  # fmt: skip
    again, replayed_again = await registry.record_archive(
        "prj-tally", expected_version=2, actor="owner", reason="retired",
        idempotency_key="a-1", request_hash="ha",
    )  # fmt: skip
    with pytest.raises(StaleProjectVersionError) as stale:
        await registry.record_restore(
            "prj-tally", commit="d" * 40, expected_version=2, actor="owner",
            idempotency_key="r-0", request_hash="hr0",
        )  # fmt: skip
    restored, _ = await registry.record_restore(
        "prj-tally", commit="d" * 40, expected_version=3, actor="owner",
        idempotency_key="r-1", request_hash="hr",
    )  # fmt: skip
    with pytest.raises(
        ProjectStateConflictError, match="restore applies only to a Project that is ARCHIVED"
    ):
        await registry.record_restore(
            "prj-tally", commit="d" * 40, expected_version=4, actor="owner",
            idempotency_key="r-2", request_hash="hr2",
        )  # fmt: skip

    assert (archived.lifecycle_status, archived.record_version, replayed) == (
        ProjectLifecycleStatus.ARCHIVED,
        3,
        False,
    )
    assert (again.record_version, replayed_again) == (3, True)
    assert stale.value.current == 3
    assert (restored.lifecycle_status, restored.record_version) == (
        ProjectLifecycleStatus.READY,
        4,
    )
    assert restored.development_baseline_commit == "d" * 40
    history = await registry.project_history("prj-tally")
    assert [(e.operation, e.record_version) for e in history] == [
        ("register", 1),
        ("validate", 2),
        ("archive", 3),
        ("restore", 4),
    ]
    assert history[2].detail == {"reason": "retired"}
    assert history[3].detail == {"commit": "d" * 40, "previous": "c" * 40}


async def test_an_update_changes_only_the_fields_named_and_records_each_from_and_to(pool):
    """SIP-0112 E.4.5 (#2709). Bugs caught: a field not named overwritten; an update that changes
    nothing bumping the version and writing an empty event; a stale update applied; or the event
    not saying what each field was."""
    from squadops.cycles.models import StaleProjectVersionError

    registry = PostgresProjectRegistry(pool)
    registered, _ = await registry.register_project(_registration(), actor="owner")

    updated, _ = await registry.record_update(
        "prj-tally", changes={"name": "Tally Two", "tags": ["ledger"]}, expected_version=1,
        actor="owner", idempotency_key="u-1", request_hash="hu",
    )  # fmt: skip
    unchanged, _ = await registry.record_update(
        "prj-tally", changes={"name": "Tally Two"}, expected_version=2,
        actor="owner", idempotency_key="u-2", request_hash="hu2",
    )  # fmt: skip
    with pytest.raises(StaleProjectVersionError):
        await registry.record_update(
            "prj-tally", changes={"description": "x"}, expected_version=1,
            actor="owner", idempotency_key="u-3", request_hash="hu3",
        )  # fmt: skip

    assert (updated.name, updated.tags, updated.description, updated.record_version) == (
        "Tally Two",
        ("ledger",),
        registered.description,
        2,
    )
    assert unchanged.record_version == 2
    history = await registry.project_history("prj-tally")
    assert [e.operation for e in history] == ["register", "update"]
    assert history[1].detail == {
        "name": {"from": registered.name, "to": "Tally Two"},
        "tags": {"from": list(registered.tags), "to": ["ledger"]},
    }
