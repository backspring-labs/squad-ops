"""The console's gate card reads only what the run API serves (#3621).

The run views rendered gate cards from ``runDetail.gates`` and ``run.gates``, which no route
served, so no card rendered, decided or pending, and a plan gate's review packet (#950) had
nowhere to appear. These read the plugin's own source against the response models.

What bugs would these catch? A field the card or the run views read that the run API doesn't
serve, so the card silently shows nothing (the ``gates`` list, and the card's ``reason``, which no
response ever carried); a response field renamed under the console.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from squadops.api.cycle_schemas import RunGateResponse, RunResponse

pytestmark = [pytest.mark.domain_api]

_UI = Path(__file__).resolve().parents[3] / "console/continuum-plugins/squadops.cycles/ui/src"


def _read(source: str, name: str) -> set[str]:
    """The fields ``source`` reads off ``name`` (``name.field``)."""
    return set(re.findall(rf"\b{re.escape(name)}\.([a-z_]+)\b", source))


def test_the_gate_card_reads_only_fields_a_runs_gate_carries():
    card = (_UI / "GateDecisionCard.svelte").read_text()

    read = _read(card, "gate")

    assert read <= set(RunGateResponse.model_fields), read - set(RunGateResponse.model_fields)
    # what #950 and #3621 put there, read by the card
    assert {"state", "review_packet", "operator_warnings"} <= read


@pytest.mark.parametrize(
    ("view", "name"), [("CyclesRunDetail.svelte", "runDetail"), ("CyclesRunTimeline.svelte", "run")]
)
def test_the_run_views_read_the_gates_the_run_api_serves(view, name):
    assert "gates" in _read((_UI / view).read_text(), name)
    assert "gates" in RunResponse.model_fields
