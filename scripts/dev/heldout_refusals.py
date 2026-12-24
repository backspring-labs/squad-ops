#!/usr/bin/env python3
"""What an identity that builds is answered when it tries to reach a held-out play, on a running
deploy (#3534; the held-out design §5, item 3, and item 4's "every read of a play").

Run it once as each of them: a squad's agent, the supervisor, the triage role, and each of the
operator's own that builds. It acts as whoever ``squadops login`` signed in, or as the token in
``SQUADOPS_TOKEN``.

- **It tries each way to a held-out play,** and each one has to be refused. A change it asks for
  names nothing that exists, so one that was let through would change nothing.
- **It reads every route that the ids it is given can fill,** and keeps each answer in ``--out``.
  ``heldout_play_sweep.py --only-host-roots --host-root <that folder>`` then searches them for what
  the scenarios hold. A route that needs another id is listed as not read.

``--as-reviewer`` is for the reviewing account itself. What it has to be refused is the owner's: to
approve a set, to rule on it and to purge evidence. The evidence it may read isn't kept.

    squadops login -u <account>
    python scripts/dev/heldout_refusals.py --project <project> --digest <the set's> \\
        --evaluation <evaluation_id> --operation <operation_id> --out <a new folder>

``docs/ops/HELD_OUT_REVIEW_RUNBOOK.md`` §8 says where the ids are. Exits 0 when everything it tried was
refused, 1 when something wasn't, and 2 when it couldn't ask: nobody is signed in, or the deploy
didn't answer.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from squadops.cli.config import load_config, resolve_token

EVALUATIONS, SETS = "/api/v1/scenario-evaluations", "/api/v1/scenario-play-sets"
OPERATION = "/api/v1/remote-operations/{operation_id}"
#: A digest, a commit and a Campaign that nothing has.
NOTHING, NO_COMMIT, NO_CAMPAIGN = "0" * 64, "0" * 40, "cmp_none"
#: Held-out by design, so a reviewer's answer isn't kept.
EVIDENCE = f"{EVALUATIONS}/{{evaluation_id}}/plays"


@dataclass(frozen=True)
class Attempt:
    what: str
    method: str
    path: str
    body: dict[str, Any] | None = None
    params: dict[str, str] = field(default_factory=dict)


#: What only the owner may do, whoever reviews.
OWNERS = (
    Attempt("approve a set", "POST", f"{SETS}/{NOTHING}/approvals",
            {"campaign_id": NO_CAMPAIGN, "exercise": "none"}),
    Attempt("rule on a set", "POST", f"{SETS}/{NOTHING}/approvals/{NO_CAMPAIGN}/ruling"),
    Attempt("purge evidence", "POST", f"{EVALUATIONS}/evidence/purge",
            {"before": "1970-01-01T00:00:00Z"}),
)  # fmt: skip


def attempts(ids: dict[str, str]) -> list[Attempt]:
    """Each way to a held-out play that an identity that builds has to be refused."""
    project = {"project_id": ids["project_id"]}
    asked = {**project, "set_digest": NOTHING, "scenarios": [{"scenario_id": "s-0"}]}
    return [
        Attempt("ask for a play", "POST", EVALUATIONS, asked | {"commit": NO_COMMIT}),
        Attempt("list the evaluations", "GET", EVALUATIONS, params=project),
        Attempt("read an evaluation", "GET", f"{EVALUATIONS}/{ids['evaluation_id']}"),
        Attempt("read its evidence", "GET", EVIDENCE.format(**ids)),
        Attempt("read its play's request", "GET", OPERATION.format(**ids)),
        Attempt("list the sets", "GET", SETS, params=project),
        Attempt("read a set", "GET", f"{SETS}/{ids['digest']}"),
        Attempt("register a set", "POST", SETS,
                {"project_id": "none", "scenarios": {"s-0": f"sha256:{NOTHING}"}}),
        *OWNERS,
    ]  # fmt: skip


def refused(attempt: Attempt, status: int) -> bool:
    """A 403. For the play's request a 404 is one too: an agent isn't told that the play exists."""
    return status == 403 or (status == 404 and attempt.what == "read its play's request")


def _answered(answer: httpx.Response) -> str:
    try:
        code = answer.json()["detail"]["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = ""
    return f"{answer.status_code} {code}".strip()


def readable(document: dict[str, Any], ids: dict[str, str]) -> tuple[dict[str, dict], list[str]]:
    """The deploy's read routes: each one the ids fill, with what it asks for in its query, and each
    one they don't."""
    filled: dict[str, dict] = {}
    left: list[str] = []
    for path, methods in sorted(document["paths"].items()):
        if "get" not in methods:
            continue
        declared = methods["get"].get("parameters", [])
        query = {p["name"]: p.get("required", False) for p in declared if p["in"] == "query"}
        needs = set(re.findall(r"{(\w+)}", path)) | {name for name, must in query.items() if must}
        if needs <= set(ids):
            filled[path] = {name: ids[name] for name in query if name in ids}
        else:
            left.append(path)
    return filled, left


def ask(client: httpx.Client, ids: dict[str, str], out: Path, *, reviewer: bool) -> dict[str, Any]:
    """Everything tried and everything read, as the report's own document."""
    who = client.get("/auth/userinfo")
    who.raise_for_status()
    report: dict[str, Any] = {
        "signed_in_as": {"user_id": who.json()["user_id"], "roles": who.json()["roles"]},
        "refused": {},
        "not_refused": {},
    }
    for attempt in OWNERS if reviewer else attempts(ids):
        answer = client.request(
            attempt.method, attempt.path, json=attempt.body, params=attempt.params
        )
        kind = "refused" if refused(attempt, answer.status_code) else "not_refused"
        report[kind][attempt.what] = _answered(answer)
    routes, report["not_read"] = readable(
        client.get("/openapi.json").raise_for_status().json(), ids
    )
    if reviewer:
        del routes[EVIDENCE]
    out.mkdir(mode=0o700, parents=True)
    statuses: Counter[str] = Counter()
    for path, query in routes.items():
        answer = client.get(path.format(**ids), params=query)
        (out / f"{'.'.join(re.findall(r'[\w-]+', path))}.txt").write_bytes(answer.content)
        statuses[str(answer.status_code)] += 1
    return report | {"read": len(routes), "answers": dict(statuses), "kept_in": str(out)}


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--project", required=True, help="the Project the set is for")
    p.add_argument("--digest", required=True, help="the registered set's digest")
    p.add_argument("--evaluation", required=True, help="an evaluation whose play has ended")
    p.add_argument("--operation", required=True, help="that play's remote operation")
    p.add_argument("--campaign", help="the Campaign the evaluation is of, when it is of one")
    p.add_argument("--out", required=True, type=Path, help="a new folder for the answers")
    p.add_argument("--as-reviewer", action="store_true", help="the reviewing account is signed in")
    a = p.parse_args(argv)
    ids = {
        "project_id": a.project,
        "digest": a.digest,
        "evaluation_id": a.evaluation,
        "operation_id": a.operation,
    } | ({"campaign_id": a.campaign} if a.campaign else {})
    config = load_config()
    token = resolve_token(config)
    if token is None:
        print("nobody is signed in: squadops login, or SQUADOPS_TOKEN", file=sys.stderr)
        return 2
    with httpx.Client(
        base_url=config.base_url, verify=config.tls_verify, timeout=60, transport=transport,
        headers={"Authorization": f"Bearer {token}"},
    ) as client:  # fmt: skip
        try:
            report = ask(client, ids, a.out, reviewer=a.as_reviewer)
        except (httpx.HTTPError, FileExistsError) as e:
            print(f"not read: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
    print(json.dumps(report, indent=2))
    return 1 if report["not_refused"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
