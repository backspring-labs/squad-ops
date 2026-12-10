"""What a TensorFold recipe pins on the engine's command line, and which recipe a running engine
is serving (SIP-0113 §10af, #3340; SIP-0111 §5.6).

The engine switch starts TensorFold from a recipe (``infra/tensorfold/recipes/``), and everything
the recipe pins for the server is on the container's command line: the checkpoint, the served id,
the window and every serve flag (``--drafter``, ``--parallel``). TensorFold 0.6.6 reports no
configuration of its own over HTTP (``/v1/models`` names the served id, and ``/tokenize`` the
window), so **the running container's command line is the effective configuration**: what the
engine is serving, read from the engine and not from a file's name.

Two recipes can share a served id and an image (production's single-stream recipe and its
``--parallel 2`` candidate do), so only the whole command line tells them apart. A recipe is the
running one when its command line equals the container's exactly, and its image is the
container's. A flag the recipe lacks, or one too many, is another configuration.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

#: Where the recipes live, from the repository root (the runtime image carries them at ``/app``).
RECIPES_DIR = Path("infra") / "tensorfold" / "recipes"
#: The port and key path the server is started with, inside its container.
SERVE_PORT = 8080
KEY_PATH = "/run/tensorfold_api_key"


def serve_args(recipe: Mapping[str, Any]) -> list[str]:
    """The server's command line for ``recipe``: what follows the image in ``docker run``."""
    return [
        "serve",
        str(recipe["checkpoint"]["container_path"]),
        "--name",
        str(recipe["served_id"]),
        "--host",
        "0.0.0.0",
        "--port",
        str(SERVE_PORT),
        "--context",
        str(recipe["context"]),
        "--api-key-file",
        KEY_PATH,
        *[str(f) for f in recipe["serve_flags"]],
    ]


@dataclass(frozen=True)
class KnownRecipe:
    #: The recipe's ``name``.
    name: str
    #: The path from the recipes' root, so a candidate reads as ``candidates/…``.
    path: str
    #: The recipe file's sha256: two files under one name are two recipes.
    sha256: str
    document: Mapping[str, Any]


def known_recipes(root: Path) -> list[KnownRecipe]:
    """Every recipe under ``root`` (``RECIPES_DIR`` from a checkout or the runtime image), each
    with its file's digest. A file that isn't a recipe (no ``name``, ``image`` or
    ``serve_flags``) is skipped."""
    out = []
    for path in sorted(root.rglob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        doc = yaml.safe_load(text) or {}
        if not isinstance(doc, dict) or not {"name", "image", "serve_flags"} <= set(doc):
            continue
        out.append(
            KnownRecipe(
                name=str(doc["name"]),
                path=str(path.relative_to(root)),
                sha256=hashlib.sha256(text.encode()).hexdigest(),
                document=doc,
            )
        )
    return out


def running_recipe(
    args: Sequence[str], image: str, recipes: Iterable[KnownRecipe]
) -> KnownRecipe | None:
    """The recipe whose command line is ``args`` exactly and whose image is ``image``, or ``None``
    when no recipe describes what runs."""
    return next(
        (
            r
            for r in recipes
            if str(r.document.get("image")) == image and serve_args(r.document) == list(args)
        ),
        None,
    )
