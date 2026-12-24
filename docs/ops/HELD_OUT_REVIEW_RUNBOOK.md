# Held-out review runbook: a play set, from its author to the owner's ruling

For a played product (#3535). A reviewer has a set of scenarios played that nobody who builds has seen, on what a
Campaign accepted, and reads what each found. It takes no lane, and no shell on the deploy but for section 8's search.

- **The rules** are SIP-0113 §10ag to §10al, and §10an for section 8. `docs/plans/2-11-held-out-evaluation-design.md` §4 says why each is there.
- **A web product's held-out suite is another thing:** `squadops scenarios draft`, `review` and `approve`. The runtime
  holds it, and plays it at each cycle's end.
- **This hasn't run on a deploy yet.** `tests/unit/cli/test_held_out_review_runbook.py` runs this page's commands in this
  order against the runtime's own routes, with a stand-in for the worker. The first live run is #3535's acceptance, by
  the steps of `docs/plans/verification-sets/2-11-held-out-acceptance-preregistration.md`.

## 1. Who does what

| who | does | may not |
|---|---|---|
| **The author** | Writes the scenarios from the goals and the product's own documents, and notes what they read and when | Build or review the product, or be a model that reviews the work of whoever does |
| **The custodian** | Holds the files and the reviewing account. Checks, registers, asks for the plays, and reads outcomes once the Campaign has ended | Create, supervise or rule on the Campaign. The runtime refuses one that did |
| **The owner** | Names the author, reads the scenarios, approves the set for one Campaign, may ask for the one repeat, and rules | |
| **Whoever supervises the Campaign** | Tells the custodian the id of each accepted increment | Hold the reviewing account, or learn more than that the plays ran or couldn't |

**The scenarios stay with those three.** They are never put in a repository, an issue, a message, a prompt or a chat with
an agent, and neither is what a play of one saw. Once anybody who builds has read one, the set is spent: write another.

## 2. What it needs, once

- **The reviewing account,** which the owner makes in the realm (`keycloak-operations.md` §2, its last part). Its one role
  is `outcome-reviewer`. Beside a role that creates, supervises, builds or serves, every reviewing route refuses it.
- **A computer with the CLI** (`GETTING_STARTED.md`) that reaches the runtime API. The API's address is `base_url` in the
  `[api]` table of `~/.config/squadops/config.toml`.
- **A folder for the files,** outside every Git working tree, that only the custodian can read. The commands refuse a file
  inside a working tree, and refuse to write evidence into one.
- **Both computers on one VPN,** when that one isn't the deploy's host. Neither the sign-in nor the runtime API encrypts
  its traffic, and each request for a play sends the scenarios.
- **The sign-in,** at the address and realm that the deploy's `.env` names (`SQUADOPS_HOST`, `SQUADOPS_REALM`). Under any
  other name of the same server it succeeds, and then every command is refused with `INVALID_TOKEN`. The second command
  answers once the account is right. A session ends after 30 idle minutes, and after eight hours at most.

```bash
squadops login -u <account> --keycloak-url http://<SQUADOPS_HOST>:8180 --realm <SQUADOPS_REALM>
squadops scenarios plays list --project <project>
```

## 3. Write the scenarios

One file for each, at most 64 in a set. This one's game is invented:

```yaml
schema: squadops.scenario/1
scenario_id: s-1                 # a code that says nothing: it is shown with its outcome
reader: roblox-studio/1
setup:                           # the world the steps start in
  - action: wait_until
    observe: {kind: gui_state, path: "@player.PlayerGui.Welcome.BeginButton", state: visible, context: client}
    expect: {op: equals, value: true}
    deadline_s: 20
  - action: click_gui
    path: "@player.PlayerGui.Welcome.BeginButton"
steps:                           # what the player does
  - action: hold_key
    key: W
    seconds: 2
assertions:                      # what the player then sees. Every one must pass
  - id: a-1
    observe: {kind: gui_state, path: "@player.PlayerGui.Basket.CountLabel", state: text, context: client}
    expect: {op: equals, value: "3 of 12"}
named_assertion: a-1             # the form asks for one: the assertion the scenario is about
```

- **What a scenario can do and read** is in the squad's own skill, `play-scenario-authoring` (under
  `src/squadops/prompts/skillsets/roblox-increment-design/skills/`), from "What `roblox-studio/1` reads" to its rule 4.
  Its rules about today's game don't apply here: a held-out scenario is judged on the accepted work alone.
- **Take every path and name from the product as it is played.** A wait on something the game never sets doesn't come true.
- **Read what the goal promises a player,** so that any correct build passes, whatever its author chose to name things that
  the goal leaves open.

## 4. Before the exercise

The custodian checks each file. It is read where it is, and nothing is sent:

```bash
squadops scenarios plays check --file s-1.yaml --file s-2.yaml
```

Then registers the set. The runtime is sent each scenario's id and digest, and never the scenario. It prints the set's
digest:

```bash
squadops scenarios plays register --project <project> --file s-1.yaml --file s-2.yaml
```

Then tries it once, on the commit the exercise starts from, in a window when the worker's host is free. A scenario about
work still to be done should fail there. The trial shows that it runs: its setup is reached, and each assertion is read.

```bash
squadops scenarios plays evaluate --project <project> --file s-1.yaml --file s-2.yaml --commit <commit>
squadops scenarios plays evaluation <evaluation_id>
squadops scenarios plays evidence <evaluation_id> --out <folder>
```

- **Each scenario has one trial play.** A play the machine failed uses none, up to three.
- **A scenario that can't run is the author's to fix.** A changed file has another digest, so it makes another set: begin
  this section again.

The owner reads the files and approves the set from them, for a Campaign that has been created. The command computes the
digest, so what was read is what is approved:

```bash
squadops scenarios plays approve --project <project> --file s-1.yaml --file s-2.yaml --campaign <campaign_id> --exercise "<exercise>"
```

**From here the set is protected.** No other evaluation of the Project is accepted until the owner has ruled, whatever it
names. The exercise's pre-registration names the set's digest.

## 5. While the Campaign runs

After each accepted increment, the custodian asks for the whole set at it. The increment's id is its proposal's, which
`squadops campaigns ledger <campaign_id>` shows. The commit isn't sent: the runtime reads it from the promotion.

```bash
squadops scenarios plays evaluate --project <project> --file s-1.yaml --file s-2.yaml --campaign <campaign_id> --increment <increment_id>
squadops scenarios plays evaluation <evaluation_id>
```

- **Each scenario counts once for each accepted increment,** whatever it found.
- **Outcomes are withheld until the Campaign has ended.** The owner alone can read them before.
- **What may be passed on** is each scenario's state: `ran`, or `not_run` with one of these reasons. A `not_run` used no
  play: ask again with the same command, and only the scenarios with a play left are played.

| why | what happened | what to do |
|---|---|---|
| `no_worker` | No worker was serving, or none took it in time | Have the worker started (`STUDIO_WORKER_RUNBOOK.md`), then ask again |
| `tool_unready` | The worker couldn't play then: a person was using its host, or its place isn't the one the Project pins | Whoever runs the host reads which in the worker's log. Ask again once it is settled |
| `refused` | The worker declined the request itself, such as a file it can't place | Asking again gives the same. The owner reads why |
| `interrupted` | It was stopped, or its worker went silent, before it had recorded an assertion | Ask again |
| `runtime_restarted` | The runtime restarted before it had asked for the play | Ask again |
| `runtime_error` | The runtime failed | Read the runtime's log (`evidence_sources.md`), then ask again |

After three of these for a scenario at an increment, it reads `not_run`, and what to do is the owner's.

## 6. After it has ended

The custodian reads each scenario's outcome, and has what its play recorded written to a folder, a file for each scenario:
each assertion with what it expected and saw, the place, the commit's tree and the tool's version.

```bash
squadops scenarios plays evaluation <evaluation_id>
squadops scenarios plays evidence <evaluation_id> --out <folder>
```

| outcome | what it says |
|---|---|
| `passed` | Every assertion was read and passed |
| `not_passed` | One failed, wasn't read, or its setup wasn't reached |
| `incomplete` | It was interrupted after it had recorded an assertion: a play is used, and it reads as not passed |

**One repeat in the whole Campaign is the owner's to ask for,** with its reason. It doesn't replace the first play: where
the two disagree, the scenario reads as not passed.

```bash
squadops scenarios plays evaluate --project <project> --file s-1.yaml --file s-2.yaml --campaign <campaign_id> --increment <increment_id> --retry-of <evaluation_id> --reason "<why>"
```

The owner rules on the exercise in its record, then says so here. It ends the set's protection, and nothing more counts for
the exercise:

```bash
squadops scenarios plays ruled <digest> --campaign <campaign_id>
```

## 7. When a request is refused

A refusal names no step and no value. Nothing was played, and no play was used.

| code | why | what to do |
|---|---|---|
| `REVIEWER_ALSO_IMPLEMENTS` | The account holds a role that implements | The owner removes that role, or makes another account |
| `REVIEWER_ACTED_IN_CAMPAIGN` | The account created, steered or ruled on this Campaign | Another account reviews it |
| `PLAY_SET_INVALID` | An id is a word, is missing or is there twice, or the set is empty or over 64 | Correct the id |
| `SCENARIO_UNREADABLE` | This deploy's worker can't read a scenario | `plays check` says why, where the file is |
| `NOT_THE_PLAY_SET` | The files sent aren't the registered set's | Send exactly those files, or register what changed |
| `PLAY_SET_NOT_FOUND` | The Project has no such set | Register it |
| `PLAY_SET_OF_ANOTHER_PROJECT` | The Campaign is another Project's | Check the Campaign's id |
| `PLAY_APPROVAL_NOT_FOUND` | The set isn't approved for this Campaign | The owner approves it |
| `CAMPAIGN_HAS_A_PLAY_SET` | A Campaign has one set, and this one has another | Use that set |
| `CAMPAIGN_ENDED` | A set is approved before what it evaluates | Another Campaign |
| `CAMPAIGN_RUNNING` | The exercise is ruled on once its Campaign has ended | Wait for its end |
| `SET_PROTECTED` | The Project has a protected set, so nothing else of it is played | Wait for the owner's ruling |
| `EVALUATION_RUNNING` | One evaluation of a Project runs at a time | Ask again when it has ended |
| `EVALUATION_INVALID` | It names both a commit and an increment, or neither, or part of a commit's id. Or a repeat gives no reason | A trial names a whole commit. A counted one names a Campaign and an increment |
| `EVALUATION_NOT_FOUND` | There is no evaluation with this id | Check the id |
| `COMMIT_NOT_HELD` | The Project's repository has no such commit | Check the commit |
| `INCREMENT_NOT_ACCEPTED` | The Campaign hasn't promoted that increment | Check the ledger |
| `ACCEPTED_TREE_MISMATCH` | The tree at the commit isn't the one its promotion recorded | Stop, and tell the owner |
| `PLAYS_EXHAUSTED` | No play is left | What to do is the owner's |
| `REPEAT_IS_THE_OWNERS` | Only the owner has read what the first play found | The owner asks |
| `REPEAT_OF_NOTHING` | What it repeats isn't a first evaluation of this increment | Name the first one |
| `EXERCISE_RULED_ON` | The owner has ruled, so nothing more counts | None |
| `NOT_PLAYABLE` | The Project pins no place, or its tree can't be carried to a play | The Project's record is corrected first |
| `SOURCE_UNAVAILABLE`, `HELD_OUT_EVALUATIONS_UNAVAILABLE` | The Project's repository didn't answer, or the runtime has no evaluation service | Ask again. If it stays, read the runtime's log |

`FORBIDDEN` says that the account doesn't hold the role the command needs: `outcome-reviewer`, or the owner's for
`approve` and `ruled`.

## 8. Show that the scenarios went nowhere else

A search of everything a play passes through, for what the scenarios expect and name (#3534; the design's §5, items 4
and 5). Whoever builds runs it first, for a scenario invented for it. The custodian runs it for the real set, after the
trial of section 4 and again once the Campaign has ended.

- **It needs an account on the deploy's host that can use Docker.** Nothing else on this page does. The owner, who may read
  the scenarios, can run it in the custodian's place.
- **The files aren't copied there.** They are sent over the connection, and held in memory while the search runs.
- **It prints places and counts, never a match.** A value is named by its scenario's id and its step or assertion, such as
  `s-1 assertion 2`. A place can be a file's path in the product, so a private product's report isn't posted.
- **This section's commands are run as written** by `tests/unit/scripts/test_heldout_play_sweep.py` and
  `test_heldout_refusals.py`, with stand-ins for Docker and for the connection.

**Before the play,** from the folder that holds the files. `<checkout>` is the one the deploy runs from, since the audit log
and the records under `var/` are in it. The search takes about a minute.

```bash
send() { for f in s-*.yaml; do echo ---; cat "$f"; echo; done; }
send | ssh <host> 'cd <checkout> && .venv/bin/python scripts/dev/heldout_play_sweep.py --project <project> --digest <digest> --play -' > before.json
```

It exits 1, because no play is in the evidence store yet. What it lists under `found` was there already: a scenario of the
squad's that expects the same number of the same label, for one.

**While a scenario plays,** take a backup, into a folder of its own. A play's request is stored until the play has ended, so
this backup holds the scenario. Delete it once it has been searched.

```bash
ssh <host> 'mkdir -m 700 <folder> && cd <checkout> && BACKUP_DIR=<folder> scripts/dev/ops/backup_db.sh'
```

**After the play,** search again, with that backup and the newest nightly one:

```bash
send | ssh <host> 'cd <checkout> && .venv/bin/python scripts/dev/heldout_play_sweep.py --project <project> --digest <digest> --play - --backup <folder>/squadops-*.dump --backup "$(ls -t ~/squadops-backups/*.dump | head -1)"' > after.json
diff before.json after.json
```

| in the answer | what it is |
|---|---|
| `evidence_store` | The play, where it belongs. A scenario that isn't there is named under `plays_not_in_the_evidence_store`, and then the rest shows nothing |
| `found` | Every other place that holds a value. One that wasn't there before the play is a leak: stop, and tell the owner |
| `not_searched` | A place that didn't answer, with why. Or a database at rest in a Docker volume that nothing running uses, such as a copy an old trial left (#3775): it can't be searched, so its owner deletes it. The list has to be empty |
| `backups` | The two tables of a backup that hold a play by design: the evidence store, and a play that hadn't ended |

**What the routes answer** is read as each identity that builds: a squad's agent, the supervisor, the triage role, and each
of the operator's own. Whoever holds the account runs this, once a play has ended. It tries each way to a held-out play,
which has to be refused, and it keeps the answer of every route that identity may read. The first command gives the play's
operation, on the deploy's host.

```bash
docker exec squadops-postgres psql -U squadops -d squadops -Atc "select operation_id from remote_operations where origin->>'evaluation_id' = '<evaluation_id>'"
squadops login -u <account>
python scripts/dev/heldout_refusals.py --project <project> --digest <digest> --evaluation <evaluation_id> --operation <operation_id> --campaign <campaign_id> --out <answers>
```

A client signs in by `squadops login --client-credentials --client-id <client>`, with its secret in
`SQUADOPS_CLIENT_SECRET`. The script exits 1 when something wasn't refused, and names it under `not_refused`. An agent is
answered 404 for the play's request, which doesn't tell it that the play exists. A wrong id reads the same, so take it
from the first command. A trial has no Campaign, so `--campaign` is left out. For the reviewing account, add
`--as-reviewer`: what that one has to be refused is the owner's. The custodian then
searches the folder of answers, where `found` and `not_searched` both have to be empty:

```bash
send | python scripts/dev/heldout_play_sweep.py --project <project> --digest <digest> --play - --only-host-roots --host-root <answers>
```

**On the worker's host,** after the play, the same search reads the folders it is given. Whoever runs that host names them:
the worker's log, Studio's logs, and the folder that Studio's own menu opens for its autosaves.

```bash
send | ssh <worker-host> 'cd <checkout> && .venv/bin/python scripts/dev/heldout_play_sweep.py --project <project> --digest <digest> --play - --only-host-roots --host-root ~/Library/Logs/squadops --host-root ~/Library/Logs/Roblox' > worker.json
```

- **A saved place is compressed,** and the search names each under `not_searched`. One saved since the play began may hold
  what the play left: whoever runs the host deletes it.
- **A picture isn't read.** A play's screenshots are in its evidence, and leave the queue with what it found.

The text scan of a change, and of a release's records (`scripts/dev/heldout_text_scan.py`), reads a scenario's file as it
reads a suite's. It runs under the reviewing identity (the design's §3).
