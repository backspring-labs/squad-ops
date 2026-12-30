---
sip_uid: '17969119936491554'
sip_number: 119
title: Deploy Route
status: accepted
author: jladd
approver: null
created_at: '2026-12-10T00:00:00Z'
updated_at: '2026-12-26T00:59:42.250195Z'
original_filename: SIP-Deploy-Route.md
---
# SIP-0119: Deploy Route

**Status:** Accepted on 2026-12-25, by the owner's word that day. **The owner approved the design on 2026-12-21** at the
2.11 gap assessment's gate, with one correction (`docs/plans/2-11-0-plan.md` §1, §6; the owner's D7 of 2026-12-10).

**Amended on 2026-12-25** (§6.1): the signed decision of §3.9 is built with its reader, and not with the service.
**And the same day** (§6.5): the service also scans a release's records file for the deploy's secrets.

**Revised on 2026-12-20,** after the worker's lifecycle design (#3637) and both lanes' readings of it that day:
`/health/deploy` serves the latest record's verification and its outcome (§3.2, §3.6). The worker's design read it then.
Since 2026-12-21 it follows the signed decision instead (§3.9).

**Revised on 2026-12-21,** before the owner's outside review, for faults the Spark lane found reading it against
the code at `c642b999`. Each is fixed where it stood:
- **What a rollback returns to** (§3.7). The steps marked whatever was running as the rollback target, verified or
  not. Now only a verified revision is one, and a revision that was verified and then went wrong has a way back
  too.
- **When the box goes back to the squad** (§3.5). It went back before the verification, and it was held by a lease
  that ends by itself within an hour. Now the deploy holds it until the revision is verified or rolled back.
- **What a rollback puts back** (§3.7). It named the images alone. The mounted configuration goes back with them.
- **A paused Campaign refuses a deploy** (§3.5), and **the backup a rollback needs is kept** (§3.7). Neither
  followed from what the design leaned on.

**Revised after the outside review of 2026-12-21** (changes requested; the packet and its answer are on #3531). The
verified history and the hold with no expiry stand. What changed:

| the review asked | where |
|---|---|
| The owner's authorization for a restore that discards later writes | §3.4, §3.7 |
| Writers shown stopped before an offline rollback | §3.5, "Nothing may be writing" |
| Verified images kept by immutable digest, apart from a rehearsal's | §3.6, §3.8 |
| A verification baseline kept outside the candidate | §3.6 |
| Hung and interrupted operations in the overdue report | §3.5, "overdue" |
| A rehearsal authorized, and its copy of the data isolated | §3.4, §3.8 |
| The decision the worker follows, authenticated and in sequence | §3.9 |

**Corrected on 2026-12-21, by the owner's ruling:** "Maintain writer quiescence throughout database recovery, including
protection against reconnecting writers." The design read that nothing was writing once, before it began. Now a
fence keeps every writer out until the target's own runtime starts (§3.5, "Nothing may be writing").

**Corrected on 2026-12-22, after the outside review.** The owner accepted the recovery in principle, with one correction:
the design let the writers' role log in again before the target's runtime had started, and found an unexpected
connection only afterwards. "Detecting it afterwards is insufficient." **The owner approved the correction below the same
day.**
- The fence now comes down onto a new password, so the server refuses whoever was still trying (§3.5, "How the fence
  comes down").
- Every identity that can write to a restored database is listed, and one that isn't on the list refuses the step
  (§3.5, "Who can write to a restored database"). Making the list found a real gap: a restored database let three other
  roles connect.

**Targets:** 2.11, as operational hardening: the owner's ruled exception to an odd minor's feature-free rule.

## Intake check

Checked against `sips/PORTFOLIO.md` before this draft was recorded (CLAUDE.md, "SIP System").

- **Overlaps, each with its boundary:**
  - **SIP-0081 Profile-Driven Bootstrap and the Edge Deployment Profile (cluster 12).** A profile says what an
    environment is and how it is first stood up. This SIP says how a named revision is put in service on an
    environment that is already up. It changes no profile.
  - **SIP-0062 Auth Boundary.** It adds realm roles and scopes for deploying, verifying and authorizing. They are
    declared where every role is (`src/squadops/auth/models.py`), and SIP-0062 gets its numbered amendment in the
    pull request that adds them.
  - **SIP-0109 Campaign Orchestration §24dw, the box lease.** A deploy holds the box through its one lease and
    builds no second lock. The lease gains a fourth holder, the deploy's, whose hold doesn't expire (§3.5). The
    rules of the other three don't change. SIP-0109 gets its numbered amendment in the pull request that adds it.
  - **SIP-0117 Game Development Platform.** A worker that follows a deploy follows this service's signed decision
    (§3.9). This SIP signs and serves it, and says nothing else about the worker (#3533;
    `docs/plans/2-11-worker-lifecycle-design.md`).
  - **The deploy record (#1720, #80).** Kept as it is, and referenced by the new journal.
- **Conflicts:** none found.

## Delivery ledger (current as of 2026-12-25)

| part | status | where |
|---|---|---|
| The deploy service, its interface, its journal, its identities, its hold on the box and its verification (§3.1 to §3.6) | **shipped** | 2.11: the runtime's side #3840, the service #3841 (its installation is the demonstration's first step) |
| Rollback, with the rule for a migrated database (§3.7) | **shipped** | 2.11: #3841, and the migrations' declaration #3840 |
| The rehearsal: a revision tried outside production (§3.8) | **shipped** | 2.11: #3841 |
| The scan of a release's records file (§6.5) | **shipped** | 2.11: #3843. Its trial on a second machine is #3547's |
| A stored document whose shape changes says how it rolls back (§6.6) | **shipped** | 2.11: #3846 |
| A revision on `next` is accepted beside one on main (§6.7) | **shipped** | 2.11: #3894 |
| The installation on the box, and the demonstration: a failed deploy, a rollback and a recovery (§4) | **placed** | 2.11, #3532 |
| The signed decision a worker follows (§3.9) | **unplaced**, deliberately: it is built with its reader, the part of the worker's lifecycle that left 2.11 (§6.1; SIP-0117 R5.65) | none |
| A second deploy standing beside the first (§3.8) | **dropped** here (§6.8): SIP-0120 has it, in a machine of its own | none |
| A standing delegation that authorizes routine revisions without the owner's word on each (§3.4) | **unplaced**: the owner sets it at graduation, and it isn't built before then | none |

**What closes this SIP:** the placed row shipped, and the two unplaced rows shipped or dropped by a numbered
amendment.

## 1. Summary

A small service on the deploy's host puts a named revision of SquadOps in service, verifies it, and can return to
the last revision that was verified. It takes a revision and an action, and never a command. It isn't part of the
runtime it deploys. Every request, refusal, step and failure is written to a journal that survives the service's
own restart and is readable while the runtime is down.

## 2. Motivation

**What a deploy is today** (read at `de6189c8` and on the running deploy, 2026-12-10):

| fact | where |
|---|---|
| A deploy is `scripts/dev/ops/rebuild_and_deploy.sh` followed by `scripts/dev/verify_loaded.py`, run from a shell on the box | 317 deploy records since 2026-09-29, each naming the script that wrote it |
| It builds whatever the checkout holds. A build from uncommitted changes is marked `-dirty` and still deploys | `rebuild_and_deploy.sh:31-35` |
| It doesn't look for a live Campaign | The script never mentions one |
| Its backup is taken first and is allowed to fail | `rebuild_and_deploy.sh:264-268`: "deploying anyway" |
| The loaded checks' result is printed and stored nowhere | `verify_loaded.py` |
| The record of a deploy is a table in the database the deploy migrates, served by no route | `deploy_records`; `GET /api/v1/deploys` answers 404 |
| No rollback is written down | `docs/ops/` |
| Who authorized a deploy is recorded nowhere | — |

**Why it matters now.** From 3.0 an operator's crew builds SquadOps as well as running it (the 2.11 plan's §0). Its
accounts on the box have no right to the container engine or to the deploy's files (§5), and the plan asks for a deploy
that isn't a shell. So a change it makes can't reach service without a lane, and a change that fails can't be undone
without one.

## 3. Design

### 3.1 The service, and where it runs

- **A host unit, `squadops-deployer`,** installed the way the backup and the memory watchdog are
  (`scripts/dev/ops/install_host_unit.sh`, `infra/systemd/`). It is long-running and has no timer.
- **Its own checkout and environment,** apart from the deploy's. A deploy changes the deploy's directory and never
  the service's. The service's own revision moves only by the owner's hand.
- **Its checkout, its journal, its two secrets and its copies of a backup sit in its account's home directory,** which
  no other account on the box can enter. The service reads that at its start, and doesn't start without it.
- **The deploy's directory becomes the service's.** Today it is the main checkout on the box, which holds the
  deploy's environment file, its volumes and its records. From the route's first use nobody works in it: it sits
  detached at the revision in service, and a tree that differs from that revision refuses a deploy.
- **That includes the lanes.** Today both lanes pull, branch and keep worktrees from that checkout. Before the
  route's first use they move to a clone of their own, and it is a precondition of the rung where the route is
  first used.
- **It runs the target revision's own scripts.** The service checks, locks, checks out, backs up, invokes
  `rebuild_and_deploy.sh all` and `verify_loaded.py` as that revision has them, and records. It holds no second
  copy of how SquadOps is built.
- **It always deploys everything.** There is no per-service form. A revision is one thing, and a deploy that is
  repeated leaves what the first left.
- **In the code:** `src/squadops/deploy/` holds the requests, the checks, the states and the journal's format. The
  host's side (git, compose, the backup, the hold on the box) is one port with one adapter. `squadops.deploy.main` is a
  new composition root, added to `docs/architecture/composition-roots.md` and its guard.

### 3.2 The interface

It conforms to the route-lane standard, on its own host and port.

| route | does | scope |
|---|---|---|
| `GET /api/v1/deploys/current` | What is in service: the revision, the record's id and its state; the known-good revision and the verified one before it; what a rollback would return to; whether recovery is needed, and whether it is overdue (§3.5) | `deploys:read` |
| `GET /api/v1/deploys` and `/{id}` | The journal's records | `deploys:read` |
| `GET /api/v1/deploys/procedure` | The written recovery procedure, served from the service's own checkout | `deploys:read` |
| `POST /api/v1/deploy-authorizations` | Authorizes one revision for a rehearsal, for a rehearsal and a deploy, or for one restore (§3.4) | `deploys:authorize` |
| `GET /api/v1/deploy-authorizations` | The live authorizations: each one's revision, who gave it, when, and when it lapses | `deploys:read` |
| `POST /api/v1/deploys` | `{action, revision, idempotency_key}`. The action is `rehearse`, `deploy` or `rollback` | `deploys:execute` |
| `POST /api/v1/deploys/{id}/verifications` | The independent reading of what is running (§3.6) | `deploys:verify` |
| `GET /health/decision?nonce=…` | The signed decision a worker follows (§3.9). It holds no secret and changes nothing | none |

- **A revision is a full commit id.** A branch name, a tag or "latest" is refused.
- **Nothing in a request is executed.** The body has three fields, and the service's steps are fixed.

**One read is added to the runtime:** `GET /health/deploy`, the latest deploy record's id, its revision, and its
verification: `matched`, `not_matched` or `none` yet, with the verifier's role (`deploy-verifier`) and the time.
It sits in the unauthenticated probe lane beside `/health/agents`, which already gives each agent's revision, so it
names no identity: which identity verified is on the authenticated record (`deploys:read`, §3.6). It is the
runtime's own account of what it is, for people, for an operator's client and for verification to compare. It also
gives the deploy's hold: the record that holds the box, since when, and whether it is overdue (§3.5).
- **Nothing acts on it.** It is unauthenticated, and the runtime that serves it is what a deploy replaces. The worker
  follows the service's signed decision instead (§3.9).

### 3.3 Identities

| role | scopes | held by |
|---|---|---|
| `deployer` | `deploys:read`, `deploys:execute` | The crew's deploying identity. It can do nothing else in SquadOps |
| `deploy-verifier` | `deploys:read`, `deploys:verify` | An identity that isn't the deployer |
| `admin` | adds `deploys:authorize` | The owner |
| the service's own client on the runtime | `box:deploy` | The service, to take and give back the deploy's hold on the box (§3.5). Nothing else |

- **Separation is enforced per client.** The route refuses a verification from the client that deployed. It can't
  see who stands behind a client: an operator's service may hold both keys and bind each to a different caller.
  That distinct actors stand behind the two clients is the operator's to enforce and record.
- **`box:deploy` is a scope of its own,** held by this client and by admin alone. `box:operate` is due to be granted to an
  operator's client (the 2.11 matrix's row 22), and a hold that doesn't expire isn't that client's to take.
- **Tokens are the deploy's realm's.** The service validates them against the realm's signing keys, which it keeps
  on disk. The identity provider isn't rebuilt or restarted by a deploy.
- **What that leaves:** while the identity provider is down no new token is issued, so nothing can be requested.
  That is a host failure, and it is the reboot runbook's (#3545).
- **The service holds two secrets:** that client's, and the key it signs decisions with (§3.9). Both are files only
  its account reads.
- **The service runs as the Unix account that owns the deploy today,** with that account's rights over the
  container engine. The interface is what restricts it. A dedicated account would move the ownership of every
  volume, and isn't proposed.

### 3.4 Authorization of a revision

- **Through the ladder and exercise D, the owner authorizes each named revision** (D10). The authorization is a
  record: the revision, who gave it, when, and when it lapses. A deploy with no live authorization for exactly that
  revision is refused.
- **An authorization names what it covers:** a rehearsal alone, or a rehearsal and a deploy. A rehearsal builds and
  starts code on the box, beside a copy of production's data (§3.8), so it isn't run on the merge alone.
- **A rollback that leaves the database alone needs none.** It returns only to a revision that was authorized and
  verified in its turn (§3.7).
- **A rollback that restores a backup needs the owner's, every time.** The refusal names the backup, its time, and what
  would be lost by table and count. The authorization names that backup and is used once.
  - It can't be given ahead with the deploy's. What would be lost isn't known then.
  - Nothing narrower is safe to compute. The agents' status rows are written all the time, so "nothing was written
    since" is never true, and a list of tables that don't count would be a list to get wrong.
  - This narrows the 2.11 plan's D10 table, which says a rollback to the known-good revision needs no fresh approval.
- **Putting back a revision that was rolled back is a deploy,** and needs an authorization given after the rollback.
- **The live authorizations can be read** by the deployer and the verifier. A crew waits for the owner's act and
  records which authorization it relied on. It doesn't learn of one by asking for a deploy and being refused.
- **A standing delegation is a second kind of authorization,** set by the owner at graduation and never wider than
  the merge delegation. The service asks one question either way: is this revision covered. It isn't built in this
  SIP's placed parts.

### 3.5 What a deploy does, in order

Each step is written to the journal before it starts.

| step | refuses or fails with |
|---|---|
| 1. The request is well formed, and no other is in progress. A rollback isn't refused by one that is past its bound or interrupted | `malformed`, `deploy_in_progress` |
| 2. The revision is on main, or on `next` (§6.7), read fresh from the remote | `not_on_main` |
| 3. A live authorization covers it | `not_authorized` |
| 4. The revision is already in service and verified: answer with that record and stop | — |
| 5. What is in service is the known-good revision, in every service (§3.7) | `in_service_unverified` |
| 6. The deploy takes its hold on the box. Nothing launches from here until step 13 | `campaign_live`, `run_in_flight`, `box_held`, `runtime_unreachable` |
| 7. Every model the revision's profiles name is already on the box | `model_missing` |
| 8. A backup is taken and restored into a scratch database to prove it | `backup_unverified` |
| 9. The deploy's directory is clean, and is moved to exactly the revision | `tree_dirty` |
| 10. The revision's own deploy script runs, and the image id of every service is recorded | `build_failed`, `start_failed` |
| 11. The revision's own loaded checks run, and their rows are stored as the revision's own evidence (§3.6) | `checks_failed` |
| 12. The record waits for its verification, and the deploy keeps the box | `not_matched` |
| 13. A verification that reads `matched` makes the revision the known-good one, and gives the box back | — |

- **A deploy starts only from a verified revision** (step 5). So there is always something verified to return to,
  and no deploy is ever put on top of one nobody verified.
- **A refusal at steps 7 to 9 has changed nothing in service,** so it gives the box back, once any service stopped for
  step 8's backup is running again. When the deploy is a second try (below), an earlier try did change something, and
  the box stays held.
- **A deploy happens between Campaigns.** A Campaign that has started and hasn't completed refuses it, a paused or
  an escalated one included. To deploy under it, it is finished or aborted first. That is stricter than the
  operator's lease, which a paused or escalated Campaign doesn't refuse (`QUIESCENT_CAMPAIGN_STATES`,
  `src/squadops/campaigns/box.py:257`).
- **The backup is required here.** Today's script goes on without one.
- **Step 10 takes the script's exit code as its answer,** so #3653 comes before the service's first deploy (the outside
  review of #3650, 2026-12-22). Without it, that code was 0 when the rebuilt runtime API or console never became
  healthy. With it, 0 means that everything the script started is healthy by its end, and hasn't crashed since.
- **The engine and the models aren't the route's.** It never switches an engine or pulls a model. Step 7 refuses
  and the crew escalates.
- **The deploy keeps the box until the revision is verified or rolled back.** That holds for a failure at step 10
  or 11, for a verification that read `not_matched`, and for one nobody has made yet. The only actions accepted
  then are a rollback, or the same revision again.
  - **The same revision again starts at step 9 and keeps the first try's backup.** A new one could be taken after the
    failed try had migrated the database, and a rollback would then restore the wrong state.
  - **The cost:** the squad launches nothing until a second identity has verified the deploy. That is one request.
  - **Without it** a Campaign could start on a revision whose verification then reads `not_matched`, and the way
    back would be cut under it.

**How the box is held.** The hold is the box's one lease with a fourth holder, `deploy`, beside the squad, the
supervisor and the operator (`LeaseHolder`, `src/squadops/campaigns/box.py`).
- **It carries no expiry, and names the deploy's record.** An operator's lease can't serve here. It lasts an hour at
  most (`OPERATOR_LEASE_MAX_S`) and then ends by itself. A failed deploy left for longer, or a service that was
  down when its lease ran out, would let the squad launch on a revision nobody verified.
- **The other leases expire so that a holder that crashes can't keep the box.** Here keeping it is the safe side.
- **It ends in three ways:** a verification that reads `matched`, a refusal before anything changed (steps 7 to 9),
  or the owner's own release, which the record names. The service's restart doesn't end it.
- **It is a row in the runtime's database,** so it stands across the restarts a deploy makes. After a rollback that
  restored a backup, the service writes the hold again before it starts the runtime.
- **A refused launch names the deploy's record,** and a Campaign's launch waits in `launch_blocked`, as it does
  under an operator's lease. A run already queued waits for as long as the hold lasts. Under an operator's lease it
  waits for what remains of the lease and then fails (`src/squadops/execution/run_admission.py`), and this hold has
  no remainder to read.

**A rollback works with the runtime down.** The service asks the runtime for the hold, and a new deploy is refused
when it doesn't answer. A rollback isn't: a runtime that fails to start is the plainest reason for one.
- A runtime that doesn't answer may still be running and writing, so the service first shows that nothing is (below).
- The service then writes the hold in the database itself, before it starts the runtime, so the runtime comes up
  already held.
- It is the one case where a started Campaign doesn't refuse, because nobody can finish or abort it. The record names
  the Campaign, and its next launch waits in `launch_blocked` once the runtime answers.
- The hold stops what would start. What the runtime does at its start with a run that was under way is unchanged.

**Nothing may be writing,** from before a rollback begins, or a backup that a restore would use is taken, until the
target's own runtime starts. A service that doesn't answer isn't a service that has stopped. And one that has stopped
can come back: started by hand, or by whatever still retries. So the service does this, in order, and records each
reading:
1. It ends the step an overdue or interrupted deploy left running, and reads that its processes are gone.
2. **It raises the fence:** the database role the writers use is denied login. The runtime and the Prefect server share
   one role, and it is a superuser, which a connection limit doesn't stop. The service works under a recovery role of
   its own. That role has no password, so it is reached only through the database container's own socket.
3. It stops the runtime, the Prefect server, the agents and the sandbox service, and reads each one's state from the
   container engine. The Prefect server keeps its state in the same database (`docs/ops/database_restore.md` §2).
4. It reads that no session but its own is open on the `squadops` database (`pg_stat_activity`). This comes after the
   fence, because a session that was already open outlives it. On 2026-12-21 the runtime held four and the Prefect
   server five.
5. It names each queue that still holds messages. They stay where they are, and the record lists them.

- **The fence stays up for all of it:** the backup, the rename of the database that is kept, the restore, and the hold's
  row. Before each one the service reads the fence and the sessions again.
- **It comes down once, and onto a new password** (below).
- **The database server keeps it, and not the service.** The journal names it before it is raised. So it is still up
  after the service stops or the server restarts, and `current` says that it is. That is the safe side to fail on.
- Anything still running or connected refuses the step (`writers_active`), and names what it is. The service doesn't
  end a database session it can't account for. The fence and the hold stay, and the rollback is asked for again. A
  deploy that is refused while its backup is taken has changed nothing, so its fence comes down and its services start.
- **The identity provider and the observability service aren't fenced.** Each has a role and a database of its own. The
  nightly backup uses the writers' role, so one that falls inside a recovery fails, and says so.
- **Tried on 2026-12-21** on a throwaway server of the deploy's version, with a writer that reconnected about twenty
  times a second. Without the fence, the restored database held 14 rows its backup didn't. With it, none, across a
  restart of the server.
- **The Studio worker writes only through the runtime,** so it can't write once the runtime has stopped. A result it
  brings back later carries a session and a lease the restored database doesn't know, and is refused.

**How the fence comes down.** A login allowed again on the old password lets in whoever is still trying, before the
target's runtime has started. Reading the sessions afterwards finds a write that is already made. So the old password
never works again, and the runtime is the first to hold the new one:
1. Every writer still reads as stopped, no session but the service's own is open, the restored database reads as the
   backup does, and the hold is written.
2. The service makes a new random password and sets it on the role, **while the role still can't log in.** It gives the
   server only the password's verifier, so the password is in no statement and no log. The journal says that it changed.
3. It writes the password where the target's services read it, in files only the deploy's own account can read. It
   recreates the database's own container, which carries the password in its environment: left as it is, the next
   `docker compose up` would recreate it under a running runtime.
4. It allows the login and starts the target's runtime, alone and already held. Nothing else has the password.
5. Once the runtime is healthy, the service starts the Prefect server, the only other service that needs the password.
   Then it starts the rest, which hold none.

- **The server refuses everything that held the old password,** for as long as it goes on trying: a stopped container
  started again by hand, a script, another machine.
- **A service that stops between these steps** raises the fence again when it returns, and starts from step 2 with
  another password.
- **The sessions are still read after the start.** One that belongs to no container the service started puts the fence
  back and stops the runtime. It is a second look, and no longer what keeps a writer out.
- **A fence raised only for a deploy's backup comes down the same way,** before step 10 starts anything.
- **Tried on 2026-12-22** on a throwaway server of the deploy's version, both ways, with a writer that never stopped
  reconnecting on the old password:

| the login comes back on | its writes in the 3 seconds before the runtime's first | the first row after the backup is |
|---|---|---|
| the old password | 113 | the stale writer's |
| a new password | 0, each try refused by the server | the runtime's |

  A second trial added a stopped container started by hand, a release that died half way, and a restart of the server
  before the runtime started. Nothing got in.

**Who can write to a restored database.** The service reads this list from the server before the restore, and again before
the fence comes down. Anything else that could write refuses the step (`writer_unlisted`): a role that can log in, a
superuser, a member of the writers' role, a rule that lets a connection in, or a job inside the server.

| who | how it could write | what holds it |
|---|---|---|
| The writers' role. The runtime and the Prefect server have its password | Over the network, from this box or another | The fence, then the new password |
| The roles of the identity provider, the observability service and the integration tests | Over the network, each with its own password. **A new database lets every role connect,** and in the trial one of them wrote to the restored one | The restored database is made closed to connections. The right to connect is taken from everyone but its owner, and only then is it opened, restored into and given its name |
| The recovery role | Only inside the database's container. It has no password, so the network refuses it | It is the service's own |
| The server itself: a subscription, a scheduled job, a prepared transaction | With no login | Read on 2026-12-22: there is none |
| Whoever can run a command inside the database's container: the deploy's own account, and root | As any role. No password is asked there | The fence refuses the writers' role there too. **Once it is down, nothing in the database can.** Thirteen of this repository's scripts go in that way: eleven only read, the backup writes a scratch database of its own, and one sets the roles for the deploy's own script. Who has that account is §5's first risk |
| The Studio worker | Only through the runtime | The runtime is stopped, and its old lease is refused later (above) |

**A deploy nobody finishes is said to be overdue.** While the box is held the squad launches nothing, so no state may
wait unseen. `recovery_overdue` is read from the time of the record's last line, against a bound:

| the record | overdue when |
|---|---|
| `failed`, `not_matched`, or waiting for its verification | It has stood that way past the bound |
| A step still running | The step has run past its own bound. That is a hung deploy: nothing has failed, and nothing will |
| `interrupted` | At once |
| The service itself is down | The runtime reads it from the hold, which carries the record's id, its step's bound and the time |

- **A rollback is accepted once a step is past its bound,** and begins by ending that step. Before this, step 1 refused
  it because a deploy was in progress, so a hung deploy blocked its own way out.
- It is on `current`, on the runtime's `/health/deploy`, and in the refusal of every launch.
- It is computed where it is read. No timer is added (the owner's ruling of 2026-11-08).
- The service does nothing by itself at the bound. A rollback nobody asked for would be the service acting
  without a request.
- Whoever operates the box watches `current` and escalates to the owner. The route doesn't depend on that watch: the
  state is on every read, and on every refused launch.

### 3.6 The record, and its verification

- **The journal is a file the service appends to,** outside the database and outside the deploy's directory. One
  line per step, synced before the step starts. The deploy record the runtime keeps (`deploy_records`) is written
  as now, and the journal names its id.
- **A record holds:** the request and who made it; the authorization and who gave it; the revision and the
  known-good revision; each step with its time and result; every running service's image id; the backup's file and its
  proof; the revision's own checks by row; the baseline's readings; the engine and the models; the verification and
  who made it.
- **After a crash,** the service reads its journal at start. A record whose last line isn't an end is marked
  `interrupted`, what is actually running is read and written beside it, and `current` reports that recovery is
  needed.
- **Verification is made by another identity.** On a verifier's request the service takes the baseline's readings. The
  result, `matched` or `not_matched`, is recorded under the verifier's name in the journal and on the runtime's
  deploy record. `/health/deploy` serves the outcome with the verifier's role, never the name. The deployer's own
  request for it is refused.
- **What decides is the baseline, and it isn't the candidate's.** It is code in the service's own checkout, which moves
  only by the owner's hand (§3.1). A candidate that weakened its own checks would otherwise pass them. It runs
  nothing the candidate wrote:
  1. every running container is on the image id step 10 recorded, and the image's revision label is the revision;
  2. the framework's files in each running container (`src/squadops`, `adapters`, `infra/migrations`, the
     configuration) hash to the same files at that commit in the service's own clone. They are copied out and read,
     never run. A file the commit doesn't hold is named, and only those the build is known to write (the prompt
     pack's stamp) are allowed;
  3. the migrations the database lists are that commit's files, and nothing else is newly applied;
  4. each service is healthy, and `/health/deploy` and `/health/agents` name the same revision;
  5. a launch is refused while the record is unverified.
- **The candidate's own loaded checks are its own evidence.** They must pass (step 11), since they read behaviour the
  baseline can't. They never make a verification `matched` by themselves.
- **A check row the candidate changed or removed is listed,** against the known-good revision's rows, on the
  authorization the owner reads and on the record.
- **`matched` needs every service at the revision,** and a record's own revision can't stand in for that. Read on
  2026-12-21, the newest deploy record (`dep_a4c9c5c7ef7b`) names `c642b999e`, because a deploy of the console alone
  wrote it, while the runtime, the sandbox service and all eight agents run `7dd2c08ea`. The console's image
  carries no revision label at all, so nothing can read which revision it is: it gets one with this SIP's build.
- **A revision becomes the known-good one only when it is verified,** at step 13 and nowhere else.
- **Its images are kept by their id,** which is the digest of the image's content. The journal holds the id of every
  service, those pulled and not built included, since the compose file names them by tags that can move. A tag,
  `known-good-<revision>`, is put on each as well, because the weekly reclaim removes untagged images
  (`scripts/dev/ops/prune_docker.sh`). A rollback starts a service only when the tag still resolves to the journal's
  id. Otherwise it refuses (`image_changed`).

### 3.7 Rollback, and a migrated database

**What it returns to.** The service keeps two verified revisions: the known-good one, and the one that was verified
before it.

| in service | a rollback returns |
|---|---|
| A deploy that failed, read `not_matched`, or was never verified | The known-good revision |
| The known-good revision, found bad after it was verified | The verified revision before it |

- **It never returns to a revision nobody verified,** and it never goes forward. When there is no verified revision
  to return to, it is refused (`no_rollback_target`).
- **After a rollback, the revision it returned to is the known-good one** once its own verification reads `matched`.
  The one it left is no longer a target. After a rollback from a verified revision, no target is left until another
  deploy is verified.
- **A rollback that fails is asked for again with the same target.** The box stays held, and what a rollback would
  return to is on `current`.
- **The verified revision before the known-good one stops being a target when a failed deploy leaves its migrations
  behind.** Each migration declares only that the revision just before it still runs (below), and nothing says an
  older one does.
- **The first deploy by the route has no history to lean on.** At its first use, and after any deploy made by hand,
  the service finds a revision in service that it never verified. It writes a record of what it found, and refuses
  to deploy (`in_service_unverified`) until a verifier reads that record `matched`. So the route's first use follows
  one full deploy by hand, of one revision: what runs today is two (§3.6).

**What it puts back,** in this order, with no build, so that it works when a build is what failed:
1. the deploy's directory, moved to the revision. The compose file is in it, and so is the configuration that the
   proxy, the collector and the dashboards mount from it (`docker-compose.yml:865`, `:878`, `:906`, `:968`);
2. the database, when the migration's rule below asks for it;
3. the revision's images, by the ids the journal holds (§3.6);
4. on a deploy that reads its prompts from the registry, that revision's prompts, before the agents start. On this
   deploy the images carry them;
5. the revision's loaded checks. Then it waits for its verification with the box held, as a deploy does.

Nothing is put back until nothing is writing, and the fence of §3.5 stays up until the target's runtime starts.

**What it doesn't put back:** what a deploy added to the realm and to the environment file. The deploy script adds what
is missing from each and removes nothing.

**The database:**
- **The schema.** Migrations are applied forward when the runtime starts, and an older runtime ignores a migration
  it doesn't have (`api/runtime/migrations.py`). So older code runs on a newer schema as long as the change added
  to it.
- **Every new migration says which kind it is,** in its first lines:
  - `-- rollback: compatible`: the previous revision runs on the migrated database. A rollback leaves the database
    alone.
  - `-- rollback: restore`: it doesn't. Before such a deploy the backup is taken with nothing writing (§3.5). A
    rollback restores it, by the procedure in `docs/ops/database_restore.md` (#3582), whose own rule is the same: a
    restore into the deploy is the owner's word, each time. That page also names what a restore loses and what the
    runtime acts on when it starts on one. Its step that empties the held-out plays again (§5) is part of every restore
    the service makes, and it comes before the fence comes down.
- **A restore loses what was written after the backup,** so it needs the owner's authorization, whatever was written
  (§3.4). The database in service is renamed and kept, never dropped, so what was lost can still be read.
  - **The cost:** when such a deploy fails, the squad stays stopped until the owner answers. A migration that needs it
    is rare. By a rough reading, five of the repository's 102 migrations drop, rename or rewrite something.
- **The backup is kept for as long as a rollback could need it.** The nightly script keeps the seven newest dumps, and
  every deploy's own dump counts as one (`scripts/dev/ops/backup_db.sh:23`, `:54`), so a week of ordinary use
  removes it. The service keeps its own copy until the revision before the deploy is no longer a target.
- **A guard holds the declaration:** a migration added after this SIP ships without one fails CI.

### 3.8 Trying a revision outside production

**A second deploy can't stand beside the first on this box as the compose file is.** It fixes 27 container names
and every host port, and the box has one engine. **Since 2026-12-29 another SIP has that part (§6.8):**
`sips/accepted/SIP-0120-Test-Copy.md`, a throwaway SquadOps on which a builder tries a change before it merges. The boundary:
this SIP keeps whatever touches the real deploy, the rehearsal on a copy of its data included.

**What is built instead is a rehearsal,** the `rehearse` action:
1. the revision's images are built under a compose project and tags of the rehearsal's own (`rehearsal-<revision>`),
   and nothing in service changes;
2. the latest verified backup is restored into a scratch database, and the revision's migrations are applied to it;
3. the revision's runtime image is started once against that database, and the loaded checks that need no agent
   are run in it.

   Steps 2 and 3 were run by hand for #3582 on 2026-12-16, with the deploy's own images on an internal Docker
   network (`docs/ops/database_restore.md` §9).

| a rehearsal shows | it doesn't show |
|---|---|
| The images build | An agent taking work from the queue |
| The migrations apply to a copy of production's data | A cycle, a Campaign or a play |
| The runtime starts and loads what the revision says it loads | The worker |

- **Behaviour is still shown by replay on stored evidence or by a cycle after the deploy,** and a record says
  which, and what that proof can't reach.
- **A rehearsal needs the owner's authorization** (§3.4). It is the first time the revision's code runs on the box, by
  an account that controls the container engine.
- **A rehearsal's artifacts can't become a rollback's.** Its images carry its own tags, are never tagged
  `known-good`, and are in no deploy's record. They go when it ends. A deploy builds its own.
- **How the copy of production's data is kept apart:**

  | what | how |
  |---|---|
  | The build | Given no secret, no mount from the deploy and no route to its services. It reaches the package registries, as every build does |
  | The scratch database | Its own Postgres container and volume, with a password made for that rehearsal. The deploy's Postgres never holds the copy |
  | The scratch runtime | On an internal Docker network with only that database. It has no way out, no container socket, none of the deploy's secrets, and no access to the managed clones. The vault isn't mounted |
  | What it would act on | The queue, the model server, the identity provider and the rest are names that don't resolve, as in the rehearsal of 2026-12-16 (`docs/ops/database_restore.md` §9) |
  | Who can read it | The service alone. A rehearsal's result carries counts and check results, and never a row |
  | Another account on the box | No port is published. The box can still reach a container by its address, so the scratch database asks for the rehearsal's password, which is in a file only the service reads |
  | The end of it | The container, the volume and the network are removed when it ends, or at the service's next start if it was cut short. The record says so |

  - The copy holds whatever the database holds, a private product's text and held-out evidence included. That is why
    nothing else may read it, and why nothing of it is in the result.
- **A rehearsal takes the deploy's hold too,** because it builds on the box, and gives it back when it ends, whatever
  it found. Nothing in service changed. A service that stopped in the middle of one gives it back at its next
  start.
- **It takes a revision on main, or on `next` (§6.7), only.** A change is tried after it merges and before it is in service; CI tries it
  before it merges.

### 3.9 The signed decision a worker follows

A worker runs the framework's code on another machine, under a person's login. So what tells it which revision to
run has to be the service's word, and has to be the latest one (the worker's design, §2.2).

**Nothing in 2.11 reads it** (noted 2026-12-24). The worker's part that follows a deploy left 2.11 by the owner's ruling
(SIP-0117 R5.65), and returns when the game development capability is built. The design of this section stands, and it is
built with its reader (§6.1).

- **A decision is one small document:** the record's id; a sequence number; the action, `deploy` or `rollback`; the
  full commit; the verification, `pending`, `matched` or `not_matched`; what authorized it; and the time.
- **What authorized a rollback** is the deploying identity's own request, under its scope, for a revision that was
  authorized and verified before. When it restored a backup, it is the owner's authorization as well (§3.4). Each
  rollback is a new record with a new number, so an old decision for the same revision can't stand in for one.
- **The sequence number rises with every change:** a deploy in service, each verification, a rollback. It is
  kept in the journal and never goes back, whatever happens to the database.
- **A rollback's decision can be read as soon as its hold is on, and not before.** When the runtime doesn't answer, that
  is once it is shown stopped. So by the time a worker's revision can be superseded, no runtime gives it work (the
  worker's design, §2.7).
- **The service signs it** with an Ed25519 key of its own. The library is already in the locks (`cryptography`). The
  public half is put on the worker's machine by the owner's hand, and changing the key takes the same.
- **It is signed when it is asked for,** with the nonce the worker sent in it. So an old answer can't be played back,
  and no timer re-signs anything.
- **It is asked of the service, not of the runtime.** While the service is down a worker stays on the revision it
  runs.

## 4. Acceptance criteria

**The demonstration,** made once by a lane as the route's acceptance and again by the crew:

1. A deploy is refused while what is in service was never verified. It is verified, and then a revision is
   authorized, rehearsed, deployed and verified by two identities, and becomes the known-good one.
2. **A deploy that fails for real.** A loaded-check row that can't pass is placed in the box's own row directory
   (`loaded_checks.d/`), so the revision's own check step fails on its own path. The record reads `failed`.
3. The service is stopped and started in the middle of a deploy. The record reads `interrupted`, and `current` says
   recovery is needed.
   - The failed record of step 2 is left past the bound first, and `current` reads `recovery_overdue`.
   - A deploy step is made to hang. It reads overdue, with the service up and with it stopped, and a rollback ends it.
   - A cycle's launch is refused, naming the deploy, while the record reads `failed`, and again with the service
     stopped.
4. A rollback returns the known-good revision, and it is verified. The launch refused before is then accepted.
   - Then, with nothing failed, a second rollback returns the verified revision before that one.
5. With the runtime stopped, `current` and `procedure` still answer.

**And each of these, read from the journal or a test:**

| the plan's requirement | read from |
|---|---|
| An approved, immutable revision | Refusals `not_on_main` and `not_authorized`, each shown. The authorization the deploy relied on is read before the request, by the deployer |
| A durable record | Step 3 of the demonstration |
| Independent verification | The deployer's own verification refused. A candidate whose own checks always pass and whose files differ from its commit reads `not_matched`, by a test with a built image. A removed check row is on the authorization |
| Nothing writing, throughout | The runtime is made unresponsive while its process and its database sessions live: the rollback stops it and reads zero sessions. A session the service can't account for refuses it (`writers_active`) |
| No writer coming back | A writer that keeps reconnecting is left running through a whole restore, a writer's container is started by hand in the middle, and the database server is restarted: the restored database equals the backup at the moment the runtime starts. The service is killed in the middle, and the fence is still up when it returns |
| **No writer getting in as the fence comes down** | From before the fence until ten minutes after the runtime's first write, three things never stop reconnecting: a writer on the old password, one of each other role, and a writer's old container, started by hand during the release. The server is restarted between the login and the runtime's start, and the service is killed between the new password and the login. The first write after the backup is the runtime's, none of the three ever writes, and the server's refusals of each are counted. **The same writer is then run against a release onto the old password, and has to get in,** so the test is known to be able to fail |
| Every identity that can write is known | A role that can log in, a second superuser and a scheduled job, each added by the test in turn, refuse the step (`writer_unlisted`) |
| The owner's say over lost writes | A rollback across a `restore` migration refused without its authorization, with the loss named; the same authorization refused a second time |
| Images that can't be swapped | A `known-good` tag moved to another image refuses the rollback (`image_changed`). After a rehearsal, no tag or record names its images |
| A rehearsal kept apart | Refused without its authorization. From inside its runtime, each of the deploy's services, the internet and the vault are tried and none is reached. From another account on the box, the scratch database refuses. Nothing of it is left afterwards |
| A decision that can't be forged or replayed | The worker's design, §2.5 |
| A known-good target and a written procedure | Steps 1, 4 and 5. A test in which a deploy is made, never verified and followed by another request: the request is refused, and a rollback returns the last verified revision |
| No launch on an unverified revision | Step 3's refused launches, a verification that reads `not_matched` because one service runs another revision, and a test with the clock moved past an operator lease's hour |
| No deploy during a Campaign | `campaign_live`, shown against a live Campaign and against a paused one |
| Safely repeatable | The same request twice gives one record; the revision in service again gives no deploy |
| Scoped identities and an audit | The deployer refused on every other route; each record names who asked and who authorized |
| Failure reporting that survives a restart | Step 3 |
| No unrestricted shell | The request's three fields, and a test that nothing in them reaches a command |
| Outside the instance it changes | Step 5 |

## 5. What the gate is asked to approve

**The owner approved these on 2026-12-21,** as recommended, with the correction to §3.5. On rows 4 and 7 the owner ruled
apart: "Allow database-preserving rollback to a previously verified revision without fresh authorization."

| # | decision | recommended |
|---|---|---|
| 1 | Where the design is recorded | This SIP, accepted at the gate |
| 2 | What the service is | A host unit with its own checkout, under the account that owns the deploy. It holds two secrets: its client's and its signing key |
| 3 | How a caller is known | The deploy's realm, with five new scopes (four on the service, `box:deploy` on the runtime) and two new roles |
| 4 | What the owner authorizes | Each revision, for a rehearsal or for a rehearsal and a deploy, until graduation. Each restore, always |
| 5 | When a deploy may run | Between Campaigns only, a paused one included. The deploy then holds the box, with no expiry, until its revision is verified or rolled back |
| 6 | What a deploy covers | Everything, every time |
| 7 | How a rollback works | It returns only to a verified revision: the last one, or the one before it when the last is what went wrong. Everything that writes is shown stopped first, and is kept out until the target's runtime starts, which alone has the role's new password. The directory goes back with the images, kept by id, by a declared rule for each migration. It works with the runtime down and over a hung deploy |
| 8 | How a revision is tried first | A rehearsal the owner authorizes, against an isolated copy of the data. A second deploy beside the first is left unplaced |
| 9 | Whose the deploy's directory is | The service's. Nobody works in it, and the lanes move to a clone of their own first |
| 10 | How long a failed, unverified or hung deploy may hold the box before it reads overdue | 30 minutes, and a bound for each step. Both are provisional: they are set from the rehearsal's own timings before the route's first use |
| 11 | What decides a verification | A baseline in the service's own checkout, which runs nothing the candidate wrote. The candidate's own checks must pass too, and never decide it |
| 12 | What a worker follows | The service's signed decision, in sequence. Never the runtime's word |

**What remains at risk, and isn't closed by this design:**
- **The service's account controls the container engine,** which is close to root on the box. A lane has that account's
  shell until the handover, and could sign, deploy or change the journal by hand.
- **The crew's identities have accounts on the same box.** Read on 2026-12-21: none is in the container engine's group,
  none has an administrator's right, and none can enter the deploy account's home, where the service keeps its files
  (§3.1). They can reach every port the deploy publishes, so what this service offers is held by its scopes
  alone.
- **A revision's own deploy script runs with that account's rights** (step 10). So the baseline catches a mistake, a stale
  image or a weakened check. It doesn't catch a revision written to attack the service. The merge's review and the
  owner's authorization are what stand before that.
- **The baseline covers the framework's own files.** A package or a base image that the candidate's locks bring in is
  covered by the merge's review and the dependency audit, and not by the verification.
- **A verified revision can still behave wrongly.** Verification says what is running, not that it is good.

**It adds a host unit and two stored secrets,** so it goes to the owner's outside review before it merges, as
every such change does.

## 6. Post-acceptance amendments

### 6.1 The signed decision is built with its reader (2026-12-25)

**What changes.** The service is built without §3.9: no `GET /health/decision`, no signing key, and nothing to put on a
worker's machine. So the service holds one stored secret, its client's, where §3.3 and §5's row 2 say two.

**What stays.** §3.9's design, whole, for whoever builds the reader. The journal numbers its lines and the number never
goes back, so a decision's sequence can be read from it when it is built.

**The evidence.** Nothing in 2.11 reads a decision. The part of the worker's lifecycle that follows a deploy left 2.11 by
the owner's ruling of 2026-12-24 (SIP-0117 R5.65), and returns when the game development capability is built. Until then a
key would be stored and served that no worker checks, and nothing could try it on a real one. A person starts the worker
for each window, onto the deploy's commit.

**Who ruled.** The owner, 2026-12-25, in the Spark session, on the lane's recommendation.

### 6.2 `box:deploy` also records a deploy record's verification (2026-12-25)

**What changes.** §3.3 gives the service's client on the runtime one scope, `box:deploy`, "to take and give back the
deploy's hold on the box. Nothing else". It also lets the client record what a verifier read, on the runtime's deploy
record (`POST /api/v1/deploy-records/{id}/verifications`). `/health/deploy` serves the newest one.

**Why one scope.** §3.6 has the verification recorded on the runtime's deploy record, and named no way to write it there.
The service is the only client that writes either, and a verification that reads `matched` is what gives the box back.
A second scope would be held by the same two, the service and admin, and would separate nobody.

**What stays.**
- **The verifier's identity reaches the service and not the runtime.** Neither a deployer's token nor a verifier's can
  write a verification at the runtime: both get a 403. The service refuses the deployer's own (§3.3).
- **The runtime takes the service's word for who verified.** Its record keeps the name and the role, and beside them the
  client that sent it.
- **Verifications are appended,** and the deploy record is never rewritten.

**The evidence.** `src/squadops/auth/models.py`: `box:deploy` is held by `deploy-service` and `admin`.
`tests/unit/api/test_deploy_verification_routes.py`, for the refusals.

**Who ruled.** The implementer, for the owner's review.

### 6.3 What building and trying the service changed (2026-12-25)

**Tried for real before this was written,** with nothing put in service:
- **The readings,** on the running deploy, without changing it.
- **A rehearsal** of this pull request's own revision, on the last nightly backup, in 191 seconds with most of the build
  cached. 102 tables read as the backup has them, its migration applied, and each of the 272 rows that a runtime can answer
  alone was as expected. From inside, 154 addresses of the deploy, the box and the internet were tried and none was reached.
  Nothing of it was left.
- **A deploy, and a rollback that restores,** on a small deploy of its own with real Git, Compose and Postgres
  (`tests/integration/deploy/`). Two writers never stopped trying, the server was restarted, and the service was killed twice
  in the middle. Nobody but the target's runtime wrote. Released onto the old password, the same writer gets in.

**Changed, each because the design as written didn't hold:**

| section | said | now | the evidence |
|---|---|---|---|
| §3.8 | The build has "no route to its services" | It has the network every build has, so it can reach the ports the box publishes. Each asks for a credential, and the build is given none | The package registries are reached over the same network. Closing it needs a builder and a firewall rule of their own |
| §3.8 | The scratch database has a volume | Its data is in memory (12 GB at most), so nothing of the copy is on the disk when it ends, however it ends | #3775: a test's copy of the database was left on a disk for nine days |
| §3.8 | "the loaded checks that need no agent" | Each row of a runtime, less those that name another service they ask (`asks:`). The result lists the rows left out | The first trial: 268 of 270 rows were as expected. One of the other two asks Prefect and Redis, which a rehearsal doesn't start |
| §3.8 | Tags `rehearsal-<revision>` | A project name, `squadops-rehearsal-<revision>`, on every image. The build's cache stays | A name of the project's own is what keeps them out of the deploy's images |
| §3.5, how the fence comes down | A stopped container that is started by hand is refused by the server | The writers' stopped containers are removed before the new password is written | The runtime's container reads the password from a file as it starts, so an old one started after that line would have got in |
| §3.5, the service's restart | The fence goes up again | It does while a deploy holds the box. Where the login is open and no deploy holds the box, somebody recovered by hand and the owner released it, so the service writes that down and leaves the login | Read in writing the procedure: the service's next start would have shut the running deploy out of its own database |
| §4, step 2 | The row that can't pass is placed in the box's directory | It is placed while the deploy builds, after the directory has moved, and taken out before the rollback | A directory that differs from its commit refuses both (§3.1) |

**Settled, where the design left a choice:**
- **The service's client secret has one copy,** in the deploy's own `.env`. It is read at each use, so a rotation needs no
  second step. The signing key isn't made until §3.9 is built.
- **The recovery role is `squadops_recovery`,** a superuser with no password. The service makes it at its first use.
- **Separation refuses a verifier with the deployer's client, and one with the deployer's subject.**
- **A refused request frees its idempotency key,** and one that began no step is kept as a record that reads `refused`.
- **An authorization can be previewed,** names its hours, and stands for a week at most.
- **After the owner's own release, the record stays unsettled:** a rollback, or a verified deploy, is still what ends it. The
  command is `squadops box deploy-hold release`.
- **The service listens on the box alone** (`127.0.0.1:8010`).
- **The scratch runtime keeps its sign-in on,** at a realm it can't reach, so another account on the box can't read the copy
  through it. Its scheduler and its remote execution are off, so it launches nothing that the copy has waiting.

**Not settled here:** nothing says whether the previous revision can read a stored document that the newer one wrote
in a shape of its own. A migration's declaration covers the schema and not that. §6.4 says what is asked of it.

**Not yet shown,** and said so that nobody reads the above as more: the build and start of the whole deploy through the
service, and everything of §4 that needs the running deploy.

**Who ruled.** The implementer, for the owner's review.

### 6.4 What the outside review of the service changed (2026-12-26)

The review read #3840 at `3a1950b25` and #3841 at `977bc0acd`, and each finding below was reproduced against that code before
it was fixed.

**Changed:**

| section | what was wrong | now | what shows it |
|---|---|---|---|
| §3.5, the hold | A request that was cut short between taking the box and reading the runs again was answered as held when it was sent again | The hold is provisional until a reading made after it is confirmed (SIP-0109 §24fu). The service counts only a confirmed hold. One found at its start that nobody confirmed is given back, because nothing was changed under it | `test_deploy_hold_routes.py`; `test_deploy_service.py` |
| §3.6, a verification | An old record's verification, sent again, gave back the box that a newer deploy held | A verification settles its own record, and gives back its own record's hold. A record that something came after isn't verified at all (`not_waiting_for_verification`). A backup or an image is let go only by the known-good revision's own verification, with nothing running and nothing unsettled | `test_deploy_service.py`, over a newer deploy, a newer rollback and a newer failure |
| §3.7, a restore | A rollback asked for again after a failed restore worked out afresh what to do. The migration was gone with the restored database, so the retry skipped what the first one still owed, and let writers in | **A restore is open in the journal from before its first act until its last, with what it owes** (below) | `test_stopped_anywhere.py`, which stops or fails a restore at every step, and then its retry at every step |

**What an unfinished restore owes,** each a line of its own in the journal, written once it is done:
1. **The exchange of the databases,** which uses the owner's authorization. When the line is missing, the service reads from the
   server whether the exchange was made: the database it replaced is there under its kept name, or it isn't.
2. **The withheld plays emptied** in the restored database.
3. **Every table's rows read against the backup.**
4. **Leave for writers to return.**

- **The next rollback goes on from what is owed,** after a restart of the service too. It repeats what is safe to repeat, and
  restores nothing a second time, so it needs no second word of the owner's.
- **Nothing lets the login back while the first three are owed** (`restore_unfinished`), whatever step asks. `current` names
  the restore and what it still owes.
- **A restored database whose rows don't read as the backup's stays shut,** however often the rollback is asked for. The way out
  is the owner's: a new authorization for the same backup, given since that restore began, restores it again. That second
  restore takes the first one's place only when its database does. One that ends before the exchange leaves the first one's
  database in service, with everything it owes (the review's second reading, 2026-12-26).
- **A recovery by hand** that opened the database and released the box ends the open restore, since the owner took it over. If the
  withheld plays were still owed, the service empties them before it deploys or verifies anything.

**The limit of a rehearsal, said plainly.** Its build has the network that every build has (§6.3), and runs what the revision's
own build files say. **So a rehearsal is for a revision that somebody trusted has reviewed.** It isn't a place to try a stranger's
code. The authorization that a rehearsal needs is where that is decided.

**Stored documents.** An older runtime can fail to read a document that a newer one wrote, on a schema that stayed compatible. A
sentence in a pull request isn't enough for that. **Before this service is installed on a box,** a change to the shape of a stored
document declares its disposition as a migration does, a machine reads it, and a rollback over one that isn't declared, or that
says `restore`, is refused without the owner's word. It is a pull request of its own.

**Who ruled.** The owner's independent outside review asked for each. The implementer chose how, for the review's second reading.

### 6.5 The service scans a release's records file (2026-12-25)

**What changes.** The service has one interface more, which has nothing to do with a deploy. It looks for the deploy's
secrets in a file that a release would publish, because it is the only program with an interface that already sits where
the secrets are.

| route | does | scope |
|---|---|---|
| `POST /api/v1/release-files` | Takes a records file (a gzipped tar), reads it in memory, and answers with each finding's file, line and kind. A file with no finding is kept | `release-files:submit` |
| `GET /api/v1/release-files/{sha256}` | What a kept file holds, what it was scanned for, and who sent it | `release-files:read` |
| `GET /api/v1/release-files/{sha256}/content` | The file | `release-files:read` |

- **A kept file is named by its sha256, and nothing else is there to fetch.** The reviewer reads the file of that digest for
  held-out text, the release's package names it, and the owner publishes it. A scan that was skipped stops the release.
- **What is kept is packed again from the texts that were scanned,** so nothing travels in the archive's own fields: no
  owner, no time, no comment. The digest is the packed file's, and packing the same records gives the same one.
- **What it looks for:** every credential of the deploy (the inventory below), and five shapes (a Langfuse key, an `sk-` key, a
  GitHub token, a JWT, a private key). Each value is looked for as it is, as JSON escapes it and as an address encodes it. A
  file's name is read too.
- **It is a defined scan, and no proof that a text holds no credential.** One that somebody wrote another way, in base64 or
  split over two lines, isn't found. What the runtime's API writes holds none of those.
- **What it doesn't look for is named in its answer,** with the reason: a value shorter than six characters, and a public default
  that the registry lists as one (`committed`).
- **It never gives a value.** A file whose own name holds a finding is called by its place among the names. It refuses what it
  can't read: anything but plain files of text, more than 64 MB unpacked, and more than 5,000 files. It names 200 findings at
  most, and stops there.
- **It keeps the last 20 files.** The oldest goes.

**A role of its own, `release-preparer`,** holds both scopes and nothing else. The reviewer and the owner may fetch. No role
that can deploy has either, and neither scope reads anything of a deploy.

**The evidence.**
- The runtime holds 8 of the deploy's 27 secret values, by the design's count of 2026-12-22. Giving it the rest, to look for
  them, would be the larger risk.
- **Tried on the box on 2026-12-25,** in a process of its own, with nothing installed. It read 25 secrets of the running
  deploy and looks for 23. The other two are published by main already, and it says so. Each of the 23 was planted in a real
  records file, one at a time, and was found at its file and line. A file with nothing planted was kept.
- `tests/unit/deploy/test_release_files.py`.

**What the outside review changed** (2026-12-26, of #3843 at `43588889b`). Each finding was reproduced against that code first.
- **One inventory of a deploy's credentials, whole or refused** (`squadops.bootstrap.setup.credential_inventory`). Its places are
  the registry, `.env`, `secrets/`, and the environment of each of the deploy's containers, which keeps an old value until the
  container is made again.
  - A source that has to be there and isn't, one that can't be read, and one whose text could mean two things each stop the scan.
    Nothing is kept, and the answer (503) names the source. A deploy with no `.env` read as a deploy with no credentials.
  - The log archive (#3536) and the upload of the Release's records read the same inventory.
- **The engine's key file has one parser** (`squadops.llm.engine_keys`), with the engine's own rule. The runtime reads by it as it
  switches clients (SIP-0109 §24fv). A key with no space after its label, and one of 6 to 15 characters that was switched off,
  were unknown to the scan. A comment that may hold a key, and isn't a line switched off, stops the scan until somebody rewrites it.
- **A live credential that main publishes stops the scan,** unless the registry lists the value as a public default. It was left
  out of the scan as public already, which hid that it had to be rotated. The answer names the credential, and only the
  service's own log says which file of main holds it.
- **Whoever may submit could learn whether a text holds a credential,** so:
  - each submission is on a record of its own before the file is read, with who, when, how many in the hour, and what came of
    it (`release-file-submissions.jsonl`). It holds no text, no name and no digest of a file that wasn't kept;
  - one caller sends 12 in an hour at most, and one file is received and scanned at a time. The next is told when to come back.

  A single file can hold many guesses, so this makes tries visible and slow. What keeps a credential from being guessed is its
  length.
- **A product is public only when the runtime's answer says so.** `release_records.py` took a missing `source` for a sample
  application's null. Now `source` and `ownership` are both there and both null, or the source has an address that answers with no
  sign-in, or it isn't attached. An answer that says neither collects nothing.
- **Tried on the box on 2026-12-26,** in a process of its own and read-only: 28 values, of which 26 are looked for and two are public
  defaults. Each of the 26 was planted in a records file and found at its file and line, and none was in an answer or on the
  submissions' record.

**Who ruled.** The owner, 2026-12-25: the design of #3547 and its three decisions, of which this is the second. The outside review
asked for each change of 2026-12-26, and the implementer chose the numbers, for the review's second reading.

### 6.6 A stored document says how it rolls back (2026-12-26)

This is the pull request that §6.4 names under "Stored documents".

**What changes.** §3.7's declaration covered the schema. It now covers the JSON documents as well:
- **Each stored document is registered,** with the classes it is written from and what its reader does with a key it doesn't
  know: `ignores` or `refuses` (`src/squadops/deploy/stored_documents.py`). Every JSON column is there, and the files that the
  framework reads back with a strict or a versioned reader.
- **Each has a fingerprint,** made from those classes: their fields, types and defaults, and an enum's words. A baseline file
  holds the ones of the day the rule came, and is never edited.
- **A change is declared by a migration,** beside its `-- rollback:` line: `-- document: <name> <fingerprint>`. A change with no
  change to the schema is a migration that holds these lines and `SELECT 1;`. So the service needed no new code. It reads
  `-- rollback:` as before, and refuses a rollback over `restore` without the owner's word.
- **An undeclared change doesn't merge.** The guard compares each fingerprint with the last one declared.
- **`compatible` needs a written reason** when a reader of the document refuses unknown keys, now or in any revision
  that declared it: `-- document-compatible: <name> <why>`. A rollback goes back to the older reader, so making a reader
  tolerant doesn't help the revision before it.

**Why.** An older runtime can fail to read what a newer one wrote, on a schema that didn't change.

**Evidence.** Each reader was run on a document with one key more. Of the 71 documents that a class describes, 48 are read
without the key and 23 are refused. An artifact's `metadata.json` is one of the 23: one new field on `ArtifactRef`, and the
older revision reads no artifact that the newer one stored. `test_stored_document_readers.py` runs them all, and
`test_deploy_service.py` asks for a rollback over a migration that has no DDL.

**Its first find** was in a change that waited beside it (#3541). That one adds a key to a Campaign's policy, which the older
reader refuses, and its migration 2307 said `compatible`. The guard stopped on it, and 2307 says `restore` now.

**What it doesn't cover:**
- **A change from before the baseline.** Nothing declares one, so the first deploy that carries the baseline is read by a person.
- **29 documents have no class.** A machine can't tell that they changed. The registry says who writes each.
- **A key that only the writing code knows.** The fingerprint is of the classes.
- **What `ignores` means is an added key,** and nothing else. A key removed, renamed or retyped, and a new enum word, can break a
  reader that ignores unknown keys. The author answers for that, and the rule says so (`infra/migrations/README.md`).
- **A file in the vault isn't put back by a restore,** which is of the database. For a file, `restore` stops the rollback
  until the owner has looked. It doesn't undo what was written.
- **The deploy journal** is read by the service's own checkout, which a rollback doesn't move.
- **The words of TEXT columns,** which are the schema's to declare.

**Who ruled.** The owner's independent outside review asked for it. The implementer chose how, for the review.

### 6.7 The service also takes a revision on `next` (2026-12-27)

**What changed.** §3.5's second step and §3.8 asked for a revision on main. They take one on main or on the branch `next`. A
commit on any other branch is refused as before, and so is one that `next` no longer holds.

**Why.** The owner chose to have changes built in batches. A batch is merged into `next`, runs on the deploy, and builds a
real application there. Main takes it after the owner has confirmed that run. So what runs has to be deployable before it is
on main.

**What stays the same:**
- The owner authorizes each revision, on either branch (§3.4). `next` gives nobody a standing authorization.
- The box is held until another identity's verification reads `matched`, and a rollback goes to the last revision verified.
- The refusal is still `not_on_main`. The journal stores that word, and its message names both branches.

**What it asks of the branch:**
- **`next` is protected as main is,** with a pull request and the same required checks. This service reads which commits the
  branch holds, and can't tell how they got there.
- **It is never rewritten,** and main takes a batch by a merge commit. The commit that ran is then an ancestor of main. After a
  squash it is on neither branch once `next` moves on: it couldn't be deployed again, and git may drop it from the service's
  clone.

**Also changed:** the scan of a release's records file asks whether a live credential is published (§6.5). It reads main and
`next`, since both are public.

**Evidence.** `test_host_revisions.py` runs git itself: a commit of `next` is found, and one that `next` was moved back from, or
that was on a deleted `next`, isn't. Neither is one on `next-idea` or `next/idea`. The second failed at first: git lists what
lies under a name along with the name.

**Who ruled.** The owner chose the batches, and asked for this change, on 2026-12-27. The implementer chose how.

### 6.8 A second deploy beside the first is SIP-0120's (2026-12-29)

**What changed.** §3.8 left "a second deploy standing beside the first" unplaced, because the compose file fixes the container
names and the host's ports. SIP-0120 Test Copy takes it: a throwaway SquadOps in a virtual machine of its own, where those names
and ports are free. The row is dropped here.

**What stays here:** whatever touches the real deploy. That is the approval, the backup, the rollback, the verification, and the
rehearsal on a copy of its data, which no test copy may hold.

**Who ruled.** The owner accepted SIP-0120 on 2026-12-29, after two outside reviews.
