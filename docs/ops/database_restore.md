# Restoring a backup into the deploy: who decides, what stops, what is kept, and what is read after (#3582)

This covers putting a backup of the `squadops` database back in service on the deploy's box. That's needed after
the database was lost or damaged, and for a rollback whose migration the older code can't run on (the deploy
route's design, `sips/accepted/SIP-0119-Deploy-Route.md` §3.7). It doesn't cover the artifact vault, which no backup copies
(#3627).

**Rehearsed, not yet run on the deploy.** Section 9 records two rehearsals against a scratch deploy, of 2026-12-16 and
2026-12-23. No restore has been run into the deployment database.

## 1. Who decides

**A restore into the deploy is the owner's word, each time.** The request says what is damaged, since when, and what
still answers (`GET /health/infra`, `squadops projects list`, `squadops campaigns list --project <project>`), with
section 2's choice of backup. No route names the backups, so whoever doesn't have the deploy account's rights on the box
asks for that choice too. A rehearsal (section 9) needs no word, since it touches nothing in service.

**Section 5's readings exist only once the backup is restored.** They go to the owner before section 7 starts the
runtime, because the second of them asks the owner to decide each launch. A rehearsal gives them before the request.

## 2. What a backup holds, and which one to use

- **A backup is one database, `squadops`,** dumped by `scripts/dev/ops/backup_db.sh` with
  `pg_dump -Fc --no-owner`. It holds:
  - the cycle registry, the runs, the gate decisions, the Campaigns and their launch intents, and the memory
    store's rows;
  - **Prefect's state.** The Prefect server's connection URL names the same database.

  Keycloak's and Langfuse's databases are on the same Postgres and aren't in it. Keycloak's has its own dump and way back,
  by hand (`keycloak-operations.md` §3, §4).
- **It doesn't hold the artifact vault** (`data/artifacts`). Artifacts written after the backup stay in the vault
  (section 6; #3627).
- **Where the backups are:** `~/squadops-backups/squadops-<UTC time>.dump`, with the time in the name.
  - The nightly timer writes one at 04:00 US Eastern, and restores it into a scratch database to compare row counts
    as it does (`--verify`, `infra/systemd/squadops-backup.service:22`).
  - `scripts/dev/ops/rebuild_and_deploy.sh` writes one before each deploy (`:264-268`).
  - The seven newest are kept, so a day of deploys pushes the oldest nightly ones out.
- **Choose the newest backup taken before the damage.** A nightly one was proven when it was taken; a pre-deploy
  one wasn't. Either way its proof now is its restore: section 4's exit code and stderr. `backup_db.sh
  --verify-only` asks that a dump hold rows wherever the database in service does, and no more of them. So it can't
  vouch for one against a damaged database.

## 3. Stop everything that writes it

**First, the remote-execution worker's host stops its worker** (`STUDIO_WORKER_RUNBOOK.md`), since its sessions and
leases are rows in this database. Then:

```bash
docker compose stop runtime-api prefect-server max nat neo eve data bob han joi
docker exec squadops-postgres psql -U squadops -d postgres -Atc \
  "select count(*) from pg_stat_activity where datname = 'squadops'"    # 0, or section 4's rename is refused
```

- **On 2026-12-16 the runtime API and the Prefect server held the connections,** and an agent connects when it
  works.
- **Postgres stays up.** Keycloak and Langfuse use it.
- **Don't restore during the nightly backup's run** (04:00 US Eastern).
- **When the database still answers,** first record what `host_reboot.md` §1 records, with the state of each
  Campaign that isn't completed. Section 6 reads it again.

## 4. Keep what is there, then restore

```bash
STAMP=$(date -u +%Y%m%dt%H%M%Sz)
DUMP=~/squadops-backups/squadops-<the chosen time>.dump
docker exec squadops-postgres psql -v ON_ERROR_STOP=1 -U squadops -d postgres \
  -c "alter database squadops rename to squadops_before_restore_$STAMP" \
  -c "create database squadops owner squadops" \
  -c "revoke connect on database squadops from public" &&
docker exec -i squadops-postgres pg_restore -U squadops -d squadops --no-owner < "$DUMP"; echo "exit $?"
```

- **A refused rename ends the block, and nothing has changed.** Postgres refuses it while anything is connected. Find what
  is (`select pid, usename, application_name from pg_stat_activity where datname = 'squadops'`), stop it, and run the block
  again. Until 2026-12-23 the block went on to `pg_restore`. Tried on a throwaway server with one session open and one table
  emptied, that put 529 of the backup's rows into the database still in service, and kept nothing under another name.
- **The stamp is in lower case.** Postgres makes an unquoted name lower case, and section 8's `pg_dump` takes the name as it
  is typed.
- **The database in service is renamed, never dropped.** Section 6 reads it, and it is section 8's way back. It
  doubles the database's room on disk: 1.6 GB on 2026-12-16, with the disk's floor at #3581.
- **The other roles are shut out of it again.** A new database lets every role connect, the integration tests' among them,
  and those tests delete rows (#1180). Tried on 2026-12-22 on a throwaway server of the deploy's version: without the
  `revoke`, another service's role wrote to the restored database. With it, the server refuses each of them.
- **The restore is good when `pg_restore` exits 0 and writes nothing to stderr.** `backup_db.sh` reads it the same
  way (`:76-88`), and a corrupt dump exits 1.

## 5. Read the restored database before the runtime starts

The runtime acts on what it finds when it starts, so these are read first.

| # | read | what it means |
|---|---|---|
| 1 | The image's migrations (`docker run --rm --network none --entrypoint ls squad-ops-runtime-api /app/infra/migrations`) against the database's (`select filename from _schema_migrations`) | A file the database lacks is applied at start, in name order (`src/squadops/api/runtime/migrations.py:59-76`): the backup is older than the image. **A file the database has and the image lacks means the backup is newer than the image, and the runtime doesn't refuse that. It skips the file (`:59-65`).** Restore under the revision that took the backup (the deploy route's design, §3.7). From migration 2306 on, a file's `-- rollback:` line says whether the revision before it runs on the migrated database (`infra/migrations/README.md`) |
| 2 | What the start launches: `select i.launch_id, i.campaign_id, i.created_at from campaign_launch_intents i join campaigns c using (campaign_id) where i.state = 'pending' and c.state <> 'completed'` | The runtime launches each one when it starts (SIP-0109 §12b; the same query, `adapters/cycles/postgres_campaign_registry.py:131-137`). If the kept database shows it launched after the backup, it would launch a second time. The owner decides each one before the start |
| 3 | Runs that hadn't ended: `select run_id, cycle_id, status, started_at from cycle_runs where status not in ('completed', 'failed', 'cancelled')` | Each was in flight when the backup was taken. At start the runtime names each cycle stranded between workloads, with its recovery command (#481), as it does after a reboot (`host_reboot.md` §5) |

### The held-out plays that were emptied are emptied again

**Do this after every restore, before section 7 starts the runtime.** On 2026-12-22 the owner had the content of eight
stored held-out plays removed from the deploy for good (#3535, #3662). A backup from before that still holds it, so
restoring one brings it back into the database. Nobody works on the restored deploy until this has run.

```bash
MAIN=<a checkout of main>
docker compose run --rm --no-deps -T --entrypoint python -e PYTHONPATH=/main/src:/main \
  -v "$MAIN/src:/main/src:ro" -v "$MAIN/adapters:/main/adapters:ro" \
  -v "$MAIN/scripts/dev/withhold_stored_plays.py:/main/withhold.py:ro" runtime-api /main/withhold.py --apply \
  rop-7ac63fe96af14bc890a5596e6f53e75e rop-a7792f20bee14920ad4600a3df1690ef \
  rop-4bb3e03b75d34f66bf1b56354debaa06 rop-afb8c9040f684951bd111f2f2f35ff29 \
  rop-5f4922c8ff3448e58f23c0927f2deebf rop-039d2db3a6c947529308e9035d2a6517 \
  rop-9bec3e19a19e48429868ec886f736ec8 rop-c8280a13605f486aba85d20565aea586
```

- **It is done when it exits 0 and each of the eight reads `withheld` or `was withheld already`.** On a backup from after
  the removal it changes nothing. It prints ids, and never what a play held.
- **It takes its code from main and not from the image,** because an older revision's image doesn't have the rule.
- **Rehearsed on 2026-12-22** on a throwaway server, with the oldest backup there was (2026-12-20). All eight held their
  steps, checks and evidence after the restore, and none did after the command. The other 521 stored plays were unchanged.
- **The backups themselves aren't edited.** They expire as section 2 says: the seven newest are kept.
- **No other copy of the content is to be kept.** One was found on 2026-12-23, left behind by the rehearsal of
  2026-12-16 (section 9), and deleted on 2026-12-25 with the owner's word (#3775).

## 6. What was written after the backup

Read from the kept database (`squadops_before_restore_<stamp>`) when it still answers, and list it in the
restore's record.

- **The rows newer than the backup's time** are gone from service, and the kept database is their only record:
  `cycle_registry.created_at`, `cycle_runs.started_at`, `cycle_gate_decisions.decided_at`, `campaigns.updated_at`
  and `campaign_launch_intents.created_at`. Prefect's flow runs go back with them.
- **Their artifacts stay in the vault,** in its `_index.json` with no row pointing at them. A restored row's artifacts
  are still there: the rehearsal read a restored cycle's artifact list and downloaded one.
- **Each Campaign's branch in the managed clones moves back to its restored row** when the runtime starts. The
  re-sync moves any ref that disagrees with its row (`src/squadops/campaigns/campaign_branch.py:327-365`, SIP-0109
  §24cd). So a promotion made after the backup leaves its commit in the clone, off the branch. Nothing is pushed
  (`:26`).
- **Messages already queued for the agents** can name work the restored database doesn't know. Read the queues
  before the agents start: `docker exec squadops-rabbitmq rabbitmqctl list_queues name messages`. A queue that isn't
  empty is named in the record, and what happens to it is part of the owner's word for the restore.

## 7. Start, and read it as restored

```bash
docker compose up -d runtime-api prefect-server
docker logs squadops-runtime-api 2>&1 | grep -E 'Applied migration|Failed to apply migrations'
```

- **A failed migration doesn't stop the runtime.** `src/squadops/api/runtime/main.py:343-356` logs it and goes on. So the log is
  read first: a `Failed to apply migrations` line means stopping the runtime and going back (section 8).
- **Then the agents,** `docker compose up -d max nat neo eve data bob han joi`, and then the worker's host starts
  its worker.

**It is restored when:**
- `pg_restore` exited 0 with nothing on stderr;
- the eight held-out plays were emptied again before the runtime started (section 5);
- the log shows the migrations section 5's row 1 expected, and no failure;
- `host_reboot.md` §4's five reads answer as its table says, and `verify_loaded.py` passes;
- the newest cycle in the backup reads through the API: the cycle, its runs, its artifact list and one artifact's
  download (`squadops cycles show`, `squadops runs list`, `squadops artifacts list`).

## 8. The way back, and when the kept database goes

- **To undo, before anything new is written:** stop the same services as section 3, then
  `alter database squadops rename to squadops_restored_<stamp>` and
  `alter database squadops_before_restore_<stamp> rename to squadops`, and start them again.
- **The kept database is dropped on the owner's word,** once the restore is accepted, and after it is dumped:
  `( umask 077; docker exec squadops-postgres pg_dump -U squadops -d squadops_before_restore_<stamp> -Fc --no-owner >
  ~/squadops-backups/before-restore-<stamp>.dump )`. Section 6's record survives in that dump, and the nightly
  prune leaves it alone, since the prune deletes only `squadops-*.dump` files.
- **A dump is for the deploy's account alone.** It holds what the routes withhold, a held-out scenario's steps among it.
  `umask 077` lets no other account on the box read the file.

## 9. A rehearsal, and the two so far

**A rehearsal restores a backup into a scratch deploy and starts the runtime against it, touching nothing in
service.** It is how a backup, a revision's migrations or this page are tried. The deploy route's `rehearse` action
is the same steps (§3.8).

**Its copy of the database stays in memory, so that nothing of it is left.** The copy holds whatever the database holds,
a private product's text and held-out evidence included. Started like this, the scratch Postgres loses its data when
it stops. It takes about 3 GB of memory.

```bash
docker network create --internal scratch-net                    # docker network rm scratch-net, at the end
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"               # this rehearsal's own
docker run -d --rm --name scratch-pg --network scratch-net --tmpfs /var/lib/postgresql/data:size=8g \
  -e POSTGRES_USER=squadops -e POSTGRES_PASSWORD -e POSTGRES_DB=squadops postgres:15
```

Without `--tmpfs` the image keeps its data in a volume, and `docker rm -f` leaves that behind, where no retention
reaches it. The rehearsal of 2026-12-16 left a whole copy that way, with section 5's eight plays in it (#3775).

The scratch deploy of 2026-12-16:
- **A Docker network made with `--internal`,** so nothing on it reaches a live service.
- **A Postgres from the deploy's own image on it,** with the backup restored into it as section 4 restores it.
- **A runtime API from the deploy's own image on it,** with the database URL pointed at the scratch Postgres.
  - Auth, the duty scheduler and remote execution are off.
  - The queue, the cache, the model server, Langfuse, telemetry, the identity provider and the sandbox are each
    pointed at a name that doesn't resolve.
  - The vault is mounted read-only.
  - It is read with `docker exec`, since an internal network publishes no port.

**Why everything else is pointed away:** at start the runtime drains pending launch intents (section 5, row 2), and
it reaches the queue, the cache and the model server. A scratch runtime pointed at the live ones would act on the
deploy's.

### 2026-12-16

The backup was 2026-12-16 04:00 US Eastern, 952 MB, under the deploy of `e07f8251`.

| read | result |
|---|---|
| `pg_restore` | Exit 0 in 57 s, nothing on stderr |
| Rows, the restore's against the deploy's at the same minute | Equal in each of the seven tables read: 1,276 cycles, 2,610 runs, 1,102 gate decisions, 2,621 Prefect flow runs, 180 Campaigns, 4,872 authoring envelopes and 102 migrations. Nothing ran between the backup and the reading |
| Migrations | 102 in the image and 102 in the database: none to apply, none unknown to the image |
| The runtime's start | `/health` answered 200, 3 s after its container started |
| Through its API | The projects, the newest cycle, its 2 runs, its artifact list, one artifact's record and its download: 200 each |
| Its log | No migration applied, none failed. One cycle named stranded between workloads, the same one the deploy's own start named on 2026-12-13. 93 errors, each `campaign_branch_resync_failed`: the managed clones weren't mounted, and their remotes didn't resolve |
| Section 5's row 2, on the same data | Nothing to launch: the 6 pending intents all belong to completed Campaigns |

### 2026-12-23: the way back, and a backup older than the image

On a throwaway Postgres 15 with no network and its data in memory. The backup of 2026-12-23 was in service, with one table
added after it. The backup of 2026-12-21 was restored over it by this page's own commands.

| read | result |
|---|---|
| Section 4 | Exit 0 in 54 s, nothing on stderr. The kept database held what had been in service: every row of 103 tables, compared by hash |
| Who may connect | The integration tests' role and another service's are refused by both databases |
| Section 8's dump of the kept database | Exit 0 in 80 s, 948 MB |
| **The way back** | Its two renames, and the 103 tables read as before the restore, the added one among them. The other roles are still refused |
| **A backup older than the image** | 102 migrations in it and 105 in the deployed image (`5e7b0a4ae`). The runtime answered `/health` 3 s after its start, applied the three, and logged no error |
| Through its API | The projects, the newest cycle, its 2 runs, its 37 artifacts, one artifact's record and its download: 200 each |

**Not yet read:** a restore into the deployment database itself, with the services stopped and started around it.

## 10. What this page leaves to others

- **The artifact vault's backup:** #3627.
- **A copy off the box:** the backups are on the box's one disk (#3627). Where else they go is the owner's call.
- **A rollback that crosses a migration, and the deploy route's own restore:** `sips/accepted/SIP-0119-Deploy-Route.md`
  §3.7, and #3532.
- **A reboot of the whole host:** `host_reboot.md`.
