"""#2593: which proposals a fresh proposal is shown as never approved, by their last ruling."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from squadops.campaigns.models import ControlOperation, ControlOutcome
from squadops.campaigns.unapproved_proposals import (
    MOST_RECENT,
    unapproved_lines,
    unapproved_proposal,
    unapproved_rulings,
)


def _rule(proposal_id, version, decision, outcome=ControlOutcome.APPLIED, reason="r", tree="t1"):
    return SimpleNamespace(
        operation=ControlOperation.RULE,
        outcome=outcome,
        reason=reason,
        target=f"run_{proposal_id}_{version}",
        binding={
            "proposal_id": proposal_id,
            "version": version,
            "decision": decision,
            "baseline_tree": tree,
        },
    )


def _decide():
    return SimpleNamespace(
        operation=ControlOperation.DECIDE, outcome=ControlOutcome.APPLIED, reason="", binding={}
    )


@pytest.mark.parametrize(
    ("log", "shown"),
    [
        ([_rule("p1", 1, "rejected")], [("p1", 1)]),
        ([_rule("p1", 1, "returned_for_revision"), _rule("p1", 2, "approved")], []),
        (
            [_rule("p1", 1, "returned_for_revision"), _rule("p1", 2, "returned_for_revision")],
            [("p1", 2)],
        ),
        (
            [_rule("p1", 1, "rejected"), _rule("p1", 1, "approved", ControlOutcome.REFUSED)],
            [("p1", 1)],
        ),
        (
            [
                _rule("p1", 1, "rejected"),
                _decide(),
                _rule("p2", 1, "approved"),
                _rule("p3", 1, "rejected"),
            ],
            [("p1", 1), ("p3", 1)],
        ),
    ],
    ids=[
        "a-rejection",
        "returned-then-approved",
        "revisions-spent",
        "a-refused-approval-approves-nothing",
        "in-the-order-ruled-and-the-approved-left-out",
    ],
)
def test_each_proposal_never_approved_is_shown_by_its_last_ruling(log, shown):
    """Bugs caught: an approved proposal's earlier return shown as if it still stood (the next
    proposal steered off a change that was built); a proposal whose revisions were spent left
    out, though it ended rejected (§9.5); a refused approval read as approving."""
    assert [
        (e.binding["proposal_id"], e.binding["version"]) for e in unapproved_rulings(log)
    ] == shown


def test_only_the_most_recent_are_shown():
    """Edge: a long campaign. Bug caught: every rejection it ever ruled riding every later
    proposal's prompt, the oldest ruled on an application long since changed."""
    log = [_rule(f"p{n}", 1, "rejected") for n in range(MOST_RECENT + 2)]

    shown = unapproved_rulings(log)

    assert [e.binding["proposal_id"] for e in shown] == [f"p{n}" for n in range(2, MOST_RECENT + 2)]


def test_a_ruling_on_an_earlier_application_says_so_and_its_run_stored_no_request():
    """Edge: the run stored no change request, and the ruling was made before a later increment
    was accepted. Bugs caught: the ruling dropped with the request, though the reason is what
    the proposer could not see before; or an old ruling shown as if made on today's
    application, which the change it rejected may since have joined."""
    entry = _rule("p1", 1, "rejected", reason="Tier 2 before\nTier 1.", tree="t-old")

    shown = unapproved_proposal(entry, None, current_tree="t-now")

    assert shown == {
        "proposal_id": "p1",
        "version": 1,
        "decision": "rejected",
        "reason": "Tier 2 before\nTier 1.",
        "ruled_on_current_application": False,
    }
    assert unapproved_lines([shown]) == (
        "- `p1` version 1, rejected, ruled on an earlier application. "
        "The supervisor's reason: Tier 2 before Tier 1."
    )


def _criterion(criterion_id, kind, surface, scenario=None):
    return SimpleNamespace(
        id=criterion_id,
        statement=f"{criterion_id} holds",
        surface_kind=SimpleNamespace(value=kind),
        surface=surface,
        scenario=scenario,
    )


_OXYGEN = {
    "named_assertion": "oxygen-text",
    "assertions": [
        {
            "id": "panel-shown",
            "observe": {"kind": "gui_state", "path": "Vitals", "state": "visible"},
        },
        {
            "id": "oxygen-text",
            "observe": {
                "kind": "gui_state",
                "path": "Vitals.Oxygen.Value",
                "state": "text",
                "context": "client",
            },
        },
    ],
}


def test_a_fresh_proposal_is_shown_what_each_unapproved_criterion_observed():
    """#3483: a returned version's scenario read the right instance, its revisions were spent
    on something else, and the fresh proposal read the wrong one again. Bugs caught: a criterion
    shown by its statement alone, which doesn't say where it looked; the first assertion shown
    in place of the named one; a criterion with no scenario given a reading it never made."""
    request = SimpleNamespace(
        prd_delta=[],
        criteria=[
            _criterion("S1", "scenario", "Vitals.Oxygen.Value", _OXYGEN),
            _criterion("P1", "package", "Shared"),
        ],
    )

    shown = unapproved_proposal(_rule("p1", 3, "returned_for_revision"), request, current_tree="t1")

    assert shown["criteria"] == [
        {
            "id": "S1",
            "statement": "S1 holds",
            "surface_kind": "scenario",
            "surface": "Vitals.Oxygen.Value",
            "named_assertion": "oxygen-text",
            "reads": _OXYGEN["assertions"][1]["observe"],
        },
        {"id": "P1", "statement": "P1 holds", "surface_kind": "package", "surface": "Shared"},
    ]
    assert unapproved_lines([shown]).splitlines()[1:] == [
        "  - its criterion S1: S1 holds",
        "    - on scenario `Vitals.Oxygen.Value`",
        "    - its named check `oxygen-text` read gui_state (context `client`, "
        "path `Vitals.Oxygen.Value`, state `text`)",
        "  - its criterion P1: P1 holds",
        "    - on package `Shared`",
    ]


@pytest.mark.parametrize(
    "scenario",
    [
        {"named_assertion": "gone", "assertions": _OXYGEN["assertions"]},
        {"named_assertion": "oxygen-text", "assertions": [{"id": "oxygen-text"}]},
        {"named_assertion": "oxygen-text"},
        "not a declaration",
    ],
    ids=[
        "names-none-it-holds",
        "an-assertion-with-no-observation",
        "no-assertions",
        "not-an-object",
    ],
)
def test_a_stored_scenario_that_names_no_reading_is_shown_without_one(scenario):
    """Edge: a request stored before the seam held scenarios to their shape, or one the seam
    refused. Bug caught: the launch of the next proposal failing on an old record."""
    request = SimpleNamespace(prd_delta=[], criteria=[_criterion("S1", "scenario", "X", scenario)])

    shown = unapproved_proposal(_rule("p1", 1, "rejected"), request, current_tree="t1")

    assert shown["criteria"] == [
        {"id": "S1", "statement": "S1 holds", "surface_kind": "scenario", "surface": "X"}
    ]
    assert unapproved_lines([shown]).splitlines()[1:] == [
        "  - its criterion S1: S1 holds",
        "    - on scenario `X`",
    ]
