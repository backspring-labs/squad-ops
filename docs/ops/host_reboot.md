# A host reboot: what returns, what a person does, and what says the deploy is healthy (#3545)

This covers a reboot of the box the deploy runs on. The remote-execution worker's host is its own
runbook (`STUDIO_WORKER_RUNBOOK.md`), and its recovery after a reboot is #3533.

**Not yet read live.** Sections 2 to 4 are written from the box's last boot (2026-12-06) and from
the code. The issue closes when a planned reboot has been followed from this page alone and what
the page missed is corrected.

## 1. Before a planned reboot

**A planned reboot is the owner's word.** An operator asks for one and attaches what
section 4 reads; it doesn't reboot the box.

- **No Campaign is running a cycle, and no gate is open on one.** `squadops campaigns show <id>`
  for each Campaign that isn't completed. The Campaign runbook's rule holds here too: do not
  restart while a cycle is mid-sequence.
- **The box lease is the squad's:** `squadops box lease show`.
- **Take a verified backup:** `scripts/dev/ops/backup_db.sh --verify`. The nightly timer's backup is
  up to a day old.
- **Capture what a restart loses** when a Campaign has run since the last deploy: the container
  logs (`CAMPAIGN_RUNBOOK.md` §5).
- **Record what is read in section 4 now,** so the reading after the boot has something to be held
  to: the engine, the lease's holder, each agent's revision, and which containers are stopped on
  purpose.

## 2. What returns by itself

| what | why it returns | read on the 2026-12-06 boot |
|---|---|---|
| Every compose service | `restart: unless-stopped` on each | Postgres and the model server started 23 seconds after boot, with no restart counted |
| The GPU for the containers that take it | Docker regenerates the GPU's device spec each time it starts, before it starts a container (#3251) | the spec was generated two seconds before the model server started |
| The engine the deploy serves on | the deploy's `.env` records it, and the same engine's container restarts | the model server returned and the fallback engine stayed stopped |
| The box lease, every Campaign's state, every ruling | they are rows in Postgres, on a volume | |
| A Campaign's next step | on startup the runtime API launches pending launch intents, starts a launched cycle's first run, and re-hears cycles that ended with no decision (SIP-0109 §12a, §12b) | |
| The nightly backup and the weekly Docker reclaim | host timers, enabled; a run missed while the box was down fires after the boot | |
| The memory watchdog | a host service, enabled once installed | not installed on that boot (#3578) |

**A container stopped on purpose stays stopped.** `unless-stopped` remembers a deliberate stop,
which is what keeps the fallback engine down beside the serving one.

## 3. What does not return by itself

| what | who brings it back | how |
|---|---|---|
| Anything started from a shell: a verification-set driver, a merge waiter, a capture | whoever started it | start it again; the driver re-attaches to its set (`docs/plans/verification-sets/README.md`) |
| A cycle that was mid-task at an unplanned reboot | nobody, at first: read it | section 5 |
| The remote-execution worker's session, when the worker's host stayed up | the worker's host | `STUDIO_WORKER_RUNBOOK.md`; #3533 |
| A CLI login older than the realm's session limit | the person or client | `squadops login`; a client with its own secret takes a new token by itself |
| Files under `/tmp` | nobody | they are gone; nothing the deploy needs lives there |

## 4. What is read to call the deploy healthy

Read in this order. Each line names what a healthy box answers. The first three need no token, so
an operator reads them from its own host.

| # | read | healthy |
|---|---|---|
| 1 | `GET /health/infra` | every component `online` |
| 2 | `GET /health/host` | `verdicts`: memory, disk and board temperature `ok`; `engines` lists the recorded engine with its model loaded; `box.quiet` is true |
| 3 | `GET /health/agents` | every agent `runtime_status: online`, and `revision_matches_deploy: true` |
| 4 | `GET /api/v1/box/lease` (or `squadops box lease show`) | the holder recorded before the reboot |
| 5 | `squadops campaigns show <id>` for each Campaign that isn't completed | the state recorded before, or the next state its own rules give |

On the host, for whoever has a shell there:

```bash
docker ps -a --filter status=exited --format '{{.Names}} | {{.Status}}'   # only what was stopped on purpose
.venv/bin/python scripts/dev/ops/engine_switch.py deploy-engine           # the engine recorded
.venv/bin/python scripts/dev/ops/engine_switch.py status                  # what is resident, and the memory
.venv/bin/python scripts/dev/verify_loaded.py                             # the loaded checks, then the deploy record
squadops doctor local-spark                                               # the host against its profile
systemctl is-active squadops-backup.timer squadops-docker-prune.timer squadops-memory-watchdog.service
systemctl is-active squadops-campaign-logs.service                        # where it is installed (CAMPAIGN_RUNBOOK.md)
```

**The deploy is healthy when** rows 1 to 5 read as the table says, `verify_loaded.py` passes, and
the doctor fails nothing it passed before the reboot.

**A model server loads its model after its container starts.** Until it has, row 2's `engines`
lists the engine with nothing loaded. Read it again before calling it a fault; how long the load
takes is one of the things the planned reboot measures.

## 5. When something did not come back

Each row says who acts. An escalation to the owner carries the reading that failed, the time of
the boot (`uptime -s`), and the output of the host commands in section 4.

| what is read | what it means | who acts |
|---|---|---|
| The box doesn't answer on the network | nothing can be read from outside | **the owner** (physical access) |
| Row 1: a component isn't `online` | its container didn't start or isn't ready | whoever has a shell: `docker compose up -d`, then its log |
| Row 2: the engine isn't listed, or the model server's container exited | the GPU's device spec is wrong, or the model didn't load | whoever has a shell reads `squadops doctor local-spark --check gpu`; its fix rewrites a file under `/etc`, which is **the owner's** (sudo) |
| Row 2: the fallback engine is resident beside or in place of the recorded one | a memory kill restored it | read `var/engine_switch/` for the record; switching back is `engine_switch.py`, outside every Campaign |
| Row 2: `disk` is `below_floor` | the box is short of disk (#3581) | `scripts/dev/ops/prune_docker.sh`; what else goes is **the owner's** |
| Row 3: an agent's revision doesn't match the deploy's | an old image started | `./scripts/dev/ops/rebuild_and_deploy.sh agents`, outside every Campaign |
| Row 5: a Campaign waits on a cycle that isn't moving | the cycle was mid-task at the reboot | `CAMPAIGN_RUNBOOK.md` §5: read the cycle's runs before any pause or abort |
| A host unit isn't active | it was never installed, or it failed | `install_host_unit.sh <unit> --status` to read it; installing it is **the owner's** (sudo) |

**A cycle that was mid-task at an unplanned reboot has not been read live.** SIP-0109 §12a says
the Campaign waits on the cycle and the run recovers by its ordinary path. What that path does to
a task whose agent container restarted under it is the part the planned reboot doesn't exercise,
since it runs outside every Campaign.

## 6. What this page leaves to others

- **The worker's host:** `STUDIO_WORKER_RUNBOOK.md` and #3533.
- **Installing the watchdog and reading whether it runs:** `inference_engine.md` and #3578.
- **A box that lost its database:** `database_restore.md`, which restores a backup into the deploy on the
  owner's word. It was rehearsed against a scratch deploy on 2026-12-16. The artifact vault has no backup
  (#3627).
