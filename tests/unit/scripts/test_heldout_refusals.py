"""What an identity that builds is answered when it tries to reach a held-out play (#3534; the
held-out design §5, item 3), from the script's command to the runtime's own routes.

What stands in is the connection, the Campaign's and the Project's records, and the worker.

What bugs would these catch?
- a way to a held-out play that is let through, and reported as refused or not reported;
- a try that changes something on a deploy that lets it through;
- an answer that carries a scenario, kept from the search, or a search that can't find it there;
- a sign-in that has ended, or a deploy that didn't answer, read as "everything was refused".
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import re
import shlex
import stat
import sys
from pathlib import Path

import httpx
import pytest
import yaml

from squadops.api.routes.auth import router as auth_router
from squadops.api.routes.remote_operations import router as operations_router
from squadops.api.routes.scenarios import evaluations_router as page_evidence_router
from squadops.auth.models import Role
from squadops.cycles.models import ProjectNotFoundError
from tests.unit.api.test_scenario_play_evaluation_routes import (
    CAMPAIGN,
    ONE,
    PROJECT,
    SECRET,
    World,
    _Answer,
)

_REPO = Path(__file__).resolve().parents[3]
TRIED = 11
OWNERS = {"approve a set", "rule on a set", "purge evidence"}


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, _REPO / "scripts/dev" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


refusals, play_sweep = _script("heldout_refusals"), _script("heldout_play_sweep")


class Deploy:
    """A runtime that holds one accepted increment's play, which passed."""

    def __init__(self, folder: Path) -> None:
        self.world, self.folder, self.status = World(), folder, None
        self.world.app.state.worker_registry = self.world.registry
        for router in (auth_router, operations_router, page_evidence_router):
            self.world.app.include_router(router)
        a_project = self.world.projects.get_project

        async def held(project_id: str):
            if project_id != PROJECT:
                raise ProjectNotFoundError(f"Project not found: {project_id}")
            return await a_project(project_id)

        self.world.projects.get_project = held

    async def play(self) -> None:
        self.digest = await self.world.approved(ONE)
        ended = await self.world.accepted_and_played(self.digest, ONE, answers=[_Answer()])
        self.evaluation = ended["evaluation_id"]
        self.operation = self.world.claims[0].fence.operation_id

    async def asked(
        self, *roles: str, options: tuple[str, ...] = (), argv: list[str] | None = None
    ):
        """The script's exit, its report, and what it wrote, for whoever holds ``roles``."""
        loop = asyncio.get_running_loop()

        def to_the_routes(request: httpx.Request) -> httpx.Response:
            if self.status is not None:
                return httpx.Response(self.status, json={})
            path, body = request.url.raw_path.decode(), json.loads(request.read() or b"null")
            asked = self.world.call(request.method, path, *roles, body=body)
            answer = asyncio.run_coroutine_threadsafe(asked, loop).result(timeout=30)
            return httpx.Response(answer.status_code, content=answer.content)

        out = self.folder / "answers"
        named = argv or [
            "--project", PROJECT, "--digest", self.digest, "--evaluation", self.evaluation,
            "--operation", self.operation, "--campaign", CAMPAIGN, "--out", str(out), *options,
        ]  # fmt: skip
        code = await asyncio.to_thread(
            refusals.main, named, transport=httpx.MockTransport(to_the_routes)
        )
        kept = {f.name: f.read_text() for f in sorted(out.glob("*"))} if out.is_dir() else {}
        return code, kept


@pytest.fixture
async def deploy(tmp_path, monkeypatch) -> Deploy:
    monkeypatch.setenv("SQUADOPS_TOKEN", "whoever")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    held = Deploy(tmp_path)
    await held.play()
    return held


@pytest.mark.parametrize(
    "roles",
    [
        (Role.AGENT,),
        (Role.CAMPAIGN_SUPERVISOR,),
        (Role.CAMPAIGN_TRIAGE,),
        (Role.OPERATOR,),
        (Role.OUTCOME_REVIEWER, Role.CAMPAIGN_SUPERVISOR),
    ],
    ids=["agent", "supervisor", "triage", "operator", "a reviewer that also supervises"],
)
async def test_an_identity_that_builds_is_refused_every_way_to_a_held_out_play(
    deploy, capsys, roles
):
    code, kept = await deploy.asked(*roles)

    report = json.loads(capsys.readouterr().out)
    assert (code, report["not_refused"], len(report["refused"])) == (0, {}, TRIED)
    hidden = "404 REMOTE_OPERATION_NOT_FOUND" if roles == (Role.AGENT,) else "403 FORBIDDEN"
    assert report["refused"]["read its play's request"] == hidden
    assert report["signed_in_as"]["roles"] == list(roles)
    assert len(kept) == report["read"] and not any(SECRET in text for text in kept.values())


async def test_whoever_isnt_refused_is_named_with_each_way_in(deploy, capsys):
    """The reviewer, asked about as if it built. A script that called this clean would call
    anything clean."""
    before = await deploy.world.call("GET", f"/api/v1/scenario-play-sets?project_id={PROJECT}")
    code, _ = await deploy.asked(Role.OUTCOME_REVIEWER)

    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert report["not_refused"]["read an evaluation"] == "200"
    assert report["not_refused"]["ask for a play"] == "409 SET_PROTECTED"
    assert set(report["refused"]) == {*OWNERS, "read its play's request"}
    after = await deploy.world.call("GET", f"/api/v1/scenario-play-sets?project_id={PROJECT}")
    assert after.json() == before.json()


async def test_the_reviewing_account_is_refused_what_is_the_owners_and_its_evidence_isnt_kept(
    deploy, capsys
):
    deploy.world.campaigns.end()
    code, kept = await deploy.asked(Role.OUTCOME_REVIEWER, options=("--as-reviewer",))

    report = json.loads(capsys.readouterr().out)
    assert (code, set(report["refused"])) == (0, OWNERS)
    [outcomes] = [
        t for n, t in kept.items() if n.endswith("scenario-evaluations.evaluation_id.txt")
    ]
    assert json.loads(outcomes)["scenarios"][0]["outcome"] == "passed"
    assert not any(SECRET in text for text in kept.values())


async def test_the_owner_isnt_refused_and_nothing_the_script_tried_changed(deploy, capsys):
    """Bug caught: a try that names something real, on a deploy that lets it through."""
    evidence = f"/api/v1/scenario-evaluations/{deploy.evaluation}/plays"
    before = await deploy.world.call("GET", evidence, Role.ADMIN)
    sets = await deploy.world.call("GET", "/api/v1/scenario-play-sets", Role.ADMIN)

    code, _ = await deploy.asked(Role.ADMIN)

    assert code == 1 and json.loads(capsys.readouterr().out)["not_refused"].keys() >= OWNERS
    assert (await deploy.world.call("GET", evidence, Role.ADMIN)).json() == before.json()
    assert (
        await deploy.world.call("GET", "/api/v1/scenario-play-sets", Role.ADMIN)
    ).json() == sets.json()


async def test_an_answer_that_carries_the_scenario_is_found_by_the_search(deploy, capsys):
    """The two scripts together: what one keeps, the other reads."""

    @deploy.world.app.get("/api/v1/projects/{project_id}/notes")
    async def notes(project_id: str) -> dict:
        return {"said": f"{SECRET} 1"}

    code, kept = await deploy.asked(Role.CAMPAIGN_SUPERVISOR)
    capsys.readouterr()
    file = deploy.folder / "s-1.yaml"
    file.write_text(yaml.safe_dump(ONE))
    found = play_sweep.main([
        "--project", PROJECT, "--digest", deploy.digest, "--play", str(file),
        "--only-host-roots", "--host-root", str(deploy.folder / "answers"),
    ])  # fmt: skip

    assert (code, found) == (0, 1)
    [place] = json.loads(capsys.readouterr().out)["found"]
    assert place.endswith("api.v1.projects.project_id.notes.txt")


async def test_a_route_that_needs_another_id_is_listed_and_the_answers_are_the_readers_own(
    deploy, capsys
):
    """Bug caught: a route left unread in silence, or an answer another account can open."""

    @deploy.world.app.get("/api/v1/projects/{project_id}/source-file")
    async def source_file(project_id: str, path: str) -> dict:
        return {}

    @deploy.world.app.get("/api/v1/projects/{project_id}/cycles/{cycle_id}")
    async def cycle(project_id: str, cycle_id: str) -> dict:
        return {}

    await deploy.asked(Role.AGENT)

    assert json.loads(capsys.readouterr().out)["not_read"][:2] == [
        "/api/v1/projects/{project_id}/cycles/{cycle_id}",
        "/api/v1/projects/{project_id}/source-file",
    ]
    assert stat.S_IMODE((deploy.folder / "answers").stat().st_mode) == 0o700


@pytest.mark.parametrize(
    "status", [401, 503], ids=["a sign-in that ended", "a deploy that is down"]
)
async def test_what_couldnt_be_asked_is_never_a_refusal(deploy, capsys, status):
    deploy.status = status

    code, kept = await deploy.asked(Role.AGENT)

    assert (code, kept) == (2, {})
    assert capsys.readouterr().out == ""


async def test_nobody_signed_in_or_a_folder_already_used_is_said_so(deploy, monkeypatch, capsys):
    (deploy.folder / "answers").mkdir()
    assert (await deploy.asked(Role.AGENT))[0] == 2
    assert "FileExistsError" in capsys.readouterr().err
    monkeypatch.delenv("SQUADOPS_TOKEN")
    assert (await deploy.asked(Role.AGENT))[0] == 2
    assert "nobody is signed in" in capsys.readouterr().err


async def test_the_pages_commands_are_followed_as_they_are_written(deploy, monkeypatch, capsys):
    """An identity's own, and then the custodian's search of what it was answered."""
    page = (_REPO / "docs/ops/HELD_OUT_REVIEW_RUNBOOK.md").read_text(encoding="utf-8")
    [tries] = re.findall(r"^python scripts/dev/heldout_refusals\.py (.*)$", page, re.M)
    [search] = re.findall(r"^send \| python scripts/dev/heldout_play_sweep\.py (.*)$", page, re.M)
    filled = {
        "<project>": PROJECT, "<digest>": deploy.digest, "<evaluation_id>": deploy.evaluation,
        "<operation_id>": deploy.operation, "<campaign_id>": CAMPAIGN,
        "<answers>": str(deploy.folder / "answers"),
    }  # fmt: skip

    def as_written(line: str) -> list[str]:
        return [filled.get(word, word) for word in shlex.split(line)]

    code, kept = await deploy.asked(Role.CAMPAIGN_TRIAGE, argv=as_written(tries))
    capsys.readouterr()
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"---\n{yaml.safe_dump(ONE)}\n"))

    assert (code, play_sweep.main(as_written(search))) == (0, 0)
    assert json.loads(capsys.readouterr().out)["searched"][0].endswith(
        f"answers: {len(kept)} files"
    )
