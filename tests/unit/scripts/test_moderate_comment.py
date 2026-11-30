"""#3328: an outside account's comment that links to what a lure is made of is hidden and its issue
labelled, nothing else is touched, and the workflow never puts a comment's text into a shell.
Every link here is invented: no real lure's address is kept in the repository."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / "scripts" / "dev" / "moderate_comment.py"
_spec = importlib.util.spec_from_file_location("moderate_comment", _SCRIPT)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

WORKFLOW = _ROOT / ".github" / "workflows" / "comment-moderation.yml"
# The #3324 shape: link text naming one archive, leading to another on a chat service's file CDN.
LURE = (
    "[diagnostic.zip](https://cdn.discordapp.com/attachments/1/2/other_name.zip?ex=1&is=2&hm=3)\n"
    "I have seen this too; run the attached diagnostic and compare."
)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (LURE, "a link named as an archive or executable, leading to cdn.discordapp.com"),
        ("logs: https://media.discordapp.net/attachments/1/2/log.txt", "a link to the file host media.discordapp.net"),
        ("see https://bit.ly/3abcdef for the fix", "a shortened link (bit.ly)"),
        ("fix at https://files.example.org/build/Patch.EXE?v=2", "a link to an archive or executable on files.example.org"),
        ("grab www.mediafire.com/file/abc/tool", "a link to the file host www.mediafire.com"),
        ("<https://example.net/dl/tool.7z>", "a link to an archive or executable on example.net"),
        ("[notes](https://example.net/readme)\n[setup.msi](https://example.net/x)",
         "a link named as an archive or executable, leading to example.net"),
        ("paste this into a terminal: https://pastebin.com/raw/AbCd1234", "a link to the file host pastebin.com"),
        ("ask in https://t.me/some_channel for the fix", "a link to the file host t.me"),
        ("installer: https://example.org/get/tool-1.2.AppImage", "a link to an archive or executable on example.org"),
    ],
    ids=["the-3324-shape", "file-host", "shortener", "archive-anywhere", "no-scheme", "autolink", "disguised-name",
         "paste-host", "chat-invite", "linux-installer"],
)  # fmt: skip
def test_an_outside_accounts_lure_is_named_by_the_rule_it_meets(body, reason):
    """Bug caught: a lure shape the rules miss, or a reason that names the wrong rule."""
    assert mod.lure_reason(body, "NONE", "User") == reason
    assert mod.lure_reason(body, "FIRST_TIME_CONTRIBUTOR", "User") == reason


@pytest.mark.parametrize(
    ("body", "association", "user_type"),
    [
        (LURE, "OWNER", "User"),
        (LURE, "MEMBER", "User"),
        (LURE, "COLLABORATOR", "User"),
        (LURE, "CONTRIBUTOR", "User"),
        (LURE, "NONE", "Bot"),
        ("Same here, see https://docs.python.org/3/library/asyncio.html", "NONE", "User"),
        ("Same here: it happens on 2.9.1 too.", "NONE", "User"),
        ("https://notdiscordapp.com/page and https://example.com/zip-guide", "NONE", "User"),
    ],
    ids=["owner", "member", "collaborator", "contributor", "bot", "ordinary-link", "no-link", "lookalike-host"],
)  # fmt: skip
def test_nothing_else_is_judged_a_lure(body, association, user_type):
    """Bug caught: a lane's or the owner's own comment hidden, or an outsider's honest report hidden
    for an ordinary link or a host that only contains a file host's name."""
    assert mod.lure_reason(body, association, user_type) is None


class _Gh:
    """A stand-in `gh`: records each call and answers as GitHub would."""

    def __init__(self, *, minimized=True, hide_rc=0, label_rc=0):
        self.calls: list[list[str]] = []
        self._answers = {
            "graphql": (hide_rc, json.dumps({"data": {"minimizeComment": {"minimizedComment": {"isMinimized": minimized}}}})),
            "labels": (label_rc, "[]"),
        }  # fmt: skip

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        rc, out = self._answers["graphql" if "graphql" in argv else "labels"]
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr="refused" if rc else "")


def _event(association="NONE", body=LURE, user_type="User"):
    return {
        "comment": {"body": body, "author_association": association, "node_id": "IC_node7",
                    "user": {"type": user_type}},
        "issue": {"number": 4242},
    }  # fmt: skip


def test_a_lure_is_hidden_and_its_issue_labelled_and_the_summary_names_no_link(
    tmp_path, monkeypatch
):
    """Entered at ``main --event``, as the workflow runs it. Bugs caught: the wrong comment hidden,
    the label on the wrong issue, or the summary repeating the lure's link where people click."""
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    event = tmp_path / "event.json"
    event.write_text(json.dumps(_event()))
    gh = _Gh()

    assert mod.main(["--event", str(event)], run=gh) == 0

    hide, add = gh.calls
    assert hide[:3] == ["gh", "api", "graphql"] and "id=IC_node7" in hide
    assert add == [
        "gh",
        "api",
        "repos/owner/repo/issues/4242/labels",
        "-f",
        f"labels[]={mod.LABEL}",
    ]
    written = summary.read_text()
    assert "#4242" in written and "hidden True, labelled True" in written
    assert "https://" not in written and "other_name.zip" not in written


def test_a_members_comment_calls_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    gh = _Gh()

    assert mod.judge_event(_event(association="MEMBER"), "owner/repo", gh) == 0
    assert gh.calls == []


@pytest.mark.parametrize(
    ("gh", "status"),
    [(_Gh(minimized=False), 1), (_Gh(hide_rc=1), 1), (_Gh(label_rc=1), 1)],
    ids=["github-says-not-hidden", "the-hide-refused", "the-label-refused"],
)
def test_a_hide_or_label_that_didnt_happen_leaves_the_run_red(gh, status):
    """Bug caught: a refused or ineffective hide reported as done, so a lure stays up unseen."""
    assert mod.judge_event(_event(), "owner/repo", gh) == status


def test_an_event_that_cant_be_read_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    gh = _Gh()
    broken = tmp_path / "event.json"
    broken.write_text("{not json")

    assert mod.main(["--event", str(broken)], run=gh) == 2
    assert mod.judge_event({"issue": {"number": 1}}, "owner/repo", gh) == 2
    assert gh.calls == []


@pytest.mark.parametrize(
    ("gh", "status"), [(_Gh(), 0), (_Gh(hide_rc=1), 1)], ids=["hidden", "refused"]
)
def test_the_dispatch_hides_one_named_comment_and_reads_it_back(gh, status):
    assert mod.main(["--hide", "IC_named"], run=gh) == status
    [call] = gh.calls
    assert "id=IC_named" in call


def test_the_workflow_never_puts_a_comments_text_into_a_shell():
    """Bugs caught: a later edit interpolating the comment (script injection: anyone can comment),
    a review-comment trigger, which a fork runs from its own tree, or a broader token."""
    text = WORKFLOW.read_text()
    flow = yaml.safe_load(text)
    triggers = flow[True]  # YAML reads the bare key `on` as true
    assert set(triggers) == {"issue_comment", "workflow_dispatch"}
    assert flow["permissions"] == {"contents": "read", "issues": "write", "pull-requests": "write"}
    assert "github.event.comment" not in text and "github.event.issue" not in text
    [step] = [s for s in flow["jobs"]["moderate"]["steps"] if "run" in s]
    assert "${{" not in step["run"]
