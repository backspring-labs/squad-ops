"""The rubrics a replay's outputs are read by (SIP-0110 §0.11; #2313), held as package data so
the runtime reads the same texts the box does (§5av, #3205).

Each file under ``replay_rubrics/`` is headed by its rubric's id and version, so an id names a
text, not a label: an experiment's manifest pins the rubric by that text's hash. A version is
kept beside the newer one for the results scored with it.
"""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path

RUBRIC_HEADER = re.compile(r"# Rubric `(?P<name>[^`@]+)@(?P<version>[^`]+)`")

#: Where the held rubrics live. A path, since the package is installed from its tree.
RUBRICS_DIR = Path(str(resources.files(__package__).joinpath("replay_rubrics")))


class RubricVersionNotHeld(ValueError):
    """A held rubric was named at a version no file holds: its outputs would be read by
    another version's text."""

    def __init__(self, rubric_id: str, name: str, versions: list[str]) -> None:
        self.rubric_id, self.name, self.versions = rubric_id, name, versions
        held = ", ".join("@" + v for v in versions)
        super().__init__(f"{name} is held at {held}; a version is read by its own text")


def held_rubric_text(rubric_id: str, directory: Path | None = None) -> str | None:
    """The text ``rubric_id``'s version names, or ``None`` for a label no rubric file holds.
    Raises :class:`RubricVersionNotHeld` for a held rubric at a version no file holds."""
    name, _, version = rubric_id.rpartition("@")
    held: dict[str, str] = {}
    for path in sorted((directory or RUBRICS_DIR).glob("*.md")):
        text = path.read_text(encoding="utf-8")
        header = RUBRIC_HEADER.fullmatch(text.partition("\n")[0])
        if header and header["name"] == name:
            held[header["version"]] = text
    if not held:
        return None
    if version not in held:
        raise RubricVersionNotHeld(rubric_id, name, sorted(held))
    return held[version]
