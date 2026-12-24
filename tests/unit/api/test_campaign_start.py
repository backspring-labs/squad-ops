"""A campaign starts: its calibration cycle is launched by the cycle-create path (SIP-0109 §11,
§12b, §17; #1709).

Entered at ``POST /api/v1/campaigns/{id}/start``, with the real launch service over the memory
campaign and cycle registries, the config project and squad-profile registries, and the real
request profiles; the executor is a recorder. What the launch leaves is read back: the cycle, its
first run, and what was started.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from adapters.cycles.factory import create_project_registry, create_squad_profile_port
from adapters.cycles.memory_campaign_registry import MemoryCampaignRegistry
from adapters.cycles.memory_cycle_registry import MemoryCycleRegistry
from adapters.memory.cross_cycle import InMemoryCrossCycleMemoryStore
from squadops.api.campaign_launch import CampaignLaunchService
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.campaigns import campaigns_router
from squadops.api.routes.cycles.cycles import CreationPorts
from squadops.auth.models import Identity, IdentityType, Role, scopes_for_roles
from squadops.campaigns.models import CampaignState, ControlOperation, LaunchIntentState
from squadops.memory.lessons import UnitKind
from tests.unit.campaigns.builders import campaign, policy, quiet_box

pytestmark = pytest.mark.auth

CID = "cmp_start0000001"


class _Executor:
    def __init__(self) -> None:
        self.started: list[tuple[str, str, str]] = []
        self.reentered: list[tuple[str, str]] = []

    async def execute_cycle(
        self, cycle_id: str, run_id: str, squad_profile_id: str, *, reentry: bool = False
    ) -> None:
        if reentry:
            self.reentered.append((cycle_id, run_id))
            return
        self.started.append((cycle_id, run_id, squad_profile_id))


class _Deploys:
    async def latest(self):
        return None


class _World:
    def __init__(
        self,
        campaigns: MemoryCampaignRegistry | None = None,
        project_registry=None,
        squad_profiles=None,
        artifact_vault=None,
        source_repository=None,
    ) -> None:
        self.campaigns = campaigns or MemoryCampaignRegistry()
        self.cycles = MemoryCycleRegistry()
        self.executor = _Executor()
        # One registry for the start route and the launch it makes, as the runtime wires them.
        self.projects = project_registry or create_project_registry("config")
        self.launch = CampaignLaunchService(
            campaigns=self.campaigns,
            creation=CreationPorts(
                project_registry=self.projects,
                # One squad port too, so a start's preflight reads the squad its launch is built on.
                squad_profile=squad_profiles or create_squad_profile_port("config"),
                cycle_registry=self.cycles,
                deploy_registry=_Deploys(),
                artifact_vault=artifact_vault,
                # The managed clone, as the runtime wires it: a repository-backed increment's
                # launch reads what other Campaigns added from it (SIP-0109 §24fa).
                source_repository=source_repository,
            ),
            flow_executor=self.executor,
            event_bus=MagicMock(),
            box_verdict=quiet_box,
        )
        self.seat = (Role.ADMIN, "owner")
        app = FastAPI()
        world = self

        class InjectIdentity(BaseHTTPMiddleware):
            async def dispatch(self, request: Request, call_next):
                role, user = world.seat
                request.state.identity = Identity(
                    user_id=user,
                    display_name=user,
                    roles=(role,),
                    scopes=tuple(sorted(scopes_for_roles((role,)))),
                    identity_type=IdentityType.HUMAN,
                )
                return await call_next(request)

        app.add_middleware(InjectIdentity)
        app.include_router(campaigns_router)
        register_domain_error_handlers(app)
        app.state.campaign_registry = self.campaigns
        app.state.cycle_registry = self.cycles
        app.state.campaign_launch = self.launch
        app.state.project_registry = self.projects
        app.state.authz_port = KeycloakAuthzAdapter()
        self.client = TestClient(app)

    def restarted(self) -> CampaignLaunchService:
        """The launch service of the next process, over the same stores."""
        return CampaignLaunchService(
            campaigns=self.campaigns,
            creation=self.launch._creation,
            flow_executor=self.executor,
            event_bus=MagicMock(),
            box_verdict=quiet_box,
        )

    def start(self, key: str = "start-1"):
        return self.client.post(
            f"/api/v1/campaigns/{CID}/start",
            json={"reason": "the 2.0 shakeout", "idempotency_key": key},
        )


@pytest.fixture(autouse=True)
def _sandbox_provider(monkeypatch):
    """#1568: the create-time sandbox preflight reads the provider from the process env, and the
    provider is required; compose sets it on the runtime API, as the create route's tests do."""
    monkeypatch.setenv("SQUADOPS__SANDBOX__PROVIDER", "noop")


@pytest.fixture
async def world() -> _World:
    w = _World()
    await w.campaigns.create_campaign(
        campaign(
            CID, policy=policy(calibration_profile="validated-fullstack", squad_profile="full-38")
        ),
        actor="owner",
        actor_role="admin",
        reason="r",
        idempotency_key="create",
    )
    return w


async def test_a_start_launches_the_calibration_cycle_by_the_cycle_create_path(world):
    """§11, §12b. Bugs caught: a start that moves the campaign and launches nothing; a launched
    cycle that names no campaign (the decision at its end could not find its campaign); or a
    cycle record with no run, which the executor never starts."""
    resp = world.start()
    await asyncio.sleep(0)  # the started execution task runs

    body = resp.json()
    [intent] = await world.campaigns.launch_intents(CID)
    [cycle_id] = body["launched_cycles"]
    cycle = await world.cycles.get_cycle(cycle_id)
    [run] = await world.cycles.list_runs(cycle_id)
    assert resp.status_code == 200
    assert body["campaign"]["state"] == CampaignState.CALIBRATING
    assert (intent.state, intent.cycle_id) == (LaunchIntentState.LAUNCHED, cycle_id)
    assert (cycle.campaign_id, cycle.kind, cycle.request_profile) == (
        CID,
        "calibration",
        "validated-fullstack",
    )
    assert (cycle.squad_profile_id, cycle.created_by) == ("full-38", "campaign-launcher")
    assert (run.run_number, run.status, run.workload_type) == (1, "queued", "framing")
    assert world.executor.started == [(cycle_id, run.run_id, "full-38")]


async def test_an_execution_that_raises_is_retrieved_and_named(world, caplog):
    """#2213: entered at the start route, through the real launch service, with an executor whose
    cycle execution raises. Bug caught: the exception was left in a task nothing awaited, so the
    only record was asyncio's "Task exception was never retrieved", naming no cycle or campaign."""

    async def raising(cycle_id, run_id, squad_profile_id, *, reentry=False):
        raise ValueError("a defect at the gate")

    world.executor.execute_cycle = raising
    with caplog.at_level("ERROR", logger="squadops.api.campaign_launch"):
        resp = world.start()
        for _ in range(3):  # the task runs, ends, and its done-callback runs
            await asyncio.sleep(0)

    [cycle_id] = resp.json()["launched_cycles"]
    [record] = [r for r in caplog.records if r.getMessage() == "campaign_cycle_execution_raised"]
    assert (record.campaign_id, record.cycle_id) == (CID, cycle_id)
    assert isinstance(record.exc_info[1], ValueError)
    assert not world.launch._running


async def test_a_start_pins_the_campaigns_snapshot_before_its_calibration_cycle_exists(world):
    """SIP-0110 §0.7. Bugs caught: a campaign that pins nothing; a pin after the launch, so the
    calibration cycle's seams ask for a snapshot that does not exist yet; or the calibration cycle
    pinning one of its own, so one campaign's units select from two snapshots."""
    cycles_at_pin: list[int] = []

    class _Store(InMemoryCrossCycleMemoryStore):
        async def record_snapshot(self, snapshot):
            cycles_at_pin.append(len(await world.cycles.list_cycles("group_run")))
            return await super().record_snapshot(snapshot)

    store = _Store()
    world.client.app.state.memory_store = store

    resp = world.start()
    await asyncio.sleep(0)

    [cycle_id] = resp.json()["launched_cycles"]
    pinned = await store.get_snapshot(UnitKind.CAMPAIGN, CID)
    assert (pinned.unit_id, pinned.disabled) == (CID, False)
    assert cycles_at_pin == [0]
    assert await store.get_snapshot(UnitKind.CYCLE, cycle_id) is None


async def test_a_start_hands_its_pin_the_reference_resolvers(world):
    """#2179 T16, wired (the second read): the start route hands the campaign's pin its resolvers,
    and a campaign, with no source context of its own, binds with no commit. Bug caught: the kwarg
    dropped, so every required ``@current`` reference holds the campaign's tasks."""
    from adapters.memory.records import InMemoryMemoryRecords
    from squadops.memory.records import Reference
    from tests.unit.memory.test_project_instructions import DESIGN, _instruction
    from tests.unit.memory.test_reference_binding import _Resolver

    store, records, resolver = InMemoryCrossCycleMemoryStore(), InMemoryMemoryRecords(), _Resolver()
    world.client.app.state.memory_store = store
    world.client.app.state.memory_records = records
    world.client.app.state.reference_resolvers = {"fake": resolver}
    await records.create(
        _instruction("mrec_c", DESIGN, references=(Reference("fake:doc:spec@current", True),))
    )

    world.start()
    await asyncio.sleep(0)

    pinned = await store.get_snapshot(UnitKind.CAMPAIGN, CID)
    assert [r.ref for r in pinned.instructions[0].references] == ["fake:doc:spec@r1"]
    assert [(c.unit_kind, c.source_commit) for c in resolver.seen] == [("campaign", None)]


async def test_the_supervisor_starts_a_campaign_and_its_row_names_the_supervisor(world):
    """#1940: the operator dispatches. Bug caught: the supervisor's start refused, or recorded under
    another actor than the token's. Entered at the start route, through the real launch service."""
    world.seat = (Role.CAMPAIGN_SUPERVISOR, "ripley")

    resp = world.start()
    await asyncio.sleep(0)

    [cycle_id] = resp.json()["launched_cycles"]
    [started] = [
        e for e in await world.campaigns.control_log(CID) if e.operation is ControlOperation.START
    ]
    assert resp.status_code == 200
    assert (started.actor, started.actor_role) == ("ripley", Role.CAMPAIGN_SUPERVISOR)
    assert world.executor.started[0][0] == cycle_id


async def test_a_repeated_start_and_a_second_drain_launch_nothing_more(world):
    """§12b: exactly one cycle per intent. Bug caught: a replayed start, or the startup drain
    after it, creating a second calibration cycle or starting its run twice."""
    world.start()
    again = world.start()
    await world.launch.drain()
    await asyncio.sleep(0)

    cycles = await world.cycles.list_cycles("group_run")
    assert again.json()["replayed"] is True
    assert len(cycles) == 1
    assert len(world.executor.started) == 1


async def test_a_campaign_that_is_not_a_draft_refuses_the_start(world):
    world.start()
    resp = world.start(key="start-2")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error"]["details"]["refusal"] == "stale_state"
    assert len(await world.campaigns.launch_intents(CID)) == 1


async def test_a_policy_naming_a_profile_that_does_not_exist_cannot_start():
    w = _World()
    await w.campaigns.create_campaign(
        campaign(CID, policy=policy(calibration_profile="no-such-profile")),
        actor="owner",
        actor_role="admin",
        reason="r",
        idempotency_key="create",
    )

    resp = w.start()

    assert resp.status_code == 422
    assert (await w.campaigns.get_campaign(CID)).state is CampaignState.DRAFT


class _MarkFailsOnce(MemoryCampaignRegistry):
    """A crash after the cycle is created and before its intent is marked launched."""

    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    async def mark_launch_intent_launched(self, launch_id, cycle_id, *, actor):
        if not self.failed:
            self.failed = True
            raise ConnectionError("the process died here")
        return await super().mark_launch_intent_launched(launch_id, cycle_id, actor=actor)


async def test_a_launch_interrupted_before_its_mark_is_finished_by_the_next_drain():
    """§12b, crash after the cycle exists and before the mark. Bug caught: the re-drain
    creating a second cycle, or the found cycle left without its first run."""
    w = _World(_MarkFailsOnce())
    await w.campaigns.create_campaign(
        campaign(
            CID, policy=policy(calibration_profile="validated-fullstack", squad_profile="full-38")
        ),
        actor="owner",
        actor_role="admin",
        reason="r",
        idempotency_key="create",
    )

    first = w.start()
    await w.launch.drain()
    await asyncio.sleep(0)

    [cycle] = await w.cycles.list_cycles("group_run")
    [intent] = await w.campaigns.launch_intents(CID)
    assert first.json()["launched_cycles"] == []
    assert (intent.state, intent.cycle_id) == (LaunchIntentState.LAUNCHED, cycle.cycle_id)
    assert len(await w.cycles.list_runs(cycle.cycle_id)) == 1
    assert len(w.executor.started) == 1


async def test_a_restarted_process_starts_a_first_run_left_queued(world):
    """§12b, crash after the first run is created and before it starts: a new process's drain
    starts it, once. Bug caught: a queued first run nobody ever starts — a campaign that waits
    for a cycle that will never move."""
    world.start()
    restarted = CampaignLaunchService(
        campaigns=world.campaigns,
        creation=world.launch._creation,
        flow_executor=world.executor,
        event_bus=MagicMock(),
        box_verdict=quiet_box,
    )

    await restarted.drain()
    await restarted.drain()
    await asyncio.sleep(0)

    [cycle] = await world.cycles.list_cycles("group_run")
    [run] = await world.cycles.list_runs(cycle.cycle_id)
    # Once by the process that died before its run moved, once by the restart, never again.
    assert world.executor.started == [(cycle.cycle_id, run.run_id, "full-38")] * 2


@pytest.mark.parametrize(
    ("left", "taken_up"),
    [
        (("running", "completed"), True),  # stopped at its gate: the poller died with the process
        (("running",), True),  # a run in flight: resumed from its checkpoint
        # §24fs, ended and its cycle's ending not recorded: the re-entry records that
        (("running", "failed"), True),
        (("running", "paused"), True),
        (("running", "cancelled"), True),
        ((), False),  # a first run never started is the drain's
    ],
    ids=["at-its-gate", "run-in-flight", "failed", "paused", "cancelled", "never-started"],
)
async def test_a_restart_takes_up_the_campaign_cycle_it_died_inside(world, left, taken_up):
    """SIP-0109 §12a (#1922) and §24fs (#3828), entered at ``main._resume_campaigns``, the startup
    the runtime runs. Bugs caught: a campaign cycle whose gate poller, or whose run, died with the
    process, left with nothing to move it but ``runs retry`` or ``runs resume`` outside the
    interface; or a run that ended just before the process did, whose cycle's ending nobody records,
    so the campaign waits for good and nobody is told."""
    from types import SimpleNamespace

    from squadops.api.runtime.main import _resume_campaigns
    from squadops.cycles.models import RunStatus

    world.start()
    await asyncio.sleep(0)
    [cycle] = await world.cycles.list_cycles("group_run")
    [run] = await world.cycles.list_runs(cycle.cycle_id)
    for status in left:
        await world.cycles.update_run_status(run.run_id, RunStatus(status))
    restarted = CampaignLaunchService(
        campaigns=world.campaigns,
        creation=world.launch._creation,
        flow_executor=world.executor,
        event_bus=MagicMock(),
        box_verdict=quiet_box,
    )
    progress = SimpleNamespace(
        rehear_ended=AsyncMock(return_value=[]),
        rehear_calibration_records=AsyncMock(return_value=[]),
    )

    await _resume_campaigns(SimpleNamespace(campaign_launch=restarted, campaign_progress=progress))
    await asyncio.sleep(0)

    assert world.executor.reentered == ([(cycle.cycle_id, run.run_id)] if taken_up else [])


@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("drain", "campaign_launch_drain_failed"),
        ("launched_cycles", "campaign_rehear_start_failed"),
        ("rehear_ended", "campaign_rehear_start_failed"),
        ("rehear_calibration_records", "campaign_record_rehear_start_failed"),
    ],
)
async def test_a_start_whose_earlier_step_fails_still_takes_up_the_running_cycle(
    world, monkeypatch, caplog, step, said
):
    """#3794, entered at ``main._resume_campaigns``. Taking up is the last step and runs at a start
    alone, and nobody awaits the task the steps run in. Bugs caught: a step whose failure ends the
    steps after it, so a running cycle has nobody on it; or a failure that the log doesn't name."""
    from types import SimpleNamespace

    from squadops.api.runtime.main import _resume_campaigns
    from squadops.cycles.models import RunStatus

    world.start()
    await asyncio.sleep(0)
    [cycle] = await world.cycles.list_cycles("group_run")
    [run] = await world.cycles.list_runs(cycle.cycle_id)
    await world.cycles.update_run_status(run.run_id, RunStatus.RUNNING)
    restarted = world.restarted()
    progress = SimpleNamespace(
        resync_campaign_branches=AsyncMock(),
        rehear_ended=AsyncMock(return_value=[]),
        rehear_calibration_records=AsyncMock(return_value=[]),
    )
    # The list of launched cycles is read by three steps: it fails for the second of them alone.
    launched = await restarted.launched_cycles()
    failing = {"launched_cycles": [launched, OSError("the database is away"), launched]}
    owner = restarted if hasattr(restarted, step) else progress
    monkeypatch.setattr(
        owner, step, AsyncMock(side_effect=failing.get(step, OSError("the database is away")))
    )

    await _resume_campaigns(SimpleNamespace(campaign_launch=restarted, campaign_progress=progress))
    await asyncio.sleep(0)

    assert world.executor.reentered == [(cycle.cycle_id, run.run_id)]
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert [(r.getMessage(), str(r.exc_info[1])) for r in errors] == [
        (said, "the database is away")
    ]


@pytest.mark.parametrize("left", ["queued", "running"])
async def test_a_cycle_that_cannot_be_read_keeps_no_other_waiting(world, monkeypatch, caplog, left):
    """#3794, the same entry, with a cycle before it in the list that the registry can't read. Bug
    caught: one unreadable cycle ending the list, so that no later one is started (``queued``) or
    taken up (``running``)."""
    from types import SimpleNamespace

    from squadops.api.runtime.main import _resume_campaigns
    from squadops.cycles.models import RunStatus

    world.start()
    await asyncio.sleep(0)
    [cycle] = await world.cycles.list_cycles("group_run")
    [run] = await world.cycles.list_runs(cycle.cycle_id)
    if left == "running":
        await world.cycles.update_run_status(run.run_id, RunStatus.RUNNING)
    world.executor.started.clear()
    restarted = world.restarted()
    monkeypatch.setattr(
        restarted, "launched_cycles", AsyncMock(return_value=["cyc_unreadable", cycle.cycle_id])
    )
    read = world.cycles.list_runs

    async def list_runs(cycle_id: str, **filters):
        if cycle_id == "cyc_unreadable":
            raise ValueError("a run's row doesn't parse")
        return await read(cycle_id, **filters)

    monkeypatch.setattr(world.cycles, "list_runs", list_runs)
    progress = SimpleNamespace(
        resync_campaign_branches=AsyncMock(),
        rehear_ended=AsyncMock(return_value=[]),
        rehear_calibration_records=AsyncMock(return_value=[]),
    )

    await _resume_campaigns(SimpleNamespace(campaign_launch=restarted, campaign_progress=progress))
    await asyncio.sleep(0)

    if left == "running":
        assert world.executor.reentered == [(cycle.cycle_id, run.run_id)]
    else:
        assert world.executor.started == [(cycle.cycle_id, run.run_id, "full-38")]
    assert {r.getMessage() for r in caplog.records if r.levelname == "ERROR"} == {
        "campaign_first_run_not_started cycle=cyc_unreadable",
        "campaign_cycle_not_reattached cycle=cyc_unreadable",
    }


@pytest.mark.parametrize(
    ("earlier", "started"),
    [("completed", True), ("cancelled", True), ("failed", False)],
    ids=["after-a-completed-run", "after-a-superseded-run", "after-a-failed-run"],
)
async def test_a_restart_starts_a_successor_left_queued(world, earlier, started):
    """#2042, entered at ``main._resume_campaigns``. The process died after a run completed and
    its gate passed, with the successor created and not yet started: neither the drain (which
    starts only a first run) nor the re-attach (which took only running or completed runs) took
    it up, so the cycle never ended and the campaign never paused or escalated. #3828: a revision's
    run, left the same way behind the run it supersedes. It is entered as a restart's, so its budget
    goes on. Bugs caught: that stall, or a successor started behind a run that did not complete."""
    import dataclasses
    from types import SimpleNamespace

    from squadops.api.runtime.main import _resume_campaigns
    from squadops.cycles.models import RunStatus

    world.start()
    await asyncio.sleep(0)
    [cycle] = await world.cycles.list_cycles("group_run")
    [first] = await world.cycles.list_runs(cycle.cycle_id)
    await world.cycles.update_run_status(first.run_id, RunStatus.RUNNING)
    await world.cycles.update_run_status(first.run_id, RunStatus(earlier))
    successor = dataclasses.replace(
        first,
        run_id="run_successor",
        run_number=2,
        status=RunStatus.QUEUED.value,
        workload_type="implementation",
    )
    await world.cycles.create_run(successor)
    restarted = CampaignLaunchService(
        campaigns=world.campaigns,
        creation=world.launch._creation,
        flow_executor=world.executor,
        event_bus=MagicMock(),
        box_verdict=quiet_box,
    )
    progress = SimpleNamespace(
        rehear_ended=AsyncMock(return_value=[]),
        rehear_calibration_records=AsyncMock(return_value=[]),
    )

    await _resume_campaigns(SimpleNamespace(campaign_launch=restarted, campaign_progress=progress))
    await _resume_campaigns(SimpleNamespace(campaign_launch=restarted, campaign_progress=progress))
    await asyncio.sleep(0)

    assert world.executor.reentered == ([(cycle.cycle_id, "run_successor")] if started else [])
    assert "run_successor" not in [run_id for _, run_id, _ in world.executor.started]


def _refusing_preflight(monkeypatch, state: dict) -> None:
    """The cycle-create path as the launch uses it, refusing while ``state["refuse"]`` holds: a
    preflight block an operator can fix (a model the backend has not pulled)."""
    from squadops.api import campaign_launch
    from squadops.cycles.models import PreflightRejectedError

    real = campaign_launch.prepare_cycle

    async def prepare(*args, **kwargs):
        if state["refuse"]:
            raise PreflightRejectedError("model qwen2.5:72b is not pulled")
        return await real(*args, **kwargs)

    monkeypatch.setattr(campaign_launch, "prepare_cycle", prepare)


async def test_a_launch_the_preflight_refuses_escalates_and_the_owners_resume_retries_it(
    world, monkeypatch
):
    """#1971, SIP-0109 §24e item 5. Entered at the start route with the real launch service.
    Bugs caught: a refused launch left pending with nothing asking the owner, so an unattended
    campaign stalls; a resume that names an action, writing a second launch beside the pending
    one; or a resume that does not retry the launch once what refused it is fixed. And #2621:
    the start's or a resume's own answer read from before its drain, so it says `calibrating`
    while that drain has refused the launch and escalated the campaign, or names the earlier
    refusal instead of the one this resume met."""
    from squadops.campaigns.models import ControlOperation

    state = {"refuse": True}
    _refusing_preflight(monkeypatch, state)

    started = world.start()
    await world.launch.drain()  # a second drain while escalated asks nothing again

    log = await world.campaigns.control_log(CID)
    [refused] = [e for e in log if e.operation is ControlOperation.LAUNCH_REFUSED]
    [intent] = await world.campaigns.launch_intents(CID)
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.ESCALATED
    assert refused.binding["refused_from"] == "calibrating"
    assert refused.binding["refusal"] == "PREFLIGHT_REJECTED: model qwen2.5:72b is not pulled"
    assert intent.state is LaunchIntentState.PENDING
    assert await world.cycles.list_cycles("group_run") == []

    assert started.json()["campaign"]["state"] == "escalated"
    assert started.json()["entry"]["operation"] == "start"
    assert started.json()["refused_launch"]["entry_id"] == refused.entry_id
    assert "PREFLIGHT_REJECTED" in started.json()["refused_launch"]["reason"]

    with_action = world.client.post(
        f"/api/v1/campaigns/{CID}/resume",
        json={"reason": "r", "idempotency_key": "r-1", "action": "propose"},
    )
    too_soon = world.client.post(  # resumed before the model is pulled: refused again
        f"/api/v1/campaigns/{CID}/resume", json={"reason": "early", "idempotency_key": "r-0"}
    )
    state["refuse"] = False  # the operator pulls the model
    resumed = world.client.post(
        f"/api/v1/campaigns/{CID}/resume", json={"reason": "pulled", "idempotency_key": "r-2"}
    )
    await asyncio.sleep(0)

    [cycle] = await world.cycles.list_cycles("group_run")
    assert with_action.status_code == 422
    assert too_soon.json()["campaign"]["state"] == "escalated"
    assert too_soon.json()["refused_launch"]["entry_id"] not in (None, refused.entry_id)
    assert resumed.status_code == 200
    assert resumed.json()["launched_cycles"] == [cycle.cycle_id]
    assert resumed.json()["campaign"]["state"] == "calibrating"
    assert resumed.json()["refused_launch"] is None
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.CALIBRATING
    [intent] = await world.campaigns.launch_intents(CID)
    assert (intent.state, intent.cycle_id) == (LaunchIntentState.LAUNCHED, cycle.cycle_id)


async def test_a_launch_that_fails_for_another_reason_stays_pending_unescalated(world, monkeypatch):
    """Only the cycle-create path's refusal of the request escalates (#1971). Bug caught: a
    transient fault (a vault or registry error) escalating a campaign the next drain would have
    launched."""
    from squadops.api import campaign_launch

    async def fault(*args, **kwargs):
        raise RuntimeError("the artifact vault is unreachable")

    monkeypatch.setattr(campaign_launch, "prepare_cycle", fault)

    world.start()

    [intent] = await world.campaigns.launch_intents(CID)
    assert intent.state is LaunchIntentState.PENDING
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.CALIBRATING


@pytest.mark.parametrize(
    ("stack", "built_on"),
    [("nextjs_ts", "nextjs_ts"), (None, "fullstack_fastapi_react")],
    ids=["declared", "the-profiles-own"],
)
async def test_a_campaigns_stack_reaches_its_calibration_cycle_by_the_create_path(stack, built_on):
    """§24bs (#2443), contract 2's wiring: entered at the start route, read back from the cycle
    the create path made. Bug caught: a campaign that declares Next.js calibrating on FastAPI
    because its launch carried a profile name and nothing about the stack, or one that declares
    none built on anything but its calibration profile's own stack."""
    w = _World()
    await w.campaigns.create_campaign(
        campaign(
            CID,
            policy=policy(
                calibration_profile="validated-fullstack", squad_profile="full-38", stack=stack
            ),
        ),
        actor="owner",
        actor_role="admin",
        reason="r",
        idempotency_key="create",
    )

    resp = w.start()

    [cycle_id] = resp.json()["launched_cycles"]
    config = (await w.cycles.get_cycle(cycle_id)).resolved_config()
    assert (config["build_profile"], config["development_profile"]) == (built_on, built_on)


async def test_a_launch_for_a_project_that_is_not_ready_escalates_as_the_create_path_refuses_it():
    """SIP-0112 contract 1 (#2408), at the Campaign launcher: a Project still REGISTERING is seen,
    and refused as not ready. Bugs caught: the launcher bypassing the readiness check that the
    create route makes, so a campaign launches a Cycle for a product whose source was never
    reached; or the refusal surfacing as a fault the next drain repeats instead of an escalation."""
    import dataclasses

    from squadops.projects.models import ProjectLifecycleStatus

    config = create_project_registry("config")
    registering = dataclasses.replace(
        await config.get_project("group_run"), lifecycle_status=ProjectLifecycleStatus.REGISTERING
    )
    registry = AsyncMock()
    registry.get_project.return_value = registering
    world = _World(project_registry=registry)
    await world.campaigns.create_campaign(
        campaign(
            CID, policy=policy(calibration_profile="validated-fullstack", squad_profile="full-38")
        ),
        actor="owner",
        actor_role="admin",
        reason="r",
        idempotency_key="create",
    )

    world.start()
    await world.launch.drain()

    log = await world.campaigns.control_log(CID)
    [refused] = [e for e in log if e.operation is ControlOperation.LAUNCH_REFUSED]
    assert refused.binding["refusal"].startswith("PROJECT_NOT_READY: Project group_run is ")
    assert (await world.campaigns.get_campaign(CID)).state is CampaignState.ESCALATED
    assert await world.cycles.list_cycles("group_run") == []


async def test_a_start_pins_its_campaign_under_the_launch_lock_so_no_drain_launches_first(world):
    """SIP-0110 #2545, the second reader's finding 2. The start's row writes the calibration's
    launch intent, and the pin came after it outside any lock, so a drain from the sweep, another
    campaign or a route could launch the calibration before its campaign's snapshot existed. Every
    drain launches under the launch service's lock (§5ad). Bug caught: the pin taken outside it.
    Entered at the start route; a refused start pins nothing."""
    at_pin: list[tuple[bool, list[str]]] = []

    class _Store(InMemoryCrossCycleMemoryStore):
        async def record_snapshot(self, snapshot):
            intents = await world.campaigns.launch_intents(CID)
            at_pin.append((world.launch.launches_held().locked(), [i.state.value for i in intents]))
            return await super().record_snapshot(snapshot)

    world.client.app.state.memory_store = _Store()

    started = world.start()
    await asyncio.sleep(0)
    refused = world.start(key="start-2")  # not a draft any more: stale

    assert started.status_code == 200 and refused.status_code == 409
    assert at_pin == [(True, [LaunchIntentState.PENDING.value])]
