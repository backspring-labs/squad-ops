"""Each bootstrap profile declares a Python the project installs on (#3660).

What bug would this catch? The project's floor rising, or a profile's script moving to a newer
Python, with the profile's ``python.version`` left where it was. ``squadops doctor`` takes that
value as the oldest interpreter it accepts and builds its fix for a missing venv from it. On
``dev-mac`` and ``dev-pc`` it read 3.11 after their scripts installed 3.12 (#217) and after the
project required it (#237): the doctor passed an interpreter the install refuses, and in a checkout
with no venv it offered ``python3.11 -m venv``.

Read from the files that ship, through the doctor's own checks, so each reading is what
``squadops doctor <profile>`` gives on that profile.
"""

from __future__ import annotations

import re
import tomllib
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

import pytest
from packaging.specifiers import SpecifierSet

from squadops.bootstrap.setup import checks
from squadops.bootstrap.setup.profile import list_bootstrap_profiles, load_bootstrap_profile

REPO = Path(__file__).resolve().parents[3]
PROFILES = list_bootstrap_profiles()

_Interpreter = namedtuple("_Interpreter", "major minor micro")
_SETS_UP = re.compile(
    r'^\s*(?:required_step "[^"]*" )?setup_(?:pyenv|system_python) "(\d+\.\d+)"', re.MULTILINE
)
_VENV_FIX = re.compile(r"python(\d+\.\d+) -m venv \.venv && \.venv/bin/pip install -e \.")


def _requires_python() -> SpecifierSet:
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return SpecifierSet(project["requires-python"])


def _floor() -> tuple[int, int]:
    """The oldest release line the project installs on: the one ``>=`` bound of ``requires-python``."""
    requires = _requires_python()
    bounds = [spec.version for spec in requires if spec.operator == ">="]
    assert len(bounds) == 1, (
        f"requires-python is {str(requires)!r}: this reads exactly one >= bound"
    )
    major, minor = bounds[0].split(".")[:2]
    return int(major), int(minor)


@pytest.mark.parametrize("name", PROFILES)
def test_the_doctor_refuses_an_interpreter_older_than_the_project_installs_on(name, monkeypatch):
    """Bug caught: a profile behind the floor, on which the doctor passes the interpreter that
    ``pip install -e .`` then refuses."""
    major, minor = _floor()
    older = _Interpreter(major, minor - 1, 9)
    profile = load_bootstrap_profile(name)
    monkeypatch.setattr(
        checks, "sys", SimpleNamespace(version_info=older, executable="/usr/bin/python3")
    )

    result = checks.check_python_version(profile)

    assert (result.passed, result.message) == (
        False,
        f"Expected Python >={profile.python.version}, found {major}.{minor - 1}",
    )


@pytest.mark.parametrize("name", PROFILES)
def test_the_fix_for_a_missing_venv_names_a_python_the_install_accepts(name, tmp_path, monkeypatch):
    """Bug caught: the doctor offering, as a fix it can run itself, a venv built on an interpreter
    the project doesn't install on. A new worktree has no venv, so every contributor meets it."""
    monkeypatch.chdir(tmp_path)

    result = checks.check_venv_exists(load_bootstrap_profile(name))

    named = _VENV_FIX.fullmatch(result.fix_command or "")
    assert named, f"the fix names no interpreter: {result.fix_command!r}"
    assert _requires_python().contains(named[1]), (
        f"{name}: the doctor's fix builds the venv on Python {named[1]}, "
        f"and the project requires {_requires_python()}"
    )


@pytest.mark.parametrize("name", PROFILES)
def test_a_profiles_script_sets_up_the_python_its_profile_declares(name):
    """Bug caught: a profile's script moved to another Python and its profile left behind, which
    is how the two profiles came to say 3.11 (#217). Then a fresh bootstrap installs one version
    and the doctor checks for another."""
    script = REPO / "scripts" / "bootstrap" / "profiles" / f"{name}.sh"

    set_up = _SETS_UP.findall(script.read_text(encoding="utf-8"))

    assert set_up == [load_bootstrap_profile(name).python.version], (
        f"{script.name} sets up Python {set_up}, and {name}.yaml declares "
        f"{load_bootstrap_profile(name).python.version}. If the script now reads the version from "
        "its profile, this test has nothing left to compare and goes."
    )
