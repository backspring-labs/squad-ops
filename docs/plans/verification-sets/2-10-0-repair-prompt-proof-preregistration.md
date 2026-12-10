# 2.10 repair-prompt proof (#3272): pre-registration

**Status: REGISTERED when this file merges, before the run it names.** Nothing below is created or launched before
the merge. Written by the Spark lane on 2026-12-05.

**Its role: a diagnostic. Uncounted, and fault-injected by construction.** Its gates are ruled by the Spark lane
under the owner's grant of 2026-11-16 for uncounted Campaigns, as the 2.8.1 row-8 diagnostic's were. An accepted
increment here is evidence that the path ran, and no evidence about a model.

## 1. What it asks

One question, #3272's done-when as the owner ruled it on 2026-12-05 (SIP-0109 §24eo): **when a cycle's plays stop
at setup on a script error and the Campaign routes §10 row 8, does the repair cycle's developer prompt name that
error and its line?**

The 2.8.1 row-8 diagnostic (`2-8-1-row8-diagnostic-record.md` §5) answered no: its repair's prompt held no match
for the fault's error or its line, though every candidate play's log named both. SIP-0109 §24em then put each
play's script errors into a repair's brief, and §24en built the instrument that reads whether they arrived.

## 2. The run

- **The Campaign file** is the 2.8.1 diagnostic's, as it stands on main:
  `2-8-1-row8-diagnostic-campaign.yaml` (git blob `bd14eac6`). One increment, one repair cycle allowed,
  `max_elapsed_s` 14400.
- **Its proposal profile** is `campaign-increment-source-client-stops`: it declares the
  `luau_client_throws_at_start` fault and sets `max_correction_attempts: 0`, so the run's own correction can't
  repair the candidate and row 8 is reached.
- **The fault's thrown text carries the run's own mark** (`fault_injection.run_mark`, §24en): `run mark` and 12 hex
  characters of the failed run's id. A repair cycle is launched without the fault (`bound_cycles`), so the mark
  can only reach its prompt through the failed cycle's record.
- **The reader** is `scripts/dev/repair_prompt_proof.py --failed-run <run> --repair-run <run>`, run where the
  deploy runs. It prints counts, offsets and lengths, and never a file's name or a prompt's text.

## 3. Before launch

Each is read at launch, never assumed. The run doesn't start until all hold:

1. **The product declares its place's states** (`.squadops/place_states.json` at the pinned commit). Without it a
   proposal fails before its generation is spent (SIP-0117 R5.39). Declaring them is a write to the product, which
   is the owner's.
2. **The MacBook lane says its worker is ready,** and the Mac is unlocked and idle.
3. **The deploy carries the instrument:** `verify_loaded.py` reads `3272-thrown-error-carries-the-runs-mark` ok,
   with no loaded check failing.
4. **The Spark's remote execution is bound** (`runtime_api`) for the window, and the box holds no other work.
5. **The objective's line isn't in the product's baseline already.** If it is, the Campaign file's objective is
   replaced by another static HUD line before launch, by an amendment to this file.

## 4. The predictions

Written in SIP-0109 §24en on 2026-12-04, before any launch, and numbered here:

| | The prediction | Read from |
|---|---|---|
| **P1** | Every candidate play of the failed cycle reads `setup_failed`, and each one's script errors include one whose message holds the run's mark | `remote_operations`, by the reader |
| **P2** | The Campaign routes §10 row 8 and launches one repair cycle, with no fault declared | the Campaign's control log |
| **P3** | One developer prompt of the repair run holds the mark, the file and the line of each marked error | `authoring_envelopes`, by the reader, which exits 0 |
| **P4** | The repair cycle's plays execute: none reads `setup_failed` | `remote_operations` |

**What answers the question:** P1, P2 and P3 together. **#3272 closes when they hold.**

**What counts against:**
- **P3 fails where P1 and P2 hold:** the brief didn't carry what the plays named. #3272 is not met, and the cause
  is read from the brief's rendering before anything is rerun.
- **P1 fails:** the fault didn't fire, or the provider's reading named no script error. The run can't answer the
  question. It is read (SIP-0117 R5.32's attribution, the worker's log) and run again once.
- **P4 fails:** recorded as a finding. It doesn't decide #3272: the repair's own candidate is a model's work.

**Not predicted, and reported as read:** whether the increment is accepted, and how many attempts each task took.

## 5. What it doesn't show

- **The done-when's second clause,** as #3272 was filed: a repair cycle "run with the fault left in its own
  candidate" fixes it. A repair builds afresh on the increment's bound baseline, with the failed cycle's record as
  its brief and none of its files. A fault is in a repair's candidate only when the model writes it again, so that
  clause measures a model, and no planted fault stands in for it. The owner dropped it from the done-when
  (SIP-0109 §24eo).
- **A script error nobody planted.** The marked error is one line at the top of a client script. A real error
  deeper in a require chain is carried by the same path, and isn't run here.
- **Whether the repair used what it was told.** The reader shows the prompt held the error. It doesn't show the
  model read it.

## 6. How it's run and read

- **Launches:** at most two. The 2.8.1 diagnostic took two. The record says how many this took and why.
- **No abort on a guess.** Before any abort, both evaluations are read: `remote_operations` for the plays and the
  worker's log. An overdue ruling bound doesn't park the run.
- **Non-execution is counted beside failure:** the record gives each play's status and, for a play that didn't
  execute, its reason.
- **The record** is `2-10-0-repair-prompt-proof-record.md`, with the reader's output as printed, the Campaign's
  and both runs' ids, the deploy, the worker's pin, and each prediction as held or not.
- **Private product:** the Campaign's records hold the product's file paths. The record gives counts, offsets and
  lengths only, as the reader prints them.

## 7. Amendments

### 7a. No states are declared anywhere, so the proposal's map is the start of a play (2026-12-05, before any launch)

**What changed since this was registered.** §3's first condition was that the product declares its place's states
in its own repository. The owner ruled the same day that no SquadOps file is stored with the product: a place's
states are kept with the Project, and a Project that declares none is mapped at the start of a play (SIP-0117
R5.46, R5.47). This product's Project declares none.

**§3's first condition is replaced by:** the deploy carries R5.46 (`verify_loaded.py` reads
`3443-place-states-are-the-projects` ok), and the MacBook's worker is registered on a commit that holds R5.47, so
it accepts a start read that asserts nothing. Nothing is written to the product.

**What this makes the run, besides #3272's proof.** It is the first proposal on either lane's box to run with a
place map. Three readings are taken on it that decide nothing for #3272, and are reported beside P1 to P4:

| | The reading | Whose it is |
|---|---|---|
| **M1** | The proposal's inputs carry a place map of the start of a play, and its provenance says the provider's own start of a play is how its start was known | #3443's last done-when |
| **M2** | Every GUI-state check the proposal's scenario authors reads under a root the map names | SIP-0118 R5.12's owed live read |
| **M3** | None of the five invented example names (R5.12) appears in what the proposal authored | SIP-0118 R5.12's owed live read |

**What counts against, for these:** M1 failing means the map didn't reach the proposal, and the run stops there as
infrastructure, so P1 to P4 aren't read either. M2 or M3 failing is recorded on #3410's record and doesn't decide
#3272.

**A limit the map carries.** An undeclared start is the moment the session's player has a character on the client.
A title screen may not have built the HUD by then, so the map may not hold the path the objective's line lands on.
A scenario that reads past the map names what it adds (R5.39). If the proposal is refused at that seam, the record
says so and the launch counts as one of §6's two.

### 7b. The first launch ended before any candidate played; a launch now reads the worker's window (2026-12-05, before the second launch)

**The first launch, as read.** Campaign `cmp_87f7a9074028`, created 14:10:07 ET and started 14:10:19 ET on
2026-12-05 by the Spark lane as `squadops-supervisor`. Deploy `dep_01f0c055c67d` on cb1f00b6; the MacBook's worker
on e46f587f, whose lane gave its go from a reading at 14:09:53 ET (registered, unlocked, idle, on AC).

| Time (ET) | What happened |
|---|---|
| 14:10:20 to 14:11:56 | The map's start read completed on the worker: no record, 4 evidence items |
| 14:15:50 | The proposal reached the increment gate, version 1 |
| 14:18:41 | The Spark lane approved it, by the bar of the 2.8 demonstration's amendment 12e. Its notes are on the ruling |
| 14:29:00, 14:29:06 | Both baseline plays settled `not_executed`: the worker's front check refused them, "the time is outside the worker's declared window" |
| 14:29:11 | The Campaign read that as the environment's (§10 row 10) and launched its one retry cycle |
| 14:39:43, 14:39:50 | The retry's two baseline plays were refused the same way |
| 14:39:52 | The Campaign escalated (§10 row 11) |
| 14:40:30 | The Spark lane aborted it, as `squadops-supervisor`. An intervention, and the first of §6's two launches |

**What was read.** M1, M2 and M3 hold (7a): the proposal carried a start-only map; all 8 of its GUI-state
observations read under roots the map names, 6 on paths it holds and 2 on the element the change adds; none of the
five invented names appears. **P1 to P4 were not reached:** no candidate was built or played, so the launch says
nothing about #3272's question.

**Non-execution, by reason:** 4 plays asked for, 4 not executed, all for the worker's declared window. 1 state
read asked for, 1 completed.

**Why it stopped.** A scenario that clicks acts through Studio's input, and the worker lets input through only
inside its declared window (SIP-0117 R5.37, condition 1). The window in the worker's settings was a week old. Its
values are the owner's to declare (the 2.9 plan's D16), so neither lane could open it. The start read passed
because it acts through no input. Neither lane's launch reading named the window: the MacBook lane's go read the
worker's registration and the Mac's lock, idle time and power.

**§3 gains a sixth condition:** the worker's declared window covers the run's budget from the moment of launch,
read from the worker's settings by its lane at launch, with its two times in the go. Three hours is asked for.

**The second launch** is a new Campaign from the same file, under the same predictions. It is the last of §6's
two.

### 7c. The reader looked for the run by its whole id, where its tasks carry a shortened one (2026-12-06, after the second launch ran, before its record)

**The second launch ran to its end.** Campaign `cmp_3293974ea722`, started 11:59:31 ET on 2026-12-06 inside the
worker's declared window (11:55 to 14:00 ET), completed in success at 12:36:43 ET. Twelve plays were asked for and
twelve executed. The record gives the rest.

**The reader, as registered, exited 1.** It counted no play for the failed run. That was the reader's own lookup,
not a reading of the plays:
- A task's id holds the run id's first twelve characters: `run_` and eight of its twelve hex digits.
- The fault writes its mark from a task's id, so the mark is of that shortened id. A play is stored under a task's
  id too.
- The reader took the whole run id from its command line for both: its selection matched no play, and the mark it
  looked for was one no error carried.

**What is corrected** (SIP-0109 §24eq): the reader takes the run id as its tasks carry it, for the mark and for
the selection. The three things it looks for, the distance a line number may stand from its file, and its exit
rule are unchanged.

**What is not changed.** §4's predictions, and the stored records. There is no third launch: §6 allows two, and
both are spent. The corrected reader reads the records the second launch left.

**The order things were seen in,** since the reader was corrected after the run:
1. The registered reader ran on the finished Campaign's records and exited 1, counting no play.
2. The plays' stored results were then read by hand: each play's assertion outcomes, its script errors, and the
   mark each error carried. That is where the two forms of the run id were found. The marked error was seen in
   the first candidate's plays at this step, before any correction.
3. The reader was corrected.
4. The corrected reader was run on the same records. Its output was first seen after the correction.
5. The repair prompt's text around the reported offsets was read by hand, after step 4.

Had the corrected reader shown nothing, or the hand reading disagreed with it, the record would say so and
#3272 would stay open: both launches are spent, and §4's "what counts against" stands as written.

**Why this is a correction of the instrument and not of the result.**
- The defect is in how the reader finds a run. It decides nothing about what a prompt must hold.
- It failed closed: it counted nothing, so it could not have read a proof that wasn't there.
- The reader's tests gave it a run id whose two forms were the same, and its query had none. Both have tests now
  that build a task's id with the framework's own builder.
- The plays and the prompt were also read by hand, apart from the reader, and the record gives both readings.

**P1's reach, made exact.** The reader reads the failed run's own plays, which are stored under its tasks' ids. A
Campaign's criterion plays on the same candidate are stored under the Campaign and the proposal, with no run in
their id. The record reads those by hand and says so.

**Who ruled:** the Spark lane, which wrote the reader and ran the proof. The MacBook lane was asked to read this
amendment and the reader's change before #3272 closes.
