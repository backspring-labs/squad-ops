#!/usr/bin/env python3
"""Make SIP-0119 §4's demonstration of the deploy route, one act at a time, and keep its record.

    python scripts/dev/deploy_route_demonstration.py status --folder <a folder of its own>
    python scripts/dev/deploy_route_demonstration.py <act> --folder <the folder> \\
        --deployer-home <dir> --verifier-home <dir> [--revision <commit>] [--wait <minutes>] [--again]
    python scripts/dev/deploy_route_demonstration.py record --folder <the folder>

``status`` lists the acts in §4's order, and says which is next and what a person does for it. Each act
asks the deploy service for one thing, or reads one thing, and sets the answer beside what §4 says it
has to be. It adds one line to ``<folder>/acts.jsonl``, whether it held or not. ``record`` prints the
table, in Markdown.

**Two identities ask,** the deployer and the verifier. Each is a CLI sign-in in a directory of its own:
``XDG_CONFIG_HOME=<dir> squadops login``. That directory's config says where the service and the runtime
answer. A sign-in that can't be renewed, as a client's own can't, ends within minutes and ends a wait with it.

**What it never does.** It gives no authorization, launches no cycle, and changes nothing on the host. It
prints the command for the person whose act that is, and then reads whether it took effect. An act that
doesn't hold ends the command. Nothing is tried again, and nothing is put right, by itself.

**An act is made once.** One that held is made again only with ``--again``, and then the acts after it have
to be made again too, since they rest on it. An act whose turn it isn't is refused, and asks nothing.

Exit: 0 when the act held (or had held before), 1 when it didn't, 2 when it wasn't made.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx

from adapters.deploy.shell import RECORD_MARK
from squadops.auth.models import Role
from squadops.cli import exit_codes
from squadops.cli.auth import load_cached_token
from squadops.cli.client import APIClient, CLIError
from squadops.cli.config import CLIConfig, load_config, resolve_token
from squadops.deploy.models import (
    MATCHED,
    STANDING_BOUND,
    STEP_BOUNDS,
    Action,
    Covers,
    RecordKind,
    RecordState,
    Refusal,
    Step,
)

Fields = dict[str, Any]

HELD, DIDNT_HOLD, NOT_MADE = 0, 1, 2
#: How often a wait reads again.
POLL_S = 15.0

#: How long the owner is asked to authorize a revision for. The second one is deployed three times, over
#: two hung steps, so it has to outlast their bounds.
HOURS = 12

UNIT = "squadops-deployer"
RUNTIME = "squadops-runtime-api"

#: A sample application of the repository. A launch is refused before anything of it is read.
LAUNCH = "squadops cycles create play_game --squad-profile full --request-profile smoke"

#: The row that can't pass (§4, step 2): it runs in the runtime and prints something else than it expects.
ROW_ID = "sip-0119-cannot-pass"
ROW_FILE = "scripts/dev/loaded_checks.d/sip-0119-demonstration.yaml"
ROW = f"""checks:
  - id: "{ROW_ID}"
    what: the row that can't pass, of the demonstration in SIP-0119 §4
    container: {RUNTIME}
    code: |
      print("what runs")
    expect: "what can't be printed"
"""

DEPLOYS = "/api/v1/deploys"
CURRENT = f"{DEPLOYS}/current"
PROCEDURE = f"{DEPLOYS}/procedure"
AUTHORIZATIONS = "/api/v1/deploy-authorizations"
RUNTIMES_DEPLOY = "/health/deploy"

_FULL_COMMIT = re.compile(r"[0-9a-f]{40}")


class NotMade(Exception):
    """The act wasn't made, and nothing is written of it: why."""


class Who(StrEnum):
    DEPLOYER = "the deployer"
    VERIFIER = "the verifier"
    OWNER = "the owner"
    OPERATOR = "an operator"
    HOST = "a person on the deploy's host"


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    body: Fields | None = None
    #: Whose sign-in it is sent with.
    who: Who = Who.DEPLOYER
    #: Sent to the runtime API. Anything else goes to the deploy service.
    runtime: bool = False


@dataclass(frozen=True)
class Answer:
    #: ``None`` when the request was refused, or got no answer.
    body: Fields | None
    #: What was read of a request that got no body.
    otherwise: Fields

    @property
    def silent(self) -> bool:
        return self.otherwise.get("answers") is False


@contextmanager
def signed_in(home: Path | None, who: Who) -> Iterator[CLIConfig]:
    """The CLI's config and its kept sign-in, from this identity's directory. A token in the environment
    would be sent for both identities, so it is set aside."""
    if home is None:
        option = who.removeprefix("the ")
        raise NotMade(f"{who} asks here: --{option}-home names the directory of its sign-in")
    before = {"XDG_CONFIG_HOME": os.environ.get("XDG_CONFIG_HOME")}
    os.environ["XDG_CONFIG_HOME"] = str(home.resolve())
    try:
        config = load_config()
        before[config.token_env] = os.environ.pop(config.token_env, None)
        if resolve_token(config) is None:
            how = "isn't signed in" if load_cached_token() is None else "has to sign in again"
            raise NotMade(f"{who} {how}: XDG_CONFIG_HOME={home} squadops login")
        yield config
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


class Round:
    """One demonstration: its folder, what was made of it so far, and the two who ask."""

    def __init__(self, folder: Path, given: argparse.Namespace | None = None) -> None:
        self.folder, self._given = folder, given
        self._file = folder / "acts.jsonl"
        self.lines: list[Fields] = []
        if self._file.is_file():
            for n, line in enumerate(self._file.read_text(encoding="utf-8").splitlines(), 1):
                try:
                    self.lines.append(json.loads(line))
                except ValueError:
                    raise NotMade(f"line {n} of {self._file} can't be read") from None
        #: Two demonstrations of one service never share a request's key.
        self.id = self.lines[0]["demonstration"] if self.lines else uuid.uuid4().hex[:8]

    def standing(self) -> dict[str, Fields]:
        """The acts that are made: each one's last line held, and is later than the act's before it."""
        last = {line["act"]: (n, line) for n, line in enumerate(self.lines)}
        made: dict[str, Fields] = {}
        after = -1
        for act in ACTS:
            n, line = last.get(act.name, (-1, {}))
            if not line.get("held") or n < after:
                break
            made[act.name], after = line, n
        return made

    def next(self) -> Act | None:
        made = self.standing()
        return next((act for act in ACTS if act.name not in made), None)

    def fact(self, act: str, name: str) -> Any:
        """What an earlier act read. An act's turn comes once every act before it is made."""
        return self.standing()[act]["answer"][name]

    def add(self, line: Fields) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._file.open("a", encoding="utf-8") as kept:
            kept.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.lines.append(line)

    # Asking.

    @property
    def revision(self) -> str:
        given = getattr(self._given, "revision", None)
        if given is None:
            return "<the full commit>"
        if not _FULL_COMMIT.fullmatch(given):
            raise NotMade("--revision is a full commit id: forty hexadecimal digits")
        return given

    def key(self, act: str) -> str:
        """The same key until the act has held: a request whose answer was lost is asked for again, and is
        still one record. Only an act made ``--again`` is a new request."""
        held = sum(line["act"] == act and line["held"] for line in self.lines)
        return f"demonstration-{self.id}-{act}-{held}"

    def request(self, act: str, action: Action, revision: str) -> Request:
        body = {
            "action": action.value,
            "revision": revision,
            "idempotency_key": self.key(act),
        }
        return Request("POST", DEPLOYS, body)

    def send(self, r: Request) -> Answer:
        """Through the CLI's own client. The token stays in it: nothing here reads or keeps one."""
        homes = {
            Who.DEPLOYER: getattr(self._given, "deployer_home", None),
            Who.VERIFIER: getattr(self._given, "verifier_home", None),
        }
        with signed_in(homes[r.who], r.who) as config:
            address = config.base_url if r.runtime else config.deployer_url
            client = APIClient(replace(config, base_url=address))
            try:
                if r.method == "POST":
                    # As the CLI asks: a verification reads every container before it answers, and a
                    # rollback over a hung step ends that step first.
                    return Answer(
                        client.post(r.path, json=r.body or {}, timeout=client.long_timeout), {}
                    )
                if r.path == PROCEDURE:
                    return Answer({"text": client.download(r.path)[0].decode()}, {})
                return Answer(client.get(r.path), {})
            except CLIError as failure:
                if failure.exit_code == exit_codes.NETWORK_ERROR:
                    return Answer(None, {"answers": False})
                return Answer(None, _refused(failure))
            except httpx.HTTPError:
                return Answer(None, {"answers": False})  # it stopped as it answered
            finally:
                client.close()

    def service_answers(self) -> bool:
        return self.send(Request("GET", "/health")).body is not None

    def launch_said(self, act: str) -> Fields:
        """What the operator's launch printed, from the file its command wrote. A refused launch is served
        by no route: the CLI's answer is the only record of it that can be read. One from before the last
        act that held is of an earlier time, and isn't read."""
        said = self.folder / f"{act}.txt"
        since = max(datetime.fromisoformat(line["at"]) for line in self.lines if line["held"])
        fresh = said.is_file() and said.stat().st_mtime >= since.timestamp()
        text = " ".join(said.read_text(encoding="utf-8").split()) if fresh else ""
        refused = re.search(r"the box refuses a launch \((\w+)\)", text)
        accepted = re.search(r"\bCycle (\S+) created\b", text)
        named = re.search(r"the deploy (\S+) holds the box", text)
        return {
            "launch": "refused" if refused else "accepted" if accepted else "not seen",
            "refused_with": refused[1] if refused else None,
            "names": named[1] if named else None,
            "cycle_id": accepted[1] if accepted else None,
        }


#: What a refusal reads that says what to do about it. The rest of its details can be long.
_NAMED = ("record_id", "state", "step", "backup", "reasons", "paths", "would_return_to", "services")


def _refused(failure: CLIError) -> Fields:
    details = failure.detail or {}
    return {
        "refusal": details.get("refusal", "none named"),
        **{name: details[name] for name in _NAMED if details.get(name)},
        "said": str(failure),
    }


# What is read of an answer.


def _who(person: Fields) -> str:
    """The client and its role. A person's name stays in the service's own journal."""
    return f"{person['client']} ({person['role']})"


def _facts_of(record: Fields, step: Step) -> Fields:
    found = [s["facts"] for s in record["steps"] if s["step"] == step]
    return found[-1] if found else {}


def of_record(_: Round, record: Fields) -> Fields:
    steps, verified, backup = record["steps"], record["verification"], record["backup"]
    read = {
        "record_id": record["record_id"],
        "kind": record["kind"],
        "revision": record["revision"],
        "state": record["state"],
        "step": steps[-1]["step"] if steps and steps[-1]["ended_at"] is None else None,
        "steps": {s["step"]: s["result"] for s in steps},
        "refusal": record["refusal"],
        "said": record["said"],
        "asked_by": _who(record["requested_by"]),
        "authorization_id": record["authorization_id"],
        "retry_of": record["retry_of"],
        "leaves": record["leaves"],
        "backup": backup["name"] if backup else None,
    }
    if verified:
        read |= {
            "result": verified["result"],
            "verified_by": _who(verified["by"]),
            "two_identities": verified["by"]["client"] != record["requested_by"]["client"],
            "didnt_match": [r["said"] for r in verified["readings"] if not r["ok"]],
        }
    return read


def of_rehearsal(d: Round, record: Fields) -> Fields:
    facts = _facts_of(record, Step.REHEARSE)
    return of_record(d, record) | {
        "passed": facts.get("ok"),
        "left_behind": facts.get("left_behind"),
    }


def of_deploy(d: Round, record: Fields) -> Fields:
    rows = _facts_of(record, Step.CHECKS).get("rows", ())
    return of_record(d, record) | {
        "failed_rows": [row for row, passed in rows if passed is False],
        "restored_by_a_rollback": _facts_of(record, Step.BACKUP).get("restored_by_a_rollback", []),
    }


def of_current(_: Round, now: Fields) -> Fields:
    def revision(which: str) -> str | None:
        return now[which]["revision"] if now[which] else None

    return {
        "in_service": now["in_service"]["revisions"],
        "verified": now["in_service"]["state"] == RecordState.VERIFIED,
        "known_good": revision("known_good"),
        "verified_before_it": revision("verified_before_it"),
        "rollback_returns_to": now["rollback_returns_to"],
        "running": now["running"]["record_id"] if now["running"] else None,
        "step": now["running"]["step"] if now["running"] else None,
        "box_held_by": now["box_held_by"],
        "act_on": now["act_on"],
        "recovery_needed": now["recovery_needed"],
        "recovery_overdue": now["recovery_overdue"],
        "overdue_at": now["overdue_at"],
    }


def of_authorizations(
    covers: Covers, of: Callable[[Round], str]
) -> Callable[[Round, Fields], Fields]:
    """The newest live one of this kind for this revision, which is the one the service would use."""

    def read(d: Round, listed: Fields) -> Fields:
        for given in listed["authorizations"]:
            if (given["covers"], given["revision"]) == (covers, of(d)):
                return {
                    "authorization_id": given["authorization_id"],
                    "covers": given["covers"],
                    "revision": given["revision"],
                    "given_by_role": given["by"]["role"],
                    "lapses_at": given["lapses_at"],
                    "backup": given["backup"],
                    "new_migrations": given["facts"].get("new_migrations"),
                }
        return {"covers": None}

    return read


def of_the_hold(_: Round, runtimes: Fields) -> Fields:
    hold = runtimes["hold"] or {}
    return {
        "answers": True,
        "held_by": hold.get("deploy_id"),
        "overdue": hold.get("overdue"),
        "overdue_at": hold.get("overdue_at"),
    }


def of_the_hold_with_the_service_stopped(d: Round, runtimes: Fields) -> Fields:
    return of_the_hold(d, runtimes) | {"service_answers": d.service_answers()}


# What a person does, as they are told it. Each command is the exact one.


def owner_authorizes(d: Round, covers: Covers, revision: str, backup: str | None = None) -> str:
    named = f" --backup {backup}" if backup else ""
    command = f"squadops deploys authorize {covers} {revision} --hours {HOURS}{named}"
    return f"The owner reads what it changes, and then gives it:\n  {command}\n  {command} --apply"


def stop_the_service(_: Round) -> str:
    # The unit ends every process of the service's with it (``KillMode=control-group``), so a step that
    # was under way ends here too, a hung one included.
    return f"On the deploy's host:\n  sudo systemctl stop {UNIT}"


def start_the_service(_: Round) -> str:
    # As it starts, it reads its journal: a record that was under way is written down as interrupted.
    return f"On the deploy's host:\n  sudo systemctl start {UNIT}"


def stop_the_runtime(_: Round) -> str:
    # The container alone. The database, the realm and the service's own journal stay up.
    return f"On the deploy's host:\n  docker stop {RUNTIME}"


def start_the_runtime(_: Round) -> str:
    return f"On the deploy's host:\n  docker start {RUNTIME}"


def place_the_row(_: Round) -> str:
    # ``verify_loaded.py`` reads every file of this directory, tracked or not. Before the directory has moved
    # the service would refuse the file (``tree_dirty``). None of the paths that ``source_hash.sh`` watches
    # holds it, so the images are still labelled with the commit.
    return (
        "Once the step reads `deploy`, and before it reads `checks`, in the deploy's directory:\n"
        f"cat > {ROW_FILE} <<'ROW'\n{ROW}ROW"
    )


def take_the_row_out(_: Round) -> str:
    # With the file there the directory differs from its commit, which refuses a deploy and a rollback.
    return f"First, in the deploy's directory:\n  rm {ROW_FILE}"


def hang_the_step(act: str) -> Callable[[Round], str]:
    def told(d: Round) -> str:
        # Every process of a record's scripts carries its mark (``Shell.script``), and the first script of a
        # deploy is its ``deploy`` step's. Frozen, it neither ends nor fails, and the service waits for it
        # without a bound of its own. It is frozen as it begins, before it stops anything: the runtime has
        # to answer while the hold reads overdue. A rollback ends it all the same: a stopped process doesn't
        # act on SIGTERM, and SIGKILL follows (``Shell.end_marked``).
        #
        # Not in ``checks``, whose bound is shorter: as the service stops, its unit ends the script at the
        # same moment, and there the service reads a script that ended as failed checks at once.
        marked = f"{RECORD_MARK}={d.fact(act, 'record_id')}"
        return (
            "At once, on the deploy's host, as the service's account. It waits for the script of the "
            f"`{Step.DEPLOY}` step, and freezes it. The step is overdue after "
            f"{_minutes(STEP_BOUNDS[Step.DEPLOY])} min.\n"
            f"  until p=$(grep -lzx '{marked}' /proc/[0-9]*/environ 2>/dev/null | cut -d/ -f3);"
            ' [ -n "$p" ]; do sleep 0.2; done; kill -STOP $p'
        )

    return told


def launch(act: str) -> Callable[[Round], str]:
    def told(d: Round) -> str:
        # Neither identity may launch: a deployer and a verifier hold the deploy's scopes and no other.
        said = shlex.quote(str(d.folder.resolve() / f"{act}.txt"))
        return f"Whoever may launch a cycle, with their own sign-in:\n  {LAUNCH} 2>&1 | tee {said}"

    return told


def cancel_the_cycle(d: Round) -> str:
    # A rollback with nothing failed takes the box as a deploy does, and a run on it refuses that.
    cycle = d.fact("launch-accepted", "cycle_id")
    return (
        "The cycle that was launched has to have ended. Whoever launched it:\n"
        f"  squadops cycles cancel {LAUNCH.split()[3]} {cycle}"
    )


def _minutes(bound: timedelta) -> int:
    return round(bound.total_seconds() / 60)


# The acts.


@dataclass(frozen=True)
class Act:
    name: str
    step: int
    #: §4's own words for it.
    words: str
    what: str
    request: Callable[[Round], Request]
    #: What §4 says the answer has to be, by the name of what is read.
    expected: Callable[[Round], Fields]
    read: Callable[[Round, Fields], Fields]
    #: Whether what was read can still change by itself. ``None`` for a request, which is sent once.
    pending: Callable[[Fields], bool] | None = None
    #: Whose act it is, when a person makes it and this only reads that it took effect.
    person: Who | None = None
    by_hand: Callable[[Round], str] | None = None
    #: The longest it can last before the service itself reads it as overdue.
    lasts: timedelta = timedelta(0)
    names_a_revision: bool = False


def _always(_: Fields) -> bool:
    return True


def _runs(seen: Fields) -> bool:
    return seen.get("state") == RecordState.RUNNING


def _fact(act: str, name: str) -> Callable[[Round], str]:
    return lambda d: d.fact(act, name)


def _get(path: str, *, runtime: bool = False) -> Callable[[Round], Request]:
    return lambda d: Request("GET", path, runtime=runtime)


def _record_of(act: str) -> Callable[[Round], Request]:
    return lambda d: Request("GET", f"{DEPLOYS}/{d.fact(act, 'record_id')}")


def _bounds(*steps: Step) -> timedelta:
    return sum((STEP_BOUNDS[s] for s in steps), timedelta(0))


def _verified(name: str, step: int, words: str, what: str, of: str, kind: RecordKind) -> Act:
    return Act(
        name,
        step,
        words,
        what,
        lambda d: Request(
            "POST", f"{DEPLOYS}/{d.fact(of, 'record_id')}/verifications", who=Who.VERIFIER
        ),
        lambda d: {
            "kind": kind.value,
            "state": RecordState.VERIFIED.value,
            "result": MATCHED,
            "two_identities": True,
        },
        of_record,
    )


def _asked(
    name: str,
    step: int,
    words: str,
    what: str,
    action: Action,
    revision: Callable[[Round], str],
    expected: Callable[[Round], Fields],
    by_hand: Callable[[Round], str] | None = None,
) -> Act:
    return Act(
        name,
        step,
        words,
        what,
        lambda d: d.request(name, action, revision(d)),
        lambda d: {
            "kind": action.value,
            "revision": revision(d),
            "refusal": None,
            **expected(d),
        },
        of_record,
        by_hand=by_hand,
    )


def _hung(name: str, of: str) -> Act:
    return Act(
        name,
        3,
        "A deploy step is made to hang. It reads overdue, with the service up",
        "The deploy's step hangs, and `current` reads it as overdue past its bound",
        _get(CURRENT),
        lambda d: {"running": d.fact(of, "record_id"), "recovery_overdue": True},
        of_current,
        lambda seen: seen.get("running") is not None,
        person=Who.HOST,
        by_hand=hang_the_step(of),
        lasts=_bounds(Step.TREE, Step.DEPLOY),
    )


def _rolled_back(name: str, words: str, of: str) -> Act:
    return Act(
        name,
        4,
        words,
        "The rollback ends its steps, and waits for its verification",
        _record_of(of),
        lambda d: {"kind": RecordKind.ROLLBACK.value, "state": RecordState.WAITING.value},
        of_record,
        _runs,
        lasts=_bounds(
            Step.QUIESCE, Step.TREE, Step.DATABASE, Step.RELEASE, Step.START, Step.CHECKS
        ),
    )


def _refused_launch(name: str, words: str, what: str, *, service_stopped: bool) -> Act:
    return Act(
        name,
        3,
        words,
        what,
        _get(RUNTIMES_DEPLOY, runtime=True),
        lambda d: {
            "launch": "refused",
            "refused_with": "deploy_holds_the_box",
            "names": d.fact("deploy-failing", "record_id"),
            "held_by": d.fact("deploy-failing", "record_id"),
            "service_answers": not service_stopped,
        },
        lambda d, body: of_the_hold_with_the_service_stopped(d, body) | d.launch_said(name),
        lambda seen: seen.get("launch") == "not seen",
        person=Who.OPERATOR,
        by_hand=launch(name),
    )


def _new_revision(d: Round) -> Request:
    """The first revision differs from what is in service, and the second from the first: the service
    answers for a revision that is in service and verified, and deploys nothing."""
    given = d.revision
    labels = d.fact("in-service-unverified", "in_service")
    made = d.standing()
    if "known-good" in made:
        labels = [d.fact("known-good", "known_good")]
    if any(given.startswith(label) for label in labels):
        raise NotMade(f"{given[:9]} is what is in service: name another revision of main")
    return Request("GET", AUTHORIZATIONS)


#: The two revisions, as the acts after their authorization name them, and what was in service at first.
FIRST = _fact("authorize", "revision")
SECOND = _fact("authorize-failing", "revision")
FOUND = _fact("verify-found", "revision")

_WHOLE_DEPLOY = _bounds(Step.MODELS, Step.BACKUP, Step.TREE, Step.DEPLOY, Step.CHECKS)


def _needs_a_restore(d: Round) -> bool:
    """Whether the first revision brought a migration that the one before it can't run on. The service
    read that as it took the deploy's backup."""
    return bool(d.fact("deployed", "restored_by_a_rollback"))


def _restore_expected(d: Round) -> Fields:
    if not _needs_a_restore(d):
        return {"a_restore_is_needed": False}
    return {
        "a_restore_is_needed": True,
        "covers": Covers.RESTORE.value,
        "revision": FOUND(d),
        "backup": d.fact("deployed", "backup"),
        "given_by_role": Role.ADMIN,
    }


def _of_the_restore(d: Round, listed: Fields) -> Fields:
    needed = _needs_a_restore(d)
    read = of_authorizations(Covers.RESTORE, FOUND)(d, listed) if needed else {}
    return {"a_restore_is_needed": needed} | read


ACTS: tuple[Act, ...] = (
    Act(
        "in-service-unverified",
        1,
        "what is in service was never verified",
        "What is in service was deployed by hand, and nobody has verified it",
        _get(CURRENT),
        lambda d: {"verified": False, "running": None, "box_held_by": None},
        of_current,
        lambda seen: False,
    ),
    # Before the refusal, where §4 names it after: the service asks whether the revision is authorized before
    # it reads what is in service, so without this the refusal would be ``not_authorized``.
    Act(
        "authorize",
        1,
        "a revision is authorized",
        "The owner authorizes the first revision for a rehearsal and a deploy, and the deployer reads it",
        _new_revision,
        lambda d: {
            "covers": Covers.DEPLOY.value,
            "revision": d.revision,
            "given_by_role": Role.ADMIN,
        },
        of_authorizations(Covers.DEPLOY, lambda d: d.revision),
        _always,
        person=Who.OWNER,
        by_hand=lambda d: owner_authorizes(d, Covers.DEPLOY, d.revision),
        names_a_revision=True,
    ),
    Act(
        "refused-unverified",
        1,
        "A deploy is refused while what is in service was never verified.",
        "The deploy of an authorized revision is refused, and the refusal names the record of what is there",
        lambda d: d.request("refused-unverified", Action.DEPLOY, FIRST(d)),
        lambda d: {"refusal": Refusal.IN_SERVICE_UNVERIFIED.value},
        of_record,
    ),
    _verified(
        "verify-found",
        1,
        "It is verified",
        "The verifier has what is in service read against its commit",
        "refused-unverified",
        RecordKind.FOUND,
    ),
    _asked(
        "rehearse",
        1,
        "rehearsed",
        "The deployer asks for a rehearsal of the first revision",
        Action.REHEARSE,
        FIRST,
        lambda d: {},
    ),
    Act(
        "rehearsed",
        1,
        "rehearsed",
        "The rehearsal passes, and nothing of it is left",
        _record_of("rehearse"),
        lambda d: {"state": RecordState.REHEARSED.value, "passed": True, "left_behind": []},
        of_rehearsal,
        _runs,
        lasts=_bounds(Step.BACKUP, Step.REHEARSE),
    ),
    _asked(
        "deploy",
        1,
        "deployed",
        "The deployer asks for the deploy, on the authorization it read before",
        Action.DEPLOY,
        FIRST,
        lambda d: {"authorization_id": d.fact("authorize", "authorization_id")},
    ),
    Act(
        "deployed",
        1,
        "deployed",
        "The deploy ends its steps, its own checks pass, and it waits for its verification",
        _record_of("deploy"),
        lambda d: {"state": RecordState.WAITING.value, "failed_rows": []},
        of_deploy,
        _runs,
        lasts=_WHOLE_DEPLOY,
    ),
    _verified(
        "verify-deploy",
        1,
        "verified by two identities",
        "The verifier has the deploy read: another client than the one that asked for it",
        "deploy",
        RecordKind.DEPLOY,
    ),
    Act(
        "known-good",
        1,
        "becomes the known-good one",
        "The first revision is the known-good one, and the box is given back",
        _get(CURRENT),
        lambda d: {
            "known_good": FIRST(d),
            "verified_before_it": FOUND(d),
            "box_held_by": None,
            "recovery_needed": False,
        },
        of_current,
        lambda seen: False,
    ),
    # A migration it left behind would take away the target of step 4's second rollback (§3.7).
    Act(
        "authorize-failing",
        2,
        "A deploy that fails for real.",
        "The owner authorizes the second revision, which brings no migration, and the deployer reads it",
        _new_revision,
        lambda d: {
            "covers": Covers.DEPLOY.value,
            "revision": d.revision,
            "given_by_role": Role.ADMIN,
            "new_migrations": {},
        },
        of_authorizations(Covers.DEPLOY, lambda d: d.revision),
        lambda seen: not seen.get("new_migrations"),
        person=Who.OWNER,
        by_hand=lambda d: owner_authorizes(d, Covers.DEPLOY, d.revision),
        names_a_revision=True,
    ),
    _asked(
        "deploy-failing",
        2,
        "A deploy that fails for real.",
        "The deployer asks for the second revision",
        Action.DEPLOY,
        SECOND,
        lambda d: {"authorization_id": d.fact("authorize-failing", "authorization_id")},
    ),
    Act(
        "failed",
        2,
        "the revision's own check step fails on its own path. The record reads `failed`.",
        "The row that can't pass is placed as the deploy builds, and it is what fails the deploy",
        _record_of("deploy-failing"),
        lambda d: {
            "state": RecordState.FAILED.value,
            "refusal": Refusal.CHECKS_FAILED.value,
            "failed_rows": [ROW_ID],
        },
        of_deploy,
        _runs,
        person=Who.HOST,
        by_hand=place_the_row,
        lasts=_WHOLE_DEPLOY,
    ),
    _refused_launch(
        "launch-refused",
        "A cycle's launch is refused, naming the deploy, while the record reads `failed`",
        "An operator's launch is refused while the record reads failed",
        service_stopped=False,
    ),
    Act(
        "failed-overdue",
        3,
        "The failed record of step 2 is left past the bound first, and `current` reads `recovery_overdue`.",
        "The failed record stands past its bound, and `current` reads it as overdue",
        _get(CURRENT),
        lambda d: {"act_on": d.fact("deploy-failing", "record_id"), "recovery_overdue": True},
        of_current,
        _always,
        lasts=STANDING_BOUND,
    ),
    Act(
        "service-stopped",
        3,
        "again with the service stopped",
        "The service is stopped, and doesn't answer",
        _get("/health"),
        lambda d: {"answers": False},
        lambda d, body: {"answers": True},
        _always,
        person=Who.HOST,
        by_hand=stop_the_service,
    ),
    _refused_launch(
        "launch-refused-stopped",
        "again with the service stopped",
        "The same launch is refused with the service stopped, naming the same record",
        service_stopped=True,
    ),
    Act(
        "service-started",
        3,
        "The service is stopped and started",
        "The service is started, and the record still reads failed",
        _record_of("deploy-failing"),
        lambda d: {"state": RecordState.FAILED.value, "refusal": Refusal.CHECKS_FAILED.value},
        of_record,
        _always,
        person=Who.HOST,
        by_hand=start_the_service,
    ),
    _asked(
        "deploy-again",
        3,
        "The service is stopped and started in the middle of a deploy.",
        "The same revision is asked for again, with the row taken out. It keeps the first try's backup",
        Action.DEPLOY,
        SECOND,
        lambda d: {
            "retry_of": d.fact("deploy-failing", "record_id"),
            "backup": d.fact("failed", "backup"),
        },
        take_the_row_out,
    ),
    _hung("hung", "deploy-again"),
    Act(
        "overdue-stopped",
        3,
        "and with it stopped",
        "The service is stopped in the middle of the deploy, and the runtime still reads it as overdue",
        _get(RUNTIMES_DEPLOY, runtime=True),
        lambda d: {
            "held_by": d.fact("deploy-again", "record_id"),
            "overdue": True,
            "service_answers": False,
        },
        of_the_hold_with_the_service_stopped,
        _always,
        person=Who.HOST,
        by_hand=stop_the_service,
    ),
    Act(
        "interrupted",
        3,
        "The record reads `interrupted`",
        "The service is started, and reads the deploy it was in the middle of as interrupted",
        _record_of("deploy-again"),
        lambda d: {"state": RecordState.INTERRUPTED.value},
        of_record,
        lambda seen: False,
        person=Who.HOST,
        by_hand=start_the_service,
    ),
    Act(
        "recovery-needed",
        3,
        "`current` says recovery is needed.",
        "`current` names the interrupted record as the one that waits for somebody",
        _get(CURRENT),
        lambda d: {
            "act_on": d.fact("deploy-again", "record_id"),
            "recovery_needed": True,
            "running": None,
        },
        of_current,
        lambda seen: False,
    ),
    # A second one, because the first hung step ended with the service: the unit stops every process of it.
    _asked(
        "deploy-once-more",
        3,
        "A deploy step is made to hang.",
        "The same revision once more, for a hung step that a rollback ends",
        Action.DEPLOY,
        SECOND,
        lambda d: {"retry_of": d.fact("deploy-again", "record_id")},
    ),
    _hung("hung-again", "deploy-once-more"),
    _asked(
        "rollback",
        3,
        "a rollback ends it.",
        "The deployer asks for a rollback to the known-good revision, over the hung step",
        Action.ROLLBACK,
        FIRST,
        lambda d: {"leaves": SECOND(d)},
    ),
    Act(
        "hung-ended",
        3,
        "a rollback ends it.",
        "The hung deploy's record says that this rollback ended it",
        _record_of("deploy-once-more"),
        lambda d: {
            "state": RecordState.INTERRUPTED.value,
            "said": f"past its bound, and ended by {d.fact('rollback', 'record_id')}",
        },
        of_record,
        lambda seen: False,
    ),
    _rolled_back("rolled-back", "A rollback returns the known-good revision", "rollback"),
    _verified(
        "verify-rollback",
        4,
        "it is verified.",
        "The verifier has the rollback read",
        "rollback",
        RecordKind.ROLLBACK,
    ),
    Act(
        "back-on-known-good",
        4,
        "A rollback returns the known-good revision",
        "The first revision is in service and known good, and the one before it is still a target",
        _get(CURRENT),
        lambda d: {
            "verified": True,
            "known_good": FIRST(d),
            "rollback_returns_to": FOUND(d),
            "box_held_by": None,
            "recovery_needed": False,
        },
        of_current,
        lambda seen: False,
    ),
    Act(
        "launch-accepted",
        4,
        "The launch refused before is then accepted.",
        "The operator's same launch is accepted",
        _get(RUNTIMES_DEPLOY, runtime=True),
        lambda d: {"launch": "accepted", "held_by": None},
        lambda d, body: of_the_hold(d, body) | d.launch_said("launch-accepted"),
        lambda seen: seen.get("launch") == "not seen",
        person=Who.OPERATOR,
        by_hand=launch("launch-accepted"),
    ),
    Act(
        "authorize-restore",
        4,
        "a second rollback returns the verified revision before that one.",
        "Whether the second rollback restores a backup, and then the owner's word for that",
        _get(AUTHORIZATIONS),
        _restore_expected,
        _of_the_restore,
        _always,
        person=Who.OWNER,
        by_hand=lambda d: (
            owner_authorizes(d, Covers.RESTORE, FOUND(d), d.fact("deployed", "backup"))
            if _needs_a_restore(d)
            else "Nothing: the first revision brought no migration that needs a restore."
        ),
    ),
    _asked(
        "rollback-before",
        4,
        "with nothing failed, a second rollback returns the verified revision before that one.",
        "With nothing failed, the deployer asks for the revision that was verified before",
        Action.ROLLBACK,
        FOUND,
        lambda d: {"leaves": FIRST(d)},
        cancel_the_cycle,
    ),
    _rolled_back(
        "rolled-back-before",
        "a second rollback returns the verified revision before that one.",
        "rollback-before",
    ),
    _verified(
        "verify-rollback-before",
        4,
        "a second rollback returns the verified revision before that one.",
        "The verifier has the second rollback read",
        "rollback-before",
        RecordKind.ROLLBACK,
    ),
    Act(
        "on-the-one-before",
        4,
        "a second rollback returns the verified revision before that one.",
        "The revision before is in service and known good, and the box is given back",
        _get(CURRENT),
        lambda d: {
            "verified": True,
            "known_good": FOUND(d),
            "box_held_by": None,
            "recovery_needed": False,
        },
        of_current,
        lambda seen: False,
    ),
    Act(
        "runtime-stopped",
        5,
        "With the runtime stopped",
        "The runtime is stopped, and doesn't answer",
        _get(RUNTIMES_DEPLOY, runtime=True),
        lambda d: {"answers": False},
        of_the_hold,
        _always,
        person=Who.HOST,
        by_hand=stop_the_runtime,
    ),
    Act(
        "current-answers",
        5,
        "`current` and `procedure` still answer.",
        "`current` answers with the runtime stopped",
        _get(CURRENT),
        lambda d: {"known_good": FOUND(d), "runtime_answers": False},
        lambda d, body: of_current(d, body) | {"runtime_answers": _runtime_answers(d)},
        lambda seen: False,
    ),
    Act(
        "procedure-answers",
        5,
        "`current` and `procedure` still answer.",
        "`procedure` answers with the runtime stopped, and says how to roll back",
        _get(PROCEDURE),
        lambda d: {"says_how_to_roll_back": True, "runtime_answers": False},
        lambda d, body: {
            "says_how_to_roll_back": "squadops deploys request rollback" in body["text"],
            "characters": len(body["text"]),
            "runtime_answers": _runtime_answers(d),
        },
        lambda seen: False,
    ),
    # §4 asks for nothing after step 5. The demonstration doesn't end with the runtime down.
    Act(
        "runtime-started",
        5,
        "With the runtime stopped",
        "The runtime is started again, and nothing holds the box",
        _get(RUNTIMES_DEPLOY, runtime=True),
        lambda d: {"answers": True, "held_by": None},
        of_the_hold,
        _always,
        person=Who.HOST,
        by_hand=start_the_runtime,
    ),
)


def _runtime_answers(d: Round) -> bool:
    return d.send(Request("GET", RUNTIMES_DEPLOY, runtime=True)).body is not None


# Making one.


def say(text: str) -> None:
    print(text, flush=True)


def holds(seen: Fields, expected: Fields) -> bool:
    return all(name in seen and seen[name] == value for name, value in expected.items())


def _beside(seen: Fields, expected: Fields) -> Iterator[str]:
    for name, value in expected.items():
        saw = json.dumps(seen.get(name), ensure_ascii=False)
        if name in seen and seen[name] == value:
            yield f"  {name}: {saw}"
        else:
            yield f"  {name}: saw {saw}, expected {json.dumps(value, ensure_ascii=False)}"
    if not holds(seen, expected):
        for name in ("said", "answers", "reasons", "paths", "backup", "didnt_match"):
            if name not in expected and seen.get(name) not in (None, "", []):
                yield f"  {name}: {json.dumps(seen[name], ensure_ascii=False)}"


def make(d: Round, act: Act, wait: timedelta) -> int:
    """Ask once, or read until it holds, can't change any more, or the wait is over."""
    request, expected = act.request(d), act.expected(d)
    until = time.monotonic() + wait.total_seconds()
    told, shown = False, None
    while True:
        answer = d.send(request)
        seen = answer.otherwise if answer.body is None else act.read(d, answer.body)
        held = holds(seen, expected)
        may_change = act.pending is not None and (
            answer.silent or (answer.body is not None and act.pending(seen))
        )
        if act.by_hand and not held and not told and (may_change or act.pending is None):
            say(act.by_hand(d))
            told = True
        if wait and seen != shown:
            changes = {k: v for k, v in seen.items() if shown is None or shown.get(k) != v}
            say(f"{datetime.now(UTC):%H:%M:%SZ} {json.dumps(changes, ensure_ascii=False)}")
            shown = seen
        left = until - time.monotonic()
        if held or not may_change or left <= 0:
            break
        time.sleep(min(POLL_S, left))
    line = {
        "demonstration": d.id,
        "act": act.name,
        "step": act.step,
        "words": act.words,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "asked_by": request.who.value,
        "made_by": (act.person or request.who).value,
        "request": {"method": request.method, "path": request.path, "body": request.body},
        "answer": seen,
        "expected": expected,
        "held": held,
    }
    if not held and may_change and (act.person or not answer.silent):
        line["waits_for"] = act.person.value if act.person else "the deploy service"
    d.add(line)
    said = (
        "held"
        if held
        else f"waits for {line['waits_for']}"
        if "waits_for" in line
        else "didn't hold"
    )
    say(f"{act.name}: {said}")
    for beside in _beside(seen, expected):
        say(beside)
    if held:
        say_next(d)
    return HELD if held else DIDNT_HOLD


def say_next(d: Round) -> None:
    act = d.next()
    if act is None:
        say("Every act is made. `record` prints the table.")
        return
    lasts = f" It can last {_minutes(act.lasts)} min: --wait." if act.lasts else ""
    say(f"next: {act.name}. {act.what}.{lasts}")
    if act.by_hand:
        say(act.by_hand(d))


def status(d: Round) -> int:
    made, following = d.standing(), d.next()
    for act in ACTS:
        at = made[act.name]["at"] if act.name in made else "next" if act is following else ""
        say(f"{act.step}  {act.name:<24} {at:<26} {act.what}")
    say_next(d)
    return HELD


def turn(d: Round, act: Act, *, again: bool) -> bool:
    """Whether the act is to be made now. One whose turn it isn't is refused."""
    made, following = d.standing(), d.next()
    if act.name in made:
        if not again:
            say(f"{act.name}: held at {made[act.name]['at']}, and isn't made twice. --again does")
        return again
    if following is not act:
        assert following is not None
        raise NotMade(f"{act.name} is out of order: {following.name} comes first")
    return True


# The record.


@dataclass(frozen=True)
class Row:
    """A row of §4's second table: where it is read from."""

    requirement: str
    acts: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()
    #: What the row asks that no test was found for.
    no_test_for: str = ""


_SERVICE = "tests/unit/deploy/test_deploy_service.py"
_API = "tests/unit/deploy/test_deploy_api.py"
_STOPPED = "tests/unit/deploy/test_stopped_anywhere.py"
_REHEARSAL = "tests/unit/deploy/test_host_rehearsal.py"
_JOURNAL = "tests/unit/deploy/test_host_journal_file.py"
_HOLD = "tests/unit/campaigns/test_deploy_hold.py"
_HOLD_ROUTES = "tests/unit/api/test_deploy_hold_routes.py"
_SMALL = "tests/integration/deploy/test_small_deploy.py"
_ROUTE = "tests/integration/deploy/test_route_on_a_small_deploy.py"

ROWS: tuple[Row, ...] = (
    Row(
        "An approved, immutable revision",
        ("authorize",),
        (
            f"{_SERVICE}::test_only_a_full_commit_on_main_is_deployed",
            f"{_SERVICE}::test_an_authorization_is_for_one_revision_and_what_it_names",
        ),
    ),
    Row(
        "A durable record",
        ("service-started", "interrupted", "recovery-needed"),
        (f"{_JOURNAL}::test_a_line_is_synced_before_append_returns",),
    ),
    Row(
        "Independent verification",
        (),
        (
            f"{_API}::test_nobody_verifies_a_deploy_they_asked_for",
            f"{_SERVICE}::test_a_verification_that_doesnt_match_keeps_the_box_and_names_what_differs",
            f"{_SMALL}::test_the_framework_files_of_a_container_are_read_against_the_commit",
            f"{_SERVICE}::test_a_preview_names_what_the_revision_weakens_and_authorizes_nothing",
        ),
        "`not_matched` from a built image. One test reads a built image's files, and another reads "
        "`not_matched` from files in memory",
    ),
    Row(
        "Nothing writing, throughout",
        (),
        (
            f"{_SMALL}::test_the_fence_keeps_every_writer_out_until_a_new_password_is_in_service",
            f"{_SERVICE}::test_a_session_nobody_can_account_for_refuses_the_rollback_and_leaves_the_fence_up",
        ),
        "a runtime that is unresponsive while its process and its sessions live",
    ),
    Row(
        "No writer coming back",
        (),
        (
            f"{_ROUTE}::test_a_deploy_and_a_rollback_that_restores_let_no_other_writer_in",
            f"{_ROUTE}::test_a_service_killed_between_the_new_password_and_the_login_lets_nobody_in",
            f"{_SERVICE}::test_a_service_that_stops_in_a_restore_comes_back_with_the_fence_up",
        ),
    ),
    Row(
        "No writer getting in as the fence comes down",
        (),
        (
            f"{_ROUTE}::test_a_deploy_and_a_rollback_that_restores_let_no_other_writer_in",
            f"{_ROUTE}::test_a_service_killed_between_the_new_password_and_the_login_lets_nobody_in",
            f"{_ROUTE}::test_the_same_writer_gets_in_when_the_fence_comes_down_onto_the_old_password",
        ),
        "the whole ten minutes. The test goes on for 10 s, unless `SQUADOPS_DEPLOY_SOAK_S` says longer",
    ),
    Row(
        "Every identity that can write is known",
        (),
        (
            f"{_SMALL}::test_whatever_else_could_write_is_named",
            f"{_SERVICE}::test_a_writer_that_didnt_stop_or_isnt_listed_refuses_the_rollback",
        ),
        "a scheduled job. The test adds an extension, a role and a superuser",
    ),
    Row(
        "The owner's say over lost writes",
        (),
        (
            f"{_SERVICE}::test_a_restore_is_refused_without_the_owners_word_and_names_what_is_lost",
            f"{_SERVICE}::test_a_restores_authorization_is_used_once",
        ),
    ),
    Row(
        "Images that can't be swapped",
        (),
        (
            f"{_SERVICE}::test_a_kept_image_that_moved_refuses_the_rollback",
            f"{_SERVICE}::test_a_rehearsal_changes_nothing_in_service_and_gives_the_box_back",
        ),
    ),
    Row(
        "A rehearsal kept apart",
        ("rehearsed",),
        (
            f"{_SERVICE}::test_a_rehearsal_needs_an_authorization_and_one_cut_short_is_cleared",
            f"{_REHEARSAL}::test_a_rehearsal_is_told_the_deploys_settings_and_none_of_its_credentials",
        ),
        "what its runtime can reach, and what another account can. §6.3 has the first, tried by hand",
    ),
    Row(
        "A decision that can't be forged or replayed",
        no_test_for="the signed decision isn't built (§6.1)",
    ),
    Row(
        "A known-good target and a written procedure",
        ("known-good", "back-on-known-good", "on-the-one-before", "procedure-answers"),
        (
            f"{_SERVICE}::test_after_a_failed_deploy_only_the_same_revision_or_a_rollback_is_accepted",
            f"{_SERVICE}::test_a_verification_that_doesnt_match_keeps_the_box_and_names_what_differs",
            f"{_SERVICE}::test_a_rollback_returns_the_known_good_revision_with_nothing_built",
        ),
        "a deploy that nobody has verified yet: these are of one that failed, and of one that didn't match",
    ),
    Row(
        "No launch on an unverified revision",
        ("launch-refused", "launch-refused-stopped"),
        (
            f"{_HOLD}::test_a_launch_is_refused_for_as_long_as_the_deploy_holds_and_says_when_it_is_overdue",
            f"{_SERVICE}::test_a_verification_that_doesnt_match_keeps_the_box_and_names_what_differs",
        ),
        "`not_matched` because one service runs another revision. The test changes a service's files",
    ),
    Row(
        "No deploy during a Campaign",
        (),
        (
            f"{_SERVICE}::test_a_live_campaign_or_run_refuses_a_deploy",
            f"{_HOLD}::test_every_campaign_that_has_started_and_not_completed_refuses_a_deploy",
            f"{_HOLD_ROUTES}::test_the_box_is_not_taken_from_whoever_is_using_it",
        ),
    ),
    Row(
        "Safely repeatable",
        (),
        (
            f"{_SERVICE}::test_the_same_request_twice_is_one_record_and_another_under_its_key_is_refused",
            f"{_SERVICE}::test_the_verified_revision_in_service_is_answered_with_its_own_record",
        ),
    ),
    Row(
        "Scoped identities and an audit",
        ("verify-deploy",),
        (
            f"{_API}::test_each_route_takes_the_roles_that_hold_its_scope_and_no_other",
            f"{_API}::test_a_deploy_from_its_authorization_to_its_verification",
        ),
    ),
    Row(
        "Failure reporting that survives a restart",
        ("service-started", "overdue-stopped", "interrupted"),
        (
            f"{_STOPPED}::test_wherever_it_stops_the_deploy_is_safe_and_a_rollback_or_a_repeat_ends_it",
        ),
    ),
    Row(
        "No unrestricted shell",
        (),
        (
            f"{_API}::test_a_request_that_isnt_one_of_the_three_actions_is_refused_unread",
            f"{_SERVICE}::test_only_a_full_commit_on_main_is_deployed",
        ),
        "that nothing in a request reaches a command",
    ),
    Row(
        "Outside the instance it changes",
        ("current-answers", "procedure-answers"),
    ),
)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _saw(line: Fields) -> str:
    return "; ".join(
        f"`{name}`: {_cell(json.dumps(line['answer'].get(name), ensure_ascii=False))}"
        for name in line["expected"]
    )


def record(d: Round) -> int:
    """The table, whatever is made of it so far. It ends well only when every act is."""
    made = d.standing()
    out = [
        f"# The demonstration of the deploy route (SIP-0119 §4): {d.id}",
        "",
        f"{len(made)} of {len(ACTS)} acts are made.",
        "",
        "| step | §4 | what was done | by | when | what was read |",
        "|---|---|---|---|---|---|",
    ]
    for act in ACTS:
        line = made.get(act.name)
        done = (
            f"{line['made_by']} | {line['at']} | {_saw(line)}" if line else "— | — | **not made**"
        )
        out.append(
            f"| {act.step} | {_cell(act.words)} | {_cell(act.what)} (`{act.name}`) | {done} |"
        )
    # Every answer that wasn't what §4 says. One that was only read too early isn't among them.
    failed = [x for x in d.lines if not x["held"] and "waits_for" not in x]
    out += ["", "## What didn't hold", ""]
    out += [
        f"- `{line['act']}`, {line['at']}. It read {_saw(line)}. Expected: "
        f"`{json.dumps(line['expected'], ensure_ascii=False)}`"
        + (f". It said: {line['answer']['said']}" if line["answer"].get("said") else "")
        for line in failed
    ] or ["Nothing. Each act held when it was made."]
    out += ["", "## Read from the journal or a test", ""]
    out += ["| the plan's requirement | read from |", "|---|---|"]
    for row in ROWS:
        read = [f"the act `{name}`" for name in row.acts] + [f"`{test}`" for test in row.tests]
        read += [f"**no test found:** {row.no_test_for}"] if row.no_test_for else []
        out.append(f"| {row.requirement} | {'<br>'.join(read)} |")
    say("\n".join(out))
    if len(made) < len(ACTS):
        print(f"not finished: {len(ACTS) - len(made)} acts aren't made", file=sys.stderr)
        return DIDNT_HOLD
    return HELD


# The command.


def _wait(text: str) -> timedelta:
    minutes = float(text)
    if not 0 < minutes <= 24 * 60:
        raise argparse.ArgumentTypeError("a number of minutes, a day at most")
    return timedelta(minutes=minutes)


def parser() -> argparse.ArgumentParser:
    said = argparse.ArgumentParser(
        description="SIP-0119 §4's demonstration of the deploy route, one act at a time."
    )
    commands = said.add_subparsers(dest="command", required=True, metavar="<act>")
    for name, what in (
        ("status", "which acts are made, and the next one"),
        ("record", "the table, in Markdown"),
        *((act.name, act.what) for act in ACTS),
    ):
        commands.add_parser(name, help=what, description=what).add_argument(
            "--folder", type=Path, required=True, help="where this demonstration keeps its record"
        )
    for act in ACTS:
        one = commands.choices[act.name]
        one.add_argument("--deployer-home", type=Path, help="the deployer's XDG_CONFIG_HOME")
        one.add_argument("--verifier-home", type=Path, help="the verifier's XDG_CONFIG_HOME")
        one.add_argument("--again", action="store_true", help="make it again, and what follows it")
        if act.pending is not None:
            one.add_argument(
                "--wait", type=_wait, metavar="MINUTES", help="read again until it holds"
            )
        if act.names_a_revision:
            one.add_argument("--revision", required=True, help="the full commit, on main")
    return said


def main(argv: Sequence[str] | None = None) -> int:
    given = parser().parse_args(argv)
    try:
        d = Round(given.folder, given)
        if given.command in ("status", "record"):
            return status(d) if given.command == "status" else record(d)
        act = next(act for act in ACTS if act.name == given.command)
        if not turn(d, act, again=given.again):
            return HELD
        return make(d, act, getattr(given, "wait", None) or timedelta(0))
    except NotMade as why:
        print(why, file=sys.stderr)
        return NOT_MADE


if __name__ == "__main__":
    sys.exit(main())
