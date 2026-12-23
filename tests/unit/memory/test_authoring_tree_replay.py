"""A source-tree replay (#3615): two code copies on the same stored inputs.

What bugs would these catch? Two arms drawing different seeds, so a difference between them is the
sampler's; a tree the container never imported read as a change that makes no difference; a case
whose prompt the change doesn't alter authored anyway, and its sameness read as the change being
safe (the 2026-12-13 replay of a note no focused task was shown); a case an arm could build no
prompt for read as unchanged; a checkout with uncommitted work named by a commit that isn't what
ran; a handler that raised counted as a pass.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = [pytest.mark.domain_memory]

_DEV = Path(__file__).resolve().parents[3] / "scripts" / "dev"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _DEV / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


entry = _load("authoring_tree_replay")
runner = _load("run_authoring_replay")


def _digest(messages: list[dict]) -> str:
    return hashlib.sha256(json.dumps(messages).encode()).hexdigest()


def _message(text: str):
    return SimpleNamespace(role="user", content=text)


class _Model:
    """A model port that records what each call was sent."""

    default_model = "fake"

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def chat_stream_with_usage(self, messages, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace(content=f"reply {len(self.sent)}", termination="stop")


class _Handler:
    """A handler that asks once for its inputs' text and succeeds, unless told otherwise."""

    def __init__(self, *, asks: int = 1, before_call: object | None = None) -> None:
        self._asks = asks
        self._before_call = before_call

    async def handle(self, context, inputs):
        if isinstance(self._before_call, Exception):
            raise self._before_call
        if self._before_call is not None:
            return SimpleNamespace(success=False, error=self._before_call, outputs={})
        for _ in range(self._asks):
            await context.llm.chat_stream_with_usage([_message(inputs["text"])], seed=999)
        return SimpleNamespace(
            success=True,
            error=None,
            outputs={
                "artifacts": [{"name": "suite_test.py", "content": "def test_one(): ..."}],
                "test_result": {"executed": True, "tests_passed": True},
            },
        )


def _envelope(envelope_id: str, text: str, *, captured: bool = True) -> dict:
    sent = [{"role": "user", "content": text}]
    return {
        "envelope_id": envelope_id,
        "task_type": "qa.test",
        "role": "qa",
        "messages_sha256": _digest(sent) if captured else "another prompt",
        "inputs": {"text": text, "expected_artifacts": ["suite_test.py"]},
    }


async def _run(payload: dict, handler, llm) -> list[dict]:
    records: list[dict] = []
    await entry.run(
        payload,
        SimpleNamespace(get=lambda task_type: handler),
        llm,
        context_of=lambda envelope, port: SimpleNamespace(llm=port),
        inputs_of=lambda envelope: envelope["inputs"],
        digest=_digest,
        package="/app/src/squadops",
        emit=records.append,
    )
    return records


async def test_both_arms_draw_the_same_seeds_and_a_handlers_own_seed_is_replaced():
    payload = {
        "arm": "baseline",
        "seed": 7,
        "cases": [_envelope("env_a", "a task")],
        "schedule": [["env_a", 0], ["env_a", 2]],
    }
    baseline, changed = _Model(), _Model()

    first = await _run(payload, _Handler(asks=2), baseline)
    second = await _run({**payload, "arm": "source_tree"}, _Handler(asks=2), changed)

    # Generation g's k-th call is seed + 1000 g + k: a re-ask draws its own, and no two generations share one.
    assert [call["seed"] for call in baseline.sent] == [7, 8, 2007, 2008]
    assert [call["seed"] for call in changed.sent] == [call["seed"] for call in baseline.sent]
    authored = [r for r in first if r["record"] == "authoring"]
    assert [[c["seed"] for c in r["calls"]] for r in authored] == [[7, 8], [2007, 2008]]
    assert [r["arm"] for r in second if r["record"] == "authoring"] == ["source_tree"] * 2


async def test_a_prompts_only_pass_calls_no_model_and_reads_each_first_prompt_against_its_capture():
    cases = [_envelope("env_same", "as captured"), _envelope("env_moved", "moved", captured=False)]

    records = await _run(
        {"arm": "source_tree", "cases": cases, "prompts_only": True}, _Handler(), None
    )

    assert records[0] == {"record": "tree", "arm": "source_tree", "package": "/app/src/squadops"}
    prompts = {r["envelope_id"]: r for r in records[1:]}
    assert [r["record"] for r in records[1:]] == ["prompt", "prompt"]
    assert prompts["env_same"]["messages_sha256"] == cases[0]["messages_sha256"]
    assert prompts["env_same"]["is_the_capture"] is True
    assert prompts["env_same"]["chars"] == len("as captured")
    assert prompts["env_moved"]["is_the_capture"] is False


@pytest.mark.parametrize(
    ("before_call", "says"),
    [
        ("the plan names no file", "the plan names no file"),
        (ValueError("no source repository"), "ValueError: no source repository"),
    ],
)
async def test_a_task_that_ends_before_its_model_call_is_recorded_with_what_it_said(
    before_call, says
):
    records = await _run(
        {"arm": "baseline", "cases": [_envelope("env_a", "a task")], "prompts_only": True},
        _Handler(before_call=before_call),
        None,
    )

    prompt = records[1]
    assert prompt["ended_before_the_call"] == says
    # No digest: a digest here would compare equal across arms and read as an unchanged prompt.
    assert "messages_sha256" not in prompt


async def test_an_authoring_keeps_the_handlers_verdict_its_calls_and_its_files():
    records = await _run(
        {
            "arm": "baseline",
            "seed": 0,
            "cases": [_envelope("env_a", "a task")],
            "schedule": [["env_a", 1]],
        },
        _Handler(),
        _Model(),
    )

    authored = records[-1]
    assert authored["success"] is True
    assert authored["generation"] == 1
    assert authored["expected_artifacts"] == ["suite_test.py"]
    assert authored["artifacts"] == [{"name": "suite_test.py", "content": "def test_one(): ..."}]
    assert authored["outputs"] == {"test_result": {"executed": True, "tests_passed": True}}
    assert authored["calls"] == [
        {
            "seed": 1000,
            "messages_sha256": _digest([{"role": "user", "content": "a task"}]),
            "reply": "reply 1",
            "termination": "stop",
        }
    ]


async def test_a_handler_that_raises_while_authoring_is_recorded_and_never_a_pass():
    class _Raises:
        async def handle(self, context, inputs):
            if isinstance(context.llm, entry.StopAtTheCall):
                await context.llm.chat_stream_with_usage([_message(inputs["text"])])
            raise RuntimeError("the suite's tree could not be laid")

    records = await _run(
        {
            "arm": "baseline",
            "seed": 0,
            "cases": [_envelope("env_a", "a task")],
            "schedule": [["env_a", 0]],
        },
        _Raises(),
        _Model(),
    )

    authored = records[-1]
    assert authored["success"] is False
    assert authored["raised"] == "RuntimeError: the suite's tree could not be laid"


# --- the host runner -----------------------------------------------------------------------


def _git(checkout: Path, *argv: str) -> str:
    return subprocess.run(
        [
            "git",
            "-C",
            str(checkout),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            *argv,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    tree = tmp_path / "change"
    (tree / "src" / "squadops").mkdir(parents=True)
    (tree / "adapters").mkdir()
    (tree / "src" / "squadops" / "notes.py").write_text("NOTES = 'one'\n")
    (tree / "adapters" / "port.py").write_text("PORT = 1\n")
    _git(tree, "init", "-q")
    _git(tree, "add", ".")
    _git(tree, "commit", "-q", "-m", "a change")
    return tree


def test_a_committed_checkout_is_named_by_its_commit_and_an_uncommitted_change_is_refused(checkout):
    assert runner.tree_identity(checkout) == _git(checkout, "rev-parse", "HEAD")

    (checkout / "src" / "squadops" / "notes.py").write_text("NOTES = 'two'\n")

    with pytest.raises(SystemExit, match=r"1 uncommitted change\(s\) under src/ and adapters/"):
        runner.tree_identity(checkout)


def test_a_directory_that_holds_no_source_is_refused(tmp_path):
    (tmp_path / "src").mkdir()

    with pytest.raises(SystemExit, match="no adapters/ directory"):
        runner.tree_identity(tmp_path)


@pytest.mark.parametrize(
    ("loaded", "refusal"),
    [
        (
            {"baseline": "/app/src/squadops", "source_tree": "/tmp/replay-trees/x/src/squadops"},
            None,
        ),
        (
            {"baseline": "/app/src/squadops", "source_tree": "/app/src/squadops"},
            "the source-tree arm loaded /app/src/squadops, not the tree laid at /tmp/replay-trees/x",
        ),
        (
            {
                "baseline": "/tmp/replay-trees/x/src/squadops",
                "source_tree": "/tmp/replay-trees/x/src/squadops",
            },
            "the baseline arm loaded the source tree (/tmp/replay-trees/x/src/squadops)",
        ),
        ({"baseline": "/app/src/squadops"}, "an arm reported no code"),
    ],
)
def test_each_arm_must_have_loaded_the_code_it_names(loaded, refusal):
    records = [
        {"record": "tree", "arm": arm, "package": package} for arm, package in loaded.items()
    ]

    assert runner.arm_code_refusal(records, "/tmp/replay-trees/x") == refusal


def _prompt(case: str, arm: str, sha: str | None, **more) -> dict:
    record = {"record": "prompt", "envelope_id": case, "arm": arm, **more}
    return {**record, "messages_sha256": sha, "chars": 10} if sha else record


def test_a_case_is_authored_only_when_the_tree_changes_its_prompt():
    records = [
        _prompt("changed", "baseline", "aaa", is_the_capture=True),
        _prompt("changed", "source_tree", "bbb"),
        _prompt("same", "baseline", "ccc"),
        _prompt("same", "source_tree", "ccc"),
        _prompt("unbuilt", "baseline", "ddd"),
        _prompt("unbuilt", "source_tree", None, ended_before_the_call="KeyError: 'notes'"),
        _prompt("one_arm", "baseline", "eee"),
    ]

    readings = runner.prompt_readings(records, ["changed", "same", "unbuilt", "one_arm"])

    assert {case: r["changed"] for case, r in readings.items()} == {
        "changed": True,
        "same": False,
        "unbuilt": False,
        "one_arm": False,
    }
    assert readings["changed"]["baseline_is_the_capture"] is True
    assert readings["same"]["unbuilt"] == {}
    # Neither is "the same": an arm that built no prompt is named, with what it said.
    assert readings["unbuilt"]["unbuilt"] == {"source_tree": "KeyError: 'notes'"}
    assert readings["one_arm"]["unbuilt"] == {"source_tree": "no prompt record"}
    assert runner.tree_schedule(readings, 2) == [["changed", 0], ["changed", 1]]


def test_the_summary_counts_each_arm_and_prints_no_prompt_or_file_text():
    readings = runner.prompt_readings(
        [
            _prompt("changed", "baseline", "aaa", is_the_capture=True),
            _prompt("changed", "source_tree", "bbb"),
            _prompt("same", "baseline", "ccc"),
            _prompt("same", "source_tree", "ccc"),
        ],
        ["changed", "same"],
    )
    authored = [
        {"record": "authoring", "envelope_id": "changed", "arm": arm, "success": ok, "calls": calls}
        for arm, ok, calls in (
            ("baseline", True, [{}]),
            ("baseline", True, [{}]),
            ("source_tree", True, [{}]),
            ("source_tree", False, [{}, {}, {}]),
        )
    ]

    lines = runner.tree_summary(readings, authored)

    assert lines[0].startswith("  2 cases: 1 whose prompt the tree changes, 1 it leaves the same")
    assert "    baseline: 2 of 2 succeeded, 0 raised, 0 re-asks" in lines
    assert "    source_tree: 1 of 2 succeeded, 0 raised, 2 re-asks" in lines


@pytest.fixture
def wired(monkeypatch, checkout, tmp_path):
    """``main()`` with the store, the containers and the in-container entry stood in: what reaches
    the entry is what the test reads."""
    cases = [_envelope("env_changed", "a task"), _envelope("env_same", "another task")]
    calls: list[dict] = []
    laid: list[str] = []
    removed: list[str] = []

    def run_arm(container, payload, tree):
        calls.append({"container": container, "tree": tree, **payload})
        package = f"{tree}/src/squadops" if tree else "/app/src/squadops"
        records = [{"record": "tree", "arm": payload["arm"], "package": package}]
        for case in payload["cases"]:
            moved = tree is not None and case["envelope_id"] == "env_changed"
            records.append(
                {
                    "record": "prompt",
                    "arm": payload["arm"],
                    "envelope_id": case["envelope_id"],
                    "messages_sha256": "moved" if moved else case["messages_sha256"],
                    "chars": 12 if moved else 6,
                    "is_the_capture": not moved,
                }
            )
        for case, generation in payload.get("schedule") or []:
            records.append(
                {
                    "record": "authoring",
                    "arm": payload["arm"],
                    "envelope_id": case,
                    "generation": generation,
                    "success": True,
                    "calls": [{"seed": payload["seed"] + 1000 * generation}],
                }
            )
        return records

    monkeypatch.setattr(runner, "_envelopes", lambda args: cases)
    monkeypatch.setattr(runner, "_container_for", lambda role: f"squadops-{role}")
    monkeypatch.setattr(runner, "_framework_sha", lambda container: "f" * 40)
    monkeypatch.setattr(runner, "_run_tree_arm", run_arm)
    monkeypatch.setattr(
        runner, "_lay_tree", lambda c, checkout, e: laid.append(e) or f"/tmp/replay-trees/{e}"
    )
    monkeypatch.setattr(runner, "_remove_tree", lambda c, e: removed.append(e))
    argv = [
        "run_authoring_replay.py",
        "--experiment",
        "notes-v1",
        "--envelope",
        "env_changed",
        "--envelope",
        "env_same",
        "--source-tree",
        str(checkout),
        "--records-dir",
        str(tmp_path / "records"),
        "--generations",
        "2",
        "--seed",
        "7",
    ]
    return SimpleNamespace(
        argv=argv,
        calls=calls,
        laid=laid,
        removed=removed,
        directory=tmp_path / "records" / "notes-v1",
        checkout=checkout,
    )


def test_a_source_tree_replay_authors_the_changed_case_in_both_arms_on_the_same_seeds(
    wired, monkeypatch
):
    monkeypatch.setattr(sys, "argv", wired.argv)

    assert runner.main() == 0

    # Entered at main(): the prompts of both arms first, with no model, then both arms' authorings.
    assert [(c["arm"], c.get("prompts_only", False), c["tree"]) for c in wired.calls] == [
        ("baseline", True, None),
        ("source_tree", True, "/tmp/replay-trees/notes-v1"),
        ("baseline", False, None),
        ("source_tree", False, "/tmp/replay-trees/notes-v1"),
    ]
    authorings = wired.calls[2:]
    assert [c["schedule"] for c in authorings] == [[["env_changed", 0], ["env_changed", 1]]] * 2
    assert [c["seed"] for c in authorings] == [7, 7]
    assert wired.laid == ["notes-v1"] and wired.removed == ["notes-v1"]
    results = [
        json.loads(line) for line in (wired.directory / "results.jsonl").read_text().splitlines()
    ]
    assert sorted((r["arm"], r["generation"]) for r in results if r["record"] == "authoring") == [
        ("baseline", 0),
        ("baseline", 1),
        ("source_tree", 0),
        ("source_tree", 1),
    ]
    manifest = json.loads((wired.directory / "manifest.json").read_text())
    assert manifest["source_tree_git_sha"] == _git(wired.checkout, "rev-parse", "HEAD")
    assert manifest["framework_git_sha"] == "f" * 40
    assert (manifest["generations"], manifest["seed"]) == (2, 7)


def test_a_prompts_only_pass_makes_no_authoring_call_and_freezes_nothing(wired, monkeypatch):
    monkeypatch.setattr(sys, "argv", [*wired.argv, "--prompts-only"])

    assert runner.main() == 0

    assert [c.get("prompts_only") for c in wired.calls] == [True, True]
    assert (wired.directory / "prompts.jsonl").exists()
    assert not (wired.directory / "manifest.json").exists()
    assert wired.removed == ["notes-v1"]


def test_a_tree_the_container_did_not_load_stops_the_replay_before_any_model_call(
    wired, monkeypatch
):
    def never_loaded(container, payload, tree):
        return [{"record": "tree", "arm": payload["arm"], "package": "/app/src/squadops"}]

    monkeypatch.setattr(runner, "_run_tree_arm", never_loaded)
    monkeypatch.setattr(sys, "argv", wired.argv)

    with pytest.raises(SystemExit, match="the source-tree arm loaded /app/src/squadops"):
        runner.main()

    assert wired.removed == ["notes-v1"]
    assert not (wired.directory / "results.jsonl").exists()


def test_a_rerun_of_a_named_experiment_on_another_commit_is_refused(wired, monkeypatch):
    monkeypatch.setattr(sys, "argv", wired.argv)
    assert runner.main() == 0
    (wired.checkout / "src" / "squadops" / "notes.py").write_text("NOTES = 'two'\n")
    _git(wired.checkout, "commit", "-q", "-am", "the change, changed")

    with pytest.raises(SystemExit, match="manifest is frozen and differs"):
        runner.main()


@pytest.mark.parametrize(
    ("extra", "says"),
    [
        (["--rubric", "lesson.x@1"], "--source-tree is its own experiment"),
        (["--validity-only"], "--source-tree is its own experiment"),
    ],
)
def test_a_source_tree_replay_takes_no_other_experiments_options(
    wired, monkeypatch, capsys, extra, says
):
    monkeypatch.setattr(sys, "argv", [*wired.argv, *extra])

    with pytest.raises(SystemExit):
        runner.main()

    assert says in capsys.readouterr().err
    assert wired.calls == []


# --- a skills replay on a checkout's code and skills (SIP-0116 §17af, #3674) --------------------

_CASES = """\
# Skill cases `fixture-skills@1`
cases:
  - id: propose-a-chime
    task_type: strategy.propose_increment
    skillset: fixture-design
    expect: {stop: "no scenario:"}
  - id: propose-a-door
    task_type: strategy.propose_increment
    skillset: fixture-design
    expect: {accepted: true}
  - id: test-the-door
    task_type: qa.test
    skillset: fixture-qa
    expect: {accepted: true}
"""


@pytest.fixture
def skilled(monkeypatch, checkout, tmp_path):
    """``main()`` on a skills replay, with the store and ``docker`` stood in: every command the
    runner would run, and what it pipes to the entry point."""
    held = tmp_path / "skill_replay_cases"
    held.mkdir()
    (held / "fixture-skills.yaml").write_text(_CASES)
    commands: list[list[str]] = []
    piped: list[dict] = []
    answer = SimpleNamespace(returncode=0, stdout="", stderr="")
    really = subprocess.run

    def run(command, **kwargs):
        if command[0] != "docker":
            return really(command, **kwargs)
        commands.append(command)
        if "stdin" in kwargs:
            piped.append(json.load(kwargs["stdin"]))
            return answer
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    envelopes = [
        {
            **_envelope("env_s", "a proposal"),
            "role": "strat",
            "task_type": "strategy.propose_increment",
        },
        {**_envelope("env_q", "a suite"), "role": "qa", "task_type": "qa.test"},
    ]
    for envelope in envelopes:
        envelope.setdefault("seam", "s")
        envelope.setdefault("captured_at", "2026-12-08T01:00:00+00:00")
    monkeypatch.setattr(runner, "_SKILL_CASES", held)
    monkeypatch.setattr(runner, "_envelopes", lambda args: envelopes)
    monkeypatch.setattr(runner, "_container_for", lambda role: f"squadops-{role}")
    monkeypatch.setattr(runner, "_framework_sha", lambda container: "f" * 40)
    monkeypatch.setattr(runner.subprocess, "run", run)
    argv = ["run_authoring_replay.py", "--experiment", "skill-v1", "--envelope", "env_s"]
    argv += ["--envelope", "env_q", "--skill-cases", "fixture-skills@1", "--generations", "1"]
    argv += ["--source-tree", str(checkout), "--records-dir", str(tmp_path / "records")]
    return SimpleNamespace(
        argv=argv,
        commands=commands,
        piped=piped,
        answer=answer,
        checkout=checkout,
        directory=tmp_path / "records" / "skill-v1",
    )


def test_a_changed_skill_is_replayed_from_its_checkout_on_the_cases_named(skilled, monkeypatch):
    """Bugs caught: the checkout accepted and never run, so the image's own skills are read as the
    changed ones; the whole file run where one role's cases were asked for; and a tree left in the
    agent's container."""
    monkeypatch.setattr(sys, "argv", [*skilled.argv, "--case", "propose-a-door"])

    assert runner.main() == 0

    tree = "/tmp/replay-trees/skill-v1"
    [payload] = skilled.piped
    assert payload["source_tree"] == tree
    assert [e["envelope_id"] for e in payload["cases"]] == ["env_s#propose-a-door"]
    assert payload["arms"] == ["baseline", "skills"]
    [entry_call] = [c for c in skilled.commands if "/tmp/authoring_replay.py" in c]
    assert entry_call[:6] == ["docker", "exec", "-i", "-e", f"PYTHONPATH={tree}/src:{tree}"] + [
        "squadops-strat"
    ]
    laid = [
        c for c in skilled.commands if c[1] == "cp" and c[-1].startswith(f"squadops-strat:{tree}")
    ]
    assert [c[2] for c in laid] == [str(skilled.checkout / p) for p in ("src", "adapters")]
    assert skilled.commands[-1] == ["docker", "exec", "squadops-strat", "rm", "-rf", tree]
    assert not [c for c in skilled.commands if "squadops-qa" in " ".join(c)]
    manifest = json.loads((skilled.directory / "manifest.json").read_text())
    assert manifest["source_tree_git_sha"] == _git(skilled.checkout, "rev-parse", "HEAD")
    assert [c["case"] for c in manifest["cases"]] == ["propose-a-door"]
    assert manifest["rubric_sha256"] == hashlib.sha256(_CASES.encode()).hexdigest()


def test_a_tree_the_entry_point_refused_ends_the_replay_and_is_taken_out(skilled, monkeypatch):
    skilled.answer.returncode = 1
    skilled.answer.stderr = "loaded /app/src/squadops, not the source tree laid at /tmp/x"
    monkeypatch.setattr(sys, "argv", skilled.argv)

    with pytest.raises(SystemExit, match="not the source tree laid at"):
        runner.main()

    assert skilled.commands[-1][-3:] == ["rm", "-rf", "/tmp/replay-trees/skill-v1"]
    assert not (skilled.directory / "results.jsonl").exists()


@pytest.mark.parametrize("ran_from", ["the tree", "another copy"])
def test_the_entry_point_replays_a_tree_only_from_that_trees_own_code(tmp_path, ran_from):
    """The entry point itself, as the container runs it. Bug caught: a tree the interpreter never
    imported, whose cases the image's own skills then answer under the tree's commit."""
    root = _DEV.parents[1]
    tree = str(root) if ran_from == "the tree" else str(tmp_path)

    done = subprocess.run(
        [sys.executable, str(_DEV / "authoring_replay.py")],
        input=json.dumps({"source_tree": tree}),
        env={"PYTHONPATH": f"{root}/src:{root}", "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )

    refused = f"loaded {root}/src/squadops, not the source tree laid at {tmp_path}"
    assert (refused in done.stderr) is (ran_from == "another copy")
    assert done.returncode == 1 and done.stdout == ""


@pytest.mark.parametrize(
    ("extra", "says"),
    [
        (["--prompts-only"], "a skills replay's no-model pass is --validity-only"),
        (["--own-skills"], "--own-skills belongs to a --source-tree experiment of its own"),
        (["--add-tree-input", "a.b=1"], "--add-tree-input belongs to a --source-tree experiment"),
        (["--rubric", "lesson.x@1"], "--skill-cases is its own experiment"),
        (["--case", "propose-a-lamp"], "propose-a-lamp: fixture-skills@1 holds no such case"),
    ],
)
def test_a_skills_replay_on_a_checkout_refuses_what_it_cant_run(
    skilled, monkeypatch, capsys, extra, says
):
    monkeypatch.setattr(sys, "argv", [*skilled.argv, *extra])

    with pytest.raises(SystemExit) as stopped:
        runner.main()

    assert says in capsys.readouterr().err + str(stopped.value)
    assert skilled.piped == [] and not skilled.directory.exists()


def test_each_arm_is_handed_its_own_copys_skills_in_the_captured_ones_place():
    """Bugs caught: a skill's changed text never under test, since the capture's stands in both
    arms; and a task whose cycle required no skillset handed one."""
    captured = {"skills": [{"skillset": "design", "skill": s, "digest": "old"} for s in "ab"]}

    own = entry.with_own_skills(
        {**captured, "text": "t"}, lambda name: [{"skillset": name, "skill": "a", "digest": "new"}]
    )

    assert own == {
        "text": "t",
        "skills": [{"skillset": "design", "skill": "a", "digest": "new"}],
    }
    assert entry.with_own_skills({"text": "t"}, lambda name: 1 / 0) == {"text": "t"}


@pytest.mark.parametrize("asked", [True, False])
def test_own_skills_reaches_both_arms_and_the_manifest_only_when_asked(wired, monkeypatch, asked):
    monkeypatch.setattr(sys, "argv", [*wired.argv, *(["--own-skills"] if asked else [])])

    assert runner.main() == 0

    assert [call["own_skills"] for call in wired.calls] == [asked] * 4
    manifest = json.loads((wired.directory / "manifest.json").read_text())
    assert manifest.get("own_skills", False) is asked


def test_an_input_the_code_requires_is_given_to_a_capture_that_lacks_it(wired, monkeypatch):
    """Entered at ``main()``. Bugs caught: an old capture's missing input given to one arm and not
    the other; one the capture recorded written over; and a record that doesn't say it was given."""
    given = [*wired.argv, "--add-input", 'launch.pages=["/a"]', "--add-input", "launch.unread=0"]
    recorded = {"launch": {"pages": ["/b"], "scope": "x"}}
    lacking = [
        {**e, "inputs": {**e["inputs"], "launch": {"scope": "x"}}} for e in runner._envelopes(None)
    ]
    monkeypatch.setattr(runner, "_envelopes", lambda args: lacking)
    monkeypatch.setattr(sys, "argv", given)

    assert runner.main() == 0

    launches = [case["inputs"]["launch"] for call in wired.calls for case in call["cases"]]
    assert launches == [{"scope": "x", "pages": ["/a"], "unread": 0}] * 8
    assert lacking[0]["inputs"]["launch"] == {"scope": "x"}
    manifest = json.loads((wired.directory / "manifest.json").read_text())
    assert manifest["added_inputs"] == {"launch.pages": ["/a"], "launch.unread": 0}
    wired.calls.clear()

    monkeypatch.setattr(runner, "_envelopes", lambda args: [{**lacking[0], "inputs": recorded}])
    with pytest.raises(SystemExit, match="launch.pages: env_changed holds it already"):
        runner.main()
    monkeypatch.setattr(runner, "_envelopes", lambda args: [{**lacking[0], "inputs": {}}])
    with pytest.raises(SystemExit, match="launch.pages: env_changed has no such place"):
        runner.main()
    assert wired.calls == []


def test_an_input_only_the_checkout_requires_reaches_its_arm_alone(wired, monkeypatch):
    """#3482, entered at ``main()``. Bug caught: a key the checkout's code requires and the deploy's
    refuses, given to both arms or to neither, so one of them builds no prompt and nothing runs."""
    lacking = [
        {**e, "inputs": {**e["inputs"], "place": {"states": 2}}} for e in runner._envelopes(None)
    ]
    monkeypatch.setattr(runner, "_envelopes", lambda args: lacking)
    monkeypatch.setattr(sys, "argv", [*wired.argv, "--add-tree-input", "place.reads_as=[]"])

    assert runner.main() == 0

    handed = [(c["arm"], case["inputs"]["place"]) for c in wired.calls for case in c["cases"]]
    assert (
        handed
        == [
            *[("baseline", {"states": 2})] * 2,
            *[("source_tree", {"states": 2, "reads_as": []})] * 2,
        ]
        * 2
    )  # each arm's prompts, then each arm's authorings
    manifest = json.loads((wired.directory / "manifest.json").read_text())
    assert manifest["added_tree_inputs"] == {"place.reads_as": []}
    assert "added_inputs" not in manifest

    monkeypatch.setattr(sys, "argv", [*wired.argv, "--add-tree-input", "place.states=3"])
    with pytest.raises(SystemExit, match="--add-tree-input place.states: env_changed holds it"):
        runner.main()


@pytest.mark.parametrize("given", ["launch.pages", "launch.pages=", "=1", "launch..pages=[]"])
def test_an_added_input_that_isnt_a_path_and_a_value_is_refused(wired, monkeypatch, capsys, given):
    monkeypatch.setattr(sys, "argv", [*wired.argv, "--add-input", given])

    with pytest.raises(SystemExit):
        runner.main()

    assert "is not <path>=<json>" in capsys.readouterr().err
    assert wired.calls == []


def test_cases_are_named_only_for_a_skills_replay(wired, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [*wired.argv, "--case", "propose-a-door"])

    with pytest.raises(SystemExit):
        runner.main()

    assert "--case names cases of a --skill-cases file" in capsys.readouterr().err
    assert wired.calls == []
