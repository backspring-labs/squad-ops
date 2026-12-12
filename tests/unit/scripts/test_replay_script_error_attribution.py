"""The replay #3517's proof is read through (``scripts/dev/replay_script_error_attribution.py``).
Every value is invented."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_SCRIPT = (
    Path(__file__).resolve().parents[3] / "scripts" / "dev" / "replay_script_error_attribution.py"
)
_spec = importlib.util.spec_from_file_location("replay_script_error_attribution", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
sys.modules["replay_script_error_attribution"] = script
_spec.loader.exec_module(script)

CONSOLE = (
    "ServerScriptService.Server.Util.Log:2: attempt to concatenate nil with string\n"
    "Stack Begin\n"
    "Script 'ServerScriptService.Server.Util.Log', Line 2 - function line\n"
    "Script 'ServerScriptService.Server.Main', Line 9 - function award\n"
    "Stack End\n"
)


def test_main_reads_the_console_through_the_reader_and_condition_three(tmp_path, capsys):
    """Entered at ``main``. Bugs caught: the tree read under the wrong paths, so no staged script
    matches and the replay reports no error; or the line reporting the raising file as the one
    attributed."""
    (tmp_path / "tree" / "src" / "Server" / "Util").mkdir(parents=True)
    (tmp_path / "tree" / "src" / "Server" / "Main.server.luau").write_text("-- main\n")
    (tmp_path / "tree" / "src" / "Server" / "Util" / "Log.luau").write_text("return {}\n")
    (tmp_path / "console.txt").write_text(CONSOLE)

    args = [
        "--console", str(tmp_path / "console.txt"),
        "--tree", str(tmp_path / "tree"),
        "--changed", "src/Server/Main.server.luau",
        "--footprint", "src/Server/*",
    ]  # fmt: skip
    assert script.main(args) == 0

    line = json.loads(capsys.readouterr().out)
    assert line["error"] == {"path": "src/Server/Util/Log.luau", "line": 2}
    assert line["attributed_through"] == {"path": "src/Server/Main.server.luau", "line": 9}
    assert (line["raised_in_changed_file"], line["condition_3_holds"]) == (False, True)


def test_a_console_with_no_staged_error_says_so():
    """Bug caught: a console the reader finds nothing in reported as an error nobody raised."""
    assert script.replay("PlayerOne joined\n", {"src/a.luau": "x"}, set(), ["src/*"]) == {
        "error": None,
        "note": "the console names no error in a staged script",
    }
