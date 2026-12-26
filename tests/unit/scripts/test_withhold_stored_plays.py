"""The script that empties held-out plays stored before #3535 (SIP-0113 §10aj): entered at its
``withhold``, on the runtime's own registry over the memory store. Every scenario is invented."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from adapters.remote_execution.memory_worker_registry_store import MemoryWorkerRegistryStore
from squadops.remote_execution.registry import WorkerRegistry
from tests.unit.remote_execution.registry_contract import (
    PLAY,
    Clock,
    passing,
    registration,
    request,
)

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "withhold_stored_plays.py"
_spec = importlib.util.spec_from_file_location("withhold_stored_plays", _SCRIPT)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


async def _registry_with(*, settled: int, waiting: int) -> tuple[WorkerRegistry, list[str]]:
    registry, ids = WorkerRegistry(MemoryWorkerRegistryStore(), clock=Clock()), []
    session = await registry.register(registration("macbook", PLAY))
    for number in range(settled + waiting):
        queued = await registry.enqueue(
            request(task_id=f"task-{number}"),
            {"cycle_id": "set-1"},
            max_attempts=1,
            only_with_worker=False,
        )
        ids.append(queued.operation.operation_id)
        if number < settled:
            claim = await registry.claim(session.session_id)
            await registry.submit_result(claim.fence, passing())
    return registry, ids


async def test_a_preview_changes_nothing_and_an_apply_changes_each_play_named(capsys):
    """Bug caught: a preview that empties the plays, or an apply that prints what they held."""
    registry, ids = await _registry_with(settled=2, waiting=0)
    before = [await registry.operation(i) for i in ids]

    previewed = await script.withhold(registry, ids, apply=False)
    unchanged = [await registry.operation(i) for i in ids]
    applied = await script.withhold(registry, ids, apply=True)

    after = [await registry.operation(i) for i in ids]
    printed = capsys.readouterr().out
    assert (previewed, applied, unchanged) == (0, 0, before)
    assert all(o.result.records == () and o.request.scenario.assertions == () for o in after)
    ids_before = {o.request.scenario.scenario_id for o in before}
    assert not ids_before & {o.request.scenario.scenario_id for o in after}
    names = {n for o in before for n in (o.request.task_id, o.origin["cycle_id"])}
    assert not [n for n in names for o in after if n in f"{o.origin} {o.request} {o.result}"]
    assert printed.count("would be withheld") == 2 and printed.count("  withheld") == 2
    for operation in before:
        assert operation.request.task_id not in printed
        assert operation.request.scenario.document not in printed
        assert operation.request.scenario.scenario_id not in printed


async def test_one_play_that_cant_be_withheld_stops_them_all_before_any_is_changed(capsys):
    """Bug caught: a mistyped id found after the plays before it had been emptied for good."""
    registry, ids = await _registry_with(settled=1, waiting=1)
    before = await registry.operation(ids[0])

    refused = await script.withhold(registry, [*ids, "rop-none"], apply=True)

    assert refused == 1
    assert await registry.operation(ids[0]) == before
    said = capsys.readouterr().err
    assert f"{ids[1]}: queued, not settled" in said and "rop-none: no such operation" in said


async def test_after_a_restore_the_listed_plays_it_holds_are_emptied_and_the_rest_are_said(
    tmp_path, capsys
):
    """Bug caught: a backup taken before one of the listed plays existed refuses the whole list,
    and the plays it does hold keep their content."""
    registry, ids = await _registry_with(settled=1, waiting=0)
    names = tmp_path / "plays.txt"
    names.write_text(f"# a note\n\n{ids[0]}  # why\nrop-later\n")

    done = await script.withhold(registry, script.listed(names), apply=True, absent_is_fine=True)

    assert done == 0
    assert (await registry.operation(ids[0])).result.records == ()
    assert "rop-later  isn't in this database" in capsys.readouterr().out


async def test_a_listed_play_that_isnt_settled_still_stops_them_all(tmp_path):
    registry, ids = await _registry_with(settled=1, waiting=1)
    before = await registry.operation(ids[0])
    assert await script.withhold(registry, ids, apply=True, absent_is_fine=True) == 1
    assert await registry.operation(ids[0]) == before


@pytest.mark.parametrize("asked", [[], ["rop-1", "--listed"]])
def test_the_plays_are_named_or_the_lists_and_never_neither_or_both(asked, capsys):
    with pytest.raises(SystemExit):
        script.main(asked)
    assert "name the operations, or give --listed" in capsys.readouterr().err
