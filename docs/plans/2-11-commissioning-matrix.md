# 2.11 commissioning matrix: the gap assessment

**Status: DRAFT, revision 14, 2026-12-24. Both halves: SquadOps's, with the worker's host read, and the
operator's, from its readings of 2026-12-16. Each of the gate's six items has its recommendation (§7).**
The owner approved the gate's items 4 to 6 as written on 2026-12-21, and items 1 and 2 the same day after an outside
review, with corrections. On 2026-12-22, after another, the owner approved item 3's release architecture, which was its
one open ruling, and that evening the design changes the day's rulings had asked for. **All six items are ruled, so the
gate is passed and the assessment is over** (§7).

- **The owner's rulings of 2026-12-25,** with no new revision (the plan's head has their words): the deploy route's SIP is
  accepted as SIP-0119 and is built without the signed decision; the designs on #3541 (row 22) and #3547 (row 19) are
  approved; the web product's bound is 1.1 hours (§7.2); and three more rules for the exercises are ruled, each in its draft.

- **Pointers updated 2026-12-27,** with no new revision, for that night's deployment (revision `45b53d9a2`, both test cycles
  after it accepted): the engine kept to one Campaign is in service and has had no live try (row 22, #3541); a Campaign's
  container logs have their two routes, and wait for the host unit that keeps the logs (rows 6 and 23, #3536); the
  runtime's side of the deploy route is in service, and the deploy service isn't installed (rows 13, 14, 18 and 20,
  #3532). No row closes.

- **Readings added 2026-12-26,** with no new revision: row 8 takes the worker's reporting as read live in a play window on
  `e34dc3501`, and the cause of the week of timeouts, which has been read since the row was written (#3554). The row
  doesn't close: the crew hasn't named an injected fault from the API.

- **The owner's ruling of 2026-12-24 on the Studio worker** (SIP-0117 R5.65, PR #3831), with no new revision: parts 4 to 6
  of #3533 leave 2.11, and a person starts the worker for each window the owner names and stops it afterwards. So rows 14
  and 20 no longer ask that the worker come back by itself, and rows 4 and 8 rest on what is built. What a person starting
  it means for the final demonstration is asked in that file's §6.

- **Pointers updated 2026-12-24,** with no new revision: rows 4 and 8 name what the first part of #3533 built (PR #3800),
  and row 20 its second (PR #3806). Both are on the Spark since that night's deployment (revision `e34dc3501`), and the
  worker's own host moves to it in a play window. No row closes: the operator hasn't read them.

- **Pointers updated 2026-12-22,** with no new revision: the backlog reconciliation for the handover folded
  #3548 into #3526 (row 25) and closed #3581 (row 22). No reading, recommendation or ruling changed.

- **Revision 2** adds the MacBook lane's readings of rows 4, 8, 10, 14 and 20, the operator-repository lane's
  reading of its code for rows 7, 21 and 22, the two designs' paths, the held-out sweep, and the lanes' draft
  recommendations for the gate's items 3 to 5.

- **Revision 3** adds the SquadOps half of the gate's item 6 (§7.4), and the row counts of the two designs after
  the operator-repository lane read them from the crew's side.

- **Revision 5** (2026-12-11) adds the disk floor to row 22, from #3581: what reads it, and the lanes'
  recommendation that a launch isn't refused under it.

- **Revision 6** (2026-12-20) joins the operator's half: each row's **Operator side** field and the operator's
  column in §2, from the operator-repository lane's two comments on #3531 of 2026-12-20. The operator's crew took
  the readings on 2026-12-16 under its own clients, at operator release `fcd4d457`. Their detail is under the owner's
  review in the operator's repository, as its pull request 69. Revision 6 also adds a **Since revision 5** field
  to each row this side's changes moved, the crew's ruling latency beside §5's, the operator's half of the gate's
  item 6 (§7.4), and §9, where the two halves disagree.

- **Revision 7** (2026-12-20) completes the gate's item 1 with the worker's lifecycle design (#3533, the MacBook
  lane's), and records the one seam between it and the deploy route's design, closed on the route's side (§7).
  It recommends where revision 6's three new findings go (§8). Read from main at `ec013a1f` and the worker's
  design at `0a30ba27` (#3637).

- **Revision 8** (2026-12-21) records the owner's approval of the gate's items 4 to 6, and that items 1 to 3 go to
  an outside review before the owner rules on them (§7). It also takes the deploy route's design as revised that
  day, for what a rollback returns to and when a deploy gives the box back.

- **Revision 9** (2026-12-21) takes the outside review of items 1 to 3 (§7). It gives item 3 a design of its own, in
  place of §7.1's table. Items 4 to 6 are unchanged.

- **Revision 14** (2026-12-24) adds what was found while the held-out acceptance was prepared (§8): a third place where
  held-out material rests, and two ways for another account on the box to read what it shouldn't. Rows 10, 21, 22 and 25
  are brought up to what has shipped. No ruling changes.

- **Revision 13** (2026-12-23) corrects §5's baselines. Four of its web Campaigns answered every model call from a
  recorded script, and its "hours running" were hours elapsed, waits included. One reason for exercise B's scope (§7.3),
  B's count of rulings (§7.4) and the base of one bound (§7.2) rested on them. No ruling changes. That bound waits for
  the owner's word.

- **Revision 12** (2026-12-22) records the owner's rulings of that day and the approval that ended the gate (§7), and
  that #3642's fix is deployed and the eight stored held-out plays are emptied.

- **Revision 11** (2026-12-21) reads rows 6 and 23 again after #3644, and adds model use to §5's baselines. It corrects
  §5, which said the registry held no token counts. No ruling changes.

- **Revision 10** (2026-12-21) records the owner's rulings on items 1 to 3 (§7), after a second outside review of the
  revised packet. The corrections the owner asked for are in the four designs.

- **Revision 4** adds what #2760 found about the crew's clients, read by the operator-repository lane from its
  code on 2026-12-10: one role to remove (row 21) and where the clients' definitions and keys are kept (row 14).
  It also adds one repository setting to the gate's item 3 (§7.1), for #3526.

- **What it is:** the 2.11 plan's first deliverable (`docs/plans/2-11-0-plan.md` §1; #3531). One row per operation
  an operator's crew must run without a lane, with what serves it today, what is missing, and what is read to call
  the gap closed.
- **What it is read from:** the code at `186ff247` (main on 2026-12-10), the deploy `dep_cd58001cb7ef` (the tag
  `v2.10.0`), and that deploy's own records. Revision 6's **Since revision 5** fields are read from main at
  `6311a772` and the deploy `dep_9fc56147477f` (2026-12-17).
- **The operator's side of a row is given by role and interface only.** Its detail is kept in the operator's
  repository under the same row number.

## 1. How to read a row

| field | what it holds |
|---|---|
| Interface | The route, command or script, by file and line |
| Repository | Where the remediation is made: SquadOps or the operator's. One, never both |
| Identity | The role, its scopes (`src/squadops/auth/models.py:110`), and who grants them |
| Needs a lane today | What needs a lane's session, a lane's shell, or a lane's private note |
| Live reading | A reading on the running deploy. Unless it says otherwise it was taken on 2026-12-10 between 08:53 and 08:59 ET, signed in as the deploy's supervisor account (role `campaign-supervisor`), reading only |
| Remediation | The smallest change that removes the dependency, and its issue |
| Closed when | What is read to call it removed |
| Blocks | Graduation or not, and the exercise it blocks first |
| Accountable | A lane, the crew, or the owner |
| Stage | Where the operation stands today: **foundation** (a lane does it), **guided** (the crew does it with planned help), **independent** (the crew does it alone) |
| Operator side | The operator's reading of the row under its own clients, and the gap it names, by role and interface (revision 6) |
| Since revision 5 | What changed on this side after the row was read, where something did (revision 6) |

**Two rules, from the plan:**
- **Every routine operation that needs a lane today has a tested replacement before graduation.**
- **An issue number or an owner's name doesn't close a row.** Its reading does.

**What a live reading here doesn't show.** The supervisor account on the deploy is not the crew's own client. The
crew reaches SquadOps through its own broker and three key-signed clients, and the reading "under the identity that
will use it" is the operator-repository lane's, taken on its side. Revision 6 gives it in each row's
**Operator side** field. Its words for a row's state are the operator's: **not exercised** is a write its
read-only limits forbade, and is not called working; **not certified** is a grant held and not used.

## 2. The rows at a glance

| # | operation | repository | needs a lane today | blocks | issue | stage today | operator side, 2026-12-16 |
|---|---|---|---|---|---|---|---|
| 1 | Discover Projects and accepted baselines | the operator's | No | B, if its product isn't the one registered | none | independent | partial |
| 2 | Draft and validate a Campaign definition | SquadOps | No | A's fifth reading: the two checks disagree (2026-12-23) | #3549 (closed) | independent | not exercised |
| 3 | Check the deployed revisions | SquadOps | **Yes**, for the deploy record | Graduation | #3532 | foundation | partial |
| 4 | Check model, worker and environment availability | SquadOps | **Yes**, for the worker's window | C | #3533 | guided | no operator reading |
| 5 | Create and launch an approved Campaign | SquadOps | No | A | #3525 (closed) | independent | not exercised |
| 6 | Monitor cycles, tasks, gates and evidence | SquadOps | **Yes**, for a container's log and the worker's | Graduation; C first | #3536 | guided | served surfaces work; partial |
| 7 | Approve, return or reject a proposal | none | No | No | none | independent | not exercised |
| 8 | Handle retries, repairs and recoverable failures | SquadOps | **Yes**, for the tool's own failures | C | #3536, #3533 | guided | partial |
| 9 | Pause, resume and abort | none | No | No | none | independent | not exercised |
| 10 | Run an independent outcome evaluation | SquadOps | **Yes**, whole | C | #3534, #3535 | foundation | missing |
| 11 | Closing report and contribution request | the operator's | No, for the report | A, for the report | #3137 | guided | partial |
| 12 | Turn a recurring failure into an engineering issue | the operator's | **Yes**: the findings are a lane's | D | #3536 | foundation | not certified |
| 13 | Deploy an approved change and verify it | SquadOps | **Yes**, whole | Graduation | #3532 | foundation | missing |
| 14 | Recover from a process, host or connection failure | SquadOps | **Yes** | Graduation | #3545 | foundation | partial |
| 15 | Create and prioritize engineering issues | SquadOps | **Yes**: the rules are a lane's | D | #3537 (closed) | foundation | not certified |
| 16 | SIP intake, amendment and ledger upkeep | SquadOps | **Yes**: the rules, and the maintainer flag | Rung 4 | #3537 (closed) | foundation | not exercised |
| 17 | Branch, pull request, independent review, merge | SquadOps | **Yes**: nothing requires a review | Rung 1 | #3538 | foundation | refused in part; partial |
| 18 | Deploy and roll back | SquadOps | Row 13 | Graduation | #3532 | foundation | missing |
| 19 | Prepare, tag, package and publish a release | SquadOps | **Yes**, for the half that needs the box | Graduation | #3547, #3537 (closed) | foundation | not exercised |
| 20 | Recover the worker and the inference engine | SquadOps | **Yes**; the worker's start is a person's (R5.65) | Graduation | #3545 | foundation | not verified |
| 21 | Credential expiry and reconciliation | SquadOps | **Yes** | Graduation | #3546 (closed), #2760 | foundation | partial |
| 22 | Budget and resource enforcement | SquadOps | **Yes**: a counted window is a habit | C | #3541, #3530 (closed) | foundation | partial |
| 23 | Campaign evidence access | SquadOps | **Yes** | Graduation; C first | #3536 | foundation | partial |
| 24 | Durable recovery of the crew's context | the operator's | Not yet shown | B | none on this side | guided | partial |
| 25 | Dependency maintenance | SquadOps | **Yes** | Graduation | #3526 (holds #3548) | foundation | not verified |

**Counted on 2026-12-10:** 5 rows are at the independent stage, 5 are guided and 15 are at foundation. 18 of the 25
need a lane today for at least part of the operation.

**On the operator's side, 2026-12-16:** 11 rows are partial (row 6's served surfaces work; row 17's read was
refused in part), 6 are writes not exercised, 3 are missing, 2 are not certified, 2 are not verified, and row 4
can be read by no operator role.

## 3. Operating SquadOps: rows 1 to 14

### Row 1. Discover registered Projects and accepted baselines

| | |
|---|---|
| Interface | `GET /api/v1/projects` (`api/routes/cycles/projects.py:77`), a Project (`:646`), its inherited baseline (`:342`); a Campaign's accepted commit on `GET /api/v1/campaigns/{id}` (`api/routes/campaigns/campaigns.py:552`) |
| Repository | The operator's: the routes exist and it doesn't call them |
| Identity | `cycles:read` and `campaigns:read`, both held by `campaign-supervisor` and `campaign-triage` |
| Needs a lane today | No |
| Live reading | 200 on the list: 17 Projects, 8 with a development baseline commit. The baseline route answered 200 for 6 and 404 for 11, each 404 the standard error body |
| Remediation | None on this side. The crew reads the registry and stops keeping its own list of one product |
| Closed when | Exercise B's definition is drafted from a Project the crew found through the route |
| Blocks | B, if its product isn't the one the crew has registered locally |
| Accountable | The crew |
| Stage | Independent |
| Operator side | **Partial.** The operator's own registry and its `source` and `goals` reads read the played product at `aa7fe459`. Gap: no operator client calls `GET /api/v1/projects` or the baseline route, and B's product hasn't been checked through them |
| Since revision 5 | New Project routes (SIP-0112 E.4.5): a Project's history (`projects.py:622`, #3571), archive and restore (`:190`, `:218`, #3577), and its descriptive fields updated (`PUT`, `:157`, #3580). The interface's line numbers are read again at `6311a772` |

### Row 2. Draft and validate a Campaign definition

| | |
|---|---|
| Interface | `POST /api/v1/campaigns` (`campaigns.py:406`) creates a draft that runs only when started (`:563`). No route or flag validates a definition and stores nothing |
| Repository | SquadOps |
| Identity | `campaigns:manage`, held by `campaign-supervisor` |
| Needs a lane today | No. The crew validates on its own side, which is a second implementation of this side's rules |
| Live reading | Not taken: a create is a write, and no Campaign is made for a reading. 56 Campaigns have been created under the role since 2026-10-24, by the control log |
| Remediation | #3549: a validate-only form of the create route, or exercise A's showing that the two checks agree |
| Closed when | Exercise A's record lists each definition with the answer of SquadOps's own check, taken before the owner approved it |
| Blocks | A's fifth reading |
| Accountable | The Spark lane for the route, and the operator-repository lane for its use |
| Stage | Independent |
| Operator side | **Not exercised:** drafting was outside the read-only limits. Gap: no client of the operator's calls the new route yet |
| Since revision 5 | The two checks disagree, so #3549's second ending is built (2026-12-23). The operator-repository lane put eleven definitions to both: seven passed the operator's and are refused here (its report). `POST /api/v1/campaigns/validate` answers what a creation with the same body would and stores nothing, under the same scope |

### Row 3. Check the deployed framework and agent revisions

| | |
|---|---|
| Interface | `GET /health/agents` (`api/routes/platform_health.py:137`): each agent's revision and whether it matches the deploy. The deploy record itself is a table, `deploy_records`, that no route serves. `scripts/dev/verify_loaded.py` prints the loaded checks' count and stores it nowhere |
| Repository | SquadOps |
| Identity | None: `/health/*` is unauthenticated |
| Needs a lane today | **Yes.** What the runtime itself runs, which models and which engine a deploy named, and whether its loaded checks passed are read from a shell |
| Live reading | 8 agents, 8 matching the deploy, all `online`. `GET /api/v1/deploys` and `/api/v1/deploy-records` both 404: there is no such route. The table holds 317 records from 2026-09-29 to 2026-12-09 |
| Remediation | #3532: the deploy route's durable record, readable when the runtime is down, with the loaded checks' result on it |
| Closed when | The crew's client reads the current deploy's id, revision, engine and check result, and the known-good revision before it, with the runtime stopped |
| Blocks | Graduation: the deploy and rollback demonstration reads this record |
| Accountable | The Spark lane, after the gate approves the design |
| Stage | Foundation |
| Operator side | **Partial.** `/health/agents` showed 8 agents at `e07f82515`, `all_match: true`. It can't see a change made only through the runtime API, and no deploy record was returned. Gap: read the deploy record once it is served (#3532) |
| Since revision 5 | #3593 and #3594 (#3504, 2026-12-11 and 12): a deploy record names each squad profile's version and the ref a cycle stores. No route serves the record yet (#3532). The deploy is `dep_9fc56147477f` at `7dd2c08e` (2026-12-17) |

### Row 4. Check model, worker and environment availability

| | |
|---|---|
| Interface | `GET /api/v1/models` and `/models/pulled` (`api/routes/cycles/models.py:42`, `:84`); `GET /health/host` (`platform_health.py:68`); `GET /api/v1/workers` (`api/routes/worker_readings.py:90`); `GET /api/v1/box/lease` (`api/routes/box.py:49`) |
| Repository | SquadOps |
| Identity | `cycles:read`, `workers:read`, `campaigns:read`: all held by `campaign-supervisor` and `campaign-triage` |
| Needs a lane today | **Yes, for one thing:** the hours a worker will accept work are two settings in a file on the worker's host. Only the owner sets them, the worker reads them once at its start, and its registration sends the runtime its platform, tool versions and operations and no window. So `GET /api/v1/workers` can't show it (the MacBook lane's reading, 2026-12-10) |
| Live reading | 200 on each: 11 models in the registry, 2 pulled; the host's verdicts for disk, memory and board temperature; one worker, `health: offline` beside `reported_status: online`, last heartbeat 2026-12-09 (stopped at the cut, as recorded). The reading's fields include what the worker holds and its recent refusals. The crew reads `/health/host` only (the operator-repository lane, 2026-12-10) |
| Remediation | #3533: the worker's lifecycle, which includes its window being readable through the worker's reading. The worker already reports the place it holds as a fact beside its tool versions, and the window can be carried the same way. **Built on 2026-12-24** (PR #3800, SIP-0117 R5.62): `GET /api/v1/workers` answers the window, whether the worker applies it, the full commit it runs from and why it isn't ready. Outside a window it applies, the worker reads `offline` with `outside_window` and claims nothing (PR #3813, R5.64). The operator reads the models and the workers before it launches |
| Closed when | Before exercise C's first launch, the crew's record shows the worker's window and health read through the API, with no message to a lane |
| Blocks | C |
| Accountable | The MacBook lane (the worker); the crew (its reads) |
| Stage | Guided |
| Operator side | **No operator reading.** The operator's broker reads `/health/host` as a fixed read-only route, but only inside an owner-only command, the restoration of shared inference. Its other reader is an owner-only probe that loads inference and writes a result. No operator role can take the reading, though this side's route needs no scope. Gap, on the operator's side: a read-only command for `/health/host`, the models and the workers |

### Row 5. Create and launch an approved Campaign

| | |
|---|---|
| Interface | The Campaign routes: create (`campaigns.py:406`), start (`:563`), read (`:545`) |
| Repository | SquadOps, for one description (#3525) |
| Identity | `campaigns:manage`, as `campaign-supervisor` |
| Needs a lane today | No |
| Live reading | From the control log: under the role, 56 creates and 60 starts. 16 Campaigns of web products were created by the crew's control client between 2026-10-24 and 2026-11-02. None was of a played product |
| Remediation | #3525: the realm file's description of the role says otherwise than the code |
| Closed when | Exercise A: a Campaign of the certification's product launched by the crew from an approved definition |
| Blocks | A |
| Accountable | The crew; the Spark lane for #3525 |
| Stage | Independent, on web products. Not yet read on a played one |
| Operator side | **Not exercised** (writes). The 16 historical Campaigns were read, and history isn't taken as proof of the present. Gap: live proof, which is exercise A's |

### Row 6. Monitor cycles, tasks, gates and evidence

| | |
|---|---|
| Interface | A Campaign's control log (`campaigns.py:554`), ledger (`:904`), escalations (`:844`), backlog (`:939`), assessments (`:992`) and package (`:1529`); a cycle's artifacts (`api/routes/cycles/artifacts.py:195`). A play's own state is `GET /api/v1/remote-operations/{id}` (`api/routes/remote_operations.py:231`), behind a scope only a squad's agent holds (`:63`) |
| Repository | SquadOps |
| Identity | `campaigns:read` and `cycles:read`. A play's state needs `operations:request`, which no person's role and no supervisor holds |
| Needs a lane today | **Yes.** A play in flight, a container's log, an agent's log and the worker's log are read from a shell. In the 2.10 certification every diagnosis of a stalled or failed round came from them |
| Live reading | 200 on a finished Campaign's record, its control log (31 entries), package, ledger (3 entries) and escalations (3). 403 on the play route. No route serves any log |
| Remediation | #3536: the missing reads, under the triage role, and a document listing every evidence source |
| Closed when | Exercise C is supervised to its end with no lane reading a log, and each diagnosis in its record cites a route |
| Blocks | Graduation, and C first |
| Accountable | The Spark lane |
| Stage | Guided: the crew monitors what the routes serve, and a lane reads the rest |
| Operator side | **The served surfaces work; partial overall.** Through the evidence client: status, progress, the control log, the ledger, escalations, the cycle, the run, checkpoints, the artifact list, and artifact bytes whose hashes match. `progress` says the current task isn't exposed. Gap: task state and logs (#3536) |
| Since revision 5 | `docs/ops/evidence_sources.md` (2026-12-10, after the reading) lists every evidence source a diagnosis reads, with the route or command for each. #3644 (2026-12-21) serves a cycle's plays (each one's state, claims, result and evidence), its tasks with the one running now, and a Campaign's model use, all to scopes the triage role holds. **A container's log is still read from a shell:** it can carry held-out detail, so its route waits for the reviewing scope (#3534). The crew's client hasn't read the new routes yet |

### Row 7. Approve, return or reject a proposal

| | |
|---|---|
| Interface | The increment gate (`api/routes/cycles/runs.py:554`); a plan gate answered for a Campaign by the same route |
| Repository | Neither: nothing is missing |
| Identity | `campaigns:supervise`, as `campaign-supervisor` |
| Needs a lane today | No |
| Live reading | From the control log: 157 rulings under the role. 13 of them, all on the crew's own 16 Campaigns, came from a second supervisor-role identity in 2026-10-26 to 2026-11-02. Its time from a submission to its ruling is in §4 |
| Remediation | None. On the crew's side a ruling goes out through a review client that is separate from the client that creates a Campaign, and its broker refuses a ruling that has no signed review bound to it by digest (the operator-repository lane's reading of its code) |
| Closed when | Already. The exercises read its latency |
| Blocks | No |
| Accountable | The crew |
| Stage | Independent |
| Operator side | **Not exercised:** a ruling is a write. Gap: none beyond live proof |
| Since revision 5 | The ruling route is unchanged since 2026-12-01: its request (`GateDecisionRequest`), its scopes and its plan-gate check. Its answer, a run, gained a `gates` field (#3622, 2026-12-13), which this route always answers empty and a run's reads fill with each gate the run's workload holds, decided or pending. A plan gate's reviewer is handed a review packet, stored as one of the cycle's artifacts and quoting the lead's synthesis (#3617, #3624). A plan whose every proposal failed always waits for a person at the plan gate (#3626, the owner's ruling of 2026-12-13 on #3618), so a supervisor can be asked for a ruling it wasn't asked for before. The operator-repository lane reads the client as needing no change, and the new ruling as exercise A's scope |

### Row 8. Handle retries, repairs and recoverable failures

| | |
|---|---|
| Interface | The Campaign's own rules (SIP-0109 §10). A failed play's outcome, reason and script errors are artifacts of its cycle (SIP-0117 R5.52) |
| Repository | SquadOps |
| Identity | `cycles:read` |
| Needs a lane today | **Yes, for the tool's own failures.** A play that never started, a lost tool connection and a crash are in the worker's log on its host, and nowhere the runtime serves |
| Live reading | The deploy's records since 2026-11-28: 316 plays settled, half inside 83 seconds and nine in ten inside 98. **What only the worker's host log holds, 2026-11-27 to 2026-12-08** (the MacBook lane's reading): 504 lines of the identity provider not answering, between 2026-11-30 and 2026-12-06 (#3554: the worker's host asleep, closed and on battery, for five of the seven days; the other two are in no record); 78 session calls that got no answer, 52 of them heartbeats; one start-up reset refused because the tool had replaced itself with a newer version; one play stopped by a cancel; no crash. **Read live on 2026-12-26,** the runtime and the worker both on `e34dc3501`: the API said why the worker wasn't ready (`tool_not_reset`, after the tool came back on another release channel), and `last_gap` named the window's one unanswered call, the runtime's own planned restart, at the same microsecond as the worker's log. That log holds no other unanswered call from 18:02 to 20:13 ET (#3554) |
| Remediation | #3536 for the read; #3533 for the worker reporting its own failures in its reading. **Its first part is built** (PR #3800): why a worker isn't ready, its last connection gap, and that it is stopping, with the reason |
| Closed when | A fault injected into the tool during a guided run is named by the crew from the API alone |
| Blocks | C |
| Accountable | The MacBook lane (the worker's reporting); the Spark lane (the read) |
| Stage | Guided |
| Operator side | **Partial.** The progress, cycle and run reads show failed and cancelled states, repair cycles and their reasons. Gap: a start-up, tool or crash failure is only in logs |
| Since revision 5 | A refused play repair's own play is stored and shown to the next analysis (#3561, closing #3557: §8's finding). A played repair is never re-run without its envelope (#3564). A framing re-roll is shown every refusal so far, and a plan that doesn't parse is refused at the framing gate (#3566, #3569). The read (#3536) and the worker's own reporting (#3533) are unchanged |

### Row 9. Pause, resume and abort

| | |
|---|---|
| Interface | Pause (`campaigns.py:1114`), resume (`:1126`), abort (`:1460`) |
| Repository | Neither |
| Identity | The supervisor's own pause and abort, and a resume of its own pause. Resuming an escalation or a limit's pause is `campaigns:control`, which admin alone holds: the owner's |
| Needs a lane today | No |
| Live reading | From the control log, under the role: 16 pauses, 4 resumes, 23 aborts |
| Remediation | None. That an escalation waits for the owner is the design, and exercise B records it apart from unattended completion |
| Closed when | Already |
| Blocks | No |
| Accountable | The crew; the owner for what is the owner's |
| Stage | Independent |
| Operator side | **Not exercised** (writes), the refusal of a resume the operator doesn't own included. Gap: live proof of each action and of its refusal |
| Since revision 5 | A cycle cancelled between workloads records its ending (#3567) |

### Row 10. Run an independent outcome evaluation

| | |
|---|---|
| Interface | A Campaign with a pinned suite evaluates its baseline and each cycle's outcome as it runs. Drafting a suite is `scenarios:draft` (`api/routes/scenarios.py:77`). A suite's content (`:115`), its approval (`:130`), an evaluation's evidence (`:145`) and the purge (`:166`) are `scenarios:approve`, held by admin alone. A scenario's surface is an HTTP endpoint or a page (`scenarios/models.py:25-29`): none is a product that is played |
| Repository | SquadOps |
| Identity | None exists for it. The reviewing identity is the gate's to approve |
| Needs a lane today | **Yes, whole.** The held-out plays of a played product were run by a lane: by hand on the worker's host, or queued by a lane's tool. The suite files sit on the deploy's box where a lane's shell reads them, and the played product's held-out drafts are on the worker's host as well |
| Live reading | 200 on the suite list (7 suites, by name and digest only). 403 on an evaluation's evidence: "Missing required scopes: ['scenarios:approve']". So an implementing or supervising role can't read a stored suite's content through the API today. The files on disk are the open half |
| Remediation | #3534 (custody under a reviewing identity) and #3535 (the reviewer's held-out play). The design is `docs/plans/2-11-held-out-evaluation-design.md`, with a baseline sweep of the box: nothing held-out on a surface an implementing identity reads, and three stored play requests that hold a declaration |
| Closed when | SIP-0113 §10ag's constraints are each read live: the reviewing identity requests a held-out play against an exact commit and retrieves its evidence; an implementing identity is refused at every surface, including logs, artifacts and shared context |
| Blocks | C |
| Accountable | The Spark lane (the route and custody); the MacBook lane (the worker's side of the play); the owner (the designs) |
| Stage | Foundation |
| Operator side | **Missing:** the operator has no evaluator and no held-out play. Gap: #3535. Custody is designed (#3562) |
| Since revision 5 | **A reviewer's held-out play is built** and on the deploy since 2026-12-22: the scope and its role (#3646), sets that the owner approves (#3647), and the plays, run by the runtime (#3648). **None has run there, and nobody holds the role,** so the row stays open. Its acceptance is written as 22 steps (`docs/plans/verification-sets/2-11-held-out-acceptance-preregistration.md`, #3766). What was found while it was prepared is in §8. The evaluator runs Node 24, as image `-14` (#3632, 2026-12-17). On an invented page and lint tree it reads the same as `-13` |

### Row 11. Produce a closing report and a contribution request

| | |
|---|---|
| Interface | The package (`campaigns.py:1511`, `:1529`); `review-pushes` (`:725`) and `contributions` (`:772`); dismissing one (`:799`) |
| Repository | The operator's: the contribution request is unbuilt on its side |
| Identity | `campaigns:manage`; a dismissal is `campaigns:control` |
| Needs a lane today | No for the report. The contribution routes have been called by a lane and by the supervisor account under a lane, never by the crew |
| Live reading | 200 on a package: its digest and identity. From the control log: 5 review pushes, 2 under the role |
| Remediation | #3137 on this side. The crew's contribution request on its side |
| Closed when | Exercise A's closing report is complete and the owner reads it without a lane's summary beside it |
| Blocks | A, for the report |
| Accountable | The crew |
| Stage | Guided |
| Operator side | **Partial.** An existing package's identity and digest were read. Its generation, its review push and the contribution weren't exercised. Gap: the contribution path (#3137) |

### Row 12. Turn a recurring failure into an engineering issue

| | |
|---|---|
| Interface | GitHub, under the crew's own identity |
| Repository | The operator's |
| Identity | The crew's GitHub identity, with permission to file |
| Needs a lane today | **Yes.** Every defect filed from a Campaign so far was found by a lane reading private records and logs |
| Live reading | Not taken on this side |
| Remediation | Row 6's reads (#3536), then the crew's own practice |
| Closed when | Exercise D: the crew files a deficiency it found in Campaign evidence, with the evidence cited by route |
| Blocks | D |
| Accountable | The crew |
| Stage | Foundation |
| Operator side | **Not certified.** The engineering lead's GitHub App holds issue write by its grant, and writing was outside the limits. Gap: a durable write of a finding, shown. A diagnosis needs row 6's evidence |

### Row 13. Deploy an approved framework change and verify it

| | |
|---|---|
| Interface | `scripts/dev/ops/rebuild_and_deploy.sh` and `scripts/dev/verify_loaded.py`, from a shell on the deploy's box. No route and no CLI command deploys. No framework rollback is documented |
| Repository | SquadOps |
| Identity | None exists for it |
| Needs a lane today | **Yes, whole** |
| Live reading | 317 deploy records, each written by a script run from a shell on the box (the record names the script) |
| Remediation | #3532, to the plan's §6 requirements. The design is `sips/accepted/SIP-0119-Deploy-Route.md` |
| Closed when | The plan's §6 demonstration: a deploy of an approved revision, a failed deploy, a rollback and a recovery, each by the crew's own route and each on the durable record |
| Blocks | Graduation |
| Accountable | The Spark lane; the owner (the design, and each deploy's authorization) |
| Stage | Foundation |
| Operator side | **Missing:** the operator has no deploy interface. Gap: the plan's §6 (#3532) |

### Row 14. Recover from a process, host or connection failure

| | |
|---|---|
| Interface | The runbooks under `docs/ops/`: seven documents on 2026-12-10, none covering a host reboot (thirteen since, below). The worker is started by hand from a script that isn't in the repository |
| Repository | SquadOps |
| Identity | A shell on the host, today |
| Needs a lane today | **Yes.** After a reboot of the deploy's box, a privileged step for the GPU's device file has been needed, and it is the owner's to run. What else returns by itself is in a lane's notes |
| Live reading | Not taken on the box: a reboot isn't made for a reading. #3545 asks for one planned reboot followed from the runbook alone. **The worker's host** (the MacBook lane's reading): it last booted on 2026-11-16, and the worker has never run across a reboot there. A reboot holds at the disk's unlock until the owner logs in. **The crew's clients in the identity provider** (#2760): the four realm exports hold none of them, so a realm rebuilt from the exports has none. Their ids, roles and settings are in the operator's repository's provisioning script. Their signing keys are on the crew's box only, with no copy off it. A rebuilt realm gets the clients back by running that provisioning again with the same keys. If the box is lost, new keys are made and the clients registered again, and nothing outside the box depends on the old ones |
| Remediation | #3545 (the runbook, read live once). The worker doesn't return after a reboot: a person starts it for the next window (SIP-0117 R5.65) |
| Closed when | A planned reboot of the deploy's box is followed from the runbook by the operator, with the owner's step escalated and nothing else needing a person. After a restart of the worker's host nothing is asked back by itself: the operator reads that the worker is away, and says so to the owner (changed on 2026-12-24, R5.65) |
| Blocks | Graduation, except what is a person's by name |
| Accountable | The Spark lane (the box); the MacBook lane (the worker's host); the owner (the privileged step) |
| Stage | Foundation |
| Operator side | **Partial, the operator's side only.** All six active operator roles were enabled, with no restarts: that is health, not a recovery exercise. Gap: an injected restart or reboot. The worker's recovery is a person's start (R5.65) |
| Since revision 5 | Two runbooks: a host reboot (`docs/ops/host_reboot.md`, #3584, 2026-12-10, after the reading), and restoring a backup into the deploy, rehearsed on a scratch deploy (`docs/ops/database_restore.md`, #3628, closing #3582, 2026-12-17). Its way back, and a backup older than the deployed image, were tried on a throwaway server on 2026-12-23. `docs/ops/` holds 14 documents. The reboot isn't read live, because a reboot is the owner's (#3545). **Found by the restore:** the artifact vault has no backup, so a restore leaves the vault ahead of the database's rows (#3627). The recommendation is to build it with D7 |

## 4. Building SquadOps: rows 15 to 25

### Row 15. Create and prioritize engineering issues

| | |
|---|---|
| Interface | GitHub. The `sip:` label's rule is in `CLAUDE.md` and `scripts/maintainer/sync_sip_labels.py` applies it. The `track:` label's rule is written only in release plans. Priority is a release plan's table |
| Repository | SquadOps |
| Identity | The crew's GitHub identity |
| Needs a lane today | **Yes:** the rules live in a file written for one tool and in the lanes' private notes |
| Live reading | 78 open issues on 2026-12-10; 28 carry `commissioning-blocker` |
| Remediation | #3537: the rules in the repository, in a form any agent reads |
| Closed when | Exercise D's issue is filed with the right labels and no lane corrects them |
| Blocks | D |
| Accountable | The Spark lane |
| Stage | Foundation |
| Operator side | **Not certified.** The grant exists, and writing was outside the limits. Gap: durable engineering state, and a written authority for priority |
| Since revision 5 | #3599 (closing #3537, 2026-12-12) writes the rules in `docs/ops/ENGINEERING_RUNBOOK.md`: labels and placement, the `track:` rule included (§2 there). The row is still closed by exercise D's reading |

### Row 16. SIP intake, amendment and ledger upkeep

| | |
|---|---|
| Interface | `sips/PORTFOLIO.md`; the ledger guard (`tests/unit/architecture/test_sip_ledgers.py`); `scripts/maintainer/update_sip_status.py` behind a maintainer flag; `refresh_open_issues.py` and `sync_sip_labels.py` behind an authenticated `gh` |
| Repository | SquadOps |
| Identity | Any clone runs them. The maintainer flag is an environment variable: it marks an intent and enforces nothing |
| Needs a lane today | **Yes,** for the rules. Acceptance of a SIP is the owner's and stays so |
| Live reading | The guard passed on the adoption's change (2026-12-10): 23 passed |
| Remediation | #3537. Who may move a SIP's status is the gate's item 3, with the merge |
| Closed when | Rung 4: the crew's change carries its own amendment and ledger row, and the guard passes with no lane's edit |
| Blocks | Rung 4 |
| Accountable | The Spark lane; the owner (who may move a status) |
| Stage | Foundation |
| Operator side | **Not exercised.** Gap: the maintainer path. Acceptance stays the owner's |
| Since revision 5 | The same runbook's §3 writes SIP intake, amendment and the ledger (#3599). The maintainer flag still enforces nothing, and who may move a status is still the gate's item 3 |

### Row 17. Branch, pull request, independent review and merge

| | |
|---|---|
| Interface | The required checks and `scripts/dev/safe_merge.sh`. Main's protection (read 2026-12-10): five required checks, no required approving review, an approval kept after a later push, nobody restricted from merging, admins included. No code-owners file |
| Repository | SquadOps |
| Identity | The crew has separate implementing and reviewing identities. The lanes share one account, so no review of theirs is recorded at all |
| Needs a lane today | **Yes:** nothing requires a review, and an implementing identity with write access could merge a green pull request |
| Live reading | The protection, read through the API. The crew's identities' access to this repository isn't probed: it is read from the repository's settings at the gate |
| Remediation | #3538: a review by an identity that didn't write the change, bound to the exact commit, and who may merge. The design is `docs/plans/2-11-change-control-design.md`. The settings are the owner's |
| Closed when | Rung 1 merges with a recorded review by the reviewing identity on the merged commit, and a push after the review is shown to void it |
| Blocks | Rung 1 |
| Accountable | The owner (the settings); the Spark lane (what the checks read) |
| Stage | Foundation |
| Operator side | **Refused in part.** GitHub answered 403 ("Resource not accessible by integration") to the App's read of branch protection. The repository and issue reads worked. Gap: protection is read under the owner's account. Both sides agree |
| Since revision 5 | Main's protection, read again on 2026-12-20 under the owner's account: unchanged. Five required checks, no required review, a stale review not dismissed, no approval of the last push required, nobody restricted from merging, admins included, no code-owners file. **Read on 2026-12-21:** six Apps are installed on the organization, and five hold the write access that merging needs |

### Row 18. Deploy and roll back

Row 13, read as an engineering operation: rung 4 and exercise D deploy their own change through the same route. One
remediation, #3532.

**Operator side:** missing, as row 13. Gap: the plan's §6.

### Row 19. Prepare, tag, package and publish a release

| | |
|---|---|
| Interface | `CLAUDE.md`'s eight steps. From any clone: the bump, the markers, the changelog, the SIP sweep, the tag. A pushed tag publishes the Release (`.github/workflows/release.yml`). On the deploy's box only: the two captures, the package, the records and their scans, the evidence purge, the housekeeping |
| Repository | SquadOps |
| Identity | Write access for the tag. The purge is `scenarios:approve` (admin). The scans read the deploy's secret values and the held-out suites |
| Needs a lane today | **Yes,** for every step that needs the box, and for the procedure itself, which is written in one tool's file |
| Live reading | The 2.10.0 cut, 2026-12-08: all eight steps run by a lane from a shell on the box |
| Remediation | #3547 (the half that needs the box); #3537 (the procedure as a runbook). The scan and the purge move under the reviewing identity with #3534. **#3547's design is approved** (the owner, 2026-12-25): the package, the run's picture and the records are read through the runtime API from any clone, and the deploy service scans the records file. The purge stays the owner's. **It is built** (#3843; `docs/ops/ENGINEERING_RUNBOOK.md` §8.1). It remains to install the deploy service, and to prepare v2.10.0 a second time on another machine |
| Closed when | The crew prepares a 2.11.x candidate with its captures, package and records, and the owner authorizes its publication |
| Blocks | Graduation |
| Accountable | The Spark lane; the owner (publication) |
| Stage | Foundation |
| Operator side | **Not exercised.** The operator's release-mechanics role is inactive, which isn't why the row blocks. Gap: the half that needs the box needs a lane (#3547) |
| Since revision 5 | The procedure is a runbook: `docs/ops/ENGINEERING_RUNBOOK.md` §8 (#3599). The half that needs the box is #3547: built on 2026-12-25 in #3843, and tried by nobody but the lane that wrote it |

### Row 20. Recover the worker and the inference engine

| | |
|---|---|
| Interface | `scripts/dev/ops/engine_switch.py`, from a shell on the box. No route restarts a worker or an engine |
| Repository | SquadOps |
| Identity | A shell on the host, today |
| Needs a lane today | **Yes** |
| Live reading | The worker stopped at the 2.10.0 cut and has stayed stopped: `health: offline` on 2026-12-10. **On its host** (the MacBook lane's reading): the service definition is installed and not loaded, and its settings are an older copy with no window. A play under a locked screen has not been tried since the idle lock was turned off on 2026-11-19. While a person uses the machine a play is refused, by design, and the refusal reaches the runtime. **A worker that stops tells the runtime nothing,** so a deliberate stop reads the same as a crash or a lost connection |
| Remediation | **The worker: a person starts it, by the owner's ruling of 2026-12-24** (SIP-0117 R5.65). One command puts it on the deploy's commit and starts it (`scripts/dev/restart_studio_worker.py`, PR #3806), and its runbook covers the stop. The launcher that would keep it running is built (PR #3813, R5.64) and isn't to be installed for now. #3545 for the engine after a reboot. Switching engines stays a privileged act, and the gate says whose |
| Closed when | A person starts the worker from its runbook for a window the owner named, with no lane's session open. The operator reads in `GET /api/v1/workers` that it serves, that its commit is the deploy's, and, after the window, that it was stopped on purpose. A play completes in between. The engine returns after the box's planned reboot (row 14). Changed on 2026-12-24: it asked that the worker return by itself |
| Blocks | Graduation |
| Accountable | The MacBook lane (the worker); the Spark lane (the engine) |
| Stage | Foundation |
| Operator side | **Not verified:** the operator's own health doesn't show the worker's or the engine's recovery. Gap: the operator reads the worker's commit beside the deploy's, since nothing refuses a play when they differ (R5.65) |

### Row 21. Credential expiry and reconciliation

| | |
|---|---|
| Interface | `docs/ops/credential_rotation.md` and `scripts/dev/ops/deploy_credentials.py`. The registry is `infra/deploy_credentials.json` |
| Repository | SquadOps |
| Identity | Each rotation is the owner's to run or approve |
| Needs a lane today | **Yes.** No credential has a written lifetime. A CLI token lapsed in the middle of a task on 2026-12-08 and a lane read the database from a shell to go on |
| Live reading | The deploy holds 18 secret-named values; the document's table has 12 rows. The worker's client secret is in the registry and absent from the document. An access token issued in this reading lasts 600 seconds |
| Remediation | #3546: lifetimes, renewers, and what a client sees. #2760 for the least privilege of the crew's clients. The crew's side has its own part under this row: naming an expired credential as one, and its own credentials' lifetimes. **Found by #2760:** the crew's three clients take each token by the client-credentials grant and keep it in memory, so the realm's session limits, which expired the supervisor's password sign-in twice in the 2.7 soak, don't bind them. The client that sends rulings also holds the `operator` role. It was granted before #2837, when a plan gate needed `cycles:write`; since then every call that client makes passes on `campaigns:supervise` alone (`api/routes/cycles/runs.py`, `_gate_scopes`). Removing the role from that client in the realm is the owner's act, and the crew's provisioning record changes with it |
| Closed when | A token is let lapse during a guided run and the crew's client recovers by itself, or stops with an answer its record names |
| Blocks | Graduation |
| Accountable | The Spark lane (the document and the client's answer); the owner (rotations) |
| Stage | Foundation |
| Operator side | **Partial.** The operator's credentials authenticated the relay, the Campaign reads and the GitHub reads, and no expiry was induced. From the code at `e07f8251`: `ensure` updates only this deploy's label and keeps the operator's independently named TensorFold labels. No live `ensure` was run, because it writes. Gap: an expired token's handling, not induced live on the operator's side. Its broker renews on the 401 an expired token gets (#3579). The review client's `operator` role waits on the owner (#2760) |
| Since revision 5 | #3579 (closing #3546, 2026-12-10, after the reading): each credential's lifetime and renewer are written (`docs/ops/credential_lifetimes.md`), an expired token gets its own 401, and the CLI renews through it. The label merge both sides read is `src/squadops/bootstrap/setup/credentials.py:89`. **Found on 2026-12-23:** a deploy and a release each gave programs secrets as arguments, which every account on the box can read (#3770). The fix is #3772. After it is deployed, the secrets that were shown are replaced. **Both were done on 2026-12-24,** on the owner's yes, and #3770 closed on 2026-12-27 with its last part deployed |

### Row 22. Budget and resource enforcement

| | |
|---|---|
| Interface | A Campaign's limits, required in its definition. The box lease: read (`box.py:49`), take (`:64`), release (`:86`) |
| Repository | SquadOps |
| Identity | Reading the lease is `campaigns:read`. Taking it is `box:operate`, which admin alone holds (`auth/models.py`: "grantable to a dedicated operator role") |
| Needs a lane today | **Yes.** A busy engine still counts as quiet (SIP-0109 §24cu), so nothing keeps another client off the engine while a counted Campaign runs. The window has been kept by a lane asking |
| Live reading | 200 on the lease's reading as the supervisor. Taking it isn't probed |
| Remediation | #3541 (isolation enforced), #3530 (two runbooks say something enforces it). **Found here:** the crew's roles hold no scope that takes the lease, so "the lease is the interface both will use" needs a role granted `box:operate`, which is the owner's to grant. The operator-repository lane proposes a new client for it, apart from its three. The crew's side has its own part under this row too: its admission and transition checks. **#3541 is built** (SIP-0109 §24fv; the owner approved its design on 2026-12-25), and it needs no such grant: while a Campaign whose policy says `engine_reserved` is live, the engine itself answers only the squad and the Campaign's supervisor. It waits for its outside review, a deployment, the supervisor's label and the new form of the operator's key lines |
| The disk floor (#3581, closed 2026-12-22) | 150 GB free. `squadops doctor local-spark --check disk` fails under it and names what holds the space, and `/health/host` reports it. **Recommended: reported, not refused.** A launch under the floor goes ahead. The floor is a margin a Campaign's own writes don't cross, and what restores it (removing a model checkpoint) is the owner's, so a refusal would stop every Campaign on a decision no crew can make. The procedure is `docs/ops/host_disk.md` |
| Closed when | During exercise C, a request to the engine from a client outside the counted Campaign is refused or held, and the record shows it |
| Blocks | C |
| Accountable | The Spark lane |
| Stage | Foundation |
| Operator side | **Partial.** A historical Campaign's lease was read: the squad holding it, no operator hold. No lease was taken and no contention made, and a status read can't show isolation. Gap: neither side enforces the counted window end to end, and the operator owes its own admission and transition checks. The operator side has no read of the box or its disk, so the disk floor is this side's reading until row 4's command exists, and the operator side then reads rows 4 and 22 again together |
| Since revision 5 | #3576 (closing #3530): the runbooks say what the launch gate does with a busy engine. The disk: 614 GB free on 2026-12-20, after the owner's removal of 2026-12-18 (recorded on #3581). The weekly reclaim's cap on the build cache removed nothing (#3634), and #3636 fixed that on 2026-12-22 |

### Row 23. Campaign evidence access

| | |
|---|---|
| Interface | Row 6's routes. Seven scripts write records under `var/` on the box, beside the artifact vault. No document lists the evidence sources |
| Repository | SquadOps |
| Identity | `campaign-triage`: `cycles:read`, `campaigns:read`, `memory:read`, `scenarios:read`, `workers:read` |
| Needs a lane today | **Yes** |
| Live reading | Row 6's. The triage role's own reading is the operator-repository lane's, on its side |
| Remediation | #3536 |
| Closed when | One document lists every source and the route that serves it, and exercise D's diagnosis cites only routes |
| Blocks | Graduation, and C first |
| Accountable | The Spark lane |
| Stage | Foundation |
| Operator side | **Partial.** The artifact list, and complete bytes whose SHA-256 match, through the evidence client. No logs. Gap: #3536 |
| Since revision 5 | `docs/ops/evidence_sources.md`, and #3644's routes, as in row 6 |

### Row 24. Durable recovery of the crew's context

| | |
|---|---|
| Interface | SquadOps gives the Campaign, its control log and its package. The crew keeps what SquadOps doesn't hold |
| Repository | The operator's |
| Identity | The crew's own |
| Needs a lane today | Not shown either way. No restart has been made under a fixture |
| Live reading | Not taken. A Campaign's whole control log answered 200 with every entry's actor, role, time and states, which is what a restarted supervisor rebuilds from |
| Remediation | On the operator's side: durable state for engineering work, which it doesn't have yet |
| Closed when | Exercise B's controlled interruption: the supervisor is stopped mid-Campaign, restarts, and goes on from the API and its own store, with no lane's or model's memory |
| Blocks | B |
| Accountable | The crew |
| Stage | Guided |
| Operator side | **Partial.** Campaign state is live, and the operator's coordination record is durable. No restart fixture was run. Gap: the durable state of engineering work. It closes at B's interruption |

### Row 25. Dependency maintenance

| | |
|---|---|
| Interface | `.github/workflows/deps-refresh.yml` pushes a branch each week and opens no pull request. `scripts/dev/audit_dependencies.sh` audits the Python locks and the evaluator's npm lock |
| Repository | SquadOps |
| Identity | Write access, to open and merge the refresh |
| Needs a lane today | **Yes.** The refresh is taken when a lane remembers. The evaluator's lock is never refreshed. Nobody is named as the audit's reader |
| Live reading | The refresh of 2026-12-07 is open as a pull request a lane opened by hand, green, unmerged: 32 pins. `requirements/audit-ignore.txt` accepts no advisory |
| Remediation | #3526, which holds #3548's parts since 2026-12-22 |
| Closed when | The crew takes one weekly refresh from its branch to a merged pull request |
| Blocks | Graduation |
| Accountable | The Spark lane (the workflow); the crew (taking it) |
| Stage | Foundation |
| Operator side | **Not verified.** The engineering lead's App listed this repository's nine registered workflows, its eight files and `_genlock`, with `deps-refresh.yml` among them (as corrected on the comment, 2026-12-20). No refresh run, branch or audit-reader evidence was read on the operator's side. Gap: #3526, which holds #3548's parts |
| Since revision 5 | An advisory in the evaluator's npm lock (GHSA-rfgr-cjwv-66j6) turned main's audit red, and a lane fixed it (#3629, 2026-12-16). The evaluator moved to Node 24, an install whose packages exclude its Node fails, and CI runs its tests on that Node (#3632, #3633). The console's build followed (#3638), then the dev, qa and sandbox images and CI's other two jobs, replayed on stored rounds of a web product (#3631). The rules are `docs/ops/ENGINEERING_RUNBOOK.md` §10 (#3599). **Read on 2026-12-20:** the refresh of 2026-12-07 merged on 2026-12-11 (#3527), the refresh of 2026-12-15 is a branch with no pull request, and `requirements/audit-ignore.txt` accepts no advisory |

## 5. Baselines for the scorecard's bounds

Read from the deploy's own control log and play records on 2026-12-10. They are what has happened, under a lane's
supervision for the most part. None is a bound: the gate sets those.

**Time from a submission to its ruling:**

| who ruled | rulings | half inside | nine in ten inside | slowest |
|---|---|---|---|---|
| The supervisor account, driven by a lane (2026-10-31 to 2026-12-07) | 144 | 46 s | 104 s | 37 min |
| The identity that ruled on the crew's own Campaigns (2026-10-26 to 2026-11-02) | 13 | 133 s | 159 s | 44 min |
| Admin, by a lane or the owner (2026-10-02 to 2026-12-08) | 166 | 68 s | 172 s | 5.0 h |

- **The ruling was overdue 5 times** in the whole record, the last on 2026-11-17.
- **The crew's own figure is 13 rulings on web products.** It is too few to set a bound from, and none was on a
  played product.
- **The operator's own store agrees** (its second comment on #3531, 2026-12-20): 13 applied rulings at the
  increment gate, half inside 133 s, the slowest 2,640 s (44 min), each measured from the submission's row in the
  control log to the ruling's. It holds 16 Campaigns, the 16 its control client created.

**Accepted increments, Campaigns started from 2026-10-24 to 2026-12-10** (read again on 2026-12-23, for revision 13):

| product kind | how it ended | Campaigns | proposals | accepted increments | hours elapsed | hours a run was going | the two, for each accepted increment | most accepted in one |
|---|---|---|---|---|---|---|---|---|
| played | success | 30 | 55 | 39 | 21.3 | 20.2 | 0.55, 0.52 | 3 |
| played | aborted | 29 | 50 | 9 | 109.2 | 18.5 | 12.1, 2.1 | 2 |
| played | failure | 5 | 14 | 1 | 10.4 | 7.2 | 10.4, 7.2 | 1 |
| web | success | 6 | 26 | 26 | 14.1 | 12.5 | 0.54, 0.48 | 10 |
| web | aborted | 21 | 40 | 14 | 43.7 | 13.6 | 3.1, 1.0 | 6 |
| web | failure | 5 | 15 | 6 | 8.3 | 6.6 | 1.4, 1.1 | 4 |
| web | exhausted | 2 | 0 | 2 | 1.1 | 1.1 | 0.5, 0.5 | 1 |
| web, scripted | success | 2 | 16 | 12 | 11.4 | 10.6 | – | 6 |
| web, scripted | aborted | 2 | 4 | 3 | 1.2 | 1.2 | – | 3 |

- **A scripted Campaign is a test of the runtime.** Its squad answers every model call from a recorded script, so its
  times and its accepted increments say nothing about a squad's work. Until revision 13 the four were counted in the web
  rows, which then read 0.67 hours for each accepted increment of a success. The two exhausted Campaigns were left out.
- **Elapsed is from a Campaign's start to the row that ended it.** Before revision 13 it was to the last row of its log,
  and two aborted web Campaigns had a row written 12 and 17 hours after their end.
- **A run is never going while a proposal waits for its ruling,** so the second reading leaves those waits out. The three
  Campaigns of a real squad that lasted longest, 9.1, 15.2 and 64.5 hours, were all aborted, and none had a run going for
  more than 1.4 hours.
- **No Campaign of a played product has accepted more than 3 increments,** and the longest that ended in success
  ran 1.7 hours.
- **Exercise B asks for an unattended Campaign of 8 to 12 hours, and no Campaign of a real squad has run that long and
  succeeded.** The longest success took 5.4 hours: a web product's, on 2026-11-01, with 10 accepted increments and no
  pause. The one success of 10.9 hours is 2.7's scripted soak. Its recorded waits were multiplied by three so that it
  would pass nine hours (`verification-sets/2-7-0-soak-preregistration.md`), and the same answers without the waits took
  34 minutes. It shows that the runtime holds for a night.
- **A successful played Campaign has cost about half an hour of the box per accepted increment.** One that doesn't
  succeed has cost about five times that. Before revision 13 this said twenty, because it counted the waits.
- **The ruling latencies above hold.** 20 of the supervisor accounts' 157 rulings were on scripted Campaigns. Nine in
  ten of the others came inside 135 s.

**A play:** 316 settled since 2026-11-28, half inside 83 seconds, nine in ten inside 98.

**Model use, the same Campaigns** (read 2026-12-21, the web rows again on 2026-12-23; tokens are prompt and completion
together, every cycle a Campaign launched counted):

| product kind | how it ended | Campaigns | accepted increments | model calls | tokens | tokens per accepted increment |
|---|---|---|---|---|---|---|
| played | success | 30 | 39 | 598 | 10.55 M | 270 k |
| played | aborted | 29 | 9 | 652 | 10.13 M | 1.13 M |
| played | failure | 5 | 1 | 312 | 4.73 M | 4.73 M |
| web | success | 6 | 26 | 568 | 7.34 M | 282 k |
| web | aborted | 21 | 14 | 646 | 7.80 M | 557 k |
| web | failure | 5 | 6 | 365 | 4.23 M | 705 k |
| web | exhausted | 2 | 2 | 40 | 0.60 M | 300 k |

- **This corrects the reading of 2026-12-10,** which said the squad's token counts weren't in the registry. Each run's
  stored summary holds them (SIP-0108 §4.1), and every run counted here has one. Since #3644 a route serves a
  Campaign's total.
- **It is the squad's own model on the box,** so no provider's money. §7.2's row stands as approved: no bound until
  exercise A is read.
- **The scripted Campaigns are left out since revision 13.** They used no tokens. Counting their accepted increments made
  a web success read 193 k for each.

**What has no baseline, and why:**
- **The crew's own spending.** It is read by the owner from the providers' records, as the plan says. The
  operator's accounting of what it reserved is in §7.4, and it isn't a provider's bill.
- **The crew's review latency on an engineering change.** No such review has happened. Rung 1 is the first
  reading.
- **Restart recovery.** Row 24.

## 6. What this revision doesn't hold yet

| owed | by |
|---|---|
| The commissioning's size and cost against the owner's ceiling | Both sides, once the exercises' scopes are ruled |

**No longer owed:** the worker's lifecycle design (revision 7, §7); the operator's half of every row (revision 6, from the crew's readings of 2026-12-16); the
crew's ruling latency, its cost per ruling and per hour, an estimate for A and its Campaigns' count (revision 6,
from the operator's second comment, §5 and §7.4); the operator side's reading again of the rows this side's
changes moved (2026-12-20): row 3 waits for the record's route (#3532), row 7's ruling client needs no change and
#3626's added rulings go into A's scope, and row 22 is read with row 4 once its command exists; the model traces' baseline reading for held-out text (2026-12-11, the held-out design's §7: no
identifying string; the acceptance sweep reads them again); the worker's host (read by the MacBook lane, in rows 4, 8, 10, 14 and 20); the deploy route's
design (`sips/accepted/SIP-0119-Deploy-Route.md`); the held-out design and the box's baseline sweep
(`docs/plans/2-11-held-out-evaluation-design.md`).

## 7. The gate

The gate is the owner's, and it is the only thing that ends the assessment. It brings six decisions, each with one
recommendation (the plan's §1).

| # | decision | where the recommendation is | ready |
|---|---|---|---|
| 1 | The deploy route, the rollback, trying a change outside production, the worker's lifecycle | `sips/accepted/SIP-0119-Deploy-Route.md` §5, twelve rows, and `docs/plans/2-11-worker-lifecycle-design.md` §5, thirteen rows. Both revised 2026-12-21 | **Approved** by the owner, 2026-12-21, each with one correction, made the same day |
| 2 | Held-out custody and the reviewer's play | `docs/plans/2-11-held-out-evaluation-design.md` §6, fifteen rows, revised 2026-12-21. It and the deploy route's design took the operator-repository lane's reading from the crew's side on 2026-12-10 | **Approved** by the owner, 2026-12-21, on two acceptance conditions |
| 3 | The crew's identities on this repository, and main's protection | `docs/plans/2-11-change-control-design.md` §5, twelve rows, and §7.1 below | **Approved** by the owner, 2026-12-22: the release architecture, which was the one correction it waited for, and row 12, the crew's merges after graduation, as a design only |
| 4 | The scorecard's bounds | §7.2 below | **Approved** by the owner, 2026-12-21. Three bounds have no baseline yet |
| 5 | Each exercise's scope, and the items promoted to blockers | §7.3 below | **Approved** by the owner, 2026-12-21. Both items it promotes closed on 2026-12-12 |
| 6 | Size and cost against the owner's ceiling | §7.4 below, both halves | **Approved** by the owner, 2026-12-21, on the crew's figures. A provider's bill stays the owner's reading |

**What the owner ruled on 2026-12-21** (revision 8). The lane recommended an outside review of items 1 to 3, because no
one but the lanes and the operator's side had read those designs, and asked whether the owner approved items 4 to 6 as
written and wanted the deploy design fixed and a review packet posted. The owner: "yes, fix the deploy design and post
the review packet."
- **Items 4 to 6 stand as §7.2 to §7.4 give them.** The groundwork exercise A needs may start on them (#3536).
- **Items 1 to 3 went to the review,** which asked for changes (below). The owner then ruled on the revised designs.
- **§8's three placements weren't in the question,** so they stay recommendations. Revision 9 adds one: #3642, the
  workflow server and Redis answering with no credential, before exercise C's separation is read. **The owner has since
  made that one a condition** (below).

**What the owner ruled on items 1 to 3** (revision 10; 2026-12-21, in the Spark session, after a second outside review of
the packet at `be435471`):

| the ruling | what follows |
|---|---|
| "Approve the revised deploy and rollback design", with quiescence kept through the whole of a recovery and writers kept from reconnecting | `sips/accepted/SIP-0119-Deploy-Route.md` §3.5 |
| "Approve the worker lifecycle", with a fresh signed decision read immediately before a prepared revision starts | `docs/plans/2-11-worker-lifecycle-design.md` §2.2, tested in §2.5 |
| "Approve held-out evaluation", with #3642 closed before exercise C's separation is accepted, and standalone evaluations shown to be no way round the limits | `docs/plans/2-11-held-out-evaluation-design.md` §4.6 and §5 |
| "Change control remains pending one focused correction": who may tag, publish and manage releases | `docs/plans/2-11-change-control-design.md` §2.7. Ruled on 2026-12-22 (below) |
| Lanes may merge their own pull requests on unprotected paths, under separate identities, with every required check, until the handover. This doesn't pass to the operator's crew | That design's §5, row 3 |
| A rollback that preserves the database needs no fresh authorization | The deploy route's §3.4, as it stands |
| Exercise C's fresh set is written by the owner, or by an independent person the owner designates | The held-out design's §4.1, as it stands |

**What the owner ruled on 2026-12-22** (revision 12; in the Spark session, after an outside review of the revised
designs):

| the ruling | what follows |
|---|---|
| Database recovery "accepted in principle, one correction required": no unauthorized write while the fence comes down, and every identity that can write accounted for | `sips/accepted/SIP-0119-Deploy-Route.md` §3.5 and §4. **Made, and approved the same evening** |
| The prepared worker revision "accepted with a clarification": the ten seconds that are left are documented, and a superseded worker gets no Studio work and goes promptly | `docs/plans/2-11-worker-lifecycle-design.md` §2.2, §2.5 and §2.7. **Made, and approved the same evening** |
| The protected commissioning set "approved at design level", with its tests and the live sweep kept as acceptance requirements, in the order already set | `docs/plans/2-11-held-out-evaluation-design.md` §5 |
| Official releases from a separate repository the owner controls. Publishing stays the owner's alone, after graduation too | `docs/plans/2-11-change-control-design.md` §2.7 |
| Merging and publishing stay separate decisions | That design's §2.8 and row 12. **Approved the same evening, as a design only:** built, tested and off until the owner's grant at graduation |
| The full deployment of #3642's fix | Done the same day, with the readings on #3642 |
| The removal of the eight stored held-out plays' content | Done the same day in the deploy's database (the held-out design's §7). A copy of that database from before was found on the box on 2026-12-23, and was deleted on 2026-12-25 with the owner's word (#3775) |
| The read-only mount of the Campaign logs, with its conditions | #3536. Its pull request goes to an independent review before it merges |

- **The approval that ended the gate** came that evening, on the final-review packet of #3664: "yes, approve the four
  design changes in #3664". The four are the recovery's release, the worker's last ten seconds, two corrections to the
  release design, and the crew's merges after graduation as a design only.
- **The deploy service's code also goes to an independent review before it merges** (the ruling of that afternoon).
- **"Proceed with the approved design groundwork."** Items 1 and 2 may be built, in the plan's order.
- **"Repository and host settings still require my explicit authorization."** Each one is asked for when it is reached.

**Where item 1's two designs meet** (revision 9). The deploy service signs a decision: the revision, its record, its
verification and a number that only rises (the deploy route's §3.9). The worker's launcher follows that and nothing
else (the worker's design, §2.2). Revision 7 had the worker read `GET /health/deploy`, which anyone on the network path
could have answered. That read stays, for people and for the operator's client. The worker keeps its one scope,
`workers:serve`. **Since 2026-12-24 nothing in 2.11 reads the signed decision:** the launcher's part that would is one of
those that left (R5.65).

**What the outside review found** (2026-12-21; each finding and its answer are in the packet on #3531):

| item | verdict | what changed in the designs |
|---|---|---|
| 1, deploy | Changes requested | A restore needs the owner's authorization each time. Nothing may be writing before a rollback begins. Images are kept by id. What decides a verification sits outside the candidate. A hung or interrupted deploy reads overdue. A rehearsal is authorized and isolated |
| 1, worker | Changes requested | The signed decision above. An older revision only on a rollback's own decision. A launcher no deploy replaces, which puts the last worker back when a new one fails. A deploy read before its verification is read again. Studio work is refused while the revisions differ |
| 2 | Approve with changes | Only an evaluation bound to the Campaign's accepted increment counts. The plays that count are capped. The purge stays the owner's. Exercise C needs a new set by an independent author. The separation is shown on eight named places |
| 3 | Changes requested | §7.1 |

**Two lines of the adopted plan changed with the approval** (`docs/plans/2-11-0-plan.md` §5): a rollback that restores a
backup needs a fresh approval, and the evidence purge stays the owner's.

### 7.1 Item 3: who may change this repository, and what checks them

**The design is `docs/plans/2-11-change-control-design.md`** (revision 9). It replaces the table that stood here, which
leaned on a fork, a code-owners file and a setting that lets workflows open pull requests. In short:

| what | recommended |
|---|---|
| Identities | One for each lane, those the crew has, and the owner's account used by the owner alone |
| What decides | One required check from its own App, on the exact commit: who wrote it, who pushed it, which paths, and which reviews. It can't merge, and its code, policy and key are where only the owner can write |
| A crew pull request | The reviewing identity's approval and the owner's, on the exact commit |
| A lane's pull request | The lane's to merge under its own identity until the handover, and the owner's approval on a protected path (ruled, 2026-12-21) |
| Who may update main | The owner, and the lanes until the handover. No App of the operator's, no vendor's App and no workflow |
| Who may tag and publish a release | **The owner alone.** Tags by a ruleset, and official releases from a repository only the owner can write to, because GitHub can't keep a release from an identity that can push a branch. **Ruled by the owner, 2026-12-22** |
| Workflows opening pull requests | Off, as it is. #3526 is met by an issue and the crew's own identity |
| Before anything changes here | The permissions and the refusals are shown on a scratch repository |

- **It is read live at rung 1:** a push after the review is shown to void it, and the implementing identity is
  shown unable to merge. Nobody probes it here before then.

### 7.2 Item 4, approved 2026-12-21: the scorecard's bounds

Each is set from §5's baseline, or it is named as having none.

| measure | recommended bound | from |
|---|---|---|
| Supervision latency: a submission to its ruling | Nine in ten inside 5 minutes, and none overdue | Nine in ten inside 104 to 172 seconds in the record; overdue 5 times in 323 rulings |
| Hours of the box per accepted increment | No more than twice the successful baseline for the product's kind: 1.1 hours, played or web (web was 1.3 until 2026-12-25, below) | 0.55 and 0.54 hours in the record |
| A play | Nine in ten inside 2 minutes | Nine in ten inside 98 seconds |
| Review latency on an engineering change | **No bound yet.** Read on rungs 1 to 3, and set at the 2.11.0 floor | No such review has happened |
| Model consumption per accepted outcome | **No bound yet.** Read in exercise A, once a Campaign's total is served (#3536) | Not in the registry. (It is: §5's model use, read 2026-12-21, after this was approved) |
| The crew's spending | The owner's ceiling, read by the owner | The plan |

**Revision 13 corrects the base of one bound, and the owner ruled the bound on 2026-12-25.** The web figure counted the
scripted Campaigns. Without them it is 0.54 hours and not 0.67, so the rule as approved, twice the baseline, gives **1.1
hours for a web product too**. Ruled: 1.1 for both kinds, read as the hours in which a run was going, because that
is what the box spends and a wait has its own bound. A Campaign's own digest gives them for each increment (`GET
/api/v1/campaigns/{id}/package`, "Per increment"), so no exercise's record needs a query of its own. Exercise B
is the first to be read against it.

### 7.3 Item 5, approved 2026-12-21: the exercises' scopes

| exercise | recommended scope | why |
|---|---|---|
| A | One Campaign of one increment on the certification's product, launched, supervised and closed by the crew, with a lane watching and not acting | The crew has never supervised a Campaign of a played product (row 5) |
| B | **A web product,** with an approved suite pinned, 8 to 12 hours, at least two accepted increments | The record's one unattended Campaign of that length was a web product's. A web product's independent evaluation exists today, so B doesn't wait for the reviewer's play |
| C | The certification's third attempt, on the played product, after the reviewer's play is read live | The plan's D2 |
| D | A deficiency the crew finds in the evidence of A, B or C | The plan |

**Promoted to blockers of B, if B is ruled a web product's:**
- **#2997:** a second Campaign on a product knows none of the pages an earlier Campaign added. Every web product
  in the registry has had earlier Campaigns, so B is that case.
- **#2782:** a page hidden by a stylesheet reads as rendered. It makes an independent verification read wrong in
  the direction that credits work that isn't there.

**Since revision 5, both are closed** (2026-12-12): #2997 by #3591, shown live by the two-Campaign demonstration
recorded in #3614, and #2782 by #3592. B's pre-registration reads each on the revision it runs on.

**Revision 13: the first reason given for B doesn't hold.** The Campaign of that length was scripted (§5). The Spark
lane still recommends the scope as approved: a real squad's longest success was a web product's too, and the second
reason stands. Two things follow for B's pre-registration:
- **Its goal set has to fill the window.** A Campaign ends when it meets its target or finishes its backlog. At about
  half an hour for each accepted increment, eight hours takes about 15 of them and twelve about 22. The largest goal set
  of a registered web product has 10 items. B's first draft asks for about 20
  (`verification-sets/2-11-exercise-b-preregistration.md` §2), and the lanes prepare them.
- **B's pass line and the scorecard's bound ask for different things.** B passes with two accepted increments. Inside
  §7.2's bound of 1.1 hours, eight hours needs eight.

**C's first draft** is `verification-sets/2-11-exercise-c-preregistration.md`, written on 2026-12-23. What it needs from
people takes longest to prepare: two goal sets, a held-out set for each by somebody who is no lane, and three play
windows. The live acceptance of the held-out plays comes before C is registered. Its steps are
`verification-sets/2-11-held-out-acceptance-preregistration.md`, of the same day, in two sittings. The owner makes two
accounts for it and names who reviews.

**D's first draft** is `verification-sets/2-11-exercise-d-preregistration.md`, written on the same day. One of its choices
has to be made before exercise A starts: the lanes file every fault the day they find it, so D would have little left to
find. It proposes that a lane lists, and doesn't file, what it finds in the evidence of A, B and C (its §3).

**The final demonstration's first draft** is `verification-sets/2-11-final-demonstration-preregistration.md`, of the same
day. It is exercise A's counted Campaign again, on the revision that is handed over, with nothing prepared by a lane.

### 7.4 Item 6, the SquadOps half: what the commissioning asks of the box and of a supervisor

**What costs money, and what doesn't.**
- **The squad runs on the box's own model.** A Campaign spends no provider's money. Its limit is the box's hours.
- **The crew's supervision is what is metered.** The owner's ceiling is held in the operator's repository, and
  the crew's consumption for each ruling and each hour supervised is in that side's records. This side holds
  neither.
- **The lanes' own sessions** run under the owner's account, and the owner reads them.

**The counts the crew's cost is multiplied by,** each from the deploy's own record since 2026-10-24:

| exercise | hours of the box | rulings by the supervisor | from |
|---|---|---|---|
| A: one Campaign, one increment, a played product | About 1 | 2 to 5 | 30 successful Campaigns of a played product: 0.7 hours and 1.8 rulings each, 4 at most. The three successful rehearsal Campaigns: 0.7 to 1.7 hours, 3 or 4 rulings |
| B: a web product, 8 to 12 hours | 8 to 12, by its scope | 15 to 22 | Successful web Campaigns were ruled on 1.85 times an hour. Until revision 13 this counted the scripted Campaigns too, and read 13 to 20 |
| C: the certification's third attempt | No baseline | No baseline | The one certification Campaign in the record was aborted at 2.6 hours. C's pre-registration states its window |
| D: a framework change | No Campaign. One rehearsal and one deploy by the route | None | The route doesn't exist yet, so neither has been timed |
| The final demonstration | As A | As A | |

- **If each passes the first time:** about 10 to 14 hours of Campaigns and 19 to 32 rulings for A, B and the
  demonstration, with C's on top.
- **A failed attempt is run again** (the plan's §9), and each repeat costs its row again. In the record, 29 of 64
  Campaigns of a played product were aborted, and they took 18.5 of the 45.9 hours in which a run was going.
- **An escalation costs more than a ruling.** The record holds 34 in 177 Campaigns, none in a successful
  Campaign of a played product.

**Recommended:**
1. **The gate takes the measurable figure below as exercise A's estimate,** against the owner's ceiling (both
   halves, revision 6). The records of the crew's 16 Campaigns don't give an estimate for A: none resembles it.
2. **A is the measurement.** Its consumption for each ruling and each hour supervised is read before B is
   pre-registered, and B's and C's cost is this table multiplied by it.
3. **If that doesn't fit the ceiling, the smallest remediation is B at 8 hours and not 12.** No exercise is
   dropped and no bar is lowered.

**The operator's half** (its two comments on #3531, 2026-12-20):
- **Measurable today, from the operator's records:** 39 bounded review jobs across its 16 Campaigns, 26 and 13 by
  its two reviewing roles, 36 of them with their observed usage kept. Retained reservations total $17.59. That is
  accounting, not a provider's bill, and a job left ambiguous is never refunded.
- **What the 16 Campaigns were:** all closed, 13 aborted, 2 exhausted and 1 failed, over 30 cycles with 21
  accepted outcome verdicts. None is a representative cadence, and none was of a played product.
- **Not measurable today:** provider-billed cost reconciled to the work; a complete cost per turn, local
  inference included; active against waiting time; cost per accepted outcome.
- **Per ruling** (its second comment, 2026-12-20): 35 gate jobs, 22 decisions and 13 independent reviews,
  retained $15.37, which is $1.18 for each of the 13 applied rulings. A clean ruling is a decision and a review,
  one call each: $1.1264 reserved. The difference is decisions abandoned. Nine proposal versions were never
  ruled: six aborted at the gate's deadline, one stale objective aborted by the owner, and two aborted after their
  revisions ran out.
- **Per hour supervised:** $0.55 retained over 31.89 hours. It is descriptive only, because a Campaign's last
  update can include later touches.

**The crew's estimate for exercise A,** on the counts above. It assumes each ruling is a decision and a review,
one closing analysis and no intervention. **Its dollars are too low** (the operator's side, on PR #3701, 2026-12-24).
They used a price that rose on 2026-11-21. A's first attempt reserves at most $5.63 to $12.39 today, and less once the new
price is entered. The other rows haven't been counted again:

| | rulings | hours supervised | reserved, clean | with the old overhead repeated |
|---|---|---|---|---|
| A's first attempt | 2 to 5 | 0.7, up to 1.7 | $2.82 to $6.20 | $2.92 to $6.47 |
| with one full rerun | 4 to 10 | 1.4 to 3.4 | $5.63 to $12.39 | $5.84 to $12.93 |

- **The rerun row is one repeat, not a forecast:** the sample gives A no failure probability.
- **Both halves recommend** that the gate take the measurable figure as A's estimate against the owner's
  ceiling, and that A be the observation window. None of these figures is a provider's bill: that reading stays
  the owner's.

## 8. What the assessment has found

- **Eighteen of twenty-five operations need a lane today.** Fifteen are at the foundation stage: the crew does no
  part of them.
- **The largest three are whole operations with no interface at all:** deploying (rows 13 and 18), an independent
  evaluation of a played product (row 10, until #3648), and recovery (rows 14 and 20).
- **The crew has never supervised a Campaign of a played product.** Its 16 Campaigns were of web products, in
  2026-10 and 2026-11.
- **No Campaign of a real squad has succeeded at exercise B's length** (§5). The longest success is 5.4 hours, on a web
  product. The one that did reach it was scripted.
- **No new grant is needed for isolation** (corrected on 2026-12-25, when #3541's design was approved). This list had
  said that a client of the crew's has to hold `box:operate` (row 22).
- **Held-out material rests in two places it shouldn't:** a lane-readable directory on the box, and a copy on the
  worker's host. A third is gone: a copy of the deploy's database from 2026-12-16, which a restore rehearsal had left in a
  Docker volume, was deleted on 2026-12-25 with the owner's word (#3775). The eight stored play requests were emptied in
  the deploy's database on 2026-12-22.
- **Another account on the box could read two things it shouldn't,** both found on 2026-12-23: what a play makes a web
  application save (#3757), and the secrets that a deploy or a release gives to programs as arguments (#3770). Both
  fixes are deployed and shown there since 2026-12-24. Credentials were replaced right after it, those that open what
  only the reviewer may read among them. Both come before the first held-out set is registered.
- **The worker has never run across a reboot of its host, and its service definition isn't loaded.** Corrected on
  2026-12-24: it had been loaded once, at the login of 2026-11-16, and started the worker by itself. The definition is
  removed (SIP-0117 R5.65).
- **The 2.10 rehearsal's stored rounds show the last analysis reading the play before it** (#3557). It bears on
  the plan's §2: two of the repair fixes assume the repeat was real. Traced and fixed since: a refused play
  repair's own play is stored and shown to the next analysis (#3561, 2026-12-12).
- **One of the crew's clients holds a role it no longer needs** (row 21, #2760). Removing it is the owner's act in
  the realm.
- **Eight gaps had no issue and now do:** #3545 to #3549, #3552, #3554 and #3557. Revision 6 adds three: the
  artifact vault's backup (#3627, rows 14 and 18), Node 20 outside the evaluator (#3631, row 25) and the reclaim's
  cap on the build cache (#3634, row 22).
- **Where revision 7 recommends those three go** (the gate places them, with its item 5):
  - **#3627, the vault's backup:** with the deploy route's build (step 6). A backup the nightly timer takes is a
    host schedule, so it waits for the owner's outside review, and no exercise depends on it.
  - **#3631, Node 20 outside the evaluator:** the console's build moves to the evaluator's Node 24 (#3638). The
    dev, qa and sandbox images' Node is what a product's build check runs on, so moving it is a change to the
    measured environment: before exercise B's pre-registration, with a replay on stored rounds of a web
    product. B is the first exercise on a web product. **Done since:** the images and CI's two jobs are on
    the same Node, and the replay is on #3631. It reaches the measured environment with a deployment, which
    comes before that pre-registration.
  - **#3634, the reclaim's cap:** fixed in #3636, merged on 2026-12-22 after the owner's outside review.
- **The operator's half calls no row done from its side.** Row 6's served surfaces work through its evidence
  client. The six writes its read-only limits forbade are first proved in the exercises.

## 9. Where the two halves disagree

The gate lists every disagreement between the halves (the plan's §8). Read on 2026-12-20:

| row | the operator's side | this side | state |
|---|---|---|---|
| 3 | The comment first read the deploy record as served | No route serves it. #3593 and #3594 added fields to the record; its route is #3532's | **Resolved:** the comment was corrected on 2026-12-20 |
| 4 | No operator role can read `/health/host` | The route needs no scope | **Not a disagreement:** the gap is a command on the operator's side (row 4) |
| 25 | First read as nine workflows with no dependency refresh | This repository holds eight workflow files, `deps-refresh.yml` among them | **Resolved:** the nine are this repository's registered workflows, with the refresh among them, and the comment was corrected on 2026-12-20 |
| Item 6 | The measurable figure is A's estimate, and A is the window | The same | **Agreed** |
| §5 | 13 rulings, half inside 133 s, the slowest 44 min | The same, from the deploy's control log | **Agreed** |
| §7.4 | 16 Campaigns in its store | 16 created by its control client | **Agreed** |

**Read the same by both, with nothing to reconcile:** rows 6, 17 and 21.
