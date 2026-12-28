"""The memory watchdog restores Ollama after it kills TensorFold (#2288).

What bug would this catch? A watchdog that kills TensorFold under memory pressure and stops there:
the clients stay on a dead engine and every cycle fails until someone runs the switch back. And a
restoration that failed logged as one that worked.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.scripts import meminfo_reading

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "dev" / "ops"))
_spec = importlib.util.spec_from_file_location(
    "memory_watchdog", ROOT / "scripts/dev/ops/memory_watchdog.py"
)
watchdog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(watchdog)


def _answering(restore):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd[-1] if cmd[0] == sys.executable else " ".join(cmd[:2]))
        if cmd[0] == sys.executable:
            return restore(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return calls, run


def _restore_exits(code, said):
    return lambda cmd: subprocess.CompletedProcess(cmd, code, said, "")


def _restore_hangs(cmd):
    raise subprocess.TimeoutExpired(cmd, watchdog.RESTORE_TIMEOUT_SECONDS)


@pytest.mark.parametrize(
    ("restore", "event"),
    [
        (_restore_exits(0, '{"step": "done", "command": "restore"}'), "restored"),
        (_restore_exits(4, '{"step": "done", "command": "restore"}'), "restored"),
        (_restore_exits(3, '{"step": "RESTORATION_FAILED"}'), "restoration_failed"),
        (_restore_hangs, "restoration_failed"),
    ],
    ids=["restored", "restored, unrecorded", "restoration failed", "restoration hung"],
)
def test_a_kill_is_followed_by_the_restoration_and_its_outcome_is_logged(
    monkeypatch, tmp_path, restore, event
):
    monkeypatch.setattr(watchdog, "LOG", tmp_path / "watchdog.jsonl")
    # Each log line carries the memory, read from /proc/meminfo: a known reading on every
    # platform, macOS included, which has no /proc (#2976).
    meminfo_reading.install(monkeypatch, watchdog, tmp_path)
    calls, run = _answering(restore)
    monkeypatch.setattr(watchdog.subprocess, "run", run)

    watchdog.act("memory floor")

    lines = [json.loads(x) for x in (tmp_path / "watchdog.jsonl").read_text().splitlines()]
    assert calls == ["docker kill", "restore"]
    assert [x["event"] for x in lines] == ["killing_tensorfold", "killed_tensorfold", event]
    assert lines[0]["reason"] == "memory floor"
    assert {(x["mem_available_gib"], x["swap_used_gib"]) for x in lines} == {
        (meminfo_reading.MEM_AVAILABLE_GIB, meminfo_reading.SWAP_USED_GIB)
    }


GIB = 2**30


@pytest.mark.parametrize(
    ("readings", "tensorfold", "acted"),
    [
        ([(10 * GIB, 0), (10 * GIB, 0)], True, ["memory floor"]),
        ([(10 * GIB, 0), (30 * GIB, 0)], True, []),  # one low reading is a dip, not a floor
        ([(10 * GIB, 0), (10 * GIB, 0)], False, []),  # Ollama serving: nothing of ours to stop
        ([(20 * GIB, 3 * GIB)], True, ["swap climb"]),
        # #3900: another service at a limit of its own filled swap, and the host had 77 GiB free.
        ([(77.1 * GIB, 2.51 * GIB), (69 * GIB, 4.42 * GIB), (72 * GIB, 4.42 * GIB)], True, []),
        # #1177: memory gone, swap filling. The climb is seen before the floor's second reading.
        ([(30 * GIB, 0), (7.8 * GIB, 8 * GIB)], True, ["swap climb"]),
        # A climb with memory free doesn't hide the next one, when memory is low.
        ([(77 * GIB, 3 * GIB), (20 * GIB, 6 * GIB)], True, ["swap climb"]),
        # Swap that stays in use is no climb when memory falls later.
        ([(77 * GIB, 3 * GIB), (20 * GIB, 3 * GIB)], True, []),
    ],
    ids=[
        "two low readings",
        "one low reading",
        "on ollama",
        "swap climb while low",
        "swap climb with memory free",
        "memory gone and swap filling",
        "a second climb, while low",
        "old swap, memory low later",
    ],
)
def test_the_watch_acts_only_on_a_held_floor_or_a_climb_while_low_and_tensorfold_runs(
    monkeypatch, tmp_path, readings, tensorfold, acted
):
    """Entered at ``watch_once``, the step the service's loop runs. Bug caught: the loop killing
    TensorFold without restoring (it calls ``act``, which restores), acting on Ollama, on a
    single dip under the floor, or on swap that another service filled."""
    now = []
    monkeypatch.setattr(watchdog, "meminfo", lambda: now[0])
    monkeypatch.setattr(watchdog, "LOG", tmp_path / "watchdog.jsonl")
    monkeypatch.setattr(watchdog, "tensorfold_running", lambda: tensorfold)
    monkeypatch.setattr(watchdog.time, "sleep", lambda s: None)
    seen = []
    monkeypatch.setattr(watchdog, "act", seen.append)

    low, base = 0, 0
    for reading in readings:
        now[:] = [reading]
        low, base = watchdog.watch_once(low, base, 12 * GIB, 2 * GIB, 24 * GIB)

    assert seen == acted


def test_a_climb_with_memory_free_is_written_down_once(monkeypatch, tmp_path):
    """Bug caught: a climb that nobody can read about afterwards, or a line every two seconds for as
    long as the swap stays in use."""
    monkeypatch.setattr(watchdog, "LOG", tmp_path / "watchdog.jsonl")
    monkeypatch.setattr(watchdog, "meminfo", lambda: (int(77.1 * GIB), int(2.51 * GIB)))
    monkeypatch.setattr(watchdog, "tensorfold_running", lambda: True)

    low, base = 0, int(0.19 * GIB)
    for _ in range(3):
        low, base = watchdog.watch_once(low, base, 12 * GIB, 2 * GIB, 24 * GIB)

    lines = [json.loads(x) for x in (tmp_path / "watchdog.jsonl").read_text().splitlines()]
    assert [
        (x["event"], x["mem_available_gib"], x["swap_used_gib"], x["swap_base_gib"]) for x in lines
    ] == [("swap_climb_not_acted_on", 77.1, 2.51, 0.19)]
