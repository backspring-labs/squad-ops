"""``scripts/dev/stored_documents.py`` (SIP-0119 §6.6): what its author's next step rests on."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "stored_documents.py"
_spec = importlib.util.spec_from_file_location("stored_documents_script", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


@pytest.fixture
def migrations(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(script, "MIGRATIONS", tmp_path)
    monkeypatch.setattr(script, "BASELINE", tmp_path / "stored_documents.baseline.json")
    monkeypatch.setattr(sys, "argv", ["stored_documents.py"])
    return tmp_path


def test_a_changed_document_is_shown_and_fails_until_the_lines_it_prints_are_in_a_migration(
    migrations, capsys
):
    """Bug caught: lines that the guard would still refuse, so its author is sent round again."""
    now = script.fingerprints()
    script.BASELINE.write_text(json.dumps({**now, "campaigns.policy": "refuses-000000000000"}))

    assert script.main() == 1
    said = capsys.readouterr().out
    [shown] = [line for line in said.splitlines() if line.startswith("campaigns.policy ")]
    assert shown.split() == (
        f"campaigns.policy {now['campaigns.policy']} the baseline DIFFERS: refuses-000000000000".split()
    )

    lines = [line.strip() for line in said.splitlines() if line.startswith("    -- ")]
    (migrations / "2400_policy.sql").write_text("\n".join([*lines, "SELECT 1;", ""]))
    assert script.main() == 0
    assert "DIFFERS" not in capsys.readouterr().out


def test_the_baseline_is_written_once(migrations, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["stored_documents.py", "--init"])
    assert script.main() == 0
    written = script.BASELINE.read_text()

    with pytest.raises(SystemExit, match="is never written again"):
        script.main()
    assert script.BASELINE.read_text() == written
