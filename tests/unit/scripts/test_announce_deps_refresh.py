"""A weekly dependency refresh is announced, and its old branches go (#3526).

It used to wait for somebody to remember it: 12 branches had gathered by December 2026.
"""

import importlib.util
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/deps-refresh.yml"
spec = importlib.util.spec_from_file_location(
    "announce_deps_refresh", ROOT / "scripts/dev/announce_deps_refresh.py"
)
announce = importlib.util.module_from_spec(spec)
spec.loader.exec_module(announce)

NEW, OLD, OLDER = (f"deps/refresh-202612{day}" for day in (28, 21, 14))
WORKFLOW_ACCOUNT = {"id": 41898282, "type": "Bot"}


class GitHub:
    """`gh api`, over what the repository holds."""

    def __init__(self):
        self.branches, self.pulls, self.issues, self.comments = [NEW], [], [], []
        self.refuses = None

    def __call__(self, command, *, input=None, **_):
        assert command[:3] == ["gh", "api", "-X"]
        method, path = command[3], command[4].removeprefix("repos/acme/widget/")
        if self.refuses and self.refuses in f"{method} {path}":
            raise subprocess.CalledProcessError(1, command, stderr="HTTP 403")
        answer = self.answer(method, path, json.loads(input) if input else None)
        return subprocess.CompletedProcess(
            command, 0, "" if answer is None else json.dumps(answer), ""
        )

    def answer(self, method, path, body):
        if path.startswith("git/matching-refs/heads/"):
            start = path.removeprefix("git/matching-refs/heads/")
            return [{"ref": f"refs/heads/{b}"} for b in self.branches if b.startswith(start)]
        if method == "DELETE":
            return self.branches.remove(path.removeprefix("git/refs/heads/"))
        if path.startswith("pulls?"):
            return [{"head": {"ref": branch}} for branch in self.pulls]
        if path.startswith("issues?"):
            assert "state=open" in path and "labels=deps-refresh" in path
            return [i for i in self.issues if i["state"] == "open"]
        if path == "issues":
            return self.open(body["title"], body=body["body"], labels=body["labels"])
        number = int(path.split("/")[1])
        if path.endswith("/comments"):
            self.comments.append((number, body["body"]))
        else:
            next(i for i in self.issues if i["number"] == number).update(body)
        return {}

    def open(self, title, *, days=0, user=WORKFLOW_ACCOUNT, **more):
        made = datetime.now(UTC) - timedelta(days=days)
        issue = {"number": 100 + len(self.issues), "title": title, "user": user, "state": "open"}
        self.issues.append(issue | {"created_at": f"{made:%Y-%m-%dT%H:%M:%SZ}"} | more)
        return self.issues[-1]


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/widget")
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    return GitHub()


def test_a_first_refresh_opens_an_issue_that_says_how_it_is_taken(github):
    assert announce.main(["pushed", NEW], run=github) == 0
    (issue,) = github.issues
    assert issue["title"] == f"The dependency refresh is waiting: {NEW}"
    assert issue["labels"] == ["deps-refresh"]
    assert f"--head {NEW}" in issue["body"] and "`Closes #`" in issue["body"]


def test_the_next_refresh_takes_its_place_in_the_same_issue(github):
    github.branches = [OLD, NEW]
    github.open(f"The dependency refresh is waiting: {OLD}", days=7)
    announce.main(["pushed", NEW], run=github)
    (issue,) = github.issues
    assert issue["title"] == f"The dependency refresh is waiting: {NEW}"
    assert OLD not in issue["body"]
    assert github.comments == [(100, f"{issue['title']}.")]


@pytest.mark.parametrize(("days", "overdue"), [(14, False), (15, True)])
def test_a_refresh_nobody_took_says_how_long(github, days, overdue):
    issue = github.open("The dependency refresh is waiting", days=days)
    announce.main(["pushed", NEW], run=github)
    since = issue["created_at"][:10]
    assert issue["title"].startswith(f"OVERDUE, waiting since {since}") is overdue


def test_older_branches_go_and_nothing_else_does(github):
    github.branches = [OLDER, OLD, NEW, "deps/other", "main"]
    announce.main(["pushed", NEW], run=github)
    assert github.branches == [NEW, "deps/other", "main"]


def test_an_older_branch_with_an_open_pull_request_stays_and_is_named(github):
    github.branches, github.pulls = [OLD, NEW], [OLD]
    announce.main(["pushed", NEW], run=github)
    assert github.branches == [OLD, NEW]
    assert f"still open from `{OLD}`" in github.issues[0]["body"]


def test_when_nothing_moved_the_issue_closes_and_no_branch_stays(github):
    github.branches = [OLD]
    issue = github.open("The dependency refresh is waiting", days=7)
    announce.main(["unchanged"], run=github)
    assert issue["state"] == "closed" and github.branches == []
    assert "nothing is waiting" in github.comments[0][1]


def test_when_nothing_moved_and_nothing_waits_nothing_is_said(github):
    github.branches = []
    assert announce.main(["unchanged"], run=github) == 0
    assert github.issues == github.comments == []


def test_a_failed_refresh_leads_to_its_run_and_keeps_the_branch_that_waits(github):
    github.branches = [OLD]
    announce.main(["failed"], run=github)
    (issue,) = github.issues
    assert issue["title"].startswith("The dependency refresh failed on ")
    assert "https://github.com/acme/widget/actions/runs/77" in issue["body"]
    assert github.branches == [OLD]


def test_an_issue_somebody_else_opened_is_left_alone(github):
    theirs = github.open("Please bump my package", user={"id": 7, "type": "User"})
    announce.main(["pushed", NEW], run=github)
    assert theirs["title"] == "Please bump my package"
    assert len(github.issues) == 2


@pytest.mark.parametrize("refused", ["issues?", "POST issues", "DELETE"])
def test_a_refusal_turns_the_run_red(github, capsys, refused):
    github.branches, github.refuses = [OLD, NEW], refused
    assert announce.main(["pushed", NEW], run=github) == 1
    assert "HTTP 403" in capsys.readouterr().err


def test_only_a_refreshs_branch_is_announced(github):
    with pytest.raises(SystemExit):
        announce.main(["pushed", "main"], run=github)
    assert github.branches == [NEW] and github.issues == []


# The workflow's own two steps, run as it runs them.


def step(name):
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["refresh"]["steps"]
    return next(s for s in steps if s.get("name") == name)


def bash(script, cwd, **env):
    done = subprocess.run(
        ["bash", "-e", "-c", script], cwd=cwd, env=os.environ | env, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.fixture
def checkout(tmp_path):
    """A clone of a repository with one pin, whose comment line the workflow has just re-dated."""
    git = "git -c user.name=x -c user.email=x@example.com -c init.defaultBranch=main"
    bash(f"{git} init -q --bare origin.git && {git} clone -q origin.git work 2>&1", tmp_path)
    work = tmp_path / "work"
    (work / "requirements").mkdir()
    (work / "requirements/app.lock").write_text(
        "thing==1.0 \\\n    --hash=sha256:11\n    # via x\n"
    )
    (work / "ci-constraints.txt").write_text("# Re-resolved on 2026-12-21.\nthing==1.0\n")
    bash(f"{git} add -A && {git} commit -qm start && {git} push -q origin HEAD", work)
    (work / "ci-constraints.txt").write_text(
        "# Re-resolved on 2026-12-21.\n# Re-resolved on 2026-12-28.\nthing==1.0\n"
    )
    return work


def pushed(work):
    out = work.parent / "output"
    out.touch()
    bash(step("Push the refresh branch")["run"], work, GITHUB_OUTPUT=str(out))
    return out.read_text().strip().removeprefix("branch=")


def test_a_week_in_which_only_the_date_moved_pushes_nothing(checkout):
    lock = checkout / "requirements/app.lock"
    lock.write_text(lock.read_text().replace("# via x", "# via x, y"))
    assert pushed(checkout) == ""
    assert "refresh" not in bash("git ls-remote --heads origin", checkout)


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [("ci-constraints.txt", "==1.0", "==1.1"), ("requirements/app.lock", "sha256:11", "sha256:22")],
)
def test_a_pin_or_a_hash_that_moved_is_pushed_under_the_workflows_account(checkout, file, old, new):
    """The change-control check knows a commit's author by its account, and refuses one with none."""
    (checkout / file).write_text((checkout / file).read_text().replace(old, new))
    branch = pushed(checkout)
    assert branch.startswith("deps/refresh-20")
    line = bash(f"git log -1 --format=%ae%n%ce origin/{branch}", checkout).split()
    assert set(line) == {"41898282+github-actions[bot]@users.noreply.github.com"}


@pytest.mark.parametrize(
    ("status", "branch", "said"),
    [
        ("success", NEW, f"pushed {NEW}"),
        ("success", "", "unchanged"),
        ("failure", "", "failed"),
        ("failure", NEW, "failed"),
    ],
)
def test_every_end_of_a_run_is_announced(tmp_path, status, branch, said):
    last = step("Say what is waiting, or that it failed")
    assert last["if"] == "${{ !cancelled() }}"
    stub = tmp_path / "python3"
    stub.write_text('#!/bin/sh\necho "$@"\n')
    stub.chmod(0o755)
    path = f"{tmp_path}:{os.environ['PATH']}"
    out = bash(last["run"], tmp_path, PATH=path, STATUS=status, BRANCH=branch)
    assert out.strip() == f"scripts/dev/announce_deps_refresh.py {said}"
