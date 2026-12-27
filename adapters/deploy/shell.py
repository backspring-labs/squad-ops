"""Running a host's programs for the deploy service (SIP-0119 §3.5).

- **No program is given a secret as an argument** (#3770). Every account on the box can read those.
  What holds one goes in on standard input.
- **What a program printed is shown with the deploy's secrets taken out,** wherever it goes.
- **A record's own scripts are marked in their environment,** which their children inherit. So what a
  step left running is found by the mark, after this service restarted too.
- **A program makes files that others can read,** as in a person's shell. The service's own are its
  account's alone, by its unit, and a program inherits that. A checkout made so is copied into images
  and mounted into containers whose own account can't read it, and its contents still match the commit.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import IO

from squadops.deploy.readings import ScriptEnd
from squadops.ports.deploy import DeployHostError

#: The variable that marks a record's processes.
RECORD_MARK = "SQUADOPS_DEPLOY_RECORD"

#: What a program needs of this process's environment, and no more: the service's own settings, and
#: an activated virtual environment, are not the revision's scripts' to see.
_PASSED_ON = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "TZ", "XDG_RUNTIME_DIR")

#: What a program's new files are kept from: being written by others. A script that writes a secret
#: narrows its own file.
_UMASK = 0o022

_TAIL_LINES = 20
_GONE_WITHIN_S = 20.0


class Shell:
    def __init__(self, secrets: Callable[[], Collection[str]], *, proc: Path = Path("/proc")):
        self._secrets = secrets
        self._proc = proc

    def shown(self, text: str) -> str:
        """The text with each of the deploy's secrets taken out."""
        for secret in sorted(self._secrets(), key=len, reverse=True):
            text = text.replace(secret, "(not shown)")
        return text

    def environment(self, more: Mapping[str, str] | None = None) -> dict[str, str]:
        return {k: os.environ[k] for k in _PASSED_ON if k in os.environ} | dict(more or {})

    def run(
        self,
        args: Sequence[str],
        *,
        what: str,
        cwd: Path | None = None,
        stdin: str | None = None,
        source: IO[bytes] | None = None,
        into: IO[bytes] | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = 120,
        ok: Collection[int] = (0,),
    ) -> subprocess.CompletedProcess[bytes]:
        """Run one program to its end. Any exit but those in ``ok`` raises, saying ``what`` failed."""
        try:
            done = subprocess.run(
                list(args),
                cwd=cwd,
                input=stdin.encode() if stdin is not None else None,
                stdin=source
                if source is not None
                else (subprocess.DEVNULL if stdin is None else None),
                stdout=into if into is not None else subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.environment(env),
                umask=_UMASK,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise DeployHostError(f"{what}: no answer within {timeout:.0f} s") from None
        except OSError as failure:
            raise DeployHostError(f"{what}: {failure.strerror}") from failure
        if done.returncode not in ok:
            raise DeployHostError(f"{what}: exit {done.returncode}: {self.last_line(done.stderr)}")
        return done

    def read(self, args: Sequence[str], *, what: str, **more) -> str:
        return self.run(args, what=what, **more).stdout.decode(errors="replace")

    def last_line(self, output: bytes) -> str:
        lines = [x for x in output.decode(errors="replace").splitlines() if x.strip()]
        return self.shown(lines[-1].strip()) if lines else "it said nothing"

    def script(
        self,
        record_id: str,
        args: Sequence[str],
        *,
        cwd: Path,
        log: Path,
        env: Mapping[str, str] | None = None,
    ) -> ScriptEnd:
        """Run one of the revision's own scripts, for as long as it takes. Nothing here ends it: a
        step past its bound reads overdue, and a rollback ends it."""
        log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "wb") as out:
            try:
                code = subprocess.run(
                    list(args),
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    env=self.environment({**(env or {}), RECORD_MARK: record_id}),
                    umask=_UMASK,
                    start_new_session=True,
                    check=False,
                ).returncode
            except OSError as failure:
                raise DeployHostError(f"{args[0]}: {failure.strerror}") from failure
        lines = log.read_text(errors="replace").splitlines()
        tail = tuple(self.shown(x)[:300] for x in lines if x.strip())[-_TAIL_LINES:]
        return ScriptEnd(code=code, tail=tail, log=str(log))

    def marked(self, record_id: str) -> dict[int, str]:
        """The processes of a record's scripts, by id, with each one's name."""
        mark = f"{RECORD_MARK}={record_id}".encode()
        found = {}
        for entry in self._proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if mark in (entry / "environ").read_bytes().split(b"\0"):
                    found[int(entry.name)] = (entry / "comm").read_text().strip()
            except (OSError, ValueError):
                continue  # it ended meanwhile, or it is another account's
        return found

    def end_marked(self, record_id: str) -> None:
        for how, wait_s in ((signal.SIGTERM, _GONE_WITHIN_S), (signal.SIGKILL, 5.0)):
            for pid in self.marked(record_id):
                try:
                    os.kill(pid, how)
                except ProcessLookupError:
                    continue
            until = time.monotonic() + wait_s
            while self.marked(record_id) and time.monotonic() < until:
                time.sleep(0.2)
