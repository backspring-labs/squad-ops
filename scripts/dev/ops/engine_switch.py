#!/usr/bin/env python3
"""Switch the Spark's inference engine between Ollama and TensorFold, failing closed (SIP-0111 §5.6, #2199).

Both engines are containers (#2249): Ollama is the deploy's ``ollama`` service, TensorFold is started here
from a pinned recipe (``infra/tensorfold/recipes/*.yaml``). Only one is ever resident.

    engine_switch.py to-tensorfold RECIPE   the switch, steps 1-7; a failure restores what served (#3353)
    engine_switch.py to-tensorfold RECIPE --measure-only
                                            steps 1-6, the clients left where they are: a candidate's
                                            measurement, whose served id the adapter refuses
    engine_switch.py to-ollama              restoration: TensorFold stopped and released, then Ollama
    engine_switch.py restore RECIPE         for the memory watchdog after it killed TensorFold (§9zd):
                                            TensorFold started again on RECIPE and checked, no client
                                            moved, Ollama never started, no refusal for work on the box
    engine_switch.py status                 what is resident, and the memory

The steps (§5.6):
1. Hold the box: no run running, queued or paused, and no campaign open. With Ollama stopped the runtime
   cannot read the box, so every launch is refused until Ollama is back (§24an).
2. Nothing to drain: step 1 refuses a box with work on it.
3. Stop the old engine.
4. Confirm the release: no GPU compute process resident, MemAvailable >= 90 GiB.
5. Start TensorFold from the recipe.
6. Authenticate and verify: the served id, the window (``/tokenize``'s ``max_model_len``) and the recipe's
   own command line; MemAvailable >= 16 GiB after the load.
7. One healthy generation; then the clients move, together (provider, URL, key, model): every running
   model client is recreated with ``docker-compose.tensorfold.yml`` appended to the deploy's
   ``COMPOSE_FILE``, and one generation runs through the deployed adapter from inside an agent. The
   switch back recreates them without it. A restoration moves them back too, whatever step failed.

Every step is a JSON line in the record (``var/engine_switch/<utc>.jsonl`` under the main checkout).

One switch runs at a time on the host: each command that moves an engine takes ``LOCK`` first, and
waits for one in progress (#2288). The watchdog's restoration therefore never runs beside a switch's
own, and a switch that fails restores what served itself.

A switch that completes, and a restoration that brings an engine up, then write a deploy record of what runs
(``record_deploy.sh``, #2284): the engine and every model client changed, so the rebuild's record no
longer describes the deploy. A switch that completed but could not record exits 4, so the stale
record is never silent.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checkouts import main_checkout  # noqa: E402

from squadops.llm.tensorfold_recipe import (  # noqa: E402
    RECIPES_DIR,
    known_recipes,
    running_recipe,
    serve_args,
)

#: The records go under the main checkout, whichever checkout runs the switch (scripts/dev/checkouts.py).
MAIN = main_checkout(Path(__file__).resolve().parents[3])
RECORDS = MAIN / "var" / "engine_switch"
#: Taken by every command that moves an engine (#2288). The kernel releases it when its holder dies.
LOCK = RECORDS / ".switch.lock"
#: A switch to TensorFold takes about 30 s with its kernels cached, and a first start compiles them.
LOCK_WAIT_SECONDS = 2700
TF_CONTAINER = "squadops-tensorfold"
#: The pinned recipes (SIP-0111 §5.6), in the main checkout.
RECIPES = MAIN / RECIPES_DIR
TF_PORT = 8090
TF_URL = f"http://127.0.0.1:{TF_PORT}"
OLLAMA_URL = "http://127.0.0.1:11434"
#: The checkpoints' cache, outside every checkout.
TF_HOME = Path.home() / "tensorfold"
#: The server's key file (``label: key``), written from the deploy's SQUADOPS_TENSORFOLD_API_KEY by
#: ``deploy_credentials.py`` (#2006): one home, so a rotation reaches the server and every client.
KEY_FILE = MAIN / "secrets" / "tensorfold_api_key.txt"
#: The clients' side of the switch (§5.6 step 7), appended to the deploy's COMPOSE_FILE while
#: TensorFold serves; and the name the squad reaches it by on its network.
TF_OVERLAY = "docker-compose.tensorfold.yml"
TF_ALIAS = "tensorfold"
SQUADNET = "squadnet"
#: The agent the clients' generation runs from: one container, through the deployed adapter.
PROBE_AGENT = "squadops-max"
#: Its image carries the revision the deploy was built from (``rebuild_and_deploy.sh``).
RUNTIME_CONTAINER = "squadops-runtime-api"
REVISION_LABEL = "org.opencontainers.image.revision"

#: SIP-0111 §5.6 (Q7): the floors, as squadops.campaigns.box defines them.
GIB = 2**30
FLOOR_BEFORE_LOAD = 90 * GIB
FLOOR_AFTER_LOAD = 16 * GIB
#: After a memory kill (SIP-0111 §9zd): the wait for the floor before the load, and that wait and
#: the load together, which stay inside the 15 minutes a cycle waits for its model server (§9zb).
RELEASE_AFTER_KILL_SECONDS = 600
RESTORE_SECONDS = 900
#: In ``RECORDS``: a restored engine whose deploy isn't recorded. ``record_deploy.sh`` removes it.
UNRECORDED_DEPLOY = "deploy_unrecorded"
#: ``restore``'s exit status when the memory didn't come back, so the watchdog can say so.
NOT_RELEASED = 6


class SwitchBusy(RuntimeError):
    """Another switch held the engine past the wait. Nothing was touched, so nothing is restored."""


@contextmanager
def switch_lock() -> Iterator[None]:
    """The host's one switch at a time (#2288), waited for rather than refused: the watchdog's
    restoration must still run once a switch in progress has finished."""
    wait = LOCK_WAIT_SECONDS
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a") as handle:
        give_up = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= give_up:
                    raise SwitchBusy(f"another switch held the engine for {wait:.0f}s") from None
                time.sleep(1)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class SwitchFailed(RuntimeError):
    """A step of the switch failed; the caller restores Ollama."""


class SwitchRefused(SwitchFailed):
    """The switch was refused before anything was stopped: the box isn't free. Nothing changed,
    so nothing is restored (2026-11-30: a refused switch fell back to Ollama all the same)."""


@dataclass
class Record:
    path: Path
    started: float = field(default_factory=time.monotonic)

    def write(self, step: str, **fields: Any) -> None:
        line = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "t": round(time.monotonic() - self.started, 1),
            "step": step,
            **memory(),
            **fields,
        }
        with self.path.open("a") as f:
            f.write(json.dumps(line) + "\n")
        print(json.dumps(line), flush=True)


def memory() -> dict[str, float]:
    info = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        info[key] = int(value.split()[0]) * 1024
    return {
        "mem_available_gib": round(info["MemAvailable"] / GIB, 1),
        "swap_used_gib": round((info["SwapTotal"] - info["SwapFree"]) / GIB, 2),
    }


def mem_available() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    raise SwitchFailed("MemAvailable unreadable: residency unknown")


def run(*cmd: str, check: bool = True, timeout: float = 120) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise SwitchFailed(
            f"{' '.join(cmd[:4])} exited {proc.returncode}: {proc.stderr.strip()[-300:]}"
        )
    return proc


def gpu_compute_processes() -> list[str]:
    """Every GPU compute process, as nvidia-smi lists it. Unreadable residency fails closed."""
    proc = run(
        "nvidia-smi", "--query-compute-apps=pid,process_name", "--format=csv,noheader", check=False
    )
    if proc.returncode != 0:
        raise SwitchFailed(f"GPU residency unknown: nvidia-smi exited {proc.returncode}")
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def psql(sql: str) -> str:
    return run(
        "docker",
        "exec",
        "squadops-postgres",
        "psql",
        "-U",
        "squadops",
        "-d",
        "squadops",
        "-At",
        "-c",
        sql,
    ).stdout.strip()


def box_work() -> list[str]:
    """What holds the box: runs in flight, open campaigns, a lease and running replays. Empty
    means the switch may hold it."""
    held = []
    runs = psql("select count(*) from cycle_runs where status in ('running','queued','paused')")
    if runs != "0":
        held.append(f"{runs} run(s) running, queued or paused")
    campaigns = psql("select count(*) from campaigns where state <> 'completed'")
    if campaigns != "0":
        held.append(f"{campaigns} campaign(s) open")
    # SIP-0109 §24dw (#2287): the operator's lease, or the supervisor's, holds the box for its
    # holder's inference, so the engine it runs on isn't the switch's to move. A deploy's (§24fu)
    # has no expiry and holds until it is given back.
    lease = psql(
        "select holder || ' (' || held_by || ')' || coalesce(' until ' || "
        "to_char(expires_at at time zone 'UTC', 'HH24:MI:SS') || 'Z', ', until it is given back,') "
        "from box_lease where holder <> 'squad' and (expires_at is null or expires_at > now())"
    )
    if lease:
        held.append(f"the {lease} holds the box's lease")
    # SIP-0110 §5av (#3205): a replay the runtime is running authors on the engine, in no run
    # and no campaign. A switch under it would end it interrupted.
    # A database migrated before the replay store holds no such table, and so no replay.
    if psql("select to_regclass('public.memory_replays') is not null") == "t":
        replays = psql("select count(*) from memory_replays where state = 'running'")
        if replays != "0":
            held.append(f"{replays} replay(s) running")
    return held


def compose(
    *args: str, timeout: float = 600, files: str | None = None
) -> subprocess.CompletedProcess:
    """``docker compose`` in the main checkout; ``files`` replaces the deploy's COMPOSE_FILE."""
    return subprocess.run(
        ["docker", "compose", *args],
        cwd=MAIN,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, "COMPOSE_FILE": files} if files else None,
    )


def resident_recipe() -> Path | None:
    """The recipe the running TensorFold container serves, read from its own command line and
    image (#3353), or ``None`` when none runs or no recipe is exactly what runs. A failed switch
    restores it, so a rollback lands on the recipe that was serving, not on another engine."""
    if not container_running(TF_CONTAINER):
        return None
    proc = run("docker", "inspect", TF_CONTAINER, check=False)
    if proc.returncode != 0:
        return None
    [info] = json.loads(proc.stdout)
    found = running_recipe(
        info.get("Args") or [], (info.get("Config") or {}).get("Image", ""), known_recipes(RECIPES)
    )
    return RECIPES / found.path if found else None


def container_running(name: str) -> bool:
    proc = run("docker", "inspect", "-f", "{{.State.Running}}", name, check=False)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def startup_failure(name: str) -> str | None:
    """Why a starting container can't come up, or None while it still may. Docker reports a
    container in a restart loop as running between attempts, so its restart count is what tells an
    engine that refused its command line from one still loading (#3405: a refused flag
    restart-looped for the whole 2,400 s ready timeout, 2026-12-02). The engine's last lines go in
    the failure, since they are the reason."""
    proc = run(
        "docker",
        "inspect",
        "-f",
        "{{.State.Running}} {{.State.Restarting}} {{.RestartCount}}",
        name,
        check=False,
    )
    fields = proc.stdout.split()
    if proc.returncode != 0 or len(fields) != 3 or fields[0] != "true":
        why = "tensorfold exited during startup"
    elif fields[1] == "true" or fields[2] != "0":
        why = f"tensorfold exited during startup and Docker restarted it ({fields[2]} restarts)"
    else:
        return None
    logs = run("docker", "logs", "--tail", "20", name, check=False)
    said = [line.strip() for line in (logs.stdout + logs.stderr).splitlines() if line.strip()]
    return f"{why}: {' | '.join(said[-3:])[-350:]}" if said else f"{why} (its log is empty)"


class MemoryNotReleased(SwitchFailed):
    """The memory an engine held didn't come back before a load could begin."""


@contextmanager
def deadline_held():
    """``deadline``'s alarm held back until the block ends, where it then fires: for a step whose
    outcome has to be known before anything is cleaned up."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


@contextmanager
def deadline(seconds: float, what: str) -> Iterator[None]:
    """``SwitchFailed`` when the block runs past ``seconds``, whatever it is blocked in: each
    command and request has a timeout of its own, and theirs add up past a bound on the whole."""

    def expired(signum, frame):
        raise SwitchFailed(f"{what} took longer than {seconds:.0f}s")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def wait_released(rec: Record, step: str, timeout: float = 180) -> None:
    """Step 4: nothing on the GPU and the before-load floor met, or the switch fails."""
    deadline = time.monotonic() + timeout
    while True:
        procs = gpu_compute_processes()
        available = mem_available()
        if not procs and available >= FLOOR_BEFORE_LOAD:
            rec.write(step, released=True)
            return
        if time.monotonic() > deadline:
            raise MemoryNotReleased(
                f"memory not released: {len(procs)} GPU process(es) {procs[:3]}, "
                f"MemAvailable {available / GIB:.1f} GiB < {FLOOR_BEFORE_LOAD / GIB:.0f}"
            )
        time.sleep(3)


# --- Ollama ---------------------------------------------------------------------------------------


def stop_ollama(rec: Record) -> None:
    proc = compose("stop", "ollama", timeout=180)
    if proc.returncode != 0:
        raise SwitchFailed(f"ollama stop: {proc.stderr.strip()[-300:]}")
    if container_running("squadops-ollama"):
        raise SwitchFailed("ollama still running after stop")
    rec.write("ollama_stopped")


def start_ollama(rec: Record) -> None:
    proc = compose("up", "-d", "--wait", "ollama", timeout=600)
    if proc.returncode != 0:
        raise SwitchFailed(f"ollama start: {proc.stderr.strip()[-300:]}")
    model = ollama_model()
    t0 = time.monotonic()
    body = httpx.post(
        f"{OLLAMA_URL}/api/generate",
        timeout=600,
        json={
            "model": model,
            "prompt": "Reply with the word ready.",
            "stream": False,
            "think": False,
            "options": {"num_predict": 8, "seed": 1},
        },
    ).json()
    if not body.get("response", "").strip():
        raise SwitchFailed(f"ollama generation empty: {str(body)[:200]}")
    httpx.post(f"{OLLAMA_URL}/api/generate", json={"model": model, "keep_alive": 0}, timeout=120)
    rec.write("ollama_healthy", model=model, generation_s=round(time.monotonic() - t0, 1))


def ollama_model() -> str:
    """The production model the deploy's squad profile runs (the 27B)."""
    return "qwen3.8:27b"


# --- TensorFold -----------------------------------------------------------------------------------


def load_recipe(path: Path) -> dict[str, Any]:
    recipe = yaml.safe_load(path.read_text())
    for key in (
        "name",
        "served_id",
        "image",
        "checkpoint",
        "context",
        "memory_reserve_gib",
        "serve_flags",
    ):
        if key not in recipe:
            raise SwitchFailed(f"recipe {path.name} lacks {key}")
    return recipe


def serve_command(recipe: dict[str, Any], network: str | None = None) -> list[str]:
    """The ``docker run`` that starts the recipe: everything it pins is on this line, so the line is the
    record of what was served."""
    cache = "/cache"
    cmd = [
        "docker",
        "run",
        "-d",
        # #2932: back after a reboot or a crash, as Ollama's compose service is. The engines never
        # run together, and this keeps them apart: the switch removes this container, compose
        # stops Ollama's, and the watchdog's `docker kill` counts as a manual stop too. Docker
        # restarts none of those (a killed `unless-stopped` container stayed down, 2026-11-07).
        "--restart",
        "unless-stopped",
        "--name",
        TF_CONTAINER,
        "--device",
        "nvidia.com/gpu=all",
        "--ipc=host",
        "--user",
        "1000:1000",
        "-e",
        f"HOME={cache}/home",
        "-e",
        f"HF_HOME={cache}/hf",
        "-e",
        "HF_HUB_OFFLINE=1",
        "-e",
        f"TORCH_EXTENSIONS_DIR={cache}/torch_extensions",
        "-e",
        f"TRITON_CACHE_DIR={cache}/triton",
        "-e",
        f"TENSORFOLD_MEMORY_RESERVE_GIB={recipe['memory_reserve_gib']}",
        "-e",
        "PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True",
        "-v",
        f"{TF_HOME}:{cache}",
        "-v",
        f"{KEY_FILE}:/run/tensorfold_api_key:ro",
        "-p",
        f"127.0.0.1:{TF_PORT}:8080",
        # The squad's network, where every model client reaches it as `tensorfold` (§5.6 step 7).
        *(["--network", network, "--network-alias", TF_ALIAS] if network else []),
        recipe["image"],
        # #3340: the server's command line is single-sourced, so the deploy record can read which
        # recipe runs from the container's own.
        *serve_args(recipe),
    ]
    return cmd


def api_key(path: Path = KEY_FILE) -> str:
    lines = [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    owned = [
        line.split(":", 1)[1].strip()
        for line in lines
        if ":" in line and line.split(":", 1)[0].strip() == "squadops"
    ]
    if len(owned) == 1 and owned[0] and not any(c.isspace() for c in owned[0]):
        return owned[0]
    if len(lines) == 1 and ":" not in lines[0] and not any(c.isspace() for c in lines[0]):
        return lines[0]  # legacy single unlabelled key
    raise SwitchFailed("TensorFold key file needs exactly one squadops entry; values withheld")


def tf_get(path: str, **kw: Any) -> httpx.Response:
    return httpx.get(
        f"{TF_URL}{path}", headers={"Authorization": f"Bearer {api_key()}"}, timeout=30, **kw
    )


def tf_post(path: str, body: dict, timeout: float = 600) -> httpx.Response:
    return httpx.post(
        f"{TF_URL}{path}",
        headers={"Authorization": f"Bearer {api_key()}"},
        json=body,
        timeout=timeout,
    )


def remove_tensorfold(log_path: Path) -> None:
    """The TensorFold container removed, running or not, its last lines kept in ``log_path``."""
    if run("docker", "inspect", TF_CONTAINER, check=False).returncode == 0:
        logs = run("docker", "logs", "--tail", "200", TF_CONTAINER, check=False)
        log_path.write_text(logs.stdout + logs.stderr)
        run("docker", "rm", "-f", TF_CONTAINER, check=False, timeout=180)


def stop_tensorfold(rec: Record) -> None:
    remove_tensorfold(rec.path.parent / f"{rec.path.stem}.tensorfold.log")
    rec.write("tensorfold_stopped")


def squad_network() -> str:
    """The deploy's squadnet as compose named it (the project's name prefixes it), read from the
    runtime API's container. Unknown fails the switch: a TensorFold no client can reach serves
    nothing."""
    proc = run(
        "docker",
        "inspect",
        "-f",
        "{{json .NetworkSettings.Networks}}",
        "squadops-runtime-api",
        check=False,
    )
    names = [
        n
        for n in (json.loads(proc.stdout or "{}") if proc.returncode == 0 else {})
        if n == SQUADNET or n.endswith(f"_{SQUADNET}")
    ]
    if len(names) != 1:
        raise SwitchFailed(f"the squad's network is unknown (the runtime API's networks: {names})")
    return names[0]


def start_tensorfold(rec: Record, recipe: dict[str, Any], ready_timeout: float) -> None:
    network = squad_network()
    rec.write("tensorfold_network", network=network, alias=TF_ALIAS)
    cmd = serve_command(recipe, network)
    rec.write("tensorfold_starting", recipe=recipe["name"], command=cmd)
    # Created, then started, never `docker run`: the daemon finishes a request its client has
    # stopped waiting for, and a removal that ran before then finds nothing. So the deadline waits
    # for the create's answer. After it the container exists by name, and the removal takes it
    # whether or not the start got through.
    with deadline_held():
        run("docker", "create", *cmd[3:], timeout=180)
    run("docker", "start", TF_CONTAINER)
    deadline = time.monotonic() + ready_timeout
    unauthorized = 0
    while time.monotonic() < deadline:
        failure = startup_failure(TF_CONTAINER)
        if failure:
            raise SwitchFailed(failure)
        try:
            resp = tf_get("/v1/models")
            if resp.status_code == 200:
                rec.write("tensorfold_answering")
                return
            if resp.status_code == 401:
                unauthorized += 1
                if unauthorized >= 3:
                    raise SwitchFailed("tensorfold refused the key (401)")
        except httpx.HTTPError:
            pass
        if mem_available() < FLOOR_AFTER_LOAD:
            raise SwitchFailed(
                f"MemAvailable fell below {FLOOR_AFTER_LOAD / GIB:.0f} GiB during load"
            )
        time.sleep(5)
    raise SwitchFailed(f"tensorfold did not answer within {ready_timeout:.0f}s")


def verify_tensorfold(rec: Record, recipe: dict[str, Any]) -> None:
    models = tf_get("/v1/models").json()
    ids = {m.get("id") for m in models.get("data", [])}
    if recipe["served_id"] not in ids:
        raise SwitchFailed(f"served ids {sorted(ids)} lack the recipe's {recipe['served_id']}")
    window = tf_post("/tokenize", {"prompt": "x"}, timeout=60).json().get("max_model_len")
    if window != recipe["context"]:
        raise SwitchFailed(f"served window {window} != the recipe's {recipe['context']}")
    args = json.loads(run("docker", "inspect", "-f", "{{json .Args}}", TF_CONTAINER).stdout)
    # #3340: exactly the recipe's. A subset check took the single-stream recipe's flags for a
    # `--parallel 2` container's, so the two read as one.
    if args != serve_args(recipe):
        raise SwitchFailed(
            f"the running command line is not the recipe's: {args} against {serve_args(recipe)}"
        )
    available = mem_available()
    if available < FLOOR_AFTER_LOAD:
        raise SwitchFailed(
            f"MemAvailable {available / GIB:.1f} GiB after load < {FLOOR_AFTER_LOAD / GIB:.0f}"
        )
    rec.write("tensorfold_verified", served_ids=sorted(ids), window=window)
    t0 = time.monotonic()
    body = tf_post(
        "/v1/chat/completions",
        {
            "model": recipe["served_id"],
            "messages": [{"role": "user", "content": "Reply with the word ready."}],
            "max_tokens": 16,
            "seed": 1,
            "chat_template_kwargs": {"enable_thinking": False},
        },
    ).json()
    text = (body.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    if not text.strip():
        raise SwitchFailed(f"tensorfold generation empty: {str(body)[:200]}")
    rec.write("tensorfold_healthy", generation_s=round(time.monotonic() - t0, 1))


# --- the clients (§5.6 step 7) --------------------------------------------------------------------

#: One generation through the deployed adapter, inside an agent: the URL, the key, the network and the
#: adapter, together, as the squad will call them. It prints the engine and the reply's length only.
CLIENT_PROBE = """
import asyncio, sys
from adapters.llm.factory import create_llm_provider
from squadops.bootstrap.secrets import secret_provider_for
from squadops.config.loader import load_config
from squadops.llm.models import ChatMessage

async def main():
    llm = load_config(secret_provider_factory=secret_provider_for).llm
    port = create_llm_provider(provider=llm.provider, base_url=llm.url, default_model=sys.argv[1],
                               timeout_seconds=600.0, api_key=llm.api_key)
    reply = await port.chat(
        [ChatMessage(role="user", content="Reply with the word ready.")],
        max_tokens=16, reasoning="none")
    print(port.engine, len(reply.content.strip()))

asyncio.run(main())
"""


def deploy_compose_files() -> str:
    """The deploy's own COMPOSE_FILE, as its .env sets it for every ``docker compose`` there."""
    env = MAIN / ".env"
    for line in env.read_text().splitlines() if env.is_file() else []:
        if line.startswith("COMPOSE_FILE="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return "docker-compose.yml"


def base_compose_files() -> str:
    """The deploy's files without the TensorFold overlay: what its clients run with on Ollama."""
    return ":".join(f for f in deploy_compose_files().split(":") if f and f != TF_OVERLAY)


def client_files(engine: str) -> str:
    base = base_compose_files()
    return f"{base}:{TF_OVERLAY}" if engine == "tensorfold" else base


def deploy_engine() -> str:
    """The engine the deploy runs, as its .env records it: the switch writes it, every
    ``docker compose`` there reads it, and a rebuild keeps it (``rebuild_and_deploy.sh``)."""
    return "tensorfold" if TF_OVERLAY in deploy_compose_files().split(":") else "ollama"


def persist_engine(rec: Record, engine: str) -> None:
    """Record ``engine`` as the deploy's in its .env (``COMPOSE_FILE``), so the next rebuild, or any
    ``docker compose`` run there, recreates the clients on the engine that is serving rather than
    the one the deploy started with. The file keeps its owner-only mode (it holds credentials)."""
    env = MAIN / ".env"
    files = client_files(engine)
    lines = env.read_text().splitlines() if env.is_file() else []
    at = [i for i, line in enumerate(lines) if line.startswith("COMPOSE_FILE=")]
    if at:
        lines[at[0]] = f"COMPOSE_FILE={files}"
    else:
        lines.append(f"COMPOSE_FILE={files}")
    mode = env.stat().st_mode & 0o777 if env.is_file() else 0o600
    env.write_text("\n".join(lines) + "\n")
    env.chmod(mode)
    rec.write("deploy_engine", engine=engine, compose_file=files)


def llm_clients(files: str) -> list[str]:
    """The running services that call a model: each sets SQUADOPS__LLM__PROVIDER. The rendered
    composition holds the deploy's credentials, so it is parsed here and never written anywhere."""
    config = compose("config", "--format", "json", files=files)
    if config.returncode != 0:
        raise SwitchFailed(f"compose config: {config.stderr.strip()[-300:]}")
    running = set(compose("ps", "--services", "--status", "running").stdout.split())
    return sorted(
        name
        for name, service in json.loads(config.stdout)["services"].items()
        if "SQUADOPS__LLM__PROVIDER" in (service.get("environment") or {}) and name in running
    )


def client_engine(service: str) -> str | None:
    """The provider a running client was started with."""
    ids = compose("ps", "-q", service).stdout.split()
    if not ids:
        return None
    env = json.loads(run("docker", "inspect", "-f", "{{json .Config.Env}}", ids[0]).stdout)
    for item in env:
        key, _, value = item.partition("=")
        if key == "SQUADOPS__LLM__PROVIDER":
            return value
    return None


def switch_clients(rec: Record, engine: str, model: str) -> None:
    """Every running model client recreated on ``engine``, checked, then one generation through
    the deployed adapter from inside an agent."""
    files = client_files(engine)
    services = llm_clients(files)
    proc = compose(
        "up", "-d", "--no-deps", "--force-recreate", "--wait", *services, files=files, timeout=900
    )
    if proc.returncode != 0:
        raise SwitchFailed(f"clients to {engine}: {proc.stderr.strip()[-300:]}")
    wrong = {s: client_engine(s) for s in services if client_engine(s) != engine}
    if wrong:
        raise SwitchFailed(f"clients not on {engine} after recreation: {wrong}")
    rec.write("clients_switched", engine=engine, services=services)
    persist_engine(rec, engine)
    t0 = time.monotonic()
    probe = subprocess.run(
        ["docker", "exec", "-i", PROBE_AGENT, "python", "-", model],
        input=CLIENT_PROBE,
        capture_output=True,
        text=True,
        timeout=900,
    )
    said = probe.stdout.split()
    if probe.returncode != 0 or len(said) != 2 or said[0] != engine or said[1] == "0":
        raise SwitchFailed(
            f"the clients' generation on {engine} failed: {(probe.stderr or probe.stdout)[-300:]}"
        )
    rec.write("clients_healthy", engine=engine, generation_s=round(time.monotonic() - t0, 1))


def record_deploy(rec: Record, command: str) -> bool:
    """A deploy record of what runs now (#2284), through the rebuild's own recorder. Its source
    revision is the deploy's, read from the runtime image's label: a switch builds nothing, and the
    checkout may have moved since the images were built. Never raises: an engine that switched
    stays switched, and the caller reports the stale record."""
    revision = ""
    try:
        label = run(
            "docker",
            "inspect",
            "-f",
            f'{{{{index .Config.Labels "{REVISION_LABEL}"}}}}',
            RUNTIME_CONTAINER,
            check=False,
        ).stdout.strip()
        revision = "" if label in ("", "<no value>") else label
        proc = subprocess.run(
            [
                str(MAIN / "scripts" / "dev" / "ops" / "record_deploy.sh"),
                f"engine_switch.py {command}",
            ],
            cwd=MAIN,
            capture_output=True,
            text=True,
            timeout=300,
            env={**os.environ, "SOURCE_HASH": revision},
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        rec.write("deploy_record_failed", error=str(exc)[:300])
        return False
    if proc.returncode != 0:
        rec.write("deploy_record_failed", error=(proc.stderr or proc.stdout).strip()[-300:])
        return False
    rec.write("deploy_recorded", source_revision=revision or None, said=proc.stdout.strip()[-300:])
    return True


# --- the switch -----------------------------------------------------------------------------------


def to_ollama(rec: Record) -> None:
    """Restoration: TensorFold stopped and its release confirmed BEFORE Ollama starts; never both.
    Then the clients, if any had moved: a switch that failed before step 7 never moved them.

    Ollama is stopped too, as ``to_tensorfold`` stops both. Asked for while Ollama was already
    serving, the release check counted Ollama's own ``llama-server`` and failed after 180 s: G3's
    rolls stage, 2026-10-13, whose shakeouts stage had ended on Ollama. Now every switch back
    leaves a freshly started Ollama, whichever engine was resident."""
    stop_ollama(rec)
    stop_tensorfold(rec)
    wait_released(rec, "released_for_ollama")
    start_ollama(rec)
    files = base_compose_files()
    if deploy_engine() == "tensorfold" or any(
        client_engine(s) == "tensorfold" for s in llm_clients(files)
    ):
        switch_clients(rec, "ollama", ollama_model())


def restore(rec: Record, recipe_path: Path) -> bool:
    """The restoration the memory watchdog runs after it killed TensorFold (#2288, SIP-0111 §9zd):
    TensorFold started again on the recipe that was serving, and checked as a switch checks it.
    No client is moved, since the address, the key and the served id are the same, and Ollama is
    never started. It does not refuse work on the box: that work waits for this engine. False, with
    nothing touched, when a TensorFold runs again (only a switch starts one after a kill) or Ollama
    serves a deploy that records it. A start or a check that fails leaves no container, which
    Docker would otherwise go on restarting."""
    if container_running(TF_CONTAINER) or (
        container_running("squadops-ollama") and deploy_engine() == "ollama"
    ):
        rec.write("nothing_to_restore")
        return False
    stop_tensorfold(rec)  # the killed container, which holds the name the start needs
    recipe = load_recipe(recipe_path)
    try:
        # One bound from the memory wait to the first answer, inside a cycle's wait (§9zb).
        with deadline(RESTORE_SECONDS, "bringing TensorFold back"):
            wait_released(rec, "released_for_tensorfold", timeout=RELEASE_AFTER_KILL_SECONDS)
            start_tensorfold(rec, recipe, RESTORE_SECONDS)
        verify_tensorfold(rec, recipe)
    except MemoryNotReleased:
        raise  # nothing was started
    except BaseException:
        remove_tensorfold(rec.path.parent / f"{rec.path.stem}.failed-start.tensorfold.log")
        raise
    # Until a deploy record is made, which record_deploy.sh says by removing this; doctor reads it.
    unrecorded = rec.path.parent / UNRECORDED_DEPLOY
    unrecorded.write_text(f"{datetime.now(UTC).isoformat(timespec='seconds')}\n")
    rec.write("restored", engine="tensorfold", recipe=recipe["name"])
    return True


def to_tensorfold(
    rec: Record, recipe_path: Path, ready_timeout: float, *, move_clients: bool
) -> None:
    """Steps 1-7. With ``move_clients`` false, a measurement's serve: steps 1-6, and the clients stay
    where they are. An unfrozen candidate's served id is refused by the adapter (``RECIPES``), so
    step 7 would fail it for being unfrozen, not for how it serves (2.10 Phase 0, Flash Next's
    screening). The box stays held: no client can use the engine, and the switch back moves them."""
    try:
        recipe = load_recipe(recipe_path)
    except (OSError, yaml.YAMLError, SwitchFailed) as exc:
        # Read before anything stops: a recipe that isn't there or isn't whole changes nothing, so
        # nothing is restored (2026-12-01: a path missing from a stale checkout stopped and
        # restarted the engine that served).
        raise SwitchRefused(f"recipe {recipe_path}: {exc}") from exc
    held = box_work()
    if held:
        raise SwitchRefused(f"the box is not free: {'; '.join(held)}")
    rec.write("box_held", recipe=recipe["name"])
    stop_ollama(rec)
    stop_tensorfold(rec)  # another recipe may be resident: one engine, one recipe, at a time
    wait_released(rec, "released_for_tensorfold")
    start_tensorfold(rec, recipe, ready_timeout)
    verify_tensorfold(rec, recipe)
    if move_clients:
        switch_clients(rec, "tensorfold", recipe["served_id"])
    else:
        rec.write("clients_held", served_id=recipe["served_id"], reason="measure-only")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    tf = sub.add_parser("to-tensorfold")
    tf.add_argument("recipe", type=Path)
    tf.add_argument(
        "--ready-timeout",
        type=float,
        default=2400,
        help="seconds for the first answer (a first start compiles TensorFold's kernels)",
    )
    tf.add_argument(
        "--measure-only",
        action="store_true",
        help="steps 1-6 only, the clients left where they are: a candidate's measurement, whose "
        "served id the adapter refuses until its recipe is frozen. The switch back moves them",
    )
    sub.add_parser("to-ollama")
    again = sub.add_parser("restore", help="what the memory watchdog runs after its kill")
    again.add_argument("recipe", type=Path, help="the recipe that was serving")
    sub.add_parser("status")
    # For rebuild_and_deploy.sh: one word, the engine the deploy's .env records. No record.
    sub.add_parser("deploy-engine")
    args = parser.parse_args()
    if args.command == "deploy-engine":
        print(deploy_engine())
        return 0

    RECORDS.mkdir(parents=True, exist_ok=True)
    rec = Record(RECORDS / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{args.command}.jsonl")
    if args.command == "status":
        rec.write(
            "status",
            tensorfold=container_running(TF_CONTAINER),
            ollama=container_running("squadops-ollama"),
            deploy_engine=deploy_engine(),
            gpu_processes=gpu_compute_processes(),
        )
        return 0
    try:
        with switch_lock():
            return switch(args, rec)
    except SwitchBusy as exc:
        rec.write("busy", error=str(exc))
        return 5


#: What a switch step can raise, short of a bug: each is a failure the switch restores after.
_STEP_ERRORS = (SwitchFailed, httpx.HTTPError, subprocess.TimeoutExpired, OSError, ValueError)


def restore_after_failed_switch(
    rec: Record, attempted: Path, previous: Path | None, ready_timeout: float
) -> int:
    """After a switch to ``attempted`` failed past its start: the TensorFold recipe that was
    serving (#3353), and Ollama when there was none, it was the one attempted, or that fails too.
    2 when restored, 3 when nothing could be."""
    if previous is not None and previous.resolve() != attempted.resolve():
        try:
            to_tensorfold(rec, previous, ready_timeout, move_clients=True)
            rec.write("restored", engine="tensorfold", recipe=str(previous.relative_to(RECIPES)))
            record_deploy(rec, "to-tensorfold (restoration)")
            return 2
        except _STEP_ERRORS as again:
            rec.write("restoration_to_previous_failed", error=str(again)[:500])
    try:
        to_ollama(rec)
        rec.write("restored", engine="ollama")
    except Exception as restore_exc:  # noqa: BLE001 — say so loudly; nothing is left running
        rec.write("RESTORATION_FAILED", error=str(restore_exc)[:500])
        return 3
    record_deploy(rec, "to-ollama (restoration)")
    return 2


def switch(args: argparse.Namespace, rec: Record) -> int:
    """One command that moves an engine, under the host's lock. Exits 0 when it completed and
    recorded the deploy, 2 when it failed, 3 when a restoration failed, and 4 when it completed but
    could not record. A failed switch to TensorFold restores the TensorFold recipe that was
    serving (#3353), and Ollama when there was none or that fails too."""
    previous: Path | None = None
    try:
        if args.command == "to-ollama":
            # Asked for, not a restoration: the clients are recreated, so nothing may be running.
            held = box_work()
            if held:
                raise SwitchRefused(f"the box is not free: {'; '.join(held)}")
            to_ollama(rec)
        elif args.command == "restore":
            if not restore(rec, args.recipe):
                rec.write("done", command=args.command)
                return 0
        else:
            # #3353: read before anything stops, so a failure restores what was serving.
            previous = resident_recipe()
            if previous is not None:
                rec.write("resident", recipe=str(previous.relative_to(RECIPES)))
            to_tensorfold(rec, args.recipe, args.ready_timeout, move_clients=not args.measure_only)
        command = args.command + (" --measure-only" if getattr(args, "measure_only", False) else "")
        recorded = record_deploy(rec, command)
        rec.write("done", command=args.command)
        return 0 if recorded else 4
    except SwitchRefused as exc:
        # Refused before anything stopped: the engine that served still serves. Nothing to restore.
        rec.write("refused", error=str(exc)[:500])
        return 2
    except _STEP_ERRORS as exc:
        rec.write("failed", error=str(exc)[:500])
        if args.command == "restore":
            rec.write("RESTORATION_FAILED", error=str(exc)[:500])
            return NOT_RELEASED if isinstance(exc, MemoryNotReleased) else 3
        if args.command == "to-tensorfold":
            return restore_after_failed_switch(rec, args.recipe, previous, args.ready_timeout)
        return 2


if __name__ == "__main__":
    sys.exit(main())
