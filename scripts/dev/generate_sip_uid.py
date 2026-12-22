#!/usr/bin/env python3
"""Print a new ``sip_uid`` for a SIP draft, in the registry's own form (#3385).

The form is the indexer's: ``new_sip_uid`` in ``scripts/maintainer/cleanup_sip_registry.py``, the
clock at 100 ns resolution written as digits, and unique among the uids ``sips/registry.yaml``
holds. This script mints nothing of its own, so the two can't drift apart.

A draft may also leave ``sip_uid`` out: ``cleanup_sip_registry.py --index-proposals`` stamps one
into the file when it writes the proposal's registry row.

It needs the project's venv and nothing else. It used to need ``ulid-py``, which no bootstrap
installs, and printed a ULID: the form fourteen SIPs of 2025-11 to 2026-01 carry. The indexer has
minted digits since 2026-09 (#1144), and a uid never changes once a SIP has it.

Usage: generate_sip_uid.py [count]      (count: how many to print, 1 or more; default 1)
"""

from __future__ import annotations

import sys
from pathlib import Path

USAGE = "usage: generate_sip_uid.py [count]   (count: how many uids to print, 1 or more)"

_MAINTAINER = Path(__file__).resolve().parents[1] / "maintainer"
if str(_MAINTAINER) not in sys.path:
    sys.path.insert(0, str(_MAINTAINER))

try:
    import cleanup_sip_registry as cleanup  # noqa: E402 — the path insert above
    import yaml  # noqa: E402
except Exception as e:  # an interpreter the project doesn't support fails here in its own way
    raise SystemExit(
        f"generate_sip_uid: this Python can't load the registry tools ({type(e).__name__}: {e}). "
        "Run it with the project's venv: .venv/bin/python scripts/dev/generate_sip_uid.py"
    ) from e


def registered_uids(registry_file: Path) -> set[str]:
    """Every uid the registry holds.

    A registry that can't be read, or that lists no SIP, is an error: a uid minted against
    nothing has been checked against nothing.
    """
    try:
        registry = yaml.safe_load(registry_file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise SystemExit(f"generate_sip_uid: cannot read {registry_file}: {e}") from e
    sips = registry.get("sips") if isinstance(registry, dict) else None
    if not sips:
        raise SystemExit(
            f"generate_sip_uid: {registry_file} lists no SIP, so a new uid can't be checked "
            "against it"
        )
    return {str(sip["sip_uid"]) for sip in sips if sip.get("sip_uid")}


def mint(count: int, existing: set[str]) -> list[str]:
    """``count`` new uids, each unique among ``existing`` and among the ones minted before it."""
    known = set(existing)
    minted: list[str] = []
    for _ in range(count):
        uid = cleanup.new_sip_uid(known)
        known.add(uid)
        minted.append(uid)
    return minted


def main(argv: list[str]) -> int:
    if len(argv) > 1 or (argv and not (argv[0].isdigit() and int(argv[0]) >= 1)):
        print(USAGE, file=sys.stderr)
        return 2
    count = int(argv[0]) if argv else 1
    for uid in mint(count, registered_uids(cleanup.REGISTRY_FILE)):
        print(uid)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
