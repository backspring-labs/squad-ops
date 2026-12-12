# 2.11 commissioning matrix: the gap assessment

**Status: DRAFT, revision 5, 2026-12-11. SquadOps's half, with the worker's host read.** The operator's half joins
it before the gate. Nothing here is decided: the gate (§7) is the owner's.

- **Revision 2** adds the MacBook lane's readings of rows 4, 8, 10, 14 and 20, the operator-repository lane's
  reading of its code for rows 7, 21 and 22, the two designs' paths, the held-out sweep, and the lanes' draft
  recommendations for the gate's items 3 to 5.

- **Revision 3** adds the SquadOps half of the gate's item 6 (§7.4), and the row counts of the two designs after
  the operator-repository lane read them from the crew's side.

- **Revision 5** (2026-12-11) adds the disk floor to row 22, from #3581: what reads it, and the lanes'
  recommendation that a launch isn't refused under it.

- **Revision 4** adds what #2760 found about the crew's clients, read by the operator-repository lane from its
  code on 2026-12-10: one role to remove (row 21) and where the clients' definitions and keys are kept (row 14).
  It also adds one repository setting to the gate's item 3 (§7.1), for #3526.

- **What it is:** the 2.11 plan's first deliverable (`docs/plans/2-11-0-plan.md` §1; #3531). One row per operation
  an operator's crew must run without a lane, with what serves it today, what is missing, and what is read to call
  the gap closed.
- **What it is read from:** the code at `186ff247` (main on 2026-12-10), the deploy `dep_cd58001cb7ef` (the tag
  `v2.10.0`), and that deploy's own records.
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

**Two rules, from the plan:**
- **Every routine operation that needs a lane today has a tested replacement before graduation.**
- **An issue number or an owner's name doesn't close a row.** Its reading does.

**What a live reading here doesn't show.** The supervisor account on the deploy is not the crew's own client. The
crew reaches SquadOps through its own broker and three key-signed clients, and the reading "under the identity that
will use it" is the operator-repository lane's, taken on its side. Rows where that reading is still owed say so.

## 2. The rows at a glance

| # | operation | repository | needs a lane today | blocks | issue | stage today |
|---|---|---|---|---|---|---|
| 1 | Discover Projects and accepted baselines | the operator's | No | B, if its product isn't the one registered | none | independent |
| 2 | Draft and validate a Campaign definition | SquadOps | No | No, unless A finds the two checks disagree | #3549 | independent |
| 3 | Check the deployed revisions | SquadOps | **Yes**, for the deploy record | Graduation | #3532 | foundation |
| 4 | Check model, worker and environment availability | SquadOps | **Yes**, for the worker's window | C | #3533 | guided |
| 5 | Create and launch an approved Campaign | SquadOps | No | A | #3525 | independent |
| 6 | Monitor cycles, tasks, gates and evidence | SquadOps | **Yes**, for a play's state and every log | Graduation; C first | #3536 | guided |
| 7 | Approve, return or reject a proposal | none | No | No | none | independent |
| 8 | Handle retries, repairs and recoverable failures | SquadOps | **Yes**, for the tool's own failures | C | #3536, #3533 | guided |
| 9 | Pause, resume and abort | none | No | No | none | independent |
| 10 | Run an independent outcome evaluation | SquadOps | **Yes**, whole | C | #3534, #3535 | foundation |
| 11 | Closing report and contribution request | the operator's | No, for the report | A, for the report | #3137 | guided |
| 12 | Turn a recurring failure into an engineering issue | the operator's | **Yes**: the findings are a lane's | D | #3536 | foundation |
| 13 | Deploy an approved change and verify it | SquadOps | **Yes**, whole | Graduation | #3532 | foundation |
| 14 | Recover from a process, host or connection failure | SquadOps | **Yes** | Graduation | #3545, #3533 | foundation |
| 15 | Create and prioritize engineering issues | SquadOps | **Yes**: the rules are a lane's | D | #3537 | foundation |
| 16 | SIP intake, amendment and ledger upkeep | SquadOps | **Yes**: the rules, and the maintainer flag | Rung 4 | #3537 | foundation |
| 17 | Branch, pull request, independent review, merge | SquadOps | **Yes**: nothing requires a review | Rung 1 | #3538 | foundation |
| 18 | Deploy and roll back | SquadOps | Row 13 | Graduation | #3532 | foundation |
| 19 | Prepare, tag, package and publish a release | SquadOps | **Yes**, for the half that needs the box | Graduation | #3547, #3537 | foundation |
| 20 | Recover the worker and the inference engine | SquadOps | **Yes** | Graduation | #3533, #3545 | foundation |
| 21 | Credential expiry and reconciliation | SquadOps | **Yes** | Graduation | #3546, #2760 | foundation |
| 22 | Budget and resource enforcement | SquadOps | **Yes**: a counted window is a habit | C | #3541, #3530 | foundation |
| 23 | Campaign evidence access | SquadOps | **Yes** | Graduation; C first | #3536 | foundation |
| 24 | Durable recovery of the crew's context | the operator's | Not yet shown | B | none on this side | guided |
| 25 | Dependency maintenance | SquadOps | **Yes** | Graduation | #3526, #3548 | foundation |

**Counted on 2026-12-10:** 5 rows are at the independent stage, 5 are guided and 15 are at foundation. 18 of the 25
need a lane today for at least part of the operation.

## 3. Operating SquadOps: rows 1 to 14

### Row 1. Discover registered Projects and accepted baselines

| | |
|---|---|
| Interface | `GET /api/v1/projects` (`api/routes/cycles/projects.py:70`), a Project (`:522`), its inherited baseline (`:242`); a Campaign's accepted commit on `GET /api/v1/campaigns/{id}` (`api/routes/campaigns/campaigns.py:545`) |
| Repository | The operator's: the routes exist and it doesn't call them |
| Identity | `cycles:read` and `campaigns:read`, both held by `campaign-supervisor` and `campaign-triage` |
| Needs a lane today | No |
| Live reading | 200 on the list: 17 Projects, 8 with a development baseline commit. The baseline route answered 200 for 6 and 404 for 11, each 404 the standard error body |
| Remediation | None on this side. The crew reads the registry and stops keeping its own list of one product |
| Closed when | Exercise B's definition is drafted from a Project the crew found through the route |
| Blocks | B, if its product isn't the one the crew has registered locally |
| Accountable | The crew |
| Stage | Independent |

### Row 2. Draft and validate a Campaign definition

| | |
|---|---|
| Interface | `POST /api/v1/campaigns` (`campaigns.py:406`) creates a draft that runs only when started (`:563`). No route or flag validates a definition and stores nothing |
| Repository | SquadOps |
| Identity | `campaigns:manage`, held by `campaign-supervisor` |
| Needs a lane today | No. The crew validates on its own side, which is a second implementation of this side's rules |
| Live reading | Not taken: a create is a write, and no Campaign is made for a reading. 56 Campaigns have been created under the role since 2026-10-24, by the control log |
| Remediation | #3549: a validate-only form of the create route, or exercise A's showing that the two checks agree |
| Closed when | Exercise A's record lists each definition the crew validated and the API's answer to the same definition, with no disagreement |
| Blocks | No, unless A finds one |
| Accountable | The Spark lane, if it is built |
| Stage | Independent |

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

### Row 4. Check model, worker and environment availability

| | |
|---|---|
| Interface | `GET /api/v1/models` and `/models/pulled` (`api/routes/cycles/models.py:42`, `:84`); `GET /health/host` (`platform_health.py:68`); `GET /api/v1/workers` (`api/routes/worker_readings.py:90`); `GET /api/v1/box/lease` (`api/routes/box.py:49`) |
| Repository | SquadOps |
| Identity | `cycles:read`, `workers:read`, `campaigns:read`: all held by `campaign-supervisor` and `campaign-triage` |
| Needs a lane today | **Yes, for one thing:** the hours a worker will accept work are two settings in a file on the worker's host. Only the owner sets them, the worker reads them once at its start, and its registration sends the runtime its platform, tool versions and operations and no window. So `GET /api/v1/workers` can't show it (the MacBook lane's reading, 2026-12-10) |
| Live reading | 200 on each: 11 models in the registry, 2 pulled; the host's verdicts for disk, memory and board temperature; one worker, `health: offline` beside `reported_status: online`, last heartbeat 2026-12-09 (stopped at the cut, as recorded). The reading's fields include what the worker holds and its recent refusals. The crew reads `/health/host` only (the operator-repository lane, 2026-12-10) |
| Remediation | #3533: the worker's lifecycle, which includes its window being readable through the worker's reading. The worker already reports the place it holds as a fact beside its tool versions, and the window can be carried the same way. The crew reads the models and the workers before it launches |
| Closed when | Before exercise C's first launch, the crew's record shows the worker's window and health read through the API, with no message to a lane |
| Blocks | C |
| Accountable | The MacBook lane (the worker); the crew (its reads) |
| Stage | Guided |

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

### Row 8. Handle retries, repairs and recoverable failures

| | |
|---|---|
| Interface | The Campaign's own rules (SIP-0109 §10). A failed play's outcome, reason and script errors are artifacts of its cycle (SIP-0117 R5.52) |
| Repository | SquadOps |
| Identity | `cycles:read` |
| Needs a lane today | **Yes, for the tool's own failures.** A play that never started, a lost tool connection and a crash are in the worker's log on its host, and nowhere the runtime serves |
| Live reading | The deploy's records since 2026-11-28: 316 plays settled, half inside 83 seconds and nine in ten inside 98. **What only the worker's host log holds, 2026-11-27 to 2026-12-08** (the MacBook lane's reading): 504 lines of the identity provider not answering, between 2026-11-30 and 2026-12-06, cause unread (#3554); 78 session calls that got no answer, 52 of them heartbeats; one start-up reset refused because the tool had replaced itself with a newer version; one play stopped by a cancel; no crash |
| Remediation | #3536 for the read; #3533 for the worker reporting its own failures in its reading |
| Closed when | A fault injected into the tool during a guided run is named by the crew from the API alone |
| Blocks | C |
| Accountable | The MacBook lane (the worker's reporting); the Spark lane (the read) |
| Stage | Guided |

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

### Row 13. Deploy an approved framework change and verify it

| | |
|---|---|
| Interface | `scripts/dev/ops/rebuild_and_deploy.sh` and `scripts/dev/verify_loaded.py`, from a shell on the deploy's box. No route and no CLI command deploys. No framework rollback is documented |
| Repository | SquadOps |
| Identity | None exists for it |
| Needs a lane today | **Yes, whole** |
| Live reading | 317 deploy records, each written by a script run from a shell on the box (the record names the script) |
| Remediation | #3532, to the plan's §6 requirements. The design is `sips/proposed/SIP-Deploy-Route.md` |
| Closed when | The plan's §6 demonstration: a deploy of an approved revision, a failed deploy, a rollback and a recovery, each by the crew's own route and each on the durable record |
| Blocks | Graduation |
| Accountable | The Spark lane; the owner (the design, and each deploy's authorization) |
| Stage | Foundation |

### Row 14. Recover from a process, host or connection failure

| | |
|---|---|
| Interface | The runbooks under `docs/ops/`: seven documents, none covering a host reboot. The worker is started by hand from a script that isn't in the repository |
| Repository | SquadOps |
| Identity | A shell on the host, today |
| Needs a lane today | **Yes.** After a reboot of the deploy's box, a privileged step for the GPU's device file has been needed, and it is the owner's to run. What else returns by itself is in a lane's notes |
| Live reading | Not taken on the box: a reboot isn't made for a reading. #3545 asks for one planned reboot followed from the runbook alone. **The worker's host** (the MacBook lane's reading): it last booted on 2026-11-16, and the worker has never run across a reboot there. A reboot holds at the disk's unlock until the owner logs in. **The crew's clients in the identity provider** (#2760): the four realm exports hold none of them, so a realm rebuilt from the exports has none. Their ids, roles and settings are in the operator's repository's provisioning script. Their signing keys are on the crew's box only, with no copy off it. A rebuilt realm gets the clients back by running that provisioning again with the same keys. If the box is lost, new keys are made and the clients registered again, and nothing outside the box depends on the old ones |
| Remediation | #3545 (the runbook, read live once); #3533 (the worker under its service definition) |
| Closed when | A planned reboot of each host is followed from the runbook by the crew, with the owner's step escalated and nothing else needing a person |
| Blocks | Graduation, except what is a person's by name |
| Accountable | The Spark lane (the box); the MacBook lane (the worker's host); the owner (the privileged step) |
| Stage | Foundation |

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

### Row 17. Branch, pull request, independent review and merge

| | |
|---|---|
| Interface | The required checks and `scripts/dev/safe_merge.sh`. Main's protection (read 2026-12-10): five required checks, no required approving review, an approval kept after a later push, nobody restricted from merging, admins included. No code-owners file |
| Repository | SquadOps |
| Identity | The crew has separate implementing and reviewing identities. The lanes share one account, so no review of theirs is recorded at all |
| Needs a lane today | **Yes:** nothing requires a review, and an implementing identity with write access could merge a green pull request |
| Live reading | The protection, read through the API. The crew's identities' access to this repository isn't probed: it is read from the repository's settings at the gate |
| Remediation | #3538: a review by an identity that didn't write the change, bound to the exact commit, and who may merge. The settings are the owner's |
| Closed when | Rung 1 merges with a recorded review by the reviewing identity on the merged commit, and a push after the review is shown to void it |
| Blocks | Rung 1 |
| Accountable | The owner (the settings); the Spark lane (what the checks read) |
| Stage | Foundation |

### Row 18. Deploy and roll back

Row 13, read as an engineering operation: rung 4 and exercise D deploy their own change through the same route. One
remediation, #3532.

### Row 19. Prepare, tag, package and publish a release

| | |
|---|---|
| Interface | `CLAUDE.md`'s eight steps. From any clone: the bump, the markers, the changelog, the SIP sweep, the tag. A pushed tag publishes the Release (`.github/workflows/release.yml`). On the deploy's box only: the two captures, the package, the records and their scans, the evidence purge, the housekeeping |
| Repository | SquadOps |
| Identity | Write access for the tag. The purge is `scenarios:approve` (admin). The scans read the deploy's secret values and the held-out suites |
| Needs a lane today | **Yes,** for every step that needs the box, and for the procedure itself, which is written in one tool's file |
| Live reading | The 2.10.0 cut, 2026-12-08: all eight steps run by a lane from a shell on the box |
| Remediation | #3547 (the half that needs the box); #3537 (the procedure as a runbook). The scan and the purge move under the reviewing identity with #3534 |
| Closed when | The crew prepares a 2.11.x candidate with its captures, package and records, and the owner authorizes its publication |
| Blocks | Graduation |
| Accountable | The Spark lane; the owner (publication) |
| Stage | Foundation |

### Row 20. Recover the worker and the inference engine

| | |
|---|---|
| Interface | `scripts/dev/ops/engine_switch.py`, from a shell on the box. No route restarts a worker or an engine |
| Repository | SquadOps |
| Identity | A shell on the host, today |
| Needs a lane today | **Yes** |
| Live reading | The worker stopped at the 2.10.0 cut and has stayed stopped: `health: offline` on 2026-12-10. **On its host** (the MacBook lane's reading): the service definition is installed and not loaded, and its settings are an older copy with no window. A play under a locked screen has not been tried since the idle lock was turned off on 2026-11-19. While a person uses the machine a play is refused, by design, and the refusal reaches the runtime. **A worker that stops tells the runtime nothing,** so a deliberate stop reads the same as a crash or a lost connection |
| Remediation | #3533 for the worker. #3545 for the engine after a reboot. Switching engines stays a privileged act, and the gate says whose |
| Closed when | The worker returns after its host's reboot, with the host locked and with a person using it, and takes a play, with no session of a lane's open |
| Blocks | Graduation |
| Accountable | The MacBook lane (the worker); the Spark lane (the engine) |
| Stage | Foundation |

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

### Row 22. Budget and resource enforcement

| | |
|---|---|
| Interface | A Campaign's limits, required in its definition. The box lease: read (`box.py:49`), take (`:64`), release (`:86`) |
| Repository | SquadOps |
| Identity | Reading the lease is `campaigns:read`. Taking it is `box:operate`, which admin alone holds (`auth/models.py`: "grantable to a dedicated operator role") |
| Needs a lane today | **Yes.** A busy engine still counts as quiet (SIP-0109 §24cu), so nothing keeps another client off the engine while a counted Campaign runs. The window has been kept by a lane asking |
| Live reading | 200 on the lease's reading as the supervisor. Taking it isn't probed |
| Remediation | #3541 (isolation enforced), #3530 (two runbooks say something enforces it). **Found here:** the crew's roles hold no scope that takes the lease, so "the lease is the interface both will use" needs a role granted `box:operate`, which is the owner's to grant. The operator-repository lane proposes a new client for it, apart from its three. The crew's side has its own part under this row too: its admission and transition checks |
| The disk floor (#3581) | 150 GB free. `squadops doctor local-spark --check disk` fails under it and names what holds the space, and `/health/host` reports it. **Recommended: reported, not refused.** A launch under the floor goes ahead. The floor is a margin a Campaign's own writes don't cross, and what restores it (removing a model checkpoint) is the owner's, so a refusal would stop every Campaign on a decision no crew can make. The procedure is `docs/ops/host_disk.md` |
| Closed when | During exercise C, a request to the engine from a client outside the counted Campaign is refused or held, and the record shows it |
| Blocks | C |
| Accountable | The Spark lane; the owner (the grant) |
| Stage | Foundation |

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

### Row 25. Dependency maintenance

| | |
|---|---|
| Interface | `.github/workflows/deps-refresh.yml` pushes a branch each week and opens no pull request. `scripts/dev/audit_dependencies.sh` audits the Python locks and the evaluator's npm lock |
| Repository | SquadOps |
| Identity | Write access, to open and merge the refresh |
| Needs a lane today | **Yes.** The refresh is taken when a lane remembers. The evaluator's lock is never refreshed. Nobody is named as the audit's reader |
| Live reading | The refresh of 2026-12-07 is open as a pull request a lane opened by hand, green, unmerged: 32 pins. `requirements/audit-ignore.txt` accepts no advisory |
| Remediation | #3526, #3548 |
| Closed when | The crew takes one weekly refresh from its branch to a merged pull request |
| Blocks | Graduation |
| Accountable | The Spark lane (the workflow); the crew (taking it) |
| Stage | Foundation |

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

**Accepted increments, Campaigns started since 2026-10-24:**

| product kind | how it ended | Campaigns | proposals | accepted increments | hours running | hours per accepted increment | most accepted in one |
|---|---|---|---|---|---|---|---|
| played | success | 30 | 55 | 39 | 21.4 | 0.55 | 3 |
| played | aborted | 29 | 50 | 9 | 109.2 | 12.1 | 2 |
| played | failure | 5 | 14 | 1 | 10.4 | 10.4 | 1 |
| web | success | 8 | 42 | 38 | 25.5 | 0.67 | 10 |
| web | aborted | 23 | 44 | 17 | 74.5 | 4.4 | 6 |
| web | failure | 5 | 15 | 6 | 8.5 | 1.4 | 4 |

- **No Campaign of a played product has accepted more than 3 increments,** and the longest that ended in success
  ran 1.7 hours.
- **Exercise B asks for an unattended Campaign of 8 to 12 hours.** One Campaign in the record is that long and
  successful: a web product's, 10.9 hours and 6 accepted increments, with two pauses in it. The longest played
  Campaign, 9.1 hours, accepted 2 increments and was aborted. The gate's item 5 reads B's scope against this.
- **A successful played Campaign has cost about half an hour of the box per accepted increment.** One that doesn't
  succeed has cost twenty times that.

**A play:** 316 settled since 2026-11-28, half inside 83 seconds, nine in ten inside 98.

**What has no baseline, and why:**
- **Model consumption per accepted outcome.** The squad's token counts are in the observability service, not in
  the registry, and no route serves a Campaign's total. It is one of #3536's reads.
- **The crew's own spending.** It is read by the owner from the providers' records, as the plan says.
- **The crew's review latency on an engineering change.** No such review has happened. Rung 1 is the first
  reading.
- **Restart recovery.** Row 24.

## 6. What this revision doesn't hold yet

| owed | by |
|---|---|
| The operator's half of every row, with live readings under each role's own client | **The crew itself,** as the first step of its guided stage under the operator's own plan. That step waits for the owner's word on that side. A lane checks it and doesn't take the readings for it |
| The crew's ruling latency and its Campaigns' count from its own store, to set beside §5 | The same step |
| The commissioning's size and cost against the owner's ceiling | Both sides, once the exercises' scopes are ruled |

**No longer owed:** the model traces' baseline reading for held-out text (2026-12-11, the held-out design's §7: no
identifying string; the acceptance sweep reads them again); the worker's host (read by the MacBook lane, in rows 4, 8, 10, 14 and 20); the deploy route's
design (`sips/proposed/SIP-Deploy-Route.md`); the held-out design and the box's baseline sweep
(`docs/plans/2-11-held-out-evaluation-design.md`).

## 7. The gate

The gate is the owner's, and it is the only thing that ends the assessment. It brings six decisions, each with one
recommendation (the plan's §1).

| # | decision | where the recommendation is | ready |
|---|---|---|---|
| 1 | The deploy route, the rollback, trying a change outside production, the worker's lifecycle | `sips/proposed/SIP-Deploy-Route.md` §5, ten rows. The worker's lifecycle is #3533, the MacBook lane's | The route: yes. The worker's lifecycle: owed |
| 2 | Held-out custody and the reviewer's play | `docs/plans/2-11-held-out-evaluation-design.md` §6, twelve rows. Both designs took the operator-repository lane's reading from the crew's side on 2026-12-10 | Yes |
| 3 | The crew's identities on this repository, and main's protection | §7.1 below | A draft: the settings are the owner's |
| 4 | The scorecard's bounds | §7.2 below | A draft: three bounds have no baseline yet |
| 5 | Each exercise's scope, and the items promoted to blockers | §7.3 below | A draft |
| 6 | Size and cost against the owner's ceiling | §7.4 below, the SquadOps half | A draft: the cost is the crew's to add |

### 7.1 Item 3, drafted: who may review and who may merge

**Read on 2026-12-10:** main asks for five checks and no review, keeps an approval after a later push, and
restricts nobody from merging. The lanes work under the owner's account.

**Recommended:**

| setting | value | why |
|---|---|---|
| The crew's implementing identity | No write access. It works from a fork | An identity that can't push to the repository can't merge, whatever a check misses |
| The crew's reviewing identity | The least access under which its approval counts | A review by an identity that didn't write the change, on the record |
| A pull request from the crew | Needs that approval on its last commit, and a later push voids it | The review is bound to the exact commit |
| Who updates main | The owner's account alone, through the ladder and exercise D | The plan's D10: the owner approves each merge until graduation |
| The lanes' own pull requests | Unchanged until the handover: the owner's account merges on green | The lanes can't review each other on the record, and the plan doesn't ask them to |
| Changes to the checks, the workflows, the auth code and the deploy route | The owner's approval always, by a code-owners entry | These are what the other settings stand on |
| Workflows may open pull requests ("Allow GitHub Actions to create and approve pull requests") | On. Read off on 2026-12-10 | #3526: the weekly dependency refresh pushes a branch and waits for someone to open it, and 13 went unopened in three months. With the setting on, the workflow opens the pull request and starts CI on it. It gives a workflow no way to merge: main's checks and the rows above still hold |

- **It is read live at rung 1:** a push after the review is shown to void it, and the implementing identity is
  shown unable to merge. Nobody probes it before then.
- **Who may move a SIP's status** is the same decision: the maintainer flag enforces nothing (row 16).

### 7.2 Item 4, drafted: the scorecard's bounds

Each is set from §5's baseline, or it is named as having none.

| measure | recommended bound | from |
|---|---|---|
| Supervision latency: a submission to its ruling | Nine in ten inside 5 minutes, and none overdue | Nine in ten inside 104 to 172 seconds in the record; overdue 5 times in 323 rulings |
| Hours of the box per accepted increment | No more than twice the successful baseline for the product's kind: 1.1 hours played, 1.3 hours web | 0.55 and 0.67 hours in the record |
| A play | Nine in ten inside 2 minutes | Nine in ten inside 98 seconds |
| Review latency on an engineering change | **No bound yet.** Read on rungs 1 to 3, and set at the 2.11.0 floor | No such review has happened |
| Model consumption per accepted outcome | **No bound yet.** Read in exercise A, once a Campaign's total is served (#3536) | Not in the registry |
| The crew's spending | The owner's ceiling, read by the owner | The plan |

### 7.3 Item 5, drafted: the exercises' scopes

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
| B: a web product, 8 to 12 hours | 8 to 12, by its scope | 13 to 20 | Successful web Campaigns were ruled on 1.65 times an hour. The one Campaign of that length (10.9 hours, six accepted) took 8 rulings and two pauses |
| C: the certification's third attempt | No baseline | No baseline | The one certification Campaign in the record was aborted at 2.6 hours. C's pre-registration states its window |
| D: a framework change | No Campaign. One rehearsal and one deploy by the route | None | The route doesn't exist yet, so neither has been timed |
| The final demonstration | As A | As A | |

- **If each passes the first time:** about 10 to 14 hours of Campaigns and 17 to 30 rulings for A, B and the
  demonstration, with C's on top.
- **A failed attempt is run again** (the plan's §9), and each repeat costs its row again. In the record, 29 of 64
  Campaigns of a played product were aborted, and they took 109 of the 141 hours.
- **An escalation costs more than a ruling.** The record holds 34 in 177 Campaigns, none in a successful
  Campaign of a played product.

**Recommended:**
1. **The gate takes the crew's own estimate for exercise A,** from its records of the 16 Campaigns its control
   client created, against the owner's ceiling.
2. **A is the measurement.** Its consumption for each ruling and each hour supervised is read before B is
   pre-registered, and B's and C's cost is this table multiplied by it.
3. **If that doesn't fit the ceiling, the smallest remediation is B at 8 hours and not 12.** No exercise is
   dropped and no bar is lowered.

## 8. What the assessment has found

- **Eighteen of twenty-five operations need a lane today.** Fifteen are at the foundation stage: the crew does no
  part of them.
- **The largest three are whole operations with no interface at all:** deploying (rows 13 and 18), an independent
  evaluation of a played product (row 10), and recovery (rows 14 and 20).
- **The crew has never supervised a Campaign of a played product.** Its 16 Campaigns were of web products, in
  2026-10 and 2026-11.
- **Exercise B's length has one precedent in the record, on a web product, and none on a played one** (§5).
- **A new owner's grant is needed for isolation:** a client of the crew's holding `box:operate` (row 22).
- **Held-out material is in three places it shouldn't rest:** a lane-readable directory on the box, a copy on the
  worker's host, and three stored play requests.
- **The worker has never run across a reboot of its host, and its service definition isn't loaded.**
- **The 2.10 rehearsal's stored rounds show the last analysis reading the play before it** (#3557, not yet traced
  in the code). It bears on the plan's §2: two of the repair fixes assume the repeat was real.
- **One of the crew's clients holds a role it no longer needs** (row 21, #2760). Removing it is the owner's act in
  the realm.
- **Eight gaps had no issue and now do:** #3545 to #3549, #3552, #3554 and #3557.
