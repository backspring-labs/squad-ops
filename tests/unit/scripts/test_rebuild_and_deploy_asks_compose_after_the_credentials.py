"""The deploy's credentials are written before Compose is asked anything (#3654).

Compose refuses every question while a value it requires is missing from ``.env``. The script asked it
whether this deploy runs Ollama in a container first, and read the refusal as "no": a stopped container
stayed stopped, and the deploy ended by asking for Ollama to be started. The next try ended the same way,
because the credentials were never written.
"""

from __future__ import annotations

from tests.unit.scripts.deploy_in_a_box import CREDENTIALS, OLLAMA, deploy


def test_a_stopped_ollama_container_is_started_when_the_checkout_needs_a_new_value(tmp_path):
    """Bug caught: Compose asked before the value is written, and its refusal read as no container."""
    done = deploy(tmp_path, ollama=True)

    assert done.returncode == 0, done.said[-2000:]
    assert done.first(CREDENTIALS) < done.first("docker compose")
    assert done.changes[:2] == [CREDENTIALS, OLLAMA]


def test_a_deploy_whose_files_compose_cant_read_stops_with_its_reason_and_starts_nothing(tmp_path):
    """Bug caught: any other refusal still read as "no container". The reason was thrown away, and the
    deploy asked for Ollama to be started instead."""
    asked = "docker compose config --services"
    done = deploy(tmp_path, ollama=True, fails=(asked,))

    assert done.returncode == 1
    assert f"refused: {asked}" in done.said
    assert "Compose can't read this deploy's files" in done.said
    assert "Please start Ollama" not in done.said
    assert done.changes == [CREDENTIALS]


def test_a_deploy_that_runs_no_ollama_container_starts_none(tmp_path):
    done = deploy(tmp_path)

    assert done.returncode == 0, done.said[-2000:]
    assert OLLAMA not in done.calls
