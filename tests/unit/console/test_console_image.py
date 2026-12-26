"""The console image's Node stages are pinned, and CI builds the plugins on the same Node (#3631).

What bugs would these catch?
- a build stage left on a moving tag: ``node:20-slim`` took whatever was published on the day of
  the build, on a release past its end of life;
- the two stages on different Nodes, so the shell and the plugins it loads are built apart;
- an image that says nothing of the commit it was built from, or a label above the build's own layers,
  which every new commit would then build again (#3532);
- the image's Node moving and CI's ``console plugins compile`` job staying, so the plugins compile
  in CI on a Node the image never builds them on.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tests.unit.scripts.deploy_in_a_box import deploy

_REPO = Path(__file__).resolve().parents[3]
_DOCKERFILE = _REPO / "console" / "Dockerfile"
_NODE_STAGE = re.compile(r"^FROM (node:\S+) AS (\S+)$", re.M)
_PINNED = re.compile(r"^node:(\d+\.\d+\.\d+)-[a-z-]+@sha256:[0-9a-f]{64}$")


def _node_stages() -> dict[str, str]:
    return {stage: image for image, stage in _NODE_STAGE.findall(_DOCKERFILE.read_text())}


def test_both_node_stages_build_on_one_release_pinned_by_digest():
    stages = _node_stages()

    assert set(stages) == {"shell-builder", "plugin-builder"}
    assert len(set(stages.values())) == 1, stages
    [image] = set(stages.values())
    assert _PINNED.match(image), f"{image} is not pinned by release and digest"


def test_ci_builds_the_plugins_on_the_node_the_image_builds_them_on():
    [image] = set(_node_stages().values())
    release = _PINNED.match(image).group(1)
    jobs = yaml.safe_load((_REPO / ".github" / "workflows" / "ci.yml").read_text())["jobs"]
    steps = jobs["console-plugins"]["steps"]

    node = [s["with"]["node-version"] for s in steps if "setup-node" in s.get("uses", "")]

    assert node == [release]


def test_the_image_says_which_commit_it_was_built_from_and_rebuilds_nothing_for_it():
    """The label the deploy record reads (``deploy_facts.py``). The argument comes after every layer
    that takes time, since Docker rebuilds all that follows one that changed."""
    runtime = _DOCKERFILE.read_text().split(" AS runtime\n")[1].splitlines()
    declared = runtime.index("ARG SOURCE_HASH=unknown")

    assert runtime[declared + 1] == 'LABEL org.opencontainers.image.revision="${SOURCE_HASH}"'
    after = [line.split()[0] for line in runtime[declared + 2 :] if re.match(r"[A-Z]+ ", line)]
    assert after == ["EXPOSE", "HEALTHCHECK", "CMD"]
    assert "SOURCE_HASH" not in "\n".join(runtime[:declared])


@pytest.mark.parametrize("forced", [False, True], ids=["from the cache", "forced"])
def test_the_deploy_gives_the_consoles_build_its_commit(tmp_path, monkeypatch, forced):
    """Entered at the deploy script. Compose reads no such argument from ``docker-compose.yml``, so an
    image built without the script's reads ``unknown``."""
    monkeypatch.setenv("FORCE_REBUILD", "1" if forced else "0")

    done = deploy(tmp_path, "console")

    [build] = [c for c in done.calls if "compose build" in c]
    cache = "--no-cache " if forced else ""
    assert build == f"docker compose build {cache}--build-arg SOURCE_HASH=abc1234 squadops-console"
