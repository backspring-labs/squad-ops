#!/usr/bin/env python3
"""Say in one open issue that a dependency refresh is waiting, and leave no old branch behind (#3526).

``.github/workflows/deps-refresh.yml`` pushes a refresh's branch and opens no pull request: one that a
workflow's own token opens starts no CI, and the setting that lets a workflow open one stays off (the
2.11 change-control design, §2.6). Until #3526 a refresh was taken when somebody remembered it. So each
run of that workflow ends here, with how it went:

    announce_deps_refresh.py pushed deps/refresh-20261228
    announce_deps_refresh.py unchanged
    announce_deps_refresh.py failed

- **One issue, labelled ``deps-refresh``, is open for as long as somebody has something to do.** A new
  refresh takes the last one's place in it, so the issue's age is how long a refresh has been waiting.
  Past ``OVERDUE_DAYS`` its title says so. The pull request that takes the refresh closes it, and so does
  a run that finds nothing to refresh.
- **A refresh branch that isn't the newest is deleted,** unless a pull request is open from it.

It reads no text anybody wrote: an issue counts when a workflow opened it, and its title and
description are written anew. The token is the workflow's (``GH_TOKEN``), and the repository and the
run come from GitHub's own environment.

Exit status: 0 when the issue says what is so, 1 when GitHub refused something.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime

LABEL = "deps-refresh"
PREFIX = "deps/refresh-"
#: GitHub Actions' own account, which every workflow's token acts as.
WORKFLOW_ACCOUNT = 41898282
OVERDUE_DAYS = 14

Runner = Callable[..., subprocess.CompletedProcess]


class GitHub:
    def __init__(self, repository: str, run: Runner) -> None:
        self._place, self._run = f"repos/{repository}", run

    def ask(self, method: str, path: str, body: dict | None = None) -> object:
        command = ["gh", "api", "-X", method, f"{self._place}/{path}"]
        given = {"input": json.dumps(body)} if body is not None else {}
        done = self._run(
            command + (["--input", "-"] if body is not None else []),
            capture_output=True,
            text=True,
            check=True,
            **given,
        )
        return json.loads(done.stdout) if done.stdout.strip() else None


def sweep(github: GitHub, newest: str | None) -> list[str]:
    """Delete the refresh branches before the newest one. One with an open pull request is somebody's
    work, so it stays, and is given back."""
    kept = []
    for ref in github.ask("GET", f"git/matching-refs/heads/{PREFIX}"):
        branch = ref["ref"].removeprefix("refs/heads/")
        if branch == newest:
            continue
        opened = github.ask("GET", "pulls?state=open&per_page=100")
        if any(pull["head"]["ref"] == branch for pull in opened):
            kept.append(branch)
        else:
            github.ask("DELETE", f"git/refs/heads/{branch}")
            print(f"deleted {branch}")
    return kept


def standing(github: GitHub) -> dict | None:
    """The issue that is open for this already, when a workflow opened it."""
    rows = github.ask("GET", f"issues?state=open&labels={LABEL}&per_page=100")
    ours = [row for row in rows if row["user"]["id"] == WORKFLOW_ACCOUNT]
    return min(ours, key=lambda row: row["number"], default=None)


def waiting(branch: str, since: date, today: date, kept: Sequence[str]) -> tuple[str, str]:
    """The title and the description of a refresh somebody has to take."""
    late = (today - since).days > OVERDUE_DAYS
    title = f"The dependency refresh is waiting: {branch}"
    if late:
        title = f"OVERDUE, waiting since {since}: the dependency refresh {branch}"
    also = "".join(
        f"\n\nA pull request is still open from `{old}`, an older refresh." for old in kept
    )
    return title, (
        f"`{branch}` holds the constraints and the locks, re-resolved on CI's target."
        " A workflow can't open a pull request that CI runs on, so somebody opens this one:\n\n"
        f"```bash\ngh pr create --base main --head {branch} --title 'deps: refresh the locks'\n```\n\n"
        "Its body says `Closes #` and this issue's number. `docs/ops/ENGINEERING_RUNBOOK.md` §10 says"
        f" who opens it, what is read first and who merges it.{also}"
    )


def failed(run_url: str, today: date) -> tuple[str, str]:
    return f"The dependency refresh failed on {today}", (
        f"No refresh could be made: [the run]({run_url}) says why. Usually a new version doesn't"
        " resolve beside the others, or the drift tests refuse a lock. Until a run succeeds, main keeps"
        " its locks, and an advisory in one of them has to be answered by hand"
        " (`docs/ops/ENGINEERING_RUNBOOK.md` §10)."
    )


def announce(github: GitHub, title: str, body: str, issue: dict | None) -> None:
    if issue is None:
        made = github.ask("POST", "issues", {"title": title, "body": body, "labels": [LABEL]})
        print(f"opened #{made['number']}: {title}")
        return
    number = issue["number"]
    github.ask("PATCH", f"issues/{number}", {"title": title, "body": body})
    # An edited description tells nobody. A comment reaches whoever follows the issue.
    github.ask("POST", f"issues/{number}/comments", {"body": f"{title}."})
    print(f"updated #{number}: {title}")


def main(argv: Sequence[str] | None = None, run: Runner = subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    how = parser.add_subparsers(dest="how", required=True)
    how.add_parser("pushed").add_argument("branch")
    how.add_parser("unchanged")
    how.add_parser("failed")
    asked = parser.parse_args(argv)
    repository, today = os.environ["GITHUB_REPOSITORY"], datetime.now(UTC).date()
    github = GitHub(repository, run)
    try:
        issue = standing(github)
        if asked.how == "failed":
            url = f"https://github.com/{repository}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
            announce(github, *failed(url, today), issue)
        elif asked.how == "pushed":
            if not asked.branch.startswith(PREFIX):
                parser.error(f"{asked.branch} isn't a refresh's branch")
            since = date.fromisoformat(issue["created_at"][:10]) if issue else today
            kept = sweep(github, asked.branch)
            announce(github, *waiting(asked.branch, since, today, kept), issue)
        else:
            sweep(github, None)
            if issue:
                said = {
                    "body": "Main's locks are what a refresh would make today: nothing is waiting."
                }
                github.ask("POST", f"issues/{issue['number']}/comments", said)
                github.ask("PATCH", f"issues/{issue['number']}", {"state": "closed"})
                print(f"closed #{issue['number']}")
    except subprocess.CalledProcessError as error:
        print(f"GitHub refused {' '.join(error.cmd[2:5])}: {error.stderr}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
