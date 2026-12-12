"""The two credential runbooks are held to the registry and to the realm's lifetimes (#3546).

`docs/ops/credential_rotation.md` listed 12 of the deploy's credentials while the registry held 17:
the worker's client secret was in the registry and in neither document. And no page said how long
a token lasts, so the lifetimes lived in the realm exports and in nobody's runbook.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from squadops.api.middleware.auth import token_refusal
from squadops.auth.models import TokenExpiredError, TokenValidationError

_REPO = Path(__file__).resolve().parents[3]
_REGISTRY = _REPO / "infra" / "deploy_credentials.json"
_ROTATION = _REPO / "docs" / "ops" / "credential_rotation.md"
_LIFETIMES = _REPO / "docs" / "ops" / "credential_lifetimes.md"
#: The exports a deploy's realm is made from. The base export sets no lifetime of its own.
_EXPORTS = ("squadops-realm-local.json", "squadops-realm-lab.json", "squadops-realm-cloud.json")


def _registered() -> list[str]:
    return [c["env"] for c in json.loads(_REGISTRY.read_text(encoding="utf-8"))["credentials"]]


def table_rows_naming(text: str, name: str) -> list[str]:
    """The table rows of ``text`` whose first cell names ``name`` in backticks."""
    return [
        line
        for line in text.splitlines()
        if line.startswith("|") and f"`{name}`" in line.split("|")[1]
    ]


def test_a_row_is_found_by_its_first_cell_only():
    """The helper's own edge: a credential named in another row's prose isn't that row."""
    text = "| `A_KEY`, `B_KEY` | sets it |\n| `C_KEY` | recreated after `A_KEY` |\nprose `C_KEY`\n"

    assert table_rows_naming(text, "A_KEY") == ["| `A_KEY`, `B_KEY` | sets it |"]
    assert table_rows_naming(text, "C_KEY") == ["| `C_KEY` | recreated after `A_KEY` |"]
    assert table_rows_naming(text, "D_KEY") == []


@pytest.mark.parametrize("document", [_ROTATION, _LIFETIMES], ids=lambda p: p.name)
def test_every_registered_credential_has_one_row_in_each_document(document):
    """Bug caught: a credential added to the registry and to neither runbook, as the worker's
    client secret was, so its rotation and its holder were written nowhere."""
    text = document.read_text(encoding="utf-8")

    rows = {name: len(table_rows_naming(text, name)) for name in _registered()}

    assert len(rows) >= 17
    assert {name: count for name, count in rows.items() if count != 1} == {}


def test_the_lifetimes_page_states_the_exports_own_numbers():
    """Bug caught: a realm's token or session lifetime changed in an export while the page an
    operator reads still gives the old one."""
    text = _LIFETIMES.read_text(encoding="utf-8")
    stated = set()
    for name in _EXPORTS:
        export = json.loads((_REPO / "infra" / "auth" / name).read_text(encoding="utf-8"))
        stated |= {
            export["accessTokenLifespan"],
            export["ssoSessionIdleTimeout"],
            export["ssoSessionMaxLifespan"],
        }

    assert stated == {300, 600, 1800, 28800}
    assert [n for n in sorted(stated) if f"{n} seconds" not in text] == []
    # And no other figure in seconds is on the page but the clients' 30-second renewal margin.
    assert {int(n) for n in re.findall(r"(\d+) seconds", text)} - stated == {30}


@pytest.mark.parametrize(
    "raised",
    [TokenExpiredError("Token has expired"), TokenValidationError("bad signature")],
    ids=["expired", "invalid"],
)
def test_the_lifetimes_page_quotes_the_apis_own_answers(raised):
    """The page tells a client's author the exact code and message. They are read from the
    middleware here, so the page can't keep an answer the API stopped giving."""
    code, message, _headers = token_refusal(raised)
    text = _LIFETIMES.read_text(encoding="utf-8")

    assert f"`{code}`" in text
    assert f'"{message}"' in text
