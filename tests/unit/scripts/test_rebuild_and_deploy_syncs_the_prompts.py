"""``rebuild_and_deploy.sh`` gives the prompts to LangFuse, run whole against a stand-in (#3770).

What bug would this catch? LangFuse's secret key on the uploader's command line, where every account on
the box can read it for as long as the sync takes. It reads every trace and writes the prompts the
agents run.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.unit.scripts.deploy_in_a_box import deploy

DOTENV = """SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER=langfuse
SQUADOPS__LANGFUSE__PUBLIC_KEY=example-public
SQUADOPS__LANGFUSE__SECRET_KEY=example-secret
"""
RESTART = "docker compose up -d --wait max"


def test_the_uploader_gets_its_keys_and_no_call_shows_the_secret_one(tmp_path):
    done = deploy(tmp_path, dotenv=DOTENV)

    assert done.returncode == 0, done.said
    assert (tmp_path / "uploader-keys").read_text() == "example-public example-secret"
    assert [call for call in done.calls if "example-secret" in call] == []
    assert done.first("upload_prompts_to_langfuse.py --environment production") < done.first(
        RESTART
    )
    assert "Prompt assets synced" in done.said and "(1 assets)" in done.said


def test_a_refused_sync_fails_the_deploy_and_names_the_file_that_says_why(tmp_path):
    """Bug caught: the message naming a file that isn't there. Each deploy's log has a name of its own:
    the one fixed name in /tmp could be made first by another account, and then no sync ran."""
    done = deploy(tmp_path, dotenv=DOTENV, registry_says="401 Unauthorized")

    assert done.returncode != 0
    (named,) = re.findall(r"Prompt sync FAILED \(see (\S+)\)", done.said)
    assert Path(named).parent == tmp_path / "tmp"
    assert "401 Unauthorized" in Path(named).read_text()
    assert [call for call in done.calls if call.startswith(RESTART)] == []
