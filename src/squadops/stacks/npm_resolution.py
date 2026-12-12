"""The date a scaffold's npm installs resolve to (#3377).

A scaffold's ``package.json`` names its direct dependencies and nothing fixes the ones beneath
them, so every install took whatever each of those had published last. On 2026-11-30 a release
of ``rollup`` published two minutes before CI's install failed main with no change of ours, and
a Campaign's baseline and its candidate, installed hours apart, could bundle different trees.

The scaffold now emits a project ``.npmrc`` whose ``before`` holds npm to the versions published
on or before one date. It travels with the tree, so every install of it resolves the same way:
the test runner's, the build check's, the route renderer's, the probe's, the skeleton gate's, the
rendered Dockerfile's and the delivered product's own.

A lockfile would be exact, and it isn't used: an offline expansion can't produce one, the sandbox
keeps ``package-lock.json`` out of a pinned workspace because an install rewrites it
(``sandbox/workspace.py``), and a frozen file an install rewrites would fail frozen integrity.

The date moves deliberately, with the dependency refresh, in a change that says so. The file is
frozen, so its bytes are in the reference contract and the verification scaffold's tree hash:
moving the date is a new reference contract version (``test_contract_derivation_reference``), one
regenerated tree hash and the context goldens, each by its own procedure.
"""

from __future__ import annotations

#: Every scaffold install resolves to versions published on or before this instant (UTC).
NPM_RESOLVED_BEFORE = "2026-12-01T00:00:00.000Z"

#: The file's name. npm reads it from the directory an install runs in.
NPMRC = ".npmrc"


def npmrc_content() -> str:
    """The scaffold's ``.npmrc``."""
    return (
        "# Installs take only versions published on or before this date, so two installs of this\n"
        "# tree resolve the same dependencies. A package added later than it needs the date moved.\n"
        f"before={NPM_RESOLVED_BEFORE}\n"
    )
