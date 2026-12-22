---
sip_uid: '17969119936491554'
sip_number: null
title: "Deploy Route"
status: "proposed"
author: "jladd"
approver: null
created_at: "2026-12-10T00:00:00Z"
updated_at: "2026-12-10T00:00:00Z"
original_filename: "SIP-Deploy-Route.md"
---

# SIP: Deploy Route

**Status:** Proposed. **Nothing in it is built before the owner approves it** at the 2.11 gap assessment's gate
(`docs/plans/2-11-0-plan.md` §1, §6; the owner's D7 of 2026-12-10).

**Revised on 2026-12-20,** after the worker's lifecycle design (#3637) and both lanes' readings of it that day: `/health/deploy`
serves the latest record's verification and its outcome (§3.2, §3.6), which the worker's lifecycle design
reads (`docs/plans/2-11-worker-lifecycle-design.md` §2.2, #3533). It adds no scope and no route.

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
  - **SIP-0117 Game Development Platform.** A worker that follows a deploy reads the deployed revision. This SIP
    serves that reading, with its verification's outcome, and says nothing else about the worker (#3533;
    `docs/plans/2-11-worker-lifecycle-design.md`).
  - **The deploy record (#1720, #80).** Kept as it is, and referenced by the new journal.
- **Conflicts:** none found.

## Delivery ledger (current as of 2026-12-21)

| part | status | where |
|---|---|---|
| The deploy service, its interface, its journal, its identities and its hold on the box (§3.1 to §3.6) | **placed** | 2.11, #3532 |
| Rollback, with the rule for a migrated database (§3.7) | **placed** | 2.11, #3532 |
| The rehearsal: a revision tried outside production (§3.8) | **placed** | 2.11, #3532 |
| The demonstration: a failed deploy, a rollback and a recovery (§4) | **placed** | 2.11, #3532 |
| A second deploy standing beside the first (§3.8) | **unplaced**, deliberately: it needs a change to the compose file's fixed container names and ports | none |
| A standing delegation that authorizes routine revisions without the owner's word on each (§3.4) | **unplaced**: the owner sets it at graduation, and it isn't built before then | none |

**What closes this SIP:** the four placed rows shipped, and the two unplaced rows shipped or dropped by a numbered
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

**Why it matters now.** From 3.0 an operator's crew builds SquadOps as well as running it (the 2.11 plan's §0). It
has no shell on the box, and the plan's rule is that it isn't given one. So a change it makes can't reach service
without a lane, and a change that fails can't be undone without one.

## 3. Design

### 3.1 The service, and where it runs

- **A host unit, `squadops-deployer`,** installed the way the backup and the memory watchdog are
  (`scripts/dev/ops/install_host_unit.sh`, `infra/systemd/`). It is long-running and has no timer.
- **Its own checkout and environment,** apart from the deploy's. A deploy changes the deploy's directory and never
  the service's. The service's own revision moves only by the owner's hand.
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
| `POST /api/v1/deploy-authorizations` | Authorizes one revision | `deploys:authorize` |
| `GET /api/v1/deploy-authorizations` | The live authorizations: each one's revision, who gave it, when, and when it lapses | `deploys:read` |
| `POST /api/v1/deploys` | `{action, revision, idempotency_key}`. The action is `rehearse`, `deploy` or `rollback` | `deploys:execute` |
| `POST /api/v1/deploys/{id}/verifications` | The independent reading of what is running (§3.6) | `deploys:verify` |

- **A revision is a full commit id.** A branch name, a tag or "latest" is refused.
- **Nothing in a request is executed.** The body has three fields, and the service's steps are fixed.

**One read is added to the runtime:** `GET /health/deploy`, the latest deploy record's id, its revision, and its
verification: `matched`, `not_matched` or `none` yet, with the verifier's role (`deploy-verifier`) and the time.
It sits in the unauthenticated probe lane beside `/health/agents`, which already gives each agent's revision, so it
names no identity: which identity verified is on the authenticated record (`deploys:read`, §3.6). It is the
runtime's own account of what it is, for the worker (#3533) and for verification to compare.
- **The worker follows only `matched`** (its design's §2.2). A verification that ran and disagreed reads apart
  from one not yet made, so a failed check is never followed as a pending one. A rollback writes its own
  record, and is followed by the same rule.

### 3.3 Identities

| role | scopes | held by |
|---|---|---|
| `deployer` | `deploys:read`, `deploys:execute` | The crew's deploying identity. It can do nothing else in SquadOps |
| `deploy-verifier` | `deploys:read`, `deploys:verify` | An identity that isn't the deployer |
| `admin` | adds `deploys:authorize` | The owner |
| the service's own client | `box:deploy` | The service, to take and give back the deploy's hold on the box (§3.5). Nothing else |

- **Separation is enforced per client.** The route refuses a verification from the client that deployed. It can't
  see who stands behind a client: an operator's service may hold both keys and bind each to a different caller.
  That distinct actors stand behind the two clients is the operator's to enforce and record.
- **`box:deploy` is a scope of its own,** held by this client and by admin alone. `box:operate` is due to be granted to an
  operator's client (the 2.11 matrix's row 22), and a hold that doesn't expire isn't that client's to take.
- **Tokens are the deploy's realm's.** The service validates them against the realm's signing keys, which it keeps
  on disk. The identity provider isn't rebuilt or restarted by a deploy.
- **What that leaves:** while the identity provider is down no new token is issued, so nothing can be requested.
  That is a host failure, and it is the reboot runbook's (#3545).
- **The service runs as the Unix account that owns the deploy today,** with that account's rights over the
  container engine. The interface is what restricts it. A dedicated account would move the ownership of every
  volume, and isn't proposed.

### 3.4 Authorization of a revision

- **Through the ladder and exercise D, the owner authorizes each named revision** (D10). The authorization is a
  record: the revision, who gave it, when, and when it lapses. A deploy with no live authorization for exactly that
  revision is refused.
- **A rollback needs none.** It returns only to a revision that was authorized and verified in its turn (§3.7).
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
| 1. The request is well formed, and no other is in progress | `malformed`, `deploy_in_progress` |
| 2. The revision is on main, read fresh from the remote | `not_on_main` |
| 3. A live authorization covers it | `not_authorized` |
| 4. The revision is already in service and verified: answer with that record and stop | — |
| 5. What is in service is the known-good revision, in every service (§3.7) | `in_service_unverified` |
| 6. The deploy takes its hold on the box. Nothing launches from here until step 13 | `campaign_live`, `run_in_flight`, `box_held`, `runtime_unreachable` |
| 7. Every model the revision's profiles name is already on the box | `model_missing` |
| 8. A backup is taken and restored into a scratch database to prove it | `backup_unverified` |
| 9. The deploy's directory is clean, and is moved to exactly the revision | `tree_dirty` |
| 10. The revision's own deploy script runs | `build_failed`, `start_failed` |
| 11. The revision's loaded checks run, and their rows are stored | `checks_failed` |
| 12. The record waits for its verification, and the deploy keeps the box | `not_matched` |
| 13. A verification that reads `matched` makes the revision the known-good one, and gives the box back | — |

- **A deploy starts only from a verified revision** (step 5). So there is always something verified to return to,
  and no deploy is ever put on top of one nobody verified.
- **A refusal at steps 7 to 9 has changed nothing in service,** so it gives the box back. When the deploy is a second
  try (below), an earlier try did change something, and the box stays held.
- **A deploy happens between Campaigns.** A Campaign that has started and hasn't completed refuses it, a paused or
  an escalated one included. To deploy under it, it is finished or aborted first. That is stricter than the
  operator's lease, which a paused or escalated Campaign doesn't refuse (`QUIESCENT_CAMPAIGN_STATES`,
  `src/squadops/campaigns/box.py:257`).
- **The backup is required here.** Today's script goes on without one.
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
- The service then writes the hold in the database itself, before it starts the runtime, so the runtime comes up
  already held.
- It is the one case where a started Campaign doesn't refuse, because nobody can finish or abort it. The record names
  the Campaign, and its next launch waits in `launch_blocked` once the runtime answers.
- The hold stops what would start. What the runtime does at its start with a run that was under way is unchanged.

**A deploy nobody finishes is said to be overdue.** While the box is held the squad launches nothing, so the state
can't be left to wait. `current` gives the time the record failed, or began to wait for its verification, and
reports `recovery_overdue` once a bound has passed. The refusal of a launch names it too.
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
  known-good revision; each step with its time and result; the backup's file and its proof; the loaded checks by
  row; the engine and the models; the verification and who made it.
- **After a crash,** the service reads its journal at start. A record whose last line isn't an end is marked
  `interrupted`, what is actually running is read and written beside it, and `current` reports that recovery is
  needed.
- **Verification is made by another identity.** On a verifier's request the service reads each running container's
  revision, runs the loaded checks again, and compares both with `/health/deploy` and `/health/agents`. The result,
  `matched` or `not_matched`, is recorded under the verifier's name in the journal and on the runtime's deploy
  record. `/health/deploy` serves the outcome with the verifier's role, never the name. The deployer's own request
  for it is refused.
- **`matched` needs every service at the revision,** and a record's own revision can't stand in for that. Read on
  2026-12-21, the newest deploy record (`dep_a4c9c5c7ef7b`) names `c642b999e`, because a deploy of the console alone
  wrote it, while the runtime, the sandbox service and all eight agents run `7dd2c08ea`. The console's image
  carries no revision label at all, so nothing can read which revision it is: it gets one with this SIP's build.
- **A revision becomes the known-good one only when it is verified,** at step 13 and nowhere else. Its images are
  tagged by revision then. The weekly reclaim removes untagged images only (`scripts/dev/ops/prune_docker.sh`), so
  the tag is also what keeps them.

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
3. the revision's images, from their tags;
4. on a deploy that reads its prompts from the registry, that revision's prompts, before the agents start. On this
   deploy the images carry them;
5. the revision's loaded checks. Then it waits for its verification with the box held, as a deploy does.

**What it doesn't put back:** what a deploy added to the realm and to the environment file. The deploy script adds what
is missing from each and removes nothing.

**The database:**
- **The schema.** Migrations are applied forward when the runtime starts, and an older runtime ignores a migration
  it doesn't have (`api/runtime/migrations.py`). So older code runs on a newer schema as long as the change added
  to it.
- **Every new migration says which kind it is,** in its first lines:
  - `-- rollback: compatible`: the previous revision runs on the migrated database. A rollback leaves the database
    alone.
  - `-- rollback: restore`: it doesn't. Before such a deploy the runtime and the agents are stopped and the backup
    is taken with nothing writing. A rollback restores it, by the procedure in `docs/ops/database_restore.md`
    (#3582). That page also names what a restore loses and what the runtime acts on when it starts on one.
- **A restore loses what was written after the deploy.** So it is refused once a Campaign or a cycle has started on
  the new revision: from there the way back is the owner's decision, with the record in hand. Neither can start
  before the verification, so this is met only when a verified revision is rolled back.
  - A person's writes in between (an approval, a goal, a lesson) don't refuse it. The record names what was lost, by
    table and count.
- **The backup is kept for as long as a rollback could need it.** The nightly script keeps the seven newest dumps, and
  every deploy's own dump counts as one (`scripts/dev/ops/backup_db.sh:23`, `:54`), so a week of ordinary use
  removes it. The service keeps its own copy until the revision before the deploy is no longer a target.
- **A guard holds the declaration:** a migration added after this SIP ships without one fails CI.

### 3.8 Trying a revision outside production

**A second deploy can't stand beside the first on this box as the compose file is.** It fixes 27 container names
and every host port, and the box has one engine. That is the unplaced row.

**What is built instead is a rehearsal,** the `rehearse` action:
1. the revision's images are built and tagged by revision, and nothing in service changes;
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
- **A rehearsal takes the deploy's hold too,** because it builds on the box, and gives it back when it ends, whatever
  it found. Nothing in service changed. A service that stopped in the middle of one gives it back at its next
  start.
- **It takes a revision on main only.** A change is tried after it merges and before it is in service; CI tries it
  before it merges.

## 4. Acceptance criteria

**The demonstration,** made once by a lane as the route's acceptance and again by the crew:

1. A deploy is refused while what is in service was never verified. It is verified, and then a revision is
   authorized, rehearsed, deployed and verified by two identities, and becomes the known-good one.
2. **A deploy that fails for real.** A loaded-check row that can't pass is placed in the box's own row directory
   (`loaded_checks.d/`), so the revision's own check step fails on its own path. The record reads `failed`.
3. The service is stopped and started in the middle of a deploy. The record reads `interrupted`, and `current` says
   recovery is needed.
   - The failed record of step 2 is left past the bound first, and `current` reads `recovery_overdue`.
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
| Independent verification | The deployer's own verification refused |
| A known-good target and a written procedure | Steps 1, 4 and 5. A test in which a deploy is made, never verified and followed by another request: the request is refused, and a rollback returns the last verified revision |
| No launch on an unverified revision | Step 3's refused launches, a verification that reads `not_matched` because one service runs another revision, and a test with the clock moved past an operator lease's hour |
| No deploy during a Campaign | `campaign_live`, shown against a live Campaign and against a paused one |
| Safely repeatable | The same request twice gives one record; the revision in service again gives no deploy |
| Scoped identities and an audit | The deployer refused on every other route; each record names who asked and who authorized |
| Failure reporting that survives a restart | Step 3 |
| No unrestricted shell | The request's three fields, and a test that nothing in them reaches a command |
| Outside the instance it changes | Step 5 |

## 5. What the gate is asked to approve

Each is one recommendation.

| # | decision | recommended |
|---|---|---|
| 1 | Where the design is recorded | This SIP, accepted at the gate |
| 2 | What the service is | A host unit with its own checkout, under the account that owns the deploy |
| 3 | How a caller is known | The deploy's realm, with five new scopes (four on the service, `box:deploy` on the runtime) and two new roles |
| 4 | Who authorizes a revision | The owner, one revision at a time, until graduation |
| 5 | When a deploy may run | Between Campaigns only, a paused one included. The deploy then holds the box, with no expiry, until its revision is verified or rolled back |
| 6 | What a deploy covers | Everything, every time |
| 7 | How a rollback works | It returns only to a verified revision: the last one, or the one before it when the last is what went wrong. The directory goes back with the kept images, by a declared rule for each migration, and it works with the runtime down |
| 8 | How a revision is tried first | A rehearsal against a copy of the data. A second deploy beside the first is left unplaced |
| 9 | Whose the deploy's directory is | The service's. Nobody works in it, and the lanes move to a clone of their own first |
| 10 | How long a failed or unverified deploy may hold the box before it reads overdue | 30 minutes, which is provisional: it is set from the rehearsal's own timing of a rollback before the route's first use |

**It adds a host unit and a stored credential,** so it goes to the owner's outside review before it merges, as
every such change does.

## 6. Post-acceptance amendments

None yet.
