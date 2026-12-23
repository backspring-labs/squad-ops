"""A skillset's version moves when its text does (#3690; SIP-0116 §4.1).

A development profile's requirement reads a skillset's version and never its digest. Nothing had
read the rule, and four version numbers had named twenty-four different texts.
"""

from __future__ import annotations

import shutil

import pytest
import yaml

from squadops.capabilities.skillsets import PACKAGED_SKILLSETS_DIR, load_skillsets

VERSIONS_FILE = "versions.yaml"


def version_problems(root) -> list[str]:
    """What is wrong between the skillsets under ``root`` and the versions listed beside them,
    each with what to do about it."""
    listed = yaml.safe_load((root / VERSIONS_FILE).read_text(encoding="utf-8")) or {}
    problems = []
    for skillset in load_skillsets(root).values():
        versions = listed.get(skillset.id, {})
        line = f'{skillset.version}: "{skillset.digest}"'
        if versions and skillset.version < max(versions):
            problems.append(
                f"{skillset.id} is version {skillset.version}, and {max(versions)} is listed: a "
                "version only goes up"
            )
        elif skillset.version not in versions:
            problems.append(f"{skillset.id}: add to {VERSIONS_FILE}: {line}")
        elif versions[skillset.version] != skillset.digest:
            problems.append(
                f"{skillset.id} changed and is still version {skillset.version}: raise `version` "
                f"in its skillset.yaml, run this again, and add the line it gives to {VERSIONS_FILE}"
            )
    return problems


@pytest.fixture
def skillsets(tmp_path):
    """A copy of the packaged skillsets, to change."""
    root = tmp_path / "skillsets"
    shutil.copytree(PACKAGED_SKILLSETS_DIR, root)
    return root


def _write(path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_each_packaged_skillset_is_the_text_its_version_names():
    assert version_problems(PACKAGED_SKILLSETS_DIR) == []


def test_a_changed_skill_is_refused_until_its_version_is_raised_and_listed(skillsets):
    """The path an author takes. Bug caught: a skill edited with its version left alone, which is
    what almost every edit before this guard did."""
    skill = skillsets / "roblox-luau-dev" / "skills" / "luau-gameplay" / "SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "\nOne more rule.\n", encoding="utf-8")

    [problem] = version_problems(skillsets)
    assert problem.startswith("roblox-luau-dev changed and is still version ")

    version = load_skillsets(skillsets)["roblox-luau-dev"].version
    _write(
        skillsets / "roblox-luau-dev" / "skillset.yaml",
        f"  version: {version}\n",
        f"  version: {version + 1}\n",
    )
    [problem] = version_problems(skillsets)
    line = problem.split(f"{VERSIONS_FILE}: ", 1)[1]
    assert line.startswith(f"{version + 1}: ")

    _write(skillsets / VERSIONS_FILE, "roblox-luau-dev:\n", f"roblox-luau-dev:\n  {line}\n")
    assert version_problems(skillsets) == []


def test_a_shared_skills_change_names_every_skillset_that_includes_it(skillsets):
    """Bug caught: a shared skill edited and one of the two skillsets that load it raised."""
    shared = skillsets / "_shared" / "luau-conventions" / "SKILL.md"
    shared.write_text(shared.read_text(encoding="utf-8") + "\nOne more rule.\n", encoding="utf-8")

    changed = [problem.split(" ", 1)[0] for problem in version_problems(skillsets)]

    assert changed == ["roblox-luau-dev", "roblox-studio-qa"]


def test_a_specs_change_is_a_change(skillsets):
    """Bug caught: only the skills' text read, so a skillset that gains a mode or a tool keeps
    the version a requirement was written against."""
    _write(
        skillsets / "roblox-studio-qa" / "skillset.yaml",
        "    - contract: game.unit_tests\n      modes: [headless]\n",
        "    - contract: game.unit_tests\n      modes: []\n",
    )

    [problem] = version_problems(skillsets)

    assert problem.startswith("roblox-studio-qa changed and is still version ")


def test_a_version_that_goes_back_is_refused(skillsets):
    """Bug caught: a revert that takes the version down with the text, so a number a cycle ran
    under names another text the next time it is reached."""
    version = load_skillsets(skillsets)["roblox-studio-qa"].version
    _write(
        skillsets / "roblox-studio-qa" / "skillset.yaml",
        f"  version: {version}\n",
        f"  version: {version - 1}\n",
    )

    assert version_problems(skillsets) == [
        f"roblox-studio-qa is version {version - 1}, and {version} is listed: a version only goes up"
    ]
