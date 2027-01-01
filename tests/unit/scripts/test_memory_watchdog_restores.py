"""The memory watchdog brings TensorFold back after it kills it (#3910, SIP-0111 §9zd).

What bug would this catch? A watchdog that kills TensorFold under memory pressure and stops there,
so every cycle fails until someone starts it again; one that starts it again and again, which hides
a memory problem of TensorFold's own; and a kill that waits for, or depends on, anything.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "dev" / "ops"))
_spec = importlib.util.spec_from_file_location(
    "memory_watchdog", ROOT / "scripts/dev/ops/memory_watchdog.py"
)
watchdog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(watchdog)

GIB = 2**30
RECIPE = Path("infra/tensorfold/recipes/qwen27b-mlx4.yaml")


class _Box:
    """What the watchdog runs on the host, faked: docker, and the switch's restoration."""

    def __init__(self, monkeypatch, tmp_path, *, restore=None, recipe=lambda: RECIPE):
        self.calls: list[str] = []
        self.restores: list[list[str]] = []
        self.restore = restore or _exits(0, '{"step": "done", "command": "restore"}')
        self.records = tmp_path
        #: An engineering session on the host, and whether this service may end it.
        self.session, self.may_end = "inactive", True
        monkeypatch.setattr(watchdog, "resident_recipe", recipe)
        monkeypatch.setattr(watchdog, "meminfo", lambda: (10 * GIB, 0))
        monkeypatch.setattr(watchdog, "tensorfold_running", lambda: True)
        monkeypatch.setattr(watchdog.time, "sleep", lambda s: None)
        monkeypatch.setattr(watchdog.subprocess, "run", self._run)
        self.started(monkeypatch, "20261229T000000Z")

    def started(self, monkeypatch, at: str) -> None:
        """The service's start: each watch writes a record of its own."""
        monkeypatch.setattr(watchdog, "LOG", self.records / f"{at}-watchdog.jsonl")

    def _run(self, cmd, **kw):
        if cmd[0] == "systemctl":
            if "kill" in cmd:
                self.calls.append("end session")
                if self.may_end:
                    self.session = "inactive"
            return subprocess.CompletedProcess(cmd, 0, f"{self.session}\n", "")
        if cmd[0] == sys.executable:
            self.calls.append("restore")
            self.restores.append(cmd[1:])
            return self.restore(cmd)
        self.calls.append(" ".join(cmd[:2]))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def pressure(self, readings: int = 2) -> None:
        """Two readings under the floor, through ``watch_once``: one kill."""
        low, base = 0, 0
        for _ in range(readings):
            low, base = watchdog.watch_once(low, base, 12 * GIB, 2 * GIB, 24 * GIB)

    def lines(self) -> list[dict]:
        return [
            json.loads(line)
            for path in sorted(self.records.glob("*-watchdog.jsonl"))
            for line in path.read_text().splitlines()
        ]


def _exits(code, said):
    return lambda cmd: subprocess.CompletedProcess(cmd, code, said, "")


def _hangs(cmd):
    raise subprocess.TimeoutExpired(cmd, watchdog.RESTORE_TIMEOUT_SECONDS)


def test_a_kill_is_followed_by_a_restoration_of_the_recipe_that_was_serving(monkeypatch, tmp_path):
    box = _Box(monkeypatch, tmp_path)

    box.pressure()

    assert box.calls == ["docker kill", "restore"]
    assert box.restores == [[str(watchdog.SWITCH), "restore", str(RECIPE)]]
    lines = box.lines()
    assert [x["event"] for x in lines] == ["killing_tensorfold", "killed_tensorfold", "restored"]
    assert lines[0]["reason"] == "memory floor"
    assert lines[0]["recipe"] == str(RECIPE)


def test_a_restoration_whose_deploy_was_not_recorded_is_not_written_as_restored(
    monkeypatch, tmp_path
):
    """Bug caught: exit 4 (serving, the record not written) logged as a whole restoration."""
    box = _Box(monkeypatch, tmp_path, restore=_exits(4, '{"step": "deploy_record_failed"}'))

    box.pressure()

    assert [x["event"] for x in box.lines()][-1] == "restored_not_recorded"
    assert "docker rm" not in box.calls


@pytest.mark.parametrize(
    ("restore", "reason", "removed"),
    [
        (_exits(3, '{"step": "RESTORATION_FAILED"}'), "start_failed", False),
        (_exits(6, '{"step": "RESTORATION_FAILED"}'), "memory_not_released", False),
        (_exits(5, '{"step": "busy"}'), "start_failed", False),
        (_exits(1, "Traceback"), "start_failed", True),
        (_hangs, "start_failed", True),
    ],
    ids=["start failed", "memory not released", "a switch holds the lock", "crashed", "hung"],
)
def test_a_restoration_that_does_not_bring_it_back_is_written_as_left_stopped(
    monkeypatch, tmp_path, restore, reason, removed
):
    """Bug caught: a failed restoration logged as one that worked, or a container that failed its
    start left for Docker to restart. The switch removes its own; the watchdog removes what a
    switch that died could not, and leaves alone what another switch holds."""
    box = _Box(monkeypatch, tmp_path, restore=restore)

    box.pressure()

    last = box.lines()[-1]
    assert (last["event"], last["reason"], last["recipe"]) == ("left_stopped", reason, str(RECIPE))
    assert ("docker rm" in box.calls) is removed


@pytest.mark.parametrize("restarted", [False, True], ids=["same watch", "after a service restart"])
def test_a_second_kill_within_the_hour_leaves_the_engine_stopped(monkeypatch, tmp_path, restarted):
    """Bug caught: TensorFold's own memory is the cause, and the watchdog starts it again and again;
    or a restart of the service forgets the first kill."""
    box = _Box(monkeypatch, tmp_path)
    box.pressure()
    if restarted:
        box.started(monkeypatch, "20261229T001000Z")
    box.calls.clear()

    box.pressure()

    assert box.calls == ["docker kill", "docker inspect", "docker logs", "docker rm"]
    last = box.lines()[-1]
    assert (last["event"], last["reason"]) == ("left_stopped", "second_kill")


def test_a_kill_more_than_an_hour_after_the_last_is_restored(monkeypatch, tmp_path):
    then = datetime.now(UTC) - timedelta(minutes=61)
    (tmp_path / "20261228T220000Z-watchdog.jsonl").write_text(
        json.dumps({"at": then.isoformat(), "event": "killed_tensorfold"}) + "\nnot json\n"
    )
    box = _Box(monkeypatch, tmp_path)

    box.pressure()

    assert box.calls == ["docker kill", "restore"]


@pytest.mark.parametrize(
    ("readings", "calls"),
    [(2, ["end session"]), (3, ["end session", "docker kill", "restore"])],
    ids=["it was enough", "it wasn't"],
)
def test_an_engineering_session_gives_way_before_the_engine(monkeypatch, tmp_path, readings, calls):
    """Bug caught: a builder's machine fills the memory, and the watchdog stops the engine for it."""
    box = _Box(monkeypatch, tmp_path)
    box.session = "active"

    box.pressure(readings)

    assert box.calls == calls
    assert [x["event"] for x in box.lines()][:2] == ["ending_session", "ended_session"]


def test_a_session_that_cant_be_ended_doesnt_hold_the_kill(monkeypatch, tmp_path):
    """Bug caught: the host runs out of memory while the watchdog waits for a session it may not end."""
    monkeypatch.setattr(watchdog, "SESSION_GONE_SECONDS", 0)
    box = _Box(monkeypatch, tmp_path)
    box.session, box.may_end = "active", False

    box.pressure()

    assert box.calls == ["end session", "docker kill", "restore"]
    assert "session_not_ended" in [x["event"] for x in box.lines()]


def test_the_engine_stays_when_the_memory_is_back_before_the_session_has_cleared_up(
    monkeypatch, tmp_path
):
    """Bug caught: the machine is gone, its service takes longer than the watchdog waits, and the engine is
    stopped for memory that is free again."""
    monkeypatch.setattr(watchdog, "SESSION_GONE_SECONDS", 0)
    box = _Box(monkeypatch, tmp_path)
    box.session, box.may_end = "active", False
    monkeypatch.setattr(
        watchdog, "meminfo", lambda: ((60 if "end session" in box.calls else 10) * GIB, 0)
    )

    box.pressure(3)

    assert box.calls == ["end session"]


def _raises():
    raise OSError("docker: cannot connect")


@pytest.mark.parametrize("read", ["nothing", "raises", "hangs"])
def test_a_recipe_that_cannot_be_read_does_not_hold_the_kill(monkeypatch, tmp_path, read):
    """Bug caught: the kill waits on the docker call that reads the recipe, or an error there stops
    it: the host runs out of memory while the watchdog asks what to start again."""
    release = threading.Event()
    recipe = {"nothing": lambda: None, "raises": _raises, "hangs": release.wait}[read]
    monkeypatch.setattr(watchdog, "RECIPE_READ_SECONDS", 0.05)
    box = _Box(monkeypatch, tmp_path, recipe=recipe)

    try:
        box.pressure()
    finally:
        release.set()

    assert box.calls == ["docker kill", "docker inspect", "docker logs", "docker rm"]
    last = box.lines()[-1]
    assert (last["event"], last["reason"], last["recipe"]) == (
        "left_stopped",
        "recipe_unknown",
        None,
    )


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
    TensorFold without bringing it back (it calls ``act``, which does), acting on Ollama, on a
    single dip under the floor, or on swap that another service filled."""
    now = []
    monkeypatch.setattr(watchdog, "meminfo", lambda: now[0])
    monkeypatch.setattr(watchdog, "LOG", tmp_path / "watchdog.jsonl")
    monkeypatch.setattr(watchdog, "tensorfold_running", lambda: tensorfold)
    monkeypatch.setattr(watchdog, "session_open", lambda: False)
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
    monkeypatch.setattr(watchdog, "session_open", lambda: False)

    low, base = 0, int(0.19 * GIB)
    for _ in range(3):
        low, base = watchdog.watch_once(low, base, 12 * GIB, 2 * GIB, 24 * GIB)

    lines = [json.loads(x) for x in (tmp_path / "watchdog.jsonl").read_text().splitlines()]
    assert [
        (x["event"], x["mem_available_gib"], x["swap_used_gib"], x["swap_base_gib"]) for x in lines
    ] == [("swap_climb_not_acted_on", 77.1, 2.51, 0.19)]
