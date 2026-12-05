#!/usr/bin/env python3
"""Install Lune, the Luau runtime the harness's Luau tests run under (SIP-0118 R5.11; #3334).

    python scripts/dev/install_lune.py [--dest DIR]

One release, pinned here by the sha256 of each platform's archive. The archive is downloaded from
the project's GitHub release, checked against its pin, and only then unpacked; a download that
differs is refused and nothing is written. The default destination is ``~/.local/bin``. A ``lune``
already there at the pinned version is left alone.

The pin is the one place the version is named: CI, the bootstrap profile and the tests read it
from here. To move it, change ``VERSION`` and every digest in one PR, from the release's own
asset digests (``gh api repos/lune-org/lune/releases/tags/v<version> --jq '.assets[]'``).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import platform
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.11.2"
#: (system, machine) → (the release's asset platform name, the archive's sha256).
PINS: dict[tuple[str, str], tuple[str, str]] = {
    ("Linux", "aarch64"): (
        "linux-aarch64",
        "54cddb21812ef229769036b63ddd69ab1fecdc66f72ee1559f5c7874bf2ec33a",
    ),
    ("Linux", "x86_64"): (
        "linux-x86_64",
        "319d7ffaca3a0c18ce3bea918f05a9c4d92baec66b9dde4b497d528bdead6b7e",
    ),
    ("Darwin", "arm64"): (
        "macos-aarch64",
        "36f4fddf552d1f18d33dfde431085a57a849f4f76b400dcaeca4d81a95557593",
    ),
    ("Darwin", "x86_64"): (
        "macos-x86_64",
        "6cc504d9910ec77f0c5b06bfe3d0a3bbf0d68220115eb8a84418ec0d0f71988a",
    ),
}
_RELEASES = "https://github.com/lune-org/lune/releases/download"


class LuneInstallError(RuntimeError):
    """The install was refused, and why."""


def asset(system: str, machine: str) -> tuple[str, str, str]:
    """The pinned archive for a platform: its name, its URL and its sha256."""
    pin = PINS.get((system, machine))
    if pin is None:
        known = ", ".join(f"{s} {m}" for s, m in sorted(PINS))
        raise LuneInstallError(
            f"no Lune {VERSION} is pinned for {system} {machine} (pinned: {known})"
        )
    name = f"lune-{VERSION}-{pin[0]}.zip"
    return name, f"{_RELEASES}/v{VERSION}/{name}", pin[1]


def installed_version(binary: Path) -> str | None:
    """What ``binary --version`` says, or ``None`` when it isn't there or doesn't run."""
    if not binary.is_file():
        return None
    try:
        out = subprocess.run(
            [str(binary), "--version"], capture_output=True, text=True, timeout=30, check=False
        )
    except OSError:
        return None
    words = out.stdout.split()
    return words[-1] if out.returncode == 0 and words else None


def unpack(archive: bytes, name: str, sha256: str, dest: Path) -> Path:
    """The archive's ``lune``, staged in ``dest`` after the archive's bytes match ``sha256``. The
    caller puts it in place once it has answered for its version."""
    found = hashlib.sha256(archive).hexdigest()
    if found != sha256:
        raise LuneInstallError(
            f"{name} isn't the pinned archive: its sha256 is {found}, and the pin is {sha256}. "
            "Nothing was written"
        )
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        if bundle.namelist() != ["lune"]:
            raise LuneInstallError(
                f"{name} holds {bundle.namelist()}, and one file, lune, was expected"
            )
        binary = bundle.read("lune")
    dest.mkdir(parents=True, exist_ok=True)
    staged = dest / ".lune.staged"
    staged.write_bytes(binary)
    staged.chmod(0o755)
    return staged


def install(dest: Path, *, fetch=None) -> tuple[Path, bool]:
    """Lune at the pinned version in ``dest``: its path, and whether this call wrote it. A binary
    that doesn't answer with the pinned version is never put in place."""
    target = dest / "lune"
    if installed_version(target) == VERSION:
        return target, False
    name, url, sha256 = asset(platform.system(), platform.machine())
    archive = (fetch or _fetch)(url)
    staged = unpack(archive, name, sha256, dest)
    version = installed_version(staged)
    if version != VERSION:
        staged.unlink()
        raise LuneInstallError(
            f"{name}'s lune says its version is {version}, and the pin is {VERSION}. "
            "Nothing was installed"
        )
    os.replace(staged, target)
    return target, True


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "install-lune"})
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - a fixed https URL
        return response.read()


#: The file each shell reads at its start, for the line that puts a directory on PATH.
_SHELL_RC = {"zsh": "~/.zshrc", "bash": "~/.bashrc"}


def off_path_note(dest: Path, path: str, shell: str = "") -> str | None:
    """What to tell the person when ``dest`` isn't a directory of ``path``, or ``None`` when it
    is. A stock macOS shell doesn't search ``~/.local/bin``, and Ubuntu's adds it only at the
    next login, so a fresh install would otherwise leave ``lune`` unfound with nothing said: the
    doctor fails its check and the Luau tests skip. ``shell`` is the login shell's path, which
    names the file the line goes in."""
    wanted = dest.expanduser().resolve()
    for entry in path.split(os.pathsep):
        if entry and Path(entry).expanduser().resolve() == wanted:
            return None
    rc = _SHELL_RC.get(Path(shell).name, "your shell's start-up file")
    return (
        f"{dest} isn't on PATH, so `lune` won't be found: the doctor's check fails and the Luau "
        f'tests skip. Add this line to {rc} and open a new shell: export PATH="{dest}:$PATH"'
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", type=Path, default=Path.home() / ".local" / "bin")
    args = parser.parse_args(argv)
    try:
        target, wrote = install(args.dest)
    except (LuneInstallError, OSError) as error:
        print(f"install_lune: {error}", file=sys.stderr)
        return 1
    print(f"lune {VERSION} {'installed at' if wrote else 'already at'} {target}")
    note = off_path_note(args.dest, os.environ.get("PATH", ""), os.environ.get("SHELL", ""))
    if note:
        print(f"install_lune: {note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
