"""The console's squad profile form sends what the profile routes take (#3681).

The form's own module (``profile.js``) runs under node, and the body it builds is posted to the
runtime's own routes, over a port that keeps what it is given.

Bugs caught: every create and update refused, because the body named a ``profile_id`` the routes
don't take and left out the ``serves_roles`` they require; an edit that takes an agent's
``skillsets`` away without a word; a field added to the routes and not to the form.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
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
from squadops.cycles.models import AgentProfileEntry, SquadProfile

pytestmark = [pytest.mark.domain_api]

_UI = Path(__file__).resolve().parents[3] / "console/continuum-plugins/squadops.squad/ui/src"

#: Every field an agent's entry has, so an edit that drops one is seen.
A_GAME_SQUAD = SquadProfile(
    profile_id="game-squad",
    name="Game Squad",
    description="Builds games",
    version=3,
    agents=(
        AgentProfileEntry("neo", "dev", "m-dev", True, {"temperature": 0.2}, ("dev", "builder")),
        AgentProfileEntry("eve", "qa", "m-qa", True, {}, ("qa",), ("fixture-qa",)),
        AgentProfileEntry("old", "data", "m-data", False, {}),
    ),
    created_at=datetime(2026, 12, 1, tzinfo=UTC),
)


@pytest.fixture
def node() -> str:
    """Node's path. CI sets one up before the suite, so its absence there fails; a box without it
    skips."""
    found = shutil.which("node")
    if found:
        return found
    if os.environ.get("CI"):
        pytest.fail("node isn't installed in CI: ci.yml sets it up before the suite")
    pytest.skip("node isn't installed")


def _form(node: str, expression: str, given: object) -> object:
    """``expression`` over ``given``, with the form's module imported, run by node."""
    program = (
        f"import * as form from {json.dumps(str(_UI / 'profile.js'))};"
        "let text = ''; for await (const part of process.stdin) text += part;"
        f"const given = JSON.parse(text); console.log(JSON.stringify({expression}));"
    )
    ran = subprocess.run(
        [node, "--input-type=module", "-e", program],
        input=json.dumps(given),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


@pytest.fixture
def runtime(tmp_path):
    """The profile routes over a port holding one profile, and everything it is asked to keep."""
    roster = tmp_path / "instances.yaml"
    roster.write_text("instances: [{id: neo, enabled: true}, {id: eve, enabled: true}]")
    kept = {A_GAME_SQUAD.profile_id: A_GAME_SQUAD}

    async def create(profile):
        kept[profile.profile_id] = profile
        return profile

    async def update(profile_id, **changes):
        given = {field: value for field, value in changes.items() if value is not None}
        kept[profile_id] = replace(kept[profile_id], **given)
        return kept[profile_id]

    port = AsyncMock()
    port.get_profile.side_effect = lambda profile_id: kept[profile_id]
    port.get_active_profile_id.return_value = None
    port.create_profile.side_effect = create
    port.update_profile.side_effect = update
    app = FastAPI()
    app.include_router(router)
    register_domain_error_handlers(app)
    app.state.squad_profile = port
    app.state.config = SimpleNamespace(agent=SimpleNamespace(instances_file=roster))
    return TestClient(app), kept


def test_an_edit_saves_every_agent_as_it_was(node, runtime):
    client, kept = runtime
    opened = client.get("/api/v1/squad-profiles/game-squad").json()

    body = _form(
        node,
        "form.profileRequest({name: 'Renamed', description: given.description, "
        "agents: form.agentsFrom(given)})",
        opened,
    )
    saved = client.put("/api/v1/squad-profiles/game-squad", json=body)

    assert saved.status_code == 200, saved.json()
    assert kept["game-squad"] == replace(A_GAME_SQUAD, name="Renamed")


def test_a_new_profile_is_created_from_what_was_typed(node, runtime):
    client, kept = runtime
    typed = {"agent_id": "neo", "role": "dev", "model": "m-dev", "serves_roles": ["dev"]}

    body = _form(
        node,
        "form.profileRequest({name: 'Small Squad', description: '', "
        "agents: [{...form.agentsFrom(null)[0], ...given}]})",
        typed,
    )
    created = client.post("/api/v1/squad-profiles", json=body)

    assert created.status_code == 201, created.json()
    assert kept["small-squad"].agents == (
        AgentProfileEntry("neo", "dev", "m-dev", True, {}, ("dev",)),
    )


@pytest.mark.parametrize(
    ("change", "complete"),
    [
        ({}, True),
        ({"serves_roles": []}, False),  # the routes refuse an enabled agent that serves none
        ({"serves_roles": [], "enabled": False}, True),  # and take a disabled one
        ({"model": ""}, False),
    ],
)
def test_the_form_can_be_saved_when_the_routes_would_take_it(node, runtime, change, complete):
    client, _ = runtime
    agent = {
        "agent_id": "neo",
        "role": "dev",
        "model": "m-dev",
        "enabled": True,
        "config_overrides": {},
        "serves_roles": ["dev"],
        "skillsets": [],
        **change,
    }

    answered = client.post("/api/v1/squad-profiles", json={"name": "A Squad", "agents": [agent]})

    assert _form(node, "form.agentIsComplete(given)", agent) is complete
    assert (answered.status_code == 201) is complete


def test_the_form_sends_the_modules_body_and_builds_none_of_its_own():
    """The wiring node can't reach: a component isn't a module it runs."""
    source = (_UI / "ProfileEditForm.svelte").read_text(encoding="utf-8")

    assert re.findall(r"body: JSON\.stringify\((.*)\),\n", source) == [
        "profileRequest({ name, description, agents })"
    ]
    assert "let agents = $state(agentsFrom(profile));" in source
