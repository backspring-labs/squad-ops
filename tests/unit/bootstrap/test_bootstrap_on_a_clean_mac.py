"""``bootstrap.sh dev-mac`` on a Mac (#3707).

What bug would this catch? The one-command setup going on after a step that failed and ending in
"Bootstrap complete", stopping on a Mac that already has what a step installs, or a dry run that
runs an installer.

Run, not read: the real ``bootstrap.sh``, with its profile and its libraries, in a copy of the tree.
The Mac is a stand-in whose tools answer the way the real ones do. Each answer was read on a Mac
with Apple silicon and Homebrew 7.0.7 on 2026-12-23:

- Homebrew installs under ``/opt/homebrew`` (its ``docs/Installation.md``), which ``/etc/paths``
  doesn't list, so the shell that ran its installer can't find ``brew``. The installer wasn't run.
- ``brew list --cask docker`` exits 1 where Docker Desktop was installed by hand, and ``brew
  install --cask`` refuses an app that is already at its destination
  (``Library/Homebrew/cask/artifact/moved.rb``).
- The Docker Desktop cask links ``docker`` into ``/usr/local/bin``, which a stock shell searches.
- macOS's own ``python3`` is 3.9.6, and ``deploy_credentials.py`` stops at its imports under it.
- Homebrew's pyenv is on PATH in a shell that never ran ``pyenv init``, and the ``python3.12`` it
  built isn't: that is under ``~/.pyenv/shims``.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.unit.bootstrap.clean_machine import (
    NEW_PYTHON,
    OLD_PYTHON,
    PYENV_INSTALLER,
    CleanMachine,
    program,
)

HOMEBREW_INSTALLER = "https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
#: A tool that answers whatever it is asked.
TOOL = "#!/bin/sh\n"
#: Docker Desktop's docker, running: a service is up as soon as it is asked for.
DOCKER = '#!/bin/sh\ncase "$*" in "compose ps --services"*) echo postgres ;; esac\n'
#: Ollama with no model yet. A pull is the only thing that changes the machine.
OLLAMA = """#!/bin/sh
[ "$1" = pull ] || exit 0
echo "ollama $*" >> "$MACHINE/log"
[ "$2" != "$BROKEN" ] || { echo "Error: pull model manifest: file does not exist" >&2; exit 1; }
"""
#: Homebrew. ``list`` knows only what brew installed itself. A cask's app goes to /Applications,
#: where one that is already there is refused, and its ``docker`` goes where a stock shell looks.
#: A formula's program goes under Homebrew's own directory.
BREW = """#!/bin/sh
echo "brew $*" >> "$MACHINE/log"
for name; do :; done
case "$1" in
list) grep -qx "$name" "$MACHINE/brewed" ;;
install)
    [ "$name" != "$BROKEN" ] || { echo "Error: $name: the download failed" >&2; exit 1; }
    if [ "$2" = --cask ]; then
        [ ! -e "$MACHINE/Applications/Docker.app" ] || {
            echo "Error: It seems there is already an App at '/Applications/Docker.app'." >&2; exit 1; }
        mkdir -p "$MACHINE/Applications/Docker.app"
        cp "$MACHINE/tools/docker" "$MACHINE/bin/docker"
    else
        cp "$MACHINE/tools/$name" "$MACHINE/opt/homebrew/bin/$name"
    fi
    echo "$name" >> "$MACHINE/brewed" ;;
esac
"""
#: The two installers that come from the network. Homebrew's can fail at a late step, with brew
#: already in place, and it says which. A download can also come back empty.
CURL = (
    """#!/bin/sh
for url; do :; done
echo "curl $url" >> "$MACHINE/log"
[ "$url" != "$BROKEN" ] || exit 22
[ "$BROKEN" != "an empty answer" ] || exit 0
case "$url" in
*Homebrew*) cat <<'SCRIPT'
mkdir -p "$MACHINE/opt/homebrew/bin"
cp "$MACHINE/tools/brew" "$MACHINE/opt/homebrew/bin/brew"
[ "$BROKEN" != "brew update" ] || { echo "Failed during: brew update --force --quiet" >&2; exit 1; }
SCRIPT
;;
*pyenv*) cat <<'SCRIPT'
"""
    + PYENV_INSTALLER
    + """SCRIPT
;;
esac
"""
)
#: pyenv, which gives the Python it builds two names, ``python3.12`` and ``python3``, under its
#: shims. They are in the user's home wherever pyenv itself was installed.
PYENV = """#!/bin/sh
echo "pyenv $*" >> "$MACHINE/log"
[ "pyenv $*" != "$BROKEN" ] || { echo "pyenv: version '3.12' is not installed" >&2; exit 1; }
shims=${PYENV_ROOT:-$HOME/.pyenv}/shims
case "$1" in
versions) ls "$shims" 2> /dev/null | grep -q . && echo 3.12.9 ;;
install)
    mkdir -p "$shims"
    cp "$MACHINE/tools/python3.12" "$MACHINE/tools/python3" "$shims" ;;
esac
"""


class Mac(CleanMachine):
    """A Mac with a checkout on it, and nothing else that the bootstrap installs."""

    PROFILE = "dev-mac"

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.homebrew = root / "opt/homebrew/bin"
        # Homebrew's directories are the stand-in's own, and never those of the machine the test
        # runs on: a Mac that runs this test has a real brew in one of them.
        for script in (self.checkout / "scripts").rglob("*.sh"):
            text = script.read_text()
            for real in ("/opt/homebrew", "/usr/local"):
                text = text.replace(real, f"{root}{real}")
            script.write_text(text)
        program(root / "bin/curl", CURL)
        # macOS's own python3 is 3.9. The one pyenv builds takes its place on PATH.
        program(root / "bin/python3", OLD_PYTHON)
        for name, text in {
            "brew": BREW,
            "docker": DOCKER,
            "ollama": OLLAMA,
            "git": TOOL,
            "pyenv": PYENV,
            "python3": NEW_PYTHON,
        }.items():
            program(root / "tools" / name, text)
        (root / "brewed").touch()

    def with_homebrew(self) -> Mac:
        """Homebrew was installed some time ago, and the shell finds it."""
        self.homebrew.mkdir(parents=True)
        program(self.homebrew / "brew", BREW)
        self.path.append(self.homebrew)
        return self

    def with_homebrews_pyenv(self, built: bool) -> Mac:
        """``brew install pyenv`` some time ago, in a shell that never ran ``pyenv init``.
        ``built`` says whether that pyenv has built the project's Python yet."""
        program(self.homebrew / "pyenv", PYENV)
        if built:
            shims = self.home / ".pyenv/shims"
            shims.mkdir(parents=True)
            for name in ("python3.12", "python3"):
                shutil.copy(self.root / "tools" / name, shims / name)
        return self

    def with_docker_desktop_by_hand(self) -> Mac:
        """Docker Desktop was downloaded, dragged to /Applications and started once."""
        (self.root / "Applications/Docker.app").mkdir(parents=True)
        program(self.root / "bin/docker", DOCKER)
        return self

    def brewed(self) -> list[str]:
        return (self.root / "brewed").read_text().split()


@pytest.fixture
def mac(tmp_path) -> Mac:
    return Mac(tmp_path)


def test_a_clean_mac_ends_with_the_project_installed(mac):
    """Bug caught: a Homebrew that the next step can't find after its installer ran, and Python
    packages newer than the ones CI tests, which is what fails the type ratchet on a new machine."""
    done = mac.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert mac.log("brew install") == [
        "brew install --cask docker",
        "brew install ollama",
        "brew install git",
    ]
    assert mac.log("pip ") == [
        "pip install -e .",
        "pip install -r tests/requirements.txt -c ci-constraints.txt",
    ]
    assert mac.log("python ") == [
        "python scripts/dev/install_lune.py",
        "python -m squadops.cli.main doctor dev-mac",
    ]


def test_docker_desktop_installed_by_hand_is_left_as_it_is(mac):
    """Bug caught: asking Homebrew for a Docker Desktop the Mac already has. Homebrew refuses, and
    with the step required the bootstrap would stop on every such Mac."""
    mac.with_homebrew().with_docker_desktop_by_hand()

    done = mac.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert mac.log("brew install") == ["brew install ollama", "brew install git"]
    assert mac.log("curl ") == ["curl https://pyenv.run"]


@pytest.mark.parametrize(
    ("broken", "why", "named", "never_ran"),
    [
        (HOMEBREW_INSTALLER, "Homebrew's installer could not be downloaded", "Homebrew", "brew "),
        ("brew update", "Failed during: brew update", "Homebrew", "brew "),
        ("an empty answer", "no brew is on PATH or under", "Homebrew", "brew "),
        ("docker", "Error: docker: the download failed", "Docker Desktop", "brew install ollama"),
        ("ollama", "Error: ollama: the download failed", "Ollama", "brew install git"),
        ("git", "Error: git: the download failed", "git", "curl https://pyenv.run"),
        ("https://pyenv.run", "pyenv could not be installed", "pyenv could not be", "pyenv "),
        ("pyenv local 3.12", "pyenv: version '3.12' is not", "Python 3.12", "python3.12 "),
        ("-m venv .venv", "Permission denied: '.venv'", "The virtual environment", "pip "),
        ("install -e .", "ERROR: no matching distribution", "The Python packages", "python "),
        ("tests/requirements.txt", "ERROR: no matching", "The Python packages", "python "),
        (
            "credentials",
            "Could not ensure the deploy's credentials",
            ".env and the deploy's credentials",
            "python -m squadops",
        ),
    ],
)
def test_a_step_that_fails_is_named_and_nothing_after_it_runs(mac, broken, why, named, never_ran):
    """Bug caught: a failed step the bootstrap goes on from, ending in "Bootstrap complete". bash
    ignores ``set -e`` in the whole profile, so nothing but the step's own answer can stop it. The
    step's name is the last line, and what failed is on screen above it."""
    done = mac.bootstrap(broken=broken)

    assert done.returncode == 1, done.stdout + done.stderr
    assert named in done.stderr.strip().splitlines()[-1]
    assert why in done.stdout + done.stderr
    assert mac.log(never_ran) == []
    assert "Bootstrap complete" not in done.stdout


def test_a_docker_desktop_that_was_never_started_stops_at_its_own_step(mac):
    """Bug caught: going on to "Bootstrap complete" on a Mac with no ``docker`` command. The
    command is a link into the app, which a Docker Desktop that was never run hasn't made, and
    Homebrew refuses the app that is already there. The step fails with Homebrew's words above
    its name."""
    mac.with_homebrew()
    (mac.root / "Applications/Docker.app").mkdir(parents=True)

    done = mac.bootstrap()

    assert done.returncode == 1, done.stdout + done.stderr
    said = done.stderr.strip().splitlines()
    assert "already an App at '/Applications/Docker.app'" in said[-2]
    assert "Docker Desktop: this step failed" in said[-1]
    assert mac.log("brew install") == ["brew install --cask docker"]


def test_a_second_run_finds_the_homebrew_the_first_one_installed(mac):
    """Bug caught: a second run from the shell the first one left open, which still doesn't search
    Homebrew's directory. It would download the installer again, or stop for want of ``brew``."""
    assert mac.bootstrap(broken="tests/requirements.txt").returncode == 1

    done = mac.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert mac.log("curl ") == [f"curl {HOMEBREW_INSTALLER}", "curl https://pyenv.run"]
    assert mac.brewed() == ["docker", "ollama", "git"]


@pytest.mark.parametrize(
    ("built", "asked"),
    [
        (False, ["pyenv versions --bare", "pyenv install 3.12", "pyenv local 3.12"]),
        (True, ["pyenv versions --bare", "pyenv local 3.12"]),
    ],
    ids=["Python not built yet", "Python already built"],
)
def test_homebrews_pyenv_reaches_its_python_in_a_shell_that_never_ran_pyenv_init(mac, built, asked):
    """Bug caught: stopping at the virtual environment for want of ``python3.12`` on a Mac whose
    pyenv is Homebrew's. That pyenv is on PATH in every shell, and what it builds is reached
    through its shims, which only a shell that ran ``pyenv init`` searches. The credentials step
    needs the same Python under the name ``python3``."""
    mac.with_homebrew().with_homebrews_pyenv(built)

    done = mac.bootstrap()

    assert done.returncode == 0, done.stdout + done.stderr
    assert (mac.log("curl "), mac.log("pyenv ")) == ([], asked)
    assert mac.log("python3.12 ") == ["python3.12 -m venv .venv"]
    assert "Deploy credentials in .env and secrets/" in done.stdout


def test_a_mac_whose_user_declines_docker_desktop_ends_with_its_python_environment(mac):
    """Bug caught: stopping at the credentials step with a traceback. Docker Desktop is asked for
    because of its licence, and the step after Python asks a docker that isn't there. Nobody is at
    the prompt here, which the bootstrap reads as no."""
    done = mac.bootstrap(yes=False, skip=())

    assert done.returncode == 0, done.stdout + done.stderr
    assert mac.log("brew install") == ["brew install ollama", "brew install git"]
    assert mac.log("pip ") == [
        "pip install -e .",
        "pip install -r tests/requirements.txt -c ci-constraints.txt",
    ]
    assert "docker isn't on this Mac" in done.stdout
    assert "Bootstrap complete" in done.stdout
    assert (done.stderr, (mac.checkout / ".env").exists()) == ("", False)


@pytest.mark.parametrize(
    ("broken", "pulled", "said"),
    [
        ("nothing", ["ollama pull small:3b", "ollama pull large:7b"], "All 1 services running"),
        ("read_profile_models.py", [], "dev-mac.yaml names could not be read"),
        ("small:3b", ["ollama pull small:3b", "ollama pull large:7b"], "pull model manifest"),
    ],
    ids=["both pulled", "the list can't be read", "the first pull fails"],
)
def test_the_profiles_models_are_pulled_and_one_that_fails_is_said(mac, broken, pulled, said):
    """Bug caught: a model list that couldn't be read taken for a profile that names no model, and
    a failed pull lost behind the next one's success. Both ended in silence. The models are the
    last step, so the bootstrap says so and goes on to the doctor, which names each missing one."""
    mac.prints("read_profile_models.py", "small:3b\nlarge:7b\n")

    done = mac.bootstrap(broken=broken, skip=())

    assert done.returncode == 0, done.stdout + done.stderr
    assert mac.log("ollama pull") == pulled
    assert said in done.stdout + done.stderr
    assert ("Some models weren't pulled" in done.stdout) == (broken != "nothing")
    assert mac.log("python -m squadops") == ["python -m squadops.cli.main doctor dev-mac"]


def test_a_dry_run_on_a_clean_mac_reaches_the_end_and_changes_nothing(mac):
    """Bug caught: a dry run that downloads Homebrew's installer to print it, or that runs a tool
    it only said it would install. A clean Mac's own python3 is too old for the credentials."""
    done = mac.bootstrap("--dry-run", skip=())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Bootstrap complete" in done.stdout
    for step in (
        f'/bin/bash -c "$(curl -fsSL {HOMEBREW_INSTALLER})"',
        "brew install --cask docker",
        ".venv/bin/python scripts/dev/install_lune.py",
        "write the deploy's credentials",
        "docker compose up -d",
        "ollama pull each model",
    ):
        assert f"[dry-run] {step}" in done.stdout
    assert done.stderr == ""
    assert (mac.log(), mac.brewed(), list(mac.home.iterdir())) == ([], [], [])


def test_a_dry_run_on_a_bootstrapped_mac_runs_no_installer_and_lists_the_credentials(mac):
    """Bug caught: a step outside ``run_or_dry``. The Lune installer ran in every dry run, and a
    dry run is what somebody uses to see what the bootstrap would do to their machine. A Mac that
    is set up has docker and the project's python3, so each credential is listed."""
    assert mac.bootstrap().returncode == 0
    before = len(mac.log())

    done = mac.bootstrap("--dry-run")

    assert done.returncode == 0, done.stdout + done.stderr
    assert "[dry-run] .venv/bin/python scripts/dev/install_lune.py" in done.stdout
    assert "POSTGRES_PASSWORD: generated into .env" in done.stdout
    assert [asked for asked in mac.log()[before:] if "install" in asked] == []
