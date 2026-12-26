"""The deploy's environment file, read and changed by the deploy service (SIP-0119 §3.5)."""

from __future__ import annotations

import json

import pytest

from adapters.deploy.environment import Environment
from squadops.ports.deploy import DeployHostError

OLD, NEW = "0" * 48, "1" * 48


def _deploy(tmp_path, env: str) -> Environment:
    (tmp_path / "infra").mkdir()
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets/db.txt").write_text(f"<{OLD}>")
    (tmp_path / "infra/deploy_credentials.json").write_text(
        json.dumps(
            {
                "credentials": [
                    {
                        "env": "POSTGRES_PASSWORD",
                        "secret_file": "secrets/db.txt",
                        "secret_format": "<{value}>",
                    },
                    {"env": "SESSION_SIGNER"},
                ]
            }
        )
    )
    (tmp_path / ".env").write_text(env)
    return Environment(tmp_path)


def test_a_new_password_changes_its_line_and_its_file_and_nothing_else(tmp_path):
    env = f"# note\nA=1\nPOSTGRES_PASSWORD={OLD}\nPOSTGRES_PASSWORD_HINT=x\nB=2\n"
    environment = _deploy(tmp_path, env)
    environment.set_database_password(NEW)
    assert (tmp_path / ".env").read_text() == env.replace(OLD, NEW)
    assert (tmp_path / "secrets/db.txt").read_text() == f"<{NEW}>"
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "secrets/db.txt").stat().st_mode & 0o777 == 0o600
    assert environment.holds("POSTGRES_PASSWORD", NEW)


@pytest.mark.parametrize("times", [0, 2])
def test_a_file_that_doesnt_set_the_password_once_is_left_alone(tmp_path, times):
    env = "A=1\n" + f"POSTGRES_PASSWORD={OLD}\n" * times
    environment = _deploy(tmp_path, env)
    with pytest.raises(DeployHostError, match=f"sets POSTGRES_PASSWORD {times} times"):
        environment.set_database_password(NEW)
    assert (tmp_path / ".env").read_text() == env
    assert (tmp_path / "secrets/db.txt").read_text() == f"<{OLD}>"


def test_what_isnt_shown_and_what_a_rehearsal_may_be_given_dont_overlap(tmp_path):
    """The rehearsal gets the settings, so a credential missed here is one it is handed."""
    environment = _deploy(
        tmp_path,
        "POSTGRES_PASSWORD=registered-value\nSESSION_SIGNER=registered-as-well\n"
        "SQUADOPS__LANGFUSE__SECRET_KEY=named-as-one\nCACHE=redis://:in-an-address@redis:6379\n"
        "SQUADOPS__LLM__URL=http://engine:8080\nSHORT_KEY=abc\n",
    )
    assert environment.secrets() == {
        "registered-value",
        "registered-as-well",
        "named-as-one",
        "redis://:in-an-address@redis:6379",
    }
    assert environment.settings() == {"SQUADOPS__LLM__URL": "http://engine:8080"}


def test_a_value_the_deploy_lacks_is_an_error_that_names_it(tmp_path):
    with pytest.raises(DeployHostError, match="doesn't hold SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET"):
        _deploy(tmp_path, "A=1\n").value("SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET")
