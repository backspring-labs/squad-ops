"""``tests/integration/test_docker_build.py`` removes the images it builds (#3881). It is run here as
it is, with a stand-in for ``docker`` that keeps a file for each image, so nothing is built."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_DOCKER = """#!/bin/sh
at() { echo "$IMAGES/$(echo "$1" | tr / +)"; }
case "$1" in
  build) echo "$3" >> "$IMAGES.asked"; [ -z "$BUILD_FAILS" ] && echo new > "$(at "$3")" ;;
  rmi) shift; for name; do rm "$(at "$name")" || exit 1; done ;;
esac
"""


@pytest.fixture
def run_the_build_tests(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "docker").write_text(_DOCKER)
    (tmp_path / "bin" / "docker").chmod(0o755)
    images = tmp_path / "images"
    images.mkdir()

    def run(**env: str) -> tuple[set[str], dict[str, str]]:
        """The images that were asked for, and those that are there afterwards."""
        path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
        subprocess.run(
            [sys.executable, "-m", "pytest", "--noconftest", "-q", "-p", "no:cacheprovider"]
            + [f"--basetemp={tmp_path / 'base'}", "tests/integration/test_docker_build.py"],
            cwd=_ROOT,
            env=os.environ | {"PATH": path, "IMAGES": str(images)} | env,
            capture_output=True,
            check=False,
        )
        asked = (tmp_path / "images.asked").read_text().split()
        left = {f.name.replace("+", "/"): f.read_text().strip() for f in images.iterdir()}
        return set(asked), left

    run.images = images
    return run


def test_every_image_that_was_built_is_gone_at_the_end(run_the_build_tests):
    """Bug caught: a test that builds under a name that no fixture removes. Two agent images of
    more than a gigabyte each stayed on the machine from a run months before. The stand-in's
    containers print nothing, so the tests that read one fail, and the images go all the same."""
    asked, left = run_the_build_tests()
    assert asked == {"squadops/eve:test", "squadops/neo:test", "squadops/hash-test:latest"}
    assert left == {}


def test_an_image_that_a_failed_build_didnt_make_is_left(run_the_build_tests):
    """Bug caught: a clean-up by name, which takes an image that somebody else built under it."""
    (run_the_build_tests.images / "squadops+eve:test").write_text("theirs")
    asked, left = run_the_build_tests(BUILD_FAILS="1")
    assert "squadops/eve:test" in asked
    assert left == {"squadops/eve:test": "theirs"}
