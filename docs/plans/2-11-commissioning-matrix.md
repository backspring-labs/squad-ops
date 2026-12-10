# 2.11 commissioning matrix: the gap assessment

**Status: DRAFT, revision 1, 2026-12-10. SquadOps's half.** The operator's half joins it before the gate. Nothing
here is decided: the gate (§5) is the owner's.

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
| Needs a lane today | **Yes, for one thing:** the hours a worker will accept work are a file on the worker's host, served to no one. A Campaign that needs a play outside them is refused, and the reason is read from the worker's log |
| Live reading | 200 on each: 11 models in the registry, 2 pulled; the host's verdicts for disk, memory and board temperature; one worker, `health: offline` beside `reported_status: online`, last heartbeat 2026-12-09 (stopped at the cut, as recorded). The reading's fields include what the worker holds and its recent refusals. The crew reads `/health/host` only (the operator-repository lane, 2026-12-10) |
| Remediation | #3533: the worker's lifecycle, which includes its window being readable through the worker's reading. The crew reads the models and the workers before it launches |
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
| Remediation | None |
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
| Live reading | The deploy's records since 2026-11-28: 316 plays settled, half inside 83 seconds and nine in ten inside 98. The MacBook lane's reading of what the worker's log holds beyond that is owed |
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
| Needs a lane today | **Yes, whole.** The held-out plays of a played product were run by a lane's hand on the worker's host, with a script that drives the tool directly. The suite files sit on the deploy's box where any shell reads them |
| Live reading | 200 on the suite list (7 suites, by name and digest only). 403 on an evaluation's evidence: "Missing required scopes: ['scenarios:approve']". So an implementing or supervising role can't read a stored suite's content through the API today. The files on disk are the open half |
| Remediation | #3534 (custody under a reviewing identity) and #3535 (the reviewer's held-out play). Both designs come to the gate |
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
| Remediation | #3532, to the plan's §6 requirements. Its design comes to the gate |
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
| Live reading | Not taken: a reboot isn't made for a reading. #3545 asks for one planned reboot followed from the runbook alone |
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
| Live reading | The worker stopped at the 2.10.0 cut and has stayed stopped: `health: offline` on 2026-12-10. The MacBook lane's reading of the worker's host is owed |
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
| Remediation | #3546: lifetimes, renewers, and what a client sees. #2760 for the least privilege of the crew's clients |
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
| Remediation | #3541 (isolation enforced), #3530 (two runbooks say something enforces it). **Found here:** the crew's roles hold no scope that takes the lease, so "the lease is the interface both will use" needs a role granted `box:operate`, which is the owner's to grant |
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
| The operator's half of every row, by role and interface | The operator-repository lane, from its own plan keyed to these numbers |
| Rows 4, 8, 14 and 20 as read on the worker's host, and what the worker's host logs hold | The MacBook lane |
| A sweep of the logs, artifacts and shared context an implementing identity can reach, for held-out content (row 10) | The Spark lane, with the custody design |
| The three designs: the deploy route, held-out custody, the reviewer's play | The Spark lane, each as its own document, brought with this matrix |
| The commissioning's size and cost against the owner's ceiling | Both sides, once the exercises' scopes are proposed |

## 7. The gate

The gate is the owner's, and it is the only thing that ends the assessment. It brings six decisions, each with one
recommendation (the plan's §1). This revision brings none of them: the matrix's two halves are joined first.

**What the assessment has found so far that the gate will read:**
- **Eighteen of twenty-five operations need a lane today.** Fifteen are at the foundation stage: the crew does no
  part of them.
- **The largest three are whole operations with no interface at all:** deploying (rows 13 and 18), an independent
  evaluation of a played product (row 10), and recovery (rows 14 and 20).
- **The crew has never supervised a Campaign of a played product.** Its 16 Campaigns were of web products, in
  2026-10 and 2026-11.
- **Exercise B's length has one precedent in the record, on a web product, and none on a played one** (§5).
- **A new owner's grant is needed for isolation:** a role of the crew's holding `box:operate` (row 22).
- **Five gaps had no issue and now do:** #3545 to #3549.
