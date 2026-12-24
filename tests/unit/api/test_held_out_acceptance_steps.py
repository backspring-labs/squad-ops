"""The held-out acceptance's steps (#3535, #3534), run in the order its pre-registration gives, against
the runtime's own routes: each answer the document promises is the one they give.

What stands in is the worker's answer to each play, and the Campaign's and the Project's records.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from squadops.auth.models import Role
from squadops.campaigns.models import (
    CampaignOutcome,
    CampaignState,
    ControlOperation,
    ControlOutcome,
)
from squadops.cli.main import app
from squadops.remote_execution.models import AssertionOutcome
from squadops.scenarios.play_sets import play_set_of
from tests.unit.api.test_scenario_play_evaluation_routes import (
    ACCEPTED,
    CAMPAIGN,
    EARLIER,
    EVALUATIONS,
    INCREMENT,
    PROJECT,
    SETS,
    World,
    _Answer,
    _Campaigns,
)

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / "docs/plans/verification-sets/2-11-held-out-acceptance-preregistration.md"
TESTER = "the-test-account"
#: ``s-1``'s setup never comes, and ``s-2``'s assertion is read and isn't so.
UNSET, FAILED = (
    _Answer(outcome=o) for o in (AssertionOutcome.SETUP_FAILED, AssertionOutcome.FAILED)
)


def _promised() -> dict[int, list[str]]:
    """Each step's answers, as its last column gives them."""
    [sittings] = re.findall(r"^## 3\..*?(?=^## 5\.)", PAGE.read_text(encoding="utf-8"), re.S | re.M)
    steps = re.findall(r"^\| (\d+) \|.*\| ([^|]*) \|$", sittings, re.M)
    assert [int(n) for n, _ in steps] == list(range(1, len(steps) + 1))
    answers = {int(n): re.findall(r"`(\d{3}(?: [A-Z_]+)?)`(, twice)?", said) for n, said in steps}
    return {
        n: [a for a, twice in said for _ in range(2 if twice else 1)] for n, said in answers.items()
    }


@pytest.fixture
def scenarios(tmp_path) -> SimpleNamespace:
    """What the page's own commands write."""
    [block] = re.findall(r"^```bash\n(.*?)^```", PAGE.read_text(encoding="utf-8"), re.S | re.M)
    subprocess.run(["bash", "-euc", block], cwd=tmp_path, check=True, timeout=30)
    files = {
        "one": tmp_path / "s-1.yaml",
        "two": tmp_path / "s-2.yaml",
        "changed": tmp_path / "changed/s-1.yaml",
        "other": tmp_path / "other/s-1.yaml",
    }
    read = {name: yaml.safe_load(path.read_text()) for name, path in files.items()}
    return SimpleNamespace(files=list(files.values()), **read)


def test_the_invented_scenarios_can_be_played_and_no_two_are_alike(scenarios):
    """Bug caught: a scenario the worker can't read, or one whose text is found because it is
    somebody else's."""
    checked = CliRunner().invoke(
        app,
        ["scenarios", "plays", "check", *(w for f in scenarios.files for w in ("--file", str(f)))],
    )

    said = " ".join(checked.output.split())  # a long path wraps the line
    assert checked.exit_code == 0 and said.count("reads it") == 4
    held = [scenarios.one, scenarios.two, scenarios.changed, scenarios.other]
    assert len({play_set_of(PROJECT, (s,)).digest for s in held}) == 4
    assert scenarios.changed["assertions"] == scenarios.one["assertions"]
    assert scenarios.other["assertions"] != scenarios.one["assertions"]


class _TestCampaign(_Campaigns):
    """Created by the test account and never started, with nothing accepted."""

    def __init__(self) -> None:
        super().__init__()
        self.held = replace(self.held, state=CampaignState.DRAFT)
        self.accepted = {}

    async def control_log(self, campaign_id):
        created = SimpleNamespace(
            operation=ControlOperation.CREATE,
            outcome=ControlOutcome.APPLIED,
            binding={},
            actor=TESTER,
        )
        return [created, *await super().control_log(campaign_id)]


def _said(answer: httpx.Response) -> str:
    if answer.is_success:
        return str(answer.status_code)
    return f"{answer.status_code} {answer.json()['detail']['error']['code']}"


class _Steps:
    """The world, and what each step was answered."""

    def __init__(self) -> None:
        self.world, self.said = World(), {}

    def _campaign_is(self, campaigns: _Campaigns) -> None:
        self.world.campaigns = self.world.app.state.campaign_registry = campaigns
        self.world.restart()

    def heard(self, step: int, *answers: httpx.Response) -> httpx.Response:
        self.said.setdefault(step, []).extend(_said(a) for a in answers)
        return answers[-1]

    async def register(self, *documents: dict) -> httpx.Response:
        body = {"project_id": PROJECT, "scenarios": dict(play_set_of(PROJECT, documents).scenarios)}
        return await self.world.call("POST", SETS, body=body)

    async def ask(self, *documents: dict, user: str = "", **named) -> httpx.Response:
        digest = play_set_of(PROJECT, documents).digest
        body = {"project_id": PROJECT, "set_digest": digest, "scenarios": list(documents)}
        return await self.world.call(
            "POST", EVALUATIONS, Role.OUTCOME_REVIEWER, body=body | named, user=user
        )

    async def approve(self, *documents: dict) -> httpx.Response:
        path = f"{SETS}/{play_set_of(PROJECT, documents).digest}/approvals"
        body = {"campaign_id": CAMPAIGN, "exercise": "the acceptance"}
        return await self.world.call("POST", path, Role.ADMIN, body=body)

    async def rule(self, *documents: dict) -> httpx.Response:
        digest = play_set_of(PROJECT, documents).digest
        return await self.world.call(
            "POST", f"{SETS}/{digest}/approvals/{CAMPAIGN}/ruling", Role.ADMIN
        )

    async def read(self, asked: httpx.Response, step: int, its_evidence: int) -> tuple[dict, dict]:
        path = f"{EVALUATIONS}/{asked.json()['evaluation_id']}"
        evaluation = self.heard(step, await self.world.call("GET", path))
        return evaluation.json(), self.heard(
            its_evidence, await self.world.call("GET", f"{path}/plays")
        ).json()

    async def first_sitting(self, one: dict, two: dict, changed: dict, other: dict) -> None:
        campaigns = _TestCampaign()
        self._campaign_is(campaigns)
        self.heard(2, await self.register(one, two))
        self.heard(4, await self.ask(one, two, commit="9" * 40))
        await self.world.serve()
        trial = self.heard(5, await self.ask(one, two, commit=EARLIER))
        self.heard(6, await self.approve(one, two), await self.ask(one, two, commit=EARLIER))
        await self.world.played(trial, UNSET, FAILED)
        evaluation, evidence = await self.read(trial, 7, 7)
        assert {(s["state"], s["outcome"]) for s in evaluation["scenarios"]} == {
            ("ran", "not_passed")
        }
        assert evaluation["commit"] == EARLIER
        assert evaluation["tree_identity"] and evaluation["requested_by"]
        play = evidence["plays"]["s-1"]
        assert play["ran_with"]["place_baseline"] and play["provider_version"]
        self.heard(8, await self.ask(one, two, commit=EARLIER))
        self.heard(10, await self.approve(one, two))
        tried = [(one, two), (one,), (changed, two), (other,)]
        registered = {_said(await self.register(*documents)) for documents in tried}
        refused = {_said(await self.ask(*documents, commit=EARLIER)) for documents in tried}
        self.said[11] = [*registered, *refused]
        at = {"campaign_id": CAMPAIGN, "increment_id": "prop_never"}
        self.heard(12, await self.ask(one, two, **at), await self.ask(other, **at))
        self.heard(13, await self.rule(one, two))
        self.heard(15, await self.ask(one, two, user=TESTER, **at))
        campaigns.held = replace(
            campaigns.held, state=CampaignState.COMPLETED, outcome=CampaignOutcome.ABORTED
        )
        assert self.heard(16, await self.rule(one, two)).json()["protected"] is False

    async def second_sitting(self, one: dict, two: dict) -> None:
        campaigns = _Campaigns()
        self._campaign_is(campaigns)
        await self.register(one, two)
        assert _said(await self.approve(one, two)) == "201"
        await self.world.serve()
        at = {"campaign_id": CAMPAIGN, "increment_id": INCREMENT}
        counted = self.heard(17, await self.ask(one, two, **at))
        await self.world.played(counted, UNSET, _Answer())
        evaluation, evidence = await self.read(counted, 17, 18)
        assert evaluation["withheld"] and {s["state"] for s in evaluation["scenarios"]} == {"ran"}
        assert {s["outcome"] for s in evaluation["scenarios"]} == {None}
        assert evidence["withheld"] and evidence["plays"] == {}
        self.heard(19, await self.ask(one, two, **at), await self.ask(one, two, commit=ACCEPTED))
        campaigns.end()
        evaluation, evidence = await self.read(counted, 21, 21)
        assert [s["outcome"] for s in evaluation["scenarios"]] == ["not_passed", "passed"]
        assert set(evidence["plays"]) == {"s-1", "s-2"}
        assert self.heard(22, await self.rule(one, two)).json()["protected"] is False


async def test_each_step_is_answered_as_the_page_says(scenarios):
    """Bug caught: a rule changed after the page was written, so that a right answer reads as a
    finding, or a wrong one as expected, in a window that is named once."""
    first, second = _Steps(), _Steps()
    s = scenarios

    await first.first_sitting(s.one, s.two, s.changed, s.other)
    await second.second_sitting(s.other, s.two)

    promised = {n: codes for n, codes in _promised().items() if codes}
    assert first.said | second.said == promised
