"""SIP-0109 step 1 against real Postgres (#1799): migrations 1600 and 1610, the campaign registry
and exactly-once launch.

The unit tests run the memory twins. Only a real database proves what step 1 claims: a control
operation commits atomically with its state change, a refusal's row survives the refusal, a
restart reads the state from the log, and a crash or a race on either side of cycle creation
leaves exactly one cycle per launch intent (SIP-0109 §18 step 1, criteria 1 and 12c).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import pytest
import pytest_asyncio

from adapters.cycles import postgres_campaign_registry
from adapters.cycles.postgres_campaign_registry import PostgresCampaignRegistry
from adapters.cycles.postgres_cycle_registry import PostgresCycleRegistry
from adapters.persistence.pool import create_pool
from adapters.persistence.transient import TransientRetry
from squadops.campaigns.branch_rebase import RebasedHead, rebase_transition
from squadops.campaigns.campaign_branch import BranchBase, CampaignHead
from squadops.campaigns.gate import ruling_transition, submission
from squadops.campaigns.goal_delegation import goal_delegation
from squadops.campaigns.launcher import CampaignLauncher
from squadops.campaigns.models import (
    AcceptedTree,
    CampaignOutcome,
    CampaignState,
    CampaignTransition,
    ControlOperation,
    ControlOperationRefused,
    ControlOutcome,
    CycleKind,
    LaunchIntentState,
    LaunchRequest,
    ProposalBinding,
    RefusalReason,
    SubmittedProposal,
)
from squadops.cycles.models import GateDecisionValue
from squadops.projects.models import Rebased
from tests.integration.at_once import at_once
from tests.integration.conftest import integration_postgres_dsn
from tests.unit.campaigns.builders import campaign, cycle_for, move, policy, quiet_box
from tests.unit.campaigns.pause_contract import (
    a_hold_laid_after_the_judgement_refuses,
    a_move_after_the_judgement_refuses,
)

#: #1976: one try, so a test sees the registry's own behaviour, never a retry.
ONE_TRY = TransientRetry(attempts=1, backoff_seconds=0.0)

pytestmark = [pytest.mark.docker, pytest.mark.domain_orchestration]

POSTGRES_URL = integration_postgres_dsn()  # #1099: never the deployment DB

asyncpg = pytest.importorskip("asyncpg")

S = CampaignState
CID = "cmp_it0000000001"
PROJECT = "campaign_it"


def _pg_available() -> bool:
    import socket

    url = urlparse(POSTGRES_URL)
    try:
        with socket.create_connection((url.hostname or "localhost", url.port or 5432), timeout=2):
            return True
    except OSError:
        return False


if not _pg_available():
    pytest.skip("Postgres not reachable at the integration DSN", allow_module_level=True)


@pytest_asyncio.fixture
async def pool():
    from squadops.api.runtime.migrations import apply_migrations

    pool = await create_pool(POSTGRES_URL, min_size=1, max_size=6)
    await apply_migrations(pool, Path(__file__).parents[3] / "infra" / "migrations")
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE TABLE campaign_launch_intents, campaign_control_log, campaigns, "
            "box_lease_log, box_deploy_hold_log, box_engineering_session_log CASCADE"
        )
        await conn.execute("DELETE FROM cycle_registry WHERE project_id = $1", PROJECT)
    yield pool
    await pool.close()


@pytest_asyncio.fixture
async def campaigns(pool):
    reg = PostgresCampaignRegistry(pool=pool)
    await reg.create_campaign(
        campaign(CID, project_id=PROJECT),
        actor="owner",
        actor_role="owner",
        reason="r",
        idempotency_key="create-1",
    )
    await reg.transition(CID, move(S.CALIBRATING, "k-cal"))
    return reg


def _launching(key: str):
    return move(S.AT_PROPOSAL, key, launch=LaunchRequest(CycleKind.INCREMENT, {"p": 1}))


async def _build(intent):
    await asyncio.sleep(0)
    return cycle_for(intent, project_id=PROJECT)


async def _cycle_rows(pool, launch_id: str) -> list:
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT cycle_id, campaign_id, kind FROM cycle_registry WHERE source_launch_id = $1",
            launch_id,
        )


async def test_a_restart_reads_the_campaign_its_log_and_its_intent_back(campaigns):
    """§12a: on restart the state is the log's last committed transition. A second registry on
    a second pool is the restart."""
    decided = await campaigns.transition(CID, _launching("k-decide"))

    fresh_pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    try:
        restarted = PostgresCampaignRegistry(pool=fresh_pool)
        stored = await restarted.get_campaign(CID)
        log = await restarted.control_log(CID)
        intent = await restarted.get_launch_intent(decided.intent.launch_id)
    finally:
        await fresh_pool.close()

    assert stored == decided.campaign
    assert stored.state is S.AT_PROPOSAL is log[-1].next_state
    assert log[-1] == decided.entry
    assert intent == decided.intent
    assert [e.seq for e in log] == [1, 2, 3]


async def test_the_definition_file_is_stored_on_the_creation_row_and_a_retry_replays(pool):
    """#1954, through the real registry: the creation row's binding carries the file, read back,
    and a retry with the same file replays while one with another file is refused."""
    from squadops.campaigns.models import CampaignDefinition, CampaignExistsError

    reg = PostgresCampaignRegistry(pool=pool)
    made = campaign("cmp_definition01", project_id=PROJECT)
    sent = CampaignDefinition("examples/03_group_run/campaigns/set-1.yaml", "d" * 64)

    async def create(definition):
        return await reg.create_campaign(
            made,
            actor="owner",
            actor_role="admin",
            reason="r",
            idempotency_key="create-def",
            definition=definition,
        )

    await create(sent)
    replay = await create(sent)
    with pytest.raises(CampaignExistsError):
        await create(CampaignDefinition(sent.path, "e" * 64))

    [created] = await reg.control_log("cmp_definition01")
    assert replay.replayed
    assert CampaignDefinition.from_binding(created.binding) == sent


async def test_a_refused_launch_is_stored_and_escalates(campaigns):
    """#1971, migration 1695: the control log's CHECK list admits ``launch_refused``. Bug caught:
    the operation added in Python but not in the schema, so the first refusal on a deploy fails
    its own row and the campaign stalls exactly as before."""
    from squadops.campaigns.launch_blocking import refused_launch

    decided = await campaigns.transition(CID, _launching("k-decide"))
    stored = await campaigns.get_campaign(CID)
    log = await campaigns.control_log(CID)

    result = await campaigns.transition(
        CID,
        refused_launch(stored, log, decided.intent, "PREFLIGHT_REJECTED: no model", actor="l"),
    )

    assert result.campaign.state is S.ESCALATED
    assert (await campaigns.control_log(CID))[-1].binding["refusal"] == (
        "PREFLIGHT_REJECTED: no model"
    )


async def test_a_promoted_tree_survives_a_restart_and_is_stored_whole(campaigns, pool):
    """§12a. Bug caught: the accepted columns left out of the transition's UPDATE, so the tree
    reads ``None`` after a restart; or half a tree stored."""
    tree = AcceptedTree("sha-cal", "cyc_cal000000001")
    await campaigns.transition(
        CID, move(S.CALIBRATING, "k-promote", operation=ControlOperation.PROMOTE, accepted=tree)
    )
    await campaigns.transition(CID, move(S.AT_PROPOSAL, "k-prop"))

    fresh_pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    try:
        stored = await PostgresCampaignRegistry(pool=fresh_pool).get_campaign(CID)
    finally:
        await fresh_pool.close()

    assert stored.accepted == tree
    async with pool.acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE campaigns SET accepted_cycle_id = NULL WHERE campaign_id = $1", CID
            )


async def test_a_calibration_records_tree_survives_a_restart_naming_only_its_record(
    campaigns, pool
):
    """§24cc, migration 1697. Bugs caught: the record's id left out of the UPDATE, so the tree
    reads as a cycle's (or not at all) after a restart; or a CHECK that lets a row name both a
    cycle and a record, or 1630's both-or-neither CHECK left standing, which refuses the record's
    promotion at the database while the memory twin accepts it."""
    tree = AcceptedTree("sha-rec", calibration_record_id="calrec_0123456789ab")
    await campaigns.transition(
        CID, move(S.CALIBRATING, "k-promote", operation=ControlOperation.PROMOTE, accepted=tree)
    )

    fresh_pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    try:
        stored = await PostgresCampaignRegistry(pool=fresh_pool).get_campaign(CID)
    finally:
        await fresh_pool.close()

    assert stored.accepted == tree
    async with pool.acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE campaigns SET accepted_cycle_id = 'cyc_cal000000001' "
                "WHERE campaign_id = $1",
                CID,
            )


@pytest.mark.parametrize(
    "corruption",
    [
        "accepted_commit = 'HEAD'",
        "accepted_identity = NULL, accepted_cycle_id = NULL, accepted_calibration_record_id = NULL",
    ],
    ids=["not-a-commit", "a-commit-with-no-tree"],
)
async def test_a_campaign_branchs_head_survives_a_restart_beside_its_identity(
    campaigns, pool, corruption
):
    """§24bv point 2, migration 1698. Bugs caught: the commit left out of the UPDATE (or read
    back from the wrong column), so after a restart the accepted tree reads as a sample
    application's, with no head, and every repository-backed increment's promotion is refused;
    or a CHECK that lets a commit stand malformed or with no tree to be the head of."""
    record_tree = AcceptedTree(
        "sha-rec", calibration_record_id="calrec_0123456789ab", commit="a" * 40
    )
    increment_tree = AcceptedTree("sha-inc", "cyc_inc000000001", commit="b" * 40)
    await campaigns.transition(
        CID,
        move(S.CALIBRATING, "k-promote", operation=ControlOperation.PROMOTE, accepted=record_tree),
    )
    await campaigns.transition(
        CID,
        move(
            S.CALIBRATING,
            "k-promote-2",
            operation=ControlOperation.PROMOTE,
            accepted=increment_tree,
        ),
    )

    fresh_pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    try:
        stored = await PostgresCampaignRegistry(pool=fresh_pool).get_campaign(CID)
    finally:
        await fresh_pool.close()

    assert stored.accepted == increment_tree
    async with pool.acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(f"UPDATE campaigns SET {corruption} WHERE campaign_id = $1", CID)


async def test_a_submitted_proposal_and_a_stale_rulings_refusal_are_stored(campaigns):
    """§9.2 on the database: the submission's proposal survives a restart, and the refusal
    values 1640 adds are accepted by the control log's CHECK. Bug caught: a migration whose list
    omits the new value, so every stale ruling fails at the database instead of being recorded."""
    binding = ProposalBinding("prop_1", 1, "hash-v1", "sha-cal")
    await campaigns.transition(
        CID,
        move(
            S.CALIBRATING,
            "k-promote",
            operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-cal", "cyc_cal000000001"),
        ),
    )
    await campaigns.transition(CID, move(S.AT_PROPOSAL, "k-prop"))
    await campaigns.transition(
        CID, submission(S.AT_PROPOSAL, SubmittedProposal(binding, "cyc_inc", "run_p1"))
    )
    stale = ProposalBinding("prop_1", 1, "hash-edited", "sha-cal")
    with pytest.raises(ControlOperationRefused):
        await campaigns.transition(
            CID,
            ruling_transition(
                GateDecisionValue.APPROVED,
                stale,
                run_id="run_p1",
                actor="operator",
                actor_role="campaign-supervisor",
                reason="r",
                idempotency_key="k-rule",
            ),
        )

    fresh_pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    try:
        restarted = PostgresCampaignRegistry(pool=fresh_pool)
        stored = await restarted.get_campaign(CID)
        log = await restarted.control_log(CID)
    finally:
        await fresh_pool.close()

    assert stored.proposal == SubmittedProposal(binding, "cyc_inc", "run_p1")
    assert stored.state is S.AWAITING_RULING
    assert (log[-2].operation, log[-1].refusal) == (
        ControlOperation.SUBMIT,
        RefusalReason.STALE_BINDING,
    )


async def test_a_hold_laid_after_a_resume_was_judged_refuses_it(campaigns):
    await a_hold_laid_after_the_judgement_refuses(campaigns, CID)


async def test_a_move_after_a_resume_was_judged_refuses_it(campaigns):
    await a_move_after_the_judgement_refuses(campaigns, CID)


async def test_a_refusal_row_survives_the_refusal(campaigns):
    """Bug caught: the refusal raised inside the transaction, rolling its own row back."""
    await campaigns.transition(CID, _launching("k-decide"))
    with pytest.raises(ControlOperationRefused):
        await campaigns.transition(CID, move(S.AT_PROPOSAL, "k-decide", reason="other"))

    log = await campaigns.control_log(CID)
    assert (log[-1].outcome, log[-1].refusal) == (
        ControlOutcome.REFUSED,
        RefusalReason.CONFLICTING_IDEMPOTENCY_KEY,
    )


async def test_a_refused_resume_persists_moves_nothing_and_leaves_its_key_free(pool, campaigns):
    """§24da on Postgres, against migration 2002: ``refuse`` writes the row the route's refusal
    names, the state stays, and a later resume with the same key applies. Bugs caught: the CHECK
    list missing ``resume_not_delegated``, so the refusal itself fails and nothing is recorded; a
    refusal moving the state; a refused key read as used, so the answer the owner's resume made
    legal is refused as a conflict (a plan gate's answer retries on one key)."""
    await campaigns.transition(CID, move(S.ESCALATED, "k-escalate"))
    binding = {
        "delegated": False, "class": None, "move": "repair", "escalation": {"seq": 3},
        "definition_hash": "h", "why": "undeclared",
    }  # fmt: skip
    refused = move(
        S.ESCALATED, "k-operator", operation=ControlOperation.RESUME, actor="operator",
        actor_role="campaign-supervisor", expected_state=S.ESCALATED, binding=binding,
    )  # fmt: skip

    entry = await campaigns.refuse(CID, refused, RefusalReason.RESUME_NOT_DELEGATED)

    restarted = PostgresCampaignRegistry(pool=pool)
    assert (await restarted.get_campaign(CID)).state is S.ESCALATED
    *_, row = await restarted.control_log(CID)
    assert (row.entry_id, row.outcome, row.refusal) == (
        entry.entry_id, ControlOutcome.REFUSED, RefusalReason.RESUME_NOT_DELEGATED,
    )  # fmt: skip
    assert (row.operation, row.actor, row.binding) == (ControlOperation.RESUME, "operator", binding)

    applied = await restarted.transition(
        CID,
        move(
            S.CALIBRATING, "k-operator", operation=ControlOperation.RESUME, actor="owner",
            actor_role="admin", expected_state=S.ESCALATED,
        ),
    )  # fmt: skip

    assert applied.entry.outcome is ControlOutcome.APPLIED
    assert (await restarted.get_campaign(CID)).state is S.CALIBRATING


async def test_a_held_project_holds_its_live_campaigns_transitions_and_not_their_reads(
    pool, campaigns
):
    """SIP-0115 §5.5a on Postgres: the row lock ``transitions_held`` takes is the one a transition
    waits on. Bugs caught: a hold that a transition on another connection walks past, so a split's
    guard goes stale before its write; a hold that blocks reads, so the guard deadlocks on the
    view it reads inside it."""
    async with campaigns.transitions_held(PROJECT):
        moving = asyncio.create_task(
            PostgresCampaignRegistry(pool=pool).transition(CID, _launching("k-held"))
        )
        await asyncio.sleep(0.3)
        assert not moving.done()
        assert (await campaigns.get_campaign(CID)).state is S.CALIBRATING
        assert len(await campaigns.control_log(CID)) == 2

    result = await asyncio.wait_for(moving, timeout=5)

    assert result.entry.outcome is ControlOutcome.APPLIED


async def test_a_failure_inside_the_transaction_leaves_no_partial_write(campaigns, monkeypatch):
    """§13: the state change, its row and its intent commit together or not at all. The intent's
    insert fails after the row and the state are written; nothing of the three may remain."""

    def broken(intent):
        raise RuntimeError("injected: the intent insert fails")

    monkeypatch.setattr(postgres_campaign_registry, "_intent_args", broken)
    with pytest.raises(RuntimeError, match="injected"):
        await campaigns.transition(CID, _launching("k-decide"))

    assert (await campaigns.get_campaign(CID)).state is S.CALIBRATING
    assert [e.seq for e in await campaigns.control_log(CID)] == [1, 2]
    assert await campaigns.pending_launch_intents() == []


async def test_the_control_log_refuses_a_rewrite(campaigns, pool):
    async with pool.acquire() as conn:
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("UPDATE campaign_control_log SET reason = 'rewritten'")
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute("DELETE FROM campaign_control_log")


async def test_one_key_from_two_connections_applies_once(campaigns, monkeypatch):
    """Two callers racing one ruling: the campaign's row lock serializes them, and the second
    replays the first's row.

    The race is forced: each caller waits, after taking the campaign, for the other to arrive.
    Under the row lock the second cannot arrive until the first has committed, so the first's
    wait times out and it proceeds alone. Without the lock both arrive, both read no applied
    row for the key, and both write one.
    """
    take_campaign = postgres_campaign_registry._locked_campaign
    arrivals: list[str] = []
    both_in = asyncio.Event()

    async def rendezvous(conn, campaign_id):
        taken = await take_campaign(conn, campaign_id)
        arrivals.append(campaign_id)
        if len(arrivals) == 2:
            both_in.set()
        try:
            await asyncio.wait_for(both_in.wait(), timeout=0.5)
        except TimeoutError:
            pass
        return taken

    monkeypatch.setattr(postgres_campaign_registry, "_locked_campaign", rendezvous)
    first, second = await asyncio.gather(
        campaigns.transition(CID, _launching("k-race")),
        campaigns.transition(CID, _launching("k-race")),
    )
    assert {first.replayed, second.replayed} == {False, True}
    assert first.entry == second.entry
    assert len(await campaigns.pending_launch_intents()) == 1


async def test_two_launchers_on_their_own_connections_create_one_cycle(campaigns, pool):
    """Criterion 12c: the unique source_launch_id decides the race between real connections."""
    decided = await campaigns.transition(CID, _launching("k-decide"))
    other_pool = await create_pool(POSTGRES_URL, min_size=1, max_size=2)
    try:
        launchers = [
            CampaignLauncher(
                campaigns,
                PostgresCycleRegistry(pool=pool, retry=ONE_TRY),
                _build,
                actor="l1",
                box_verdict=quiet_box,
            ),
            CampaignLauncher(
                PostgresCampaignRegistry(pool=other_pool),
                PostgresCycleRegistry(pool=other_pool, retry=ONE_TRY),
                _build,
                actor="l2",
                box_verdict=quiet_box,
            ),
        ]
        results = await asyncio.gather(*(launcher.drain() for launcher in launchers))
    finally:
        await other_pool.close()

    rows = await _cycle_rows(pool, decided.intent.launch_id)
    assert len(rows) == 1
    assert (rows[0]["campaign_id"], rows[0]["kind"]) == (CID, "increment")
    assert {r.cycle_id for batch in results for r in batch} == {rows[0]["cycle_id"]}
    intent = await campaigns.get_launch_intent(decided.intent.launch_id)
    assert (intent.state, intent.cycle_id) == (LaunchIntentState.LAUNCHED, rows[0]["cycle_id"])


class _CrashAfterCreate(PostgresCycleRegistry):
    crashed = False

    async def create_cycle_for_launch(self, cycle, launch_id):
        stored = await super().create_cycle_for_launch(cycle, launch_id)
        if not self.crashed:
            self.crashed = True
            raise RuntimeError("injected: crash after the cycle is created")
        return stored


async def test_a_crash_after_creation_is_found_by_the_next_drain(campaigns, pool):
    decided = await campaigns.transition(CID, _launching("k-decide"))
    cycles = _CrashAfterCreate(pool=pool, retry=ONE_TRY)

    with pytest.raises(RuntimeError, match="injected"):
        await CampaignLauncher(campaigns, cycles, _build, actor="l1", box_verdict=quiet_box).drain()
    [first] = await _cycle_rows(pool, decided.intent.launch_id)

    [launched] = await CampaignLauncher(
        campaigns, cycles, _build, actor="l1", box_verdict=quiet_box
    ).drain()

    assert [r["cycle_id"] for r in await _cycle_rows(pool, decided.intent.launch_id)] == [
        first["cycle_id"]
    ]
    assert launched.cycle_id == first["cycle_id"] and not launched.created


async def test_a_cycle_no_campaign_launched_is_stored_as_before(pool):
    """§19: a cycle without a campaign gains only null columns."""
    cycles = PostgresCycleRegistry(pool=pool, retry=ONE_TRY)
    plain = cycle_for(
        type("I", (), {"campaign_id": None, "cycle_kind": CycleKind.INCREMENT})(),
        project_id=PROJECT,
    )
    plain = type(plain)(**{**plain.__dict__, "kind": None})
    await cycles.create_cycle(plain)

    stored = await cycles.get_cycle(plain.cycle_id)
    async with pool.acquire() as conn:
        launch = await conn.fetchval(
            "SELECT source_launch_id FROM cycle_registry WHERE cycle_id = $1", plain.cycle_id
        )
    assert (stored.campaign_id, stored.kind, launch) == (None, None, None)
    assert stored == plain


async def test_no_launch_is_drained_after_an_abort(campaigns):
    await campaigns.transition(CID, _launching("k-decide"))
    await campaigns.transition(
        CID,
        move(
            S.COMPLETED,
            "k-abort",
            operation=ControlOperation.ABORT,
            outcome=CampaignOutcome.ABORTED,
        ),
    )
    assert await campaigns.pending_launch_intents() == []


async def test_a_campaigns_launch_intents_read_back_in_order_in_any_state(campaigns, pool):
    """An abort reads these to cancel what the campaign launched (§12a)."""
    first = await campaigns.transition(CID, _launching("k-1"))
    await CampaignLauncher(
        campaigns,
        PostgresCycleRegistry(pool=pool, retry=ONE_TRY),
        _build,
        actor="l1",
        box_verdict=quiet_box,
    ).drain()
    await campaigns.transition(CID, move(S.AWAITING_RULING, "k-2"))
    await campaigns.transition(
        CID, move(S.AT_PROPOSAL, "k-3", launch=LaunchRequest(CycleKind.INCREMENT))
    )

    intents = await campaigns.launch_intents(CID)

    assert [(i.launch_id == first.intent.launch_id, i.state) for i in intents] == [
        (True, LaunchIntentState.LAUNCHED),
        (False, LaunchIntentState.PENDING),
    ]


async def test_a_ruling_overdue_row_is_stored_and_the_gate_is_listed_by_state(campaigns):
    """§9.2, §9.5 on the database (§24ae): the sweep reads the campaigns waiting on a ruling,
    and writes the bound's row. Bugs caught: a migration whose CHECK omits ``ruling_overdue``, so
    every overdue gate fails at the database; a listing that misses a campaign in the state, or
    returns one that is not."""
    from datetime import timedelta

    from squadops.campaigns.gate import gate_opened_at, ruling_overdue_transitions

    binding = ProposalBinding("prop_1", 1, "hash-v1", "sha-cal")
    await campaigns.transition(
        CID,
        move(
            S.CALIBRATING,
            "k-promote",
            operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-cal", "cyc_cal000000001"),
        ),
    )
    await campaigns.transition(CID, move(S.AT_PROPOSAL, "k-prop"))
    await campaigns.transition(
        CID, submission(S.AT_PROPOSAL, SubmittedProposal(binding, "cyc_inc", "run_p1"))
    )

    [waiting] = await campaigns.campaigns_in_state(S.AWAITING_RULING)
    log = await campaigns.control_log(CID)
    [row] = ruling_overdue_transitions(
        waiting, log, gate_opened_at(log) + timedelta(seconds=waiting.policy.ruling_bound_s)
    )
    result = await campaigns.transition(CID, row)

    assert (result.entry.operation, result.entry.binding["bound_s"]) == (
        ControlOperation.RULING_OVERDUE,
        waiting.policy.ruling_bound_s,
    )
    assert [c.campaign_id for c in await campaigns.campaigns_in_state(S.AWAITING_RULING)] == [CID]
    assert await campaigns.campaigns_in_state(S.BUILDING) == []


# --- the engine kept to one Campaign (SIP-0109 §24fv; #3541, migration 2307) -----------------------


async def test_the_campaigns_that_have_the_engine_are_read_from_their_last_readings(
    campaigns, pool
):
    """``read_as_held`` asked of the table, and ``has_the_engine`` of the rows as they come back. Bugs caught: the operation missing from the log's
    CHECK list; an earlier reading read as the last; a completed Campaign left out, so nobody gives
    its engine back, or read as having it still; and the new field written for a Campaign that doesn't ask, which the revision
    before it can't read."""
    from squadops.campaigns.engine_reservation import ReadingAt, Served, has_the_engine, reading
    from squadops.campaigns.models import CampaignOutcome

    await campaigns.create_campaign(
        campaign("cmp_counted", policy=policy(engine_reserved=True)),
        actor="o", actor_role="o", reason="r", idempotency_key="c",
    )  # fmt: skip

    async def read(at, held):
        log = await campaigns.control_log("cmp_counted")
        await campaigns.transition(
            "cmp_counted",
            reading(at, log, Served(1, 0, 0, 0, 5), held=held, asked=0, actor="launcher"),
        )
        return has_the_engine(await campaigns.control_log("cmp_counted")), [
            c.campaign_id for c in await campaigns.campaigns_read_as_having_the_engine()
        ]

    await campaigns.transition("cmp_counted", move(S.CALIBRATING, "k-cal"))
    assert await read(ReadingAt.LAUNCH, True) == (True, ["cmp_counted"])
    assert await read(ReadingAt.GIVEN_BACK, False) == (False, [])
    assert await read(ReadingAt.TAKEN_BACK, True) == (True, ["cmp_counted"])
    await campaigns.transition(
        "cmp_counted", move(S.COMPLETED, "k-end", outcome=CampaignOutcome.SUCCESS)
    )
    assert [c.state for c in await campaigns.campaigns_read_as_having_the_engine()] == [S.COMPLETED]
    assert not has_the_engine(await campaigns.control_log("cmp_counted"))
    assert await read(ReadingAt.GIVEN_BACK, False) == (False, [])

    found = await campaigns.campaigns_in_state(
        S.COMPLETED, (await campaigns.get_campaign(CID)).state
    )
    assert {c.campaign_id for c in found} == {CID, "cmp_counted"}
    asks = await pool.fetch(
        "SELECT campaign_id, policy ? 'engine_reserved' AS named FROM campaigns"
    )
    assert {r["campaign_id"]: r["named"] for r in asks} == {CID: False, "cmp_counted": True}


# --- the box lease (SIP-0109 §9.3; #1802, migration 1690) -----------------------------------------


def _lease_change(op, held_by: str, key: str):
    from squadops.campaigns.models import CampaignTransition, ControlOperation

    binding = {"held_by": held_by}
    if op is ControlOperation.LEASE_ACQUIRE:
        binding["expires_in_s"] = 900
    return CampaignTransition(
        operation=op,
        actor=held_by,
        actor_role="campaign-supervisor",
        reason="the increment gate",
        idempotency_key=key,
        next_state=None,
        binding=binding,
    )


_LEASE_TABLES = "campaigns, campaign_control_log, box_lease, box_lease_log, box_deploy_hold_log"


async def _two_at_the_gate(pool) -> PostgresCampaignRegistry:
    reg = PostgresCampaignRegistry(pool=pool)
    for cid in ("cmp_lease0000001", "cmp_lease0000002"):
        await reg.create_campaign(
            campaign(cid, project_id=PROJECT),
            actor="o",
            actor_role="o",
            reason="r",
            idempotency_key=cid,
        )
        for i, state in enumerate((S.CALIBRATING, S.AT_PROPOSAL, S.AWAITING_RULING)):
            await reg.transition(cid, move(state, f"{cid}-{i}"))
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO box_lease (box_id, holder, held_by, acquired_at) "
            "VALUES ('box', 'squad', 'squadops', now()) ON CONFLICT (box_id) DO NOTHING"
        )
    return reg


async def test_two_supervisors_racing_for_the_box_leave_exactly_one_holding_it(pool):
    """Bug caught: two acquires that both read a free box and both commit, so two supervisors
    each believe they hold it. The lease's row lock serializes them: one applies, the other is
    refused as box_held and recorded."""
    from squadops.campaigns.models import ControlOperation, ControlOperationRefused

    reg = await _two_at_the_gate(pool)
    other = PostgresCampaignRegistry(pool=pool)
    _, refused = await at_once(
        pool,
        _LEASE_TABLES,
        reg.change_box_lease(
            "cmp_lease0000001",
            _lease_change(ControlOperation.LEASE_ACQUIRE, "operator-a", "a"),
            runs_in_flight=(),
        ),
        other.change_box_lease(
            "cmp_lease0000002",
            _lease_change(ControlOperation.LEASE_ACQUIRE, "operator-b", "b"),
            runs_in_flight=(),
        ),
    )

    assert isinstance(refused, ControlOperationRefused)
    assert str(refused.entry.refusal) == "box_held"
    lease = await reg.box_lease()
    assert (lease.held_by, lease.campaign_id) == ("operator-a", "cmp_lease0000001")


async def test_the_holder_gives_the_box_back_and_the_lease_reads_back_as_the_squads(pool):
    """Bug caught: a release that records its row but leaves the stored lease as it was."""
    from squadops.campaigns.box import LeaseHolder
    from squadops.campaigns.models import ControlOperation

    reg = await _two_at_the_gate(pool)
    await reg.change_box_lease(
        "cmp_lease0000001",
        _lease_change(ControlOperation.LEASE_ACQUIRE, "operator", "a"),
        runs_in_flight=(),
    )
    await reg.change_box_lease(
        "cmp_lease0000001",
        _lease_change(ControlOperation.LEASE_RELEASE, "operator", "r"),
        runs_in_flight=(),
    )
    lease = await PostgresCampaignRegistry(pool=pool).box_lease()
    assert (lease.holder, lease.held_by, lease.expires_at) == (LeaseHolder.SQUAD, "squadops", None)


# --- the operator's lease, outside every campaign (SIP-0109 §24dw; #2287, migration 2005) -------


def _operator_change(op: str, actor: str, key: str, *, reason: str = "local model session"):
    from squadops.campaigns.box import OperatorLeaseChange, OperatorLeaseOperation

    operation = OperatorLeaseOperation(op)
    return OperatorLeaseChange(
        operation=operation,
        actor=actor,
        actor_role="admin",
        reason=reason,
        idempotency_key=key,
        expires_in_s=1800 if operation is OperatorLeaseOperation.ACQUIRE else None,
    )


async def _squad_holds(pool) -> PostgresCampaignRegistry:
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO box_lease (box_id, holder, held_by, acquired_at) "
            "VALUES ('box', 'squad', 'squadops', now()) ON CONFLICT (box_id) DO NOTHING"
        )
    return PostgresCampaignRegistry(pool=pool)


async def test_two_operators_racing_for_the_box_leave_one_holding_it_and_both_rows_kept(pool):
    """Bugs caught: two acquires that both read a free box and both commit; a refused acquire
    leaving no row; the operator's lease refused by 2005's constraints (an expiry with no
    campaign), so every acquire fails at the database with the memory twin green."""
    from squadops.campaigns.box import LeaseHolder, OperatorLeaseRefused

    reg = await _squad_holds(pool)
    _, refused = await at_once(
        pool,
        _LEASE_TABLES,
        reg.change_operator_lease(_operator_change("acquire", "ada", "a"), runs_in_flight=()),
        PostgresCampaignRegistry(pool=pool).change_operator_lease(
            _operator_change("acquire", "grace", "g"), runs_in_flight=()
        ),
    )

    assert isinstance(refused, OperatorLeaseRefused)
    assert str(refused.entry.refusal) == "box_held"
    lease = await reg.box_lease()
    assert (lease.holder, lease.held_by, lease.campaign_id) == (LeaseHolder.OPERATOR, "ada", None)
    log = await reg.operator_lease_log()
    assert [(e.seq, e.actor, e.outcome.value) for e in log] == [
        (2, "grace", "refused"),
        (1, "ada", "applied"),
    ]


async def test_a_live_campaign_refuses_the_operator_and_a_release_returns_the_box(pool):
    """Bugs caught: the campaigns read outside the lease's transaction, or not at all, so the
    operator takes the box beside a calibrating campaign; a retry under the same key acting
    twice; a key reused for another change taken as a retry; a release that records its row and
    leaves the lease as it was."""
    from squadops.campaigns.box import LeaseHolder, OperatorLeaseRefused

    reg = await _squad_holds(pool)
    await reg.create_campaign(
        campaign(CID, project_id=PROJECT), actor="o", actor_role="o", reason="r",
        idempotency_key="c",
    )  # fmt: skip
    await reg.transition(CID, move(S.CALIBRATING, "cal"))

    with pytest.raises(OperatorLeaseRefused) as live:
        await reg.change_operator_lease(_operator_change("acquire", "ada", "a1"), runs_in_flight=())
    await reg.transition(CID, move(S.PAUSED, "pause"))
    taken = await reg.change_operator_lease(
        _operator_change("acquire", "ada", "a2"), runs_in_flight=()
    )
    again = await reg.change_operator_lease(
        _operator_change("acquire", "ada", "a2"), runs_in_flight=()
    )
    with pytest.raises(OperatorLeaseRefused) as reused:
        await reg.change_operator_lease(
            _operator_change("acquire", "ada", "a2", reason="another"), runs_in_flight=()
        )
    await reg.change_operator_lease(_operator_change("release", "ada", "r1"), runs_in_flight=())

    assert (str(live.value.entry.refusal), live.value.entry.reasons) == (
        "campaign_live", (f"campaign {CID} is calibrating",)
    )  # fmt: skip
    assert (taken.replayed, again.replayed, again.entry.seq) == (False, True, taken.entry.seq)
    assert str(reused.value.entry.refusal) == "conflicting_idempotency_key"
    lease = await PostgresCampaignRegistry(pool=pool).box_lease()
    assert (lease.holder, lease.held_by, lease.expires_at) == (LeaseHolder.SQUAD, "squadops", None)
    assert [(e.operation.value, e.outcome.value) for e in await reg.operator_lease_log()] == [
        ("release", "applied"),
        ("acquire", "applied"),
        ("acquire", "refused"),
    ]


# --- a deploy's hold (SIP-0109 §24fu; #3532, migration 2306) -------------------------------------

OVERDUE = datetime(2999, 1, 1, tzinfo=UTC)


def _hold(op: str, deploy_id: str, key: str, *, supersedes: str | None = None, since=None):
    from squadops.campaigns.deploy_hold import DeployHoldChange, DeployHoldOperation

    return DeployHoldChange(
        operation=DeployHoldOperation(op),
        deploy_id=deploy_id,
        actor="svc",
        actor_role="deploy-service",
        reason="a deploy",
        idempotency_key=key,
        overdue_at=OVERDUE if op == "acquire" else None,
        supersedes=supersedes,
        held_since=since,
    )


@pytest.mark.parametrize("rival", ["another deploy", "the operator"])
async def test_a_deploy_racing_another_for_the_box_leaves_one_holding_it(pool, rival):
    """Bugs caught: two acquires that both read a free box and both commit, so a deploy goes on under
    an operator's inference or beside another deploy; a refused one leaving no row; and the hold
    refused by the table's own constraints (no expiry, no campaign) with the memory twin green."""
    from squadops.campaigns.box import LeaseHolder

    reg = await _squad_holds(pool)
    other = PostgresCampaignRegistry(pool=pool)
    second = (
        other.change_deploy_hold(_hold("acquire", "deploy-8", "b"), runs_in_flight=())
        if rival == "another deploy"
        else other.change_operator_lease(_operator_change("acquire", "ada", "b"), runs_in_flight=())
    )

    taken, refused = await at_once(
        pool,
        _LEASE_TABLES,
        reg.change_deploy_hold(_hold("acquire", "deploy-7", "a"), runs_in_flight=()),
        second,
    )

    assert (str(refused.entry.refusal), refused.entry.outcome.value) == ("box_held", "refused")
    lease = await reg.box_lease()
    assert lease == taken.lease
    assert (lease.holder, lease.deploy_id, lease.overdue_at, lease.expires_at) == (
        LeaseHolder.DEPLOY, "deploy-7", OVERDUE, None
    )  # fmt: skip
    rows = [(e.seq, e.deploy_id, e.outcome.value) for e in await reg.deploy_hold_log()]
    operators = [(e.seq, e.actor, e.outcome.value) for e in await reg.operator_lease_log()]
    if rival == "another deploy":
        assert (rows, operators) == (
            [(2, "deploy-8", "refused"), (1, "deploy-7", "applied")], []
        )  # fmt: skip
    else:
        assert (rows, operators) == ([(1, "deploy-7", "applied")], [(1, "ada", "refused")])


async def test_one_request_sent_twice_at_once_is_one_change(pool):
    """Bug caught: the key read before the lease's lock, so a retry that overlaps its first send
    writes a second row, or fails at the key's constraint."""
    reg = await _squad_holds(pool)
    change = _hold("acquire", "deploy-7", "a")

    first, again = await at_once(
        pool,
        _LEASE_TABLES,
        reg.change_deploy_hold(change, runs_in_flight=()),
        PostgresCampaignRegistry(pool=pool).change_deploy_hold(change, runs_in_flight=()),
    )

    assert (first.replayed, again.replayed, again.entry) == (False, True, first.entry)
    assert await reg.deploy_hold_log() == [first.entry]


@pytest.mark.parametrize("found_by", ["the first", "the second"])
async def test_two_requests_confirming_one_hold_at_once_get_one_answer(pool, found_by):
    """Bugs caught: a hold given back by one request and confirmed by the other, so a deploy goes on
    without the box; one confirmed for one request and given back under it by the other; the box still
    the deploy's after its refusal was recorded; and an acquisition whose time comes back from the
    database as another, so its own confirm is refused (the outside review of #3840)."""
    from squadops.campaigns.box import LeaseHolder
    from squadops.campaigns.deploy_hold import DeployHoldRefused

    reg = await _squad_holds(pool)
    acquire = _hold("acquire", "deploy-7", "a")
    taken = await reg.change_deploy_hold(acquire, runs_in_flight=())
    since = taken.lease.acquired_at
    runs = {"the first": (("run_1",), ()), "the second": ((), ("run_1",))}[found_by]

    first, second = await at_once(
        pool,
        _LEASE_TABLES,
        reg.change_deploy_hold(
            _hold("confirm", "deploy-7", "a:confirm", since=since), runs_in_flight=runs[0]
        ),
        PostgresCampaignRegistry(pool=pool).change_deploy_hold(
            _hold("confirm", "deploy-7", "b:confirm", since=since), runs_in_flight=runs[1]
        ),
    )

    afresh = PostgresCampaignRegistry(pool=pool)
    lease = await afresh.box_lease()
    if found_by == "the second":
        assert first.lease == second.lease == lease
        assert (lease.deploy_id, lease.acquired_at) == ("deploy-7", since)
        assert lease.confirmed_at is not None
        assert (await afresh.change_deploy_hold(acquire, runs_in_flight=())).lease == lease
        return
    assert (first.entry.reasons, str(second.entry.refusal)) == (("run run_1",), "not_hold_holder")
    assert lease.holder is LeaseHolder.SQUAD
    with pytest.raises(DeployHoldRefused) as retried:
        await afresh.change_deploy_hold(
            _hold("confirm", "deploy-7", "a:confirm", since=since), runs_in_flight=()
        )
    assert retried.value.entry == first.entry
    assert await afresh.deploy_hold_log() == [second.entry, first.entry, taken.entry]


async def test_a_confirm_sent_again_is_success_only_while_the_hold_is_the_boxs(pool):
    """Bugs caught: a confirm answered from its row after the box was given back (#3848), and one
    refused while the hold stands, because its time comes back from the database as another."""
    from squadops.campaigns.deploy_hold import DeployHoldRefused

    reg = await _squad_holds(pool)
    taken = await reg.change_deploy_hold(_hold("acquire", "deploy-7", "a"), runs_in_flight=())
    confirm = _hold("confirm", "deploy-7", "a:confirm", since=taken.lease.acquired_at)
    first = await reg.change_deploy_hold(confirm, runs_in_flight=())
    again = await reg.change_deploy_hold(confirm, runs_in_flight=("run_waiting",))
    given = await reg.change_deploy_hold(_hold("release", "deploy-7", "r"), runs_in_flight=())

    with pytest.raises(DeployHoldRefused) as late:
        await reg.change_deploy_hold(confirm, runs_in_flight=())

    assert (again.replayed, again.entry, again.lease) == (True, first.entry, first.lease)
    assert (late.value.entry.seq, str(late.value.entry.refusal), late.value.entry.reasons) == (
        0, "not_hold_holder", ("the squad holds the box",)
    )  # fmt: skip
    assert await reg.box_lease() == given.lease
    assert await reg.deploy_hold_log() == [given.entry, first.entry, taken.entry]


async def test_a_paused_campaign_refuses_a_deploy_and_a_rollback_takes_its_hold_over(pool):
    """Bugs caught: the campaigns read with the operator's list of quiet states; a refusal whose
    reasons don't come back from the database as they were written; a rollback refused by a campaign
    it can't finish; and a release that records its row and leaves the lease as it was."""
    from squadops.campaigns.box import BoxLease, LeaseHolder
    from squadops.campaigns.deploy_hold import DeployHoldRefused

    reg = await _squad_holds(pool)
    for key, cid in (("c1", CID), ("c2", "cmp_draft000001")):
        await reg.create_campaign(
            campaign(cid, project_id=PROJECT), actor="o", actor_role="o", reason="r",
            idempotency_key=key,
        )  # fmt: skip
    await reg.transition(CID, move(S.CALIBRATING, "cal"))
    await reg.transition(CID, move(S.PAUSED, "pause"))
    with pytest.raises(DeployHoldRefused) as live:
        await reg.change_deploy_hold(_hold("acquire", "deploy-7", "a1"), runs_in_flight=())
    with pytest.raises(DeployHoldRefused) as live_again:
        await reg.change_deploy_hold(_hold("acquire", "deploy-7", "a1"), runs_in_flight=())

    # The deploy service's own write, when it finds the runtime down (SIP-0119 §3.5).
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE box_lease SET holder = 'deploy', held_by = 'svc', campaign_id = NULL, "
            "expires_at = NULL, acquired_at = now(), deploy_id = 'deploy-7', overdue_at = $1",
            OVERDUE,
        )
    taken = await reg.change_deploy_hold(
        _hold("acquire", "rollback-8", "a2", supersedes="deploy-7"), runs_in_flight=("run_1",)
    )
    given = await reg.change_deploy_hold(_hold("release", "rollback-8", "r1"), runs_in_flight=())

    assert (str(live.value.entry.refusal), live.value.entry.reasons) == (
        "campaign_live", (f"campaign {CID} is paused",)
    )  # fmt: skip
    assert live_again.value.entry == live.value.entry
    assert (taken.lease.deploy_id, taken.entry.supersedes) == ("rollback-8", "deploy-7")
    lease = await PostgresCampaignRegistry(pool=pool).box_lease()
    assert lease == given.lease == BoxLease(LeaseHolder.SQUAD, "squadops", lease.acquired_at)
    assert await reg.deploy_hold_log() == [given.entry, taken.entry, live.value.entry]


@pytest.mark.parametrize(
    "row",
    [
        "'deploy', NULL, NULL, now(), NULL",
        "'deploy', NULL, NULL, NULL, 'deploy-7'",
        "'deploy', NULL, now(), now(), 'deploy-7'",
        "'deploy', 'cmp_a', NULL, now(), 'deploy-7'",
        "'operator', NULL, now(), now(), 'deploy-7'",
        "'operator', NULL, NULL, NULL, NULL",
        "'squad', NULL, NULL, NULL, 'deploy-7'",
    ],
    ids=[
        "a hold that names no deploy",
        "a hold that is never overdue",
        "a hold that expires",
        "a hold in a campaign",
        "an operator's lease naming a deploy",
        "an operator's lease with no expiry",
        "the squad's naming a deploy",
    ],
)
async def test_the_table_refuses_a_lease_no_reader_can_read(pool, row):
    """Bug caught: a row the deploy service wrote wrongly with the runtime down (SIP-0119 §3.5),
    accepted here and raised on by every reader, so the runtime comes up unable to read who holds the
    box."""
    await _squad_holds(pool)
    async with pool.acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE box_lease SET (holder, campaign_id, expires_at, overdue_at, deploy_id) = "
                f"({row}), held_by = 'svc'"
            )


# --- an engineering session (SIP-0109 §24fx; #3913, migration 2007) -------------------------------

_SESSIONS = "box_engineering_session_log"


def _session(op: str, session_id: str, key: str, *, ends_at: datetime | None = None):
    from squadops.campaigns.engineering_session import (
        EngineeringSessionChange,
        EngineeringSessionOperation,
    )

    opening = op == "open"
    return EngineeringSessionChange(
        operation=EngineeringSessionOperation(op), session_id=session_id, actor="host",
        actor_role="engineering-host", reason="a try", idempotency_key=key,
        holder="a builder" if opening else None, ends_at=(ends_at or OVERDUE) if opening else None,
    )  # fmt: skip


def _launch_verdict(pool):
    """What the launcher asks first, over a registry of its own."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from squadops.campaigns.box_reading import BoxReader

    return BoxReader(
        campaigns=PostgresCampaignRegistry(pool=pool), engines={}, cycle_registry=None,
        deploy_registry=SimpleNamespace(latest=AsyncMock(return_value=None)),
    ).verdict  # fmt: skip


async def _a_counted_campaign(reg) -> None:
    await reg.create_campaign(
        campaign(CID, project_id=PROJECT, policy=policy(engine_reserved=True)),
        actor="o", actor_role="o", reason="r", idempotency_key="c",
    )  # fmt: skip


async def test_a_launch_that_comes_while_a_session_opens_finds_it(pool):
    """The open has read that no counted Campaign is live, and its row isn't committed. Then one goes on
    and launches. Bug caught: the launch's reading without the lock, which finds no session, so the
    Campaign launches beside the one that is being let in."""
    reg = await _squad_holds(pool)
    await _a_counted_campaign(reg)
    ask = _launch_verdict(pool)

    async def goes_on_and_launches():
        await reg.transition(CID, move(S.CALIBRATING, "go"))
        return await ask(CID)

    opened, verdict = await at_once(
        pool,
        _SESSIONS,
        PostgresCampaignRegistry(pool=pool).change_engineering_session(
            _session("open", "ses-1", "o1")
        ),
        goes_on_and_launches(),
    )

    assert opened.session.session_id == "ses-1"
    assert str(verdict.refusal) == "engineering_session_open"
    assert verdict.reasons[0].startswith("the engineering session ses-1 is open: a builder has it")


async def test_a_session_that_opens_while_a_launch_reads_finds_its_campaign(pool):
    """A launch's reading has the lock, and the open waits for it. The Campaign is committed meanwhile.
    Bug caught: the open reading the Campaigns before it has the lock, which finds none live, so the
    session is let in beside the one that launches next."""
    from squadops.campaigns.engineering_session import EngineeringSessionRefused

    reg = await _squad_holds(pool)
    await _a_counted_campaign(reg)

    found, refused, _ = await at_once(
        pool,
        _SESSIONS,
        reg.engineering_session(),
        PostgresCampaignRegistry(pool=pool).change_engineering_session(
            _session("open", "ses-1", "o1")
        ),
        reg.transition(CID, move(S.CALIBRATING, "go")),
        readable=False,
    )

    assert found is None
    assert isinstance(refused, EngineeringSessionRefused), refused
    assert (str(refused.entry.refusal), refused.entry.reasons) == (
        "reserved_campaign_live",
        (f"campaign {CID} is calibrating and asks for the engine to itself",),
    )
    assert (await _launch_verdict(pool)(CID)).allowed
    assert await reg.engineering_session_log() == [refused.entry]


async def test_two_sessions_that_open_at_once_leave_one_open(pool):
    """Bugs caught: two opens that both read none open and both commit, so two machines have the box's
    spare memory; and a refused one leaving no row."""
    reg = await _squad_holds(pool)

    opened, refused = await at_once(
        pool,
        _SESSIONS,
        reg.change_engineering_session(_session("open", "ses-1", "o1")),
        PostgresCampaignRegistry(pool=pool).change_engineering_session(
            _session("open", "ses-2", "o2")
        ),
    )

    assert str(refused.entry.refusal) == "session_open"
    assert await reg.engineering_session() == opened.session
    assert await reg.engineering_session_log() == [refused.entry, opened.entry]


async def test_a_session_reads_back_as_it_was_written_until_its_end(pool, monkeypatch):
    """Bugs caught: a time that comes back from the database as another, so the host's retry is refused
    as another request; a session read from a refused row, or as open past its end; one opened twice; and
    a deploy's hold that the memory twin alone reads."""
    from datetime import timedelta

    from squadops.campaigns.engineering_session import EngineeringSessionRefused

    reg = await _squad_holds(pool)
    ends_at = datetime.now(UTC) + timedelta(hours=3)
    first = _session("open", "ses-1", "o1", ends_at=ends_at)

    async def refused(change) -> str:
        with pytest.raises(EngineeringSessionRefused) as told:
            await reg.change_engineering_session(change)
        return str(told.value.entry.refusal)

    opened = await reg.change_engineering_session(first)
    again = await reg.change_engineering_session(first)
    another = await refused(_session("open", "ses-2", "o2", ends_at=ends_at))
    still = await PostgresCampaignRegistry(pool=pool).engineering_session()
    monkeypatch.setattr(postgres_campaign_registry, "_now", lambda: ends_at)
    over = await reg.engineering_session()
    anew = await refused(_session("open", "ses-1", "o3"))
    returned = await reg.change_engineering_session(_session("close", "ses-1", "c1"))
    await reg.change_deploy_hold(_hold("acquire", "deploy-7", "a"), runs_in_flight=())
    under_a_deploy = await refused(_session("open", "ses-3", "o4"))

    assert (again.replayed, again.entry, again.session) == (True, opened.entry, opened.session)
    assert (still, still.ends_at, over) == (opened.session, ends_at, None)
    assert [another, anew, under_a_deploy] == [
        "session_open", "session_over", "deploy_holds_the_box",
    ]  # fmt: skip
    assert (returned.session, returned.entry.outcome.value) == (None, "applied")
    log = await reg.engineering_session_log(limit=3)
    assert [(e.seq, e.operation.value, e.session_id) for e in log] == [
        (5, "open", "ses-3"), (4, "close", "ses-1"), (3, "open", "ses-1"),
    ]  # fmt: skip
    assert log[0].reasons[0].startswith("the deploy deploy-7 holds the box, since")


async def test_the_engine_switch_reads_a_deploys_hold_as_work_on_the_box(pool, monkeypatch):
    """The query itself, which the script's own tests answer for. Bug caught: a hold with no expiry
    compared with now, which is never true, so an engine is switched under a deploy."""
    monkeypatch.syspath_prepend(Path(__file__).parents[3] / "scripts" / "dev" / "ops")
    import engine_switch

    asked: list[str] = []
    monkeypatch.setattr(engine_switch, "psql", lambda sql: asked.append(sql) or "0")
    engine_switch.box_work()
    [query] = [sql for sql in asked if "from box_lease" in sql]
    reg = await _squad_holds(pool)

    async def read() -> str | None:
        async with pool.acquire() as conn:
            return await conn.fetchval(query)

    free = await read()
    await reg.change_deploy_hold(_hold("acquire", "deploy-7", "a"), runs_in_flight=())
    deploys = await read()
    await reg.change_deploy_hold(_hold("release", "deploy-7", "r"), runs_in_flight=())
    await reg.change_operator_lease(_operator_change("acquire", "ada", "o"), runs_in_flight=())
    operators = await read()

    assert (free, deploys) == (None, "deploy (svc), until it is given back,")
    assert operators.startswith("operator (ada) until ")


async def test_a_page_of_campaigns_is_newest_first_on_postgres(pool):
    """#1976, through the real registry: ``LIMIT``/``OFFSET`` over ``created_at DESC``, and no
    limit is every campaign. Bug caught: a page cut before the order, or a missing limit read as
    zero rows."""
    from datetime import timedelta

    from tests.unit.campaigns.builders import T0

    reg = PostgresCampaignRegistry(pool=pool)
    for hours, campaign_id in (
        (0, "cmp_pgold0000001"),
        (2, "cmp_pgnew0000003"),
        (1, "cmp_pgmid0000002"),
    ):
        await reg.create_campaign(
            campaign(campaign_id, project_id=PROJECT, created_at=T0 + timedelta(hours=hours)),
            actor="owner",
            actor_role="owner",
            reason="r",
            idempotency_key=f"create-{campaign_id}",
        )

    every = await reg.list_campaigns(PROJECT)
    page = await reg.list_campaigns(PROJECT, limit=1, offset=1)

    assert [c.campaign_id for c in every] == [
        "cmp_pgnew0000003",
        "cmp_pgmid0000002",
        "cmp_pgold0000001",
    ]
    assert [c.campaign_id for c in page] == ["cmp_pgmid0000002"]


def _rebase(current, intent, *, base: str, onto: str, revision: int):
    """§24bv point 4's row, as ``BranchRebase`` writes it: a head the reconciled commit itself."""
    return rebase_transition(
        current,
        intent,
        base=BranchBase(base, revision - 1),
        before=CampaignHead(current.accepted.commit, current.accepted.identity, None),
        onto=BranchBase(onto, revision),
        made=RebasedHead(Rebased(onto, (), ()), f"sha-{onto[:4]}", None, "inherited"),
        launch=LaunchRequest(CycleKind.INCREMENT, {"p": revision}),
        unbuilt=None,
        actor="campaign-launcher",
    )


async def test_a_rebase_supersedes_its_repair_and_writes_its_proposal_in_one_transaction(
    campaigns,
):
    """§24cd point 2, migration 2000: ``branch_rebased`` and ``superseded`` are in the schema,
    and the rebase's row, the accepted tree, the repair's supersession and the fresh proposal
    commit together. A second rebase naming the same repair is refused and recorded. Bugs caught:
    a CHECK list without the new values, so the first rebase on a deploy fails its own row and
    the campaign launches on the old head; the supersession written outside the transaction, so
    a crash leaves the repair pending beside the proposal; a superseded repair superseded
    again."""
    record = AcceptedTree("sha-rec", calibration_record_id="calrec_0123456789ab", commit="a" * 40)
    await campaigns.transition(
        CID, move(S.CALIBRATING, "k-promote", operation=ControlOperation.PROMOTE, accepted=record)
    )
    await campaigns.transition(CID, move(S.ESCALATED, "k-hold"))
    repair = await campaigns.transition(
        CID,
        move(
            S.REPAIRING,
            "k-repair",
            operation=ControlOperation.RESUME,
            launch=LaunchRequest(CycleKind.REPAIR, {"p": 1}),
        ),
    )
    current = await campaigns.get_campaign(CID)

    rebased = await campaigns.transition(
        CID, _rebase(current, repair.intent, base="a" * 40, onto="b" * 40, revision=2)
    )
    with pytest.raises(ControlOperationRefused) as again:
        await campaigns.transition(
            CID,
            _rebase(rebased.campaign, repair.intent, base="b" * 40, onto="c" * 40, revision=3),
        )

    intents = {i.launch_id: i for i in await campaigns.launch_intents(CID)}
    stored = await campaigns.get_campaign(CID)
    assert rebased.entry.operation is ControlOperation.BRANCH_REBASED
    assert intents[repair.intent.launch_id].state is LaunchIntentState.SUPERSEDED
    assert intents[rebased.intent.launch_id].state is LaunchIntentState.PENDING
    assert [i.launch_id for i in await campaigns.pending_launch_intents()] == [
        rebased.intent.launch_id
    ]
    assert (stored.state, stored.accepted.commit, stored.accepted.identity) == (
        S.AT_PROPOSAL,
        "b" * 40,
        "sha-bbbb",
    )
    assert again.value.entry.refusal is RefusalReason.STALE_STATE
    assert (await campaigns.control_log(CID))[-1].outcome is ControlOutcome.REFUSED


async def test_the_owners_goal_delegation_is_a_row_a_live_campaign_alone_takes(campaigns):
    """SIP-0115 §10c, migration 2102: ``goal_delegation_granted`` is in the schema, reads back as
    applied, and replays; a completed campaign refuses a new one and keeps the refusal, and still
    replays the one it committed. Bugs caught: the value added in Python and not in the CHECK
    list, so the owner's grant answers 500; the grant accepted after the close, as every other
    record is; or a retry of a committed grant refused once the Campaign closed."""

    def grant(key: str) -> CampaignTransition:
        return CampaignTransition(
            operation=ControlOperation.GOAL_DELEGATION_GRANTED, actor="owner", actor_role="admin",
            reason="the owner approved it", idempotency_key=key, next_state=None,
            target="campaign_it", binding={"goal_set": "campaign_it"},
        )  # fmt: skip

    first = await campaigns.transition(CID, grant("grant-1"))
    assert first.entry.outcome is ControlOutcome.APPLIED
    assert first.campaign.state is S.CALIBRATING
    found = goal_delegation(await campaigns.control_log(CID))
    assert found is not None
    assert (found.entry_id, found.actor, found.reason, found.binding) == (
        first.entry.entry_id,
        "owner",
        "the owner approved it",
        {"goal_set": "campaign_it"},
    )
    assert (await campaigns.transition(CID, grant("grant-1"))).replayed is True

    await campaigns.transition(
        CID,
        move(
            S.COMPLETED,
            "k-close",
            operation=ControlOperation.ABORT,
            outcome=CampaignOutcome.ABORTED,
        ),
    )

    with pytest.raises(ControlOperationRefused) as refused:
        await campaigns.transition(CID, grant("grant-2"))
    assert refused.value.entry.refusal is RefusalReason.CAMPAIGN_COMPLETED
    log = await campaigns.control_log(CID)
    assert (log[-1].operation, log[-1].outcome) == (
        ControlOperation.GOAL_DELEGATION_GRANTED,
        ControlOutcome.REFUSED,
    )
    replay = await campaigns.transition(CID, grant("grant-1"))
    assert (replay.replayed, replay.entry.entry_id) == (True, first.entry.entry_id)


async def test_a_review_push_is_recorded_on_a_completed_campaign(campaigns):
    """§24ci (b), migration 2001: ``review_pushed`` is in the schema, and as a record it is
    accepted on a completed campaign, since the push is made at the close. Bug caught: the value
    added in Python and not in the CHECK list, so the first push lands on the product and its row
    fails, leaving the next push no lease."""
    await campaigns.transition(
        CID,
        move(
            S.COMPLETED,
            "k-close",
            operation=ControlOperation.ABORT,
            outcome=CampaignOutcome.ABORTED,
        ),
    )
    pushed = move(
        S.COMPLETED,
        "review-push:k-1",
        operation=ControlOperation.REVIEW_PUSHED,
        next_state=None,
        target="squadops/cmp_it0000000001",
        binding={"branch": "squadops/cmp_it0000000001", "commit": "a" * 40, "lease": None,
                 "forced": False, "review_url": "https://forge.example.invalid/pull/1"},
    )  # fmt: skip

    result = await campaigns.transition(CID, pushed)

    assert result.entry.outcome is ControlOutcome.APPLIED
    assert (await campaigns.control_log(CID))[-1].binding["commit"] == "a" * 40


async def test_a_closing_row_derives_its_contribution_in_its_own_transaction(campaigns):
    """§24dc: the registry reads the log and intents under the campaign's lock, and the derivation
    is outside the request's hash. Bugs caught: the Postgres path reading nothing, or a column the
    row mapper doesn't name, so an abort fails; an abort retried conflicting with its own row."""
    launched = await campaigns.transition(CID, _launching("k-launch"))
    await campaigns.mark_launch_intent_launched(
        launched.intent.launch_id, "cyc_it0000000001", actor="launcher"
    )
    await campaigns.transition(
        CID,
        move(
            S.AT_PROPOSAL, "k-promote", operation=ControlOperation.PROMOTE,
            accepted=AcceptedTree("sha-cccc", "cyc_it0000000001", commit="c" * 40),
            binding={"cycle_id": "cyc_it0000000001", "commit": "c" * 40},
        ),
    )  # fmt: skip
    close = move(
        S.COMPLETED, "k-close", operation=ControlOperation.ABORT,
        outcome=CampaignOutcome.ABORTED, repository_backed=True,
    )  # fmt: skip

    closed = await campaigns.transition(CID, close)
    replayed = await campaigns.transition(CID, close)

    assert closed.entry.binding["contribution"] == {
        "due": True,
        "accepted": ["cyc_it0000000001"],
    }
    assert replayed.replayed is True


async def test_a_failed_contribution_is_recorded_on_a_completed_campaign(campaigns):
    """§24dc, migration 2004: ``contribution_failed`` is in the schema, and as a record it is
    accepted on a completed campaign, since the contribution is opened after the close. Bug
    caught: the value added in Python and not in the CHECK list, so a failed open is lost."""
    await campaigns.transition(
        CID,
        move(
            S.COMPLETED,
            "k-close",
            operation=ControlOperation.ABORT,
            outcome=CampaignOutcome.ABORTED,
        ),
    )
    failed = move(
        S.COMPLETED,
        "contribution-failed:k-1",
        operation=ControlOperation.CONTRIBUTION_FAILED,
        next_state=None,
        binding={"error": "ReviewRequestFailed", "reason": None, "message": "the forge said 503"},
    )

    result = await campaigns.transition(CID, failed)

    assert result.entry.outcome is ControlOutcome.APPLIED
    assert (await campaigns.control_log(CID))[-1].binding["error"] == "ReviewRequestFailed"


async def test_a_dismissal_is_recorded_on_a_completed_campaign(campaigns):
    """§24dg, migration 2104: ``contribution_dismissed`` is in the schema, and a completed Campaign
    takes it. Bug caught: the value added in Python and not in the CHECK list, so the owner's
    dismissal fails on the deploy and on no unit test."""
    await campaigns.transition(
        CID,
        move(
            S.COMPLETED,
            "k-close",
            operation=ControlOperation.ABORT,
            outcome=CampaignOutcome.ABORTED,
        ),
    )
    dismissed = move(
        S.COMPLETED,
        "d-1",
        operation=ControlOperation.CONTRIBUTION_DISMISSED,
        next_state=None,
        binding={"commit": "a" * 40, "review_url": None},
    )

    result = await campaigns.transition(CID, dismissed)

    assert result.entry.outcome is ControlOutcome.APPLIED
    assert (await campaigns.control_log(CID))[-1].binding["commit"] == "a" * 40
