"""An approval accepts each coverage gap the proposal declares, by its id (SIP-0109 §24ek, #3335).

Entered at the increment gate's route, as a supervisor rules, on the campaign and run the
increment gate's route tests set up (``test_increment_gate_route``), its proposal submitted
declaring two gaps.

And the ids are read where a client reads its gate (§24fm, #3801): on the Campaign's own answer,
from the gate the live cycle reaches to the ruling that sends them back.
"""

from __future__ import annotations

import dataclasses
from unittest.mock import AsyncMock

import pytest

from squadops.api.routes.campaigns import campaigns_router
from squadops.campaigns.gate import INCREMENT_RULING_GATE
from squadops.campaigns.models import ControlOperation
from tests.unit.api.test_increment_gate_route import (
    BINDING,
    CID,
    _World,
    at_the_gate,
    campaign,
    record_the_proposal_run,
)
from tests.unit.cycles import test_increment_gate_wiring as wiring
from tests.unit.cycles.test_increment_gate_wiring import (  # noqa: F401 - the fixtures
    campaigns,
    executor,
)


@pytest.fixture
async def gapped() -> _World:
    w = _World()
    await w.campaigns.create_campaign(
        campaign(CID), actor="owner", actor_role="owner", reason="r", idempotency_key="create"
    )
    await at_the_gate(w, gaps=("G1", "G2"))
    return w


async def _rule_rows(w: _World):
    return [e for e in await w.campaigns.control_log(CID) if e.operation is ControlOperation.RULE]


@pytest.mark.parametrize(
    ("accepted", "says"),
    [
        ([], "leaves G1, G2 unaccepted"),
        (["G1"], "leaves G2 unaccepted"),
        (["G1", "G2", "G3"], "accepts G3, which the proposal doesn't declare"),
    ],
)
async def test_an_approval_that_doesnt_accept_each_declared_gap_is_refused(gapped, accepted, says):
    """Bugs caught: an approval that silently accepts what it never named, so a gap reads as
    ruled on when nobody read it; or one that accepts a gap the proposal never declared."""
    resp = gapped.rule(accepted_gaps=accepted)

    assert resp.status_code == 422, resp.text
    assert says in resp.text
    assert await _rule_rows(gapped) == []
    assert await gapped.gate_decisions() == []


async def test_an_approval_accepting_each_gap_by_id_records_them_on_its_row(gapped):
    """Bug caught: the acceptance not recorded, so the record can't say which gaps the ruler
    accepted once the proposal moves on."""
    resp = gapped.rule(accepted_gaps=["G2", "G1"])

    assert resp.status_code == 200, resp.text
    [row] = await _rule_rows(gapped)
    assert row.binding["accepted_gaps"] == ["G2", "G1"]


async def test_only_an_approval_accepts_gaps(gapped):
    """Bug caught: a return carrying accepted gaps, recorded as if they were ruled on."""
    resp = gapped.rule(
        decision="returned_for_revision",
        classification="unclassified",
        classification_rationale="r",
        accepted_gaps=["G1"],
    )

    assert resp.status_code == 422, resp.text
    assert "only an approval accepts coverage gaps" in resp.text


def test_the_submission_reads_the_gap_ids_the_stored_request_declares():
    """Bug caught: the submission carrying no gaps, so an approval that accepts none passes a
    proposal that declared some."""
    from squadops.campaigns.gate import gap_ids_from_change_request

    document = "kind: feature\ngaps:\n  - {id: G1, requirement: a, effect: e, why: w}\n"

    assert gap_ids_from_change_request(document) == ("G1",)
    assert gap_ids_from_change_request("kind: feature\n") == ()


def test_a_proposal_stored_before_gaps_reads_back_with_none():
    """The Postgres registry keeps the submitted proposal as JSON. Bug caught: a proposal stored
    before §24ek, with no gaps key, failing to read, which stops every Campaign in flight."""
    from adapters.cycles.postgres_campaign_registry import _proposal_arg, _row_to_proposal
    from squadops.campaigns.models import ProposalBinding, SubmittedProposal
    from tests.unit.api.test_increment_gate_route import BINDING

    stored = {"binding": BINDING, "cycle_id": "cyc_inc", "run_id": "run_prop"}
    with_gaps = SubmittedProposal(ProposalBinding(**BINDING), "c", "r", gaps=("G1",))

    assert _row_to_proposal(stored).gaps == ()
    assert _row_to_proposal(_proposal_arg(with_gaps)) == with_gaps


def _reading(w: _World, registry=None) -> _World:
    """``w`` with the Campaign's own routes beside the gate's, over ``registry`` when given."""
    if registry is not None:
        w.campaigns = w.client.app.state.campaign_registry = registry
    w.client.app.include_router(campaigns_router)
    return w


async def test_the_ids_a_cycle_submits_are_read_on_the_campaign_and_accepted_as_read(
    executor,  # noqa: F811
    campaigns,  # noqa: F811
    monkeypatch,
):
    """§24fm (#3801), entered at ``WorkloadGate.decide``, the seam the live cycle reaches its
    increment gate through, and read and ruled over HTTP as a client does. Bugs caught: the
    declared ids kept where only a YAML reader finds them, so a client's approval of a proposal
    that declares a gap is refused however it is sent; the Campaign answering before any
    proposal as if it held one; or a key added inside ``objective`` or ``policy``, which a
    client compares with the definition it launched."""
    from squadops.campaigns.change_request import (
        CoverageGap,
        content_hash,
        stored_change_request,
    )

    gapped = dataclasses.replace(
        wiring._REQUEST,
        gaps=(CoverageGap("G2", "r", "e", "w"), CoverageGap("G1", "r", "e", "w")),
    )
    gapped = dataclasses.replace(gapped, content_hash=content_hash(gapped))
    monkeypatch.setattr(
        executor._workload_gate,
        "_change_request_document",
        AsyncMock(return_value=stored_change_request(gapped)),
    )
    w = _reading(_World(), campaigns)
    await record_the_proposal_run(w, wiring.CID)

    before = w.client.get(f"/api/v1/campaigns/{wiring.CID}").json()
    await wiring._reach_the_gate(executor, wiring._cycle(wiring.CID))
    at_gate = w.client.get(f"/api/v1/campaigns/{wiring.CID}").json()
    submitted = at_gate["proposal"]
    ruled = w.client.post(
        f"/api/v1/projects/group_run/cycles/{submitted['cycle_id']}/runs/{submitted['run_id']}"
        f"/gates/{INCREMENT_RULING_GATE}",
        json={
            "decision": "approved",
            "notes": "each gap is one the vocabulary can't prove yet",
            "binding": submitted["binding"],
            "idempotency_key": "rule-1",
            "accepted_gaps": submitted["gaps"],
        },
    )

    assert (before["state"], before["proposal"]) == ("at_proposal", None)
    assert at_gate["state"] == "awaiting_ruling"
    assert submitted == {
        "binding": {
            "proposal_id": "prop_cap",
            "version": 1,
            "content_hash": gapped.content_hash,
            "baseline_tree": "sha-accepted",
        },
        "cycle_id": "cyc_inc",
        "run_id": "run_prop",
        "gaps": ["G2", "G1"],
    }
    assert (at_gate["objective"], at_gate["policy"]) == (before["objective"], before["policy"])
    assert ruled.status_code == 200, ruled.text
    [row] = [
        e for e in await campaigns.control_log(wiring.CID) if e.operation is ControlOperation.RULE
    ]
    assert row.binding["accepted_gaps"] == ["G2", "G1"]


async def test_a_proposal_that_declares_no_gap_answers_with_an_empty_list():
    """§24fm. Bug caught: a proposal with nothing to accept answered as no proposal, so a client
    can't tell "approve with no gaps" from "nothing is at the gate"; or its binding left out,
    which is what tells a client whose gaps it read."""
    w = _reading(_World())
    await w.campaigns.create_campaign(
        campaign(CID), actor="owner", actor_role="owner", reason="r", idempotency_key="create"
    )
    await at_the_gate(w)

    answer = w.client.get(f"/api/v1/campaigns/{CID}").json()

    assert answer["proposal"] == {
        "binding": BINDING,
        "cycle_id": "cyc_inc",
        "run_id": "run_prop",
        "gaps": [],
    }
