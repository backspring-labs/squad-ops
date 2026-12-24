"""A run of the unit tests writes its temporary files into its own folder (``tests/unit/conftest.py``)."""

import subprocess
import sys
import tempfile
from pathlib import Path


def test_neither_this_process_nor_a_program_it_starts_writes_to_the_shared_folder(tmp_path_factory):
    """Bug caught: the setup lost. The executor's tests then write to ``/tmp/squadops/runs``, which the
    first account to run them on a host owns, and 154 tests fail for every other account there. CI
    and a machine with one account never show it."""
    asked = [sys.executable, "-c", "import tempfile; print(tempfile.gettempdir())"]
    started = subprocess.run(asked, capture_output=True, text=True, check=True).stdout.strip()

    own = tmp_path_factory.getbasetemp()
    assert [Path(f).is_relative_to(own) for f in (tempfile.gettempdir(), started)] == [True, True]
