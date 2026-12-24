"""The held-out review runbook (#3535): the commands it gives, run in the order it gives them from the
CLI to the runtime's own routes, and its tables held to what the runtime can answer.

What stands in is the worker's answer to each play, and the Campaign's and the Project's records.
"""

from __future__ import annotations

import asyncio
import json
import re
import shlex
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from squadops.auth.models import Role
from squadops.cli.client import APIClient
from squadops.cli.config import CLIConfig
from squadops.cli.main import app
from squadops.remote_execution.models import AssertionOutcome
from squadops.scenarios.held_out import NotRun, PlayOutcome
from tests.unit.api.test_scenario_play_evaluation_routes import (
    CAMPAIGN,
    EARLIER,
    INCREMENT,
    PROJECT,
    World,
    _Answer,
)

pytestmark = [pytest.mark.domain_cli]

ROOT = Path(__file__).resolve().parents[3]
PAGE = (ROOT / "docs/ops/HELD_OUT_REVIEW_RUNBOOK.md").read_text(encoding="utf-8")
PASSED, FAILED = _Answer(), _Answer(outcome=AssertionOutcome.FAILED)


def _section(number: int) -> str:
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", PAGE, re.S | re.M).group()


def _commands(number: int) -> list[list[str]]:
    blocks = re.findall(r"^```bash\n(.*?)^```", _section(number), re.S | re.M)
    lines = [line for block in blocks for line in block.splitlines() if line.strip()]
    return [shlex.split(line)[1:] for line in lines]


class Reader:
    """Whoever follows the page: each command as it is written, with its placeholders filled in."""

    def __init__(self, folder: Path) -> None:
        self.world, self.folder = World(), folder
        [example] = re.findall(r"^```yaml\n(.*?)^```", _section(3), re.S | re.M)
        for code in ("s-1", "s-2"):
            (folder / f"{code}.yaml").write_text(example.replace("s-1", code))
        self.values = {
            "<project>": PROJECT,
            "<commit>": EARLIER,
            "<campaign_id>": CAMPAIGN,
            "<increment_id>": INCREMENT,
            "<exercise>": "the exercise",
            "<why>": "the first play was cut short",
        }

    def _written_as(self, word: str) -> str:
        if word.endswith(".yaml"):
            return str(self.folder / word)
        return self.values.get(word, word)

    async def _asked(self, method: str, path: str, role: str, body, answers) -> httpx.Response:
        """The route's answer, once a worker has answered each play it asked for."""
        await self.world.serve()
        answer = await self.world.call(method, path, role, body=body)
        if answers:
            await self.world.played(answer, *answers)
        return answer

    async def run(self, command: list[str], *answers: _Answer, folder: str = "evidence"):
        """The command's answer as JSON, once the plays it asked for are answered, or its error."""
        self.values["<folder>"] = str(self.folder / folder)
        verb = command[2]
        owners = verb in ("approve", "ruled") or "--retry-of" in command
        role = Role.ADMIN if owners else Role.OUTCOME_REVIEWER
        loop = asyncio.get_running_loop()

        def to_the_routes(request: httpx.Request) -> httpx.Response:
            path, body = request.url.raw_path.decode(), json.loads(request.read() or b"null")
            asked = self._asked(request.method, path, role, body, answers)
            answer = asyncio.run_coroutine_threadsafe(asked, loop).result(timeout=30)
            return httpx.Response(answer.status_code, json=answer.json())

        client = httpx.Client(
            base_url="http://runtime", transport=httpx.MockTransport(to_the_routes)
        )
        args = ["--format", "json", *(self._written_as(w) for w in command)]
        with patch(
            "squadops.cli.commands.scenarios._get_client",
            lambda _ctx: APIClient(CLIConfig(), client=client),
        ):
            result = await asyncio.to_thread(CliRunner().invoke, app, args)
        if result.exit_code:
            return result.exit_code, result.output
        if verb == "check":
            return 0, result.output
        said = json.loads(result.output)
        if verb == "register":
            self.values["<digest>"] = said["digest"]
        if verb == "evaluate" and "--retry-of" not in command:
            self.values["<evaluation_id>"] = said["evaluation_id"]
        return 0, said

    def recorded(self, folder: str) -> dict[str, str]:
        """The outcome of the first assertion in each file written."""
        files = sorted((self.folder / folder).glob("*.json"))
        return {f.stem: json.loads(f.read_text())["assertions"][0]["outcome"] for f in files}


def _outcomes(evaluation: dict) -> list[str | None]:
    return [s["outcome"] for s in evaluation["scenarios"]]


async def test_the_pages_commands_run_in_its_order_to_the_owners_ruling(tmp_path):
    """Bugs caught: a command, an option or an order on the page that the CLI or the runtime refuses,
    and a reader of the evidence left with no command for it."""
    reader = Reader(tmp_path)

    _, signed_in = _commands(2)
    assert await reader.run(signed_in) == (0, [])
    check, register, trial, stands, evidence, approve = _commands(4)
    checked, output = await reader.run(check)
    said = " ".join(output.split())  # a long path wraps the line
    assert checked == 0 and said.count("reads it") == 2
    assert (await reader.run(register))[0] == 0
    assert (await reader.run(trial, FAILED, PASSED))[0] == 0
    _, tried = await reader.run(stands)
    assert (tried["counts"], tried["withheld"]) == (False, False)
    assert _outcomes(tried) == ["not_passed", "passed"]
    assert (await reader.run(evidence, folder="trial"))[0] == 0
    assert reader.recorded("trial") == {"s-1": "failed", "s-2": "passed"}
    assert (await reader.run(approve))[1]["exercise"] == "the exercise"

    counted, stands = _commands(5)
    assert (await reader.run(counted, PASSED, FAILED))[0] == 0
    _, while_it_runs = await reader.run(stands)
    assert (while_it_runs["counts"], while_it_runs["withheld"]) == (True, True)
    assert _outcomes(while_it_runs) == [None, None]
    assert [s["state"] for s in while_it_runs["scenarios"]] == ["ran", "ran"]
    assert (await reader.run(evidence, folder="early"))[0] == 1
    assert not (tmp_path / "early").exists()

    reader.world.campaigns.end()
    stands, evidence, repeat, ruled = _commands(6)
    assert _outcomes((await reader.run(stands))[1]) == ["passed", "not_passed"]
    assert (await reader.run(evidence, folder="after"))[0] == 0
    assert reader.recorded("after") == {"s-1": "passed", "s-2": "failed"}
    assert (await reader.run(repeat, PASSED, PASSED))[0] == 0
    _, repeated = await reader.run(stands)
    assert [s["reads_as"] for s in repeated["scenarios"]] == ["passed", "not_passed"]
    assert (await reader.run(ruled))[1]["protected"] is False
    refused, why = await reader.run(counted)
    assert refused and "EXERCISE_RULED_ON: " in why, "what section 7's table goes by"


def _refusals() -> set[str]:
    """Every code a held-out request can be refused with, read from where they are raised."""
    files = [
        *(ROOT / "src/squadops/scenarios").glob("*.py"),
        *(ROOT / "src/squadops/api/routes").glob("scenario_play_*.py"),
    ]
    raised = r"(?:PlaySetRefused|ReviewRefused|http_error)\(\s*(?:\d{3},\s*)?\"([A-Z_]+)\""
    return {code for f in files for code in re.findall(raised, f.read_text(encoding="utf-8"))}


@pytest.mark.parametrize(
    ("section", "answered"),
    [
        (5, {str(why) for why in NotRun}),
        (6, {str(outcome) for outcome in PlayOutcome} - {"not_run"}),
        (7, _refusals()),
    ],
    ids=["why a play didn't run", "what a play found", "why a request is refused"],
)
def test_each_word_the_runtime_answers_with_is_on_the_page_and_no_other(section, answered):
    """Bug caught: a refusal or an outcome added to the runtime, and a reader of this page, who has
    nothing else to read, left without it."""
    rows = [line.split("|")[1] for line in _section(section).splitlines() if line.startswith("| `")]
    assert {word for row in rows for word in re.findall(r"`(\w+)`", row)} == answered
