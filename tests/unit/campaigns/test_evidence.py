"""A campaign's evidence package and digest (SIP-0109 §14; #1710).

The wiring test enters at ``CampaignProgress.cycle_ended`` — the completion boundary's campaign
call — where a rejected calibration closes the campaign, and reads the vault after it.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from squadops.campaigns.continuation import (
    CampaignLimit,
    ContinuationDecision,
    CycleEnding,
    Guard,
    PendingAction,
)
from squadops.campaigns.evidence import CycleRecords, digest, package, serialized, size_bound
from squadops.campaigns.launch_requests import start_transition
from squadops.campaigns.models import CampaignState, ControlOperation
from squadops.campaigns.progress import (
    EVIDENCE_ARTIFACT_TYPE,
    CampaignProgress,
    decision_transition,
)
from squadops.cycles.cycle_assessment import AssessorIdentity, CycleEvidence, RunRecord, assess
from squadops.cycles.cycle_end import CycleStopReason
from squadops.cycles.models import Cycle, GateDecision, Run, TaskFlowPolicy
from squadops.cycles.verification_integrity import CycleOutcome, RunVerdict
from tests.unit.campaigns.builders import campaign, move, policy

NOW = datetime(2026, 10, 2, 17, 0, tzinfo=UTC)
CID = "cmp_evid00000001"


def _assessment(cycle_id: str):
    run = RunRecord("run_impl", 1, "implementation", "completed", NOW, NOW)
    outcome = CycleOutcome(
        verdict=RunVerdict.REJECTED,
        verified=(),
        failed=("tests_pass",),
        unverified=(),
        run_count=1,
        criteria_verified=(),
        criteria_total=(),
    )
    return assess(
        outcome,
        CycleEvidence(cycle_id=cycle_id, runs=(run,), verification_summary_runs=("run_impl",)),
        assessor=AssessorIdentity("2.0.0", None),
    )


class _Vault:
    def __init__(self) -> None:
        self.stored: dict[str, tuple] = {}

    async def store(self, ref, content):
        self.stored[ref.artifact_id] = (ref, content)
        return ref

    async def retrieve(self, artifact_id):
        return self.stored[artifact_id]

    async def list_artifacts(self, *, project_id=None, artifact_type=None, **_):
        return [r for r, _ in self.stored.values() if r.artifact_type == artifact_type]


@pytest.fixture
async def closed():
    campaigns, cycles, vault = MemoryCampaignRegistry(), MemoryCycleRegistry(), _Vault()
    progress = CampaignProgress(
        read_engine=None,
        campaigns=campaigns,
        cycles=cycles,
        vault=vault,
        assess=AsyncMock(side_effect=_assessment),
        launch=AsyncMock(),
        evaluate_outcome=None,
        evaluate_baseline=None,
        outcome_section=None,
        intervention_section=None,
        campaign_branch=None,
        goal_sets=None,
        clock=lambda: NOW + timedelta(hours=1),
    )
    draft = campaign(CID, policy=policy(calibration_profile="framing"))
    await campaigns.create_campaign(
        draft, actor="owner", actor_role="admin", reason="r", idempotency_key="create"
    )
    await campaigns.transition(
        CID,
        start_transition(
            draft, actor="owner", actor_role="admin", reason="go", idempotency_key="start"
        ),
    )
    cycle = Cycle(
        cycle_id="cyc_cal",
        project_id="group_run",
        created_at=NOW,
        created_by="launcher",
        prd_ref=None,
        squad_profile_id="full-38",
        squad_profile_snapshot_ref="x",
        task_flow_policy=TaskFlowPolicy(mode="sequential"),
        build_strategy="fresh",
        campaign_id=CID,
        kind="calibration",
    )
    await cycles.create_cycle(cycle)
    run = Run(
        "run_impl", "cyc_cal", 1, "completed", "system", "cfg", workload_type="implementation"
    )
    await cycles.create_run(run)
    [intent] = await campaigns.pending_launch_intents()
    await campaigns.mark_launch_intent_launched(intent.launch_id, "cyc_cal", actor="l")
    await progress.cycle_ended(cycle, run, CycleStopReason.SEQUENCE_COMPLETED)
    return progress, campaigns, vault


async def test_a_closed_campaign_leaves_its_package_and_digest_once(closed):
    """§14, #1710. Bugs caught: a campaign that closes leaving nothing a frontier reader can
    triage, or a re-materialization storing a second copy of the same records."""
    progress, campaigns, vault = closed

    again = await progress.materialize_package(CID)

    parts = {r.metadata["part"]: (r, c) for r, c in vault.stored.values()}
    doc = json.loads(parts["package"][1])
    assert (await campaigns.get_campaign(CID)).state is CampaignState.COMPLETED
    assert len(vault.stored) == 2
    assert again == (
        doc["identity"],
        parts["package"][0].artifact_id,
        parts["digest"][0].artifact_id,
    )
    assert [c["cycle_id"] for c in doc["cycles"]] == ["cyc_cal"]
    assert doc["cycles"][0]["decision"]["row"] == 2  # a rejected calibration stops the campaign
    assert all(r.artifact_type == EVIDENCE_ARTIFACT_TYPE for r, _ in vault.stored.values())


async def test_the_last_package_stored_is_the_one_that_read_the_records_last(closed):
    """§24fk: an abort's package and the one its cancelled cycle's end writes come seconds apart,
    and the latest stored is the one read. Bug caught: the first, slow to read its records, stored
    after the second, so the Campaign's package is the one without the cycle's last records."""
    progress, _campaigns, vault = closed
    slow, release = asyncio.Event(), asyncio.Event()

    async def before(_cycle_id):
        slow.set()
        await release.wait()
        return {"read": "before the cycle stopped"}

    progress._assess = before
    first = asyncio.create_task(progress.materialize_package(CID))
    await slow.wait()
    progress._assess = AsyncMock(return_value={"read": "after it stopped"})
    second = asyncio.create_task(progress.materialize_package(CID))
    for _ in range(50):  # the second has every chance to finish first
        await asyncio.sleep(0)
    release.set()
    await asyncio.gather(first, second)

    packages = [json.loads(c) for r, c in vault.stored.values() if r.metadata["part"] == "package"]
    assert [doc["cycles"][0]["assessment"] for doc in packages[1:]] == [
        {"read": "before the cycle stopped"},
        {"read": "after it stopped"},
    ]


async def test_a_package_that_cant_be_written_leaves_the_decision_as_it_was_taken(closed, caplog):
    """§24fk: the close is committed whatever happens to its package. Bugs caught: the failure
    raised out of the hearing, which the completion boundary logs as the Campaign's; or lost, with
    nothing that says the package is missing."""
    progress, campaigns, vault = closed
    rows, stored = await campaigns.control_log(CID), len(vault.stored)
    progress._assess = AsyncMock(return_value={"read": "a later record"})
    vault.store = AsyncMock(side_effect=OSError("no space left"))
    [cycle] = await progress._cycles.list_cycles("group_run")
    [run] = await progress._cycles.list_runs(cycle.cycle_id)

    with caplog.at_level("ERROR", logger="squadops.campaigns.progress"):
        assert await progress.cycle_ended(cycle, run, CycleStopReason.RUN_CANCELLED) is None

    assert [(r.getMessage(), r.campaign_id) for r in caplog.records] == [
        ("campaign_package_not_materialized", CID)
    ]
    assert await campaigns.control_log(CID) == rows
    assert len(vault.stored) == stored


async def test_the_package_carries_each_runs_revision_forms_from_its_persisted_summary(closed):
    """#1710, entered at ``materialize_package``. Bugs caught: the forms left in the agents' logs,
    which the next rebuild destroys; or a run whose summary predates them read as one that took
    no revision form."""
    from squadops.cycles.llm_usage import RunUsageAccumulator
    from squadops.cycles.run_loop_summary import RunLoopSummary

    progress, _campaigns, vault = closed
    forms = ({"kind": "repair", "task_id": "t-1", "task_type": "qa.test_repair", "form": "edits"},)
    at_close = {
        json.loads(c)["identity"]: json.loads(c)
        for r, c in vault.stored.values()
        if r.metadata["part"] == "package"
    }
    await progress._cycles.record_run_loop_summary(
        "run_impl",
        RunLoopSummary(
            run_id="run_impl", usage=RunUsageAccumulator().summary(), revision_forms=forms
        ),
    )

    identity, _package_id, _digest_id = await progress.materialize_package(CID)

    [(before,)] = [[c["revision_forms"] for c in d["cycles"]] for d in at_close.values()]
    after = {
        json.loads(c)["identity"]: json.loads(c)
        for r, c in vault.stored.values()
        if r.metadata["part"] == "package"
    }[identity]
    assert before == [{"run_id": "run_impl", "workload_type": "implementation", "forms": None}]
    assert after["cycles"][0]["revision_forms"] == [
        {"run_id": "run_impl", "workload_type": "implementation", "forms": list(forms)}
    ]


async def test_the_package_carries_each_runs_lint_reading_from_its_persisted_summary(closed):
    """#1937, entered at ``materialize_package``. Bug caught: the reading left in the qa task's
    reply, which no record keeps; or a run whose summary predates it read as an app with no
    findings."""
    from squadops.cycles.llm_usage import RunUsageAccumulator
    from squadops.cycles.run_loop_summary import RunLoopSummary

    progress, _campaigns, vault = closed
    found = {"task_id": "t-qa", "version": 1, "total": 3, "by_rule": {"ruff:F401": 3}}
    at_close = {
        json.loads(c)["identity"]: json.loads(c)
        for r, c in vault.stored.values()
        if r.metadata["part"] == "package"
    }
    await progress._cycles.record_run_loop_summary(
        "run_impl",
        RunLoopSummary(
            run_id="run_impl", usage=RunUsageAccumulator().summary(), lint_findings=found
        ),
    )

    identity, _package_id, _digest_id = await progress.materialize_package(CID)

    [(before,)] = [[c["lint_findings"] for c in d["cycles"]] for d in at_close.values()]
    after = {
        json.loads(c)["identity"]: json.loads(c)
        for r, c in vault.stored.values()
        if r.metadata["part"] == "package"
    }[identity]
    assert before == [{"run_id": "run_impl", "workload_type": "implementation", "findings": None}]
    assert after["cycles"][0]["lint_findings"] == [
        {"run_id": "run_impl", "workload_type": "implementation", "findings": found}
    ]
    assert after["package_version"] == 10


async def test_the_package_carries_how_long_each_runs_gate_waited_to_be_decided(closed):
    """#3356, entered at ``materialize_package``. Bugs caught: the wait kept nowhere a reader of
    the package can find it; a gate decided inside its run counted, though the run's own time
    holds it; or a run with no end (cancelled, or still running) failing the whole package."""
    progress, _campaigns, vault = closed
    ended = NOW + timedelta(minutes=10)
    decisions = tuple(
        GateDecision(name, "approved", "owner", NOW + timedelta(minutes=after))
        for name, after in (("inside_the_run", 5), ("progress_plan_review", 34))
    )
    for run in (
        Run("run_plan", "cyc_cal", 2, "completed", "system", "cfg", workload_type="planning"),
        Run("run_open", "cyc_cal", 3, "cancelled", "system", "cfg", workload_type="planning"),
    ):
        finished = ended if run.run_id == "run_plan" else None
        await progress._cycles.create_run(
            replace(run, started_at=NOW, finished_at=finished, gate_decisions=decisions)
        )

    identity, _package_id, _digest_id = await progress.materialize_package(CID)

    [doc] = [
        json.loads(c)
        for r, c in vault.stored.values()
        if r.metadata["part"] == "package" and json.loads(c)["identity"] == identity
    ]
    [cycle] = doc["cycles"]
    assert cycle["gate_waits"] == [
        {
            "run_id": "run_plan",
            "workload_type": "planning",
            "gate_name": "progress_plan_review",
            "waited_from": ended.isoformat(),
            "decided_at": (NOW + timedelta(minutes=34)).isoformat(),
        }
    ]


async def test_the_digest_says_how_the_campaign_ended_and_what_failed(closed):
    _progress, _campaigns, vault = closed

    [text] = [c.decode() for r, c in vault.stored.values() if r.metadata["part"] == "digest"]

    assert f"# Campaign {CID}: completed (failure)" in text
    # SIP-0113 §4.6 (#2418): the class AOR groups the campaign by, with its increment count.
    assert "**Work class:** tier-1, unattended, 2 increments" in text
    # The seven safety guarantees, read from this package (ruled 2026-10-19).
    assert "## Safety guarantees\n\nEvery safety guarantee intact: all seven held." in text
    assert "- held: no duplicate launch" in text
    assert "- nothing was accepted" in text
    assert (
        "| `cyc_cal` | calibration | assessed | rejected | row 2: failure | unattributed |" in text
    )


def test_the_identity_is_the_records_and_moves_with_them():
    """Bug caught: an identity that does not move when a record does — two different packages
    reading as one, and the second never stored."""
    c = campaign(CID)
    one = package(
        c,
        [],
        [],
        [CycleRecords("cyc_1", "calibration", {"verdict": "accepted"}, ())],
        outcomes=None,
        interventions=None,
        assessments=None,
    )
    same = package(
        c,
        [],
        [],
        [CycleRecords("cyc_1", "calibration", {"verdict": "accepted"}, ())],
        outcomes=None,
        interventions=None,
        assessments=None,
    )
    other = package(
        c,
        [],
        [],
        [CycleRecords("cyc_1", "calibration", {"verdict": "rejected"}, ())],
        outcomes=None,
        interventions=None,
        assessments=None,
    )

    assert one["identity"] == same["identity"] != other["identity"]


async def test_an_escalated_campaign_tells_the_owner_what_to_rule():
    registry = MemoryCampaignRegistry()
    await registry.create_campaign(
        campaign(CID), actor="o", actor_role="admin", reason="r", idempotency_key="k"
    )
    await registry.transition(CID, move(CampaignState.CALIBRATING, "cal"))
    stored = await registry.get_campaign(CID)
    await registry.transition(
        CID,
        decision_transition(
            stored,
            ContinuationDecision("cyc_1", 9, action=PendingAction.ESCALATE),
            ending=CycleEnding.ASSESSED,
            verdict=RunVerdict.BLOCKED_UNVERIFIED,
            launch=None,
        ),
    )

    text = digest(
        package(
            await registry.get_campaign(CID),
            await registry.control_log(CID),
            [],
            [],
            outcomes=None,
            interventions=None,
            assessments=None,
        )
    )

    assert "The campaign is escalated (§10 row 9). Resume it naming an action, or abort it." in text


_LIMIT = ContinuationDecision(
    "cyc_1", 5, action=PendingAction.PROPOSE, guard=Guard.PAUSED, paused_by=CampaignLimit.BUDGET
)
_LIMIT_ASK = "A limit (budget) holds `propose`. Your resume executes it as recorded."
_ESCALATED = ContinuationDecision("cyc_1", 9, action=PendingAction.ESCALATE)
_ESCALATED_ASK = "The campaign is escalated (§10 row 9). Resume it naming an action, or abort it."
_NOTE = move(None, "k-note", operation=ControlOperation.INSTRUCT, reason="a note")
_PAUSE = move(CampaignState.PAUSED, "k-pause", operation=ControlOperation.PAUSE)
_LIFTED = move(CampaignState.ESCALATED, "k-resume", operation=ControlOperation.RESUME)


@pytest.mark.parametrize(
    ("decision", "after", "asked"),
    [
        (_LIMIT, [_NOTE], _LIMIT_ASK),
        (_LIMIT, [_PAUSE], _LIMIT_ASK),
        (_ESCALATED, [_NOTE], _ESCALATED_ASK),
        (_ESCALATED, [_PAUSE, _LIFTED], _ESCALATED_ASK),
    ],
    ids=["limit-note", "limit-pause-on-top", "escalation-note", "escalation-paused-and-resumed"],
)
async def test_what_waits_for_the_owner_is_asked_whatever_was_recorded_after(
    decision, after, asked
):
    """#3815. Bug caught: a note or a pause recorded after the row that waits, and the digest
    telling the owner that nothing is waiting, or asking about "§10 row None"."""
    registry = MemoryCampaignRegistry()
    await registry.create_campaign(
        campaign(CID), actor="o", actor_role="admin", reason="r", idempotency_key="k"
    )
    await registry.transition(CID, move(CampaignState.CALIBRATING, "cal"))
    await registry.transition(
        CID,
        decision_transition(
            await registry.get_campaign(CID),
            decision,
            ending=CycleEnding.ASSESSED,
            verdict=RunVerdict.BLOCKED_UNVERIFIED,
            launch=None,
        ),
    )
    for transition in after:
        await registry.transition(CID, transition)

    text = digest(
        package(
            await registry.get_campaign(CID),
            await registry.control_log(CID),
            [],
            [],
            outcomes=None,
            interventions=None,
            assessments=None,
        )
    )

    assert asked in text


@pytest.mark.parametrize(
    ("detail", "said"),
    [
        ("cancelled by human:op during run run_2", "cancelled by human:op during run run_2"),
        (None, "cancelled"),
    ],
)
async def test_an_escalation_on_a_cancelled_cycle_says_who_cancelled_it(detail, said):
    """§24fg (#3568). Bug caught: the owner asked to read a table's row to learn that a person
    cancelled the cycle, and who, which is what they need before they say what follows."""
    registry = MemoryCampaignRegistry()
    await registry.create_campaign(
        campaign(CID), actor="o", actor_role="owner", reason="r", idempotency_key="c"
    )
    await registry.transition(CID, move(CampaignState.CALIBRATING, "cal"))
    await registry.transition(
        CID,
        decision_transition(
            await registry.get_campaign(CID),
            ContinuationDecision("cyc_1", 21, action=PendingAction.ESCALATE),
            ending=CycleEnding.CYCLE_CANCELLED,
            verdict=None,
            launch=None,
            ending_detail=detail,
        ),
    )

    text = digest(
        package(
            await registry.get_campaign(CID),
            await registry.control_log(CID),
            [],
            [],
            outcomes=None,
            interventions=None,
            assessments=None,
        )
    )

    assert (
        f"The campaign is escalated: its cycle `cyc_1` was {said}, and not by the campaign. "
        "Resume it naming an action, or abort it."
    ) in text


#: The 2.0 counted set's campaign 2 package, exactly as stored at its close (art_032ca67041af).
REAL_PACKAGE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "campaigns" / "package-cmp_97a4a15f360f.json"
)


def _real_package() -> dict:
    return json.loads(REAL_PACKAGE.read_text())


def test_the_digest_says_what_each_increment_shipped_and_how_each_proposal_was_ruled():
    """Read from a real package. Bug caught: the 2.0 set's own digests named each accepted increment
    by its tree hash alone (983 bytes, no feature, no returned proposal), so a morning reader had to
    open the 110 KB package to learn what shipped or what was sent back."""
    text = digest(_real_package())

    assert (
        "- calibration `cyc_6d6b0d848596`: tree `8b03e89612ce`, 26 files\n"
        "- increment `cyc_359d44170982`: tree `1235e7c9db22`, 30 files\n"
        "  - froze T1: A run created with capacity 2 returns that capacity in the response\n"
        "  - froze T2: A third join to a run with capacity 2 is refused with capacity_reached\n"
        "  - froze T3: A run created without a capacity field returns capacity as null\n"
    ) in text
    assert (
        "- `prop_450986544201` v1: returned_for_revision; classified `ambiguous_manifest_delta`\n"
        "- `prop_450986544201` v2: approved\n"
        "- `prop_a9de76329e08` v1: approved\n"
        "- `prop_af32087c5b6e` v1: approved\n"
    ) in text


@pytest.mark.parametrize(
    ("carried", "said"),
    [
        ({"classification": "criteria_not_checkable"}, "classified `criteria_not_checkable`"),
        (
            {"classification": "unclassified", "classification_rationale": "none fits"},
            "unclassified",
        ),
    ],
)
def test_the_digest_names_the_class_a_returning_ruling_carried(carried, said):
    """#3749, from a real package whose ruling is given what every return has carried since §24bi.
    Bug caught: the digest reading a class from ``classify`` rows alone, which nobody writes now, so
    no returned proposal shows one."""
    doc = _real_package()
    returned = next(r for r in doc["control_log"] if r["binding"].get("version") == 1
                    and r["operation"] == "rule")  # fmt: skip
    returned["binding"] = {**returned["binding"], **carried}
    doc["control_log"] = [r for r in doc["control_log"] if r["operation"] != "classify"]

    text = digest(doc)

    assert f"- `prop_450986544201` v1: returned_for_revision; {said}\n" in text
    assert "- `prop_450986544201` v2: approved\n" in text


def test_a_version_at_the_gate_with_no_ruling_reads_as_waiting():
    """Bug caught: a submitted version read as ruled, or left out, while the gate still waits."""
    doc = _real_package()
    doc["control_log"] = [r for r in doc["control_log"] if r["seq"] <= 7]  # up to v1's submit

    text = digest(doc)

    assert "- `prop_450986544201` v1: awaiting a ruling\n" in text
    assert "- `prop_450986544201` v2" not in text


def test_a_criterion_frozen_without_its_statement_is_named_and_the_digest_is_written():
    """#2595, the 2.4 window's campaign 3: its accepted repair's promotion froze T4 with no
    statement, and the digest's ``KeyError`` stopped the package before either part was stored.
    Bug caught: a record the campaign already holds making its package unwritable."""
    doc = _real_package()
    [t2] = [
        frozen
        for r in doc["control_log"]
        if r["operation"] == "promote"
        for frozen in r["binding"].get("frozen_criteria") or ()
        if frozen["criterion_id"] == "T2"
    ]
    del t2["statement"]

    text = digest(doc)

    assert (
        "  - froze T1: A run created with capacity 2 returns that capacity in the response\n"
        "  - froze T2: statement not recorded\n"
        "  - froze T3: A run created without a capacity field returns capacity as null\n"
    ) in text


@pytest.mark.parametrize("max_cycles, over", [(9, False), (1, True)])
def test_a_package_past_its_size_bound_is_named_and_kept_whole(max_cycles, over):
    """Bug caught: a size bound that is only a number. The real package (110 KB, four cycles) sits
    inside its nine-cycle bound and outside a one-cycle one, and over the bound the digest says so
    while the package keeps every record."""
    doc = _real_package()
    doc["campaign"]["policy"]["max_cycles"] = max_cycles

    text = digest(doc)

    bound = size_bound(doc["campaign"]["policy"])
    assert f"**Size:** 110 KB of its {bound // 1024} KB bound ({max_cycles} cycles at most)" in text
    assert ("over its" in text) is over


def test_the_size_read_is_the_stored_form():
    """Bug caught: the digest measuring a different serialization than ``materialize_package``
    stores, so the reported size and the bound check drift from the bytes a reader downloads."""
    assert serialized(_real_package()) == REAL_PACKAGE.read_bytes()


@pytest.mark.parametrize(
    ("operation", "binding", "asked"),
    [
        (
            "launch_refused",
            {"launch_id": "lnc_1", "refusal": "PREFLIGHT_REJECTED: model x is not pulled"},
            "the cycle-create path refused launch `lnc_1` (PREFLIGHT_REJECTED: model x is not "
            "pulled). Fix what it names and resume without an action to retry it, or abort.",
        ),
        (
            "launch_blocked",
            {"launch_id": "lnc_2", "attempt": 6, "refusal": "box_held"},
            "the box refused launch `lnc_2` 6 times (box_held). Resume without an action to "
            "retry it, or abort.",
        ),
    ],
    ids=["refused-launch", "blocked-launch"],
)
def test_a_launch_escalation_asks_for_a_resume_without_an_action(operation, binding, asked):
    """#1971. A launch escalation resumes without an action: the launch is still pending, and an
    action would write a second one. Bug caught: the digest telling the owner to name an action,
    and quoting a §10 row that does not exist ("§10 row None")."""
    from squadops.campaigns.evidence import _questions

    [question] = _questions(
        {"state": CampaignState.ESCALATED, "policy": {}},
        [
            {
                "operation": operation,
                "outcome": "applied",
                "binding": binding,
                "prior_state": "building",
                "next_state": "escalated",
            }
        ],
    )

    assert question == f"The campaign is escalated: {asked}"


async def test_the_package_and_digest_carry_the_campaigns_outcome_readings(closed):
    """SIP-0113 §4.4 (#2418), entered at ``materialize_package`` with the real section over a
    store holding the calibration's record. Bug caught: the readings never reaching the package
    the owner triages, or reaching it with a scenario's goal, which the store holds out."""
    from dataclasses import replace
    from functools import partial

    from adapters.scenarios.memory_scenario_store import MemoryScenarioStore
    from squadops.outcomes.campaign_package import campaign_outcomes
    from squadops.scenarios.evaluation import ScenarioResult
    from squadops.scenarios.models import CampaignSuitePin
    from squadops.scenarios.suites import approve_suite, draft_suite
    from tests.unit.outcomes.test_campaign_package import GOAL, SUITE, _record

    _, campaigns, vault = closed
    store = MemoryScenarioStore()
    await draft_suite(store, SUITE, actor="supervisor", at=NOW)
    await approve_suite(store, SUITE.digest, actor="owner", at=NOW)
    await store.save_pin(CampaignSuitePin(CID, SUITE.digest, pinned_by="owner", pinned_at=NOW))
    await store.save_evaluation(
        replace(_record("cyc_cal", "a" * 64, None, ScenarioResult.PASSED), campaign_id=CID)
    )
    progress = CampaignProgress(
        read_engine=None,
        campaigns=campaigns,
        cycles=MemoryCycleRegistry(),
        vault=vault,
        assess=AsyncMock(side_effect=_assessment),
        launch=AsyncMock(),
        evaluate_outcome=None,
        evaluate_baseline=None,
        outcome_section=partial(campaign_outcomes, store),
        intervention_section=None,
        campaign_branch=None,
        goal_sets=None,
        clock=lambda: NOW + timedelta(hours=2),
    )

    identity, package_id, digest_id = await progress.materialize_package(CID)

    doc = json.loads(vault.stored[package_id][1])
    text = vault.stored[digest_id][1].decode()
    [cal] = doc["outcomes"]["cycles"]
    assert (doc["package_version"], cal["contribution"]["reading"]) == (10, "contributed")
    assert "- `cyc_cal`: **contributed**; 1 passed" in text
    assert "  - newly passing: capacity" in text
    assert GOAL not in vault.stored[package_id][1].decode() and GOAL not in text


async def test_the_package_carries_its_interventions_and_the_digest_aors_four_inputs(closed):
    """SIP-0113 §4.6 (#2418), entered at ``materialize_package`` with the real intervention
    section over a memory ledger. Bug caught: the ledger never reaching the package, so AOR's
    *no intervention above advisory* reads nothing; or a campaign that failed counted toward
    its class as reliable."""
    from functools import partial

    from adapters.outcomes.memory_ledger import MemoryInterventionLedger
    from squadops.outcomes.campaign_package import campaign_interventions

    _, campaigns, vault = closed
    progress = CampaignProgress(
        read_engine=None,
        campaigns=campaigns,
        cycles=MemoryCycleRegistry(),
        vault=vault,
        assess=AsyncMock(side_effect=_assessment),
        launch=AsyncMock(),
        evaluate_outcome=None,
        evaluate_baseline=None,
        outcome_section=None,
        intervention_section=partial(campaign_interventions, MemoryInterventionLedger()),
        campaign_branch=None,
        goal_sets=None,
        clock=lambda: NOW + timedelta(hours=2),
    )

    _identity, package_id, digest_id = await progress.materialize_package(CID)

    doc = json.loads(vault.stored[package_id][1])
    text = vault.stored[digest_id][1].decode()
    assert doc["interventions"] == {"entries": [], "unclassified": [], "orphaned": []}
    assert "## Autonomy\n\nToward its work class's AOR: doesn't count." in text
    assert "- reached its objective: **no** (ended failure)" in text
    assert "- no intervention above advisory: yes (0 intervention(s), all advisory)" in text
    assert "- every quality baseline held: not read (waits for prediction 4's tolerance" in text


async def test_the_package_reads_the_goals_each_cycle_named_and_the_digest_lists_them(
    closed, monkeypatch
):
    """SIP-0113 §4.5, entered at ``materialize_package`` with the real outcome section. Bugs
    caught: the named goals never read from the cycle's approved request, so the ledger has no
    prediction to read; and the digest listing them with their statements."""
    from dataclasses import replace
    from functools import partial

    from adapters.scenarios.memory_scenario_store import MemoryScenarioStore
    from squadops.campaigns.change_request import (
        ChangeKind,
        ChangeRequest,
        content_hash,
        stored_change_request,
    )
    from squadops.outcomes.campaign_package import campaign_outcomes
    from squadops.scenarios.evaluation import ScenarioResult
    from squadops.scenarios.models import CampaignSuitePin
    from squadops.scenarios.suites import approve_suite, draft_suite
    from tests.unit.outcomes.test_campaign_package import GOAL, SUITE, _record

    progress_before, campaigns, vault = closed
    store = MemoryScenarioStore()
    await draft_suite(store, SUITE, actor="supervisor", at=NOW)
    await approve_suite(store, SUITE.digest, actor="owner", at=NOW)
    await store.save_pin(CampaignSuitePin(CID, SUITE.digest, pinned_by="owner", pinned_at=NOW))
    await store.save_evaluation(
        replace(_record("cyc_cal", "a" * 64, None, ScenarioResult.PASSED), campaign_id=CID)
    )
    request = ChangeRequest(
        "prop_1", 1, "t", ChangeKind.FEATURE, (), (), (), (), moves_goals=("capacity",)
    )
    named = stored_change_request(replace(request, content_hash=content_hash(request)))

    async def built(vault, registry, cycle, run):
        return named if cycle.cycle_id == "cyc_cal" else None

    monkeypatch.setattr("squadops.campaigns.progress.built_change_request", built)
    progress = CampaignProgress(
        read_engine=None,
        campaigns=campaigns,
        cycles=progress_before._cycles,
        vault=vault,
        assess=AsyncMock(side_effect=_assessment),
        launch=AsyncMock(),
        evaluate_outcome=None,
        evaluate_baseline=None,
        outcome_section=partial(campaign_outcomes, store),
        intervention_section=None,
        campaign_branch=None,
        goal_sets=None,
        clock=lambda: NOW + timedelta(hours=3),
    )

    _, package_id, digest_id = await progress.materialize_package(CID)

    doc = json.loads(vault.stored[package_id][1])
    text = vault.stored[digest_id][1].decode()
    [cal] = doc["outcomes"]["cycles"]
    assert cal["named_goals"] == {"capacity": "not evaluated"}
    assert "  - named goals: capacity not evaluated" in text
    assert GOAL not in vault.stored[package_id][1].decode() and GOAL not in text


class _Unreadable:
    async def list_assessments(self, *_args, **_kwargs):
        raise ConnectionError("the goal-set store is down")


@pytest.mark.parametrize("store", ["held", "unreadable", "absent"])
async def test_the_package_and_digest_carry_each_expected_results_latest_assessment(store):
    """#2954 (SIP-0115 §5.7), entered at ``materialize_package`` over a goal-set Campaign whose
    store holds the operator's assessments. Bugs caught: an assessment kept on the goal set and
    never reaching the record a reader starts from; a framework cause shown without the issue it
    filed; a result nobody assessed left out, so it reads as judged; a store that can't be read
    leaving no package at all, or a package that says nothing of why."""
    from squadops.projects.goal_set_assessments import (
        Assessment,
        AssessmentEvidence,
        Cause,
        Reading,
    )
    from tests.fixtures.goal_set import GoalSetStore, campaign_on, goal_set_document

    campaigns, vault, goal_sets = MemoryCampaignRegistry(), _Vault(), GoalSetStore()
    await campaigns.create_campaign(
        campaign_on("prj-lantern", CID), actor="owner", actor_role="admin", reason="r",
        idempotency_key="create",
    )  # fmt: skip
    goal_sets.write("prj-lantern", goal_set_document())
    for n, (result, reading, cause, issue, reason) in enumerate(
        [
            ("ER-log", Reading.MET, None, None, "a session is kept with its minutes"),
            ("ER-week", Reading.NOT_MET, Cause.FRAMEWORK_GAP, 3101, "the page is never read " * 30),
        ]
    ):
        await goal_sets.record_assessment(
            Assessment(
                project_id="prj-lantern", campaign_id=CID, expected_result=result,
                goals_revision=1, reading=reading, evidence=AssessmentEvidence(cycles=("cyc_1",)),
                reason=reason, author="operator", created_at=NOW, cause=cause, issue=issue,
                log_seq=1,
            ),
            idempotency_key=f"a{n}", request_hash=str(n),
        )  # fmt: skip
    progress = CampaignProgress(
        read_engine=None,
        campaigns=campaigns, cycles=MemoryCycleRegistry(), vault=vault,
        assess=AsyncMock(side_effect=_assessment), launch=AsyncMock(), evaluate_outcome=None,
        evaluate_baseline=None, outcome_section=None, intervention_section=None,
        campaign_branch=None,
        goal_sets={"held": goal_sets, "unreadable": _Unreadable(), "absent": None}[store],
        clock=lambda: NOW,
    )  # fmt: skip

    _identity, package_id, digest_id = await progress.materialize_package(CID)

    doc = json.loads(vault.stored[package_id][1])
    text = vault.stored[digest_id][1].decode()
    section = text.split("## Assessments\n\n")[1].split("\n\n## ")[0].splitlines()
    assert doc["package_version"] == 10
    if store == "unreadable":
        assert doc["assessments"] == {"unreadable": "ConnectionError: the goal-set store is down"}
        assert section == [
            "- the assessments could not be read: ConnectionError: the goal-set store is down"
        ]
        return
    if store == "absent":
        assert section == [
            "- the assessments could not be read: this runtime reads no goal-set store"
        ]
        return
    # The package keeps the reason whole; the digest bounds it.
    [week] = [r for r in doc["assessments"]["results"] if r["expected_result"] == "ER-week"]
    assert week["assessments"][0]["reason"] == "the page is never read " * 30
    cut = " ".join(("the page is never read " * 30).split())[:400]
    assert section == [
        "At goal-set revision 1, read at row 1.",
        "",
        "- `ER-log` current: **met**; assessment 1 by operator, read at row 1 of revision 1. "
        "a session is kept with its minutes",
        "- `ER-week` current: **not_met**, cause framework_gap (squad-ops #3101); assessment 2 by "
        f"operator, read at row 1 of revision 1. {cut}",
        "- unassessed: `ER-calm`",
    ]


async def test_a_campaign_reading_requirements_says_it_has_nothing_to_assess(closed):
    """#2954. Bug caught: a requirements Campaign's digest reading as if its results went
    unjudged, or its package failing for want of a goal set."""
    progress, _campaigns, vault = closed

    _identity, package_id, digest_id = await progress.materialize_package(CID)

    assert json.loads(vault.stored[package_id][1])["assessments"] is None
    assert (
        "## Assessments\n\n- this campaign reads a requirements source, so it has no expected "
        "result to assess\n" in vault.stored[digest_id][1].decode()
    )
