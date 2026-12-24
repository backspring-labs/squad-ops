"""
Unit tests for project commands (SIP-0065 §6.3).
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from squadops.cli import exit_codes
from squadops.cli.client import CLIError
from squadops.cli.main import app

runner = CliRunner()


def _mock_client(return_value):
    """Patch APIClient to return a mock with fixed get/post return values."""
    mock = MagicMock()
    mock.get.return_value = return_value
    return mock


class TestProjectsList:
    @patch("squadops.cli.commands.projects._get_client")
    def test_table_output(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            [
                {"project_id": "hello_squad", "name": "Hello Squad", "description": "Test project"},
            ]
        )
        result = runner.invoke(app, ["projects", "list"])
        assert result.exit_code == 0
        assert "hello_squad" in result.output

    @patch("squadops.cli.commands.projects._get_client")
    def test_json_output(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            [
                {"project_id": "hello_squad", "name": "Hello Squad", "description": "Test"},
            ]
        )
        result = runner.invoke(app, ["--json", "projects", "list"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)
        assert data[0]["project_id"] == "hello_squad"

    @patch("squadops.cli.commands.projects._get_client")
    def test_ls_alias(self, mock_get_client):
        mock_get_client.return_value = _mock_client([])
        result = runner.invoke(app, ["projects", "ls"])
        assert result.exit_code == 0

    @patch("squadops.cli.commands.projects._get_client")
    def test_quiet_mode(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            [
                {"project_id": "p1", "name": "P1", "description": "D"},
            ]
        )
        result = runner.invoke(app, ["--quiet", "projects", "list"])
        assert result.exit_code == 0
        assert "p1" in result.output


class TestProjectsShow:
    @patch("squadops.cli.commands.projects._get_client")
    def test_show(self, mock_get_client):
        mock_get_client.return_value = _mock_client(
            {"project_id": "hello_squad", "name": "Hello Squad", "description": "Test"}
        )
        result = runner.invoke(app, ["projects", "show", "hello_squad"])
        assert result.exit_code == 0
        assert "hello_squad" in result.output

    @patch("squadops.cli.commands.projects._get_client")
    def test_not_found(self, mock_get_client):
        mock = MagicMock()
        mock.get.side_effect = CLIError("not found", exit_codes.NOT_FOUND)
        mock_get_client.return_value = mock
        result = runner.invoke(app, ["projects", "show", "nope"])
        assert result.exit_code == exit_codes.NOT_FOUND

    @pytest.mark.parametrize(
        ("source", "profile", "expected", "calls"),
        [
            ({"repo_uri": "x"}, "recorded", ["missing_environment\tdisclosed\tverification"], 2),
            ({"repo_uri": "x"}, None, ["has no derived profile"], 2),
            (None, None, [], 1),
        ],
        ids=["each gap with what it stops", "a baseline from before profiles", "a sample app"],
    )
    @patch("squadops.cli.commands.projects._get_client")
    def test_show_reports_a_repository_backed_projects_gaps(
        self, mock_get_client, source, profile, expected, calls
    ):
        """H.4, contract 8: `projects show` reports the gaps. Bugs caught: show failing for a
        Project with no profile; a sample application asked for one; a gap printed without what
        it stops."""
        from tests.fixtures.shared_contract.repository import recorded

        project = {"project_id": "prj-tally", "name": "Tally", "description": "", "source": source}
        answer = (
            {"project_id": "prj-tally", "document": recorded("derived_profile", "valid")}
            if profile
            else CLIError("not found", exit_codes.NOT_FOUND)
        )
        mock = MagicMock()
        mock.get.side_effect = [project, answer]
        mock_get_client.return_value = mock

        result = runner.invoke(app, ["--quiet", "projects", "show", "prj-tally"])

        assert result.exit_code == 0, result.output
        assert all(line in result.output for line in expected)
        assert mock.get.call_count == calls


_IMPORT_ARGS = [
    "projects",
    "import",
    "--repo",
    "https://code.example.invalid/tally/tally.git",
    "--name",
    "Tally",
    "--base-ref",
    "refs/heads/main",
    "--contribution-mode",
    "review_request",
    "--owner",
    "Tally Maintainer",
    "--delegate",
    "contribution",
    "--delegate",
    "candidate_acceptance",
]


class TestProjectsImport:
    """SIP-0112 E.4.1 (D.5, D.6). Bugs caught: a flag dropped between the command line and the
    body; a retry minting a fresh key, so a dropped connection registers twice; a failure
    printed without the key a safe retry needs."""

    @patch("squadops.cli.commands.projects._get_client")
    def test_the_body_carries_every_flag_and_a_minted_key_is_printed(self, mock_get_client):
        client = MagicMock()
        client.post.side_effect = lambda path, json: {
            "project": {
                "project_id": "prj-tally",
                "lifecycle_status": "REGISTERING",
                "record_version": 1,
            },
            "idempotency_key": json["idempotency_key"],
            "replayed": False,
        }
        mock_get_client.return_value = client

        result = runner.invoke(app, _IMPORT_ARGS)

        [(path,), kwargs] = client.post.call_args
        body = kwargs["json"]
        assert (result.exit_code, path) == (0, "/api/v1/projects")
        assert body["origin"] == {"mode": "import"}
        assert body["source"] == {
            "repo_uri": "https://code.example.invalid/tally/tally.git",
            "base_ref": "refs/heads/main",
            "contribution_mode": "review_request",
            "repository_root": ".",
        }
        assert body["ownership"]["delegated_actions"] == ["contribution", "candidate_acceptance"]
        assert "project_id" not in body
        assert body["idempotency_key"].startswith("cli-")
        assert "registered: prj-tally REGISTERING" in result.output
        assert body["idempotency_key"] in result.output

    @patch("squadops.cli.commands.projects._get_client")
    def test_a_given_key_is_resent_and_a_failure_names_it(self, mock_get_client):
        client = MagicMock()
        client.post.side_effect = CLIError("422 LOCATOR_REFUSED", exit_codes.GENERAL_ERROR)
        mock_get_client.return_value = client

        result = runner.invoke(app, [*_IMPORT_ARGS, "--idempotency-key", "import-7"])

        assert client.post.call_args.kwargs["json"]["idempotency_key"] == "import-7"
        assert result.exit_code == exit_codes.GENERAL_ERROR
        assert "idempotency key import-7" in result.output


class TestProjectsValidate:
    """SIP-0112 E.4.2. Bug caught: a failed validation exiting 0, so a script that registers
    and validates carries on with a Project that can never run a Cycle."""

    @pytest.mark.parametrize(
        ("status", "commit", "diagnostic", "exit_code", "shown"),
        [
            ("READY", "c" * 40, None, 0, "prj-tally READY: " + "c" * 40),
            ("FAILED_REGISTRATION", None, "clone: denied", 1, "FAILED_REGISTRATION: clone: denied"),
        ],
    )
    @patch("squadops.cli.commands.projects._get_client")
    def test_the_outcome_is_printed_and_a_failure_exits_nonzero(
        self, mock_get_client, status, commit, diagnostic, exit_code, shown
    ):
        client = MagicMock()
        client.post.return_value = {
            "project": {
                "project_id": "prj-tally",
                "lifecycle_status": status,
                "development_baseline_commit": commit,
                "validation_diagnostic": diagnostic,
            },
            "idempotency_key": "v-1",
            "replayed": False,
        }
        mock_get_client.return_value = client

        result = runner.invoke(
            app, ["projects", "validate", "prj-tally", "--idempotency-key", "v-1"]
        )

        assert client.post.call_args.args == ("/api/v1/projects/prj-tally/validate",)
        assert client.post.call_args.kwargs == {"json": {"idempotency_key": "v-1"}}
        assert result.exit_code == exit_code
        assert shown in result.output


class TestProjectsConfigure:
    """SIP-0112 E.4.2. Bug caught: a recording sent against no revision, so the server's version
    precondition can't refuse a concurrent one; the file's other keys leaking into the body."""

    @patch("squadops.cli.commands.projects._get_client")
    def test_the_current_revision_is_read_and_sent_as_the_expected_one(
        self, mock_get_client, tmp_path
    ):
        spec = tmp_path / "dev.yaml"
        spec.write_text("technical: {project_type: service}\nnotes: ignored\n")
        client = MagicMock()
        client.get.return_value = {"development_configuration_revision": 3}
        client.post.return_value = {
            "configuration": {
                "revision": 4,
                "document": {"configuration": {"instruction_sources": [{}]}},
            },
            "idempotency_key": "c-1",
            "replayed": False,
        }
        mock_get_client.return_value = client

        result = runner.invoke(
            app, ["projects", "configure", "prj-tally", "-f", str(spec), "--idempotency-key", "c-1"]
        )

        assert result.exit_code == 0, result.output
        assert client.post.call_args.kwargs["json"] == {
            "idempotency_key": "c-1",
            "expected_revision": 3,
            "technical": {"project_type": "service"},
        }
        assert "revision 4 (1 instruction source(s) found" in " ".join(result.output.split())

    def test_an_unreadable_file_exits_before_any_call(self, tmp_path):
        result = runner.invoke(
            app, ["projects", "configure", "prj-tally", "-f", str(tmp_path / "missing.yaml")]
        )
        assert result.exit_code == 2


class TestCyclesCreateSourcePrecondition:
    """SIP-0112 §D.3. Bug caught: the expected baseline sent as a --set override inside the
    execution overrides, where the server neither types nor checks it."""

    @patch("squadops.cli.commands.cycles._get_client")
    def test_the_expected_baseline_travels_as_the_typed_precondition(self, mock_get_client):
        client = MagicMock()
        client.post.return_value = {
            "cycle_id": "cyc_1",
            "run_id": "run_1",
            "status": "queued",
            "resolved_config_hash": "",
            "source_context": {
                "project_id": "prj-tally",
                "development_baseline_commit": "c" * 40,
                "development_configuration_revision": 2,
            },
        }
        mock_get_client.return_value = client

        result = runner.invoke(
            app,
            [
                "cycles", "create", "prj-tally", "--squad-profile", "smoke",
                "--request-profile", "selftest", "--expect-baseline", "c" * 40,
                "--expect-configuration", "2",
            ],
        )  # fmt: skip

        body = client.post.call_args.kwargs["json"]
        assert result.exit_code == 0, result.output
        assert body["source_precondition"] == {
            "development_baseline_commit": "c" * 40,
            "development_configuration_revision": 2,
        }
        assert "source_precondition" not in body["execution_overrides"]
        assert "pinned prj-tally at cccccccccccc, configuration revision 2" in " ".join(
            result.output.split()
        )

    def test_a_configuration_without_a_baseline_is_refused_before_any_call(self):
        result = runner.invoke(
            app,
            [
                "cycles",
                "create",
                "prj-tally",
                "--squad-profile",
                "smoke",
                "--expect-configuration",
                "2",
            ],
        )
        assert result.exit_code == 1


class TestProjectsSync:
    """#2606. Bug caught: the operator's table filing the squad's own merged files as outside
    change, or dropping them, so a sync can't say who changed what."""

    @patch("squadops.cli.commands.projects._get_client")
    def test_the_squads_integrated_paths_are_named_apart_from_outside_change(
        self, get_client, monkeypatch
    ):
        # Read at a width that holds each row on one line: at 80 the second path wraps onto a
        # row of its own.
        from rich.console import Console

        monkeypatch.setattr("squadops.cli.output._console", Console(width=200))
        client = MagicMock()
        client.post.return_value = {
            "document": {
                "baseline_commit": "4" * 40,
                "upstream_commit": "b" * 40,
                "drift": {
                    "changed": {"instructions": ["CLAUDE.md"], "source": ["src/c/__init__.py"]},
                    "integrated": [
                        {"cycle_id": "cyc_709e3a912150", "run_id": "run_7", "commit": "2" * 40,
                         "changed": {"source": ["src/c/cli.py", "tests/test_cli_version.py"]}},
                    ],
                    "relevant": ["instructions"],
                },
                "contributions": [],
            }
        }  # fmt: skip
        get_client.return_value = client

        result = runner.invoke(app, ["projects", "sync", "prj-z"])

        assert result.exit_code == 0, result.output
        rows = [" ".join(line.replace("│", " ").split()) for line in result.output.splitlines()]
        assert "source 1 src/c/__init__.py" in rows
        assert "source, by cyc_709e3a912150 2 src/c/cli.py, tests/test_cli_version.py" in rows
        assert "evidence to revalidate: instructions" in " ".join(rows)


class TestBaselineCaptureBound:
    """#2605, entered at the CLI over the real API client."""

    def _invoke(self, handler, *args):
        import httpx

        from squadops.cli.client import APIClient
        from squadops.cli.config import CLIConfig

        api = APIClient(
            CLIConfig(timeout=30, long_timeout=1234),
            client=httpx.Client(
                transport=httpx.MockTransport(handler), base_url="http://api", timeout=30
            ),
        )
        with patch("squadops.cli.commands.projects._get_client", return_value=api):
            return runner.invoke(app, ["--json", "projects", "baseline", "prj-tally", *args])

    def test_a_capture_waits_for_the_long_bound_and_a_read_for_the_default(self):
        """Bug caught: the capture sent under the 30 s default, so it reads as failed while the
        server runs the product's install and checks (#2605's `demo-b-baseline-1`); or every
        request given the long bound, so a dead server takes 30 minutes to say so."""
        seen = []

        def handler(request):
            import httpx

            seen.append((request.method, request.extensions["timeout"]["read"]))
            return httpx.Response(200, json={"document": {}, "replayed": False})

        captured = self._invoke(handler, "--capture", "--idempotency-key", "cap-1")
        read = self._invoke(handler)

        assert (captured.exit_code, read.exit_code) == (0, 0), captured.output + read.output
        assert seen == [("POST", 1234), ("GET", 30)]

    def test_a_capture_that_times_out_names_its_key_once_and_how_to_read_it(self):
        """Bug caught: the timeout printed as a bare failure, or the key printed twice."""

        def handler(request):
            import httpx

            raise httpx.ReadTimeout("timed out", request=request)

        result = self._invoke(handler, "--capture", "--idempotency-key", "cap-2")

        said = " ".join(result.output.split())  # as printed, unwrapped
        assert result.exit_code == exit_codes.NETWORK_ERROR
        assert "timed out after 1234s: it may still complete on the server" in said
        assert said.count("cap-2") == 1


class TestProjectsUnintegrated:
    """SIP-0109 §24dc (#2863): the supervisor's gate on a draft, read from the CLI."""

    @patch("squadops.cli.commands.projects.print_table")
    @patch("squadops.cli.commands.projects._get_client")
    def test_each_increment_is_a_row_with_where_it_stands(self, mock_get_client, table):
        """Bugs caught: the route's path wrong; a standing or review request dropped from the
        row, so the supervisor can't say why it waits; a title that isn't one printed as null."""
        client = _mock_client(
            [
                {"campaign_id": "cmp_a", "campaign_state": "completed", "cycle_id": "cyc_1",
                 "title": "Tags", "commit": "c" * 40, "standing": "contribution_pending",
                 "review_url": "https://forge.example.invalid/pull/3"},
                {"campaign_id": "cmp_b", "campaign_state": "building", "cycle_id": "cyc_2",
                 "title": None, "commit": "d" * 40, "standing": "not_contributed",
                 "review_url": None},
            ]
        )  # fmt: skip
        mock_get_client.return_value = client

        result = runner.invoke(app, ["projects", "unintegrated", "prj-shelfnote"])

        assert result.exit_code == 0, result.output
        client.get.assert_called_once_with("/api/v1/projects/prj-shelfnote/unintegrated-increments")
        headers, rows = table.call_args.args
        assert headers == ["Campaign", "Cycle", "Title", "Standing", "Review request"]
        assert rows == [
            ["cmp_a", "cyc_1", "Tags", "contribution_pending", "https://forge.example.invalid/pull/3"],
            ["cmp_b", "cyc_2", "—", "not_contributed", "—"],
        ]  # fmt: skip

    @patch("squadops.cli.commands.projects._get_client")
    def test_an_empty_set_says_everything_is_integrated(self, mock_get_client):
        """The edge a gate reads. Bug caught: an empty table read as a failed read."""
        mock_get_client.return_value = _mock_client([])

        result = runner.invoke(app, ["projects", "unintegrated", "prj-shelfnote"])

        assert result.exit_code == 0
        assert "every accepted increment is in its integrated commit" in result.output

    @patch("squadops.cli.commands.projects._get_client")
    def test_a_refusal_is_an_error_exit(self, mock_get_client):
        """Bug caught: a sample application's 409 printed as an empty, passing gate."""
        mock = MagicMock()
        mock.get.side_effect = CLIError("NO_SOURCE_REPOSITORY: a sample application", 1)
        mock_get_client.return_value = mock

        result = runner.invoke(app, ["projects", "unintegrated", "group_run"])

        assert result.exit_code == 1
        assert "every accepted increment" not in result.output


class TestProjectsCheckIntegration:
    """SIP-0112 H.30 (#2862): the draft's integration check, from the CLI."""

    @patch("squadops.cli.commands.projects.print_table")
    @patch("squadops.cli.commands.projects._get_client")
    def test_a_waiting_row_and_an_unread_merge_are_both_printed(self, mock_get_client, table):
        """Bugs caught: the route's path or body wrong; a token sent that wasn't asked for; the
        unread reason dropped, so a waiting row reads as an ordinary wait."""
        client = MagicMock()
        client.post.return_value = {
            "project_id": "prj-shelfnote", "clear": False, "revalidated_at": None,
            "next_step": None, "validation_failed": None,
            "merge_state_unread": {"reason": "no_token", "message": "no token for prj-shelfnote"},
            "remaining": [{"campaign_id": "cmp_a", "cycle_id": "cyc_1",
                           "waits_on": "merge_state_unread", "clears_when": "pass a token"}],
        }  # fmt: skip
        mock_get_client.return_value = client

        result = runner.invoke(app, ["projects", "check-integration", "prj-shelfnote"])

        assert result.exit_code == 0, result.output
        client.post.assert_called_once_with(
            "/api/v1/projects/prj-shelfnote/integration-check", json={}
        )
        assert "merge_state_unread: no_token" in " ".join(result.output.split())
        assert table.call_args.args[1] == [["cmp_a", "cyc_1", "merge_state_unread", "pass a token"]]

    @patch("squadops.cli.commands.projects._get_client")
    def test_a_refusal_is_an_error_exit(self, mock_get_client):
        """Bug caught: a sample application's 409 printed as a clear gate."""
        mock = MagicMock()
        mock.post.side_effect = CLIError("NO_SOURCE_REPOSITORY: a sample application", 1)
        mock_get_client.return_value = mock

        result = runner.invoke(app, ["projects", "check-integration", "group_run"])

        assert result.exit_code == 1
        assert "every accepted increment" not in result.output


class TestProjectsHistory:
    """SIP-0112 E.4.5 (#2709): ``squadops projects history``."""

    @patch("squadops.cli.commands.projects._get_client")
    def test_each_change_is_a_row_in_order_under_the_current_version(self, mock_get_client):
        """Bugs caught: the command reading another route than the history's, or a row dropping
        the version or the actor an operator reads a conflict by."""
        mock_get_client.return_value = _mock_client(
            {
                "project_id": "prj-tally",
                "record_version": 2,
                "events": [
                    {"operation": "register", "record_version": 1, "actor": "owner",
                     "recorded_at": "2026-12-10T10:00:00Z"},
                    {"operation": "contribute", "record_version": 2, "actor": "supervisor",
                     "recorded_at": "2026-12-10T11:00:00Z"},
                ],
            }
        )  # fmt: skip

        result = runner.invoke(app, ["projects", "history", "prj-tally"])

        assert result.exit_code == 0
        mock_get_client.return_value.get.assert_called_once_with(
            "/api/v1/projects/prj-tally/history"
        )
        assert "prj-tally at record version 2" in result.output
        assert result.output.index("register") < result.output.index("contribute")
        assert "supervisor" in result.output

    @patch("squadops.cli.commands.projects._get_client")
    def test_an_unknown_project_exits_not_found(self, mock_get_client):
        mock = MagicMock()
        mock.get.side_effect = CLIError("not found", exit_codes.NOT_FOUND)
        mock_get_client.return_value = mock

        result = runner.invoke(app, ["projects", "history", "nope"])

        assert result.exit_code == exit_codes.NOT_FOUND


class TestProjectsArchiveAndRestore:
    """SIP-0112 E.4.5 (#2709): ``squadops projects archive`` and ``restore``."""

    @pytest.mark.parametrize(
        ("args", "route", "body"),
        [
            (["archive", "prj-tally", "--expected-version", "4", "--reason", "retired",
              "--idempotency-key", "a-1"],
             "/api/v1/projects/prj-tally/archive",
             {"idempotency_key": "a-1", "expected_version": 4, "reason": "retired"}),
            (["restore", "prj-tally", "--expected-version", "5", "--idempotency-key", "r-1"],
             "/api/v1/projects/prj-tally/restore",
             {"idempotency_key": "r-1", "expected_version": 5}),
        ],
        ids=["archive", "restore"],
    )  # fmt: skip
    @patch("squadops.cli.commands.projects._get_client")
    def test_each_act_posts_its_version_and_key(self, mock_get_client, args, route, body):
        """Bugs caught: the expected version or the key not reaching the route, so a retry
        applies twice or a stale archive lands."""
        mock = MagicMock()
        mock.post.return_value = {
            "project": {"project_id": "prj-tally", "lifecycle_status": "ARCHIVED",
                        "record_version": 5},
            "idempotency_key": body["idempotency_key"],
        }  # fmt: skip
        mock_get_client.return_value = mock

        result = runner.invoke(app, ["projects", *args])

        assert result.exit_code == 0, result.output
        mock.post.assert_called_once_with(route, json=body)

    @patch("squadops.cli.commands.projects._get_client")
    def test_a_refusal_exits_with_its_code_and_names_the_key(self, mock_get_client):
        mock = MagicMock()
        mock.post.side_effect = CLIError("STALE_PROJECT_VERSION", exit_codes.CONFLICT)
        mock_get_client.return_value = mock

        result = runner.invoke(
            app, ["projects", "archive", "prj-tally", "--expected-version", "1", "--reason", "x",
                  "--idempotency-key", "a-1"],
        )  # fmt: skip

        assert result.exit_code == exit_codes.CONFLICT
        assert "a-1" in result.output


class TestProjectsUpdate:
    @patch("squadops.cli.commands.projects._get_client")
    def test_only_the_fields_given_are_sent_with_the_version(self, mock_get_client):
        """SIP-0112 E.4.5. Bug caught: an unset field sent as empty, erasing it."""
        mock = MagicMock()
        mock.put.return_value = {
            "project": {"project_id": "prj-tally", "lifecycle_status": "READY",
                        "record_version": 4},
            "idempotency_key": "u-1",
        }  # fmt: skip
        mock_get_client.return_value = mock

        result = runner.invoke(
            app, ["projects", "update", "prj-tally", "--expected-version", "3", "--tag", "a",
                  "--tag", "b", "--idempotency-key", "u-1"],
        )  # fmt: skip

        assert result.exit_code == 0, result.output
        mock.put.assert_called_once_with(
            "/api/v1/projects/prj-tally",
            json={"idempotency_key": "u-1", "expected_version": 3, "tags": ["a", "b"]},
        )

    @patch("squadops.cli.commands.projects._get_client")
    def test_an_update_naming_no_field_is_refused_before_it_is_sent(self, mock_get_client):
        result = runner.invoke(app, ["projects", "update", "prj-tally", "--expected-version", "3"])

        assert result.exit_code == exit_codes.VALIDATION_ERROR
        mock_get_client.assert_not_called()
