#!/usr/bin/env python3
"""The unified-memory watchdog (SIP-0111 §5.6, #2199; a host service from #2288).

Exhausting the Spark's unified memory can freeze the host, and a frozen host stops everything until someone
reboots it. This runs apart from the switch and the harness, so it acts when they cannot: when MemAvailable
stays under the floor, or swap climbs while memory is low, it kills TensorFold's container, then starts it again
on the recipe that was serving (``engine_switch.py restore RECIPE``, SIP-0111 §9zd). It never starts Ollama and
moves no client: a person who wants Ollama asks for it (``engine_switch.py to-ollama``).

It brings TensorFold back once an hour at most. A second kill within 60 minutes, a recipe it couldn't read,
memory that doesn't come back and a start or a check that fails each leave the engine stopped, no container
behind, and ``left_stopped`` with the reason in the record. ``squadops doctor`` fails while it is so.

**An engineering session gives way first** (SIP-0120 §3.6). Its machine's memory comes from the same pool, so while
one is open this ends it before it touches the engine, and reads again. The engine is stopped only if that wasn't
enough.

It runs always, as the host service ``squadops-memory-watchdog`` (``infra/systemd/``, installed once per
machine with ``scripts/dev/ops/install_host_unit.sh``), and acts only while TensorFold runs.

    memory_watchdog.py [--floor-gib 12] [--swap-climb-gib 2] [--swap-low-gib 24] [--interval 2]

A climb alone isn't the host running out (#3900). A service held to a memory limit of its own fills swap on a
host with plenty free. So a climb counts only under ``--swap-low-gib``; above it, it is written down.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from engine_switch import (
    LOCK_WAIT_SECONDS,
    NOT_RELEASED,
    RECORDS,
    RESTORE_SECONDS,
    TF_CONTAINER,
    remove_tensorfold,
    resident_recipe,
)

GIB = 2**30
#: One record per watch, named for the moment it began like every engine record, so the release's
#: records carry it (``attach_release_records.py`` takes engine records by the day they began).
LOG = RECORDS / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-watchdog.jsonl"
SWITCH = Path(__file__).with_name("engine_switch.py")
#: The restoration waits for a switch in progress (its lock), then for memory, then loads.
RESTORE_TIMEOUT_SECONDS = LOCK_WAIT_SECONDS + RESTORE_SECONDS + 300
#: A builder's throwaway machine, one at a time. ``setup.sh`` installs it and lets this service's account end it.
SESSION_UNIT = "squadops-test-session.service"
SESSION_GONE_SECONDS = 15
#: The longest the kill is held while the running container's recipe is read.
RECIPE_READ_SECONDS = 5
#: A second kill this soon after the last leaves the engine stopped: TensorFold's own memory may
#: be the cause, and starting it again and again would hide that.
REPEAT_WINDOW = timedelta(minutes=60)


def meminfo() -> tuple[int, int]:
    info = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        info[key] = int(value.split()[0]) * 1024
    return info["MemAvailable"], info["SwapTotal"] - info["SwapFree"]


def log(event: str, **fields) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    available, swap = meminfo()
    line = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "event": event,
        "mem_available_gib": round(available / GIB, 1),
        "swap_used_gib": round(swap / GIB, 2),
        **fields,
    }
    with LOG.open("a") as f:
        f.write(json.dumps(line) + "\n")


def tensorfold_running() -> bool:
    proc = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", TF_CONTAINER],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def session_open() -> bool:
    """Does a builder's machine run, start or end? An answer that doesn't come in time is no."""
    try:
        proc = subprocess.run(
            ["systemctl", "show", SESSION_UNIT, "-p", "ActiveState", "--value"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.stdout.strip() in ("active", "activating", "deactivating")


def end_session(reason: str) -> bool:
    """Ends the builder's machine at once: its memory is wanted now, so nothing asks it for its evidence. Its
    own service then clears up and writes its record. Returns whether the machine is gone."""
    log("ending_session", reason=reason)
    said = ""
    try:
        proc = subprocess.run(
            [
                "systemctl",
                "--no-ask-password",
                "kill",
                "--kill-whom=main",
                "--signal=SIGKILL",
                SESSION_UNIT,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        said = proc.stderr.strip()[-300:]
    except (subprocess.TimeoutExpired, OSError) as exc:
        said = str(exc)[:300]
    until = time.monotonic() + SESSION_GONE_SECONDS
    while session_open():
        if time.monotonic() > until:
            log("session_not_ended", said=said)
            return False
        time.sleep(0.5)
    log("ended_session")
    return True


def serving_recipe() -> Path | None:
    """The running container's recipe, or ``None`` when it can't be read in time. Read on a thread
    of its own, so a docker that doesn't answer never holds the kill."""
    found: list[Path | None] = []

    def read() -> None:
        try:
            found.append(resident_recipe())
        except Exception as exc:  # whatever went wrong, the kill goes ahead
            log("recipe_unreadable", error=str(exc)[:300])

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(RECIPE_READ_SECONDS)
    return found[0] if found else None


def killed_recently() -> bool:
    """Did a watchdog kill TensorFold within ``REPEAT_WINDOW``? Read from every watch's record, so
    a restart of the service doesn't forget it."""
    since = datetime.now(UTC) - REPEAT_WINDOW
    for record in LOG.parent.glob("*-watchdog.jsonl"):
        for text in record.read_text().splitlines():
            try:
                line = json.loads(text)
                if line["event"] == "killed_tensorfold" and (
                    datetime.fromisoformat(line["at"]) >= since
                ):
                    return True
            except (ValueError, KeyError, TypeError):
                continue  # a line cut short when the host went down
    return False


def remove_container() -> None:
    try:
        remove_tensorfold(LOG.with_suffix(".tensorfold.log"))
    except (subprocess.TimeoutExpired, OSError) as exc:
        log("removal_failed", error=str(exc)[:300])


def leave_stopped(reason: str, recipe: Path | None, **fields) -> None:
    log("left_stopped", reason=reason, recipe=str(recipe) if recipe else None, **fields)


def restore(recipe: Path) -> None:
    """``engine_switch.py restore``, and what came of it. It removes a container whose start or
    check failed; one is removed here only when it didn't get that far."""
    try:
        proc = subprocess.run(
            [sys.executable, str(SWITCH), "restore", str(recipe)],
            capture_output=True,
            text=True,
            timeout=RESTORE_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        remove_container()
        leave_stopped("start_failed", recipe, said=str(exc)[:300])
        return
    said = (proc.stderr or proc.stdout).strip()[-300:]
    # 0: serving and recorded, or nothing to restore; 4: serving, the deploy not recorded.
    if proc.returncode in (0, 4):
        event = "restored" if proc.returncode == 0 else "restored_not_recorded"
        log(event, exit_code=proc.returncode, said=proc.stdout.strip()[-300:])
        return
    reason = "memory_not_released" if proc.returncode == NOT_RELEASED else "start_failed"
    # 3 and NOT_RELEASED cleaned up under the lock; 5 means a switch holds it, and the container
    # there now may be that switch's. Anything else is a crash, which cleaned up nothing.
    if proc.returncode not in (3, 5, NOT_RELEASED):
        remove_container()
    leave_stopped(reason, recipe, exit_code=proc.returncode, said=said)


def act(reason: str) -> None:
    """Kill TensorFold, then start it again on the recipe that was serving, once an hour at most
    (SIP-0111 §9zd). A start that fails is logged and the watch goes on."""
    recipe = serving_recipe()
    log("killing_tensorfold", reason=reason, recipe=str(recipe) if recipe else None)
    subprocess.run(["docker", "kill", TF_CONTAINER], capture_output=True, timeout=60)
    repeated = killed_recently()  # read before this kill is written
    log("killed_tensorfold")
    if repeated or recipe is None:
        remove_container()
        leave_stopped("second_kill" if repeated else "recipe_unknown", recipe)
        return
    restore(recipe)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--floor-gib", type=float, default=12.0)
    parser.add_argument("--swap-climb-gib", type=float, default=2.0)
    parser.add_argument("--swap-low-gib", type=float, default=24.0)
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    floor = args.floor_gib * GIB
    _, swap_base = meminfo()
    low = 0
    log(
        "watching",
        floor_gib=args.floor_gib,
        swap_low_gib=args.swap_low_gib,
        swap_base_gib=round(swap_base / GIB, 2),
    )
    climb, swap_low = args.swap_climb_gib * GIB, args.swap_low_gib * GIB
    while True:
        low, swap_base = watch_once(low, swap_base, floor, climb, swap_low)
        time.sleep(args.interval)


def watch_once(
    low: int, swap_base: int, floor: float, climb: float, swap_low: float
) -> tuple[int, int]:
    """One reading: when MemAvailable has stayed under the floor for two readings, or swap has climbed with
    MemAvailable under ``swap_low``, an open engineering session is ended and the next reading decides
    again. With none open, TensorFold is killed and brought back (``act``) while it runs. Returns the next
    readings' count of low ones and swap baseline."""
    available, swap = meminfo()
    low = low + 1 if available < floor else 0
    climbed = swap - swap_base > climb
    short = low >= 2 or (climbed and available < swap_low)
    if short and session_open():
        if end_session("memory floor" if low >= 2 else "swap climb"):
            # One more reading under the floor is enough for the engine: the host has waited once already.
            return 1, meminfo()[1]
        # Its service still clears up, and the machine's memory may be back all the same.
        available = meminfo()[0]
        short = available < floor or (climbed and available < swap_low)
    if short and tensorfold_running():
        act("memory floor" if low >= 2 else "swap climb")
        time.sleep(10)
        return 0, meminfo()[1]
    if climbed:
        # Memory is free, or nothing of ours is running: written down, and watched from here on.
        log("swap_climb_not_acted_on", swap_base_gib=round(swap_base / GIB, 2))
        return low, swap
    return low, swap_base


if __name__ == "__main__":
    main()
