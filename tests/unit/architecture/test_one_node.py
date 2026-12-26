"""One Node builds, tests and judges a product, wherever that happens (#3631).

What bugs would these catch?
- an image or a CI job moved to a new Node and another left behind: #3630 moved the evaluator, and the
  dev, qa and sandbox images stayed for a week on a release past its end of life, with two CI jobs;
- a role that takes its distribution's Node again: Debian froze its package on one major, and most of
  the fixes published for that major never reached it;
- a sandbox contract or tag that names another Node than its image holds: a product's Dockerfile is
  rendered from the contract, so the product would ship on a Node nothing ran it on.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from squadops.sandbox.environment import (
    FULLSTACK_FASTAPI_REACT,
    NEXTJS_TS,
    SANDBOX_ENV_IMAGE,
)

_REPO = Path(__file__).resolve().parents[3]
_FROM_NODE = re.compile(r"^FROM (node:\S+)", re.M)
_PINNED = re.compile(r"^node:(\d+)\.(\d+)\.(\d+)-[a-z-]+@sha256:[0-9a-f]{64}$")
#: Another way for Node to reach an image: a distribution's package, or a third party's repository.
_OTHER_SOURCE = re.compile(r"nodesource|\b(?:apt-get|apk|dnf)\b[^\n]*\bnodejs\b")


def _dockerfiles() -> dict[str, str]:
    listed = subprocess.run(
        ["git", "ls-files", "*Dockerfile"], cwd=_REPO, capture_output=True, text=True, check=True
    ).stdout.split()
    return {
        name: (_REPO / name).read_text(encoding="utf-8").replace("\\\n", " ")
        for name in listed
        if not name.startswith("tests/")
    }


def _the_node() -> str:
    images = {i for text in _dockerfiles().values() for i in _FROM_NODE.findall(text)}
    assert len(images) == 1, sorted(images)
    return images.pop()


def _release() -> str:
    return ".".join(_PINNED.match(_the_node()).groups())


def test_every_image_takes_the_same_node_by_release_and_digest():
    taking = {name for name, text in _dockerfiles().items() if _FROM_NODE.search(text)}

    assert taking == {
        "agents/Dockerfile",
        "console/Dockerfile",
        "infra/evaluator/Dockerfile",
        "infra/sandbox/sandbox-env.Dockerfile",
    }
    assert _PINNED.match(_the_node()), f"{_the_node()} is not pinned by release and digest"


def test_no_image_and_no_role_takes_its_distributions_node():
    found = [name for name, text in _dockerfiles().items() if _OTHER_SOURCE.search(text)]
    for packages in sorted((_REPO / "agents" / "instances").glob("*/system-packages.txt")):
        names = {line.strip() for line in packages.read_text(encoding="utf-8").splitlines()}
        found += [f"{packages.parent.name}: {n}" for n in sorted(names & {"nodejs", "npm"})]

    assert found == [], "name `node` in the role's pinned-tools.txt instead"


def test_every_ci_job_that_sets_up_node_sets_up_that_one():
    jobs = {
        f"{path.name}: {job}": [
            step["with"]["node-version"]
            for step in spec.get("steps", [])
            if "setup-node" in step.get("uses", "")
        ]
        for path in sorted((_REPO / ".github" / "workflows").glob("*.yml"))
        for job, spec in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items()
    }
    set_up = {job: versions for job, versions in jobs.items() if versions}

    assert len(set_up) >= 4, set_up
    assert set_up == {job: [_release()] for job in set_up}


@pytest.mark.parametrize("contract", [FULLSTACK_FASTAPI_REACT, NEXTJS_TS], ids=lambda c: c.stack)
def test_the_sandbox_contract_and_its_tag_name_that_node(contract):
    major = _release().split(".")[0]

    assert dict(contract.required_tools)["node"] == major
    assert f"-node{major}-" in SANDBOX_ENV_IMAGE
