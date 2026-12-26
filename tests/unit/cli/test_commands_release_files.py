"""``squadops release-files`` (SIP-0119 §6.5; #3547), against the deploy service's own routes, scan and
store."""

from __future__ import annotations

import hashlib
import json

import pytest
from typer.testing import CliRunner

from squadops.cli import exit_codes
from squadops.cli.client import APIClient
from squadops.cli.commands import release_files
from squadops.cli.config import CLIConfig
from squadops.cli.main import app
from squadops.deploy.release_files import pack
from tests.unit.deploy.test_release_files import (
    DATABASE,
    PREPARER,
    REVIEWER,
    clock,
    deploy,
    files,
    http,
    state,
)

__all__ = ["clock", "deploy", "files", "http", "state"]


@pytest.fixture
def run(http, monkeypatch):
    def command(who: dict[str, str], *args: str, fails: int = 0) -> str:
        def client(_ctx) -> APIClient:
            http.headers.update(who)
            return APIClient(CLIConfig(), client=http)

        monkeypatch.setattr(release_files, "_get_client", client)
        monkeypatch.setattr(APIClient, "close", lambda _self: None)
        result = CliRunner(env={"COLUMNS": "250"}).invoke(app, list(args))
        assert result.exit_code == fails, result.output
        return result.output

    return command


def _file(tmp_path, text: str) -> str:
    path = tmp_path / "records.tar.gz"
    path.write_bytes(pack({"release.json": b"{}\n", "cycles/a.json": text.encode()}))
    return str(path)


def test_a_clean_file_is_kept_and_the_reviewer_fetches_the_same_bytes(run, tmp_path):
    asked = run(
        PREPARER, "--format", "json", "release-files", "submit", _file(tmp_path, "nothing here\n")
    )
    sha256 = json.loads(asked)["sha256"]

    said = run(REVIEWER, "release-files", "show", sha256)
    assert "files: 2" in said and "PIN_TOKEN" in said  # too short to look for, and named
    out = tmp_path / "fetched.tar.gz"
    run(REVIEWER, "release-files", "fetch", sha256, "--out", str(out))
    assert hashlib.sha256(out.read_bytes()).hexdigest() == sha256


def test_a_finding_is_printed_by_file_and_line_and_never_by_value(run, tmp_path):
    said = run(
        PREPARER,
        "release-files",
        "submit",
        _file(tmp_path, f"one\ntwo {DATABASE}\n"),
        fails=exit_codes.VALIDATION_ERROR,
    )
    assert "cycles/a.json" in said and "2" in said and "POSTGRES_PASSWORD" in said
    assert DATABASE not in said


def test_the_reviewer_cant_submit_and_a_file_nobody_scanned_cant_be_fetched(run, tmp_path):
    path = _file(tmp_path, "nothing here\n")
    run(REVIEWER, "release-files", "submit", path, fails=exit_codes.AUTH_ERROR)
    out = tmp_path / "fetched.tar.gz"
    ask = ["release-files", "fetch", "0" * 64, "--out", str(out)]
    run(REVIEWER, *ask, fails=exit_codes.NOT_FOUND)
    assert not out.exists()


def test_bytes_that_arent_the_file_asked_for_arent_written(run, tmp_path, monkeypatch):
    monkeypatch.setattr(APIClient, "download", lambda _self, _path: (b"another file", ""))
    out = tmp_path / "fetched.tar.gz"
    ask = ["release-files", "fetch", "0" * 64, "--out", str(out)]
    assert "nothing is written" in run(REVIEWER, *ask, fails=exit_codes.GENERAL_ERROR)
    assert not out.exists()
