"""The throwaway machine itself: how QEMU starts it, and what it is told at its first start (SIP-0120 §3.1).

It has the clean image under a disk of its own, one network card that QEMU serves, and nothing of the
host's: no folder, no socket, no device but the processor's.
"""

from __future__ import annotations

import json
import platform
import subprocess
from pathlib import Path

from layout import GUEST, WAY_IN_PORT, Config

#: By the host's processor: QEMU's name, its machine, and the firmware it needs.
MACHINES = {
    "aarch64": (
        "qemu-system-aarch64",
        "virt,gic-version=host",
        "/usr/share/qemu-efi-aarch64/QEMU_EFI.fd",
    ),
    "x86_64": ("qemu-system-x86_64", "q35", None),
}


def qemu_command(config: Config, disk: Path, seed: Path, processor: str | None = None) -> list[str]:
    """QEMU for one machine. Its console is its output, so nothing of the machine's is a file but its disk."""
    program, kind, firmware = MACHINES[processor or platform.machine()]
    return [
        program,
        "-no-user-config", "-nodefaults", "-display", "none", "-monitor", "none",
        "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
        "-machine", f"{kind},accel=kvm", "-cpu", "host",
        *(("-bios", firmware) if firmware else ()),
        "-smp", str(config.processors), "-m", f"{config.memory_gib}G",
        "-drive", f"if=none,id=disk,file={disk},format=qcow2,cache=none,discard=unmap",
        "-device", "virtio-blk-pci,drive=disk",
        "-drive", f"if=none,id=seed,file={seed},format=raw,readonly=on",
        "-device", "virtio-blk-pci,drive=seed",
        "-netdev", f"user,id=net,ipv6=off,hostfwd=tcp:127.0.0.1:{WAY_IN_PORT}-:22",
        "-device", "virtio-net-pci,netdev=net,romfile=",
        "-device", "virtio-rng-pci",
        "-serial", "stdio",
    ]  # fmt: skip


def make_disk(image: Path, disk: Path, size_gb: int) -> None:
    """A disk that reads the clean image and writes to itself."""
    subprocess.run(
        ["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", image, disk, f"{size_gb}G"],
        check=True,
    )  # fmt: skip


def make_key(path: Path, comment: str) -> str:
    """A new key pair at ``path``. Returns the public half."""
    for old in (path, path.with_name(path.name + ".pub")):
        old.unlink(missing_ok=True)
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", path], check=True
    )
    return path.with_name(path.name + ".pub").read_text().strip()


def make_seed(folder: Path, keys: list[str], host_key: Path) -> Path:
    """What cloud-init reads at the machine's first start: who may come in, and the key it shows them."""
    user = {
        "name": GUEST,
        "ssh_authorized_keys": keys,
        "sudo": "ALL=(ALL) NOPASSWD:ALL",
        "shell": "/bin/bash",
        "groups": "docker",
        "lock_passwd": True,
    }
    public = host_key.with_name(host_key.name + ".pub").read_text()
    data = {
        "users": [user],
        "ssh_deletekeys": True,
        "ssh_keys": {"ed25519_private": host_key.read_text(), "ed25519_public": public},
    }
    return write_seed(folder, data, "test-copy")


def write_seed(folder: Path, data: dict, name: str) -> Path:
    """cloud-init's own disk, from ``data``. It reads YAML, and JSON is YAML."""
    user_data, meta_data, seed = (folder / n for n in ("user-data", "meta-data", "seed.img"))
    user_data.write_text("#cloud-config\n" + json.dumps(data))
    meta_data.write_text(json.dumps({"instance-id": name, "local-hostname": name}))
    seed.unlink(missing_ok=True)
    subprocess.run(["cloud-localds", seed, user_data, meta_data], check=True)
    user_data.unlink()
    return seed


def guest_command(key: Path, known: Path, command: str) -> list[str]:
    """``command`` in the machine, as the session's own side runs it. Nothing of the host's goes along."""
    return [
        "ssh", "-F", "none", "-T", "-i", str(key), "-p", str(WAY_IN_PORT),
        "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
        "-o", f"UserKnownHostsFile={known}", "-o", "HostKeyAlias=test-copy",
        "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
        f"{GUEST}@127.0.0.1", command,
    ]  # fmt: skip
