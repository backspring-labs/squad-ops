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
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from squadops.remote_execution.registry import WorkerRegistry
from squadops.remote_execution.workers import OperationState, UnknownOperation


async def withhold(registry: WorkerRegistry, operation_ids: Sequence[str], *, apply: bool) -> int:
    """Each operation named, in turn. Nothing is changed when any of them can't be: the first pass
    reads them all."""
    held, wrong = {}, []
    for operation_id in operation_ids:
        try:
            held[operation_id] = operation = await registry.operation(operation_id)
        except UnknownOperation:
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
    from squadops.bootstrap.secrets import secret_provider_for
    from squadops.config import load_config

    config = load_config(secret_provider_factory=secret_provider_for)
    pool = await create_pool(config.database().url, min_size=1, max_size=1)
    try:
        registry = WorkerRegistry(create_worker_registry_store("postgres", pool=pool))
        return await withhold(registry, args.operation, apply=args.apply)
    finally:
        await pool.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("operation", nargs="+", help="a stored operation's id")
    parser.add_argument("--apply", action="store_true", help="change them; without it, a preview")
    return asyncio.run(_main(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
