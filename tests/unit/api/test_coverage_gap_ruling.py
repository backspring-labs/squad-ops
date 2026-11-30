"""An approval accepts each coverage gap the proposal declares, by its id (SIP-0109 §24ek, #3335).

Entered at the increment gate's route, as a supervisor rules, on the campaign and run the
increment gate's route tests set up (``test_increment_gate_route``), its proposal submitted
declaring two gaps.
"""

from __future__ import annotations

import pytest

from squadops.campaigns.models import ControlOperation
from tests.unit.api.test_increment_gate_route import CID, _World, at_the_gate, campaign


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
