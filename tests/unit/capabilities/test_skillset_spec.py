"""The skillset spec and the capability contracts it specializes (SIP-0116 §4, §6; phase 1).
Fixtures only: no skillset is shipped."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path

import pytest

from squadops.capabilities.capability_contracts import (
    CapabilityContractDeclaration,
    VerificationMode,
    capability_contract,
    contract_errors,
)
from squadops.capabilities.skillsets import (
    PACKAGED_SKILLSETS_DIR,
    SCENARIO_VOCABULARY_FILE,
    SkillsetError,
    ToolRequest,
    declared_item_quotes,
    load_skillset,
    load_skillsets,
    skill_digest,
    skill_files_digest,
    skill_stops,
)
from squadops.tasks.task_types import TaskType

pytestmark = [pytest.mark.domain_capabilities]

CONTRACTS = {
    "fixture.scenario_verification": CapabilityContractDeclaration(
        id="fixture.scenario_verification",
        task_type=TaskType.QA_VALIDATE,
        evidence="one executed-passed, executed-failed or not-executed result per assertion",
        modes=(VerificationMode.PLAY, VerificationMode.MULTIPLAYER),
    ),
    "fixture.unit_tests": CapabilityContractDeclaration(
        id="fixture.unit_tests",
        task_type=TaskType.QA_TEST,
        evidence="one result per test",
        modes=(VerificationMode.HEADLESS,),
    ),
}

SPEC = """
    api_version: squadops.skillset/v1
    skillset:
      id: fixture-qa
      version: 2
      description: Verifies a fixture product
      roles: [qa]
      platform: {id: fixture, variants: [local]}
      prerequisites:
        - provider: fixture-runner
      capabilities:
        - contract: fixture.unit_tests
          modes: [headless]
          skills: [test-loader, shared/conventions]
        - contract: fixture.scenario_verification
          modes: [play]
          skills: [play-scenario]
          tools:
            - {id: play_scenario, provider: fixture-editor, location: worker}
"""

_SKILL = "---\nname: {name}\ndescription: How to {name}\n---\nDo the work.\n"


def _write_skill(directory: Path, name: str) -> None:
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(_SKILL.format(name=name))


@pytest.fixture
def root(tmp_path) -> Path:
    skillset = tmp_path / "fixture-qa"
    skillset.mkdir()
    (skillset / "skillset.yaml").write_text(textwrap.dedent(SPEC))
    _write_skill(skillset / "skills" / "test-loader", "test-loader")
    _write_skill(skillset / "skills" / "play-scenario", "play-scenario")
    _write_skill(tmp_path / "_shared" / "conventions", "conventions")
    return tmp_path


def _respec(root: Path, old: str, new: str) -> None:
    path = root / "fixture-qa" / "skillset.yaml"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_a_valid_directory_loads_with_its_contracts_modes_skills_and_tools(root):
    skillset = load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert (skillset.id, skillset.version, skillset.roles) == ("fixture-qa", 2, ("qa",))
    assert (skillset.platform_id, skillset.platform_variants) == ("fixture", ("local",))
    assert skillset.prerequisites == ("fixture-runner",)
    scenario = skillset.capability_for("fixture.scenario_verification")
    assert scenario.modes == (VerificationMode.PLAY,)
    assert scenario.tools == (ToolRequest("play_scenario", "fixture-editor", "worker"),)
    assert skillset.capability_for("fixture.unit_tests").skills == (
        "test-loader",
        "shared/conventions",
    )
    assert sorted(skillset.skill_digests) == ["play-scenario", "shared/conventions", "test-loader"]
    assert skillset.capability_for("fixture.gameplay") is None


@pytest.mark.parametrize(
    "edit",
    [
        lambda root: _respec(root, "version: 2", "version: 3"),
        lambda root: (root / "fixture-qa/skills/play-scenario/SKILL.md").write_text(
            _SKILL.format(name="play-scenario") + "One more rule.\n"
        ),
        lambda root: (root / "_shared/conventions/SKILL.md").write_text(
            _SKILL.format(name="conventions") + "A shared rule changed.\n"
        ),
        lambda root: (root / "fixture-qa/skills/test-loader/loader.txt").write_text("require()\n"),
    ],
    ids=["the spec", "its own skill", "a shared skill it includes", "a skill's resource"],
)
def test_the_digest_moves_when_the_spec_or_any_skill_content_changes(root, edit):
    """Bug caught: a revised skill reaching a pinned Campaign unnoticed, because the digest
    covered the spec and not the content (or its own skills and not a shared one)."""
    before = load_skillset(root / "fixture-qa", contracts=CONTRACTS).digest
    edit(root)

    assert load_skillset(root / "fixture-qa", contracts=CONTRACTS).digest != before


def test_a_skills_text_is_kept_byte_for_byte_and_hashes_to_its_directorys_digest(root):
    """SIP-0116 §10: a cycle keeps a copy of this text and checks the copy against the digest.
    Bug caught: text read with line endings rewritten, so a skill authored with CRLF, or one
    with a byte-order mark, is kept as text that no longer hashes to its own digest, and the
    copy is refused at the cycle's first task."""
    resource = root / "fixture-qa/skills/test-loader/loader.txt"
    resource.write_bytes("\ufeffline one\r\nline two\r\n".encode())

    skillset = load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    files = skillset.skill_files["test-loader"]
    assert files == {
        "SKILL.md": _SKILL.format(name="test-loader"),
        "loader.txt": "\ufeffline one\r\nline two\r\n",
    }
    assert (
        skill_files_digest(files)
        == skill_digest(root / "fixture-qa/skills/test-loader")
        == skillset.skill_digests["test-loader"]
    )
    assert sorted(skillset.skill_files) == ["play-scenario", "shared/conventions", "test-loader"]


def test_a_resource_that_isnt_text_is_refused_by_name(root):
    """§17e: a skill's files are loaded into a prompt. Bug caught: a binary resource accepted,
    digested, and then dropped or mangled when the skill is loaded."""
    (root / "fixture-qa/skills/test-loader/icon.png").write_bytes(b"\x89PNG\xff\x00")

    with pytest.raises(SkillsetError) as refused:
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert refused.value.errors == [
        "skill test-loader: icon.png is not UTF-8 text, and a skill's files are loaded "
        "into a prompt"
    ]


def test_the_digest_is_the_same_for_the_same_content(root):
    one = load_skillset(root / "fixture-qa", contracts=CONTRACTS)
    two = load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert one.digest == two.digest
    assert len(one.digest) == 64


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("squadops.skillset/v1", "squadops.skillset/v2", "api_version must be"),
        ("id: fixture-qa", "id: other", "id 'other' must be its directory's name, 'fixture-qa'"),
        ("version: 2", "version: 0", "version must be a positive integer, not 0"),
        ("version: 2", "version: true", "version must be a positive integer, not True"),
        ("roles: [qa]", "roles: []", "roles must name at least one"),
        ("variants: [local]", "variants: []", "platform.variants must name at least one"),
        (
            "modes: [play]",
            "modes: [editor]",
            "capability fixture.scenario_verification: the contract doesn't run in editor mode",
        ),
        (
            "modes: [headless]",
            "modes: [playing]",
            "capability fixture.unit_tests: 'playing' is not a verification mode",
        ),
        (
            "contract: fixture.unit_tests",
            "contract: fixture.undeclared",
            "capability fixture.undeclared: no such capability contract",
        ),
        (
            "location: worker",
            "location: cloud",
            "tool play_scenario: location 'cloud' is not one of agent, sandbox, worker",
        ),
        ("skills: [play-scenario]", "skills: [missing]", "skill missing: no SKILL.md in missing/"),
        (
            "skills: [test-loader, shared/conventions]",
            "skills: [shared/absent]",
            "skill shared/absent: no SKILL.md in absent/",
        ),
        ("roles: [qa]", "roles: [qa]\n  grants: [publish]", "unknown field: grants"),
        (
            "- provider: fixture-runner",
            "- provider: fixture-runner\n    - provider: fixture-runner",
            "prerequisites lists a provider more than once",
        ),
    ],
)
def test_a_defect_in_the_spec_is_refused_by_name(root, old, new, expected):
    _respec(root, old, new)

    with pytest.raises(SkillsetError) as refused:
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert any(expected in e for e in refused.value.errors), refused.value.errors


def test_every_defect_is_reported_in_one_pass(root):
    """Bug caught: a loader that stops at the first defect, so an author fixes a skillset one
    refusal at a time."""
    _respec(root, "version: 2", "version: -1")
    _respec(root, "modes: [play]", "modes: [editor]")
    _respec(root, "skills: [play-scenario]", "skills: [missing]")

    with pytest.raises(SkillsetError) as refused:
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert len(refused.value.errors) == 3
    assert refused.value.skillset == "fixture-qa"


def test_a_skill_without_its_name_and_description_is_refused(root):
    (root / "fixture-qa/skills/play-scenario/SKILL.md").write_text(
        "---\nname: play-scenario\n---\nDo the work.\n"
    )

    with pytest.raises(SkillsetError, match="front matter lacks description"):
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)


@pytest.mark.parametrize(
    ("stops", "says"),
    [
        ("no-scenario", "stops is a list of a line's opening words"),
        ("[no scenario]", "ending in a colon"),
        ('["`no scenario:`"]', "ending in a colon"),
        ('[":"]', "ending in a colon"),
        ('["no scenario:", "No Scenario:"]', "declared more than once"),
        ('["no runner:"]', "declares the stop 'no runner:' and its text never shows it"),
    ],
    ids=["not-a-list", "no-colon", "backticks", "nothing-before-colon", "twice", "unshown"],
)
def test_a_stop_declared_wrongly_refuses_the_skillset_by_name(root, stops, says):
    """SIP-0116 §17o. Bug caught: a stop a seam can never match (no colon, quoted in backticks)
    or one the skill's text never teaches, loading as if the skill's refusal were readable."""
    (root / "fixture-qa/skills/play-scenario/SKILL.md").write_text(
        f"---\nname: play-scenario\ndescription: d\nstops: {stops}\n---\n"
        "Play it, or say `no scenario: <why>`.\n"
    )

    with pytest.raises(SkillsetError, match=says):
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)


def test_a_skills_declared_stops_are_read_from_its_text(root):
    """Bug caught: the declaration loading and then reading back as none, so every seam's
    reader sees a skill with no stops."""
    text = (
        '---\nname: play-scenario\ndescription: d\nstops: ["no scenario:", "no place:"]\n---\n'
        "Play it, or say `no scenario: <why>` or `No place: <why>`.\n"
    )
    (root / "fixture-qa/skills/play-scenario/SKILL.md").write_text(text)

    load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert skill_stops(text) == ("no scenario:", "no place:")
    assert skill_stops("---\nname: n\ndescription: d\n---\nDo the work.\n") == ()


@pytest.mark.parametrize(
    ("declared", "says"),
    [
        ('["Reads:"]', "the words a criterion's quotation of its item opens with"),
        ("Reads", "ending in a colon, not 'Reads'"),
        ('":"', "ending in a colon, not ':'"),
        ('"`Reads:`"', "ending in a colon"),
        ('"Quotes:"', "quotes its item after 'Quotes:' and its text never shows it"),
    ],
    ids=["a-list", "no-colon", "nothing-before-colon", "backticks", "unshown"],
)
def test_a_coverage_rule_declared_wrongly_refuses_the_skillset_by_name(root, declared, says):
    """SIP-0116 §17ag. Bug caught: a rule the rails would hold every request to that no request
    can meet: opening words nothing can match, or ones the skill's own text never taught."""
    (root / "fixture-qa/skills/play-scenario/SKILL.md").write_text(
        f"---\nname: play-scenario\ndescription: d\nquotes_item_after: {declared}\n---\n"
        "Quote the sentence a criterion reads after `Reads:`.\n"
    )

    with pytest.raises(SkillsetError, match=re.escape(says)):
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)


def test_the_opening_a_tasks_skills_declare_is_read_once_each_in_their_order(root):
    """Bugs caught: the declaration loading and then reading back as none, so no proposal is
    held to the rule; two skills that declare one opening doubling it in what the proposer is
    shown; and a skill that declares none adding an empty opening, which every text matches."""

    def handed(name: str, header: str) -> dict:
        text = f"---\nname: {name}\ndescription: d\n{header}---\nQuote it after `Reads:`.\n"
        return {"skillset": "s", "skill": name, "files": {"SKILL.md": text}}

    text = handed("play-scenario", 'quotes_item_after: "Reads:"\n')["files"]["SKILL.md"]
    (root / "fixture-qa/skills/play-scenario/SKILL.md").write_text(text)
    load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert declared_item_quotes(
        [
            handed("none", ""),
            handed("a", 'quotes_item_after: "Reads:"\n'),
            handed("b", 'quotes_item_after: " Quotes:"\n'),
            handed("c", 'quotes_item_after: "Reads:"\n'),
        ]
    ) == ("Reads:", "Quotes:")
    assert declared_item_quotes(None) == ()


def test_a_skillset_may_specialize_a_planned_task_type_as_its_own_contract(root):
    """§6.1: the three existing planned types are their own contracts. They carry no
    verification mode, so a skillset declares none for them."""
    _respec(root, "contract: fixture.unit_tests\n      modes: [headless]", "contract: qa.test")

    skillset = load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert skillset.capability_for("qa.test").modes == ()


def test_the_catalog_reads_every_skillset_and_never_the_shared_directory(root):
    assert list(load_skillsets(root, contracts=CONTRACTS)) == ["fixture-qa"]


def test_one_invalid_skillset_fails_the_catalog_rather_than_vanishing_from_it(root):
    """Bug caught: a skipped skillset turning its author's typo into a coverage refusal on
    another operator's cycle, with nothing naming the typo."""
    (root / "broken").mkdir()

    with pytest.raises(SkillsetError, match="skillset broken: no skillset.yaml"):
        load_skillsets(root, contracts=CONTRACTS)


def test_the_packaged_skillsets_load_and_only_the_profile_built_for_them_requires_one(tmp_path):
    """The packaged catalog is SIP-0118 phase 2f's Roblox skillsets (#3041): every one loads (the
    loader refuses an invalid one whole), and one development profile requires them. Every other
    profile requires nothing, so no other cycle is offered them. Bugs caught: a skillset that
    doesn't load breaking every cycle's catalog read; a second profile gaining a requirement
    unnoticed; and the profile requiring a skillset the catalog doesn't hold, which would refuse
    every cycle that names it."""
    from squadops.stacks.development_profiles import DEVELOPMENT_PROFILES

    assert load_skillsets(tmp_path / "absent") == {}
    packaged = load_skillsets()
    required = {
        name: sorted(r.skillset for entry in profile.requires for r in entry.any_of)
        for name, profile in DEVELOPMENT_PROFILES.items()
        if profile.requires
    }
    assert packaged, f"no skillset under {PACKAGED_SKILLSETS_DIR}"
    assert required == {
        "game_dev_roblox": ["roblox-increment-design", "roblox-luau-dev", "roblox-studio-qa"]
    }
    assert set(required["game_dev_roblox"]) <= set(packaged)


def test_a_planned_task_type_resolves_as_its_own_contract_and_others_dont():
    develop = capability_contract("development.develop")

    assert develop == CapabilityContractDeclaration(
        "development.develop", TaskType.DEVELOPMENT_DEVELOP, ""
    )
    assert capability_contract("qa.validate") is None
    assert capability_contract("fixture.unit_tests") is None
    assert capability_contract("fixture.unit_tests", CONTRACTS).task_type is TaskType.QA_TEST


def test_declared_contracts_are_checked_for_ids_modes_and_evidence():
    declared = {
        "wrong.key": CONTRACTS["fixture.unit_tests"],
        "qa.test": CapabilityContractDeclaration("qa.test", TaskType.QA_TEST, "per test"),
        "fixture.twice": CapabilityContractDeclaration(
            "fixture.twice",
            TaskType.QA_TEST,
            " ",
            (VerificationMode.PLAY, VerificationMode.PLAY),
        ),
    }

    assert contract_errors(declared) == [
        "wrong.key: declared under a key that isn't its id (fixture.unit_tests)",
        "qa.test: a contract's id can't be a task type's; a plannable task type is already "
        "its own contract",
        "fixture.twice: a verification mode is listed more than once",
        "fixture.twice: a contract says what evidence it must produce",
    ]
    assert contract_errors(CONTRACTS) == []


GAME_SPEC = """
    api_version: squadops.skillset/v1
    skillset:
      id: fixture-game-qa
      version: 1
      description: Verifies a fixture game
      roles: [qa]
      platform: {id: fixture, variants: [local]}
      prerequisites:
        - provider: fixture-editor
      capabilities:
        - contract: game.unit_tests
          modes: [headless]
        - contract: game.scenario_verification
          modes: [play]
          tools:
            - {id: play_scenario, provider: fixture-editor, location: worker}
"""


def _game_skillset(tmp_path, spec: str = GAME_SPEC) -> Path:
    directory = tmp_path / "fixture-game-qa"
    directory.mkdir()
    (directory / "skillset.yaml").write_text(textwrap.dedent(spec))
    return directory


def test_a_skillset_specializes_the_registered_game_contracts(tmp_path):
    """SIP-0118 R4.2 with SIP-0116 §4: checked against the contracts the deployment declares,
    not a fixture table. Bug caught: the registry and the loader disagreeing on a contract's
    id or modes, so the first real skillset fails to load."""
    skillset = load_skillset(_game_skillset(tmp_path))

    assert [(c.contract, c.modes) for c in skillset.capabilities] == [
        ("game.unit_tests", (VerificationMode.HEADLESS,)),
        ("game.scenario_verification", (VerificationMode.PLAY,)),
    ]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (
            "modes: [play]",
            "modes: [headless]",
            "capability game.scenario_verification: the contract doesn't run in headless mode",
        ),
        (
            "contract: game.unit_tests",
            "contract: game.build_verification",
            "capability game.build_verification: no such capability contract",
        ),
    ],
    ids=["a mode the contract lacks", "a contract nobody declared"],
)
def test_a_skillset_cannot_claim_what_the_registered_contracts_do_not_declare(
    tmp_path, old, new, expected
):
    """One mode never implies another, and a skillset specializes: it never defines."""
    with pytest.raises(SkillsetError) as refused:
        load_skillset(_game_skillset(tmp_path, GAME_SPEC.replace(old, new)))

    assert expected in refused.value.errors


_VOCABULARY = (
    '{"reader": "fixture/1", "contexts": ["server"], "actions": {"click_gui": {"path": "text"}},'
    ' "observations": {"property": {"path": "text", "name": "text"}}}'
)


def test_a_skill_may_hold_its_providers_scenario_vocabulary(root):
    """§17g. Bug caught: the one data file the framework reads from a skill refused as an
    unknown resource, or loaded without being kept and digested with the skill."""
    path = root / "fixture-qa" / "skills" / "play-scenario" / SCENARIO_VOCABULARY_FILE
    path.write_text(_VOCABULARY)

    skillset = load_skillset(root / "fixture-qa", contracts=CONTRACTS)

    assert skillset.skill_files["play-scenario"][SCENARIO_VOCABULARY_FILE] == _VOCABULARY
    assert skillset.skill_digests["play-scenario"] == skill_digest(path.parent)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("{", "play-scenario: scenario_vocabulary.json: isn't JSON"),
        ('{"reader": "fixture/1"}', "play-scenario: scenario_vocabulary.json: scenario vocabulary"),
    ],
)
def test_a_vocabulary_that_cant_be_read_refuses_the_skillset(root, text, says):
    """Bug caught: an unreadable vocabulary loaded, and found only when a scenario criterion is
    refused as unverifiable on someone's cycle."""
    (root / "fixture-qa" / "skills" / "play-scenario" / SCENARIO_VOCABULARY_FILE).write_text(text)

    with pytest.raises(SkillsetError, match=says):
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)


def test_a_capability_whose_skills_hold_two_vocabularies_is_refused(root):
    """Bug caught: one of two vocabularies chosen silently, so a scenario is frozen against a
    reader its provider may not be."""
    _respec(root, "skills: [play-scenario]", "skills: [play-scenario, test-loader]")
    for skill in ("play-scenario", "test-loader"):
        (root / "fixture-qa" / "skills" / skill / SCENARIO_VOCABULARY_FILE).write_text(_VOCABULARY)

    with pytest.raises(SkillsetError, match="each hold a scenario_vocabulary.json"):
        load_skillset(root / "fixture-qa", contracts=CONTRACTS)
