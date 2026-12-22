"""The Docker reclaim brings the build cache to its cap, shared records included (#3634).

What bugs would these catch?
- the cap handed to buildkit as it is: its keep-bytes options count a record's private bytes only,
  and read 20GB as 20 GiB, so 39 GB of cache stayed against a 20 GB cap and a second run reclaimed
  nothing (Docker 29, 2026-12-18);
- a run that leaves the cache over its cap and exits 0, so the weekly timer reads as a success;
- a target of 0 or below when the shared bytes alone are over the cap: 0 is no limit to docker;
- an input the script can't read (a cap of "20GiB" or "20GB invalid", a record with no word on
  whether it is shared) counted as something, which moves the target silently, or found only after
  the images had been pruned.

The script runs against a stand-in ``docker`` that records its arguments and answers ``buildx du``
from a file, a second file once a ``builder prune`` has run. The box's Docker is never reached.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "dev" / "ops" / "prune_docker.sh"

_FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$DOCKER_LOG"
case "$1 $2" in
  "buildx du")
    if grep -q '^builder prune' "$DOCKER_LOG"; then cat "$DU_AFTER"; else cat "$DU_BEFORE"; fi ;;
esac
exit 0
"""


def _run(tmp_path: Path, before: str, after: str, *args: str, cap: str = "20GB"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(_FAKE_DOCKER)
    docker.chmod(0o755)
    (tmp_path / "before").write_text(before)
    (tmp_path / "after").write_text(after)
    log = tmp_path / "docker.log"
    log.touch()
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "DOCKER_LOG": str(log),
        "DU_BEFORE": str(tmp_path / "before"),
        "DU_AFTER": str(tmp_path / "after"),
        "CACHE_CAP": cap,
    }
    proc = subprocess.run(
        ["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60
    )
    # Every prune of any kind: images and build cache are all it may ever prune.
    prunes = [line for line in log.read_text().splitlines() if line.split()[1:2] == ["prune"]]
    return proc, prunes


def test_the_private_target_is_the_cap_less_the_shared_bytes(tmp_path):
    before = "6GB false\n9.5GB false\n12.5GB true\n0B true\n"
    after = "7.4GB false\n12.5GB true\n"

    proc, prunes = _run(tmp_path, before, after)

    assert proc.returncode == 0, proc.stderr
    assert prunes == ["image prune -f", "builder prune -f --max-used-space 7500000000"]
    assert "build cache: 19.90GB (12.50GB shared)" in proc.stderr


def test_a_cache_left_over_its_cap_fails_the_run(tmp_path):
    before = "15GB false\n12GB true\n"
    still_over = "9GB false\n12GB true\n"

    proc, prunes = _run(tmp_path, before, still_over)

    assert proc.returncode == 1
    assert prunes == ["image prune -f", "builder prune -f --max-used-space 8000000000"]
    assert "the build cache is 21.00GB, over its cap of 20.00GB" in proc.stderr


def test_shared_bytes_over_the_cap_take_every_private_byte_and_still_fail(tmp_path):
    before = "4GB false\n25GB true\n"
    after = "25GB true\n"

    proc, prunes = _run(tmp_path, before, after)

    assert prunes == ["image prune -f", "builder prune -f --max-used-space 1"]
    assert "the shared bytes alone (25.00GB) are over the cap" in proc.stderr
    assert proc.returncode == 1


@pytest.mark.parametrize(
    "before, args, cap, returncode, says",
    [
        ("30GB false\n", ("--dry-run",), "20GB", 0, "DRY RUN"),
        ("30GB false\n", (), "20GiB", 1, "CACHE_CAP is '20GiB', not a size like 20GB"),
        ("30GB false\n", (), "lots", 1, "CACHE_CAP is 'lots'"),
        ("30GB false\n", (), "20GB invalid", 1, "CACHE_CAP is '20GB invalid'"),
        ("30GB false\n", (), "20GB\n30GB", 1, "CACHE_CAP is '20GB\n30GB'"),
        ("30GB false\n", (), " ", 1, "CACHE_CAP is ' '"),
        ("30GB false\n1.2 GB true\n", (), "20GB", 1, "unreadable cache record: 1.2 GB true"),
        ("30 false\n", (), "20GB", 1, "unreadable cache record: 30 false"),
        ("30GB maybe\n", (), "20GB", 1, "unreadable cache record: 30GB maybe"),
        ("30GB\n", (), "20GB", 1, "unreadable cache record: 30GB"),
        ("30GB false extra\n", (), "20GB", 1, "unreadable cache record: 30GB false extra"),
        ("30GB false\n\n", (), "20GB", 1, "unreadable cache record: "),
        ("30GB maybe\n", ("--dry-run",), "20GB", 1, "unreadable cache record: 30GB maybe"),
    ],
    ids=[
        "dry run",
        "a cap in GiB",
        "a cap that isn't a size",
        "a cap with a second word",
        "a cap on two lines",
        "a blank cap",
        "a spaced size",
        "a bare number",
        "neither true nor false",
        "no shared indicator",
        "a third field",
        "a blank record",
        "a dry run of an unreadable record",
    ],
)
def test_nothing_is_pruned_on_a_dry_run_or_an_input_it_cant_read(
    tmp_path, before, args, cap, returncode, says
):
    """Neither the images nor the cache: what is unreadable is found before the first prune."""
    proc, prunes = _run(tmp_path, before, "0B false\n", *args, cap=cap)

    assert prunes == []
    assert proc.returncode == returncode
    assert says in proc.stderr
