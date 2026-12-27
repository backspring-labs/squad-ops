# A host reboot: what returns, what a person does, and what says the deploy is healthy (#3545)

This covers a reboot of the box the deploy runs on. The remote-execution worker's host is its own
runbook (`STUDIO_WORKER_RUNBOOK.md`). Nothing brings the worker back after its host's reboot: a person
starts it for the next play window (SIP-0117 R5.65).

**Not yet read live.** Sections 2 to 4 are written from the box's last boot (2026-12-06) and from
the code. The issue closes when a planned reboot has been followed from this page alone and what
the page missed is corrected. Section 6, on a stop nobody planned, is written from one that happened.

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
- **Last, turn Docker's live-restore off:** `scripts/dev/ops/docker_live_restore.py off`. Docker then
  stops every container itself, in the way each one asks for, and starts them again after the boot.
  With it on, Docker leaves them running when it stops, and the shutdown ends them instead. That way
  hasn't been tried. After the boot turn it on again: section 4's doctor fails until it is.
  **A Docker update is done the same way:** Docker supports live-restore across patch releases alone.

## 2. What returns by itself

| what | why it returns | read on the 2026-12-06 boot |
|---|---|---|
| Every compose service | `restart: unless-stopped` on each | Postgres and the model server started 23 seconds after boot, with no restart counted |
| The GPU for the containers that take it | Docker regenerates the GPU's device spec each time it starts, before it starts a container (#3251) | the spec was generated two seconds before the model server started |
| The engine the deploy serves on | the deploy's `.env` records it, and the same engine's container restarts | the model server returned and the fallback engine stayed stopped |
| The box lease, every Campaign's state, every ruling | they are rows in Postgres, on a volume | |
| A Campaign's next step | on startup the runtime API launches pending launch intents, starts a launched cycle's first run, and re-hears cycles that ended with no decision (SIP-0109 §12a, §12b) | |
| A cycle that was mid-task | the runtime API takes its run up again from the last checkpoint (SIP-0109 §12a) | none was running; section 6 |
| The nightly backup and the weekly Docker reclaim | host timers, enabled; a run missed while the box was down fires after the boot | |
| The containers, when only the Docker daemon stopped | live-restore: the next daemon takes them over while they run (#3887) | not part of a boot; section 6a |
| The memory watchdog | a host service, enabled once installed | not installed on that boot (#3578) |

**A container stopped on purpose stays stopped.** `unless-stopped` remembers a deliberate stop,
which is what keeps the fallback engine down beside the serving one. A daemon that starts after a
crash with live-restore off stops the running ones in that same way, so they stay stopped too
(section 6a).

## 3. What does not return by itself

| what | who brings it back | how |
|---|---|---|
| Anything started from a shell: a verification-set driver, a merge waiter, a capture | whoever started it | start it again; the driver re-attaches to its set (`docs/plans/verification-sets/README.md`) |
| The remote-execution worker's session, when the worker's host stayed up | a person, for a play window | `STUDIO_WORKER_RUNBOOK.md` |
| A CLI login older than the realm's session limit | the person or client | `squadops login`; a client with its own secret takes a new token by itself |
| Files under `/tmp` | nobody | they are gone, and the deploy needs none of them. The sandbox makes its folder there again, but its journal of what each command printed goes with them: read what a diagnosis still needs first (`evidence_sources.md` §3) |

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
the doctor fails nothing it passed before the reboot. While TensorFold serves, two of the doctor's
lines are warnings on a healthy box: Ollama is stopped, so its models and its GPU access aren't read.

**A model server loads its model after its container starts.** Until it has, row 2's `engines`
lists the engine with nothing loaded. Read it again before calling it a fault; how long the load
takes is one of the things the planned reboot measures.

## 5. When something did not come back

Each row says who acts. An escalation to the owner carries the reading that failed, the time of
the boot (`uptime -s`), and the output of the host commands in section 4.

| what is read | what it means | who acts |
|---|---|---|
| The box doesn't answer on the network | nothing can be read from outside. It isn't always down: from 2026-11-24 to 11-26 it ran with its network cable half out at the switch | **the owner** (physical access) |
| Most containers stopped at one moment, and `uptime -s` is older | the Docker daemon crashed with live-restore off (#3887) | section 6a: whoever has a shell |
| Row 1: a component isn't `online` | its container didn't start or isn't ready | whoever has a shell: `docker compose up -d <its service>`, then its log. Name it: a start that names none also starts the model server that is stopped |
| Row 2: the engine isn't listed, or the model server's container exited | the GPU's device spec is wrong, or the model didn't load | whoever has a shell reads `squadops doctor local-spark --check gpu`; its fix rewrites a file under `/etc`, which is **the owner's** (sudo) |
| Row 2: the fallback engine is resident beside or in place of the recorded one | a memory kill restored it | read `var/engine_switch/` for the record; switching back is `engine_switch.py`, outside every Campaign |
| Row 2: `disk` is `below_floor` | the box is short of disk (#3581) | `scripts/dev/ops/prune_docker.sh`; what else goes is **the owner's** |
| Row 3: an agent reads `degraded` | it runs and takes no tasks: nothing has consumed its queue for a minute (#3786). RabbitMQ is away, or refuses it, and the agent's log says which | whoever has a shell, for RabbitMQ first. The agent goes back to its queue by itself, and then reads `online` |
| Row 3: an agent reads `offline` | its heartbeats don't arrive: its container is down, it couldn't open its queues, or the identity provider refuses it | whoever has a shell reads the container's state and its log |
| An agent's log says `prompt_registry_away` | its prompts come from LangFuse (`SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER`), which isn't answering. The agent waits for it and then starts (#3819). After 15 minutes it stops and Docker starts it again | whoever has a shell: `docker compose up -d langfuse`, then its log |
| Row 3: an agent's revision doesn't match the deploy's | an old image started | `./scripts/dev/ops/rebuild_and_deploy.sh agents`, outside every Campaign |
| Row 5: a Campaign waits on a cycle that isn't moving | the cycle was mid-task when the box stopped | section 6, then `CAMPAIGN_RUNBOOK.md` §5: read the cycle's runs before any pause or abort |
| The runtime API's log says `db_away` | Postgres doesn't answer. A cycle at its gate waits for it, and so does a run at its next record (#3795). Requests are refused | whoever has a shell, for Postgres. The cycles go on by themselves once it answers |
| An agent's log says `model_server_away` | a cycle's call waits for the model server, asking every five seconds. The task goes on by itself once it answers (#3799). After 15 minutes the run ends `infrastructure_failed`: a Campaign starts the cycle again, unless it was its calibration, which ends the Campaign. Any other run is resumed from its checkpoint, or started again when it has none | nobody, when row 2 is healthy again within minutes. If it isn't, whoever acts on row 2 |
| The runtime API's log says `prefect_away` | the workflow view isn't answering. Runs go on, and what they owe it is sent once it answers (`prefect_caught_up`, #3817). A run or a task that starts meanwhile may have no line there | whoever has a shell: `docker compose up -d prefect-server`, then its log |
| The runtime API's log says `sandbox_away` | a cycle's check waits for the sandbox service, by the same rule as the row above (#3803). A person's request is refused with `SANDBOX_UNAVAILABLE` | whoever has a shell: `docker compose --profile sandbox up -d sandbox-service`. The cycles go on by themselves once it answers |
| A host unit isn't active | it was never installed, or it failed | `install_host_unit.sh <unit> --status` to read it; installing it is **the owner's** (sudo) |

## 6. After a stop nobody planned

Sections 2 to 5 hold, and there is more to read.

**Which kind of stop it was,** on the host:

```bash
last -x -F | grep -E '^(reboot|shutdown)' | head -2   # planned: `reboot`, then `shutdown`; not planned: `reboot` twice
journalctl --list-boots | tail -2                      # the older boot's last entry is when the box stopped
```

**What it can take with it:**
- **What was written in the last seconds.** The database recovers by itself. The artifact vault puts a
  file on the disk before anything names it (#2931). `.venv/bin/python scripts/dev/vault_integrity.py`
  reads every record and names one it can't read: exit 0 is none, in about half a minute.
- **The end of a container's log.** A log can be torn where the box stopped, and `docker logs --since`
  then shows nothing past the tear. `docker logs --tail <N>` does, for as many lines as were written
  since the start.

**A cycle that was mid-task** is taken up again when the runtime API starts. The API's log says
`campaign_cycle_reattached` with the run's id, and the run goes on from its last checkpoint. A run
that can't go on ends `run_failed`, saying why, and its Campaign goes on by its own rules (SIP-0109
§24dn). **A run that still reads `running` and starts no task is a fault:** leave it as it is, and
escalate it with the runtime API's log.
- **A cycle that couldn't be taken up is in that log** (#3794): `campaign_cycle_not_reattached` names
  it, and `campaign_reattach_failed` says that the whole step failed. The error under the line says
  why. The step runs at a start alone, so once that cause is gone, whoever has a shell restarts the
  runtime API again.

**It has happened once, on 2026-11-05,** before the fixes named below:
- The power failed at 08:39 ET while a Campaign's run was repairing a failed test. The box was back at
  08:44.
- The runtime API took the run up by itself, and stopped 32 seconds later on a file the power cut had
  left empty. The run still read `running`, and the model server hadn't started.
- A person started the model server, moved three empty artifacts aside, and restarted the runtime API.
  The run went on from its last checkpoint and ended at 08:58, and its Campaign opened the next proposal.

The model server returns at boot since 2.6.1 (#2932). In 2.7 the vault's writes became durable, a run
that can't go on says so (#2931), and a reply left from before the stop is dropped (#2932). Read live
with those fixes: the runtime API and all six agents restarted together under a running cycle. The run
was taken up again and no work was done twice (the 2.7 soak's record, §6.3a). **No stop of the whole
box has met a cycle since then.**

**This box has stopped by itself before.** Its login record holds 13 starts with no shutdown before
them, from 2026-03-21 to 2026-11-05. One was a power cycle by hand, when the box had run out of memory
(2026-08-29, #1178), and one was the power failure above. The journals of five others were read
(2026-07-04, 07-11, 07-15, 08-20 and 09-28). Each ends among ordinary lines, with no error from the
kernel. The box was idle in the first three, and the model was at work in the other two.
- **It has been on a UPS since 2026-11-23,** and ran through a power failure of about 90 seconds on
  2026-11-26. It hasn't stopped by itself since. That proves nothing yet: it had run for up to 49 days
  between two of the earlier stops.
- **If it stops now, the supply at the wall is ruled out.** Escalate to the owner with the time, what
  was running, and the journal's last lines. The next step is the vendor's.
- **A box that is up and lets nobody in is out of memory, not stopped** (#1178). `earlyoom` is there to
  prevent it, and `squadops doctor local-spark --check memory` reads that it runs.

## 6a. When the Docker daemon crashed and the box didn't stop

`squadops doctor local-spark --check docker` says that it happened (`docker:daemon-crashes`) and whether
live-restore is on. `journalctl -u docker | grep -E 'panic|Failed with result'` says when, and why.

**With live-restore on, nothing has to be started.** The containers run on, and the next daemon takes
them over. On 2026-12-27 systemd had it answering 15 seconds after the crash. Until it answers,
published ports don't, and a container can't look up another's name, though one that has the address
still reaches it. So a run can meet a short outage of any service: section 5's `_away` rows. This was
tried with Docker 29.1.3 inside a container, by killing its daemon, and not yet on this box.

**With it off, the next daemon stops every container and starts none.** To recover, `docker start` them
in this order, then read section 4:
1. Postgres, Redis and RabbitMQ
2. Keycloak, Prefect, LangFuse, the metrics services and the engine the deploy records
3. the sandbox service and the runtime API
4. the agents, the console and Caddy

Don't start the engine that was stopped on purpose. Then turn live-restore on
(`scripts/dev/ops/docker_live_restore.py on`, with sudo). It stops nothing.

**Known cause: `docker buildx history ls`.** Docker 29.1.3 crashes on it whenever a build record is
waiting to be deleted. Don't run it on a box that serves a deploy until its Docker has the correction,
which 29.6.2 does.

## 7. What this page leaves to others

- **A box set up again from nothing:** `./scripts/bootstrap/bootstrap.sh local-spark`, which has been
  tried on a stand-in and not on a new Spark. It doesn't do these two:
  - **The host units,** installed one at a time with sudo: `scripts/dev/ops/install_host_unit.sh` for
    `squadops-backup`, `squadops-docker-prune` and `squadops-memory-watchdog`. The doctor reads the
    third alone.
  - **Tailscale's port,** when the worker's host is behind the same router. The two must not share one
    (`PORT=` in `/etc/default/tailscaled`). They did until 2026-12-20, and the path between them kept
    lapsing (#3554).
- **The worker's host:** `STUDIO_WORKER_RUNBOOK.md`.
- **Installing the watchdog and reading whether it runs:** `inference_engine.md` and #3578.
- **A box that lost its database:** `database_restore.md`, which restores a backup into the deploy on the
  owner's word. It was rehearsed against a scratch deploy on 2026-12-16. The artifact vault has no backup
  (#3627).
