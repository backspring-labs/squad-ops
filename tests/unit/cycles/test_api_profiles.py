"""
Tests for SIP-0064 + SIP-0075 squad profile API routes.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles.profiles import router
from squadops.config.loader import load_config
from squadops.cycles.deployed_roster import read_enabled_agent_ids
from squadops.cycles.models import (
    ActiveProfileDeletionError,
    AgentProfileEntry,
    ProfileNotFoundError,
    ProfileValidationError,
    SquadProfile,
)

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)

_PROFILE = SquadProfile(
    profile_id="full",
    name="Full Squad",
    description="All agents",
    version=1,
    agents=(
        AgentProfileEntry(
            agent_id="max", role="lead", model="gpt-4", enabled=True, serves_roles=("lead",)
        ),
    ),
    created_at=NOW,
)


@pytest.fixture
def mock_squad_profile():
    mock = AsyncMock()
    mock.list_profiles.return_value = [_PROFILE]
    mock.get_profile.return_value = _PROFILE
    mock.get_active_profile.return_value = _PROFILE
    mock.get_active_profile_id.return_value = "full"
    mock.set_active_profile.return_value = None
    mock.activate_profile.return_value = _PROFILE
    mock.create_profile.side_effect = lambda p: p
    mock.update_profile.return_value = _PROFILE
    mock.delete_profile.return_value = None
    return mock


@pytest.fixture
def mock_llm_port():
    mock = AsyncMock()
    mock.refresh_models.return_value = ["qwen2.5:7b", "gpt-4"]
    return mock


#: The selectors ``load_config`` requires of every process.
_REQUIRED_SELECTORS = {
    "SQUADOPS__AUTH__ENABLED": "false",
    "SQUADOPS__AUTH__KEYCLOAK__ADMIN__PASSWORD": "literal",
    "SQUADOPS__COMMS__RABBITMQ__URL": "amqp://test:test@localhost:5672/",
    "SQUADOPS__COMMS__REDIS__URL": "redis://localhost:6379/0",
    "SQUADOPS__LLM__PROVIDER": "ollama",
    "SQUADOPS__LLM__URL": "http://ollama:11434",
    "SQUADOPS__COMMS__QUEUE__PROVIDER": "rabbitmq",
    "SQUADOPS__COMMS__A2A__PROVIDER": "http",
    "SQUADOPS__TOOLS__FILESYSTEM__PROVIDER": "local",
    "SQUADOPS__REMOTE_EXECUTION__PROVIDER": "none",
    "SQUADOPS__CYCLES__REGISTRY_PROVIDER": "memory",
    "SQUADOPS__CYCLES__SQUAD_PROFILE_PROVIDER": "config",
    "SQUADOPS__CYCLES__PROJECT_REGISTRY_PROVIDER": "config",
    "SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER": "filesystem",
    "SQUADOPS__TELEMETRY__BACKEND": "null",
    "SQUADOPS__SANDBOX__PROVIDER": "noop",
}


_ROSTER = """\
instances:
  - {id: max, enabled: true}
  - {id: neo, enabled: true}
  - {id: sarah, enabled: false}
"""


@pytest.fixture
def roster(tmp_path):
    path = tmp_path / "instances.yaml"
    path.write_text(_ROSTER)
    return path


@pytest.fixture
def client(mock_squad_profile, mock_llm_port, roster):
    app = FastAPI()
    app.include_router(router)
    register_domain_error_handlers(app)  # as the runtime does (#576)

    app.state.squad_profile = mock_squad_profile
    app.state.llm_port = mock_llm_port
    app.state.config = SimpleNamespace(agent=SimpleNamespace(instances_file=roster))
    return TestClient(app)


class TestListProfiles:
    def test_returns_list(self, client):
        resp = client.get("/api/v1/squad-profiles")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["profile_id"] == "full"

    def test_includes_is_active(self, client):
        resp = client.get("/api/v1/squad-profiles")
        data = resp.json()
        assert data[0]["is_active"] is True


class TestGetActiveProfile:
    def test_returns_active(self, client):
        resp = client.get("/api/v1/squad-profiles/active")
        assert resp.status_code == 200
        assert resp.json()["profile_id"] == "full"
        assert resp.json()["is_active"] is True


class TestSetActiveProfile:
    def test_sets_active(self, client):
        resp = client.post(
            "/api/v1/squad-profiles/active",
            json={"profile_id": "full"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
        assert resp.json()["active_profile_id"] == "full"


class TestGetProfile:
    def test_returns_profile(self, client):
        resp = client.get("/api/v1/squad-profiles/full")
        assert resp.status_code == 200
        assert resp.json()["profile_id"] == "full"
        assert len(resp.json()["agents"]) == 1

    def test_not_found(self, client, mock_squad_profile):
        mock_squad_profile.get_profile.side_effect = ProfileNotFoundError("Not found")
        resp = client.get("/api/v1/squad-profiles/unknown")
        assert resp.status_code == 404


# --- SIP-0075 CRUD tests ---


class TestCreateProfile:
    def test_creates_profile(self, client):
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Test Profile",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "qwen2.5:7b",
                        "serves_roles": ["dev"],
                    },
                ],
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["profile_id"] == "test-profile"
        assert body["name"] == "Test Profile"

    def test_empty_model_rejected(self, client):
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Bad Profile",
                "agents": [
                    {"agent_id": "neo", "role": "dev", "model": "", "serves_roles": ["dev"]},
                ],
            },
        )
        assert resp.status_code == 422

    def test_unknown_config_overrides_rejected(self, client):
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Bad Profile",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "qwen2.5:7b",
                        "config_overrides": {"bad_key": 1},
                        "serves_roles": ["dev"],
                    },
                ],
            },
        )
        assert resp.status_code == 422

    def test_duplicate_agent_ids_rejected(self, client):
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Bad Profile",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "qwen2.5:7b",
                        "serves_roles": ["dev"],
                    },
                    {
                        "agent_id": "neo",
                        "role": "qa",
                        "model": "qwen2.5:7b",
                        "serves_roles": ["qa"],
                    },
                ],
            },
        )
        assert resp.status_code == 422

    def test_collision_returns_422(self, client, mock_squad_profile):
        mock_squad_profile.create_profile.side_effect = ProfileValidationError("already exists")
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Full Squad",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "qwen2.5:7b",
                        "serves_roles": ["dev"],
                    },
                ],
            },
        )
        assert resp.status_code == 422

    def test_extra_fields_rejected(self, client):
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Test",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "qwen2.5:7b",
                        "serves_roles": ["dev"],
                    }
                ],
                "bogus": "bad",
            },
        )
        assert resp.status_code == 422

    def test_warns_on_unpulled_model(self, client, mock_llm_port):
        mock_llm_port.refresh_models.return_value = ["qwen2.5:7b"]
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Warn Profile",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "unpulled-model:latest",
                        "serves_roles": ["dev"],
                    },
                ],
            },
        )
        assert resp.status_code == 201
        assert len(resp.json()["warnings"]) == 1
        assert "unpulled-model:latest" in resp.json()["warnings"][0]

    def test_no_warnings_when_model_pulled(self, client, mock_llm_port):
        mock_llm_port.refresh_models.return_value = ["qwen2.5:7b"]
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Good Profile",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "qwen2.5:7b",
                        "serves_roles": ["dev"],
                    },
                ],
            },
        )
        assert resp.status_code == 201
        assert resp.json()["warnings"] == []

    def test_skips_warnings_when_ollama_unreachable(self, client, mock_llm_port):
        mock_llm_port.refresh_models.side_effect = Exception("Connection refused")
        resp = client.post(
            "/api/v1/squad-profiles",
            json={
                "name": "Offline Profile",
                "agents": [
                    {
                        "agent_id": "neo",
                        "role": "dev",
                        "model": "anything:latest",
                        "serves_roles": ["dev"],
                    },
                ],
            },
        )
        assert resp.status_code == 201
        assert resp.json()["warnings"] == []


class TestUpdateProfile:
    def test_updates_profile(self, client):
        resp = client.put(
            "/api/v1/squad-profiles/full",
            json={"name": "Updated Squad"},
        )
        assert resp.status_code == 200

    def test_not_found(self, client, mock_squad_profile):
        mock_squad_profile.update_profile.side_effect = ProfileNotFoundError("Not found")
        resp = client.put(
            "/api/v1/squad-profiles/nonexistent",
            json={"name": "New Name"},
        )
        assert resp.status_code == 404


class TestCloneProfile:
    def test_clones_profile(self, client):
        resp = client.post(
            "/api/v1/squad-profiles/full/clone",
            json={"name": "Cloned Squad"},
        )
        assert resp.status_code == 201
        assert resp.json()["profile_id"] == "cloned-squad"

    def test_source_not_found(self, client, mock_squad_profile):
        mock_squad_profile.get_profile.side_effect = ProfileNotFoundError("Not found")
        resp = client.post(
            "/api/v1/squad-profiles/nonexistent/clone",
            json={"name": "Clone"},
        )
        assert resp.status_code == 404


class TestDeleteProfile:
    def test_deletes_profile(self, client):
        resp = client.delete("/api/v1/squad-profiles/full")
        assert resp.status_code == 204
        assert resp.content == b""

    def test_not_found(self, client, mock_squad_profile):
        mock_squad_profile.delete_profile.side_effect = ProfileNotFoundError("Not found")
        resp = client.delete("/api/v1/squad-profiles/nonexistent")
        assert resp.status_code == 404

    def test_active_profile_rejected(self, client, mock_squad_profile):
        mock_squad_profile.delete_profile.side_effect = ActiveProfileDeletionError("Active")
        resp = client.delete("/api/v1/squad-profiles/full")
        assert resp.status_code == 409


class TestActivateProfile:
    def test_activates_profile(self, client):
        resp = client.post("/api/v1/squad-profiles/full/activate")
        assert resp.status_code == 200
        assert resp.json()["is_active"] is True

    def test_not_found(self, client, mock_squad_profile):
        mock_squad_profile.activate_profile.side_effect = ProfileNotFoundError("Not found")
        resp = client.post("/api/v1/squad-profiles/nonexistent/activate")
        assert resp.status_code == 404


# --- SIP-0075 AC-10: enabled members come from the deployed-agent roster (#3693) ---


def _member(agent_id, **extra):
    # A role resolves to exactly one agent, so each member serves a role of its own.
    served = [f"role-of-{agent_id}"]
    return {"agent_id": agent_id, "role": "dev", "model": "gpt-4", "serves_roles": served, **extra}


def _send(client, mock_squad_profile, route, members):
    """Send ``members`` through one mutation; answers the reply and the mock that writes."""
    if route == "create":
        body = {"name": "Roster Squad", "agents": members}
        return client.post("/api/v1/squad-profiles", json=body), mock_squad_profile.create_profile
    if route == "update":
        resp = client.put("/api/v1/squad-profiles/full", json={"agents": members})
        return resp, mock_squad_profile.update_profile
    mock_squad_profile.get_profile.return_value = replace(
        _PROFILE,
        agents=tuple(AgentProfileEntry(**{"enabled": True, **m}) for m in members),
    )
    resp = client.post("/api/v1/squad-profiles/full/clone", json={"name": "Roster Clone"})
    return resp, mock_squad_profile.create_profile


_ROUTES = ("create", "update", "clone")


@pytest.mark.parametrize("route", _ROUTES)
class TestDeployedRoster:
    @pytest.mark.parametrize(
        "members",
        [
            [_member("max", enabled=True), _member("neo", enabled=True)],
            [_member("neo")],
            [_member("neo"), _member("sarah", enabled=False), _member("ghost", enabled=False)],
        ],
        ids=["all-enabled", "enabled-omitted", "disabled-outside-the-roster"],
    )
    def test_accepts_and_writes(self, client, mock_squad_profile, route, members):
        resp, write = _send(client, mock_squad_profile, route, members)

        assert resp.status_code == (200 if route == "update" else 201), resp.text
        write.assert_awaited_once()

    @pytest.mark.parametrize(
        "offenders",
        [
            [_member("ghost", enabled=True)],
            # omitted ``enabled`` is enabled; ``sarah`` is declared but disabled in the roster
            [_member("ghost"), _member("sarah")],
        ],
        ids=["one", "several"],
    )
    def test_refuses_and_names_every_offender(self, client, mock_squad_profile, route, offenders):
        resp, write = _send(client, mock_squad_profile, route, [_member("neo"), *offenders])

        assert resp.status_code == 422, resp.text
        error = resp.json()["detail"]["error"]
        assert error["code"] == "PROFILE_VALIDATION_ERROR"
        names = ", ".join(repr(o["agent_id"]) for o in offenders)
        assert error["message"] == f"not in the deployed-agent roster: {names}"
        write.assert_not_awaited()

    @pytest.mark.parametrize(
        "content",
        [
            None,
            "",
            "instances: [",
            "- id: neo",
            "instances: {neo: {enabled: true}}",
            "instances: [neo]",
            "instances: [{enabled: true}]",
            "instances: [{id: neo}]",
            "instances: [{id: neo, enabled: 'yes please'}]",
            "instances: [{id: neo, enabled: true}, {id: neo, enabled: false}]",
        ],
        ids=[
            "missing",
            "empty",
            "not-yaml",
            "not-a-mapping",
            "instances-not-a-list",
            "entry-not-a-mapping",
            "no-id",
            "no-enabled",
            "enabled-not-a-bool",
            "id-twice",
        ],
    )
    def test_a_roster_that_cant_be_read_is_the_services_failure(
        self, client, mock_squad_profile, roster, route, content
    ):
        if content is None:
            roster.unlink()
        else:
            roster.write_text(content)

        resp, write = _send(client, mock_squad_profile, route, [_member("neo")])

        assert resp.status_code == 500, resp.text
        assert resp.json()["detail"]["error"]["code"] == "DEPLOYED_ROSTER_UNREADABLE"
        write.assert_not_awaited()

    def test_an_unreadable_roster_is_the_services_failure(
        self, client, mock_squad_profile, roster, route
    ):
        # A directory where the file should be fails to read for any user, root included.
        roster.unlink()
        roster.mkdir()

        resp, write = _send(client, mock_squad_profile, route, [_member("neo")])

        assert resp.status_code == 500, resp.text
        assert resp.json()["detail"]["error"]["code"] == "DEPLOYED_ROSTER_UNREADABLE"
        write.assert_not_awaited()

    def test_reads_the_file_the_configuration_names(
        self, client, mock_squad_profile, roster, route, monkeypatch
    ):
        """An override of ``agent.instances_file`` is what counts, not the repository's file."""
        override = roster.with_name("deployed.yaml")
        override.write_text("instances: [{id: only-here, enabled: true}]")
        for name, value in _REQUIRED_SELECTORS.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("SQUADOPS__AGENT__INSTANCES_FILE", str(override))
        client.app.state.config = load_config()

        resp, _ = _send(client, mock_squad_profile, route, [_member("only-here")])
        assert resp.status_code < 300, resp.text

        resp, _ = _send(client, mock_squad_profile, route, [_member("neo")])
        assert resp.status_code == 422, resp.text


def test_an_update_that_submits_no_members_doesnt_read_the_roster(
    client, mock_squad_profile, roster
):
    """A rename writes no members, so neither a stored one nor the roster can refuse it."""
    roster.unlink()

    resp = client.put("/api/v1/squad-profiles/full", json={"name": "Renamed"})

    assert resp.status_code == 200, resp.text
    mock_squad_profile.update_profile.assert_awaited_once()


def test_the_shipped_roster_passes_the_strict_reader():
    shipped = Path(__file__).parents[3] / "agents" / "instances" / "instances.yaml"

    assert "neo" in read_enabled_agent_ids(shipped)
