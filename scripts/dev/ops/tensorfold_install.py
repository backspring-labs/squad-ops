#!/usr/bin/env python3
"""Install what a frozen TensorFold recipe needs on this box (SIP-0111 §5.7, G4 readiness, #2229).

    tensorfold_install.py infra/tensorfold/recipes/qwen27b-nvfp4.yaml [--dry-run]

Idempotent: each part already present is checked and left alone.
1. **The caches** under ``~/tensorfold`` (``TF_HOME``): the Hugging Face store, TensorFold's home, and
   the compiled-kernel caches the switch mounts (the first start compiles; later ones reuse them).
2. **The image** the recipe names. Its revision label must be the recipe's ``tensorfold_commit``. A
   fresh build gets a new image id: what runs is pinned by the base image's digest and the TensorFold
   commit, and the recipe's ``image_id`` stays the record of the image the gates measured.
   - **A 0.6.x recipe** is built from ``infra/tensorfold/Dockerfile`` at that commit.
   - **A native recipe** (TensorFold 1.x, 2.10 Phase 0) names ``native: {version, source}``. It's
     built from upstream's own Dockerfile at ``source#tensorfold_commit``, which installs the
     release's signed archive for ``version`` and stops unless its checksum, its signature and
     every unpacked file's checksum match. The commit is set as the revision label.
3. **The checkpoint and the drafter** at the recipe's revisions, fetched with ``huggingface_hub`` in
   the recipe's ``fetch_image``, so the host needs nothing but Docker. A 0.6.x image fetches for
   itself. A native image has no Python, so a native recipe must name the image that fetches, and
   that image must already be on the box. ``HF_TOKEN`` is passed through when set, for a gated
   repository.

It never starts TensorFold: ``engine_switch.py to-tensorfold`` does, with the box held.

**The disk floor** (#3355): nothing is built or downloaded that would leave the filesystem with less
than ``DISK_RESERVE_GIB`` free. A download's size is read from Hugging Face at the recipe's revision
before anything is fetched, and a build is taken as ``IMAGE_BUILD_GIB``. A refusal names the free
space, the size and the reserve. Nothing is removed to make room: a qualified checkpoint is removed
only by the owner (the 2.10 plan's §0.2, 0A).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_switch import MAIN, TF_HOME, load_recipe  # noqa: E402

DOCKERFILE_DIR = MAIN / "infra" / "tensorfold"
#: Inside the container the switch runs, TF_HOME is mounted here (``serve_command``).
CACHE = "/cache"
CACHE_DIRS = ("hf", "home", "torch_extensions", "triton")


#: The free space a build or a download must leave on its filesystem (#3355).
DISK_RESERVE_GIB = 50
#: What building TensorFold's image takes on Docker's filesystem: NVIDIA's PyTorch base and
#: TensorFold's install, with room for the layers built beside them.
IMAGE_BUILD_GIB = 40
#: A native image: CUDA's base runtime and the release archive. 1.3.7's was 1.62 GB (2026-12-01).
NATIVE_IMAGE_BUILD_GIB = 4
GIB = 2**30


class InstallFailed(RuntimeError):
    """A part could not be installed or verified."""


def free_gib(path: Path) -> float:
    """Free space on ``path``'s filesystem, read at its nearest existing ancestor."""
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free / GIB


def disk_floor(needed_gib: float, path: Path, what: str) -> None:
    """Refuses ``what`` when it would leave ``path``'s filesystem under ``DISK_RESERVE_GIB``."""
    free = free_gib(path)
    if free - needed_gib < DISK_RESERVE_GIB:
        raise InstallFailed(
            f"{what} needs {needed_gib:.1f} GiB, and {path} has {free:.1f} GiB free: it would leave "
            f"less than the {DISK_RESERVE_GIB} GiB reserve. Nothing is removed to make room"
        )


def docker_root() -> Path:
    """Where Docker keeps its images, or ``/var/lib/docker`` when ``docker info`` can't say."""
    info = docker("info", "--format", "{{.DockerRootDir}}", timeout=30)
    return Path(info.stdout.strip() or "/var/lib/docker")


def download_gib(recipe: dict[str, Any], spec: dict[str, Any]) -> float:
    """The snapshot's size at the recipe's revision, read from Hugging Face by the image's own
    ``huggingface_hub`` before anything is fetched. Raises when it can't be read: the floor can't
    be checked on a size nobody knows."""
    asked = docker(
        "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
        *(["-e", "HF_TOKEN"] if os.environ.get("HF_TOKEN") else []),
        "--entrypoint", "python", fetch_image(recipe), "-c",
        "import sys; from huggingface_hub import HfApi; "
        "i = HfApi().model_info(sys.argv[1], revision=sys.argv[2], files_metadata=True); "
        "print(sum(s.size or 0 for s in i.siblings))",
        spec["repo"], spec["revision"], timeout=300, env={**os.environ},
    )  # fmt: skip
    try:
        size = int(asked.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise InstallFailed(
            f"the size of {spec['repo']}@{spec['revision']} can't be read, so the disk floor "
            f"can't be checked: {asked.stderr.strip()[-300:]}"
        ) from None
    return size / GIB


def docker(
    *args: str, timeout: float = 7200, env: dict | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout, env=env
    )


def host_path(container_path: str) -> Path:
    """Where a recipe's ``/cache/...`` path is on the host."""
    if not container_path.startswith(f"{CACHE}/"):
        raise InstallFailed(f"{container_path} is not under the recipe's cache {CACHE}")
    return TF_HOME / container_path[len(CACHE) + 1 :]


def ensure_caches(dry_run: bool) -> list[str]:
    missing = [d for d in CACHE_DIRS if not (TF_HOME / d).is_dir()]
    if not dry_run:
        for d in missing:
            (TF_HOME / d).mkdir(parents=True, exist_ok=True)
    return missing


def image_revision(image: str) -> str | None:
    """The TensorFold commit an image was built from, or None when there is no such image."""
    done = docker(
        "image",
        "inspect",
        "-f",
        '{{index .Config.Labels "org.opencontainers.image.revision"}}',
        image,
        timeout=60,
    )
    return done.stdout.strip() if done.returncode == 0 else None


def fetch_image(recipe: dict[str, Any]) -> str:
    """The image whose ``huggingface_hub`` sizes and fetches the recipe's snapshots: its own, or for
    a native recipe the ``fetch_image`` it must name."""
    if "native" not in recipe:
        return recipe["image"]
    if not recipe.get("fetch_image"):
        raise InstallFailed(
            f"native recipe {recipe['name']} names no fetch_image: its image has no Python to fetch with"
        )
    if image_revision(recipe["fetch_image"]) is None:
        raise InstallFailed(
            f"{recipe['name']}'s fetch_image {recipe['fetch_image']} isn't on this box: "
            "install the recipe that builds it first"
        )
    return recipe["fetch_image"]


def build_command(recipe: dict[str, Any]) -> tuple[list[str], float]:
    """The ``docker build`` for the recipe's image, and what it takes on disk."""
    image, commit = recipe["image"], recipe["tensorfold_commit"]
    native = recipe.get("native")
    if native is None:
        return [
            "build", "-t", image, "--build-arg", f"TENSORFOLD_COMMIT={commit}", str(DOCKERFILE_DIR)
        ], IMAGE_BUILD_GIB  # fmt: skip
    if not native.get("version") or not native.get("source"):
        raise InstallFailed(f"recipe {recipe['name']}'s native block needs its version and source")
    return [
        "build", "-t", image,
        "--label", f"org.opencontainers.image.revision={commit}",
        "--build-arg", f"TENSORFOLD_VERSION={native['version']}",
        f"{native['source']}#{commit}",
    ], NATIVE_IMAGE_BUILD_GIB  # fmt: skip


def ensure_image(recipe: dict[str, Any], dry_run: bool) -> str:
    image, commit = recipe["image"], recipe["tensorfold_commit"]
    found = image_revision(image)
    if found == commit:
        return "present"
    if found is not None:
        raise InstallFailed(f"{image} exists but was built from {found}, not the recipe's {commit}")
    command, needed = build_command(recipe)
    if dry_run:
        return "would build"
    disk_floor(needed, docker_root(), f"building {image}")
    built = docker(*command)
    if built.returncode != 0:
        raise InstallFailed(f"docker build {image}: {built.stderr.strip()[-400:]}")
    if image_revision(image) != commit:
        raise InstallFailed(f"{image} was built, but its revision label is not {commit}")
    return "built"


def ensure_snapshot(recipe: dict[str, Any], part: str, dry_run: bool) -> str:
    spec = recipe[part]
    target = host_path(spec["container_path"])
    if target.is_dir() and any(target.iterdir()):
        return "present"
    if dry_run:
        return "would download"
    disk_floor(
        download_gib(recipe, spec), TF_HOME, f"downloading {spec['repo']}@{spec['revision']}"
    )
    env = {**os.environ}
    pull = [
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-e",
        f"HF_HOME={CACHE}/hf",
        *(["-e", "HF_TOKEN"] if env.get("HF_TOKEN") else []),
        "-v",
        f"{TF_HOME}:{CACHE}",
        "--entrypoint",
        "python",
        fetch_image(recipe),
        "-c",
        "import sys; from huggingface_hub import snapshot_download; "
        "print(snapshot_download(sys.argv[1], revision=sys.argv[2]))",
        spec["repo"],
        spec["revision"],
    ]
    done = docker(*pull, env=env)
    if done.returncode != 0:
        raise InstallFailed(
            f"download {spec['repo']}@{spec['revision']}: {done.stderr.strip()[-400:]}"
        )
    if not (target.is_dir() and any(target.iterdir())):
        raise InstallFailed(f"{spec['repo']} downloaded, but {target} is not the recipe's snapshot")
    return "downloaded"


def install(recipe_path: Path, dry_run: bool = False) -> dict[str, Any]:
    recipe = load_recipe(recipe_path)
    if "tensorfold_commit" not in recipe:
        raise InstallFailed(f"recipe {recipe_path.name} lacks tensorfold_commit")
    done = {
        "recipe": recipe["name"],
        "caches_created": ensure_caches(dry_run),
        "image": ensure_image(recipe, dry_run),
        "checkpoint": ensure_snapshot(recipe, "checkpoint", dry_run),
    }
    # A recipe without speculative decoding names no drafter.
    if "drafter" in recipe:
        done["drafter"] = ensure_snapshot(recipe, "drafter", dry_run)
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("recipe", type=Path)
    parser.add_argument(
        "--dry-run", action="store_true", help="report what is missing; change nothing"
    )
    args = parser.parse_args(argv)
    try:
        print(json.dumps(install(args.recipe, args.dry_run)))
        return 0
    except InstallFailed as exc:
        print(json.dumps({"failed": str(exc)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
