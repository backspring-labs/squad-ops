"""SIP-0117 R5.32's provider half (#3200): the script error a play's console names.

The blocks are the shapes the Spark lane read in six stored consoles on 2026-11-26 (rehearsal 3,
``cyc_4c0ec08c327d``; #3222's diagnostic, ``cyc_e8260793f781``), with the player's name as a
stand-in. The product's own text isn't reproduced here: only the lines that make each shape.

What bugs would these catch?
- A follow-on reported as the error: a failed module load writes one more block in each script
  up its require chain, each naming a staged file the candidate may not have changed.
- An error raised in the provider's own probe, or in Studio's code, reported as the candidate's.
- A client script's error left out because its frame names the player's copy of the script.
- An earlier play's error read as this play's, when the console carries more than one play.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import pytest

from adapters.remote_execution.game_dev_roblox_studio.console_errors import (
    ConsoleError,
    Window,
    first_script_error,
    place_path,
    this_plays_lines,
)
from squadops.remote_execution.models import (
    RAN_WITH_ENVIRONMENT,
    OperationStatus,
    ScriptError,
    result_defects,
)
from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
    _played,
    _request,
    _runner,
)

HUD = "StarterPlayer.StarterPlayerScripts.Client.Views.StatusPanel"
CONTROLLER = "StarterPlayer.StarterPlayerScripts.Client.Controllers.ViewController"
MAIN = "StarterPlayer.StarterPlayerScripts.Client.Main"
STAGED = {HUD: "src/Client/Views/StatusPanel.luau", CONTROLLER: "src/Client/Controllers/ViewController.luau",
          MAIN: "src/Client/Main.client.luau"}  # fmt: skip
PLAYER = "Players.PlayerOne.PlayerScripts.Client"

#: Rehearsal 3's block: a property its screen object doesn't have, raised as the client starts.
REHEARSAL_3 = f"""\
The server is starting
Visible is not a valid member of ScreenGui "StatusPanel"
Stack Begin
Script '{PLAYER}.Views.StatusPanel', Line 311 - function new
Script '{PLAYER}.Controllers.ViewController', Line 444 - function Init
Script '{PLAYER}.Main', Line 3
Stack End
PlayerOne joined the game
"""

#: #3222's injected fault: the module's own block, then one follow-on per step up the chain.
MODULE_LOAD = f"""\
{PLAYER}.Views.StatusPanel:6: __squadops_injected_fault__ the screen failed
Stack Begin
Script '{PLAYER}.Views.StatusPanel', Line 6
Stack End
Requested module experienced an error while loading
Stack Begin
Script '{PLAYER}.Controllers.ViewController', Line 31
Stack End
Requested module experienced an error while loading
Stack Begin
Script '{PLAYER}.Main', Line 34
Stack End
"""

#: #3304's shape (certification rehearsal 2, 2026-11-27): a module that doesn't compile writes its
#: own line with no stack, then the follow-ons with theirs. The compiler's text is a stand-in.
PARSE = f"""\
The server is starting
{PLAYER}.Views.StatusPanel:26: Expected identifier when parsing expression, got '::'
Requested module experienced an error while loading
Stack Begin
Script '{PLAYER}.Controllers.ViewController', Line 31
Stack End
Requested module experienced an error while loading
Stack Begin
Script '{PLAYER}.Main', Line 34
Stack End
"""


@pytest.mark.parametrize(
    ("console", "reported"),
    [
        (PARSE, ConsoleError(
            HUD, 26, f"{PLAYER}.Views.StatusPanel:26: Expected identifier when parsing expression, got '::'")),
        (REHEARSAL_3, ConsoleError(HUD, 311, 'Visible is not a valid member of ScreenGui "StatusPanel"',
                                   ((CONTROLLER, 444), (MAIN, 3)))),
        (MODULE_LOAD, ConsoleError(
            HUD, 6, f"{PLAYER}.Views.StatusPanel:6: __squadops_injected_fault__ the screen failed")),
    ],
    ids=["a-module-that-doesnt-compile", "rehearsal-3", "a-module-that-failed-to-load"],
)  # fmt: skip
def test_the_first_block_raised_in_a_staged_script_is_reported(console, reported):
    assert first_script_error(console, STAGED) == reported


@pytest.mark.parametrize(
    "console",
    [
        # The module's own error was raised outside the staged tree: its follow-ons, all in
        # staged scripts, are never the error.
        MODULE_LOAD.replace(
            f"'{PLAYER}.Views.StatusPanel', Line 6", "'CoreGui.RobloxGui.Modules.X', Line 6"
        ),
        # Raised in the command the provider's probe ran.
        "attempt to index nil with 'Name'\nStack Begin\nScript 'AssistantCommand', Line 2\nStack End\n",
        # An engine or network error carries no stack.
        "HTTP 403 (Forbidden)\nRequested module experienced an error while loading\n",
        # A block that ends before any frame.
        "Something failed\nStack Begin\nStack End\n",
        # The engine's warning for a wait that may never end, with a staged frame: a warning.
        "Infinite yield possible on 'Players.PlayerOne.PlayerGui:WaitForChild(\"HUD\")'\nStack Begin\n"
        f"Script '{PLAYER}.Main', Line 7\nStack End\n",
        # A stack whose frame is a script the request didn't stage.
        f"boom\nStack Begin\nScript '{PLAYER}.Vendor.Lib', Line 9\nStack End\n",
        # A compile error in a script the request didn't stage, and one in Studio's own code.
        f"{PLAYER}.Vendor.Lib:3: Expected 'end', got <eof>\n",
        "CoreGui.RobloxGui.Modules.X:12: Expected identifier\n",
        # A follow-on is never a compile error, whatever it names.
        f"{PLAYER}.Views.StatusPanel:1: Requested module experienced an error while loading\n",
        "",
    ],
    ids=[
        "follow-ons-of-an-unstaged-fault",
        "the-probe",
        "no-stack",
        "no-frame",
        "an-infinite-yield",
        "unstaged",
        "an-unstaged-compile-error",
        "studios-own-compile-error",
        "a-follow-on-with-a-script-prefix",
        "empty",
    ],
)
def test_what_isnt_a_staged_scripts_own_error_is_never_reported(console):
    assert first_script_error(console, STAGED) is None


def test_the_first_error_wins_whether_stacked_or_a_compile_error():
    """Console order decides, across both kinds: a stacked block before a compile error is the
    error, and a compile error before a block is. A stacked block's message line, which carries
    the same ``<script>:<line>:`` prefix, is read from its frame, never as a compile error."""
    unrelated_parse = f"{PLAYER}.Main:2: Expected identifier\n"

    assert first_script_error(MODULE_LOAD + unrelated_parse, STAGED) == ConsoleError(
        HUD, 6, f"{PLAYER}.Views.StatusPanel:6: __squadops_injected_fault__ the screen failed"
    )
    assert first_script_error(unrelated_parse + REHEARSAL_3, STAGED) == ConsoleError(
        MAIN, 2, f"{PLAYER}.Main:2: Expected identifier"
    )


def test_a_later_staged_block_is_reported_when_an_earlier_one_isnt_a_staged_scripts():
    console = (
        "Studio said\nStack Begin\nScript 'AssistantCommand', Line 1\nStack End\n" + REHEARSAL_3
    )

    assert first_script_error(console, STAGED).script == HUD


@pytest.mark.parametrize(
    ("script", "placed"),
    [
        (f"{PLAYER}.Main", MAIN),
        ("ServerScriptService.Server.Main", "ServerScriptService.Server.Main"),
        (
            "ReplicatedStorage.Shared.Modules.SalePricing",
            "ReplicatedStorage.Shared.Modules.SalePricing",
        ),
        # Only the player's copy is read back: a path that merely mentions PlayerScripts isn't.
        (
            "ServerScriptService.Players.X.PlayerScripts.Y",
            "ServerScriptService.Players.X.PlayerScripts.Y",
        ),
    ],
)
def test_a_client_scripts_player_copy_is_read_as_the_place_holds_it(script, placed):
    assert place_path(script) == placed


@pytest.mark.parametrize(
    ("before", "early", "after", "this_play", "kind"),
    [
        # As read on the Mac: Studio cleared the console when play started.
        ("edit\nlines", "start\n", "start\nmore\n", ["start", "more"], "cleared"),
        # Cleared, and nothing written yet when it was read just after the start.
        ("edit\nlines", "", "start\nmore\n", ["start", "more"], "cleared"),
        # Not cleared: the console appended this play's lines to what it held.
        ("edit\n", "edit\nstart\n", "edit\nstart\nmore\n", ["start", "more"], "appended"),
        # Nothing before, and the console begins with the play.
        ("", "start\n", "start\nmore\n", ["start", "more"], "appended"),
    ],
    ids=["cleared-at-start", "cleared-and-empty-when-read", "appended", "nothing-before"],
)
def test_this_plays_lines_are_read_by_exact_prefixes(before, early, after, this_play, kind):
    assert this_plays_lines(before, early, after) == Window(kind, tuple(this_play))


@pytest.mark.parametrize(
    ("before", "early", "after"),
    [
        # The read after the start came before Studio cleared it, then the clear: the final
        # read no longer starts with what was there before, so whose lines are whose is unknown.
        ("edit\n", "edit\n", "start\nmore\n"),
        # Cleared at start, then rolled past the play's start (the tool's read is capped).
        ("edit\n", "start\n", "later\nlines\n"),
        # Not cleared, then rolled past what was there before.
        ("edit\n", "edit\nstart\n", "dit\nstart\nmore\n"),
        # The Spark lane's case: not cleared, a capped console that dropped its head as one line
        # was written between the first two reads. It reads like a cleared one, with an earlier
        # play's ``b`` at its start.
        ("a\nb\n", "b\nc\n", "b\nc\n"),
    ],
    ids=[
        "cleared-after-the-early-read",
        "rolled-after-a-clear",
        "rolled-without-one",
        "a-capped-console-that-kept-its-tail",
    ],  # fmt: skip
)
def test_a_window_that_cant_be_established_is_none_never_everything(before, early, after):
    """The Spark lane's hardening: reading the whole console here could put an earlier play's
    error on this one, and on a baseline lose one that scrolled out."""
    assert this_plays_lines(before, early, after) == Window("unestablished", None)


# --- the provider's half, at the runner a worker calls (``RobloxStudioRunner.run``) -------------

#: The server script the stand-in's request stages, and Studio's name for it.
STAGED_MAIN, SERVER_MAIN = "src/Server/Main.server.luau", "ServerScriptService.Server.Main"
RAISED = (
    "ServerScriptService.Server.Main:4: attempt to index nil with 'Gold' for PlayerOne\n"
    "Stack Begin\n"
    f"Script '{SERVER_MAIN}', Line 4 - function award\n"
    "Stack End\n"
)


async def test_a_play_whose_console_names_a_staged_scripts_error_reports_it_as_the_file(tmp_path):
    """Studio cleared its console at play start, as it does: the edit-mode log is never read as
    this play's. Bugs caught: the error reported as Studio's name for the script and not the
    staged file core compares with the candidate's change; the player's name left in it; an
    earlier play's error in the edit-mode log reported as this one's."""
    world = _played(
        tmp_path,
        console_edit="an earlier play's error\nStack Begin\n"
        f"Script '{SERVER_MAIN}', Line 9\nStack End\n",  # fmt: skip
        console="PlayerOne joined the game\n" + RAISED,
    )
    asked = _request()

    result = await _runner(world).run(asked)

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert result.script_errors == (
        ScriptError(STAGED_MAIN, 4, "ServerScriptService.Server.Main:4: attempt to index nil with "
                    "'Gold' for @player"),
    )  # fmt: skip
    assert result.ran_with["console_window"] == "cleared"
    assert len(result.ran_with[RAN_WITH_ENVIRONMENT]) == 16
    assert result_defects(asked, result) == []


async def test_a_play_whose_staged_script_doesnt_compile_names_it_as_the_file(tmp_path):
    """#3304, entered at the runner a worker calls, through ``_script_errors``: a staged server
    script that doesn't parse is named as its staged file, its line and Studio's line, redacted.
    Bug caught: a candidate's own syntax error read as no error, so R5.32's condition 3 never
    holds and its correction is never dispatched."""
    world = _played(
        tmp_path,
        console_edit="the edit-mode log\n",  # Studio clears it as play starts
        console="PlayerOne joined the game\n"
        f"{SERVER_MAIN}:7: Expected 'end' (to close 'function' at line 3), got <eof> for PlayerOne\n"
        "Requested module experienced an error while loading\nStack Begin\n"
        f"Script '{SERVER_MAIN}', Line 1\nStack End\n",
    )
    asked = _request()

    result = await _runner(world).run(asked)

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert result.script_errors == (
        ScriptError(STAGED_MAIN, 7, f"{SERVER_MAIN}:7: Expected 'end' (to close 'function' at "
                    "line 3), got <eof> for @player"),
    )  # fmt: skip
    assert result_defects(asked, result) == []


async def test_a_play_with_no_staged_error_names_none_and_still_names_its_environment(tmp_path):
    """The baseline's case: condition 5 reads its empty list as a provider that looked."""
    world = _played(tmp_path, console_edit="edit-mode lines\n", console="PlayerOne joined\n")

    first = await _runner(world).run(_request())
    second = await _runner(world).run(_request())

    assert (first.script_errors, second.script_errors) == ((), ())
    # Two plays on one pinned place, one qualified Studio and one harness share an environment.
    assert first.ran_with[RAN_WITH_ENVIRONMENT] == second.ran_with[RAN_WITH_ENVIRONMENT]


async def test_a_change_to_the_console_reader_moves_the_environment(tmp_path, monkeypatch):
    """#3313: two plays read by different console readers name different environments, so a
    comparison across worker checkouts can't treat them as one. Bug caught: the reader left out
    of the environment, as it was through 2.9's certification."""
    from adapters.remote_execution.game_dev_roblox_studio import console_errors

    world = _played(tmp_path, console_edit="edit-mode lines\n", console="PlayerOne joined\n")
    first = await _runner(world).run(_request())
    monkeypatch.setattr(console_errors, "reader_digest", lambda: "a-changed-reader")
    second = await _runner(world).run(_request())

    assert first.ran_with[RAN_WITH_ENVIRONMENT] != second.ran_with[RAN_WITH_ENVIRONMENT]
    assert len(second.ran_with[RAN_WITH_ENVIRONMENT]) == 16


def test_the_console_reader_digest_is_its_own_sources():
    """Bug caught: the digest taken over the wrong file (the runner's, or a stale copy), so a change
    to how consoles are read wouldn't move it. The environment test above proves the digest moves the
    environment; this one proves it's this reader's."""
    from adapters.remote_execution.game_dev_roblox_studio import console_errors

    source = Path(console_errors.__file__).read_bytes()
    assert console_errors.reader_digest() == hashlib.sha256(source).hexdigest()


async def test_an_error_raised_outside_the_staged_tree_is_never_reported(tmp_path):
    console = RAISED.replace(f"'{SERVER_MAIN}'", "'CoreGui.RobloxGui.Modules.Chat'")
    world = _played(tmp_path, console_edit="", console=console)

    result = await _runner(world).run(_request())

    assert (result.status, result.script_errors) == (OperationStatus.COMPLETED, ())


async def test_a_console_that_rolled_past_the_plays_start_names_no_error_and_no_environment(
    tmp_path,
):
    """The Spark lane's hardening: a play whose lines can't be told from an earlier play's names
    neither, so condition 2 fails for it on either side and nothing is attributed."""
    world = _played(tmp_path, console_edit="edit-mode lines\n",
                    console_reads_in_play=["the play began\n", "rolled past it\n" + RAISED])  # fmt: skip

    result = await _runner(world).run(_request())

    assert result.status is OperationStatus.COMPLETED, result.reason
    assert result.script_errors == ()
    assert RAN_WITH_ENVIRONMENT not in result.ran_with
    assert result.ran_with["console_window"] == "unestablished"


async def test_the_providers_readings_satisfy_the_six_conditions_for_an_attributable_fault(
    tmp_path, monkeypatch
):
    """R5.32 end to end over this provider: a baseline play and a candidate play whose setup
    failed with an error in the file it changed, both read as core keeps them
    (``records_document``), with ``served_by`` as the registry stamps it. Bug caught: a provider
    half that names the error and the environment in some shape the six conditions don't read,
    so no Studio play could ever be attributed."""
    from adapters.remote_execution.game_dev_roblox_studio import play
    from squadops.remote_execution.models import ReadingSide, records_document
    from squadops.remote_execution.setup_attribution import attribute
    from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
        PLAY_BUTTON,
        PLAYING,
    )

    monkeypatch.setattr(play, "READY_SECONDS", 0.5)
    asked = _request()
    for side in ("baseline", "candidate"):
        (tmp_path / side).mkdir()
    baseline_world = _played(tmp_path / "baseline", console_edit="", console="PlayerOne joined\n")
    candidate_world = _played(
        tmp_path / "candidate",
        console_edit="",
        console=RAISED,
        play={**PLAYING, "client": {**PLAYING["client"], PLAY_BUTTON: {"gui": {"visible": False}}}},
    )

    def reading(result, side):
        document = records_document(asked, result, side, not_staged=())
        document["ran_with"] = {**document["ran_with"], "served_by": "macbook"}
        return document

    baseline = reading(await _runner(baseline_world).run(asked), ReadingSide.BASELINE)
    candidate = reading(await _runner(candidate_world).run(asked), ReadingSide.CANDIDATE)
    attribution = attribute(candidate, baseline, changed={STAGED_MAIN}, in_footprint=lambda _: True)

    assert {r.condition.value: r.holds for r in attribution.readings} == dict.fromkeys(
        (
            "baseline_setup_met",
            "same_environment",
            "error_in_changed_footprint_file",
            "error_before_setup_stopped",
            "error_absent_from_baseline",
            "no_environment_refusal",
        ),
        True,
    )
    assert attribution.attributed is True
    assert [e.path for e in attribution.errors] == [STAGED_MAIN]


STAGED_LOG, SERVER_LOG = "src/Server/Util/Log.luau", "ServerScriptService.Server.Util.Log"
#: #3517's shape: the candidate's new code in Main calls a module it didn't change wrongly, and
#: the module raises. Studio's own frame between them isn't a staged script.
RAISED_IN_A_CALLEE = (
    "ServerScriptService.Server.Util.Log:2: attempt to concatenate nil with string\n"
    "Stack Begin\n"
    f"Script '{SERVER_LOG}', Line 2 - function line\n"
    "Script 'CoreGui.RobloxGui.Modules.Common.Signal', Line 40 - function fire\n"
    f"Script '{SERVER_MAIN}', Line 9 - function award\n"
    "Stack End\n"
)


async def test_an_error_raised_in_a_module_the_candidate_left_alone_is_its_through_its_caller(
    tmp_path, monkeypatch
):
    """#3517, end to end over this provider: the worker's reading, as core keeps it, through the
    six conditions. Bugs caught: the stack read for its raising frame only, so the error is in a
    file the candidate didn't change and is never attributed (the 2.10 certification's second
    rehearsal: the Campaign escalated); the caller's frame named by Studio's name and not the
    request's file; a frame in Studio's own code kept; or the attributed error re-keyed to the
    caller, so a repair whose re-run still raises it in the module is read as having fixed it."""
    from adapters.remote_execution.game_dev_roblox_studio import play
    from squadops.remote_execution.models import ReadingSide, ScriptFrame, records_document
    from squadops.remote_execution.setup_attribution import attribute
    from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
        PLAY_BUTTON,
        PLAYING,
    )

    monkeypatch.setattr(play, "READY_SECONDS", 0.5)
    asked = _request()
    for side in ("baseline", "candidate"):
        (tmp_path / side).mkdir()
    baseline_world = _played(tmp_path / "baseline", console_edit="", console="PlayerOne joined\n")
    candidate_world = _played(
        tmp_path / "candidate",
        console_edit="",
        console=RAISED_IN_A_CALLEE,
        play={**PLAYING, "client": {**PLAYING["client"], PLAY_BUTTON: {"gui": {"visible": False}}}},
    )

    def reading(result, side):
        document = records_document(asked, result, side, not_staged=())
        document["ran_with"] = {**document["ran_with"], "served_by": "macbook"}
        return document

    candidate_result = await _runner(candidate_world).run(asked)
    baseline = reading(await _runner(baseline_world).run(asked), ReadingSide.BASELINE)
    candidate = reading(candidate_result, ReadingSide.CANDIDATE)
    attribution = attribute(candidate, baseline, changed={STAGED_MAIN}, in_footprint=lambda _: True)

    (error,) = candidate_result.script_errors
    assert (error.path, error.line, error.frames) == (STAGED_LOG, 2, (ScriptFrame(STAGED_MAIN, 9),))
    assert result_defects(asked, candidate_result) == []
    outside = dataclasses.replace(
        candidate_result,
        script_errors=(dataclasses.replace(error, frames=(ScriptFrame("src/Elsewhere.luau", 1),)),),
    )
    assert result_defects(asked, outside) == [
        "a script error's frame in 'src/Elsewhere.luau', which the request's staged tree doesn't hold"
    ]
    assert attribution.attributed is True
    (attributed,) = attribution.errors
    assert (attributed.path, attributed.site) == (STAGED_LOG, ScriptFrame(STAGED_MAIN, 9))
    document = attribution.document(baseline_reading="b", candidate_revision="r")
    assert document["errors"][0]["path"] == STAGED_LOG
    assert document["errors"][0]["called_from"] == {"path": STAGED_MAIN, "line": 9}
    assert attribution.repair_evidence().startswith(
        f"{STAGED_LOG} line 2, called from {STAGED_MAIN} line 9: "
    )
