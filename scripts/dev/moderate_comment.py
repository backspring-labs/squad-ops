#!/usr/bin/env python3
"""Hide a comment lure from an account with no connection to the repository (#3328).

On 2026-11-29 an outside account commented on #3324 with a link labelled as a diagnostic archive,
which actually led to an archive with another name on a chat service's file CDN: a malware lure. No
repository setting turns off links in comments, and the lanes' agents read every comment. So
``.github/workflows/comment-moderation.yml`` runs this on each new or edited issue comment (which
covers a pull request's conversation too). A comment is **hidden as spam**, and its issue or pull
request labelled ``moderation: hidden comment``, when both of these hold:

- **its author has no connection to the repository**: ``author_association`` is ``NONE``,
  ``FIRST_TIMER`` or ``FIRST_TIME_CONTRIBUTOR``, and the account isn't a bot;
- **it links to something a lure is made of**: a file host, a link shortener (which hides where it
  leads), a path ending in an archive or executable, or a link whose text names one.

**It reads only.** The comment comes from the event payload. No link is opened, and the comment's
text never reaches a shell. The job summary names the rule and the host, never the link. A comment
the rules miss is still covered by ``CLAUDE.md``'s rule for the agents, and the owner moderates
beyond the hide.

``--hide <node id>`` hides one named comment and reads it back. The workflow's manual dispatch uses
it, which only a person with write access can start, to prove the workflow's token can hide.

Exit status: 0 when the comment was judged (hidden or not), 1 when a hide or label failed, and 2
when the event can't be read. The last two leave the run red, where the owner sees it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from urllib.parse import urlsplit

#: The associations of an account with no connection to the repository.
OUTSIDE = frozenset({"NONE", "FIRST_TIMER", "FIRST_TIME_CONTRIBUTOR"})
LABEL = "moderation: hidden comment"

#: Hosts that serve files anyone can upload, matched as the host or a subdomain of it.
FILE_HOSTS = (
    "discordapp.com",
    "discordapp.net",
    "mediafire.com",
    "mega.nz",
    "mega.io",
    "dropbox.com",
    "dropboxusercontent.com",
    "drive.google.com",
    "drive.usercontent.google.com",
    "1drv.ms",
    "onedrive.live.com",
    "wetransfer.com",
    "we.tl",
    "transfer.sh",
    "temp.sh",
    "file.io",
    "filebin.net",
    "gofile.io",
    "pixeldrain.com",
    "catbox.moe",
    "sendspace.com",
    "workupload.com",
    "krakenfiles.com",
    "files.fm",
    "anonfiles.com",
    # Paste and chat hosts: a lure also arrives as a pasted script or an invite to a chat.
    "pastebin.com",
    "paste.ee",
    "hastebin.com",
    "t.me",
)
#: Link shorteners: where the link leads can't be read from the comment.
SHORTENERS = (
    "bit.ly",
    "tinyurl.com",
    "goo.gl",
    "is.gd",
    "v.gd",
    "cutt.ly",
    "t.ly",
    "rb.gy",
    "shorturl.at",
    "tiny.cc",
    "ow.ly",
    "rebrand.ly",
    "s.id",
)
#: The ends of a path a lure delivers: archives, installers and executables.
RISKY_SUFFIXES = (
    ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz",
    ".exe", ".msi", ".scr", ".bat", ".cmd", ".ps1", ".vbs", ".hta", ".dll", ".lnk",
    ".jar", ".apk", ".dmg", ".pkg", ".iso", ".img", ".command", ".appimage", ".deb", ".rpm",
)  # fmt: skip

_URL = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]\"'`]+", re.IGNORECASE)
_LINK_TEXT = re.compile(r"\[([^\]]*)\]\(\s*<?((?:https?://|www\.)[^\s)>]+)", re.IGNORECASE)


def _host(url: str) -> str:
    split = urlsplit(url if "://" in url else "https://" + url)
    return (split.hostname or "").lower().rstrip(".")


def _on(host: str, domains: Sequence[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _risky_name(text: str) -> bool:
    return text.strip().lower().rstrip("/").endswith(RISKY_SUFFIXES)


def _url_reason(url: str) -> str | None:
    host = _host(url)
    if _on(host, FILE_HOSTS):
        return f"a link to the file host {host}"
    if _on(host, SHORTENERS):
        return f"a shortened link ({host})"
    if _risky_name(urlsplit(url if "://" in url else "https://" + url).path):
        return f"a link to an archive or executable on {host}"
    return None


def lure_reason(body: str, association: str, user_type: str) -> str | None:
    """Why a comment is a lure to hide, or ``None``. Only an outside account's comment is judged."""
    if user_type == "Bot" or association not in OUTSIDE:
        return None
    for text, url in _LINK_TEXT.findall(body):
        if _risky_name(text):
            return f"a link named as an archive or executable, leading to {_host(url)}"
    for url in _URL.findall(body):
        reason = _url_reason(url)
        if reason:
            return reason
    return None


Runner = Callable[..., subprocess.CompletedProcess]

_HIDE = (
    "mutation($id: ID!) { minimizeComment(input: {subjectId: $id, classifier: SPAM}) "
    "{ minimizedComment { isMinimized } } }"
)


def _gh(run: Runner, *args: str) -> subprocess.CompletedProcess:
    return run(["gh", *args], capture_output=True, text=True, check=False)


def hide(run: Runner, node_id: str) -> bool:
    """Hide a comment as spam; true only when GitHub answers that it is hidden."""
    done = _gh(run, "api", "graphql", "-f", f"query={_HIDE}", "-f", f"id={node_id}")
    if done.returncode != 0:
        print(f"the hide failed: {done.stderr.strip()}", file=sys.stderr)
        return False
    try:
        minimized = json.loads(done.stdout)["data"]["minimizeComment"]["minimizedComment"]
    except (ValueError, KeyError, TypeError):
        print(f"the hide's answer can't be read: {done.stdout.strip()[:200]}", file=sys.stderr)
        return False
    return bool(minimized and minimized.get("isMinimized"))


def label(run: Runner, repo: str, number: int) -> bool:
    done = _gh(run, "api", f"repos/{repo}/issues/{number}/labels", "-f", f"labels[]={LABEL}")
    if done.returncode != 0:
        print(f"the label failed: {done.stderr.strip()}", file=sys.stderr)
    return done.returncode == 0


def _summary(line: str) -> None:
    print(line)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def judge_event(event: dict, repo: str, run: Runner) -> int:
    comment = event.get("comment")
    thread = event.get("issue") or event.get("pull_request")
    if not isinstance(comment, dict) or not isinstance(thread, dict):
        print("the event carries no comment and issue to judge", file=sys.stderr)
        return 2
    reason = lure_reason(
        comment.get("body") or "",
        comment.get("author_association") or "",
        (comment.get("user") or {}).get("type") or "",
    )
    number = thread["number"]
    if reason is None:
        _summary(f"#{number}: the comment isn't one this hides")
        return 0
    hidden = hide(run, comment["node_id"])
    labelled = label(run, repo, number)
    _summary(
        f"#{number}: an outside account's comment, {reason}: hidden {hidden}, labelled {labelled}"
    )
    return 0 if hidden and labelled else 1


def main(argv: Sequence[str] | None = None, run: Runner = subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--event", type=Path, help="the event payload ($GITHUB_EVENT_PATH)")
    which.add_argument("--hide", metavar="NODE_ID", help="hide this one comment and read it back")
    args = parser.parse_args(argv)
    if args.hide:
        hidden = hide(run, args.hide)
        _summary(f"the named comment: hidden {hidden}")
        return 0 if hidden else 1
    try:
        event = json.loads(args.event.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"the event can't be read: {e}", file=sys.stderr)
        return 2
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not repo:
        print("GITHUB_REPOSITORY isn't set, so the issue can't be labelled", file=sys.stderr)
        return 2
    return judge_event(event, repo, run)


if __name__ == "__main__":
    sys.exit(main())
