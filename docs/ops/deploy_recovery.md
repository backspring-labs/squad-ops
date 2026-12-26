# Recovering a deploy (SIP-0119 §3.2)

For whoever finds the deploy broken. The deploy service serves this page at `GET /api/v1/deploys/procedure`,
and answers while the runtime, the realm and the database are down.

## 1. Read what is wrong

```bash
squadops deploys current
squadops deploys show <record>      # the record `current` names under "recovery is needed"
```

| `current` says | meaning | do |
|---|---|---|
| nothing is running, no recovery needed | the revision in service is the verified one | nothing here. The fault is elsewhere |
| a record `waiting_for_verification` | it was deployed, and nobody has read it | have it verified (section 2) |
| a record `not_matched` | what runs isn't what the commit holds | read `show`, then roll back (section 3) |
| a record `failed` or `interrupted` | a step ended badly, or the service stopped in the middle | roll back (section 3) |
| `running`, and overdue | a step hangs | roll back: the rollback ends the step first |
| a restore isn't finished, and what it still owes | a rollback replaced the database and stopped before the restored one was fit to use | roll back again (section 3). It goes on from there, and needs no new authorization |
| the database is closed to writers | the service holds everything out while it works, or stopped as it did | roll back. Never open it by hand while the service runs |

**Nothing is carried on by itself.** After a failure the box stays held, and no cycle starts, until a
rollback or a verification.

## 2. Have it verified

`squadops deploys verify <record>`, by another client than the one that asked for the deploy. It reads the
images, every framework file in the containers, the migrations and the health checks, against the commit.
When it reads `matched` the box goes back to the squad.

## 3. Roll back

1. `squadops deploys current` names the one revision it would return to.
2. `squadops deploys request rollback <that revision>`. It builds nothing: it uses the images it kept.
3. If it is refused with `restore_not_authorized`, a migration can't be run by the older code, and the
   backup must be restored. The refusal names the backup, and how many rows of each table were written
   since. **That loss is the owner's to accept:**
   `squadops deploys authorize restore <revision> --hours 2 --backup <name> --apply`, then step 2 again. The
   database in service is kept under another name, so what was lost can still be read.
4. Have the rollback verified (section 2).

| refused with | do |
|---|---|
| `writers_active` | the refusal names what still writes: a session, or a service that didn't stop. End it, and ask again |
| `restore_unfinished` | the restored database isn't fit to use yet, and the refusal names what is owed. Mend that, and ask again |
| `backup_unverified`, on a restored database | its rows don't read as the backup's. Asking again reads them again. To restore the same backup once more, the owner authorizes it anew (step 3) |
| `writer_unlisted` | something that could write isn't known to the service: a role, a scheduled job, a rule. Find who made it before removing it |
| `image_changed` | a kept image isn't the one that was verified. Section 4, by a build |
| `no_rollback_target` | nothing verified is left to return to. Section 4 |
| `tree_dirty` | the deploy's directory was changed by hand. Read `git status` there, and keep what is wanted elsewhere |
| `host_unreadable` | the container engine, or the database's container, doesn't answer: `systemctl status docker` |

Ask for the same rollback again after each. A rollback that fails is safe to repeat.

## 4. By hand, when the service can't

Only when the service itself doesn't start, or no rollback is left. **Stop it first,** so that two of you
don't work at once, and tell the owner:

```bash
sudo systemctl stop squadops-deployer
journalctl -u squadops-deployer -n 50 --no-pager        # why it didn't start
tail -n 20 ~/squadops-deployer/state/journal.jsonl      # the last thing it did
```

1. **Is the database closed to writers?**

   ```bash
   docker exec squadops-postgres psql -U squadops_recovery -d postgres -Atc \
     "select rolcanlogin from pg_roles where rolname = 'squadops'"
   ```

   `f` means closed. Leave it closed until step 4.
2. **The revision:** the newest verified one in the journal, or the one the owner names. In the deploy's
   directory: `git fetch origin && git checkout --detach <revision>`.
3. **The database,** only if a migration that says `-- rollback: restore` was put over that revision:
   `docs/ops/database_restore.md`, whole, by the owner's word.
4. **Open it,** once nothing else is running (`docker ps`), then build and check:

   ```bash
   docker exec squadops-postgres psql -U squadops_recovery -d postgres -c 'alter role squadops login'
   scripts/dev/ops/rebuild_and_deploy.sh all
   .venv/bin/python scripts/dev/verify_loaded.py
   ```

   The role's password is the one in the deploy's `.env`. Whoever held an older one is still refused.
5. **Release the box, before the service starts again.** `squadops box lease show` names the deploy that holds
   it. The owner releases it, since nobody has verified what runs now:
   `squadops box deploy-hold release <deploy> --reason "recovered by hand: <why>"`. This is also how the
   service knows, when it starts, that the database was opened on purpose. Without it, it closes the
   database again.
6. **Start the service** (`sudo systemctl start squadops-deployer`). `current` still says that recovery is
   needed: it knows of no verified revision in service. Once the service works, roll back through it, and
   have that verified. If a restore was unfinished when you took over, the service empties the withheld plays
   before it deploys or verifies anything, and asks nothing else of that restore.
7. **Write down what was done,** and why the service couldn't, on an issue.
