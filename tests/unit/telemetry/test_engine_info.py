"""The gauge that names the deploy's engine, its recipe and its streams (#3356)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from squadops.cycles.deploy_record import EngineIdentity
from squadops.telemetry.engine_info import INFERENCE_ENGINE_INFO, EngineInfo


class _Gauges:
    """A metrics port that keeps each label set's last value, as an exporter does."""

    def __init__(self) -> None:
        self.now: dict[tuple, float] = {}

    def gauge(self, name, value, labels=None):
        assert name == INFERENCE_ENGINE_INFO
        self.now[tuple(sorted((labels or {}).items()))] = value

    def serving(self) -> list[dict[str, str]]:
        return [dict(labels) for labels, value in self.now.items() if value == 1]


def _engine(recipe: str | None = "live/one.yaml", *flags: str) -> EngineIdentity:
    return EngineIdentity(
        engine="tensorfold",
        image="engine:0",
        image_id="sha256:0",
        command_line=("serve", "--model", "/weights", *flags),
        recipe=recipe,
        recipe_sha256=None,
    )


@pytest.mark.parametrize(
    ("engine", "expected"),
    [
        (_engine("live/two.yaml", "--parallel", "2"), {"recipe": "live/two.yaml", "streams": "2"}),
        (_engine("live/one.yaml", "--parallel", "auto"), {"streams": "1"}),
        (_engine(), {"recipe": "live/one.yaml", "streams": "1"}),
        (_engine(None, "--parallel", "2"), {"recipe": "none", "streams": "2"}),
    ],
    ids=["two-lanes", "auto", "unsaid", "no-recipe"],
)
def test_the_gauge_names_the_engine_as_the_deploy_recorded_it(engine, expected):
    """Bugs caught: an engine whose recipe serves two at once read as one lane, so a queue is
    explained by the wrong count, or one that no recipe describes shown under none at all."""
    gauges = _Gauges()

    EngineInfo(gauges).report(engine)

    [serving] = gauges.serving()
    assert serving["engine"] == "tensorfold"
    assert {k: serving[k] for k in expected} == expected


def test_a_switch_leaves_only_the_engine_that_serves_now():
    """Bug caught: the engine from before a switch still at 1 for as long as the process runs, so
    every call is joined to two recipes at once."""
    gauges = _Gauges()
    info = EngineInfo(gauges)
    one, two = _engine("live/one.yaml"), _engine("live/two.yaml", "--parallel", "2")

    info.report(one)
    info.report(one)
    assert [s["recipe"] for s in gauges.serving()] == ["live/one.yaml"]
    info.report(two)
    assert [s["recipe"] for s in gauges.serving()] == ["live/two.yaml"]
    info.report(None)
    assert gauges.serving() == []


async def test_the_runtime_follows_a_deploy_recorded_after_it_started(monkeypatch):
    """Entry point: ``main._report_engine``, the loop the runtime starts. Bugs caught: the record
    read once at the start (the deploy step and an engine switch write theirs later, so the gauge
    names the engine before), or one failed read ending the loop for good."""
    from squadops.api.runtime import main

    gauges = _Gauges()
    answers = [
        None,
        SimpleNamespace(engine=None),
        ConnectionError("the database is restarting"),
        SimpleNamespace(engine=_engine("live/two.yaml", "--parallel", "2")),
    ]
    read = asyncio.Event()

    class Deploys:
        async def latest(self):
            if not answers:
                read.set()
                await asyncio.Event().wait()
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr(main, "_ENGINE_INFO_INTERVAL_S", 0)
    state = SimpleNamespace(deploy_registry=Deploys(), engine_info=EngineInfo(gauges))
    loop = asyncio.create_task(main._report_engine(state))
    try:
        await asyncio.wait_for(read.wait(), timeout=5)
    finally:
        loop.cancel()

    assert [s["recipe"] for s in gauges.serving()] == ["live/two.yaml"]
