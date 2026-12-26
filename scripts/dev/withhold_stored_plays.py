#!/usr/bin/env python3
"""Take a held-out scenario and what its play found out of plays stored before #3535.

# Platform: any box that runs the runtime, inside its runtime-api container.

A reviewer's play leaves only a digest in the queue once it is settled (SIP-0113 §10aj). A play
queued before that rule keeps its whole scenario and result. This applies the same rule to the
operations named, by the registry's own code. It takes the scenario's id as well, since nothing
held an id to be a code then, and the names the play was queued under, which could be made from
that id (#3662). It prints operation ids, never what a play holds.

**It can't be undone from the database.** Only a backup taken before it still has the content, so
it is run again after every restore (``docs/ops/database_restore.md`` §5). It previews unless it
is given ``--apply``.

    docker cp scripts/dev/withhold_stored_plays.py squadops-runtime-api:/tmp/
    docker exec -w /app squadops-runtime-api python /tmp/withhold_stored_plays.py <operation id>...
    docker exec -w /app squadops-runtime-api python /tmp/withhold_stored_plays.py --apply <id>...

``--listed`` takes the ids from ``withheld_plays.txt`` beside it, which is what a restore needs. One
of those that the database doesn't have holds nothing in it, so it is said and isn't an error.
``--database`` names a database this process may use without a password, as the deploy service's
restore does from inside the database's own network (SIP-0119 §3.7).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.workers import OperationState, UnknownOperation

LISTED = Path(__file__).with_name("withheld_plays.txt")


def listed(path: Path = LISTED) -> list[str]:
    """The operations whose content the owner had taken out for good."""
    lines = (line.partition("#")[0].strip() for line in path.read_text().splitlines())
    return [line for line in lines if line]


async def withhold(
    registry: WorkerRegistry,
    operation_ids: Sequence[str],
    *,
    apply: bool,
    absent_is_fine: bool = False,
) -> int:
    """Each operation named, in turn. Nothing is changed when any of them can't be: the first pass
    reads them all."""
    held, wrong = {}, []
    for operation_id in operation_ids:
        try:
            held[operation_id] = operation = await registry.operation(operation_id)
        except UnknownOperation:
            if absent_is_fine:
                print(f"{operation_id}  isn't in this database")
                continue
            wrong.append(f"{operation_id}: no such operation")
            continue
        if operation.state is not OperationState.SETTLED:
            wrong.append(f"{operation_id}: {operation.state.value}, not settled")
    if wrong:
        print("\n".join(["nothing was changed:", *wrong]), file=sys.stderr)
        return 1
    for operation_id, operation in held.items():
        if not apply:
            print(
                f"{operation_id}  settled {operation.settled_at:%Y-%m-%d %H:%M}Z  would be withheld"
            )
            continue
        changed = await registry.withhold_operation(operation_id)
        print(f"{operation_id}  {'withheld' if changed else 'was withheld already'}")
    return 0


async def _main(args: argparse.Namespace) -> int:
    from adapters.persistence.pool import create_pool
    from adapters.remote_execution.factory import create_worker_registry_store

    if args.database:
        address = args.database
    else:
        from squadops.bootstrap.secrets import secret_provider_for
        from squadops.config import load_config

        address = load_config(secret_provider_factory=secret_provider_for).database().url
    pool = await create_pool(address, min_size=1, max_size=1)
    try:
        registry = WorkerRegistry(create_worker_registry_store("postgres", pool=pool))
        return await withhold(
            registry,
            listed() if args.listed else args.operation,
            apply=args.apply,
            absent_is_fine=args.listed,
        )
    finally:
        await pool.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("operation", nargs="*", help="a stored operation's id")
    parser.add_argument("--listed", action="store_true", help=f"those in {LISTED.name}")
    parser.add_argument("--database", help="an address with no password in it, for this one use")
    parser.add_argument("--apply", action="store_true", help="change them; without it, a preview")
    args = parser.parse_args(argv)
    if bool(args.operation) == args.listed:
        parser.error("name the operations, or give --listed")
    return asyncio.run(_main(args))


if __name__ == "__main__":
    sys.exit(main())
