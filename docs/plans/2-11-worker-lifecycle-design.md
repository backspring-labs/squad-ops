# 2.11 design: the Studio worker's lifecycle

**Status: PROPOSED, revision 1, 2026-12-20. For the owner's approval at the gap assessment's gate.** Nothing in it
is built before that.

- **What it answers:** the worker's part of the owner's D7 on the 2.11 plan (`docs/plans/2-11-0-plan.md` §6), and
  #3533. It comes to the gate as part of item 1, beside the deploy route's design
  (`sips/proposed/SIP-Deploy-Route.md`), and it is the commissioning matrix's remediation for rows 4, 8, 14 and 20
  (`docs/plans/2-11-commissioning-matrix.md`).
- **Where it is recorded when approved:** as a numbered amendment to SIP-0117, in the pull request that builds its
  first part. The new rows go in SIP-0117's delivery ledger then. This document is the gate's copy, and it is
  superseded at the cut.
- **Its boundary with the deploy route:** that design serves the deployed revision (`GET /health/deploy`, its §3.2)
  and says nothing else about the worker (its intake check). This one reads that revision and says what the worker
  does with it. Neither changes the other.
- **Read at:** `ec013a1f`, and on the MacBook on 2026-12-20.

## 1. What stands today

| what | read |
|---|---|
| How the worker is started | By hand, in the MacBook lane's session, from a script in the session's scratch directory and not in the repository. It waits for the Mac unlocked and idle for at least 120 seconds, fast-forwards the main checkout to one named commit of main, stops the running worker and starts the new one |
| Where it runs from | `~/Code/squad-ops`, the checkout the lane also works in. While the worker runs, that checkout can't be pulled, so the lane works in worktrees |
| Its service definition | `scripts/dev/worker_service.py` wrote the per-user agent on 2026-11-16 (`RunAtLoad`, `KeepAlive`). It is installed and not loaded. Loading it is a host setting, and so the owner's |
| Following a deploy | Nothing does it. Each deploy's commit reaches the worker when the lane restarts it, and only when the owner has named a play window |
| What the worker's identity can read | `workers:serve` alone (`src/squadops/auth/models.py:170-174`). Its four routes carry no revision. `GET /health/agents` gives each agent's revision without an identity, and not the deploy's id |
| The window | Four optional settings in the worker's env file (`roblox_studio_window_start`, `_end`, `_daily` and `_idle_threshold_s`, `src/squadops/config/schema.py:442-466`). Only the owner writes them. They are read at each play's activation, and refused by name when unreadable (R5.33) |
| The window in the runtime's reading | Absent. The registration sends the platform, the tool versions and the operations (`serving.py:144-150`). `GET /api/v1/workers` can't show when the worker accepts plays |
| Outside the window | The worker stays registered and `online`. Its health probe reads Studio and the place, not the window (`runner.py:342-351`). A play queued to it that acts through Studio's input is refused `not_executed`, with `outside_window` in its record (`front.py:15-36`). A play without input runs |
| Keeping the Mac awake | A separate step, `worker_service.py run-window --hours N` (`caffeinate -d -i`), not tied to the window's settings. The Mac sleeps after one minute idle on either power source. In the lane's windows the lane ran `caffeinate` by hand |
| A stop | SIGTERM cancels serving and logs "the worker was stopped" on the Mac. Nothing reaches the runtime, so the reading shows `health: offline` by silence beside `reported_status: online`. A claim in flight is abandoned, and its lease runs out before it is queued again |
| A connection that fails | Logged on the Mac and kept in the worker's status file (`last_unreachable_at`, `serving.py:370-371`). The runtime never sees it. #3554's week (504 timeouts while the Mac was asleep) is only in that log |
| A play refused while a person uses the Mac | `not_executed` with the refusal's name (`idle_below_threshold`), and since #3518 its reason is in the worker's log too |
| After a reboot | FileVault is on, so nothing of the user's starts until a person logs in. The Mac last booted on 2026-11-16, and the worker has never run across a reboot |

## 2. The design

### 2.1 A supervisor, not a worker that moves itself

The service runs one small supervisor (`squadops.remote_execution.worker_supervisor`), and the supervisor runs the
worker as its child. The plan's starting point had the worker read the deploy's commit, exit, and leave a pre-start
step to move the checkout. This design moves that work into the supervisor, for two reasons:

- **A revision that fails to prepare doesn't take the worker down.** The supervisor prepares the new revision while
  the old worker is still serving. When preparation fails, the old worker keeps serving and the failure is reported.
  With the pre-start step, the old worker has already exited when the failure is found.
- **No checkout is moved under a running process.** Each revision is prepared in a directory of its own.

### 2.2 Following a deploy

- **What it reads:** `GET /health/deploy` (the deploy route's §3.2), every 60 seconds.
- **What it follows:** a revision that differs from the running one, is a full commit id on `origin/main` (read with
  the supervisor's own fetch from GitHub), and whose deploy record reads verified (the route's §3.6). Anything else
  is refused, reported and not retried until `/health/deploy` names another revision. A rollback names an older
  commit of main, and is followed the same way.
- **Preparing it:** a checkout at exactly that commit in the service's own directory
  (`~/Library/Application Support/squadops/worker/revisions/<commit>`), with its own virtual environment installed
  from that commit's locks. The supervisor keeps the running revision and the one before it, and removes older
  ones.
- **The switch:** once the new revision reads ready, the supervisor asks the worker to drain (SIGUSR1). The worker
  finishes the claim it holds, submits it, sends its last heartbeat (§2.4) and exits. The supervisor then waits for
  the Mac unlocked and idle at or over the worker's idle threshold, as the hand script does today, and starts the
  new revision's supervisor in its place. Each process tree runs one revision.
- **SIGTERM stays a stop:** the claim in flight is abandoned, as today, and the last heartbeat says so.

### 2.3 The window, as one declaration

- **The window keeps the Mac awake.** The supervisor holds a `caffeinate -d -i` assertion exactly while the clock
  is inside the declared window, including its daily hours, and releases it outside. `run-window` stays as a manual
  step for a window the owner wants without changing the settings.
- **Outside the window the worker reads unready.** Its health probe reports `offline` with the reason
  `outside_window`, so nothing is queued to it only to be refused. This holds for a play without input too: the
  window is when the owner lends the Mac, whatever the play does.
- **The settings stay the owner's.** The supervisor reads them and never writes them, and it re-reads them each
  minute, so a changed window needs no restart.

### 2.4 What reaches the runtime

| what | how | today |
|---|---|---|
| The window | The registration carries the four settings as written, beside the tool versions. `GET /api/v1/workers` shows them | Absent |
| A connection gap | The first heartbeat that gets through carries the gap: when the first failure was, when the last was, how many, and the last error's kind | Only in the Mac's log |
| A stop | A last heartbeat with `stopping` and its reason: `deploy_moved` (to which commit), `drained`, `signal` or `window_ended` | Silence |
| A revision refused | The next heartbeat carries the refused revision and why: not on main, not verified, or failed to prepare (with the step that failed) | Absent |
| The running revision | The registration carries the commit the worker runs from | Absent |
| A play refused while a person uses the Mac | Unchanged: `not_executed` with `idle_below_threshold` | Reaches the runtime |

The heartbeat's fields are additive on the existing route (`POST /api/v1/workers/sessions/{id}/heartbeats`), and the
reading adds them to `GET /api/v1/workers`. No route is added. This is #3554's second half.

### 2.5 Tested on the Mac as it is used

Each is a recorded reading on the MacBook, with the runtime's reading of the worker beside the Mac's own log.
Nothing is assumed.

| condition | what the record must show |
|---|---|
| The screen locks during a window | Plays are refused `locked` and the refusal reaches the runtime. The worker stays registered. Once the screen is unlocked, the next play runs |
| A reboot | After a person logs in, the service starts the worker on its own. The record gives the time to the first heartbeat and the revision it runs |
| A person using the Mac | A play inside the window is refused `idle_below_threshold`, and the refusal is in the runtime's record |
| The deploy moves while a play runs | The play finishes and is submitted. The switch waits for it, then for the Mac unlocked and idle. The last heartbeat names the new commit |
| A revision not on main, and one that fails to prepare | The old worker keeps serving, and the runtime's reading carries the refusal with its reason |
| The Mac asleep outside the window | The worker reads `offline` and the reading shows the window, so the silence is expected, not a gap |
| The network lost for a while | The first heartbeat after it carries the gap |
| Starting while the screen is locked | Read, not assumed: whether the tool's reset at start works under a lock. If it doesn't, the supervisor waits for an unlocked screen before every start, not only after a deploy |

### 2.6 What stays a person's

These are not defects. The design names them so nothing waits on them unseen:

- **Logging in after a reboot.** FileVault asks for the password at startup, and only a person types it.
- **A Studio update, and the re-qualification that follows it.**
- **Setting a window.** The owner writes the window's settings.
- **Loading the service.** It is a host setting, so the owner's word, once.
- **Keeping the Mac free during a window.** The idle threshold refuses a play when a person is using the Mac. It
  doesn't keep them off it.

## 3. What following main trusts

A worker that follows a deploy runs, under the owner's login on the Mac, the code of whichever commit the deploy
names. So whoever can get a commit onto main and deployed can run code on that Mac. Today the same is true, except
that a lane's session picks the moment.

- **This design binds it to the deploy's authorization.** The worker follows only a verified deploy of a commit on
  main, and the deploy route lets the owner authorize each revision until graduation (its §5 row 4). So the worker
  trusts exactly what the owner has authorized for the box.
- **What it doesn't cover:** `/health/deploy` is unauthenticated, on the same network path as the worker's own calls
  to the runtime. Something that could answer for the runtime on that path could name another commit of main, old
  or new. It couldn't name a commit off main, since the supervisor checks that against GitHub itself. This is the
  boundary the worker's token already crosses.
- **Until the deploy route is built,** the supervisor doesn't follow anything: it runs a revision named by hand. The
  hand script moves into `scripts/dev/` and the runbook, so the lane's restart is in the repository and repeatable.

## 4. In what order it is built

1. **The reporting** (§2.4): the window and revision in the registration, the gap, the last heartbeat and the
   refused revision. It needs nothing else first.
2. **The hand restart script** in `scripts/dev/`, and a runbook for the worker under `docs/ops/`.
3. **The supervisor and the window's awake assertion** (§2.1, §2.3), running a revision named by hand.
4. **Following a deploy** (§2.2), after the deploy route serves `/health/deploy` and verifies its deploys.
5. **The readings on the Mac** (§2.5), each recorded.
6. **Loading the service:** on the owner's word.

## 5. What the gate is asked to approve

Each is one recommendation.

| # | decision | recommended |
|---|---|---|
| 1 | Where the design is recorded | A numbered amendment to SIP-0117, in the pull request that builds part 1 |
| 2 | What runs under the service | A supervisor, with the worker as its child (§2.1) |
| 3 | What the worker follows | A verified deploy of a commit on main, read from `GET /health/deploy`, checked against GitHub by the supervisor (§2.2) |
| 4 | Where a revision runs from | Its own directory and virtual environment in the service's directory. The lane's checkouts are never the worker's |
| 5 | When a switch happens | After the claim in flight is submitted, with the Mac unlocked and idle at or over its threshold |
| 6 | What keeps the Mac awake | The declared window, held by the supervisor. `run-window` stays for a one-off |
| 7 | The worker outside its window | `offline`, with the reason `outside_window` |
| 8 | What the runtime is told | §2.4's five additions, on the existing registration and heartbeat routes |
| 9 | What following main trusts | Exactly the owner's authorization of each revision, through the deploy route (§3) |
| 10 | Until the deploy route is built | The supervisor runs a revision named by hand. The hand script and its runbook are in the repository |
| 11 | What is tested, and how | §2.5's eight conditions, each a recorded reading on the MacBook as it is used |
| 12 | What stays a person's | §2.6's five, named in the runbook |

**It changes a host setting when the service is loaded,** so that step waits for the owner's word, as every host
setting does. No credential is added: the worker keeps its one client secret.
