#!/usr/bin/env python3
"""Each stored document's fingerprint, and what a migration still has to say of it (SIP-0119 §6.5).

A JSON document whose shape changed has to be declared by a migration, or a rollback can't know that the
revision before may not read it. The rule is in ``infra/migrations/README.md``.

    python scripts/dev/stored_documents.py          # every document: its fingerprint, and who declares it
    python scripts/dev/stored_documents.py --init   # write the baseline (there is none yet)

It exits 1 when something is undeclared or misdeclared, and says what to add and where.

The baseline is written once: it is what every document looked like when the rule came. A change since is
declared by a migration, so ``--init`` refuses to write over it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# This checkout's code, whichever one the environment has installed.
sys.path[:0] = [str(REPO_ROOT / "src"), str(REPO_ROOT)]

from squadops.deploy.document_shapes import declared, fingerprints, problems  # noqa: E402

MIGRATIONS = REPO_ROOT / "infra" / "migrations"
BASELINE = MIGRATIONS / "stored_documents.baseline.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--init", action="store_true", help="write the baseline; none may exist")
    args = parser.parse_args()
    now = fingerprints()
    if args.init:
        if BASELINE.exists():
            sys.exit(f"{BASELINE} is there already, and is never written again: add a migration")
        BASELINE.write_text(json.dumps(now, indent=2) + "\n", encoding="utf-8")
    migrations = {p.name: p.read_text(encoding="utf-8") for p in MIGRATIONS.glob("*.sql")}
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    said = declared(migrations, baseline)
    for name, fingerprint in now.items():
        declares, where = said.get(name, ("nothing", "nobody"))
        differs = "" if fingerprint == declares else f"  DIFFERS: {declares}"
        print(f"{name:<48} {fingerprint:<22} {where}{differs}")
    wrong = problems(migrations, baseline, now)
    if wrong:
        print("", *wrong, sep="\n")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
