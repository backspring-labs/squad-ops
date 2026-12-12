# 2.11 design: held-out evaluation kept apart, and a reviewer's held-out play

**Status: PROPOSED, revision 2, 2026-12-10. For the owner's approval at the gap assessment's gate.** Nothing in it
is built before that.

- **What it answers:** the owner's D8 and R1 on the 2.11 plan (`docs/plans/2-11-0-plan.md` §7; SIP-0113 §10ag; #3534,
  #3535). It is brought beside the deploy route's design (`sips/proposed/SIP-Deploy-Route.md`).
- **Where it is recorded when approved:** as a numbered amendment to SIP-0113, with SIP-0062's and SIP-0117's in the
  pull requests that build it. This document is the gate's copy, and it is superseded at the cut.
- **Read at:** `de6189c8`, and on the running deploy on 2026-12-10.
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
| So the held-out plays of the 2.10 certification were run by a lane: by hand on the worker's host, or queued by a lane's tool under a cycle's name | `scripts/dev/studio_play_scenario.py`; three queued operations of 2026-12-07 (§7) |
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
| Purge evidence at a release | `scenarios:approve` | `scenarios:review` |
| **Approve a suite or a play set** | `scenarios:approve` | **unchanged: the owner's** |

- **Admin holds both scopes.** `outcome-reviewer` holds `scenarios:review` and `scenarios:read`, and nothing else.
- **No other role is given it:** not the agent, the supervisor, the triage role, the deployer or the worker.
- **It is a separate client of the crew's,** never one of the clients that create or rule on a Campaign. Which of
  the crew's roles holds it is the owner's to rule.

**Separation is checked by the runtime, on every reviewing route:**

| refused when | why |
|---|---|
| The token also carries `agent`, `campaign-supervisor`, `operator`, `deployer` or `worker` | One identity holding both sides is the separation broken, whatever it intends |
| The caller created the Campaign the evaluation names, or ruled at any gate of it | The control log names every such actor |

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
| A held-out scenario's id | Appears in the worker's log | Kept opaque: an id says nothing of its steps |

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
- **Exercise C's set is registered and approved before C's pre-registration,** and the pre-registration names its
  digest.

### 4.2 Requesting a play

`POST /api/v1/scenario-evaluations`, under `scenarios:review`:

| field | what it is |
|---|---|
| `project_id` | The registered Project |
| `commit` | A full commit id in the Project's repository |
| `set_digest` | An approved play set of that Project |
| `scenarios` | Each scenario of the set, whole |
| `campaign_id` | Optional: the Campaign whose accepted work this evaluates |

**The runtime, in order:**
1. checks §2's separation;
2. checks that the set is approved, and that the scenarios sent are exactly the set: each is frozen the way a
   Campaign's scenario criterion is (`remote_execution/scenario.py`, `frozen_scenario`) and its digest compared;
3. reads the Project's tree at that commit from its repository (`ports/projects/source_repository.py`, `tree_at`).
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

- **The evaluation** goes in the store evaluations already use (`scenario_evaluations`): the Project, the Campaign
  when named, the commit as the evaluated tree, the set's digest, each scenario's outcome, and the time.
- **Its evidence** goes in `scenario_evidence`: each assertion's record, and the play's own account of what it ran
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

### 4.4 How #3477 extends it

| this design | #3477 adds |
|---|---|
| A play set registered by digest, its scenarios held by the reviewer | The suite store holds a played suite, under a new surface kind |
| The evaluation requested by the reviewer | The Campaign asks for the same evaluation at each cycle's end |
| The evaluation record and its evidence | Unchanged |
| The owner as an evaluation | Unchanged |

Nothing here is replaced.

## 5. Acceptance

**Read live, on the deploy, before exercise C is pre-registered:**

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
| Anyone | To send a scenario that isn't in the approved set; to name a commit the repository doesn't hold |

4. **The sweep,** after that play: the worker's host, the box's logs, the artifact vault, the squad's memory and
   the model traces are searched for the set's text by a structured check that covers short strings and numbers.
   It reports counts and places, never a match.
5. A wiring test enters at the route and asserts the request that reaches the remote-execution port.

## 6. What the gate is asked to approve

Each is one recommendation.

| # | decision | recommended |
|---|---|---|
| 1 | The reviewing identity | A new role and a new scope. Approving stays the owner's, and reading moves to the reviewer |
| 2 | How separation is enforced | By the runtime: a token holding both sides is refused, and so is a reviewer who acted in the Campaign |
| 3 | Where held-out scenarios rest | With the reviewing identity's custodian. The runtime stores digests and evidence |
| 4 | The lane-readable copies | The played product's two copies are removed by the owner once the custodian holds them. The web suites' files stay for the lanes' hook until the handover |
| 4a | The three stored requests that hold a declaration (§7) | Redacted to their digests when the route ships |
| 5 | The text scan | At review and at a release, under the reviewing identity. No scan is offered to an implementing identity |
| 6 | The reviewer's play | A new create on the evaluations resource, which builds the request a Campaign builds and uses the port a Campaign uses |
| 7 | Pre-registration | A set registered by digest, approved by the owner from the files, unchangeable |
| 8 | The evidence purge | The reviewer's, at each release, with its count on the record |
| 9 | Who holds the reviewing client | The owner's ruling. Recommended: a custodian account and credential on the operator's side, triggered by the crew's reviewing role. No model reads held-out content |
| 10 | Whether a role that challenges a Campaign's gate rulings may also trigger that Campaign's held-out plays | Yes, with the custodian of row 9: the verdict is the plays' assertions and never that role's judgment. The operator records each act by role, since the runtime sees clients only (§2) |
| 11 | Who authors exercise C's set | The owner, or an author the owner names who neither implements nor reviews the product. It goes straight to the custodian. No lane and no model that reviews the implementers' code reads it |

**One thing the lanes can't undo:** both lanes have read the played product's held-out drafts, because they ran
the 2.10 plays. The squad's agents and the crew's implementing roles haven't. Row 11 is why a new set is
recommended for exercise C: the existing drafts can't be made unseen.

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
| **The runtime's own store of queued operations** | **Three operations of 2026-12-07 hold a held-out scenario's whole declaration in their stored request, and its result.** No role can read them through the API: the read needs the agent's scope and the task's current send. A shell on the box can |
| **The model traces** (the observability service's own store, read 2026-12-11: 6,771 traces and 40,522 calls, 2026-03-29 to 2026-12-08) | 3 of the 9 places in the product, in 424 calls' prompts or answers (271 in November, 153 in December), and no identifying string. All three are in the squad's own artifacts too, so this is the product's vocabulary again. The service's other tables hold none |
| This repository | No string that only the held-out drafts hold. One interface name of the product is in eight files, which is a different defect (#3552) |

**What it means for the design:**
- **§3's rule for a settled play is needed for what is already there,** not only for what comes. The three stored
  requests are redacted to their digests when the route ships, on the owner's approval, and the acceptance sweep
  reads the store again.
- **Nothing was found on a surface a squad's agent or an implementing role of the crew's reads.**

**What this sweep doesn't cover:**
- strings shorter than 14 characters, and numbers;
- the worker's host, beyond the MacBook lane's reading in §1.

The acceptance sweep (§5, item 4) covers both, and reads the model traces again after the reviewer's play.

## 8. What it doesn't hold yet

- **The crew's side:** how the reviewing role keeps the scenarios, and its own account and credential. It is in the
  operator's repository under row 10.
