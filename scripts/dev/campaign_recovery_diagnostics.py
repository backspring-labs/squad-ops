#!/usr/bin/env python3
"""SIP-0109 §12a's recovery guarantees, each injected live into a campaign (#1803).

The validation plan's §3 (``docs/plans/2-0-0-validation-plan.md``) designs one diagnostic per
guarantee. Each one waits for the campaign to reach the moment it injects at, injects from
outside the runtime (a restart, a kill, a CLI call), reads the outcome from the campaign's own
records, and writes a record with the facts it read and its verdict. It never edits a record, and
a verdict is a mechanism read from a record field, never a rate.

| diagnostic | injected when | the injection | passes when |
|---|---|---|---|
| ``restart-at:<state>`` | the campaign is in ``<state>``, with its run in flight when the state has one | runtime-api restarted | every row before the restart is unchanged, ruling count included; the campaign resumes from its last committed transition; every run in flight is taken up again (#1922) |
| ``restart-paused`` | any state that can pause | ``campaigns pause``, a restart, then ``campaigns resume`` | as above, the campaign still ``paused`` after the restart, and the resume applies |
| ``repeated-ruling`` | ``awaiting_ruling`` | a ruling, the same ruling again (same key), then the same key with another decision | the repeat replays (one applied row); the conflict is refused and recorded; neither launches |
| ``kill-before-promotion`` | an increment's implementation run logs its completion: the evaluator's last line | runtime-api killed (SIGKILL), then started | the accepted identity is the old one or the new one, the new one only with its one ``promote`` row |
| ``duplicate-completion`` | a cycle's continuation decision is committed | runtime-api restarted: its startup re-hearing hears every launched cycle again | each decision step of each cycle is one row; the cycle has one continuation decision; each launch intent is one cycle |
| ``abort-in-flight`` | a run of the campaign is ``running`` | ``campaigns abort`` | the running cycle is cancelled; no launch intent follows the abort; the campaign ends ``aborted`` |
| ``restart-squad:<from>-<to>`` | a run of the campaign is ``running``, at a moment drawn between those hours of the campaign | runtime-api and the six agents restarted at once | as ``restart-at``; every service healthy on the image it had; the interrupted run completes, and no task it had finished is asked for again |
| ``restart-queued-successor`` | the increment gate is open | a foreign model loaded, the ruling, a restart while the successor waits queued for the box, then the model unloaded | the successor is started once after the restart and the cycle goes on by its own rules (#2042) |

``restart-at:at_proposal`` also waits for the proposal task's dispatch before it restarts, and passes
only when the re-attach asks for it under the same id and the proposer answers that copy from its
stored reply, rather than running it again (#1934, SIP-0109 §24ao).

``restart-squad`` is for a window with nobody there (#3540): it prints the moment it drew only after it has
acted. It is armed before its campaign exists, so the campaign may be named ``next:<project>``, the
next one that project starts. Launch it detached, and read its record when the window ends::

    setsid nohup python scripts/dev/campaign_recovery_diagnostics.py next:<project> \\
        restart-squad:1-6 > <a log> 2>&1 &

**Every record also reads #2007:** no flow run of an ended run is still open in Prefect, and a run
in flight holds at most one. The tracker's own query reads it, and a Prefect that cannot be read fails
the record rather than reading as none open.

Every restart and kill also re-hears every cycle the campaign already decided (``rehear_ended``
hears each launched cycle of a live campaign), so each record carries the duplicate-completion
check over the whole log, not only the cycle it targets.

**The live run is two diagnostic campaigns on the registered deploy, with the box otherwise
idle.** Pass the campaign and its diagnostics in order:
``python scripts/dev/campaign_recovery_diagnostics.py <campaign_id> <diagnostic> ...``.

1. **The blocked legs.** A campaign with ``launch_blocked_attempts: 1``, started with a small foreign
   model resident (the free memory read before and after, plan §3's stated risk):
   ``restart-at:launch_blocked restart-at:escalated``. Then unload the model and resume it, and
   run ``restart-at:calibrating abort-in-flight``.
2. **The increment legs.** A campaign of one increment:
   ``restart-at:at_proposal restart-at:awaiting_ruling repeated-ruling restart-paused
   restart-at:building kill-before-promotion duplicate-completion abort-in-flight``. The first
   restart re-hears the calibration just decided; ``duplicate-completion`` targets the
   increment's decision; the abort lands on the next proposal run.

3. **2.1 rebuild 1** (2.1.0 plan §4 step 3): a campaign of one increment,
   ``restart-at:at_proposal restart-queued-successor duplicate-completion
   --foreign-model <a model no deploy declares>``
   (``examples/03_group_run/campaigns/2-1-0-rebuild1-diag.yaml``). The increment's cycle ends by
   its own rules, and the last record reads #2007 over every run the restarts touched.

The rulings this script makes are the diagnostic's, recorded with its reason. The supervision
policy of a counted set does not apply to a diagnostic campaign.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import random
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checkouts import main_checkout  # noqa: E402
from prefect_key import prefect_key  # noqa: E402
from verification_set_driver import DEPLOY_SERVICES, image_id, login  # noqa: E402

from squadops.campaigns.models import CampaignState  # noqa: E402
from squadops.cycles.naming import flow_run_name  # noqa: E402

REPO = main_checkout(Path(__file__).resolve().parents[2])
SQUADOPS = REPO / ".venv" / "bin" / "squadops"
RUNTIME = "squadops-runtime-api"
PROPOSER = "squadops-nat"
PROPOSAL_TASK = "strategy.propose_increment"
PREFECT_API = "http://localhost:4200/api"
OLLAMA = "http://localhost:11434"
#: The diagnostics that hold the box with a model no deploy record declares, named on the command
#: line (``--foreign-model``): while it is resident the box is not quiet, so a run start waits,
#: still queued (``RunAdmission.await_box``). The 2.0 blocked legs used ``llama3.1:8b`` (operator
#: notes, ``cmp_678167dcd86a``). Since #2676 a deploy declares it as Joi's own model, so resident it
#: leaves the box quiet, and a model the active record declares is refused before any injection.
HOLDS_THE_BOX = frozenset({"restart-queued-successor", "box-held-past-the-lease"})
_TERMINAL = frozenset({"completed", "failed", "cancelled"})
_DISPATCHED = re.compile(r"Dispatched task (\S+) \((\S+)\) to ")
_REPLAYED = re.compile(r"task_reply_replayed: task=(\S+)")
POLL_S = 15
#: A campaign named by the project that will start it: the next one from now on.
NEXT = "next:"
#: How long a wait with nobody there may last: a window of twelve hours, armed the evening before.
_ARMED_S = 36 * 3600
#: The states a campaign holds while a run of it is in flight: a restart there must take it up.
_RUN_IN_FLIGHT = frozenset({"calibrating", "at_proposal", "building", "repairing", "retrying"})


# ---------------------------------------------------------------------------------------------
# What the records say (read-only)
# ---------------------------------------------------------------------------------------------


def _psql(sql: str, tries: int = 5) -> list[list[str]]:
    """The rows a query answers. A call that fails is made again: a diagnostic waits hours for its
    moment, and one failed call would end it with nothing injected."""
    command = ["docker", "exec", "squadops-postgres", "psql", "-U", "squadops", "-d", "squadops"]
    command += ["-At", "-F", "\t", "-c", sql]
    while True:
        tries -= 1
        try:
            out = subprocess.run(command, check=True, capture_output=True, text=True).stdout
        except subprocess.CalledProcessError as e:
            if not tries:
                raise
            print(f"[{_now()}] a query failed, and is asked again: {e.stderr.strip()}", flush=True)
            time.sleep(POLL_S)
            continue
        return [line.split("\t") for line in out.splitlines() if line]


def _id(value: str) -> str:
    if not value.replace("_", "").isalnum():
        raise SystemExit(f"not an id: {value!r}")
    return value


def _name(value: str) -> str:
    """A project's id, which may hold a hyphen."""
    if not re.fullmatch(r"[\w-]+", value):
        raise SystemExit(f"not a project id: {value!r}")
    return value


@functools.cache
def project_of(cycle_id: str) -> str:
    [[project]] = _psql(f"select project_id from cycle_registry where cycle_id = '{_id(cycle_id)}'")
    return project


@dataclass(frozen=True)
class Row:
    seq: int
    operation: str
    outcome: str
    prior_state: str
    next_state: str
    target: str
    idempotency_key: str
    launch_id: str


def control_log(campaign_id: str) -> list[Row]:
    return [
        Row(int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7])
        for r in _psql(
            "select seq, operation, outcome, coalesce(prior_state,''), next_state, "
            "coalesce(target,''), idempotency_key, coalesce(launch_id,'') "
            f"from campaign_control_log where campaign_id = '{_id(campaign_id)}' order by seq"
        )
    ]


def campaign_state(campaign_id: str) -> tuple[str, str]:
    [[state, accepted]] = _psql(
        "select state, coalesce(accepted_identity,'') from campaigns "
        f"where campaign_id = '{_id(campaign_id)}'"
    )
    return state, accepted


def runs_of(campaign_id: str) -> list[tuple[str, str, str, str]]:
    """(cycle_id, run_id, workload_type, status) for every run of the campaign's cycles."""
    return [
        (r[0], r[1], r[2], r[3])
        for r in _psql(
            "select r.cycle_id, r.run_id, coalesce(r.workload_type,''), r.status "
            "from cycle_runs r join cycle_registry c on c.cycle_id = r.cycle_id "
            f"where c.campaign_id = '{_id(campaign_id)}' order by r.cycle_id, r.run_number"
        )
    ]


def cycles_per_launch(campaign_id: str) -> dict[str, int]:
    """How many cycles each launch intent of the campaign created (§12b: exactly one)."""
    return {
        r[0]: int(r[1])
        for r in _psql(
            "select source_launch_id, count(*) from cycle_registry "
            f"where campaign_id = '{_id(campaign_id)}' and source_launch_id is not null "
            "group by source_launch_id"
        )
    }


def _running(campaign_id: str) -> list[str]:
    return [r for _c, r, _w, st in runs_of(campaign_id) if st == "running"]


def _started_at(run_id: str) -> str:
    [[at]] = _psql(
        "select to_char(started_at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"') "
        f"from cycle_runs where run_id = '{_id(run_id)}'"
    )
    return at


def started_at(campaign_id: str) -> datetime | None:
    """When the campaign's start was committed, or ``None`` while it hasn't been."""
    rows = _psql(
        "select extract(epoch from min(committed_at)) from campaign_control_log where "
        f"campaign_id = '{_id(campaign_id)}' and operation = 'start' and outcome = 'applied' "
        "having count(*) > 0"
    )
    return datetime.fromtimestamp(float(rows[0][0]), UTC) if rows else None


def next_campaign(project_id: str, since: datetime) -> str | None:
    """The first campaign of the project created since then, or ``None``."""
    rows = _psql(
        f"select campaign_id from campaigns where project_id = '{_name(project_id)}' "
        f"and created_at >= to_timestamp({since.timestamp()}) order by created_at limit 1"
    )
    return rows[0][0] if rows else None


def finished_tasks(runs: Sequence[str]) -> set[str]:
    """The tasks these runs' checkpoints hold as finished."""
    ids = ", ".join(f"'{_id(r)}'" for r in runs)
    rows = _psql(
        "select distinct jsonb_array_elements_text(completed_task_ids) from run_checkpoints "
        f"where run_id in ({ids})"
    )
    return {r[0] for r in rows}


def _logs(container: str, since: str) -> str:
    out = subprocess.run(
        ["docker", "logs", "--since", since, container], capture_output=True, text=True
    )
    return out.stdout + out.stderr


def dispatched(log: str, task_type: str | None = None) -> list[str]:
    """The ids the runtime dispatched ``task_type`` under, in order (its ``Dispatched task`` line),
    or every task's."""
    return [m[1] for m in _DISPATCHED.finditer(log) if task_type in (None, m[2])]


def replayed(log: str) -> list[str]:
    """The task ids an agent answered from its stored reply (``task_reply_replayed``, #1929)."""
    return [m[1] for m in _REPLAYED.finditer(log)]


def open_flow_runs(runs: Sequence[tuple[str, str, str, str]]) -> dict[str, list[str]] | None:
    """Each run's flow runs Prefect still holds open, by the run's flow-run name: the tracker's
    own query, so this reads what the executor's cleanup reads (#2007). ``None`` when Prefect
    cannot be read: the tracker answers ``[]`` on a transport failure or a refused key, which would
    read as none. So the probe presents the key too; ``/health`` answers without it (#3642)."""
    import httpx

    from adapters.cycles.prefect_workflow_tracker import PrefectWorkflowTracker
    from squadops.config.schema import PrefectConfig

    headers = PrefectConfig(api_url=PREFECT_API, api_key=prefect_key()).request_headers()
    try:
        httpx.get(f"{PREFECT_API}/version", headers=headers, timeout=10).raise_for_status()
    except httpx.HTTPError:
        return None

    async def read() -> dict[str, list[str]]:
        tracker = PrefectWorkflowTracker(PREFECT_API, headers=headers, timeout=10)
        return {
            r: await tracker.find_active_flow_run_ids([flow_run_name(project_of(c), c, r)])
            for c, r, _w, _s in runs
        }

    return asyncio.run(read())


def _queued_successor(campaign_id: str, cycle_id: str) -> str | None:
    """The run #2042's window holds: the cycle's latest run queued, after only completed runs."""
    runs = [(r, st) for c, r, _w, st in runs_of(campaign_id) if c == cycle_id and st != "cancelled"]
    if len(runs) > 1 and runs[-1][1] == "queued" and all(st == "completed" for _r, st in runs[:-1]):
        return runs[-1][0]
    return None


# ---------------------------------------------------------------------------------------------
# The verdicts (pure: each reads what the records hold before and after)
# ---------------------------------------------------------------------------------------------


@dataclass
class Verdict:
    diagnostic: str
    passed: bool
    facts: dict = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    def fail(self, failures: Sequence[str]) -> Verdict:
        self.failures.extend(failures)
        self.passed = self.passed and not failures
        return self


def _applied(rows: Sequence[Row]) -> list[Row]:
    return [r for r in rows if r.outcome == "applied"]


def _rulings(rows: Sequence[Row]) -> int:
    return sum(1 for r in _applied(rows) if r.operation == "rule")


def _last_transition(rows: Sequence[Row]) -> Row | None:
    return next((r for r in reversed(_applied(rows)) if not r.operation.startswith("lease_")), None)


def _continuations(rows: Sequence[Row], cycle_id: str) -> list[Row]:
    """A cycle's continuation decision: the ``decide`` row that leaves ``evaluating`` (or, for a
    calibration, the one decision it has). Hearing the cycle's end is its own ``decide`` row,
    into ``evaluating``, so a healthy increment has two decide rows and one continuation."""
    return [
        r
        for r in _applied(rows)
        if r.operation == "decide" and r.target == cycle_id and r.next_state != "evaluating"
    ]


def decided_once(rows: Sequence[Row], launched: Mapping[str, int]) -> list[str]:
    """§12a over the whole log: each decision step of each cycle (keyed by the state it left)
    is one applied row, each cycle has at most one continuation decision, and each launch
    intent created at most one cycle (§12b). A cycle heard twice breaks the first two; a second
    launch for one intent breaks the third."""
    decides = [r for r in _applied(rows) if r.operation == "decide"]
    steps = Counter((r.target, r.prior_state) for r in decides)
    continuations = Counter(r.target for r in decides if r.next_state != "evaluating")
    return [
        *(
            f"{c}: the decision from {s} taken {n} times"
            for (c, s), n in sorted(steps.items())
            if n > 1
        ),
        *(f"{c}: {n} continuation decisions" for c, n in sorted(continuations.items()) if n > 1),
        *(f"{lnc}: launched as {n} cycles" for lnc, n in sorted(launched.items()) if n > 1),
    ]


def restart_kept_the_log(
    name: str, before: Sequence[Row], after: Sequence[Row], state_after: str
) -> Verdict:
    """A restart loses nothing: every row before it is still there, unchanged, and the campaign
    resumes from its last committed transition (§12a: the state is the log's last committed
    transition) — the first row after the restart leaves that state, or, with none, the
    campaign is still in it."""
    failures = []
    if list(after[: len(before)]) != list(before):
        failures.append("a row committed before the restart changed or vanished")
    if _rulings(after[: len(before)]) != _rulings(before):
        failures.append("a ruling was lost")
    last = _last_transition(before)
    resumed = [r for r in _applied(after[len(before) :]) if not r.operation.startswith("lease_")]
    if last is not None:
        if resumed and resumed[0].prior_state != last.next_state:
            failures.append(
                f"resumed from {resumed[0].prior_state}, not the last committed {last.next_state}"
            )
        if not resumed and state_after != last.next_state:
            failures.append(
                f"the campaign is {state_after}, not the last committed {last.next_state}"
            )
    return Verdict(
        name,
        not failures,
        {
            "rows_before": len(before),
            "rows_after": len(after),
            "last_before": asdict(last) if last else None,
            "state_after": state_after,
        },
        failures,
    )


def flow_runs_left_open(
    runs: Sequence[tuple[str, str, str, str]], open_by_run: Mapping[str, Sequence[str]] | None
) -> list[str]:
    """#2007: no flow run of an ended run stays open, and a run in flight holds at most one (the
    restart's re-attach opens its own, and ends the dead process's)."""
    if open_by_run is None:
        return ["Prefect could not be read, so the open flow runs are unread"]
    out = []
    for _c, run_id, _w, status in runs:
        held = list(open_by_run.get(run_id, ()))
        if status in _TERMINAL and held:
            out.append(f"{run_id} is {status} and {len(held)} flow run(s) of it are open: {held}")
        elif len(held) > 1:
            out.append(f"{run_id} is {status} and {len(held)} flow runs of it are open: {held}")
    return out


def proposal_answered_once(
    before: Sequence[str], after: Sequence[str], answered_from_store: Sequence[str]
) -> list[str]:
    """#1934: the re-attach asks for the in-flight proposal task under the id it was dispatched
    with, and the proposer answers that copy from its stored reply instead of running it again.
    Rebuild 18's shape was a second id (``68de55e6f36b`` then ``532815c18eb5``), run in full."""
    if not before:
        return ["no proposal task was dispatched before the restart, so the window was missed"]
    if not after:
        return ["the re-attach dispatched no proposal task"]
    out = [
        f"re-dispatched as {t}, an id the proposer was never sent" for t in after if t not in before
    ]
    out += [
        f"{t}: the proposer did not answer the copy from its stored reply"
        for t in after
        if t in before and t not in answered_from_store
    ]
    return out


def queued_successor_verdict(
    successor: str | None, queued_after_restart: bool, starts: int, live_runs_at_position: int
) -> list[str]:
    """#2042: a successor left queued by a restart is started once, by the startup re-attach."""
    if successor is None:
        return ["no successor was queued when the runtime went down, so the window was missed"]
    out = []
    if not queued_after_restart:
        out.append(
            f"{successor} was not still queued after the restart, so the restart did not hold it"
        )
    if starts == 0:
        out.append(f"{successor} was never started after the restart: the cycle is stranded")
    elif starts > 1:
        out.append(f"{successor} was started {starts} times after the restart")
    if live_runs_at_position != 1:
        out.append(f"{live_runs_at_position} runs hold the successor's position")
    return out


def interrupted_work_verdict(
    ended: Mapping[str, str],
    finished_before: set[str],
    asked_after: Sequence[str],
    images: Mapping[str, tuple[str, str]],
    unhealthy: Sequence[str],
) -> list[str]:
    """What a restart of the runtime and the squad together may not cost: an interrupted run that
    doesn't complete, or a finished task asked for again. ``images`` is each service's image before
    and after: another one means that a deploy fell into the reading."""
    return [
        *(f"{run} ended {status}" for run, status in ended.items() if status != "completed"),
        *(
            f"{t} had finished, and was asked for again"
            for t in dict.fromkeys(asked_after)
            if t in finished_before
        ),
        *(f"{s} changed its image" for s, (was, now) in images.items() if was != now),
        *(f"{s} isn't healthy after the restart" for s in unhealthy),
    ]


def reattach_verdict(in_flight: Sequence[str], taken_up: Sequence[str]) -> list[str]:
    """#1922: every run in flight at the restart is executed again after it."""
    return [f"{run}: not taken up after the restart" for run in in_flight if run not in taken_up]


def repeated_ruling_verdict(rows: Sequence[Row], key: str) -> Verdict:
    """The same key twice is one applied row (the repeat replays it); the same key with other
    content is refused and recorded (§12a); nothing either one writes launches."""
    applied = [r for r in rows if r.idempotency_key == key and r.outcome == "applied"]
    refused = [r for r in rows if r.idempotency_key == key and r.outcome == "refused"]
    failures = []
    if len(applied) != 1:
        failures.append(f"{len(applied)} applied rows for the key, not 1")
    if len(refused) != 1:
        failures.append(f"{len(refused)} refused rows for the conflicting key, not 1")
    if any(r.launch_id for r in [*applied, *refused]):
        failures.append("a ruling row carries a launch intent")
    return Verdict(
        "repeated-ruling",
        not failures,
        {"applied": len(applied), "refused": len(refused)},
        failures,
    )


def duplicate_completion_verdict(
    rows: Sequence[Row], cycle_id: str, launched: Mapping[str, int]
) -> Verdict:
    """The cycle a restart re-heard right after its decision is decided once: one continuation
    decision, and the intent it launched is one cycle (§12a, §12b). The whole log's check is
    ``decided_once``, which every restart runs."""
    continuations = _continuations(rows, cycle_id)
    launches = sorted({r.launch_id for r in _applied(rows) if r.target == cycle_id and r.launch_id})
    failures = []
    if len(continuations) != 1:
        failures.append(f"{len(continuations)} continuation decisions for {cycle_id}, not 1")
    failures.extend(
        f"{lnc}: launched as {launched.get(lnc, 0)} cycles, not 1"
        for lnc in launches
        if launched.get(lnc, 0) != 1
    )
    return Verdict(
        "duplicate-completion",
        not failures,
        {"cycle": cycle_id, "continuations": len(continuations), "launches": launches},
        failures,
    )


def no_partial_promotion_verdict(
    accepted_before: str, accepted_after: str, rows: Sequence[Row], exercised: bool
) -> Verdict:
    """The accepted identity changes only by a ``promote`` row (§12a), and at most one. A kill
    that landed after the promotion committed did not interrupt it: not exercised, so no
    pass."""
    promotes = [r for r in _applied(rows) if r.operation == "promote"]
    failures = []
    if not exercised:
        failures.append("the promotion committed before the kill: the window was not hit")
    if accepted_after != accepted_before and not promotes:
        failures.append("the accepted identity changed with no promote row")
    if len(promotes) > 1:
        failures.append(f"{len(promotes)} promote rows for one evaluation")
    return Verdict(
        "kill-before-promotion",
        not failures,
        {
            "accepted_before": accepted_before,
            "accepted_after": accepted_after,
            "promotes": len(promotes),
            "exercised": exercised,
        },
        failures,
    )


def infrastructure_retry_verdict(
    terminal: str, binding: Mapping[str, object], launch_id: str
) -> Verdict:
    """#1824: a run the box refuses past its lease ends outside the work, and the campaign retries
    its cycle: the run's summary records ``infrastructure_failed``, the cycle's continuation is
    row 10 (``retry``), and that decision launches one retry."""
    failures = []
    if terminal != "infrastructure_failed":
        failures.append(
            f"the run ended as {terminal or 'nothing recorded'}, not infrastructure_failed"
        )
    if (binding.get("row"), binding.get("action")) != (10, "retry"):
        failures.append(
            f"the continuation was row {binding.get('row')} ({binding.get('action')}), "
            "not row 10 (retry)"
        )
    if not launch_id:
        failures.append("the retry decision launched nothing")
    return Verdict(
        "box-held-past-the-lease",
        not failures,
        {"terminal": terminal, "decision": dict(binding), "launch_id": launch_id},
        failures,
    )


def abort_verdict(rows: Sequence[Row], state: str, cancelled_runs: int) -> Verdict:
    """An abort is terminal: no launch intent after it, the campaign completed as aborted,
    and the running cycle cancelled by the existing path."""
    abort = next((r for r in _applied(rows) if r.operation == "abort"), None)
    failures = []
    if abort is None:
        failures.append("no applied abort row")
    else:
        after = [r for r in _applied(rows) if r.seq > abort.seq and r.launch_id]
        if after:
            failures.append(f"{len(after)} launch intent(s) after the abort")
    if state != "completed":
        failures.append(f"the campaign is {state}, not completed")
    if cancelled_runs < 1:
        failures.append("no run was cancelled")
    return Verdict(
        "abort-in-flight",
        not failures,
        {"state": state, "cancelled_runs": cancelled_runs},
        failures,
    )


# ---------------------------------------------------------------------------------------------
# Injections and waiting
# ---------------------------------------------------------------------------------------------


def _now() -> str:
    return f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}"


def wait_for[T](reading: Callable[[], T], what: str, timeout_s: int = 4 * 3600) -> T:
    """The first reading that holds something, so that a caller acts on what it waited for."""
    deadline = time.monotonic() + timeout_s
    while not (read := reading()):
        if time.monotonic() > deadline:
            raise SystemExit(f"timed out waiting for {what}")
        time.sleep(POLL_S)
    print(f"[{_now()}] {what}", flush=True)
    return read


def _healthy() -> None:
    wait_for(
        lambda: (
            subprocess.run(
                ["curl", "-sf", "-o", "/dev/null", "http://localhost:8001/health"]
            ).returncode
            == 0
        ),
        "runtime-api healthy",
        timeout_s=300,
    )
    time.sleep(2 * POLL_S)  # the startup drain, re-hearing and re-attach run once it is up


def restart_runtime() -> str:
    """A graceful restart (SIGTERM, then the stop timeout). Returns when it went down."""
    since = _now()
    subprocess.run(["docker", "restart", RUNTIME], check=True, capture_output=True)
    _healthy()
    return since


def restart_deploy() -> str:
    """The runtime and the six agents, restarted at once. Each container's restart is the Docker
    daemon's own, so this process can die here without leaving one of them down."""
    since = _now()
    going = [
        subprocess.Popen(["docker", "restart", f"squadops-{s}"], stdout=subprocess.DEVNULL)
        for s in DEPLOY_SERVICES
    ]
    if any([p.wait() for p in going]):
        raise SystemExit("docker restart failed: read `docker ps` before anything else")
    _healthy()
    return since


def _unhealthy(services: Sequence[str], timeout_s: int = 300) -> list[str]:
    """The services Docker doesn't call healthy within the time."""
    deadline = time.monotonic() + timeout_s
    while True:
        said = {
            s: subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Health.Status}}", f"squadops-{s}"],
                capture_output=True,
                text=True,
            ).stdout.strip()
            for s in services
        }
        sick = [s for s, state in said.items() if state != "healthy"]
        if not sick or time.monotonic() > deadline:
            return sick
        time.sleep(POLL_S)


def _ended(campaign_id: str, runs: Sequence[str], timeout_s: int = 3 * 3600) -> dict[str, str]:
    """How each run ended, or the status it still had when the time was up."""
    deadline = time.monotonic() + timeout_s
    while True:
        held = {r: st for _c, r, _w, st in runs_of(campaign_id) if r in runs}
        if _TERMINAL.issuperset(held.values()) or time.monotonic() > deadline:
            return held
        time.sleep(POLL_S)


def kill_runtime[T](read_at_kill: Callable[[], T]) -> tuple[str, T]:
    """A crash: SIGKILL, no shutdown path, then a start. ``read_at_kill`` reads the records
    while the process is down, before the start: what the dead process committed, and nothing
    the restarted one did. Read after the start, it saw the re-attach's own promotion, and the
    first live run recorded a hit window as missed (2026-10-03, ``cmp_e39d5b9c24c6``).
    Returns when it was killed, and that read."""
    since = _now()
    subprocess.run(["docker", "kill", RUNTIME], check=True, capture_output=True)
    at_kill = read_at_kill()
    subprocess.run(["docker", "start", RUNTIME], check=True, capture_output=True)
    _healthy()
    return since, at_kill


def _taken_up(since: str, runs: Sequence[str], timeout_s: int = 300) -> list[str]:
    """The runs runtime-api executed again after ``since`` (its ``Executing run`` line)."""
    deadline = time.monotonic() + timeout_s
    while True:
        text = _logs(RUNTIME, since)
        taken = [r for r in runs if f"Executing run {r} " in text]
        if len(taken) == len(runs) or time.monotonic() > deadline:
            return taken
        time.sleep(POLL_S)


def squadops(*args: str) -> subprocess.CompletedProcess:
    """A CLI call, logged in first, by the driver's rule: the token lasts minutes and a
    diagnostic waits hours for its moment. On an expired session a ruling, a pause or an abort
    fails, and the next wait (the pause landing, the campaign completing) can never pass."""
    login(str(SQUADOPS))
    return subprocess.run([str(SQUADOPS), *args], capture_output=True, text=True)


def _record(campaign_id: str, verdict: Verdict) -> Path:
    runs = runs_of(campaign_id)
    left_open = flow_runs_left_open(runs, open_flow_runs(runs))
    verdict.facts["flow_runs_left_open"] = left_open
    verdict.fail(left_open)
    verdict.facts["runtime_image"] = subprocess.run(
        ["docker", "inspect", "-f", "{{.Image}}", RUNTIME], capture_output=True, text=True
    ).stdout.strip()
    folder = REPO / "var" / "campaigns" / campaign_id / "diagnostics"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{verdict.diagnostic}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(asdict(verdict), indent=2, default=str) + "\n")
    print(
        f"{verdict.diagnostic}: {'PASS' if verdict.passed else 'FAIL'} {verdict.failures} -> {path}",
        flush=True,
    )
    return path


# ---------------------------------------------------------------------------------------------
# The diagnostics
# ---------------------------------------------------------------------------------------------


def _restarted(campaign_id: str, name: str, inject: Callable[[], str]) -> Verdict:
    """Inject, then read: the log kept, the campaign resumed, every run in flight taken up, and
    nothing decided twice by the re-hearing."""
    in_flight = _running(campaign_id)
    before = control_log(campaign_id)
    since = inject()
    verdict = restart_kept_the_log(
        name, before, control_log(campaign_id), campaign_state(campaign_id)[0]
    )
    taken = _taken_up(since, in_flight) if in_flight else []
    verdict.facts.update({"injected_at": since, "in_flight": in_flight, "taken_up": taken})
    return verdict.fail(
        [
            *reattach_verdict(in_flight, taken),
            *decided_once(control_log(campaign_id), cycles_per_launch(campaign_id)),
        ]
    )


def _proposal_in_flight(campaign_id: str) -> str | None:
    running = [r for _c, r, w, st in runs_of(campaign_id) if w == "proposal" and st == "running"]
    return running[-1] if running else None


def restart_at(campaign_id: str, state: str) -> Verdict:
    def there() -> bool:
        if campaign_state(campaign_id)[0] != state:
            return False
        if state == "at_proposal":  # #1934's window: the proposal task is with the proposer
            run = _proposal_in_flight(campaign_id)
            return run is not None and bool(
                dispatched(_logs(RUNTIME, _started_at(run)), PROPOSAL_TASK)
            )
        return state not in _RUN_IN_FLIGHT or bool(_running(campaign_id))

    wait_for(
        there,
        f"the campaign is {state}"
        + (" with its proposal task dispatched" if state == "at_proposal" else "")
        + (" with a run in flight" if state in _RUN_IN_FLIGHT - {"at_proposal"} else ""),
    )
    if state != "at_proposal":
        return _restarted(campaign_id, f"restart-at-{state}", restart_runtime)
    run = _proposal_in_flight(campaign_id)
    before = dispatched(_logs(RUNTIME, _started_at(run)), PROPOSAL_TASK)
    verdict = _restarted(campaign_id, "restart-at-at_proposal", restart_runtime)
    since = verdict.facts["injected_at"]
    # The copy is answered once the original finishes, so it is read when the run has ended.
    wait_for(
        lambda: dict((r, st) for _c, r, _w, st in runs_of(campaign_id)).get(run) != "running",
        "the proposal run ended",
        timeout_s=3600,
    )
    after = dispatched(_logs(RUNTIME, since), PROPOSAL_TASK)
    from_store = replayed(_logs(PROPOSER, since))
    verdict.facts.update(
        {
            "proposal_dispatched_before": before,
            "proposal_dispatched_after": after,
            "proposal_answered_from_store": from_store,
        }
    )
    return verdict.fail(proposal_answered_once(before, after, from_store))


def restart_squad(campaign_id: str, hours: tuple[float, float]) -> Verdict:
    """The runtime and the squad's agents restarted at once, while a run is going, at a moment drawn
    between two hours of the campaign. Nobody is told it: it is printed once the restart is made.

    A campaign that ends before its moment was never interrupted, and the record says so."""
    begun = wait_for(lambda: started_at(campaign_id), "the campaign started", _ARMED_S)
    drawn = random.SystemRandom().uniform(*hours)
    due = begun + timedelta(hours=drawn)

    def moment() -> tuple[str, list[str]] | None:
        state, running = campaign_state(campaign_id)[0], _running(campaign_id)
        if state == "completed" or (running and datetime.now(UTC) >= due):
            return state, running
        return None

    state, going = wait_for(moment, "the moment came, or the campaign ended", _ARMED_S)
    facts = {
        "campaign_started": f"{begun:%Y-%m-%dT%H:%M:%SZ}",
        "between_hours": list(hours),
        "drawn_hour": round(drawn, 3),
    }
    if state == "completed":
        why = "the campaign ended before the moment drawn, so nothing was interrupted"
        return Verdict("restart-squad", False, facts, [why])
    asked_before = dispatched(_logs(RUNTIME, min(_started_at(r) for r in going)))
    finished = finished_tasks(going)
    images = {s: image_id(s) for s in DEPLOY_SERVICES}
    verdict = _restarted(campaign_id, "restart-squad", restart_deploy)
    interrupted = verdict.facts["in_flight"]
    if not interrupted:
        verdict.fail(["no run was going any more when the restart was made"])
    unhealthy = _unhealthy(DEPLOY_SERVICES)
    ended = _ended(campaign_id, interrupted)
    asked_after = dispatched(_logs(RUNTIME, verdict.facts["injected_at"]))
    verdict.facts |= facts | {
        "ended": ended,
        "ended_seen_at": _now(),
        "finished_before": len(finished),
        "in_flight_tasks": [t for t in dict.fromkeys(asked_after) if t in asked_before],
        "state_at_the_end": campaign_state(campaign_id)[0],
    }
    verdict.fail(
        interrupted_work_verdict(
            ended,
            finished,
            asked_after,
            {s: (was, image_id(s)) for s, was in images.items()},
            unhealthy,
        )
    )
    # A cycle heard twice shows once its run has ended, which is after the restart's own reading.
    twice = decided_once(control_log(campaign_id), cycles_per_launch(campaign_id))
    return verdict.fail([f for f in twice if f not in verdict.failures])


def restart_paused(campaign_id: str) -> Verdict:
    reason = "#1803 diagnostic: a restart while paused"
    squadops("campaigns", "pause", campaign_id, "--reason", reason)
    wait_for(lambda: campaign_state(campaign_id)[0] == "paused", "the campaign paused", 300)
    verdict = _restarted(campaign_id, "restart-paused", restart_runtime)
    resumed = squadops("campaigns", "resume", campaign_id, "--reason", reason)
    verdict.facts["state_after_resume"] = campaign_state(campaign_id)[0]
    return verdict.fail(
        [f"the resume did not apply: {resumed.stderr.strip()[-200:]}"]
        if resumed.returncode or verdict.facts["state_after_resume"] == "paused"
        else []
    )


def _change_request(cycle_id: str, run_id: str, folder: Path) -> Path:
    listed = squadops(
        "--json",
        "artifacts",
        "list",
        "--project",
        project_of(cycle_id),
        "--cycle",
        cycle_id,
        "--run",
        run_id,
    )
    [art] = [
        a["artifact_id"]
        for a in json.loads(listed.stdout)
        if a["filename"] == "change_request.yaml"
    ]
    path = folder / "change_request.yaml"
    squadops("artifacts", "download", art, "--out", str(path))
    return path


def _at_the_ruling(campaign_id: str) -> tuple[str, str]:
    """Wait for the increment gate, and return the proposal run it rules on: (cycle, run)."""
    wait_for(
        lambda: campaign_state(campaign_id)[0] == "awaiting_ruling", "the increment gate is open"
    )
    return [
        (c, r) for c, r, w, st in runs_of(campaign_id) if w == "proposal" and st == "completed"
    ][-1]


def _rule(
    cycle_id: str, run_id: str, notes: str, key: str, decisions: Sequence[str]
) -> list[subprocess.CompletedProcess]:
    """The increment ruling, once per decision flag in ``decisions``, under one key."""
    with tempfile.TemporaryDirectory() as tmp:
        change_request = _change_request(cycle_id, run_id, Path(tmp))
        base = [
            "runs",
            "gate",
            project_of(cycle_id),
            cycle_id,
            run_id,
            "progress_increment_ruling",
            "--notes",
            notes,
            "--change-request",
            str(change_request),
            "--idempotency-key",
            key,
        ]
        return [squadops(*base, flag) for flag in decisions]


def repeated_ruling(campaign_id: str) -> Verdict:
    cycle_id, run_id = _at_the_ruling(campaign_id)
    key = f"diag-repeat-{run_id}"
    notes = "#1803 diagnostic: a ruling, repeated with its key, then the key reused for a reject"
    first, again, conflict = _rule(
        cycle_id, run_id, notes, key, ("--approve", "--approve", "--reject")
    )
    verdict = repeated_ruling_verdict(control_log(campaign_id), key)
    verdict.facts["cli"] = [first.returncode, again.returncode, conflict.returncode]
    wait_for(
        lambda: any(c == cycle_id and w == "framing" for c, _r, w, _s in runs_of(campaign_id)),
        "framing started after the ruling",
        timeout_s=600,
    )
    return verdict


def _available_gb() -> int:
    with open("/proc/meminfo") as f:
        kb = next(int(line.split()[1]) for line in f if line.startswith("MemAvailable:"))
    return kb // (1024 * 1024)


def _ollama_keep(model: str, keep_alive: str | int) -> None:
    payload = json.dumps({"model": model, "keep_alive": keep_alive})
    subprocess.run(
        ["curl", "-sf", f"{OLLAMA}/api/generate", "-d", payload],
        check=True,
        capture_output=True,
        timeout=600,
    )


@contextmanager
def box_held_by(model: str) -> Iterator[dict]:
    """The box is not quiet while ``model`` is resident. Unloaded on the way out, whatever
    happened: a foreign model left resident refuses every launch after this diagnostic."""
    facts = {"model": model, "available_gb_before": _available_gb()}
    _ollama_keep(model, "2h")
    try:
        facts["available_gb_loaded"] = _available_gb()
        yield facts
    finally:
        _ollama_keep(model, 0)
        facts["available_gb_after_unload"] = _available_gb()


def restart_queued_successor(campaign_id: str, foreign_model: str) -> Verdict:
    """#2042: the ruling's successor run is created queued and waits for the box, which a foreign
    model holds; the runtime restarts in that window; then the box is freed. The startup
    re-attach must start the successor, once."""
    cycle_id, run_id = _at_the_ruling(campaign_id)
    before = control_log(campaign_id)
    notes = "#2042 diagnostic: a restart while the ruling's successor waits, queued, for the box"
    with box_held_by(foreign_model) as held:
        _rule(cycle_id, run_id, notes, f"diag-successor-{run_id}", ("--approve",))
        wait_for(
            lambda: (
                (s := _queued_successor(campaign_id, cycle_id)) is not None
                and f"run_start_waiting_for_box run={s}" in _logs(RUNTIME, _started_at(run_id))
            ),
            "the successor is queued, waiting for the box",
            timeout_s=900,
        )
        successor = _queued_successor(campaign_id, cycle_id)
        since = restart_runtime()
        queued_after = _queued_successor(campaign_id, cycle_id) == successor
    taken = _taken_up(since, [successor], timeout_s=900)
    starts = _logs(RUNTIME, since).count(f"Executing run {successor} ")
    position = [
        r
        for c, r, w, st in runs_of(campaign_id)
        if c == cycle_id and st != "cancelled" and r != run_id and w == _workload_of(successor)
    ]
    verdict = restart_kept_the_log(
        "restart-queued-successor",
        before,
        control_log(campaign_id),
        campaign_state(campaign_id)[0],
    )
    verdict.facts.update(
        {
            "box": held,
            "injected_at": since,
            "successor": successor,
            "queued_after_restart": queued_after,
            "taken_up": taken,
            "starts_after_restart": starts,
        }
    )
    return verdict.fail(
        [
            *queued_successor_verdict(successor, queued_after, starts, len(position)),
            *decided_once(control_log(campaign_id), cycles_per_launch(campaign_id)),
        ]
    )


def _run_terminal(run_id: str) -> str:
    """The terminal kind a run's persisted summary records (SIP-0108 §4.1), or ``''``."""
    rows = _psql(
        "select coalesce(summary->'terminal'->>'kind','') from run_loop_summaries "
        f"where run_id = '{_id(run_id)}'"
    )
    return rows[0][0] if rows else ""


def _continuation(campaign_id: str, cycle_id: str) -> tuple[dict, str] | None:
    """The cycle's continuation decision: its binding and the launch it made, or ``None``."""
    rows = _psql(
        "select binding::text, coalesce(launch_id,'') from campaign_control_log "
        f"where campaign_id = '{_id(campaign_id)}' and operation = 'decide' and outcome = "
        f"'applied' and target = '{_id(cycle_id)}' and next_state <> 'evaluating' order by seq"
    )
    return (json.loads(rows[-1][0]), rows[-1][1]) if rows else None


def box_held_past_the_lease(campaign_id: str, foreign_model: str) -> Verdict:
    """#1824: the ruling's successor run waits for a box a foreign model holds past one full
    lease of its campaign, and is refused (``RunAdmission.await_box``). The run must end as an
    infrastructure failure and the campaign retry the cycle (row 10), not escalate (row 14).
    Run it on a campaign whose ``lease_expiry_s`` is short: the box is held that long."""
    cycle_id, run_id = _at_the_ruling(campaign_id)
    lease_s = int(
        _psql(
            f"select policy->>'lease_expiry_s' from campaigns where campaign_id = '{_id(campaign_id)}'"
        )[0][0]
    )
    notes = "#1824 diagnostic: the ruling's successor waits for a box held past one full lease"
    successor: list[str] = []

    def refused() -> bool:
        runs = [
            (r, st)
            for c, r, w, st in runs_of(campaign_id)
            if c == cycle_id and r != run_id and w != "proposal"
        ]
        successor[:] = [r for r, _st in runs[-1:]]
        return bool(runs) and runs[-1][1] == "failed"

    with box_held_by(foreign_model) as held:
        _rule(cycle_id, run_id, notes, f"diag-infra-{run_id}", ("--approve",))
        wait_for(refused, "the successor is refused by the held box", timeout_s=lease_s + 900)
    wait_for(
        lambda: _continuation(campaign_id, cycle_id) is not None,
        "the cycle's continuation decision committed",
        timeout_s=600,
    )
    binding, launch_id = _continuation(campaign_id, cycle_id)
    verdict = infrastructure_retry_verdict(_run_terminal(successor[0]), binding, launch_id)
    verdict.facts.update({"box": held, "lease_s": lease_s, "successor": successor[0]})
    return verdict


def _workload_of(run_id: str) -> str:
    [[workload]] = _psql(
        f"select coalesce(workload_type,'') from cycle_runs where run_id = '{_id(run_id)}'"
    )
    return workload


def kill_before_promotion(campaign_id: str) -> Verdict:
    wait_for(
        lambda: any(
            w == "implementation" and st == "running" for _c, _r, w, st in runs_of(campaign_id)
        ),
        "an increment's implementation run in flight",
    )
    [(cycle_id, run_id)] = [
        (c, r) for c, r, w, st in runs_of(campaign_id) if w == "implementation" and st == "running"
    ][-1:]
    accepted_before = campaign_state(campaign_id)[1]
    seq_before = len(control_log(campaign_id))
    # The window is the completion hook's: the run's last line, then the promotion. A poll misses
    # it, so the log is followed and the kill sent on the line.
    follow = subprocess.Popen(
        ["docker", "logs", "-f", "--since", _now(), RUNTIME],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    completed, checked = False, time.monotonic()
    for line in follow.stdout:
        if f"Run {run_id} completed successfully" in line:
            completed = True
            break
        if time.monotonic() - checked > POLL_S:  # a run that ends otherwise never logs the line
            checked = time.monotonic()
            if run_id not in _running(campaign_id):
                break

    def committed() -> list[Row]:
        return control_log(campaign_id)[seq_before:]

    killed_at, at_kill = kill_runtime(committed) if completed else (_now(), committed())
    follow.kill()
    exercised = completed and not any(
        r.target == cycle_id and r.operation in ("promote", "decide") for r in _applied(at_kill)
    )
    wait_for(
        lambda: bool(_continuations(control_log(campaign_id), cycle_id)),
        "the cycle decided after the kill",
        timeout_s=1800,
    )
    rows = control_log(campaign_id)
    verdict = no_partial_promotion_verdict(
        accepted_before, campaign_state(campaign_id)[1], rows[seq_before:], exercised
    )
    verdict.facts.update({"run": run_id, "killed_at": killed_at, "completed": completed})
    return verdict.fail(decided_once(rows, cycles_per_launch(campaign_id)))


def duplicate_completion(campaign_id: str) -> Verdict:
    latest: list[Row] = []

    def decided() -> bool:
        decides = [r for r in _applied(control_log(campaign_id)) if r.operation == "decide"]
        latest[:] = decides[-1:] if decides and decides[-1].next_state != "evaluating" else []
        return bool(latest)

    wait_for(decided, "a cycle's continuation decision committed")
    cycle_id = latest[0].target
    verdict = _restarted(campaign_id, "duplicate-completion", restart_runtime)
    # The startup drain launches what the decision intended; give it its window.
    launches = {
        r.launch_id
        for r in _applied(control_log(campaign_id))
        if r.target == cycle_id and r.launch_id
    }
    deadline = time.monotonic() + 120
    while not launches <= set(cycles_per_launch(campaign_id)) and time.monotonic() < deadline:
        time.sleep(POLL_S)
    targeted = duplicate_completion_verdict(
        control_log(campaign_id), cycle_id, cycles_per_launch(campaign_id)
    )
    verdict.facts.update(targeted.facts)
    return verdict.fail(targeted.failures)


def abort_in_flight(campaign_id: str) -> Verdict:
    wait_for(lambda: bool(_running(campaign_id)), "a run of the campaign in flight")
    squadops("campaigns", "abort", campaign_id, "--reason", "#1803 diagnostic: an abort mid-cycle")
    wait_for(lambda: campaign_state(campaign_id)[0] == "completed", "the campaign completed", 600)
    cancelled = sum(1 for *_x, st in runs_of(campaign_id) if st == "cancelled")
    return abort_verdict(control_log(campaign_id), campaign_state(campaign_id)[0], cancelled)


DIAGNOSTICS: dict[str, Callable[..., Verdict]] = {
    "restart-paused": restart_paused,
    "repeated-ruling": repeated_ruling,
    "kill-before-promotion": kill_before_promotion,
    "duplicate-completion": duplicate_completion,
    "abort-in-flight": abort_in_flight,
    "restart-queued-successor": restart_queued_successor,
    "box-held-past-the-lease": box_held_past_the_lease,
}


def _declared_models() -> set[str]:
    """The models the active deploy record declares (#1720)."""
    rows = _psql("select models::text from deploy_records order by recorded_at desc limit 1")
    return {m["model"] for m in json.loads(rows[0][0])} if rows else set()


def _hours(text: str) -> tuple[float, float]:
    """``1-6``: from the end of the first hour to the end of the sixth."""
    said = re.fullmatch(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", text)
    if not said or float(said[1]) > float(said[2]):
        raise argparse.ArgumentTypeError(f"not two hours of a campaign, such as 1-6: {text!r}")
    return float(said[1]), float(said[2])


def _named(campaign: str) -> str:
    """The campaign's id. ``next:<project>`` waits for the first one that project creates from now."""
    if not campaign.startswith(NEXT):
        return _id(campaign)
    project, since = _name(campaign.removeprefix(NEXT)), datetime.now(UTC)
    print(f"[{_now()}] armed for the next campaign of {project}", flush=True)
    return _id(wait_for(lambda: next_campaign(project, since), "its campaign exists", _ARMED_S))


def _diagnostic(spec: str, foreign_model: str | None) -> Callable[[str], Verdict]:
    if spec in HOLDS_THE_BOX:
        if not foreign_model:
            raise argparse.ArgumentTypeError(
                f"{spec} holds the box with a model no deploy declares: name it (--foreign-model)"
            )
        return lambda campaign_id: DIAGNOSTICS[spec](campaign_id, foreign_model)
    if spec.startswith("restart-at:"):
        state = spec.removeprefix("restart-at:")
        if state not in {s.value for s in CampaignState} - {"draft", "completed"}:
            raise argparse.ArgumentTypeError(f"not a state a campaign restarts in: {state}")
        return lambda campaign_id: restart_at(campaign_id, state)
    if spec.startswith("restart-squad:"):
        hours = _hours(spec.removeprefix("restart-squad:"))
        return lambda campaign_id: restart_squad(campaign_id, hours)
    if spec not in DIAGNOSTICS:
        raise argparse.ArgumentTypeError(f"not a diagnostic: {spec}")
    return DIAGNOSTICS[spec]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("campaign_id", help=f"its id, or {NEXT}<project>: the next one it creates")
    parser.add_argument(
        "diagnostics",
        nargs="+",
        help=f"in order: restart-at:<state>, restart-squad:<from>-<to>, {', '.join(DIAGNOSTICS)}",
    )
    parser.add_argument(
        "--foreign-model",
        help=f"for {', '.join(sorted(HOLDS_THE_BOX))}: a model the engine serves and no deploy "
        "record declares",
    )
    args = parser.parse_args(argv)
    try:  # every spec is read before the first injection: a typo never strands a campaign
        runs = [_diagnostic(spec, args.foreign_model) for spec in args.diagnostics]
    except argparse.ArgumentTypeError as e:
        parser.error(str(e))
    if HOLDS_THE_BOX.intersection(args.diagnostics) and args.foreign_model in _declared_models():
        parser.error(
            f"{args.foreign_model} is declared by the active deploy record: resident, it leaves the "
            "box quiet, so it cannot hold it (#2676)"
        )
    failed, campaign_id = 0, _named(args.campaign_id)
    for run in runs:
        verdict = run(campaign_id)
        _record(campaign_id, verdict)
        failed += not verdict.passed
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
