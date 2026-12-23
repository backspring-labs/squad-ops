"""The replay's host runner (SIP-0110 §0.11–§0.12; slice 2, #2106): what it decides before any case
runs.

What bugs would these catch? A lesson handed to a case whose cutoff its evidence postdates (the
two-units-at-once case, §0.15 temporal validity); a named experiment rerun with a lesson edited,
reported as if it were the frozen one (§0.12 experiment manifest); a rubric's version named while
another version's text reads the outputs (#2313).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from squadops.memory.replay import CitedEvidence, ReplayLesson

pytestmark = [pytest.mark.domain_memory]

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "run_authoring_replay.py"
_spec = importlib.util.spec_from_file_location("run_authoring_replay", _SCRIPT)
runner = importlib.util.module_from_spec(_spec)
sys.modules["run_authoring_replay"] = runner
_spec.loader.exec_module(runner)

T = datetime(2026, 10, 8, 3, 0, tzinfo=UTC)


def _envelope(envelope_id: str, captured: datetime, cycle: str) -> dict:
    return {
        "envelope_id": envelope_id,
        "task_type": "strategy.propose_increment",
        "seam": "proposal_writing",
        "messages_sha256": envelope_id,
        "captured_at": captured.isoformat(),
        "cycle_id": cycle,
        "chat_kwargs": {"model": "qwen3.8:27b"},
    }


def _args(**change) -> Namespace:
    return Namespace(
        **{
            "experiment": "e1",
            "static_guidance": None,
            "generations": 2,
            "seed": 7,
            "rubric": "r@1",
            "framework_git_sha": "99d4a11e",
            "case": [],
            "source_tree": None,
            "records_dir": None,
            "add_input": [],
            "add_tree_input": [],
            **change,
        }
    )


def test_each_case_is_handed_only_lessons_its_cutoff_could_have_seen():
    """Two units at once: the lesson's source failed again between the two targets' captures. It
    reaches the later target only; the earlier one's exclusion is recorded with its reason."""
    lesson = ReplayLesson(
        "pat_a@1",
        "Name the element.",
        (
            CitedEvidence("o1", T - timedelta(hours=2), "cyc_source"),
            CitedEvidence("o2", T + timedelta(minutes=30), "cyc_source"),
        ),
    )
    early = _envelope("env_early", T + timedelta(minutes=10), "cyc_a")
    late = _envelope("env_late", T + timedelta(hours=1), "cyc_b")

    frozen, case_lessons = runner.plan(_args(), [early, late], [lesson])

    assert case_lessons == {
        "env_early": [],
        "env_late": [{"revision_id": "pat_a@1", "claim": "counterfactual"}],
    }
    [excluded] = frozen["excluded"]
    assert (
        excluded["envelope_id"] == "env_early" and "after the target's cutoff" in excluded["reason"]
    )
    assert frozen["arms"] == ["baseline", "scoped_memory"]


def test_a_frozen_experiment_refuses_a_changed_rerun_and_accepts_the_same_one(tmp_path):
    lesson = ReplayLesson("pat_a@1", "Name it.", (CitedEvidence("o1", T - timedelta(hours=1)),))
    envelopes = [_envelope("env_1", T, "cyc_a")]
    frozen, _ = runner.plan(_args(), envelopes, [lesson])
    runner._freeze(tmp_path, frozen)

    again, _ = runner.plan(_args(), envelopes, [lesson])
    runner._freeze(tmp_path, again)  # the same experiment, a later clock: accepted
    edited, _ = runner.plan(
        _args(), envelopes, [ReplayLesson("pat_a@1", "Name it, edited.", lesson.cited)]
    )

    with pytest.raises(SystemExit, match="frozen and differs"):
        runner._freeze(tmp_path, edited)
    assert json.loads((tmp_path / "manifest.json").read_text())["lessons"] == frozen["lessons"]


def _text_sha(path: Path) -> str:
    return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def test_a_held_rubric_is_pinned_by_the_text_its_version_names():
    """#2274 edited the rubric from @2 to @3 in place, so an experiment naming @2 was read by @3's
    text. Each version names its own file's text, and @2's is kept for the results scored with it."""
    envelopes = [_envelope("env_1", T, "cyc_a")]
    rubrics = _SCRIPT.parents[2] / "src" / "squadops" / "memory" / "replay_rubrics"

    pinned = {
        version: runner.plan(
            _args(rubric=f"lesson.criterion_already_satisfied@{version}"), envelopes, []
        )[0]["rubric_sha256"]
        for version in ("2", "3")
    }

    assert pinned == {
        "2": _text_sha(rubrics / "criterion_already_satisfied@2.md"),
        "3": _text_sha(rubrics / "criterion_already_satisfied.md"),
    }


@pytest.mark.parametrize("version", ["1", "4"])
def test_a_held_rubric_named_at_a_version_no_file_holds_is_refused(version):
    with pytest.raises(SystemExit, match="holds lesson.criterion_already_satisfied at @2, @3;"):
        runner.plan(
            _args(rubric=f"lesson.criterion_already_satisfied@{version}"),
            [_envelope("env_1", T, "cyc_a")],
            [],
        )


def test_a_validity_pass_freezes_no_manifest_and_is_held_to_none(tmp_path):
    """Bug caught (#3148): a validity-only pass freezing its own generations and seed, so the run
    it was the check for is refused as a different experiment. Found on the Spark, whose plan ran
    the pass with the defaults and the run with three generations."""
    envelopes = [_envelope("env_a", T, "cyc_a")]
    checked, _ = runner.plan(_args(generations=1, seed=0), envelopes, [])
    run, _ = runner.plan(_args(generations=3, seed=7), envelopes, [])
    another, _ = runner.plan(_args(generations=2, seed=7), envelopes, [])

    runner._freeze(tmp_path, checked, validity_only=True)
    assert tmp_path.is_dir() and not (tmp_path / "manifest.json").exists()

    runner._freeze(tmp_path, run)
    assert json.loads((tmp_path / "manifest.json").read_text())["generations"] == 3
    runner._freeze(tmp_path, checked, validity_only=True)  # a later pass is held to nothing
    with pytest.raises(SystemExit, match="frozen and differs"):
        runner._freeze(tmp_path, another)


def test_a_skills_validity_pass_leaves_the_run_free_to_freeze_its_own_manifest(
    cases_dir, tmp_path, monkeypatch
):
    """Wiring, entered at the skills replay's main path with the container stood in. Bug caught:
    the flag not reaching the freeze, so the fix holds in ``_freeze`` and nowhere it is called."""
    monkeypatch.setattr(runner, "_REPO", tmp_path)
    monkeypatch.setattr(runner, "_run_in", lambda container, payload: [])
    envelopes = [
        _typed("env_s", "strategy.propose_increment", "strat"),
        _typed("env_q", "qa.test", "qa"),
    ]
    containers = {"strat": "nat", "qa": "eve"}
    common = {
        "skill_cases": "fixture-skills@2",
        "private_skill_cases": None,
        "product_checkout": None,
        "spec_argv": [],
    }

    runner._skills_main(
        _args(generations=1, seed=0, validity_only=True, **common), envelopes, containers
    )
    manifest = tmp_path / "var" / "replays" / "e1" / "manifest.json"
    assert not manifest.exists()

    runner._skills_main(
        _args(generations=3, seed=7, validity_only=False, **common), envelopes, containers
    )
    assert json.loads(manifest.read_text())["generations"] == 3


def test_a_rubric_edited_under_its_version_is_a_different_experiment(tmp_path, monkeypatch):
    """The label can't show an in-place edit and the text's hash can, so a frozen experiment refuses
    a rerun whose rubric changed under the same version. A label no file holds records no text."""
    rubrics = tmp_path / "rubrics"
    rubrics.mkdir()
    monkeypatch.setattr(runner, "_RUBRICS", rubrics)
    envelopes = [_envelope("env_1", T, "cyc_a")]
    unheld, _ = runner.plan(_args(rubric="validity@exploratory"), envelopes, [])
    (rubrics / "r.md").write_text("# Rubric `r@1`\n\nRead it.\n", encoding="utf-8")
    runner._freeze(tmp_path, runner.plan(_args(), envelopes, [])[0])
    (rubrics / "r.md").write_text("# Rubric `r@1`\n\nRead it differently.\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="frozen and differs"):
        runner._freeze(tmp_path, runner.plan(_args(), envelopes, [])[0])
    assert unheld["rubric_sha256"] is None


# --- the skills replay (SIP-0116 §17p) -------------------------------------------------------

_SKILL_CASES = """\
# Skill cases `fixture-skills@{version}`
cases:
  - id: strategy-unobservable
    task_type: strategy.propose_increment
    skillset: fixture-design
    swaps:
      - path: [resolved_config, campaign_proposal, objective, statement]
        value: A chime plays when gold is picked up.
    expect: {{stop: "no scenario:"}}
  - id: strategy-capture
    task_type: strategy.propose_increment
    skillset: fixture-design
    expect: {{scenario_criterion: true}}
  - id: qa-capture
    task_type: qa.test
    skillset: fixture-qa
    expect: {{accepted: true, specs_pass: true}}
"""


@pytest.fixture
def cases_dir(tmp_path, monkeypatch):
    held = tmp_path / "skill_replay_cases"
    held.mkdir()
    (held / "fixture-skills.yaml").write_text(_SKILL_CASES.format(version="2"))
    (held / "fixture-skills@1.yaml").write_text(_SKILL_CASES.format(version="1") + "# older\n")
    monkeypatch.setattr(runner, "_SKILL_CASES", held)
    return held


def _typed(envelope_id: str, task_type: str, role: str) -> dict:
    return {**_envelope(envelope_id, T, "cyc_capture"), "task_type": task_type, "role": role}


def test_a_skills_experiment_pins_its_cases_by_text_and_gives_each_case_its_own_envelope(cases_dir):
    """Bugs caught: two cases that start from one capture sharing an id, so one's records
    overwrite the other's; and a cases file edited under the same version reading an experiment
    frozen with the earlier text."""
    cases, text = runner.skill_cases_text("fixture-skills@2")
    envelopes = [
        _typed("env_s", "strategy.propose_increment", "strat"),
        _typed("env_q", "qa.test", "qa"),
    ]

    frozen, case_envelopes, notes = runner.skill_plan(_args(), envelopes, cases, text)

    assert [e["envelope_id"] for e in case_envelopes] == [
        "env_s#strategy-unobservable",
        "env_s#strategy-capture",
        "env_q#qa-capture",
    ]
    assert frozen["arms"] == ["baseline", "skills"]
    assert frozen["rubric"] == "skill-cases.fixture-skills@2"
    assert frozen["rubric_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert frozen["cases"][0]["swaps"] == [
        {
            "path": ["resolved_config", "campaign_proposal", "objective", "statement"],
            "value": "A chime plays when gold is picked up.",
        }
    ]
    assert notes["env_q#qa-capture"]["expect"] == {"accepted": True, "specs_pass": True}
    older, older_text = runner.skill_cases_text("fixture-skills@1")
    assert older.version == "1" and older_text != text


_PRIVATE_CASES = """\
# Skill cases `fixture-private@1`
cases:
  - id: {case_id}
    task_type: qa.test
    skillset: fixture-qa
    expect: {{accepted: true}}
"""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_private_cases_run_after_the_repositorys_and_the_manifest_pins_their_file(
    cases_dir, tmp_path
):
    """#3378. Bugs caught: a private cases file edited under its version reading an experiment
    frozen with the earlier text, and a private case whose record can't be traced to its file."""
    outside = tmp_path / "outside" / "fixture-private.yaml"
    outside.parent.mkdir()
    outside.write_text(_PRIVATE_CASES.format(case_id="qa-own-file"))
    envelopes = [
        _typed("env_s", "strategy.propose_increment", "strat"),
        _typed("env_q", "qa.test", "qa"),
    ]
    cases, text = runner.skill_cases_text("fixture-skills@2")
    private, private_text = runner.private_cases_text(outside)

    joined, joined_text, pins = runner.with_private_cases(cases, text, private, private_text)
    frozen, case_envelopes, notes = runner.skill_plan(_args(), envelopes, joined, joined_text, pins)

    assert [e["envelope_id"] for e in case_envelopes] == [
        "env_s#strategy-unobservable",
        "env_s#strategy-capture",
        "env_q#qa-capture",
        "env_q#qa-own-file",
    ]
    assert frozen["rubric"] == "skill-cases.fixture-skills@2+fixture-private@1"
    assert frozen["rubric_sha256"] == _sha(text + private_text)
    assert notes["env_q#qa-own-file"]["cases_file"] == "fixture-private@1"
    assert notes["env_q#qa-own-file"]["cases_file_sha256"] == _sha(private_text)
    assert "cases_file" not in notes["env_q#qa-capture"]


def test_a_private_case_under_an_id_the_repository_holds_is_refused(cases_dir, tmp_path):
    """Bug caught: two cases under one id, so one's records overwrite the other's."""
    outside = tmp_path / "fixture-private.yaml"
    outside.write_text(_PRIVATE_CASES.format(case_id="qa-capture"))
    cases, text = runner.skill_cases_text("fixture-skills@2")
    private, private_text = runner.private_cases_text(outside)

    with pytest.raises(
        SystemExit, match="fixture-private@1 gives qa-capture, which fixture-skills@2"
    ):
        runner.with_private_cases(cases, text, private, private_text)


def test_a_private_cases_file_inside_the_repository_or_missing_is_refused(tmp_path, monkeypatch):
    """Bug caught: the private file committed beside the public one, which is the leak #3378
    moved it away from; and a mistyped path read as no private cases."""
    monkeypatch.setattr(runner, "_REPO", tmp_path / "repo")
    inside = tmp_path / "repo" / "scripts" / "private.yaml"
    inside.parent.mkdir(parents=True)
    inside.write_text(_PRIVATE_CASES.format(case_id="qa-own-file"))

    with pytest.raises(SystemExit, match="held outside the repository"):
        runner.private_cases_text(inside)
    with pytest.raises(SystemExit, match="No such file"):
        runner.private_cases_text(tmp_path / "nowhere.yaml")


@pytest.fixture
def product(tmp_path):
    """A product checkout whose code names a screen and a label of its own, and shows a line."""
    root = tmp_path / "product"
    (root / "src" / "Client").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "Client" / "Dock.luau").write_text(
        'local gui = newScreenGui("HB_Dock", 0)\n'
        'label.Name = "HB_TideLabel"\n'
        'label.Text = "The tide turns at noon"\n'
        'plain.Name = "HUD"\n'
        'print("ok")\n'
    )
    (root / "src" / "Shared").mkdir()
    (root / "src" / "Shared" / "TideRules.luau").write_text("return {}\n")
    for one_word in ("Scoreboard.luau", "loader.luau"):
        (root / "src" / "Shared" / one_word).write_text("return {}\n")
    (root / "tests" / "TideRules.spec.luau").write_text("")
    (root / "tests" / "run.luau").write_text("")
    (root / "README.md").write_text("a game")
    return root


def test_a_products_own_facts_are_read_from_its_checkout(product):
    """Bug caught: a plain word any game uses (`HUD`), a one-word file's name (`Dock`, `HUD`,
    `loader`), a root file's name or the stack's own runner path counted as the product's, so
    every invented case would be refused; and a module's name read twice, from its source and
    from its spec."""
    assert runner.product_facts(product) == {
        "path": {
            "src/Client/Dock.luau",
            "src/Shared/Scoreboard.luau",
            "src/Shared/TideRules.luau",
            "src/Shared/loader.luau",
            "tests/TideRules.spec.luau",
        },
        "name": {"HB_Dock", "HB_TideLabel"},
        "line": {"The tide turns at noon"},
        "module": {"TideRules"},
    }


def _public_case(statement: str, comment: str = "") -> str:
    return (
        "# Skill cases `fixture-skills@2`\n"
        f"# {comment}\n"
        "cases:\n"
        "  - id: own-case\n"
        "    task_type: strategy.propose_increment\n"
        "    skillset: fixture-design\n"
        "    swaps:\n"
        "      - path: [resolved_config, campaign_proposal, objective, statement]\n"
        f"        value: {json.dumps(statement)}\n"
        '    expect: {stop: "no scenario:"}\n'
    )


@pytest.mark.parametrize(
    ("statement", "comment", "found"),
    [
        ("Change src/Client/Dock.luau so the dock floats.", "", ["own-case: 1 of its paths"]),
        ("The label at @player.PlayerGui.HB_Dock.* reads.", "", ["own-case: 1 of its names"]),
        ("The sign says: The tide turns at noon.", "", ["own-case: 1 of its lines"]),
        (
            "HB_TideLabel in src/Client/Dock.luau shows it.",
            "",
            ["own-case: 1 of its paths, 1 of its names"],
        ),
        ("A chime plays.", "read on HB_Dock", ["its comments: 1 of its names"]),
        ("The hour comes from Shared.TideRules.", "", ["own-case: 1 of its modules"]),
        (
            "The HUD's Dock shows a tide clock under tests/run.luau; HB_Docks and TideRulesets "
            "are another's.",
            "",
            [],
        ),
    ],
)
def test_a_public_case_that_carries_a_product_fact_is_found_by_count(
    product, statement, comment, found
):
    """#3378. Bugs caught: a fact in a case's swap or the file's comments passing unseen; a
    longer name that only contains the product's read as it; and the finding printing the fact
    it found, into a terminal and a CI log."""
    findings = runner.product_fact_findings(
        _public_case(statement, comment), runner.product_facts(product)
    )

    assert findings == found
    assert not any(fact in " ".join(findings) for fact in ("Dock", "HB_", "tide", "Tide"))


def test_a_skills_replay_stops_before_anything_runs_when_its_public_cases_name_the_product(
    cases_dir, product, tmp_path, monkeypatch
):
    """Wiring, entered at the skills replay's main path. Bug caught: the check written and never
    called, or called after the manifest is frozen and the containers have run."""
    monkeypatch.setattr(runner, "_REPO", tmp_path)
    ran = []
    monkeypatch.setattr(runner, "_run_in", lambda container, payload: ran.append(container) or [])
    (cases_dir / "fixture-skills.yaml").write_text(
        _public_case("The label at @player.PlayerGui.HB_Dock.* reads.")
    )
    args = _args(
        skill_cases="fixture-skills@2",
        private_skill_cases=None,
        product_checkout=product,
        spec_argv=[],
        validity_only=False,
    )

    with pytest.raises(SystemExit) as stopped:
        runner._skills_main(
            args, [_typed("env_s", "strategy.propose_increment", "strat")], {"strat": "nat"}
        )

    assert "fixture-skills@2 carries the product's own structure" in str(stopped.value)
    assert "own-case: 1 of its names" in str(stopped.value)
    assert "--private-skill-cases" in str(stopped.value) and "HB_Dock" not in str(stopped.value)
    assert ran == [] and not (tmp_path / "var").exists()


@pytest.mark.parametrize(
    ("file", "module"),
    [
        ("src/Client/HUDController.luau", "HUDController"),
        ("src/Client/ShopUI.client.luau", "ShopUI"),
        ("src/Server/XPConfig.server.luau", "XPConfig"),
        ("src/Shared/tide_rules.luau", "tide_rules"),
        ("src/Shared/HB_Tides.luau", "HB_Tides"),
        ("src/Shared/TideBook/init.luau", "TideBook"),
        ("src/Server/TideBook/init.server.luau", "TideBook"),
        ("src/Shared/Util/init.luau", None),
        ("src/Shared/NPC.luau", None),
        ("src/Shared/_private.luau", None),
    ],
)
def test_a_modules_name_is_read_in_every_form_a_product_writes_one(tmp_path, file, module):
    """The MacBook lane's review of #3472. Bugs caught: a name led by an acronym or ending in
    one passing as nobody's, since no lowercase letter follows each capital; a module that is a
    folder read as `init`, which every such module is; and one word counted as the product's."""
    path = tmp_path / file
    path.parent.mkdir(parents=True)
    path.write_text("return {}\n")

    assert runner.product_facts(tmp_path)["module"] == ({module} if module else set())


def _skill(repo, name: str, text: str):
    path = repo.joinpath(*runner._SKILLSETS, "fixture-qa", "skills", name, "SKILL.md")
    path.parent.mkdir(parents=True)
    path.write_text(text)
    return path


def test_a_skill_that_carries_a_product_fact_is_found_by_file_and_count(product, tmp_path):
    """#3470. Bugs caught: only the first skill read; a file that isn't prompt text read (an
    image would raise); and the finding printing the fact it found."""
    _skill(tmp_path, "tests", "A spec: `tests/TideRules.spec.luau` requires `Shared.TideRules`.")
    _skill(tmp_path, "style", 'Log as `warn("The tide turns at noon")`; name a screen `HB_Dock`.')
    _skill(tmp_path, "invented", "A spec requires `Shared.Modules.PlotRules` under tests/run.luau.")
    (tmp_path.joinpath(*runner._SKILLSETS) / "fixture-qa" / "icon.png").write_bytes(b"\x89PNG\xff")

    findings = runner.skill_fact_findings(tmp_path, runner.product_facts(product))

    assert findings == [
        "fixture-qa/skills/style/SKILL.md: 1 of its names, 1 of its lines",
        "fixture-qa/skills/tests/SKILL.md: 1 of its paths, 1 of its modules",
    ]
    assert not any(fact in " ".join(findings) for fact in ("Dock", "HB_", "tide", "Tide"))


def test_a_repository_with_no_skills_has_no_finding(product, tmp_path):
    """Bug caught: a checkout laid without the skills directory raising before any replay."""
    assert runner.skill_fact_findings(tmp_path, runner.product_facts(product)) == []


@pytest.mark.parametrize("holds_the_skill", ["the repository", "the source tree"])
def test_a_skills_replay_stops_before_anything_runs_when_a_skill_names_the_product(
    cases_dir, product, tmp_path, monkeypatch, holds_the_skill
):
    """Wiring, entered at the skills replay's main path, with cases that name nothing. Bugs
    caught: the skills' check written and never called, so a skill's example lifted from the
    product is replayed against that same product and read as the skill working; and a changed
    skill replayed from its checkout (#3674) with the repository's text checked in its place."""
    repo, tree = tmp_path / "repo", tmp_path / "tree"
    monkeypatch.setattr(runner, "_REPO", repo)
    ran = []
    monkeypatch.setattr(runner, "_run_in", lambda container, payload: ran.append(container) or [])
    replayed = repo if holds_the_skill == "the repository" else tree
    _skill(replayed, "tests", "A worked spec requires `Shared.TideRules`.")
    args = _args(
        skill_cases="fixture-skills@2",
        private_skill_cases=None,
        source_tree=None if replayed is repo else tree,
        product_checkout=product,
        spec_argv=[],
        validity_only=False,
    )

    with pytest.raises(SystemExit) as stopped:
        runner._skills_main(
            args, [_typed("env_s", "strategy.propose_increment", "strat")], {"strat": "nat"}
        )

    assert "the repository's skills carry the product's own structure" in str(stopped.value)
    assert "fixture-qa/skills/tests/SKILL.md: 1 of its modules" in str(stopped.value)
    assert "TideRules" not in str(stopped.value)
    assert ran == [] and not (repo / "var").exists()


def test_a_skills_replay_given_private_cases_freezes_both_files_in_its_manifest(
    cases_dir, tmp_path, monkeypatch
):
    """Wiring, entered at the skills replay's main path. Bug caught: the flag parsed and never
    read, so the private cases silently don't run."""
    monkeypatch.setattr(runner, "_REPO", tmp_path / "repo")
    monkeypatch.setattr(runner, "_run_in", lambda container, payload: [])
    outside = tmp_path / "outside.yaml"
    outside.write_text(_PRIVATE_CASES.format(case_id="qa-own-file"))
    envelopes = [
        _typed("env_s", "strategy.propose_increment", "strat"),
        _typed("env_q", "qa.test", "qa"),
    ]
    args = _args(
        skill_cases="fixture-skills@2",
        private_skill_cases=outside,
        product_checkout=None,
        spec_argv=[],
        validity_only=False,
    )

    runner._skills_main(args, envelopes, {"strat": "nat", "qa": "eve"})

    frozen = json.loads(
        (tmp_path / "repo" / "var" / "replays" / "e1" / "manifest.json").read_text()
    )
    assert frozen["rubric"] == "skill-cases.fixture-skills@2+fixture-private@1"
    assert [c["case"] for c in frozen["cases"]][-1] == "qa-own-file"
    assert frozen["cases"][-1]["cases_file_sha256"] == _sha(outside.read_text())


@pytest.mark.parametrize(
    ("cases_id", "says"),
    [
        ("fixture-skills@3", "holds fixture-skills at @1, @2"),
        ("absent@1", "holds absent at no version"),
    ],
)
def test_a_cases_version_no_file_holds_is_refused(cases_dir, cases_id, says):
    with pytest.raises(SystemExit, match=says):
        runner.skill_cases_text(cases_id)


def test_a_cases_file_that_doesnt_read_fails_the_lookup_by_its_name(cases_dir):
    (cases_dir / "broken.yaml").write_text("# Cases\ncases: []\n")

    with pytest.raises(SystemExit, match="broken.yaml: the first line is"):
        runner.skill_cases_text("fixture-skills@2")


@pytest.mark.parametrize(
    ("envelopes", "says"),
    [
        ([_typed("env_q", "qa.test", "qa")], "holds 0 envelopes of strategy.propose_increment"),
        (
            [
                _typed("env_s", "strategy.propose_increment", "strat"),
                _typed("env_s2", "strategy.propose_increment", "strat"),
                _typed("env_q", "qa.test", "qa"),
            ],
            "holds 2 envelopes of strategy.propose_increment",
        ),
    ],
    ids=["none", "two"],
)
def test_a_case_whose_capture_is_missing_or_ambiguous_is_refused(cases_dir, envelopes, says):
    """Bug caught: a case silently skipped because the capture has no task of its type, or run
    on whichever of two captures came first."""
    cases, text = runner.skill_cases_text("fixture-skills@2")

    with pytest.raises(SystemExit, match=says):
        runner.skill_plan(_args(), envelopes, cases, text)


_RUNNER = """\
import pathlib, sys
ok = "ok" in pathlib.Path("tests/Shop.spec.luau").read_text()
print("PASS tests/Lives.spec.luau > a new player starts with five lives")
print("PASS tests/Shop.spec.luau > pays the bonus" if ok else "FAIL tests/Shop.spec.luau > pays the bonus [assertion] expected 11, got 10")
print(f"Tests: {2 if ok else 1} passed, {0 if ok else 1} failed, 0 errored, 0 setup, 2 total")
sys.exit(0 if ok else 1)
"""


@pytest.fixture
def checkout(tmp_path):
    product = tmp_path / "product"
    (product / "tests").mkdir(parents=True)
    (product / "tests" / "run.py").write_text(_RUNNER)
    (product / "tests" / "Lives.spec.luau").write_text("-- the product's own\n")
    (product / ".git").mkdir()
    return product


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("ok", {"passed": ["tests/Shop.spec.luau > pays the bonus"], "failed": []}),
        ("wrong", {"passed": [], "failed": ["FAILED tests/Shop.spec.luau > pays the bonus"]}),
    ],
    ids=["passes", "fails"],
)
def test_emitted_specs_are_run_on_a_copy_of_the_product_and_only_their_own_tests_count(
    checkout, spec, expected
):
    """Bugs caught: the product's own passing specs credited to the emitted one, so a spec that
    never ran reads as passing; and the run writing into the checkout it was given."""
    artifacts = [{"name": "tests/Shop.spec.luau", "content": spec}]

    specs = runner.run_specs(checkout, artifacts, (sys.executable, "tests/run.py"))

    assert specs == expected
    assert not (checkout / "tests" / "Shop.spec.luau").exists()


@pytest.mark.parametrize(
    ("artifacts", "argv", "says"),
    [
        ([{"name": "src/Shop.luau", "content": "x"}], ("true",), "no emitted file is a"),
        (
            [{"name": "tests/Shop.spec.luau", "content": "ok"}],
            ("no-such-runner-binary",),
            "the runner did not run",
        ),
        (
            [{"name": "tests/Shop.spec.luau", "content": "ok"}],
            (sys.executable, "-c", "print('nothing the reader knows')"),
            "unreadable",
        ),
    ],
    ids=["no-spec", "no-runner", "unreadable-output"],
)
def test_a_spec_run_that_shows_nothing_is_a_failure_with_its_reason(
    checkout, artifacts, argv, says
):
    """Bug caught: a missing runtime or an unread run counted as no failures."""
    specs = runner.run_specs(checkout, artifacts, argv)

    assert specs["passed"] == []
    assert any(says in f for f in specs["failed"]), specs


def test_an_emitted_path_that_leaves_the_product_is_refused(checkout):
    with pytest.raises(SystemExit, match="leaves the product"):
        runner.run_specs(checkout, [{"name": "../outside.spec.luau", "content": "x"}], ("true",))


_NEEDS_MODULE = """\
import pathlib, sys
there = pathlib.Path("src/Shop.luau").exists()
print("PASS tests/Shop.spec.luau > pays the bonus" if there else "FAIL tests/Shop.spec.luau > pays the bonus [assertion] src/Shop.luau is not there")
print(f"Tests: {1 if there else 0} passed, {0 if there else 1} failed, 0 errored, 0 setup, 1 total")
sys.exit(0 if there else 1)
"""


def test_a_spec_is_run_with_the_files_it_was_written_against_laid_beneath_it(checkout):
    """The checkout is the product at the pin, before the captured run's own change. Bugs caught:
    a spec for that change run without the change, so a sound spec reads as the skill's failure;
    and a file laid beneath counted as an emitted spec."""
    (checkout / "tests" / "run.py").write_text(_NEEDS_MODULE)
    spec = [{"name": "tests/Shop.spec.luau", "content": "ok"}]
    argv = (sys.executable, "tests/run.py")

    alone = runner.run_specs(checkout, spec, argv)
    laid = runner.run_specs(
        checkout,
        spec,
        argv,
        beneath=[
            {"name": "src/Shop.luau", "content": "return {}"},
            {"name": "tests/Old.spec.luau", "content": "ok"},
        ],
    )

    assert alone == {"passed": [], "failed": ["FAILED tests/Shop.spec.luau > pays the bonus"]}
    assert laid == {"passed": ["tests/Shop.spec.luau > pays the bonus"], "failed": []}
    assert not (checkout / "src").exists()


def test_the_files_a_test_task_was_written_against_come_from_its_own_inputs():
    """Bug caught: a test task's implementation file missing from its inputs passed over, so its
    spec is run on a product without the change and fails for want of it."""
    held = {
        "envelope_id": "env_q#qa-capture",
        "inputs": {
            "implementation_artifacts": ["src/Shop.luau"],
            "artifact_contents": {"src/Shop.luau": "return {}", "tests/run.luau": "-- runner"},
        },
    }
    missing = {**held, "inputs": {**held["inputs"], "artifact_contents": {}}}
    no_implementation = {"envelope_id": "env_d#dev-capture", "inputs": {"prd": None}}

    assert runner.under_test(held) == [{"name": "src/Shop.luau", "content": "return {}"}]
    assert runner.under_test(no_implementation) == []
    with pytest.raises(SystemExit, match="the task tests src/Shop.luau"):
        runner.under_test(missing)


#: A runner that runs one spec, as the product's does with a path after its script. The spec's
#: first line says how it reaches the module: ``lookup`` fails its test's own check when
#: ``src/Shop.luau`` is absent, and anything else fails to load.
_ONE_SPEC_RUNNER = """\
import pathlib, sys
spec = sys.argv[1]
there = pathlib.Path("src/Shop.luau").exists()
lookup = pathlib.Path(spec).read_text().startswith("lookup")
name = f"{spec} > pays the bonus"
if there:
    print(f"PASS {name}")
    print("Tests: 1 passed, 0 failed, 0 errored, 0 setup, 1 total")
elif lookup:
    print(f"FAIL {name} [assertion] Shop exists: got nil")
    print("Tests: 0 passed, 1 failed, 0 errored, 0 setup, 1 total")
else:
    print(f"FAIL {spec} [setup] Shop is not a valid member of Folder")
    print("Tests: 0 passed, 0 failed, 0 errored, 1 setup, 1 total")
sys.exit(0 if there else 1)
"""


@pytest.mark.parametrize(
    ("spec", "beneath", "reason"),
    [
        ("lookup", [{"name": "src/Shop.luau", "content": "return {}"}], "discriminates"),
        # Required at the top of the file: it can't load before the change (SIP-0109 §24ec).
        ("require", [{"name": "src/Shop.luau", "content": "return {}"}], "only_setup_failures"),
        # Nothing laid beneath: the spec fails after the change as it did before.
        ("lookup", [], "fails_on_candidate"),
    ],
    ids=["looked-up-in-the-test", "required-at-the-top", "no-implementation"],
)
def test_an_emitted_spec_is_judged_before_and_after_its_change_by_the_campaigns_rule(
    checkout, spec, beneath, reason
):
    """Entered at the host's own step, through ``discrimination_on_runner`` and the ``luau``
    reader. Bugs caught: a spec that only passes with the change counted as proving it, when it
    could never have failed for its own reason; and the two runs sharing one tree."""
    (checkout / "tests" / "run.py").write_text(_ONE_SPEC_RUNNER)
    artifacts = [
        {"name": "tests/Shop.spec.luau", "content": spec},
        {"name": "docs/notes.md", "content": "not a spec"},
    ]

    found = runner.spec_discrimination(
        checkout, artifacts, (sys.executable, "tests/run.py"), beneath=beneath
    )

    assert found == {"tests/Shop.spec.luau": reason}
    assert not (checkout / "src").exists()


def test_a_spec_whose_runner_never_ran_is_not_run_and_no_spec_is_no_judgement(checkout):
    """Edge: a missing runtime, and an authoring that emitted no spec."""
    spec = [{"name": "tests/Shop.spec.luau", "content": "lookup"}]

    assert runner.spec_discrimination(checkout, spec, ("no-such-runner-binary",)) == {
        "tests/Shop.spec.luau": "not_run"
    }
    assert (
        runner.spec_discrimination(checkout, [{"name": "src/Shop.luau", "content": "x"}], ()) == {}
    )


def test_a_suite_left_to_the_products_runner_is_run_there_and_judged_by_it():
    """Entered at the host's judging step. Bug caught (#3150): a qa task on a product whose suite
    only the product's runner runs comes back ``success=False`` by design, so its specs were
    never run and the hand-off read as the handler refusing the answer. Every QA case of
    ``roblox-skills-v1`` read ``not_met`` that way, and the baseline "accepted 0 of 3"."""
    notes = {"env_q#qa": {"expect": {"accepted": True, "specs_pass": True, "discriminates": True}}}
    record = {
        "record": "authoring",
        "envelope_id": "env_q#qa",
        "case": "qa",
        "arm": "skills",
        "generation": 0,
        "success": False,
        "error": "Tests not executed: left to the product's runner",
        "left_to_the_product_runner": True,
        "artifacts": [{"name": "tests/Shop.spec.luau", "content": "ok"}],
    }
    ran = []

    def specs_for(r):
        ran.append(r["case"])
        return {
            "passed": ["tests/Shop.spec.luau > pays the bonus"],
            "failed": [],
            "discrimination": {"tests/Shop.spec.luau": "discriminates"},
        }

    (judged,) = runner.judge_records([record], notes, specs_for)
    (unrun,) = runner.judge_records([record], notes, None)
    (refused,) = runner.judge_records(
        [{**record, "left_to_the_product_runner": False}], notes, specs_for
    )

    assert ran == ["qa"]
    assert (judged["verdict"], judged["findings"]) == ("met", [])
    assert judged["left_to_the_product_runner"] is True
    assert unrun["verdict"] == "not_judged"
    assert refused["verdict"] == "not_met"
    assert any("the handler refused the answer" in f for f in refused["findings"])


def test_only_the_skills_arm_is_held_to_its_cases_expectation():
    """Bug caught: a baseline, handed no skill, judged against a stop it could never give; or a
    spec expectation read as met when nothing ran it."""
    notes = {
        "env_s#stop": {"expect": {"stop": "no scenario:"}},
        "env_q#qa": {"expect": {"accepted": True, "specs_pass": True}},
    }
    stop = {"skillset": "s", "skill": "k", "opening": "no scenario:", "line": "no scenario: x"}
    spec = [{"name": "tests/Shop.spec.luau", "content": "ok"}]

    def record(envelope_id, case, arm, success, **more):
        return {
            "record": "authoring",
            "envelope_id": envelope_id,
            "case": case,
            "arm": arm,
            "generation": 0,
            "success": success,
            **more,
        }

    records = [
        {"record": "validity", "envelope_id": "env_s#stop", "valid": True},
        record("env_s#stop", "stop", "baseline", True, skill_stop=None),
        record("env_s#stop", "stop", "skills", False, skill_stop=stop),
        record("env_q#qa", "qa", "skills", True, skill_stop=None, artifacts=spec),
    ]
    ran: list[str] = []

    def specs_for(rec):
        ran.append(rec["case"])
        return {"passed": ["tests/Shop.spec.luau > pays the bonus"], "failed": []}

    unrun = runner.judge_records(records, notes, None)
    judged = runner.judge_records(records, notes, specs_for)

    assert [(j["case"], j["arm"], j.get("verdict")) for j in unrun] == [
        ("stop", "baseline", None),
        ("stop", "skills", "met"),
        ("qa", "skills", "not_judged"),
    ]
    assert [j.get("verdict") for j in judged] == [None, "met", "met"]
    assert ran == ["qa"]
    assert judged[2]["specs"]["passed"] == ["tests/Shop.spec.luau > pays the bonus"]


#: The captured inputs' shape, by task type, as far as the packaged cases reach into it: the keys
#: the Spark lane read from the capture's envelopes (#3041). A case of a task type with no shape
#: here can't be checked before it is run.
_CAPTURED_SHAPES = {
    "strategy.propose_increment": {
        "resolved_config": {
            "campaign_proposal": {
                "objective": {
                    "statement": "A merchant buying ten or more of one item pays a bulk bonus.",
                    "measurement": "one accepted increment",
                    "allowed_scope": ["src/Shared/**", "tests/**/*.spec.luau"],
                    "requirements": "repo:file:docs/DESIGN_NOTES.md@current",
                }
            }
        },
        "product_proposal": {
            "head": {"commit": "c" * 40, "tree": "t" * 64},
            "profile": {"public_surfaces": [], "test_files": ["tests/*.spec.luau"]},
            "requirements": {"content": "# The game", "ref": "repo:file:docs/DESIGN_NOTES.md"},
        },
        "source_repository": {"map": "- `src/` (137 files)", "paths": ["tests/run.luau"]},
    },
    "development.develop": {
        "subtask_description": "Create src/Shared/Modules/SalePricing.luau as a ModuleScript.",
        "subtask_focus": "SalePricing module",
        "expected_artifacts": ["src/Shared/Modules/SalePricing.luau"],
        "acceptance_criteria": [
            {
                "check": "count_at_least",
                "params": {"glob": "src/Shared/Modules/SalePricing.luau", "min_count": 1},
                "severity": "error",
                "description": "",
                "id": "",
            },
            "M1: Module exports a function computeSaleTotal(lines).",
        ],
        "artifact_contents": {"run_report.md": "# Run"},
        "acceptance_workspace_files": {"run_report.md": "# Run", "tests/run.luau": "-- runner"},
        "source_repository": {
            "checks": [{"id": "luau_tests", "argv": [".tools/lune", "run", "tests/run.luau"]}],
        },
    },
    "qa.test": {
        "subtask_description": "Author tests/criterion_T1.spec.luau, a Lune spec.",
        "subtask_focus": "criterion T1 spec suite",
        "expected_artifacts": ["tests/criterion_T1.spec.luau"],
        "implementation_artifacts": ["src/Shared/Modules/SalePricing.luau"],
        "acceptance_criteria": ["M5-T1a: The spec asserts computeSaleTotal(...) == 900."],
        "artifact_contents": {
            "run_report.md": "# Run",
            "src/Shared/Modules/SalePricing.luau": "return {}",
            "tests/PlotRules.spec.luau": "-- run with tests/run.luau",
            "tests/harness.luau": "-- loader",
            "tests/run.luau": "-- runner",
        },
        "acceptance_workspace_files": {
            "run_report.md": "# Run",
            "src/Shared/Modules/SalePricing.luau": "return {}",
            "tests/PlotRules.spec.luau": "-- run with tests/run.luau",
            "tests/harness.luau": "-- loader",
            "tests/run.luau": "-- runner",
        },
        "source_repository": {
            "checks": [{"id": "luau_tests", "argv": [".tools/lune", "run", "tests/run.luau"]}],
            "paths": ["tests/run.luau"],
        },
    },
}


def test_every_packaged_case_can_be_built_on_the_captures_shape():
    """The packaged Roblox cases against the packaged skillsets and the capture's recorded shape.
    Bug caught: a case naming a skillset the catalog doesn't hold, one that loads no skill for
    its task, or a swap whose path the capture doesn't have. Each would be found only on the
    Spark, after the run was scheduled."""
    from squadops.capabilities.skillsets import load_skillsets
    from squadops.cycles.skillset_replay import task_equipment
    from squadops.memory.replay import Arm, arm_inputs, swapped_inputs

    catalog = load_skillsets()
    cases, _text = runner.skill_cases_text("roblox-skills@6")

    built = {}
    for case in cases.cases:
        assert case.task_type in _CAPTURED_SHAPES, f"no captured shape recorded for {case.id}"
        own = swapped_inputs(_CAPTURED_SHAPES[case.task_type], case.swaps)
        equipment = task_equipment(
            catalog,
            skillset=case.skillset,
            role=catalog[case.skillset].roles[0],
            agent_id="agent",
            task_type=case.task_type,
            vocabulary_skillset=case.vocabulary_skillset,
        )
        handed = [(("skills",), equipment.skills)]
        if equipment.scenario_vocabulary is not None:
            handed.append(
                (("product_proposal", "scenario_vocabulary"), equipment.scenario_vocabulary)
            )
        skilled = arm_inputs(own, Arm.SKILLS, experiment_id="x", equipment=handed)
        built[case.id] = (len(skilled["skills"]), bool(case.swaps), case.why != "")

    assert built == {
        "strategy-capture": (1, False, True),
        "strategy-hud-text": (1, True, True),
        "strategy-title-screen": (1, True, True),
        "strategy-unobservable": (1, True, True),
        "strategy-saved-state": (1, True, True),
        "strategy-gameplay-progression": (1, True, True),
        "strategy-gameplay-rate": (1, True, True),
        "dev-capture": (2, False, True),
        "qa-capture": (2, False, True),
    }


def test_the_repositorys_head_cases_hold_no_case_that_moved_to_the_private_file():
    """#3378. Bug caught: a rebase or a new version carrying a moved case back into the public
    file. CI has no product checkout, so the runner's own refusal can't catch it there."""
    from squadops.memory.skill_replay import read_cases

    head = read_cases((runner._SKILL_CASES / "roblox-skills.yaml").read_text(encoding="utf-8"))

    moved = {"dev-saved-field", "b1-lobby-hint", "b2-session-clock"}
    assert moved & {c.id for c in head.cases} == set()
    assert int(head.version) >= 5


def test_the_repository_holds_no_cases_version_that_ran_before_the_private_file():
    """#3470. Versions 1 to 3 each hold a case that names the product, and are kept outside the
    repository as they ran (SIP-0116 §17ab, §17ad). Bug caught: one restored to the repository
    to re-read an old experiment. CI has no product checkout, so the runner's refusal can't
    catch it there."""
    from squadops.memory.skill_replay import read_cases

    versions = {
        int(read_cases(path.read_text(encoding="utf-8")).version)
        for path in runner._SKILL_CASES.glob("roblox-skills*.yaml")
    }

    assert versions and min(versions) >= 5


def test_the_attribute_rule_reads_the_names_the_checkout_sets(tmp_path):
    """Bug caught (SIP-0116 §17y): the attribute rule read against names written in the public
    cases file, or against none, so a wait on an attribute the product never sets passes. Entered
    at ``judge_records`` with the names ``baseline_attribute_names`` reads, as the report does."""
    (tmp_path / "src" / "Server").mkdir(parents=True)
    (tmp_path / "src" / "Server" / "Boat.luau").write_text(
        'boat:SetAttribute("Anchored", true)\nplayer:SetAttribute( "Stamina", 10)\nx:SetAttribute(key, 1)\n'
    )
    names = runner.baseline_attribute_names(tmp_path)
    assert names == {"Anchored", "Stamina"}

    def proposal(attribute):
        criterion = {
            "id": "S1",
            "statement": "The dock sign shows",
            "surface_kind": "scenario",
            "observable": "Played. The sign shows. Fails on: no sign.",
            "scenario": {
                "steps": [
                    {
                        "action": "wait_until",
                        "observe": {"kind": "attribute", "path": "@player", "name": attribute},
                        "expect": {"op": "equals", "value": True},
                    }
                ],
                "assertions": [{"id": "a", "observe": {"kind": "gui_state"}, "expect": {}}],
                "named_assertion": "a",
            },
        }
        content = json.dumps({"criteria": [criterion]})
        return {
            "record": "authoring",
            "envelope_id": "env#c",
            "case": "c",
            "arm": "skills",
            "generation": 1,
            "success": True,
            "artifacts": [{"name": "change_request.yaml", "content": content}],
        }

    notes = {"env#c": {"expect": {"scenario_rules": {"baseline_attributes": True}}}}
    judged = runner.judge_records([proposal("Anchored"), proposal("Docked")], notes, None, names)

    assert [j["verdict"] for j in judged] == ["met", "not_met"]
    assert judged[1]["findings"] == [
        "S1: steps 1 reads the attribute Docked, which the baseline doesn't set and the change "
        "doesn't say it adds"
    ]


# --- an authoring's client specs, on the framework's own runner (SIP-0118 R5.19) ---------------

_BREW = "return { strength = 4 }\n"
_HUD = (
    'local brew = require(game:GetService("ReplicatedStorage").Shared.Brew)\n'
    'game:GetService("Players").LocalPlayer:SetAttribute("Strength", brew.strength * 2)\n'
)
_HUD_SPEC_HEAD = """
local function hud()
	local scripts = game:GetService("StarterPlayer").StarterPlayerScripts
	local folder = scripts:FindFirstChild("Client")
	return folder and folder:FindFirstChild("Hud")
end
"""
_PROVES = (
    _HUD_SPEC_HEAD
    + """
test("the hud shows twice the strength", function()
	check.truthy(hud(), "the Hud script")
	client.start(hud())
	check.equal(game:GetService("Players").LocalPlayer:GetAttribute("Strength"), 8, "strength")
end)
"""
)
_PROVES_NOTHING = """
test("the brew has a strength", function()
	check.equal(require(game:GetService("ReplicatedStorage").Shared.Brew).strength, 4, "strength")
end)
"""
_NEEDS_THE_CHANGE_TO_LOAD = """
local hud = game:GetService("StarterPlayer").StarterPlayerScripts.Client.Hud

test("the hud shows twice the strength", function()
	client.start(hud)
	check.equal(game:GetService("Players").LocalPlayer:GetAttribute("Strength"), 8, "strength")
end)
"""
_WRONG = (
    _HUD_SPEC_HEAD
    + """
test("the hud shows the strength", function()
	check.truthy(hud(), "the Hud script")
	client.start(hud())
	check.equal(game:GetService("Players").LocalPlayer:GetAttribute("Strength"), 4, "strength")
end)
"""
)
_CHANGE = [{"name": "src/Client/Hud.local.luau", "content": _HUD}]


@pytest.fixture
def game(tmp_path):
    """An invented game before its change: one shared module and no client script."""
    product = tmp_path / "game"
    (product / "src" / "Shared").mkdir(parents=True)
    (product / "src" / "Shared" / "Brew.luau").write_text(_BREW)
    (product / "tests").mkdir()
    (product / ".git").mkdir()
    return product


def _tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


@pytest.mark.parametrize(
    ("spec", "passed", "failed", "reason"),
    [
        (
            _PROVES,
            ["tests/Hud.client.spec.luau > the hud shows twice the strength"],
            [],
            "discriminates",
        ),
        (
            _PROVES_NOTHING,
            ["tests/Hud.client.spec.luau > the brew has a strength"],
            [],
            "no_baseline_failure",
        ),
        (
            _NEEDS_THE_CHANGE_TO_LOAD,
            ["tests/Hud.client.spec.luau > the hud shows twice the strength"],
            [],
            "only_setup_failures",
        ),
        (
            _WRONG,
            [],
            ["FAILED tests/Hud.client.spec.luau > the hud shows the strength"],
            "fails_on_candidate",
        ),
    ],
    ids=[
        "fails at a check before the change and passes on it",
        "passes before the change too",
        "can't load before the change",
        "fails on the change",
    ],
)
def test_a_client_spec_is_run_from_outside_the_product_before_its_change_and_on_it(
    lune, game, spec, passed, failed, reason
):
    """Bugs caught: a client spec written into the product's copy (or the checkout); a spec
    judged on one tree only, so one that proves nothing reads as proving its change; the
    change's files missing from the tree a spec runs on."""
    before = _tree(game)
    artifacts = [
        {"name": "tests/Brew.spec.luau", "content": "-- the suite's own\n"},
        {"name": "tests/Hud.client.spec.luau", "content": spec},
    ]

    reading = runner.client_spec_readings(game, artifacts, beneath=_CHANGE)

    assert reading == {
        "emitted": ["tests/Hud.client.spec.luau"],
        "passed": passed,
        "failed": failed,
        "discrimination": {"tests/Hud.client.spec.luau": reason},
    }
    assert _tree(game) == before


def test_two_client_specs_of_one_file_name_are_told_apart_by_their_emitted_paths(lune, game):
    """Bug caught (the MacBook lane's read): each spec named by its file name alone, so two in
    two directories were refused together and the answer read as having no reading."""
    same_name = [
        {"name": "tests/Hud.client.spec.luau", "content": _PROVES},
        {"name": "tests/more/Hud.client.spec.luau", "content": _PROVES_NOTHING},
    ]

    reading = runner.client_spec_readings(game, same_name, beneath=_CHANGE)

    assert reading == {
        "emitted": ["tests/Hud.client.spec.luau", "tests/more/Hud.client.spec.luau"],
        "passed": [
            "tests/Hud.client.spec.luau > the hud shows twice the strength",
            "tests/more/Hud.client.spec.luau > the brew has a strength",
        ],
        "failed": [],
        "discrimination": {
            "tests/Hud.client.spec.luau": "discriminates",
            "tests/more/Hud.client.spec.luau": "no_baseline_failure",
        },
    }


def test_a_path_the_runners_lines_cant_carry_is_the_answers_failure(lune, game):
    """What the answer's own files caused is a finding, never ``not_run``."""
    spaced = [{"name": "tests/The Hud.client.spec.luau", "content": _PROVES}]

    reading = runner.client_spec_readings(game, spaced, beneath=_CHANGE)

    assert reading["passed"] == [] and "not_run" not in reading
    [why] = reading["failed"]
    assert why.startswith("the client specs can't be run as emitted: a spec's name is one word")


def test_a_box_without_lune_gives_no_run_and_holds_nothing_against_the_answer(game, monkeypatch):
    """Bug caught (the MacBook lane's read): a run the box didn't give counted as the client
    specs failing, so every answer that emitted one read as the skill's failure."""
    import squadops.cycles.luau_client_spec as entry
    from squadops.memory.skill_replay import judge

    monkeypatch.setattr(entry.shutil, "which", lambda name: None)
    artifacts = [{"name": "tests/Hud.client.spec.luau", "content": _PROVES}]

    reading = runner.client_spec_readings(game, artifacts, beneath=_CHANGE)

    assert reading["passed"] == [] and reading["failed"] == []
    assert reading["not_run"].startswith("the client-spec runner gave no reading: ")
    assert reading["discrimination"] == {
        "tests/Hud.client.spec.luau": "not_run: " + reading["not_run"]
    }
    judged = judge(
        {"client_specs_pass": True, "client_specs_discriminate": True},
        {"success": True, "artifacts": artifacts},
        specs={"client": reading},
    )
    assert judged["verdict"] == "not_judged"
    assert len(judged["findings"]) == 2
    assert all(
        "were not run: the client-spec runner gave no reading" in f for f in judged["findings"]
    )


def test_an_answer_with_no_client_spec_reads_empty_and_runs_nothing(game, monkeypatch):
    import squadops.cycles.luau_client_spec as entry

    monkeypatch.setattr(entry, "run_client_specs", lambda *a, **k: pytest.fail("ran"))

    assert runner.client_spec_readings(
        game, [{"name": "tests/Brew.spec.luau", "content": "x"}], beneath=_CHANGE
    ) == {"emitted": [], "passed": [], "failed": [], "discrimination": {}}


_REFUSES_A_CLIENT_SPEC = """\
import pathlib, sys
if list(pathlib.Path("tests").glob("*.client.spec.luau")):
    print("FAIL tests/Hud.client.spec.luau [setup] the product's runner has no client global")
    print("Tests: 0 passed, 0 failed, 0 errored, 1 setup, 1 total")
    sys.exit(1)
print("PASS tests/Shop.spec.luau > pays the bonus")
print("Tests: 1 passed, 0 failed, 0 errored, 0 setup, 1 total")
"""


def test_a_client_spec_is_never_laid_into_the_products_copy_for_its_own_runner(checkout):
    """Bug caught: the product's runner loading an emitted client spec from tests/ and failing
    the suite on globals it doesn't have, or a client spec counted as one of the suite's specs."""
    (checkout / "tests" / "run.py").write_text(_REFUSES_A_CLIENT_SPEC)
    argv = (sys.executable, "tests/run.py")
    client = {"name": "tests/Hud.client.spec.luau", "content": _PROVES}
    suite = {"name": "tests/Shop.spec.luau", "content": "ok"}

    both = runner.run_specs(checkout, [suite, client], argv)
    alone = runner.run_specs(checkout, [client], argv)
    judged = runner.spec_discrimination(checkout, [suite, client], argv)

    assert both == {"passed": ["tests/Shop.spec.luau > pays the bonus"], "failed": []}
    assert alone == {"passed": [], "failed": ["no emitted file is a *.spec.luau spec"]}
    assert sorted(judged) == ["tests/Shop.spec.luau"]
