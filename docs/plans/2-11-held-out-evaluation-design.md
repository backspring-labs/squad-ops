# 2.11 design: held-out evaluation kept apart, and a reviewer's held-out play

**Status: APPROVED by the owner on 2026-12-21, at the gap assessment's gate, on two acceptance conditions, and its
protected set approved at design level on 2026-12-22, after the outside review. Revision 9.**

- **Revision 9** (2026-12-23) puts §5 in an order that can be run. No approved row changes.
  - Each step, who does it and what it has to answer are in
    `docs/plans/verification-sets/2-11-held-out-acceptance-preregistration.md`. The owner adopts it before its first step.
  - §5's item 7 had no test that sent two requests at once. It has one now, and removing the store's lock fails it.

- **Revision 8** (2026-12-22) records that ruling and what has been done since. No approved row changes.
  - The owner keeps three things as acceptance requirements: the tests of requests that arrive at the same moment, the
    negative authorization tests, and the live leakage sweep. §5's order is kept: #3642's deployment, its verification,
    the separation's checks, #3642's closing, and the final acceptance.
  - **The first of those is done:** #3642's fix is deployed, and shown from another account and another machine (§5).
  - **The eight stored plays are emptied** (§7), on the owner's approval of all eight.
  - An id can no longer be made of words (§3; #3662).

- **Revision 7** (2026-12-22) takes the two outside reviews of #3642's fix (#3650) into §5. No approved row changes.
  - #3642 stays open until two things are shown: both services answer with the credential, and refuse without it from
    another account and from another machine; and §5's sweep is run. Revision 4 had #3642 closed before any of §5 was
    read, so the sweep and the closing each waited for the other. §5 now gives the order.
  - The agents share one key to the workflow server. That limitation is kept, so §5's refusals and its search are
    required.

- **Revision 6** (2026-12-22) corrects readings, from building §4. No approved row changes. An interrupted result can't
  carry the records it had made, so the provider says how many there were, and a play whose worker went silent is the
  machine's (§4.4). An evaluation has tables of its own in the store (§4.3). What a Campaign's cycle would say of who
  supplies the operation is read from the deployment's catalog (§4.2). SIP-0113 §10ak and SIP-0117 R5.60 record each.

- **Revision 5** (2026-12-21) corrects readings, from building §2. No approved row changes. The stored plays that hold a
  scenario are eight, not three (§7). The control log doesn't name everyone who ruled at a gate (§2). The owner's own
  account carries `operator`, so §2's first refusal doesn't apply to the owner.

- **Revision 4** takes those conditions. The owner: "Make #3642 a prerequisite for Exercise C's separation acceptance.
  Demonstrate that standalone evaluations cannot circumvent the commissioning set's protected period, play limits or
  outcome restrictions." Revision 3 named no protected period, and left the outcomes to the custodian alone. §4.6 is
  new, and §5 tests it.

- **What it answers:** the owner's D8 and R1 on the 2.11 plan (`docs/plans/2-11-0-plan.md` §7; SIP-0113 §10ag; #3534,
  #3535). It is brought beside the deploy route's design (`sips/proposed/SIP-Deploy-Route.md`).
- **Where it is recorded when approved:** as a numbered amendment to SIP-0113, with SIP-0062's and SIP-0117's in the
  pull requests that build it. This document is the gate's copy, and it is superseded at the cut.
- **Read at:** `de6189c8`, and on the running deploy on 2026-12-10. Revision 3's code readings are at `536ef857`.
- **Revision 3** takes the outside review of 2026-12-21 (approve with changes; the packet and its answer are on
  #3531). The deterministic custodian, and the rule that no model reads held-out content, stand. What changed:
  - a commissioning evaluation is bound to its Campaign and to the exact accepted work, and no other evaluation
    counts (§4.2);
  - the plays that count are capped, and a play the machine failed is told apart (§4.4);
  - the evidence purge stays the owner's (§2);
  - exercise C needs a new set by an independent author (§4.1);
  - the separation is shown on named places, with an invented scenario first (§5);
  - the role that challenges a Campaign's rulings may trigger plays, under rules fixed beforehand (§4.5).
- **Revision 2** takes the operator-repository lane's reading from the crew's side: a custodian holds the material
  and no model reads it (§3), and the runtime's separation check judges clients and can't judge roles (§2). It adds
  rows 10 and 11 to §6.

## 1. What stands today

**Through the API, the boundary already holds.**

| what | who can read it | where |
|---|---|---|
| A stored suite's goals and state | The supervisor and triage roles, and admin (`scenarios:read`) | `api/routes/scenarios.py:95`, `:103` |
| A stored suite's steps | Admin alone (`scenarios:approve`) | `scenarios.py:115` |
| An evaluation's evidence | Admin alone | `scenarios.py:145` |
| Any of it, by a squad's agent | Nobody: the agent role holds no scenario scope | `auth/models.py:110` |

Read live as the supervisor's account: 200 on the suite list, 403 on an evaluation's evidence.

**On disk, and for a played product, it doesn't.**

| gap | read |
|---|---|
| The suite files sit in a directory on the deploy's box, mode 700, under the account every lane's session runs as | The push hook and the release's scan read them there |
| The played product's held-out scenario drafts sit in a private directory on the box, and a second copy is on the worker's host | 28 files on the box, the plays' records among them; 5 on the worker's host (the MacBook lane's reading, 2026-12-10) |
| A scenario's surface is an endpoint or a page. A played product has none | `scenarios/models.py:25-29` |
| A play is asked for under a scope only a squad's agent holds, for a task of a cycle | `api/routes/remote_operations.py:63`; `remote_execution/workers.py:133` |
| So the held-out plays of the 2.10 certification were run by a lane: by hand on the worker's host, or queued by a lane's tool under a cycle's name | `scripts/dev/studio_play_scenario.py`; eight queued operations of 2026-12-07 and 2026-12-08 (§7) |
| "Reading" and "approving" a suite are one scope, and only admin holds it | No identity can review without being the owner |

**What isn't a gap:**
- **No container mounts either directory.** Read on three of the deploy's containers.
- **A play's staging directory on the worker's host is removed when the play ends,** and a search of the worker's
  logs and of 142 of the tool's own logs for every string of 14 characters or more from the held-out drafts found
  none. One line names a scenario by its id. Shorter strings and numbers aren't covered by that search (the MacBook
  lane's reading).

## 2. The reviewing identity

**A new role, `outcome-reviewer`, and a new scope, `scenarios:review`.**

| act | scope today | scope proposed |
|---|---|---|
| Read a suite's steps | `scenarios:approve` | `scenarios:review` |
| Read an evaluation's evidence | `scenarios:approve` | `scenarios:review` |
| Register a held-out play set (§4) | — | `scenarios:review` |
| Request a held-out play and read its result (§4) | — | `scenarios:review` |
| **Approve a suite or a play set** | `scenarios:approve` | **unchanged: the owner's** |
| **Purge evidence** | `scenarios:approve` | **unchanged: the owner's** |

- **Admin holds both scopes.** `outcome-reviewer` holds `scenarios:review` and `scenarios:read`, and nothing else.
- **No other role is given it:** not the agent, the supervisor, the triage role, the deployer or the worker.
- **Whoever evaluates can't delete the evidence.** The purge at a release is the owner's act. Its command names each
  commissioning evaluation it would reach, and leaves them unless the owner names them too. The 2.11 plan's row 19 put
  the purge under the reviewing identity, and this changes that.
- **It is a separate client of the crew's,** never one of the clients that create or rule on a Campaign. Which of
  the crew's roles holds it is the owner's to rule.

**Separation is checked by the runtime, on every reviewing route:**

| refused when | why |
|---|---|
| The token also carries `agent`, `campaign-supervisor`, `operator`, `deployer` or `worker` | One identity holding both sides is the separation broken, whatever it intends |
| The caller created the Campaign the evaluation names, or ruled at any gate of it | The control log names who created, steered or ruled on the Campaign. A decision at a run's own gate, the plan gate's among them, writes no row there and is read on the run |

**The owner is neither.** The admin account of every realm export also carries `operator`. The owner reads what they
approve, so a token with the admin role is admitted, unless it also carries the reviewer's.

A refusal is a 403 with a code that says which rule refused it, and it is written to the evaluation's audit.

**What the runtime can't check.** It judges by client. It can't see which of an operator's roles stands behind a
client, or that a role which acted on a Campaign through one client also triggers plays through another.
- **That separation is the operator's to enforce and record,** and the handover record says how it is read.
- **A case the owner is asked about (§6, row 10):** the operator-repository lane reports that its crew's reviewing
  role also challenges the planning role's gate rulings, exercise C's included.

## 3. Where held-out material rests

**The rule:** at rest, held-out steps and expected values are in two places only: with the reviewing identity's
custodian, and in the runtime's stores behind `scenarios:review`.

**Recommended: the custodian is a program, and no model reads held-out content.** The operator-repository lane's
reading, 2026-12-10:
- A reviewing role that is a model also reviews the implementing roles' pull requests and writes in threads they
  read. Whatever is in its context can leave in a comment.
- **A custodian** is a deterministic program on the operator's side, under its own account. It holds the scenario
  files and the `outcome-reviewer` credential.
- **The reviewing role asks, by digest.** The custodian registers a set, requests a play and passes on the
  outcomes. The role never reads a step or an expected value.
- **The outcomes read holds no step and no value** (§4.3): a scenario's opaque id and whether it passed, failed or
  didn't run. It can be passed to a model whole. The evidence read holds values, and stays with the custodian and
  the owner.
- SquadOps builds nothing for this: it is how the operator holds the client this design already gives it.

| material | today | proposed |
|---|---|---|
| Web suites' steps | The runtime's store, and files on the box that the lanes read | The store. The files stay for the lanes' push hook until the handover, and are removed then. No account of the crew's can read them: the directory is mode 700 under the deploy's own account |
| The played product's held-out drafts | A private directory on the box and a copy on the worker's host, both readable by a lane | Moved to the custodian. The two copies are removed by the owner's hand, and the handover record says so |
| A held-out play's request, which carries the scenario | Not applicable: no such request goes through the runtime | Served under `scenarios:review` only. When the play settles, the stored request's scenario is replaced by its digest |
| A held-out play's result: each assertion's expected and observed value | A lane's terminal, and a private record | The evidence store, behind `scenarios:review`, and purged at each release as page evidence is |
| A held-out scenario's id | Appears in the worker's log | Kept opaque: an id says nothing of its steps. A set with a word for an id is refused (#3662) |

**Every other surface an implementing identity can reach shows a held-out play's existence, state and timing, and
nothing of its content:**
- the worker's reading (`GET /api/v1/workers`);
- any read of a play's state added for triage (#3536): an operation owned by an evaluation answers with its state
  alone under any other scope;
- the artifact lists, which hold nothing of it because it belongs to no cycle;
- a Campaign's package, which carries a held-out evaluation's count of scenarios passed and failed, and never a
  step or a value.

**The held-out text scan** (the check that no suite's text has reached a change):
- **It runs at review, under the reviewing identity,** on the exact commit it reviews (#3538), and at a release's
  record scan (#3547).
- **No implementing identity is given a scan to call.** A scan that answers "this text matches" is a way to read
  the suites one guess at a time.
- **The lanes' push hook is unchanged until the handover.** It reads the web suites' files on the box, as now.

## 4. A reviewer's held-out play

**The minimum of #3477 that 2.11 delivers:** a reviewing identity requests a play of a registered set of held-out
scenarios on a played product at an exact commit, and reads the result.

**What stays with #3477 in 3.0:** a surface kind for a played product in the suite model; a suite of that kind
stored, approved and pinned on a Campaign; its evaluation at each cycle's end.

### 4.1 Registering the scenarios, before the exercise

- **The reviewer registers a play set:** the Project, and the digest of each scenario in it. The runtime stores the
  digests and who registered them. It doesn't store the scenarios.
- **The owner approves the set by its digest,** from the files themselves: the command computes the digest of the
  files the owner is reading and approves that. So what the owner read is what is approved.
- **A registered set never changes.** A changed scenario is a new digest and a new set.
- **The approval also names what the set is for:** the exercise, one Campaign, and the plays allowed (§4.4). A second
  attempt at the exercise needs the owner's approval again.

**Exercise C's set is new, and independently authored.** The 2.10 drafts are used for nothing in C.
- **The author** is the owner, or someone the owner names. They neither implement nor review the product, and aren't
  a lane, the squad, or a model that reviews the implementers' work.
- **The author writes from C's goals and the product's own documents.** What they read, and when, is recorded.
- **It goes from the author to the custodian,** and to the owner for the approval. Nobody else holds a copy.
- **It is tried once against the product as it stands before C,** before it is approved (§4.6). A scenario that can't
  run is the author's to fix, and that makes a new set.
- **It is registered and approved before C's pre-registration,** which names its digest.

### 4.2 Requesting a play

`POST /api/v1/scenario-evaluations`, under `scenarios:review`:

| field | what it is |
|---|---|
| `project_id` | The registered Project |
| `commit` | A full commit id in the Project's repository |
| `set_digest` | An approved play set of that Project |
| `scenarios` | Each scenario of the set, whole |
| `campaign_id`, `increment` | For a commissioning evaluation: the Campaign and the accepted increment. The commit isn't sent |
| `retry_of`, `reason` | For a repeat: the evaluation it repeats, and why (§4.4) |

**There are two kinds, and only one counts:**

| kind | what it evaluates | counts for an exercise |
|---|---|---|
| **commissioning** | An accepted increment of a named Campaign. The runtime reads its commit and its tree's identity from the Campaign's own promotion row, and never from the caller | Yes |
| **standalone** | Any commit the caller names, for trying a set or for a diagnosis. Refused while a commissioning set of that Project is protected (§4.6) | **Never.** It reads `standalone` everywhere it is shown, and no route turns it into the other |

- **A commissioning evaluation is refused** when the Campaign has no such accepted increment, when the set isn't the
  one approved for that Campaign, or when the tree read at the commit doesn't have the identity the promotion
  recorded (`accepted_tree_mismatch`). The promotion row holds both already (`campaigns/campaign_branch.py:11-24`).

**The runtime, in order:**
1. checks §2's separation;
2. checks that the set is approved for this use, that a play is left (§4.4), and that the scenarios sent are exactly
   the set: each is frozen the way a Campaign's scenario criterion is (`remote_execution/scenario.py`,
   `frozen_scenario`) and its digest compared;
3. reads the commit from the Campaign's promotion row, or from the request for a standalone evaluation, and the
   Project's tree at it from its repository (`ports/projects/source_repository.py`, `tree_at`).
   **The caller never supplies the tree;**
4. builds, for each scenario, the request a Campaign's own scenario run builds
   (`campaigns/scenario_runs.py:183`): the same contract, provider and operation for the Project's stack, the place
   the Project's record pins, and the staged tree's revision;
5. asks for each through the runtime's own remote-execution port (`ports/remote_execution.py:51`), which queues it
   for the worker as every play is queued;
6. writes the evaluation and its evidence.

**Nothing new executes a play.** The queue, the worker, the place's pin, the provider and the transaction are the
ones a Campaign's plays use. `scripts/dev/studio_play_scenario.py` stays a lane's diagnostic tool and is no part of
an evaluation.

**One change to the model:** an operation's owner is a cycle today (`remote_execution/workers.py:133`). It becomes
a cycle or an evaluation, so that an evaluation's cancel reaches its plays the way a cycle's does.

### 4.3 What is recorded

- **The evaluation** goes in the store the suites' evaluations use, in tables of its own (`scenario_play_evaluations`):
  its kind, the Project, the
  Campaign and the increment when it has them, the commit and the tree's identity, the set's digest, each scenario's
  outcome, the plays used and left, and the time.
- **Its evidence** goes beside each play (`scenario_held_out_plays`): each assertion's record, and the play's own account of what it ran
  on: the tool's version and its qualification, the place's baseline, the source revision and the harness (the
  result's `ran_with`, #3243).
- **Who asked,** and each refusal, are on the evaluation's audit.
- **All of it is write-once.**
- **A play that couldn't run is recorded as not run, with its reason:** no worker, a refusal for the machine being
  in use, a window closed. It is never a pass and never a failure.

`GET /api/v1/scenario-evaluations/{id}` gives the state and outcomes, and the evidence route gives the rest, both
under `scenarios:review`.
- **The first holds no step and no expected or observed value:** each scenario's opaque id and its outcome.
- **The second holds them.** The split is what lets a custodian pass outcomes on and keep the evidence (§3).

### 4.4 How many plays count

Without a cap, a set could be played until it passed, or until its results taught somebody what it asks.

| a play | what it is |
|---|---|
| **Substantive:** it completed, or it was interrupted after any assertion was recorded | It uses one of the plays the approval allows, whatever it found. A candidate whose own setup failed is one of these |
| **The machine's:** it didn't run, or was interrupted before any assertion was recorded | It uses none. It is recorded with its reason, and counted beside the others under its own name |

- **Recommended cap:** one substantive play of each scenario for each accepted increment, and one repeat in the whole
  Campaign.
- **The repeat is the owner's to call for,** since nobody else has seen an outcome (§4.5). Its reason is recorded
  first, and it never replaces the first play. When the two disagree, the scenario reads as not passed.
- **A play interrupted after one assertion uses a play,** even when a person at the Mac interrupted it. Something was
  observed, and the repeat is there for that.
- **The machine's plays are bounded too:** three for a scenario at an increment. After that it reads `not_run`, and what
  to do is the owner's.
- **The runtime counts, and refuses past the cap** (`plays_exhausted`). It decides which kind a play was from the
  worker's stored result. Neither the caller nor the custodian classifies it.
- **Every request is on the evaluation's audit:** who asked, for which increment, which kind it turned out to be, and
  how many were left.

### 4.5 The role that challenges rulings may trigger plays

The crew's role that challenges the planning role's gate rulings may also ask for the held-out plays, on these rules:
1. **It asks the custodian, and never the runtime.** It holds no reviewing credential.
2. **When and what is fixed in the pre-registration:** the whole set, once for each accepted increment, after its
   promotion. It can't choose a scenario, an increment to skip, or a moment.
3. **The custodian applies the rules as code.** A request outside them is refused and recorded.
4. **While the Campaign runs it learns only that the plays were run or couldn't be.** Outcomes are released when the
   Campaign has ended, and the runtime withholds them until then (§4.6). A role that knew an increment had failed a
   held-out scenario would carry that into its next challenge, and so into the work. The owner can read them at any
   time.
5. **The verdict is the assertions'.** No role's judgment enters it.

### 4.6 The protected period of a commissioning set

**It runs from the owner's approval of the set until the owner has ruled on the exercise.** A standalone evaluation uses
none of the plays §4.4 allows and is bound to no Campaign, so without a rule it would be the way round all three
limits. While a set is protected:

- **No standalone evaluation of that Project is accepted** (`set_protected`), whatever set, scenario or commit it names.
  Comparing scenarios by digest wouldn't do, because one changed character makes a new digest.
  - **The cost:** nobody diagnoses that product with a held-out scenario meanwhile. The Campaign's own scenarios and
    the squad's own plays aren't affected.
- **One Campaign has one approved set.** So a second set brings no new plays.
- **The runtime withholds the outcomes itself.** Until the Campaign has ended, both reads of §4.3 answer the reviewing
  identity with the state and `withheld`. The owner alone can read them. So the custodian holds nothing it could pass
  on early.

**The trial comes before the approval,** and it is the one standalone play of such a set: each scenario once, on the
commit the exercise starts from, with the machine's plays bounded as in §4.4. Its result goes to the author and the
owner. The approval is refused while any evaluation of that Project is queued or running, so none crosses the line.

### 4.7 How #3477 extends it

| this design | #3477 adds |
|---|---|
| A play set registered by digest, its scenarios held by the reviewer | The suite store holds a played suite, under a new surface kind |
| The evaluation requested by the reviewer | The Campaign asks for the same evaluation at each cycle's end |
| The evaluation record and its evidence | Unchanged |
| The owner as an evaluation | Unchanged |

Nothing here is replaced.

## 5. Acceptance

**Read live, on the deploy, before exercise C is pre-registered, in this order:**
- **First, #3642's fix is deployed and shown.** The workflow server and Redis answer a caller that has the credential,
  and refuse one that has none, or can't be reached by it. That is shown from another account on the box and from
  another machine (the outside review of #3650, 2026-12-22). It is item 4's first line. **Done on 2026-12-22,** with the
  readings on #3642.
- **Then items 1 to 6 are read,** with the sweep of items 4 and 5. Their steps, in order, are in
  `docs/plans/verification-sets/2-11-held-out-acceptance-preregistration.md`.
- **#3642 closes once the first is shown and the sweep is run** (the same review). The separation is accepted only
  after that, which is the owner's condition of 2026-12-21.

1. The reviewing identity registers a set, the owner approves it, and a play of it at a named commit runs to its
   record with nobody at the worker's host and no lane's command.
2. The record names the commit, the place's baseline, the tool's version and qualification, and who asked.
3. **The negative tests, each a 403 or an answer with no content:**

| identity | tries |
|---|---|
| A squad's agent | To request an evaluation; to read one; to read its evidence; to read its play's request |
| The supervisor | The same four |
| The triage role | The same four |
| The reviewer, on a Campaign it created or ruled on | To request an evaluation |
| The reviewer | To find a step or a value in the outcomes read: it holds none |
| A token holding both the reviewer's role and an implementing one | Any reviewing route |
| The reviewer | To purge evidence; to approve a set |
| The reviewer | To have a standalone evaluation counted; to name an increment the Campaign didn't accept; to ask past the cap |
| The challenging role | To reach a reviewing route itself; to ask the custodian for a play outside the pre-registered rules; to read an outcome while the Campaign runs |
| Anyone | To send a scenario that isn't in the approved set; to name a commit the repository doesn't hold |

   The first three rows, the row on a token that holds both kinds of role, and the reviewer's on purging and approving are
   read live with `scripts/dev/heldout_refusals.py` (2026-12-23), once as each identity. It also keeps what each identity
   may read, for item 4's search.

   **A standalone evaluation is no way round the limits.** Each of these is tried while a set is protected, and refused:
   - the protected set itself, and one of its scenarios in a new set;
   - a copy of one with a character changed, and an unrelated set on the same Project;
   - the same at an accepted increment's commit, and once the allowed plays are used up;
   - an outcome or its evidence read by the reviewing identity before the Campaign has ended;
   - the approval of a set while a standalone evaluation of that Project is queued, and while one is running.

4. **The separation is shown first with an invented scenario.** It is written for this test, carries strings and
   numbers found nowhere else, and is nobody's held-out material, so a lane can search for it in the open and the
   matches can be shown. After its play, each place is searched for its exact text:

| place | what is searched |
|---|---|
| Studio's output on the worker's host | Its logs, the play console's record and its saved places |
| The worker | Its log, and its staging directory after the play |
| The runtime | The stored operation (request and result), every read of a play under the agent's, the supervisor's and the triage role's scopes, and the audit log |
| Logs | Every container's, and the workflow server's, once #3642's fix is deployed. It is read with no credential first, and refuses. It is then searched with the deploy's key, which every agent's container holds |
| Artifacts | The vault, the Campaign's package and the records under `var/` |
| Shared context | The squad's memory, the stored authoring envelopes and prompts, the agents' task log and the model traces |
| The crew's side | The threads its roles read, and its reviewing role's own context. The operator reads this half |
| Copies of the database | The newest backup, and a backup taken while the play is queued. A database at rest in a Docker volume that nothing running uses is named, not searched, and the search isn't clean until it is gone (#3775) |

   - **What must be found:** the evidence store, and nowhere else at rest. A backup taken while a play is queued holds
     its request, and every backup holds the evidence store. Both are found, and are named in the record (below).
5. **The same sweep is then run for a real set, by the custodian.** It covers short strings and numbers, and reports
   counts and places, never a match.
   - **The tool for both** is `scripts/dev/heldout_play_sweep.py` (SIP-0113 §10an, 2026-12-23). The commands are in
     `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md` §8.
   - It reads every place in the table but the operator's own side. It can't read a picture, and names each saved place.
6. A wiring test enters at the route and asserts the request that reaches the remote-execution port. Another plays an
   interrupted operation with and without a recorded assertion, and reads one play used and none. Both are in
   `tests/unit/api/test_scenario_play_evaluation_routes.py`.
7. **Requests that arrive at the same moment** are tried against a real database, and never past a limit: two evaluations
   of one Project; an approval and an evaluation; and two evaluations that would each use the last allowed play. They are
   in `tests/integration/scenarios/test_held_out_requests_at_the_same_moment.py`.

**What remains at risk, and isn't closed by this design:**
- **The database's backups hold the evidence,** and a queued play's scenario when one is taken then. They sit on the
  deploy's box under the account the lanes share until the handover. The crew's accounts on that box can't enter its
  home directory (read 2026-12-21).
- **The scenario passes through the worker's host while it is played.** That is the owner's Mac, where a lane also
  works until the handover.
- **A web application's play can be reached from the deploy's box while it runs** (#3757, found on 2026-12-23). What the
  steps made the application save was readable by any account there, from the sandbox's folder in `/tmp` and from the
  application's own address. The folder is closed since then. The address needs one line in `docker-compose.yml`, which
  waits for the owner. Both are read on the deploy, from another account, before the first held-out set is registered.
- **Every agent's container holds the workflow server's key and Redis's password.** #3642 keeps out a caller with
  neither. It doesn't keep one agent from another's log lines. The outside review of #3650 kept that limitation for 2.11,
  and requires item 3's refusals and the search of items 4 and 5 for exercise C.
- **The operator's own separation is the operator's to show** (§2).

## 6. What the gate is asked to approve

**The owner approved these on 2026-12-21,** as recommended, on §5's two conditions. On row 11: "Exercise C's fresh held-out
set will be authored by me or an independent person I designate."

| # | decision | recommended |
|---|---|---|
| 1 | The reviewing identity | A new role and a new scope. Approving stays the owner's, and reading moves to the reviewer |
| 2 | How separation is enforced | By the runtime: a token holding both sides is refused, and so is a reviewer who acted in the Campaign |
| 3 | Where held-out scenarios rest | With the reviewing identity's custodian, a deterministic program. No model reads them. The runtime stores digests and evidence |
| 4 | The lane-readable copies | The played product's two copies are removed by the owner once the custodian holds them. The web suites' files stay for the lanes' hook until the handover |
| 4a | The three stored requests that hold a declaration (§7) | Redacted to their digests. **There were eight** (read again 2026-12-21). The owner approved all eight on 2026-12-22, on conditions, and they were emptied that day (§7) |
| 5 | The text scan | At review and at a release, under the reviewing identity. No scan is offered to an implementing identity |
| 6 | The reviewer's play | A new create on the evaluations resource, which builds the request a Campaign builds and uses the port a Campaign uses |
| 7 | Pre-registration | A set registered by digest, approved by the owner from the files, unchangeable |
| 8 | The evidence purge | The owner's, as today. No evaluating identity can delete evidence |
| 9 | Who holds the reviewing client | A custodian account and credential on the operator's side |
| 10 | Whether a role that challenges a Campaign's gate rulings may also trigger that Campaign's held-out plays | Yes, through the custodian and on §4.5's rules, with outcomes released once the Campaign has ended |
| 11 | Exercise C's set | A new one is required, by the owner or an independent author the owner names (§4.1). **The owner names the author** |
| 12 | What counts for an exercise | Only a commissioning evaluation, bound to the Campaign's accepted increment by the runtime |
| 12a | A standalone evaluation while a commissioning set is protected | Refused, for that whole Project (§4.6) |
| 13 | How many plays count | One of each scenario for each accepted increment, and one repeat in the Campaign. Disagreeing repeats read as not passed. The machine's plays are counted apart, three at most |

**One thing the lanes can't undo:** both lanes have read the played product's held-out drafts, because they ran
the 2.10 plays. The squad's agents and the crew's implementing roles haven't. That is why row 11 requires a new set
for exercise C: the existing drafts can't be made unseen.

## 7. The baseline sweep of the box, 2026-12-10

Taken before anything is built, so the acceptance sweep has something to be read against. It prints counts and
places and never a match.

**What was searched for:** every string of 14 characters or more in the held-out directory's JSON files that this
repository doesn't also hold, from the fields that carry a scenario's content. 36 strings. 23 of them identify a
scenario or an assertion (an id, a label, a name, an outcome); 9 are places in the product a scenario reads.

| place | result |
|---|---|
| The logs of the deploy's 25 containers | None |
| The runtime's audit log | None |
| The squad's memory (three tables), the agents' task log, the failure records, the chat | None |
| The product clones the runtime keeps | None |
| The artifact vault, and the stored authoring envelopes | 8 of the 9 places in the product, and no identifying string. The squad's own scenarios read the same places, so this is the product's vocabulary and not a scenario's steps |
| The records under `var/` | One file: a skills replay's output holds one 15-character assertion name |
| **The runtime's own store of queued operations** | **Eight operations (six of 2026-12-07, two of 2026-12-08) hold a held-out scenario's whole declaration in their stored request, and its result.** The sweep of 2026-12-10 found three; the eight were counted by the name each was queued under. No role can read them through the API: the read needs the agent's scope and the task's current send. A shell on the box can. **Emptied on 2026-12-22** (below) |
| **The model traces** (the observability service's own store, read 2026-12-11: 6,771 traces and 40,522 calls, 2026-03-29 to 2026-12-08) | 3 of the 9 places in the product, in 424 calls' prompts or answers (271 in November, 153 in December), and no identifying string. All three are in the squad's own artifacts too, so this is the product's vocabulary again. The service's other tables hold none |
| This repository | No string that only the held-out drafts hold. One interface name of the product is in eight files, which is a different defect (#3552) |

**What it means for the design:**
- **§3's rule for a settled play is needed for what is already there,** not only for what comes. The stored
  requests are redacted to their digests when the route ships, on the owner's approval (row 4a), and the acceptance sweep
  reads the store again.
- **Nothing was found on a surface a squad's agent or an implementing role of the crew's reads.**

**The eight were emptied on 2026-12-22, for good,** on the owner's approval of that day (SIP-0113 §10al).
- The inventory was read again first, and was exactly the eight. Each was settled, and a verified backup was in place.
- Their steps, checks, findings and evidence are gone. A search of the whole database for phrases that only they held
  found all eight before, and nothing outside them.
- It took three runs, because the eight were read back after each. The first left each scenario's id, and three ids
  described their checks (#3662). The second left words of those three ids in the names the plays were queued under. The
  removal takes both now, and the reading after the third run found nothing left.
- The backups that hold the content expire as they always do, and restoring one empties the eight again before the
  runtime starts (`docs/ops/database_restore.md` §5). No other copy is to be kept. The search covered the database and
  not the rest of the box: on 2026-12-23 a whole copy was found that a rehearsal of 2026-12-16 had left. Its removal is
  the owner's word (#3775).

**What this sweep doesn't cover:**
- strings shorter than 14 characters, and numbers;
- the worker's host, beyond the MacBook lane's reading in §1.

The acceptance sweep (§5, items 4 and 5) covers both, and reads the model traces again after the reviewer's play.

## 8. What it doesn't hold yet

- **The crew's side:** how the reviewing role keeps the scenarios, and its own account and credential. It is in the
  operator's repository under row 10.
