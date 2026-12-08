"""A source-backed run's starting tree and its per-task view (SIP-0112 E.4.3).

A Cycle that pins an external Project's source (contract 1) starts from that product's tree at
the pinned commit:
- every tracked text file is seeded as the run's starting content, with a manifest of the
  checkout beside it, as an increment is seeded with its accepted tree (SIP-0109 §7.3). A binary
  file or a generated lockfile is listed in the manifest only;
- whatever the squad produces for a path wins over the checkout's copy;
- every file it doesn't touch is delivered as it was.

Each task is handed a bounded ``source_repository`` input rather than the tree (squadops.projects
.checkout): the map, the product's checks and test runners, its instruction files and the current
content of the files it names.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import uuid4

from squadops.capabilities.handlers.cycle.validation import _classify_file
from squadops.cycles.deletions import deleted_paths
from squadops.cycles.emission_integrity import banked_as
from squadops.cycles.models import ArtifactRef, Cycle, DerivedProfileNotFoundError
from squadops.cycles.task_plan import REPAIR_TASK_TYPES
from squadops.cycles.vault_reads import retrieve_recorded
from squadops.projects.checkout import (
    CHECKOUT_MANIFEST_FILENAME,
    CHECKOUT_MANIFEST_TYPE,
    SOURCE_CHECKOUT,
    CheckoutManifest,
    RunnerView,
    manifest_of,
    source_repository_input,
)
from squadops.projects.configuration import baseline_tree
from squadops.projects.models import CheckoutTree
from squadops.projects.source_context import ProjectSourceContext


class SourceCheckoutRefused(RuntimeError):
    """A source-backed run that can't start from its product's tree, with the reason."""


async def seed_checkout_artifacts(
    cycle: Cycle, run_id: str, *, vault: Any, repository: Any, registry: Any
) -> list[str]:
    """Seed the run with its product's tree at the pinned commit; return the stored ids, the
    checkout's manifest first."""
    context = cycle.source_context
    if context is None:
        return []
    tree, manifest = await checkout_of(
        cycle.project_id, context, repository=repository, registry=registry
    )
    provenance = {
        "producing_task_type": SOURCE_CHECKOUT,
        "checkout_commit": context.pinned_commit,
    }
    ids = [
        await _store(
            vault,
            cycle,
            run_id,
            CHECKOUT_MANIFEST_FILENAME,
            manifest.to_json(),
            CHECKOUT_MANIFEST_TYPE,
            "application/json",
            provenance,
        )
    ]
    for path, content, artifact_type, media_type in seeded_files(tree, manifest):
        ids.append(
            await _store(vault, cycle, run_id, path, content, artifact_type, media_type, provenance)
        )
    return ids


def seeded_files(
    tree: CheckoutTree, manifest: CheckoutManifest
) -> list[tuple[str, bytes, str, str]]:
    """The checkout's files a run is seeded with, in the order it stores them: each path, its
    content, its artifact type and its media type. Read for the seeding and for the size preflight
    (#2889), which measures what the run's tasks will be handed.

    A binary file or a generated lockfile reaches no task: every view of the tree is text a squad
    reads, and a context resolution would spend its limit on it. The manifest lists it, and
    verification and capture read it from the clone."""
    return [
        (path, content, *_classify_file(path))
        for path, content in sorted(tree.files.items())
        if path not in manifest.held_back
    ]


async def checkout_of(
    project_id: str, context: ProjectSourceContext, *, repository: Any, registry: Any
) -> tuple[CheckoutTree, CheckoutManifest]:
    """The product's tree at ``context``'s pinned commit and its checkout manifest, as a run is
    seeded with them: read here for the run's seeding and for a Campaign's size preflight (#2889).
    Refused (:class:`SourceCheckoutRefused`) with no clone to read, or a tree a run can't carry."""
    if repository is None:
        raise SourceCheckoutRefused("this runtime has no managed clone to read the source from")
    project = await registry.get_project(project_id)
    configuration = await registry.get_development_configuration(
        project_id, context.development_configuration_revision
    )
    tree = await baseline_tree(
        repository, project_id, context.repo_uri, project.source.base_ref, context.pinned_commit
    )
    if tree.capability_gaps:
        raise SourceCheckoutRefused(
            "capability gap: the run cannot carry " + "; ".join(tree.capability_gaps)
        )
    manifest = manifest_of(
        context.pinned_commit,
        tree.files,
        tree.executable,
        [s.path for s in configuration.instruction_sources],
        classify=lambda path: _classify_file(path)[0],
        checks=[(c.id, c.argv) for c in configuration.commands.checks],
        runners=await _runners(registry, project_id, context),
    )
    return tree, manifest


async def pinned_place(registry: Any, project_id: str, context: ProjectSourceContext | None) -> str:
    """The place a cycle plays on (#3475, SIP-0117 R5.49): the one its pinned Development
    Configuration revision's place states name, never the Project's newest. Empty for a cycle
    on no repository-backed product, and for a Project whose states pin none.

    Raises:
        DevelopmentConfigurationNotFoundError: the pinned revision can't be read. Each caller
            says what that means where it stands.
    """
    if context is None:
        return ""
    configuration = await registry.get_development_configuration(
        project_id, context.development_configuration_revision
    )
    return configuration.pinned_place


async def _runners(
    registry: Any, project_id: str, context: ProjectSourceContext
) -> tuple[RunnerView, ...]:
    """The product's test runners, from the derived profile at the Project's pin (SIP-0112 H.4
    point 3), as every increment of a Campaign reads it (SIP-0109 §24cd point 3). None when no
    profile is recorded there: the run is shown the checks alone, as in 2.4, and create has
    already warned (``derived_profile_absent``)."""
    try:
        profile = await registry.get_derived_profile(
            project_id,
            at=(context.development_baseline_commit, context.development_configuration_revision),
        )
    except DerivedProfileNotFoundError:
        return ()
    return tuple(
        RunnerView(r.runner, r.checks, r.roots, r.file_pattern, r.covers) for r in profile.runners
    )


async def _store(
    vault: Any,
    cycle: Cycle,
    run_id: str,
    filename: str,
    content: bytes,
    artifact_type: str,
    media_type: str,
    metadata: dict[str, Any],
) -> str:
    ref = ArtifactRef(
        artifact_id=f"art_{uuid4().hex[:12]}",
        project_id=cycle.project_id,
        cycle_id=cycle.cycle_id,
        run_id=run_id,
        artifact_type=artifact_type,
        filename=filename,
        content_hash=sha256(content).hexdigest(),
        size_bytes=len(content),
        media_type=media_type,
        created_at=datetime.now(UTC),
        metadata=dict(metadata),
    )
    await vault.store(ref, content)
    return ref.artifact_id


async def task_source_repository(
    vault: Any, stored_artifacts: list[tuple[str, ArtifactRef]], named: Iterable[str]
) -> dict[str, Any] | None:
    """The ``source_repository`` input for one task of a source-backed run, or ``None`` for
    any other run. A path's current content is the squad's latest accepted emission for it, or
    the checkout's when the squad hasn't touched it. A path an earlier task removed (#2612) has
    none, and the view names it as removed."""
    manifest_id = next(
        (i for i, ref in stored_artifacts if ref.artifact_type == CHECKOUT_MANIFEST_TYPE), None
    )
    if manifest_id is None:
        return None
    _ref, raw = await retrieve_recorded(
        vault, manifest_id, what="the manifest of the product's checkout"
    )
    manifest = CheckoutManifest.from_json(raw)
    wanted = set(named) | set(manifest.instruction_paths)
    deleted = deleted_paths(stored_artifacts, skip_producers=REPAIR_TASK_TYPES)
    latest: dict[str, str] = {}
    for art_id, ref in stored_artifacts:
        if ref.filename not in wanted or ref.filename in manifest.held_back:
            continue
        # As the executor's own resolution reads the workspace: a banked emission is never
        # input, and a repair candidate is unaccepted until it is re-stored as the task's own.
        if banked_as(ref.metadata.get("emission_status")) is not None:
            continue
        if ref.metadata.get("producing_task_type", "") in REPAIR_TASK_TYPES:
            continue
        latest[ref.filename] = art_id
    for path in deleted:
        latest.pop(path, None)
    current = {}
    for path, art_id in latest.items():
        _ref, content = await retrieve_recorded(
            vault, art_id, what=f"the current content of {path}"
        )
        current[path] = content.decode("utf-8", errors="replace")
    return source_repository_input(manifest, current, named, deleted=deleted)
