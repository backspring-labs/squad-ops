"""#3752: a cycle's artifact listing holds everything the cycle left.

Entered where the live deploy does: a run at ``execute_run``, the skills' copy at the function cycle
creation calls, and the listing at its route, over a real vault.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from adapters.cycles.filesystem_artifact_vault import FilesystemArtifactVault
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles.artifacts import router
from squadops.campaigns.box import LaunchRefusal, LaunchVerdict
from squadops.cycles.models import ArtifactRef, RunStatus
from squadops.cycles.skillset_content import keep_skillset_content
from tests.unit.cycles.test_flow_runs_left_open import _executor, _Prefect

pytestmark = [pytest.mark.domain_orchestration]

LISTED = "/api/v1/projects/hello_squad/cycles/{}/artifacts"


@pytest.fixture
def vault(tmp_path) -> FilesystemArtifactVault:
    return FilesystemArtifactVault(tmp_path / "vault")


@pytest.fixture
def client(vault) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    register_domain_error_handlers(app)
    app.state.artifact_vault = vault
    return TestClient(app)


def _names(client: TestClient, path: str) -> list[str]:
    answer = client.get(path)
    assert answer.status_code == 200
    return sorted(a["filename"] for a in answer.json())


async def _by_the_run(vault: FilesystemArtifactVault, cycle_id: str) -> None:
    await vault.store(
        ArtifactRef(
            artifact_id="art_plan00000001",
            project_id="hello_squad",
            artifact_type="document",
            filename="plan.md",
            content_hash="",
            size_bytes=4,
            media_type="text/markdown",
            created_at=datetime(2026, 12, 23, tzinfo=UTC),
            cycle_id=cycle_id,
            run_id="run_001",
        ),
        b"plan",
    )


async def test_what_no_run_wrote_is_in_its_cycles_listing_and_in_no_other(vault, client):
    """Bugs caught: the skills a cycle's squad was given left out of the cycle's listing, though the
    record names the cycle; or listed under another cycle, or as one of a run's own."""
    await _by_the_run(vault, "cyc_001")
    for cycle_id in ("cyc_001", "cyc_002"):
        await keep_skillset_content(
            vault, project_id="hello_squad", cycle_id=cycle_id, document={"of": cycle_id}
        )

    assert _names(client, LISTED.format("cyc_001")) == ["plan.md", "skillset_content.json"]
    assert _names(client, LISTED.format("cyc_002")) == ["skillset_content.json"]
    assert _names(client, LISTED.format("cyc_003")) == []
    assert _names(client, "/api/v1/projects/hello_squad/cycles/cyc_001/runs/run_001/artifacts") == [
        "plan.md"
    ]


async def test_a_run_the_box_refused_leaves_its_report_in_its_cycles_listing(
    vault, client, reply_router
):
    """The three of 2026-10-06. Bug caught: a run refused the box ends before its cycle is loaded, so
    its report went to a project named ``unknown`` and no listing of its cycle showed it."""
    executor = _executor(_Prefect(), reply_router)
    executor._artifact_vault = executor._run_completion._artifact_vault = vault
    executor._box_verdict = AsyncMock(
        return_value=LaunchVerdict(LaunchRefusal.BOX_NOT_QUIET, ("a model nobody declared",))
    )

    await executor.execute_run("cyc_001", "run_001")

    status = executor._cycle_registry.update_run_status.await_args
    assert status.args[:2] == ("run_001", RunStatus.FAILED)
    assert "a model nobody declared" in status.kwargs["failure_reason"]
    assert _names(client, LISTED.format("cyc_001")) == ["run_report.md"]
