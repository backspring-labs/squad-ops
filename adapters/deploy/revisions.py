"""Reading revisions of SquadOps from git, for the deploy service (SIP-0119 §3.5, §3.6)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

from adapters.deploy.shell import Shell
from squadops.deploy.readings import Tree
from squadops.deploy.rules import MigrationKind, declared_kind
from squadops.ports.deploy import DeployHostError

_MAIN = "refs/remotes/origin/main"
#: The branch a batch of changes is run on before the owner takes it into main (SIP-0119 §6.7).
#: It may be absent between two batches.
_NEXT = "refs/remotes/origin/next"
_MIGRATIONS = "infra/migrations"
_CHECKS = "scripts/dev/loaded_checks.yaml"
_CHECKS_DIRECTORY = "scripts/dev/loaded_checks.d"


class Revisions:
    """The service's own clone, which only its own reads touch, and the deploy's directory."""

    def __init__(self, shell: Shell, *, clone: Path, deploy: Path) -> None:
        self._shell, self._clone, self._deploy = shell, clone, deploy

    def _git(
        self,
        where: Path,
        *args: str,
        ok: Sequence[int] = (0,),
        timeout: float = 120,
        stdin: str | None = None,
    ):
        # No hook of either directory runs, and nothing asks for a password.
        return self._shell.run(
            ["git", "-C", str(where), "-c", "core.hooksPath=/dev/null", *args],
            what=f"git {args[0]}",
            env={"GIT_TERMINAL_PROMPT": "0"},
            ok=ok,
            timeout=timeout,
            stdin=stdin,
        )

    def _read(self, *args: str) -> str:
        return self._git(self._clone, *args).stdout.decode(errors="replace")

    def _fetch(self, where: Path) -> None:
        # The pattern makes `next` one that may be absent, and `--prune` drops it when it has gone.
        self._git(
            where,
            *("fetch", "--quiet", "--prune", "origin"),
            *(f"+refs/heads/main:{_MAIN}", f"+refs/heads/next*:{_NEXT}*"),
        )

    def _branches(self) -> list[str]:
        # git takes a name for whatever is under it too: `next/idea` isn't next.
        listed = self._read("for-each-ref", "--format=%(refname)", _MAIN, _NEXT)
        return [name for name in listed.splitlines() if name in (_MAIN, _NEXT)]

    # The clone.

    def on_main_or_next(self, revision: str) -> bool:
        self._fetch(self._clone)
        return any(
            self._git(
                self._clone, "merge-base", "--is-ancestor", revision, branch, ok=(0, 1, 128)
            ).returncode
            == 0
            for branch in self._branches()
        )

    def published_in(self, value: str) -> str | None:
        """A file of main, or of next, that holds this text, or ``None``. It goes in on git's input:
        any account on the box can read an argument."""
        done = self._git(
            self._clone,
            *("grep", "-F", "-l", "-z", "-f", "-", *self._branches(), "--"),
            ok=(0, 1),
            stdin=f"{value}\n",
        )
        first = done.stdout.decode(errors="replace").split("\0")[0]
        return first.partition(":")[2] or None

    def full_commit(self, label: str) -> str | None:
        done = self._git(
            self._clone,
            *("rev-parse", "--verify", "--quiet", "--end-of-options", f"{label}^{{commit}}"),
            ok=(0, 1, 128),
        )
        return done.stdout.decode().strip() or None

    def file(self, revision: str, path: str) -> str:
        return self._read("show", f"{revision}:{path}")

    def _names(self, revision: str, directory: str) -> list[str]:
        listed = self._read("ls-tree", "--name-only", revision, f"{directory}/")
        return listed.splitlines()

    def blobs(self, revision: str, paths: Sequence[str]) -> dict[str, str]:
        """Each file under these paths at the commit, with git's id of its content."""
        found = {}
        for entry in self._read("ls-tree", "-r", "-z", revision, "--", *paths).split("\0"):
            if entry:
                about, path = entry.split("\t", 1)
                found[path] = about.split()[2]
        return found

    def archive(self, revision: str, into: Path) -> None:
        """The commit's files and nothing else, as an archive."""
        self._git(self._clone, "archive", "--format=tar", f"--output={into}", revision)

    def checks(self, revision: str) -> list[dict]:
        """The revision's loaded checks, as its own reader puts them together."""
        files = [_CHECKS]
        files += [n for n in self._names(revision, _CHECKS_DIRECTORY) if n.endswith(".yaml")]
        return [row for f in files for row in yaml.safe_load(self.file(revision, f))["checks"]]

    def check_rows(self, revision: str) -> Mapping[str, str]:
        return {
            str(row["id"]): hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
            for row in self.checks(revision)
        }

    def migration_kinds(self, revision: str) -> Mapping[str, MigrationKind]:
        names = [n for n in self._names(revision, _MIGRATIONS) if n.endswith(".sql")]
        if not names:
            raise DeployHostError(f"{revision[:9]} holds no migration")
        # Only the files that hold such a line are opened: the rest are undeclared.
        said = self._git(
            self._clone,
            "grep",
            "-l",
            "-E",
            "^-- rollback: ",
            revision,
            "--",
            _MIGRATIONS,
            ok=(0, 1),
        )
        declaring = {x.split(":", 1)[1] for x in said.stdout.decode().splitlines()}
        return {
            Path(n).name: declared_kind(self.file(revision, n))
            if n in declaring
            else MigrationKind.UNDECLARED
            for n in names
        }

    def squad_models(self, revision: str, profile: str) -> set[str]:
        """The models the box's squad runs on at this revision."""
        path = f"config/profiles/bootstrap/{profile}.yaml"
        squad = yaml.safe_load(self.file(revision, path)).get("squad_profile")
        listed = yaml.safe_load(self.file(revision, "config/squad-profiles.yaml"))["profiles"]
        for entry in listed:
            if entry["profile_id"] == squad:
                return {a["model"] for a in entry["agents"] if a.get("enabled") and a.get("model")}
        raise DeployHostError(f"{path} names the squad {squad!r}, which that revision doesn't have")

    # The deploy's directory.

    def tree(self) -> Tree:
        head = self._git(self._deploy, "rev-parse", "HEAD").stdout.decode().strip()
        status = self._git(self._deploy, "status", "--porcelain", "-z").stdout.decode()
        return Tree(head=head, changes=tuple(x[3:] for x in status.split("\0") if x))

    def move_tree(self, revision: str) -> None:
        self._fetch(self._deploy)
        self._git(self._deploy, "checkout", "--quiet", "--detach", revision)
        now = self.tree()
        if now.head != revision or now.changes:
            raise DeployHostError(f"the deploy's directory is at {now.head[:9]} after the checkout")
