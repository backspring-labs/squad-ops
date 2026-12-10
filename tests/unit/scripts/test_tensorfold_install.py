"""A fresh box gets exactly what the frozen recipe pins (SIP-0111 §5.7, G4 readiness, #2229).

What bug would these catch? An image rebuilt from another TensorFold commit, or a checkpoint at
another revision, serving under the recipe's name, so production runs what no gate measured; a
present image or checkpoint rebuilt or fetched again; and a download that "succeeded" into a path
the switch never mounts.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "dev" / "ops"))
_spec = importlib.util.spec_from_file_location(
    "tensorfold_install", ROOT / "scripts/dev/ops/tensorfold_install.py"
)
ti = importlib.util.module_from_spec(_spec)
sys.modules["tensorfold_install"] = ti
_spec.loader.exec_module(ti)

RECIPE = ROOT / "infra" / "tensorfold" / "recipes" / "qwen27b-nvfp4.yaml"
COMMIT = "cb2ebf0540f42604e2759b2ddef497861e928248"


class _Docker:
    """``docker`` as the box answers: the image's revision label (None: no image), and which
    snapshots a download writes. Every call is kept."""

    def __init__(
        self, tf_home: Path, revision: str | None, writes: bool = True, size: int | None = 2**30
    ):
        self.tf_home, self.revision, self.writes, self.size = tf_home, revision, writes, size
        self.calls: list[list[str]] = []

    def __call__(self, *args, timeout=7200, env=None):
        self.calls.append(list(args))
        if args[:2] == ("image", "inspect"):
            ok = self.revision is not None
            return subprocess.CompletedProcess(
                args, 0 if ok else 1, f"{self.revision}\n" if ok else "", ""
            )
        if args[0] == "info":
            return subprocess.CompletedProcess(args, 0, "/var/lib/docker\n", "")
        if args[0] == "run" and any("model_info" in a for a in args):
            # #3355: the size query, answered before any download
            if self.size is None:
                return subprocess.CompletedProcess(args, 1, "", "401 Unauthorized")
            return subprocess.CompletedProcess(args, 0, f"{self.size}\n", "")
        if args[0] == "build":
            label = [a for a in args if a.startswith("org.opencontainers.image.revision=")]
            source = label[0] if label else args[args.index("--build-arg") + 1]
            self.revision = source.split("=", 1)[1]
            return subprocess.CompletedProcess(args, 0, "", "")
        if args[0] == "run":
            repo, revision = args[-2], args[-1]
            if self.writes:
                org, name = repo.split("/")
                snap = self.tf_home / f"hf/hub/models--{org}--{name}/snapshots/{revision}"
                snap.mkdir(parents=True)
                (snap / "config.json").write_text("{}")
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(args)


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(ti, "TF_HOME", tmp_path)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    # #3355: free space is the test's to set, never this box's disk.
    monkeypatch.setattr(ti, "free_gib", lambda path: 500.0)

    def at(revision, writes=True, size=2**30):
        d = _Docker(tmp_path, revision, writes, size)
        monkeypatch.setattr(ti, "docker", d)
        return d

    return at


def test_a_fresh_box_gets_the_recipes_image_checkpoint_and_drafter(box, tmp_path):
    docker = box(None)

    done = ti.install(RECIPE)

    assert done == {
        "recipe": "qwen27b-nvfp4",
        "caches_created": ["hf", "home", "torch_extensions", "triton"],
        "image": "built",
        "checkpoint": "downloaded",
        "drafter": "downloaded",
    }
    build = next(c for c in docker.calls if c[0] == "build")
    assert f"TENSORFOLD_COMMIT={COMMIT}" in build
    pulls = [
        c[-2:] for c in docker.calls if c[0] == "run" and not any("model_info" in a for a in c)
    ]
    assert pulls == [
        ["nvidia/Qwen3.8-27B-NVFP4", "482ca0f3832238542f8f5295dde86b5f22711d80"],
        ["z-lab/Qwen3.8-27B-DFlash2", "50307d4c4cde6860d4eee73e2547cd786fe8e8a4"],
    ]


def test_a_box_that_has_everything_is_left_alone(box, tmp_path):
    for repo, rev in (
        ("nvidia--Qwen3.8-27B-NVFP4", "482ca0f3832238542f8f5295dde86b5f22711d80"),
        ("z-lab--Qwen3.8-27B-DFlash2", "50307d4c4cde6860d4eee73e2547cd786fe8e8a4"),
    ):
        snap = tmp_path / f"hf/hub/models--{repo}/snapshots/{rev}"
        snap.mkdir(parents=True)
        (snap / "config.json").write_text("{}")
    docker = box(COMMIT)

    done = ti.install(RECIPE)

    assert (done["image"], done["checkpoint"], done["drafter"]) == ("present",) * 3
    assert [c[0] for c in docker.calls] == ["image"]


@pytest.mark.parametrize(
    ("revision", "writes", "said"),
    [
        ("0" * 40, True, "was built from 0000"),
        (None, False, "is not the recipe's snapshot"),
    ],
    ids=["an image from another commit", "a download that lands elsewhere"],
)
def test_what_the_recipe_does_not_pin_is_refused(box, revision, writes, said):
    box(revision, writes)
    with pytest.raises(ti.InstallFailed, match=said):
        ti.install(RECIPE)


@pytest.mark.parametrize(
    ("free", "size", "built", "said"),
    [
        (100.0, 60 * 2**30, True, "downloading nvidia/Qwen3.8-27B-NVFP4"),
        (80.0, 2**30, False, "building squadops-tensorfold"),
        (500.0, None, True, "can't be read, so the disk floor can't be checked"),
    ],
    ids=["a-download-past-the-reserve", "a-build-past-the-reserve", "a-size-nobody-knows"],
)
def test_a_build_or_download_that_would_breach_the_disk_floor_is_refused_before_it_starts(
    box, monkeypatch, free, size, built, said
):
    """#3355. Bug caught: Flash Next's two checkpoints (about 215 GB) pulled onto a box with about
    288 GB free and an engine image to build, filling the disk the deploy runs on; or a download
    whose size couldn't be read let through unchecked."""
    docker = box(COMMIT if built else None, size=size)
    monkeypatch.setattr(ti, "free_gib", lambda path: free)

    with pytest.raises(ti.InstallFailed, match=said):
        ti.install(RECIPE)

    pulled = [c for c in docker.calls if c[0] == "run" and not any("model_info" in a for a in c)]
    assert pulled == []  # nothing fetched
    assert ("build" in [c[0] for c in docker.calls]) is False


NATIVE = (
    ROOT / "infra" / "tensorfold" / "recipes" / "candidates" / "qwen27b-nvfp4-tf137-parallel2.yaml"
)
NATIVE_COMMIT = "7ad9c1456bec75fa340b44d6e6c27fcea43f538c"


class _NativeDocker(_Docker):
    """The box with the 0.6.6 image present (the fetch image) and the native one as ``revision``
    says, keyed by image name, so a fetch run is told apart from a build."""

    def __init__(self, tf_home, revision, fetch_present=True):
        super().__init__(tf_home, revision)
        self.fetch_present = fetch_present

    def __call__(self, *args, timeout=7200, env=None):
        if args[:2] == ("image", "inspect") and args[-1].startswith("squadops-tensorfold:"):
            self.calls.append(list(args))
            ok = self.fetch_present
            return subprocess.CompletedProcess(
                args, 0 if ok else 1, f"{COMMIT}\n" if ok else "", ""
            )
        return super().__call__(*args, timeout=timeout, env=env)


def test_a_native_recipe_builds_upstreams_signed_release_at_its_commit_and_fetches_with_its_fetch_image(
    tmp_path, monkeypatch
):
    """What bug would this catch? A 1.x image built from SquadOps' 0.6 Dockerfile (pip from a commit,
    not the signed archive), or labelled with no commit so any build passes as the recipe's; and a
    snapshot fetch run in the native image, which has no Python."""
    monkeypatch.setattr(ti, "TF_HOME", tmp_path)
    monkeypatch.setattr(ti, "free_gib", lambda path: 500.0)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    docker = _NativeDocker(tmp_path, None)
    monkeypatch.setattr(ti, "docker", docker)

    done = ti.install(NATIVE)

    assert (done["image"], done["checkpoint"], done["drafter"]) == (
        "built",
        "downloaded",
        "downloaded",
    )
    build = next(c for c in docker.calls if c[0] == "build")
    assert build[-1] == f"https://github.com/ashhart/TensorFold.git#{NATIVE_COMMIT}"
    assert "TENSORFOLD_VERSION=1.3.7" in build
    assert f"org.opencontainers.image.revision={NATIVE_COMMIT}" in build
    fetches = [c for c in docker.calls if c[0] == "run"]
    assert fetches and all("squadops-tensorfold:0.6.6-cb2ebf05" in c for c in fetches)
    assert not any("squadops-tensorfold-native:1.3.7-7ad9c145" in c for c in fetches)


@pytest.mark.parametrize(
    ("edit", "fetch_present", "said"),
    [
        (lambda r: r.pop("fetch_image"), True, "names no fetch_image"),
        (lambda r: None, False, "isn't on this box"),
        (lambda r: r["native"].pop("version"), True, "needs its version and source"),
    ],
    ids=["no fetch image", "a fetch image not installed", "no release version"],
)
def test_a_native_recipe_that_cannot_be_built_or_fetched_as_pinned_is_refused(
    tmp_path, monkeypatch, edit, fetch_present, said
):
    import yaml

    recipe = yaml.safe_load(NATIVE.read_text())
    edit(recipe)
    path = tmp_path / "native.yaml"
    path.write_text(yaml.safe_dump(recipe))
    monkeypatch.setattr(ti, "TF_HOME", tmp_path / "tf")
    monkeypatch.setattr(ti, "free_gib", lambda path: 500.0)
    docker = _NativeDocker(tmp_path / "tf", None, fetch_present)
    monkeypatch.setattr(ti, "docker", docker)

    with pytest.raises(ti.InstallFailed, match=said):
        ti.install(path)
    assert not any(c[0] == "run" and "model_info" not in " ".join(c) for c in docker.calls)
