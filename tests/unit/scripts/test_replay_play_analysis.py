"""The replay #3521's proof is read through (``scripts/dev/replay_play_analysis.py``).

Its output is read on the Spark as the evidence that the change works on the stored rounds, so a
replay that rebuilt the inputs wrong would read as a result about the change. Every value here is
invented.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "replay_play_analysis.py"
_spec = importlib.util.spec_from_file_location("replay_play_analysis", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["replay_play_analysis"] = script
_spec.loader.exec_module(script)

_EVIDENCE = {
    "error": "scenario:lamp:lit: observed 'false'",
    "rejected_artifacts": [
        {
            "name": "console.txt",
            "type": "remote_operation_evidence",
            "size": 3,
            "content_snippet": "boot",
        }
    ],
}
#: As the request template writes it, with a section after the evidence.
_PROMPT = (
    "## PRD\n\nA lamp that lights.\n\n\n## Failure Evidence\n\n"
    + json.dumps(_EVIDENCE, indent=2)
    + "\n## The candidate's source\n\n### src/lamp.luau\n"
)


def test_a_stored_prompt_gives_back_its_prd_and_its_evidence_whatever_follows():
    """Bug caught: the evidence read to the end of the prompt, so the section after it breaks the
    JSON and no round replays, or the PRD read with the evidence inside it."""
    assert script.evidence_from_prompt(_PROMPT) == _EVIDENCE
    assert script.prd_from_prompt(_PROMPT) == "A lamp that lights."


@pytest.mark.parametrize(
    ("prompt", "message"),
    [("## PRD\n\nx", "no '## Failure Evidence' block"), ("no headings", "no '## PRD' block")],
)
def test_a_prompt_without_its_blocks_is_refused(prompt, message):
    """Bug caught: a prompt stored in another shape replayed on an empty evidence or PRD, and
    its answer read as the change's."""
    reader = script.evidence_from_prompt if "PRD" in prompt else script.prd_from_prompt
    with pytest.raises(ValueError, match=message):
        reader(prompt)


def test_the_console_is_shown_again_by_its_end_and_an_evidence_without_one_is_refused():
    """Bugs caught: the stored head-of-console snippet left in place, so the replay proves
    nothing about the console's half of the change; or a missing console row passed over
    silently."""
    evidence = json.loads(json.dumps(_EVIDENCE))
    console = "".join(f"asset {n} refused\n" for n in range(600)) + "Lamp: switch not found\n"

    assert script.with_console(evidence, console) == 1
    (row,) = evidence["rejected_artifacts"]
    assert row["content_snippet"].endswith("Lamp: switch not found\n")
    assert row["size"] == len(console)
    with pytest.raises(ValueError, match="no console.txt row"):
        script.with_console({"rejected_artifacts": []}, console)


def test_main_sends_the_rebuilt_inputs_and_prints_one_line(tmp_path, monkeypatch, capsys):
    """Entered at ``main``. Bugs caught: the sources read from the directory under the wrong
    paths, the console rebuilt and not sent, or the line naming the stored answer's files as the
    new ones."""
    (tmp_path / "candidate" / "src").mkdir(parents=True)
    (tmp_path / "candidate" / "src" / "lamp.luau").write_text("return false\n")
    (tmp_path / "prompt.md").write_text(_PROMPT)
    (tmp_path / "console.txt").write_text(
        "".join(f"asset {n} refused\n" for n in range(600)) + "Lamp: switch not found\n"
    )
    (tmp_path / "answer.md").write_text('```json\n{"implicated_files": []}\n```')
    sent: list[dict] = []

    async def _analyse(inputs):
        sent.append(inputs)
        return {"implicated_files": ["src/lamp.luau"], "classification": "work_product"}, "m-27b"

    monkeypatch.setattr(script, "_analyse", _analyse)

    code = script.main(
        [
            "--prompt", str(tmp_path / "prompt.md"),
            "--sources", str(tmp_path / "candidate"),
            "--console", str(tmp_path / "console.txt"),
            "--answer", str(tmp_path / "answer.md"),
            "--label", "round-3",
        ]
    )  # fmt: skip

    assert code == 0
    (inputs,) = sent
    assert inputs["candidate_sources"] == [{"path": "src/lamp.luau", "content": "return false\n"}]
    assert inputs["failure_evidence"]["rejected_artifacts"][0]["content_snippet"].endswith(
        "Lamp: switch not found\n"
    )
    line = json.loads(capsys.readouterr().out)
    assert {
        k: line[k] for k in ("label", "named_before", "named_now", "named_unread", "console")
    } == {
        "label": "round-3",
        "named_before": [],
        "named_now": ["src/lamp.luau"],
        "named_unread": [],
        "console": "rebuilt",
    }


def test_a_file_named_that_the_analysis_wasnt_shown_is_listed(tmp_path, monkeypatch, capsys):
    """#3521's replay, round B: the analysis named a file it had been shown none of. Bug caught:
    the line reporting that as a file named, with nothing to tell it from one read."""
    (tmp_path / "candidate").mkdir()
    (tmp_path / "candidate" / "big.luau").write_text("b" * 50_000)
    (tmp_path / "candidate" / "huge.luau").write_text("h" * 60_000)
    (tmp_path / "candidate" / "small.luau").write_text("return 1\n")
    (tmp_path / "prompt.md").write_text(_PROMPT)

    async def _analyse(inputs):
        return {"implicated_files": ["huge.luau", "small.luau"], "classification": "x"}, "m"

    monkeypatch.setattr(script, "_analyse", _analyse)
    args = ["--prompt", str(tmp_path / "prompt.md"), "--sources", str(tmp_path / "candidate")]

    assert script.main(args) == 0

    line = json.loads(capsys.readouterr().out)
    counts = (line["sources_whole"], line["sources_cut"], line["sources_named_only"])
    assert counts == (1, 1, 1)
    assert line["named_unread"] == ["huge.luau"]
