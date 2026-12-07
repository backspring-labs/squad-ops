# 2.10 certification: pre-registration

**Status: REGISTERED on its merge, 2026-12-07.** The owner adopted it that day, in the Spark session: asked to
approve the three held-out scenarios and to adopt this file, they answered "Approved go". §14 is empty: each
row says how it was supplied. The MacBook lane read it at `bb43d23c` the same day, and its corrections are in.
The counted Campaign launches after the merge (§17, amendment 1). Until that merge this was the Spark lane's
draft, and the shakeouts and rehearsals it records (§11) ran before it registered, as uncounted runs do.

**Written by the Spark lane** on 2026-12-05, from the adopted plan's §3 (`docs/plans/2-10-0-plan.md`) and the
owner's rulings of 2026-11-29 and 2026-12-05. The MacBook lane reads it before it merges, and supplies what only
its host holds.

## 1. What it counts

The 2.10 claim (the plan's opening):

> **A supervised Campaign makes three consecutive useful improvements to a private copy of a Roblox game:**
> - at least two change gameplay, not only displayed text, and one of them extends an earlier accepted increment;
> - each is verified by play and replayed against the earlier increments' frozen criteria;
> - a seeded gameplay defect is recovered through the intended path;
> - every failed attempt, return, repair, escalation and intervention is on the record.

**The claim's first two lines are read on the counted Campaign alone** (§7), on one final deploy (§5). Its
third is read on a Campaign of its own (§8), because a cycle that declares a fault is a diagnostic. The
rehearsals before them (§11) are uncounted, and their outcomes are reported beside them.

**The lines of the claim, and what reads each:**

| Line of the claim | Read by |
|---|---|
| Three consecutive useful improvements | The counted Campaign's three accepted increments (§7), and the independent review's play (§10) |
| At least two change gameplay, and one extends an earlier one | Each increment's stated player outcome and footprint, classed before development by §7's rule |
| Each verified by play and replayed against the earlier criteria | Each increment's plays: its own named checks on the baseline and the candidate, and every earlier accepted increment's frozen criteria on the candidate |
| A seeded gameplay defect recovered through the intended path | The seeded-defect Campaign (§8), labelled apart from the counted one |
| Everything on the record | §12 |

**What the claim is not.**
- **Not a reliability claim.** One Campaign on one game says the path can do this once. Largely unattended
  operation waits for further independent Campaigns, each pre-registered, with at least one on a second game (the
  plan's D3).
- **Not a claim about a new model or engine.** The stack is Phase 0's, kept as it was (§5).
- **Not shown by tests.** Passing framework tests don't show that the game improved.

## 2. The order

1. **The prerequisites** (§3), each read and recorded.
2. **The final deploy** (§5), once every prerequisite's code is on main, and the worker on the same commit.
3. **The opening checks** (§4), each recorded with its time.
4. **The rehearsals** (§11), uncounted, until one passes whole with no new seam finding.
5. **The sitting** (§9): the cases that need a person at the Mac. Not held, by the owner's ruling of 2026-12-07.
6. **The counted Campaign** (§7). No cycle of it declares a fault.
7. **The seeded-defect Campaign, then the R5.38 diagnostic** (§8), each labelled apart, after the counted
   Campaign so that neither can change it.
8. **The independent review** (§10).
9. **The record** (§12), with a disposition for each line of the claim.

**A deploy that a rehearsal's finding changes is superseded.** The fix merges, the deploy is rebuilt from main, the
opening checks are read again, and the rehearsal runs again. Nothing counted runs on a superseded deploy.

## 3. The prerequisites

Each is read on main before the final deploy, and recorded with what was read:

| Prerequisite | Where it stands on 2026-12-05 |
|---|---|
| Phase 0's decision, with the stack it selects pinned (the plan's §3) | Ended at the owner's decision to keep the 27B on TensorFold 0.6.6. The recipe is §5's |
| The three 2.9.1 worker changes (#3298, #3303, #3313), qualified together on main | Shipped in 2.9.1, and all three were in the worker's qualification of 2026-12-04. A qualification-scenario play on the final deploy's commit is read at the opening checks (§4). If adapter code changes before the final deploy, the MacBook lane requalifies on it |
| A front reading can be tied to its play (#3303's remainder) | #3303 is closed |
| Item 12: a lesson's drafting and replay cases are kept apart from the cases it is measured on, and what it would contaminate is left out of the figure (SIP-0110 §5as) | Shipped (#3374). #3297 stays open for one ask the plan's item 12 doesn't make: a lesson's literal values checked against open items when it is drafted or approved. At launch the counted Project holds no approved lesson (§5) |
| A proposal reads a map of the place (SIP-0117 R5.39, R5.46) | Read live on 2026-12-05: a start-only map reached a proposal on the Spark, and its GUI-state checks read under the map's roots |
| A scenario that holds a key (SIP-0117) | Proved live on Studio 0.749 by the MacBook lane on 2026-12-05 |
| A Campaign-level repair is told what stopped the failed cycle's plays (#3272) | Closed on 2026-12-06: the played proof's second launch held its four predictions (SIP-0109 §24er) |
| The headline's other items (1 to 4, 6 to 11) | Closed. Item 5 closed on its 2.10 part on 2026-12-06 (SIP-0118 R5.21); what it left is #3464 and #3462, which the certification doesn't use |

**Item 5's remainder is not a prerequisite.** A squad's client specs under the framework's own runner aren't
asked of a squad: nothing asks a test task for one, and the owner placed that design in 2.11 (SIP-0118 R5.21,
#3462). The certification's QA writes the headless specs the product's own runner collects, as 2.8's did.

## 4. The window

**The window is the owner's to declare.** The owner names it to the MacBook lane, in that lane's session, and the
dedicated window's values in the worker's settings are written on the owner's own word (the 2.9 plan's D16). No
lane writes them unasked.

**It is sized before it is declared** (§13): the counted Campaign's budget, the seeded defect's repair, the R5.38
diagnostic and a margin.

**Checks before anything plays, each recorded with its time (ET):**

1. **The worker's declared window covers the run's budget from the moment of launch.** The MacBook lane reads it
   from the worker's settings and gives its two times in its go. On 2026-12-05 a diagnostic's plays were refused
   for a window a week old, which neither lane's launch reading had named.
2. **Remote execution is bound.** The Spark's `SQUADOPS__REMOTE_EXECUTION__PROVIDER` is `runtime_api` for the
   window and its rehearsals, and is set back to `none` when the window closes. The window is the declared span
   (§14), which runs over several days: so at its end, or at the cut, whichever is first, and never at a night's
   end.
3. **What loaded.** `verify_loaded.py` reads every row ok on the final deploy, and the deploy record's id is
   written into the window's record with its commit.
4. **The worker is serving, on the deploy's commit.** `squadops workers list` shows the MacBook's worker online,
   serving `roblox-studio` `play_scenario` and `read_place_state`, and the MacBook lane names its session and
   commit.
5. **The Studio the worker is proved on is the one running.** The pin, as the MacBook lane holds it on
   2026-12-05:
   - Studio `0.749.0.7491426`, channel `production`;
   - tools `41:12cc39229730ebbf25260a0638a24c483e861eedbdb0824dbe256ae3320cd288`, in SIP-0117 R5.45's form: every
     tool's name, and the definitions of the tools the worker calls;
   - the qualification record `5eed674b31369e166515ba1fa853fcdb04c180c690e16532de1744e37d2ea031`, schema
     `squadops.studio-qualification/3`, recorded 2026-12-04, passed;
   - the qualification scenario, frozen digest
     `sha256:4c660da51d2b6aa81a1fe8e5a9f0d42504a45540e293bbab5087eb364688bf93`. Its content is the product's and
     is not reproduced here.

   The worker's start resets the tool and relaunches Studio, and each play checks the proof, so a called tool
   that changed refuses the first play as not proved. A pin that moves before the window is written here as an
   amendment (§17). A qualification-scenario play on the final deploy's commit is read here, before the first
   Campaign.
6. **The Mac is unlocked, idle and on AC,** read by the MacBook lane at launch with the time of each reading. The
   reading is recorded. What protects each play is the worker's own front check (SIP-0117 R5.37): before every
   play that has an input action it reads the window, the lease, the idle counter (at or over its threshold, 300
   s), the lock and the console session, and the idle counter again; just before the first input action it reads
   the lease and the window again; and before every input action, the lock.
   - **A person at the Mac within five minutes of an input play gets that play refused,** `not_executed`. §12
     counts it as non-execution, never as the squad's failure.
   - **What the check doesn't see:** a person who arrives during a play without locking the screen. The idle
     counter isn't read after the activation. So the record says who was at the Mac through the run.
   - **A play with no input action,** such as a place map's start read, reads none of these.
   - **A launch in the day needs the Mac left unlocked and unused.** A locked screen refuses every input play, and
     any input at the Mac holds the next input play for 300 s. Using or locking the Mac is safe: each refused play
     is non-execution (§12). But a run that is interrupted often may not finish in its budget. The idle-locking
     screen saver is off (the owner's setting of 2026-11-19), and the MacBook lane's session holds the Mac awake to the
     span's end (a `caffeinate` it started on 2026-12-06 at 21:21 ET, which ends sooner if that session ends).
     Its §4 readings say whether the hold is still running.
   - **A window value the worker can't read stops every input play,** refused as `window_unreadable` until it is
     fixed (the MacBook lane's reading of its own code).
7. **The box holds no other work.**

**When the window closes:** at its declared end, or at the first thing that needs the owner outside the sitting.
The provider goes back to `none`. A Campaign still running at the close is aborted by the supervisor, which is an
intervention (§6), and its increment is reported as not completed.

## 5. What it runs on

- **The deploy:** one final deploy of main, named by its deploy record's id and commit when it is made.
- **The stack:** Phase 0's, kept. The 27B on TensorFold 0.6.6, by production's recipe
  (`infra/tensorfold/recipes/candidates/qwen27b-nvfp4-parallel2.yaml`), frozen. The recipe's sha256 and the
  effective configuration the engine reports are written into the record (SIP-0113 §10af).
- **The squad:** `game-dev-roblox`, under the `game_dev_roblox` development profile.
- **The game** (the plan's D3): a fresh private copy of Tower Ascension, registered as a new Project. Its
  repository holds no SquadOps file placed there for this run.
  - **Registered on 2026-12-06 as `prj-z-tower-cert-2-10`:** a private repository holding the earlier copy's main
    at `0beaac09`, the commit the worker's qualification and the place's readings are known at, with nothing
    added. Development Configuration revision 1 is the earlier Project's revision 3, reserved paths included. Its
    baseline was captured the same day: `luau_tests` PASS.
  - **The rehearsal copy** (§11) is `prj-z-tower-rehearsal-2-10`, made the same way from the same commit.
- **The goal set:** one the squad hasn't seen, registered by the owner (SIP-0115). §14.
- **The place's states:** the Project's Development Configuration declares the states past the start that the
  increments need, registered by the owner (SIP-0117 R5.46). With none, the map is the start of a play alone, and
  an increment whose outcome shows only past the title screen is proposed against a map that doesn't hold it.
  §14.
- **The lessons:** none. Lessons are matched by Project, so a fresh Project holds no approved lesson, each cycle's
  snapshot is empty, and the first-pass figure (§12) has no exclusions: its count is the proposals. This is read
  from the Project's lessons at launch. If the owner carries a lesson into it, SIP-0110 §5as applies and this
  file says so by an amendment before the run: a lesson approved before its replay cases were recorded is left out
  as `replay_cases_unknown`, and every proposal it is supplied to drops out of the figure.
- **The supervisor:** the operator's API client (SIP-0115), signed in as the `campaign-supervisor` role. Neither
  lane. §6.
- **The worker:** the MacBook's, with Studio on the pinned channel. §4.

**Held-out separation.** The held-out scenarios (§10) are outside the repository, the Project's record, the
product and every agent's container. The squad sees a goal, never a held-out step or check.

## 6. The supervisor's authority (the plan's D5, ruled 2026-12-05)

The owner ruled these on 2026-12-05, in the Spark session, on the Spark lane's recommendation of the same day.
From here they are this file's, and are amended here.

- **What the supervisor rules.** Each is a permitted action and no intervention:
  - at the increment gate, it approves a proposal, returns it for revision, or rejects it;
  - it starts, pauses and aborts a Campaign, and resumes its own pause.
- **The bar for a ruling** is the 2.8 demonstration's amendment 12e, as 2.9 used it:
  - it approves a proposal whose named assertions fail on the baseline and can pass only when the increment works;
  - it returns one whose check would pass on broken work, naming the defect;
  - before it rules, it reads each scenario for the three shapes that end an increment at its baseline read (a
    named assertion using `not_equals` on the element the change adds; a setup action that needs that element; a
    precondition on that element), and each literal path in the footprint and the criteria against the baseline
    tree and the place's map;
  - each ruling's notes stand alone: they say what was read.
- **A rejection is the supervisor's here.** In 2.8 it stayed the owner's. The window runs without the owner, so a
  rejection that waited for them would stop it. Each rejection is recorded with its reason, and counts against the
  proposals approved on the first pass.
- **What stays the owner's:**
  - resuming an escalation, a limit's pause or the owner's own pause (`campaigns:control`, which the supervisor's
    role doesn't hold);
  - approving a lesson or a held-out scenario;
  - anything published or merged outside the Campaign's branch;
  - any amendment to this file.
- **The escalation boundaries.** The supervisor escalates, and never works around: anything that needs a
  permission its role lacks; a change of scope or of a requirement; a declared coverage gap that covers an
  increment's main player outcome. An escalated Campaign isn't resumed inside the window: it is reported as
  escalated, and its increment as not completed.
- **How an intervention is counted.** An intervention is any action that changes a Campaign's course and isn't a
  gate ruling: a pause, an abort, a rerun, a restart of a service or the worker, the owner's resume. Each is
  recorded with its time (ET), who, what, why and which cycle, and counted in one of three columns: the
  supervisor's, a lane's, or a person's.
- **What a timeout does.** What the Campaign already does (SIP-0109 §9.2, §9.5): when a seat's ruling bound
  passes, it writes that seat's `ruling_overdue` row once for the proposal's version, stays `awaiting_ruling`, and
  nothing proceeds unapproved. A timeout never approves and never rejects. It is counted as the supervisor's
  lateness. A Campaign still unruled when the window closes is aborted by the supervisor.

**What the lanes do in the window.** They operate the two boxes: the deploy, the worker, the readings. They rule no
gate and answer no escalation. Each thing a lane does that changes a Campaign's course is an intervention in the
lane's column.

## 7. The counted Campaign

**One Campaign, three consecutive increments,** from the goal set (§5), supervised under §6.

**Each increment has,** before any development: a stated player outcome, a bounded footprint, acceptance
criteria, and the supervisor's ruling.

**The mix, read before development.** At least two of the three change gameplay behaviour, and one of those
extends an earlier accepted increment of this Campaign.
- **A gameplay increment** changes a rule, an interaction, a challenge or a progression: something the player
  does or that happens to them, with a measurable outcome. An increment whose whole footprint changes displayed
  text or layout isn't one.
- **The class is the supervisor's reading of the proposal,** written into its ruling's notes, and the independent
  review reads it again (§10).
- **If the goal set's next item would leave the mix unmet,** the Campaign still runs it. The line of the claim is
  then reported as not met. The mix is never arranged by picking items by hand.

**The checks, for every increment:**
- its criteria are frozen before development;
- each named check executes and fails on the baseline, then executes and passes on the candidate;
- every earlier accepted increment's frozen criteria are replayed on each candidate, by the same digests.

**What ends it.** The third accepted increment; the Campaign's own limits; an escalation; or the window's close.
An increment the Campaign abandons is recorded as attempted and not accepted, and counts.

**The Campaign's own limits, named before launch.** They are the first rehearsal's (§11), with three scaled from
two items to three: at most 9 cycles (the rehearsal's 6), 6 hours elapsed (4) and 18 million tokens (12 million).
The rest are as rehearsed: a proposal is revised at most twice, two proposals refused in a row end the item, an
increment gets at most one repair cycle and one retry cycle, one unaccepted increment ends the Campaign, and a
ruling is due within 30 minutes. The request profile is `campaign-increment-source`, the squad profile
`game-dev-roblox`, and the plan gate is by tier. The first rehearsal ran inside every one of these limits: two
increments in 96 minutes and 3 cycles, one of them a repair cycle.

## 8. The seeded defect, and the R5.38 diagnostic

**The seeded defect is a Campaign of its own, labelled apart.** A cycle that declares a fault is a diagnostic (the
fault registry's rule, SIP-0109 §24ep). So no increment of the counted Campaign carries one, and the third line of
the claim is read here.

**What keeps them apart is the profile and the label, and nothing else.** The verification-set driver refuses to
count a roll that declares a fault. Nothing in a Campaign's own path refuses it. The counted Campaign runs under
`campaign-increment-source`, which declares none, and the opening checks read that from its policy. The
seeded-defect Campaign's record names its profile and its fault beside every reading.

- **What it is:** a one-increment Campaign on the same copy and deploy, from a goal-set item that changes a
  rule, under the request profile `campaign-increment-source-wrong-rule`. The increment's first development
  emission has a rule's number raised by one (`luau_rule_number_off_by_one`): the candidate plays, a named check
  executes and fails with the two values, and the squad repairs it.
- **The path named here: the run's own correction** (2.9's in-run repair). A gameplay defect is a behaviour that
  plays and is wrong, so its check executes and fails. §10 row 8 is the path for a candidate the verifier
  couldn't read, and that path's evidence is #3272's proof, which is run apart from this.
- **Two conditions, read on the profile before launch:**
  - its `max_correction_attempts` is at least 1. The row-8 diagnostics' profiles set 0;
  - the fault applies to the task's first attempt only, so the correction's own emission is never injected
    again, and a Campaign-level repair or retry builds without it.
- **Seeded means the fault changed something.** The dev agent's log names the file and the line it changed. An
  increment with no rule's number to raise is left unchanged, the run reads as not seeded, and the line of the
  claim is reported as not shown. The goal-set item is chosen so that its change states a number.
- **Recovered means:** the failed check is one the seeded number breaks; the correction's repair changes the
  seeded line; the retest executes and passes; and the increment is accepted with no intervention.
- **Which check fails first** (added 2026-12-07, from the seeded-defect rehearsal, §11). The run reads the
  headless suite before it plays. Where the approved proposal holds a headless criterion on the seeded number,
  that criterion fails first and the play never reads the seeded value. The defect is still recovered as
  defined above, and the record names the check that failed and whether it was headless or played. A played
  failure of the seeded value is reported as shown only if a play read it (#3491).
- **What it is evidence of:** the repair path, once. It says nothing about how often a squad writes such a
  defect, and its accepted increment is not one of the three.

**R5.38 on the live path, as its own diagnostic** (the owner, 2026-11-29). A separate, uncounted Campaign under
`campaign-increment-source-client-stops-corrected`: a candidate's attributed setup failure is repaired in the
run, the repair is kept, and an assertion that then executes and fails is the next round's failure. It doesn't
count toward the increments.

## 9. The sitting

**The cases that need a person at the Mac** are 2.9's, since the worker's front logic (SIP-0117 R5.37) hasn't
changed since: case 3 and 3b, a person's input arriving, refused; and case 4b, a locked screen, refused and never
unlocked. They can't be stood in for: a declared user activity doesn't move the idle counter the worker reads. The
2.9 pre-registration's amendment 13g measured it (`caffeinate -u -t 1` left the counter running: 48,320.55 s
before, 48,321.66 s just after), and withdrew the stand-in. In 2.9 cases 3 and 3b were not run, by the owner's
ruling (the 2.9 cut record).

**What this file must name before it registers** (§14): the sitting's time and length, which cases it holds, and
what is recorded if nobody attends. A sitting nobody attends is recorded as not held, and its cases as not shown.

**Not held, by the owner's ruling of 2026-12-07.** Told the three cases and the time just before the first
rehearsal's launch, the owner ruled in the Spark lane's session that they are skipped ("Let's skip these
tests"). No sitting play was queued. The sitting is recorded as not held and cases 3, 3b and 4b as not shown
in 2.10 (§12, §15), as 2.9 recorded cases 3 and 3b.

**It is its own kind of evidence** (§12): the owner-present safety checks. It stands in for nothing else, and
nothing stands in for it.

## 10. The held-out scenarios, and the independent review

**Held-out scenarios.** Frozen before development, outside the repository and the squad's view, under the
held-out rules (SIP-0113 §4.1).
- **What they are: play scenarios, not an Outcome Evaluation suite.** A suite's scenario names an HTTP endpoint or
  a page, and SIP-0113 leaves a game's surface for later. So each held-out scenario here is a declaration under
  `roblox-studio/1`, the form a scenario criterion takes. This file names their count and each one's frozen digest,
  never a step or a check. A surface kind for a played product is placed for 2.11.
- **Where they are kept:** outside the repository, the Project's record, the product and every agent's container.
  Nothing puts one in a cycle, so no role is shown one.
- **Who drafts them:** the lanes.
- **Who approves them:** the owner, after having them reviewed outside (the owner, 2026-11-29). Neither lane
  approves one.
- **What they read:**
  - each expected result as a player would meet it, by steps the squad never saw, where a scripted play can reach
    it. A scenario is frozen before development, so it can act only on what today's game has. An outcome reached
    only through a control the change adds, or through play a script can't carry, is named here as unread by a
    held-out scenario, and is the independent reviewer's to read;
  - that the game still plays around what each increment touches.
- **When they run:** after the Campaign ends, on its accepted commit, as the review request's branch holds it.
  The supervisor queues one play of each through the runtime and the MacBook's worker
  (`measured_play_set.py play`, which refuses a scenario whose digest isn't the frozen one).
- **What each must show before it is frozen:** a play on the copy's baseline that reads as the scenario's author
  expects there: an outcome scenario's named check fails, and a still-plays scenario passes.
- **What the worker's Mac keeps:** the worker's log holds each played scenario's id and its set's label. Nothing
  on the Mac holds its steps or checks (the MacBook lane's reading of the log, Studio's logs and the place file,
  2026-12-06). So a held-out scenario's id and label are opaque: a number, never a word for what it checks.
  The set was first played under ids that described their checks (22:13 to 22:17 ET, three lines in the Mac's
  log). The MacBook lane read that the same evening, the ids were replaced, and the digests and readings here are
  the replaced set's.

**The set: three scenarios, drafted 2026-12-06 and approved by the owner on 2026-12-07** (in the Spark session,
"Approved go"). The owner didn't say whether an outside review came first, and this file doesn't say one did.

| Frozen digest | What kind | Read on the copy's baseline (2026-12-06, one play each, 22:48 to 22:52 ET) |
|---|---|---|
| `sha256:0ecaa735f4981de72cf1ae1b5d83805dda5265a103a0448bbc88fd4080303ef3` | still plays | completed, 3 of 3 assertions passed |
| `sha256:d25a272e6a041452b0b7c714006e74ffb6ab19d143d6a1685a695c80f824460c` | one sentence of the first result that needs no control the change adds | completed, 3 of 3 passed |
| `sha256:62b957f2cb8a136aa3424dccde7e767a77941a45c4e3f1d404add53bdef95756` | still plays, around what the second result changes | completed, 2 of 2 passed |

- **All three pass on the baseline and must pass again on the accepted commit.** None is an outcome scenario whose
  named check fails today. No such scenario could be written: each result's main outcome is reached through a
  control its change adds, or through combat, which a frozen script can't carry.
- **So no held-out scenario reads a result's main outcome.** The set reads that the game still plays after three
  increments, and one sentence of one result. The three main outcomes are read by the squad's own frozen
  scenarios, which the supervisor rules on, and by the independent reviewer's play, against a checklist written
  with the set. The third result is read by no held-out scenario at all.
- **The rule:** each is played once on the accepted commit. All three pass, or the cut record names the one that
  failed and why, and the claim's first line isn't made until the owner has read it.
- **The packet** (the scenarios, their limits, the reviewer's checklist and four questions for an outside
  reviewer) was given to the owner on 2026-12-06. It is not in the repository.

**The independent review.** A person who didn't rule the gates plays the result and reads the record. They
confirm whether each change is useful and whether the game still plays. Their name, and when they play, are §14's.

## 11. The rehearsals (uncounted)

- **What a rehearsal is:** a Campaign of the same shape on a rehearsal copy of the game, with a goal set that
  isn't the counted one, on the final deploy.
- **The exit rule, stated before the first:** one rehearsal that passes whole with no new seam finding. A finding
  supersedes the deploy (§2).
- **The budget:** four rounds. The record says how many it took, which is evidence about the path.
- **What they must exercise before the counted run:** a two-increment Campaign with a gameplay increment; a
  return at the gate and its revision; a replay of an earlier increment's criteria; and, as a Campaign of its
  own, the seeded defect's whole path once (the scenario fails on the seeded value, the correction changes the
  seeded line, the retest passes).
  - **As rehearsed, 2026-12-07** (below): each was exercised but the first clause of the last. The seeded value
    was failed by the headless criterion, which the run reads before it plays, so no play read it. The
    requirement stands as it was stated before the first rehearsal and is reported as met in part: the failing
    check is named, headless or played, the correction changes the seeded line and the retest passes; a played
    failure of the seeded value is shown only if a play reads it first (§8, #3491).
- **What they don't use:** the counted goal set, or any held-out scenario.

**Before the first rehearsal: the shakeouts.** A shakeout is the same Campaign on the rehearsal copy on a deploy
that isn't final. It is uncounted and is not one of the four rounds. Its exit rule: one item accepted on the
worker with no new finding on the path.

| shakeout | deploy | how it ended | findings |
|---|---|---|---|
| 1, 2026-12-06 21:40 to 23:23 ET (`cmp_b40cc0a621bb`) | main `e28980a3` | failure, nothing delivered. The first item's proposal was approved on the fifth proposal, after four returns. Its implementation run spent three correction rounds on one headless spec, and the Campaign's repair cycle failed the same way. No acceptance play reached the worker | the place map lists a label and not what it shows (#3480); the rails don't hold a proposal to reading every sentence of its item (#3482, not built); a fresh proposal wasn't shown where a returned one looked (#3483, fixed); a `qa.test` prompt named the plan's source file and didn't show it, so the spec's expected values were invented (#3486, fixed); a dev repair's dispute matched no failing row (#3488, not built) |
| 2, 2026-12-07 10:39 to 12:05 ET (`cmp_f3fbe4be4f87`) | main `51ad3371` (`dep_7d7ffa33f805`) | success: two increments accepted. The first item's proposal was approved on the fourth proposal (two returns, and one refused by the rails for a path the place map doesn't hold); its implementation run took eight minutes with no repair, and its headless spec was written from the file #3486's fix shows. The second item's proposal was approved on its first version; its first candidate failed its play's setup on a script error, the cycle attributed it to the change, one repair followed and the retest passed. The second increment replayed the first's scenario from the Campaign's record. 11 operations reached the worker (8 plays and 3 place-state reads), each completed; none was refused | none on the path. A ruling bar came from it: a play check that contains a number's digits on a readout holding more than one number passes on broken work, and is returned on a rehearsal or a counted run unless the proposal says what else pins the number (recorded on #3480). #3468's two live readings were taken on it |

**The shakeout's exit rule was met on 2026-12-07 at 12:05 ET.** The deploy it ran on, `dep_7d7ffa33f805` on main `51ad3371`, is the one the first rehearsal runs on.

| rehearsal | deploy | opening checks | how it ended | findings |
|---|---|---|---|---|
| 1, 2026-12-07 14:22 ET (`cmp_e04e086bf70a`) | `dep_7d7ffa33f805` on main `51ad3371` | all seven read 14:20 to 14:22 ET: window to 2026-12-13 07:00 ET; provider bound; 334 loaded, 0 not; the worker online on the deploy's commit, serving both operations; Studio 0.749.0.7491426; the Mac unlocked, idle and on AC; the box holding no other work | success at 15:57 ET: two increments accepted, with no intervention. The first item's proposal was returned twice and approved on its third version; its build took eight minutes with no repair. The second item's proposal was approved on its first version. Its first candidate's clock didn't advance; one in-run repair left it stuck, and the run ended as a plan defect at round 1 (the same check failing on two adjacent rounds with a structural candidate on both decisions: SIP-0086's rule as written). The Campaign's repair cycle then built it, and its candidate and acceptance plays passed. The second increment replayed the first's scenario from the Campaign's record, and it passed. 18 operations reached the worker, each completed; none was refused and none raised a script error. The Campaign's branch holds no scenario file (#3468's reading) | none new. The two returns are the known gap that the place map doesn't show what a label says (#3480). The approval of the first item's third version passed over one shortfall, said in its notes: the item's first sentence is quoted after no criterion's `Reads:`, though the headless criterion reads it (#3482 is the rail that would hold it) |

**The rehearsals' exit rule was met by the first, on 2026-12-07 at 15:57 ET:** it passed whole with no new seam finding. What it exercised: a two-increment Campaign whose first increment changes a rule's number; a return at the gate and its revision, twice; a replay of an earlier increment's criteria; and, unplanned, a failed implementation run recovered by the Campaign's repair cycle. The seeded defect's path is rehearsed next, as a Campaign of its own.

**The seeded-defect rehearsal** (`cmp_abdbbe73d5e2`, 2026-12-07 16:02 to 16:45 ET, a diagnostic under
`campaign-increment-source-wrong-rule`, on the same copy and deploy; opening checks read 16:01 to 16:02 ET).
It closed in success with one increment accepted and no intervention. Its proposal was returned twice and
approved on its third version.
- **Seeded:** the dev agent's log names the fault as applied to the first development emission and the line it
  changed. The emission held the rule's number raised by one.
- **Recovered, by the headless criterion and not by a play:** the approved proposal held a play scenario and a
  headless criterion on the same number. The run reads the headless suite before it plays, so that criterion
  failed first, with the two values. One development repair changed the seeded line, the suite's retest passed
  2 of 2, and the candidate and acceptance plays then passed on the repaired tree.
- **Not shown:** the scenario failing on the seeded value. Three plays reached the worker (baseline, candidate,
  acceptance), each completed, and the only failing one was the baseline's. §8 says how this is read (#3491).

## 12. What is reported

**Three kinds of evidence, kept apart in the record.** None stands in for another:
1. the owner-present safety checks: the sitting (§9);
2. the supervised autonomous run: the counted Campaign (§7, §8);
3. the independent review after it (§10).

**The record holds** every attempted increment, including abandoned ones; every failed Campaign; and every
return, correction, repair, regression, escalation, timeout and intervention.

**What is tracked:**
- accepted useful increments, against those attempted;
- the proposals approved on the first pass;
- baseline discrimination (each named check failed on the baseline) and broken-build detection;
- whether repairs succeeded, and whether escalations were correct;
- end-to-end time, and Studio plays per accepted increment;
- regressions, unverified coverage and unresolved gaps;
- interventions, in three columns: the supervisor's, a lane's, a person's;
- the improvements a player can see, as shown.

**Non-execution is counted beside failure.** Every play that didn't execute is listed with its reason. On
2026-12-05 four plays were refused by the worker's window, and none was a failure of the squad's work.

**A disposition for each line of the claim:** met, not met, or not shown, with its evidence.

**A private product.** The record gives counts, ids, times and digests. It names none of the product's paths,
texts or values.

## 13. Sizes

From 2.9's timings and the plan's §3:
- **One increment:** 25 to 40 minutes. **Two:** 80 to 90 minutes, with one return at each gate.
- **Three increments:** 3 to 4 hours with returns, by the plan's budget. **The seeded-defect Campaign and the
  R5.38 diagnostic:** one increment each, with a correction. The independent review's play is after them.
- **Each place map read:** one play for each declared state, read again on each new baseline. On 2026-12-05 the
  start's read took 96 seconds. With two states declared past the start, each new baseline costs three reads, each
  about that long plus its route.
- **The window asked for:** six hours for the counted Campaign and the two labelled Campaigns, and a separate
  sitting.

## 14. What was to be supplied before this registered

**Every row is supplied.** Each says how.

**The owner, 2026-12-06, in the Spark session,** asked the Spark lane to do each row it can do itself and to
bring them only what it can't. The rows read as they stand after that.

| What | Who | Where it stands |
|---|---|---|
| The fresh copy of the game, registered as a Project | The Spark lane | Done 2026-12-06: `prj-z-tower-cert-2-10` (§5) |
| The rehearsal copy | The Spark lane | Done 2026-12-06: `prj-z-tower-rehearsal-2-10` (§5) |
| The goal set the squad hasn't seen | The MacBook lane drafts it, as it drafted 2.8's: outcomes with no method, from the game's own planning documents. The Spark lane, which operates the squad, reads it and registers it. The owner is shown its items outside the repository and may refuse any. Neither lane invents a game rule: if the documents hold no outcome that extends another (§7's mix), that one is the owner's to supply, or the line is reported not met | Registered 2026-12-06 as `prj-z-tower-cert-2-10`'s goal set revision 1: three items in the draft's order, two that change gameplay and one that changes a display. The game's documents hold no outcome that extends another, so that line of §7's mix is reported as not met and no rule is invented for it: **the owner's ruling of 2026-12-06, in the MacBook lane's session ("yes")**, on both lanes' recommendation. The owner was shown the items the same day, in the Spark session |
| The rehearsals' goal set | The Spark lane wrote it; the MacBook lane read it | Registered 2026-12-06 as `prj-z-tower-rehearsal-2-10`'s goal set revision 1: two items, one that changes gameplay and one that changes a display. The game's documents hold no open proposal past the counted set's three, so the gameplay item takes up the game's own earlier value for one rule, read from its config's note, and the display item is one the owner approved for the earlier copy on 2026-11-17. It uses none of the counted set's outcomes |
| The place's states past the start, registered in each Project's configuration | The MacBook lane's declaration of 2026-11-29 (a `ready` reading and two states), registered by the Spark lane on the owner's instruction above. The owner hasn't read it: SIP-0117 R5.46 has a declaration reach a Project when its owner registers it, so adopting this file adopts that registration, and refusing it takes the revision back out | Done 2026-12-06: configuration revision 2 on both Projects. It parses under main's reader, and each name it reads is in the source at `0beaac09` |
| The held-out scenarios: drafted, reviewed outside, approved | The lanes draft; the owner has them reviewed outside and approves. Neither lane approves one | **Drafted, played on the baseline and frozen 2026-12-06** (§10): three play scenarios, each digest in §10, each passing on the copy's baseline. The packet went to the owner that day. **Approved by the owner on 2026-12-07, in the Spark session ("Approved go").** The owner didn't say whether an outside review came first |
| The seeded gameplay fault and its request profile (#3452, SIP-0109 §24ep), on main and deployed; its whole path shown at a rehearsal | The Spark lane | The fault and the profile are on main (#3453, 2026-12-06) and deployed. **Shown at the seeded-defect rehearsal on 2026-12-07** (§11): seeded, caught by the headless criterion, repaired on the seeded line, retested, accepted. A play failing on the seeded value was not shown, and §8 says how that is read (#3491) |
| A Campaign's contribution carries no SquadOps scenario file into the product (#3468; the owner's ruling of 2026-12-06), on main and deployed before the counted Campaign, since its contribution is what the owner would merge | The Spark lane | **Built 2026-12-06 as SIP-0109 §24es (pull request #3476, in review):** a scenario's declaration is read from the approved change request and written into no tree the product is contributed from. **Done:** merged 2026-12-06 (#3476) and in the final deploy. Read on the first rehearsal's branch on 2026-12-07: its tree holds no file under the scenario directory, and its second increment replayed the first's scenario from the Campaign's record (§11; both readings are on #3468). The issue closes with its ledger row after the counted run, since nothing merges to main's code or ledgers between the final deploy and that run |
| The window: its nights and hours, for the rehearsals and the counted run | The owner, to the MacBook lane in its session (§4) | **Written 2026-12-06 21:20 ET, on the owner's word in the MacBook lane's session ("Yes go"):** one span, 2026-12-06T21:20-05:00 to 2026-12-13T07:00-05:00, with no daily hours. The worker restarted at 21:21 ET and the MacBook lane names its session and commit in each go (§4). This supersedes the two rulings before it the same day: nightly, 23:00 to 07:00 ET, and then "Days are open", which allowed a launch at any hour the declared window covers. The daily-hours setting built for the nightly ruling (#3466) is not used by the certification, and its change to the adapter merges after the counted run, so the worker certified is the one rehearsed (§3). #3478 and #3485 change the Studio adapter and the held-out play tool too; they merge after the counted run and after the held-out plays (§10), so both run on the rehearsed worker. The counted run's time is named here by an amendment before it |
| The sitting: its time and its length, and what is recorded if nobody attends (its cases are §9's) | The owner | **Ruled 2026-12-06, in the MacBook lane's session ("yes"):** 15 minutes at the Mac on the first rehearsal evening, before that night's window opens, so it holds no counted play. Input at the Mac holds the next input play for 300 s. A sitting nobody attends is recorded as not held, and its cases as not shown (§9). **After the window was widened the same day:** the sitting is held before the first rehearsal's launch, at whatever hour that is, and the Spark lane tells the owner the time when the launch is set. **Ruled 2026-12-07, in the Spark lane's session:** the sitting is skipped; it is recorded as not held and its cases as not shown (§9) |
| The independent reviewer, and when they play | The owner | **Ruled 2026-12-06, in the MacBook lane's session ("yes"):** the owner, the day after the counted run. Under §6 they rule no gate. Their approval of the held-out scenarios is a separate act |

## 15. What the evidence doesn't cover

- **A second game, or a second Campaign on this one.** §1.
- **A game with no title screen, or one whose GUI is built late.** The place's map is read at the states this
  Project declares.
- **Multiplayer.** A criterion that needs more than one client is a declared gap (item 7).
- **Client code headless.** §3.
- **The seeded defect's kind.** One fault, one increment.
- **A played failure of a seeded value, repaired in the run with a passing retest play,** unless the
  seeded-defect Campaign's play is the first check to read the number (§8, #3491).
- **The worker refusing a play while a person is at the Mac or its screen is locked.** The sitting wasn't held
  (§9). The worker's front logic is unchanged since 2.9, which showed the locked-screen case and not the two
  input cases; nothing in 2.10 shows any of the three.
- **A main outcome read by a check the squad never saw.** The held-out scenarios read that the game still plays
  and one sentence of one result (§10). Each result's main outcome is read by the squad's own frozen scenario
  and by the independent reviewer's play. A held-out check of a played outcome needs a surface kind Outcome
  Evaluation doesn't have (#3477).

## 16. If it misses

- **A line of the claim not met:** the record says which and why. The cut's decision is the owner's.
- **The Campaign ends early** (an escalation, its limits, the window's close): the increments accepted are
  reported, the rest as not completed. It isn't run again inside the window.
- **A seam finding in the counted run:** it is recorded and fixed after the window. The counted run isn't repeated
  to get a cleaner one: a second counted Campaign is a new pre-registration.

## 17. Amendments

Each is added here, dated, before the run it changes.

1. **2026-12-07, before the counted Campaign: its time.** It launches on 2026-12-07, after this file's merge and
   the opening checks (§4), inside the declared span (§14). Its limits are §7's: at most 6 hours. The launch
   time, the checks' readings and a qualification-scenario play on the final deploy's commit (§4, check 5) are
   written into the record (§12).
