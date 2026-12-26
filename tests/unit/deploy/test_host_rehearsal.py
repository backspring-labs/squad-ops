"""What a rehearsal is told, and what it leaves (SIP-0119 §3.8). The containers themselves are tried
by hand on a real revision and backup, as the pull request records."""

from __future__ import annotations

import io
import tarfile

import pytest

from adapters.deploy.environment import Environment
from adapters.deploy.rehearsal import Rehearsal

COMPOSE = """
services:
  runtime-api:
    image: ${RUNTIME_IMAGE:-the/runtime}
    environment: {A: "${API_KEY:?}", B: "$${NOT_OURS}", C: "${REALM}", D: "${LEVEL:-info}", E: "${SIZE:-1g}"}
  console:
    env_file: [.env.console, {path: more/extra.env, required: false}]
  other: {env_file: .env.other}
"""
LOCK = "continuum: {git_url: 'https://example.test/c.git', ref: abc123}\n"


class Revisions:
    """Git's archive of a revision, without git."""

    def archive(self, _revision: str, to) -> None:
        with tarfile.open(to, "w") as tar:
            for name, text in {
                "docker-compose.yml": COMPOSE,
                "console/continuum.lock": LOCK,
                "more/kept.txt": "x",
            }.items():
                held = tarfile.TarInfo(name)
                held.size = len(text)
                tar.addfile(held, io.BytesIO(text.encode()))


@pytest.fixture
def prepared(tmp_path):
    deploy = tmp_path / "deploy"
    (deploy / "infra").mkdir(parents=True)
    (deploy / "infra/deploy_credentials.json").write_text('{"credentials": [{"env": "API_KEY"}]}')
    (deploy / ".env").write_text("API_KEY=the-deploys-own-key\nREALM=local\nSIZE=2g\nUNASKED=1\n")
    rehearsal = Rehearsal(None, Revisions(), Environment(deploy), state=tmp_path, database=None)
    where = tmp_path / "reh"
    where.mkdir()
    rehearsal._tree_of("a" * 40, where / "tree")
    settings = rehearsal._settings(where / "tree", where)
    return where, dict(line.split("=", 1) for line in settings.read_text().splitlines())


def test_a_rehearsal_is_told_the_deploys_settings_and_none_of_its_credentials(prepared):
    """Bug caught: a revision nobody has deployed yet, started with a key of the deploy's."""
    where, told = prepared
    assert (told["REALM"], told["SIZE"]) == ("local", "2g")
    assert told["API_KEY"] and "the-deploys-own-key" not in str(told)
    assert (where / "settings.env").stat().st_mode & 0o777 == 0o600


def test_the_compose_files_own_defaults_stand_where_the_deploy_sets_nothing(prepared):
    """Bug caught: a made-up value for a volume's or an image's name, which Compose refuses."""
    _, told = prepared
    assert not {"RUNTIME_IMAGE", "LEVEL", "UNASKED"} & set(told)


def test_the_continuum_built_is_the_revisions_own(prepared):
    _, told = prepared
    assert (told["CONTINUUM_GIT_URL"], told["CONTINUUM_REF"]) == (
        "https://example.test/c.git",
        "abc123",
    )


def test_a_file_the_deploy_keeps_out_of_git_is_empty_in_a_rehearsal(prepared):
    """Bug caught: Compose reads no service while one of them names a file that isn't there."""
    where, _ = prepared
    for name in (".env.console", ".env.other", "more/extra.env"):
        assert (where / "tree" / name).read_text() == ""
