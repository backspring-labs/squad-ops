"""What a cycle's tasks were shown, as a reader is served it (#3536), entered at the HTTP route over
the real in-memory registry. The same reads over Postgres are in ``tests/integration/cycles``."""

from __future__ import annotations

import dataclasses

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.cycles import cycle_prompts_router
from squadops.auth.models import Role
from squadops.cycles.models import Run
from squadops.memory.authoring_envelope import (
    AuthoringSeam,
    capture_envelope,
    envelope_id,
    messages_digest,
)
from tests.unit.api.worker_world import identity
from tests.unit.cycles.test_benchmark_registry import _cycle

PROMPTS = "/api/v1/projects/group_run/cycles/{}/prompts"
SYSTEM, ASKED = "You write tests.", "The café’s hours are in lib/hours.ts (not shown)."
#: What the handler was handed for a replay, and the prompt left out.
UNSHOWN = "the whole of lib/hours.ts"


def _captured(cycle_id: str, task_id: str, minute: int, **over) -> dict:
    return capture_envelope(
        **{
            "seam": AuthoringSeam.BUILD_AUTHORING,
            "task_type": "qa.test",
            "task_id": task_id,
            "cycle_id": cycle_id,
            "project_id": "group_run",
            "agent_id": "qa-1",
            "role": "qa",
            "handler_name": "qa_test_handler",
            "captured_at": f"2026-12-21T15:{minute:02}:00+00:00",
            "messages": [("system", SYSTEM), ("user", ASKED)],
            "chat_kwargs": {"model": "a-model", "max_tokens": 12288, "reasoning": "high"},
            "inputs": {"file": UNSHOWN},
            "request_template": {"template_id": "request.qa_test", "template_version": "7"},
            **over,
        }
    ).to_dict()


async def _client(role: str = Role.CAMPAIGN_TRIAGE, recorded=()) -> TestClient:
    """A runtime with two cycles of a Project and one of another. ``recorded`` is ``(run, envelope)``."""
    registry = MemoryCycleRegistry()
    for cycle_id in ("cyc_1", "cyc_2"):
        await registry.create_cycle(_cycle(cycle_id))
    await registry.create_cycle(dataclasses.replace(_cycle("cyc_3"), project_id="another"))
    for run_id, cycle_id in (("run_a", "cyc_1"), ("run_b", "cyc_1"), ("run_c", "cyc_2")):
        await registry.create_run(Run(run_id, cycle_id, 1, "queued", "api", "sha256:x"))
    for run_id, envelope in recorded:
        await registry.record_authoring_envelope(run_id, envelope)

    app = FastAPI()

    class Inject(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.identity = identity(role)
            return await call_next(request)

    app.add_middleware(Inject)
    app.include_router(cycle_prompts_router)
    register_domain_error_handlers(app)
    app.state.cycle_registry = registry
    app.state.authz_port = KeycloakAuthzAdapter()
    return TestClient(app)


async def test_a_prompt_is_served_as_the_model_was_sent_it():
    """Exercise D's diagnosis cites only routes, and #3486's turned on what a prompt didn't show.
    Bugs caught: a prompt cut or re-encoded, its call's settings lost, or a replay's inputs served as
    if the model had seen them."""
    envelope = _captured("cyc_1", "task-1", 0)
    client = await _client(recorded=[("run_a", envelope)])
    [listed] = client.get(PROMPTS.format("cyc_1")).json()

    reply = client.get(f"{PROMPTS.format('cyc_1')}/{listed['prompt_id']}")
    prompt = reply.json()

    assert prompt["messages"] == [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": ASKED},
    ]
    assert messages_digest(prompt["messages"]) == prompt["messages_sha256"]
    assert prompt["settings"] == {"model": "a-model", "max_tokens": 12288, "reasoning": "high"}
    assert prompt["template"] == {"template_id": "request.qa_test", "template_version": "7"}
    assert (prompt["run_id"], prompt["task_id"], prompt["agent_id"]) == ("run_a", "task-1", "qa-1")
    assert UNSHOWN not in reply.text


async def test_the_list_says_which_prompt_is_which_newest_first_and_carries_no_text():
    """Bugs caught: another cycle's prompts listed, a page that repeats or drops one, or a list as
    heavy as the prompts themselves."""
    client = await _client(
        recorded=[
            ("run_a", _captured("cyc_1", "task-1", 1)),
            ("run_b", _captured("cyc_1", "task-3", 3, task_type="development.develop")),
            ("run_a", _captured("cyc_1", "task-2", 2, messages=[("user", "another")])),
            ("run_c", _captured("cyc_2", "task-9", 4)),
        ]
    )

    reply = client.get(PROMPTS.format("cyc_1"))
    page = client.get(PROMPTS.format("cyc_1"), params={"limit": 1, "offset": 1}).json()

    rows = reply.json()
    assert [(r["run_id"], r["task_id"], r["task_type"]) for r in rows] == [
        ("run_b", "task-3", "development.develop"),
        ("run_a", "task-2", "qa.test"),
        ("run_a", "task-1", "qa.test"),
    ]
    assert rows[1]["messages_sha256"] != rows[2]["messages_sha256"] == rows[0]["messages_sha256"]
    assert rows[0]["captured_at"].startswith("2026-12-21T15:03:00")
    assert page == [rows[1]]
    assert SYSTEM not in reply.text


async def test_a_cycle_that_wrote_nothing_has_no_prompts():
    assert (await _client()).get(PROMPTS.format("cyc_1")).json() == []


@pytest.mark.parametrize(
    ("path", "code"),
    [
        (PROMPTS.format("nothing"), "CYCLE_NOT_FOUND"),
        (PROMPTS.format("cyc_3"), "CYCLE_NOT_FOUND"),
        (PROMPTS.format("cyc_3") + "/{other}", "CYCLE_NOT_FOUND"),
        (PROMPTS.format("cyc_1") + "/unknown", "PROMPT_NOT_FOUND"),
        (PROMPTS.format("cyc_1") + "/{other}", "PROMPT_NOT_FOUND"),
    ],
    ids=["no-cycle", "another-project", "a-prompt-there", "no-prompt", "another-cycles-prompt"],
)
async def test_what_the_path_does_not_name_is_not_found(path, code):
    """Bug caught: a prompt's id alone as the authority to read it, whatever cycle the path names."""
    other = _captured("cyc_2", "task-9", 4)
    client = await _client(recorded=[("run_c", other)])

    reply = client.get(path.format(other=envelope_id(other)))

    body = reply.json()
    assert (reply.status_code, body.get("detail", body)["error"]["code"]) == (404, code)


@pytest.mark.parametrize("path", ["", "/any"])
@pytest.mark.parametrize("role", [Role.WORKER, Role.OUTCOME_REVIEWER, Role.AGENT])
async def test_a_role_that_cannot_read_a_cycles_artifacts_cannot_read_its_prompts(role, path):
    client = await _client(role)

    assert client.get(PROMPTS.format("cyc_1") + path).status_code == 403
