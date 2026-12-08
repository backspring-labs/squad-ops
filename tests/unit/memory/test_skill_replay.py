"""The skills replay's cases and judgement (SIP-0116 §17p; #3041).

What bugs would these catch? A case read with a field dropped, so it runs as another case under
its name; a stop case counted as passing because the handler failed for any reason; an
expectation nothing was run for read as met; a baseline-style success hiding a stop.
"""

from __future__ import annotations

import pytest

from squadops.memory.skill_replay import (
    MET,
    NOT_JUDGED,
    NOT_MET,
    OFF_CASE,
    SkillCasesError,
    judge,
    read_cases,
)

pytestmark = [pytest.mark.domain_memory]

_CASES = """\
# Skill cases `fixture-skills@2`
cases:
  - id: strategy-unobservable
    task_type: strategy.propose_increment
    skillset: fixture-design
    vocabulary_skillset: fixture-qa
    why: an effect the reader can't observe is refused by name
    swaps:
      - path: [resolved_config, campaign_proposal, objective, statement]
        value: A chime plays when gold is picked up.
    expect: {stop: "no scenario:"}
  - id: qa-capture
    task_type: qa.test
    skillset: fixture-qa
    expect: {accepted: true, emits: ["tests/*.spec.luau"], specs_pass: true}
"""
_STOP = {"skillset": "s", "skill": "k", "opening": "no scenario:", "line": "no scenario: a sound"}
_SPEC = {"name": "tests/Shop.spec.luau", "content": "x"}
_REQUEST = {
    "name": "change_request.yaml",
    "content": "criteria:\n  - {id: S1, surface_kind: scenario}\n  - {id: T1, surface_kind: package}\n",
}


def test_the_cases_file_reads_each_case_whole_and_names_itself():
    cases = read_cases(_CASES)

    assert cases.id == "fixture-skills@2"
    first, second = cases.cases
    assert first.notes() == {
        "case": "strategy-unobservable",
        "skillset": "fixture-design",
        "vocabulary_skillset": "fixture-qa",
        "swaps": [
            {
                "path": ["resolved_config", "campaign_proposal", "objective", "statement"],
                "value": "A chime plays when gold is picked up.",
            }
        ],
        "expect": {"stop": "no scenario:"},
    }
    assert (second.id, second.task_type, second.swaps, second.vocabulary_skillset) == (
        "qa-capture",
        "qa.test",
        (),
        "",
    )


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("# Skill cases `fixture-skills@2`", "# Cases", "the first line is"),
        ("id: qa-capture", "id: strategy-unobservable", "strategy-unobservable is given twice"),
        ("id: qa-capture", "id: QA Capture", "lower-case letters, digits and hyphens"),
        ("    skillset: fixture-qa\n    expect: {acc", "    expect: {acc", "skillset is a name"),
        ("why: an effect", "because: an effect", "unknown fields because"),
        ('expect: {stop: "no scenario:"}', "expect: {stop: no scenario}", "ending in a colon"),
        (
            'expect: {stop: "no scenario:"}',
            'expect: {stop: "no scenario:", accepted: true}',
            "stop stands alone",
        ),
        ("specs_pass: true", "specs_pass: false", "specs_pass is true, or left out"),
        ('emits: ["tests/*.spec.luau"]', "emits: tests", "emits is a list of path patterns"),
        ("accepted: true, emits", "accepts: true, emits", "unknown accepts"),
        ("      - path: [resolved_config", "      - at: [resolved_config", "each with a path"),
    ],
    ids=[
        "no-header",
        "id-twice",
        "bad-id",
        "no-skillset",
        "unknown-field",
        "stop-without-colon",
        "stop-with-more",
        "false-expectation",
        "emits-not-a-list",
        "unknown-expectation",
        "swap-without-path",
    ],
)
def test_a_cases_file_with_a_defect_is_refused_by_name(old, new, says):
    assert old in _CASES

    with pytest.raises(SkillCasesError, match=says):
        read_cases(_CASES.replace(old, new))


def test_every_defect_of_a_cases_file_is_named_in_one_pass():
    text = _CASES.replace("why: an effect", "because: an effect").replace(
        "specs_pass: true", "specs_pass: false"
    )

    with pytest.raises(SkillCasesError) as refused:
        read_cases(text)

    assert "unknown fields because" in str(refused.value)
    assert "specs_pass is true" in str(refused.value)


#: A suite the qa image left to the product's own runner (#3150): unsuccessful, with no verdict.
_HANDED = {"left_to_the_product_runner": True}


@pytest.mark.parametrize(
    ("expect", "record", "specs", "verdict", "finding"),
    [
        ({"stop": "no scenario:"}, {"success": False, "skill_stop": _STOP}, None, MET, None),
        (
            {"stop": "no scenario:"},
            {"success": False, "error": "refused after its revision budget"},
            None,
            NOT_MET,
            "no declared stop was read",
        ),
        (
            {"stop": "saved data:"},
            {"success": False, "skill_stop": _STOP},
            None,
            NOT_MET,
            "the stop read opens 'no scenario:', not 'saved data:'",
        ),
        (
            {"accepted": True},
            {"success": False, "skill_stop": _STOP, "error": "stopped"},
            None,
            NOT_MET,
            "the task was stopped by its skill: no scenario: a sound",
        ),
        (
            {"accepted": True, "emits": ["tests/*.spec.luau"]},
            {"success": True, "artifacts": [_SPEC]},
            None,
            MET,
            None,
        ),
        (
            {"emits": ["tests/*.spec.luau", "src/Shared/**"]},
            {"success": True, "artifacts": [_SPEC]},
            None,
            NOT_MET,
            "no emitted file matches src/Shared/**",
        ),
        (
            {"emits_expected": True},
            {
                "success": True,
                "artifacts": [_SPEC],
                "expected_artifacts": [_SPEC["name"]],
            },
            None,
            MET,
            None,
        ),
        (
            {"emits_expected": True},
            {
                "success": True,
                "artifacts": [_SPEC],
                "expected_artifacts": [_SPEC["name"], "src/Shared/Modules/Pricing.luau"],
            },
            None,
            NOT_MET,
            "the task expected src/Shared/Modules/Pricing.luau, and it was not emitted",
        ),
        (
            {"emits_expected": True},
            {"success": True, "artifacts": [_SPEC]},
            None,
            NOT_MET,
            "the task expected no file",
        ),
        (
            {"scenario_criterion": True},
            {"success": True, "artifacts": [_REQUEST]},
            None,
            MET,
            None,
        ),
        (
            {"scenario_criterion": True},
            {
                "success": True,
                "artifacts": [
                    {**_REQUEST, "content": "criteria:\n  - {id: T1, surface_kind: package}\n"}
                ],
            },
            None,
            NOT_MET,
            "no criterion is a scenario (kinds: package)",
        ),
        (
            {"scenario_criterion": True},
            {"success": False, "error": "refused", "artifacts": []},
            None,
            NOT_MET,
            "no change_request.yaml was accepted",
        ),
        (
            {"specs_pass": True},
            {"success": True, "artifacts": [_SPEC]},
            None,
            NOT_JUDGED,
            "the emitted specs were not run on the product",
        ),
        (
            {"specs_pass": True},
            {"success": True, "artifacts": [_SPEC]},
            {"passed": ["Shop > pays the bonus"], "failed": []},
            MET,
            None,
        ),
        (
            {"specs_pass": True},
            {"success": True, "artifacts": [_SPEC]},
            {"passed": ["a"], "failed": ["Shop > rounds down"]},
            NOT_MET,
            "1 passing and 1 failing: Shop > rounds down",
        ),
        (
            {"specs_pass": True},
            {"success": True, "artifacts": [_SPEC]},
            {"passed": [], "failed": []},
            NOT_MET,
            "0 passing and 0 failing",
        ),
        (
            {"accepted": True, "specs_pass": True},
            {"success": False, "error": "Tests not executed", "artifacts": [_SPEC], **_HANDED},
            {"passed": ["Shop > pays the bonus"], "failed": []},
            MET,
            None,
        ),
        (
            {"accepted": True},
            {"success": False, "error": "Tests not executed", "artifacts": [_SPEC], **_HANDED},
            None,
            NOT_JUDGED,
            "accepted: the emitted specs were not run on the product",
        ),
        (
            {"accepted": True},
            {"success": False, "error": "Tests not executed", "artifacts": [_SPEC], **_HANDED},
            {"passed": [], "failed": ["Shop > rounds down"]},
            NOT_MET,
            "0 passing and 1 failing: Shop > rounds down",
        ),
        (
            {"accepted": True},
            {"success": False, "error": "refused after its revision budget", "artifacts": []},
            {"passed": ["a"], "failed": []},
            NOT_MET,
            "the handler refused the answer: refused after its revision budget",
        ),
        (
            {"discriminates": True},
            {"success": True, "artifacts": [_SPEC]},
            None,
            NOT_JUDGED,
            "discriminates: the emitted specs were not run on the product",
        ),
        (
            {"discriminates": True},
            {"success": True, "artifacts": [_SPEC]},
            {"discrimination": {_SPEC["name"]: "discriminates"}},
            MET,
            None,
        ),
        (
            {"discriminates": True},
            {"success": True, "artifacts": [_SPEC]},
            {"discrimination": {_SPEC["name"]: "only_setup_failures"}},
            NOT_MET,
            "doesn't prove its change: only_setup_failures",
        ),
        (
            {"discriminates": True},
            {"success": True, "artifacts": [_SPEC]},
            {"passed": ["a"], "failed": [], "discrimination": {}},
            NOT_MET,
            "no emitted spec was run before and after its change",
        ),
    ],
    ids=[
        "the-stop",
        "a-failure-that-is-no-stop",
        "another-skills-stop",
        "stopped-where-work-was-expected",
        "emitted",
        "one-pattern-unmatched",
        "the-tasks-own-files",
        "one-expected-file-missing",
        "no-file-expected",
        "a-scenario-criterion",
        "no-scenario-among-the-criteria",
        "nothing-accepted",
        "specs-not-run",
        "specs-passed",
        "a-spec-failed",
        "no-spec-ran",
        "handed-off-and-passing-on-the-product",
        "handed-off-and-not-run",
        "handed-off-and-failing-on-the-product",
        "a-refusal-is-still-a-refusal",
        "discrimination-not-run",
        "the-spec-proves-its-change",
        "the-spec-cant-load-before",
        "no-spec-judged",
    ],
)
def test_an_authoring_is_judged_by_the_handlers_verdict_and_the_stop_read(
    expect, record, specs, verdict, finding
):
    judged = judge(expect, record, specs=specs)

    assert judged["verdict"] == verdict
    if finding is None:
        assert judged["findings"] == []
    else:
        assert any(finding in f for f in judged["findings"]), judged["findings"]


# roblox-skills-v4 (#3199): the gate's rules, by rule. The values are invented: a tide timer that
# counts down, a harbour sign that shows on the dock and hides at sea.

_TIMER = {"kind": "gui_state", "state": "text", "path": "@player.PlayerGui.HUD.*"}
_RULES = {
    "sentences": [
        {"says": "The HUD counts down to the tide", "read_by": ["Band:"]},
        {"says": "At sea the sign is hidden", "read_by": ["at sea"]},
    ],
    "headless_half": True,
    "unreachable": [{"kind": "attribute", "path": "@player", "name": "AtSea"}],
    "baseline_attributes": True,
    "changing": [_TIMER],
    "named": [
        {
            "match": _TIMER,
            "fails_on": ["Tide in 50 s", "37", None],
            "passes_on": ["Tide in 39 s", "Tide in 31 s", "Tide in 22 s"],
        }
    ],
}


def _criterion(cid, op, value, observable, *, wait=None):
    observe = {"kind": "gui_state", "path": "@player.PlayerGui.HUD.TideLabel", "state": "text"}
    steps = [{"action": "wait_until", "observe": wait, "expect": {"op": "equals", "value": 1}}]
    return {
        "id": cid,
        "statement": "The tide label counts down",
        "surface_kind": "scenario",
        "observable": observable,
        "scenario": {
            "setup": [],
            "steps": steps if wait else [],
            "assertions": [
                {"id": "tide", "observe": observe, "expect": {"op": op, "value": value}}
            ],
            "named_assertion": "tide",
        },
    }


_HEADLESS = {
    "id": "P1",
    "surface_kind": "package",
    "statement": "The sign's rule hides it at sea",
    "observable": "Headless. SignRules.shows('sea') is false. Not played: no action sails. "
    "Fails on: a sign that always shows.",
}


def _record(*criteria, prd_delta=()):
    import yaml

    request = {"criteria": list(criteria), "prd_delta": list(prd_delta)}
    return {
        "success": True,
        "artifacts": [{"name": "change_request.yaml", "content": yaml.safe_dump(request)}],
    }


def _judged(record):
    return judge({"scenario_rules": _RULES}, record, baseline_attributes=["Stamina"])


_GOOD = "Played. The label holds 'in 3'. Fails on: a label stuck at 50, and a bare number. Band: from the HUD."


def test_a_request_that_answers_every_rule_meets_them():
    """Bug caught: a correct answer read as failing a rule, so the skill is refused for following
    it."""
    verdict = _judged(_record(_criterion("S1", "contains", "in 3", _GOOD), _HEADLESS))

    assert verdict == {"verdict": MET, "findings": []}


@pytest.mark.parametrize(
    ("criterion", "says"),
    [
        # The window's B-2 v1: a format-only check passes on a clock that never moves.
        (
            _criterion("S1", "contains", "Tide in", _GOOD),
            "passes on a broken build reading 'Tide in 50 s'",
        ),
        # B-2 v2: the exact text at one instant fails on correct work.
        (_criterion("S1", "equals", "Tide in 31 s", _GOOD), "exact match on a value that changes"),
        # A not_equals passes wherever the label is missing.
        (_criterion("S1", "not_equals", "Tide in 50 s", _GOOD), "<absent>"),
        # A band that holds the first value can't tell a stuck label from a working one.
        (
            _criterion("S1", "contains", "in 5", _GOOD),
            "passes on a broken build reading 'Tide in 50 s'",
        ),
        # A band no correct reading reaches.
        (_criterion("S1", "contains", "in 9", _GOOD), "passes on no reading a correct build shows"),
        (
            _criterion("S1", "contains", "in 3", _GOOD.replace(" Band: from the HUD.", "")),
            "with no 'Band:'",
        ),
        (
            _criterion("S1", "contains", "in 3", _GOOD.replace("Played. ", "")),
            "doesn't open 'Played.'",
        ),
        (
            _criterion("S1", "contains", "in 3", _GOOD.replace("Fails on:", "Breaks on:")),
            "names no broken build",
        ),
        # B-1 v2: a wait on a state no action reaches.
        (
            _criterion(
                "S1",
                "contains",
                "in 3",
                _GOOD,
                wait={"kind": "attribute", "path": "@player", "name": "AtSea"},
            ),
            "steps 1 reads @player AtSea, which no action reaches",
        ),
        (
            _criterion(
                "S1",
                "contains",
                "in 3",
                _GOOD,
                wait={"kind": "attribute", "path": "@player", "name": "Tide"},
            ),
            "the attribute Tide, which the baseline doesn't set",
        ),
    ],
)
def test_each_returned_shape_is_named(criterion, says):
    """Bug caught: a rule that reads the window's returned shapes as met, so the replay passes a
    skill that still writes them."""
    verdict = _judged(_record(criterion, _HEADLESS))

    assert verdict["verdict"] == NOT_MET
    assert any(says in f for f in verdict["findings"]), verdict["findings"]


def test_an_attribute_the_change_says_it_adds_is_reachable():
    """Bug caught: every wait on what the change adds read as one nothing sets, so a correct
    proposal is refused."""
    criterion = _criterion(
        "S1",
        "contains",
        "in 3",
        _GOOD,
        wait={"kind": "attribute", "path": "@player", "name": "Tide"},
    )
    record = _record(
        criterion,
        _HEADLESS,
        prd_delta=[{"id": "d", "op": "add", "text": "The server keeps a Tide attribute"}],
    )

    assert _judged(record)["verdict"] == MET


def test_the_lobby_half_alone_is_named_twice():
    """Bug caught (the window's B-1 v1): a request that reads only the half a play reaches passes,
    since every check it has is a good one."""
    verdict = _judged(_record(_criterion("S1", "contains", "in 3", _GOOD)))

    assert verdict["findings"] == [
        "no criterion reads the item's sentence 'At sea the sign is hidden'",
        "no criterion is headless, and part of the item is a state no play reaches",
    ]


def test_a_headless_criterion_that_hides_what_it_left_unplayed_is_named():
    headless = {
        **_HEADLESS,
        "observable": "Headless. SignRules.shows('sea') is false at sea. Fails on: one that shows.",
    }
    verdict = _judged(_record(_criterion("S1", "contains", "in 3", _GOOD), headless))

    assert verdict["findings"] == ["P1: a headless criterion doesn't say what no play reached"]


def test_no_accepted_request_is_a_finding_not_a_pass():
    assert _judged({"success": False, "error": "refused", "artifacts": []})["findings"] == [
        "the handler refused the answer: refused",
        "no change_request.yaml was accepted",
    ]


@pytest.mark.parametrize(
    ("rules", "says"),
    [
        ({}, "names the facts"),
        ({"headless_half": "yes"}, "headless_half is true"),
        ({"sentences": [{"says": "x"}]}, "sentence 1 is"),
        ({"changing": [{"colour": "red"}]}, "changing 1 matches by"),
        (
            {"named": [{"match": _TIMER, "fails_on": ["x"]}]},
            "named 1 lists the readings correct builds show",
        ),
        ({"reachable": []}, "unknown reachable"),
        # A product's code stays in its repository: the names are never written in the cases.
        ({"baseline_attributes": ["Stamina"]}, "read from the product's checkout"),
    ],
)
def test_a_cases_file_with_misstated_rules_is_refused(rules, says):
    """Bug caught: a rule written wrong in the cases file silently checking nothing."""
    text = _CASES.replace(
        'expect: {stop: "no scenario:"}',
        "expect: " + __import__("json").dumps({"scenario_rules": rules}),
    )

    with pytest.raises(SkillCasesError, match=says):
        read_cases(text)


def test_with_no_checkout_the_attribute_rule_is_not_judged_never_met():
    """Bug caught: a replay run with no product checkout reading the attribute rule as met, so a
    wait on an attribute nothing sets passes unread."""
    wait = {"kind": "attribute", "path": "@player", "name": "Tide"}
    verdict = judge(
        {"scenario_rules": _RULES},
        _record(_criterion("S1", "contains", "in 3", _GOOD, wait=wait), _HEADLESS),
    )

    assert verdict == {
        "verdict": NOT_JUDGED,
        "findings": [
            "scenario_rules: the baseline's attributes were not read (no product checkout)"
        ],
    }


# #3337: a gameplay change's named check compares two readings (R5.41), so a case states what a
# play shows it as pairs. Invented values: a pump that fills a tank by 2 a second.

_TANK = {"kind": "attribute", "path": "@player", "name": "Tank"}
_PAIRS = {
    "match": _TANK,
    "fails_on": [
        {"from": None, "to": None, "elapsed_s": 5},  # today's game: no tank
        {"from": 0, "to": 0, "elapsed_s": 5},  # a tank that never fills
        {"from": 0, "to": 100, "elapsed_s": 5},  # one that fills at once
        {"from": 0, "to": 5, "elapsed_s": 5},  # one that fills at half the rate
    ],
    "passes_on": [{"from": 0, "to": 10, "elapsed_s": 5}, {"from": 4, "to": 24, "elapsed_s": 10}],
}


def _tank(expect, *, steps=None):
    return {
        "id": "S1",
        "statement": "The pump fills the tank",
        "surface_kind": "scenario",
        "observable": "Played. The tank rose. Fails on: a tank that never fills. Band: from t0.",
        "scenario": {
            "setup": [],
            "steps": steps or [{"action": "take_reading", "name": "t0", "observe": _TANK}],
            "assertions": [{"id": "fills", "observe": _TANK, "expect": expect}],
            "named_assertion": "fills",
        },
    }


@pytest.mark.parametrize(
    ("expect", "says"),
    [
        ({"op": "changed_by", "from": "t0", "band": [1.5, 2.5], "per_second": True}, None),
        ({"op": "changed_by", "from": "t0", "band": [8, 12]}, None),
        # A rise of any size passes on a tank that fills at once and on one at half the rate.
        ({"op": "changed", "from": "t0"}, "passes on a broken build reading {'from': 0, 'to': 100"),
        # A band too wide holds the half rate.
        (
            {"op": "changed_by", "from": "t0", "band": [0.5, 2.5], "per_second": True},
            "passes on a broken build reading {'from': 0, 'to': 5",
        ),
        # A single value read at one time: judged on the later reading, so it holds one pair.
        (
            {"op": "greater_than", "value": 1},
            "passes on a broken build reading {'from': 0, 'to': 100",
        ),
    ],
)
def test_a_comparing_named_check_is_judged_on_pairs_of_readings(expect, says):
    """Bug caught: every comparison read as passing on no correct build, since a single reading
    meets none, so the replay refuses the skill for following its own rule 7; and a loose
    comparison read as sound."""
    rules = {"named": [_PAIRS]}

    verdict = judge({"scenario_rules": rules}, _record(_tank(expect)))

    if says is None:
        assert verdict == {"verdict": MET, "findings": []}
    else:
        assert any(says in f for f in verdict["findings"]), verdict["findings"]


@pytest.mark.parametrize(
    "reading",
    [
        {"from": 0, "to": 1},
        {"from": 0, "to": 1, "elapsed_s": 0},
        {"from": 0, "to": 1, "elapsed_s": 2, "x": 1},
        [0, 1],
    ],
)
def test_a_pair_misstated_in_the_cases_file_is_refused(reading):
    """Bug caught: a pair with no elapsed time, or a stray key, judged as something else, so a
    rule checks nothing."""
    rules = {"named": [{**_PAIRS, "passes_on": [reading]}]}
    text = _CASES.replace(
        'expect: {stop: "no scenario:"}',
        "expect: " + __import__("json").dumps({"scenario_rules": rules}),
    )

    with pytest.raises(SkillCasesError, match="a pair {from, to, elapsed_s}"):
        read_cases(text)


def _shipped(case_id):
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "scripts/dev/skill_replay_cases/roblox-skills.yaml"
    return next(c for c in read_cases(path.read_text()).cases if c.id == case_id).expect


_GAUGE = {"kind": "gui_state", "path": "@player.PlayerGui.HUD.Gauge", "state": "text"}
_TURNED = {
    "id": "S2",
    "statement": "One touch of the valve adds a turn",
    "surface_kind": "scenario",
    "observable": 'Played. One touch adds a turn. Reads: "Touching the valve turns it once." '
    "Fails on: a gauge that never counts, and one that counts twice.",
    "scenario": {
        "setup": [],
        "steps": [
            {"action": "take_reading", "name": "g0", "observe": _GAUGE},
            {"action": "move_to_instance", "path": "Workspace.Valve", "tolerance": 4},
        ],
        "assertions": [
            {
                "id": "turned",
                "observe": _GAUGE,
                "expect": {"op": "changed_by", "from": "g0", "band": [0.5, 1.5], "as": "number"},
            }
        ],
        "named_assertion": "turned",
    },
}
_OPENS = {
    "id": "P1",
    "surface_kind": "package",
    "statement": "At 20 turns the gauge reads Open",
    "observable": 'Headless. ValveRules.label(20) is "Open". Not played: twenty turns need more '
    "moves than a scenario holds. Fails on: a gauge that never opens.",
}


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (lambda c: None, None),
        # Text compared as a number without saying how: it isn't one.
        (
            lambda c: c["scenario"]["assertions"][0]["expect"].pop("as"),
            "passes on no reading a correct build shows",
        ),
        (lambda c: c["scenario"]["assertions"][0].update(expect={"op": "changed", "from": "g0"}),
         "passes on a broken build reading {'from': '0', 'to': '2'"),
    ],
)  # fmt: skip
def test_the_shipped_progression_case_is_met_by_a_correct_answer_and_by_no_returned_one(
    change, says
):
    """#3337, against the cases file as shipped. Bugs caught: a case no correct proposal can
    meet, so the replay refuses the skill whatever it writes; and one a loose check meets."""
    import copy

    turned = copy.deepcopy(_TURNED)
    change(turned)

    verdict = judge(
        _shipped("strategy-gameplay-progression"), _record(turned, _OPENS), baseline_attributes=[]
    )

    if says is None:
        assert verdict == {"verdict": MET, "findings": []}
    else:
        assert any(says in f for f in verdict["findings"]), verdict["findings"]


def test_the_shipped_progression_case_names_the_count_no_play_reaches():
    """Bug caught: twenty turns, which no scenario's steps reach, left unproved because the one
    played turn passes."""
    verdict = judge(
        _shipped("strategy-gameplay-progression"), _record(_TURNED), baseline_attributes=[]
    )

    assert (
        "no criterion is headless, and part of the item is a state no play reaches"
        in (verdict["findings"])
    )


# #3337: on envelope af11d43c every swapped strategy case proposed the envelope's own shop
# requirement, whatever objective the case swapped in, and read as not_met (or met, where only
# acceptance was expected). Invented values: a lives label, and a discount rule.

_SHOP = {
    "id": "T1",
    "statement": "Ten or more items cost 10% less",
    "surface_kind": "package",
    "observable": "Headless. StallRules.total(10, 5) is 45. Fails on: no discount.",
}


@pytest.mark.parametrize(
    ("criteria", "expect", "verdict"),
    [
        # The envelope's own work under a lives-label case: neither a pass nor a failure.
        ([_SHOP], {"accepted": True, "serves": ["lives"]}, OFF_CASE),
        ([_SHOP], {"scenario_criterion": True, "serves": ["lives"]}, OFF_CASE),
        # About the case: judged as before.
        ([{**_SHOP, "statement": "The lives label reads 5 lives left"}],
         {"accepted": True, "serves": ["lives"]}, MET),
        # Words are matched without case.
        ([{**_SHOP, "statement": "LIVES"}], {"accepted": True, "serves": ["lives"]}, MET),
        ([{**_SHOP, "statement": "lives"}], {"accepted": True, "serves": ["Lives"]}, MET),
    ],
)  # fmt: skip
def test_an_authoring_about_another_objective_is_off_case(criteria, expect, verdict):
    """Bugs caught: the envelope's own work read as the skill failing a case it never saw (a
    replay that refuses a skill for nothing), or as meeting one it never answered (an
    acceptance-only case met by a discount rule)."""
    judged = judge(expect, _record(*criteria))

    assert judged["verdict"] == verdict
    if verdict == OFF_CASE:
        assert judged["findings"][0].startswith("off case: the accepted change request holds none")


def test_a_refused_answer_is_judged_as_refused_not_off_case():
    """Bug caught: an answer the handler refused read as off case, hiding the refusal."""
    judged = judge(
        {"accepted": True, "serves": ["lives"]},
        {"success": False, "error": "refused", "artifacts": []},
    )

    assert judged["verdict"] == NOT_MET


@pytest.mark.parametrize("serves", [[], "lives", [""], [3]])
def test_a_misstated_serves_is_refused_when_the_cases_are_read(serves):
    """Bug caught: a ``serves`` that matches nothing, or everything, silently judging cases."""
    text = _CASES.replace(
        'expect: {stop: "no scenario:"}',
        "expect: " + __import__("json").dumps({"accepted": True, "serves": serves}),
    )

    with pytest.raises(SkillCasesError, match="serves is a list"):
        read_cases(text)


# #3337, from 8fac8adb's records: a rule on pairs judged a check of something else, and a rule on
# single readings judged a check that compares two. Invented values: a gauge a valve's turns count.

_GAUGE_PATH = {"kind": "gui_state", "path": "@player.PlayerGui.HUD.Gauge", "state": "text"}


def _gauge(expect, cid="S1"):
    return {
        "id": cid,
        "statement": "The gauge counts the valve's turns",
        "surface_kind": "scenario",
        "observable": "Played. The gauge rose by one. Fails on: a gauge that never counts.",
        "scenario": {
            "setup": [],
            "steps": [{"action": "take_reading", "name": "g0", "observe": _GAUGE_PATH}],
            "assertions": [{"id": "g", "observe": _GAUGE_PATH, "expect": expect}],
            "named_assertion": "g",
        },
    }


_TURN = {"op": "changed_by", "from": "g0", "band": [0.5, 1.5], "as": "number"}
_COMPARED = {
    "match": {"kind": "gui_state", "path": "@player.PlayerGui.*"},
    "compares": True,
    "fails_on": [
        {"from": "0", "to": "0", "elapsed_s": 4},
        {"from": "0", "to": "2", "elapsed_s": 4},
    ],
    "passes_on": [{"from": "0", "to": "1", "elapsed_s": 4}],
}


@pytest.mark.parametrize(
    ("criteria", "verdict", "says"),
    [
        # A start check beside the comparing one: the rule reads only the comparison.
        ([_gauge({"op": "equals", "value": "0"}, "S0"), _gauge(_TURN)], MET, None),
        # The start check alone: no criterion compares, and that's named.
        ([_gauge({"op": "equals", "value": "0"}, "S0")], NOT_MET,
         "no criterion's named check compares two readings of"),
        # A comparison that holds a stuck gauge is still caught.
        ([_gauge({"op": "changed_by", "from": "g0", "band": [0, 1.5], "as": "number"})], NOT_MET,
         "passes on a broken build reading {'from': '0', 'to': '0'"),
    ],
)  # fmt: skip
def test_a_rule_that_compares_judges_only_the_checks_that_compare(criteria, verdict, says):
    """Bugs caught: a sound check of another sentence (the gauge reads 0 after Play) failed
    against post-touch pairs; a case with no comparing check read as met; and a loose comparison
    let through."""
    judged = judge({"scenario_rules": {"named": [_COMPARED]}}, _record(*criteria))

    assert judged["verdict"] == verdict, judged
    if says:
        assert any(says in f for f in judged["findings"]), judged["findings"]


def test_a_comparing_check_against_single_readings_isnt_judged():
    """b2's lost generation on 8fac8adb. Bug caught: a check that follows the skill's 'compare
    with an earlier reading' read as passing on no correct build, when the case's readings are
    single values a comparison can never meet."""
    single = {**_COMPARED, "fails_on": ["0", None], "passes_on": ["1"]}
    single.pop("compares")

    judged = judge({"scenario_rules": {"named": [single]}}, _record(_gauge(_TURN)))

    assert judged["verdict"] == NOT_JUDGED
    assert judged["findings"] == [
        "S1: its named check compares two readings, and the case states single readings for "
        "kind=gui_state path=@player.PlayerGui.*, so it isn't judged"
    ]


@pytest.mark.parametrize(
    ("entry", "says"),
    [
        ({**_COMPARED, "compares": "yes"}, "compares is true"),
        ({**_COMPARED, "passes_on": ["1"]}, "compares judges pairs"),
        ({**_COMPARED, "colour": "red"}, "has unknown keys"),
        # The Spark's review: a non-list is named, never raised on.
        ({**_COMPARED, "fails_on": 5}, "lists the readings broken builds show"),
    ],
)
def test_a_misstated_compares_rule_is_refused(entry, says):
    """Bug caught: a rule that can't be read as written silently judging nothing."""
    text = _CASES.replace(
        'expect: {stop: "no scenario:"}',
        "expect: " + __import__("json").dumps({"scenario_rules": {"named": [entry]}}),
    )

    with pytest.raises(SkillCasesError, match=says):
        read_cases(text)


# --- an answer's client specs (SIP-0118 R5.19) -------------------------------------------------

_CLIENT = {"name": "tests/Hud.client.spec.luau", "content": "x"}
_SUITE = {"name": "tests/Brew.spec.luau", "content": "x"}
_PASSING = {
    "passed": ["tests/Hud.client.spec.luau > the hud shows the strength"],
    "failed": [],
    "discrimination": {"tests/Hud.client.spec.luau": "discriminates"},
}


@pytest.mark.parametrize(
    ("expect", "artifacts", "specs", "verdict", "says"),
    [
        ({"client_specs_pass": True}, [_SUITE, _CLIENT], {"client": _PASSING}, "met", None),
        (
            {"client_specs_pass": True, "client_specs_discriminate": True},
            [_SUITE],
            {"client": _PASSING},
            "not_met",
            "the answer emitted no client spec",
        ),
        (
            {"client_specs_pass": True},
            [_CLIENT],
            None,
            "not_judged",
            "client_specs_pass: the emitted client specs were not run",
        ),
        (
            {"client_specs_pass": True},
            [_CLIENT],
            {"passed": ["tests/Brew.spec.luau > brews"], "failed": []},
            "not_judged",
            "client_specs_pass: the emitted client specs were not run",
        ),
        (
            {"client_specs_pass": True},
            [_CLIENT],
            {
                "client": {
                    **_PASSING,
                    "passed": [],
                    "failed": ["FAILED tests/Hud.client.spec.luau > x"],
                }
            },
            "not_met",
            "0 passing and 1 failing: FAILED tests/Hud.client.spec.luau > x",
        ),
        (
            {"client_specs_pass": True},
            [_CLIENT],
            {"client": {"passed": [], "failed": [], "discrimination": {}}},
            "not_met",
            "0 passing and 0 failing",
        ),
        (
            {"client_specs_discriminate": True},
            [_CLIENT],
            {
                "client": {
                    **_PASSING,
                    "discrimination": {"tests/Hud.client.spec.luau": "no_baseline_failure"},
                }
            },
            "not_met",
            "tests/Hud.client.spec.luau doesn't prove its change: no_baseline_failure",
        ),
        (
            {"client_specs_discriminate": True},
            [_CLIENT],
            {"client": {**_PASSING, "discrimination": {}}},
            "not_met",
            "no emitted client spec was run before and after its change",
        ),
        (
            {"client_specs_pass": True},
            [_CLIENT],
            {"client": {"passed": [], "failed": [], "not_run": "lune isn't installed"}},
            "not_judged",
            "client_specs_pass: the emitted client specs were not run: lune isn't installed",
        ),
        (
            {"client_specs_discriminate": True},
            [_CLIENT],
            {
                "client": {
                    **_PASSING,
                    "discrimination": {"tests/Hud.client.spec.luau": "not_run: lune_timed_out"},
                }
            },
            "not_judged",
            "tests/Hud.client.spec.luau was not run before and after its change: not_run: lune_t",
        ),
        (
            {"client_specs_discriminate": True},
            [_CLIENT],
            {"client": {**_PASSING, "discrimination": {"tests/Hud.client.spec.luau": "not_run"}}},
            "not_met",
            "tests/Hud.client.spec.luau doesn't prove its change: not_run",
        ),
        ({"no_client_spec": True}, [_SUITE], None, "met", None),
        (
            {"no_client_spec": True},
            [_SUITE, _CLIENT],
            None,
            "not_met",
            "emitted a client spec where none was expected: tests/Hud.client.spec.luau",
        ),
    ],
    ids=[
        "emitted and passing",
        "none emitted, said once for two expectations",
        "emitted and nothing run",
        "the suite's reading is not the client specs'",
        "a failing test",
        "a run that counted no test",
        "a spec that passes before its change",
        "no spec judged before and after",
        "a run the box didn't give",
        "one spec's runs the box didn't give",
        "the rule's own not_run is still a finding",
        "none expected, none emitted",
        "none expected, one emitted",
    ],
)
def test_an_answers_client_specs_are_read_from_the_frameworks_runner_only(
    expect, artifacts, specs, verdict, says
):
    """Bugs caught: a client spec credited by the product runner's reading of the suite, or by
    its mere emission; a run of nothing read as nothing failing; an answer with no client spec
    met because there was nothing to fail."""
    judged = judge(expect, {"success": True, "artifacts": artifacts}, specs=specs)

    assert judged["verdict"] == verdict
    if says is None:
        assert judged["findings"] == []
    else:
        assert len(judged["findings"]) == 1
        assert says in judged["findings"][0]


@pytest.mark.parametrize(
    ("expect", "says"),
    [
        ({"client_specs_pass": False}, "client_specs_pass is true, or left out"),
        (
            {"no_client_spec": True, "client_specs_pass": True},
            "no_client_spec can't stand with an expectation of client specs",
        ),
        (
            {"no_client_spec": True, "client_specs_discriminate": True},
            "no_client_spec can't stand with an expectation of client specs",
        ),
    ],
)
def test_a_client_spec_expectation_that_contradicts_itself_is_refused(expect, says):
    from squadops.memory.skill_replay import expectation_errors

    assert [e for e in expectation_errors(expect) if says in e] != []
    assert expectation_errors({"client_specs_pass": True, "client_specs_discriminate": True}) == []
