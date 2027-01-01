#!/usr/bin/env python3
"""The clean image that every engineering session starts from: Ubuntu, Docker, and a clone of SquadOps
(SIP-0120 §3.1). ``setup.sh image`` runs it, as the account ``squadops-test-vm`` under the session's own limits
and network rules, because what it fetches is from the internet. Root's step then puts the result in its place.

It takes Ubuntu's own cloud image, checked against Canonical's signature, starts it once to install what is
listed here, and switches it off. Building it again is how the machine's Ubuntu is kept current.
"""
# Platform: linux

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import machine  # noqa: E402
from layout import GUEST, WORK, Config  # noqa: E402

RELEASE = "24.04"
SOURCE = f"https://cloud-images.ubuntu.com/releases/{RELEASE}/release"
KEYRING = "/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg"
ARCHITECTURE = {"aarch64": "arm64", "x86_64": "amd64"}
REPOSITORY = "https://github.com/backspring-labs/squad-ops.git"
#: What ``test_copy.py`` and the integration suite need, from Ubuntu's own packages.
PACKAGES = (
    "docker.io", "docker-buildx", "docker-compose-v2",
    "git", "python3-venv", "postgresql-client", "tmux",
)  # fmt: skip
DONE, FAILED = "CLEAN-IMAGE-READY", "CLEAN-IMAGE-FAILED"
MINUTES = 30
#: The console's lines that say what went wrong, long before its end: the step, a package, a server.
WRONG = re.compile(rf"{FAILED}|^(?:E|Err|W):|\b(?:[Ff]ailed|[Ee]rror|timed out)\b", re.M)

#: Run once in the machine, as its root. Any step that fails is the image's failure.
STEPS = f"""
set -eu
trap 'echo "{FAILED} $BASH_COMMAND" > /dev/console; poweroff' ERR
systemctl disable --now unattended-upgrades apt-daily.timer apt-daily-upgrade.timer
systemctl enable docker
su - {GUEST} -c 'git clone -q {REPOSITORY} squad-ops && git -C squad-ops config user.name builder \\
    && git -C squad-ops config user.email builder@test-copy.invalid'
loginctl enable-linger {GUEST}
head="$(git -c safe.directory='*' -C /home/{GUEST}/squad-ops rev-parse HEAD)"
versions="$(docker --version); $(docker compose version); $(python3 --version); $(uname -r); clone $head"
apt-get clean
rm -f /home/{GUEST}/.ssh/authorized_keys /etc/ssh/ssh_host_*
cloud-init clean --logs --machine-id
echo "{DONE} $versions" > /dev/console
sync
poweroff
"""


def fetch(url: str, to: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as answer, to.open("wb") as f:
        while part := answer.read(2**20):
            f.write(part)


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch_ubuntu(folder: Path) -> tuple[Path, str]:
    """Ubuntu's image and its checksum, once the signed list of checksums agrees."""
    name = f"ubuntu-{RELEASE}-server-cloudimg-{ARCHITECTURE[platform.machine()]}.img"
    image = folder / name
    for part in ("SHA256SUMS", "SHA256SUMS.gpg", name):
        fetch(f"{SOURCE}/{part}", folder / part)
    subprocess.run(
        ["gpgv", "--keyring", KEYRING, folder / "SHA256SUMS.gpg", folder / "SHA256SUMS"], check=True
    )
    listed = dict(
        reversed(line.replace("*", " ").split())
        for line in (folder / "SHA256SUMS").read_text().splitlines()
    )
    seen = sha256(image)
    if listed.get(name) != seen:
        raise SystemExit(f"{name}: its checksum isn't the one Canonical signed")
    return image, seen


def why_not(console: str) -> str:
    """The step that failed and what was said to be wrong before it, or the console's end when nothing was."""
    plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[^\n -~]", "", console)
    wrong = [line.strip()[:300] for line in plain.splitlines() if WRONG.search(line)]
    return "the image wasn't built:\n" + ("\n".join(wrong[:40]) or plain[-3000:])


def install(config: Config, folder: Path, disk: Path) -> str:
    """Starts the machine once, and waits until it says that it has everything."""
    seed = machine.write_seed(
        folder,
        {
            "users": [
                {
                    "name": GUEST,
                    "sudo": "ALL=(ALL) NOPASSWD:ALL",
                    "shell": "/bin/bash",
                    "lock_passwd": True,
                }
            ],
            # One server that is slow for a minute isn't the image's failure.
            "apt": {"conf": 'Acquire::Retries "5";\nAcquire::http::Timeout "30";\n'},
            "package_update": True,
            "package_upgrade": True,
            "packages": list(PACKAGES),
            "write_files": [{"path": "/root/steps.sh", "content": STEPS}],
            "runcmd": [["usermod", "-aG", "docker", GUEST], ["bash", "/root/steps.sh"]],
        },
        "clean-image",
    )
    qemu = subprocess.Popen(
        machine.qemu_command(config, disk, seed),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )  # fmt: skip
    assert qemu.stdout is not None
    until, console = time.monotonic() + MINUTES * 60, b""
    try:
        while part := qemu.stdout.read1(4096):  # type: ignore[attr-defined]
            console = (console + part)[-4_000_000:]
            if time.monotonic() > until:
                raise SystemExit(f"it wasn't ready within {MINUTES} minutes")
        qemu.wait(60)
    finally:
        qemu.kill()
    text = console.decode("ascii", "replace")
    if DONE not in text:
        raise SystemExit(why_not(text))
    return text.split(DONE, 1)[1].splitlines()[0].strip()


def main() -> None:
    folder = WORK / "image"
    folder.mkdir()
    config = Config.read()
    source, checksum = fetch_ubuntu(folder)
    disk = folder / "disk.qcow2"
    subprocess.run(["qemu-img", "convert", "-O", "qcow2", source, disk], check=True)
    subprocess.run(["qemu-img", "resize", "-q", disk, f"{config.disk_gb}G"], check=True)
    versions = install(config, folder, disk)
    # Written out once more, so what was deleted on the way takes no room.
    clean = folder / "clean.qcow2"
    subprocess.run(["qemu-img", "convert", "-O", "qcow2", disk, clean], check=True)
    facts = {
        "version": f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}",
        "sha256": sha256(clean),
        "ubuntu": {"image": source.name, "sha256": checksum},
        "has": versions,
    }
    (folder / "image.json").write_text(json.dumps(facts, indent=2) + "\n")
    print(json.dumps(facts, indent=2))


if __name__ == "__main__":
    main()
