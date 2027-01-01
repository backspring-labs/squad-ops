#!/usr/bin/env python3
"""A builder's side of an engineering session: a throwaway machine with a complete SquadOps (SIP-0120 §3.5).

    test_session.py open [--hours N]     a clean machine, and the way in to it
    test_session.py send [COMMIT]        a commit of this checkout's (HEAD), before it is on GitHub
    test_session.py status               who has a session, until when, and what the machine says of itself
    test_session.py reset                a clean machine in the same session. Its end stays when it was
    test_session.py hand-over BUILDER    another builder goes on with this machine as it is
    test_session.py close                the evidence is kept, and the machine is deleted

Everything else happens in the machine, where you have every right:

    ssh -F var/test_session/ssh_config machine
    ssh -F var/test_session/ssh_config machine 'cd squad-ops && git checkout -q COMMIT && python3 scripts/dev/test_copy.py'

It needs a key that the host's administrator has listed, and two settings:

    SQUADOPS_TEST_SESSION_HOST   the account and the host, such as squadops-test@127.0.0.1
    SQUADOPS_TEST_SESSION_KEY    the private key's file

``docs/ops/engineering_sessions.md`` has the whole of it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
FOLDER = REPO / "var" / "test_session"
HOST, KEY = "SQUADOPS_TEST_SESSION_HOST", "SQUADOPS_TEST_SESSION_KEY"
#: The machine's own user, and how its key looks.
USER, MACHINES_KEY = "builder", re.compile(r"ssh-ed25519 [A-Za-z0-9+/=]{1,200}")


def to_host(host: str, key: str) -> list[str]:
    """SSH to the host's side, with this key alone and nothing of ours forwarded."""
    return [
        "ssh", "-F", "none", "-T", "-i", key, "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
        "-o", "ForwardAgent=no", "-o", "StrictHostKeyChecking=accept-new", host,
    ]  # fmt: skip


def write_way_in(folder: Path, host: str, key: str, host_key: str) -> Path:
    """The SSH settings that lead to the machine, through the host's side. The machine's own key was told by the
    host, so it is known from the first connection. It is the one thing in here that somebody else says, and the
    session's account may have been taken over: SSH runs commands that its settings name."""
    if not MACHINES_KEY.fullmatch(host_key):
        raise SystemExit(f"the host's side gave no key of a machine's: {ascii(host_key)[:200]}")
    folder.mkdir(parents=True, exist_ok=True)
    known = folder / "known_hosts"
    known.write_text(f"test-copy {host_key}\n")
    config = folder / "ssh_config"
    config.write_text(
        "Host machine\n"
        "  HostName test-copy\n"
        "  HostKeyAlias test-copy\n"
        f"  User {USER}\n"
        f'  IdentityFile "{key}"\n'
        "  IdentitiesOnly yes\n"
        "  BatchMode yes\n"
        "  ForwardAgent no\n"
        f'  UserKnownHostsFile "{known}"\n'
        f"  ProxyCommand {shlex.join([*to_host(host, key), 'connect'])}\n"
    )
    return config


def ask(host: str, key: str, *words: str, stdin: Any = subprocess.DEVNULL) -> dict[str, Any]:
    """The host's answer to one command."""
    done = subprocess.run(
        [*to_host(host, key), shlex.join(words)], stdin=stdin, stdout=subprocess.PIPE, text=True
    )
    try:
        return json.loads(done.stdout)
    except ValueError:
        return {"refused": f"the host gave no answer (ssh ended with {done.returncode})"}


def git(*words: str) -> str:
    return subprocess.run(
        ["git", *words], cwd=REPO, check=True, capture_output=True, text=True
    ).stdout.strip()


def send(host: str, key: str, commit: str) -> dict[str, Any]:
    """What the machine can't fetch by itself: the commit, less what GitHub has of this checkout's."""
    sha = git("rev-parse", "--verify", f"{commit}^{{commit}}")
    ref = f"refs/test-session/{sha}"
    git("update-ref", ref, sha)
    try:
        on_github = bool(git("branch", "-r", "--contains", sha))
        # A bundle has to hold something, so a commit that is already on GitHub goes with its parent left out.
        known = [f"{sha}^@"] if on_github else ["--remotes=origin"]
        with subprocess.Popen(
            ["git", "bundle", "create", "-q", "-", ref, "--not", *known],
            cwd=REPO,
            stdout=subprocess.PIPE,
        ) as bundle:
            return ask(host, key, "send", sha, stdin=bundle.stdout)
    finally:
        git("update-ref", "-d", ref)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    do = ap.add_subparsers(dest="do", required=True)
    do.add_parser("open").add_argument("--hours", type=float)
    do.add_parser("send").add_argument("commit", nargs="?", default="HEAD")
    do.add_parser("status")
    do.add_parser("reset")
    do.add_parser("hand-over").add_argument("builder")
    do.add_parser("close")
    args = ap.parse_args(argv)
    missing = [name for name in (HOST, KEY) if not os.environ.get(name)]
    if missing:
        print(f"set {' and '.join(missing)}: see --help", file=sys.stderr)
        return 2
    host, key = os.environ[HOST], str(Path(os.environ[KEY]).expanduser().resolve())

    if args.do == "send":
        said = send(host, key, args.commit)
    elif args.do == "open":
        said = ask(host, key, "open", *([f"{args.hours:g}"] if args.hours is not None else []))
    elif args.do == "hand-over":
        said = ask(host, key, "hand-over", args.builder)
    else:
        said = ask(host, key, args.do)
    if "host_key" in said:
        config = write_way_in(FOLDER, host, key, said.pop("host_key"))
        said["way_in"] = f"ssh -F {shlex.quote(str(config))} machine"
    print(json.dumps(said, indent=2))
    return 1 if "refused" in said else 0


if __name__ == "__main__":
    sys.exit(main())
