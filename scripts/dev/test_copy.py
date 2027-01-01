#!/usr/bin/env python3
"""A test copy: a complete, throwaway SquadOps built from this checkout (SIP-0120, #3912).

Takes a clean Linux machine from a commit to a running SquadOps and one scripted cycle, and writes
down what it saw. It asks no question, and it never touches a machine that already holds a SquadOps:

- **Level 1, it stands:** the images build, every service is healthy and names the commit, and
  sign-in works.
- **Level 2, it works:** one ``group_run`` cycle, answered from a recorded script, goes from its
  start to an accepted end across the queue, the agents and the database, and the framework
  smoke's invariants hold. It says nothing about a model or a prompt. The sandbox service is built
  and healthy, and no more: it runs a product's own commands and the scenarios, and this has neither.

The machine is thrown away afterwards: a hosted runner, or a virtual machine of its own. The real
deploy has ``scripts/dev/ops/rebuild_and_deploy.sh``, which this doesn't replace and doesn't call.
It needs Docker with compose, git and Python 3.12 with venv, and it is stdlib only, because it
makes the environment that the CLI and the smoke run in.

    python3 scripts/dev/test_copy.py [--level 1|2] [--again] [--out DIR] [--branch-commit SHA]

``--again`` goes on with the copy that an earlier try made on this machine, at the commit that is checked out
now: what changed is rebuilt, and the data stays. So a correction is tried in minutes, and an upgrade is
tried as one. The last evidence for a change still comes from a clean machine.

The evidence goes to ``--out`` (default ``var/test_copy/<commit>``): ``progress.json`` after each step, then
``evidence.json``, ``summary.md``, the cycle's record and every container's log, with the copy's own
passwords taken out. Exit 0 only when the level asked for passed.
"""
# Platform: linux

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from empty_engine import ASKED  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

#: What every container of a SquadOps is called (the compose file fixes the names).
CONTAINER_PREFIX = "squadops-"
#: Files a machine that holds a SquadOps has, or had. Neither is in the repository.
DEPLOY_FILES = (".env", "secrets/db_password.txt")

INFRASTRUCTURE = ("rabbitmq", "postgres", "redis", "prefect-server", "squadops-keycloak")
RUNTIME = "runtime-api"
SANDBOX = "sandbox-service"
#: The scripted squad's six agents (``config/squad-profiles.yaml``, ``machinery``), with their roles.
AGENTS = {
    "max": "lead",
    "neo": "dev",
    "nat": "strat",
    "eve": "qa",
    "bob": "builder",
    "data": "data",
}

#: The copy's engine, which holds no model (``empty_engine.py``): SquadOps launches nothing on a box
#: whose engine it can't read, and the scripted squad never asks it for an answer.
ENGINE = "squadops-empty-engine"
ENGINE_PORT = 11434

#: The settings a copy differs in from ``.env.example``.
SETTINGS = {
    "SQUADOPS_PROFILE": "dev",
    "SQUADOPS_REALM": "squadops-dev",
    "SQUADOPS_HOST": "localhost",
    "SQUADOPS__LLM__URL": f"http://{ENGINE}:{ENGINE_PORT}",
}

PROJECT = "group_run"
SQUAD_PROFILE = "machinery"
REQUEST_PROFILE = "validated-fullstack"
SCRIPT = "group-run-core"
#: The one question the scenario expects, and its answer. Any other gate fails the try.
GATE = "progress_plan_review"

ENDED = frozenset({"completed", "failed", "cancelled"})


#: Written by the first try on a clean machine, with the machine's own id: `--again` goes on only from this.
MADE_HERE = Path("var") / "test_copy" / "made_here.json"


class TryFailed(Exception):
    """The try ends here: what was expected, and what was seen."""


# -- what is decided, apart from what is run ----------------------------------------------------


def present_squadops(repo: Path, containers: Iterable[str]) -> list[str]:
    """Everything that says this machine already holds a SquadOps. A copy starts on none of them."""
    found = [f"the file {name}" for name in DEPLOY_FILES if (repo / name).exists()]
    found += [f"the container {name}" for name in containers if name.startswith(CONTAINER_PREFIX)]
    return found


def made_here(repo: Path, machine_id: str) -> str | None:
    """The commit that this machine's copy was last built from, when a try on this machine made it. The real
    deploy has no such file, and one that was copied from another machine names that one's id."""
    try:
        made = json.loads((repo / MADE_HERE).read_text())
    except (OSError, ValueError):
        return None
    return made.get("commit") if made.get("machine_id") == machine_id else None


def with_settings(env_text: str, settings: Mapping[str, str]) -> str:
    """``.env.example`` with each of ``settings`` given its one value, in place or at the end."""
    lines, left = [], dict(settings)
    for line in env_text.splitlines():
        name = line.split("=", 1)[0].strip()
        if name in settings and "=" in line:
            if name in left:
                lines.append(f"{name}={left.pop(name)}")
            continue
        lines.append(line)
    lines += [f"{name}={value}" for name, value in left.items()]
    return "\n".join(lines) + "\n"


def service_problems(
    expected: Sequence[str],
    seen: Mapping[str, Mapping[str, Any]],
    built: Iterable[str],
    commit: str,
) -> list[str]:
    """Why level 1's services don't stand: missing, unhealthy, restarted, or another commit's."""
    problems = []
    built = set(built)
    for service in expected:
        state = seen.get(service)
        if state is None:
            problems.append(f"{service}: no container")
            continue
        if state["status"] != "running":
            problems.append(f"{service}: {state['status']}")
        elif state["health"] not in ("healthy", ""):
            problems.append(f"{service}: {state['health']}")
        if state["restarts"]:
            problems.append(f"{service}: restarted {state['restarts']} times")
        if service in built and state["revision"] != commit:
            problems.append(
                f"{service}: built from {state['revision'] or 'no commit'}, not {commit}"
            )
    return problems


def cycle_problems(cycle: Mapping[str, Any], commit: str, script: str) -> list[str]:
    """Why level 2's cycle isn't the accepted, scripted one this commit was to run."""
    problems = []
    if cycle.get("status") != "completed":
        problems.append(f"the cycle is {cycle.get('status')}, not completed")
    outcome = cycle.get("cycle_outcome") or {}
    if outcome.get("verdict") != "accepted":
        problems.append(f"its verdict is {outcome.get('verdict')}, not accepted")
    for key in ("failed", "unverified", "required_unmet", "waived"):
        if outcome.get(key):
            problems.append(f"its outcome has {key}: {outcome[key]}")
    if cycle.get("framework_git_sha") != commit:
        problems.append(f"it ran on {cycle.get('framework_git_sha')}, not {commit}")
    named = {**(cycle.get("applied_defaults") or {}), **(cycle.get("execution_overrides") or {})}
    if named.get("llm_script") != script:
        problems.append(f"it was answered from {named.get('llm_script')}, not {script}")
    return problems


def pending_gates(runs: Iterable[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """Each gate that waits for an answer on a run that got there: ``(run, gate)``."""
    return [
        (run["run_id"], gate["gate_name"])
        for run in runs
        if run["status"] in ("completed", "paused")
        for gate in run.get("gates") or ()
        if gate["state"] == "pending"
    ]


def memory_used_gb(meminfo: str) -> float:
    """What the whole machine uses now: its memory, less what a new program could still have."""
    kb = {k: int(v.split()[0]) for k, v in (li.split(":", 1) for li in meminfo.splitlines())}
    return round((kb["MemTotal"] - kb["MemAvailable"]) * 1024 / 1e9, 1)


def models_asked(engine_log: str) -> list[str]:
    """What the scripted cycle asked the empty engine for. It should have asked nothing."""
    return [line for line in engine_log.splitlines() if ASKED in line]


def without_secrets(text: str, secrets: Iterable[str]) -> str:
    """``text`` with each secret's value taken out, the longest first, so none leaves a tail."""
    for value in sorted({s for s in secrets if len(s) >= 8}, key=len, reverse=True):
        text = text.replace(value, "<taken out>")
    return text


def env_values(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if re.match(r"[A-Za-z_]\w*=", line))
    return {name: value.strip() for name, value in pairs}


# -- what is run ---------------------------------------------------------------------------------


@dataclass
class Try:
    """One try on this machine: its steps, their times and what they saw."""

    repo: Path
    out: Path
    level: int
    branch_commit: str | None
    commit: str = ""
    #: The commit this machine's copy was built from before, when this try goes on with it.
    before: str | None = None
    script: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    seen: dict[str, Any] = field(default_factory=dict)
    environ: dict[str, str] = field(default_factory=lambda: dict(os.environ))

    def run(
        self, *command: str, seconds: int = 600, quiet: bool = False, env: Mapping[str, str] = {}
    ) -> str:
        """Run ``command`` here and return its output. A failure or a timeout ends the try, and
        the last lines it printed are the reason. No command can ask: its input is closed."""
        said = " ".join(command[:6])
        try:
            done = subprocess.run(
                command,
                cwd=self.repo,
                env={**self.environ, **env},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if quiet else None,
                stderr=subprocess.PIPE if quiet else subprocess.STDOUT,
                text=True,
                timeout=seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise TryFailed(f"`{said}` didn't end within {seconds} s") from e
        if done.returncode != 0:
            tail = " | ".join(((done.stderr or "") + (done.stdout or "")).strip().splitlines()[-4:])
            raise TryFailed(f"`{said}` failed ({done.returncode}){': ' + tail if tail else ''}")
        return done.stdout or ""

    def compose(self, *args: str, seconds: int = 600, quiet: bool = False) -> str:
        return self.run(
            "docker", "compose", "--profile", "sandbox", *args, seconds=seconds, quiet=quiet
        )

    def cli(self, *args: str) -> Any:
        """The CLI's answer to ``args``, as data."""
        out = self.run(".venv/bin/squadops", "--format", "json", *args, seconds=120, quiet=True)
        return json.loads(out)

    def step(self, name: str, do: Callable[[], None]) -> None:
        print(f"\n== {name}", flush=True)
        started = time.monotonic()
        row: dict[str, Any] = {"step": name, "passed": False}
        self.steps.append(row)
        try:
            do()
            row["passed"] = True
        except TryFailed as e:
            row["why"] = str(e)
            print(f"FAILED: {without_secrets(row['why'], self.secrets())}", flush=True)
            raise
        finally:
            row["seconds"] = round(time.monotonic() - started)
            row["disk_free_gb"] = round(shutil.disk_usage(self.repo).free / 1e9, 1)
            row["memory_used_gb"] = memory_used_gb(Path("/proc/meminfo").read_text())
            self.say_where_it_stands()
            print(f"== {name}: {row['seconds']} s, {row['disk_free_gb']} GB free", flush=True)

    def say_where_it_stands(self) -> None:
        """The steps so far, for whoever asks the machine, or takes the evidence before the end."""
        done = {"commit": self.commit, "before": self.before, "steps": self.steps}
        text = without_secrets(json.dumps(done, indent=2), self.secrets())
        (self.out / "progress.json").write_text(text + "\n")

    # Level 1.

    def settings(self) -> None:
        self.environ["SOURCE_HASH"] = self.commit
        if self.before is None:
            self.make_settings()
        made = {"commit": self.commit, "machine_id": machine_id()}
        (self.repo / MADE_HERE).write_text(json.dumps(made) + "\n")

    def make_settings(self) -> None:
        env = self.repo / ".env"
        env.touch(mode=0o600)
        env.write_text(with_settings((self.repo / ".env.example").read_text(), SETTINGS))
        self.run(
            sys.executable, "scripts/dev/ops/deploy_credentials.py", "ensure", "--existing", "no",
            quiet=True,
        )  # fmt: skip
        self.run("bash", "scripts/dev/gen_console_env.sh", quiet=True)
        with env.open("a") as f:
            f.write("\n" + (self.repo / ".env.console").read_text())

    def tools(self) -> None:
        self.run(sys.executable, "-m", "venv", ".venv")
        self.run(
            ".venv/bin/pip", "install", "-q", "-e", ".", "-c", "ci-constraints.txt", seconds=900
        )
        self.script = self.run(
            ".venv/bin/python",
            "-c",
            "from squadops.llm.script import ScriptLibrary;"
            f"print(ScriptLibrary.packaged().get({SCRIPT!r}).reference)",
            quiet=True,
        ).strip()

    def build(self) -> None:
        for role in AGENTS.values():
            self.run(".venv/bin/python", "scripts/dev/build_agent.py", role, quiet=True)
        self.compose("build", RUNTIME, SANDBOX, *AGENTS, seconds=2400)
        self.run("bash", "scripts/dev/build_sandbox_env_image.sh", "--if-absent", seconds=1200)

    def start(self) -> None:
        self.compose("up", "-d", "--wait", *INFRASTRUCTURE, seconds=900)
        self.run(
            sys.executable,
            "scripts/dev/ops/keycloak_realm_sync.py",
            "infra/auth/squadops-realm.json",
            seconds=300,
        )
        self.engine()
        self.compose("up", "-d", "--wait", "--no-build", RUNTIME, SANDBOX, seconds=600)
        self.compose("up", "-d", "--wait", "--no-build", *AGENTS, seconds=600)

    def engine(self) -> None:
        """The empty engine, on the copy's own network, in the runtime's image."""
        project = json.loads(self.compose("config", "--format", "json", quiet=True))
        network = project["networks"]["squadnet"]["name"]
        image = f"{project['name']}-{RUNTIME}"
        script = self.repo / "scripts" / "dev" / "empty_engine.py"
        if ENGINE in container_names():
            self.run("docker", "rm", "-f", ENGINE, quiet=True)
        self.run(
            "docker", "run", "-d", "--name", ENGINE, "--network", network,
            "-v", f"{script}:/empty_engine.py:ro", "--entrypoint", "python",
            image, "/empty_engine.py", str(ENGINE_PORT), quiet=True,
        )  # fmt: skip

    def services(self) -> dict[str, dict[str, Any]]:
        """Every container of the copy, by service, as Docker describes it."""
        ids = self.compose("ps", "-aq", quiet=True).split()
        if not ids:
            return {}
        seen = {}
        for c in json.loads(self.run("docker", "inspect", *ids, quiet=True)):
            labels = c["Config"]["Labels"] or {}
            seen[labels["com.docker.compose.service"]] = {
                "status": c["State"]["Status"],
                "health": (c["State"].get("Health") or {}).get("Status", ""),
                "restarts": c["RestartCount"],
                "image": c["Image"],
                "revision": labels.get("org.opencontainers.image.revision", ""),
            }
        return seen

    def stands(self) -> None:
        self.seen["services"] = self.services()
        used = self.run(
            "docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}", quiet=True
        )
        self.seen["memory"] = dict(line.split(" ", 1) for line in used.splitlines())
        problems = service_problems(
            (*INFRASTRUCTURE, RUNTIME, SANDBOX, *AGENTS),
            self.seen["services"],
            (RUNTIME, SANDBOX, *AGENTS),
            self.commit,
        )
        if problems:
            raise TryFailed("; ".join(problems))

    def signs_in(self) -> None:
        password = env_values((self.repo / ".env").read_text())["SQUADOPS_ADMIN_PASSWORD"]
        self.run(
            ".venv/bin/squadops", "login", "-u", "squadops-admin", quiet=True,
            env={"SQUADOPS_PASSWORD": password, "SQUADOPS_REALM": SETTINGS["SQUADOPS_REALM"]},
        )  # fmt: skip
        projects = {p["project_id"] for p in self.cli("projects", "list")}
        if PROJECT not in projects:
            raise TryFailed(f"signed in, and {PROJECT} isn't among the projects {sorted(projects)}")

    # Level 2.

    def cycle(self, minutes: int = 45) -> None:
        created = self.cli(
            "cycles", "create", PROJECT, "--squad-profile", SQUAD_PROFILE,
            "--request-profile", REQUEST_PROFILE, "--set", f"llm_script={self.script}",
            "--notes", "test copy: a scripted cycle, no evidence about a model (SIP-0120)",
        )  # fmt: skip
        cycle_id = created["cycle_id"]
        self.seen["cycle_id"] = cycle_id
        said, until = None, time.monotonic() + minutes * 60
        while True:
            cycle = self.cli("cycles", "show", PROJECT, cycle_id)
            runs = [self.cli("runs", "show", PROJECT, cycle_id, r["run_id"]) for r in cycle["runs"]]
            self.seen["cycle"], self.seen["runs"] = cycle, runs
            now = f"cycle {cycle['status']}; " + ", ".join(
                f"{r.get('workload_type') or 'run'} {r['status']}" for r in runs
            )
            if now != said:
                print(f"{datetime.now(UTC):%H:%M:%S} {now}", flush=True)
                said = now
            if cycle["status"] in ENDED:
                break
            for run_id, gate in pending_gates(runs):
                if gate != GATE:
                    raise TryFailed(f"it asks {gate}, which the scenario has no answer to")
                self.cli(
                    "runs", "gate", PROJECT, cycle_id, run_id, gate, "--approve", "--as-agent",
                    "--notes", "test copy: the scripted scenario's own answer",
                )  # fmt: skip
            if time.monotonic() > until:
                raise TryFailed(f"the cycle hadn't ended after {minutes} minutes: {now}")
            time.sleep(5)
        problems = cycle_problems(cycle, self.commit, self.script)
        problems += [
            f"run {r['run_id']}: {r['failure_reason']}" for r in runs if r["failure_reason"]
        ]
        if problems:
            raise TryFailed("; ".join(problems))

    def smoke(self) -> None:
        self.run(
            ".venv/bin/python", "scripts/dev/framework_smoke.py",
            "--project", PROJECT, "--cycle", self.seen["cycle_id"],
        )  # fmt: skip
        self.stands()  # and nothing restarted meanwhile
        if asked := models_asked(self.run("docker", "logs", ENGINE, quiet=True)):
            raise TryFailed(f"the scripted cycle asked for a model {len(asked)} times: {asked[0]}")

    # The record.

    def secrets(self) -> list[str]:
        """Every credential value the copy has made for itself so far."""
        env = self.repo / ".env"
        return [
            value
            for name, value in (env_values(env.read_text()) if env.exists() else {}).items()
            if re.search(r"PASSWORD|SECRET|TOKEN|KEY|SALT", name)
        ]

    def start_was(self) -> str:
        return "clean" if self.before is None else f"went on from {self.before}"

    def record(self, why: str | None) -> None:
        secrets = self.secrets()
        write = lambda name, text: (self.out / name).write_text(without_secrets(text, secrets))  # noqa: E731
        evidence = {
            "schema": "squadops.test-copy/v1",
            "passed": why is None,
            "why": why,
            "level": self.level,
            "commit": self.commit,
            "built_commit": self.run("git", "rev-parse", "HEAD", quiet=True).strip(),
            "branch_commit": self.branch_commit,
            "machine": {
                "start": self.start_was(),
                "processor": platform.machine(),
                "cpus": os.cpu_count(),
            },
            "settings": SETTINGS,
            "scenario": {
                "project": PROJECT,
                "squad_profile": SQUAD_PROFILE,
                "request_profile": REQUEST_PROFILE,
                "script": self.script,
                "expected": "one accepted cycle, and the framework smoke's invariants",
            },
            "steps": self.steps,
            "services": self.seen.get("services"),
            "memory": self.seen.get("memory"),
            "cycle_id": self.seen.get("cycle_id"),
            "outcome": (self.seen.get("cycle") or {}).get("cycle_outcome"),
        }
        write("evidence.json", json.dumps(evidence, indent=2) + "\n")
        write("summary.md", summary(evidence))
        if "cycle" in self.seen:
            write("cycle.json", json.dumps(self.seen["cycle"], indent=2) + "\n")
            write("runs.json", json.dumps(self.seen["runs"], indent=2) + "\n")
        for name in container_names():
            if name.startswith(CONTAINER_PREFIX):
                log = subprocess.run(
                    ["docker", "logs", "--timestamps", "--tail", "4000", name],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False,
                )  # fmt: skip
                write(f"logs/{name}.log", log.stdout)


def summary(evidence: Mapping[str, Any]) -> str:
    """The evidence for a person, and for the pull request's page."""
    built = evidence["commit"]
    if evidence["branch_commit"]:
        built += f", the branch's {evidence['branch_commit'][:9]} merged with its base"
    start = evidence["machine"]["start"]
    where = "a clean" if start == "clean" else f"a used ({start})"
    lines = [
        f"## Test copy: level {evidence['level']} {'passed' if evidence['passed'] else 'FAILED'}",
        "",
        f"Built from {built}, on {where} {evidence['machine']['processor']} machine. "
        f"Answers from the recorded script {evidence['scenario']['script'] or SCRIPT}, so this says "
        "nothing about a model or a prompt.",
        "",
    ]
    if evidence["why"]:
        lines += [f"**Why:** {evidence['why']}", ""]
    lines += ["| step | passed | seconds | GB of disk free | GB of memory used |"]
    lines += ["|---|---|---|---|---|"]
    lines += [
        f"| {s['step']} | {'yes' if s['passed'] else 'NO'} | {s['seconds']} | {s['disk_free_gb']} "
        f"| {s['memory_used_gb']} |"
        for s in evidence["steps"]
    ]
    return "\n".join(lines) + "\n"


def machine_id() -> str:
    return Path("/etc/machine-id").read_text().strip()


def container_names() -> list[str]:
    done = subprocess.run(
        ["docker", "ps", "-a", "--format", "{{.Names}}"],
        capture_output=True, text=True, timeout=60, check=True,
    )  # fmt: skip
    return done.stdout.split()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--level", type=int, choices=(1, 2), default=2)
    ap.add_argument("--again", action="store_true", help="go on with this machine's own copy")
    ap.add_argument("--out", type=Path, help="where the evidence goes")
    ap.add_argument("--branch-commit", help="the branch's own commit, when a merge of it is built")
    args = ap.parse_args(argv)

    if platform.system() != "Linux":
        print("a test copy runs on a clean Linux machine", file=sys.stderr)
        return 2
    before = made_here(REPO, machine_id()) if args.again else None
    if args.again and before is None:
        print("nothing done: no earlier try made a copy on this machine", file=sys.stderr)
        return 2
    if before is None and (found := present_squadops(REPO, container_names())):
        print(
            "nothing done: this machine already holds a SquadOps, and a test copy starts on a clean "
            f"one ({'; '.join(found[:4])})",
            file=sys.stderr,
        )
        return 2

    commit = subprocess.run(
        ["bash", "scripts/dev/ops/source_hash.sh"],
        cwd=REPO, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    out = (args.out or REPO / "var" / "test_copy" / commit).resolve()
    # Before Docker runs: it makes the folders the compose file mounts, var/ among them, as root.
    (out / "logs").mkdir(parents=True, exist_ok=True)
    (REPO / MADE_HERE).parent.mkdir(parents=True, exist_ok=True)
    copy = Try(REPO, out, args.level, args.branch_commit, commit=commit, before=before)
    steps: list[tuple[str, Callable[[], None]]] = [
        ("settings and passwords", copy.settings),
        ("the CLI and the smoke's own environment", copy.tools),
        ("build the images", copy.build),
        ("start the services", copy.start),
        ("every service is healthy and names the commit", copy.stands),
        ("sign in", copy.signs_in),
    ]
    if args.level == 2:
        steps += [("one scripted cycle", copy.cycle), ("the framework smoke", copy.smoke)]
    why = None
    try:
        for name, do in steps:
            copy.step(name, do)
    except TryFailed as e:
        why = f"{copy.steps[-1]['step']}: {e}"
    copy.record(why)
    print("\n" + (out / "summary.md").read_text() + f"\nEvidence: {out}")
    return 0 if why is None else 1


if __name__ == "__main__":
    sys.exit(main())
