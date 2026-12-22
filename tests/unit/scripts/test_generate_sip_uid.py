"""``scripts/dev/generate_sip_uid.py`` (#3385): a new SIP's uid, in the registry's own form.

The script used to import ``ulid``, which no bootstrap installs, so it exited 1 on every
contributor's venv and the template's instruction led nowhere. It now mints through the
indexer's ``new_sip_uid``. These tests run the script as a contributor does, and enter its two
functions where a frozen clock or a broken registry is needed.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = REPO_ROOT / "scripts" / "dev" / "generate_sip_uid.py"
_REGISTRY = REPO_ROOT / "sips" / "registry.yaml"

_spec = importlib.util.spec_from_file_location("generate_sip_uid", _SCRIPT)
uid_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(uid_script)


def _run(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *args], cwd=cwd, capture_output=True, text=True, timeout=60
    )


def _registry_uids() -> set[str]:
    return set(re.findall(r"sip_uid:\s*'?\"?([0-9A-Za-z]+)", _REGISTRY.read_text(encoding="utf-8")))


def test_the_script_prints_one_uid_of_the_registrys_form_from_any_folder(tmp_path):
    """Entered as the template tells an author to: the script, run by this venv's Python, from a
    folder that isn't the repository. Bug caught: a dependency the venv doesn't carry (#3385), a
    ULID where the registry holds digits, or a path that only resolves from the root."""
    before = time.time()
    result = _run(cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 1
    uid = lines[0]
    assert uid.isdigit()
    # The indexer's form is the clock at 100 ns resolution: the uid dates itself.
    assert before - 1 <= int(uid) / 1e7 <= time.time() + 1
    assert uid not in _registry_uids()


def test_a_count_prints_that_many_distinct_uids(tmp_path):
    result = _run("4", cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    uids = result.stdout.splitlines()
    assert len(uids) == 4
    assert len(set(uids)) == 4
    assert set(uids).isdisjoint(_registry_uids())


def test_uids_minted_in_one_tick_of_the_clock_still_differ(monkeypatch):
    """Bug caught: each uid checked against the registry alone, so two minted inside one tick of
    a coarse clock are the same uid twice."""
    frozen = SimpleNamespace(time=lambda: 1_800_000_000.0)
    monkeypatch.setattr(uid_script.cleanup, "time", frozen)

    minted = uid_script.mint(3, {"18000000000000001"})

    assert minted == ["18000000000000000", "18000000000000002", "18000000000000003"]


@pytest.mark.parametrize("args", [("abc",), ("0",), ("-1",), ("2", "3"), ("1.5",)])
def test_a_count_that_isnt_a_whole_number_above_zero_is_refused_with_the_usage(args, tmp_path):
    result = _run(*args, cwd=tmp_path)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.strip() == uid_script.USAGE


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (None, "cannot read"),
        ("sips: [unclosed\n", "cannot read"),
        ("last_assigned: 0\nsips: []\n", "lists no SIP"),
        ("- just\n- a list\n", "lists no SIP"),
    ],
)
def test_a_registry_that_cant_be_read_mints_nothing(content, says, tmp_path):
    """Bug caught: a missing or broken registry read as an empty one, so a uid is printed that
    was checked against nothing."""
    registry = tmp_path / "registry.yaml"
    if content is not None:
        registry.write_text(content, encoding="utf-8")

    with pytest.raises(SystemExit) as refused:
        uid_script.registered_uids(registry)

    assert says in str(refused.value)
    assert str(registry) in str(refused.value)


def test_the_registrys_uids_are_read_whatever_their_form(tmp_path):
    registry = tmp_path / "registry.yaml"
    registry.write_text(
        "last_assigned: 2\n"
        "sips:\n"
        "- sip_uid: '17642554775787694'\n"
        "  sip_number: 1\n"
        "- sip_uid: 01KDP28PVHN0A20WQ2W8WNST44\n"
        "  sip_number: 2\n"
        "- sip_number: 3\n",
        encoding="utf-8",
    )

    assert uid_script.registered_uids(registry) == {
        "17642554775787694",
        "01KDP28PVHN0A20WQ2W8WNST44",
    }
