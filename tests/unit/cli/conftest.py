"""The CLI's tests read its tables at one width, whatever terminal runs them.

Rich takes ``COLUMNS`` when a console is created, and the CLI creates its two at import. So a
suite started from a narrow or a wide terminal read every table wrapped differently: 26 of these
tests failed at ``COLUMNS=40``, and one at ``COLUMNS=400``. Each test now gets the consoles a
process with no ``COLUMNS`` exported has. A test that needs a width of its own still sets it,
through the runner's ``env`` or by replacing the console.
"""

from __future__ import annotations

import pytest
from rich.console import Console

from squadops.cli import output


@pytest.fixture(autouse=True)
def _consoles_as_with_no_width_exported(monkeypatch):
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.delenv("LINES", raising=False)
    monkeypatch.setattr(output, "_console", Console())
    monkeypatch.setattr(output, "_err_console", Console(stderr=True))
