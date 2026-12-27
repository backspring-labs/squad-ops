"""A screenshot after each play step, tied to its play (SIP-0117 R5.43, #3333; the 2.10 plan's
item 4).

Entered at ``RobloxStudioRunner.run`` with a request as a worker is handed it, over the stand-in
``StudioMCP``, whose ``screen_capture`` answers an image naming its capture, its view and the mode
it was taken in. The re-encode (macOS ``sips``) is the identity here, so CI runs it. The live play is in
the PR.
"""

from __future__ import annotations

import base64
import dataclasses
import json

import pytest

from adapters.remote_execution.game_dev_roblox_studio import play
from squadops.remote_execution.models import (
    SCREENSHOTS_INDEX,
    SCREENSHOTS_SCHEMA,
    EvidenceItem,
    OperationStatus,
    result_defects,
    screenshot_defects,
)
from tests.unit.remote_execution.test_roblox_studio_play_scenario import (
    _played,
    _request,
    _runner,
)


@pytest.fixture(autouse=True)
def _no_sips(monkeypatch):
    monkeypatch.setattr(play, "_reencoded", lambda raw: raw)


def _index(result) -> dict:
    return json.loads(next(e for e in result.evidence if e.name == SCREENSHOTS_INDEX).content)


async def test_each_step_is_screenshot_and_each_screenshot_names_its_play(tmp_path):
    """The plan's done-when, on the stand-in: one screenshot per step, each with the source
    revision, the place's pin, the scenario and the session. Bugs caught: a step left
    unscreenshot; a screenshot named for nothing, which a review can't tie to the play it reads;
    one taken outside play; a result the requester refuses; and a capture that names no view, which
    Studio refuses since 0.751, or that asks for the editor's and not the player's (#3859)."""
    request = _request()

    result = await _runner(_played(tmp_path, captures=True)).run(request)

    assert result.status is OperationStatus.COMPLETED, result.reason
    index = _index(result)
    document = json.loads(request.scenario.document)
    steps = len(document["setup"]) + len(document["steps"])
    assert index["schema"] == SCREENSHOTS_SCHEMA
    assert len(index["screenshots"]) == steps
    first = index["screenshots"][0]
    assert (first["phase"], first["index"], first["source_revision"], first["scenario"]) == (
        "setup", 1, "rev_candidate", request.scenario.digest,
    )  # fmt: skip
    assert first["play_session"] and first["place_baseline"] == result.ran_with["place_baseline"]
    images = {e.name: e for e in result.evidence if e.media_type == "image/jpeg"}
    assert [base64.b64decode(images[s["name"]].content).decode() for s in index["screenshots"]] == [
        f"JPEG ScreenCapture_{s['phase']}_{s['index']} of Client in Play"
        for s in index["screenshots"]
    ]
    assert result_defects(request, result) == []


async def test_a_capture_that_fails_is_named_on_its_step_and_the_play_goes_on(tmp_path):
    """A screenshot is evidence, never an assertion. Bug caught: a failed capture failing the
    play, or vanishing, so a review can't tell a step went unscreenshot."""
    result = await _runner(_played(tmp_path, captures="fail")).run(_request())

    assert result.status is OperationStatus.COMPLETED, result.reason
    log = json.loads(next(e for e in result.evidence if e.name == "play_log.json").content)
    assert all(str(e["screenshot"]).startswith("not taken:") for e in log["setup"] + log["steps"])
    assert SCREENSHOTS_INDEX not in [e.name for e in result.evidence]


@pytest.mark.parametrize(
    ("tamper", "says"),
    [
        (lambda i, items: i["screenshots"][0].update(play_session="another"),
         "names another play's play_session"),
        (lambda i, items: i["screenshots"][0].update(scenario="sha256:other"),
         "names another play's scenario"),
        (lambda i, items: i["screenshots"][0].update(sha256="0" * 64),
         "bytes aren't the ones its index names"),
        (lambda i, items: items.pop(i["screenshots"][0]["name"]), "is listed and missing"),
        # The Spark's review: an image the index doesn't list, beside one it does.
        (lambda i, items: items.update({"play_screenshot.99.jpg": EvidenceItem(
            "play_screenshot.99.jpg", base64.b64encode(b"x").decode(), "image/jpeg")}),
         "is a screenshot play_screenshots.json doesn't list"),
    ],
)  # fmt: skip
async def test_a_screenshot_that_isnt_its_plays_is_refused(tmp_path, tamper, says):
    """The plan's done-when: a screenshot whose identifiers don't match its play is refused.
    Bug caught: another play's image, or bytes changed after the index was written, read as
    this play's evidence."""
    request = _request()
    result = await _runner(_played(tmp_path, captures=True)).run(request)
    items = {e.name: e for e in result.evidence}
    index = _index(result)

    tamper(index, items)
    items[SCREENSHOTS_INDEX] = EvidenceItem(
        SCREENSHOTS_INDEX, json.dumps(index), "application/json"
    )
    tampered = dataclasses.replace(result, evidence=tuple(items.values()))

    assert any(says in d for d in screenshot_defects(request, tampered)), screenshot_defects(
        request, tampered
    )
    # And the requester refuses the result whole: result_defects reads them.
    assert any(says in d for d in result_defects(request, tampered))


async def test_a_screenshot_with_no_index_is_refused(tmp_path):
    """Bug caught: an image travelling with nothing that ties it to a play."""
    request = _request()
    result = await _runner(_played(tmp_path, captures=True)).run(request)
    untied = dataclasses.replace(
        result, evidence=tuple(e for e in result.evidence if e.name != SCREENSHOTS_INDEX)
    )

    assert any("with no play_screenshots.json" in d for d in screenshot_defects(request, untied))
