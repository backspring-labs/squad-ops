"""A test's subprocess imports the checkout under test (``tests/conftest.py``).

Bug this catches, in a second worktree of the repository: the editable install is the first one's, so
a subprocess took ``squadops`` from there. On 2026-12-24 one emitted a contract by the deployed
revision's code beside the branch's. Where the install is this checkout, as in CI, it can't fail.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("package", ["squadops", "adapters"])
def test_it_imports_the_package_of_this_checkout(package, tmp_path):
    asked = f"import {package}; print({package}.__file__)"
    answer = subprocess.run(
        [sys.executable, "-c", asked], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert Path(answer.stdout.strip()).is_relative_to(_ROOT)
