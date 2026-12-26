# 2.11 design: the Studio worker's lifecycle

**Status: APPROVED by the owner on 2026-12-21, at the gap assessment's gate, with one correction. Revision 4 makes the
clarification the owner asked for on 2026-12-22, after the outside review, and was approved that evening.**

- **Parts 4 to 6 left 2.11 on 2026-12-24,** by the owner's ruling (SIP-0117's R5.65), and return when the game
  development capability is built. Parts 1 to 3 are built. **One point of this design doesn't stand:** the launcher
  starting when the owner logs in (§2.1). Whoever takes the parts up settles that with the owner first.

- **Recorded on 2026-12-24** as SIP-0117's amendment R5.62, in the pull request that builds part 1. The amendment
  carries this design with two additions to §2.4 and a sixth line for §2.6, which the owner ruled on 2026-12-24, and it
  says which of §2.4's rows part 1 builds. This document's text below is unchanged.

- **Revision 4** documents what the correction leaves open. For up to ten seconds after the last signed answer, a rollback
  can still be missed, so **a superseded worker can start.** The owner accepted that for 2.11 "provided a superseded
  worker cannot claim or execute Studio work, including already queued work, and promptly converges to the current
  decision."
  - §2.2 says what is left, and what holds the superseded worker. §2.5 tests both, and no longer says that a prepared
    revision never starts.
  - Reading the code for it found one thing to change. Today a worker resets Studio before it registers, so a superseded
    one would have acted in Studio before the runtime could refuse it. It registers first now (§2.2).

- **Revision 3** makes that correction. The owner: "Immediately before activating a prepared revision, obtain and
  validate a fresh signed deployment decision. Discard any superseded decision." It is in §2.2's switch, and §2.5
  tests it. In revision 2 a launcher that had waited hours for the Mac to be idle would have started what it had
  prepared, whatever the deploy had done since.

- **Revision 2** takes the outside review of 2026-12-21 (changes requested; the packet and its answer are on #3531):
  - the decision the worker follows is signed by the deploy service and in sequence (§2.2);
  - an older revision is followed only on a rollback's own decision (§2.2);
  - what decides, prepares and recovers is a launcher that no deploy replaces (§2.1);
  - a revision read before it was verified is read again (§2.2). Revision 1 refused it for good;
  - work that needs Studio waits while the worker and the deploy are on different revisions (§2.7).

- **What it answers:** the worker's part of the owner's D7 on the 2.11 plan (`docs/plans/2-11-0-plan.md` §6), and
  #3533. It comes to the gate as part of item 1, beside the deploy route's design
  (`sips/accepted/SIP-0119-Deploy-Route.md`), and it is the commissioning matrix's remediation for rows 4, 8, 14 and 20
  (`docs/plans/2-11-commissioning-matrix.md`).
- **Where it is recorded when approved:** as a numbered amendment to SIP-0117, in the pull request that builds its
  first part. The new rows go in SIP-0117's delivery ledger then. This document is the gate's copy, and it is
  superseded at the cut.
- **Its boundary with the deploy route:** that design signs and serves the decision (its §3.9) and says nothing else
  about the worker (its intake check). This one reads the decision and says what the worker does with it.
- **Read at:** `ec013a1f`, and on the MacBook on 2026-12-20. Revision 2's code readings are at `536ef857`. It was
  written by the Spark lane, and the MacBook lane hasn't read it yet.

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

### 2.1 A launcher that no deploy replaces, with the worker as its child

The service runs one small program, the launcher, and the launcher runs the worker as its child. **The launcher
decides which revision runs, prepares it, starts it and recovers from it, and it isn't part of any revision it
runs.** A deploy moves the worker and never the launcher.

- **Where it is:** its own directory and its own virtual environment, outside every checkout, installed by hand from a
  commit the owner names. Its files and its service definition belong to root, so no revision it runs can rewrite the
  rule that picks what runs next.
- **What it holds:** the deploy service's public key, the last sequence number it accepted, and which revisions it has
  prepared. It keeps the running revision and the one before it.
- **Why not the worker, or a supervisor that is deployed with it** (revision 1's design). A replaced supervisor that
  starts and then fails takes its own recovery with it. And a revision that carries the rule for accepting revisions
  can change it.
- **How the launcher itself is changed:** by the owner's hand, rarely, from a named commit. The install keeps the
  launcher that was there. It starts the new one and waits for its first reading of a decision and its worker's first
  heartbeat. When either doesn't come in time, it puts the old one back by itself and says so.
- **When the launcher exits,** launchd starts the same one again.

### 2.2 Following a deploy

**What it reads:** the deploy service's signed decision (`GET /health/decision`, the deploy route's §3.9), every 60
seconds, with a fresh nonce each time. It doesn't read the runtime for this. The runtime's `/health/deploy` is
unauthenticated, and the runtime is itself what a deploy replaces.

**What it accepts:** a decision
- signed by the key it holds, and carrying the nonce it just sent;
- whose sequence number isn't lower than the last one it accepted;
- that names a full commit on `origin/main`, read with the launcher's own fetch from GitHub.

**What it does with it:**

| the decision | what the launcher does |
|---|---|
| `matched`, and the commit runs already | Nothing |
| `matched`, a `deploy` of a commit that comes after the running one on `main` | Prepares it, then switches |
| `matched`, a commit that comes before the running one | Follows it only when the action is `rollback` and its sequence number is higher than that of the decision the running revision came from. Otherwise refuses it (`older_without_rollback`) and reports it |
| `pending` | Waits, and reads it again at the next poll |
| `not_matched` | Doesn't follow it, and reports it |
| Not signed, a wrong nonce, a lower sequence number, or not on `main` | Refuses it and reports it. The worker goes on as it is |

- **A decision is judged by its sequence number and its verification together, never by its commit alone.** Revision 1
  refused a deploy that wasn't verified yet, and didn't try again until the commit changed. The commit doesn't
  change when a deploy is verified, so that deploy would never have been followed.
- **What the launcher remembers is never enough to act on.** After a restart it may hold a prepared revision, and it asks
  for the decision again and judges it from the start. An older commit is compared with the decision the running
  revision came from, and not with the last one read, so a rollback read before a restart is still followed after it.
- **A revision that failed to prepare or to start isn't tried again on the same decision.** A new decision, for the
  same commit or another, is a new try. Verifying the deploy again makes one.

**Preparing it:** a checkout at exactly that commit in the launcher's directory for revisions, with its own virtual
environment installed from that commit's locks, while the old worker still serves. When preparing fails, the old
worker goes on serving.

**The switch, and the way back:**
1. The launcher waits for the Mac unlocked and idle at or over the worker's idle threshold, as the hand script does
   today. The old worker keeps running meanwhile. This can take hours.
2. It asks the worker to drain (SIGUSR1). The worker finishes the claim it holds, submits it, sends its last heartbeat
   (§2.4) and exits. When the Mac has been used since, the launcher waits again.
3. **As the last thing before the start, it asks for the decision again,** with a new nonce, and starts the prepared
   revision only when the answer is signed, fresh, `matched`, and has the same sequence number and commit as the one it
   was prepared for. The answer is used within ten seconds, counted from when it was asked for until the worker's
   process exists, or it is asked for again.
   - **Any other valid answer supersedes the one it prepared for.** The prepared revision isn't started, the reading
     says so, and the new decision is judged from the start by the table above.
   - **No answer, or one that isn't valid,** starts nothing new.
   - In both cases the worker that was running starts again. That isn't following a decision: it takes no work that
     needs Studio while the revisions differ (§2.7).
4. **The new worker has to register and have a heartbeat accepted** inside a bound, five minutes to begin with. When it
   doesn't, or exits first, the launcher stops it and starts the revision before it, and reports `failed_to_start`
   with the worker's last lines.
5. A worker that was put back runs an older revision than the deploy, so it takes no work that needs Studio (§2.7),
   and the reading says why. Nobody finds out from a silence.

- **SIGTERM stays a stop:** the claim in flight is abandoned, as today, and the last heartbeat says so.

**What the last answer leaves open.** The service can record a rollback just after it signed that answer, and the launcher
can't know. For up to ten seconds it can still start the revision that was just superseded. This design doesn't prevent
that. It holds what such a worker can do, and for how long:
- **It gets no work.** The runtime gives a claim only to a worker on the revision in service, and gives none at all while
  a deploy holds the box. That covers work already queued (§2.7). A rollback's decision can be read only once its hold is
  on, or the runtime is shown stopped (the deploy route's §3.9), so a superseded worker never finds a runtime that would
  give it work.
- **It leaves Studio alone.** Today a worker resets the tool before it registers: it quits Studio and reopens it on the
  baseline (`Worker.serve`, `src/squadops/remote_execution/serving.py`). Under the launcher it registers first, as not
  ready, with the commit it runs from. It resets Studio only once the runtime has answered that it may take work.
- **It is gone within about a minute.** The launcher asks again as soon as the worker's process exists, and every 60
  seconds after that. The first answer that supersedes the one the worker started on stops it at once, a `pending` one
  included. It holds no claim and has left Studio alone, so this doesn't wait for the Mac to be idle. The revision the
  decision names is then followed by the rules above.
- **While the deploy service can't be reached,** the superseded worker stays up, and the runtime still gives it nothing.

A play already under way when a rollback begins isn't this case: the worker that claimed it was current then. It goes on
until its lease runs out, a minute at most after the runtime is stopped, and is then stopped too. That is today's rule.

### 2.3 The window, as one declaration

- **The window keeps the Mac awake.** The launcher holds a `caffeinate -d -i` assertion exactly while the clock
  is inside the declared window, including its daily hours, and releases it outside. `run-window` stays as a manual
  step for a window the owner wants without changing the settings.
- **Outside the window the worker reads unready.** Its health probe reports `offline` with the reason
  `outside_window`, so nothing is queued to it only to be refused. This holds for a play without input too: the
  window is when the owner lends the Mac, whatever the play does.
- **The settings stay the owner's.** The launcher reads them and never writes them, and it re-reads them each
  minute, so a changed window needs no restart.

### 2.4 What reaches the runtime

| what | how | today |
|---|---|---|
| The window | The registration carries the four settings as written, beside the tool versions. `GET /api/v1/workers` shows them | Absent |
| A connection gap | The first heartbeat that gets through carries the gap: when the first failure was, when the last was, how many, and the last error's kind | Only in the Mac's log |
| A decision superseded | The next heartbeat carries the prepared revision that was discarded, and the sequence number of the decision that replaced it | Absent |
| A stop | A last heartbeat with `stopping` and its reason: `deploy_moved` (to which commit), `drained`, `signal` or `window_ended` | Silence |
| A decision refused | The next heartbeat carries its sequence number, its commit and why: not signed, not fresh, out of sequence, older without a rollback, not on main, not verified, failed to prepare (with the step that failed) or failed to start | Absent |
| The running revision | The registration carries the full commit the worker runs from, and the last sequence number accepted | Absent |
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
| A decision with a wrong signature, one replayed with an old nonce, and one with a lower sequence number | Each is refused by name, and the worker goes on as it is |
| An older commit named by a `deploy`, then by a `rollback` | The first is refused (`older_without_rollback`), the second is followed |
| A deploy read as `pending`, then verified with the same commit | It is followed once it reads `matched` |
| A revision whose worker exits at once, and one that starts and never registers | The revision before it serves again inside the bound, with nobody at the Mac, and the reading says `failed_to_start` |
| **The Mac in use, a revision prepared and waiting, and the deploy rolls back.** Then the Mac falls idle | The last answer reads the rollback, so the prepared revision isn't started. It is reported superseded, and the worker runs the revision the rollback returned to |
| The same, with the launcher restarted while it waits: once before the rollback, and once after it | The same. Nothing is started from what the launcher remembered |
| The same, with the rollback not yet verified when the Mac falls idle | The prepared revision isn't started. The rollback is followed once it reads `matched` |
| **A rollback recorded in the last ten seconds:** the launcher is held after the signed answer and before the worker's process exists, and the deploy rolls back then | The superseded worker may start. It registers, gets no claim and leaves Studio as it was, read from Studio's own log and process. A play queued before the rollback and one asked for after it both go to the revision the rollback returned to, and never to it. The record gives the time from the rollback to its end |
| **The launcher restarted between preparing a revision and starting it:** once before the last answer, and once between that answer and the start. Each is done with the decision unchanged, and with a rollback meanwhile | It asks again every time, with a new nonce. With the decision unchanged the prepared revision starts. With a rollback it isn't started |
| The deploy service unreachable when the Mac falls idle | Nothing new starts, and the worker that was running serves on |
| A launcher replaced by one that can't start | The install puts the old launcher back by itself |
| A play asked for while the worker is on another revision than the deploy | It is refused `worker_revision_mismatch`, and a cycle that needs no Studio launches in the same minute |
| The Mac asleep outside the window | The worker reads `offline` and the reading shows the window, so the silence is expected, not a gap |
| The network lost for a while | The first heartbeat after it carries the gap |
| Starting while the screen is locked | Read, not assumed: whether the tool's reset at start works under a lock. If it doesn't, the launcher waits for an unlocked screen before every start, not only after a deploy |

### 2.6 What stays a person's

These are not defects. The design names them so nothing waits on them unseen:

- **Logging in after a reboot.** FileVault asks for the password at startup, and only a person types it.
- **A Studio update, and the re-qualification that follows it.**
- **Setting a window.** The owner writes the window's settings.
- **Installing the launcher and loading its service.** Its files belong to root, so it takes the owner's password, once
  and at each change of the launcher. The deploy service's public key is put in place then.
- **Keeping the Mac free during a window.** The idle threshold refuses a play when a person is using the Mac. It
  doesn't keep them off it.

### 2.7 While the worker and the deploy are on different revisions

A deploy gives the box back once it is verified. The worker switches later, when the Mac is unlocked and idle. In
between, a play would be run by one revision's worker for another revision's runtime.

- **Work that needs Studio is refused** (`worker_revision_mismatch`) while no worker that serves it runs the deployed
  revision. That covers a cycle's launch that needs the tool, a play asked for, and a claim of one already queued.
- **The claim itself is where it's decided,** in the transaction that would grant it (`WorkerRegistry.claim`). It is
  granted only when all three hold: the worker registered the runtime's own full commit, the deploy's record in service
  reads `matched`, and no deploy holds the box. A worker that registered no commit is refused too. Otherwise the work
  stays queued for a worker that is current.
- **The worker is told.** The runtime's answers to a registration and to each heartbeat say whether it may take work, and
  why not. Until one says that it may, the worker doesn't touch Studio (§2.2).
- **Nothing else is held.** A cycle that needs no Studio launches as usual.
- **It is the rule a missing worker already follows,** with one more reason. `no_worker_for` already narrows the workers
  that serve an operation to those that hold the right place, and says which don't
  (`src/squadops/remote_execution/leasing.py:292`), and `claimable_by` (`:108`) decides a claim. Both take the
  revision the same way. A Campaign's launch then waits and escalates as it does today when no worker is there.
- **Full commits are compared.** The runtime knows nine characters of its own today (`SOURCE_HASH`), so its image is
  given the full id.
- **It ships with following a deploy, and not before.** Until then the worker moves by hand, and this rule would refuse
  every play from a deploy until someone moved it.

## 3. What following a deploy trusts

A worker that follows a deploy runs, under the owner's login on the Mac, the code of whichever commit the deploy
names. So whoever can get a commit onto main and deployed can run code on that Mac. Today the same is true, except
that a lane's session picks the moment.

- **This design binds it to the deploy's authorization.** The launcher follows only a signed decision for a verified
  deploy of a commit on main, and the owner authorizes each revision until graduation (the deploy route's §5 row 4).
- **Something on the network path can't choose the revision.** It can't sign, it can't replay, and it can't name an
  older commit. It can keep the launcher from hearing anything, and then the worker stays where it is and stops
  matching the deploy, which is refused and seen (§2.7).
- **What remains at risk:**
  - **The signing key is on the deploy's box,** under the account the lanes share there until the handover. Whoever has
    that shell can sign a decision. They still can't name a commit off `main`.
  - **The launcher and the worker run as the owner's user,** because Studio needs a person's login session. The
    launcher's files are out of the worker's reach. What the launcher remembers and its process aren't, so a hostile
    revision could stop it or make it forget. The nonce still keeps an old decision from being played back.
- **Until the deploy route is built,** the launcher follows nothing: it runs a revision named by hand. The hand script
  moves into `scripts/dev/` and the runbook, so the lane's restart is in the repository and repeatable.

## 4. In what order it is built

1. **The reporting** (§2.4): the window and revision in the registration, the gap, the last heartbeat and the
   refused revision. It needs nothing else first.
2. **The hand restart script** in `scripts/dev/`, and a runbook for the worker under `docs/ops/`.
3. **The launcher, its recovery and the window's awake assertion** (§2.1, §2.3), running a revision named by hand.
4. **Following a deploy, and refusing Studio work on a mismatch** (§2.2, §2.7), after the deploy route verifies its
   deploys and signs its decisions.
5. **The readings on the Mac** (§2.5), each recorded.
6. **Loading the service:** on the owner's word.

## 5. What the gate is asked to approve

**The owner approved these on 2026-12-21,** as recommended, with the correction to row 6.

| # | decision | recommended |
|---|---|---|
| 1 | Where the design is recorded | A numbered amendment to SIP-0117, in the pull request that builds part 1 |
| 2 | What runs under the service | A launcher that no deploy replaces, installed by the owner and owned by root, with the worker as its child (§2.1) |
| 3 | What the worker follows | The deploy service's signed decision for a verified deploy of a commit on main, fresh and in sequence (§2.2) |
| 4 | When it follows an older revision | Only on a rollback's own decision, newer than the one the running revision came from (§2.2) |
| 5 | Where a revision runs from | Its own directory and virtual environment in the launcher's directory. The lane's checkouts are never the worker's |
| 6 | When a switch happens, and what if it fails | After the claim in flight is submitted, with the Mac unlocked and idle at or over its threshold, and on a decision read again at that moment. A worker that doesn't register inside the bound is replaced by the revision before it |
| 7 | While the worker and the deploy differ | Work that needs Studio is refused, and nothing else is (§2.7) |
| 8 | What keeps the Mac awake | The declared window, held by the launcher. `run-window` stays for a one-off |
| 9 | The worker outside its window | `offline`, with the reason `outside_window` |
| 10 | What the runtime is told | §2.4's additions, on the existing registration and heartbeat routes |
| 11 | Until the deploy route is built | The launcher runs a revision named by hand. The hand script and its runbook are in the repository |
| 12 | What is tested, and how | §2.5's conditions, each a recorded reading on the MacBook as it is used |
| 13 | What stays a person's | §2.6's five, named in the runbook |

**It changes a host setting when the service is loaded,** so that step waits for the owner's word, as every host
setting does. No credential is added: the worker keeps its one client secret.
