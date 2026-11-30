"""A Campaign's first-pass figure, with contaminating lessons left out and named (#3297; the 2.10
plan's item 12; SIP-0110 §0.11 "The cases").

Entered at ``campaign_first_pass.main``, the command the certification's pre-registration names,
over a stand-in for the runtime API that answers with the routes' own shapes: the Campaign, its
ledger and the project's other Campaigns' ledgers, the lessons with their approvals, the
observations, and each proposal run's exposures.

The world: Campaign ``cmp_now`` proposes items A and B. An earlier Campaign, ``cmp_then``, holds
the cycles and runs a lesson can be drafted from or replay-checked on: item A (``cyc_a``,
``run_a``), item C (``cyc_c``, ``run_c``) and item D (``cyc_d``, ``run_d``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "dev"))

import campaign_first_pass  # noqa: E402

_THEN = [
    {"proposal_id": "p_a", "run_id": "run_a", "cycle_id": "cyc_a", "backlog_item": "A",
     "ruling": {"decision": "approved"}, "cycles": [{"cycle_id": "cyc_a_repair"}]},
    {"proposal_id": "p_c", "run_id": "run_c", "cycle_id": "cyc_c", "backlog_item": "C",
     "ruling": {"decision": "approved"}, "cycles": []},
    {"proposal_id": "p_d", "run_id": "run_d", "cycle_id": "cyc_d", "backlog_item": "D",
     "ruling": None, "cycles": []},
]  # fmt: skip


def _now(*, b_first="approved"):
    return [
        {"proposal_id": "p1", "run_id": "r1", "cycle_id": "c1", "backlog_item": "A",
         "ruling": {"decision": "approved"}, "cycles": []},
        {"proposal_id": "p2", "run_id": "r2", "cycle_id": "c2", "backlog_item": "B",
         "ruling": {"decision": b_first}, "cycles": []},
        # A revision of p2: never its first pass.
        {"proposal_id": "p2", "run_id": "r3", "cycle_id": "c2", "backlog_item": "B",
         "ruling": {"decision": "approved"}, "cycles": []},
    ]  # fmt: skip


def _lesson(cites, runs, revision="pat_x@1", approval="apr_x"):
    return {
        "revision_id": revision,
        "cited_observations": cites,
        "approvals": [{"approval_id": approval, "replay_check": {"reference": "r", "result": "ok",
                                                                "runs": runs}}],
    }  # fmt: skip


_OBSERVATIONS = [
    {"source_id": "obs_a", "cycle_id": "cyc_a_repair"},
    {"source_id": "obs_c", "cycle_id": "cyc_c"},
    {"source_id": "obs_lost", "cycle_id": None},
]


def _api(lessons, *, supplied_to=("r1",), ledger=None):
    """The runtime API's answers, by path."""
    exposure = [
        {"recalled": {"intervention": [{"revision_id": "pat_x@1", "approval_id": "apr_x"}]}}
    ]

    def get(path, params=None):
        params = params or {}
        answers = {
            "/api/v1/campaigns/cmp_now": {"campaign_id": "cmp_now", "project_id": "prj"},
            "/api/v1/campaigns/cmp_now/ledger": ledger if ledger is not None else _now(),
            "/api/v1/campaigns/cmp_then/ledger": _THEN,
            "/api/v1/campaigns": [{"campaign_id": "cmp_now"}, {"campaign_id": "cmp_then"}],
            "/api/v1/projects/prj/lessons": lessons,
            "/api/v1/projects/prj/observations": _OBSERVATIONS,
        }
        if path == "/api/v1/projects/prj/exposures":
            return exposure if params["run_id"] in supplied_to else []
        return answers[path]

    return get


def _record(capsys, lessons, **kw):
    code = campaign_first_pass.main(["cmp_now", "--json"], get=_api(lessons, **kw))
    return code, json.loads(capsys.readouterr().out)


def test_a_lesson_drafted_and_checked_on_other_items_counts(capsys):
    """Drafted from C, replay-checked on D: a proposal on A supplied with it is evidence. Bug
    caught: a clean lesson's proposal left out, so the figure shrinks for nothing."""
    code, record = _record(capsys, [_lesson(["obs_c"], ["run_d"])])

    assert code == 0
    assert record["first_pass"] == {"approved": 2, "n": 2}
    assert record["all_in"]["approved"] == 2 and record["all_in"]["n"] == 2
    assert record["left_out"] == []


@pytest.mark.parametrize(
    ("cites", "runs", "reasons"),
    [
        # Drafted from A through its repair cycle: the item's answer, on a proposal for A.
        (["obs_a"], ["run_d"], ["drafted_from_this_item"]),
        # The Spark lane's addition: checked on A, though drafted elsewhere.
        (["obs_c"], ["run_a"], ["replay_checked_on_this_item"]),
        (["obs_lost"], ["run_d"], ["drafted_from_unknown"]),
        (["obs_c"], [], ["replay_cases_unknown"]),
        # A run no ledger shows: unknown, never read as clean.
        (["obs_c"], ["run_elsewhere"], ["replay_cases_unknown"]),
        # Checked only on the item it was drafted from: no effect shown on another.
        (["obs_c"], ["run_c"], ["not_evaluated_apart"]),
    ],
)
def test_a_contaminating_lesson_leaves_its_proposal_out_by_name(capsys, cites, runs, reasons):
    """#3297. Bugs caught: a proposal handed its own item's answer counted as a first pass; an
    unknown read as clean; and the exclusion silent, so a reader can't see what moved the
    figure."""
    code, record = _record(capsys, [_lesson(cites, runs)])

    # p1 (item A, supplied the lesson) is left out; p2 (item B, supplied nothing) counts.
    assert code == 0
    assert record["first_pass"] == {"approved": 1, "n": 1}
    assert (record["all_in"]["approved"], record["all_in"]["n"]) == (2, 2)
    assert [(x["proposal_id"], x["backlog_item"], x["revision_id"], x["reason"])
            for x in record["left_out"]] == [("p1", "A", "pat_x@1", r) for r in reasons]  # fmt: skip


def test_a_lesson_no_lesson_record_shows_is_left_out_as_unknown(capsys):
    """Bug caught: an exposure naming an approval the lessons route doesn't hold counted clean."""
    code, record = _record(capsys, [])

    assert [x["reason"] for x in record["left_out"]] == [
        "drafted_from_unknown",
        "replay_cases_unknown",
    ]


def test_the_first_pass_is_the_first_ruled_version_only(capsys):
    """Bug caught: a proposal returned once and approved on revision counted as a first pass."""
    code, record = _record(
        capsys, [_lesson(["obs_c"], ["run_d"])], ledger=_now(b_first="returned_for_revision")
    )

    assert record["first_pass"] == {"approved": 1, "n": 2}
    assert record["all_in"] == {
        "approved": 1,
        "n": 2,
        "note": "every proposal, contaminated ones included: never the claim",
    }


def test_a_campaign_with_no_ruled_proposal_is_no_figure(capsys):
    """Bug caught: reading nothing printed as a figure of 0 of 0."""
    code = campaign_first_pass.main(["cmp_now"], get=_api([], ledger=[]))

    assert code == 2
    assert "no ruled proposal" in capsys.readouterr().err
