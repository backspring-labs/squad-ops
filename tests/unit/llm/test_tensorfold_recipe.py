"""Which recipe a running TensorFold engine is serving (#3340, SIP-0113 §10af).

What bug would these catch?
- Production's single-stream recipe and its `--parallel 2` candidate read as one: they share a
  served id and an image, so only the whole command line tells them apart.
- A command line one flag short of, or one flag past, a recipe's read as that recipe.
- A file under the recipes' directory that isn't a recipe read as one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from squadops.llm.tensorfold_recipe import (
    RECIPES_DIR,
    known_recipes,
    running_recipe,
    serve_args,
)

pytestmark = pytest.mark.domain_telemetry

ROOT = Path(__file__).resolve().parents[3]


def _by_path(known):
    return {k.path: k for k in known}


def test_the_repositorys_two_production_recipes_are_told_apart_by_their_command_lines():
    known = _by_path(known_recipes(ROOT / RECIPES_DIR))
    single, parallel = known["qwen27b-nvfp4.yaml"], known["candidates/qwen27b-nvfp4-parallel2.yaml"]
    assert single.document["served_id"] == parallel.document["served_id"]
    assert single.document["image"] == parallel.document["image"]
    image = str(parallel.document["image"])

    assert running_recipe(serve_args(parallel.document), image, known.values()) is parallel
    assert running_recipe(serve_args(single.document), image, known.values()) is single
    assert single.sha256 != parallel.sha256


@pytest.mark.parametrize(
    "change",
    [lambda a: [*a, "--seed", "7"], lambda a: a[:-1], lambda a: a],
    ids=["a-flag-too-many", "a-flag-short", "another-image"],
)
def test_a_command_line_or_image_no_recipe_names_exactly_is_no_recipe(change):
    known = _by_path(known_recipes(ROOT / RECIPES_DIR))
    parallel = known["candidates/qwen27b-nvfp4-parallel2.yaml"]
    args = change(serve_args(parallel.document))
    image = str(parallel.document["image"]) if args != serve_args(parallel.document) else "other:1"

    assert running_recipe(args, image, known.values()) is None


def test_a_yaml_file_that_isnt_a_recipe_is_skipped(tmp_path):
    (tmp_path / "notes.yaml").write_text("purpose: notes\n")
    (tmp_path / "r.yaml").write_text(
        "name: r\nimage: i\nserve_flags: []\nserved_id: s\ncontext: 8\n"
        "checkpoint: {container_path: /c}\n"
    )

    assert [k.path for k in known_recipes(tmp_path)] == ["r.yaml"]


@pytest.mark.parametrize(
    "path", [k.path for k in known_recipes(ROOT / RECIPES_DIR)], ids=lambda p: p.rsplit("/", 1)[-1]
)
def test_every_repository_recipe_reads_as_itself_and_no_other(path):
    """2.10 Phase 0 adds a candidate per arm (1.3.7's, Flash Next's). Bug caught: a new recipe whose
    command line and image match another's, so the deploy record and each replay arm's identity
    name the wrong engine; or one the reader skips as not a recipe, so its arms read as no recipe."""
    known = _by_path(known_recipes(ROOT / RECIPES_DIR))
    recipe = known[path]

    found = running_recipe(
        serve_args(recipe.document), str(recipe.document["image"]), known.values()
    )

    assert found is recipe
