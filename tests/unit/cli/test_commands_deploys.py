"""``squadops deploys`` (SIP-0119 §3.2), against the deploy service's own interface: each command is
sent to the real routes, over the service's in-memory world."""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from squadops.cli import exit_codes
from squadops.cli.client import APIClient
from squadops.cli.commands import deploys
from squadops.cli.config import CLIConfig, load_config
from squadops.cli.main import app
from squadops.deploy.api import create_app
from squadops.deploy.release_files import ReleaseFiles
from tests.unit.deploy.test_deploy_api import DEPLOYER, OWNER, VERIFIER, NoFiles, Realm
from tests.unit.deploy.world import A, B, C, Deployment


@pytest.fixture
def d() -> Deployment:
    deployment = Deployment()
    deployment.adopted()
    return deployment


@pytest.fixture
def run(d, monkeypatch):
    """Run one command as somebody, and give its output. ``fails`` names the exit code expected."""
    served = create_app(
        d.service,
        auth=Realm(),
        procedure=lambda: "# Recover\n",
        release_files=ReleaseFiles(NoFiles()),
    )

    def command(who: dict[str, str], *args: str, fails: int = 0) -> str:
        client = APIClient(CLIConfig(), client=TestClient(served, headers=who))
        monkeypatch.setattr(deploys, "_get_client", lambda _ctx: client)
        result = CliRunner(env={"COLUMNS": "250"}).invoke(app, list(args))
        assert result.exit_code == fails, result.output
        return result.output

    return command


def test_a_revision_from_the_owners_preview_to_its_verification(run, d):
    """Bugs caught: a preview that authorizes; an authorization that only previews; or a command
    whose body the service doesn't take."""
    said = run(OWNER, "deploys", "authorize", "deploy", C, "--hours", "8")
    assert "a preview: nothing is authorized" in said
    refused = run(DEPLOYER, "deploys", "request", "deploy", C, fails=exit_codes.CONFLICT)
    assert "not_authorized" in refused.lower()

    given = run(OWNER, "deploys", "authorize", "deploy", C, "--hours", "8", "--apply")
    assert re.search(r"authorized: auth_\w+", given)
    asked = json.loads(run(DEPLOYER, "--format", "json", "deploys", "request", "deploy", C))
    assert (asked["revision"], asked["state"]) == (C, "waiting_for_verification")
    assert f"held by {asked['record_id']}" in run(OWNER, "deploys", "current")

    said = run(VERIFIER, "deploys", "verify", asked["record_id"])
    assert "state: verified" in said and "FAIL" not in said
    now = run(OWNER, "deploys", "current")
    assert f"known good: {C}" in now and "the box: not held" in now
    assert f"a rollback returns to: {A}" in now and "recovery is needed" not in now


def test_a_failed_deploy_is_said_by_current_and_a_rollback_is_asked_for(run, d):
    d.world.script_code = 1
    record = json.loads(run(DEPLOYER, "--format", "json", "deploys", "request", "deploy", B))[
        "record_id"
    ]
    said = run(OWNER, "deploys", "current")
    assert f"recovery is needed: {record}" in said and "squadops deploys procedure" in said
    assert "start_failed" in run(OWNER, "deploys", "show", record)
    assert "waiting_for_verification" in run(DEPLOYER, "deploys", "request", "rollback", A)
    assert "rollback" in run(OWNER, "deploys", "list")


def test_a_refusal_prints_what_it_names(run, d):
    """Bug caught: a rollback refused for want of the owner's word, and the backup that the word must
    name nowhere on the screen."""
    d.deployed(B)
    said = run(DEPLOYER, "deploys", "request", "rollback", C, fails=exit_codes.CONFLICT)
    assert "not_the_rollback_target" in said.lower() and A in said


def test_a_failed_rollback_is_shown_with_what_it_found(run, d):
    """Bug caught: a record that names the writer in the way, and a command that leaves it out."""
    d.deployed(B)
    d.world.unlisted = ["role backdoor can log in", "server library pg_cron"]
    said = run(DEPLOYER, "deploys", "request", "rollback", A)
    assert "role backdoor can log in, server library pg_cron" in said


def test_a_request_sent_again_with_its_key_gives_the_same_record(run):
    ask = ("--format", "json", "deploys", "request", "deploy", B, "--idempotency-key", "again-0001")
    first, second = (json.loads(run(DEPLOYER, *ask))["record_id"] for _ in range(2))
    assert first == second


def test_the_procedure_is_printed_as_it_is_written(run):
    assert run(OWNER, "deploys", "procedure").strip() == "# Recover"


@pytest.mark.parametrize(
    ("variable", "table", "where"),
    [
        (None, "", "http://localhost:8010"),
        (None, '[deployer]\nbase_url = "http://box:8010"\n', "http://box:8010"),
        ("http://here:1", '[deployer]\nbase_url = "http://box:8010"\n', "http://here:1"),
    ],
)
def test_the_service_is_asked_at_its_own_address(monkeypatch, tmp_path, variable, table, where):
    """Bug caught: the deploy service's requests sent to the runtime API, which is what is down."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SQUADOPS_DEPLOYER_URL", raising=False)
    if variable:
        monkeypatch.setenv("SQUADOPS_DEPLOYER_URL", variable)
    (tmp_path / "squadops").mkdir()
    (tmp_path / "squadops/config.toml").write_text(f'[api]\nbase_url = "http://api:8001"\n{table}')
    assert load_config().deployer_url == where
    client = deploys._get_client(None)
    assert str(client._client.base_url).rstrip("/") == where
    client.close()
