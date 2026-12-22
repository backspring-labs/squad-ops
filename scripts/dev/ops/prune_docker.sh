#!/usr/bin/env bash
# Reclaim Docker disk on a deploy box (#1465).
#
# On 2026-09-09 this box was at 65% of a 870G root with 1,795 dangling images and a 164.7GB
# build cache — five months of `rebuild_and_deploy.sh` accrual that nothing ever reclaimed.
# Each `all` deploy retags ~10 images and orphans the previous ten, so the growth is
# per-deploy and monotonic. A release line that deploys per tranche fills a disk on its own.
#
# WHAT THIS REMOVES, and nothing else:
#   * dangling images — untagged, unreferenced previous builds (`prune`, never `prune -a`);
#   * build cache above a cap, least-recently-used first. The cap counts every byte of the cache,
#     shared records included (#3634).
#
# WHAT IT NEVER TOUCHES, deliberately:
#   * TAGGED images — `-a` would evict the agent images, runtime-api and the sandbox env,
#     forcing a cold rebuild of everything for no disk that this script cannot already free;
#   * VOLUMES — `squadops-postgres`'s data lives in one. `docker volume prune` on a deploy
#     box is how a database is lost, and it is not in this script at any flag;
#   * CONTAINERS, running or stopped.
#
# SAFE DURING A VERIFICATION SET, which is why it may run unattended. The measured host must
# not move between the checkpoint and the counted set. A dangling image is untagged and
# unreferenced by definition, and the sandbox runs ONE tagged image pinned by each stack's
# environment contract (`squadops/sandbox/environment.py:28`) rather than building per-run
# images — so there is nothing a cycle reaches that this can remove. The only observable
# effect is that the next image build is slower.
#
#   prune_docker.sh              prune to the cap
#   prune_docker.sh --dry-run    report what would go, remove nothing
#
# Env: CACHE_CAP (default 20GB) — the build cache ceiling, kept most-recently-used first. Decimal
# units, as `docker buildx du` prints them. A run that leaves the cache over its cap fails.
set -euo pipefail

CACHE_CAP="${CACHE_CAP:-20GB}"
MODE="${1:-prune}"

say() { echo "[prune_docker] $*" >&2; }
die() { say "ERROR: $*"; exit 1; }

command -v docker >/dev/null || die "docker not on PATH"
docker info >/dev/null 2>&1 || die "cannot reach the docker daemon"

disk() { df -h / | awk 'NR==2 {print $3" used, "$4" free ("$5")"}'; }

# A size as docker prints it (12.74GB, 0B, 512kB), in bytes: decimal, as `docker buildx du` prints
# it. -1 for anything else, so a caller fails rather than counting an unread size as nothing.
SIZE_AWK='function bytes(s,  n, u) {
  if (s !~ /^[0-9]+(\.[0-9]+)?(B|kB|KB|MB|GB|TB)$/) return -1
  n = s + 0; u = s; sub(/^[0-9.]+/, "", u)
  if (u == "B") return n
  if (u == "kB" || u == "KB") return n * 1e3
  if (u == "MB") return n * 1e6
  if (u == "GB") return n * 1e9
  return n * 1e12
}'

gb() { awk -v b="$1" 'BEGIN { printf "%.2fGB", b / 1e9 }'; }

# One size and nothing else: a second word or a second line is refused, not dropped.
cap=$(printf '%s\n' "$CACHE_CAP" | awk "$SIZE_AWK"'
    { b = bytes($1); if (NF != 1 || b < 0) bad = 1 }
    END { if (bad || NR != 1) exit 1; printf "%.0f\n", b }') \
  || die "CACHE_CAP is '$CACHE_CAP', not a size like 20GB"

# The cache's total bytes and its shared bytes, read record by record. buildkit's keep-bytes options
# count a record's private bytes only, and parse 20GB as 20 GiB, so the cap given to them as it is
# let the shared bytes sit above it: 39 GB against a 20 GB cap on Docker 29, a second run reclaiming
# nothing (#3634). Pruning private records left the shared bytes where they were (12.74 GB before and
# after, 2026-12-20), so the private target is the cap less what is shared.
#
# A record is exactly a size and true or false. Anything else stops the run, before either prune when
# it is in the first read: a record counted wrong moves the target.
#
# The totals are approximate: docker prints each size rounded to four significant digits. Over 560
# records the total was 0.26 MB from docker's own byte count of 22 GB (2026-12-22).
cache_sizes() {
  docker buildx du --format '{{.Size}} {{.Shared}}' | awk "$SIZE_AWK"'
    { b = bytes($1)
      if (NF != 2 || b < 0 || ($2 != "true" && $2 != "false")) {
        print "unreadable cache record: " $0 > "/dev/stderr"; bad = 1; exit
      }
      total += b; if ($2 == "true") shared += b }
    END { if (bad) exit 1; printf "%.0f %.0f\n", total, shared }'
}

read_cache() {
  local sizes
  sizes=$(cache_sizes) || die "cannot read the build cache's size"
  set -- $sizes
  total=$1
  shared=$2
}

read_cache
dangling=$(docker images -f "dangling=true" -q | wc -l)
say "before: $(disk); dangling images: $dangling; build cache: $(gb "$total") ($(gb "$shared") shared), cap $(gb "$cap")"

if [ "$MODE" = "--dry-run" ]; then
  say "DRY RUN — nothing removed"
  # `--dry-run` is not a flag docker's prune accepts, so report the inputs rather than
  # inventing a preview that could disagree with what a real run would do.
  say "would run: docker image prune -f"
  if [ "$total" -gt "$cap" ]; then
    say "would run: docker builder prune -f --max-used-space <the cap less the shared bytes, read after the image prune>"
  else
    say "the build cache is within its cap: no builder prune"
  fi
  exit 0
fi

# Dangling images first: they hold references INTO the build cache, so pruning them before
# the cache is what makes the cache's space actually reclaimable. Run the other order and
# the image prune reports "Total reclaimed space: 0B" while the bytes stay pinned — measured
# on this box, and the reason this ordering is a comment rather than an accident.
docker image prune -f >/dev/null

read_cache
if [ "$total" -gt "$cap" ]; then
  keep=$((cap - shared))
  if [ "$keep" -lt 1 ]; then
    # 0 is no limit to docker, so the target is never below one byte.
    say "the shared bytes alone ($(gb "$shared")) are over the cap: every private byte goes"
    keep=1
  fi
  docker builder prune -f --max-used-space "$keep" >/dev/null
  read_cache
fi

say "after:  $(disk); dangling images: $(docker images -f 'dangling=true' -q | wc -l); build cache: $(gb "$total") ($(gb "$shared") shared)"
[ "$total" -le "$cap" ] || die "the build cache is $(gb "$total"), over its cap of $(gb "$cap") (#3634)"
