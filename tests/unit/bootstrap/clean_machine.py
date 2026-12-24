"""A clean machine with a checkout on it, for running the real ``bootstrap.sh`` against (#3707).

A stand-in. The only programs it starts with are the ones its operating system has, linked from
the machine the test runs on. A test file adds its own platform's tools, each answering the way
the real one does, and a tool writes what it was asked to do to the machine's log. The checkout
holds the bootstrap's scripts as they ship, copied.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
#: What a clean Ubuntu and a clean macOS both have, and all the stand-in has of the machine the
#: test runs on.
BASE = (
    "awk basename bash cat chmod cp cut dirname env grep head install ls mkdir mktemp mv rm sed sh "
    "sort tail tee touch tr true uname wc"
).split()

#: What https://pyenv.run answers: pyenv's installer, which refuses a directory that is already
#: there. It puts pyenv under the user's home and leaves PATH to their next shell.
PYENV_INSTALLER = """\
[ ! -d "$HOME/.pyenv" ] || { echo "Kindly remove the '$HOME/.pyenv' directory first." >&2; exit 1; }
mkdir -p "$HOME/.pyenv/bin" "$HOME/.pyenv/shims"
cp "$MACHINE/tools/pyenv" "$HOME/.pyenv/bin/pyenv"
"""
#: The Python pyenv built. All the bootstrap asks of it is the virtual environment.
PYTHON = """#!/bin/sh
echo "python3.12 $*" >> "$MACHINE/log"
case "$*" in *"$BROKEN"*) echo "Error: [Errno 13] Permission denied: '.venv'" >&2; exit 1 ;; esac
mkdir -p .venv/bin && cp "$MACHINE/tools/pip" .venv/bin/pip && cp "$MACHINE/tools/venv-python" .venv/bin/python
"""
PIP = """#!/bin/sh
echo "pip $*" >> "$MACHINE/log"
case "$*" in *"$BROKEN"*) echo "ERROR: no matching distribution" >&2; exit 1 ;; esac
"""
#: The virtual environment's Python. ``-c`` is the bootstrap asking whether squadops imports. A
#: script it runs prints what the machine holds for it (``CleanMachine.prints``).
VENV_PYTHON = """#!/bin/sh
[ "$1" = -c ] || echo "python $*" >> "$MACHINE/log"
script=${1##*/}
[ "$script" != "$BROKEN" ] || { echo "ModuleNotFoundError: No module named 'yaml'" >&2; exit 1; }
[ ! -f "$MACHINE/prints/$script" ] || cat "$MACHINE/prints/$script"
"""
#: A python3 new enough for the script that reads and writes the credentials: Ubuntu 24.04's own,
#: and the one pyenv builds. The script asks docker about the deploy.
NEW_PYTHON = """#!/bin/sh
[ "$1" != -c ] || exit 0
command -v docker > /dev/null || { echo "FileNotFoundError: No such file or directory: 'docker'" >&2; exit 1; }
[ "$BROKEN" != credentials ] || exit 1
echo "POSTGRES_PASSWORD: generated into .env"
"""
#: One that is too old for it: Ubuntu 22.04's is 3.10, and macOS's own is 3.9.
OLD_PYTHON = """#!/bin/sh
echo "ImportError: cannot import name 'UTC' from 'datetime'" >&2
exit 1
"""


def program(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


class CleanMachine:
    """A clean machine with a checkout on it. ``PROFILE`` names the bootstrap profile it runs
    when ``bootstrap`` isn't given one."""

    PROFILE = ""

    def __init__(self, root: Path) -> None:
        self.root, self.home, self.checkout = root, root / "home", root / "squad-ops"
        #: The directories the shell that runs the bootstrap searches.
        self.path = [root / "bin"]
        folders = ("home", "bin", "tools", "prints", "squad-ops/scripts/dev")
        for folder in folders:
            (root / folder).mkdir(parents=True)
        shutil.copytree(REPO / "scripts/bootstrap", self.checkout / "scripts/bootstrap")
        shutil.copytree(REPO / "scripts/dev/ops", self.checkout / "scripts/dev/ops")
        shutil.copy(REPO / ".env.example", self.checkout / ".env.example")
        for name in BASE:
            (root / "bin" / name).symlink_to(shutil.which(name))
        for name, text in {"python3.12": PYTHON, "pip": PIP, "venv-python": VENV_PYTHON}.items():
            program(root / "tools" / name, text)
        (root / "log").touch()

    def prints(self, script: str, text: str) -> None:
        """What the virtual environment's Python prints when it runs ``script``."""
        (self.root / "prints" / script).write_text(text)

    def bootstrap(
        self,
        *options: str,
        profile: str | None = None,
        broken: str = "nothing",
        skip: tuple = ("--skip-docker", "--skip-models"),
        yes: bool = True,
        umask: int = -1,
    ) -> subprocess.CompletedProcess:
        """Run the checkout's ``bootstrap.sh`` on this machine. ``broken`` is refused by the tool
        that would fetch or run it. Without ``yes`` nobody is there to answer a question. ``umask``
        is the shell's that runs it, and the test's own when none is given."""
        script = self.checkout / "scripts/bootstrap/bootstrap.sh"
        command = [script, profile or self.PROFILE, *options]
        env = {
            "PATH": ":".join(map(str, self.path)),
            "HOME": str(self.home),
            "USER": "dev",
            "MACHINE": str(self.root),
            "BROKEN": broken,
        }
        return subprocess.run(
            [shutil.which("bash"), *map(str, command), *(["--yes"] if yes else []), *skip],
            capture_output=True,
            text=True,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=60,
            umask=umask,
        )

    def log(self, start: str = "") -> list[str]:
        return [x for x in (self.root / "log").read_text().splitlines() if x.startswith(start)]
