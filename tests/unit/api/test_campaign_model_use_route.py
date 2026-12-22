"""A Campaign's model use (#3536), entered at ``GET /api/v1/campaigns/{id}/model-use``: the 2.11
plan's consumption per accepted outcome is read from it in exercise A."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from adapters.auth.keycloak.authz_adapter import KeycloakAuthzAdapter
from squadops.api.error_handlers import register_domain_error_handlers
from squadops.api.routes.campaigns import campaigns_router
from squadops.auth.models import Role
from squadops.campaigns.models import (
    CampaignNotFoundError,
    CycleKind,
    LaunchIntent,
    LaunchIntentState,
)
from squadops.campaigns.progress import CampaignProgress, CycleRecord
from squadops.cycles.llm_usage import RunUsage, UsageTotals
from squadops.cycles.run_loop_summary import RunLoopSummary
from tests.unit.api.worker_world import identity

DEV, QA = "development.develop", "qa.test"


def _intent(kind: CycleKind, cycle_id: str | None, state=LaunchIntentState.LAUNCHED):
    return LaunchIntent(
        launch_id=f"lnc_{cycle_id}",
        campaign_id="cmp_1",
        decision_entry_id="d",
        cycle_kind=kind,
        cycle_request={},
        state=state,
        created_at=datetime(2026, 12, 21, tzinfo=UTC),
        cycle_id=cycle_id,
    )


def _use(calls: int, prompt: int, completion: int, **rest) -> UsageTotals:
    return UsageTotals(calls=calls, prompt_tokens=prompt, completion_tokens=completion, **rest)


INTENTS = [
    _intent(CycleKind.INCREMENT, "cyc_1"),
    _intent(CycleKind.REPAIR, "cyc_2"),
    _intent(CycleKind.INCREMENT, None, LaunchIntentState.SUPERSEDED),
]
RUNS = {"cyc_1": ["run_a", "run_b"], "cyc_2": ["run_c", "run_going"]}
SUMMARIES = {
    "run_a": RunUsage({DEV: _use(2, 100, 10, ended_at_budget=1)}, 1, ()),
    "run_b": RunUsage({DEV: _use(1, 50, 5), QA: _use(1, 30, 3)}, 2, ("task_lost",)),
    "run_c": RunUsage({QA: _use(4, 400, 40, failed_calls=1)}, 1, ()),
}


class _Campaigns:
    async def launch_intents(self, campaign_id):
        if campaign_id != "cmp_1":
            raise CampaignNotFoundError(f"Campaign not found: {campaign_id}")
        return INTENTS


class _Cycles:
    async def list_runs(self, cycle_id):
        return [SimpleNamespace(run_id=r) for r in RUNS[cycle_id]]

    async def get_run_loop_summary(self, run_id):
        usage = SUMMARIES.get(run_id)
        return RunLoopSummary(run_id=run_id, usage=usage) if usage is not None else None


def _client(role: str) -> TestClient:
    app = FastAPI()

    class Inject(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            request.state.identity = identity(role)
            return await call_next(request)

    app.add_middleware(Inject)
    app.include_router(campaigns_router)
    register_domain_error_handlers(app)
    app.state.campaign_registry = _Campaigns()
    app.state.cycle_registry = _Cycles()
    app.state.authz_port = KeycloakAuthzAdapter()
    return TestClient(app)


def test_every_launched_cycles_runs_are_summed_and_a_run_with_no_record_is_named():
    """Bug caught: a repair cycle's tokens left out, so a Campaign that needed repairs reads as
    cheap as one that didn't; or a run with no record counted as one that used nothing."""
    use = _client(Role.CAMPAIGN_TRIAGE).get("/api/v1/campaigns/cmp_1/model-use").json()

    total = use["total"]
    assert (total["calls"], total["prompt_tokens"], total["completion_tokens"]) == (8, 580, 58)
    assert (total["failed_calls"], total["ended_at_budget"]) == (1, 1)
    assert {t: (u["calls"], u["prompt_tokens"]) for t, u in use["by_task_type"].items()} == {
        DEV: (3, 150),
        QA: (5, 430),
    }
    assert [
        (
            c["cycle_id"],
            c["cycle_kind"],
            c["total"]["calls"],
            c["runs_without_a_record"],
            c["tasks_unreported"],
        )
        for c in use["cycles"]
    ] == [("cyc_1", "increment", 4, [], 1), ("cyc_2", "repair", 4, ["run_going"], 0)]


def test_the_campaigns_token_budget_reads_the_same_sum():
    """The continuation policy stops a Campaign on its tokens. Bug caught: the served figure and
    the one the budget acts on counted apart, so a Campaign stops at a number nobody was shown."""
    progress = CampaignProgress.__new__(CampaignProgress)
    progress._campaigns, progress._cycles = _Campaigns(), _Cycles()

    counted = asyncio.run(progress._launched_cycles(SimpleNamespace(campaign_id="cmp_1")))
    served = _client(Role.ADMIN).get("/api/v1/campaigns/cmp_1/model-use").json()["total"]

    assert counted == [
        CycleRecord(CycleKind.INCREMENT, 198),
        CycleRecord(CycleKind.REPAIR, 440),
    ]
    assert sum(c.tokens for c in counted) == served["prompt_tokens"] + served["completion_tokens"]


def test_an_unknown_campaign_is_not_found_and_a_worker_is_refused():
    unknown = _client(Role.CAMPAIGN_TRIAGE).get("/api/v1/campaigns/cmp_none/model-use")

    assert (unknown.status_code, "CAMPAIGN_NOT_FOUND" in unknown.text) == (404, True)
    assert _client(Role.WORKER).get("/api/v1/campaigns/cmp_1/model-use").status_code == 403
