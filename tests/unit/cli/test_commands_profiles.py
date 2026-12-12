"""
Unit tests for squad profile commands (SIP-0065 §6.3, SIP-0075 CRUD).
"""

import tempfile
from unittest.mock import MagicMock, patch

import pytest
import yaml
from typer.testing import CliRunner

from squadops.cli.main import app

runner = CliRunner()


def _mock_client(get_val=None, post_val=None, put_val=None, delete_val=None):
    mock = MagicMock()
    if get_val is not None:
        mock.get.return_value = get_val
    if post_val is not None:
        mock.post.return_value = post_val
    if put_val is not None:
        mock.put.return_value = put_val
    if delete_val is not None:
        mock.delete.return_value = delete_val
    return mock


class TestSquadProfilesList:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_list(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            get_val=[
                {
                    "profile_id": "sp1",
                    "name": "Default",
                    "version": 1,
                    "description": "Base",
                    "is_active": True,
                },
            ]
        )
        result = runner.invoke(app, ["squad-profiles", "list"])
        assert result.exit_code == 0
        assert "sp1" in result.output

    @patch("squadops.cli.commands.profiles._get_client")
    def test_list_shows_active_marker(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            get_val=[
                {
                    "profile_id": "sp1",
                    "name": "Default",
                    "version": 1,
                    "description": "Base",
                    "is_active": True,
                },
            ]
        )
        result = runner.invoke(app, ["squad-profiles", "list"])
        assert result.exit_code == 0
        assert "*" in result.output


class TestSquadProfilesActive:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_active(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            get_val={
                "profile_id": "sp1",
                "name": "Default",
            }
        )
        result = runner.invoke(app, ["squad-profiles", "active"])
        assert result.exit_code == 0
        assert "sp1" in result.output


class TestSquadProfilesSetActive:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_set_active(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            post_val={"status": "ok", "active_profile_id": "sp2"}
        )
        result = runner.invoke(app, ["squad-profiles", "set-active", "sp2"])
        assert result.exit_code == 0


class TestSquadProfilesCreate:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_create_from_yaml(self, mock_get_client):
        spec = {
            "name": "Test Profile",
            "description": "Test desc",
            "agents": [
                {"agent_id": "neo", "role": "dev", "model": "qwen2.5:7b", "serves_roles": ["dev"]},
            ],
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(spec, f)
            f.flush()
            mock_get_client.return_value = _mock_client(
                post_val={"profile_id": "test-profile", "warnings": []}
            )
            result = runner.invoke(app, ["squad-profiles", "create", "--file", f.name])
        assert result.exit_code == 0
        assert "test-profile" in result.output

    def test_create_missing_file(self):
        result = runner.invoke(
            app, ["squad-profiles", "create", "--file", "/nonexistent/profile.yaml"]
        )
        assert result.exit_code != 0

    @patch("squadops.cli.commands.profiles._get_client")
    def test_create_invalid_yaml(self, mock_get_client):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({"invalid": "no name or agents"}, f)
            f.flush()
            result = runner.invoke(app, ["squad-profiles", "create", "--file", f.name])
        assert result.exit_code != 0


def _yaml_file(spec) -> str:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        yaml.dump(spec, f)
    return f.name


_NAT = {"agent_id": "nat", "role": "strat", "model": "qwen2.5:7b", "serves_roles": ["strat"]}


class TestSquadProfilesUpdate:
    """#3504: the registry's update route had no command, so a left profile was corrected with a
    hand-written request."""

    @patch("squadops.cli.commands.profiles._get_client")
    def test_the_seed_files_entry_for_the_profile_is_what_is_sent(self, mock_get_client):
        """Bugs caught: another profile's agents sent; the file's ``profile_id`` or ``version``
        sent, which the route refuses."""
        seed_file = _yaml_file(
            {
                "active_profile": "lite",
                "profiles": [
                    {"profile_id": "lite", "name": "Lite", "version": 1, "agents": []},
                    {
                        "profile_id": "roblox",
                        "name": "Roblox",
                        "description": "d",
                        "version": 1,
                        "agents": [_NAT],
                    },
                ],
            }
        )
        client = _mock_client(put_val={"profile_id": "roblox", "version": 3, "warnings": []})
        mock_get_client.return_value = client

        result = runner.invoke(app, ["squad-profiles", "update", "roblox", "--file", seed_file])

        assert result.exit_code == 0, result.output
        client.put.assert_called_once_with(
            "/api/v1/squad-profiles/roblox",
            json={"name": "Roblox", "description": "d", "agents": [_NAT]},
        )
        assert "roblox (version 3)" in result.output

    @patch("squadops.cli.commands.profiles._get_client")
    def test_a_profiles_own_yaml_sends_only_the_fields_it_names(self, mock_get_client):
        client = _mock_client(put_val={"profile_id": "roblox", "version": 2, "warnings": []})
        mock_get_client.return_value = client

        result = runner.invoke(
            app, ["squad-profiles", "update", "roblox", "--file", _yaml_file({"agents": [_NAT]})]
        )

        assert result.exit_code == 0, result.output
        client.put.assert_called_once_with("/api/v1/squad-profiles/roblox", json={"agents": [_NAT]})

    @pytest.mark.parametrize(
        ("spec", "said"),
        [
            ({"profiles": [{"profile_id": "lite", "agents": []}]}, "name 'roblox' 0 times"),
            ({"version": 4}, "names none of 'name', 'description' and 'agents'"),
            (["not", "a", "profile"], "YAML must be a profile"),
        ],
        ids=["not-in-the-seed-file", "no-field-to-send", "not-a-mapping"],
    )
    @patch("squadops.cli.commands.profiles._get_client")
    def test_a_file_with_nothing_to_send_is_refused_before_any_request(
        self, mock_get_client, spec, said
    ):
        result = runner.invoke(
            app, ["squad-profiles", "update", "roblox", "--file", _yaml_file(spec)]
        )

        assert result.exit_code == 1
        assert said in result.output
        mock_get_client.assert_not_called()


class TestSquadProfilesClone:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_clone(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            post_val={"profile_id": "cloned-squad", "warnings": []}
        )
        result = runner.invoke(app, ["squad-profiles", "clone", "full", "--name", "Cloned Squad"])
        assert result.exit_code == 0
        assert "cloned-squad" in result.output


class TestSquadProfilesActivate:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_activate(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            post_val={"profile_id": "full", "is_active": True}
        )
        result = runner.invoke(app, ["squad-profiles", "activate", "full"])
        assert result.exit_code == 0
        assert "full" in result.output


class TestSquadProfilesDelete:
    @patch("squadops.cli.commands.profiles._get_client")
    def test_delete(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            delete_val={"status": "deleted", "profile_id": "old-squad"}
        )
        result = runner.invoke(app, ["squad-profiles", "delete", "old-squad"])
        assert result.exit_code == 0
        assert "old-squad" in result.output
