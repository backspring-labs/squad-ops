#!/usr/bin/env bash
# Back up the deployment Postgres, and prove the backup restores (#1181).
#
# On 2026-08-30 `pytest tests/integration` emptied cycle_gate_decisions (291 rows) because
# the suite defaulted to the deployment database. There were no backups of any kind —
# archive_mode off, no dumps on disk — so three rows were reconstructed from a terminal
# transcript and ~288 were simply gone. This exists so that is recoverable next time.
#
# The database holds the cycle registry, run history, gate decisions and verification
# summaries: the evidence base every release record and A/B artifact is written from, and
# none of it is reproducible once the deploy it came from moves on.
#
#   backup_db.sh                 take a dump, prune old ones
#   backup_db.sh --verify        take a dump, then RESTORE it into a scratch database and
#                                compare row counts — a backup nobody has restored is a
#                                hypothesis, not a backup. A Campaign may be writing meanwhile
#   backup_db.sh --verify-only   verify the newest existing dump without taking a new one
#
# Env: BACKUP_DIR (default ~/squadops-backups), KEEP_DAILY (7), CONTAINER (squadops-postgres)
set -euo pipefail

# A dump holds what the routes withhold, a held-out scenario's steps among it. So the account that
# makes one is the only account that reads it, whatever the home folder above it allows.
umask 077

BACKUP_DIR="${BACKUP_DIR:-$HOME/squadops-backups}"
KEEP_DAILY="${KEEP_DAILY:-7}"
CONTAINER="${CONTAINER:-squadops-postgres}"
DB="${DB:-squadops}"
DB_USER="${DB_USER:-squadops}"
VERIFY_DB="squadops_restore_check"

MODE="${1:-dump}"
# Logs go to stderr: take_dump echoes the dump PATH on stdout for command substitution,
# so a log line on stdout would be captured as part of the filename.
say() { echo "[$(date -Is)] $*" >&2; }
die() { echo "ERROR: $*" >&2; exit 1; }

[ -n "$(docker ps --filter "name=^${CONTAINER}$" --filter status=running -q)" ] \
  || die "$CONTAINER is not running"
mkdir -p "$BACKUP_DIR"

take_dump() {
  local stamp out
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  out="$BACKUP_DIR/${DB}-${stamp}.dump"
  say "dumping $DB -> $out"
  # -Fc (custom format) so pg_restore can be selective; --no-owner keeps it restorable
  # into a scratch database owned by someone else, which is what --verify needs.
  docker exec "$CONTAINER" pg_dump -U "$DB_USER" -d "$DB" -Fc --no-owner > "$out"
  [ -s "$out" ] || { rm -f "$out"; die "dump came out empty — refusing to keep it"; }
  say "wrote $(du -h "$out" | cut -f1)"
  echo "$out"
}

prune() {
  local n
  n=$(ls -1t "$BACKUP_DIR"/${DB}-*.dump 2>/dev/null | tail -n +$((KEEP_DAILY + 1)) | wc -l)
  if [ "$n" -gt 0 ]; then
    ls -1t "$BACKUP_DIR"/${DB}-*.dump | tail -n +$((KEEP_DAILY + 1)) | xargs -r rm -f
    say "pruned $n dump(s), keeping $KEEP_DAILY"
  fi
}

# Row counts for the tables whose loss actually costs evidence, in one line. Compared across the
# restore so a dump that restores STRUCTURE but no rows fails instead of passing.
COUNTED="cycles, runs, gate decisions"
COUNT_SQL="select (select count(*) from cycle_registry), (select count(*) from cycle_runs),
                  (select count(*) from cycle_gate_decisions);"

counts() { docker exec "$CONTAINER" psql -U "$DB_USER" -d "$1" -t -A -F ' ' -c "$COUNT_SQL"; }

# Whether every restored count is one the database held while the dump was made (#3741). Rows are
# only added to these tables, and a Campaign adds some while the dump runs. So the counts before
# the dump and after it are the two ends, and with nothing writing they are equal.
#
# With no count from before, the dump is an older one: a table that has rows now must have some in
# the restore, and no more than now.
held() { # held <before, or nothing> <restored> <after>
  awk -v low="$1" -v got="$2" -v high="$3" 'BEGIN {
    n = split(high, h, " ")
    if (n == 0 || split(got, g, " ") != n || (low != "" && split(low, l, " ") != n)) exit 1
    for (i = 1; i <= n; i++) {
      least = low == "" ? (h[i] > 0) : l[i]
      if (g[i] < least || g[i] > h[i]) exit 1
    }
  }'
}

verify() { # verify <dump> [<the counts before it was made>]
  local dump="$1" before="${2:-}"
  [ -f "$dump" ] || die "no dump to verify"
  say "verifying $dump by restoring into $VERIFY_DB"
  local after restored
  after=$(counts "$DB")

  docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres -q \
    -c "drop database if exists $VERIFY_DB;" -c "create database $VERIFY_DB;"
  # pg_restore's exit code is checked, not discarded. An earlier revision had `|| true`
  # here on the guess that it warns about extensions it cannot own; measured against this
  # database a clean restore exits 0 with EMPTY stderr, and a corrupt dump exits 1 — so the
  # code is a reliable signal and swallowing it made the whole verification decorative.
  # A truncated dump was reported "verified" because its errors were discarded and the
  # cycle tables happened to fit in the surviving bytes.
  local err rc=0
  err=$(docker exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$VERIFY_DB" --no-owner < "$dump" 2>&1) || rc=$?
  if [ "$rc" -ne 0 ] || grep -q "error:" <<<"$err"; then
    docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres -q -c "drop database if exists $VERIFY_DB;" || true
    head -5 <<<"$err" >&2
    die "pg_restore failed (exit $rc) — this dump is NOT a usable backup"
  fi
  restored=$(counts "$VERIFY_DB")
  docker exec "$CONTAINER" psql -U "$DB_USER" -d postgres -q -c "drop database if exists $VERIFY_DB;"

  say "$COUNTED in service: ${before:+$before before the dump, }$after now"
  say "$COUNTED restored:   $restored"
  held "$before" "$restored" "$after" \
    || die "RESTORE MISMATCH — the dump does not reproduce the database"
  if [ -n "$before" ]; then
    say "restore verified: the dump holds the rows the database had while it was made"
  else
    say "restore verified: the dump holds rows wherever the database does, and no more of them"
  fi
}

case "$MODE" in
  dump)        d=$(take_dump); prune ;;
  --verify)    before=$(counts "$DB"); d=$(take_dump); prune; verify "$d" "$before" ;;
  --verify-only)
               d=$(ls -1t "$BACKUP_DIR"/${DB}-*.dump 2>/dev/null | sed -n 1p) || true
               [ -n "${d:-}" ] || die "no dumps in $BACKUP_DIR"
               verify "$d" ;;
  *)           die "usage: $0 [--verify|--verify-only]" ;;
esac
say "done"
