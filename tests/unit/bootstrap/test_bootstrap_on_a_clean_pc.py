"""``bootstrap.sh dev-pc`` on a clean Ubuntu (#3707).

What bug would this catch? The one-command setup stopping halfway, or going on after a step that
failed. On a clean Ubuntu 24.04 it took Compose for installed because docker was, went on after
Ollama's installer had stopped, and couldn't find the pyenv it had just installed.

Run, not read: the real ``bootstrap.sh``, with its profile and its libraries, in a copy of the tree.
The machine is a stand-in whose tools refuse the way the real ones did, and the only programs it
starts with are the ones Ubuntu has.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
#: What a clean Ubuntu has, and all this machine has of the one the test runs on.
BASE = (
    "awk basename bash cat chmod cp cut dirname env grep head install ls mkdir mv rm sed sh sort "
    "tail tee touch tr true uname"
).split()

#: Ubuntu's archive. ``docker.io`` brings docker without Compose, which is another package, and
#: ``docker-compose-plugin`` isn't there: that is the name Docker's own archive uses.
APT_GET = """#!/bin/sh
echo "apt-get $*" >> "$MACHINE/log"
[ "$1" = install ] || exit 0
for package; do :; done
[ "$package" != "$BROKEN" ] || { echo "E: $package can't be fetched" >&2; exit 100; }
grep -qx "$package" "$MACHINE/archive" || { echo "E: Unable to locate package $package" >&2; exit 100; }
echo "$package" >> "$MACHINE/installed"
[ "$package" != docker.io ] || cp "$MACHINE/tools/docker" "$MACHINE/bin/docker"
"""
APT_CACHE = '#!/bin/sh\ngrep -qx "$2" "$MACHINE/archive" || exit 100\n'
DPKG = '#!/bin/sh\ngrep -qx "$2" "$MACHINE/installed" && echo "ii  $2" || exit 1\n'
DOCKER = """#!/bin/sh
[ "$1" = compose ] || exit 0
grep -q "^docker-compose-" "$MACHINE/installed" && exit 0
echo "docker: 'compose' is not a docker command." >&2
exit 1
"""
#: The two installers that come from the network, each with the refusal it is known for.
CURL = """#!/bin/sh
for url; do :; done
echo "curl $url" >> "$MACHINE/log"
[ "$url" != "$BROKEN" ] || exit 22
case "$url" in
*ollama*) cat <<'SCRIPT'
grep -qx zstd "$MACHINE/installed" || { echo "ERROR: This version requires zstd for extraction." >&2; exit 1; }
printf '#!/bin/sh\\n' > "$MACHINE/bin/ollama"; chmod +x "$MACHINE/bin/ollama"
touch "$MACHINE/systemd/ollama.service"
SCRIPT
;;
*pyenv*) cat <<'SCRIPT'
[ ! -d "$HOME/.pyenv" ] || { echo "Kindly remove the '$HOME/.pyenv' directory first." >&2; exit 1; }
mkdir -p "$HOME/.pyenv/bin" "$HOME/.pyenv/shims"
cp "$MACHINE/tools/pyenv" "$HOME/.pyenv/bin/pyenv"
SCRIPT
;;
esac
"""
#: Its questions change nothing, so they aren't logged. Docker is on once it is installed.
SYSTEMCTL = """#!/bin/sh
case "$1" in is-*) grep -qx docker.io "$MACHINE/installed"; exit ;; esac
echo "systemctl $*" >> "$MACHINE/log"
[ "systemctl $*" != "$BROKEN" ] || { echo "Failed to restart ollama.service" >&2; exit 1; }
"""
PYENV = """#!/bin/sh
echo "pyenv $*" >> "$MACHINE/log"
case "$1" in
versions) ls "$PYENV_ROOT/shims" | grep -q . && echo 3.12.9 ;;
install)
    grep -qx build-essential "$MACHINE/installed" || { echo "configure: error: no acceptable C compiler found" >&2; exit 1; }
    cp "$MACHINE/tools/python3.12" "$PYENV_ROOT/shims/python3.12" ;;
esac
"""
PYTHON = """#!/bin/sh
echo "python3.12 $*" >> "$MACHINE/log"
mkdir -p .venv/bin && cp "$MACHINE/tools/pip" .venv/bin/pip && cp "$MACHINE/tools/venv-python" .venv/bin/python
"""
PIP = """#!/bin/sh
echo "pip $*" >> "$MACHINE/log"
case "$*" in *"$BROKEN"*) echo "ERROR: no matching distribution" >&2; exit 1 ;; esac
"""
VENV_PYTHON = '#!/bin/sh\n[ "$1" = -c ] || echo "python $*" >> "$MACHINE/log"\n'
#: The machine's own python3, which reads and writes the credentials: it asks docker about the deploy.
OWN_PYTHON = """#!/bin/sh
[ "$1" != -c ] || exit 0
command -v docker > /dev/null || { echo "FileNotFoundError: No such file or directory: 'docker'" >&2; exit 1; }
[ "$BROKEN" != credentials ] || exit 1
echo "POSTGRES_PASSWORD: generated into .env"
"""
#: Ubuntu 22.04's, which is 3.10.
OLD_PYTHON = """#!/bin/sh
echo "ImportError: cannot import name 'UTC' from 'datetime'" >&2
exit 1
"""


def _program(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


class CleanPC:
    """A clean Ubuntu with a checkout on it."""

    def __init__(self, root: Path) -> None:
        self.root, self.home, self.checkout = root, root / "home", root / "squad-ops"
        self.units = root / "systemd"
        checkout_scripts = self.checkout / "scripts/dev"
        for folder in (self.home, root / "bin", root / "tools", self.units, checkout_scripts):
            folder.mkdir(parents=True)
        shutil.copytree(REPO / "scripts/bootstrap", self.checkout / "scripts/bootstrap")
        shutil.copytree(REPO / "scripts/dev/ops", self.checkout / "scripts/dev/ops")
        shutil.copy(REPO / ".env.example", self.checkout / ".env.example")
        # The machine's own systemd, and never the one the test runs on: the Ollama step writes there.
        ollama = self.checkout / "scripts/bootstrap/lib/ollama_setup.sh"
        assert "/etc/systemd/system" in ollama.read_text()
        ollama.write_text(ollama.read_text().replace("/etc/systemd/system", str(self.units)))
        for name in BASE:
            (root / "bin" / name).symlink_to(shutil.which(name))
        _program(root / "bin/sudo", '#!/bin/sh\n[ "$1" != -n ] || shift\nexec "$@"\n')
        _program(root / "bin/apt-get", APT_GET)
        _program(root / "bin/apt-cache", APT_CACHE)
        _program(root / "bin/dpkg", DPKG)
        _program(root / "bin/curl", CURL)
        _program(root / "bin/systemctl", SYSTEMCTL)
        _program(root / "bin/python3", OWN_PYTHON)
        _program(root / "bin/groups", "#!/bin/sh\necho dev\n")
        _program(root / "bin/id", '#!/bin/sh\n[ "$1" = -u ] && echo 1000 || echo dev\n')
        for name, text in {
            "docker": DOCKER,
            "pyenv": PYENV,
            "python3.12": PYTHON,
            "pip": PIP,
            "venv-python": VENV_PYTHON,
        }.items():
            _program(root / "tools" / name, text)
        (root / "installed").touch()
        (root / "log").touch()
        self.archive(
            "docker.io docker-compose-v2 git curl zstd build-essential libbz2-dev libffi-dev "
            "liblzma-dev libncurses-dev libreadline-dev libsqlite3-dev libssl-dev xz-utils zlib1g-dev"
        )

    def archive(self, packages: str) -> None:
        (self.root / "archive").write_text("\n".join(packages.split()) + "\n")

    def bootstrap(
        self,
        *options: str,
        broken: str = "nothing",
        skip: tuple = ("--skip-docker", "--skip-models"),
    ) -> subprocess.CompletedProcess:
        command = [self.checkout / "scripts/bootstrap/bootstrap.sh", "dev-pc", "--yes", *options]
        env = {
            "PATH": str(self.root / "bin"),
            "HOME": str(self.home),
            "USER": "dev",
            "MACHINE": str(self.root),
            "BROKEN": broken,
        }
        return subprocess.run(
            [shutil.which("bash"), *map(str, command), *skip],
            capture_output=True,
            text=True,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=60,
        )

    def installed(self) -> list[str]:
        return (self.root / "installed").read_text().split()

    def log(self, start: str = "") -> list[str]:
        return [x for x in (self.root / "log").read_text().splitlines() if x.startswith(start)]


@pytest.fixture
def pc(tmp_path) -> CleanPC:
    return CleanPC(tmp_path)


def test_a_clean_machine_ends_with_the_project_installed(pc):
    """Bug caught: any of the four steps that stopped or were skipped on a clean Ubuntu 24.04."""
    done = pc.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert "docker-compose-v2" in pc.installed()
    assert os.access(pc.root / "bin/ollama", os.X_OK)
    assert "OLLAMA_HOST=0.0.0.0" in (pc.units / "ollama.service.d/override.conf").read_text()
    assert pc.log("pip ") == [
        "pip install -e .",
        "pip install -r tests/requirements.txt -c ci-constraints.txt",
    ]
    assert pc.log("python ") == ["python -m squadops.cli.main doctor dev-pc"]


@pytest.mark.parametrize(
    ("broken", "named", "never_ran"),
    [
        ("docker-compose-v2", "Docker Compose", "curl "),
        ("zstd", "zstd", "curl "),
        ("https://ollama.com/install.sh", "Ollama", "pyenv "),
        ("systemctl restart ollama", "Ollama's address for the containers", "pyenv "),
        ("libssl-dev", "libssl-dev, for building Python", "pyenv "),
        ("https://pyenv.run", "pyenv could not be installed", "pyenv "),
        ("install -e .", "The Python packages", "python "),
        ("tests/requirements.txt", "The Python packages", "python "),
        ("credentials", ".env and the deploy's credentials", "python "),
    ],
)
def test_a_step_that_fails_is_named_and_nothing_after_it_runs(pc, broken, named, never_ran):
    """Bug caught: a failed step the bootstrap goes on from, ending in "Bootstrap complete". bash
    ignores ``set -e`` in the whole profile, so nothing but the step's own answer can stop it."""
    done = pc.bootstrap(broken=broken)

    assert done.returncode == 1, done.stdout + done.stderr
    assert named in done.stderr.strip().splitlines()[-1]
    assert pc.log(never_ran) == []
    assert "Bootstrap complete" not in done.stdout


def test_compose_comes_from_dockers_own_archive_where_the_machine_uses_it(pc):
    """Bug caught: Ubuntu's package put over Docker's. The two own the same file."""
    pc.archive((pc.root / "archive").read_text() + " docker-compose-plugin")

    done = pc.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert [p for p in pc.installed() if "compose" in p] == ["docker-compose-plugin"]


def test_a_second_run_uses_the_pyenv_the_first_one_installed(pc):
    """Bug caught: a second run from a shell that doesn't have ~/.pyenv on PATH, where pyenv's
    installer refuses the directory it finds. The first run ends with that shell still open."""
    assert pc.bootstrap(broken="tests/requirements.txt").returncode == 1

    done = pc.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert pc.log("curl https://pyenv.run") == ["curl https://pyenv.run"]
    assert pc.log("pyenv install") == ["pyenv install 3.12"]


@pytest.mark.parametrize(
    ("own_python", "has_docker"),
    [(OWN_PYTHON, False), (OLD_PYTHON, False), (None, False), (OLD_PYTHON, True)],
    ids=["no docker", "nor a new python3", "nor any python3", "docker and an old python3"],
)
def test_a_dry_run_reaches_the_end_and_changes_nothing(pc, own_python, has_docker):
    """Bug caught: a dry run that hands its own printed line to bash to run, or that stops because
    a tool it only said it would install isn't there. A clean machine has no docker, and its own
    python3 is older than the project's or isn't there."""
    (pc.root / "bin/python3").unlink()
    if own_python:
        _program(pc.root / "bin/python3", own_python)
    if has_docker:
        _program(pc.root / "bin/docker", DOCKER)

    done = pc.bootstrap("--dry-run", skip=())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Bootstrap complete" in done.stdout
    for step in (
        "write the deploy's credentials",
        "docker compose up -d",
        "ollama pull each model",
    ):
        assert f"[dry-run] {step}" in done.stdout
    assert "ensure_test_database.sh" in done.stdout
    assert done.stderr == ""
    assert (pc.installed(), pc.log(), list(pc.home.iterdir())) == ([], [], [])


def test_a_dry_run_lists_the_credentials_where_the_machine_can_read_them(pc):
    """Bug caught: a dry run that never lists them, on the machines that have what it needs."""
    _program(pc.root / "bin/docker", DOCKER)

    done = pc.bootstrap("--dry-run")

    assert done.returncode == 0, done.stdout + done.stderr
    assert "POSTGRES_PASSWORD: generated into .env" in done.stdout


def test_a_dry_run_stops_where_the_credentials_step_fails(pc):
    """Bug caught: a real refusal of that step read as a machine that isn't set up yet."""
    _program(pc.root / "bin/docker", DOCKER)

    done = pc.bootstrap("--dry-run", broken="credentials")

    assert done.returncode == 1, done.stdout + done.stderr
    assert ".env and the deploy's credentials" in done.stderr.strip().splitlines()[-1]
