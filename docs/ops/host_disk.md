# The box's disk floor

The Spark runs under a disk floor of 150 GB free (`squadops.campaigns.box.DISK_FLOOR_BYTES`). This page says what
reads the floor, what restores it, and who removes what (#3581).

## What reads the floor

| reader | what it says |
|---|---|
| `squadops doctor local-spark --check disk` | Fails under the floor, with the free space, the shortfall, and the size of each directory the profile names (`disk_floor.holders` in `config/profiles/bootstrap/local-spark.yaml`), largest first |
| `squadops doctor <profile> --check leftovers` | Warns, on any box and above the floor too, about what finished work left: more than 20 worktrees, or any with no commit of the last 14 days, temporary folders of 5 GB or more (under the account's own temporary folder and `/tmp`, which are two on a Mac), unnamed volumes that no container uses, and helper processes that outlived what started them (#3881). It removes nothing |
| `GET /health/host` | The free space (`host.disk_root_available_bytes`), and `verdicts.disk.state`: `ok` or `below_floor` |

**Without the deploy account's rights on the box** (its container engine, and its home directory), only the second can be
read. Whoever doesn't have them asks for the rest of this page, with that reading: what holds the space, and the reclaim.

A Campaign's launch isn't refused under the floor. The floor is a margin, and a Campaign's own writes are small
beside it. Run the doctor before a counted window and after a line's last deploy.

## What restores it

1. **The Docker reclaim:** `./scripts/dev/ops/prune_docker.sh` (`--dry-run` first). It removes dangling images and
   build cache above its cap, and nothing else. A weekly timer runs it. Any operator may run it at any time, a
   counted window included.

   **The cap,** 20 GB unless `CACHE_CAP` says otherwise, counts every byte of build cache, the records it shares
   included, in decimal units as `docker buildx du` prints them. Docker's own option counts a record's private
   bytes only, so the script gives it the cap less the shared bytes (#3634). A run that leaves the cache over its
   cap fails and says by how much. When the shared bytes alone are over it, every private byte goes and the run
   still fails: what holds the rest is then a decision, not a reclaim.

   **The total is approximate.** Docker prints each record's size rounded to four significant digits, and the script
   adds those up. Over 560 records on 2026-12-22 the total was 0.26 MB from Docker's own byte count of 22 GB. So a
   cache that close to its cap can read as either side of it.

   **An input it can't read stops the run:** a `CACHE_CAP` that isn't exactly one size, or a record that isn't exactly
   a size and `true` or `false`. Both are read before anything is pruned. The records are read again after the images
   go, and one that has become unreadable then stops the run before the cache is pruned.
2. **If the box is still under the floor,** the reclaim has nothing left to take, and the space is held by what the
   doctor names. Removing any of it is the owner's decision. Nobody else removes a checkpoint, an image with a tag,
   a log directory or a backup.

## What holds the space, and how each comes back

| what | where | comes back by |
|---|---|---|
| Model checkpoints | `~/tensorfold/hf` | `python scripts/dev/ops/tensorfold_install.py <recipe>` fetches a recipe's checkpoint and drafter again at the recipe's pinned revisions. It is idempotent, and `--dry-run` says what is missing. A checkpoint no committed recipe names doesn't come back this way |
| Images with a tag | Docker (`docker system df -v`) | `./scripts/dev/ops/rebuild_and_deploy.sh all` rebuilds the deploy's own. An engine's image is rebuilt by its install script |
| Deploy logs and pre-deploy backups | `~/squadops-deploy-logs` | They don't. A removed log or backup is gone |
| The Atlas engine's directory | `~/atlas` | Its own install, if the engine returns |

**Before a checkpoint goes,** check that no recipe the deploy serves on names it. The profile's
`inference_engine.recipe` is production's, and the comment above it in the profile names the control recipe kept
beside it. A candidate recipe's checkpoint can go and come back. Production's can't go while the deploy serves on it.
