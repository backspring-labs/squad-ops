"""A scaffold's npm installs resolve to one date (#3377).

On 2026-11-30 a transitive dependency published two minutes before CI's install turned main red
with no change of ours, and two installs of one scaffold could bundle different trees. The
scaffold emits a project ``.npmrc`` with ``before=<date>``; these hold it to every tree an install
runs in. That npm obeys the file is read live by the skeleton gate, which installs the tree.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from squadops.capabilities.qa_prompt_contents import source_files
from squadops.capabilities.qa_run_tree import suite_run_tree
from squadops.sandbox.models import RevisionOrigin
from squadops.sandbox.workspace import WorkspaceStore
from squadops.stacks.development_profiles import get_development_profile
from squadops.stacks.npm_resolution import NPM_RESOLVED_BEFORE, NPMRC, npmrc_content
from squadops.stacks.rendered_packaging import render_packaging
from squadops.stacks.scaffold import expand, frozen_paths
from tests.unit.capabilities._stack_fixtures import manifest_for_stack

pytestmark = [pytest.mark.domain_capabilities]

_STACKS = ("fullstack_fastapi_react", "nextjs_ts")


def _tree(stack: str) -> dict[str, str]:
    return {f["name"]: f["content"] for f in expand(manifest_for_stack(stack))}


def test_the_date_is_an_instant_npm_reads_and_it_has_passed():
    """Bugs caught: a date npm can't parse, which fails every install; a date still ahead, which
    holds nothing back until it arrives."""
    assert NPM_RESOLVED_BEFORE.endswith("Z")
    instant = datetime.fromisoformat(NPM_RESOLVED_BEFORE.replace("Z", "+00:00"))

    assert instant < datetime.now(UTC)
    settings = [line for line in npmrc_content().splitlines() if not line.startswith("#")]
    assert settings == [f"before={NPM_RESOLVED_BEFORE}"]


@pytest.mark.parametrize("stack", _STACKS)
def test_each_stack_emits_the_file_beside_its_package_json_and_freezes_it(stack):
    """npm reads ``.npmrc`` from the directory the install runs in. Bugs caught: the file at the
    tree's root while the install runs in ``frontend/``; a file a task may rewrite."""
    tree = _tree(stack)
    [package] = [name for name in tree if name.rsplit("/", 1)[-1] == "package.json"]
    beside = package.replace("package.json", NPMRC)

    assert tree[beside] == npmrc_content()
    assert [name for name in tree if name.endswith(NPMRC)] == [beside]
    assert beside in frozen_paths(manifest_for_stack(stack))
    assert not [name for name in tree if name.endswith("package-lock.json")]


@pytest.mark.parametrize("stack", _STACKS)
def test_the_qa_run_tree_keeps_the_file_so_its_install_is_pinned_too(stack):
    """The wiring test. Enters at ``suite_run_tree``, which the qa handler calls for the tree a
    suite is installed and run in, with the cycle's own config naming the stack. Bug caught: the
    file dropped as neither source nor build support, so the test runner's install floats while
    the build check's doesn't."""
    tree = _tree(stack)

    kept = suite_run_tree({"resolved_config": {"build_profile": stack}, "artifact_contents": tree})

    assert [name for name in kept if name.endswith(NPMRC)] == [
        name for name in tree if name.endswith(NPMRC)
    ]
    assert kept[next(name for name in kept if name.endswith(NPMRC))] == npmrc_content()


def test_a_products_own_npm_settings_are_not_build_support():
    """A product repository's ``.npmrc`` can hold a registry token, and ``source_files`` is also
    what a prompt shows. Only the scaffold's own profiles name the file."""
    product = {"package.json": "{}", ".npmrc": "//registry.example/:_authToken=x", "src/a.js": "1"}

    kept = source_files(product, get_development_profile("node_vitest"))

    assert sorted(kept) == ["package.json", "src/a.js"]


@pytest.mark.parametrize("stack", _STACKS)
def test_the_rendered_image_has_the_file_before_it_installs(stack):
    """Bug caught: the image's install running with only ``package.json`` copied in, so the
    delivered container resolves a different tree from the one the checks installed."""
    dockerfile = {f["name"]: f["content"] for f in render_packaging(stack)}["Dockerfile"]
    lines = dockerfile.splitlines()
    install = next(i for i, line in enumerate(lines) if line.startswith("RUN npm install"))
    copied = [i for i, line in enumerate(lines) if line.startswith("COPY") and NPMRC in line]

    assert copied and copied[0] < install


def test_a_scaffold_seed_holding_the_file_is_pinned_by_the_sandbox(tmp_path):
    """The sandbox refuses a seed that names derived state, a lockfile among it. Bug caught: the
    settings file refused the same way, so no scaffold could be seeded."""
    store = WorkspaceStore(tmp_path / "cycles")
    files = {"frontend/package.json": "{}\n", f"frontend/{NPMRC}": npmrc_content()}

    revision = store.seed("cyc_1", files, origin=RevisionOrigin.SCAFFOLD_SEED)

    assert store.current_files("cyc_1") == files
    assert store.verify_pinned("cyc_1", revision.revision_id)
