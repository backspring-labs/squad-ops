"""The pinned Lune installer (SIP-0118 R5.11; #3334), run on archives built here: no network.

What bugs would these catch? An archive that isn't the pinned one unpacked and run; a binary
written before its archive was checked; a second run downloading again; a platform with no pin
installing some other platform's binary; and a binary that isn't the version the pin names
reported as installed.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import platform
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "install_lune.py"
_spec = importlib.util.spec_from_file_location("install_lune", _SCRIPT)
install_lune = importlib.util.module_from_spec(_spec)
sys.modules["install_lune"] = install_lune
_spec.loader.exec_module(install_lune)

pytestmark = [pytest.mark.domain_cli]


def _archive(version: str = install_lune.VERSION, *, members: tuple[str, ...] = ("lune",)) -> bytes:
    """A release archive whose ``lune`` is a script that answers ``--version``."""
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as bundle:
        for name in members:
            bundle.writestr(name, f'#!/bin/sh\necho "lune {version}"\n')
    return held.getvalue()


def _pin(monkeypatch, archive: bytes) -> None:
    """Pin this platform to ``archive``, as the release's digest pins the real one."""
    here = (platform.system(), platform.machine())
    monkeypatch.setitem(install_lune.PINS, here, ("here", hashlib.sha256(archive).hexdigest()))


def test_the_pinned_archive_is_installed_once_and_left_alone_after(tmp_path, monkeypatch):
    archive = _archive()
    _pin(monkeypatch, archive)
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        return archive

    first = install_lune.install(tmp_path, fetch=fetch)
    second = install_lune.install(tmp_path, fetch=fetch)

    assert first == (tmp_path / "lune", True)
    assert second == (tmp_path / "lune", False)
    assert asked == [
        "https://github.com/lune-org/lune/releases/download/"
        f"v{install_lune.VERSION}/lune-{install_lune.VERSION}-here.zip"
    ]
    assert install_lune.installed_version(tmp_path / "lune") == install_lune.VERSION
    assert sorted(p.name for p in tmp_path.iterdir()) == ["lune"]


@pytest.mark.parametrize(
    ("served", "why"),
    [
        (_archive() + b"tampered", "isn't the pinned archive"),
        (_archive(members=("lune", "extra")), "one file, lune, was expected"),
        (_archive(version="9.9.9"), "says its version is 9.9.9"),
    ],
    ids=["other bytes than the pin", "more than the binary", "another version"],
)
def test_an_archive_that_isnt_what_the_pin_names_is_refused(tmp_path, monkeypatch, served, why):
    """The first is refused before anything is written. The other two match their pin (a pin
    moved to a wrong archive) and are refused by what they hold. Nothing is left in place."""
    pinned = _archive() if b"tampered" in served else served
    _pin(monkeypatch, pinned)

    with pytest.raises(install_lune.LuneInstallError, match=why):
        install_lune.install(tmp_path, fetch=lambda _url: served)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("path", "shell", "rc"),
    [
        ("/usr/bin:{dest}:/bin", "/bin/zsh", None),
        ("/usr/bin:{dest}/:/bin", "/bin/zsh", None),
        ("/usr/bin:/bin", "/bin/zsh", "~/.zshrc"),
        ("/usr/bin:/bin", "/usr/bin/bash", "~/.bashrc"),
        ("", "/usr/bin/fish", "your shell's start-up file"),
        ("/usr/bin:{dest}-other", "", "your shell's start-up file"),
    ],
    ids=["on-path", "on-path-with-a-slash", "zsh", "bash", "another-shell", "a-longer-name-only"],
)
def test_an_install_somewhere_the_shell_doesnt_search_says_so_and_what_to_add(
    tmp_path, monkeypatch, capsys, path, shell, rc
):
    """Bug caught: a fresh Mac's bootstrap installing Lune into ``~/.local/bin``, which its shell
    doesn't search, and saying nothing: the doctor then fails a required tool and the Luau tests
    skip with no line naming the cause (found reviewing #3438). Entered at ``main``, as the
    bootstrap runs it, so the bootstrap's own output carries the line to add."""
    archive = _archive()
    _pin(monkeypatch, archive)
    monkeypatch.setattr(install_lune, "_fetch", lambda _url: archive)
    monkeypatch.setenv("PATH", path.format(dest=tmp_path))
    monkeypatch.setenv("SHELL", shell)

    assert install_lune.main(["--dest", str(tmp_path)]) == 0

    said = capsys.readouterr()
    assert said.out == f"lune {install_lune.VERSION} installed at {tmp_path / 'lune'}\n"
    expected = (
        f"install_lune: {tmp_path} isn't on PATH, so `lune` won't be found: the doctor's check "
        f"fails and the Luau tests skip. Add this line to {rc} and open a new shell: "
        f'export PATH="{tmp_path}:$PATH"\n'
    )
    assert said.err == ("" if rc is None else expected)


def test_a_platform_with_no_pin_is_refused_by_name():
    with pytest.raises(install_lune.LuneInstallError) as refused:
        install_lune.asset("Plan9", "mips")

    assert str(refused.value) == (
        f"no Lune {install_lune.VERSION} is pinned for Plan9 mips (pinned: Darwin arm64, "
        "Darwin x86_64, Linux aarch64, Linux x86_64)"
    )


def test_a_failed_install_ends_the_command_with_its_reason(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(install_lune, "_fetch", lambda _url: b"not a zip")

    assert install_lune.main(["--dest", str(tmp_path)]) == 1

    assert "isn't the pinned archive" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


_REPO = _SCRIPT.parents[2]
_PROFILES = _REPO / "config" / "profiles" / "bootstrap"


def _declares_lune(profile: Path) -> bool:
    deps = yaml.safe_load(profile.read_text()).get("system_deps") or []
    return any(dep.get("name") == "lune" and dep.get("install") == "script" for dep in deps)


@pytest.mark.parametrize("name", ["dev-mac", "local-spark"])
def test_a_profile_that_declares_lune_runs_the_pinned_installer(name):
    """The doctor checks what the profile declares, and the bootstrap installs what its script runs:
    a declaration with no install reads every fresh box as broken, and an install with no
    declaration leaves a missing Lune unnamed by the doctor."""
    script = (_REPO / "scripts" / "bootstrap" / "profiles" / f"{name}.sh").read_text()

    assert _declares_lune(_PROFILES / f"{name}.yaml")
    assert "scripts/dev/install_lune.py" in script


def test_no_profile_runs_the_installer_without_declaring_lune():
    """A profile added later, or one that drops half the pair: its bootstrap installs a Lune its
    doctor never checks, or its doctor requires one its bootstrap never installs."""
    running = {
        p.stem
        for p in (_REPO / "scripts" / "bootstrap" / "profiles").glob("*.sh")
        if "scripts/dev/install_lune.py" in p.read_text()
    }
    declaring = {p.stem for p in _PROFILES.glob("*.yaml") if _declares_lune(p)}

    assert running == declaring
