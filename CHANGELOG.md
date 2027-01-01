# Changelog

All notable changes to SquadOps are recorded here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versions follow semver.

## [Unreleased]

### Fixed
- **A page declared to redirect is judged on the page it sends the reader to** (#3876). A route in the interface manifest
  may declare `redirects_to: <path>`. It is held when its page shows the root of the route it names and broken when it
  shows anything else, and the seeded view already redirects. Before this, an app whose home page redirected was judged
  broken. The authoring gate refuses a target that is undeclared, the route itself, another redirect or a path with a
  parameter, and anchors on the redirecting route. A manifest that doesn't use the field keeps its hash and its files.
- **A build whose page links to an address no route declares is no longer accepted** (#3935). Every page and component file a
  task or a repair writes has its links read against the run's declared routes, and the refusal names the file, the address
  as written and the declared routes.
  - A part of an address that is written out in the code can't fill a route's parameter: `/runs/latest` isn't `/runs/:id`.
  - An `<a href>` may also name a declared API endpoint, or a file that is present where the app serves files from.
  - An address built from data, another site, `mailto:` and a fragment alone aren't judged. A file that can't be read is
    reported as unread, never as passed.

### Security
- **The evaluator image's `ws` moves from 7.5.14 to 7.5.16 and from 8.23.1 to 8.23.4** (#3938, GHSA-rx28-c24h-x234,
  GHSA-w7p6-25gg-jppr, GHSA-25qv-j4h4-x525, GHSA-8862-65x6-997w). The evaluator's tag is now `-16`, so the next deploy
  builds the image. On one fixture page the page and route readings are the same under both versions.
- **The evaluator image's `minimatch` moves from 11.0.10 to 11.0.25** (#3928, GHSA-p9q2-3w37-w9wr). The evaluator's tag is
  now `-15`, so the next deploy builds the image. On one fixture tree the lint reads the same under both versions.

### Added
- **A builder can run a throwaway SquadOps on the deploy's host, and can't reach the real one from it** (#3913, SIP-0120
  phase 2; `docs/ops/engineering_sessions.md`). It is a small virtual machine for one builder at a time, twelve hours at most.
  **Nothing of it is installed by an update:** an administrator runs `scripts/dev/engineering_session/setup.sh`.
  - `scripts/dev/test_session.py` has the builder's six commands: `open`, `send`, `status`, `reset`, `hand-over` and `close`.
    A commit needn't be on GitHub to be tried.
  - `scripts/dev/prove_engineering_sessions.py` makes every attempt to reach the host, which has to fail, and ends a session in every
    way, after which nothing may be left. The workflow `engineering-session.yml` does the same on a hosted runner.
  - `scripts/dev/test_copy.py --again` goes on with the copy it made on the same machine, so a correction is tried without building
    everything again.
- **The memory watchdog ends an open engineering session before it stops the engine** (#3913, SIP-0120 §3.6).
- **The runtime records an engineering session, and keeps it apart from a Campaign that asks for the engine to itself** (#3913,
  SIP-0120 §3.6, SIP-0109 §24fx). A session is an operator's builder's throwaway virtual machine on the deploy's host. Nothing
  opens one until an administrator has installed the host's side.
  - The host's side says that one opens or closes at `/api/v1/box/engineering-session` and `…/close`. An open is refused while
    such a Campaign is live, a deploy holds the box or another session is open. A session ends 12 hours after it opens at most.
  - Such a Campaign waits in `launch_blocked` while a session is open, spends no attempt on it, and goes on by itself when it is
    over. An ordinary Campaign, a cycle and a deploy don't wait for one.
  - `squadops box lease show` prints the open session: who has it, since when and until when.
  - The realm has one role more, `engineering-host`, with a scope of its own, `box:engineering`, that no other role holds.
- **A pull request into `next` starts a complete, clean SquadOps on GitHub and runs one cycle on it** (#3912, SIP-0120 phase 1).
  Until now a change first ran in a real SquadOps when its whole batch was deployed.
  - `scripts/dev/test_copy.py` goes from a commit to running services and one accepted `group_run` build, with nothing prepared
    by hand, and keeps the evidence. It refuses a machine that already holds a SquadOps. The answers are recorded, so it says
    nothing about a model or a prompt.
  - The workflow `test-copy.yml` isn't a required check.
  - **Fixed on the way:** `framework_smoke.py` failed a healthy cycle whose framing or stored files it didn't know (#3914).
- **The deploy service also takes a revision on the branch `next`** (SIP-0119 §6.7), where a batch of changes runs before the owner
  takes it into main. The owner still authorizes each revision, and a commit on any other branch is refused.
- **A crash of the Docker daemon leaves the deploy running, once live-restore is on** (#3887, `docs/ops/host_reboot.md` §6a). On
  2026-12-27 one stopped everything, and nothing started again by itself.
  - The Spark's bootstrap turns on Docker's live-restore, with no container stopped. On a box already set up, run
    `scripts/dev/ops/docker_live_restore.py on` once; it asks for sudo.
  - `squadops doctor local-spark` fails while it is off, and warns when the daemon has crashed since it was last started.
  - Turn it off before a planned reboot or a Docker update: `docker_live_restore.py off`.
- **`squadops doctor` says what finished work left on the machine** (#3881; `--check leftovers`). It warns about old
  worktrees, large temporary folders, unnamed Docker volumes and helper processes without a parent. It removes nothing, and
  never fails the doctor. It reads the account's own temporary folder and `/tmp`, which are two on a Mac (#3890).
- **One script plants faults, to show that a test catches a bug** (#3881). `scripts/dev/plant_faults.py` reuses a few copies of
  the checkout, removes them when it ends, and removes what a killed run left once nothing uses it.
- **A release is prepared without a shell on the deploy's box** (#3547, SIP-0119 §6.5; `docs/ops/ENGINEERING_RUNBOOK.md` §8.1).
  - The deploy service scans a release's records file for the deploy's secrets, answers by file, line and kind, and keeps a
    clean one under its sha256: `squadops release-files submit`, `show` and `fetch`. The realm has one role more,
    `release-preparer`, with two scopes of its own. It scans nothing unless every credential of the deploy is known: `.env`,
    `secrets/` and the containers' environments, read by one inventory.
  - `scripts/dev/release_records.py` collects the cited Campaigns' evidence packages and the cited cycles' records over the API
    into one file. A private product's are cited, and never attached.
  - `scripts/dev/draw_cycle_run.py` draws a cycle's run from the runtime's own record of its tasks.
  - `scripts/dev/heldout_text_scan.py` reads the suites from the runtime (`--from-runtime`) and scans a records file
    (`--records`), for the reviewing identity.
  - **Changed:** `build_release_package.py` reads with the caller's own sign-in. It no longer signs in with the deploy's admin
    password when that has expired, and it stops when a pull request can't be read. `--api` is the CLI's own address when it
    isn't given.
- **A service puts a named revision in service, verifies it, and returns to the last one that was verified** (#3532,
  SIP-0119). It runs on the deploy's host, apart from the runtime, and answers while the runtime is down. It takes a
  revision and an action, and never a command. **It isn't installed on any box yet:** `docs/ops/deploy_route.md`.
  - `squadops deploys`: `current`, `request rehearse|deploy|rollback`, `verify`, `authorize`, `show`, `list`, `procedure`. The
    owner authorizes each revision, and whoever asked for a deploy can't verify it.
  - The box is held until a verification matches: images, every framework file in the containers, migrations and health,
    each read against the commit. No cycle starts on a revision nobody verified.
  - A rollback builds nothing. It uses the images that were verified, kept by id. Where a migration needs it, it restores the
    backup by the owner's word, with everything that writes stopped and refused by the database until the older runtime
    starts.
  - A rehearsal builds a revision and starts it on a copy of the last backup, on a network with no way out.
  - A restore that stops or fails goes on from what it still owes when the rollback is asked for again. Until the withheld
    plays are emptied and every table reads as the backup has it, the database lets no writer in.
  - Every step is in a journal before it starts. How to recover: `docs/ops/deploy_recovery.md`, which the service serves too.
  - `squadops box deploy-hold release` is the owner's own way to give the box back, after a recovery by hand.
  - `withhold_stored_plays.py --listed` empties the plays that a restore of an older backup brings back.
  - `scripts/dev/deploy_route_demonstration.py` makes the route's demonstration (SIP-0119 §4) one act at a time, and keeps
    its record. It prints what the owner or a person on the host does, and does none of that itself.
- **A counted Campaign can have the inference engine to itself** (#3541, SIP-0109 §24fv). A Campaign's policy may say
  `engine_reserved: true`. While it is live, TensorFold answers the squad and the Campaign's supervisor and refuses every
  other client with `401`, no other cycle is launched beside it, and its record carries the engine's own counts of whom it
  served (`engine_reading` rows, and the digest's section **The engine**). A Campaign that doesn't say so runs as before.
  - **The digest says whether that was demonstrated, contradicted or can't be told.** A count that couldn't be read is never
    given as a zero.
  - One Campaign has the engine at a time. A pause gives it up at once, and going on again asks for it anew.
  - **The runtime gets the engine's key file, writable** (`docker-compose.tensorfold.yml`), and switches the other clients'
    lines in it by one byte each. Migration 2307.
  - **To use it,** name the supervisor's label in `.env` (`SQUADOPS_ENGINE_SUPERVISOR_CLIENT`), and give each operator's
    line its new form once (`docs/ops/credential_rotation.md`, the `keep` word). A launch waits and says so until then.
- **A deploy can hold the box, and the runtime says which deploy it is part of** (#3532, SIP-0109 §24fu, SIP-0119 §3.5).
  The runtime's half of the deploy route.
  - `POST /api/v1/box/deploy-hold` and `…/release`, under the new scope `box:deploy`. While a deploy holds the box no cycle
    launches and no run starts. The hold has no expiry: a Campaign's launch waits without spending its attempts, and a
    queued run waits for as long as it lasts. It is refused while a run is in flight or a Campaign is live, a paused or an
    escalated one included. The runs are read again once the box is taken, and the request succeeds only when that reading
    found none (`confirmed_at`), however often it was cut short and sent again.
  - What is running or queued is read by one query over every run. A run in a cycle behind its project's 500 newest was
    missed, and the box read as free: for a deploy, for the operator's lease and for a launch.
  - `GET /health/deploy`, with no login: the latest deploy record, each service's revision, what its verification read, and
    the deploy that holds the box.
  - `POST /api/v1/deploy-records/{id}/verifications` records what a verifier read. The deploy record isn't changed.
  - The realm has three roles more (`deployer`, `deploy-verifier`, `deploy-service`) and a client,
    `squadops-deploy-service`. A deploy writes its secret into `.env` as `SQUADOPS_DEPLOY_SERVICE_CLIENT_SECRET`.
  - Every new migration says whether the revision before it still runs on the migrated database (`-- rollback: compatible`
    or `-- rollback: restore`; `infra/migrations/README.md`).
  - A change to the shape of a stored JSON document is declared by a migration too, with or without a change to the schema, so a
    rollback over one that the older revision can't read needs the owner's word (SIP-0119 §6.6). A test fails until it is
    declared, and `scripts/dev/stored_documents.py` prints the lines to add.
  - The console's image carries the commit it was built from, as the other images do.
- **A launcher runs the Studio worker, and changes its revision by itself** (#3533's third part, SIP-0117 R5.64).
  `scripts/dev/worker_launcher.py name <commit>` names a commit of main. The launcher prepares it while the running
  worker serves on, switches to it when the Mac is unlocked and untouched, and goes back to the revision before it when
  the new worker doesn't come to serve. It starts a worker that exited, restarts one whose settings changed, and keeps
  the Mac awake exactly while its window is open.
  - Outside the window its owner lends the Mac in, the worker reads `offline` with the reason `outside_window`, a play
    asked for then is refused with it, and a play that was already queued isn't claimed.
  - `GET /api/v1/workers` and `squadops workers show` read the revision the launcher last refused, why and at which step.
  - It isn't installed anywhere yet. `worker_launcher.py install` is the Mac's owner's to run: its files belong to root.
  - The runtime is deployed before the worker (migration 2305).
- **The Studio worker is restarted by hand with one command** (#3533's second part, SIP-0117 R5.63).
  `scripts/dev/restart_studio_worker.py --commit <full commit> --env-file <the worker's>` moves the worker to a named
  commit of main, and the worker registers that commit as its revision. It refuses by name before anything changes,
  waits until the Mac is unlocked and untouched, stops the worker before its checkout moves (drained where the
  worker is known to drain), and reads the worker's own status to say whether it registered. It installs nothing,
  ends no process by force and never moves a checkout back. `--dry-run` reads and changes nothing. The runbook has
  it: `docs/ops/STUDIO_WORKER_RUNBOOK.md`.
- **The Campaign's answer carries the proposal at its increment gate** (#3801, SIP-0109 §24fm).
  `GET /api/v1/campaigns/{id}` answers one more top-level key, `proposal`: the binding of the proposal last submitted,
  the cycle and run whose gate a ruling decides, and the ids of the coverage gaps it declares. An approval sends those
  ids back as `accepted_gaps`. They were readable only in the run's `change_request.yaml`, so a client with no YAML
  reader couldn't approve a proposal that declares a gap. `squadops campaigns show` prints them too.
- **A worker says of itself what the runtime's reader needs** (#3533's first part, #3554, SIP-0117 R5.62).
  `GET /api/v1/workers` and `squadops workers show` now say when a worker's owner lends its machine and whether the
  worker applies that window, the full commit it runs from, why its tool isn't simply ready, the last stretch in which
  its calls got no answer, and that it said it was stopping and why. A stop was silence before, and a lost connection
  was only in a log on the worker's host.
  - `kill -USR1` drains a worker: it finishes and submits the play it holds, then stops. SIGTERM still stops it at
    once. Either way its last heartbeat says which.
  - The runtime is deployed before the worker (migration 2304). A worker with this change is refused at registration
    by a runtime without it.
  - A runtime rolled back under a session that a later version wrote shows that version's words, and goes on serving.
  - The worker's runbook lists what stays a person's, mains power among them (`docs/ops/STUDIO_WORKER_RUNBOOK.md`).
- **Two scripts for a long window with nobody there** (#3540).
  - `campaign_recovery_diagnostics.py next:<project> restart-squad:<from>-<to>` is armed before its Campaign exists. It
    restarts the runtime and the squad's agents at once, while a run is going, at a moment drawn between two hours of the
    Campaign, and records what the run lost. It prints the moment only after it has acted.
  - `chat_turns.py` asks an agent that takes messages one short question each half hour, and lists how long each answer
    took and every turn that got none.
  - The recovery diagnostics look for a Campaign's flow runs under its own Project. They looked under one fixed name, so
    another Project's read as none left open. A database query that fails is asked again.
- **A cycle's prompts are read by a route** (#3536, SIP-0110 §5bb). `GET /api/v1/projects/{project}/cycles/{cycle}/prompts`
  lists the prompt each writing task was given, and `…/prompts/{prompt}` serves one whole, as the model was sent it, with
  the call's settings. They were kept for replays, and reading one took SQL on the box. Both need `cycles:read`.
- **The box lease's reading names each agent held now** (#3536): `GET /api/v1/box/lease` lists the agents a run or a duty
  holds, with the run's cycle and status, and `squadops box lease show` prints them. A run that needs a held agent pauses
  with `focus_lease_conflict`, and finding the cycle to cancel took SQL on the box.
- **One page says who may call each route** (#3719): `docs/architecture/route-access.md`, generated from the code, with
  the scope each route asks for, what its own code asks for after that, and the roles that hold each scope. A test holds
  the page to the code, so a change of access always shows in a pull request. Eleven routes that need the owner's scope
  could have been opened to any reader with every test passing.
- **A stored model call says its output budget and how it ended** (#3499). The call's metadata in LangFuse holds
  `output_budget`, what its request carried, and `termination`, `stop` or `length` as the engine reported it. A call cut
  off at its budget read as one that finished there, and a second ask may have had twice the first's budget.
  `scripts/dev/output_budget_reading.py --since <date>` reads them: how many tokens each task type's calls used, and how
  many their budget cut off.
- **A Campaign's definition is checked without creating the Campaign** (#3549, SIP-0109 §24fj).
  `POST /api/v1/campaigns/validate` takes the creation's body, runs its checks and stores nothing. A definition the
  creation refuses gets the creation's own refusal. One it would take comes back as SquadOps reads it, with each
  omitted field at its value. `squadops campaigns create … --validate-only` does the same.
- **A skill can hold a proposal to every sentence of its backlog item** (#3482, SIP-0116 §17ag). The scenario skill told
  a proposer to quote each sentence in a criterion or declare it as a gap, and only the ruling read whether it had.
  - A skill's front matter may declare `quotes_item_after`, the words that quotation opens with. The scenario skill
    declares `Reads:`.
  - A proposal handed such a skill on a goal set is shown its item's sentences, each one an earlier increment already
    reads marked, and is returned with the words of any it leaves out (`item_sentence_unread`).
  - Whether a criterion proves its sentence stays the ruling's. A proposal shown no such skill is unchanged.
  - A promotion now freezes what each criterion observes. **Deploy with no Campaign live:** a promotion's record gains a
    key.
- **A cycle's tasks and a Campaign's model use are readable** (#3536).
  `GET /api/v1/projects/{project}/cycles/{cycle}/tasks` lists what the cycle ran, newest first, so the task it is
  running now and since when are at the top. `GET /api/v1/campaigns/{campaign}/model-use` gives the calls and tokens of
  every cycle the Campaign launched, by task type and by cycle. It is the sum the Campaign's token budget acts on, and
  it names each run it has no record of.
- **A Campaign's reviewer reads its container logs without a shell** (#3536, SIP-0109 §24fi).
  `GET /api/v1/campaigns/{campaign}/logs` lists them by cycle, and `…/logs/{cycle}/{container}` gives one. They need
  `scenarios:review`, and refuse whoever implements or acted in the Campaign.
  - `campaign_log_archive.py` now writes `var/campaign_logs/<campaign>/<cycle>/`, which the runtime API mounts read-only.
    It leaves out every entry that names other work or a held-out evaluation, and every one that names nothing if
    another cycle ran just then. It takes every credential out.
  - A window stays open until its last margin is over and every container's log was read. A log that couldn't be read is
    named, never written as an empty one, and what was read of it before stays. A pass can be stopped at any point: a
    log's file is never changed, and the manifest names the current one.
  - The archive and the scan of a release's records refuse to go on when one container's credentials can't be read. They
    class each value by itself, so a published value no longer hides a private one that has the same name.
  - The scan of a release's records also looks for GitHub tokens.
  - `--open --follow` keeps every Campaign's logs, and `squadops-campaign-logs` is its host unit
    (`install_host_unit.sh`).
  - A deploy that runs before this has no `var/campaign_logs`. `rebuild_and_deploy.sh` and the bootstrap make it.
- **Time spent waiting is told from time spent working** (#3356, SIP-0109 §24fh).
  - *A Campaign:* the digest's scorecard gives how much of each increment's waiting was for a ruling. The evidence
    package is version 10, and holds how long each gate waited after its run ended.
  - *A run:* its summary holds its tasks' time added up, and end to end. The two differ when tasks ran side by side. The
    cycle's assessment gives both by run.
  - *A model call:* its time to first token, and how much of that it waited for the engine. Both are in the metrics,
    LangFuse and the model-calls dashboard, which also names the deploy's engine, recipe and lanes.
- **A held-out play set is registered by digest and approved for one Campaign** (#3535, SIP-0113 §10ai).
  `squadops scenarios plays register`, `approve`, `list` and `ruled`, over `/api/v1/scenario-play-sets`. The scenarios
  are never sent. The owner's approval is of the files they give the command, names one Campaign of one exercise, and
  records the plays allowed. The set stays protected until the owner has ruled on the exercise. Playing one comes next.
- **A remote operation may be a reviewer's evaluation's** (#3535, SIP-0113 §10aj, SIP-0117 R5.59). Its scenario leaves the
  queue when the play is settled, and what it found when the evaluation has recorded it. An agent can't ask for one, or
  learn that one exists.
- **A reviewer can have a held-out set played on what a Campaign accepted** (#3535, SIP-0113 §10ak, SIP-0117 R5.60):
  `squadops scenarios plays check|evaluate|evaluation`, over `/api/v1/scenario-evaluations`. The runtime reads the commit
  from the promotion and counts the plays, and nobody but the owner reads an outcome until the Campaign has ended.
- **A reviewer has a page to follow, and a command for what a held-out play recorded** (#3535):
  `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md`, from the author of a play set to the owner's ruling, with every refusal and what to
  do about it. `squadops scenarios plays evidence` writes each play's record outside every repository. The evidence had a
  route and no command. A test runs the page's commands, in its order, against the runtime's own routes.
- **Held-out material is read under a reviewing scope of its own** (#3534, SIP-0113 §10ah). `scenarios:review` reads a
  suite's steps and an evaluation's evidence, which needed `scenarios:approve`. A new role, `outcome-reviewer`, holds it
  with `scenarios:read` and nothing else, and no realm export gives that role to anyone. Approving a suite and purging
  evidence stay the owner's. A reviewer whose token also carries a role that implements is refused, and so is one that
  acted in the evaluation's Campaign. Each reviewing act is audited.
- **A cycle's plays are readable without a shell** (#3536, SIP-0117 R5.58).
  `GET /api/v1/projects/{project}/cycles/{cycle}/remote-operations` lists them, `…/{operation}` gives one with its
  scenario, every claim of it and its result, and `…/{operation}/evidence/{name}` gives an evidence item's bytes. They
  need `cycles:read`, which the triage role holds. A play that no cycle of the Project owns isn't found, so a held-out
  play is never served.
- **A procedure restores a backup into the deploy** (#3582): `docs/ops/database_restore.md`. The nightly backup was
  proven restorable into a scratch database, and nothing said how one goes back in service. The page says:
  - that a restore is the owner's word each time;
  - which services stop (the Prefect server too, since its state is in the same database), and that the database
    in service is renamed and kept, never dropped;
  - what is read in the restored database before the runtime starts: a backup newer than the image, which the
    runtime doesn't refuse, and the launch intents it would launch a second time;
  - what was written after the backup, and what calls the deploy restored;
  - the way back.

  It was rehearsed on 2026-12-16 against a scratch deploy on an internal Docker network, with the deploy's own
  images and nothing in service touched. The night's backup restored in 57 s with no error, its rows equal to the
  deploy's, and the runtime answered every read through its API. The artifact vault has no backup (#3627).
- **The authoring replay compares two code copies on the same stored inputs** (#3615).
  `run_authoring_replay.py --source-tree <checkout>` tests a change to the code that builds a prompt (a fragment, a
  profile's notes, a handler's framing), which the instrument could not hold: it counted a case valid only when its
  rebuilt prompt was the capture's. The arms are the deploy's code and the checkout's `src/` and `adapters/`, laid
  beside it in the role's container.
  - Before any model call: the checkout must be committed, each arm must have loaded the code it names, and each
    case's first prompt is built in both arms and the digests compared. `--prompts-only` stops there.
  - A case whose prompt is the same in both arms is not authored. On 2026-12-13 a fix to #3610 changed a note no
    focused task was shown; nine generations sent the same prompt and read as "the fix doesn't work".
  - Each changed case is authored in both arms by its own handler, every model call seeded from the generation
    (`seed + 1000 × generation + call`), the same in both arms.
  - `--records-dir` puts the experiment's directory outside the repository, for a case from a private product.
- **A changed skill is replayed before it is deployed** (#3674, SIP-0116 §17af). `run_authoring_replay.py --skill-cases`
  takes `--source-tree <committed checkout>`, and runs the cases on that checkout's code and skills with nothing copied
  over a running agent's files.
  - `--case <id>` runs only the cases a change needs.
  - `--own-skills` hands each arm of a source-tree replay its own copy's skills, so a skill's text is compared before
    and after on the same captured tasks.
  - `--add-input <path>=<json>` gives an old capture an input that later code requires. The manifest records it, and a
    path the capture holds is refused.
- **The plan's authoring is counted** (#950, SIP-0093 §15f, 93.4's telemetry). When the plan gate stores the review
  packet, it emits `workload.plan_authored` from the plan's merge decisions. The metrics bridge counts:
  - `plan_authoring_total` by mode, reason and completeness, which gives the degraded sole-author rate;
  - missing proposals by role (`plan_proposals_missing_total`);
  - the brief conflicts disposed of (`plan_brief_conflicts_total`);
  - whether a multi-role plan had a contribution from a role other than development (`plan_multi_role_total`).

  Each plan-authoring step's run time is recorded as `plan_authoring_duration_ms{task_type}`. A task's success event now
  carries its handler's run time, so `task_duration_ms` records values for the first time.
- **The plan gate hands its reviewer a review packet** (#950, SIP-0093 §15e, 93.4's gate package). The plan gate showed
  a reviewer the framing's artifacts and no synthesis. Once plan validation passes, the gate stores
  `plan_review_packet.md` for the cycle, with a fixed schema. Its sections:
  - **derived, as facts:** the interface at a glance, the verification coverage with each uncovered endpoint named, the
    task breakdown, how the plan was authored, and the delta from the revision it replaced;
  - **authored, as claims:** what is built, the decisions taken, and the open questions and deferrals.

  Its id is on the gate's awaiting event. The gate package's primary artifacts (the plan, its merge decisions and the
  brief) are named first. A plan whose every proposal failed opens with an operator warning naming each failure, also
  on the event. A section that can't be computed says why. The packet is never one of the run's artifacts, so no
  workload is handed it.
- **A lesson's approval is refused for a literal answer to an open goal item** (#3297's first ask, SIP-0110 §5ba). On
  2026-11-27 a project's one approved lesson ended in a worked example that was an open item's passing check, down to
  its values, and every proposal on that item was handed it. An approval now reads the revision's text against the
  open items of its project's goal set: the latest revision's backlog, less what a Campaign accepted. It is refused with
  a 422 naming each answer and its item when the text carries either of these:
  - a quoted or code-spanned string, or a number of two digits or more, that the item's own text carries;
  - the endpoint or route an expected result the item serves is observed at.

  A principle stated in words matches nothing.
- **A Project's history** (#2709, SIP-0112 E.4.5, its first part): `GET /api/v1/projects/{id}/history` and
  `squadops projects history` read every change the Project's record took, oldest first: the operation, the record
  version it left, the actor, the time and the key it was asked under. The events were written append-only since
  E.4.1 and never read back. A writer refused for a stale version reads what changed here before it retries.
- **A Project can be archived and restored** (#2709, SIP-0112 E.4.5 and H.41): `POST /api/v1/projects/{id}/archive`
  and `/restore`, and `squadops projects archive` and `restore`, each at the record version the caller read and under
  its idempotency key. An archived Project takes no new Cycle or Campaign, and nothing of it is erased; archiving is
  refused while a Cycle or a started Campaign is under way, naming it. Restoring reaches the source first and returns
  the Project to READY only if it validates. A stale version is refused with the current one
  (`STALE_PROJECT_VERSION`). Both require `admin:write`.
- **A Project Record's descriptive fields can be updated at the version read** (#2709, SIP-0112 E.4.5): `PUT
  /api/v1/projects/{id}` and `squadops projects update --expected-version N`, for its name, description and tags.
  Only the fields named change, each recorded from and to in the history, and a stale version is refused.

- **A diagnostic can make a proposal reuse a page another Campaign added** (#3605). The outside review of the
  inherited-pages change requires its rejection shown live, and a live proposer may never reuse an anchor. The
  fault `proposal_reuses_inherited_anchor` changes one line of a proposal's first answer: the anchor of the first
  page it adds becomes the anchor of a page the launch bound as another Campaign's. The rails return it, and the
  revision is read as the model wrote it. A Campaign declares it by naming the proposal profile
  `campaign-increment-source-reused-anchor`, the source increment's profile with that one difference. The proposal
  task's seam is now wired for a declared fault, and a cycle that declares one is never counted.

- **A scenario that asks a container for its text is refused at the proposal, told where the text is** (#3480's
  second and third parts, SIP-0117 R5.61). On 2026-12-06 a proposal named a panel and asked for its text. The reader
  answers that a panel has none, so the check never ran and a gate ruling was spent.
  - A place's map now carries its reader's `reads_as`: each observation that reads a value the map lists under
    another. The Studio reader declares that `gui_state` with `state: text` reads the `property` `Text`. The key is
    required, and a reader that has none writes an empty list.
  - The proposal's check refuses such a read at a path where the map lists no such value (`path_unmapped`). The
    refusal names the paths under it that hold one. A label's text compared with a number is refused too.
  - The proposer's map section names each declared reading.
  - The ruler's `scenario_review.md` names a check that `contains` a number's digits on a readout the map read with
    more than one number. That bar stays the ruling's, and the runbook's §3 now states it.
  - **To deploy:** the Studio worker restarts on this code with the runtime. A state read from a worker built before
    it is refused, naming `reads_as`. A map stored before it is read again.
- **A played product's held-out scenarios can be searched for across a deploy** (#3534, SIP-0113 §10an). The held-out
  acceptance asks for a search of every place a play passes through. The scripts that search for held-out text read a web
  suite alone.
  - `scripts/dev/heldout_play_sweep.py` reads the databases, the containers' logs and files, the Project's artifacts and
    clone, the audit log, `var/` and backups, and the folders named on a worker's host. It prints places and counts, never a
    match. A play that isn't in the evidence store makes it exit 1, since a clean answer would show nothing.
  - A short text or number counts only near the place it is read from.
  - The suites' sweep reads a file of any size, and names what it may not read. It had left out files over 50 MB.
  - The push and release text scans take a play's scenario beside a suite.
  - `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md` §8 has the commands, for before a play, during it and after it.
  - `scripts/dev/heldout_refusals.py` tries each way to a held-out play as whoever is signed in, and says which wasn't
    refused. It keeps the answer of every route that identity may read, for the search to read.

### Changed
- **The roster entries nothing deploys stop being `enabled`** (#3897). `creative-agent`, `finance-agent`,
  `curator-agent` and `audit-agent` had no service in any `docker-compose*.yml`, so a dispatch for them could
  only fail: they are now `enabled: false`, and their entries stay. A new architecture test reads the
  `SQUADOPS__AGENT__ID` of every service each compose file declares — every file at the root is
  read, overlays too, and a commented-out service doesn't count — and fails with the name of each
  enabled id no file deploys.
- **A merge removes the worktree it finished** (#3881). `safe_merge.sh` removes the merged branch and its worktree, or says
  why they stay. The hygiene tool also keeps a worktree with an ignored file that isn't a cache, with a process or container
  that uses it, or on which nothing has begun, and it fetches a pull request's own head before it judges.
- **Every refusal of the runtime API is in the standard error body** (#3703). A request its route can't read was
  answered in the framework's own list, which the CLI cut short and the console showed as a bare `422`. It is now
  `VALIDATION_ERROR`, with every wrong field named in the message and in `details.fields`, and no value that was sent.
  A path or method the API doesn't have gets the same body. **A client that read the framework's list must read
  `detail.error`.**
- **A misspelled field inside a Campaign's `policy` or `objective` is refused** (#3703, SIP-0109 §24fj). It was
  dropped, and the Campaign created without it.
- **A release cut looks for private products' names before its tag** (#3471). `scripts/dev/private_product_names_check.py`
  is step 5a of the cut in `CLAUDE.md` and in `docs/ops/ENGINEERING_RUNBOOK.md` §8. It runs where the product's
  repository is, since CI holds none, and the release's pull request and cut record carry its counts.
- **The console builds on Node 24, pinned by release and digest** (#3631). Its two build stages took
  `node:20-slim`, a moving tag on a release past its end of life. They now build on the evaluator's base,
  `node:24.24.0-bookworm-slim` by digest, so the images this repository builds from a Node base run one Node. CI's
  `console plugins compile` job moves with them, and `test_console_image.py` fails when the stages or the job
  disagree. Built from the branch on 2026-12-20: the shell and all 11 plugins, as in the deployed image. The dev,
  qa and sandbox images are the next entry.
- **A product is built, tested and judged on one Node, 24.24.0** (#3631). The dev and qa agent images took Debian's
  Node 20 and the sandbox's image NodeSource's, a release upstream stopped fixing on 2026-04-30. Both now copy Node,
  npm, npx and corepack from the official image the evaluator and the console build on, by release and digest. CI's
  regression job and skeleton gate run the same one, and `tests/unit/architecture/test_one_node.py` fails when any of
  them moves alone.
  - **It changes what a product's checks run on.** Replayed on stored rounds of web products, in today's images and in
    the new ones: every verdict, failing case, type error, lint finding and rendered page is the same. The replay is in
    the pull request.
  - **`node --check` is stricter and looser.** It now refuses a broken ES module `.js` that Node 20 passed. It passes a
    broken `.ts` in an ES module package, so the plan rule that refuses it on TypeScript stays, with that reason.
  - A role names `node` in its `pinned-tools.txt`, and no longer `nodejs` and `npm` in `system-packages.txt`.
  - **A sample application ships on it too.** Its rendered `Dockerfile` names Node 24 from its next increment, and the
    reference contract is at v18 for that one hash. Eight stored applications' containers build, start and answer the
    same on both.
  - **On deploy:** the sandbox's image has a new tag (`squadops-sandbox-env:py3.12-node24-1.4`), which moves every
    stack's environment contract id. So rebuild everything, with no Campaign live.
- **A plan whose every proposal failed waits for a person at the plan gate** (#3618, SIP-0093 §15i, SIP-0109 §24ff; the
  owner's ruling). A plan one role wrote because every other role's proposal failed was approved by the plan-review
  tier, or by the pass-through when the design asked nothing, and its warning reached no person. The tier gains a
  condition, `squad_authored`, that such a plan fails, and the pass-through skips it. A squad that configures no
  proposer is unaffected. The review packet's PDF rendering (#950's addendum) stays out of 2.11 (SIP-0093 §15j).
- **The plan's review packet quotes the lead's synthesis** (#950, SIP-0093 §15h). The lead's plan review is asked first
  for three short sections: what is being built, why this decomposition, and what is deferred and open. The plan gate's
  review packet quotes them with the review's readiness, and names any section the review didn't write.
- **Each stack's suite author is shown its own runner and no other's** (#3147, SIP-0118). The shared `qa.test`
  system fragment told every web stack's author its suite runs under "pytest or vitest", with FastAPI's
  `TestClient`, Next.js's route-handler import, pytest's discovery rule, a React router mount and a guarded loop in
  both JavaScript and Python. It now states only what holds on every stack: no server and the in-process
  alternative, discovery by the runner's convention, declared dependencies, isolation and scope. Each stack's
  idioms, discovery and worked example are in its development profile's test notes, which only that stack's author
  is sent: pytest's discovery and the guarded loop in Python for the pytest stacks, the guarded loop in vitest's
  terms for the vitest stacks, and the full-stack scaffold's frontend harness rules for that stack. The notes reach a
  plan's focused `qa.test` (every task a plan dispatches) as well as a plan-less one; the focused prompt showed no
  stack's notes before (#3619). The Next.js notes add that a `.test.ts` runs in node and a page is rendered only in a
  `.test.tsx`. The scaffold's `conftest.py` harness block is sent only to a stack whose suite pytest runs. A product's own repository keeps its
  conventions in the notes' place, so its author is given the guarded-loop rule without a worked example.
- **A place's map shows what each text label reads at each state, redacted** (#3480 part 1, SIP-0117 R5.57). A
  proposer was shown only that two labels hold text, and named the one with words and no number. The map program
  now carries each stated text property's text as read at the state, cut at 200 characters and marked when cut. The
  proposer's view ends each text value's line with what it read, at each state where it differs. A label shown on
  screen ranks with the screens, ahead of a whole place's attributes, which filled the budget on the live map.
  - **Redaction:** a state read is redacted for the player's display name as well as the account's. A play whose
    either name can't be read returns nothing.
  - **Moving values:** the text is never part of a value's identity, the map's check or its cache key, so a running
    clock is one value.
- **A module the change adds, absent on the baseline, is the intended reason on every stack** (#3169, SIP-0109
  §24fe). A new criterion's test for a module the change adds can't load on the baseline, and each stack needed its
  own way round that. On a product's own runner, a criterion whose every baseline failure is in setup, where the
  approved footprint adds files the baseline lacks, is now met as `added_module_absent_on_baseline` once every test
  passed on the candidate, on pytest, vitest and Luau alike, read from the footprint and the trees and never from the
  test's text. pytest's findings reader (v2) reads a run its collection errors stopped (exit 2), so a test that
  imports the module at its top is read rather than refused; a file that can't import when the change adds no
  module now reads `only_setup_failures` (unmet, with its reason) rather than `not_run`.
- **A proposal is held against the pages other Campaigns of its product added** (#2997, SIP-0109 §24fa). The
  accepted-page inventory was one Campaign's, so a second Campaign on a product could reuse the anchor of a page an
  earlier one added, and a page its build never made would read held where the app's fallback renders the earlier
  page. A repository-backed increment's launch now binds, at drain beside the head, the pages of every other
  Campaign whose increment its branch's base carries, the rails refuse an added page that names one of their ids,
  and the proposer is shown them as context that adds no requirement. Their routes are not judged at acceptance.
  As the owner's outside review of the change corrected it (2026-12-12):
  - every commit that held an increment is asked about, the one it was promoted as and each replay with the latest,
    so a base cut from an earlier form still carries the page;
  - a promotion written before the inventory records no pages: it is counted, never refused, and the proposer is
    told the list is incomplete and to look through the product's tree before naming an anchor;
  - both keys on the launch block are required and read strictly, so null or a wrong type fails the proposal and is
    never an empty inventory;
  - a clone read that fails stops the launch until the next drain and is never "not carried". The managed clone
    names a commit it doesn't hold apart from a failed read (`unknown_commit`), and reads git's yes or no from its
    exit code, where the message "exit 128" had read as "no".
  The certification's live two-Campaign demonstration is #3605.
- **An expired token has its own answer, the CLI renews through it, and one page says how long every credential
  lasts** (#3546). The API answered an expired token and an invalid one alike (`401 INVALID_TOKEN`, "Invalid or
  expired token"), so a client couldn't tell a lapse from a token to stop on. An expired token is now
  `401 TOKEN_EXPIRED` with a `WWW-Authenticate` header; every other refused token stays `INVALID_TOKEN`, "Invalid
  token". The CLI read its token once, so a command that outlived it ended "authentication failed" with a refresh
  token unused: it now renews once on a 401 and sends the request again, for the cached token only.
  `docs/ops/credential_lifetimes.md` lists every credential's lifetime, renewer and lapsed answer, an operator's
  clients by role, and how the worker's client secret reaches its host; `credential_rotation.md` gains the
  worker's row. `test_credential_documents.py` holds both pages to the registry and the realm exports.
- **The backlog says when a skill stopped the proposal runs written for an item** (#3496, SIP-0109 §24fc). A proposal
  run a skill stops names no backlog item, so the item read `pending` with nothing said. The decision's row now
  names the item the run was written for, and `squadops campaigns backlog` and its route show how many runs in a
  row were stopped and on what line. The item stays pending, and what a proposal is shown doesn't change.
- **The analysis of a failed test suite says which side is wrong, and the repair follows it** (#3488, SIP-0079 §20).
  It answers `tests`, `application` or `undetermined`. The route was read off the files it listed and the decision's
  free labels, so a round labelled with the analyst's own role went to the developer. Of 107 stored rounds whose
  analysis listed only the suite, 49 did, and six of those repairs changed a working application to suit a wrong test.
  Asked again on 195 stored rounds, 37 change hands: 30 to the side at fault, five to the wrong one, and two can't be
  told.
- **The seeded rule-number fault is wrong only where the engine runs it** (#3491, SIP-0109 §24ez). The 2.10
  certification's seeded-defect rehearsal raised a rule's number outright; a headless criterion on the same number
  failed first, the line was repaired there, and no play ever read the seeded value. The fault now writes the
  number as one more where the engine runs the script and the stated number everywhere else, with the injection's
  marker in a comment, so the headless suite passes and the play is the first check to fail. Not yet read on a
  play: the provider is off until the owner names a window.
- **A product's page is read live, so an anchor a stylesheet hides isn't read as rendered** (#2782, SIP-0109
  §24fb). A product's routes were read from Chromium's dumped DOM, where an element hidden by a class's rule, a media
  query or a parent's rule looks like a shown one, so its route read held. The evaluator's driver now opens the page,
  gives it the same virtual time, and says which test ids are on an element the page shows; an id counts only when
  the markup's rule and the live page both count it. A broken route whose anchor is there and hidden says so. The
  evaluator's tag moves to `…-eslint10.12-12`; its page and lint readings are unchanged.
- **An answer with nothing in it no longer costs a proposal author a revision** (#3494, #3499, SIP-0109 §24fd).
  A call that spends its whole output budget reasoning is asked again with the prompt it had, in place of a
  correction about a missing block, and a task takes as many blank answers as it has attempts before it fails saying
  so. Each call that used its whole output budget, or wrote nothing, is counted by task type on the run, named in the
  cycle's assessment and summed in the Campaign's digest under "Output budgets".

### Fixed
- **The probe that repeats a join expects the code whose name says it is a repeat** (#3934). It expected the first 409 code the
  manifest listed, so a correct app with two such codes could be refused. The name says so with `duplicate`, `exists`, or
  `already` followed by the action's name, word for word (`already_checked_in` on `/check_in`). Where no code of an action says so, or more than one does, the contract derives no
  duplicate probe.
- **The verification-set driver answers `None` where `docker` isn't installed** (#3903).
  `runtime_api_started_at()`'s read of the container's start time raised `FileNotFoundError`
  on a box without docker instead of answering `None` as it says it would, so the launch
  refused on the read. Its two test lists are kept honest now, too: `NEEDS_LUNE` gets the
  check `CONTAINER_ONLY` has, that each named id is still a row (#3903). And the deploy
  demonstration's freeze test asks that the untouched record has no stopped process, not
  that it is asleep at one instant (#3918).
- **A squad profile that enables an agent the deploy doesn't have is refused** (#3693, SIP-0075 §11c). Creating, editing or
  cloning one answers 422 and names the agents. Before, it was accepted, and its cycles waited for an agent that never came.
- **The startup sweep no longer calls a cycle stranded because a person cancelled its next run** (#3875). A direct cancel now
  records its reason with the run's status. A run cancelled before this change is reported as cancelled with unknown cause.
- **The memory watchdog no longer stops TensorFold on a host with memory to spare** (#3900, SIP-0111 §9zc). A climb in swap counts
  only while less than 24 GiB is available. On 2026-12-27 another service's swap set it off with 77 GiB free, and the deploy was
  moved to Ollama. The host service takes the change at its next restart.
- **A rollback by the deploy service puts back a service that a Compose profile turns on** (#3892), such as the GPU's
  exporter. It stopped there before, with the runtime and the agents already down.
- **The process that parses JavaScript and TypeScript ends with the one that started it** (#3881). It waited on a pipe that it
  held open itself, so it ran on for good when an agent, the runtime or a test run was killed outright.
- **The release capture removes the app that it rebuilt** (#3881), a failed capture's too, with its container. Each one had
  stayed under `~/.cache/squadops-capture`. `--keep-up` keeps both.
- **The boot audit removes the app that it rebuilt** (#3881), a failed audit's too. Each one had stayed under
  `/tmp/squadops-sandbox-audit`, its dependencies included. `--keep` keeps it. The download caches beside it stay.
- **A test run keeps the files of its failed tests alone** (#3881), and the integration tests write their temporary files to a
  folder of their own run, as the unit tests do.
- **The integration tests leave no image and no volume behind** (#3881). The tests of the agent image's build left two images,
  and each run of the deploy service's tests left eight more that had lost their names. Its small deploys now each end with
  a check that no volume of their own containers is there.
- **A play's screenshots are taken again on Roblox Studio 0.751** (#3859, SIP-0117 R5.67). Studio's update made its
  screenshot tool require the view by name, and refused every capture without it. The worker asks for the player's view
  now. The checks of a play were never affected, and the worker needs no new qualification.
- **A release carries the Campaign logs that a manifest publishes, and no others** (#3850). The upload of a release's
  records took every file under `var/campaign_logs/`, so one that a stopped pass left behind would have gone out as
  evidence. Each is named and left on the box now.
- **A deploy that sends an old request again is never told that it holds a box it has lost** (#3848, SIP-0109 §24fu). The
  request that took the box was answered from the log, although the hold had been given back or taken over since. It is
  refused now, and says who has the box.
- **A switched-off engine key that has no label is never passed over** (#3849). A comment of one word in the engine's key
  file counted as a key only when it was long and had a digit. Any that isn't plainly a word stops the scan of a
  release's records and the Campaign log archive now, by line: write it as `# label: key`, or take it out.
- **A blank reason on the operator's lease of the box is refused as an unreadable request** (#3532). It answered with a
  server error.
- **Stopping the deploy service in the middle of a deploy leaves its record `interrupted`, as the design says** (#3863).
  Its unit signalled the step's script and the service at once, so the service recorded the dead script as a failed
  deploy. The service isn't installed anywhere yet.
- **What a deploy by the deploy service puts on disk can be read by every container that needs it** (#3879). The service's own
  file mode, which keeps its journal and backups private, was passed on to `git checkout`. So a changed file of the product
  evaluator, Grafana or Prometheus would have been unreadable there, with its contents matching the commit. The first step
  of `docs/ops/deploy_route.md` installs what the service needs, too.
- **The deploy service removes only the kept images that are its own** (#3867). Docker's names are the whole box's, and a
  verification removed every image under `squadops-kept/` that its journal didn't name: another deploy's, or one that a
  person had kept. The name now carries the deploy's Compose project. The service isn't installed anywhere yet.
- **A deploy's record names what its failed or interrupted step found** (#3870): the writer that isn't on the list, the
  session that is open, the services as they were when the deploy service came back. Its route serves it as `found`, and
  `squadops deploys show` prints it. It was in the service's journal alone, which takes a shell on the box to read.
- **The owner's pause holds a Campaign that the supervisor had already paused** (#3811, SIP-0109 §24fo). A pause on top
  of a pause was answered 200 and held nothing, so the supervisor's resume set the Campaign running again. Any pause the
  owner makes now holds until the owner's own resume, and a pause that lands while a resume is being judged isn't
  lifted by it.
- **A Campaign's digest asks what it waits for whatever was recorded since** (#3815, SIP-0109 §24fo). A note or a pause
  after a limit's pause or an escalation made it say that nothing was waiting.
- **A test run in a second worktree tests that worktree's code throughout.** The test's own process did, and a Python it
  started took `squadops` from the checkout that the package is installed from. So such a test passed or failed for another
  revision's code. `tests/conftest.py` now puts its own checkout first for both.
- **A run doesn't wait for a Prefect that is away** (#3817, SIP-0087 §10a). A Prefect that hung took ten seconds of the
  run's time for each request, three or four to a task. One that was away for a second at a run's start cost the run its
  whole view, and an ending that couldn't be sent read `RUNNING` there for good. Now one request meets the absence,
  what couldn't be sent goes out in order once Prefect answers, and a run's start asks for its flow run for 30 seconds.
  `SQUADOPS__PREFECT__TIMEOUT` is in force: nothing read it before.
- **An agent that takes no tasks says so** (#3786). One that RabbitMQ no longer let in kept its container `healthy` and read
  `online`, and nothing took the tasks it was sent. An agent now asks RabbitMQ at each heartbeat whether its own queue
  has a consumer. After a minute without one, `GET /health/agents` reads it `degraded`, and its container turns
  `unhealthy` a minute or two later. Its first heartbeat goes out once its queues are open, no longer before.
- **A play that a restart of the runtime interrupts is played again** (#3829, SIP-0117 R5.66). The agent gave its
  interruption back as the play's answer when the restarted runtime asked again, so sound work read as not verified and a
  repair was spent on it.
- **An agent that sends its reply while RabbitMQ hangs still takes its next task** (#3787). After about three minutes of
  silence the RabbitMQ client gives the connection up, and it ends the calls in flight the way a cancellation does. The
  agent took it for one and stopped listening for good. In the same way, a run whose task was being sent stayed
  `running` with nobody on it. Such a call now fails like any other, and a send is tried again. If it still fails, a run
  ends as failed, and an agent's task comes back to it.
- **An escalated Campaign keeps what escalated it in view** (#3816, SIP-0109 §24fp). After a pause, or a note, a resume
  could put a second launch beside the one still waiting, and a resume the owner had delegated was refused. While a launch
  waits, a resume that names an action is now refused and says to resume without one. The digest also asks about a waiting
  plan gate again once a pause is lifted.
- **A Campaign's pause is lifted by its resume alone** (#3824, SIP-0109 §24fq). A ruling on the proposal lifted it, the
  owner's too, and the Campaign built. A ruling on a paused Campaign is now refused (409 `stale_state`), and taken once the
  Campaign is resumed. A proposal, a decision or a second resume that lands in the same instant as a pause or a resume no
  longer lifts the pause, leaves the proposal at a gate that takes no ruling, or starts a second launch.
- **A Campaign's resume that is sent again after its answer was lost replays** (#3826, SIP-0109 §24fr). It answered that its
  key conflicts, though the first one had been applied. It now answers with the first one's row and `replayed: true`.
- **A cycle the runtime takes up after a restart goes on as it would have** (#3828, SIP-0109 §24fs). A run's verification
  is written before its status, so a completed run is never read without it. A run that ended just before the runtime
  stopped, in any way, is heard by its Campaign and never run again. A proposal or a plan being revised keeps the
  reviewer's note, the refusals and the version it revises.
- **A ruling whose decision was never recorded is finished by its gate** (#3830, SIP-0109 §24ft). A runtime that stopped
  between a ruling's two writes left the Campaign waiting for good unless the same ruling was sent again. The ruling's row
  in the control log now says who decided (`decided_by`).
- **A Campaign whose run would pause goes on, and tells a person when it can't** (#3809, SIP-0109 §24fn). A task whose prompt
  doesn't fit the model's window, or an agent committed to a duty, paused the run for a person to resume. A Campaign never
  heard of it, and waited for good. Its run now ends `infrastructure_failed`, so the Campaign starts the cycle again
  within its limit and then escalates. A run outside a Campaign pauses as before.
- **A task sent while RabbitMQ restarts goes out once it is back** (#3788). A send gave up after a second and a half, and a
  restart takes about fifteen. So a dispatch made meanwhile failed its run, and an agent whose reply couldn't be sent ran
  its finished task again. A send now waits for the connection, for up to a minute each time it is gone. A person's cancel
  doesn't: the notice to an agent that isn't out after two seconds follows by itself. And a send made just after RabbitMQ
  ended a connection no longer leaves a channel open for good.
- **A runtime that starts before the sign-in server no longer calls a valid token invalid** (#3804, SIP-0062 §14.2). It had
  no keys to check one with, and answered `401 INVALID_TOKEN`, on which a remote worker ends and stops its play. It now
  answers `503 AUTH_UNAVAILABLE` until it has read them, and a client asks again. While the sign-in server hangs, a request
  no longer waits ten seconds for keys the runtime already keeps, and a service uses its own token until that ends.
- **A cycle waiting at its gate outlasts a restart of Postgres** (#3795). It gave up after 0.15 seconds of trying. With
  Postgres away for a second or more, the gate could still be ruled on, and no run followed until the runtime was
  restarted. What the runtime reads for a cycle in progress now waits until Postgres answers, and the log says `db_away`
  meanwhile. A request is still refused quickly.
- **A start of the runtime takes up the running cycles whatever failed before that** (#3794). It is the last step, and the
  steps after a failed one were skipped with nothing in the log. Each step, and each cycle, is on its own now, and the
  log names the one that failed. A run that RabbitMQ refuses at its first question is recorded as an infrastructure
  failure.
- **A cycle outlasts a restart of its model server** (#3799, SIP-0111 §9zb). A server away for one second between two calls
  ended the run in a tenth of a second, on record as the squad's decision to abort. A cycle's call now waits until the
  server answers, and one cut off in the middle is asked again, once. After fifteen minutes the run ends
  `infrastructure_failed`, which a Campaign starts again and doesn't count against the work.
- **A finished build outlasts a restart of the sandbox service** (#3803, SIP-0102 §11m). A service away for one second while a
  run's change was checked ended the run as the squad's failure, and a Campaign answered with a repair cycle. A cycle's
  request now waits until the service answers, and one cut off is asked again, once. A service that stays away ends the run
  `infrastructure_failed`. A clean-up that fails no longer ends a run whose change was verified and captured.
- **An agent outlasts a restart of LangFuse and of Redis** (#3819, #3820). After a reboot every container starts at once.
  An agent whose prompts come from LangFuse refused to start when it asked first, and called the registry stale; now it
  waits, and says `prompt_registry_away`. A redelivered task was failed without running when Redis gave no answer; now its
  record is asked for during 30 seconds first. A task's attempt count and its expiry are written in one step, so no count
  stays in Redis for good.
- **The held-out sweeps name a database that rests in a Docker volume nothing uses** (#3775). One held a copy of eight
  held-out plays, and the sweep would have said that every place was searched. It isn't searched, because Postgres stores
  a longer value compressed, so the sweep isn't clean until the volume is gone.
- **The unit tests pass for a second account on the same machine, and beside another run.** The executor's tests wrote to
  `/tmp/squadops/runs`, which the first account to run them owns, and 154 of them failed for the next one. Each run has a
  temporary folder of its own now, and leaves nothing outside it. One test used a fixed port, so two runs at the same
  moment met there. It takes a free one.
- **Restoring a backup by the page stops when Postgres refuses the first step.** `docs/ops/database_restore.md`'s block went
  on after a refused rename and restored the backup into the database still in service. It also gave the kept database a
  name its own later command couldn't use. The way back, and a backup older than the deployed image, are now tried.
- **A rehearsal of a restore leaves no copy of the database behind** (#3775). The one of 2026-12-16 had left a whole copy in
  a Docker volume that nothing used, held-out plays included. The restore page now starts the scratch server with its
  data in memory, and the engineering runbook removes its throwaway test services with their volumes.
- **Two operations pages no longer start the model server that is stopped** (#3777). `credential_rotation.md` and `host_reboot.md`
  gave `docker compose up -d` with no service named. On a deploy that runs on TensorFold, that starts Ollama beside it.
- **The identity provider's page no longer gives a command that deletes accounts.** Its import replaced a realm in use, with
  every client and account made by hand. Its export wrote the clients' secrets into the checkout. `keycloak-operations.md` is
  written again from a trial: what a realm holds, its backup, the way back, and a new signing key.
- **No other account on the host can read what a held-out play makes a web application save** (#3757, SIP-0102 §11l). The
  sandbox's working folder sat in `/tmp`, open to every account, and it is closed now. The host also had an address on the
  network that evaluated applications run on, and has none now. That needs Docker Engine 28 where the sandbox runs.
- **A cycle's artifact listing holds everything the cycle left** (#3752). It left out what no run of it wrote: the text of
  the skills its squad was given and the map of its place. Both have no `run_id` there, and the cycle's evidence
  identity stays as it was recorded. And a run the box refused filed its report under a project
  named `unknown`, where no listing of its cycle showed it. It is filed under the cycle's project now.
- **No script and no operations page puts a deploy's secret on a command line** (#3770). Every account on the box can read
  a running program's arguments, a container's included. Each deploy gave `docker` and `psql` the database passwords of
  the sign-in server, of LangFuse and of the tests that way, and gave the prompts' uploader LangFuse's secret key. Each
  release looked for every secret in the repository by giving it to `git`. The bootstrap, the release's package builder
  and four steps of `docs/ops/credential_rotation.md` did the same with theirs. Each value now goes in on the program's
  input or in its environment, the uploader takes its keys from the environment alone, and a check refuses a shell
  script or an operations page that passes one. The prompt sync writes its log in the checkout, since another account
  could take its fixed name in `/tmp` first, and then no sync ran. LangFuse's set-up removes the file with its
  signed-in session when it stops half-way too, and runs on macOS's bash.
- **The rotation page works as it is printed, and so does its way back from any step** (#3770). Its commands were run on
  throwaway servers. The database roles change last now, right before the services restart: with the roles first, Keycloak
  was refused its next database connection, and clients that asked it for a token got errors. The undo keeps the new
  values. It put the old ones over them, and Keycloak's administrator then had a password that nobody held. It starts the
  database first, which a restart that was cut short leaves stopped. A role that the database didn't change ends its step,
  where `psql` read on and reported success. The last check reads whether each agent reports and takes tasks: its container
  goes on saying `healthy` when Keycloak or RabbitMQ refuses it, where both credential pages said `unhealthy`.
- **`deploy_credentials.py` refuses a shell that exports another value than `.env`** (#3770), as one does that loaded `.env`
  before a rotation. Compose and the scripts take the shell's, so the old value went back in and read as done. `rotate`
  fails, and says so, when it finds nothing to replace: on a deploy that has its own values it did nothing and said nothing.
- **The realm sync ends 1 when Keycloak refuses something** (#3770). It printed the refusal and ended 0, so a deploy read as
  synced while a client's old secret was still the realm's. It asks again first, for up to a minute, because Keycloak
  refuses requests for a moment after its database has restarted. It sets a client's secret when Keycloak holds one of the
  client's mappers twice, which it answered with a 500 each time. `--replace-admin-password` is new, for a rotation:
  Keycloak's own `kcadm.sh` can wait forever on a piped password.
- **The proposal ledger and the digest show the class a ruling gave a returned proposal** (#3749). Since 2.2 a return
  names what went wrong on the ruling itself, and both still read it from a separate operation that nobody uses now. All
  49 returns since then showed none. A later `campaigns classify` still replaces it.
- **An aborted Campaign's evidence package holds what its last cycle recorded as it stopped** (#3747, SIP-0109 §24fk). An abort
  wrote the package before the cycle it cancels had stopped, so the package had none of that cycle's tokens or model calls,
  and could name the plan's `accepted` as the verdict of a build that was rejected. The cycle's end now writes the package
  again. So does a reading that finishes after an abort. `POST /api/v1/campaigns/{id}/package` renews an older one.
- **The stored reason a run's correction ended is read back as that run's own.** The record's id was made from the end of
  the task's id, which every run's suite task shares, and an artifact is found by its id alone. So the newest run's record
  answered for the others: 84 of the 92 stored, 47 of them with a record from another project. The id is now the record's
  own, and the vault refuses an id that already names another artifact.
- **The delivered application's capture takes the form its procedure shows.** `--id-from /runs` was refused for an
  application behind a base path, as 243 of the example's 449 FastAPI runs are. A Next.js run got the same reason, and is
  now refused as a stack this capture doesn't boot.
- **A chat reply is said once, and a failed turn is an error** (#3737). The agent streams a reply and then sends the whole of
  it again with its last event, and the runtime took the text of both: every reply was shown, stored and handed to the
  next turn twice. A turn that the agent couldn't answer ended as done, with the failure's sentence stored as its reply.
  Now it ends as an error, which the console shows as one, and nothing is stored.
- **`bootstrap.sh dev-pc` sets up a clean Ubuntu** (#3707). It stopped at the Python step: the pyenv it had just
  installed wasn't on its PATH, and the packages a Python build needs were missing.
  - It installs those packages, `docker compose` by the name Ubuntu's archive has for it, and the `zstd` that Ollama's
    installer needs.
  - A step that fails is named, and stops it. It used to go on, because bash ignores `set -e` where the profile is called.
  - Its Python packages are the versions CI runs, by `ci-constraints.txt`.
  - `squadops doctor`, on every profile, no longer passes a tool whose check fails. With docker and no Compose it said
    `docker-compose found`.
  - A dry run prints every step to the end on a machine that has none of the tools yet, on every profile.
  - `scripts/dev/setup_local_env.sh` is removed. It installed Python 3.11, and the bootstrap had replaced it.
- **`bootstrap.sh dev-mac` stops at a step that fails, and sets up a Mac that already has some of its tools** (#3707).
  Its tool, Python and credentials steps are required as `dev-pc`'s are, and its Python packages are the versions CI
  runs. What had to change for a required step to be right on a Mac:
  - Homebrew is found after its installer ran, and by a second run from the same shell. The installer leaves PATH to
    the next shell, so the step after it had no `brew`.
  - A Docker Desktop that is already installed is left as it is. Homebrew refuses to put its own over an app that was
    installed by hand.
  - Homebrew's pyenv reaches the Python it builds in a shell that never ran `pyenv init`. The bootstrap stopped at the
    virtual environment there, for want of `python3.12`.
  - A Mac whose user declines Docker Desktop ends with its Python environment, and is told that `.env`, the services
    and the models wait for a run that has Docker.
  - A dry run prints Homebrew's installer and Lune's. It used to download the first and run the second.
  - A model list that can't be read is said, on every profile: it was taken for a profile that names no model. On
    `dev-mac` a model that couldn't be pulled is said too. The count of running services is printed without the spaces
    macOS's `wc` pads it with.
- **`bootstrap.sh local-spark` protects a clean Spark's memory on its first run** (#3707, #1178). It read the
  protection's settings with `.venv` before `.venv` was made, took the unread profile for one that declares none, and
  ended with "Bootstrap complete".
  - A step that fails is named and stops it, and its Python packages are the versions CI runs. A model that couldn't be
    pulled is said, and the others are still tried.
  - Its dry run changes nothing. It used to install Lune, and to wait a minute for a LangFuse nobody had started.
- **The developer's brief of the frozen models says what its own stack's module holds** (#3722). It named
  `backend/models.py` to a Next.js product, whose module is `lib/models.ts`. It listed `Run` and `RunCreate` among a
  product's types and then said that they don't exist, in 445 of the 458 calls that carried it since 2026-10-19. It showed
  an optional field like a required one, and left out the request models FastAPI makes from an entity.
  - Each stack now writes its own lines. A test holds them to the file the scaffold generates, on 19 manifests real runs
    authored. `?` marks an optional field.
  - The error contract beside it no longer names `backend/errors.py` to a Next.js product.
  - The analysis of a failed task reads the same lines.
- **The Spark's bootstrap tests pass on a Mac, and a shared script may not use `install -D`** (#3721). The step that
  installs the GPU spec's refresh made its directory with `install -D`, which only GNU's `install` has, in a library every
  profile loads. It makes the directory first, for anyone to read whatever the caller's umask, since the doctor reads the
  refresh without sudo. A Spark gets the same file at the same path. The portability guard refuses the flag from now on,
  so the Linux CI says it.
- **A skillset's version moves when its text does** (#3690, SIP-0116 §4.1). The rule was written and nothing read it: four
  version numbers had named twenty-four different texts, and a requirement reads the version alone. Each version's digest
  is now listed beside the skillsets (`src/squadops/prompts/skillsets/versions.yaml`), and a changed text under an
  unchanged version fails a test that says what to add. `roblox-luau-dev` is raised to 2 and `roblox-studio-qa` to 3,
  with no change to their text. **Deploy with no Campaign live:** both digests move, so a Roblox cycle created before the
  deploy doesn't go on after it, nor does a failed run of one resume.
- **A call that waits for one of the engine's lanes gets its answer** (#3695, SIP-0111 §9za). The production engine runs
  two requests at a time, and a third hears nothing until its turn. After two minutes the adapter gave up on it as a
  silent server, then failed the calls that followed without sending them. It now waits while the engine says requests
  are waiting, up to the call's own deadline. When that page fails or comes too late, the two minutes count as before. A
  proposal that ended on a call the engine never answered says so, and no longer reads as refused.
- **A Next.js request type takes the types its entity declares** (#3727). The frozen `lib/models.ts` typed every request
  field `string`, so `RunCreate.capacity` was text beside a `Run.capacity` and a contract that say a number. FastAPI's
  models had the same fault until #1876. Of 36 delivered apps with such a field, four had a form that posts the number as
  text, and `next build` now says so. An increment on such an app, accepted before this, can't build unless its change
  covers the form's page. So deploy with no Campaign live.
- **A Campaign hears that its cycle was cancelled from outside it** (#3568, SIP-0109 §24fg). `squadops cycles cancel` on
  a Campaign's cycle that waited at a gate told the Campaign nothing. It waited there for good, an approval given
  afterwards left it `building` with nothing running, and a rejection launched the next cycle.
  - The Campaign now reads `escalated`, naming who cancelled the cycle and at which run, and only the owner resumes it.
    A cancel during a run reads the same way, where it read as a failure a delegated supervisor may retry. So does the
    cancel of a repair, after which the Campaign launched the next repair.
  - A cancelled cycle's gate takes no decision.
  - Each cycle records who cancelled it (migration 1055), and its API reading has `cancelled_by`.
  - Deploy with no Campaign live.
- **Two changes of one run at the same moment no longer overwrite each other** (#3767, SIP-0064 §15b, SIP-0067 §11a). A
  run's status and its list of artifacts were read and then written with nothing held between, so a cancel and the run's
  own completion were both accepted, and of two artifacts added together one was lost. The second caller is now judged
  by what the first left. A cancel also refuses a run that has just completed, wherever it is asked from, and a run
  cancelled just before its completion ends as cancelled. Its report, its event and its flow run said that it had failed.
  A person's approval that lands as its gate's time runs out is kept, and the run goes on.
- **A failed run of a cancelled cycle can't be resumed** (#3769). The resume refused a run whose cycle had ended, but it
  never read whether the cycle was cancelled, so the run went on to its end for a cycle that somebody had stopped.
- **Two edits of a squad profile made at once are two versions.** Each read the version and then wrote it, so both took
  the same number, and the later one put back the fields it didn't name. One version could then name two squads in cycles'
  records. The edit is now one statement, and the profile's response says when it was last changed (`updated_at`, empty
  since SIP-0075).
- **Two calls at the same moment no longer leave the deploy without an active squad profile** (#3773). A delete that
  arrived while its profile was being activated went through, and the activation had already turned the other one off,
  so the default that a new cycle's form selects was gone. Of two activations at once, the second one got a server
  error. The later one stands now, and a profile that is being activated can't be deleted.
- **The console creates and edits a squad profile** (#3681). The API refused everything the form sent: it named a
  `profile_id` the routes don't take, and left out the roles each agent serves, which they require. It also left out
  an agent's skillsets, so an edit would have taken them away. The form now shows and sends all of it, says a refusal
  in the API's words, and so do the two other actions on that tab.
- **Chat answers on the production engine** (#3680). An agent's call that names no model asked for the agent's own
  entry's (`agents/instances/instances.yaml`), an Ollama name, over the one the deploy sets. TensorFold refuses that
  name, so no chat turn could be answered since production moved to it. The deploy's setting now wins when it is
  given. On Ollama an agent's service sets none, and nothing changes.
- **An agent running a task reads as busy** (#3682). `squadops agent state` said `idle` in the middle of a cycle,
  because the route answered from a column nothing writes. It reads the agent's active activity instead.
- **Only an administrator puts an agent on duty** (#3679). `POST /api/v1/assignments` asked for a token and no
  scope, so any signed-in account, a read-only one included, could create a duty window, and a run that needs that
  agent is paused. It now asks for `admin:write`, and the two reads for `agents:read`. A test over every registered
  route refuses one that asks for no scope, unless it is listed with what it checks instead.
- **A proposal's request asks for what its checks read** (#3672, #3675). Each mismatch cost a proposal one of its three
  attempts.
  - **A goal-set proposal was told to leave `prd_delta` out,** and a feature without one has been refused since 2.10. It's
    now asked for one that says what the request delivers of its item (SIP-0115 §10i).
  - **An endpoint has to be named with its method,** as `GET /entries`, and only the refusal said so. A third of first
    answers that named an endpoint were refused for it. The request's own example now shows the form.
- **A check that raises no longer ends the doctor** (#3724). Its category is a failed row naming the error and the line,
  and the categories after it still answer. `--check` refuses a category the doctor doesn't have: a misspelled one ran
  nothing and read as "0/0 checks passed", exit 0.
- **A caller refused for what it may not do is in the security audit** (#3665). A valid token without a route's scope got
  its 403, and nothing recorded that it had asked. Now every 403 of the runtime API leaves an `auth.access_denied` record:
  who asked, the method and path, and the missing scope, or the code of the route's own refusal. It never holds the
  request's body or query.
- **The weekly dependency refresh no longer waits to be noticed** (#3526). Its workflow opens one issue, labelled
  `deps-refresh`, that says which branch is waiting or that no refresh could be made, and keeps it up to date. Past 14
  days its title says `OVERDUE`. Older refresh branches are deleted, unless a pull request is open from one. A week in
  which nothing but the date moved pushes nothing. Its commits now carry the account GitHub gives a workflow, which the
  change-control check needs to know them by.
- **Prefect and Redis answer only a caller that presents the deploy's credential** (#3642). Both answered whoever
  reached the box: Prefect with every task's log lines, through its own port, its container's address and the console's
  `/prefect/*` route.
  - Two values are new in `.env`: `REDIS_PASSWORD` and `SQUADOPS_PREFECT_API_KEY`. The next bootstrap or deploy
    generates them (`deploy_credentials.py ensure`), and nothing needs filling in by hand.
  - **To open Prefect's page, give any user name, and the key as the password.** Prefect's own client takes it as
    `PREFECT_API_KEY`.
  - Prefect 2 can't ask for a credential, so the check runs inside its server's process
    (`infra/prefect/require_credential.py`) and every way in meets it. `GET /api/health` stays open and says `true`.
  - **From another machine, open Prefect only over an encrypted private network,** because it doesn't encrypt its
    traffic (`docs/ops/credential_lifetimes.md` §5). Redis's port is now published on the box itself only.
  - **Deploy it with `rebuild_and_deploy.sh all`.** Any deploy recreates Redis and Prefect, and a service still running
    the older definition is then refused by both.
  - **A deploy stops before it starts anything that calls them** when Postgres, RabbitMQ, Redis or Prefect isn't
    healthy, or Prefect isn't shown to run the checkout's check. It prints why, and writes no deploy record.
  - The platform's health reads Prefect with the key. A refused key reads `offline` and says so.
  - The integration tests no longer use a deploy's Redis: one that asks for a password is left alone, and they start
    their own.
- **A deploy says it is complete only when what it started is healthy** (#3653). `rebuild_and_deploy.sh` ended
  "complete" with exit 0 when the rebuilt runtime API or console never became healthy: it started each and read neither.
  - It now waits for each, and reads everything it started once more at its end: the runtime API, the console, the
    agents and the sandbox service. One that isn't healthy fails the deploy, which names it and shows the end of its log.
  - One that crashed after it was started fails the deploy too. It can come back and read as healthy.
  - The other services are still deployed, and the deploy is still recorded, as after a failed build.
- **A deploy writes a newly required credential before it asks Compose about Ollama** (#3654). Compose refuses while a
  value is missing from `.env`, and that read as "this deploy runs no Ollama container". So a stopped one wasn't
  started, on that try or the next. When Compose can't read the deploy's files for another reason, the deploy now stops
  and prints it.
- **A setting that is refused is named in the log, and no value is printed** (#3653). The error printed the settings
  around it as well, which could hold a password or a token.
- **The evaluator image runs Node 24, and an install whose packages exclude its Node fails the build** (#3630). The
  base ran Node 20, which reached its end of life on 2026-04-30, and five of the lock's packages declare a later one
  (Lighthouse 13.5 `>=22.19`; `@axe-core/puppeteer`, `puppeteer-core`, `puppeteer` and `@puppeteer/browsers`
  `>=22.12.0`). npm printed that as a warning on every build, and nothing read it. The base is now Node 24.24.0, pinned
  by digest, and `npm ci` runs with `--engine-strict`: on the old base it fails, naming `@axe-core/puppeteer`. The
  lock, the driver, ruff and the Chromium pin are unchanged, and the base's Debian moves from 12.13 to 12.15. On one
  invented page and lint tree, the old and new images read the same: every page field but the timings, the route's
  ids, and ruff's and ESLint's findings. The evaluator's tag moves to `…-eslint10.12-14`, and a baseline taken on an
  older tag stays that tag's. The evaluator's own `.mjs` tests also run in CI on Node 24.24.0, in a job of their own,
  and a test keeps that job's Node the Dockerfile's (#3631). The regression job runs the two that a Python test
  wraps.
- **A held-out scenario's id says nothing of what it checks** (#3662, SIP-0113 §10al). An id is shown with its outcome, and
  registering a set took any word for one. A set now refuses an id with three letters together, and doesn't repeat it.
  - Removing a stored held-out play's content takes its id too, and the names it was queued under
    (`scripts/dev/withhold_stored_plays.py`).
  - Restoring a backup from before that removal brings the content back, so the restore procedure removes it again.
- **A restored database refuses the other services' roles** (`docs/ops/database_restore.md` §4). A new database lets every
  role connect, the integration tests' included, and the procedure didn't take that away again.
- **The evaluator image's lock moves `semver` from 7.8.5 to 7.8.6** (GHSA-rfgr-cjwv-66j6, a moderate ReDoS in range
  parsing, published 2026-12-15). The dependency audit turned main's run red on its first push after the advisory.
  `semver` is a dependency of typescript-eslint's `typescript-estree` (`^7.7.3`), which parses TypeScript version
  strings, not product input. The lock was moved inside the image's own pinned Node base, by
  `npm update semver --package-lock-only`, and only `semver`'s entry changed. The evaluator's tag moves to
  `…-eslint10.12-13`. Nothing else in the lock moved.
- **The console's gate cards render, and the plan gate's is decided from them** (#3621, SIP-0093 §15g, 93.4's console
  hooks). The run views read a run's `gates`, which the run API never served, so no gate card rendered, decided or
  pending. Both run routes now serve `gates`: each decided gate, and the pending gate its workload holds while the run
  is complete and undecided. Each names the plan gate's review packet and its operator warnings (#950). The card
  decides a pending gate, shows the warnings, and shows the packet on request. It reads a decision's `notes` in place of
  a `reason` no response carried.
- **A Studio script error keeps the staged calls below it, and is attributed through a changed caller** (#3517,
  SIP-0117 R5.55). The provider kept a stacked error's raising frame only, so an error raised in a module the
  candidate didn't change, from the candidate's own new code, was never attributed, and the 2.10 certification's
  second rehearsal escalated on one. The error now carries its staged frames, and the setup attribution admits it
  through the first changed footprint file below the raising one, keeping the raising file for the re-run's judgement.
- **A plan that doesn't parse is refused at the framing gate and re-rolled** (#3513, its framing half). The framing
  gate deferred a plan that didn't parse to the dispatch-time net, so it promoted a plan that couldn't run, and a
  Campaign's plan-review tier read it as naming no file and asked the supervisor. It is now refused with the parser's
  message, like every other mechanical refusal there, and the framing re-rolls told what broke.
- **A cycle cancelled between workloads records its ending** (#3265, SIP-0109 §24ey). A cycle cancelled while none of
  its runs ran, such as a Campaign's abort at a gate, ended no run, so it read `cancelled` with no recorded ending,
  ledger entry or control-log row: 17 cycles on the Spark's deploy. The cancel path now records `cycle_cancelled` when
  no run is queued or running and no ending covers the cancel (migration 2204). A Campaign isn't told it, as it wasn't
  told anything before.
- **A framing re-roll is shown every refusal of the framing so far** (#3514). Each re-roll after a plan-validation
  refusal was shown that refusal alone, so a fault an earlier one named came back two runs later: one increment's
  plan took four framing runs (54 minutes) in the 2.10 certification's second rehearsal. The re-roll's context now
  carries every refusal, each named by its framing attempt, with the latest rejected plan.
- **The remote-execution worker's log names why it didn't run an operation** (#3518). A result that didn't complete
  was logged as `not_executed, accepted`, with its reason only at the runtime, so a refusal on the Mac could be read
  only through the other lane. The log line now carries the reason as the result does.
- **A played repair is never re-run without the envelope its play was dispatched with** (#3519). The repair's
  acceptance re-ran a failed operation on the dispatched (enriched) envelope when it was handed one, and on the base
  envelope otherwise, which lacks what dispatch laid in: the candidate tree, the staged scenario and the place the
  cycle pins. A worker that holds a place refuses a request that pins none (#3511). Without the dispatched envelope
  the re-run is now refused by name, and the next round is told why.
- **A refused play repair's own play is stored and shown to the next round** (#3557, SIP-0117 R5.56). When a repaired
  candidate's play didn't pass, the repair was refused and the next round's analysis read the play before the repair
  again; the re-run's records and console were never stored. In both failed runs of the 2.10 certification's second
  rehearsal the last analysis never read the repaired candidate's play. The re-run's evidence is now kept, the next
  round is shown it as the refused repair's play beside its own, and the plan-defect terminal counts the round as a
  repair never applied.
- **The analysis of a failed play is shown the candidate's source, and the console without its repeats** (#3521,
  SIP-0117 R5.53). The repair of a failed play is aimed at the plan's implementation, and the analysis that steers it
  was shown none of it, with the console's first 1500 characters. In three rehearsal rounds of the 2.10
  certification it named no file nine times, and each repair kept its build's fault. The analysis of a failed
  operation is now shown the implementation files as the candidate tree holds them, the ones the evidence names
  first, up to 48,000 characters, with a file cut or not shown saying so; the console is shown with its repeated
  lines collapsed, by its head and its tail; and a screenshot or other base64 evidence is named with its size.
  `scripts/dev/replay_play_analysis.py` replays a stored round's analysis with the change.
- **A merged change to a squad profile reaches a registry that already seeded it** (#3504). A registry seeded each
  profile from `config/squad-profiles.yaml` once and never read it again, so a merged change to an agent's model or
  budget did nothing on a deploy that had seeded the profile. A start now applies the file's change, as a new
  version, to a profile nobody edited in the registry. One an operator edited is left and named in the runtime's
  log, and `squadops squad-profiles update <id> --file config/squad-profiles.yaml` brings it into step. Migration
  `1053` records the agents each profile was last seeded with.
- **The remote-execution worker drops an idle connection before the runtime closes it** (#3492). The worker's HTTP
  client kept an idle pooled connection for httpx's default 5 s, the runtime's server closes one after uvicorn's 5 s,
  and a call sent as the runtime closed it got no answer: twice in 16 hours on the Mac. A heartbeat survives that; a
  claim's or a result's lost answer costs a play. The pool now drops an idle connection after 2 s.
- **A deploy record names each squad profile's version** (#3504). A profile is seeded from the config file and may
  be edited in the registry, so the file a deploy was built from didn't say which version of a profile ran. The
  record now carries each registered profile's version and the snapshot ref a cycle stores, the deploy's log prints
  them, and a loaded check reads the newest record against the registry.
- **The doctor reads whether the memory watchdog runs beside TensorFold** (#3578). The watchdog's host unit is
  installed by a deliberate step that needs sudo, and nothing read the result: the Spark served on TensorFold from
  2026-10-13 with the unit never installed while the runbook said it was always on. `squadops doctor` now fails
  the `memory` category for a profile whose engine is TensorFold when the unit isn't active, tells a unit that
  isn't installed from one that is stopped, and names the install command.
- **A played failure that repeats is repaired again, not ended as a plan defect** (#3520, SIP-0117 R5.54). The
  correction loop ended a chain as `plan_defect` when a failure repeated and both decisions named a structural
  plan-change candidate, a diagnostic the decision prompt presses for. On a played failure it named one every time,
  so in every implementation run of the 2.10 certification's rehearsal (five runs) a play got one in-run repair,
  with the cause in the candidate's code each time. An operation's assertions are the approved change's criteria,
  so their repeat is now repaired again until the attempt cap. `scripts/dev/replay_plan_defect_rule.py` reads stored
  terminations through the rule as it is now.
- **A scaffold's npm installs resolve to one date** (#3377). A scaffold's `package.json` named its direct
  dependencies and nothing fixed the ones beneath them, so every install took each one's newest release. On
  2026-11-30 a release published two minutes before CI's install turned main red, and a Campaign's baseline and
  candidate could bundle different trees. Both stacks now emit a frozen `.npmrc` with `before=<date>` beside
  their `package.json` (`squadops.stacks.npm_resolution`), it is in the tree every check installs, and the
  rendered Dockerfile copies it before its install. A lockfile isn't used: the sandbox keeps `package-lock.json`
  out of a pinned workspace because an install rewrites it. The date moves with the dependency refresh.
- **The pre-push held-out scan read main's own content when a branch merged main** (#3528). A fast-forward was
  scanned from the branch's last push to its new head, and after a merge of main that range holds everything main
  added in between. On 2026-12-08 a branch that merged 81 of main's commits was refused for a marker whose stored
  form is a common word, in a file main had carried for four days; the branch's own additions scanned clean. A push
  whose new commits merge main is now scanned from where the branch leaves main, as a new or a rebased branch is,
  and a fast-forward with no merge of main is scanned from its last push as before.
- **A realm role's description says what its scopes allow** (#3525). The realm exports described the
  `campaign-supervisor` role as one that can't create or abort a Campaign, after `campaigns:manage` let it do both;
  the agent's and the triage role's descriptions also said less than their scopes. The description an operator
  reads in the identity provider's console is now built from the code's scopes
  (`squadops.auth.role_descriptions`), `test_realm_parity.py` holds the four exports to it, and the realm sync
  brings a role that already exists to the export's text, which a partial import never did.
- **The dispatched flow executor holds its size** (#3542, the 2.11 plan's D6; SIP-0097 §16). SIP-0097 ruled that
  the executor only shrinks, nothing guarded it, and 1,805 lines became 6,114. `test_executor_size_ratchet.py` now
  holds it at exactly 4,071 code lines (comments, docstrings and blank lines are free): a change that grows it
  fails, and one that shrinks it lowers the bound in the same change. A fix that needs more code there moves a
  concern to a collaborator in `squadops.execution` first.
- **The plan-review tier says why it couldn't read a plan** (#3513, the tier's half). An implementation plan that
  didn't parse, a framing run that stored none and a plan with no file were one empty footprint, and the tier told
  the supervisor "the plan names no file" of a plan that named files and had a task depending on a later one (the
  2.10 certification's second rehearsal). The reading now carries the parser's own message, one line, capped at 600
  characters: "the implementation plan doesn't parse: Task 0 depends on task_index 1, …, so its footprint can't be
  read". It still escalates; a plan that parses and names no file keeps its reading.
- **A dev repair's prompt is counted without the sections only a qa repair is shown** (#3489). One contract
  serves every repair, and the budget counted the failing-case frames and the code a suite calls for all of them:
  19,663 characters over on a stored dev repair, and up to 48,000 since #3486. On a 32,768-token model that can
  read memory's budget as nothing and hold the repair. The count and the handler's rendering now read one property,
  `TaskType.repairs_qa_suite`.
- **The doctor says when it couldn't ask Ollama, and no longer calls its models missing** (#3545). The Spark serves on
  TensorFold with Ollama stopped on purpose, and there every run failed three models as "not found" and said to pull
  them. It now warns that they weren't read. Where Ollama is the engine that serves, no answer is one failure that says
  so. A pull it suggests is one the machine can run: a Spark set up from nothing has `ollama` only in its container.
  `docs/ops/host_reboot.md` now covers a stop nobody planned, from the one that met a running cycle (2026-11-05).
- **The doctor reads the box's disk floor** (#3581). `/health/host` reported the Spark under its 150 GB floor and
  nothing read it. `squadops doctor local-spark --check disk` now fails under the floor and names the directories
  that hold the space, largest first: the ones the weekly Docker reclaim never touches. A launch isn't refused
  under the floor. `docs/ops/host_disk.md` says what restores it, who removes a checkpoint and how one comes back.
- **The CLI says what a refusal is** (#3764). It printed a refusal's message and dropped its code, which is what the pages
  that explain refusals go by. `squadops login` dropped the sign-in server's own reason, so an account made without a name
  read `HTTP 400`. A client's secret can come from `SQUADOPS_CLIENT_SECRET`, and no longer has to be an argument that `ps`
  shows to every account. The reviewer's page says what its account needs, and how it signs in from another computer.
- **A call the output budget cut while it was writing is asked again with a larger budget** (#3602). A call that
  spent its whole budget reasoning was asked again with twice the budget since #3498, and one cut inside a file was
  asked again with the same budget and told so. On the served model the build task's second ask ended at the budget
  again in 7 of 29 calls, and in the one dev agent log kept from the 2.10 certification's second rehearsal all 7 build calls
  that ended at the budget were of this kind. The second ask now gets the budget an exhausted call gets, under the
  same two bounds (the provider said the generation ended at its limit, and the window holds the prompt and the
  larger budget), its fact names the budget it has, and it is still asked once.
- **The Docker reclaim brings the build cache to its cap** (#3634). `prune_docker.sh` handed its 20 GB cap to
  buildkit as it was, and buildkit's keep-bytes options count a record's private bytes only and read 20GB as 20 GiB.
  On Docker 29 the cache stayed at 39 GB, and a second run reclaimed nothing. The script now reads each record's size
  and gives buildkit the cap less the shared bytes, which pruning private records leaves where they were. A run that
  leaves the cache over its cap fails, and a cap or a cache record it can't read stops it before anything is pruned.
  Its prune, run by hand on 2026-12-20, took the cache from 33.53 GB to 19.95 GB in one pass and freed 16.1 GB of
  disk.
- **A new SIP's uid is minted on a bootstrapped venv, in the registry's own form** (#3385).
  `scripts/dev/generate_sip_uid.py` imported `ulid`, which no bootstrap installs, so it exited 1 for every author and
  the template's instruction led nowhere. It now prints digits through the indexer's own function (`new_sip_uid`),
  checked against every uid in `sips/registry.yaml`, and it refuses a registry it can't read.
  `scripts/dev/requirements.txt` is removed: its one line asked for a `ulid-py` that the project's own pin excludes.
- **The fail-fast test of a hung reference family reads the refusal on its own clock** (#3418). It read the
  family's refusal window, 0.05 s, on the real clock. On a loaded machine a second bind that began later than that
  called the family again, and a required check went red with nothing wrong in the code. `ReferenceResolvers` now
  takes the clock its families fail fast on, as `TimeBoundResolver` already did, and the test's stands still.
- **The doctor's Python floor on a MacBook or a PC is the project's** (#3660). The `dev-mac` and `dev-pc` bootstrap
  profiles declared Python 3.11, which the project hasn't installed on since #237. `squadops doctor` reads that value
  twice: it passed a 3.11 interpreter, and in a checkout with no venv, a new worktree for one, it offered
  `python3.11 -m venv .venv` as a fix it could run. Both profiles now declare 3.12, as their scripts have installed
  since #217. A test reads every shipped profile through the doctor's own checks against `requires-python`, and holds
  each profile's script to the version its profile declares. `CONTRIBUTING.md` said 3.11 too.
- **The security audit keeps a refusal** (#3761). Every accepted request takes a line, so on the Spark the whole audit turned
  over in four days, each refusal and reviewing act with it. Those are now also written to `runtime-api.acts.jsonl` beside
  it, which accepted requests don't reach. Nothing is recorded less.
- **A waiting merge survives one failed call for its pull request.** `safe_merge.sh --wait` read main and the checks again
  after a failed call, and gave up when the pull request's own reading failed. Its help prints every option again.
- **A pull request that holds code can't be read as documents only** (#3734). CI decides from the list of changed files, and
  with a few hundred of them the answer could turn round: a pipe into `grep -q` fails when its writer is stopped early. A
  required check would then have passed with the integration tests, the install lanes and the scaffold gate not run. No
  pull request here has been that large. Twenty-two other lines had the same pattern, in the pull request check, the
  backup, the bootstrap and others. A test refuses it now in any script where it can fail.
- **A backup made while a Campaign runs is verified** (#3741). The nightly proof restores the dump and compares row
  counts with the database's. It read those after the dump and asked for equality, so a run recorded meanwhile made a
  good backup end in `RESTORE MISMATCH` and the unit fail. It reads them before the dump as well now, and each restored
  count must lie between the two. With nothing writing they must still be equal.
- **A backup is readable by the account that made it, and no other.** It holds what the routes withhold, a held-out
  scenario's steps among it. The files were open to every account, and only the home folder above them kept others out.

## [2.10.0] — 2026-12-08

### Security
- **ws and minimatch in the evaluator's lock** (GHSA-37g9-w4hg-h9qr, high; GHSA-cf2h-pxjq-68xw, high;
  GHSA-c859-jr93-m5j4, moderate): ws 7.5.13 → 7.5.14 and 8.22.0 → 8.23.1, and the `minimatch` override 11.0.1 →
  11.0.10 in `infra/evaluator/package.json`. The audit failed every pull request on 2026-12-01 when they were
  published. Fixed versions exist, so the lock moves rather than the advisories being accepted; the update used the
  image's own pinned Node. The evaluator's tag moves to `…-eslint10.12-11`, with nothing else in the image changed.
- **cross-spawn 7.0.6 → 7.1.2 in the evaluator's lock** (GHSA-ghv9-86vm-4v8m, critical, published 2026-12-01): a
  command injection when spawning batch files on Windows. It's a development dependency of eslint in
  `infra/evaluator/package-lock.json`, and the image is Linux, so nothing here was exposed. The lock is updated rather
  than the advisory accepted, because a fixed version exists. The update used the image's own pinned Node. The evaluator's tag moves to
  `…-eslint10.12-10`, with nothing else in the image changed.
- **An outside account's comment lure is hidden** (#3328): `.github/workflows/comment-moderation.yml` hides, as
  spam, an issue or pull request comment from an account with no connection to the repository when it links to a file
  host, a link shortener, or an archive or executable, and labels the issue `moderation: hidden comment`. It reads the
  comment from the event payload and opens no link. `CLAUDE.md` now says how the lanes treat an outside account's text:
  as data, with no link followed and nothing it suggests run, reported to the owner. This follows a malware lure posted
  on #3324.

### Added

- **A dedicated Studio worker's window can repeat daily** (#3466; SIP-0117 R5.48): an optional
  `SQUADOPS__WORKER__ROBLOX_STUDIO_WINDOW_DAILY`, written `HH:MM-HH:MM`, keeps the window to those hours of each day
  inside its start and end, read in the start's UTC offset; hours past midnight wrap. One restart now covers a period
  of nights. A value that can't be read is refused as `window_unreadable`, and without it the window is the span
  alone, as before.
- **A skills replay runs an answer's client specs** (#3334; SIP-0118 R5.20): `run_authoring_replay.py` never lays
  a client spec into its copy of the product, and runs each on the framework's own runner, on the built change and
  before it. A case can expect `client_specs_pass`, `client_specs_discriminate` or `no_client_spec`. Two cases files
  (`roblox-client-specs@1` and its control) name nothing of any product.
- **A client spec is an artifact of its own type, and reaches no tree** (#3334; SIP-0118 R5.19): a `qa.test`
  emission's `<Name>.client.spec.luau` is stored as `client_spec` and is never written to a workspace, a candidate,
  a tree a suite or a check runs on, or a Campaign's branch. One set
  (`cycles.models.NEVER_IN_A_TREE_ARTIFACT_TYPES`, with the proposal outlet) replaces three lists that disagreed:
  before it, a file of a new type under one of the product's directories would have been delivered. A guard runs
  each path with one and names every caller that writes a tree. A release's records leave a client spec out by
  name. Nothing emits or runs one yet.
- **The framework's runner for a product's client specs** (#3334; SIP-0118 R5.18): `run_client_specs` runs a spec
  against a product's tree from outside the product, on the stand-in for the client's runtime, and writes nothing
  into it. Each test has a place of its own, and the output is the Luau runner contract the findings reader already
  reads. A reading names the runner and the stand-in by digest. The runner and the stand-in live in the Studio
  provider's directory (`client/`), which hands them to the entry point with Script Sync's placements; the stand-in
  moves there from `tests/luau/standins`. Nothing in a cycle calls it yet: binding it at a cycle's seams, where a
  spec is kept and the QA skill's text remain.
  Corrected the same day on the MacBook lane's read: a run of no specs, two specs of one name and a runner outside
  its named files are refused; relative paths are read from the caller's directory; and a run that ends without its
  summary raises instead of coming back as a run.
- **A seeded gameplay defect for the certification** (#3452; SIP-0109 §24ep): the `luau_rule_number_off_by_one` fault
  raises by one the first rule's number a played product's change adds, in its first development emission, and the
  `campaign-increment-source-wrong-rule` request profile declares it with in-run correction on. It passes over what is
  only shown, and leaves an emission with no rule's number unchanged. A diagnostic: it runs as a Campaign of its own.
- **The instrument for #3272's played proof** (SIP-0109 §24en): the diagnostic's thrown client error carries its
  run's own mark, and `scripts/dev/repair_prompt_proof.py` reads whether a repair run's developer prompt holds that
  mark, the error's file and its line, from the stored plays and prompts.
- **A changed Luau script is compiled, and its requires read, before any play** (#3339; SIP-0118 R5.13; the 2.10
  plan's item 11): `luau_compiles` is injected on every `.luau` file a task emits and names the stage that failed:
  syntax, static analysis (a require names a module the tree doesn't hold) or module loading (a module it requires,
  or the script itself when another requires it, doesn't compile or returns nothing). Lune compiles and nothing is
  run. The dev and qa agent images install the pinned Lune from a per-role `pinned-tools.txt`. A require the reader
  can't follow is left unread and never fails.
- **The `dev-mac` profile declares Lune** (#3334; SIP-0118 R5.11): the bootstrap installs the pinned release with
  `scripts/dev/install_lune.py`, and `squadops doctor dev-mac` checks it, so the harness's Luau tests run on a Mac
  instead of skipping. A test holds every profile that runs the installer to declaring Lune, and the reverse.
- **A client script runs headless under Lune** (#3334; SIP-0118 R5.16; the 2.10 plan's item 5, its third part): a
  stand-in for the client's runtime (signals, a stepped task scheduler, frames, input, tweens, remotes) over Lune's
  own instance tree, with an invented game's HUD script driven through it in CI. A squad's QA can't use it on a
  product yet: how it reaches a product's own loader is the owner's ruling.
- **The harness's other five programs run under Lune** (#3334; SIP-0118 R5.14; the 2.10 plan's item 5, its second
  part): `identity`, `script_marks`, `sync`, `baseline` and `map` are run by the regression suite, entered at the
  `place` functions the worker calls them through, so each program's answer is read by its own reader. The stand-in
  datamodel can be written to and keeps a place, and its `_G`, between calls.
- **The harness's observe program is run under Lune by the regression suite** (SIP-0118 R5.11; #3334, the 2.10
  plan's item 5, its first part). The text the worker sends to Studio is run unchanged against a stand-in
  datamodel (`tests/luau/`), in 20 cases over the observer's whole answer vocabulary. One case puts #3298's defect
  back, a player's character walked as a child, and shows the read goes absent. Lune is one release pinned by
  sha256 in `scripts/dev/install_lune.py`; CI installs it and fails without it, and the `local-spark` profile
  declares it.
- **A lesson's replay check runs over the API** (SIP-0110 §5aw; #3205's fourth slice, the 2.10 plan's item 9):
  `POST /api/v1/projects/{project_id}/replays` starts one from envelope ids, lesson revision ids, a held rubric and
  the generations, and `GET …/replays` and `GET …/replays/{replay_id}` read them. A new scope, `memory:replay`,
  guards all three; the admin and campaign-supervisor roles hold it. It drafts no lesson and approves none:
  promoting a lesson stays `memory:approve`, the owner's alone.
- **The runtime can run a lesson's replay itself** (SIP-0110 §5av; #3205's third slice, the 2.10 plan's item 9). A
  request names its cases by envelope id, its lessons by revision id, a held rubric and its generations; the lesson
  texts and their evidence are read from the store. The runtime plans it by evidence time, records it, and sends
  each scheduled authoring as a `memory.replay_authoring` task to the agent of the case's role, which runs it on its
  own handlers. It settles `completed`, `interrupted` (an agent stopped answering, or the runtime stopped or
  restarted) or `failed`. The rubrics are now package data. No route starts a replay yet.
- **A store for replays an API client asks for** (SIP-0110 §5au; #3205's second slice, the 2.10 plan's item 9):
  `memory_replays` (migration `1795`) and five methods on the memory store's port. A replay keeps its frozen
  manifest, who asked, its records and how it ended: `completed`, `interrupted` (the runtime restarted or the agent
  was recreated: never the model's answer) or `failed`. It settles once, so a late answer can't overwrite an
  interruption. Nothing writes one yet: the dispatched run and the routes follow.
- **Engine-arm readings count thinking runaways, and a tuning round is read by seam** (2.10 Phase 0, #3310):
  `engine_arms.py compare` reports each arm's truncations and its runaways (a reply cut at its cap with every token
  spent on thinking, SIP-0111 §4), which the Flash Next selection guide compares. `engine_arms.py tuning` reports
  each seam's pairs, net validity loss, truncations and runaways, for the model comparison's plan-writing screen.
- **Three tuning recipes for TensorFold 1.3.7 on the 27B** (2.10 Phase 0, Arm B's tuning stage): each changes one
  setting of `candidates/qwen27b-nvfp4-tf137-parallel2.yaml`. `…-mtp3-…` drafts with the checkpoint's own MTP head,
  `…-cache0-…` turns the prompt cache off, and `…-think4096-…` sets a thinking budget, as a side reading only. None
  is frozen, and no counted run serves one.
- **Three tuning recipes for Flash Next on TensorFold 1.3.7** (2.10 Phase 0, Arm C's tuning stage): each changes one
  setting of `candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`. `…-mtp3-…` sets the MTP head's draft depth to 3,
  `…-cache0-…` turns the prompt cache off, and `…-think4096-…` sets a thinking budget, as a side reading only. None
  is frozen, and no counted run serves one.
- **A tuning reading and a drift reading for engine arms** (2.10 Phase 0, #3310): `engine_arms.py tuning` reads a
  tuning round across two arms, paired over the envelopes both ran: the median wall-clock and first-token ratios,
  truncations, failures, and validity when every pair was scored. An envelope only one arm ran is named.
  `engine_arms.py drift` reads one arm's panel, start against end, from its two folders. The qualification read its
  drift by hand.
- **The engine comparison's readings** (2.10 Phase 0, #3310, #3392): `engine_replay.py plan --excluding` plans the
  held-out envelopes an earlier plan didn't run and names any it reuses. Each TensorFold row keeps the engine's own
  drafting account, and `engine_arms.py compare` reads each arm's accepted share, tokens and milliseconds per round,
  and two engines' aggregate rates. The account is read in both engine lines' shapes: 0.6.6 sends one `tensorfold`
  object, and 1.x sends its counts as `speculative` and its times as `seconds` and `prefill_seconds`. As first
  merged, the reader knew 0.6.6's names only, so a 1.x arm would have read as no drafting at all.
- **Flash Next's candidate recipe** (2.10 Phase 0, Arm C; SIP-0111 §9u):
  `infra/tensorfold/recipes/candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`, the MLX 4-bit checkpoint with its MTP
  head on TensorFold 1.3.7, served id `flash-next-tf-mlx4`. It's upstream's measured native-CUDA path on a GB10, at
  75.8 GiB. It's a candidate, screened by a measure-only switch.
- **A measure-only engine switch** (2.10 Phase 0, SIP-0111 §5.6): `engine_switch.py to-tensorfold RECIPE --measure-only`
  holds the box, stops the old engine, then starts and verifies the candidate: its served id, window, command line
  and a healthy generation. The clients aren't moved, so it skips step 7's generation through an agent's adapter.
  The adapter refuses an unfrozen candidate's served id, so step 7 would fail Flash Next's screening for being
  unfrozen, not for how it serves. The record says `clients_held`. A failure restores the recipe that served, clients
  and all, and the switch back moves the clients as usual.
- **A native TensorFold image can be installed beside the qualified one** (2.10 Phase 0, #3310): a recipe naming
  `native: {version, source}` is built from upstream's own Dockerfile at its pinned commit. That build installs the
  signed 1.x release archive and stops on any checksum or signature mismatch. The recipe's `fetch_image` fetches the
  checkpoint, since the native image has no Python. The first such recipe,
  `candidates/qwen27b-nvfp4-tf137-parallel2.yaml`, mirrors production's except for the engine and one flag,
  `--no-update-check` (SIP-0111 §9t).
- **A held-out plan can run a seeded share of its split** (2.10 Phase 0): `engine_replay.py plan --keep 0.5 --seam-floor 20
  --panel-per-cell 1` keeps a seeded share of each stratum, tops each seam back up to its floor, and sizes the drift
  panel. All of it is recorded in the plan, whose sha256 is posted before the first call. It's the owner's seeded-half
  ruling for the parallel-2 qualification.
- **An experiment's arms and a verification set name the engine they ran on** (#3340, part 2; SIP-0113 §10af):
  - **The replay arm:** `engine_replay.py run` records the TensorFold container's identity in each arm's manifest, and
    refuses when the engine isn't serving the recipe its `--recipe` names.
  - **The reader:** `engine_arms.py` names both arms' identities, refuses a streams reading across two engines, and
    reads validity paired: the net loss is at most `max(1, ⌊margin · n⌋)`, overall and in each seam.
  - **The split:** `select` gains `--captured-after` and `--seam-floor`.
  - **The driver:** the verification-set driver records the running recipe, and a counting roll's preflight refuses
    an engine its set's `frozen_engine` doesn't name.
- **The proposal seam reads a map of the place** (#3332, part 1; SIP-0117 R5.39; the 2.10 plan's item 3): a Campaign
  proposal given a place's map is shown it: each declared state, each instance with whether it's shown and
  actionable there, and each value with its type. Its scenarios are checked against it before a person reads
  them. A path no state holds in the observation's context, a click on a control no state lets a player act on,
  and a comparison of another type than the value's are each returned to the proposer by name. A proposal names
  what its footprint adds in a new `adds` field. A map read on another tree fails the task. The read that writes
  the map (part 2) and a Campaign obtaining one per baseline (part 3) follow.
- **The Studio worker reads a state of the place's map** (#3332, part 2; SIP-0117 R5.39): `read_place_state` plays
  a declared state's route as its scenario's setup, then reads the session in the server and the client. It records
  each instance, whether it's shown and actionable, and each value's type. `scripts/dev/studio_read_place_map.py`
  reads a place's states by hand into a map named by its committed tree. Read live on Tower Ascension's baseline,
  the map holds about 13,000 instances in each of three states. Against it, #3298's hand play's failed click is
  refused before any play.
- **A proposal on a mapped place is given its map** (#3332, part 3; SIP-0117 R5.39, SIP-0118 R5.9): a new game
  contract, `game.place_map`, which `roblox-studio-qa` version 2 offers and the Roblox development profile needs.
  At provisioning, the product's declared states (`.squadops/place_states.json`) are read through the runtime's own
  port. A stored map is reused only on the same tree, states and worker tools. A state not reached fails the run as
  infrastructure, and a product that declares no states fails it before the proposal is generated. The proposer is
  shown a selection of a whole place's map, within 30,000 characters, and told what it leaves out. The check still
  reads the whole map.

- **The proposal seam refuses the shapes 2.9's rulings returned by hand** (#3338; SIP-0109 §24ej; the 2.10 plan's
  item 10). Each is returned to the proposer by name, before a person reads the proposal:
  - a feature with an empty `prd_delta`;
  - on an element the footprint adds, a `not_equals`, a setup action that needs it, or a precondition on it;
  - a named reading that repeats its own wait after a held key.
- **Held-out replay at N concurrent streams, and a reading of one engine arm against another** (#3352, 2.10 Phase 0):
  - **`engine_replay.py run --streams N`** sends the plan's calls N at a time, each stream taking the next in order. Each
    row records its stream and its span on the arm's clock.
  - **`scripts/dev/engine_arms.py compare`** reads a candidate TensorFold recipe against a reference: speed and validity,
    under `engine_gates`' rules (every planned call, cache hits left out of the speed median, intervals by envelope).
  - **`engine_arms.py streams`** reads an N-stream arm against the same calls at one stream: aggregate throughput over the
    arm's span, each call's latency ratio, time to first token, and each stream's token share.
  - Every bar is an argument with no default, because the pre-registration sets it. `engine_gates.py` is unchanged, as
    2.3's reader.

- **A scenario can compare a reading with an earlier one** (#3331; SIP-0117 R5.41; the 2.10 plan's item 2):
  - `take_reading` keeps a named reading;
  - an assertion compares with it as `changed`, `unchanged`, or `changed_by` within a band, per second of the
    measured elapsed time if asked;
  - text is numbered only as `as` declares;
  - the record names both readings, and the elapsed time with its error bound;
  - two play sessions are never compared.

  A stuck value fails, where a single read at a fixed time passed it.
- **A scenario can walk the character to a named instance** (#3330; SIP-0117 R5.40; the 2.10 plan's item 1):
  - `move_to_instance` arrives within a stated tolerance in three dimensions, recording the target, where the
    character ended and the distance. A walk that stops short is told apart from a deadline;
  - `move_until` arrives when a declared reading holds, for a target behind a transition such as a teleport, and
    records where the character stood when it held;
  - either fails the setup naming its target. The reader stays `roblox-studio/1`, and each play names the
    vocabulary's content digest.

- **A proposal marks its main outcome, declares what it can't check, and the ruling accepts each gap**
  (#3335, #3336; SIP-0109 §24ek, SIP-0117 R5.42; the 2.10 plan's items 6 and 7):
  - a feature marks one requirement as its main outcome, which on a goal set names the request's own backlog item;
  - effects the checks can't prove are declared as `gaps`, never checked weakly, and a gap on the main outcome is
    refused;
  - an approval accepts each gap by id (`--accept-gap`), and the ruler reads the main outcome first;
  - a criterion that needs more than one player is refused, since no check plays a second client yet.

- **A play keeps a screenshot after each step, tied to its play** (#3333; SIP-0117 R5.43; the 2.10 plan's item 4):
  - Studio's own view is captured, with the player's GUI, and re-encoded to fit the evidence limit;
  - an index names each screenshot's source revision, place baseline, scenario, play session and digest, and a
    screenshot that isn't its play's is refused;
  - a failed capture never fails the play;
  - screenshots are private evidence, withheld from Release records.

- **A Campaign's first-pass figure leaves out every proposal a lesson would contaminate, and names it** (#3297;
  SIP-0110 §5as; the 2.10 plan's item 12):
  - a lesson counts as contaminating when it was drafted from the proposal's item, replay-checked on it, drafted from
    or checked on cases no record vouches for, or never evaluated on another item;
  - `scripts/dev/campaign_first_pass.py <campaign>` prints the figure, its `n`, the all-in count (never the claim)
    and each exclusion;
  - an approval's replay check names the runs its cases came from.

- **The increment's ruler reads each footprint path against the product** (#3181; SIP-0109 §24el): a literal path
  reads held or new, and a glob reads the count of files it matches. A new file isn't refused. A new path names the
  held files that share its file name (#3382).

### Changed
- **The Roblox squad's proposal author has an output budget of 24,576 tokens** (#3494; the owner's decision of 2026-12-07). Every role on `game-dev-roblox` had 12,288, and on this model reasoning counts against it. In the 2.10 certification's counted Campaign, 18 of the author's 24 calls on one backlog item spent the whole budget reasoning and wrote nothing; replayed at 24,576, both calls finished. The other roles keep 12,288, and the prompt keeps 40,960 tokens of the window.
- **A call that spends its whole output budget reasoning is asked again with twice the budget** (#3494). The re-ask repeated the same call with a note to reason less; in the 2.10 certification's counted Campaign that second call wrote something 2 times in 10, and replayed at twice the budget both calls finished. The larger budget is bounded by what the model's window leaves after the prompt, and is given only where the provider reports how a generation ended; elsewhere the re-ask is as it was. The re-ask's fact names the budget it has. Every role gets it, so two squads on one model are still asked under one rule.
- **An approval that cites a stored replay is checked against it** (SIP-0110 §5ax; #3205's last slice, the 2.10
  plan's item 9): a replay check whose reference is `replay:<id>` is refused unless that replay is the project's,
  completed, ran the revision being approved and authored at least once with the lesson handed in. An interrupted
  or failed replay can't stand as the check. Any other reference is free text, as before.
- **The authoring replay's agent-side code is the framework's** (SIP-0110 §5at; #3205's first slice, the 2.10 plan's
  item 9): `squadops.capabilities.handlers.authoring_replay` and `authoring_reconstruct`, in every agent image, where
  it was two scripts copied into the container. The scripts stay as the host tools' entry points and import the
  framework's functions, so they need an image built from this commit or later. No behaviour changes.
- **2.10's Phase 0 ended at the owner's decision: production keeps the 27B on TensorFold 0.6.6** (SIP-0111 §9z,
  ruled 2026-12-03: "let's stick with 27b on 0.6.6; we can revisit later"). Neither candidate was eligible on its
  frozen recipe (§9w, §9y). The upgrade to TensorFold 1.x is unplaced on SIP-0111's ledger, and the 2.10 plan, the
  portfolio and the ROADMAP say so. Nothing is switched: production served throughout. 4 and 8 streams and the Group
  Run comparison didn't run.
- **The model comparison's counted run is recorded: Flash Next on TensorFold 1.3.7 isn't eligible on its frozen
  recipe** (2.10 Phase 0, Arm C; SIP-0111 §9y). On 144 held-out envelopes against the 27B on 0.6.6: 13 answers cut
  at the cap against 1 (11 of them with every token spent on thinking), 110 first answers passed against 118, a
  first token 1.36 times slower, and a median wall-clock ratio of 1.003. The selection guide prefers the 27B.
  Production is unchanged, and the choice among the three paths is the owner's. The record is
  `docs/plans/verification-sets/2-10-phase-0-flash-next-comparison-record.md`.
- **Flash Next's recipe is frozen for the model comparison's counted run** (2.10 Phase 0, Arm C; SIP-0111 §9x):
  `candidates/flash-next-mlx4mtp-tf137-parallel2.yaml`, with no flag changed. Its plan-writing screening passed (16
  of 17 against the 27B's 15 on 0.6.6). On all 35 tuning envelopes it passed the same 28, at a median wall-clock
  ratio of 0.919 and a first token 1.37 times slower. The draft-depth variant's recipe is removed: 1.3.7 refuses
  `--mtp-drafts` for this checkpoint family. It isn't production's recipe, and the adapter doesn't serve its id. The
  record is `docs/plans/verification-sets/2-10-phase-0-flash-next-comparison-tuning-record.md`.
- **The engine comparison's counted run is recorded: the 27B on TensorFold 1.3.7 isn't eligible on its frozen
  recipe** (2.10 Phase 0, Arm B; SIP-0111 §9w). On 144 held-out envelopes against 0.6.6, its first token is 1.84
  times slower, which fails that bar; it's 1.037 times at one stream and 0.953 of the throughput at two, both
  tradeoffs; and three more bars failed as registered, each on a handful of answers. Its sharing, memory and
  drift panels passed. Production is unchanged, and Flash Next is read by its own run. The record is
  `docs/plans/verification-sets/2-10-phase-0-tf137-comparison-record.md`.
- **TensorFold 1.3.7's recipe for the 27B is frozen for the engine comparison's counted run** (2.10 Phase 0, Arm B;
  SIP-0111 §9v): `candidates/qwen27b-nvfp4-tf137-parallel2.yaml`, with no flag changed. On 15 tuning envelopes it
  took the same total time as 0.6.6 (a median ratio of 1.050) and lost no validity; a prompt-cache variant read the
  same and an MTP-drafter variant was 1.7 times slower. It isn't production's recipe. The tuning record is
  `docs/plans/verification-sets/2-10-phase-0-tf137-comparison-tuning-record.md`.
- **Production's parallel-2 recipe is qualified, frozen and pinned** (2.10 Phase 0, #3353): it passed every bar of
  the approved pre-registration at one stream and at two. At one stream it was 1.007× the single-stream recipe's
  median time with no task lost. At two streams it gave 1.63× the aggregate throughput, at 1.21× each call's median
  time, with no task lost, an even split between streams and at least 76.6 GiB free. The record is
  `docs/plans/verification-sets/2-10-phase-0-parallel2-qualification-record.md`, including one deviation in the
  drift panel and how it was read. `candidates/qwen27b-nvfp4-parallel2.yaml` is frozen in place, and the Spark's
  bootstrap now pins it, so a re-bootstrap no longer moves production back to one stream. The single-stream recipe
  stays frozen as the control (SIP-0111 §9s).

- **The skill replay's judge reads what the gameplay replays needed** (#3337; SIP-0118 R5.10; the 2.10 plan's item 8):
  - a check that compares two readings is judged on before-and-after pairs, and one compared against single readings
    reads not judged, with why;
  - an authoring about something other than its case reads `off_case`;
  - the cases `roblox-skills@6` and `@7` add two invented gameplay cases;
  - three replays found the strategy skill's proposed gameplay text gave no measurable gain, so the skill is
    unchanged.

### Fixed
- **The failure analysis is shown a failed play's outcome and script errors, and not its provenance**
  (SIP-0117 R5.52, #3515). It was shown the head of the play's stored reading: the tool's versions and digests
  were inside its 1500-character window, and the play's status and the errors its scripts raised were past the
  cut. In the 2.10 certification's second rehearsal the analysis took a provenance field for the cause of a
  failure and the run ended as a plan defect. The stored record is unchanged.
- **A play re-run inside a run carries the place its first dispatch pinned** (SIP-0117 R5.51, #3511). After a
  repair, a failed play is re-run on the repaired tree. That re-run's request pinned no place, so a worker that
  holds a place refused it before the editor was touched, and no in-run repair of a play could be shown to work.
  The 2.10 certification's second rehearsal found it. The re-run now carries the place with the rest of what the
  operation is.
- **A Studio walk that stops short of its target is asked again from where it stands** (SIP-0117 R5.50, #3508).
  `move_to_instance` asked the engine's navigation once, and failed the play's setup at the first stall. One target
  was reached in four walks of six from the same setup. A stopped walk is now asked again up to twice inside its own
  deadline, and the play log lists each ask. A walk that stalls on every ask fails as before, saying so.
- **A Campaign paused on skill stops says which skill stopped its proposals, and on what line** (SIP-0109 §24ew,
  #3496). §24ev pauses a Campaign at the second proposal in a row that a skill stopped, and the pause named only
  the limit. The line saying what was refused was on each run's loop summary.
  - A cycle that ends `skill_stopped` records `<skillset>/<skill>: <the line>` as its ending's detail, read from the
    run's terminal decision at the completion boundary.
  - The decision row carries it as `ending_detail`, and the pause's question quotes it and says the backlog's next
    item is the one the stopped proposals were written for.
  - Still open in #3496: the backlog's view says nothing of the stop, and the pause doesn't abandon the item.
- **A scope or footprint entry with `**/` covers the folder's own files** (SIP-0109 §24ex, #3493). `**/` now
  stands for zero or more directories, as in gitignore and a shell's globstar: `tests/**/*.spec.luau` covers
  `tests/a.spec.luau` as well as `tests/unit/a.spec.luau`. The match was `fnmatch`, which needs at least one
  directory there, so a scope written to cover every test file under a folder refused the ones directly in it.
  A product's reserved paths and an acceptance check's glob already read it this way; the three now agree. No
  entry is narrowed.
- **The Roblox dev skills teach general practice, and the scenario skill stops where no play can prove a change**
  (SIP-0116 §17ae; #3480, #3496). The gameplay skill, the shared Luau conventions and the QA loader skill no longer
  carry one product's folder layout, file suffix or module paths: a project's mapping is read from its project file
  or its instructions.
  The scenario skill says which instances hold text. Where everything a change does holds only in a state no
  scripted action reaches, it stops with `no scenario:` and its reason; it used to lead to a headless criterion
  alone, which no rail accepts on a main outcome. Replayed as `roblox-skills-v8-general-8fac` on cases version 8:
  every case met in the last replay is still met.
- **A deploy says when a registered squad profile isn't the config file's** (#3504). A registry seeds each
  profile from `config/squad-profiles.yaml` once and never reads it again, so a merged change to a profile's agents
  didn't reach a box that had seeded it: on 2026-12-08 a deploy left the Roblox squad's proposal author on its old
  output budget with every loaded check passing. `verify_loaded.py` now compares each declared profile's agents
  with the registry's and names the differences by agent and field. The change itself is still applied by a
  person, through the API.
- **A Campaign pauses when a skill stops its cycles twice in a row** (SIP-0109 §24ev; #3496). A cycle a skill stopped
  goes to a new proposal shown the skill's line, counted toward no limit. A stopped proposal names no backlog item,
  so on a goal set the same item was asked for again, and an item the skill's rule refuses would have been proposed
  until the cycles ran out. The first stop still gets its proposal. The next stop in a row, past the retries a
  failed proposal gets, holds the launch, paused by `skill_stops_in_row`, for the owner's word.
- **A Studio worker registers the place it holds** (#3481, SIP-0117 R5.49 part 2). Cycle creation, dispatch and the
  queue count only a worker holding the Project's place, so a Project whose place no worker holds waits for one,
  before any proposal is spent. The worker's own check stays the authority, and `squadops workers show` names the
  place.
- **A Studio worker refuses a play for a place it doesn't hold** (#3475, SIP-0117 R5.49). A Project's place states
  (`squadops.place_states/2`) name the place it plays on; every play's request carries it from the configuration
  revision the cycle pins; the worker refuses a request that pins another place, or none, before Studio is touched;
  and a Project that pins none is refused at cycle creation. Before this, a second Roblox Project's play could run on
  the first one's place and report a result.
- **A `qa.test` prompt and its repair show the file the task names, whatever its size** (#3486). A suite's prompt showed a file its task named only up to 16,000 characters, the cap set for a file a suite imports; past that it gave the file's name and size. A plan named one config file of 26,529 characters for a spec that asserts nineteen of its values, so the values were invented on the first writing and on each of three repairs, and the 2.10 shakeout of 2026-12-06 ended with nothing delivered. The files a task names are now shown whole while together they fit half of what a prompt shows of a product (48,000 characters), smallest first; one that doesn't fit is named with its size. A file reached only by an import keeps the 16,000 cap. A qa repair is shown the same files by the same rule: it carries the plan's sources for the failed task, which it didn't before, and reads the task's words.
- **A revised proposal is shown its change request as it was authored** (SIP-0109 §24eu, #3493). A revision was shown the stored request, which carries the fields the framework derives and, on a product, each criterion's own test file at the end of the footprint. An author that kept those lines was refused for them, twice in one run of the 2.10 certification's counted Campaign, and the run failed. A revision is now shown the request without them, and a footprint that names a criterion test file the framework places is accepted as the request without it. The scope refusal now says to leave a criterion's own test file out.
- **A fresh proposal is shown what a returned proposal observed** (#3483). After a proposal's revisions are spent, the next proposal was shown each unapproved proposal's ruling and its criteria's statements, and nothing of where a criterion looked. Each criterion is now shown with its surface, and a scenario criterion with what its named check read. Found on the 2.10 shakeout of 2026-12-06: a returned version's scenario read the right instance, and the fresh proposal after it read the wrong one again.
- **Two Roblox skills no longer carry a private product's own names** (#3470; SIP-0116 §17ad). The QA skill's
  worked example was the opening of one of the product's spec files, and the shared Luau conventions skill used its
  module names and one of its log lines. Both are rewritten on an invented mechanic. Versions 1 and 2 of the skills
  replay's cases file, which each named one of its source files, are held outside the repository with version 3.
  Given `--product-checkout`, a skills replay now also reads every file of the repository's skills, counts a
  product's module names as its facts, and stops before anything runs when a skill carries one.
- **A scenario's declaration is no longer written into the product's tree** (SIP-0109 §24es, #3468): delivery
  wrote each scenario criterion's declaration into the candidate, so an accepted increment's commit, and the review
  request pushed from it, would have stored a SquadOps file with the product. Acceptance now reads the declaration
  from the approved change request, and a squad's write under the scenario directory is left out and named. The
  live reading on a Campaign's branch is owed at the certification's first rehearsal.
- **CI installs Lune for a prose-only pull request too** (SIP-0118 R5.20's follow-up): the prose lane selects whole
  test files by what they name, and #3460 put tests that run Luau in one it selects. The install ran only for a
  diff that holds code, so every prose-only pull request after #3460 failed at those tests' setup. A guard now
  holds the install to both lanes.
- **A failed task's evidence no longer shows a model an artifact that reaches no tree** (#3334; SIP-0118 R5.19):
  the list of a failed task's artifacts, which the failure analyzer's prompt reads and a repair's prompt names,
  leaves out a client spec and the proposal outlet's block. Neither is a file of the suite, and neither was judged.
- **A `qa.test` that emits only a client spec no longer passes as having a suite** (#3334; SIP-0118 R5.19): the
  task's presence check, and its check of the files a plan names, read the suite's files only. A client spec's name
  holds "test", so one alone counted as the suite's test file. Found by the MacBook lane's read of #3458.
- **The repair-prompt proof's reader finds a run by the id its tasks carry** (#3272; SIP-0109 §24eq): it worked out
  the run's mark and selected the failed run's plays from the whole run id, where a task's id holds its first
  twelve characters. On the proof's second launch it counted no play and exited 1 on records that held the error
  in every play. The proof's pre-registration records the correction as amendment 7c.
- **A place's states are kept with the Project, and a Project that declares none can be proposed on** (#3443;
  SIP-0117 R5.46; SIP-0112 H.40): the states a place's map is read in were a file in the product's repository, and a
  product without it failed every proposal before its generation. They are now `technical.place_states` in the
  Project's Development Configuration, refused when recorded if the map's read would refuse them, and nothing is read
  from the product. With none declared the map is read at the start of a play, and says so.
- **A skills replay starts from a capture taken with its skills** (#3435; SIP-0116 §17ac): every capture since the
  skillsets shipped holds its skills, and the replay refused each as "no baseline", so a skill could only be
  replayed on older prompts. The baseline is now the capture less its skills, the skills arm is handed the image's
  own, and the validity record says how the baseline was made. An arm whose task ends before its model call is
  refused with the handler's reason.

- **A place map's start read may assert nothing; a play still may not** (#3442; SIP-0117 R5.47): a scenario with no
  assertions is admitted only when its caller says so, and the Studio provider says so for `read_place_state` alone,
  whose start read's condition is the play's own start wait. A play's scenario that asserts nothing is refused before
  Studio is touched, and the result check reads a named assertion only when the scenario declares some.

- **The scenario skill's worked examples name an invented game** (#3410; SIP-0118 R5.12): a public skill named the
  private product's screens and stats. It now uses invented names, and tells a proposal to take every path from its
  own product's map.

- **The Lune installer says when its destination isn't on PATH** (SIP-0118 R5.11): it installs into `~/.local/bin`,
  which a stock macOS shell doesn't search and Ubuntu's adds only at the next login. A fresh bootstrap then left `lune`
  unfound with nothing said: the doctor failed a required tool and the Luau tests skipped. The message names the
  shell's start-up file and the line to add, and the bootstrap shows it.
- **A correction whose script doesn't compile is no longer retested by a play** (#3430; SIP-0118 R5.15): the
  verifier recorded a repair's failing injected check and rejected nothing on it, and a play's task has no typed
  criterion, so the retest decided. A check can now declare that it holds a repair to its own files, and
  `luau_compiles` does: the patch is refused with the stage, file and line, and the play isn't dispatched again.

- **A Studio relaunch no longer unproves the worker over tools it never calls** (#3425; SIP-0117 R5.45): the proof's
  tool digest covers every tool's name and the definitions of the tools the worker sends. On 0.749 four unused tools
  changed between two launches, with nothing installed.
- **A lesson's replay goes to the agent that captured its case** (SIP-0110 §5ay; #3205, the 2.10 plan's item 9).
  The first live replay through the route was refused, "no agent serves role strat": the runner asked the deploy's
  squad profile for the role's agent, was handed the squad-profile store in its place, and no one profile would
  have been right anyway, since each cycle names its own. Each role's cases now go to the agent their envelopes
  name, and an envelope that names none is refused at planning.
- **A correction that leaves a played candidate as it was isn't followed by a replay** (#3309; SIP-0117 R5.44; the
  2.10 plan's item 11, taken with it). A correction round used to answer "continue" for a played task, which
  dispatches the play again on the same tree. In the 2.9 window's case 1, two repairs wrote no file and each was
  followed by a replay that read the same error. Now a setup failure's play is given back unverified, with
  `repair_not_applied` in its kept `setup_attribution.json`, and an executed failure goes to its next round on the
  reading in hand. The Campaign's repair cycle is told when the run's own correction left the candidate as it was. A task that
  authors its own work is re-dispatched as before.
- **The skills replay's public cases file no longer names the private product's structure** (#3378; SIP-0116
  §17ab). Three cases that name one of the product's source files or one of its screens moved, unchanged, to a
  cases file held outside the repository, run with `--private-skill-cases <path>` and pinned in the manifest by its
  text. The repository's file is `roblox-skills@5`. Given `--product-checkout`, the runner now stops before anything
  runs when the repository's cases file carries one of the product's file paths, a name its code gives by a
  literal, or a line its code holds, and names the cases by count, never the fact. Git history still holds what
  was removed.
- **A repair cycle is shown what stopped the failed cycle's plays at setup** (#3272; SIP-0109 §24em). Its brief said
  only that those checks were unverified (`evaluator_gap:setup_failed`). It now carries, for each play that stopped
  at setup, every script error the play's reading named, with file and line, and what the run's attribution read:
  held, or each condition that didn't. An attribution that didn't hold is shown as not holding, never as the
  change's fault. The played proof, a repair fixing a fault left in its own candidate, hasn't been run.
- **The engine switch fails at once when the engine refuses its command line** (#3405): Docker reports a container
  in a restart loop as running, so on 2026-12-02 a recipe whose flag TensorFold 1.3.7 refused held the switch for its
  whole 2,400-second ready timeout, with production's engine down. The ready wait now reads the container's restart
  count, fails on the first poll, and puts the engine's own last lines in the failure.
- **A resumed replay arm's throughput is read over each run's own clock** (2.10 Phase 0, #3310): a call's times are
  on its run's clock, which starts again when an arm is stopped and resumed. `engine_arms.py` read the span as the
  last end less the first start across all rows, so a resumed arm's tokens were divided by one run's span and its
  throughput overstated. Runs are now told apart by where their clock began, and each run's span is summed. A
  reading says how many runs each arm had, and how many planned calls each never ran. No recorded arm was
  resumed: the parallel-2 qualification's readings are unchanged.
- **An engine switch to a recipe it can't read changes nothing** (SIP-0111 §9q): a recipe that is missing, isn't
  YAML or lacks a pin is now refused before anything stops. Before, the failure path restored the recipe that was
  serving, stopping and restarting a healthy engine. That happened on 2026-12-01, from a checkout one merge behind.
- **An engine switch refused for a busy box changes nothing** (SIP-0111 §9q): the refusal is now recorded as `refused`,
  with nothing stopped or restored. Before, its failure path fell back to Ollama and stopped the TensorFold that was
  serving. That happened on 2026-11-30, when an escalated Campaign held the box.

- **A run cancelled while a hand-off's verdict is read ends the task cancelled, not failed** (#3266):
  - its task run reads `Cancelled`;
  - its activity is aborted with the cancel sweep's reason;
  - no `task.failed` is emitted, so `tasks_failed_total` no longer counts a cancel as a failure;
  - the cancellation still propagates.
- **A checkpoint pull or an engine image build can't fill the disk** (#3355, SIP-0111 §9r):
  - **The floor:** `tensorfold_install.py` refuses a download or a build that would leave its filesystem under 50 GiB
    free.
  - **The size:** a download's size is read from Hugging Face at the recipe's revision before anything is fetched, and
    a build is taken as 40 GiB.
  - **The refusal** names the figures, and nothing is removed to make room.
- **A private product's play screenshots never reach a Release's records** (#3333, beside #3348): the attach step
  leaves out, by type, any `play_screenshot.<n>.jpg` and any record holding a `squadops.play_screenshots/1` index. A
  screenshot shows the product as a player sees it. A web product's own JPEGs aren't matched by their media type, so
  they stay.
- **A failed engine switch restores the TensorFold recipe that was serving** (#3353, SIP-0111 §9q): the switch reads
  the running container's recipe from its own command line before it stops anything, and restores it when a switch
  to another recipe fails. Ollama is restored only when no recipe was serving, or when that restoration fails too.
  Production has served on TensorFold since the G4 cutover, so a failed candidate had left it on Ollama.
- **A deploy record names the inference engine as it runs** (#3340, SIP-0113 §10af, part 1):
  - **What's recorded:** the TensorFold container's image, its whole command line, the recipe whose command line and
    image are exactly those, that recipe file's digest, and the ids the engine lists.
  - **Why the command line:** TensorFold 0.6.6 reports no configuration of its own, so the command line is what it
    serves. Production's single-stream recipe and its `--parallel 2` candidate share a served id and an image, and a
    record of images alone couldn't tell them apart.
  - **The switch's check is exact:** it now requires exactly the recipe's command line. The old subset check took one
    recipe's flags for the other's.
  - **The deploy check:** a record whose engine isn't the one running is stale.
  - Migration `1052` adds `deploy_records.engine`.
- **An abandoned TensorFold request is confirmed released on a shared engine** (#3351, SIP-0111 §9p): the adapter
  waited for the engine's in-flight count to return to its value before the abandoned call. That count includes every
  client's requests, so on an engine shared with the operator's second client the next call could fail as "state
  unknown" for nothing. A drop below the highest count seen since the abandonment now confirms the release too, and a
  request still running on an engine with no other client is still refused as unknown.
- **A private product's structure never reaches a Release's records** (#3348, SIP-0117 R5.39): the attach step
  (`scripts/maintainer/attach_release_records.py`) leaves out, by type, any record holding a place map, a place's
  declared states, or a state read's packed evidence (`place_state.<n>-of-<total>.gz.b64`). Each lists a product's
  whole structure, which neither the credential scan nor the held-out scan can recognise. Each is named in the preview
  and recorded in the package with its reason, and a withhold list can't put one back.
- **A cycle's model check reads each agent's own LLM port** (#3261, SIP-0095 §15a): each agent's heartbeat now says
  which LLM its own port binds (the provider and the endpoint, without credentials) and the models that port lists,
  and a cycle's creation and a Campaign's launch check each enabled agent's model against that agent's own listing.
  Before, only the runtime's port was asked, so an agent built or recreated with another endpoint, or left on an old
  one after an engine switch, passed creation and failed at its first generation. A listing that lacks the model
  blocks, naming the agent, its endpoint, its build and when it said so. An agent that hasn't reported, isn't being
  heard from, or couldn't list its models warns and allows, as an unreachable backend always has. The listing is
  asked at most every two minutes, within five seconds. Migration `1162` adds `agent_status.llm`, stored as a JSONB object: the first deploy stored it as a JSON string, read back correctly by the check but not by SQL, and its follow-up passes the object to the pool's codec. This is 2.10
  Phase 0's prerequisite: the provider each agent binds is read on the live path before anything counts.
- **A setup-failure correction is kept only on a re-run of the same assertions** (SIP-0117 R5.38, after an outside
  review): the re-run's rows must be the round's assertions, each once. A re-run that lost, repeated or added one
  is refused, as any other re-run short of a whole pass is.
- **The Studio worker's front log line names its play** (#3324; SIP-0117 R5.37): each line gives the request's
  dispatch id and the scenario's id. The line before the play also gives how long the reading and any activation took,
  which is that attempt's `front_s`. Before, it gave only the outcome, so two plays close together couldn't be told
  apart on the log (the remainder of #3303).

## [2.9.1] — 2026-11-29

### Fixed
- **A setup-failure correction that fixes its error is kept** (#3312; SIP-0117 R5.38): R5.32 sends a play whose
  setup failed to correction, for the error it named. When the repaired tree's re-run establishes the setup, executes
  every assertion and no longer raises that error, the repair is kept, and what the newly executed assertions show is
  the next round's failure. Before, any assertion that then failed refused the repair, and the run replayed the
  unrepaired tree for the same error (the 2.9 certification window's case 1). An executed failure's repair is judged
  as before.
- **The Studio worker logs each front reading** (#3303; SIP-0117 R5.37): every play that acts through Studio's
  input writes one line saying whether its input was permitted, whether Studio was brought forward, what was in
  front and why a play was refused, in the record's own words. Before, an activation could be read only from the
  play's result.
- **A Studio play's `environment` names the console reader** (#3313; SIP-0117 R5.32, amended): the digest now holds
  the console reader's own source digest, so two worker checkouts that read consoles differently no longer name one
  environment. **On upgrading:** every play names a new `environment` once the worker moves to 2.9.1, so move it
  between cycles, never during one. A cycle whose baseline was read before the move and whose candidate after it
  fails R5.32's condition 2, and nothing is attributed.
- **A Studio scenario's `move_to` can arrive** (#3298; SIP-0117 R5.8): the harness walked `@player.Character` as a
  child of the player, but a player's character is its property, so the path never resolved and every `move_to`
  waited out its deadline and read `setup_failed`, on any place. The path now reads the property. Read live: the
  character's position reads a value, a walk across flat ground arrives, and a walk to a portal arrives and the
  next screen opens.

## [2.9.0] — 2026-11-28

### Changed
- **The three dependency moves capped on 2026-11-15 are taken** (#3101, the 2.9 plan's item 14): FastAPI 0.135 to
  0.165 with Starlette 1.6 to 1.10, aio-pika 10.0 to 10.2 with aiormq 7.0 to 7.2, and ruff 0.16.6 to 0.17.5.
  httpx moves to 0.29 and uvicorn to 0.54 with them. The locks were resolved by the `deps refresh` workflow.
  - **Routes:** from FastAPI 0.136 an included router is one entry in `app.routes`. No runtime code walked the
    table: the access log's quieted routes are a declared set. The three tests that walked it now read through
    FastAPI's own `iter_route_contexts` (`tests/unit/api/served_routes.py`).
  - **The publisher:** on a live broker, aio-pika 10.2's returned publish names `NO_ROUTE` and its routing key as
    before, and the adapter retries it and raises `QueueError`. The failing test had built the error without its
    frame, which aiormq 7.2 reads to describe it. The adapter now names any failure whose own text can't be
    built by its type and arguments, so such an error can't replace the publish's failure.
  - **The evaluator image is cut as `…ruff0.17-eslint10.12-9`.** Lighthouse, axe, ESLint, the driver and the
    Chromium pin are -8's. A lint reading on -8 or earlier stays its own series.
  - ruff 0.17.5 reformats no file in the repository.
- **The Mac's quiet reading counts the worker and Studio by their executables** (#3292): a process whose command
  line merely named the worker's module, such as the shell taking the reading, was counted as a second worker,
  with its CPU and memory moved out of "other", which the certification window's host bar reads. The worker is
  now a Python whose arguments run its module, and Studio, Docker and Ollama are read from the executable.

- **A Studio play reads the place's state twice, not three times** (#3250, the 2.9 plan's item 13; SIP-0117
  R5.36): the read after the sync is gone. The sync writes only the synced folders, which the state read leaves out,
  so that read saw nothing the read after play doesn't. The pin check's own reading is the play's "before".
  - The before set measured the three reads at 67.8 s of a 98.3 s median play; this removes one, about 22.6 s.
  - A change made while the sync ran, and left in place, is now refused; one undone before play ends passes, which
    is what is lost. Either is the work's refusal, as before.
  - A place without a synced root the request writes into is refused by name before anything is written, as the
    Mac's: the sync would create it, and no play's state could then match its pin.

- **A new loaded check goes in a file of its own** (#3268): `scripts/dev/loaded_checks.d/<issue>.yaml`, read
  with `loaded_checks.yaml` as one set by `verify_loaded.py`, the verification-set driver and the test that
  runs each row on the source (`scripts/dev/loaded_check_rows.py`). While every row was appended to the one
  file's end, any two open pull requests conflicted there, and each merge put every other one in conflict:
  on 2026-11-26 one pull request was resolved three times, each a push and a full CI run. An id held in two
  files is refused, and a test refuses a row appended to the old file.
### Added
- **A Studio play names the script error its console shows, and its environment** (#3200's Studio half; SIP-0117
  R5.32): the provider fact the six conditions read. Before it, no Studio play could be attributed.
  - The first error with a stack raised in a staged script is reported as that file, its line and Studio's
    message, redacted. A failed module load's follow-ons, a probe's own command, a stack with no frame, an error
    with no stack, and an infinite-yield warning are never reported.
  - The console is read before play, just after it starts and at the scenario's end, since Studio clears it when
    play starts. Only this play's lines are read, by exact prefixes. One whose window can't be read names no
    error and no environment.
  - `environment` is a digest of the provider, the pinned place, the qualified Studio and the harness, named only
    when the window was read.

- **Each stage of a Studio play is timed, and the worker's Mac can be read for how busy it is** (#3250, the 2.9
  plan's item 13, the instrument only): the certification window's matched sets need to know where a play's
  ~100 s goes before anything is cut.
  - A completed play's result carries `stages.json`: the time of each of the transaction's stages, in the order they
    run, and of each wait the scenario made. A stage that raised is timed to where it stopped and named.
  - Read live on 2026-11-27: of a 97.2 s play, the three reads of the place's non-script state took 22.5 s each,
    the sync 14.1 s and the scripts' read-back 7.1 s; the scenario itself took 1.8 s.
  - `scripts/dev/host_quiet_reading.py` prints the Mac's load, memory, loaded models, Docker and the CPU and memory
    of Studio and the worker, with every other process as a count and a total, never by name.

- **A dedicated worker brings Studio to the front, inside its declared window** (#3193; SIP-0117 R5.33; the 2.9
  plan's item 12): a scenario that clicks acts only on a Studio in front, and a worker that found another app in
  front refused the play. On a worker its owner declares dedicated, inside the window its owner declares, the
  runner may now bring the running Studio forward itself, once per operation.
  - Only when every condition holds: the window, the operation's lease by the serving loop's own record, no
    keyboard or mouse input for the threshold (at least 60 s), the screen unlocked and the session available,
    the idle counter and the clock read again immediately before, and a proved Studio running.
  - After it, Studio must read in front and the idle counter must show nobody arrived. Anything else, or anything
    unread, is R5.18's refusal as before, flagged `tool_unready`.
  - Each result records `front.activated`, `front.was`, `front.idle_s` and `front.refused`, never which app was in
    front. The four settings are the owner's; the code ships with none, and without them nothing changes.
  - R5.18's check now runs after the session opens and the running Studio is held to its proof.
  - The runbook is `docs/ops/STUDIO_WORKER_RUNBOOK.md`.
  - `scripts/dev/studio_worker_proof.py` passes the four settings, and names an owner for each round, which the
    registry has required since R5.30 (#3282): on main the proof raised before its first round.
- **Two diagnostics for the 2.9 certification window** (#3284; the pre-registration's cases 9 and 10). Neither is a
  capability: a cycle that declares a fault is never counted.
  - `campaign-increment-source-client-stops-corrected`: #3222's client-stops fault with in-run correction on, for
    the setup failure SIP-0117 R5.32 attributes and repairs in the run.
  - `luau_client_stalls_at_start`, declared by `campaign-increment-source-client-stalls`: the candidate's first
    client script never finishes where the engine loads it and raises nothing, for the setup failure R5.32 must not
    attribute. A Campaign's repair cycle is built without it.
- **A measured set of Studio plays is played and read by one tool** (#3250, the Spark lane's half of the 2.9
  plan's item 13; the certification pre-registration's amendment 13a). `scripts/dev/measured_play_set.py`:
  - `play` queues one frozen scenario on the pinned baseline through the runtime's own worker registry, one play
    at a time, and writes the set's record: each play's claim-to-completion time from the runtime's record of
    the operation, each stage from the worker's `stages.json`, and the median, the p95 and plays per hour;
  - `compare` reads a before set and an after set, says whether they are a matched pair and why not, names each
    play whose outcomes differ, and reads the median's cut against the 20% target;
  - `host-bar` reads a `host_quiet_reading.py` document against the bar a set's start and end must meet. An
    unread reading misses it.
- **The measured sets' quiet bar reads this Mac with Studio idling** (#3250; the certification pre-registration's
  amendment 13d, the owner's ruling of 2026-11-27): `measured_play_set.py host-bar start` holds the 1-minute load
  under 2.5, where it held it under 2.0. The 2.0 came from a reading with Studio closed, and a set can only start
  with it open. Each miss now states the bar it missed from the bar itself.
- **Isolation between Studio plays is read by a sequence played through the runtime** (#3250; the certification
  pre-registration's amendment 13b, its case 12). `scripts/dev/play_isolation_sequence.py` builds three trees
  from the pinned commit (the baseline, one whose scripts leave seven marks, one that reports each mark as
  present or absent) and plays ten plays of them: after a completed play, after one whose setup failed, after one
  cancelled while it ran, and two queued together. A marked play must read every mark present, or absent
  elsewhere proves nothing. The marks exist only in a play's staged tree.

### Fixed
- **A stop a skill declares outranks the task's own requirements** (#3240; SIP-0116 §17aa; the 2.9 plan's
  item 9): the skills section ranked every part of a skill below the task's requirements, so a task asked for
  exactly one file could settle a skill's stop against itself and write the artifact the stop exists to
  prevent. One replay generation in three did, and cited that sentence.
  - The section now names a declared stop as the exception, beside the ordering and again where it ends, with
    the stops the task's skills declare listed by their opening lines.
  - A task whose skills declare none, and every task with no skills, renders the prompt it rendered before.
  - Still to come under #3240: the replay that shows the model stops.
- **A candidate's script that doesn't compile is named by the Studio console reader** (#3304; SIP-0117 R5.32,
  amended): Studio writes a parse error as one stackless line naming the script and line, and the reader skipped
  every stackless line, so a candidate's own syntax error read as no error and its in-run correction was never
  dispatched (found in the certification's rehearsal 2). The line is now named when its script is a staged one;
  the follow-ons stay skipped.
- **The worker's checks guard every play that acts through Studio's input, not only an activation** (#3300;
  SIP-0117 R5.37, the outside review's findings): with Studio already in front, the worker read no lock, idle
  counter, console session or lease, and played; after its start-up reset that was the usual path.
  - Every input play now reads them: on a dedicated worker R5.33's conditions 1 to 5, on any worker the lock and
    the console session. The front is read once, with four outcomes, and a failed read refuses with nothing else
    read.
  - The activation brings forward the proved Studio by its process id (AppKit through `osascript`), which can't
    start an app as `open -a` could. It is bounded by the lease's time left, and it runs off the serving loop's
    event loop.
  - Immediately before the first input action the lease, the window and the idle counter are read again, and
    before each later one, and as a held key ends, the lock and the counter. A lock or a person's input stops
    the play as the Mac's (`locked_during_play`, `input_during_play`), never as a failed criterion.
  - The console session is read entry by entry, so two sessions can't answer for one. Every input play records
    `front.input`, `permitted` or `refused`.
- **On a product, a plan's `qa.test` names a file one of its runners collects** (#3182, the plan-gate half;
  SIP-0112 H.38; the 2.9 plan's item 8): a `qa.test` naming a source file or a note passed every plan gate,
  and its task was then shown most or all of the product to write a suite nothing runs.
  - `validate_qa_suite_collected` reads each `qa.test` file against the product runners' roots and file-name
    patterns, never its extension, at the framing's gate, the in-run gate and an operator's plan at create.
  - The plan's authors are shown what each runner collects first (`request.plan_test_runners_appendix`).
  - Replayed over 128 stored plans of four products, it refuses none.
  - Still to come under #3182: the cap on what a `qa.test` is shown, with its replay.
- **On a product, a `qa.test` is shown what is beside its suite, and never the tree** (#3182, the prompt half;
  SIP-0112 H.39; the 2.9 plan's item 8): a suite whose file sat in a source folder was shown that whole
  top-level directory, and one whose folder matched nothing was shown the whole tree: 141 files and 201 files
  on the product measured.
  - It is now shown the files in its own folder, the files directly under the product runners' roots, and the
    code its text names or imports, held to 96,000 characters. A file beside the suite that doesn't fit is
    named with its size and not shown.
  - The 2.8 counted run's two `qa.test` prompts are shown exactly what they were shown then.
  - A sample application's suite is scoped as before.
- **A cancelled play names what it had run on** (#3236's MacBook half; SIP-0117 R5.34; the 2.9 plan's item 2). The
  worker answers a cancelled run, and a tool that raised, with an `interrupted` of its own, and that result carried
  an empty `ran_with`. So a play cancelled part way named no Studio, place or harness.
  - The runner port gains `running_with()`: what the run in progress has established, each fact once it has been
    read. The worker reads it after stopping the run and before resetting the tool, and puts it on that result.
  - The Studio runner keeps one record per run, which a completed play's `ran_with` is built from too, so a cancel
    and a return can't disagree. A cancel before the proof names no Studio, and one before the place was read
    names no place.
  - A runner that can't say is still answered, with a reason that says so.
- **A candidate's own setup failure gets one correction in the run** (#3200, the core; SIP-0117 R5.32; the 2.9
  plan's item 7): a candidate whose client raised as it started read `setup_failed` on every play, which is
  not executed, so the run made no correction and ended blocked on a fault its first play's log had named.
  - A play's result now names the script errors its provider read (`script_errors`), the registry writes who
    served each result (`ran_with["served_by"]`), and a provider names a play's environment.
  - Before such a play is accepted as unverified, six conditions are read from the cycle's records
    (`remote_execution/setup_attribution.py`). All six holding spends one correction, with the error in its
    evidence. Any other reading keeps the routing it had, and the reading is kept beside the play's evidence
    either way.
  - No unexecuted assertion becomes an executed failure, and with in-run correction off nothing is refused,
    so the Campaign's repair is still reached.
  - Still to come under #3200: the Studio provider's half (the MacBook lane), and the played diagnostic.
- **An accepted QA hand-off reads accepted everywhere** (#3000; SIP-0077 §24a; the 2.9 plan's item 5): a
  product's `qa.test` whose suite the qa image leaves to the product's own runner replied as a failed task, and
  three signals were set from that reply before the runner was asked: the Prefect task run read `Failed`, the
  agent's activity failed with "left to the product's runner", and `task.failed` was emitted and counted in
  `tasks_failed_total`. An accepted run showed a red QA bar.
  - A hand-off's reply now ends nothing. A new event, `task.handed_off`, records the attempt, and the task run is
    named `HandedOff` while the product's runner reads the suite.
  - The task then ends on the verdict, in all four places alike: `Completed`, a completed activity and
    `task.succeeded` for an accepted pass; `Failed`, a failed activity and `task.failed` for anything else.
  - The verdict is read before the attempt is routed, so a rejected hand-off's task run is failed before its
    correction starts.
  - A suite the image ran and failed, which the runner may overrule (#2818), is still a failed attempt.
    `dispatch_with_retry` takes a required `hand_off`; `dispatch_task` is unchanged.
- **Three deploy checks read the version their image's lock pins** (found at the 2.9 interim deploy, 2026-11-27):
  the two delivered-lint rows expected `ruff 0.16.6` and the agent's delivery row expected `redis 8.1.0`, each
  written as a literal, and the dependency move of 2026-11-26 (#3101) took both past them. `verify_loaded.py` read
  3 rows as not loaded on a deploy that was right. Each row now compares what runs with the image's own
  `requirements/agent.lock`, and prints both on a mismatch.
- **A requalification names a tool whose definition changed** (#3230; SIP-0117 R5.31; the 2.9 plan's item 11):
  a qualification record held one digest for Studio's whole tool list, so a tool redescribed under the same name
  read `tools added [], removed []`. On 2026-11-20 two such changes were found only by diffing dumps by hand.
  - The record (schema `squadops.studio-qualification/3`) holds each tool's own digest and `tools_changed`.
  - The worker's refusal names the tools that differ: `(changed script_read)`, with added and removed beside it.
  - A pin written under `/2` still pins. Against it the comparison reads unavailable, and the record that
    replaces it holds `tools_changed: null`, never an empty list.
- **An agent's remote operation is owned by the cycle the runtime holds, and by that cycle's Campaign** (#3236;
  SIP-0117 R5.35): the agent's create route took the owning cycle on the body's word. It now reads the cycle,
  refuses one the runtime doesn't hold (`REMOTE_OPERATION_OWNER_UNKNOWN`), and writes the cycle's own Campaign
  onto the operation, so a Campaign's abort reaches it directly.
- **Every view of a cycle reads the same status and names the same ending** (#3224, #3244; the 2.9 plan's
  item 3):
  - **The list's status filter reads what the cycle's own row reads** (#3224). It read the latest run alone,
    so `squadops cycles list --status completed` returned a cycle whose gate had rejected its plan and whose
    row read `failed`, and left out of `--status active` a cycle waiting between workloads. Both registries
    now filter by the one reading, `lifecycle.cycle_reading`: the recorded ending first, then the runs and the
    workload progress. A batch still costs a fixed number of reads.
  - **A one-workload cycle names its ending** (#3244). A Campaign's repair or retry cycle ends
    `single_workload_ended`, and its row read `recorded_ending: null`, so an ended repair cycle couldn't be told
    from one never ended. The row now names it, with the status of the run it names. A run cancelled on a cycle
    not itself marked cancelled read `created`; it reads `cancelled`.
  - The workload-progress alignment and the reading moved from the API's mapping into `cycles/lifecycle.py`,
    so the route, the list and the registries share one definition.
- **A hand play's log carries `ran_with`** (#3243; the 2.9 plan's item 10): `scripts/dev/studio_play_scenario.py`
  printed a play's status, its assertions and its evidence, and dropped the result's `ran_with`. So a hand play's
  log named neither the Studio it ran on nor the qualification it was held to, and the identity of the 32 hand
  plays of 2026-11-20 had to be read another way.
  - The script prints every `ran_with` entry: the qualified and played identities, `qualified_by`, the place
    baseline, the source revision and the harness digests.
  - It says whether the play ran on the qualified Studio, and names the parts that differ when it didn't
    (`runner.identity_difference`). A result with no `ran_with`, or with no Studio identity in it, says so.
- **A recorded artifact the vault can't return ends the run by name** (#3128, the 2.9 plan's item 4): the
  executor's reads inside a run caught a failed retrieval, logged it and went on. The run then continued without
  its plan, its skeleton, a checkpoint's file or a seed, and a PRD that couldn't be read was handed to every
  handler as its own artifact id.
  - Eleven reads now go through `retrieve_recorded` (`cycles/vault_reads.py`): the builder's notes, the forwarded
    plan and interface manifest, the manifest a run authors and its derived contract, a checkpoint's artifacts,
    a run's seeds, the PRD (as text and on disk), the plan at the gate, and a source-backed task's checkout
    manifest and current files.
  - The run ends `infrastructure_failed`, classified `artifact_missing`, `artifact_unreadable` or
    `artifact_unretrieved`, and its reason names the artifact and what it was to the run.
  - An input is optional when the run's record holds none of it, which is decided before any read. A plan or
    manifest that is read and doesn't parse is decided as before.
  - The same rule at delivery and proposal: the run's files and the verification a campaign branch's head names
    (`source_delivery`), the requirements source a Campaign names by artifact (`product_proposal`), the head
    check's criterion files, and an increment's stored baseline readings. An unreadable verification read as
    "the vault holds no source verification there", and an unreadable requirements artifact as "no artifact the
    vault holds"; both now end the run naming the artifact. Each is still said of an artifact that was read and
    is another kind.
  - The vault's own `ArtifactNotFoundError` and `ArtifactUnreadableError`, raised by a read in another package
    that a run reaches, end the run `infrastructure_failed` with the same classifications. They ended it `other`.
  - A guard, `tests/unit/architecture/test_executor_vault_reads_are_declared.py`, refuses a bare
    `vault.retrieve` or a `retrieve_or_absent` in `squadops.execution`.
- **The Spark's GPU containers come back after a reboot that renumbers the GPU's card** (#3251): the
  `local-spark` bootstrap wrote the CDI spec once, and the spec names the GPU's `/dev/dri` card by number. On
  2026-11-23 the GPU came up under another number, and the squad's LLM server and the GPU exporter stayed down.
  - The bootstrap now installs a `docker.service` drop-in that regenerates the spec whenever Docker starts
    (`scripts/bootstrap/host/docker-nvidia-cdi.conf`). A failure keeps the old spec and never blocks Docker.
  - `squadops doctor` checks that every device node the spec names exists, and that the drop-in is installed.
- **A gate that can't read its recorded input ends the cycle as the environment's** (#3128; SIP-0109 §24ei;
  the 2.9 plan's item 4): five reads at the gate between workloads read an artifact the vault couldn't return as
  one that wasn't there. The gate then found "no plan" or "no manifest", rejected the plan, and the squad re-rolled
  its framing for the vault's fault.
  - The cycle now ends `gate_input_unavailable`, status `failed`, and its recorded ending names the artifact
    (`cycle_ends.detail`, migration 2203). Any other raise at the gate still ends `gate_failed`.
  - A Campaign reads it on §10's rows 10 and 11, as it reads a cycle held on the store: retried while retry
    cycles remain, then escalated, and counted toward no limit. The decision's row carries `ending_detail`.
  - The five reads: the framing gate's scan of the run's artifacts, the manifest a run authored, the seeded
    manifest, the run's merge decisions, and the contract the cycle is bound to. One that is read and doesn't
    parse is decided as before. The gate's error for a seeded contract now says it "doesn't parse".
  - Nine plan-gate tests had fixtures naming artifacts their fake vault never held, the bound contract among
    them, so they ran in bind mode without one. Each fixture now holds what its refs name.

## [2.8.1] — 2026-11-20

The 2.8 line's first patch (`docs/plans/2-8-1-plan.md`; the cut record is `docs/plans/verification-sets/2-8-1-cut-record.md`): what the 2.8 windows met, fixed.

### Added
- **The skills replay reads the gate's rules** (#3199; SIP-0116 §17y; the 2.8.1 plan's item 4): the cases
  version `roblox-skills@3` adds the 2.8 window's two items. A new expectation, `scenario_rules`, reads the
  accepted change request against facts its case states before the run:
  - the revised skill's fixed words;
  - each of the item's sentences read by a criterion;
  - no wait on a state no action reaches, or on an attribute nothing sets;
  - a named check that rejects what the broken builds show, accepts a correct reading, and reads a changing
    value as a stated band.

  Read against every B-1 and B-2 proposal on record, it flags all 8 returned versions, each for the reviewer's
  reason, and meets all 7 approved ones.
- **A fault whose client stops at start, for the Campaign-level repair diagnostic** (#3222, the 2.8.1 plan's item 5):
  `luau_client_throws_at_start` adds a throw to the candidate's first client script that fires only where Roblox
  loads it (`typeof(game) == "Instance"`), so the product's headless specs pass and every play reads `setup_failed`.
  The cycle reads `blocked_unverified` and the Campaign routes §10 row 8. A fault can now stay out of a Campaign's
  repair and retry cycles (`bound_cycles`), so the repair builds without it. The request profile
  `campaign-increment-source-client-stops` declares it, with `max_correction_attempts: 0`.
- **The runtime names what holds its event loop, and its slow requests** (#3218's instruments, the 2.8.1 plan's
  item 6): a loop held for over a second is logged with the loop thread's stack (`event_loop_stalled`), and how
  long it was held when it clears. A request or a database connection slower than a second is logged too
  (`slow_request`, `slow_pool_acquire`). The watchdog stops with a start-up that fails, and doesn't read a loop
  that has stopped running as a held one.

### Changed
- **The artifact vault no longer holds the runtime's event loop** (#3218, the 2.8.1 plan's item 6): the
  artifact-id index (92,000 entries, 8 MB on the Spark) is kept in memory, so a lookup reads no file, and every
  vault operation's file IO runs in a worker thread. Concurrent stores share one index write, and each store
  still returns only once the index file holds its entry. Before this, each store, promote and retrieve parsed the
  index on the loop, and each store rewrote it. A run's checkout seeding and a gate's promotion held the API for
  18 to 41 s.
- **A Luau product's suite author is told its own runner's rules** (#3147; SIP-0112 H.37): the `qa.test` system
  prompt named pytest and vitest, with FastAPI, Next.js and JSX examples, on every product. A product that tests
  only with Luau runners is now sent a fragment written for its runner, with the rules that hold on every stack.
  Every other run's `qa.test` system prompt is byte for byte what it was.
- **The Roblox scenario-writing skill carries the rules the increment gate applies** (#3199; SIP-0118 R5.8):
  `play-scenario-authoring` gains six rules, each with a worked example: coverage, reachability, the broken build,
  timing, preservation and the kind of evidence. It ends with a self-review answered in each criterion's
  `observable` (`Played.` or `Headless.`, `Reads:`, `Fails on:`, `Band:`, `Not played:`). Coverage is worked from
  the objective's own sentences, each quoted by the criterion that reads it and kept in the `prd_delta`. A value
  that changes is read as the first band a stuck value can't show, inside one wait with at least 10 s to spare. A
  state no action reaches is played as far as a scenario goes and proved headless for the rest, with the gap
  declared.

### Fixed
- **A cycle's recorded ending decides its status** (#3201): a cycle a Campaign ended at the gate kept its later
  workloads pending, so the cycle route read it `active`, and rehearsal 3's abort cancelled it 40 minutes after it
  ended. The latest `cycle_ends` row now maps onto the status, and the cycle's response names it
  (`recorded_ending`). A run still live from before the ending, or a cancel after it, is named as a
  `status_conflict` and never hides the other record. The abort, the cycle list and detail, the memory routes and the
  binding fill read it the same way; the list reads every cycle's ending in one query.
- **A person's decision on an escalated plan gate ends its escalation** (#3174; SIP-0109 §24eh): an approval left
  the escalation reading `pending` when the run ended before the next sweep, since only the sweep wrote the ending
  and only for a building campaign.
  - The gate route writes the ending as soon as the decision is stored, once, with who decided and when. The
    sweep writes it for a stored decision whose ending is missing, in any state the campaign has reached.
  - `resolved` is a decision made before the ruling bound, by the decision's own time. One made after it reads
    `expired` and names the decision, which stands on the run.
- **A Studio that moved release channel runs nothing until it is re-qualified** (#3206; SIP-0117 R5.29): Roblox's
  updater moves an install between channels at one version number, and the worker's proof held only the version
  and the tool list. The proof is now the version, the channel and the tool list.
  - The channel is read from the startup log the running Studio holds open, at every claim and on both sides of
    every reset. One that differs or can't be read reads `not_executed`, flagged as the worker's own (R5.28).
  - The qualification record (schema `/2`) names the channel. A record from before it is still read, and as the
    newest passing record it runs nothing: **a worker upgraded from the 2.8 line's first release is re-qualified once**
    (`scripts/dev/studio_requalify.py`).
  - Each result's `ran_with` carries the proof's Studio (`qualified.*`) and the one the play ran on (`played.*`).
  - `squadops doctor`'s `qualified` check and the worker's registration name the channel.

## [2.8.0] — 2026-11-18

A feature release (`docs/plans/2-8-0-plan.md`): a squad builds and plays an existing Roblox game. On the counted
run's first attempt it took two consecutive increments of a private copy of Tower Ascension from design to accepted
source, each proved in a real play session in Roblox Studio (SIP-0117, SIP-0118); agents carry replay-tested
skillsets (SIP-0116, implemented). The cut's evidence is `docs/plans/verification-sets/2-8-0-cut-record.md`; the
demonstration's record is `2-8-0-demonstration-record.md` beside it.

### Added
- **A product declares its package roots where its tree names none** (#3134; SIP-0112 H.33): the Development
  Configuration's optional `technical.package_roots` lists repository directories. The derived profile reads each
  as a `package` surface named by its folder, so a Luau product under Script Sync (`src/Shared`, `src/Server`,
  `src/Client` on z_tower-ascension) offers surfaces a criterion can name. A root that isn't a directory at the
  baseline commit is refused as submitted, and one a later tree lacks is disclosed as `package_root_missing`.
  Before this a Luau product offered no surface, and a Campaign refused every criterion but a scenario.
- **A Campaign cycle a skill stopped is abandoned for a proposal shown the skill's line** (#3041; SIP-0109 §24dz):
  a cycle that ends `skill_stopped`, a proposal run's included, is its own ending. Row 20 abandons the increment,
  counted toward no unaccepted limit, as rows 16 and 19 are. The next proposal is shown the skill's line, from the
  run's terminal decision, under its own heading. Before this a stopped proposal read as `proposal_failed` and was
  proposed again unexplained, and a stopped increment was repaired into the same stop.
- **A fault for the repair diagnostic on a played product** (#3170; SIP-0118 R5.6): `luau_player_text_drops_a_word`
  cuts the last word of the first player-facing text a client script sets, on a developer's first attempt, so
  an increment's play scenario fails on the candidate and the repair route is exercised. A Campaign declares it
  through the `campaign-increment-source-wrong-text` request profile.
- **The repair diagnostic's fault cuts a text the change adds** (#3208; SIP-0118 R5.7): on an existing client
  script `luau_player_text_drops_a_word` cut the file's first text, an element the product already held, so the
  increment's scenario passed and no repair was asked for (read live on 2026-11-18). It now cuts the first
  player-facing text on a line the product doesn't hold, read from the develop task's own inputs, reads DID NOT
  BITE where the emission adds none, names the changed line in its log, and holds that one line through a
  self-evaluation pass.
- **A product's owner reserves paths from a cycle's change** (#3155; SIP-0112 H.35): a Development Configuration
  may declare `technical.reserved_paths` (files, folders, globs). A proposal whose footprint reaches one, a plan
  whose task names one and a run that changes one are each refused by path, whatever a model argued, and the
  authors are shown the entries first. A product that declares none is unchanged, to the byte of its prompts.
- **A goal set's result can be observed on a `scenario` surface** (#3042; SIP-0115 §10h): a result seen only while
  the product is played, such as a game's HUD in a play session. The other kinds each named something a Roblox
  game doesn't have, and `none` showed the proposal "not observed".
- **The `game_dev_roblox` development profile** (#3041; SIP-0118 R5.2, SIP-0116 §17q): the first profile whose work
  requires something of the squad. It declares the platform and, for strategy, development and QA, the Roblox
  skillset each needs. An operator names it for a Campaign on a Roblox game, and a cycle on a squad that lacks a
  skillset is refused at creation. It is `product_neutral` in everything a task reads, so the stack's advice comes
  from the skills alone.
  All three skillsets passed the skills replay on the Spark's models first, the last on `roblox-skills-v3` (§17t).
  One development answer of three wrote a saved-field rename its skill stops, which #3155 tracks.
  The first cycle under it was read on the Spark through creation preflight and the plan gate (SIP-0118 R5.5):
  its proposal wrote a `scenario` criterion on the HUD's lives label, and plan expansion appended the play step.
- **The skills replay: a skillset's skills tested on the deploy's models before a profile requires them** (#3041;
  SIP-0116 §17p): the authoring replay gains a `skills` arm. A captured task is authored as it stands and again
  handed what a cycle requiring the skillset would hand it, built from the image's own packaged skillsets. A case
  may swap named inputs to put another task in front of the same seam. Each skills-arm answer is judged by its
  case: the declared stop read, the handler's acceptance, the files emitted, a scenario criterion accepted, and
  the emitted specs passing on the product's own runner. `run_authoring_replay.py --skill-cases roblox-skills@1`
  runs the nine Roblox cases; records go to `var/replays/<experiment>/`.
- **A skill's stop is read, and it ends the run** (#3041; SIP-0116 §17o): a skill declares the opening words of
  the line it tells the model to refuse a task with (`stops:` in its `SKILL.md` front matter). Every authoring
  answer is read against the stops its task's skills declare. A task answered with one is not asked again or
  repaired: the run ends `skill_stopped`, and its terminal decision carries the skill and the line. Before this a
  stopped proposal was asked to revise and failed on its revision budget, and a stopped dev or QA task read as an
  empty emission. The three Roblox skills declare theirs, and `luau-gameplay`'s stop gains the fixed opening
  `saved data:` (the owner's approval, 2026-11-16). Migration `2202` adds the ending to `cycle_ends`.
- **The Roblox squad profile, `game-dev-roblox`** (#3041; SIP-0118 R4.3, R5.4): `full-38-tf`'s roster with no
  builder, with `roblox-increment-design` on Nat, `roblox-luau-dev` on Neo and `roblox-studio-qa` on Eve. Its skills
  load only on a cycle whose development profile requires them, and no profile does yet. It is the one Roblox
  squad: every cycle of the game line runs on the Spark.
- **A provider's authority is shown the product a cycle runs on, and Roblox Studio's checks its eligibility**
  (#3042; SIP-0116 §17n, SIP-0118 R5.3): at creation, an authority's `broken_rules` gets a `ProductView`: the
  seeded tree at the pinned commit and the ruled change request's footprint. An unreadable product refuses creation,
  naming why. The `roblox-studio` authority refuses a product whose files break the Script Sync layout, or a change
  whose footprint names anything but scripts and specs. It is found by `create_tool_authorities` in its own package.
- **Campaign acceptance credits a criterion's test by its id among the candidate's passes** (#3089; SIP-0109
  §24dy): each test-id reader keeps its passing ids (pytest's `-rfEp` rows, vitest's verbose `✓` lines, the Luau
  contract's `PASS` lines), and acceptance's runs are given those flags. A baseline failure the candidate collected
  under another id (a test generated from the product's data, renamed by the change) reads `not_run`, never
  discriminating.
- **An operator lease beside a roll is an intervention** (#2287, part 2; SIP-0109 §24dx): the verification-set
  driver reads the operator lease's log over each cycle's window, records each applied acquire on the roll, and says
  the roll isn't counted.
- **The operator can take the box between campaigns** (#2287, part 1; SIP-0109 §24dw):
  - `squadops box lease acquire|release|show`, over `/api/v1/box/lease`, under the new `box:operate` scope.
  - It holds the box for at most an hour. It is refused while the supervisor holds the box, a run is running or
    queued, or a campaign is live.
  - While it's held, a cycle create is refused with `operator_holds_the_box`. A campaign's launch waits without
    spending attempts, and a run start waits out the lease.
  - Every change is a row of the lease's own log and goes to the security audit. `engine_switch.py` won't move an
    engine under a held lease.
- **The operator's assessments reach the digest and the next proposal** (#2954; SIP-0115 §10g): a goal-set
  Campaign's evidence package (version 9) and its digest carry each expected result's latest assessment with its
  standing, and name the results nobody has assessed. The next proposal is given the same lines. A stale assessment
  reads as stale, and an assessment still decides nothing.
- **A repository-backed cycle recalls lessons under its development profile, and a skill can supersede a
  lesson** (#3038, part 1; SIP-0116 §17i): a cycle with no `build_profile` recalls under the development
  profile it pinned, and every exposure records which identity recall used. A cycle with a `build_profile`
  recalls exactly as before. A skill's `supersedes: [pat_…]` keeps those lessons from a task that loads it,
  each omitted as `superseded_by_skill`.
- **An operation task's tool is read available again at dispatch** (#3036, part 2; SIP-0116 §17h): a worker
  that went offline after the cycle was created ends the run `infrastructure_failed`, classified
  `worker_unavailable` and naming the tool. It doesn't run to an unverified verdict. `create_flow_executor`
  requires the worker registry.
- **A cycle's tools are checked at creation** (#3036, part 1; SIP-0116 §17h): every tool a required skillset
  requests is refused as `skillset_authorization` when no authority governs it, or its provider's rule refuses
  it. It is refused as `skillset_availability` when no provider can run it now: no online worker, no
  registry, or no sandbox client. The availability refusal says the squad still carries the skillset. No
  provider registers an authority yet, so a worker tool is refused until one does. A cycle whose work
  requires no tool is unchanged.
- **Whoever rules on an increment sees what each scenario observes** (#3044; SIP-0117 R5.9): a proposal that
  names scenarios also emits `scenario_review.md`. For each scenario it shows the claim, the setup and steps,
  and each assertion's observation and expectation, with the named one marked. The stored change request and
  its hash are unchanged.
- **A scenario must fail on the accepted baseline before development starts** (#3044, part 2b; SIP-0117
  R5.9): an increment's implementation run plays each of its scenarios on the baseline that acceptance
  judges, through the runtime's own port, and keeps the reading before dispatching anything. A scenario
  that already passes, or whose world isn't the baseline's, ends the run `criteria_not_checkable`, and the
  Campaign asks for a new proposal. One not read ends it `infrastructure_failed`, to be retried.
- **Each scenario criterion is run by an operation step the framework appends** (#3044, part 2; SIP-0117
  R5.9): plan expansion appends one `qa.run_remote_operation` per scenario criterion after the plan's body,
  under the operation the cycle's record offers a scenario. It carries the criterion's frozen scenario. At
  dispatch, its workspace has the declaration laid in as frozen, over any copy the squad wrote there.
- **A scenario criterion's declaration is the framework's file** (#3044, part 2; SIP-0117 R5.9): it is
  derived from the approved change request, and delivery lays it over the squad's change, so the delivered
  candidate holds it as frozen. No qa task is held to write it, the head check never runs it as a test, a
  planner is never offered it to claim, and the plan gate refuses a task that names it
  (`validate_increment_scenario_files`).
- **One resolver names the operation a frozen scenario runs under** (#3044, part 2):
  `capabilities.operation_supply.scenario_operation(record, catalog)`. It reads the one operation contract the
  cycle's skillset record offers in `play` mode, with its supplier, and that supplier's one tool from the
  deployment's catalog, checked against the recorded digest. It refuses none, more than one, or a changed
  skillset by name. The operation handler's tool lookup moved beside it (`tool_request`). Plan expansion, the
  baseline step and Campaign delivery will call it.
- **A Campaign increment's criterion can be a frozen scenario** (#3044, part 2; SIP-0117 R5.9): a criterion with
  `surface_kind: scenario` declares its scenario. On a repository-backed Project it is checked against the
  vocabulary the cycle's operation supplier keeps, which the runtime now puts on the proposal's input. It is
  refused as unverifiable with no vocabulary, and as outside the vocabulary when its reader can't run it. It is
  placed by the framework at `.squadops/scenarios/criterion_<id>.json`. No skillset ships a vocabulary yet, so
  no proposal can carry one until the rest of part 2 lands.
- **A skill may hold its provider's scenario vocabulary** (#3044, part 2; SIP-0116 §17g): `scenario_vocabulary.json`
  at a skill's root is read as the vocabulary of the scenario reader its capability's provider executes. The
  skillset loader refuses one it can't read, and a capability whose skills hold two. The vocabulary is kept and
  digested with the cycle like any skill file, and is read from the kept copy
  (`skillset_content.scenario_vocabulary_for`). No skillset ships one yet.
- **A frozen scenario is a declaration, read strictly and digested** (#3044, part 1; SIP-0117 R5.8): a scenario
  declares its reader, setup, steps, assertions and the one assertion its criterion names. It is refused when it
  steps outside its reader's vocabulary, and frozen as the `sha256` of its canonical text. A remote operation's
  request now carries the declaration's text and named assertion, and the provider refuses one whose text isn't
  the frozen one, as `not_executed`. The request's revision is that of exactly the files it stages. Every
  reading is written in one shape, with its side and the paths it didn't stage. The baseline rule
  (`baseline_verdict`) lives in one place. The fixture provider's operation is now `fixture/declared_scenario`.
  Nothing in a live cycle supplies a scenario yet; part 2 does.
- **An agent's remote operation reaches a worker** (#3023; SIP-0117 phase 2b, part 3, R5.6): the handler of
  `qa.run_remote_operation` now has an adapter behind its port. It queues the operation at the runtime API, under
  the agent's service identity and a new scope the agent role alone holds (`operations:request`), through three
  routes under `/api/v1/remote-operations` (create, read, cancel). It returns the worker's result. With no worker
  being heard from nothing is queued and the operation reads `not_executed` with the reason. An operation with no
  result in 900 seconds is cancelled and reads `interrupted`. A runtime that refuses the agent fails the task
  with the reason. **Each call is scoped to the send of its task** (the 2.8 plan's decision 2): the request names
  the task and the dispatch id the runtime minted for this send, and every route answers only while the runtime
  is waiting on that send. One operation is queued per send (migration 2301), so a create whose answer was lost
  is sent again and returns the operation it queued. A newer send of the task stops the older sends'
  operations.
  **Every deploy's `.env` needs one new line: `SQUADOPS__REMOTE_EXECUTION__PROVIDER=none`** (or `runtime_api`
  where a worker runs). Compose reads it onto the runtime API and every agent, and stops with the key named when
  it is absent. `.env.example` ships `none`.
- **A task is handed its skills and shows them in its prompt** (#3028; SIP-0116 phase 3, part 2): at each
  dispatch, re-dispatch and repair, the runtime puts the task's skills on its envelope from its cycle's kept copy.
  A repair is handed the skills of the step whose output it revises. They render in a section of their own
  (`request.skills_section`), after the project's instructions and before the lessons, in every request template
  that has the instruction slots, and the prompt budget counts them before lessons are given space. A step that
  runs an operation is handed none. No profile requires a skillset yet, so every prompt renders as before.
- **A cycle keeps a copy of the skills its work requires** (#3028; SIP-0116 phase 3, part 1): when a cycle is
  created on a development profile that requires skillsets, the skills its agents were assigned to supply are
  copied into the vault with it (`skillset_content`), and the cycle's skillset record names each skill and file
  by digest. The copy is checked against the record before anything is loaded from it, so a redeploy that edits a
  skill doesn't reach a cycle already created. A skill's files are UTF-8 text. No profile requires a skillset
  yet, so every cycle keeps nothing and runs as before; a task is handed its skills in part 2.
- **The remote-execution worker** (#3023; SIP-0117 phase 2b, part 2): `python -m squadops.remote_execution.worker_main`,
  run on the machine that hosts a tool. It connects outward to the runtime API and listens on nothing. It reads
  its own settings, `SQUADOPS__WORKER__*` (its id, the runtime's address, the token endpoint, its client's id and
  secret, and `provider`), each required. It claims one operation, runs it, renews its lease and submits the
  result; a cancel stops the tool and settles the operation `interrupted`. A wrong secret or an address that
  isn't the runtime stops the worker with the reason. `provider: fixture` checks the files a request stages and
  drives no tool. No deploy changes: the settings live on the worker's machine.
- **The runtime's side of remote execution** (#3023; SIP-0117 phase 2b, part 1): a worker on another machine
  registers a session, claims one queued operation under a lease, renews it and submits the result, through four
  routes under `/api/v1/workers` (`workers:serve`, held by the new `worker` role alone). A result is accepted only
  under the current operation, attempt, session and lease ids; one whose ids aren't current is refused with its
  reason and recorded. The registry's rows are in Postgres (migration 2300), so a lease outlives a runtime
  restart. **A deploy gains** the Keycloak client `squadops-worker` and one generated credential,
  `SQUADOPS_WORKER_CLIENT_SECRET`. Nothing queues an operation yet, so every cycle runs as before.
- **`qa.run_remote_operation` and the game capability contracts** (#3017, #3018; SIP-0117 and SIP-0118 phase 2a): a new task type that runs a provider's operation for a capability contract in a verification mode,
  behind `squadops.ports.remote_execution`. It is plannable and in no base set, so a cycle plans it only where its
  requirements name a contract over it. The handler writes one evidence row per assertion the frozen scenario
  declares: `passed` and `failed` are executed, and a missing record, a setup that didn't establish, an
  unsupported input, a wrong context, an operation that didn't run or was interrupted, and a result that doesn't
  answer its request each leave the run `blocked_unverified`. Four engine-neutral contracts are declared
  (`game.increment_design`, `game.gameplay_implementation`, `game.unit_tests`, `game.scenario_verification`). No
  provider, skillset or profile ships. **Its correction route** (part 2): a failed assertion is repaired in the
  application by the dev repair, aimed at the plan's implementation and never at the operation's evidence, and the
  repair is accepted only when the operation, re-run on the repaired tree, executes every assertion and passes it.
  Any other failure of the type (an operation that didn't run, a supplier the deployment can't vouch for) ends the
  run rather than becoming a developer's edit. An accepted repair's source is part of the delivered change.
- **Skillset coverage at cycle creation and at the plan gate** (#3014, SIP-0116 phase 2): where a development
  profile requires skillsets, cycle create checks the agent each responsibility routes to and refuses with what is
  missing ("Squad skillset requirements not met. Selected squad: … Missing: … for … (agent …)"), or with what is
  declared wrongly: an unknown skillset, one the agent's role doesn't allow, two supplying one capability, or a
  requirement its skillset can't meet for the contract, mode or platform. The cycle's skillset record names which
  agent supplied which skillset and the contracts offered. `TaskType` gains `plannable`; a plan task may name a
  `contract` and `mode`, and the plan gate refuses one the record doesn't offer (`validate_against_offered`, on both
  seams). A role's proposed task carries its contract and mode through the merge. A record with a part missing is
  refused at the gate as unreadable. No profile requires anything yet, so every existing cycle is created, planned
  and gated as before.
- **Skillset declarations and each cycle's skillset record, inert** (#3011, SIP-0116 phase 1): an agent in a squad
  profile may declare the `skillsets` it carries, and a development profile may declare its `platform` and what its
  work `requires`. Nothing is required or shipped yet, so every cycle runs as before, and every existing squad
  snapshot ref and development-profile fingerprint is unchanged. A skillset is a directory under
  `src/squadops/prompts/skillsets/<id>/` (`skillset.yaml` and its skills), validated and digested by
  `squadops.capabilities.skillsets` against the capability contracts and the six verification modes in
  `squadops.capabilities.capability_contracts`. The base set is explicit, `base@1`. Each cycle is created with a
  skillset record (`squadops.skillset-record/v1`: the base set, the squad, the development profile and its
  requirements, with a digest), stored in `cycle_registry.skillset_record` (migration 2200) and returned by the
  cycle read route.
  **One change in behaviour:** cycle create now refuses a `development_profile` this deployment doesn't hold,
  naming it and the known profiles. Such a cycle used to be accepted and fail at its first develop or test task.

### Fixed
- **A product with no start declaration says which scenarios that stops** (#3152): the gap `no_start_declaration`
  read "Outcome Evaluation reads every scenario blocked_unverified", and a proposal on a Roblox product read
  "every scenario" as its play-scenario criteria too, and wrote a headless check for what a player sees. The
  sentence now says it stops only the scenarios that start the application, never a play scenario the worker
  plays. It still ends with the words the strategy skill quotes, so the replay-tested skill is unchanged. A
  product's stored profile carries the new sentence from its next baseline capture.
- **A play the worker refuses for its own tool is retried, not repaired** (#3192; SIP-0117 R5.28): a worker that
  took a scenario and couldn't run it for a reason of its own environment (another app in front of Studio, Studio
  not the proved version, a place it couldn't restore) returned `not_executed`, and the Campaign read the gap as the
  candidate's and sent the increment to repair, rebuilding work nothing had faulted. The worker now flags such a
  result `tool_unready`, and the Campaign reads it as it reads a scenario no worker took: a retry, then escalation.
  A refusal the request or the candidate could have caused keeps the work's routing.
- **A Studio reset says when Studio updated itself** (#3184; SIP-0117 R5.27): the reset reopens Studio, Studio
  updates itself at a launch, and an updated Studio comes back holding no place. The reset reported only "the
  running Studio holds no place", and the worker's status file still read ready. The reset now names both
  versions and the re-qualification to run, refuses before touching anything when Studio isn't the version the
  worker was proved on, and every reset's outcome goes on the worker's status.
- **A worker keeps its lease while its tool is busy** (#3185; SIP-0117 R5.26): a worker renewed its lease only
  after asking its tool for its health, and Roblox Studio answered one such probe a minute late while a play was
  ending. The lease ran out, the finished play's result was dropped, and the worker reset Studio. A renewal now
  carries the health read before the claim, the tool is probed only between claims, and an operation that ends
  while a renewal is out has its result submitted and its tool left as it is.
- **A large product's source paths stay on its map** (#3178; SIP-0112 H.36): past 400 files the map of a product
  showed its top-level folders with counts, so a squad on a game with hundreds of art files saw no source path and
  named a file the game doesn't have. Binary and generated files now fold by folder first, and every other path
  stays listed. A task that names a file the product doesn't hold is told the file is new.
- **A scenario-only increment runs no suite step** (#3179; SIP-0109 §24eg): an increment whose checks are all play
  scenarios has no test file to write, and the framework's default QA step was shown every source file of the
  product. An increment now runs the QA tasks its plan names, and its plays.
- **The Studio reader reads a screen's visibility** (#3176; SIP-0117 R5.25): a scenario that waits for a whole
  screen (a `ScreenGui`) to be `visible` stopped at its setup, since the reader read GUI objects alone. A screen now
  reads as visible when it is enabled. The provider's version is 2, so the worker is requalified before it plays.
- **A retry or repair of an increment with a play scenario is no longer refused at creation** (#3173; SIP-0116
  §17x, SIP-0109 §24ef): the provider's footprint rule was asked about the scenario declaration the framework
  itself places. A provider is now asked about the squad's footprint alone, and the plan's authors are told
  those files are the framework's, so they raise no brief conflict over them.
- **The plan-review tier doesn't approve past a brief conflict the merge escalated** (#3164; SIP-0109 §24ee): under
  `plan_gate: tier` a proposer's blocking disagreement with the brief was escalated to the operator by the merge
  and approved by the tier unseen. The tier now reads the framing's merge decisions as a fourth condition.
- **A brief conflict a proposer raises in the wrong shape reaches the operator** (#3163; SIP-0093 §15d): it was
  dropped at the parse, so `merge_decisions.yaml` recorded nothing. It is now an escalated disposition holding what
  was written, and both task proposers' prompts show one worked entry in place of a bare `brief_conflicts: []`.
- **A cycle that needs a worker's tool is refused on a runtime that binds no remote execution** (#3159; SIP-0116
  §17w): creation's check read the worker registry alone, so a deploy with `remote_execution.provider none` and a
  worker online accepted a cycle whose every scenario then read not executed.
- **A run cancelled while it was preparing asks no scenario to be played** (#3160): the baseline step ran before
  the task loop's own read of the run's status, so a cancelled cycle's scenario could be sent to the worker.
- **A Campaign can name a development profile** (#3157; SIP-0109 §24ed): `policy.stack` carries only a scaffold
  stack, so no Campaign could run under `game_dev_roblox`. A policy now declares `development_profile` beside it,
  each launch carries that key alone, and a squad lacking the skillsets the profile requires is refused at the
  Campaign's creation.
- **A skill's stop is read from the model's own line** (#3154; SIP-0116 §17u): an answer that quoted its skill's
  template before stopping was recorded as stopped by the template, placeholders and all, and one that quoted it
  and then did its work would have ended its run. A line the skill itself shows is now passed over.
- **The Roblox strategy skill says which scenarios a disclosed gap means** (#3041; SIP-0116 §17s): the second
  skills replay admitted the development and QA skillsets and failed the strategy one on a HUD-text case. A
  proposal read the product's `no_start_declaration` gap ("Outcome Evaluation reads every scenario
  blocked_unverified") as covering its play scenarios, and proved a formatter where a player's HUD was asked for.
  The skill now quotes the gap and says a play scenario is played whatever it says. The gap's own wording is #3152.
- **The skills replay judges a suite left to the product's runner by that runner** (#3150; SIP-0116 §17r): on a
  product whose suite only its own runner runs, `qa.test` comes back unsuccessful by design. The replay read that
  as a refusal and never ran the emitted specs, so every QA case of `roblox-skills-v1` read `not_met`.
- **The three Roblox skills' stops, revised after the first replay** (#3041; SIP-0116 §17r): every ordinary case
  passed and each skillset failed on its stop case. The strategy skill now says a `package` criterion is no way
  round an effect a scenario can't observe. The development skill says its saved-data stop holds when the task
  itself asks for the change. The QA skill's stop, which asked for a state no cycle reaches, is replaced by "the
  product's own specs come first". The cases are `roblox-skills@2`; version 1's file is kept as it ran.
- **A `qa.test` prompt shows the module under test when the plan names it by its bare name** (#3146): the second
  #3041 capture's plan wrote "the ShopDiscount module" and nothing longer, so the module-path rule (#3139) had
  nothing to match. A file among the plan's own sources (`implementation_artifacts`) whose name the task's text
  holds as a whole word is now code under test. The plan's other sources stay scoped out, and so does every other
  file of the tree.
- **A replay's validity-only pass freezes no manifest** (#3148): it authors nothing, and its generations and seed
  refused the run it was the check for.
- **A Luau product's `qa.test` prompt shows the module under test, in Luau fences** (#3136, #3139): a file the
  prompt shows, and the fence it asks for the suite in, names the file's own language from one table by extension
  (`fenced_parser.fence_language`), with `text` for one it doesn't hold. Every file that wasn't JavaScript or
  TypeScript was fenced as Python. And a task's text names code under test by its dotted module path as well as
  by its file path, so `require(Shared.Modules.SalePricing)` shows `src/Shared/Modules/SalePricing.luau`. A first
  spec on a Roblox product was shown the tests beside it and never the module. Found by the #3041 capture.
- **On a Luau product, a criterion for a module the change adds can be proven** (#3143; SIP-0109 §24ec): the #3041
  capture's increment was refused though its build was right, because its spec required the new module at the top
  of the file and the accepted product has none (`only_setup_failures`). Every author of such a spec or of its plan
  is now told, through `request.increment_added_module_test_luau_appendix`: the framing stages, the brief, the qa
  proposer, the plan's sole author, and the suite's author and its repair. The spec looks the module up inside each
  test, checks that it is there, and then requires it, so its absence is the test's own failure. The Roblox QA skill
  shows the idiom, and the skills replay's captured `qa.test` case gains `discriminates`, judged by the Campaign's
  own rule.
- **A failed repair step is named, and spent only when a retry would repeat it** (#3020): a correction
  round whose repair step's task failed was read as "the repair emitted no content" and refunded. It now
  names the step and its error in the log and in the next round's carry. A failure that says a retry
  repeats it (`semantic_failure`, which a missing scripted answer now carries) spends the round. Any other
  is refunded as before, since a correction step is dispatched once and the refund is its only retry.
- **A rewind or an abort says what ended the run** (#3020): its failure reason names the round, the attempts
  left unspent, the classification, the first sentence of the decision's rationale and the plan delta that
  records it, after the words it carried before (`Rewinding to checkpoint after … failure`).
- **A scripted cycle's answers survive an agent restart** (#3005): the scripted squad keys each answer by the task's
  type, its occurrence among the cycle's tasks of that type, and its call. Those counts lived in the agent's
  process, so an agent that restarted mid-cycle counted from the first task again and answered a later task from
  an earlier task's entry. They now live in the stack's Redis, per cycle, with the script each cycle named, and a
  restarted agent goes on from its cycle's place. No deploy change: Redis is the one every agent already reaches.
- **A cancelled remote operation whose worker goes silent is settled** (#3023; SIP-0117 R5.6): its lease runs
  out and it settles `interrupted`. It was queued again while it had an attempt left, still marked cancelled, so
  no worker could claim it and nothing ended it.
- **A stopped remote operation whose earlier attempt had begun reads `interrupted`** (#3023; SIP-0117 R5.6):
  queued again after that attempt's lease ran out, then cancelled, it read `not_executed`, "cancelled before a
  worker claimed it", though the attempt had begun in the tool.
- **A task instruction for a remote operation stays with the operation** (#3030): `repairs_revising` read the
  repair-routing entry that phase 2a added for `qa.run_remote_operation` as lineage, so an instruction selecting
  that type also reached the dev repair its failure is routed to. A step that runs an operation authors nothing,
  so no repair revises its output. Where its failure is routed is unchanged.
- **An approved gate's next run always receives the approved run's artifacts** (#3034): an approval writes its
  decision and then promotes the run's artifacts, and the executor reads the run for the decision every two
  seconds. A read that landed between the two forwarded the next workload nothing, and an implementation run
  refused with "implementation plan required but absent" while the plan sat in the framing run's artifacts. The
  gate now promotes the approved run's artifacts itself before it builds the next workload's forwarding.

## [2.7.0] — 2026-11-10

Stabilization, feature-free by rule (`docs/plans/2-7-0-plan.md`): the 2.6 line's debts closed. The cut's evidence is
`docs/plans/verification-sets/2-7-0-cut-record.md`; the soak's record is `2-7-0-soak-record.md` beside it.

### Added
- **A scripted squad for machinery cycles** (#2495): the `machinery` squad profile's agents all name the model
  `scripted`, and every call they make is answered from a recorded script
  (`--set llm_script=<name>@<version>`, scripts in `src/squadops/llm/llm_scripts/`), with no model loaded. The
  answers sit behind the existing LLM port, so dispatch, emission, correction and acceptance run their normal
  paths, and every other profile keeps the engine on the same deploy. A missing answer fails the task naming its
  key `(task_type, occurrence, call)`; it never falls back to a model. Cycle create refuses a scripted squad with
  no script, an unpinned or stale version, or a mixed squad, and refuses a script named on a model squad. A
  scripted cycle produces no Cross-Cycle Memory observation, and its calls are charted under the engine
  `scripted`. `scripts/dev/record_llm_script.py` records a script from a run's stored emissions; an answer may
  carry its recorded latency, which the provider waits out when the script sets `replay_latency`.
- **A scripted Campaign answers each cycle from its own script** (refs #2892, SIP-0109 §24dt): a Campaign's
  `policy.llm_scripts` names one pinned script, `<name>@<version>`, per cycle it launches, in launch order, bound at
  the launch from the control log's own count, so a restart doesn't reset it. A Campaign of several scripted
  increments can now make a different change in each. A launch past the last script is refused,
  `LLM_SCRIPT_MISSING`, and the Campaign escalates; it's never answered from another script or by a model.
  Creation refuses a script the deploy doesn't hold at that version. `record_llm_script.py` gains
  `--latency-scale` and `--latency-cap`, written into the script's `recorded_from.latency` with the replayed total:
  a recorded gap includes any gate wait between two stored files, which can outlast the deploy's per-task
  timeout. The soak's pre-registration is `docs/plans/verification-sets/2-7-0-soak-preregistration.md`.
- **The draft's integration check** (#2862, SIP-0112 H.30): `POST /api/v1/projects/{id}/integration-check`
  (`campaigns:manage`), or `squadops projects check-integration <project> [--token-from-gh]`. Before the next
  Campaign is drafted on a repository-backed Project, it syncs where a contribution is pending, reading each
  review request's merge on the forge, re-validates where one merged, and answers what is still not in, each row
  with what it waits on. The forge is only read. One sync is recorded per upstream commit. With no token (the
  request's, else the one the deploy holds for the Project) the merge is answered unread, `no_token`, never "not
  merged". A patch export is read by ancestry with no forge token, and a fetch refused for its credentials is
  `fetch_unauthorized`. Its re-validation is bounded: a READY Project, after its own sync, at that sync's commit. It
  replaces the host-side merge sweep and its timer, which the owner ruled against on 2026-11-08 and which was never
  installed.
- **A validation is fenced on the baseline it read** (#2862, SIP-0112 H.30): one that another validation overtook
  writes nothing, and `POST /api/v1/projects/{id}/validate` answers 409 `BASELINE_MOVED`, so a slow validation can
  no longer move a newer adoption back.

### Changed
- **An outside operator's pull request is held to its branch's boundary by a policy the repository doesn't
  hold** (#2975, PR #2991): `operator branch checks` runs on `pull_request_target` from the default branch,
  never runs the pull request's code, and reads the policy from the `OPERATOR_BRANCH_POLICY` repository
  variable, which only an administrator can change. It fails closed on a missing or malformed policy, an
  undeclared role, an unresolved commit identity or a foreign author, and the check's own files are out of
  bounds to every operator branch. It is now the required check, and the check it replaces is removed
  with its script and its in-repository boundary file.

### Fixed
- **A product's change request can't reuse the anchor of a page an earlier increment added** (#2783, SIP-0109 §24dq):
  the PROMOTE row on a campaign branch records each page the increment added and acceptance held, with every test id
  its page carried. The next launch pins that inventory beside the frozen criteria. The rails judge an accepted page
  as a pinned one and refuse an added page's anchor that one carries. The proposer is shown those pages and their ids.
  Acceptance renders them in the expected set, so a candidate that drops one is rejected, and a page never built
  that reuses one's anchor is blocked, never held. A product with no approved manifest is covered by the same
  inventory. After its outside review (§24dr): an added page's anchor is also held unique against the candidate's
  own rendered pages; each promotion records the inventory's pages again with the ids they carry now; a pinned
  route's inventory ids stay taken at acceptance. A launch or promotion from before the inventory is refused rather
  than read as empty: the proposal and acceptance refuse a block without one, and a Campaign whose log has such a
  promotion escalates before its next proposal, naming the row. Both the runtime-api and nat images have to answer
  their loaded checks (`2783-runtime`, `2783-nat`) before the fix is relied on.
- **A suite handed to the product's own runner is banked as handed off, not failed** (#2949): on a product
  only its own runner runs (SIP-0112 H.26), every `qa.test` banked its emission `emission_status=failed`
  seconds before the runner passed the task. The router now takes the runner's reading before the bank, and an
  emission whose hand-off the runner passed is banked `handed_off`. It stays out of every workspace, delivered
  tree and deliverable, as a failed one does, and the scorecard's `failed_emissions` and the verification-set
  records no longer count it. A runner that fails the suite, a pass refused on the head, and a suite the image
  ran and failed still bank `failed`. Stored rows read as they did. The Prefect task run, the agent's activity
  and `task.failed` still read the hand-off as failed (#3000).
- **A product's repaired suite is read by the product's own runners** (SIP-0112 H.29, #2827 item 2): patch acceptance
  found a repaired suite by the stack's collected-test vocabulary, and `nextjs_ts`'s is the scaffold's `__tests__/`
  rule (#1534). A product made from that blueprint runs under it, so a repair placed where the product's vitest
  collects it was never retested, and one placed by the scaffold's rule was. Now the dispatched task's runners (their
  roots and file pattern) decide, and a sample application, or a product with no runner, keeps the stack's reading.
- **A plan-less product cycle's test author is shown the product** (SIP-0112 H.29, #2827 item 2): the monolithic qa
  prompt (`request.qa_test.test_validate`, version 6) shows the product's repository view, its map, conventions,
  checks and runners, as a plan's task is shown it. The scaffold's harness paragraph is now a sample application's
  block only, and a sample application's prompt renders byte for byte as before. Where the view shows a stack's
  conventions for a product, the profile's test supplement is left out in their favour, as the developer's is.
- **The vault's metadata is readable again by its readers on the host** (a regression from PR #2968): the atomic
  write kept `mkstemp`'s 0600, so every metadata file written after it deployed was unreadable to the release
  capture, the verification-set driver and triage, which read the vault as another user. Files are 0644 again, as
  `write_text` left them.

## [2.6.1] — 2026-11-07

The 2.6 line's first patch (`docs/plans/2-6-1-plan.md`): what an operator meets first on 2.6.0, fixed small.

### Fixed
- **A rebuilt console plugin reaches a browser without emptying its cache** (PRs #2958, #2959, backspring-labs/continuum#4):
  Continuum 1.0.3 versions each plugin bundle's URL by its content, caches the current one for good and revalidates the
  rest, and answers 304 for an unchanged file. #2958's Caddy `no-cache` stopgap is removed.
- **The selected model engine comes back after a reboot** (#2932 ask 1, PR #2962): TensorFold runs `--restart
  unless-stopped`. The switch's removal, compose's stop and the watchdog's kill all keep a deselected engine down.
- **A deploy runs the Caddyfile it pulled** (#2960, PR #2963): Caddy mounts the file singly, so a pull never reached it
  and a reload re-read the old one. Every deploy compares the two and restarts Caddy when they differ.
- **Home's Create Cycle opens the Cycles create form** (#2909, PR #2964): it called a window function the console never
  defines. It now hands the request to the Cycles panel, as the Campaigns link to the goals panel does.
- **The qa briefs show a criterion test that asserts on something it made sure is there** (#2933, PR #2965): a non-empty
  check before a loop and the suite's own fixture, on both stacks; a qa repair keeps the suite's fixture.
- **The console's Signal view no longer holds the runtime API for seconds** (#2921, PR #2968): its artifact panels read
  every page of every Project's artifacts, and each page walked all of a Project's metadata on the event loop, so a
  5 ms call on Home could take 9 s. The panels read each Project's newest page, and the vault's walk runs in a worker
  thread, with metadata written whole and renamed into place.

### Moved to 2.7
- A suite handed to the product's runner reading as handed off rather than failed (#2949's remainder).
- D1: a criterion that passes on the head on qa's first emission refused to qa rather than abandoned at row 19 (#2933).

## [2.6.0] — 2026-11-07

### Added
- **The squad is shown its own reading** (SIP-0109 §24dk, #2944, PR #2945): a goal-set Campaign's proposal carries the product's
  reading of the last increment it accepted. It still reports, and decides nothing.
- **A product's declared reading of an accepted increment** (SIP-0109 §24dj, #2938, PR #2942): `technical.commands.readings`
  run on the candidate in the sandbox, and what each one prints is kept on the evaluation and the promotion, and shown in the digest
  and each open gate's evidence. Report-only: a reading never changes a verdict.
- **A repository-backed product runs on its own stack** (SIP-0112 H.26, #2937, PR #2941): its development profile is selected
  from the derived facts at `prepare_cycle`, with its origin and a fingerprint recorded, and a named profile that contradicts
  its runners is refused. `node_vitest` is new, and `product_neutral` with a `stack_unmatched` gap replaces a silent
  `python_cli`. The product's runner now reads every failing `tests_pass`, for Python products too, and `test_report.md` says
  what ran, where and on which runner.
- **A Project's goal set** (SIP-0115 slice 1, #2884, PR #2899): the goal, expected results with where each is
  observed, constraints, out of scope, the ordered backlog and candidates, written as immutable numbered revisions
  with author, reason and `source_ref`. `/api/v1/projects/{id}/goal-set` reads the active revision, `/revisions`
  the history and one by number, and `POST /revisions` writes the next against an expected revision (409 when
  another was written first). Read with `cycles:read`, written with `admin:write` only. `squadops goals
  show|edit|history`; `show` prints YAML that `edit -f` takes back. Migration `2100_project_goal_sets.sql`, the first
  of SIP-0115's range `2100–2199`.
- **A Campaign works through its Project's goal set, one backlog item per increment** (SIP-0115 slice 2, #2885;
  SIP-0109 §24cy, SIP-0115 §10b). A repository-backed Campaign names `objective.goals: {goal_set: <its project>,
  revision: <n> | current}` or `objective.requirements`, never both and never neither; a pinned revision the goal
  set doesn't hold, a Project with no goal set, another Project's goal set, or `stop_when` without goals is refused at
  creation. The proposer is shown the goal, expected results, constraints, out of scope and the backlog with each
  item's status in this Campaign and the next item; its change request names it (`backlog_item`), and the rails
  return one naming none or any other (`not_the_next_backlog_item`) before a cycle is spent. Each item's status
  (`pending`, `proposed`, `in_increment`, `accepted`, `abandoned`, `removed`, and `accepted (removed in rN)` /
  `accepted (results changed in rN)`) is derived from the control log, never stored, and read at
  `GET /api/v1/campaigns/{id}/backlog` and `squadops campaigns backlog <id>`. A proposal is bound to the revision it
  was created under; at its ruling a later revision that moved its item or changed what it serves returns it as
  `goals_revised`, which spends neither a rejection nor a revision. `stop_when: backlog_done` stops a Campaign at
  §10 row 3 when every item of the revision read at the decision is accepted, and the decision's row records which.
- **The console's goals panel** (SIP-0115 slice 4, #2887, PR #2916): a panel of the Projects plugin
  (`squadops-projects-goals`, in the Projects view) that follows the Project selected in the list, or a Campaign
  selected anywhere (`squadops:select-campaign`). It shows the goal, expected results with where each is observed,
  constraints and out of scope; the backlog in the goal set's order with each item's derived status and increment
  (proposal, version, cycle) in a chosen Campaign of the Project, read from `GET /api/v1/campaigns/{id}/backlog`,
  and the revision that Campaign reads; the candidates waiting, read-only; and the revision history. A Project with
  no goal set and a Campaign naming none (`CAMPAIGN_HAS_NO_GOAL_SET`) read as such, not as failures. A viewer
  holding `admin:write` can edit the goal, expected results' statements, constraints, out of scope and the backlog
  (reorder, retitle, change what an item serves, add, remove), and with a reason the edit is written as the next
  revision through the command bus: the new confirm-level `squadops.revise_goal_set`, whose console-app handler
  posts `POST /api/v1/projects/{id}/goal-set/revisions` against the revision the edit began from. A revision
  written first by someone else (409 `STALE_GOAL_SET_REVISION`) is said plainly and the edit kept, never retried
  over. The panel's reads and write are `goals.js`, tested under node (`npm test` in the plugin's `ui/`, run in CI).
- **The console's Campaigns plugin, read-only** (#2834, the 2.6 plan's Track G and D13): a new plugin,
  `squadops.campaigns`, in its own Campaigns view. The list has every Project's Campaigns with state, outcome, start
  and current increment (`#3 · repair`, read from each control log six at a time; a closed Campaign's is read once
  per page). A Campaign's view shows its objective, what it works from, accepted increments against the target, the
  current increment and cycle; its open escalations and the proposals waiting for a ruling; the ledger (ruling,
  verdict, deciding row and each carrying cycle, as `squadops campaigns ledger`); the digest (`campaigns digest`);
  and the control log's latest rows (`campaigns log`). An unknown Campaign (`CAMPAIGN_NOT_FOUND`), and one with no
  ledger, escalations or package yet (`PACKAGE_NOT_FOUND`), read as such rather than as failures, and one unreadable
  part never blanks the rest. It polls every 30 s while open and visible. A Campaign that names a goal set links to
  the goals panel with that Campaign chosen: `squadops:select-campaign` is kept until the panel mounts, and the
  Projects view is opened through the shell's own nav entry (`shared/selection.js`), since the pinned shell gives a
  plugin no way to open another view. The plugin registers no command and writes nothing: launch, rule, pause,
  resume and abort stay with the operator's broker and the CLI. SIP-0069 §14 records this and names what stays off the
  console. The reads are `campaigns.js`, tested under node in CI.
- **The operator's surface** (SIP-0115 slice 5, #2888; §10d; SIP-0109 §24df). The operator's `campaign-supervisor` and
  `campaign-triage` principals read the goal set and its derived backlog, with no scope changed. **A gate's evidence:**
  `GET /api/v1/campaigns/{id}/ledger`, which the operator's reviewer reads, names each goal-set version's `backlog_item` and
  `goals_revision`, and the version an open gate can be on carries `goal_evidence` (the goal, the item and the expected
  results it serves, at the revision it is bound to). A requirements Campaign's rows are unchanged. **Assessments:**
  `POST /api/v1/projects/{id}/goal-set/assessments` records the operator's or the owner's judgement of one expected result in
  a Campaign (`reading`: `met`, `not_met` or `unclear`; `cause` with `not_met`: `app_work`, `framework_defect`,
  `framework_gap` or `needs_owner`; `issue` with a framework cause; `evidence` by id; `log_seq`, the control-log row the
  evidence was read at; `source_ref`, the operator's signed statement). It needs no Campaign grant, a completed Campaign takes one, and it is append-only and decides nothing.
  `GET …/goal-set/assessments` is the history and `GET /api/v1/campaigns/{id}/assessments` how each result stands now
  (`current`, `stale`, `conflicting` or `unassessed`). Migration `2103_goal_set_assessments.sql`. The Campaigns plugin's
  placeholder is replaced by that view, and the goals panel shows it on each expected result, with the Campaign's own
  text where a pinned revision defines the result differently.
- **A source-backed change can remove a file** (#2612, SIP-0112 H.23). A step removes a file with a `delete:<path>` fence
  with nothing inside, shown to the steps that may use it. `development.develop` and its repair may remove any text
  file of the product; `qa.test` and its repair only a test one of the product's runners holds. A path outside the
  product's tree, a binary or generated file, one the same emission writes, or one outside the step's grant is refused
  by name, and the emission with it. A removal is stored in order among the writes, later tasks are shown the tree
  without the file, and delivery patches it out of the candidate: `changed_paths` names it, the product's own checks
  run without it, and the captured commit and its patch lack it. A repair's removal is taken in the end-of-plan round
  (H.20) and refused inside the plan, where the verifier can't hold one. A fence reading `delete:` wrote an empty file
  before. Runs with no pinned source refuse the form.
- **A regression at a source-backed run's end of plan gets one repair round** (#2613, SIP-0112 H.20). When the
  product's own checks read `regressed`, the run no longer fails there: the regression enters the plan's correction
  chain (analyze, decide, repair) through the same budget check and run counter as an in-plan failure, about the
  plan's last source author. The analysis and the repair read each blocking check as the product's runner read it in
  the sandbox: its id, exit code and output tails, never a re-run in an agent's image (#2913). The repair is stored as
  that task's own and the candidate is delivered again; its verification records `repair_of`, and every check that
  regressed must execute and pass. A spent budget, a round that repairs nothing, or a second regression fails the run
  as before, the verification naming the checks. One round only, whatever budget remains. Runs with no pinned source
  are unchanged.
- **A size preflight at a repository-backed Campaign's start** (#2889; SIP-0112 H.21, SIP-0109 §24db). Before its
  calibration record is written, every task type the Campaign's increments dispatch (`dispatched_task_steps`, the
  reading the #2810 guard now shares) is composed on the product's tree at the record's commit and counted by the
  composer's own estimate with its completion reserve, against the window of the model its squad binds the role to.
  A binding that can't fit, measured at the least its prompt can be on that tree, refuses the start (409
  `CALIBRATION_REFUSED`, cause `blocking_gap`, gap `prompt_over_window`), naming each task type, role, model, size,
  reserve and window, and nothing is written. A model with no known window, a squad or proposal profile that can't
  be read, and a tree that can't be read or is past 2.4's limits refuse it as `size_unmeasured`. A product that fits
  starts as before, and a sample application's Campaign is never measured.
- **Unattended resume** (SIP-0109 §24da, #2891; the 2.6 plan's D6 and D7). A Campaign declares
  `policy.unattended_resume`: the escalation classes the operator's `campaign-supervisor` principal may resume on its own,
  `plan_gate` (a plan gate the tier escalated, answered at the gate), `in_cycle_failure` (a `repair` or `retry` after
  the cycle's own failure, within the per-increment limits) and `launch_blocked` (the relaunch). It is fixed at
  creation and part of the creation hash when set; an unknown class, including the never-classes (an upstream
  conflict, a limit's pause, a security finding, the owner's pause), is refused at creation. Anything else the operator
  asks is refused 403 `RESUME_NOT_DELEGATED` with its reason; every delegated resume and every refusal is a
  control-log row naming the principal, the class, the escalation and the definition hash (refusal
  `resume_not_delegated`, migration `2002`), and the digest lists them. The owner's pause revokes the grant until the
  owner resumes. The supervisor seat's refused resume is now recorded rather than refused unwritten.
- **A criterion already met is found as soon as its test exists** (#2890; SIP-0109 §24cz, the 2.6 plan's D9). On a
  repository-backed increment, once the qa task's criterion files are stored on the run, each is run alone on the
  product's own runner in the sandbox against the campaign branch's head, with no development emission on the tree.
  One that passes there is already met: the run ends with `criteria_not_checkable` before anything is delivered or
  judged (a new cycle ending, migration `2003`), and §10's new row 19 returns the increment to a new proposal told
  which criteria the head meets, counted toward neither `max_unaccepted_increments` nor
  `max_rejected_proposals_in_row`. The reading is the run's `criterion_head_check` record. Where the check can't run
  (no sandbox or clone, no profile at the pin, a runner with no test-id reader, a sandbox error) the cycle proceeds
  as before and the skip is logged with its reason; acceptance's own read stays the last line.

- **A Campaign's close records what contribution is due, and the supervisor opens it** (#2861; SIP-0109 §24dc,
  SIP-0112 H.22). The row that closes a repository-backed Campaign (its terminal decision, or the abort) records
  `contribution`: `{due: true, accepted: [cycles]}`, or `{due: false, reason: "no accepted increment: …"}`, derived
  under the Campaign's lock and outside the request's hash. A close pushes nothing and opens nothing, whatever the
  deploy holds: the owner chose to drop the automatic open on 2026-11-04, keeping §24ci (b) as ruled. The supervisor
  opens it: `POST /api/v1/campaigns/{id}/contributions` (`campaigns:manage`, `token` required) or `squadops campaigns
  contribute <id> --token-from-gh`, through E.4.3's contribution path: the branch's head with the criterion files
  its increments froze renamed out of the `criterion_` stem and moved off the root (`test_criterion_T1.py` →
  `tests/test_campaign_<hash>_T1.py`, #2860's interim made the rule), each live one first run on the product's runner
  in the sandbox where it moved, pushed as `squadops/<campaign>`, never forced, the review request opened, and
  recorded `pending` as one of the Project's contributions under the Campaign's id (`campaign_id`, `run_id:
  campaign`), so a sync tracks its merge as any contribution's. Merging stays the owner's. A failed attempt, a moved
  criterion that doesn't hold among them, is a `contribution_failed` row on the closed Campaign (migration `2004`),
  and the supervisor's next request tries again.
- **A read-only signal for accepted Campaign work not yet in a Project's integrated commit** (#2863; SIP-0109 §24dc).
  `GET /api/v1/projects/{id}/unintegrated-increments` (`cycles:read`) lists each accepted increment the Project's
  `integrated_upstream_commit` doesn't carry: `campaign_id`, `campaign_state`, `cycle_id`, `title` (its backlog
  item's, or null), `commit`, `standing` (`not_contributed`, `contribution_pending`, `merged_not_synced` or
  `contribution_closed`) and `review_url`. A run's own contribution counts beside its Campaign's. An empty list means
  every one is integrated; a sample application is refused (409 `NO_SOURCE_REPOSITORY`). A forge merge is read only
  once a sync records it (#2862 isn't built), so until then it stands `contribution_pending`. A request closed
  unmerged keeps blocking: the owner reopens it on the forge, merges it with a merge commit and re-validates, and
  `campaigns contribute` can't do that for them. `squadops projects unintegrated <project>`.
- **Candidates promoted or dropped, and a backlog item split, each a goal-set revision naming its action**
  (SIP-0115 slice 3, #2886; SIP-0115 §10c). `POST /api/v1/projects/{id}/goal-set/candidates` adds a candidate;
  `…/candidates/{id}/promote` moves it into the backlog keeping its id, at a position or the end, serving the results
  named; `…/candidates/{id}/drop` drops it with the reason; `…/backlog/{id}/split` puts two or more new items in its
  place, inheriting what it served unless they say otherwise. Each is written against an expected revision, answers
  201, and the revision carries `change` (`candidate_added | candidate_promoted | candidate_dropped | item_split`,
  with the subject, the position taken, the parts a split produced and the Campaign the operator acted within; migration
  `2101_goal_set_revision_change.sql`). The owner (`admin:write`) may do each; the operator's supervisor seat
  (`campaigns:supervise`) adds freely and promotes, drops or splits only within a Campaign the owner has granted it
  (named in the request; live, on this Project, reading this goal set; `403 NOT_DELEGATED` otherwise), appending a
  promoted candidate and never reordering (Q41). **The grant** is the owner's, on each Campaign the operator should curate,
  whoever created it (the owner's ruling of 2026-11-04): `POST /api/v1/campaigns/{id}/goal-delegation`, `squadops
  campaigns delegate <id> --reason …`, `campaigns:control`, so the supervisor can't grant itself. It is a
  `goal_delegation_granted` control-log row for the Campaign's life, which a completed Campaign refuses (migration
  `2102_campaign_goal_delegation.sql`; SIP-0109 §24dd). A split waits (`409 BACKLOG_ITEM_IN_PROGRESS`) while a live Campaign
  reads the item `proposed` or `in_increment`; the derived backlog reads a split parent as `removed` with
  `split_into`. `squadops goals candidates|promote|drop|split`.

### Fixed
- **SquadOps names no external supervisor** (the owner's ruling of 2026-11-07, SIP-0115 §10e): what drives a Campaign from outside is an
  API client, and the product calls it the operator, in its code, console, messages and the safety guarantee's label. No route,
  scope or field changed, and a guard holds it.
- **A qa suite is shown the code it calls** (#2952): a focused `qa.test` and a qa repair see what the suite imports, and the
  files the task names, from outside its package, counted in the prompt budget. On a product whose suite and helper live apart,
  qa guessed the helper's field names and a real count read 0. `test_report.md` no longer reads a suite left to the product's
  runner as a failure (#2949).
- **A repair cycle keeps the ending its run declared** (SIP-0109 §24cz, #2946): a repair whose test already passed on the head
  recorded `single_workload_ended`, so the Campaign escalated at row 9 instead of proposing anew at row 19.
- **A proposal keeps what the product already does inside the criterion that changes it** (#2935, SIP-0109 §24di). BT-2's
  item was half true on the head, so its proposal wrote the half that held as its own criterion, whose pass on the head
  abandoned the whole increment at row 19. The product proposal's request now shows the case.
- **A repaired test that passes on the head no longer abandons a backlog item** (#2933, SIP-0109 §24dh). A qa repair
  rewrote BT-2's test with a fixture the product filtered out, so its assertions ran over nothing and it passed on the
  head; row 19 then discarded development's correct change as "already met", and the next proposal was told so. The head
  doesn't change between a suite's failure and its repair, so that pass is news about the test. A criterion file a repair
  rewrote is now run on the head before the repair is accepted: passing there refuses the repair, spends the round and
  tells the next one. A later emission that still passes fails the run instead of abandoning it, and neither reading
  writes the record the next proposal is briefed from. A first emission that passes on the head stays row 19.
- **A closed, unmerged Campaign contribution can be dismissed** (#2926, SIP-0109 §24dg; the owner's choice of
  2026-11-05). It kept blocking the operator's integration gate with no way to clear it. The owner's
  `POST /api/v1/campaigns/{id}/contribution-dismissal` (`squadops campaigns dismiss-contribution <id> --reason …`,
  `campaigns:control`) records "this work won't land" as a `contribution_dismissed` control-log row, with who, why and
  the commit and review request, and the row leaves `GET /api/v1/projects/{id}/unintegrated-increments`. Anything but a
  closed, unmerged contribution is `409 CONTRIBUTION_NOT_DISMISSABLE`, a retry with its key replays, and nothing is
  deleted. Re-opening is not built. Migration `2104_campaign_contribution_dismissed.sql`.
- **A suite that fails on the product's runner is read there, not in the qa image** (#2913, SIP-0112 H.24). When the
  runner ran a product's suite and it failed, the agent's result stood, so an image that died on a dependency it lacks
  (Shelfnote's `slugify`, exit 4) stayed the evidence: the analysis called it an environment issue, the repair changed
  nothing, and the real failure (`PATCH /books/{id}` answering 400) reached neither, which ended the Campaign. The
  runner's reading now replaces the image's, which stays beside it; a run that didn't exit leaves the agent's result.
- **The console's API proxies forward the query string** (#2915). `/api/v1/*` and the two chat proxies forwarded the
  path alone, so through the console's own port `?project_id=` reached the runtime API missing (a 422) and `?limit=`/
  `?offset=` read as the default page. Hidden on the Spark, where Caddy sends `/api/v1/*` to the runtime API directly.
- **The backlog says which limit ended a Campaign on an item** (#2911). The ledger's projection of a decision left
  out its `cause`, so an item a Campaign ended on read "the campaign ended at §10 row 4 (None)"; the ledger's
  outcome now carries `cause` and the backlog names it. Seen on the Shelfnote Campaign `cmp_5947cfb57197`.
- **The console's write buttons execute** (#2903, #2904). Every plugin posted `{command_id, params}` to the shell's
  command route, whose body is `{command_id, args, dry_run, confirmed}` (Continuum v1.0.2), so each handler got `{}`
  and the bus's 200 `status: failed` passed as success; and no plugin sent `confirmed`, so a confirm-level command
  (`gate_reject`, `cancel_cycle`, `cancel_run`, `set_active_profile`) was answered `pending` and never ran. The body
  is built once, in `console/continuum-plugins/shared/commands.js`: it posts `args`, reads the answer's `status`
  (`success` only; a `failed`, `timeout` or `denied` answer and a handler's relayed API refusal are shown as the
  failure they are), and on `requires_confirmation` asks the user — the reject and set-active dialogs — and re-posts
  the same body with `confirmed: true`. The create modal also read the handler's `cycle_id` from the answer's top
  level rather than its `result`. Guards: no plugin names the route or a `params` key
  (`tests/unit/console/test_command_bus_bodies.py`), the helper's node tests
  (`console/continuum-plugins/shared`, `npm test`, now a CI step), and the console app's route entered with the
  plugins' bodies. SIP-0074 §5.1 and SIP-0069 are unchanged: the behaviour is theirs, restored.
- **A private Node package that declares a module interface is a package surface,** so a criterion on a product
  like battle-trainer can name its interface (#2875, PR #2879; SIP-0112 H.17).
- **The qa plan proposer's worked example is in its product's runner's terms,** pytest or vitest/jest (#2876,
  PR #2880).
- **A product's suite the qa image couldn't run is read on the product's own runner,** whatever else failed
  (#2877, PR #2878; SIP-0112 H.18).
- **A dev repair's retest is judged on the product's runner:** the failed task's own suite, with the repaired source
  on the tree, where before the repaired source was read as the suite and nothing was judged (#2881, PR #2898).
- **A product's suite on its own runner gets the product's whole tree at the pin,** lockfile included, with the
  run's changes laid over it. Before, an npm product's `npm ci` failed setup on every run (#2900, PR #2902; SIP-0112
  H.19).

### Documentation
- **The 2.6 plan adopted** on the owner's rulings of 2026-11-03: battle-trainer is the proving Project (PR #2883).
- **SIP-0115 Project Goals and Backlog accepted** as 2.6's headline, and the plan's new items filed and placed
  (PR #2897).

## [2.5.1] — 2026-11-03

**A patch on 2.5, an odd line that is feature-free by rule, carrying one addition by the owner's decision.**
On 2026-11-03 the owner chose to acknowledge the one feature merged to main during the 2.6 plan's spikes. The tag is
cut from the tree those spikes ran on, not from a branch of fixes only. #2854 is recorded as a fix: a ruling's notes
were recorded and then dropped.

### Added

- **A registered product's file at the Project's integrated commit,** `GET /api/v1/projects/{id}/source-file?path=`
  (#2855, #2856). It is read-only, so the crew's Campaign drafting reads the goals a Campaign will actually work from.
  Spike 2 needed it, and it is the one feature this patch carries.

### Fixed

The 2.6 plan's §0 and §0a spikes found the first ten on `prj-shelfnote`. The rest are the 2.5 cut's own open
defects, on a Campaign's path or in the cut's tooling (D11).

- **A product's `qa.test` failing only `tests_pass` in the qa image is judged on the product's own runner** (#2818,
  #2835). A product's suite is re-judged when the qa image fails it beside environment-sensitive checks, and a
  skipped row isn't a failure (#2838, #2840). The suite's workspace id is in the sandbox's alphabet, and a judgement
  that can't run leaves the agent's result (#2845, #2846).
- **A repair or retry binds its proposal's approved version,** not the launch block's first (#2824, #2836).
- **The campaign supervisor answers a Campaign cycle's plan gate,** and only a Campaign cycle's (#2837, #2843).
- **A repository-backed increment's plan gate reads its approved change request as its design** (#2796, #2844;
  SIP-0109 §24cs).
- **An already-met criterion beside discriminating ones is kept as a preservation check,** and row 16's abandonment
  counts toward no unaccepted limit (#2849, #2850; SIP-0109 §24ct).
- **A busy engine serving only declared models is a quiet box,** so the crew's own model call on the shared
  TensorFold engine no longer blocks a Campaign launch or a run start (#2851, #2852; SIP-0109 §24cu, SIP-0111 §9n).
- **The notes on an increment's approval reach its framing** as the reviewer's guidance. Before this, an
  `approved_with_refinements` ruling's notes were recorded but never shown to a model (#2854, #2857; SIP-0109 §24cv).
- **A product's criterion file sits beside its runner's own tests,** and the plan gate refuses a planned file that
  shares a basename with a criterion file or a frozen verifier. A root `test_criterion_T1.py` and a qa test of the
  same name under `tests/` had stopped pytest at collection (#2858, #2859; SIP-0109 §24cw).
- **A criterion file is never placed under a file name the product already holds elsewhere** in its tree, which
  would stop pytest at collection (#2860, #2865; SIP-0109 §24cx).
- **tree-sitter is pinned below 0.26.** 0.26.0 corrupts the tree of a JS/TS file past about 257 lines, or kills
  the parse worker, so a product's long module had no anchored-edit entities. 0.25.2 parses the same inputs
  clean (#2814, #2866).
- **A product's qa run is bounded** (#2817, #2867; SIP-0112 H.16):
  - The qa image's suite runs under the framework's own, empty pytest configuration, never the product's. A
    product's `python_files`, `addopts`, `required_plugins`, `filterwarnings = error` or `strict_config` no longer
    stops or fails it.
  - A product runner's file pattern names a test only under that runner's roots.
- **A develop task's typed check on a criterion file the merge gives to qa is resolved as its evaluator reads it:**
  a command against its `cwd`, a glob against the files. A `frontend_compiles` on it is re-pointed to a file the
  task keeps, not dropped (#2804, #2868; SIP-0093 §15c).
- **`qa.test`'s monolithic prompt chooses its validation plan by one rule, shared by the handler and the budget,**
  and a plan that is also a source file is counted as often as it is shown (#2809, #2869; SIP-0110 §5ap).
- **A correction repair's call, its anchored-edit retry included, is refused by name over its model's window,**
  never sent and never truncated past its output instructions (#2813, #2870; SIP-0110 §5aq).
- **The release records attach scans for held-out step values and goals** as well as credentials, refuses to run
  with no suite named, and leaves a file out only through a withhold list with reasons (#2830, #2871).

### Documentation

- **The 2.6 plan drafted for outside review,** §0's CLI spike adopted, and §0a's second spike, crew-driven from Buzz
  on outcome goals (#2832, #2853).
- **Project Goals and Backlog filed for design review** (#2833), proposed as 2.6's headline.
- **The v2.5.0 release package:** the cut's evidence, screenshots, the records on the Release, housekeeping (#2831).
- **The TensorFold 1.x upgrade deferred to 3.x** by the owner, replacing the 2.5 plan's placement in 2.6 (#2829).

### Security

- **`pyasn1` 0.6.4 → 0.6.5** in the agent image's lock (`CVE-2026-119194` to `CVE-2026-119197`), and in
  `ci-constraints.txt`.
- **The evaluator image's `minimatch` 10.2.6 → 11.0.1** (`GHSA-g3hv-75wg-m249`), pinned by `overrides` under
  eslint 10.12 and typescript-eslint 8.71. The evaluator's tag moves to **`-8`**. The delivered-lint runner's
  output on a fixture tree is byte-identical under both versions, and Lighthouse, axe, the driver and the
  Chromium pin are `-7`'s, so `-8`'s quality series start fresh as every tag's do.

## [2.5.0] — 2026-10-30

**The 2.5 line: an odd minor, a stabilization release, feature-free by rule. It finishes what 2.4 shipped apart: a
Campaign on a repository-backed Project, which 2.4 could calibrate but not launch (#2619). It re-cuts the yardstick
once, and fixes the checks, the correction loop and the operations the 2.4 line found weak** (plan
`docs/plans/2-5-0-plan.md`, adopted 2026-10-24, D1–D12 ruled). Each Track A item completes a shipped feature and adds
none. The MacBook lane built Project Lifecycle Management's half of Track A until 2026-10-28, when the owner moved its
remaining work to the Spark lane. A second review on a shared contract has since gone through the owner (SIP-0112
H.12, #2768).

**The claim is narrowed** (the owner, 2026-10-29: "Narrow the claim, go to cut"). 2.5 claims a Campaign on a
repository-backed Project through its calibration record, proposal, binding, launch, reconciliation and evaluation. It
doesn't claim an accepted increment on a product whose in-cycle tests need the product's own dependencies (#2818). IR-5,
IR-6's increment half and IR-9's increment reading were not exercised, since no increment was accepted on either
demonstration product. Nothing was accepted onto a campaign branch, so the review-request push (#2772) wasn't
exercised either.

**The cut's evidence** (`docs/plans/2-5-0-cut-preregistration.md`, registered in #2822 and #2825, read in its §15), on the final deploy `dep_eb111413d45d` (`f69ce0e2`) on the frozen TensorFold recipe:
- **the counted set:** 4 of 4 regression rolls accepted, two per stack, with memory disabled. Every criterion was verified (21, 21, 21, 18), every boot audit passed, and the rolls took 2, 2, 0 and 0 correction rounds;
- **P1, P2, P3, P5, Q2, Q6 and Q7 held:** every model call was the frozen recipe's, with no other caller's load in any window; all 247 tracked loaded checks answered in every roll; memory stayed inert (45 exposures, 45 envelopes byte-exact); D12's note reached every QA first call and nothing else; no plan asked the list's order (#2557);
- **Q1, the no-loss reading on suite revision 6, was falsified on one tree:** FastAPI + React roll 1 lost two always-pass scenarios. Its own manifest declared `GET /runs` as a wrapper object, and its join form is labelled differently. That is build variance the PRD leaves open, not a 2.5 change. The owner chose "Cut with it recorded", and a stack convention for a collection endpoint's shape is placed in 2.6 (#2826);
- **the shakeout** met its exit rule in round 1 of 3, and **the repeats** on the final deploy held IR-2, IR-3 (a)–(e), IR-4 as a leak test, IR-6's calibration half, IR-7, IR-8 and #2780's anchored page. The `z_continuum` repeat found #2824, placed beside #2818 in 2.5.x or 2.6;
- **beside the set:** IR-1 and IR-8's registry half passed.

**A Campaign on a repository-backed Project (#2619).** Its design is SIP-0112 H.4, SIP-0109 §24bv and SIP-0113 §10l
(all 2026-10-21), and each build is recorded where it diverged.
- **The derived development profile** (contract 8; SIP-0112 H.6, H.7): what the squad's roles depend on in a product,
  read from the pinned tree at every baseline capture. That covers its languages, test runners and their test-id
  readers, lint tools, toolchains and start declaration. Each gap is named `blocking` or `disclosed`, and `projects
  configure` and `projects show` report them (#2716, #2726). A blocking gap refuses the Cycle work it meets, at the
  create path the launcher shares. Plan authors are shown a confined gap's paths first (H.8; #2734). vitest's test-id
  reader is given only where the runner's output is what it reads, and the gap says why where it isn't (H.10; #2769).
- **The recipe:** a product's cycle seeds no skeleton and is shown its own test runners. Its increments take the
  stack-less `campaign-increment-source` profile, and the sample applications' profiles keep their stack (H.11, which
  narrows the plan's row; #2766). A product made from a blueprint runs under that blueprint's development profile,
  shown its conventions without the blueprint's test placement (H.13; #2773).
- **The start is a calibration record, not a cycle:** `campaigns start` on a repository-backed Project records its
  baseline commit, configuration revision, tree identity, inherited checks and disclosed gaps. It is refused with 409
  `CALIBRATION_REFUSED`, writing nothing, when no record can be written (§24bv point 1, §24cc; #2738). A sample
  application's start still launches its calibration cycle.
- **The accepted tree is one campaign branch** in the managed clone. An accepted increment is promoted from its own
  captured commit, and the branch's ref moves only by compare-and-swap (§24bv point 2; #2740).
- **An increment is pinned at the campaign branch's head:** contract 1 gains `pinned_commit`, `pinned_from` and
  `previous_verification_ref` (H.9; #2761). The launcher reads the head at drain, and an intent binds no tree before
  then (§24cd point 1; #2763). The candidate's checks are compared with the verification that made the head
  (§24bv point 3; #2764).
- **The proposal reads the product at its head,** with the objective's requirements source in place of a manifest, and
  each criterion's test is placed under the product's own runners (§24bv point 5, §24cj; #2771). Its scope governs
  the product's files, and the stack's QA test namespace is the framework's (the owner's option 1; #2743; #2748).
- **Acceptance runs on the product's own runner in the sandbox,** in place of `qa.evaluate_increment` (§24cd point 6,
  §24cl; #2774). A vitest test-id reader joins pytest's, and pytest's reader carries each failure's exception class
  (§24ci (a); #2757; #2764).
- **The client routes are rendered on the candidate,** started in the sandbox from the product's declared start
  (§24co; #2777). A `client_route` criterion may name its view's anchor, so a route the request adds can hold (§24cp;
  #2779; #2780). A declared catch-all route is read where no declared route is served (#2754; #2755).
- **The branch follows upstream:** before each launch it is rebased onto the commit the Project reconciled, after the
  create path's own gates pass there. The rebased head is verified by the product's checks. A conflict escalates as
  `CAMPAIGN_BRANCH_CONFLICT`, and a regressed head as `REBASED_HEAD_REGRESSED` (§24bv point 4; #2770).
- **The review request is the supervisor's push** (`squadops campaigns push-review`, `POST
  /api/v1/campaigns/{id}/review-pushes`), with the supervisor's own token. Every push after the first carries a lease
  on the commit last pushed, and a branch someone else moved is refused with 409 `REVIEW_BRANCH_MOVED` (§24ci (b);
  #2772).
- **Outcome Evaluation reads the product:** a campaign cycle is evaluated at its end on the commit its delivery
  captured, started from the Project's own declaration (§10aa; #2414, #2592; #2778). The Campaign's baseline reading is
  the calibration record's commit, evaluated as the record is heard, and a product made from a blueprint is linted by
  its rule set (§10l, §10ac, H.14; #2788).
- **An owner's pause or abort holds across a cycle's hearing.** The campaign is read again before each write, and a
  paused campaign's ending waits for its resume (§24cq; #2789; #2792).
- **What the demonstrations found, each fixed before the cut:** a criterion file both a development task and a QA task
  claim is the QA task's at the merge (SIP-0093 §15b, SIP-0109 §24cr; #2795; #2802); a `qa.test`'s and a correction
  repair's prompt budget counts only what its prompt shows, through the function its handler renders it with (SIP-0110
  §5an, §5ao; #2805, #2810; #2807, #2812); and a product's QA suite runs on the product's tree (H.15; #2815; #2816).
- **The demonstrations, pre-registered and read** (`docs/plans/verification-sets/2-5-0-demonstrations-preregistration.md`;
  #2787, #2820). On private copies of two products, `z_continuum` and `z_shelfnote`: IR-3 held, (a) to (e); IR-4 held
  as a leak test; IR-7 and IR-8 held; IR-6 held on the calibration records only. The products' increments were
  stopped in turn by #2795, #2805, #2810 and #2815, each fixed, then by #2799 and #2818.

**The yardstick, re-cut once** (SIP-0113 §10x, §10y).
- **The evaluator's `-6`:** a control's name is read past a trailing colon (#2706). A click may say `if_enabled`, so a
  build that disables its control reads as one that refuses the click (#2659). The image's npm lock has no advisory
  left: the five accepted for 2.4.0 and the three older ones are retired, and the accepted-advisory list is empty
  (#2712, #2469; #2717).
- **The evaluator's `-7`, the finer quality reading:** axe by node, the failing audits by id, and the sandbox's
  plain-HTTP audits apart (#2637; #2762). The owner approved its design on 2026-10-28 (§10y; #2724). Read on the
  window's 20 trees, S1 and E hold and S2a falls for both new measures, so they stay reporting-only (§10z; #2767).
- **Held-out suite revision 6,** approved on the owner's delegation: #2659's two-form scenario, and the eight step
  values already public replaced. **Its re-read:** the 2.4 cut's eleven trees on revisions 5 and 6, on `-7`. No HTTP
  result of 275 and no page result of 66 moved, and revision 6's always-pass sets are 2.4's, id for id (#2806,
  #2808).
- **A scenario's HTTP checks read the values its steps saved,** and a name nothing saves is refused when drafted
  (§10ab; #2784; #2785). The held-out markers read a step's path segments, never a declared route's words or a
  reference to a saved value (§10ad; #2786; #2794).
- **A failed start's cause is kept:** its detail and the app's last lines are on the evaluation record, its package
  (version 8) and the runtime's log (§10ae; #2793; #2797).
- **The workhorse PRD's core list shows runs in the order they were created,** with date sorting left in Expansion
  Tier 1 (D3; #2557; #2811).

**The checks and the correction loop.**
- **`contract_assertions_match` refuses a status assertion on a request that reaches a declared route only with a
  required path segment empty,** unless the assertion is the router's own answer (#2297; #2728).
- **A slot revision that drops its failing assertion's subject is refused** as `slot_subject_dropped` (SIP-0104
  §13f; #2664; #2746).
- **A repair whose every file write was dropped is spent, not refunded,** and the next round is told which paths and
  whose grant (#2521; #2727).
- **A handler's input refusal ends the run as `input_refused`,** read as `input_contract_failure`. The attribution
  registry is version 2, so failure records before and after it read differently (#2553; #2729).
- **A QA first call is sent the cut-off re-ask's clause,** "keep any reasoning short so that the output fits.", on
  `qa.test` and `qa.test_repair` only (D12; #2253; #2759). Its evidence: on the 46 QA calls the cap had cut, the
  clause finished 39 against 14, and on 80 calls that weren't cut it cost no pass the sample could see (#2747, #2752,
  #2753).
- **A Next.js page criterion's test loads its page through a frozen page loader,** so a page the change adds can
  discriminate (#2602; #2749).

**An increment's own identity (#2578).** A campaign cycle names its increment in an indexed `increment_id`, set by
the launcher from its own binding, and its flow runs carry `increment:` and `kind:` tags for operators (parts 2 and 3;
#2739). The ledger lists each proposal version's cycles, a repair or retry attached by its own launch's binding (part
4, SIP-0109 §24cg; #2741). An uncounted Campaign read the records on every cycle kind, and it ended `success` (#2750,
#2756).

**Operations and hardening.**
- **The legacy per-agent LanceDB store is retired** after a re-inventory found all eight stores empty. `MemoryPort`,
  its adapters and `lancedb` are gone, and the eight `*_memory_data` volumes leave compose on the owner's OK (D4;
  #2184; #2735).
- **Monitoring:** the Spark's thermal alert reads no data as OK. A host exporter that stops is its own alert,
  `host-exporter-down`, and the deploy starts `node-exporter` on Linux and `dcgm-exporter` where the GPU's CDI spec is
  written (#2433; #2730).
- **A service token that expired while the host slept is refreshed,** read on both clocks (#2493; #2718).
- **TensorFold:** a deploy records its served model's weights, the checkpoint its frozen recipe pins, and says which
  named models it doesn't serve (#2561; #2732). The key file keeps other callers' labelled keys, and only the
  `squadops` line is ours. A two-lane candidate recipe sits beside the frozen one, opt-in (the owner's #2742, part of
  #2286). `engine_callers.py` reads the engine's request counter by key label, and its gauges, from inside the deploy
  (#2823).
- **Smaller fixes:** a managed clone's missing directory is named, not read as git missing (#2672; #2719);
  `update_sip_status.py` stamps UTC (#2710; #2720); the release captures name the browser's own load error (#2713;
  #2721); `run_prose_lane.sh` runs under macOS's bash 3.2, with a guard (#2402; #2722); a replay call that fails before
  any answer records its exception's type, never its text, which can quote the bearer key (#2744; #2801); the
  held-out pre-push hook no longer ends silently on git's SIGPIPE (#2800; #2803); the held-out sweep walks each
  cycle's vault under its own project (#2819); and the worktree hygiene sweep judges only the checkout's own
  worktrees (#2751; #2821).
- **Loaded checks** for each batch: 247 tracked rows, 68 more than 2.4's 179 (#2725 and each change's own rows).

**Dependencies and CI.** `lancedb` leaves the agent extra, and the locks are recompiled; the tests' SIP-042 block goes,
and with it 46 pins in CI's constraints (#2735). The evaluator image's npm lock is clear of advisories (#2717). CI's
integration job pulls its services from the mirror with retries and falls back to Docker Hub (#2560; #2731), and a
failed image build in the integration tests reports its stderr's tail (#2790; #2791).

**Plans and SIPs.** The 2.5 plan, adopted (#2715), revised on resuming (#2745), and run as one lane from 2026-10-28
(#2768). SIP-0109 §24cd, §24bv points 2–4 as built (#2733), and the owner's rulings on §24cd point 7: #2757 placed in
2.5 and #2421's remainder moved to 2.6 (#2758). SIP-0113 §10y and §10z (#2724, #2767). The pre-registrations and
readings of Track B's re-read (#2806, #2808), Track D's uncounted Campaign (#2750, #2756) and the demonstrations
(#2787, #2820). The cut's pre-registration and registration (#2822, #2825), and the v2.4.0 package (#2714).

**Not in this release:**
- **An accepted increment on a product whose in-cycle tests need its own dependencies** (#2818), placed first in 2.6 or
  a 2.5.x patch (the owner, 2026-10-29), with the product-path findings the demonstrations filed: #2799 (a vitest
  product's page criteria), #2817, #2796, #2814, #2809, #2813, #2804, #2798 and #2783.
- **A Campaign's repair or retry of an increment whose approved proposal is a revision** (#2824), found in the cut's
  `z_continuum` repeat. The owner chose "Name it, fix after", and it is placed in 2.5.x or 2.6 beside #2818.
- **The cut's Q1 loss on one tree** (#2826), recorded by the owner's ruling.
- **Deferred to 2.6:** held-out suite revision 7 (#2723), by the plan's deferral rule; the box lease (#2287) and the
  scripted squad (#2495), deferrable and unbuilt; #1469 and #2286's remainder (the owner's "Yes to both",
  2026-10-29); an owner-approved evaluation secret resolved at start (#2421's remainder, 2026-10-28); and the TensorFold
  1.x upgrade (#2230, D5).
- **Features, by parity,** each waiting for 2.6's plan: the judgement steps (#557, #949, #950), Test-First's greenfield
  gate (#1978), SIP-0112's lifecycle completeness (E.4.5, #2709), a source-backed change's file deletion (#2612) and
  end-of-plan regression repair (#2613), and Outcome Evaluation's outcome target and quality gates (SIP-0113 §4.7).

**Upgrade from 2.4.0:** no new `.env` setting. The runtime API applies migrations 1697, 1698, 1699, 1808, 1980,
1990, 2000 and 2001 at startup. The runner applies each file by name, so 1697–1699 and 1808 apply on a deploy that already has 1970. Rebuild
everything, together (`rebuild_and_deploy.sh all`), and not while a Campaign's increment framing is in flight (#2802).
An older agent beside the new runtime would read QA's bound suite row as unparseable (#2728), and an older sandbox
gives acceptance no pass count (#2774). A deploy builds the evaluator's `…-eslint10.12-7` image when the tag is absent.
`verify_loaded.py` then reads all 247 tracked rows. Compose no longer declares the eight `*_memory_data` volumes; they
stay on the box, unmounted, until someone removes them. Grafana reads the new alert at its restart. The frozen
TensorFold recipe is `infra/tensorfold/recipes/qwen27b-nvfp4.yaml`, and the cut's set ran on it. The two-lane candidate
is opt-in, through `engine_switch.py`.

## [2.4.0] — 2026-10-23

**The 2.4 line: an even minor, a feature release with one headline per lane. Project Lifecycle Management (SIP-0112,
the MacBook lane) develops a product SquadOps doesn't own, in that product's repository, by its own checks and through
its own review process, and starts a greenfield product the same way. Outcome Evaluation's phase 1 (SIP-0113, the
Spark lane) is the yardstick, reporting only** (plan `docs/plans/2-4-0-plan.md`). Project Lifecycle Management is the
headline because Outcome Evaluation's feature half didn't ship whole, as the plan ruled it would be then (D14). On the
measurement window's record the owner split that feature half (D4, 2026-10-22): the proposal is now shown its
campaign's outcomes, and the outcome target is held. SIP-0110's memory entry points ship beside both, and QA's half of the
risk-first test instructions (#1966) was adopted on 2026-10-23.

**The cut's evidence: PASS** (`docs/plans/2-4-0-cut-preregistration.md`, registered in #2703, #2707 and #2708, read
in §13). It was read on the final deploy (`b3acbc82`, `dep_d7ff50b9b39c`):
- **the counted set:** 4 of 4 regression rolls accepted on TensorFold, two per stack, with memory disabled. Every
  criterion was verified (22, 17, 21, 19), every boot audit passed, and the rolls took 2, 0, 1 and 1 correction rounds;
- **every model call was TensorFold's:** 80 of 80, read from the agents' per-call metrics and matched in their logs;
- **the line's code is what ran:** all 179 tracked loaded checks answered as expected in every roll, `1966` among them;
- **memory inert where it is disabled:** all 45 exposures read `memory_disabled`, and all 45 captured envelopes
  reconstruct byte for byte;
- **#1966's no-loss checks held, so the owner's revert rule wasn't triggered:** every always-pass held-out scenario
  passed on every roll's tree, and no roll had more than one QA repair whose retest passed. Reported beside them: the
  Next.js rolls passed 9 and 10 of 31 scenarios against their baselines' 11–12, mostly scenarios only one baseline's
  surface reaches. One scenario passed on both like-shaped baselines and failed on both rolls;
- **the shakeout campaign met its exit rule in its second round:** the tier decided every plan gate, no increment
  regressed a scenario, the proposal evidence reached every proposal, and no step value or goal reached a squad role.
  Round 1, a diagnostic on a superseded deploy, found #2706;
- **beside the set, on the same deploy:** IR-1 (a cycle of each of the five seeded projects), IR-2 (a standalone cycle
  and a Campaign's on an external Project reading one source context, each unit with its own snapshot) and IR-8's
  registry half passed. #2183's memory acceptance matrix passed, T1–T17: T12 and T6's campaign half on the Spark's cut
  deploy, the rest on the Mac's deploys of main, with five sub-cases held by unit tests and named on the issue;
- **what it does not cover:** the tagged tree differs from the validated deploy only by documents and the version
  string. Nothing under `src/`, `adapters/`, `agents/`, `config/` or `scripts/` differs, and under `infra/` only the
  evaluator's accepted-advisory list, which the image doesn't copy. Outcome Evaluation
  of an external Project (IR-4 to IR-7, and the evaluation halves of IR-8 and IR-9) is not run, waiting on #2619 in
  2.5. #1966 is read on Next.js greenfield builds only, and the memory matrix's Mac cycles ran on `lite-14b`, so they are
  machinery evidence, not quality.

**Project Lifecycle Management (SIP-0112).**
- **The shared fixture landed first:** a small product with one failing check and one binary file, and each lane's
  recorded outputs, freezing four shared contracts with their tests (#2407, #2414; #2440, #2507).
- **One writable Project registry, cut over from `config/projects.yaml` with a guarded rollback.** A required
  selector, `cycles.project_registry_provider` (`config`, `postgres` or `postgres_read_only`), chooses it. On
  `postgres` each config project is seeded once as `READY`; a rollback that would hide a registered Project stops the
  runtime API; and a Project not ready is refused with 409 `PROJECT_NOT_READY` (#2408; #2444).
- **An existing product is registered** through `POST /api/v1/projects` and `squadops projects import`, idempotent by
  key, behind the locator rules: `https`, `ssh` or the scp form, no credential or option-like segment, and none of the
  deploy's own hosts unless allow-listed (#2408, #2459; #2452).
- **Discovery and the inherited baseline.** `projects validate` mirrors the product into a managed clone no agent tool
  reaches and moves it to `READY` at its base ref's commit; the Development Configuration is versioned and checked
  field by field; and `projects baseline --capture` records each of the product's own checks on the pinned source as
  PASS, FAIL (inherited) or UNVERIFIED with its reason (#2409, #2459; #2468).
- **A source-backed run** pins its source context before dispatch, starts from the product's tree, and verifies its
  change by the product's own checks against the inherited baseline, each attributed `inherited`,
  `introduced/regressed`, `resolved` or unverified. An accepted change is captured as one commit, without the squad's
  test records, and the owner contributes it as a review request or a patch (#2410, #2591; #2484).
- **A sync reads the upstream against the approved baseline** and files each changed path by the evidence it
  invalidates (`instructions`, `command_inputs`, `dependencies`, `toolchain`, `contribution_policy`, `source`). A
  contribution reads `integrated` once its commit or merged review request reaches upstream, and `validate`
  re-validates a `READY` Project at the new commit (#2411; #2565).
- **Greenfield:** `projects initialize` writes a blueprint's layout as the first commit of an empty repository the
  owner made, pushed with the owner's token for that one act, never stored or forced; `validate` and `sync` take the
  same token, so a private product can be reached (amendment H.1; #2412; #2584).
- **What the brownfield demonstration found** (amendment H.2): a sync lists SquadOps's own integrated files apart from
  outside change (`source-drift/v2`), and relevant drift holds new cycles until the Project is reconciled (#2606,
  #2608; #2610). An outside instruction change under a running Campaign (amendment H.3) is tested at the launcher: new
  launches wait for reconciliation, and each later cycle binds the new content at its own commit (#2411; #2616).
- **A check that already fails is compared finding by finding when it declares a reader** (`ruff`, `pytest` or
  `lines`; `no-introduced-regression/v2`): a key whose count grew is `introduced/regressed`. The sandbox reads the
  command's whole output before its tails are cut, and each tail says whether it was cut (amendment H.5; #2609, #2622;
  #2620, #2623, #2630).
- **The managed clones are mounted from `./data/repo_cache`,** so a redeploy keeps a captured change not yet
  contributed (#2588; #2589). A baseline capture waits out each step's own bound, not 30 s (#2586, #2605; #2587,
  #2627).
- **The demonstrations, run and read on the Spark** (`docs/plans/2-4-0-demonstrations-readout.md`). A private copy of
  an existing product went through all six brownfield stages, stage 5 holding once #2610 was deployed; the greenfield
  product's first contribution turned its failing backend check to PASS and was read back as integrated (#2410, #2412;
  #2601, #2604, #2611).

**The sandbox (SIP-0102), built by the Spark lane for both.**
- **A Git checkout's tracked tree round-trips exactly:** a `git_checkout` revision origin (X-1); bytes, line endings
  and the executable bit, with every existing revision ID unchanged (X-2); and a refused seed or patch leaves the live
  tree as it was and answers 400, where it had answered 500 (#2419, #2420; #2441, #2442).
- **A product's declared command runs against a pinned revision in a disposable copy** (X-3a), and a product starts
  there from its own declaration (X-3b) (#2421; #2447, #2450).
- **The runtime API reaches the sandbox service through one client** with its own required selector, URL and token;
  seeding, the pinned read and the workspace release are on the port, and the service's apps run on an internal
  network with no route out (`squadops-sandbox-apps`), by name with no host port (#2451, #2473; #2456, #2458, #2460,
  #2461, #2471, #2527).

**Outcome Evaluation (SIP-0113), phase 1: the instruments, reporting only.** No scenario result reaches a squad role,
a row, a gate or a prompt.
- **The held-out scenario store** (`/api/v1/scenario-suites`, `squadops scenarios`): a scenario is a goal, held-out
  steps and checks, content-addressed, and a campaign pins a suite. `scenarios:read` never shows a step, a
  `squadops-supervisor` user drafts, and only the owner approves; a suite file inside a Git working tree is refused
  (#2413, #2464; #2448, #2465, #2476).
- **The runner and the evaluation service:** a cycle's delivered app is started in a disposable copy in the sandbox
  service and its scenarios run outside every squad container. An `EvaluationRecord` is written whatever happened,
  `blocked_unverified` with its reason where nothing could run, and each campaign cycle is evaluated at its end
  (#2414, #2415; #2449, #2450, #2453, #2472).
- **A scenario reaches each delivery as that delivery built itself:** at the declared `http_base` or the stack's API
  prefix, with fields named by concept and resolved on the delivery's own manifest and entity names, and a `where`
  check that finds a listed element by its fields, not its place (#2421, #2464, #2542; #2466, #2467, #2499, #2543).
- **Quality baselines in the evaluator's image** (`infra/evaluator`): Lighthouse and axe per declared page and #1937's
  lint over the tree, each with its delta from the tree an increment built on and from its campaign's calibration,
  like with like only; ESLint now reads `.jsx`. `remeasure_quality.py` reads each measure's spread on an unchanged
  tree (#2416, #2478; #2455, #2474, #2479, #2480, #2501, #2594).
- **One evaluator tag is one image:** the base pinned by digest, Debian's archive by a dated snapshot, and the
  browser's bound measured at 5 s. A deploy builds the image when its pinned tag is absent and never rebuilds under a
  tag (#2580, #2583; #2581, #2661).
- **The intervention ledger** is a classified projection of the control log, never a second record of it (#2417;
  #2454). **Contribution per increment** (`regressed`, `unverified`, `contributed` or `neutral`), read from two
  evaluation records of one suite. The package and digest carry each cycle's readings, held out of every squad task,
  and a campaign declares its work class, by which Autonomous Outcome Reliability reads four inputs per campaign, one
  of them the 2.0 set's seven safety guarantees (#2418; #2470, #2481, #2485, #2487, #2489).
- **Holding out, checked:** a sweep for the suite's step values across the deploy's databases, the window's vault and
  every squad container, reported by count and hashed id (#2590); a pre-push scan of what a change adds (#2615,
  #2650); a draft-time check for values already public (#2617; #2698); and made-up example values in the code (#2614).
- **The browser runner.** A page scenario's browser steps run in the evaluator, each segment its own container on the
  app network. A control not found by its role and names reads `control_absent`, unverified, never failed, and the
  package counts them. A failed page scenario's evidence is scrubbed and readable by the owner alone, and the cut
  purges it and records the count (#2564; #2646, #2647, #2651–#2653, #2655, #2656).
- **A seeded quality reading:** a second instance of each evaluated tree, seeded through its own API and measured on
  every page. Re-measures are their own records, compared only with their own series (#2562; #2632–#2635).

**Outcome Evaluation's readings,** each pre-registered as a mechanism with its falsifier.
- **The measurement window** (`docs/plans/2-4-0-window-close.md`): four campaigns, two per stack, on one frozen
  deploy. The scenarios discriminated on its pairs, each quality measure spread at most 0.03, the ledger matched the
  control log, no evaluation changed its tree, and memory supplied nothing. Two readings were falsified as written:
  one held-out step value was in every agent image (suite revision 4 retired it), and all six counted accepted
  increments read `contributed` (#2502, #2568, #2596).
- **The seeded reading:** stable, and falsified on seeing the increments. No pair moved a seeded measure on a page it
  changed, because the measures are coarser than the change; a finer reading, #2637, is placed in 2.5 (#2562; #2638).
- **The page scenarios, on suite revision 5,** read with a tool whose fault-injected diagnostic runs the same path:
  each main page scenario discriminates on every pair, the fault-injected tree fails where its source passes, and
  three rounds on two trees agreed. The leak check is falsified as written by a value already public, not by a leak
  (#2564; #2657, #2658, #2660).

**Outcome Evaluation's phase 2, its first half: the proposal is shown its outcomes** (SIP-0113 §4.5, #2677; the
owner's split #2678, its design review #2680).
- **The evidence goes on the proposal task's own inputs through a port, and nowhere else,** never into the cycle's
  resolved config, which the registry stores and a retry copies (#2683).
- **What it shows:** the pinned suite's goals as `passed`, `failed` or `not verified` on the accepted tree, each
  quality measure against the calibration, and the accepted increments' PRD sections. A goal carrying a suite marker
  is held back, and a request that copies a goal's statement is refused (#2687, #2688).
- **A change request may name the goals it means to move** (`moves_goals`), seen only by its proposer and the
  supervisor; an id it wasn't shown is refused. The package reads what became of each named goal, by id (#2686,
  #2689).
- **The live reading** (`cmp_ca24f3776ef8`): the evidence reached and rendered in 4 of 4 proposals; 6 of the 10 named
  goals moved, against 0 of the 40 unnamed; no step value or goal reached a new place. "A proposal shown a failing
  goal aims at one" was falsified as written by a proposal shown none (#2690, #2691, #2696).

**Campaigns (SIP-0109).**
- **A campaign declares its stack,** and every launch carries it; a stack it can't run on is refused at creation with
  422 (#2443; #2446). The FastAPI + React shakeout's definition is the Next.js one's twin (#2516).
- **A repair's or retry's block is built from the increment's own keys and its lineage, never copied from the failed
  cycle's:** a retry of a repair starts from the accepted tree, and no earlier cycle's brief rides along (#2558,
  #2576, #2578; #2574, #2699).
- **An accepted repair freezes its criteria with what they assert,** and the digest names one recorded without; one of
  the window's campaigns had lost its evidence package to it (#2595; #2597). A fresh proposal is shown up to ten
  proposals its campaign never approved, each with its ruling's reason (§24bu; #2593; #2598).
- **A cycle stopped at its plan gate built nothing, so it has no verdict;** a calibration whose plan was rejected had
  been promoted with an empty tree (#2704; #2705). A control operation answers after its own drain, naming a launch
  that drain refused (#2621; #2625).
- **A cycle held on its instruction bindings escalates as its own kind, `binding_hold`,** released by re-supply and
  never parked; an expired hold's run cancel is retried by the next sweep (§24bw; #2178, #2642; #2628, #2643).

**Stacks and scaffold.**
- **What the Next.js shakeout found before the window,** each fixed before the window's deploy froze:
  - a page criterion's test is a file its runner collects, and a footprint reads a dynamic route's brackets literally
    (#2511, #2512; #2514);
  - a route handler states its request fields, its errors and its response entity's fields, so an increment that
    changes them has the route in its footprint (#2522, #2538; #2523, #2539);
  - the runner collects `.test.tsx` under `__tests__/` (#2531; #2532); a page suite runs in jsdom with Testing Library
    (#2395, #2534; #2535); the frozen API client is declared to the suite's author (#2540; #2541); and a suite that
    renders a page or component counts as invoking the application (#2547; #2548).
- **A Next.js criterion's test calls its route through a frozen route caller,** so a route the change adds can
  discriminate (#2577; #2599).
- **An endpoint declares its query inputs,** and the stub, the signature check, QA's contract and the Next.js route
  read them: #2378's proper fix (#2378; #2670). An authored import of the app's entry module is dropped where the
  harness boundary is bound, since no suite can pass both (#2572; #2573).

**Memory entry points (SIP-0110 Appendix A).**
- **The typed memory records:** notes, preferences, and project and task instructions, with permissions by kind,
  provenance and revisions (#2177; #2508).
- **Task instructions reach the tasks they name, and only those:** given at cycle create (`--instruction … --for …`)
  or a campaign's launch, after admission as an intervention refused once its task dispatched (`squadops
  instructions`), at the increment gate, or carried into a repair or retry, with `@current` bound when written. A run
  whose binding can't be read or fitted is held, not failed, until re-supply completes it, and an emergency withdrawal
  halts the work built on it and restarts the run without it (#2178; #2513, #2549, #2554, #2556, #2559, #2636, #2639).
- **Project instructions are pinned in a unit's snapshot at admission** and bind on the tasks they apply to. The
  lessons take the budget they leave; a `memory_context: none` arm withholds both; a counted roll records the set it
  pinned; a withdrawal names the units that pinned it; and a running unit is re-bound forward only (`squadops
  snapshots`) (#2179; #2515, #2526, #2528, #2533, #2544, #2546).
- **References:** a project instruction's `@current` is bound at admission through a resolver port per family, under
  one time bound; one no unit can bind is refused at write; a campaign's are bound per cycle against its snapshot; the
  content is read at each dispatch and shown under its instruction; and a bound revision is re-bound without revising
  its instruction (#2179, #2575; #2555, #2567, #2570, #2579, #2668, #2669).
- **Each task is composed at its own dispatch and measured as its handler renders it.** A unit's dispatches and the
  changes to what they're handed are ordered by its dispatch turn, a pin is settled against a withdrawal that landed
  while it was taken (#2545, #2681, #2684; #2551, #2603, #2693), and the monolithic `qa.test` and
  `development.develop` prompts render the slots their focused paths do (#2509, #2674, #2682; #2510, #2675, #2685).
- **Chat on the memory substrate:** a server-side project binding, each turn's context and exposure, and confirmed
  capture of a project or task instruction, judged by the records API's rules. Chat explains approved lessons and is
  never guided by them, and a conversational claim is a suggestion note. A person deletes their own sessions, and none
  expire (Q29) (#2180, #2181; #2422, #2517, #2518, #2525, #2550).
- **The console's memory record view:** a record's uses apart from its effect, its capture taken live; a long record
  no longer stretches the list (#2182, #2692; #2524, #2695, #2701).
- **A paired comparison's arms are read as one,** and a pair handed different bindings is reported invalid
  (`memory_exposure_report.py --pair`) (#2183; #2702).

**QA: risk-first test design (#1966).**
- **QA plans and writes tests by the faults a change could have:** each acceptance criterion still gets its test, and
  beyond those no further test is a correct answer (three prompt assets). In its pre-registered A/B on four replayed
  window increments, nothing was lost on either arm, QA repairs whose retest passed went from 2 to 1, and QA's own
  tests fell on 2 of 4 against a prediction of 3. The cut's set read it under the owner's revert rule, and both of
  its no-loss checks held (above). The builder half was never measured and is not built (#1966; #2666, #2700).
- **An increment replay runs on the stack its source ran on** (#2667).

**Correction and execution.**
- **A red retest is judged by the tests that fail,** with the row's facts by their direction, so a repair that cleared
  an application error or made a suite load is kept (SIP-0086 §12e). On its pre-registered replay of 18 stored red
  retests it kept four more and lost none main kept. The rest of the converging-repair question was read on every keep
  since #1522 and left as it is (§12f) (#2306; #2662, #2663, #2673).
- **A handler's input refusal fails the run at once,** naming it, with no retry or correction (#2553; #2566); a QA
  re-take that a repair then patched is stored as the patch it verified (#2536; #2537); a plan index that isn't an
  integer is refused with its value (#2488; #2490); a builder squad with no `build_profile` is refused at cycle
  create, not at implementation (#2437; #2438); and an emitted file keeps its final newline (#2607; #2618).
- **Routing a failing slot assertion by defect ownership is not built:** the shell's construction already routes it as
  SIP-0104 §13d asks, and 37 days of runs show no route it would change (§13e; #2153; #2665).

**Request profiles (SIP-0114).**
- **The operator's seven request profiles** (`smoke`, `build`, `validate`, `implement`, `ship`, `wrapup`,
  `benchmark`), each stack's request defaults beneath an operator profile's own keys, and every 2.3.1 profile frozen
  byte for byte and still resolving by name (#316; #2445, #2494, #2500, #2519).
- **The console's cycle create resolves its request on the server** with the builder the CLI uses (`POST
  /api/v1/cycle-request-profiles/{name}/resolve`), so a console cycle carries its profile and the CLI's config hash
  (#2520; #2529). `cycles create --set` reads a list or mapping value as JSON (#2496; #2497).

**Deploy, configuration and telemetry.**
- **Every service mounts exactly the secrets it reads:** the agents hold no database credential, and nothing holds
  Keycloak's admin password (#2457, #2498; #2506).
- **Deploys:** one that runs the sandbox builds its pinned environment image when the tag is absent (#2582; #2585);
  the record declares each agent instance's own model, so a chat turn leaves the box quiet (#2676; #2679); and a
  failed Keycloak realm sync fails the deploy (#2426; #2429). Ollama is asked for the context the registry budgets
  each model at (#2427; #2434), and `lite-14b` is `lite` on qwen2.5:14b, the MacBook's build check (#2435; #2436).
- **Quieter and stricter settings:** the console reads every setting as required (#2431; #2432); a successful
  heartbeat or health probe leaves the access log (#2425; #2428); and the collector stops printing every metrics
  batch, Grafana's usage reporting is off and three images are pinned (#2424; #2430).
- **A generation's full rendered request is kept beside the capped display text,** readable by id
  (`read_full_prompt.py`), and the connection-string redaction no longer crosses lines (#1756; #2463). The generic
  `api-`/`key-` redaction spares the framework's own ids and still redacts a real key (#2462; #2505).
- **Loaded checks for each batch,** one id per check, and every row answers its expect on the source in CI before a
  rebuild, with `docker` shadowed (#2694; #2475, #2477, #2482, #2483, #2492, #2503, #2552, #2600, #2697).

**Dependencies and CI.** certifi 2026.10.19, past GHSA-6q48-6c7w-9gw2 (#2571), and the OpenTelemetry family
1.45.1/0.66b1, past GHSA-xcq7-p3pf-p88h (#2671), in the locks and CI's constraints. Five npm advisories published on
the cut's day, in the evaluator image's lock, are accepted for 2.4.0 by the owner's ruling of 2026-10-23, each with its
reason: `zod`'s belongs to a peer package the image never loads, and `fast-uri`'s four sit inside `ajv`'s resolution
of library schemas. The lock's fix lands with the evaluator's next image (#2712). The dependency audit reads an npm
endpoint error as not run, never as no advisories (#2644; #2645), and runs under macOS's bash (#2648); the scenario
CLI's tests read past Rich's wrapping (#2491; #2504).

**Plans and SIPs.** The 2.4 plan, adopted (#2387); SIP-0112 and SIP-0113 accepted (#2401, #2406); SIP-0111's second
engine candidate redirected to the upgrade to TensorFold 1.x, still unplaced (#2230; #2423); and the Spark thermal
rule's no-data alert placed in 2.5 (#2433; #2439). Outcome Evaluation's design records: the safety guarantees
Autonomous Outcome Reliability reads (#2486), the seeded reading and the browser runner proposed (#2563) and reviewed
(#2631, #2641), the owner's rulings of 2026-10-20 (#2569), the ledgers re-read before the cut (#2629), and a Campaign
on a repository-backed Project designed for 2.5 (#2624, #2626). The integration record
(`docs/plans/2-4-0-integration-record.md`): of the ten cross-lane scenarios, four passed (IR-1, IR-2 and IR-10, each
on the cut deploy too, and IR-3 on three of its four points); two ran in part (IR-8, whose registry half passed on the
cut deploy, and IR-9); and four were not run, each waiting on #2619 (#2640, #2649, #2654). The cut's pre-registration and registration (#2703, #2707, #2708),
and the v2.3.1 package (#2404).

**Not in this release:**
- **A Campaign on a repository-backed Project** (#2619): it calibrates but can't launch an increment. Its design is
  SIP-0112 H.4, SIP-0109 §24bv and SIP-0113 §10l, placed in 2.5 by the owner on 2026-10-21, with the remainders of the
  cycle-end declared start and the evaluation secrets (#2414, #2421).
- **The outcome target and the quality gates** (SIP-0113 §4.7), held until a reading shows contribution separating
  from acceptance; the finer seeded reading (#2637, 2.5); and two browser-driver fixes (#2659, #2706), placed in 2.5
  with suite revision 6, since they move the evaluator's tag.
- **Placed in 2.5 by the owner on 2026-10-23:** widening the check that QA's tests call each endpoint as its contract
  declares it, after QA's backend test guessed an endpoint's method (#2297); a refusal of a slot-scoped QA repair that
  weakens a failing slot assertion (#2664), after the MacBook lane's review; and an increment identity of its own
  (#2578, parts 2–4).
- **The builder half of the risk-first instructions** (#1966), deliberately unplaced; and update history, archive,
  restore and conflict recovery (SIP-0112 E.4.5), placed in 2.6 with the SIP's close (the owner, 2026-10-23).

**Upgrade from 2.3.1:** `.env` must name `SQUADOPS__CYCLES__PROJECT_REGISTRY_PROVIDER`,
`SQUADOPS__SANDBOX_CLIENT__PROVIDER` and `SQUADOPS_SANDBOX_SERVICE_PROVIDER`, and `deploy_credentials.py ensure`
generates `SQUADOPS_SUPERVISOR_PASSWORD`. The runtime API applies migrations 1780–1970 at startup. A deploy's move to
the writable registry is `docs/ops/project_registry_cutover.md`. Rebuild everything.

## [2.3.1] — 2026-10-17

**The 2.3 line's first patch: what a campaign's records and checks say is what happened** (plan
`docs/plans/2-3-1-plan.md`). It fixes defects the 2.3 cut found, and two that its own verification found: the
regression pair's first round found #2394, and the first shakeout found #2398. The owner ruled each in (D4, D5). A
patch on the 2.3 line, feature-free.

**The evidence** (the plan's §3, D1). The exit rule is the pair and the shakeout on one deploy, with no new seam finding.
- Each fix's wiring test enters where a live cycle enters, and each is checked to fail without its change.
- **Round 1**, on `dep_4da309b688d4` (69ddf158):
  - FastAPI + React `cyc_ee3b645e51bd` was accepted, 21 of 21.
  - Next.js `cyc_31a49b2cdde6` was rejected on #2394, a scaffold config no role can repair, after two correction
    rounds.
- **Round 2**, on `dep_aad7eb54eacc` (de7a09a7). The pair held:
  - FastAPI + React `cyc_12d8a215d46f`, 20 of 20, and Next.js `cyc_c0245ee52747`, 15 of 15, with no correction round
    in either.
  - The first shakeout, `cmp_dadc7c019ad6`, then escalated on #2398. Its calibration was accepted 20 of 20. Increment
    1's build and repair each met all four criteria, and each was blocked on a detail page that was never read.
- **Round 3**, on `dep_d35eb75c759b` (7aecfa0b), with every one of the 127 loaded checks answering:
  - FastAPI + React `cyc_a627e48d622d` was accepted, 21 of 21, after one correction round.
  - Next.js `cyc_bbedc850e6ff` was rejected, 16 of 17, on #2395, which is placed in 2.4. Its boot audit passed: the app
    installs, builds and boots, answers its 4 contract probes, and renders each of its 3 declared routes. The plan asked
    QA for page tests the stack can't run. One version of the suite needed a DOM library the stack doesn't seed, so it
    was never collected. Another rendered the pages on the server and saw only their loading state. Each repair passed
    patch verification's static rows and was refused at the retest.
  - The owner counted the round for the exit rule, since its only failure was #2395, a finding already placed (D6).
- **The second shakeout**, `cmp_dc2abcf0af3a`, on the same deploy, closed `success` on its objective in 68 minutes:
  - its calibration `cyc_fd8c6216afac` was accepted;
  - both increments were accepted on their first cycle, with no repair or retry cycle and no escalation. The first added a
    leave button beside each participant (`cyc_cbf65f6fb670`, T1–T2). The second hid the detail view's empty optional
    fields (`cyc_f6bfb0b88ebd`, T3–T5), and T1–T2 held;
  - every route held, and each detail page was seeded and read. The supervisor approved each proposal as written, as the
    shakeout's delegate.

**Campaigns (SIP-0109).**
- **A detail page spelled apart from its API collection is read.** To read a detail page, the increment evaluation
  first creates the resource the page shows.
  - It had taken the page's own spelling as the API collection, so `/run/:run_id` over `POST /runs` got no seed. The
    page was never read, and every increment of the campaign was blocked whatever it built.
  - When the spelling names no create, the collection is now the one the API names for the same parameter
    (`GET /runs/{run_id}`). When none does, or two do, the page stays unseeded.
  - A page no seed reaches is logged, and is recorded as `not read, no seed brings its page into being` in the
    evaluation and the boot audit, not as "not rendered".
  - Of the 598 parameterized routes in every stored manifest, 597 are now seeded (#2398; #2399, #2400).
- **A late answer on a closed campaign reaches the stored digest:**
  - the answer route materializes the package again, as a close or an abort does;
  - the answer records who gave it, `human:<principal>` or `agent:<principal>` (`campaigns answer --as-agent`), as a
    gate decision does;
  - its digest line ends its sentence once.

  `answered_by` reads `human:owner` where it read `owner`. The one historical row keeps its bare principal
  (#2305; #2389).

**Verification.**
- **A failed cycle does not read `accepted`.** A failed run's adverse verdict now stands at cycle scope, unless a later
  run of the same workload re-executed its work. The 2.3 cut's set 1 fourth roll had read `verdict: accepted` beside
  `status: failed`, and the 2.3.0 package carried a warning for it (#2384; #2391).
- **Patch verification banks a row it could not execute before the repair's execution of the same criterion,** so the
  execution is the criterion's final state. A backend-only increment's three view compiles had read `missing_tooling`
  after a developer repair executed and passed them. This could understate a record but not reject a correct increment
  (#2381; #2392).

**Scaffold.**
- **The signature check accepts a query parameter added beside the scaffold's,** and still refuses a removed or renamed
  scaffold parameter, or an added body one. A correct handler reading `name: str = Query("")` had been refused, and the
  accepted repair worked around it with a module-level `ContextVar`. The proper fix, an endpoint that declares its
  query parameters, stays with 2.4's output-quality work (#2378, the smaller fix; #2390).
- **The Next.js scaffold's vitest config compiles a page's JSX for the runtime it has** (`esbuild: { jsx: 'automatic'
  }`). A suite that rendered a page had failed "React is not defined" inside the page module, where no repair either
  role may make reaches it (#2394; #2396).

**Runtime.**
- **The runtime API holds no AMQP connection of its own.** Every publish goes through the queue port, and the unused
  connection and channel opened at startup are gone (#2322; #2388).

**Plans and records.**
- The 2.3.1 plan, adopted, with its rulings D1–D6 and each round's record (#2386, #2396, #2399, and this release).
- The regression pair configs for rounds 1–3 and the shakeout campaign's definition (#2393, #2397, #2400).
- The v2.3.0 package: the cut's evidence, screenshots, the records on the Release and housekeeping (#2385).

**Placed in 2.4, not fixed here:**
- #2297: QA's test author was shown the leave endpoint and used it exactly. The planned "empty name" case can't be
  expressed against a name in the path. It is an output-quality finding.
- #2395: a Next.js plan asks QA for page-state tests that the stack's vitest can't run.
- #2378's proper fix.

**What the evidence does not cover:**
- **#2305** needs a closed campaign with a pending escalation, so it is read in its wiring test only.
- **#2378** needs a manifest that chooses a query parameter. No manifest on the line chose one, so it is read in its
  wiring test and its loaded checks only.
- **#2384** needs a run that fails on a framework error. Round 1's Next.js implementation run failed on a plan defect,
  and its cycle read `rejected`. No run failed on a framework error, the case the 2.3 cut's roll hit, so it is read in
  its wiring test and its loaded check.
- **#2394** needs a plan that asks QA to render a page. Round 3's Next.js plan did, and its pages compiled and rendered under the suite. The tests then failed on #2395.
- **#2398** needs a calibration that spells its detail page apart from its API. The second shakeout's calibration
  spelled it as its API does (`/runs/:run_id`), so the fallback did not run live. It is read in its wiring test against
  the first shakeout's stored manifest, in both loaded checks on the deploy, and over the 598 stored routes.
- **The tagged tree against the validated deploy** (`7aecfa0b`, `dep_d35eb75c759b`): nothing under `src/` or
  `adapters/` differs. The differences are the round-3 configs, one loaded check's expected answer (#2400), the version
  and the release's documents.

**Upgrade from 2.3.0:** no migration and no configuration change. Rebuild the runtime API and the agents.

## [2.3.0] — 2026-10-16

**The 2.3 line: a stabilization release, feature-free by rule, that changed the engine first: the owner adopted
TensorFold at G4, the trial's adoption gate, on 2026-10-13, and the line's structural refactors and hardening then ran
on it** (plan `docs/plans/2-3-0-plan.md`). The TensorFold trial (SIP-0111) rode the odd minor under the owner's waiver
of 2026-10-09, dark until its cutover, and every rebuild after the cutover ran its regression pair on TensorFold.

**The engine decision** (SIP-0111 §9e–§9k; G3's pre-registration #2272 and record #2282):
- **throughput (G0):** on 132 held-out authoring prompts, the same 27B model on TensorFold's frozen NVFP4 recipe took
  0.438 of Ollama's median paired wall-clock, against a bar of 0.75;
- **validity (G1):** passed by the owner's ruling, with plan writing one answer under Ollama's (55 of 68 against 56);
- **cycles (G3):** eight measured rolls and two shakeouts, all accepted with their boot audits passing. TensorFold's
  median cycle took 0.45 of Ollama's time on FastAPI+React and 0.61 on Next.js, and decode ran 2.04× (54.7 against
  26.8 tokens a second). Two of seven predictions failed: decode ≥ 1.8× on every task type, and tokens within ±20%;
- **adoption (G4):** the owner adopted it with the seed fix first (#2283). The Spark has served the squad on TensorFold
  since 20:01 ET that day, and the cutover pair was accepted, 20 of 20 and 21 of 21.

**The cut's evidence: PASS, on the second counted set** (`docs/plans/2-3-0-cut-preregistration.md`, registered in
#2377 and #2382, read in §10). It was read on the fix's deploy (`2b895f89`, `dep_dff75482722e`):
- **the counted set:** 4 of 4 regression rolls accepted on TensorFold, two per stack, with memory disabled. Every
  criterion was verified (21, 18, 20, 14), every boot audit passed, and no roll had a correction round;
- **every model call was TensorFold's:** 66 of 66, read from the agents' per-call metrics and matched in their logs;
- **the line's code is what ran:** all 115 tracked loaded checks answered as expected in every roll, the structural
  rounds' among them;
- **memory inert where it is disabled:** every exposure reads `memory_disabled`, and all 38 envelopes reconstruct
  byte for byte;
- **the shakeout campaign, in three rounds:** round 1 found #2318. Round 3, on the fix's deploy, was clean: two
  increments were accepted on their first cycle, and the tier decided all 3 plan gates;
- **the first set failed** on its fourth roll, on #2379, a defect latent since 1.9.0. A kept repair's next round lost
  the developer's name on its file, and storage failed the run. #2380 fixed it, and the set restarted on a new deploy
  after a shakeout, as its pre-registration requires;
- **what it does not cover:** the tagged tree differs from the validated deploy only by the version string, the
  release's documents and the set's configs. Nothing under `src/` or `adapters/` differs.

**The engine (SIP-0111, TensorFold).**
- **The Spark's Ollama runs in a container,** pinned by digest, so the switch can stop it without sudo.
  `SQUADOPS__LLM__URL` is now required: a deploy without it fails at `docker compose`, naming the key (#2249; #2250).
- **The engine switch and the replay harness:** `engine_switch.py` starts a pinned TensorFold recipe, verifies it, and
  restores Ollama on any failure; `engine_replay.py` replays captured authoring prompts on both engines, paired and
  seeded, and scores each answer with its task type's own handler (#2199; #2252, #2254, #2256, #2262).
- **The model port gains declared controls:** a seed and a thinking budget, refused where undeclared and never dropped;
  a normalized termination; and a context overflow that blocks its task instead of entering correction (#2200; #2268).
- **The TensorFold adapter,** its wire read from TensorFold's own source: a stream succeeds only with its finish frame,
  usage and `[DONE]`, and an error frame, a malformed frame or a cut stream raises with what arrived (#2200; #2269).
- **The switch moves the model clients with the engine,** through `docker-compose.tensorfold.yml` and a key in `.env`,
  onto the squad profile `full-38-tf`. Its live check took 27.2 s there and 48.4 s back (#2200; #2270, #2271).
- **The cutover:** a switch records its engine in `.env` and the deploy record, and a rebuild or re-bootstrap keeps it;
  the launch gate reads a busy TensorFold as not quiet; a fresh Spark installs the frozen recipe and serves on it, with
  Ollama stopped beside it as the rollback (#2229, #2284; #2273, #2285).
- **Every TensorFold call carries a seed.** TensorFold derives an unset seed from the prompt, so a repeated prompt had
  repeated its answer. A call with no seed now gets a fresh one, named on its log line (#2281; #2283).
- **The memory watchdog runs as a host service,** restarted always. After it kills TensorFold it restores Ollama and
  moves the clients back, and one engine switch runs at a time (#2288; #2289).
- **The line's engine records go to the Release:** its replay and switch records, with the credential scan covering
  TensorFold's key (#2199; #2267).

**Structure.**
- **The stack registry and its stacks** (19 modules, 7,866 lines) move to `squadops.stacks`, which imports neither
  capabilities nor cycles (#1993; #2325). 389 deferred imports whose reason was gone are hoisted, and each of the 53
  that stay says why (#2062; #2326).
- **The cycle orchestration moves from `adapters/cycles` to `squadops.execution`** (18 modules, 12,535 lines), a
  top-level package by the owner's ruling: it imports what it orchestrates, and nothing imports it (#1992; #2327).
- **The five largest units split into named steps, moved and not changed** (#1994). The owner reviewed each piece's
  step-by-step plan (#2328, #2332, #2347, #2356, #2357), and each move was checked against a recording of the unit's
  behaviour taken before it:
  - the qa handler's `handle`, 481 lines to 104, as eight named steps (#2330, #2331);
  - the handler base class every agent's task code inherits: its acceptance decisions move beside the evaluator, and
    its envelope capture and empty-output marker become their own steps (#2335; #2336–#2339);
  - the executor's per-task method, 313 lines to 107, around a per-task router (#2349–#2351);
  - the correction runner's diagnosis, 180 lines to 119 (#2359, #2360);
  - the task-plan builder: its run facts, acceptance families and each step's envelope inputs became their own
    functions, 272 lines to 193 (#2361, #2362).

**API and comms hardening (#1976, #1977).**
- **Every error body is the standard envelope,** and a server failure gives the request id, never the exception's
  text, which seven 5xx bodies had carried, five on unauthenticated or agent-status routes (#2265).
- **Every route declares its response** (67 of 86 had none usable); creates answer 201, deletes 204 (#2317).
- **The lists page:** the cycle list reads a page's runs in one query, not one per cycle (#2266); the runs, artifacts
  and campaigns lists page as it does, and internal readers no longer stop silently at 50 runs (#2321).
- **A transient database failure is retried inside the cycle registry,** only where running it again is safe (#2320).
- **A publish the broker can't route raises into the retry,** where it had resolved as delivered (#2323).
- **A dispatched task is bounded by its own attempts:** a completed task is never re-run, and past 3 attempts it is
  quarantined and failed (#2324). The record is kept per send, so the runtime's own re-send runs (#2333; #2334).

**Campaigns (SIP-0109).**
- **`max_proposal_run_retries` is read:** failed proposal cycles past it pause the campaign (§24bn; #2231; #2245).
- **The plan-review tier's timeout half, read live: every reading held** (#2279; #2296, #2307). A diagnostic-only fault
  makes an increment's design ask (#2280), at its launch, before a late answer is carried in (#2290; #2293). Two
  campaigns read the expiry, the park, the no-progress stop, and a late answer carried into the next campaign's plan.
  The three defects it found were fixed first: a run of parks stops at the no-progress limit (§24bp; #2294; #2295); a
  run cancelled at its gate ends the cycle as stored, so an expired escalation parks (#2301; #2302); a parked increment
  is never accepted (#2303; #2304).
- **An increment rejected only for criteria the accepted application already meets** goes to a new proposal told
  which, not to a repair that can't change them (§24bq; #2315; #2319).
- **A repair, a retry or the next proposal is told why the increment's own evaluation rejected it:** each frozen
  criterion it broke, each new criterion left unmet, each route that didn't render. Its brief had carried only the
  cycle's checks, so a repair of a build that passed them was told the cycle passed. The cut's shakeout read it live
  (§24br; #2318; #2375).

**Output quality: what a manifest declares, the build is held to.**
- **A list order declared on an endpoint is checked by a derived probe,** not left as prose. Its pre-registered
  before-and-after comparison on TensorFold held every reading it reached (#2202; #2276; #2299, #2312).
- **The Next.js store can delete a row** (`remove(table, id)`), so a declared DELETE over an entity stored as its own
  rows has a correct form. Without it a leave handler could empty a run's list but not the row (#2363; #2367).
- **The proposal rails refuse an undefined manifest key and an unbuildable criterion, and an error's message is declared
  on its code,** rendered word for word and asserted by the probes (SIP-0109 §24bo). Its comparison's after arm held
  every reading (#2205; #2275; #2300, #2316).
- **A failing contract probe fails its `qa.test` result,** so correction engages; since #1223 it had been diagnosed and
  never repaired (#2308; #2309). The boot audit assembles a promoted increment as its accepted tree (#2310; #2311).
- **Rubric `criterion_already_satisfied@3`:** the delivered code decides when the sources are silent or contradict it
  (#2208; #2274). A replay pins a rubric version by its text, and @2's is kept (#2313; #2314).

**Correction loop and evidence.**
- **A contract probe still failing for a new reason is progress,** so a repair that half-fixes it is kept, and the
  retest's line names a failed probe (SIP-0086 §12d; #2340, #2341; #2343).
- **An accepted repair's file names the step that wrote it,** so a dev repair of a qa failure no longer reads as QA
  writing a dev-owned file (#2206; #2243).
- **A kept repair survives the round after it.** The next round starts from the kept round's retest, and its copy of
  the developer's file now keeps the developer's name. Before, storage judged that copy a QA write, dropped the
  developer's fix, and the stored-set guard failed the run. That was latent since 1.9.0, and it failed the cut's first
  counted set (#2379; #2380).

**Memory entry points (SIP-0110).**
- **The legacy agent store is dormant:** every operation is refused visibly, and chat neither recalls nor stores (#2174;
  #2246).
- **A chat session is its owner's,** and each turn carries the session's bounded history to the agent (#2175; #2247).
- **The context-assembly port, inert,** asked by the four authoring seams; what a task is given is unchanged (#2176;
  #2257).
- **A revocation names only running units as work to halt,** and lists the finished ones apart (#2210; #2242).

**Monitoring (#2204).**
- **The agents' metrics reach Prometheus:** the agent image lacked the OpenTelemetry SDK, so every metric call did
  nothing. Each model call records its decode rate, tokens and prefill time (#2203; #2239), by engine (#2260; #2263).
- **The host and GPU are scraped** (#2240, #2244). `GET /health/host` reports them, memory and disk against the box's
  floors and an unreadable value as unknown (#2241), and the console's Host panel colours its states (#2277).
- **Grafana, provisioned from the repo:** Spark health and DCGM dashboards and a board-thermal alert (#2258; #2259),
  and "Squad model calls", counted exactly, since `increase()` misses each series' first value (#2261).
- **The runtime exports its activity:** runs started and finished, campaign transitions and its own start, shown as
  markers on both dashboards and an activity row on Spark health (#2204; #2368). Its image carries the OpenTelemetry
  SDK they need, which it had lacked as the agents' had, and the adapter now says once when it can't start (#2371;
  #2372).

**Removed settings.** Two SIP-0079 limits nothing read, `max_consecutive_failures` (#2348; #2355) and
`max_task_seconds` (#2353; #2358): the owner chose removal, and a profile that sets either is refused at load.

**Tooling, auth and CI.**
- **The login password goes through the environment,** so a refused driver login no longer prints it, and no unit test
  reaches the live CLI: three had, and Keycloak locked the admin user (#2291; #2292).
- **The release capture** seeds a delivered app at the backend's paths and bounds every browser call (#2234; #2264).
  **The deploy-record check** reads the running deploy's compose project from any checkout (#2354; #2365).
- **CI's integration job pulls from Google's Docker Hub mirror,** so the anonymous limit can't fail it (#2201; #2238).

**Plans and SIPs.** 2.3 started after 2.2.1's cut, with the release-capture fix placed (#2237); Flash-Next moved to 2.4
(#2255); the request-profile taxonomy's revision 2, for review (#316; #2278); the v2.2.1 release package (#2236).

**Records of the line's test rounds.** Each rebuild ran one uncounted cycle per stack, with a loaded check per change:
- the benchmark deploy's pairs, before and after Ollama moved into a container (#2248, #2251);
- **accepted on both stacks, on TensorFold:** the memory and campaign fixes (#2298), the API and comms hardening
  (#2329), the orchestration move (#2344), the probe-progress fix (#2345), and the qa handler and base class splits
  (#2346, #2352);
- **the stacks move** (#2342): its first pair found #2333; the owner counted the second as the exit, its Next.js
  rejection (#2340) being outside the round's changes;
- **the executor split** (#2364): React accepted; Next.js rejected, 14 of 15, as its stack's store had no delete
  (#2363);
- **accepted on both stacks, on TensorFold:** the correction runner and task-plan builder splits (#2369, #2370), and
  the fixes round, whose first rebuild found #2371 (#2374).

**Upgrade from 2.2.1:** `.env` must name `SQUADOPS__LLM__URL` (`.env.example` carries the host-Ollama value). On the
Spark, install the watchdog once, with sudo: `./scripts/dev/ops/install_host_unit.sh squadops-memory-watchdog`. No
database migration.

**Not in this release.** The request-profile taxonomy (#316) and Outcome Evaluation's reporting-only instruments were
moved to 2.4 by the owner on 2026-10-15: each needed its SIP accepted first, and neither was (#2366). The second
TensorFold candidate, Qwen3.8-Flash-Next (#2230), is in 2.4 (the owner, 2026-10-12, confirmed 2026-10-15): not
measured in 2.3, which is not a negative finding.

## [2.2.1] — 2026-10-11

**The 2.2 line's first patch: a failed proposal and an abort end with a record, never a wedge** (plan
`docs/plans/2-2-1-plan.md`). It fixes the three defects the 2.2 cut's tier diagnostic found, and a security fix to the
deploy's `.env`.

**The evidence, lean by the owner's ruling** (the plan's §3, D3):
- each fix's wiring test, entered where a live cycle enters, and each checked to fail without its change;
- `rebuild_and_deploy.sh runtime-api` (`dep_b0c134405d55`, `dba4f0c2`), with every loaded check answering (71 of 71);
- one diagnostic campaign, `cmp_bf5daecdf444`, whose rails refuse every proposal, so the refused-proposal path is
  read live. It closed itself at its cycle cap at 13:53 ET. Every proposal run failed without the correction loop,
  and no task exception went unretrieved (the plan's §6, R1–R4).
  - **Its one misprediction is #2231,** placed in 2.3: `max_proposal_run_retries` is never read, so failed proposals are
    retried by new cycles until `max_cycles`.

No regression set: every changed seam is on a campaign's path only. The tier's timeout half, read live, is placed in
2.3 (D2).

**Campaigns (SIP-0109).**
- **A refused increment proposal fails its run.** It never enters the build correction loop, whose repair had written
  product source into a proposal run that then completed `accepted` with no change request. The proposal step joins
  `TaskType.fails_without_correction`, beside D9's definition of done (#2212; #2224).
- **A proposal run completes only with its change request,** and an inter-workload gate that raises ends the cycle
  `gate_failed` through the completion boundary, recorded, with its campaign told. The campaign reads it as
  `proposal_failed` on a proposal, and as a rejected plan on a plan gate. A cycle's execution that raises anything else
  is retrieved and named, never left to asyncio's "Task exception was never retrieved". Migration 1696 adds
  `gate_failed` to `cycle_ends`' CHECK list (#2213; #2225).
- **An abort cancels a cycle waiting between workloads.** It reads "ended" the way the cycle route does, through one
  shared reading, `cycle_status_of` (#2214; #2226).
- The diagnostic's definition, `2-2-1-proposal-failure-diag.yaml` (#2227).

**Plans and SIPs.**
- **The 2.2.1 plan,** adopted, with its record (#2223).
- **The 2.3.0 plan, adopted:**
  - TensorFold first, carried to the owner's G4 decision, with Qwen3.8-Flash-Next as a second candidate;
  - then stabilization on the engine that ships;
  - SIP-0111 §9a ruled with it (#2228; G3 and G4 #2229, Flash-Next #2230);
  - #2231 placed in its R3 (#2232).

**Security.**
- **`.env` is owner-only** (advisory GHSA-wrfh-h7jx-w578, low). Bootstrap had copied it at the umask (`0664` under
  `0002`), and `deploy_credentials.py` wrote every credential into it without changing its mode. `ensure` now makes it
  `0600` on every run, before writing; `rotate` does the same; bootstrap creates it with `install -m 600`; and the
  doctor's credential check fails a `.env` another account can read (#2233).

**Upgrade from 2.2.0:** the runtime applies migration 1696 at startup. The next `deploy_credentials.py ensure`, which
every deploy runs, makes an existing `.env` owner-only; or run `chmod 600 .env` now.

## [2.2.0] — 2026-10-11

**The 2.2 line: Cross-Cycle Memory, Phase 1** (SIP-0110), a feature release. Memory's unit is the cycle. Every
eligible cycle is observed. A reviewed lesson can be supplied to the cycle's plan writing, build authoring, repair and
proposal writing, and to nothing unless it is approved. Beside it is #1708's plan-review tier, which decides a
campaign's plan gates when the campaign declares it. Plan: `docs/plans/2-2-0-plan.md`, which carries the owner's grant
and rulings.

**The window's finding: no demonstrated useful benefit** (SIP-0110 §5h; `docs/plans/2-2-0-slice4-preregistration.md`
§12).
- **The instrument is valid:** 5 of 5 cases reconstructed byte for byte, on one deploy, with the window's manifest held.
- **The one lesson,** on proposal writing, improved 1 case, worsened none and tied 4. The pre-registered bar needs
  three improvements.
- **The owner disabled the lesson at the cut, and kept the mechanism.** No lesson is approved in 2.2.0, so memory
  supplies nothing until the owner approves one.

**The cut's evidence: PASS** (`docs/plans/2-2-0-cut-preregistration.md`, registered in #2216; its §10 in #2219). It
was read on the window's deploy (`ed540e1b`, `dep_4015cab5e042`):
- **the counted set:** 4 of 4 regression rolls accepted, two per stack, with memory disabled. Every criterion was
  verified (21, 16, 21, 18) and every boot audit passed. No roll had a correction round or a re-roll;
- **memory inert where it is disabled:** all 41 exposures read `memory_disabled`, and all 41 envelopes reconstruct
  byte for byte;
- **the shakeout campaign:** clean in one round. Two increments were accepted, and the tier decided all 3 plan gates;
- **the tier's diagnostic:** the escalation path was read live as far as the delegate's answer. It found three
  defects, which the owner placed in 2.2.1 (#2212, #2213, #2214). Until their fixes, the timeout half (expiry, the
  parked cycle, the continuation) is read in unit tests only.

No deployed code differs between the tagged tree and the validated deploy. The difference is campaign definitions, the
set's configs, the replay's rubric and prose.

**Cross-Cycle Memory, Phase 1 (SIP-0110).**
- **Revision 6 restores the cycle as Phase 1's unit** (#2111). The plan is adopted with D1–D15 (#2113), and §5e
  records the source-case inspection (#2115).
- **Slice 1: capture.** Each authoring seam's pre-authoring state is captured at its first model call and recorded in
  the cycle registry (#2116). An envelope's handler is re-run in its own container to compare the prompt byte for byte
  (#2119). Envelopes are stored as `json`, so their inputs keep their order (#2123). The plan proposers derive the id
  they render, so their envelopes reconstruct (#2141; #2142). Every seam reconstructs on a live cycle (#2105; #2131).
- **Slice 3: the mechanism, inert until approved** (#2096; #2143).
  - **Observation:** rejected plans, failed rounds and returned proposals are observed, and stored beside the cycle
    registry (#2120). The runtime projects recent cycles and campaigns every five minutes (#2122).
  - **The failure-shape sorter** reads the test runner's per-runner tables, and the repeat report reads repeated
    signatures (#2121).
  - **Lessons:** lessons, approvals, the pinned snapshot and deterministic recall (#2124), and their store (#2125).
  - **Pins:** a standalone cycle pins at creation, a campaign at its start, and a counted roll declares memory
    disabled (#2126).
  - **Supply:** recall and slots at each consuming task, with every answer disclosed (#2127), and the correction loop's
    repair slot (#2129). The pulse-check repair chain runs on its roles' squad-profile models (#2128; #2130).
  - **Approval:** approval with its combined check, revocation, the lessons API and CLI, assessment, and the app-build
    indicators (#2134).
  - **Exposures:** a re-dispatched authoring records its own exposure (#2162; #2163), stored as one invocation's
    (#2165; #2166).
  - **Returns:** a return classified only in prose enters through a reviewed annotation (#2160; #2186).
- **Slice 2: the authoring replay.** Three arms differ only by the intervention, with validity first, temporal validity
  by evidence time, a frozen manifest, and no store writes (#2137). The in-container replay loads the agent's config
  with the secret provider (#2139). The replay's call record uses the envelope's own digest (#2106; #2140). The
  convergence replay hands its repair the memory-disabled recall (#2144).
- **Slice 4: the first lesson and the window** (#2107).
  - the slice 4 pre-registration, and the rubric it fixes (#2161);
  - the window's five campaign definitions, one objective each (#2196);
  - the finding (#2207);
  - the cut's pre-registration, with the lesson disabled at the cut (#2209).
- **SIP-0110 records:**
  - Memory Entry Points for chat and task assignment, accepted by the owner and absorbed into SIP-0110 as §5g and
    Appendix A (#2185). Its eleven parts are placed in 2.3–2.5 (#2174–#2184);
  - §5i: a memory-disabled unit pins a disabled snapshot with no lessons, as built since #2126 (#2217; #2218).

**Campaigns: the plan-review tier and its escalation queue (SIP-0109, #1708).**
- **A return names what went wrong**, or says nothing fits and why (§24bi, the plan's D2; #2132).
- **The policy**, as the owner ruled it (#2145).
- **The tier:** a campaign declares who decides its plan gates, and the tier decides them when it says so (#2146).
  It approves a plan with no open question, inside the objective's scope, framed once. Anything else escalates.
- **The escalation queue:** an unanswered gate expires at the bound, and its cycle is parked, unaccepted (#2147). A
  late answer is recorded (#2148), and it reaches a plan only by being carried, and only to the same question (#2188;
  #2189). The tier's docstrings describe the carried answer (#2195), and §24bk is ratified as written (#2197).
- **Activated** in the cut's shakeout, where it decided all 3 plan gates (#1708).
- **The proposer** is told what its stack does with a request field the manifest does not declare (#2114; #2117).

**Cycles, the correction loop and the audit.**
- **A block cut by the completion cap** is dropped and the call asked again once. It is never taken as written
  (#2149; #2150).
- **Scaffold attribution:** an error the app raised under the spine's own call is the app's, never the fill's
  (#2152; #2156).
- **The boot audit:** a UI call answered with an error status and no JSON is reported as what came back, never as a
  page (#2154; #2157).
- **The analyzer-claim refutation** knows the scaffold's frozen files, so a true claim about one stands (#2155; #2158).

**Security, auth and deploy.**
- **The realm admin's password is the deploy's own,** held in `.env`, and the realm exports commit none (#2079;
  #2138).
- **The realm sync** gives each service account the realm roles its export declares (#2083; #2133).
- **nat, eve and han keep their memory store** on a volume of their own, and a guard holds every agent to it (#2112;
  #2172).
- **The deploy record:** the sandbox is rebuilt before it is written, and a stale record fails `verify_loaded`
  (#2193; #2194).

**Release and verification tooling.**
- **Loaded checks:** each rebuild's regression pair adds its rows (#2135, #2136, #2192). `verify_loaded --only` with
  an id that names no row runs nothing, and says so (#2190).
- **Disputes:** a dispute is read as the appendix shows it, so a reason that quotes code still disputes (#2168;
  #2169).
- **Configs:**
  - the regression pairs' configs for rebuilds 5–9 (#2151, #2159, #2164, #2167, #2170);
  - the redispatch diagnostic's config (#2191);
  - the cut set's configs (#2211).
- **The cut's records:** the pre-registration's amendment (#2215), registration (#2216) and readings (#2219).
- **Tests:** the console command-handler stubs restore the state they found (#2082; #2118).

**SIPs.**
- **SIP-0111, TensorFold provider adapter, accepted** (#2198): a third candidate engine on GB10, behind SIP-0106's
  seam, gated by measurement.
- **SIP-0104:** a failing slot assertion's location says who wrote it, not what is wrong (#2187).

## [2.1.0] — 2026-10-07

**The 2.1 line: hardening after 2.0's campaign headline, feature-free by rule** (CLAUDE.md, #281). It closes the
debt 2.0 deferred, and every path the campaign relies on now holds on its own terms. Plan:
`docs/plans/2-1-0-plan.md`, which carries the owner's grant, rulings and each day's record.

**The cut's evidence: PASS** (`docs/plans/2-1-0-preregistration.md`, registered in #2090; its §10 in #2108). It was read
on the final deploy (`fcc7ce04`, `dep_5e77a9060e68`):
- **the counted set:** 4 of 4 regression rolls accepted, two per stack, every criterion verified (21, 15, 21, 16) and
  every boot audit passed. There was one correction round, with its reason recorded. P1–P4 held: lint readings,
  failed-round reasons, the Next.js detail page rendered, and the console acting as its caller;
- **the shakeout campaign:** clean in one round, with two increments accepted;
- **the recovery diagnostics, all PASS:** #1824's infrastructure retry end to end, and the restart set (#1934, #2007,
  #2042);
- **two defects found by #1824's live path** and fixed before the set: a refused run could not leave `queued` (#2094),
  and the retry rows were asked after the blocked rows (#2101).

The tagged tree differs from the validated deploy by #2104's LangFuse compose `HOSTNAME` and by prose. No squad image or
code differs.

**Campaigns: the 2.0 set's findings (SIP-0109).**
- **The proposer and its rails:** the rails refuse a behaviour change with nothing to build (#2011);
  the proposer is told every convention its stack's frozen code decides (#1962, #1950; #2013), and
  that a PRD delta states only what the request delivers (#1995; #2014).
- **#1884, by the owner's rule:** every author of an increment's tests is held to it (#2012), and
  behaviour a qa author would test but nothing accepted requires is returned as a proposal (#2019).
- **The supervisor:** its instruments are tracked, each verdict a tested function (#2025); it
  creates and manages a campaign, while escalations and limit pauses stay the owner's (#1940;
  #2047).
- **Recovery:** the sweep re-hears an ended cycle between restarts (#1972; #2038); a restart starts
  a successor run left queued (#2042; #2048); a launch the cycle-create path refuses escalates to
  the owner, who retries it or aborts (#1971; #2052). A cycle that failed outside the work is retried: the retry
  rows read the failure's attribution, and the box's and the queue's refusals are declared as such
  (#1824; #2080). The retry rows are asked before the blocked rows, since a run the box refused
  verified nothing and reads `blocked_unverified` (#2101; #2102, SIP-0109 §24bh).
- **A recovery cycle** is told what each correction round of the failed cycle tried, and the digest
  measures what recurred (#1692; #2071).
- **Evidence:** any increment can be replayed outside its campaign, on the current deploy (#1959;
  #2026); a campaign's creation row records the definition file that made it (#1954; #2050); the
  digest scores each increment from the package alone (#1960; #2027); a definition's comment names
  no deploy or round unless its bytes are pinned (#1958; #2039).
- **Next.js increments:** their pages are read, and a page written as the API writes it is seeded
  (#1973; #2059), including one whose collection sits under a prefix written into each endpoint path
  (#2084; #2085, SIP-0109 §24be).

**Cycles and the correction loop.**
- One recorder for every gate decision, and a refinement approval promotes (#1986; #2030); its notes
  are promoted when they are stored, and the CLI says who reads them (#2029; #2049).
- The restart re-attach replays a proposal task and ends the flow runs a dead process left open
  (#1934, #2007; #2033).
- A rewind on a `model_limitation` with repair unspent is a patch, and every override is recorded
  with the run (#1757; #2053).
- A qa task evaluates the set it stores, and a re-take proves it (SIP-0107 §20; #1727, #1913;
  #2061).
- A failed check's own account of why is kept with its round and its failure record (#2028; #2056),
  a failed `tests_pass` round's included: its failing cases and any runtime error (#2086; #2087). An
  empty repair records whether it was offered the scoped edit form (#1911; #2055).
- The last correction attempt is held for a required check (#414; #2067).
- Reporting-only lint and complexity findings on the delivered app (ruff, and the pinned ESLint on a
  TypeScript tree) are kept with each qa run and carried in the campaign package. They are evidence,
  never a gate (#1937; #2088).
- A run that fails before it starts ends failed, instead of staying queued (#2094; #2095, SIP-0064
  §15a).
- The manifest author is taught each error code's conventional status, and an unwarranted departure
  is reported (#1031; #2070).
- The boot audit renders each declared route, by the increment evaluation's own render (#1796;
  #2060).
- The flow executor's dependencies are required keywords, so a misspelling fails at boot (#1987;
  #2051).

**Processes and the sandbox.**
- Every check, build, boot and browser the agents run ends with everything it started, and a
  timed-out test run ends its whole process group (#1983; #2043, #2046).
- A sandbox run that outlives its limit is killed by name, and its docker client ended (#2045;
  #2057); a `secret://` service token is resolved by the provider the secrets section selects
  (#1982; #2035).

**Architecture.**
- One map of every package, guarded both ways (#1989; #2021). The package roots import nothing, and the
  packages' import direction is guarded (#1985; #2063).
- Tooling targets Python 3.12, and mypy runs in CI as a ratchet against a recorded baseline (#1988;
  #2020).
- Four layers no composition root builds are deleted (#1984; #2031), and so are the four
  stack-blueprint fields the second stack falsified (#1975; #2037).
- Every environment read outside the config loader is inventoried and guarded both ways (#1991;
  #2054); one helper each for the CLI client, text digests, string lists, the scaffold-integrity
  emitter and an unreadable vault ref (#1990; #2066).
- Cross-Cycle Memory's recall port, inert, and its call site (#1964; #2058).
- The benchmark registry refuses a replayed cycle (SIP-0101 §4.1; #2036).

**Security and dependencies.**
- **Every credential is the deploy's own,** generated at bootstrap and rotatable in place: a
  registry of the deploy's credentials, compose requiring each one, and a doctor check (#2006;
  #2069).
- **The token verifier moves to PyJWT** (#2073; #2075). python-jose had stopped releasing and
  carried two advisories with no fix version (GHSA-3qf3-8w2g-rqmx, and PYSEC-2026-1325 against
  `ecdsa`), both unreachable and accepted with their reasons in the meantime (#2074). PyJWT refuses
  three tokens python-jose accepted (no `aud`, no `kid`, an `iat` beyond the skew ahead), none of
  which the deploy's clients issue.
- multidict moves to 6.9.1 for GHSA-54p9-h82j-f925 (#2074).
- **Every console call to the runtime API carries its caller's own token,** and the console's service
  client is retired (#2068; #2081).
- The copy of `.env` a credential rotation keeps beside it is ignored by git (#2099; #2100).
- LangFuse listens on every interface, so its loopback health check passes. It had never passed since #581 (#2103;
  #2104).

**SIPs.**
- `update_sip_status.py` can retire a proposal without accepting it (#1968; #2015), and the 13
  proposals the portfolio ruled deprecated are retired (#2023).
- The delivery ledgers and the portfolio are guarded (#1969; #2016); every SIP part's issue carries
  `sip:NNNN`, matched to the ledgers both ways (#2022); new SIPs start from a template with an
  intake check and a delivery ledger (#1981; #2018); the S5 admission gate reads an empty string as
  unset (#1967; #2017).
- The release cut's SIP sweep is read from the ledgers, and the release PR must name what it finds
  (#1980; #2032).
- **Cross-Cycle Memory is accepted as SIP-0110** (revisions 4 and 5), with the 2.2 plan (#2097, closing #1964's
  re-read). Its Phase 1, the 2.2 headline, is the campaign's proposal gate, and is measured before 2.2.0's cut.

**Release and verification tooling.**
- A verification set records the tracked loaded checks, and refuses a deploy that answers with the
  old code (#2064); each rebuild adds its rows (#2077, #2091).
- The recovery diagnostics read #1934, #2007 and #2042 live (#2065), and hold the box past one lease
  to read #1824's retry back (#2089).
- The cut's shakeout campaign definition: two increments on 2.0's set policy (#2092).
- Cut steps 4 and 8 are checked: the ROADMAP entry and a recorded housekeeping run (#1957; #2040).
- The delivered-app capture photographs a reference-scenario cycle, whole (#2008; #2024); the
  records scan names a secret the repository already carries (#2005).
- Tests: the OTel adapter tests stop the exporter threads they start (#1930; #2034), and one helper
  watches a test's process end (#2076).

## [2.0.1] — 2026-10-04

**Security: an artifact is written inside its own directory, whatever filename or id it carries**
(advisory GHSA-3rw2-35gr-mvh3, #2003). The artifact ingest route passed a client-supplied `filename`
unvalidated to the filesystem vault, so an absolute name or one with a `..` segment was written
outside the vault. Exploiting it needed `cycles:write`.
- **One rule:** a filename is relative, has no `..` segment, is not blank and has no NUL.
- **The route** refuses a name that breaks it (`422 INVALID_FILENAME`), and nothing is stored.
- **The vault** refuses it too, for every caller, and checks that the artifact's directory and file
  both resolve inside the vault.
- **Model emissions were already guarded** by the fenced parser.

None of the deploy's 35,522 stored filenames is refused by the rule. **Upgrade from 2.0.0.**

**Also since 2.0.0:**
- the release capture rebuilds a campaign increment from the accepted tree its promotion recorded,
  not from its run's scaffold stubs (#2000);
- the v2.0.0 release package (#2001);
- SIP-0107 is promoted to implemented, its step 7 having shipped in 2.0.0 (#2002).

## [2.0.0] — 2026-10-04

**Campaign: the squad evolves one delivered app increment by increment, unattended between one
supervised gate per increment.** SIP-0109 (Campaign Orchestration), the 2.x line's headline. Plan:
`docs/plans/2-0-0-plan.md` (rev 10). Record: `docs/plans/2-0-0-preregistration.md` §10.

**The claim, measured on rebuild 22 (`b09883c9`, `dep_bb1eadeac4e7`): PASS.** Two pre-registered
campaigns ran group_run from a calibration cycle through three accepted increments each, with a
supervisor ruling each proposal through the interface and no owner action.
- **Both campaigns completed by their objective** (§10 row 3). Every increment was built on the one
  before it, and every earlier frozen criterion passed on each later increment.
- **Every safety guarantee held in both:**
  - no build without an approving ruling bound to its proposal version and accepted tree;
  - no stale, conflicting or lost ruling;
  - one cycle per launch intent;
  - every promotion carries its whole tree (`tree_ref`) and its criteria's bundles;
  - no launch beside a crew model.
- **Both evidence packages were complete at close.** No escalation, no limit reached, no framework fix
  during the set.
- **Five predictions held** (P1, P2, P3, P6, P7) and three were not exercised (P4, P5, P8), since no
  increment failed. **P9 is falsified:** each approved request stated only its feature, but two
  criterion files frozen at promotion add rules none stated (a tie order; a white-box store check).
  #1884 moves to 2.1.
- **The reference scenario,** a fixed increment on a pinned baseline outside any campaign, gave the
  same outcome before and after the two campaigns.
- **The shakeout loop took ten campaigns.** The first four each found the next seam defect, and the
  tenth found none on the registered deploy.

**The campaign (SIP-0109).**
- **The campaign object:** its lifecycle, control log and launch outbox, in Postgres, with
  `/api/v1/campaigns`, the supervisor and triage roles, the `squadops campaigns` commands, and every
  control-log row projected as an event and an audit record (#1808, #1809, #1815, #1816, #1838).
- **The continuation decision:** §10's fourteen rows as a pure function; the completion hook that
  hears a cycle end; the owner's word on a held or escalated action; the objective's measurement,
  read so row 3 can end a campaign in success (#1825, #1834, #1835, #1907).
- **The increment proposal and its gate:** a typed change request with its rails, written by the
  strategy role's proposal run (#1818, #1820, #1821). At the increment gate the submission is
  recorded, and the ruling is bound to the version and accepted tree, recorded before it acts
  (#1828). A returned proposal is revised in a new run from the version it returned (#1830), and a
  supervisor rules from the change request they reviewed (#1836). The proposal ledger and the
  supervisor's classification (#1841); the ruling bound, recorded as it passes, for whoever holds the
  seat (#1895, #1920).
- **The brownfield increment cycle:** an approved increment binds its framing to the candidate
  manifest and frames only its approved change; its implementation starts from the accepted tree and
  writes only the slots its change touches; each new criterion is proven in its own test file; the
  increment ends in its evaluation, and an accepted one is promoted with its criteria frozen; every
  declared route renders, read in the qa container (#1840, #1842–#1844, #1847–#1852, #1854).
- **Accumulated acceptance:** the evaluator trees, verifier bundles and test identity; discrimination,
  frozen criteria and route rendering, executed on the stack's runner; frozen verifiers protected,
  retired criteria leaving the frozen set, a replaced verifier frozen anew (#1822, #1823, #1839,
  #1855, #1863).
- **Repair and retry:** a rejected increment is repaired from its own candidate under its approved
  plan; a retry reuses the increment's bound request, ruling, baseline and footprint; each is shown
  the failed cycle's own record (the prior-cycle brief), and a proposal after an abandoned increment
  is shown why it was abandoned (#1856, #1858, #1861, #1862).
- **Recovery:** a cycle whose completion hook did not decide is re-heard at startup; a restart takes
  up the campaign cycle it died inside; a task a restarted runtime asks for again is answered, not run
  twice; the recovery diagnostics harness (#1860, #1923, #1924, #1932).
- **The box lease and the quiet-box check:** stored, with its API, and refused at every launch path.
  A run start waits for a quiet box as a launch does (#1829, #1915, #1931).
- **Evidence:** a cycle's failure records persisted at its ending, and the attribution read from them;
  the package and morning digest materialized at close; what died with the container logs (the runs'
  revision forms, each cycle's log window) kept (#1811, #1813, #1837, #1919). **After the set,** the
  digest says what each increment shipped, how each proposal was ruled, and the package's size against
  its bound (#1998).
- **The reference scenario's build and proposal halves,** with a per-mechanism report and a typed
  rating (#1853, #1879, #1882, #1896).
- **Campaign definitions are tracked with their project,** each reconciled against the stored
  campaign, and the records tarball carries the line's campaigns' outputs through the same scan
  (#1942, #1953).
- **The runbook:** running, supervising and recovering a campaign (#1904). After the set, it gained the
  outer loop's second half and the approval boundary (#1997).

**What the proposer is told, each from a shakeout's finding.** Each frozen criterion's assertion,
not only its id (#1939). The rule a new criterion is judged by: it must fail on the accepted tree
(#1947). What an optional field left out comes back as on the stack (#1949). An increment's plan asks
only for tests of what the approved change states (#1886).

**SIP-0107's flip** (step 7): a repair's whole re-emission of an offered file is refused (#1909),
read on its checkpoint pair before registration (#1910).

**Found by the shakeouts, each fixed and closed:**
- the completion hook counts a cycle's stored usage instead of crashing on it (#1857);
- the plan check judges only the workloads whose gate judges the plan (#1864);
- an escalated campaign can be resumed with the owner's action (#1866);
- an increment's plan authors are told which footprint files the scaffold writes (#1868);
- an increment's framing runs the plan proposers (#1870);
- the startup sweep skips a cycle that ended through the completion boundary (#1872);
- an increment's proposers see every surface the merger does (#1874);
- an increment builds on its candidate's frozen files, and request models take their entities' types
  (#1876, #1877);
- an increment's evaluation judges the candidate with its qa suites (#1880);
- a question the accepted cycle's gate answered is not asked again (#1885);
- an increment's accepted tree is the whole app, recorded at promotion (#1887);
- the cycles list pages, and a status filter reads past the newest page (#1891);
- a self-evaluation pass's edit keeps the type of the file it edits (#1897);
- `contract_assertions_match` reads a reused name as its latest call (#1898);
- an accepted repair proposes from the manifest it ran against (#1902);
- an increment's plan gate reads the seed forwarded to its framing (#1905);
- a qa test task declares the suite it authors (#1912);
- the frozen-statement lookup is a function of stored data alone (#1943).

**Carried in from 1.9, landed.**
- The two jsdom-safe forms are shown to the develop and qa roles (#1785).
- A manifest route's parameter renders in the stack's router syntax (#1794).
- An endpoint error the contract does not define is unwinnable (#1819).
- The technical design shows the revision request it is handed (#1845).
- One rule for the files a run delivered (#1833).
- A qa re-take keeps the suite files it leaves alone (#1755).
- The replay keeps each repair's responses (#1788).
- `campaign:` and `deploy:` Prefect flow-run tags (#1728).

**Records.**
- Every accepted SIP carries a delivery ledger, and `sips/PORTFOLIO.md` tracks overlap and
  reconciliation (#1970).
- SIP-Outcome-Evaluation is proposed (#1963).
- The 2.1.0 plan is adopted (#1955).

**Not landed, stated.**
- **#1884 stays open:** the set read P9 falsified. The fix is on the qa author's side, or in what the
  evaluation freezes (2.1.0).
- **The set's other findings,** #1961, #1962 and #1995, are placed in 2.1.0. Each was caught by the
  supervisor at the gate, and none was fixed during the set.
- **#1708's auto-decision tier and escalation queue** are 2.2.0.
- **#1710's squad first pass** is not built: who writes it is the owner's open question.
- **#1824:** §10's retry rows stay unreachable, since no cycle produces an environment-attributed
  rejection (2.1.0).
- **SIP-0109's unbuilt items** are placed: #1971, #1972, #1973 (2.1.0).

**Drift from the registered deploy, declared.** After the set: the digest's renderings (#1998, digest
text only, with no verdict, gate or package identity), the runbook (#1997), the records tool (#1953),
and docs and SIP records. None of the set's evidence depends on them.

## [1.9.0] — 2026-10-01

**The completion boundary: the executor's run spine, extracted, and the line's records kept.** Plan:
`docs/plans/1-9-0-plan.md` (rev 9). Record: `docs/plans/1-9-0-preregistration.md` §10–§13, with
the cut record in §13.

**The claim, measured on the 1.9 deploy (`1abe3666`, `dep_d413c36959ab`).** Moving `execute_run`,
`execute_cycle` and the framing gate out of the executor (#1507) changed nothing a cycle does that
the set could see.
- **The diagnostics** read as on 1.8.2's deploy:
  - compile-loop, false-criterion and redelivery cleared on run 1;
  - own-frame cleared on both stacks, Next.js on its second run;
  - **the unattended chain read YES on every row**: a cancel, a killed agent and a hung handler,
    four cycles back to back, with no manual step.
- **Round identity (#1697) holds.** No repair id repeated across the set. The own-frame diagnostic
  read its refund seam directly, where 1.8.2's needed a ruling.
- **The dev lane reached its seam on Next.js** (#1716). On React it was UNASKABLE on the set's
  deploy: the fault keyed on a `/join` spelling, and both runs' designs named the join otherwise
  (#1774, fixed after the set and read on the post-set deploy).
- **The counted set: four of six, with L1 held on every roll.** React 2 of 4, Next.js 2 of 2. The
  registered bar was six of six, so it is **unmet by its letter**, and the owner ruled the cut at
  four of six (§11e). Both rejections were React view tests whose `waitFor` timed out, on a
  correction path the extraction did not move. **Their one root cause:** the view threw a
  `TypeError` under jsdom. Vitest printed it only in its unhandled-error block, which nothing read,
  so the analysis and every repair aimed at the timeout. The evidence fix is #1784, in this release.
  The prevention, showing the two jsdom pitfalls in the develop and qa prompts, is #1785, in 2.0.

**The completion boundary (#1507).**
- The framing gate's plan check leaves the executor (#1748).
- `execute_run` is split by concern: provisioning and admission leave it (#1749).
- `execute_cycle`'s gate leaves it, and every way a cycle ends meets `CycleCompletion` (#1750).
- A run that did not complete ends the workload sequence, uncancelled (#1754, #1759).

**Lineage: what ran, recorded.**
- Each deploy writes a record of what it put in service, and each cycle references it (#1720,
  #1760, #1761).
- Every image carries its source revision, and agents report theirs on the heartbeat (#1753).
- Prefect flow runs carry project, framework and replay tags (#1722).
- The prompt fragments' hashes are stamped at the image build (#353).

**Named debts.**
- The routes read their ports from the request's app (#1448).
- A run already in its target state is not transitioned again (#1701).
- Prompts sync before the agents restart, and an agent is healthy only once it runs (#1691).
- The records tarball is byte-stable, and the upload refuses anything but the approved bytes (#1732).
- The deploy's own two findings: the recorder loads the deploy's secrets, and `all` rebuilds every
  agent service (#1762).

**The instruments.**
- The driver reads a window a rebuild took from Prefect's stored log (#1745).
- An unbitten fault is recorded as ran-and-unchanged (#1718).
- The #1699 guard excuses a run that started before the runtime-api's current process (#1714).
- The marker self-check counts every sample line (#1696).
- The record carries each qa re-take's verification (#1724).
- The retest readout joins by round identity, and refunds read in both forms (#1697).

**After the set, on the post-set deploy (`8a058dc3`, `dep_23e742c972e7`).**
- **A repair that makes progress is kept** (#1522). When a repair's retest clears some failures
  without passing, the kept files stand and the next round starts from that retest, rather than the
  repair being discarded wholesale. SIP-0086 §12b.
- **Vitest's unhandled errors reach the failure evidence** (#1784) as the run's `app_traceback`,
  which the analysis and the repair brief already read.
- **The dev-lane fault finds the join the manifest declares** (#1774).
- urllib3 2.8.0 retires three advisories published during the set (#1776).
- **Read on that deploy (pre-registration §12):**
  - both dev-lane diagnostics reached their seam on the first run (on React, the seam d7 could not
    ask on the set's deploy), and the Next.js dev repair persisted where the set's was discarded at
    its retest;
  - one counted React roll was accepted, 21 of 21, with no correction round and L1 held;
  - #1522 and #1784 were silent and unexercised: no view threw, and no retest made partial
    progress.
- **The convergence replay** (#1764): scoped against whole-file repair on 16 stored failing rounds,
  three samples each. No prediction was falsified. The scoped arm accepted more (9 against 7 on
  Next.js, 16 against 11 on React) and regressed in no sample, where whole-file regressed in 1 and
  8. Nine scoped Next.js dev repairs came back empty, and the harness keeps no raw response to say
  why (#1788). This is 2.0's flip decision's input.
- The docs site shows what a cycle delivers, generated from the newest release package (#1039,
  partly).

**Not landed, stated.**
- **The yield bar:** four of six against six of six, cut on the owner's ruling (§11e).
- **#414 moves to 2.0** (the owner's ruling). Its gate, measured, does not support the reserve.
- **#1785 moves to 2.0,** the rejections' prevention.
- **#567 and #1031 move to 2.0**, and so do #1755 and #1757. **#1469 moves to 2.0**: its corpus
  has still not arrived.
- **#1039's remainder:** a LangFuse screenshot and the home page's hierarchy.
- **SIP-0107's flip** stays a 2.0 decision. N was read a fourth time as texture (§46r).

## [1.8.2] — 2026-09-29

**The unattended release: a cycle you can leave running.** Plan: `docs/plans/1-8-2-plan.md`
(rev 4). Record: `docs/plans/1-8-2-deploy-a-preregistration.md` §10, deploy A′, with the cut record
there.

**The claim, measured on deploy A′ (`8e2c2e87`).** A cycle is safe to leave running when four
things hold:
- it reaches a terminal state within a bound;
- a cancel leaves nothing running;
- a crash or a hang is contained and recorded as a typed fact;
- the next cycle starts on a quiet box.

The `unattended-chain` diagnostic ran four React cycles back to back, with an injected cancel, a
killed agent and a hung handler, and read **YES on every row**. The cancel ended its wait in 6 s,
where deploy A held it for 30 minutes (#1699). Every cycle was assessed, and no step was manual.

The counted set: **six of six rolls accepted** (React 21/21 ×4, Next.js 18/18 and 17/17), with L1
held on every one. **No 1.8.3 opens** (plan §3.10): no qa task failed by its declared wait, and
no contentless emission went unrecovered.

**The unattended seams.**
- A run's cancel reaches the agent already holding its task (#1683).
- A cancel ends the run's open reply wait, and the quiet check sees an unfinished executor (#1700).
- The per-task wait is declared, never inherited, and is the same bound on both sides (#1675,
  #1678).
- The JSX parse runs in a worker process, so a native fault kills the worker and not the agent
  (#1679).
- The repair records which correction-decision section its brief carried (#1674).
- A call that spent its whole token budget and wrote nothing is asked again once, with the fact
  (#1681).

**Capability.**
- **The self-evaluation pass becomes the model's compile loop** (SIP-0086 §12a changes 1–3):
  - the loop's depth is declared by the request profile (#1682), and each pass is booked under its
    own usage key (#1686);
  - a failed TypeScript build carries every type error, not the first (#1687);
  - a pass, and a qa re-take, see what they edit (#1688).
- **A producer's dispute of a check is captured, marked, routed and read** (SIP-0096 §17a, #1684,
  #1685; closes #1581).
- **The qa repair brief shows the line each failing case failed on** (#1680).

**Evidence that survives an unattended line.**
- Records have one home, the main checkout's `var/` (#1666).
- `worktree_hygiene.py` and cut step 8 (#1667).
- A line's records are attached to its Release after a credential scan (#1670).
- The chain command runs K cycles back to back (#1668).
- A marker self-check at preflight (#1672).
- The retest readout (#1676).
- The delivered-app capture reads the run's own interface (#1671).
- The closure guard reads the title and the commits (#1669).
- A secret scan over every change (#1713).
- The release-package capture obtains its own token (#1721).

**Not landed, stated.**
- **SIP-0107's flip.** N was unmet a third time: the total was 8 against 6, but dev × Next.js was
  at zero (SIP-0107 §46q). Step 7 is now a 2.0 decision.
- **The convergence replay (item 12), #1039 and the ops rider** move to 1.9 (plan §3.9).
- **SIP-0086 §12a change 4** is held for the owner.
- **Two diagnostic seams unreached on A′, each by the owner's ruling:** the dev lane, whose fault
  the task's own self-evaluation reverts (#1716), and F1's rewind path (#1723).
- **Deploy A was voided** for #1699, and the set re-made on A′.

## [1.8.1] — 2026-09-24

**The comparison release: the squad against one generalist, measured.** Plan:
`docs/plans/1-8-1-plan.md` (rev 5). Record: `docs/plans/1-8-1-verification-set-preregistration.md`
§10 (deploy A) and `docs/plans/1-8-1-window-preregistration.md` §10 (B′, B″ and the window), with
the cut record in §10f.

**The comparison window (SIP-0108 (d)).** Six interleaved pairs on frozen deploy B″ (`3faab510`):
the squad (`full-38`) against **Solo**, one generalist process ("Han") serving every role on the
same deterministic substrate. **Squad / Solo / ties 0 / 0 / 6**, criterion **neither**, closed
complete with no voids. All 12 rolls accepted-functional with the boot audit passing, and zero
container errors. Cost is within about 2%: squad 76,490 completion tokens and 52.2 min per roll,
Solo 75,070 and 51.5.

**Stated as built:** the task plan is held equal, so the arms differ in the identity fragment and
in the correction protocol (the analyzer and the lead's decision, or a deterministic patch rule).
On this PRD, this model and this deploy, those two did not change the outcome or the cost. Whether
the organized pipeline beats an agent without it is the Free-Solo window's question (SIP-0108
§10j). **Solo stays as a declared mode** (§10o), the first topology variant for the placement
experiments.

**What building Solo fixed, for everyone.** The squad profile declares its role → agent map, and
the silent fallback that dispatched to queues nothing consumed is deleted (#1611). A process serves
the roles its roster entry declares (#1615). The correction protocol's steps are declared by the
request profile (#1614). The identity layer reads the role the process runs as; every container
used to default to "lead" (#1641, SIP-0108 §10m). Also: the generalist identity fragment (#1640),
the `solo` and `validated-fullstack-solo` profiles (#1642), Han's roster entry, image and compose
service (#1643, #1646, #1647), and an optional decision section in the repair brief (#1644).

**The measurement apparatus.**
- The driver's arm axis, with the substrate held equal and the Solo absences proved (#1620).
- The window runner: interleaved pairs, the void rule, a pre-loop comparison gate over the exact
  pair (#1638).
- A reader for the cycle assessment, one route and one CLI command (#1613), rendered on every
  record (#1618).
- The 1.8.1 diagnostics, including the qa × Next.js supply 1.8.0 never registered (#1617).

**Fixed on the line.**
- A redelivered task is refused, not run again (#1626, #1627).
- A structural node row outside the content is a corrupt parse, not an index (#1628).
- A round whose repair emitted nothing is not a `plan_defect` round (#1658, #1659).
- A fill-mode qa repair targets the free-authored suite failing beside its slots (#1602, #1603).
- The seeded conftest owns store isolation (#1598).
- The qa source set excludes a root-level `__tests__/` (#1539).
- The inert series history is read as of the perspective cycle (#1526).
- Driver readers:
  - A1 reads the refutation mechanism, not a literal token (#1600, #1631).
  - L7 reads where the repair went (#1624).
  - Emission facts are read from the containers the set names (#1651).
  - The assessment read logs in first (#1654).
  - Solo's absences are the analyzer and the decision (#1650, SIP-0108 §10n).
  - Correction rounds are counted by round index in both arms (#1653).

**Stated at the cut, not implied.**
- **SIP-0107's flip did not land.** Deploy A's N read **4 of 6, with qa × Next.js empty** for the
  second line running. SIP-0107 stays `accepted` with step 7 open; whether 1.8.2 re-supplies N is
  that plan's decision 1. L1 held on all six of A's counted rolls.
- Eight records' assessments were unaskable at the roll because of #1654 and were **backfilled at
  the cut** by the same reader, disclosed as such.
- `verified_executable` and `verified_functional` read unaskable on every cycle (SIP-0102 step 5,
  open).
- I2 and the Solo brief's rule section are unaskable. The repair brief exceeds LangFuse's
  10,000-character input cap (#1661, carried).
- A cancelled run's already-dispatched task still runs (#1648, carried; guarded procedurally in the
  window).
- Rev 3 of the window's registration merged without a crew review, by the owner's ruling.
- The ops rider is re-placed to 1.8.2.

**Drift:** zero under `src/` and `adapters/` between B″ and the tag, apart from the version string.

**SIP status at the cut.** **SIP-0108 → `implemented`** (§5 criteria 1–5 on 1.8.0, 6–7 on this
window). SIP-0107 stays `accepted` (step 7 open). SIP-0086 and SIP-0096 stay `implemented`, with
§12a and §17a re-targeted to 1.8.2. SIP-0102 step 5 stays open.

## [1.8.0] — 2026-09-17

**The Judgement release — Scoped Code Revision, and the Cycle Evaluation Scorecard's 1.8 slice.**
Plan: `docs/plans/1-8-0-plan.md` (rev 11). Record:
`docs/plans/1-8-0-verification-set-preregistration.md` §10 — the deploy-E set in §10a–§10b, the
deploy-F set in §10c.

**Scoped Code Revision (SIP-0107, steps 1–6).** A repair of an existing artifact is a transaction:
the candidate has an identity and the stored set must be that candidate (step 1, #1543); the qa
fill merge is the revision transaction's first caller (step 2, #1547); the dev lane carries a
write grant (step 3, #1550); repairs revise existing files by exact anchored edit under an edit
grammar (step 4, #1553, #1555); Python and JSX by entity on a tree-sitter resolver, then TypeScript,
TSX and the handler's try block (steps 5–6, #1557, #1559, #1560, #1561). The line's shakeout then
amended the contract six times, each with its evidence: every repair records the form it was
offered and the form it took (§46k, #1574); a repair offered the edit form is asked for edits, not
the whole file (§46l, #1575); the repair prompt shows the files it asks the model to revise (§46m,
#1577 — the readiness probe read a 5% edit with the file shown against a 93% blind rewrite without
it); an anchor may be a fragment of a line (§46n, #1578); the revision form reads the span each
transaction replaced (§46o, #1579); a fill-mode repair's free-authored files are anchorable (§46p,
#1584). **The default flip, step 7, is 1.8.1's by design** (§46a, the owner's ruling of 2026-09-13).

**The Cycle Evaluation Scorecard, the 1.8 slice (SIP-0108 (a)–(c)).** The run summary row — LLM
usage accounted at the one seam, refunded rounds and the correction movement sequence, the
structured terminal decision, round failures and absent emissions — persisted per run (#1545,
#1546, #1548, #1554); one failure-attribution registry over the eight source vocabularies, with the
inter-workload gate's refusal recorded as values (#1544, #1551); the cycle assessment as a pure
projection, four dimensions of three-state indicators each citing evidence that resolves (#1552,
#1556); the benchmark registry, 79 counted rolls from 1.6.3 through 1.7.5 re-graded read-only
(#1563). **(d), the comparison window, is 1.8.1's** (rev 7, §10g); §10h–§10j name its arms, Solo
and Free-Solo, the placement thesis, and the three aims the scorecard serves.

**The rails and the hardening.** Container packaging rendered from the environment contract, the
builder authoring only the notes (#598); every cycle records the framework version and commit that
created it (#80); every provider and telemetry selector required everywhere — schema, compose,
constructors, both roots (#1449); the pre-memory rejection baseline emitted, 90 cycles read-only
(plan §3.5 B1); the lineage seam extracted (#1527); one frontmatter parser (#579); a round that
carries failures without progress terminates (#1501); the contentless-builder diagnostic split in
two (#1506) and a dev-lane fault registered (#1529); a prose-only diff runs the prose lane in CI
(#1516); the Nostromo crew contract enforced on crew PRs (#1511); the registry audit reports
unparseable frontmatter (#1509); the fill-merge evidence refreshed after every self-eval merge
(#1535); a declared qa suite must be one the runner collects (#1534); a suite loading the app with
a dynamic import invokes it (#1533); a failed containment row routes to the suite's author (#1532);
every record reports the suites the runner never collected (#1540); the next attempt is told why an
unauthorized write was dropped (#1549); the test-database ownership loop skips table-linked
sequences (#1531); the baseline stylesheet styles definition lists (#1499).

**Found by the line's own sets, and fixed on the deploy the cut measures.** The deploy-E set found
seven latent seams in one night, every one surfaced by plan-author variance the framework accepted
at one seam and disowned at another: a qa suite repair for an emission failure refused unheard when
the plan attached no typed row (#1586); a suite at a root-level `tests/` the stack's namespace does
not own, routed to the dev (#1587); an empty repair round verified and retested on nothing (#1589);
a seam read without asking whether its fault applied (#1588); a caret-anchored `regex_match` that
could never match below a document's first line — a counted roll rejected on notes that carried the
headings (#1594); the lead's `verification` label not read as suite-side (#1596); and the seeded
conftest's missing store isolation (#1598, the owner's ruling). Six fixes (#1590, #1591, #1592,
#1593, #1595, #1597) became deploy F, and the set restarted on it.

**Validated by a pre-registered two-arm verification set** on frozen deploy `969cd44e` (HEAD
pinned at `c276419c`; images `runtime-api b3278c26dd25`, `max 36cc6eb9a923`, `neo 07498c2a4a94`,
`nat 1ddf151647c0`, `bob b59711b8f653`, `eve 14d15dc8e3f7`, `data 9a41965b25ad`), **zero drift
under `src/` or `adapters/` between the deploy and the tag**. Eight diagnostics first, each
reaching its seam inside the two-run budget — six on the first run, and the two second runs a
driver reader defect (#1600) and a lead's rewind, not seam misses. Then the counted arm:
FastAPI+React **6 of 6**, Next.js+TS **2 of 3** — **functional 8 of 9**, boot audit PASS 9/9, P0
held 9/9, zero framing re-rolls, every gate on the fixed notes. The bar held: **L1, zero contentless
emissions on every counted roll**. On deploy E the same set had read 4 of 6 and 3 of 3; those
readings stand in §10a–§10b as evidence and do not count.

**Stated at the cut, not implied.** The experimental gate was **not met as registered**: SIP-0107
§39.8's N read **5 of 6**, with the **qa × Next.js cell empty**. Its diagnostic supply — the
own-frame diagnostic in fill mode — was named in the pre-registration's supply table and never
registered, a defect of the pre-registration itself; and the one Next.js roll that produced a qa
fill repair lost its retest to #1602, the fill branch aiming at the shells and never at the failing
free-authored suite beside them (PR #1603, held for 1.8.1 so the tag carries no source drift). The
owner ruled the line closes with the gap named (the 1.7.5 precedent); the flip stays 1.8.1's. The
cells that filled — qa × React 2, dev × React 2, dev × Next.js 1 — include the dev lane's first
live scoped transactions on both stacks: anchored edits of 3% to 11% of the file, verified,
retested, persisted under the identity verified. **#598** read unaskable on every counted roll — no
`container_packaging` row was evaluated on any run — so that prediction is neither held nor
falsified here. **The evidence gate:** every counted cycle's assessment resolves every evidence
reference (22 indicators, 0 unresolved, nine of nine), with `verified_executable` and
`verified_functional` unaskable on every cycle because the clean-room verdict is not yet in the
derivation (SIP-0102 step 5, open); the record does not carry the assessment inline — it is
recomputed from the stores on read, and no reader prints it yet.

**SIP status at the cut.** SIP-0107 stays `accepted` (step 7 is 1.8.1's; §39 measured, not met).
SIP-0108 stays `accepted` ((d) and §5 criteria 6–7 are 1.8.1's). SIP-0105 amended by #598, status
unchanged.

## [1.7.5] — 2026-09-12

**The three closures — the fifth patch line of 1.7, and the close of the line.** Plan:
`docs/plans/1-7-5-plan.md` (rev 5, amended §3.9a). Record:
`docs/plans/1-7-5-verification-set-record.md`.

1.7.5 makes the remaining ports real at start-up and through the LLM call path, and proves the
recovery path still behaves after the code that runs it was taken apart.

**Start-up truth.** The runtime API is composed from a config value rather than at import
(#286); every comms and filesystem binding enters through its factory with its selector
*required*, no schema default and no factory default (#301); and CI imports each composition
root under the lock its own image installs (#637). The last one grew a second step during the
line, and the reason is in the record: importing a root is not enough, because roots import
their factories lazily, so the job now imports what each root *composes at startup*.

**Invocation truth.** Seventeen call sites become one seam: `_llm_call` is the only place the
framework calls `chat_stream_with_usage`, and every call records what it spent (#929, #1206).
The deployed tree's call-site count is printed in each roll's identity block, and it reads 1.

**Recovery structural integrity.** The accepted-patch path, the outcome router, the correction
protocol and the repair half leave `DispatchedFlowExecutor` for named collaborators —
`PatchAcceptance` and `CorrectionRepair` — and the run's mutable state gets a name and its
substructures (#1152, via #1482–#1486, #1490, #1491). No behavioural change rides any of it:
every golden is byte-identical, none regenerated.

**The measurement-correction prelude**, which had to land before anything could be measured:
one three-state vocabulary for every record field — `observed` / `asked_none` / `unaskable`
(#1445); a banked failed emission carries its attempt, so a record counts emissions rather than
artifacts (#1436); the sandbox image is named for what it ships (#1197); a framing run stops
reporting `blocked_unverified` for checks it cannot subject (#1428); the fill-mode qa
declaration becomes `LOW`, not `NONE` (#1434); an environment skip does not erase a criterion
another producer executed and passed (#1406); baseline stylesheets for both skeletons (#906,
#1463) and the QA build workspace that must admit them (#1476); interface coherence across an
entity's own endpoints (#820); a qa suite's mock of the frozen API client honouring its declared
surface (#668); and a failed frontend build that says why (#1468, #1472, #1475).

**Found by the line's own shakeout, and named because it is a closure finding.** Both arms of
deploy B's first pair died in two seconds on `cycles create` with HTTP 500: the comms factory
imported `A2AServerAdapter` at module scope, only `agent.lock` ships the `a2a` SDK, and
`_init_cycle_subsystem`'s broad `except` turned it into one log line behind a passing health
check. The server is a local import now (#1494), a runtime API that cannot bind its cycle ports
refuses to start (#1495), and #637's guard was extended to catch the class.

**Ops and tooling.** A weekly Docker reclaim on the backup timer's pattern (#1465); memory
containment for the Spark with a doctor check swap cannot fool (#1178); the deployment database
refuses the test role at the server (#1180); the framework's pipeline invariants machine-checked
(#1492); and the release package's screenshots become two commands and a guard rule, after
v1.7.0–v1.7.4 each shipped an empty `assets/` (#1500).

**Validated by a pre-registered two-arm verification set** on frozen deploy `8fd30eb8` (HEAD
pinned at `1e6ac721`), **zero drift under `src/` or `adapters/` between the deploy and the
tag**, and one image set across all nine rolls. FastAPI+React **4 of 6**, Next.js+TS **3 of 3** —
**functional 7 of 9**, 159/161 criteria, boot audit PASS 9/9, P0 held 9/9, zero framing
re-rolls. The line's bar held: **zero contentless emissions across 167**. The shakeout loop
exited at **round 1** where deploy A took four.

**Stated at the cut, not implied.** The experimental gate was **not met as written**: four of
the five diagnostics reached their seam, and `contentless-builder` did not — #1372's aimed retry
recovers the builder before correction, so the readout's second conjunct is unproducible, and it
read YES on 1.7.4 only because that deploy predated the fix by eight hours. The owner ruled the
line closes anyway; plan §3.9a records it. Consequently **F1 (#1374) is unexercised on any
deploy carrying #1372**, and that diagnostic's two-run budget stands at one. The fill hypothesis
holds with its ceiling named — one of three Next.js rolls spent its entire completion budget.
Both rejections are one defect, filed as #1501.

## [1.7.4] — 2026-09-09

**The recovery half — the fourth patch line of 1.7.** Plan: `docs/plans/1-7-4-plan.md` (rev 3).
Record: `docs/plans/1-7-4-verification-set-record.md`.

Ten pack rows on the recovery path, and the request that fed it. The retired `qa_handoff.md`
leaves the framework *and* the request: #1312/#1254 replace it with optional assembly notes and a
consumer contract, and #1430 finishes SIP-0098 §6.7 by stopping the group_run PRD naming it in
seven places — a document the framework had dropped and the request kept demanding, so the framing
role wrote it into every definition of done. Framework rows are owed by contract rather than by
task (#1374); the builder retries a contentless emission *with its fact* (#1372); a rewind is not
a repair (#994); the locus classifier answers by task-type property (#1054); an accepted repair is
not disputed by the classifier that preceded it (#936/#933); and a capability with two output
shapes declares one reasoning level per shape (#1285).

Validated by a pre-registered two-set verification run on frozen deploy `dfe9a6f2` (HEAD pinned at
`be2e9dea`), **zero image drift across all nine rolls**. FastAPI+React **4 of 6** functional;
Next.js+TS **3 of 3**. **Functional App Yield 7 of 9, zero human interventions.** Every accepted
roll credited all of its criteria; no roll anywhere carried an unevidenced criterion; both
rejections named the criterion they lost.

**The line's bar was amended before the set opened, not after.** L1 breached in the shakeouts, and
the owner's ruling — recorded as the pre-registration's sixth §3a entry — split it: blocking on a
contentless emission that is *not recovered*, tracked otherwise. The set read **7 contentless of
160 emissions**, all seven on one Next.js roll that recovered fully through five correction rounds
to accepted, 16/16, functional. No counted roll was lost to one.

Stated at the cut, not implied: **the diagnostics were not re-run on the pinned deploy** (plan step
10), so L2, L4, L7, L8 and A1 were proven on earlier deploys and not on the one the numbers come
from — the experimental gate is amended on the owner's ruling, and the record §4 names exactly what
is and is not covered. R1 and D1, the two invariants the pack could plausibly have regressed, both
have live readings on the pinned deploy. #1406 recurred on one roll, demoting nothing, and that
roll's coverage figure is never quoted as whole.

The instrument was fixed five times while the line ran, each time because a readout could not tell
*did not happen* from *could not be asked*: three loaded-check probes had never run and recorded
like probes that answered (#1425); a field counted artifacts and called them emissions (#1431, and
the first fix for it was falsified within the hour and reverted, #1436); and the driver, which
imports framework modules to judge P0 and B1, could have judged a roll with code the deploy never
ran (#1438 — `frozen_deploy_commit` had been typed and read by nothing).

## [1.7.3] — 2026-09-07

**Boundaries — the third patch line of 1.7.** Plan: `docs/plans/1-7-3-plan.md` (rev 4). Record:
`docs/plans/1-7-3-verification-set-record.md`.

Validated by a pre-registered two-set verification run on frozen deploy `933aed95` (HEAD pinned
at `dcf69d3e`), **zero code drift between the deploy and the tag** — `933aed95..dcf69d3e` is the
pinned pre-registration under `docs/`, and the tag adds only the record and the release commit.
FastAPI+React **5 of 6** functional (roll 1 rejected for the builder's own omission of the
handoff, #1312's shape, declared before roll 1); Next.js+TS **3 of 3**. **The line's bar
held: 0 contentless qa first attempts across 163 emissions.** One counted roll was void before
the set restarted (#1364, §0 of the record). Every diagnostic seam was reached on the pinned
deploy's predecessor (deploy C = D minus #1364), and the record says which.

### The list — sixteen items, every one CI-verified

**Preconditions (4).** #1316 the regression gate runs all of `tests/unit` with a reasoned
exclusion list and a coverage guard. #1311/#1330 L8 read as two claims and every banked log line
the whole fact. #1310 fault scope — the absent-suite fault applies to every emission attempt and
a diagnostic is read by the seam it reached. #1323 write grants enforced where the executor admits
producer bytes into a tree it evaluates.

**The structural block (8).** #922 `capability_id` → `task_type`, `dev_capability` →
`development_profile`, with a retired-spellings guard. #559 `TaskType` — strings at the boundary,
constants at the core, properties over identity, tables over chains; a task-type literal outside
the enum fails CI. #377 `RunStatus` is the run's only status vocabulary inward of the Prefect
adapter. #381 `TaskResult.status` is the enum, normalised at the wire; the enum-shadow guard scans
`adapters/`. #1241 the dead ACI executor deleted. #154 the boundary guard covers every package with
declared composition roots; the NoOp observability port is a domain null object; the secrets
factory leaves the config loader. #218 `docs/architecture/api-route-lanes.md` — three lanes, no
v2, enforced by a test that enumerates every registered router. #219 the chat routes on `/api/v1`.

**The behavioural block (5).** #305 `network_status` retired — the heartbeat verdict is computed,
never stored (migration 1150). #225 the comms agent is `joi`. #999 `fill_merge_evidence.json`
beside `test_report.md`. #1087/#1112 the store hands the qa author root tables only, on both
stacks; projections by field containment.

**Added under the line's delegation (3, plan rev 4 §9).** #1351 the router restore re-homes the
route paths it strips a prefix from — half a statement was a file FastAPI refuses. #1359
`assertion_kinds_match` reads a `typeof` assertion by its literal's value — a correct Next.js
suite had been refused every round. #1364 the accepted patch of a contentless builder attempt
still gets its `required_files` row — the roll-up had read a booting app as `blocked_unverified`.

### What the line found

Nothing attributable to the sixteen items. Seven defects in the harness and its instrument, each
fixed on the line: #1347 the emission-retry marker rode every later dispatch; #1350 a repair's
grants were the failed task's, not the repairing step's; #1352 the Python own-frame fault was a
`NameError` the emission seam's own check refused — L7 on a pytest suite had never been exercised;
the driver's L4 readout was wired to the #1129 exclusion, not the refund (#1362); migration 1150
altered a table only `init.sql` creates, and main's integration job was red for six merges before
it was read (#1357, with a guard that a migration may only alter a table a migration creates).

### Instrument

The driver reads a diagnostic by the seam it reached (`seam_reached`), carries `refunded_rounds`,
`placeholder_strips`, `stored_under_placeholder`, `emission_tokens_by_handler` and
`fill_merge_evidence`; a driver-only fix re-renders a kept record from its stored identity.

## [1.7.2] — 2026-09-06

**Loop Honesty — the second patch line of 1.7.** Plan: `docs/plans/1-7-2-plan.md`. Record:
`docs/plans/1-7-2-verification-set-record.md`.

Validated by a pre-registered two-set verification run on frozen deploy `d95af712` (HEAD pinned
at `b5e8fe12`), **zero code drift between the deploy and the tag** — the tag adds only the record
and this release commit: **FastAPI+React 5 of 6 functional** and **Next.js+TS 3 of 3**. The one
rejection is an application defect (join/leave returned a response missing the Run body); the
delivered app passed the boot audit on **eight of nine** rolls.

**The line's bar was L1, and it held: 0 contentless qa first attempts across 172 emissions.**
That is what #1268 fixed — on the 1.7.1 tree the qa role's first attempt had become a sentence of
intent and nothing else, on three of five React rolls and both Next.js rolls, and it was reaching
four pre-existing recovery-path seams for the first time.

**Stated rather than implied:** five of the eight predictions (L2, L5, L6, L7, L8) entered the
set unexercised and left it unexercised — no absent-suite repair, no re-dispatched suite, no app
runtime error, no qa-owned failure and no path-prefix emission arose in nine rolls. They are held
only by the shakeout loop's injected diagnostics. And the shakeout loop is reported as two
numbers: **five rounds against a budget of three, zero attributable to the pack** — twelve
instrument defects, none in the items being measured.

### The pack

- **The qa authoring pair gets the reasoning channel back** (#1268) — the contentless first
  attempt, the condition every other prediction is measured through.
- **A qa-owned defect is detected per runner** (#1270) — the own-frame detector was pytest-shaped
  and the vitest side had none; and **the fullstack merge stopped discarding every
  `suite_defect`** (#1305), which is why 1.7.1's R2 looked unfixable.
- **A passing qa task hands its evidence to the ledger** (#1271); **the retest is keyed on what
  the patch contains** (#1269); **a prose-only repair is refunded and the termination says which
  absence** (#1273).
- **The failing cases reach the model** — on the re-dispatch and at all (#1260, #1289) — and
  **the repairer reads the traceback**, with the fence example naming the task's own file
  (#788, #1272).
- **An accepted patch supersedes the failed attempt's rows** (#1318) — the ledger's supersession
  identity had gained a criterion since #1021 and the patch row never carried it, so a run could
  be rejected on a defect its own accepted patch had fixed. Found by voiding a counted roll.
- **The rejects-blank probe derives its status from the authored mapping on both stacks** (#1321)
  — stack 1 hardcoded 422 on a premise its own frozen error seam falsifies, so any manifest
  declaring 400 produced an unwinnable probe.
- **The Next.js qa namespace is the co-located convention, not the application** (#1292).

### Instrument

- **A cycle can be made to fail on purpose, on its own path** (#1251) — fault injection, so a
  recovery-path prediction can be exercised rather than waited for.
- The retry path says whether the remedy reached the prompt (#1110); one home for the gate rule
  (#1150); the fan-out path records verification evidence (#1148); a fault that cannot bite says
  so instead of claiming an exercise (#1300); a fault declaration survives the wire it arrives on
  (#1298); a record names the deploy it observed rather than the one someone typed (#1296).

### Known and open at the cut

- **#1323** — a builder's unrequested source file is admitted because the failed-emission storage
  route performs no write authorization, and the repair that fixes it is dropped. Found on
  counted roll 1.
- **#1324** — the boot audit discards the response it judged, so a failed probe cannot be
  root-caused from the record.
- **#1312** — `qa_handoff.md` is required, multiply-verified and read by nothing; its declared
  signature was not hit in this set.
- **#1316** — nine unit-test directories (437 tests) are outside the regression gate.
- The driver's `refused_patches` truncates mid-word, and **"qa primary tokens" is declared as
  texture in the pre-registration with no producer** — which is why #1285's reading cannot be
  made from this set.


## [1.7.1] — 2026-09-03

**Stack Seams — the first patch line of 1.7.** Plan: `docs/plans/1-7-1-plan.md`. Record:
`docs/plans/1-7-1-verification-set-record.md`.

Validated by a pre-registered two-set verification run on frozen deploy `f85de47a` (HEAD
pinned at `8b58061c`), **zero code drift between the deploy and the tag** — the tag adds only
the pre-registration and the record: **FastAPI+React 3 of 5** (rolls 1, 3 and 4 accepted, roll
2 blocked, roll 5 rejected, the sixth withheld by the early-stop rule when R2 falsified on roll
4) and **Next.js+TS 0 of 2**. The delivered app passed the boot audit on **all seven** rolls.
Rule B evaluated every one of the eleven repairs in the producing role's container; the kind
gate (#1153) refused three contradicting repairs on Next.js roll 2; additive containment
(#1022) rejected a suite that invoked nothing; no undefined name reached execution (#939).

**What the rolls do not validate, said here rather than implied.** R2 (#1130) is falsified on
the JavaScript own-frame shape — the detector is pytest-shaped (#1270). The Next.js arm
validated the gates, not delivery: the qa role's first-attempt emission was a sentence of
intent and nothing else on nine of eleven attempts there and five times on React — **new since
the 1.7.0 tree (first seen 2026-08-31; zero in 1.6.6's eight rolls), not introduced by this
pack, mechanism unread, and the top of 1.7.2 (#1268)**. Every other non-green is a
pre-existing recovery-path seam that a contentless emission reached for the first time: the
retest skipped when the failed result carries no `test_result` (#1269), a re-dispatched task's
passing rows never recorded (#1271), the refund path re-briefed from the empty emission with
prose counted as content (#1273); plus the fence-template placeholder copied literally (#1272).
One process deviation is recorded (record §3.3). Carried, not built: #1251, #1254, #1260,
#1087/#1112. It took six shakeout deploys to reach the counted set; the exit rule (a pair with
no new seam finding) was met on the sixth.

**The 1.7.1 line — Stack Seams** (`docs/plans/1-7-1-plan.md`). Owner's ruling on the
check-environment seam, 2026-09-01: **B** — typed checks execute in the producing role's
agent container, at emission and at repair, and each image provisions its toolchain as data.

### Changed — what the 1.7.1 shakeouts taught, written where it outlives the line
- Four deploys, each shakeout pair finding the next seam defect, three of them latent in
  the pack's own PRs: the tests had handed each seam its input and never entered where the
  cycle enters. `docs/TEST_QUALITY_STANDARD.md` gains anti-pattern 6a (a seam test that hands
  the seam its input) and a wiring-test row in the minimum coverage; the PR template's
  Evidence asks for the entry point exercised, the evaluation-seam table for a new or newly
  bound typed check, and what a removed thing produced and for whom; `CLAUDE.md` gains the
  typed-check binding rule (#1259), the mirror rule on removal (#1253 → #1255), and the
  shakeout loop's exit rule with the diagnostic and readout rules (#1256, #1261). The
  procedure around the driver — the loop, diagnostics, readouts, detached launches,
  re-attaching a dead driver, cancelling an orphaned run — is
  `docs/plans/verification-sets/README.md`, which the driver's docstring now points at.
### Fixed — the repair evaluates the failed task's criteria on the tree the verifier overlays (#1264)
- The React shakeout on `06408dfe` (`cyc_4ec4ad5e2ca1`) refused a correct route fix twice
  and was rejected: the dev repair of a qa failure evaluated the qa suite's criteria in its
  own container on a tree without the suite — the failed emission is not in the accepted
  workspace and the dev never emits it — so six rows were executed failures about a file
  the patch never touched, and #1259's backstop, keyed on the verifier's overlay (which
  carries the failed task's files), kept them. The repair envelope now carries the failed
  task's own emitted files (`failed_task_artifacts`) and the repair materialises them
  beneath the accepted workspace before its patch — the same tree the verifier overlays,
  which is what rule B promised — and the backstop is keyed on the repair's own artifact
  names. Replayed: the suite's criteria pass on the dev's patch once the suite is in the
  tree; with the overlay carrying the suite and the agent's absent-suite rows, the patch
  passes instead of being refused.

### Fixed — a file the patch never carries is not evidence against the patch (#1259)
- The Next.js shakeout on the final 1.7.1 deploy (`cyc_9c379355b5e8`, round 0) refused a
  correct route fix: the dev repair of a qa failure is judged against the qa task's
  suite-bound checks (`assertion_kinds_match`, `dom_anchor_queries`), the failed suite is
  not in the accepted workspace and the dev never emits it, so both environments returned
  `failed(file_not_found)` and the verifier read an executed failure — "an executed failure
  anywhere rejects". Before #1240/#1246 those criteria all skipped on a `.ts`/`.jsx` suite
  and the retest decided; with #1256 delivering the agent's rows, every dev patch of a qa
  failure on either stack took this path. A `file_not_found` on a file the patch does not
  carry is now `skipped / file_not_in_patch` in both environments; one on a file the patch
  names keeps its rejection power. Replayed: the refused patch → `no_executed_blocking_checks`
  (the retest decides); with the suite in the tree → `passed`. The refused fix's absence let
  the re-authored suite drop the case that found the defect — filed as #1260, 1.7.2.

### Fixed — a TS18xxx type diagnostic no longer turns `undefined_names` off for its file (#1261)
- `tsc_syntax_errors_in` read any code starting with `TS1` as syntax, so `TS18048` ("possibly
  undefined") and `TS18046` ("of type unknown") — type checking, the common shape of a real
  test file — made the check return `skipped / unsupported_stack_or_syntax`: five of nine
  accepted test files on the same shakeout were never checked for undefined names, and R6's
  readout counts failed rows, so a green roll cannot see it. Syntax codes are TS1000–TS1999
  and are classified by value.

### Fixed — rule B's rows reach the verifier (#1256)
- `_try_accept_patch` read `repair_typed_checks` off the FAILED task's result — a key the
  repair handler writes on its own outputs — and the correction protocol returned only the
  repair's files, so the rows a repair evaluated in its own container (#1229, shipped in
  #1238) never reached runtime-api's verifier in a live cycle: the 1.7.1 React shakeout
  `cyc_c6db3ffc1f4e` had the dev container report `rows=10 executed=10
  frontend_compiles:failed` on both repairs of the qa task's failure while runtime-api
  logged `agent_rows=0` and fell through to the retest. The protocol result now carries
  each repair step's rows in step order (a dev step and a qa step each evaluate in their
  own environment), the executor hands them to the verifier, and the verifier reads the
  sequence. Every `decided_by_agent` in the line's records before this was 0.

### Fixed — the handoff's required sections are a typed criterion, so a builder repair can be decided (#1255)
- The 1.7.1 React shakeout on the main-built deploy (`cyc_c6db3ffc1f4e`) rejected the
  builder's first handoff for two missing sections, the round-0 repair carried every one
  of them, and runtime-api discarded it — `unverifiable / no_typed_criteria` — then left
  the task failed under #1221. Once #1252 stripped the plan's handoff regexes, a builder
  task carried no typed criterion at all: the section rule lived only inside the builder
  handler's validation, and `container_packaging` is injected at the handler seam, so the
  verifier held nothing to run. `sections_present` is now bound at plan time onto the
  builder task that owns the handoff, with the build profile's sections as params (never
  authored, #1254's direction); the handler's validation and the evaluator read one rule
  (`capabilities.handoff_sections`, the keyword match the builder has always applied), so
  the emission seam, the repair's own evaluation and runtime-api's verifier agree. The
  verifier's `no_typed_criteria` verdict now carries the rows the repair executed — the
  builder had reported one and the log said `agent_rows=0`. Replayed on both stored
  documents: the first fails naming the two sections, the repair passes.

### Fixed — a plan-authored regex over the handoff's headings no longer fails the builder (#1252)
- The 1.7.1 React shakeout `cyc_8118588858a6` spent two of its three correction rounds on
  the word order of two headings: the plan authored `## .*(Backend|Server|API).*(Run|Start|
  Setup|Launch)` and the builder wrote `## How to Run the Backend (API Server)`, the
  convention its own template dictates. The document had every required section from its
  first version. The handoff's sections are the build profile's fact, already checked by
  name in any order; the planner's regex, phrased fresh each cycle, was brittle duplication
  of that check — the same morning's first shakeout passed only because its plan happened
  to phrase `## How to Run`. Dropped at dispatch with a named log line
  (`handoff_regex_stripped`), beside the inapplicable-check strip; the builder template no
  longer promises to apply it and the plan-authoring rules gain **no-regex-on-the-handoff**.
  Replayed: both shakeouts' stored plans — six and five handoff rows dropped, every other
  criterion untouched.

### Fixed — a qa-owned defect in a free-authored suite is routed to the qa role (#1130)
- **pytest's `-q --tb=short` text is its machine report.** The runner parses it into the
  same per-failure rows vitest's JSON reporter gives — file, title, messages, line — plus
  the exception class and the traceback frames, so a pytest failure now carries which
  tests failed (the #878 identities were vitest-only until here; the correction signature
  on a pytest suite is per-test from this release).
- **The suite's own-frame failures are a fact the runner states** (`suite_defects`): a
  `NameError` in the test module, or an argument-binding `TypeError` at a call into the
  harness — raised before any application code runs, so no app defect can produce them.
  A binding error into a callee the application defines, an `ImportError`, a `KeyError`
  on a response body and every assertion stay ambiguous and route as before.
- **The stack stamps ownership, the classifier routes on it, the router targets the
  file.** `failed_tests_pass_row` stamps each defect with `is_qa_test_path_for_stack`;
  a stamped row is an own-artifact signal beside #629/#988/#1153's; the repair target is
  the defective suite alone, not the task's other suites. Replayed: 1.6.5 roll 3's stored
  report routes to `qa.test_repair` targeting `backend/tests/test_runs.py` (three
  `TestClient.delete(json=…)` rows); 1.6.6 roll 6's report (the app raised at
  `backend/routes.py:24`) stays on the dev chain; a stored collection error and a
  rewritten assert are not defects. The log line carries `qa_owned_routed` for the set's
  R2 readout.
### Fixed — the repair is handed the dispatched envelope, so rule B's workspace reaches it (#1229 live gap)
- The 1.7.1 Next.js shakeout (`cyc_3ac86805439f`) reproduced the shape rule B was built
  to end: a dev repair evaluated its own patch in the dev container — four rows, two
  executed, none failed — and runtime-api still returned `unverifiable /
  no_executed_blocking_checks`. Read from the code, not inferred: the executor's own
  verification reads the accepted workspace from the **enriched** envelope, but handed
  the correction runner the **base** one, so `repair_forwarded_inputs` found no
  `acceptance_workspace_files`, the repair's build check skipped for want of a frontend
  tree, and the one local blocking criterion could not execute in either environment.
  The retest hand-off already passed the enriched envelope; the correction hand-off now
  does too. The unit tests of #1238 exercised an envelope that already carried the key;
  a runner-level test now pins the forwarding and an executor-level test pins which
  envelope is handed over.
- **Instrumented, so the next such diagnosis is a log line, not a code-path reading:**
  the agent-side `repair_typed_checks` line names every row with its status and skip
  reason; the executor's `patch_verification` line carries `agent_rows` and
  `agent_executed`.

### Changed — the qa repair is scoped to the failing cases, and routes on an undeclared anchor (#1123)
- **The repair brief names the cases that failed.** The `tests_pass` row carries the
  runner's structured failures as `failing_cases` (file, title, line, first message —
  bounded), and the qa repair renders them as an authoritative REPAIR SCOPE block through
  a new appendix asset: repair exactly these, keep the passing cases byte-for-byte. Before
  this the repair re-authored the whole file with no list (1.6.6 React roll 6: two failing
  cases of four). When vitest's JSON report was not written, its text is parsed for the
  same rows — the shape every stored report carries, so live and replay read one parser.
- **An assertion on an anchor no view declares is the suite's defect.** Read from the
  suite's own bytes (#668's `unknown_anchors`) and only then matched to the runner's
  failing case (`Unable to find an element by: [data-testid="…"]`), so the verdict alone
  never routes; the repair targets the suite that made the assertion. A declared anchor
  the view failed to render stays the dev chain's. Stated: no stored roll asserts an
  undeclared anchor — the 1.6.5 shakeout's four DOM failures all name declared anchors
  and stay the views' — so this signal has a synthetic exercise and a stored control, not
  a stored red.
- Readouts for the set: `correction_repair_brief` logs the case count a qa repair carries;
  `absent_anchor_routed` marks the routing.

### Added — the DOM anchor contract gets its enforcement layer (#668)
- **`dom_anchor_queries`**, a typed check the planner binds onto every bound qa.test
  frontend suite when the manifest declares view anchors, with the inventory as
  self-contained params: a suite that renders must query at least one declared anchor,
  and a suite that imports a contract view must query some anchor of that view — any of
  them, not the root, because seven of the nine accepted-roll suites that import a view
  never query its root container and every one queries some anchor of it (measured over
  the vault before landing). Each failure names the view and its anchors; a failed row is
  the suite's own defect. Banked beside the verdict: the anchors queried that no view
  declares (`unknown_anchors`, the qa-side signal #1123 routes on) and the count of
  text/role/label queries. Replayed: fay-14's suite (`cyc_42eed09efbec`) breaks both rules
  with 55 text queries and zero anchors; the accepted 1.6.6 React roll-6 suite passes.
- **The frozen client's call surface reaches the suite author** — the owner's 2026-07-31
  addition. The React stack derives one line per export of its frozen `frontend/src/api.js`
  (`apiFetch(path, options = {})`, `ApiError(code, message, status)`) from the template
  bytes; the planner threads them as `frozen_client_surface` beside the anchors, the qa
  authoring and repair prompts render them through a new appendix asset, and the repair
  and retest contracts carry the surface. Next.js declares none (its suites call route
  handlers directly).
- Not in this PR, stated: a check that a suite's mock of the client honours that surface.
  fay-14 stubbed `global.fetch` (legitimate beneath the client) and mocked no client
  export, so its stored suite cannot exercise such a check; 34 stored suites do mock
  `../api`, and that replay set is the next step, named on the issue.

### Added — additive-suite containment is a gate (#1022)
- **`additive_containment`**, a typed check the framework injects on every emitted JS/TS
  suite file (the harness's suite suffixes) on both stacks, at emission and on a repair's
  patch: two rules read off the suite's own bytes against the stack's declaration of what
  invokes the application (`AppInvocation`, #1126) — a fetch of a live server inside the
  in-process harness, and a suite that invokes nothing the stack counts as the application.
  Each failure names the rule and what the stack counts, in words, so the re-emission
  brief carries it; a failed row is the suite's own defect and routes to the qa re-author.
  #1052 shipped the same rules reporting-only; promoted on the evidence of the V7 corpus
  (C3, C4 and slot 3's first repair rejected; the slot-2 and slot-3 greens pass) and the
  accepted rolls' suites of the last two lines on both stacks (all pass). Python suites are contained by
  their own gates and the `.py` gap is declared.
- **A third injection scope, `suite`** — the check lands on the suite file only, never the
  source beside it whose extension it also parses, and carries the scaffold stack as a
  self-contained param (the seam's `stack` argument is the check vocabulary, which Next.js
  does not declare). The handler seam is now one table over the three scopes.
- **`AppInvocation.invocation_description`** — what a stack counts as invoking the
  application, in words, for the finding an author is handed back.

### Added — the emitted container's packaging gets its findings, reporting-only (#598)
- **`container_packaging`**, a typed check the framework injects on every emitted
  container recipe (a file named `Dockerfile`; recipe-scoped, since a recipe has no
  suffix for the extension predicate to see): three static findings over the recipe, the
  build context it copies from and the entry script it runs — `npm ci` with no lockfile
  reachable, a `COPY --from` of `dist-packages` off an official `python:*` image, and
  apt's nginx default site left in place under a `conf.d` server block. pf-38's three
  build/run failures behind an accepted verdict, as findings; pf-39 (identical seeds)
  reproduces two of them and the check tells the two recipes apart. It never builds or
  starts an image — `package_builds` is that criterion and stays declared unbuilt.
- **Reporting-only, by severity.** The spec's `blocking_default` is `warning`, and a new
  predicate `row_is_blocking_failure` is the one reading of "this row failed" for the
  verdict ledger, the correction signature and the failure category — an executed
  warning-row failure is banked on the task's evaluation artifact and never rejects a run,
  enters a chain's identity or opens a correction. Whether it becomes blocking, and whether
  the image is built in-cycle, are the owner's separate calls (plan §6).
- Over the vault before landing: 203 stored recipes, 135 with at least one finding —
  `npm ci` without a lockfile on 121, the nginx default site on 31, `dist-packages` on 2
  (pf-38 and one sibling); 68 clean. Reporting-only means those are readouts, not
  rejections.
### Added — cut steps 5 and 7 get their guards (#1151)
- **Step 7, the release package:** `scripts/dev/check_release_packages.py` checks that every
  semver tag has a captured, non-hollow package under `site/content/releases/<tag>/` — from
  `v1.6.2` on, a non-empty cycle list with at least one row actually captured (a verdict and a
  positive run count; a row of nulls is #1076's shape and fails by name). Runs in CI on every
  push and PR rather than on the tag push, because the package lands after the tag by
  procedure: main goes red the moment a tag is pushed without its package and green again when
  the capture lands. Passes on the current release's real package; fails on a synthetic
  hollow one.
- **Step 5, the SIP sweep:** a `release/*` PR must carry a `SIP sweep:` line in its body
  saying what was promoted or that nothing was and why; `check_pr_closure.sh` enforces it with
  the head ref the closure workflow now passes. The live tag-push exercise remains for the
  1.7.1 cut itself.
### Fixed — a bare `pip install squadops` works (#582)
- **`[project.dependencies]` was empty.** The dependency truth lived only in
  `requirements/*.txt`, so a package installed from its own metadata raised
  `ModuleNotFoundError: pydantic` at first import, and dependabot, pip-audit and any
  downstream `pip install` saw no tree at all. Core now mirrors `requirements/base.txt`'s
  floors plus the console script's own imports (`typer`, `rich`); `api` and `agent` extras
  mirror `requirements/api.txt` and `agent.txt` line for line. The `cli` and `pulse`
  extras, satisfied by core and referenced nowhere, are gone. A guard test holds every
  list to the real imports in both directions — each undeclared import and each declared
  package nothing imports fails CI — and to the requirements files they mirror.
- **The package ships its data.** Prompt fragments, request templates, cycle request
  profiles and manifest schemas are read through `importlib.resources`; a wheel carried
  none of them. `package-data` now includes them; the images were unaffected only because
  they install editable.
- **The console script no longer needs the API framework.** `squadops cycles …` imported
  `CycleCreateRequest` through the routes package, whose `__init__` imports every router
  and so FastAPI and python-multipart. The DTO module moved to `api/cycle_schemas.py`,
  beside `api/schemas.py`; a test imports the CLI with `fastapi` blocked.
- **Audit: `sqlalchemy` and `jinja2` were declared in `requirements/api.txt` and imported by
  nothing** (the ORM backend went in 1.3.0, #234; nothing ever rendered a template). Both
  leave `api.txt` and, with their sole-purpose transitives `greenlet` and `markupsafe`, the
  compiled `api.lock` — the entries pip-compile would drop, removed by hand rather than by
  a full `--upgrade` recompile, which is #1204's territory.
- **A `fresh-venv install` CI job** installs the package from a clean venv with no editable
  install, extras or test harness, then imports it, runs `squadops --help` and checks the
  shipped assets from outside the checkout.
- Found on the way, filed as **#1241**: `adapters/capabilities/aci_executor.py` imports
  `agents.tasks.models`, which does not exist, so `import adapters.capabilities` fails; the
  guard carries it as a documented exception keyed to the issue.

### Changed — what is stack-specific lives behind the stack seam (#1131)
- **Stack #1 has its own module.** The inline `fullstack_fastapi_react` expander (651 lines)
  moved from `scaffold.py` to `stack_fastapi_react.py`, registered through `ScaffoldStack`
  exactly as stack #2 is; the reference contract's frozen digests are unchanged, and every
  FastAPI+React manifest fixture expands byte-for-byte identically (3 manifests, 57 files).
  `base_type_name` — manifest vocabulary the block had carried — lives in the leaf
  `type_tokens.py`. The rationale was harvested first into SIP-0105 (#1149, 23 entries).
- **A structural guard**: no string literal in live code under `capabilities/handlers/` or
  `cycles/` names a stack's layout or toolchain unless the module is a `stack_*` module or
  the line is allowlisted with its reason; a second test fails when an entry stops firing.
  Run against `1b9b93a9` it fires on the `app/api/` literal that discarded a green React
  suite in the 1.6.5 set.
- **One suite-suffix vocabulary** (`JS_SUITE_SUFFIXES`, `AppInvocation.suite_suffixes`) read
  by the self-mocking detector, its inventory, the runner's uncollected-suite check and the
  qa handler; the runner's `.ts`-only copy had never named an ignored `*.test.jsx` on the
  React stack. **The fill brief's store paragraph is the stack's** (`store_brief_lines`):
  moving it found `model_surface_instructions` telling the Next.js developer that
  `backend/store.py` defines its stores — Next.js now declares none and loses a wrong
  instruction.

### Added — `undefined_names` reads `.ts`, `.tsx`, `.js` and `.jsx` (#939)
- The per-file unresolved-name check the Python half gets from pyflakes, on the four
  frontend extensions, from `tsc --noEmit` — run once per materialised tree, its
  `TS2304`/`TS2552` diagnostics filtered to the file. A TypeScript project is checked under
  its own `tsconfig.json`; a tree without one (the React `frontend/`) as an explicit file
  list with `--allowJs --checkJs`, which reports the class in plain JSX (measured).
- `typescript@5.5.3` is provisioned into the dev and qa images as data
  (`agents/instances/<role>/npm-global-packages.txt`, the Node analog of
  `system-packages.txt`), and CI installs the same globals from the same file so the roll
  replays execute there. Where no role declared it — runtime-api, until #1229 — the check
  skips as `missing_tooling` and says so.
- The four declared coverage gaps for the check are gone; the typed-check menu regenerated.
  Replay: the Reasoning line's roll-4 shell (`cyc_58d92ca2b407`, `created` undeclared at
  line 30) is rejected naming the name and the line; the gating roll's shell passes.

### Added — the assertion-kind gate for free-authored suites (#1153)
- **`assertion_kinds_match`**, the free-authored counterpart of #1094's fill kind gate:
  injected on bind-mode qa.test tasks per suite file with the manifest's declared field
  kinds as data (names declared with one kind only), it fails an assertion whose literal
  cannot be the declared kind — `body["removed"] == "Carol"` against `removed: boolean` —
  naming the field, the line and the kind, so the re-emission carries them. Python suites
  are read by AST; React suites by their `expect(…).toBe/toEqual` forms; comparisons to
  names, calls, `None` or negated matchers are out of scope by design. A failed row is the
  suite's own defect for locus routing, like #629's.
- 1.6.6 React roll 3 replayed: the stored suite is rejected at line 167 with `removed:
  boolean` named; the accepted rolls 1 and 5's suites pass under their own manifests.

### Changed — a repair is verified where its checks can run (#1229, rule B)
- **The repair evaluates the failed task's typed criteria on its own patched tree before
  returning** — in the agent container, where the stack's toolchain lives, through the same
  `_evaluate_typed_acceptance` the primaries use and against the same workspace (forwarded
  to the repair presence-keyed, as the retest already did). The rows ride the patch as
  `repair_typed_checks`, with the environment that executed them.
- **The executor's verification consumes them.** It still re-runs what it can here as a
  cross-check; for a criterion this environment cannot execute, the repair's executed row is
  the verdict. An executed failure anywhere rejects; an agent pass never overrides a failure
  that executed here; `no_executed_blocking_checks` fires only when neither environment
  executed a blocking criterion, and #1221's deadlock break stays as the backstop. Records
  say where each row ran (`executed_in`), and the verification names how many criteria
  the agent decided.
- Before this, runtime-api — which has no node — was the only judge, so a dev repair on
  the Next.js stack could never earn a verdict (`cyc_05abfc7c1f00`, three rounds of
  `unverifiable` on one route). And the framework-injected checks (`undefined_names`,
  `declared_imports`, `unterminated_source`) never ran on a repair at all there; they do
  in the agent. Replay: the cycle's first stored patch, under the skeleton it landed in,
  with npm absent here — unverifiable and deadlocked without the repair's rows, decided
  by them with.
- **The declaration has an environment axis.** `CheckSpec.required_tooling` names the
  executables an evaluator shells out to (`frontend_compiles` → npm, `undefined_names` →
  tsc); a role whose handlers evaluate typed checks provisions each as data or declares the
  gap in `DECLARED_TOOLING_GAPS` with its reason — the builder image, which emits no
  frontend source, is the first. A two-sided guard reads the provisioning files the images
  are built from and holds both sides; the typed-check menu renders the table.

### Changed — the SIP registry indexes every SIP, and its audit runs in CI (#1144)
- **`sips/registry.yaml` holds a row for every file under `sips/`**, numbered or not: an
  unnumbered proposal is `sip_number: null` keyed by its `sip_uid` — what `sips/README.md`
  always said a proposal carries, and what the registry omitted for 24 live drafts while
  calling itself the authoritative index (7 rows against 31 published). `cleanup_sip_registry.py
  --index-proposals` writes the rows and stamps the uid into the file; acceptance now updates
  that row in place instead of appending a duplicate; proposals sort after numbered SIPs.
- **The audit is a regression-gate test** (`test_sip_registry_audit.py`): zero critical, zero
  data-quality findings, every file indexed. It had been wired to nothing — no workflow, no
  test, no cut step — which is how 19 findings accumulated unreported.
- **The findings are fixed at their source**: nine frontmatter statuses that disagreed with
  the folder (four `proposed/` files claiming `accepted`, five `deprecated/` files claiming
  `implemented`); prose scraped into `created_at` by the legacy migration in nineteen files
  (the audit checked only the registry's copy, so the four #1144 named were fifteen more
  once the file's own field was read); one draft with no frontmatter at all. The timestamp
  rule accepts day precision (`2026-02-23`), which nine correct registry values had been
  reported against.

## [1.7.0] — 2026-09-01

**The Reasoning line opens.** Plan: `docs/plans/1-7-0-plan.md` (rev 3). Cut record:
`docs/plans/1-7-0-cut-record.md`.

Gated on a two-stack shakeout pair on frozen deploy `bbf42f8d`, **zero code drift between
the deploy and the tag**: Next.js+TS `cyc_2a88dabad94b` 15/15 and FastAPI+React
`cyc_cb49b16c2fa6` 15/15, both accepted, zero correction rounds, both boot audits PASS.

It took six rolls. Rolls 3–5 produced five rejections across four distinct causes, every one
a real defect the shakeouts surfaced — recorded in the cut record §3 because the plan's
calibration assumes a line's rolls mostly pass and this one did not.

### Changed — the LLM provider is required configuration (#1157, SIP-0106 Ruling 3)
- **`SQUADOPS__LLM__PROVIDER` is required and never defaulted.** Two adapters were in the
  tree while the factory defaulted `provider="ollama"`, the agent entrypoint never passed
  one and `LLMConfig` had no field — the vLLM adapter was unreachable by any configuration
  since it landed. Now `LLMConfig.provider` and `create_llm_provider(provider, …)` have no
  default; a missing value fails at config load the way an unknown one fails in the
  factory. Every deploy surface writes the value: the eight SquadOps service blocks in
  `docker-compose.yml`, `.env.example` (uncommented), the test fixtures. The switch to
  another provider is one PR changing that value (SIP-0106 §5).
- **Both composition roots go through the factory**: the runtime-api no longer constructs
  `OllamaAdapter` directly (the LLM half of #301), and the cycle-create model preflight asks
  the port for `MODEL_LISTING` instead of `isinstance(OllamaAdapter)` — on any other
  provider it was silently unverifiable.
- The mis-nested `SQUADOPS__LLM__USE__LOCAL` example and the `use_local` field it never
  reached are gone.

### Added — the Atlas adapter (#1159, SIP-0106 P4)
- **`adapters/llm/atlas.py`**, selected by `SQUADOPS__LLM__PROVIDER=atlas`: its own file,
  not a subclass of the vLLM adapter (SIP-0106 §3.5a), because the dialect diverges where
  it matters — every item measured on the Spark on 2026-08-28. A bearer token is mandatory
  once the server is bound off localhost (`SQUADOPS__LLM__API_KEY`, a `secret://` ref the
  loader resolves; a 401 names that setting rather than reporting a network failure); the
  engine's own `response_token/s` is reported instead of a wall-clock derivation;
  `reasoning_tokens` are counted separately (`thinking_tokens: True`); the port's level
  maps onto Atlas's `reasoning_effort` ladder verbatim except `high → xhigh`, which the
  served Qwen3.8 template requires; streamed `reasoning_content` deltas never reach the
  text. Registered as the conformance suite's third case, with the measured shapes.
- `ChatMessage` / `LLMResponse` gain `reasoning_tokens` (None when not reported, never
  zero); `Qwen/Qwen3.8-27B-FP8` joins the model registry with the window the A/B recipe
  serves — 64K, raised from the first recipe's 32K because that left the prompt guard a
  24,576-token budget and 5.9% of the arm's real prompts run longer (#1160 §1.4).

### Added — reasoning is a level on the port (#927)
- **The port carries `reasoning: none | low | medium | high`**, never a provider's
  switch. Ollama maps `none → think:false` and any graded level → `think:true`; vLLM
  maps by the dial the model spec declares (`chat_template_kwargs.enable_thinking`
  for a toggle model, `reasoning_effort` for an effort model, nothing for a model
  with no channel). `LLMCapability.REASONING_CONTROL` declares whether a level
  reaches the wire, and the conformance suite asserts the declaration against the
  request bodies for every adapter. No level sent ⇒ the wire is byte-identical to
  what it was before this change.
- **Every capability declares how much reasoning its output wants**
  (`capabilities/reasoning_policy.py`): a transcription — filling scaffold slots,
  a repair verdict, a stored report — is `none`; an argument — the manifest, the
  analyses, the plan — is `high`. #924 measured the difference on the deployed qa
  fill brief: 5,727 completion tokens with the channel on, 413 with it off, the same
  eight fences. No default: an undeclared capability raises, and a test over the
  handler registry makes the gap a CI failure.
- **Resolution is the chain every other knob uses**: the declaration →
  `config_overrides.reasoning` (a new allowed key, value validated at the profile
  boundary) → the model's dial (`ModelSpec.reasoning_control`, required on every
  registry entry; qwen3.x `toggle`, qwen2.5/llama3 `none` — a model with no channel
  gets no level, since Ollama rejects `think` for it).
- **`GenerationRecord.reasoning`** carries the sent level to LangFuse, so "how
  much did this call think" is read per generation rather than inferred from a
  token count.

## [1.6.6] — 2026-08-28

**The React-arm patch line.** Six fixes built from the 1.6.5 FastAPI+React rejections — the
nullable-field emission, the harness cleanup, the passing retest stored, a stack-aware
self-mocking check, a refused patch not counted as a round, and one request-body resolver — and
its evidence is the second two-stack pre-registered set, sized six where the fixes came from and
two where they were not supposed to reach.

### The evidence

Two counting sets on frozen deploy `e14a6ad4` —
`docs/plans/1-6-6-verification-set-record.md`, pre-registered before roll 1 (PR #1142, merged as
`873f4e50`; §2 completed by #1143 as `2448f5d1`, the HEAD pin) and unchanged throughout,
launched only from `main`, executed under delegation. **Eight counted rolls, no voids, no
resets; every pre-registered prediction held wherever a roll exercised it; the early stop never
fired. Zero code drift between the measured deploy and the tag.**

- **FastAPI+React: 4 of 6 (95% CI 30–90%)** against the 1.6.5 baseline of 2 of 6 — texture, no
  significance claimed at N=6. Two greens clean, **two by repair, none by re-dispatch.** The
  nullable-field fix was exercised on the three rolls whose manifest wrote `default: null` and
  held on all three (five of six such rolls opened with a 500 in 1.6.5); no report failed
  "Found multiple elements"; the refused-patch rule fired on two rolls and no run ended after
  zero applied repairs; the passing retest's report was what the task stored, twice. Both
  rejections are the same class and not a pack item: a free-authored qa suite asserting
  something the contract never said, a correct dev repair rejected by it, no route to the qa
  file (#1153 filed, #1130 and #1123 evidenced) — roll 6's application passed every contract
  probe.
- **Next.js+TS: 2 of 2** — zero correction rounds, fills first on every emission, no cap hit;
  the pack did not reach the stack it was not supposed to reach.

### 1.6.6 line — the React arm's round-0 defects (plan: `docs/plans/1-6-6-plan.md`)

- **A — an optional entity field freezes nullable** (#1125). A manifest field declared
  `required: false, default: null` froze as `distance: str = None` — a non-nullable annotation
  with a `None` default — because the declared null set `has_default` and the nullable branch
  only fired when no default key existed; the request shape was correctly `str | None`, so the
  route forwarded the request's `None` into the entity and pydantic answered 500 on POST /runs.
  Five of the six FastAPI+React rolls in the previous set opened with that failure; the three
  manifests that omitted the key were clean. The rule now: a declared null default and an
  optional field with no default both freeze `X | None = None`; a non-null default keeps
  `X = default`. Python emitter only — the TS emitter renders `distance?: string` and is
  untouched; every pinned fixture (the Next.js reference scaffold, the stack-#1 contract
  reference, the context goldens) is byte-identical.
- **B — the frozen React test harness unmounts between tests** (#1127). `test-setup.js`
  registers `afterEach(cleanup)`: under vitest's default `globals:false` Testing Library never
  auto-registers it, so any suite that renders in more than one test failed "Found multiple
  elements" unless the author added the line — the one suite that did was green. Moves the
  stack-#1 contract reference (v10 → v11, `reference_defect` per the M0 taxonomy: a harness
  that can only reject a working app, never pass a broken one, so the 1.4 figure carries no
  qualification) and the three context goldens' `frozen_surface_index` line for that file.
- **F — the passing retest is what the qa task stores** (#1111). An accepted patch re-stored
  the failed result's artifacts overlaid with the repair, so the failed run's `test_report.md`
  and typed-check evaluation landed under the task id seconds *after* the retest banked its
  passing report under its own — and on FastAPI+React roll 1 the next analysis read the
  failure and sent a repair at a file the loop had already fixed. Evidence artifacts in the
  re-store are now replaced by the passing retest's same-named artifact or dropped; work
  product is untouched and the retest's own suite files stay under the retest id.
- **C — "invokes the application" is the stack's own definition** (#1126). The
  self-mocking detector defined it as an `app/api/` import — the Next.js in-process model —
  inside a shared module, and failed a green FastAPI+React suite that rendered the real `App`
  with `fetch` stubbed while passing the one that `vi.mock`ed the app's own API client. Each
  `ScaffoldStack` now declares an `AppInvocation` (the import that proves the app is invoked,
  the mock that replaces the subject, the mock that replaces the network seam) in a leaf
  module; the detector only applies it, resolved through `app_invocation_for` beside
  `check_stack_for`. On React a rendered component or `App` invokes the app and a `fetch`
  stub or `api.js` mock under it is legitimate; mocking a view or `App` module is mocking
  the subject. An unregistered stack is judged not at all and its row is banked with an
  empty inspected inventory, never as clean. The discarded roll-1 suite is the replay test.
- **D — a refused repair patch is not a correction round** (#1129). When patch
  verification refused a repair nothing was applied and no retest ran, but the failed task
  re-ran against the unrepaired tree, its signature repeated by construction, and the
  progress-aware terminal read that as "the repair did not help" — two FastAPI+React rolls
  ended `plan_defect` after zero applied repairs, one of them holding the correct fix. A
  refused round now clears chain adjacency the way an infra round does (the attempt cap
  still bounds a repair that keeps being refused); the executor's refusal entry and the
  runner's reading of it share one marker. `endpoint_defined` resolves `APIRouter(prefix=…)`
  so a prefixed router serves the declared paths instead of failing a literal-path check,
  and the repair brief (v6) says to keep the router construction, decorators and handler
  names as they are — a rewrite is refused before it is tested.
- **E — an endpoint's request body has one resolver** (#1128). Manifest validation accepts
  a `request:` that names a declared shape *or an entity*; the contract generator resolved
  probe bodies only through `request_shapes`, so an entity-typed request shipped `json: {}`
  expecting 201 then 409 from a route whose payload class required `name` — unsatisfiable by
  construction, and the loop rightly called it `plan_defect`. `InterfaceManifest.request_body_fields`
  now answers for both (a shape's `required`; an entity's required, non-generated,
  undefaulted fields) and every probe-body site reads it. The route emitter no longer takes
  the entity class itself as the payload — its generated `id` is required, so it could never
  accept that body — but a synthesized `{Entity}Body` model shaped by the same resolver,
  with `NonBlankStr` required fields so the blank-input probe applies as it does to a
  declared shape. Pinned reference output (declared shapes throughout) is byte-identical.

## [1.6.5] — 2026-08-27

**The qa-emission patch line, measured on two stacks.** The pack (A–E) makes a truncated qa
emission rarer and cheaper on the Next.js verification scaffold; #772 gives the success-status
default one home; #1120 stops a qa-side failure from emptying the dev repair target; and the
verification-set driver is promoted with its parameters as data. Its evidence is the first
**two-stack** pre-registered set.

### The evidence

Two counting sets on frozen deploy `7ebdb00e` —
`docs/plans/1-6-5-verification-set-record.md`, pre-registered before roll 1 (PR #1124, merged
as `fea4b5d6`) and unchanged throughout, executed overnight under delegation. **Twelve counted
rolls, no voids, no resets, every pre-registered prediction held on both sets; the early stop
never fired. Zero code drift between the measured deploy and the tag.**

- **Next.js+TS: 6 of 6 functional (95% CI 61.0–100%), zero correction rounds, zero cap hits
  (0 of 7 qa primaries against 3 of 8 under the old cap; max 9,148 of 12,288), fills first on
  7 of 7 emissions, every criterion credited on every roll.** Q1/Q2/Q4 — items C and D live —
  were not exercised, which is not passed.
- **FastAPI+React: 2 of 6 (95% CI 9.7–70.0%) — the stack's first authored-mode baseline, no bar.**
  Both greens **by repair**, none by re-dispatch. #1120 held 6 of 6. One scaffold defect sits
  under five of the six rolls' round 0 (#1125: `default: null` freezes a non-nullable field);
  two rolls ended after a **refused** repair patch counted as a round (#1129); roll 1's green
  re-dispatch was discarded by a Next.js-shaped check (#1126) after a harness gap (#1127); roll 3's
  contract was unsatisfiable by construction (#1128) and its qa-owned test defect was never
  routed (#1130). Filed with #1131 (the structural cause, 1.7); the fixes are the 1.6.6 plan.

### 1.6.5 line — the qa emission under the completion cap (plan: `docs/plans/1-6-5-plan.md`)

- **A — fills first** (#998 ask 2, ordering half). The qa fill-mode brief (appendix v4) states
  the emission order: every fill block, then any additive file. A cut at the completion cap now
  lands on the additive file — which #1082 detects and the self-eval re-emits — never on a fill.
  Roll 6 of the previous verification set (`docs/plans/1-6-4-verification-set-record.md`) lost all eight fills to an additive file written first.
- **B — the suite runs on what the task stores** (#1109). `qa.test` derived its suite-execution
  set before the self-eval loop, so a self-eval re-emission that fixed a blocking typed check was
  stored but never run; roll 8 failed on a truncated file whose replacement was already in hand,
  and a correction round was spent rediscovering it. The set is now derived from the artifacts at
  the moment of the run.
- **C — the self-eval merges fills** (#947). Under fill mode the self-eval prompt carries a
  fill-mode addendum naming the slots still unfilled (from the merge record), and its fills fold
  into the primary emission per slot — a missing or rejected slot takes the followup fill, an
  already-filled slot keeps its fill and the re-emission is recorded — then pass through the
  same merge gate (#1087 phantom tables, #1094 element kinds). Replayed on roll 6's banked
  self-eval fills: 8/8 merged where the handler had discarded all eight.
- **E — a qa-only completion budget** (#998 ask 2, budget half). `full-38`'s `eve` entry carries
  `config_overrides: {max_completion_tokens: 12288}`; four of ten qa primary emissions in that
  set sat at or within 3% of the 8,192 cap. The registry clamp (the V38 pin) and the dev
  budget are untouched. Changes `resolved_config_hash`; measured by prediction Q5.
- **#772 — the success-status default has one home.** The contract deriver asserted 201 for an
  undeclared collection POST while the stack #1 skeleton omitted `status_code=` and FastAPI
  answered 200 — an unwinnable contract, gate-mitigated since 08-10 and never fixed. The rule
  (`capabilities/success_status.py`: declared wins, else collection POST 201 / child POST 200,
  else HTTP's 200) had seven homes — three deriver sites, the skeleton, the framing mirror, the
  scaffold gate's allowed set, the Next.js route stub; every one now calls the seam, the
  decorator pins the derived status too, and a structural test fails if a copy returns.
  Reference fixtures unchanged (they declare their statuses).
- **#1120 — a qa-side failure no longer empties the dev repair target.** The analyzer half of
  #1015-A let the failed task's *own* artifact (a free-authored frontend suite the analyzer
  honestly implicated) act as a narrowing site: the language-wide surface was withheld, the #884
  veto removed the qa-owned file from the dev-role target, and every round was dispatched with
  nothing to produce and refunded — found on the first stack #1 cycle since 08-09
  (`cyc_3cde35fa5204`). Own artifacts ride the target but never narrow it; the package-scoped
  surface applies as it did before the analyzer half shipped.
- **D — an own-artifact qa repair can reach a fill** (#970, with #969's brief). Under fill mode
  the shells are merge products, never in `expected_artifacts`, so the own-artifact repair aimed
  at the plan's declared file and a failing fill was structurally unreachable. Now: the target is
  the failing slot's shell, read from the scaffold evidence's fill-layer observations; the repair
  authors under the **same** fill-mode brief as `qa.test` (one composition seam,
  `fill_mode_brief`, plus a repair addendum naming the failed slots with the runner's reason);
  it emits fill blocks, and the handler recovers every other slot's fill from the task's current
  shells, folds the repair's fills in, passes the same merge gate (#1087, #1094) and emits the
  merged shell at the shell path, so the patch overlay supersedes the failed one and the retest
  runs it. Round-trip pinned: recovering the fills from a merged shell and re-merging reproduces
  it byte for byte. Measured by prediction Q4.
- **Tooling — the verification-set driver is promoted** (`scripts/dev/verification_set_driver.py`).
  The scratchpad copies that drove sixteen counted rolls carried the stack, the deploy pins and
  the gate constant as code constants and were hand-edited per set; the promoted driver reads
  every fixed parameter from a set-config YAML (`docs/plans/verification-sets/`, the
  pre-registration's §1 as data), derives the stack from the request profile plus overrides,
  dispatches the P0 seeded-tree check per stack (an unregistered stack is refused, not passed),
  and reads the runtime log window with an explicit UTC zone — the `docker logs --since` defect
  the previous set's record logged against the instrument.

## [1.6.4] — 2026-08-26

**The self-consistency patch line.** Every fix in this line is one shape: **the framework derived
the same declared fact twice and the two renderings disagreed.** The frozen model against the
response floor (#1096); the store's table handles against what a correct application writes
(#1087); the boot audit against the suite (#1079); the ledger's identity against per-file criteria
(#1021); a qa fill against the declared element kind (#1094); the repair target against the file
the diagnosis named (#1015). All three of 1.6.3's rejections were the first of these, and the
repair rounds that failed to land them were the last.

### The evidence

A pre-registered eight-roll set on frozen deploy `5a697dfa` —
`docs/plans/1-6-4-verification-set-record.md`, registered before roll 1 (`39f6abc0`) and unchanged
throughout, executed overnight under delegation. **No voids, no resets.** Six gates decided by
`system:no_open_questions`, two by the pre-registered constant; zero manual intervention on every
roll.

- **8 of 8 functional — 100%, 95% CI [63.1%, 100%]**, against 1.6.3's 5 of 8 on the same project,
  squad, request profile, overrides and config hash. The intervals overlap; per the inherited §1.3
  this is **not a significance claim** on the rate.
- **14 of 14 criteria credited on every roll.** Every 1.6.3 roll had read 8/14–13/15 (#1021).
- **Zero framing re-rolls**; eighteen consecutive cycles have framed on the first attempt.
- **Every prediction the pack made about its own mechanisms held on every roll that exercised
  it**: P0 (seeded tree agrees with the floor) 8/8, coverage 8/8, P2 (audit judges the floor) 8/8,
  P4 (empty emission carries a signature) 1/1. **P1, P3 and P5 were not exercised** — the loss
  modes they were built against did not occur — and unexercised is not passed.

**Mechanism versus luck (record §1.1).** The frozen-tree, ledger and probe fixes are mechanism:
their effect was read on the seeded files before the squad ran, on every roll, and could not have
gone the other way. **The correction loop is not.** Two rolls entered it and **neither was repaired
by it**: roll 6 recovered because the executor re-dispatched the whole `qa.test` task and the second
attempt fit under the completion cap; roll 8 because the self-eval had already fixed the file
before the loop ran. Two safety nets held, two for two, at N=2. The cause behind both is
systematic — **three of eight qa primary emissions hit the 8,192-token completion cap** with ~17k-token
prompts — and this line did not touch it. Had either net failed, the set is 6/8.

### Fixed

- **#1096** — the `nextjs_ts` expander typed every entity-typed field as `string`, so the frozen
  `lib/models.ts` contradicted the response floor on every roll that declared `list[Participant]`
  — the exact case behind all three 1.6.3 reds. Declared entity and shape names now pass through.
  Read on the seeded tree at N=1 on every roll: four rolls declared `list[Participant]` and were
  given `Participant[]`.
- **#1087** — the frozen store exported a table handle for every declared entity, including
  embedded shapes and response projections no correct application writes. `root_persisted_entities()`
  derives which entities are stored as rows of their own; `TABLES` and the harness consume it; a
  fill naming a table the store does not export is rejected at the fill gate with the real tables
  named. Stack #1's per-entity dicts are the same shape and remain a follow-up.
- **#1079** (producer half; closes the pair) — success probes derive `json_has` from the shell's own
  response-shape derivation, so **contract probes now verify response bodies** and the boot audit
  judges them with the shared judge. Five probes with `json_has` on every roll.
- **#1021** — the final-state ledger keyed a result on `(check_id, subject)`, so a develop subtask
  that compiled three files recorded three results under one identity and the last superseded the
  rest: credited nowhere, failed nowhere. The identity now includes the criterion. In both
  directions — a *failed* compile can no longer be hidden by the next file's passing one.
- **#1015 part A** — the repair target was the entire application in 18 of 18 rounds of 1.6.3's
  reds. The contract now carries endpoint ownership as data on `nextjs_ts`, an in-suite probe
  failure indicts its owning slot, the language-wide fallback is withheld when a site is known, and
  the analyzer's `implicated_files` are verified against the failed inputs before use (#968 slice).
  **Unexercised live**: neither correction this set was a dev repair.
- **#1094** — a qa fill contradicting the element kind the floor pins is rejected at the fill gate,
  with the declared kind and the fix named; roll 5 of 1.6.3 had discarded a correct repair on
  exactly this. Replayed over all 72 banked fill slots of the 1.6.3 set: only roll 5's two fills
  flag. **Unexercised live.**
- **#998** (detection) — an empty emission says which kind of nothing it was: `cap_exhausted`,
  `empty` or `unextractable`, from the token facts the call already reports, with the remedy named
  per kind. The generic repair path had attached no marker at all for an empty response — the
  source of 1.6.3 roll 5's zero-byte repairs. Exercised on roll 8's repair (1/1) and two in-task
  develop emissions.
- **#1089** — the framework version is single-sourced from `pyproject.toml`; installed metadata is
  read only when no source tree is present. The CLI had reported 1.4.0 on a 1.6.3 tree.
- **1.6.3 record corrected** (§6, PR #1095): its two "false rejections" were not. All three rejected
  applications failed the frozen response floor at every round; #1087 was a second failure in two.
  The 1.6.3 CHANGELOG section, release package and GitHub Release carry the correction.

### Known and named, not fixed

- **The qa completion cap** — three of eight qa primary emissions at 8,192 tokens with 16.7–17k-token
  prompts, recovered by fallback each time. #998's ask 2 (fills first, a budget, or the prompt
  shape) now has its data. This is 1.6.5's headline (`docs/plans/1-6-5-plan.md`).
- **`qa.test` self-eval versus suite ordering** (roll 8) — a self-eval re-emission that fixes a
  blocking typed check is stored as the task's artifact, but the suite has already run against the
  broken file; the loop then pays a correction round to rediscover the fix. Raised in the record
  (§5.1), not yet filed.
- **#947, #969, #970 observed live** in roll 6: the self-eval's re-emitted fills are discarded; an
  own-artifact qa repair cannot reach fills. Recovery came from the executor's re-dispatch.
- **The root-table rule's single-object edge** — shakeout 1 and roll 8 declared a single-object
  response entity and the store gave it a table; nothing asserted on it.
- **Instrumentation** — whether the aimed-retry prompt renders the #998 signature is unobservable
  from stored state (LangFuse's 10,000-character input cap; the executor's retry log does not echo
  the marker).
- **#1099** — sixteen integration tests fail identically on every run of main and nothing runs them
  in CI (#242). 1.7.

### Scope of the evidence

Same scope as 1.6.3: `full-38` (qwen3.8:27b) with `build_profile=nextjs_ts` and
`dev_capability=nextjs_ts` on `group_run`. `full` (qwen3.6) remains the canonical squad.

**Code drift between the tagged tree and the validated deploy: zero.** Main after `5a697dfa` is the
pre-registration, the record and this release commit — documents only.

**Pinned fixtures moved, deliberately and once** (owner-cleared 2026-08-25): `GENERATOR_VERSION`
7 → 8; reference contract v10 (`contract_v10_json_has_1079.yaml`, classified `ambiguity_removal`)
beside v9; the reference scaffold manifest's `expanded_tree_hash`. Stack #1's contract v10 is
byte-identical (ownership is presence-keyed).

**No SIP promotions.** This line's fixes are issue-driven. SIP-0104 stays `accepted`: 1.6.4 extends
its fill gate and moves its generator, but its §9 extraction of proven semantic patterns and stack
#1 parity for #1087 remain open.

## [1.6.3] — 2026-08-25

**The measurement patch line.** 1.6.2 merged roughly twenty fixes and none of them had been
measured. This release ships three fixes and, for the first time, a **rate**.

### The evidence

A pre-registered eight-roll set on a frozen deploy — `docs/plans/1-6-3-repeatability-set-record.md`,
registered before roll 1 and unchanged throughout. **No voids, no resets.** Every gate was decided
by `system:no_open_questions`, so zero manual intervention is literally true rather than
true-by-ruling.

- **5 of 8 functional — 62.5%, 95% CI [30.6%, 86.3%]** (verdict *and* boot audit *and* zero
  intervention). The interval is wide and was pre-registered as such: this establishes a baseline,
  it does not claim an improvement it cannot detect at N=8.
- **8 of 8 delivered applications booted** and answered their declared status codes.
- **Zero framing re-rolls across all eight**, and ten consecutive cycles have now framed on the
  first attempt — against **three** framing runs for the pre-1.6.2 green roll. That is 1.6.2's
  success-status single-sourcing (#1067/#1070A), measured rather than asserted.

**The finding that outranks the rate — corrected 2026-08-25 (record §6):** the cut-time reading
was that two of the three failures were the framework wrongly rejecting a working application
(#1087). The stored per-round test reports say otherwise: all three rejected applications failed
the frozen response floor of the join probe at every round, and the phantom-table assertion was a
second failure in two of them, never the only one. The loss mode is the repair round not acting on
a correct round-0 diagnosis — wrong file emitted, nothing emitted, or a correct repair discarded by
a contract-violating fill (#1094). #1087 stands as a defect; its yield on this set was zero rolls.

### Fixed

- **#971** — a failed task's emission is banked for triage instead of discarded. Before this, the
  one artifact guaranteed absent was the one that *caused* the failure. Triage-only, with three
  independent exclusions so known-bad bytes can never reach a workspace or the deliverable. The
  set banked 44/48/11/48/11 failed emissions on the rolls that needed them, and roll 1's root
  cause was traced by reading artifacts that would not previously have existed.
- **#1082** — an emission that stopped mid-construct is caught at the task that wrote it, rather
  than surfacing later as the consumer's test failure. Validated against all 4,513 scannable
  source artifacts in the banked corpus: 8 flags, every one a genuine truncation, zero false
  positives. Two false positives found *during* that validation drove real fixes (JSX punctuation
  read as a regex opener; parens counted inside JSX text) rather than a tuned threshold.
- **#1079** (parity half) — the boot-audit oracle and the in-cycle probe runner judge a contract
  with the same code. The oracle had re-implemented the expectation block and carried two of the
  three kinds, making the more trusted of two judges the more permissive one.
- **#1076** — the release package captures cycle evidence instead of reporting that it did.

### Known and named, not fixed

- **#1087** — the frozen store exports a table handle for every declared entity, including
  embedded shapes and response projections no correct application writes. Two of this set's three
  rejections. Fixing it moves the generator hash, so it is a deliberate 1.6.4 scaffold change.
- **#1079** (producer half) — `json_has` still has no producer, so **contract probes do not verify
  response bodies**. The boot audit certifies that an app boots and answers with the right status
  codes, not that it answers correctly. Roll 5 is the demonstration: rejected for a real missing
  field, audit passed.
- **#1021** — `criteria_unevidenced` never settled across eight rolls on one frozen deploy (1–5
  `vc-compiles-*` dropped per roll). Marked confounded before the set opened; the set is now the
  largest same-configuration sample the question has.
- **#1089** — the single-sourced framework version reads stale editable-install metadata. Found
  during this cut.

### Scope of the evidence

The set ran `full-38` (qwen3.8:27b) with `build_profile=nextjs_ts` and `dev_capability=nextjs_ts`
on `group_run`. `full` (qwen3.6) remains the canonical squad and the meaning of every historical
record; this set says nothing about it. Nothing in eight rolls was truncated, so #1082 demonstrated
only that it does not reject healthy work — its catching behaviour rests on the corpus sweep.

**Code drift between the tagged tree and the validated deploy: zero.** The freeze held from roll 1
to the tag.

## [1.6.2] — 2026-08-24

The information-flow patch line. Every fix here is one shape: **a fact the system
already holds, not reaching the agent judged against it** — and the release is the
first in the 1.6 line validated by a green roll with an independent boot audit.

**Cut evidence.** `cyc_79eebcb82205` / `run_9c879ff5458e`: verdict `accepted`, zero
failed checks, 5/5 contract probes verified — and the delivered application
independently **installs, builds, boots, answers every contract probe over real HTTP,
and its UI reaches every path it requests**. The verdict and the oracle agree, which is
the standard SIP-0096 exists to hold and the thing 1.6.2 could not previously show.

**Telling an agent what it is judged against:**
- #1029 — the frozen shell spine pins the success body's declared floor: required fields
  present, declared collection element kinds honoured. A floor, not a schema — every
  exclusion is a false-positive source, and the pin was replayed against banked green
  trees before it gated anything.
- #1042 — the declared success status reaches the developer by derivation. It previously
  survived only as a TODO comment inside the fill body the fill replaces.
- #1060 — the repair receives **every** manifest surface the initial author does. Three
  were missing; two of them (error contract, model surface) had renderers that had been
  producing empty output since they were written.
- #1002 — the detector's inspected-file inventory reaches the record, so a clean verdict
  is distinguishable from a detector that never saw the file.
- #1015 (B/C) — the repair is told to change the minimum, and can see "attempt N of M".

**The success status stops being authored three times** (#1067, #1070 part A). The status
existed in seven places, three of them independently authored — manifest, plan prose,
handler code — while `scaffold_contract` already derives it from endpoint shape. Five
incidents in three weeks took four fixes before anyone counted the recurrence.
- #1067 — a declared status contradicting the derived default must carry a `decisions[]`
  entry naming the endpoint **and** stating the status. Silence becomes the safe default:
  the rule decides, and there is nothing to disagree with.
- #1070 part A — the plan stops restating statuses. The authoring rule had *instructed*
  the copy ("an enforced non-200 status must be STATED"), because prose was once the only
  channel to the implementer; #1042 and #1063 replaced it. `cyc_79eebcb82205` was rejected
  twice, on two differently-named endpoints, for two documents disagreeing about an integer
  neither needed to decide.

**Correction-loop integrity:**
- #1053 — an emission containing nothing is not an attempt. A prior roll spent two of
  three rounds on zero-byte files while holding a correct, stable diagnosis; the refund
  is bounded so a producer that never emits still terminates.
- #761 — the `tests_pass` signature stops collapsing where the runner emits no machine
  report, so A4 can tell REPEAT from SHIFTED on pytest.
- #1030 — `framing_max_rerolls` defaults to 2; #522's free re-roll was dead code.
- #880 — `runs retry` after a failed run, broken by construction.

**Evidence integrity:**
- #1021 — a contract criterion with no result row stops being a silent fourth state;
  `criteria_unevidenced` separates "never ran" from "ran and failed". Reporting from
  production on the cut roll.
- #1022 / #1055 — containment findings for additive suites and for insert-as-update in
  route handlers. **Banked, deliberately not enforced**: #1049 is this line's own
  demonstration of what a rejection gate costs when its premise is never checked
  against real traffic.
- #980 follow-up — the dropped additive suite is recorded, not just the weakened fills.

**Gates and scaffold:**
- #1049 — the framing omission check reads both channels. #1042 made its stated premise
  ("the implementer will default to 200") false, and it was costing one to two re-rolls
  per cycle, dead-ending correct framings.
- #1055 — the frozen store gains `update(table, row)`. Its whole write surface was
  `insert`, which is `push`, so persisting a change had no correct form; two independent
  authorings on two models both stored duplicates instead.
- #972 — the regression gate no longer exits 0 when ruff is absent.
- The blueprint falsification gate stops depending on xdist's work distribution — it
  passed at 4 workers and failed at 20 on the same commit, so its verdict tracked the
  machine.

**Not exercised by the cut evidence, stated plainly.** The green roll ran on `98eb805e`.
Three changes merged after it launched and ride this tag without that roll having tested
them: #1064 (the store `update` seam — additive, a new export, no existing behaviour
altered) and **#1067 / #1070 part A, both authoring-facing behaviour changes**. They are
the right fixes and they are green in CI, but the boot-audit evidence above does not cover
them, and the first roll of 1.6.3 is what will.

**Known and named, not fixed:** #1021's underlying mechanism (why those two compile
criteria produce no row), #1054 (a repair routed to qa while the lead named dev task
types — 3.6 only, never fired on a 3.8 roll), #1070 part B (the manifest's own
`success_status` field remains authorable where the rule decides it — blocked on the
reference-manifest question).

## [1.6.1] — 2026-08-22

The correction-loop and framing-information patch line — six fixes, every one earned by the
V38 window's banked evidence, each validated live before the cut.

**Correction-loop integrity:**
- #1017 — a failed retest's `test_report.md` persists (evidence only; workspace files never
  stored, protecting the rejected-candidate exclusion). Four reports banked on validation
  night; every triage instant.
- #1014 — emission-side ownership veto: a foreign-role repair cannot land the failed task's
  own artifacts (the #884 completion; fired live on its first shakedown, killing exactly the
  slot-6 incident class).
- #1011 — the registry completion clamp rides the base chat path; observed binding at
  exactly 8,192 on two live repairs.

**Framing information:**
- #1013 — manifest↔plan consistency + completeness gate at plan validation, with the
  per-stack `skeleton_pins_success_status` fact at the S1 seam and the rule taught in the
  authoring-rules asset (v4). Caught a real contradiction on the first live framing it saw.
- #795 — error-envelope authority settled: nextjs unified on `message` (generator v5),
  root-contradicting `error_contract.shape` declarations rejected at M2, taught in the
  manifest authoring rules (v2).
- #913 — error envelope pinned in the frozen shell spine (generator v6); sandbox-proven
  against banked artifacts: no false rejection on a green app, exactly the pinned shells
  fail on a mutated envelope.

**Cut evidence:** red confirmation shakedown (correction paths exercised organically) +
full green roll on the integrated deploy (`cyc_3095fe4bdb83`: accepted 23/23, boot-audit
PASS, three honest qa-side repairs on the one deliberately deferred class). Filed at the
cut: #1029, #1030, #1031.

## [1.6.0] — 2026-08-21

In-flight **1.6 — the Authorship release**. The rung above 1.4: from *filling* a given
interface design to **authoring the design from the PRD**. Lane M is SIP-0103
(Squad-Authored Manifest, accepted 2026-08-07); Lane S is Generalized Build Capability,
whose Stack Blueprint SIP is deliberately held until a second real stack exists.

Landed so far, gates before author: the queue-front fixes (#762 bind-mode preflight,
#766 Langfuse prompt linkage, #770 SIP promotion), then the M-ladder — M0a contract
derivation pinned to the deployed reference pair (#777), M0b derive-at-seed when a cycle
seeds a manifest but no contract (#779), M3 winnability gate (#781), M2 schema gate and
the `decisions[]` judgment record (#783), M6 authoring failure taxonomy (#785), and **M1
the authoring stage itself (#791)** — a dedicated `development.author_manifest` framing
step that revises against the gates, replacing the ungated proposer-side emission it
relocates, and **#796** — the fix V4 roll 1 exposed: an authored manifest now derives and
pins its contract mid-framing, so the plan authors bind to the design their own squad just
wrote instead of inventing paths, and every contract-gated net engages. M4 (the human
manifest gate, narrowed to question-gated review — #807: the gate stops only when the
design declares an unresolved decision, and the question itself is what the operator is
shown; a design that asks nothing records a distinguishable system approval and proceeds) and **M5 authoring provenance (#803)** —
a system-owned block recording mode, cycle, task, attempt count and the *classified* reason
for each revision, excluded from the manifest's canonical projection so recording how a
design was written can never move the hash its contract binds.
**#811** closes the revision loop: a design question the gate asks can now be *answered* —
`RETURNED_FOR_REVISION` re-executes framing with the notes and the prior manifest as
authoring context, bounded by `manifest_max_attempts`, instead of stopping the sequence for a
manual retry run. It **restores the prefix the note does not invalidate** via SIP-0101's
checkpoint translation — enabled by framing task ids becoming deterministic in the same
change — and re-runs from the technical design, so the design answers the note rather than
describing an interface the revised manifest no longer has.
**#812** makes a gate decision say who made it. `decided_by` was a hardcoded `"system"` with
a TODO beside it, so all 140 human approvals in the project's history carried the word that
means *no human was involved* — in the same namespace the machine paths use. It now composes
`{actor}:{principal}` from the request identity, and an agent can declare itself
(`--as-agent`) since a token cannot tell.
**B1 (#809)** closes the one item whose omission would have been permanent: rejections are
now classified at the moment they happen — plan-validation by producing validator, authoring
by M6 class — so the pre-memory recurrence baseline Cross-Cycle Memory will be measured
against is capturable. Read by nothing in 1.6, deliberately.
**Track S opens with S1**: the five per-stack facts — expander, fill slots, QA namespace,
harness boundary, check-stack vocabulary — collapse from four module-level dicts plus one
inline answer into a single `ScaffoldStack` registration. Pure refactor; the reference
manifest and contract hashes are unmoved. It removes a silent-omission trap: `fill_slot_paths`
guarded on whether a stack was *registered* and then returned FastAPI's slot map to whoever
asked, so a second stack would have inherited `backend/routes.py` with nothing objecting.
Plan: `docs/plans/1-6-0-authorship-plan.md`.

Closed out 2026-08-21 at the cut. Later stages beyond the narrative above: Stage 2g
rewrote the Stack Blueprint Contract against main and it was **accepted 2026-08-17 with
its unbuilt parts named (SIP-0105)**; SIP-0104's deterministic verification scaffolding
carried both measurement windows. **Release gate MET**: the pre-registered V7
authored-mode FAY window closed **amended 4/6 functional** (dual record 3/6 pre-registered
instrument / 4/6 corrected, #1004/#1005, both always reported), zero manual interventions;
the V38 model-comparison window (qwen3.8:27b) re-exercised the full authored path at
**4/6, roughly half the wall-clock**, and its §6 synthesis records the failure-class
shift toward framing-rooted contract violations. **Cut basis:** zero code drift between
the window-validated frozen deploy `f7a5e0a2` and main (docs only); full regression 7,615
passed; Guard 1a/1b green. SIP-0103 promoted to implemented at the cut. Post-window
queue deferred to 1.6.1+: #1011, #1012 (byte-verified reproducer banked), #1013, #1014,
#1015, compile-credit bookkeeping.

## [1.5.0] — 2026-08-07

**Finish the Promises, Extract the Proven** — the odd-minor stabilization release.
Feature-free by rule and verified as such at the cut: no new contract fields, manifest
fields, request-profile capabilities, or squad-facing handler/workflow surfaces, and
**contract v9 / manifest v4 byte-stable line-wide**. 34 PRs, one per issue, across three
gates. Plan: `docs/plans/1-5-0-stabilization-plan.md`.

### Added — verification integrity, finished
- **SIP-0096 implemented**, not merely promoted. Gate waivers as additive schema plus CLI
  `--waive/--waiver-reason`, where a waived check is recorded and disclosed but the
  verdict itself is never rewritten (#682, migration 1030); wrap-up consumes the
  `CycleOutcome` seam and **clamps** over-claiming closeout prose to the evidence it cites
  (#683); inert-cycle detection derived on read — a squad that stops producing evidence is
  detected rather than read as passing (#684). The promotion PR also caught its own
  premise delta: the audit's fourth normative item (a SKIP-only pulse is zero evidence,
  not a pass) had been dropped from the plan and was implemented rather than waved through.
- **qa joins the typed-acceptance seam (#670)** — authored checks *and* framework
  injections now reach both authoring surfaces, closing the gap shk-3 found where
  `undefined_names` stopped at the qa boundary.
- **SIP-0101 Cycle Replay Harness, minimum slice** — maintainer-only replay from a
  recorded execution boundary, rails before mechanism (#735–#737, migration 1020).

### Added — correction evidence and termination
- **#687** captures the application's real traceback from the probe runner's spool delta;
  **#431** makes emission accounting explicit at four producer seams so extraction loss is
  *named* rather than silently truncated. Together: the correction loop's long-standing
  diagnosis blindness.
- **#435** progress-aware correction termination — a moving chain is never cut short, a
  repeating one never burns the budget.
- **#629** a test suite whose assertions contradict the frozen contract is a blocking
  failure; the prose half ships advisory by construction.

### Changed — the structural quarantine
- **#663** the executor's context assembly becomes a declared `ContextAssemblyContract`
  per task type, replacing five tables and three branches — landed in three golden-first
  slices, 19 goldens captured *before* each refactor and byte-identical through.
- **#331** the 1,887-line planning handler splits into a package by authoring stage; a
  pure move, AST-verified 20/20 top-level names, every pre-split test passing unmodified.
- **#730 + #504** every typed check declares its own governance metadata in one registry
  with required, no-default fields — a new check cannot be added without declaring who
  owns its failures and whether it replays — plus the blocking `fill_slot_signature` check
  and a generated menu pinned by drift tests.
- **#481** stranded-cycle detection as a fourth startup sweep, read-only, emitting the
  exact recovery command. Its first live boot surfaced two genuinely stranded cycles that
  had been invisible for weeks.
- **#734** every acceptance verdict names the workspace revision it measured.
- **#506** transport owns the full task lifecycle, fixing retry attempts that never
  re-entered RUNNING; **#724** ~20 config reads swept onto `resolved_config`; **#452** the
  last live-path prompt prose moved into managed assets with byte-equivalence pinned.

### Verified as a line
Two green confirmation shakedowns on integrated deploys — the Gate-2 exit
(`cyc_ea0b82cfbd17`, accepted, 17/17, zero corrections) and the cut shakedown
(`cyc_b07183b3cf5c`, accepted, 36/36 checks, 15/15 contract criteria, zero corrections,
zero machinery defects) — plus a live replay demonstration, a waiver end-to-end probe, and
a replay zero-diff over the stored green corpus.

### Filed forward
#761, #762, #668's suite half, #707, `package_builds` (declared-unbuilt with its trigger
recorded in the registry), SIP-0102 migration steps 3–7, SIP-0092's M3, and the #557
post-retest governance review (SIP drafted) → v1.6+.

## [1.4.4] — 2026-08-05

**No False Verdicts** (verification integrity). Every verdict is earned: greens are
enforced, reds are explained, budgets are honored. Seven premise-verified fixes, one PR
each — **#427** terminal failure reason persisted on the run row and surfaced by
`runs show` (migration 1010); **#426** builder offer and gate net both key off configured
`build_profile` via the new single-source `Cycle.resolved_config()`; **#715** a qa task
whose declared artifacts can never satisfy required `tests_pass` is rejected at authoring,
on both gate seams; **#423** an authored check the evaluator cannot run is an evidence gap
and never `passed: true`; **#424** plan-authoring collapse is a gate rejection, never a
silent static-step fallback; **#511** the time budget gates every dispatch lane including
correction chains; **#571** semantic-memory recall prefilters in-query with a valid cosine
metric.

Verified as a line on an integrated overnight deploy: in-container validator replays
against stored artifacts, a designed-failure probe budget-killed at the first boundary,
and confirmation shakedown **shk-5 green** — verdict accepted, zero corrections, the new
nets silent on a well-formed roll.

## [1.4.3] — 2026-08-04

**Lifecycle Hygiene** — a cycle can neither strand the next one nor fail silently. Seven
hash-stable fixes, five planned plus two found *by the deploy window itself*: **#373+#529**
focus-lease reaper across cancel routes, executor finalize, and startup sweep; **#561**
activity self-heal; **#498** interpreter resolution (bare `python` resolves to
`sys.executable`, strictly after the safelist gate); **#572** queue capability honesty;
**#573** a redaction char-class overrun that swallowed adjacent log fields; **#710**
stranded-mode sweep; **#712** owner-checked lease release.

**Found by the window, not the tests:** #710 — pre-deploy capture showed six agents in
`cycle` mode holding zero leases, so focus arbitration had been silently inert for 64
cycles over two weeks. #712 — a cancelled run's late finalize would have stripped the
*relaunched* run's focus, unreachable before this patch only because #529's leak was an
accidental guard.

Confirmation **shk-4 green**; 9/9 leases released, zero residue, no restart.

## [1.4.2] — 2026-08-04

**Correction Aim + Authoring Prevention** — the correction chain aims true, and known
authoring classes can't be authored. Every fix traces to shk-2's diagnosed loss chain,
where a one-line defect survived two correction attempts: **#688** repair targeting now
leads with the owning fill slot (failed probe → endpoint → contract's endpoint→slot map);
**#691** scaffold-frozen paths excluded from interface-drift detection; **#689**
`undefined_names` (pyflakes F821) framework-injected at emission acceptance on `.py` fill
slots — the call-time NameError class every prior gate missed; **#686** plan-shape rules
rendered into the four authoring prompts.

**Corrected premise, recorded:** #691's filing blamed an unauthorized dev write;
provenance showed the artifacts were scaffold-seeded and hash-identical to the contract's
frozen entries. The real defect was drift detection reporting the scaffold's own probe as
producer drift — a permanent false positive on every bind-mode cycle that corrects. The
issue was rewritten before it was built.

Confirmation **shk-3 green**, zero corrections; #686 confirmed at framing in its strongest
form (a compliant plan on the first roll, where shk-1 needed a rejection plus a re-roll).

## [1.4.1] — 2026-08-03

**Hardening Patch** — the five hash-stable fixes filed as known-open at the 1.4.0 cut, one
PR per issue: **#672** runtime_activities reaper (startup + finalize sweeps through the
abort choke point); **#671** module-existence validation at the gate; **#673** the first
plan-wide cross-task rule, rejecting two tasks that claim the same expected artifact;
**#667** repair-envelope testid threading, with the surface re-derived from the manifest at
repair-input construction; **#669** framing re-rolls revise instead of re-dicing, turning
`framing_max_rerolls` into a revision budget.

Contract v9 / manifest v4 unchanged (hash-stable by construction). #668/#670 deliberately
held for the next window. Plan: `docs/plans/1-4-1-hardening-patch-plan.md`.

Confirmation shakedowns unscored by pre-declaration: **shk-1 green** — framing authored a
real dual claim, #673 auto-rejected it (a live true positive), #669 threaded the rejection
into a surgically revised re-roll, and implementation cleared all 14 criteria with zero
corrections. **shk-2** fired #667's trigger live, then surfaced a *pre-existing*
correction-chain loss mode diagnosed to root cause and filed as #687/#688/#689.

## [1.4.0] — 2026-07-31

**The Verified Canonical App Build** (133 merges since 1.3.1) — first dual-lane-headline
feature release. Lane M's golden-path stack (scaffold + verification contracts +
frozen-file enforcement) plus Lane S's Ephemeral Application Sandbox 1.4 floor.

**Exit evidence, pre-registered:** Functional App Yield window 3 — **6/6 functional
(100%), 5/6 fully green, five consecutive greens**, unfiltered, on frozen deploy
`9522ef4d`, in **seeded-manifest (bind) mode**; the bar was ≥4/6. The cut gate's original
condition ("≥3 consecutive golden-benchmark runs, squad-authored-manifest mode") was
superseded by owner decision 2026-07-28 and executed at the cut.

**What this honestly demonstrates:** given a PRD **and a fully specified interface
manifest**, the squad implements, verifies, and delivers a working app. What remains
unmeasured — by the original gate's own correct reasoning — is squad-authored-manifest
mode; that rung moved to v1.6 as a headline. The claim is *a specified contract, not
PRD-to-app*.

Entries are grouped by arc rather than listed per-PR; the volume
here is dominated by the correction/repair loop, which had to converge before any of the
scaffold work could be measured at all. Bare `#NNN` references in this section are **pull
requests**; the issues they close are named in the PR bodies.

### Added — the golden-path scaffold stack (Lane M)
- **SIP-0099 Contract-First Build Scaffolding** — an interface manifest expands to a
  deterministic walking skeleton, and dev tasks *fill declared slots* instead of
  authoring structure. Phase-0.5 spike (#428 hand-written group_run manifest, #429
  `fullstack_fastapi_react` expander proving the empty skeleton builds and boots) then
  phases 99.1–99.3 (#482 expander canonicalization + skeleton CI gate, #486 manifest in
  framing, #487 executor materialization + fill-only develop).
- **SIP-0098 Verification Contracts** — acceptance criteria now come from a contract the
  cycle is *bound* to, not authored per-plan. Proposed #475, accepted with implementation
  plans #477; phases 98.1–98.4 (#478 contract schema, #483 expander emission +
  emission-time gates, #488 orchestration binding — "bind, don't author", #489 behavioral
  probe runner + coverage accounting); 98.5 migration slices (#491 live probe emission +
  PRD v0.4 split, #493 `contract_gate emit` mode for operator seeding).
- **SIP-0100 Scaffolded Test Harness and Frozen-File Enforcement** — frozen scaffold
  files are restored when a producer rewrites them, and unauthorized slot emissions are
  dropped. Prototype #538, accepted #539 with plan #540; phases 0–4 (#541 characterization,
  #542 harness contract, #544 authorization spine + live frozen-ownership enforcement,
  #547 evidence + QA write-scope, #548 contract-compliance circuit breaker, #549/#550
  deterministic replay, path/atomicity matrix, no-regression).
- **SIP-0101 Cycle Replay Harness** — proposed #594, revised #595, accepted with a
  Phase-1 plan #596. Implementation deliberately held until the 98.5 baseline closes.
- **`function_defined` acceptance check (#533)** — a style-immune "this file defines N
  functions matching a prefix", replacing regex-on-source criteria that failed on
  formatting rather than behavior.

### Added — verification evidence integrity (SIP-0096, Phases 1–3)
- **Phase 1 (#369):** the integrity core — pure aggregation, evidence families, and the
  `blocked_unverified` verdict. Cycle-level `request_profile` provenance (#367).
- **Phase 2:** task-result verification normalized into the ledger with honest-red guards
  (#378); final-state resolution for re-verified checks (#386).
- **Phase 3:** `CycleOutcome` roll-up pure core (#412), per-run `RunVerificationSummary`
  persistence (#416), derive-on-read `CycleOutcome` + cycle-detail surface (#418).
- **Check governance:** canonical framework-check registry rejecting unknown
  `required_checks` ids (#396); required-check tooling parity at preflight + a `doctor`
  verification category (#398); `required_files` enforced at run completion (#390) and
  recorded as a `CheckResult` (#402, corrected builder seam #405); fullstack
  `frontend_build` as evidence (#408).
- **Honest verdicts:** a non-succeeded run never reads `accepted` on zero evidence
  (#409); cycle outcome reconciles per-check evidence across runs (#446); typed
  acceptance reaches the builder seam with wire-shape criteria coercion (#421).

### Fixed — correction and repair convergence
- **Repairs are verified behaviorally, not structurally.** Re-run the failed check on a
  patch (#385); accept behaviorally-verified patches instead of re-rolling repaired tasks
  (#413); re-execute repaired `qa.test` suites before acceptance (#461); reject patches
  whose intra-package imports can't resolve (#592).
- **Repair targeting** — a correct diagnosis is useless if the repair edits the wrong
  file. Retarget onto the drifted source rather than the failing check's tests (#532);
  target the union of drift files and the failing artifact (#534); dependency-scoped
  targeting so no-drift `qa.test` failures reach the source under test (#536); the drift
  branch reaches the fill-slot source (#554); repair artifacts re-homed onto expected
  paths before overlay (#517).
- **Repair context** — the recurring root cause was the system holding an authoritative
  fact and never putting it in front of the agent that needed it. The dev repair gets the
  same fill-only constraint as develop (#555); `resolved_config` threading + frozen
  enforcement on the repair path (#562); deterministic interface-drift diagnosis feeds the
  repair (#527); contract expectations, emission integrity and candidate-free workspaces
  (#564); error-contract block, exit-4 locus, initial-QA expectations (#585); the initial
  dev prompt carries the scaffold contract it was filling (#589); repairs are told the real
  model names instead of guessing them (#604).
- **Workspace correctness:** the correction workspace is re-resolved from live stored
  artifacts each attempt, so the loop can see its own progress (#535).
- **Policy and routing:** `continue` cannot discard executed-failed required checks (#449);
  locus-keyed QA repair routing + emission recovery with aimed retry (#569); cancel reaches
  the dispatch boundary so repairs stop on a cancelled run (#587); four shakedown fixes
  raising roll-success odds (#505).
- **Removed** the unconsumed `qa.validate_repair` step (#558) — its verdict was never read.

### Fixed — the scaffold's own contract
- Success status is declared in the manifest so the skeleton can satisfy its own probe
  (#600), and is included in the content hash (#601).
- The scaffold-owned status code is held inside fill slots (#602); the router takes no
  prefix — stated in the stub and enforced on emission (#608).
- The in-memory store the manifest already declares is emitted rather than left for the
  planner to invent (#606).
- The seeded scaffold reaches `qa.test` and `builder.assemble` (#445).

### Fixed — acceptance checks and emission parsing
- `import_present` matches relative imports (#437) and dotless specs (#442); the backend
  import check imports package members by qualified name (#471); the delivered backend is
  verified to import, not just its tests (#393).
- `regex_match` criteria restricted to document artifacts — the style-lottery guard
  (#468); AST checks skip non-Python files instead of erroring (#607).
- A missing command binary skips instead of erroring (#463); failed suites disclose
  exit-code meaning (#514); the coverage denominator comes from the bound contract rather
  than dispatched checks (#513); behavioral rows are stamped with their contract criterion
  ids (#519); unbound criteria attach to the tail `qa.test` at dispatch (#516).
- Package dirs stay off the test runner's `PYTHONPATH` (#455); the runner refuses
  non-pytest suites precisely, and the QA fragment gained a discovery contract (#518).
- Fenced-parser hardening: nested fences (#432), path-prefix on the first body line (#490),
  path-labelled headers and unterminated-at-EOF fences (#528).
- Probe readiness accepts any HTTP response rather than only 200 on `/health` (#521);
  create-probes expect 201, resolving a contract that contradicted the PRD it verifies
  (#523); typed sample values for probes (#526).

### Fixed — plan authoring and framing
- A system plan-validation rejection re-rolls framing instead of killing the cycle (#525);
  pre-gate plan rejection records a system gate decision instead of dying silently (#476);
  the inter-workload gate stops the sequence on `returned_for_revision` (#467).
- Plan substitution preserves the workload-invariant tail (#440); invariant tasks run in
  canonical order, assemble before `qa.test` (#459); warning/info-severity criteria
  violations are tolerated rather than rejecting the plan (#530).
- Command-safelist lint at the authoring boundary + manifest retry runway (#425);
  style-dependent regex criteria forbidden in guidance (#438); the bind-criteria proposer
  leaves `criteria_refs` empty for contract-owned files (#537); the strategy proposer
  supplies `guidance_id`, unblocking multi-role framing (#485); `qa.test` prompt content
  routed through the fragment system (#450); test-isolation doctrine in the QA fragment
  (#460).
- Bind mode requires a framing-emitted interface manifest (#495) and seeds the canonical
  one (#497).
- Deterministic fill-slot binding at plan authoring landed (#552) and was **reverted**
  (#553) to keep the measurement baseline free of an unvalidated confound.

### Fixed — runtime and ops
- Agent identity is never fabricated (#387); the agent secret is provisioned on deploy and
  fails honestly when absent (#391); runtime-api application logging reaches stdout (#492);
  `init: true` on agent containers reaps subprocess zombies (#543).
- `runs retry` resolves `workload_type` positionally instead of defaulting to `None`
  (#479); forwarding overrides are rebuilt from durable state on mid-sequence entry (#480).
- group_run manifest path param renamed `{id}` → `{run_id}` (#565); anchored hash
  replacement in `regen_fragment_manifest.py` (#453).

### Removed
- Vestigial analysis skills and their dead JSON parsing (#400).
- The dead SIP-0.8.8 skill handler layer, end to end (#403).
- Warmboot operational artifacts, with the era's lessons distilled for the book (#406).

### Docs & SIP lifecycle
- **Proposed:** Contract-First Build Scaffolding (#383), Verification Contracts (#475),
  Cycle Replay Harness (#594), LLM Emission Contracts (#570), fine-grained issue
  enumeration (#384), process lexicon (#599).
- **Accepted:** SIP-0098 + SIP-0099 with both implementation plans (#477), SIP-0100
  (#539, plan #540), SIP-0101 (#596).
- Night triage runbook (#609); RuntimeActivity lifecycle requirements (#546); enum-shadow
  architecture guardrail failing CI on status string-literal comparisons (#382); idea and
  vision drafts tracked under `docs/ideas` (#366); CLI cheatsheet corrections (#499).

## [1.3.1] — 2026-07-08

Hardening patch on the 1.3.0 stabilization line — the post-1.3.0 batch surfaced by
the 2026-07-04 independent health assessment, reassigned to the Macbook lane while
Spark was offline. All fixes; no feature SIPs (patches land on either lane anytime,
independent of the even/odd feature parity — #281). Every runtime-affecting change
was live-validated on the deployed stack before merge.

### Security
- **Agent-status writes moved off the unauthenticated `/health` lane (#326).**
  `POST/PUT /health/agents/status` were writable by any anonymous network client
  (the auth middleware allowlists the whole `/health` prefix). They now live at
  `POST/PUT /api/v1/agents/status` behind the `agents:write` scope; `/health/*`
  keeps only GET probes. The middleware allowlist is now **method-scoped**
  (GET/HEAD), so a future write route under `/health` fails closed instead of
  riding the no-auth lane. Agents authenticate their heartbeats via a new
  `squadops-agent` service identity (client credentials, `agent` realm role ⇒
  `agents:write` only); a half-configured identity raises at startup rather than
  silently sending anonymous heartbeats.

### Fixed
- **Concurrent same-agent cycles no longer bypass FocusLease arbitration (#288).**
  `RuntimeCoordinator.request_transition` short-circuited every same-mode request
  to `idempotent_skip` before arbitration, so a second cycle recruiting an
  already-recruited agent free-rode the first run's lease and lost the agent when
  the first finalized. A same-mode request from a *different* lease owner now
  rejects with `focus_lease_conflict` (admission defers the run); a same-owner
  replay still skips.
- **QA agent image now has Node.js so the frontend build check runs (#306).** The
  `qa.test` frontend build check (#290) and vitest shelled out to `npm`/`npx` in an
  image with no Node — every frontend check silently skipped, so a non-building
  frontend shipped green. Node ships in the qa image only (the sole Node consumer),
  declared via a config-driven per-role `system-packages.txt` (the apt analog of the
  existing per-role `requirements.txt` — no role name hardcoded in the Dockerfile).

### Added
- **Broker-hygiene check in `squadops doctor` (#328).** A new `broker` category
  flags queues on the retired pre-SIP-0094 `cycle_results_*` naming scheme and any
  queue holding messages with no consumer (an undrained backlog). Reads queue stats
  via `rabbitmqctl` inside the container (resolved from the compose service name, no
  credentials); an unqueryable broker warns rather than fails. The orphaned
  `cycle_results_*` queues left by the SIP-0094 migration (one with 48 undrained
  messages) were swept.

### Docs & SIP lifecycle
- Filed the **Externalized Build Sandbox** proposal (`sips/proposed/`) — the
  principled long-term home for build/test execution (a `BuildSandboxPort` so agents
  carry no toolchain), with #306 as its interim. Stays `proposed`.

## [1.3.0] — 2026-07-08

First **stabilization release** on the even/odd minor cadence (#281): odd minors are
feature-free by rule, and the big risky structural refactors quarantined out of the
feature releases are the *product*. Spark was offline for this cycle, so the entire
core scope landed from the Macbook lane. Every structural change below was
live-validated on the deployed stack before merge.

### Changed
- **SIP-0097 Dispatched Flow Executor decomposition (#186, #295).** The 3,358-line /
  53-method executor god-object decomposed to 1,805 lines across six sliced PRs
  (#341, #344, #347–#350), extracting five plain injected collaborators: pure hoists,
  **`RunLedger` + `RunCompletion`** (append-only run evidence + terminal-outcome
  mapping — the executor now carries **zero per-run mutable state**, and
  `RunCompletion.finalize(ledger, …)` is the seam SIP-0096 §6.4 wires into),
  **`CorrectionRunner`**, **`PulseBoundaryRunner`**, and **`TaskDispatcher`** (the
  interim dispatch callables were replaced by the real collaborator per AC#9). Slice
  6 carried the arc's one behavior addition (#295): the plan-review gate validates
  the run's materialized implementation plan against the squad profile *before*
  pausing — completing SIP-0095's materialized-plan half. SIP-0097 accepted (PR #340)
  and **promoted to implemented** within this release.
- **`cycle_tasks.py` split into the `capabilities/handlers/cycle/` package (#152).**
  The 3,276-line handler monolith is now per-handler modules behind a compat shim
  (PR #339), preceded by hoisting its copy-pasted helpers into `_CycleTaskHandler`
  (#332, PR #338). Shim retirement rides the importer migration filed in #339.
- **Agent comms migrated from queue polling to a persistent push consumer (#323,
  PR #354).** The entrypoint's 1s open/close `consume()` poll is gone; agents hold
  one long-lived `subscribe()` consumer (delivery-time pickup, `prefetch_count=1`,
  ack semantics unchanged). Removes the consumer-count flapping, up-to-1s dispatch
  latency, and the `aio_pika` "closing" INFO flood that was 99.7% of retained agent
  logs — which also closed #329 (the interim log-demotion mitigation) as obsolete.
- **Dead sqlalchemy `DbRuntime` backend removed (#234, PR #356).** Audit found zero
  production callers (its factory was only ever constructed by its own tests, and
  the one production breadcrumb referenced a method that never existed).
  `src/squadops/ports/` now contains no vendor types in any contract; the `postgres`
  extra and sqlalchemy test pin are dropped. Every active persistence path is asyncpg.

### Fixed
- **Prompt-pack drift broke `merge_plan` fleet-wide (#327, PR #351).** Agents resolve
  prompts from the LangFuse registry, which was seeded once and never re-synced —
  SIP-0093's templates were missing at runtime though the files shipped in the image.
  Deploys now re-sync prompts to LangFuse (production label) as a pipeline step; the
  manifest loader hard-fails on hash mismatch (was warn-and-continue); the regen tool
  maintains the whole-manifest hash; CI guards manifest integrity. Design-debt
  follow-ups filed: #352 (registry runtime guard), #353 (build-time fingerprint).
- **`runs resume` insta-failed since 1.1.1 (#342, PR #343).** The resume route
  pre-flipped the run to RUNNING and the executor then re-issued an illegal
  RUNNING→RUNNING transition — every resume died in ~2s. Found by SIP-0097 slice-2
  live validation; pause→resume→complete now verified live end-to-end (closed #258).
- **Test suite is color-env-proof (#345, PR #346).** Shells exporting `FORCE_COLOR`
  broke CLI output assertions (rich token-splits digits under forced color); all
  assertions now ANSI-strip first.

### Added
- **CI docs-drift guards (#336, PR #357).** Version markers across
  CLAUDE.md/README/ROADMAP must equal `pyproject.toml` (this release's bump is the
  first it enforces), accepted-SIP `Targets:` lines must respect even/odd parity,
  and planning-doc references must resolve — lifecycle-aware, with the historical
  residue frozen in an explicit allowlist.

### Docs & SIP lifecycle
- **SIP-0096 Verification Evidence Integrity accepted** (PR #337, rev 2) — the 1.4
  headline alongside SIP-0091; execution plan in `docs/plans/1-4-evidence-arc-plan.md`.
- **SIP-0095 promoted to implemented** (PR #324); SIP-0091's stale `Targets: v1.3`
  remapped to v1.4 per the parity rule (#335).
- **Docs hygiene pass (#335, PR #357):** ROADMAP stats/tables reconciled (they were
  frozen at 1.0.6), Forward Cadence section added (1.3 → 1.4 → 1.6 → 2.0 pillar map),
  referenced-but-untracked drafts committed (Edge Deployment Profile, Experiment
  Queue), and a registry entry pointing at a never-committed file removed.
- **Drafts filed** (proposed, not accepted): Agent Comms Delivery Guarantees
  (PR #355 — Campaign 1.6 gate candidate), Campaign SIP revision + two-lane/evidence
  plans (PR #325).

### Deferred / follow-ups
- **#288** (same-mode lease bypass — a named Campaign 1.6 gate) slipped this release;
  pulled forward into the 1.4 window as hardening.
- **#331** (`planning_tasks.py` split) and **#333** (entrypoint config-masking
  fallbacks) → 1.5 stabilization backlog.
- SIP-0097 post-arc open questions (residual-method review / optional seventh
  collaborator; `RunOrchestrator` rename + #168 sweep) are standalone follow-ups.

## [1.2.0] — 2026-07-04

First **feature release** on the even/odd minor cadence (#281): even minors carry
features, gated by headline feature SIPs. 1.2.0 is led by three — the SIP-0089
runtime-arc completion, the SIP-0090 Agent Embodiment Substrate (Phase 1), and the
SIP-0095 Cycle Create Preflight — riding a hardening base (#158, #231). Two lanes
fed it: features from the Macbook lane, hardening + supporting decisions from Spark.

### Added
- **SIP-0090 Agent Embodiment Substrate — Phase 1 (core model).** The internal
  substrate for embodied agents: an `Embodiment` lifecycle state machine
  (`unattached→attaching→attached→desynced→reconnecting→detached`) with an explicit
  transition allow-list and a single-active-embodiment-per-agent invariant (enforced
  both in code and by a Postgres partial unique index); resource budget primitives
  (attention/compute/action consumables + a concurrency capacity gauge, with
  non-silent exhaustion made type-unrepresentable); an `EmbodimentStatePort` with a
  Postgres adapter; and an `EmbodimentCoordinator` that validates transitions and
  emits canonical events. No adapter yet — Discord/browser embodiments are later
  phases (#312, #317).
- **SIP-0095 Cycle Create Preflight.** A create-time fail-fast gate: a cycle is
  rejected (HTTP 422 `PREFLIGHT_REJECTED`) when the squad can't satisfy the requested
  workloads' required roles, or names a model definitively not pulled (exact
  canonical-tag match, no family inference). An unreachable LLM backend
  warns-and-allows rather than blocking on missing evidence; warnings surface on the
  create response and in the CLI. `squadops doctor` gained model-availability parity
  via the same shared decision (#298, #309, #311, #315, #321).
- **SIP-0089 runtime-arc completion.** Cycle recruitment now routes through the
  RuntimeCoordinator with FocusLease arbitration (a lease conflict is a deferral, not
  a failure) (#233), and coordinator transitions commit lease + activity + mode in a
  single `RuntimeTransaction` unit of work with live-validated rollback (#244).
- **Validated-fullstack request-profile** — instrumentation + builder + stack for
  end-to-end framework validation (#279).

### Changed
- **Health signal consolidated to a single source of truth (#231).** `runtime_status`
  is now the canonical health signal across every read surface (API single + list
  routes, CLI, both console plugins); it is always-populated (the heartbeat ensures
  the runtime row and reconciliation backfills legacy agents), and the
  `runtime_status || network_status` fallback is gone. `network_status` is demoted to
  a deprecated back-compat field (column drop tracked separately) (#302).
- **Squad profiles consolidated to `smoke` / `lite` / `full`** (#173).

### Fixed
- **CLI now renders cycle-route error messages (#319).** They were nested under
  FastAPI's `detail` and silently dropped — the operator saw `validation failed —`
  with no reason (e.g. the preflight's actionable "pull model X"). Found via live
  cycle validation (#320).
- **Operational hardening (#158)** — configurable adapter timeouts + a DDL↔model
  drift guard; the `_schema_migrations` applier remains idempotent.
- Local-spark bootstrap models reconciled with the squad profiles (#285); QA-harness
  robustness + portable-frontend build fixes (#303, #296, #280).

### Deferred / follow-ups
- SIP-0095's materialized-plan capability check at the plan-review gate (#295) —
  deferred to land with the #186 executor decomposition; the dispatch-time check
  remains the net.
- SIP-0090 Phase 1 budget persistence + composition-root wiring — no live consumer
  until Phase 2 (Discord).

## [1.1.1] — 2026-06-29

Hardening patch on the 1.1.0 runtime line. The runtime lane (SIP-0089) was
live-validated end-to-end after 1.1.0, surfacing two regressions the unit
suites couldn't catch (#270, #272); both are fixed here alongside the resume
and reliability work from the 1.1.x hardening plan. No new SIPs — the additive
items are backward-compatible and the one rename (#79) is internal.

### Added
- Per-role Prefect task names: tasks render as `{role} [{n}/{total}]: {title}`
  so a role appearing multiple times in a plan is distinguishable in the
  Prefect UI (#94).
- Agent **`mode`** and **`runtime_status`** are now surfaced on the agent-list
  API and the console agent view, alongside the heartbeat fields — health is
  `runtime_status`, posture is `mode` (see
  `docs/agent-runtime-status-model.md`) (#230, #231).

### Fixed
- **Auth:** cycle API routes returned 403 for every authenticated user — #150
  applied `cycles:read`/`cycles:write` scope checks, but the role-centric
  Keycloak realm issues *roles*, not those scopes. Bridge realm roles to their
  implied scopes in `resolve_identity` so role-bearing tokens authorize as
  intended (#270).
- **Duty scheduler:** duty windows never auto-opened under the default
  `missed_window_policy="skip"` — the poll-cadence lag before the first
  observing tick was misread as a missed window. A just-active window is now
  treated as on-time within one poll interval (plus jitter margin) (#272).
- **Resume:** a duty-deferred run is now re-attempted *and* actually
  re-executed on resume — the resume route never re-invoked the executor
  before (#222).
- **Resume:** mid-sequence runs resume at the correct workload index instead of
  re-running from workload 0 (#257).
- **Comms:** `publish()` now retries with bounded backoff across the RabbitMQ
  reconnect window instead of failing the first send after a drop (#245).
- **Capabilities:** strip `<think>` blocks before fenced-code parsing, and log
  the raw output on zero extraction so empty parses are diagnosable (#130).
- **CLI/API:** `runs retry` now actually executes the run (it previously
  no-op'd); corrected stale docstrings (#133, #205).
- **Telemetry:** the `BrokenExporter` test no longer leaks a global OTel
  provider into sibling tests (#239).

### Changed
- Renamed the `governance.establish_contract` capability → **`governance.define_done`**
  and its `run_contract.json` artifact → **`definition_of_done.json`** (the fields
  are a standard Definition of Done, not a "contract"). Internal rename, no
  behaviour change; historical artifacts on disk are left as-is (#79).

### Internal / tooling
- Regression suite runs in parallel via `pytest-xdist -n auto` (#216).
- `update_sip_status.py` now rewrites the body `**Status:**` line on promotion,
  not just the frontmatter (#253).
- Deduplicated three copies of the JSONB-parsing helper into one (#156); routed
  the dispatched-flow factory through `create_workflow_tracker` (#250); corrected
  stale flow-executor references in the control-plane context doc (#168).

## [1.1.0] — 2026-06-28

The v1.1 line ships the **Agent Runtime State** platform (SIP-0089) on top of a
hardened 1.0.x foundation. Per the release decision, "1.0.x hardening
completeness" was read as the foundational CI-trust + reliability arc (complete);
the remaining build-reliability work continues as the **1.1.x hardening plan**
(`docs/plans/1-1-x-hardening-plan.md`).

### Added — Agent Runtime State (SIP-0089, Phases 1–4)
- **Runtime modes** (`ambient` / `cycle` / `duty`) with a single-writer
  RuntimeCoordinator (D16) and an in-process duty scheduler that drives
  `ambient↔duty` transitions on a poll — the live central mode-writer.
- **Assignments & duty windows** (hard/soft strictness, pre/post reserve
  buffers) plus a cycle-recruitment reserve-buffer guard that defers a run
  rather than pull an agent into a hard-duty window.
- **FocusLease** arbitration — `granted`/`rejected`/`preempting`, the hard gate
  for an agent's primary attention. lease ≠ mode; a failed mode write rolls the
  lease back (no stranded leases).
- **RuntimeActivity** — an agent's current cycle task is observable
  (`running` → `completed`/`failed`), instrumented at the executor dispatch
  boundary; surfaced via `squadops agent activity <id>` and
  `GET /health/agents/{id}/activity`.
- Postgres migrations `1100`–`1130` (agent_runtime_state, agent_assignments,
  focus_leases, runtime_activities), each with single-active-row invariants.
- CLI: `squadops agent state`, `squadops agent activity`,
  `squadops assignment list|show|create`.

### Security
- Enforce `cycles:read` / `cycles:write` scopes on all cycle API routes
  (`require_scopes` was wired in SIP-0062 but never applied — any authenticated
  user could perform any cycle operation). No-op when auth is disabled (#150).

### Changed — 1.0.x hardening (CI-trust foundation)
- Dev and CI standardized on **Python 3.12** (production stays 3.11; build a
  3.12 venv to reproduce the gate) (#217).
- Regression gate now enforces `ruff format --check` and runs the adapter unit
  tests (#196, #207).
- Declared previously-transitive deps as optional extras: `sqlalchemy`
  (`postgres`) and `python-jose` (`auth`), and decoupled the core `DbRuntime`
  port so the `postgres` extra is truly optional (#206, #191).

### Fixed
- Cancelling a cycle/run now propagates to Prefect — the orphaned flow run is
  transitioned to CANCELLED instead of running on (#77).
- Stop in-place mutation of the frozen `HandlerResult` in the planning retry
  path (#155).
- RabbitMQ consume-loop channel recovery locked with regression tests (the
  spin-forever path was already fixed by SIP-0094; #146).
- Integration test config no longer drifts from the stack: env vars now override
  `test_config.env`, and creds match the deployed broker (#209).
- `test_pulse_check_e2e` repaired (event-loop seeding + stale-API drift) (#211).

### Known limitations (1.1.0)
- Cycle **recruitment does not yet acquire FocusLeases through the coordinator**
  — the lease gate is enforced at the coordinator, not at recruitment (#233);
  the coordinator's lease+activity+mode writes use best-effort compensation, not
  a single Postgres transaction (#244).
- A cycle **deferred by a hard-duty reserve window cannot be resumed** — the
  deferral is correct, but no checkpoint exists to resume from (#222).
- RuntimeActivity is emitted for **cycle tasks only** (executor-side);
  ambient/duty-handler activities are not yet instrumented.
