# 2.10 certification: pre-registration of a second counted Campaign

**Status: CLOSED WITHOUT REGISTERING, 2026-12-08. No counted Campaign ran under it.** The Spark lane drafted it on
2026-12-07 and the owner adopted it on 2026-12-08. Its rehearsal ended at the stop stated in amendment 4 (§11,
amendment 5), so it never registered, and §9's rows that were still to be supplied stay unsupplied. It is merged
as the record of what was prepared and rehearsed. The result is in `2-10-0-certification-record.md` §10. A third
attempt would be a third pre-registration (§10).

**The adoption, as it was given.** The owner's words were typed in the MacBook lane's session and relayed to the
Spark lane, which records them as relayed: "Approved and adopt", in answer to the MacBook lane's list of what was
still the owner's (approving the held-out scenarios for the new set; adopting this file).

**Why there is a second.** The first counted Campaign (`cmp_a1250871ef6b`, 2026-12-07) accepted no increment
(`2-10-0-certification-record.md`). The first pre-registration's §16 says a counted Campaign isn't repeated to get a
cleaner one: a second is a new pre-registration. This is that file.

**How to read it.** The first pre-registration (`2-10-0-certification-preregistration.md`) stands as registered and
is not edited. Every section of it applies here unchanged, except what §2 to §8 below replace. Where the two
disagree, this file governs the second Campaign.

## 1. What it counts

The same claim, read the same way (the first file's §1): three consecutive useful improvements; at least two change
gameplay and one extends an earlier accepted increment; each verified by play and replayed; a seeded gameplay defect
recovered; everything on the record.

**What a play can reach narrows what "gameplay" can be on this copy.** Every play starts from a fresh profile, and the
scripted vocabulary has no action that fights (the record's §3). So an item here changes a rule whose outcome shows
from a fresh profile. An outcome that follows combat or earned progress waits for a vocabulary that can reach it,
which is placed for 2.11. The first file's §7 still classes each increment, and still reports the mix as not met if
the set's order leaves it unmet.

**It is the second attempt at the claim, and the record says so.** The first attempt's result stays on the record
beside this one's, whatever this one shows.

## 2. The goal set, and how it is prepared

**A new set, which the squad has not been shown.** The first set's three items were shown to the squad's proposal
author and are not used again.

**Each item is proved reachable before the set is registered** (the record's §3). For each item the drafting lane
writes, outside the repository:
1. the declared place state its play starts from;
2. the scripted route from that state to the item's main outcome, in the vocabulary as deployed;
3. what the outcome's check reads on the baseline.

Then the route is played once on the baseline through the runtime and the worker. The outcome's check must execute
and fail there, and every step before it must complete. An item that fails either step gets a place state the owner
registers that reaches it, or leaves the set. The record lists each item's baseline play by operation id.

**Where the routes are played:** on the rehearsal Project, at the baseline commit by name, as the opening
qualification play is (`measured_play_set.py play --project … --commit …`). The counted Project's record then holds
no route the squad is later asked to prove.

**A vocabulary step nothing has exercised is proved first.** A step that no qualification play and no rehearsal has
run is proved by a baseline play of its own before an item that uses it is registered. One was known on 2026-12-07:
no scenario had triggered a proximity prompt by holding its key. It was proved on 2026-12-08: one baseline play
walked to an existing prompt, held its key, and read the window it opens as hidden before and shown after (2 of 2
assertions passed).

**Every rule in an item is the game's own or the owner's.** Neither lane invents one. Where the game's documents
don't state a rule an item needs, the owner supplies it (§9).

**The reading lane checks the drafting lane's work.** The Spark lane reads each item's route and its baseline play
before it registers the set, and says in the record what it read.

**What the preparation found, on 2026-12-08.** The routes of seven candidates and of the set's three items were
played on the baseline. Every step completed and every named check executed and failed, with one exception:
- **A walk two of the set's items share stalled in two of eight plays.** Same scenario setup, target, tolerance and
  deadline; the character stood still short of its target, below a step of about two studs at a doorway. The
  engine's navigation is asked once, and sometimes doesn't take the step.
- **Why it matters here.** A squad's own scenario would walk the same way, and a stall on a candidate's play reads
  `setup_failed`, which is attributed to the candidate. An increment whose proof stalls one time in four is the first
  run's unprovable item in another form.
- **What was done.** The worker now asks the navigation again from where the character stands, twice at most, inside
  the walk's own deadline (#3509, SIP-0117 R5.50), and the play log lists each ask.
- **The check before the set registers.** No walk is played for its own sake. The two route plays that are
  replayed on the final deploy's worker anyway (the set's first item and one held-out scenario) both use the walk.
  If one fails after the worker's asks, the items start from a third declared place state whose route ends at the
  target, which the owner registers (§9).
  The Spark lane first set a bar of eight arrivals in a row. The owner said on 2026-12-08 that this over-tested a
  basic capability, and it did: the fix is tested where it was built, and the plays that must run exercise it.

## 3. What it runs on

- **The deploy:** `dep_e4fd4ac1577c`, main `982ba5f2`, made on 2026-12-08 at 13:15 ET (`verify_loaded.py`: 339
  loaded, 0 not). It superseded `dep_38e4d946bd35` (main `7b0447ef`) by amendment 4 (§11), which had superseded
  `dep_b6bb7e1ef1d8` (main `75942ff2`) by amendment 3, and that `dep_e08bb5bb9772` (main `9da9719a`) by
  amendment 2. Rehearsal 2's third round and the counted Campaign both run on it, with nothing merged or
  deployed between them.
  It carries what the first run's findings changed:
  - #3495: a revision is shown its request as authored;
  - #3498: a call that spends its budget reasoning is asked again with twice as much;
  - #3503 (SIP-0116 §17ae): the Roblox skills teach general practice, and the scenario-writing skill stops with its
    declared line where no play can prove a change;
  - #3506 (SIP-0109 §24ev): a Campaign pauses at the second skill stop in a row, by the limit `skill_stops_in_row`;
  - #3507 (SIP-0109 §24ew): that pause says which skill stopped the proposals and on what line, and a stopped
    cycle's ending carries it;
  - #3509 (SIP-0117 R5.50): the worker asks a walk that stops short again from where it stands (§2);
  - #3512 (SIP-0117 R5.51): a play re-run inside a run carries the place its first dispatch pinned;
  - #3516 (SIP-0117 R5.52): the failure analysis is shown a failed play's outcome and script errors, not its
    provenance;
  - #3505: a loaded check that reads `not` when a registered squad profile isn't the config file's;
  - #3478 and #3485: the worker's place binding. #3467: the worker's daily-hours setting, which changes nothing
    while the window declares no daily hours.
- **The worker** runs the deploy's commit at launch. It was restarted on 2026-12-08 onto `98642d14`, where the
  place digest the pin carries was read, onto `75942ff2` before rehearsal 2's first round, onto `7b0447ef`
  before its second, and onto `982ba5f2` after the deploy above, before its third. The
  first file's §4 opening checks are read on that restart.
- **The stack:** Phase 0's, with one change the owner decided on 2026-12-07: the proposal author's output budget is
  24,576 tokens (#3497). Every other role keeps 12,288.
  The budget is read at launch from the squad profile as the runtime holds it, never from the config file: the
  deploy left the registered profile at the old budget until it was corrected by hand (#3504).
- **The Project:** `prj-z-tower-cert-2-10`, the first run's copy. No increment was accepted on it, so its repository
  is the baseline commit, unchanged. It gets the new goal set as a new revision, and a Development Configuration
  revision that pins the place the worker holds (#3478), on the owner's word.
  The inherited baseline is captured again at each new configuration revision, on both copies: a cycle pins the
  commit and the revision, and a launch is refused where no baseline was captured at that pair. The preparation
  found both copies one revision behind on 2026-12-08 and captured them (the product's own tests pass on the
  unmodified source at revision 3).
- **The lessons:** none, read at launch as before.

## 4. The supervisor's bar: two changes

1. **A first proposal that says its main outcome can't be played is checked before it is ruled on.** The supervisor
   reads the claim against the item's registered route (§2). If the route stands, the proposal is returned with
   that said. If the claim is right, the item should not have been registered: the supervisor pauses the Campaign
   and escalates, and the increment is reported as not completed. In the first run this check wasn't made, and the
   item was found unprovable 89 minutes later.
2. **The first file's escalation of "a declared coverage gap that covers an increment's main player outcome" is
   withdrawn.** It could never fire: the `gap_on_main_outcome` rail refuses such a proposal before the gate (#3496).
   In its place:
   - **A proposal run that ends on a skill's stop** is read by the supervisor as a possible unprovable item, and
     (1) applies. The Campaign proposes once more by itself, shown the skill's line, and pauses at a second stop
     in a row (`skill_stops_in_row`, SIP-0109 §24ev). Resuming that pause is the owner's, as any limit's is.
   - **A proposal run that fails with `gap_on_main_outcome` among its refusals** is read the same way, and (1)
     applies before the next proposal.

Everything else in the first file's §6 stands, with the limits of its §7.

## 5. The rehearsals

The first file's §11 applies, with its exit rule: one rehearsal on the final deploy that passes whole with no new
seam finding. The rehearsals run on the rehearsal copy, which gets the same place pin.

**What a rehearsal must exercise here, beyond the first file's list:**
- **An item whose proof is hard:** one whose route to its outcome takes several steps past the start, prepared by
  §2's rule. The first run's rehearsals carried none, and the counted run met what they hadn't.
- **A return and its revision,** so #3495's path runs live.
- **The author's budget:** every author call's ending and token counts are read from the strategy agent's log and
  reported, and each call that ended at its budget with what its re-ask did.

A finding that changes the deploy supersedes it, as before.

## 6. The seeded defect and the R5.38 diagnostic

The first file's §8 applies, after the counted Campaign, on the same copy and deploy. The seeded item is one of the
new set's whose change states a number, and its approved proposal must hold a played check on that number, so that
a play can read the seeded value (#3491). If the headless criterion still fails first, the record says so and the
played failure is reported as not shown.

## 7. The held-out scenarios, the review and the sitting

- **The held-out scenarios are drafted again for the new set.** Of the three the owner approved on 2026-12-07, the
  one that reads that the game still plays stands, and it is played here. The other two read the first set's
  results and are retired unplayed. The lanes draft their replacements for the new set, each is played on the
  baseline before it is frozen, and the owner approves them (§9). Ids and labels stay opaque.
- **The set is three scenarios.** Frozen so far, by digest: the one that stands, `sha256:0ecaa735f4981de72cf1ae1b5d83805dda5265a103a0448bbc88fd4080303ef3`, and one
  replacement, `sha256:8b0ab4c013757ceb109de83b20a50ece33cba4700288d3d870b98f0c6d8aeb6a`. The third's digest is
  added by an amendment (§11) when it is frozen, before the Campaign is created.
- **The independent review** is the owner's, after the Campaign, as the first file's §10 has it.
- **The sitting** is not held, by the owner's ruling of 2026-12-07, which is carried here unless the owner says
  otherwise.

## 8. What is reported

The first file's §12, and beside it:
- the first counted Campaign's result, from its record;
- each item's baseline route play (§2), by operation id;
- the author's calls by how each ended (§5), for the rehearsal and the counted Campaign;
- how many rehearsals the exit rule took.

## 9. What is to be supplied before this registers

| What | Who | State on 2026-12-08 |
|---|---|---|
| The rules the new set's items need that the game's documents don't state | The owner | **Supplied.** The owner accepted the rules the MacBook lane proposed, in its session on 2026-12-08, and told the lanes to use their judgement on rules of that size. Relayed to the Spark lane and recorded as relayed |
| The goal set: drafted, each item's route written and played on the baseline (§2) | The MacBook lane drafts; the Spark lane reads and registers; the owner is shown the items outside the repository | Drafted: three items, each with its route played on the baseline on 2026-12-08 and its named check executed and failing. The Spark lane read each route and play. The rehearsal copy's set (two items, routes played the same way) is registered as that copy's revision 2. The counted set registers as the counted copy's revision 2 once §2's walk check is read |
| The window the route plays and the Campaign need | The owner, in the MacBook session | Declared 2026-12-06 to 2026-12-13 07:00 ET, with no daily hours (the first file's §14). A new word is needed only for plays after that |
| The Development Configuration revision that pins the place, on both copies | The owner's word; the Spark lane registers it | **Supplied.** The owner's word of 2026-12-07 in the Spark session. Revision 3 was recorded on both copies on 2026-12-08, with the place the restarted worker reports |
| Any place state an item's route needs past the two declared | The owner registers it | None so far. One is needed only if §2's walk check fails on the final deploy's worker; the MacBook lane has asked the owner for it in advance |
| The held-out scenarios for the new set | The lanes draft; the owner approves | Three: one stands from the first set, two are new. The owner's approval of 2026-12-08 (relayed, as the adoption below) was given before the two were drafted, and is recorded as that: an approval in advance, with the texts held outside the repository for the owner to read. Both were played on the baseline, and each named check executed and failed. One is frozen; the other shares the walk §2 names and is frozen when that check is read. Digests are in §7 |
| The final deploy's id and commit, and its opening checks | The Spark lane | The deploy is §3's. Read on 2026-12-08, two deploys earlier (`dep_e8fce05575e4`, main `98642d14`): the worker on that commit, its place the pinned one, and one qualification-scenario play completed with 2 of 2 assertions passed. The later deploys changed skills, a Campaign limit and a loaded check, and nothing the worker runs. The first file's §4 checks, the qualification play included, are read again at launch on §3's deploy |
| The owner's adoption of this file | The owner | **Supplied,** 2026-12-08, relayed (the status line above) |

## 10. If it misses

The first file's §16 applies. A third counted Campaign would be a third pre-registration.

## 11. Amendments

Each is added here, dated, before the run it changes.

1. **2026-12-08, before rehearsal 2: what was cut, and what was not.** The owner said on 2026-12-08, in the Spark
   session, that 2.10 is taking too long to develop and test, and then: "Tighten but don't skip or re-order
   necessary tasks!!" So nothing this file requires is cut or moved. §5 stands as adopted: two items, the hard one
   first, a return and its revision, the author's calls read, on the final deploy.
   - **Cut, because the Spark lane had added them and no section requires them:** walk-only plays (§2), and
     waiting for #3510, which neither run depends on because both Campaign definitions name the test folder's own
     files in their scope.
   - **Two cuts the Spark lane made and took back the same morning,** recorded because they happened:
     - it cut the rehearsal to one item, and restored the two before any rehearsal ran;
     - it launched the rehearsal at 09:08 ET on `dep_e08bb5bb9772`, before the last two changes for the counted
       run's deploy had passed CI. The owner asked whether a rehearsal shouldn't come after CI. It should. That
       Campaign was aborted at about two minutes, before any proposal reached the gate, and is reported as a
       launch out of order, not as a round.
2. **2026-12-08, before rehearsal 2: the deploy.** `dep_b6bb7e1ef1d8` at main `75942ff2` replaces
   `dep_e08bb5bb9772`. It adds #3507 and #3509 (§3). Both passed CI before they merged, the deploy's loaded
   checks read 337 loaded and 0 not, and the worker was restarted onto the commit before any play. No rehearsal
   ran on the deploy it replaces.
3. **2026-12-08, after rehearsal 2's first round and before its second: the deploy again, and one limit.**
   - **What the first round was.** Rehearsal 2 ran on `dep_b6bb7e1ef1d8` from 09:38 to 11:16 ET and accepted no
     increment. Its first item's build failed its play's setup on a script error in a changed file. The run
     repaired it, and the worker refused the repair's re-run: the re-run's request pinned no place (#3511). The
     repair was dropped as unverified. The Campaign's one repair cycle cleared that error and met another, raised
     inside a module the change didn't touch, which the setup-failure rule doesn't attribute to the candidate. The
     cycle ended unverified and the Campaign escalated. The supervisor ended it there.
   - **What ran live and clean:** a return and its revision at the increment gate (#3495's path); the author's
     calls, 8 of 8 ended by themselves; plan validation, and two plan-gate escalations the supervisor ruled.
   - **The deploy.** #3512 (SIP-0117 R5.51) carries the place on a play's re-run. The deploy that holds it
     supersedes `dep_b6bb7e1ef1d8`: it is `dep_38e4d946bd35` at main `7b0447ef` (§3). The worker is restarted onto
     it, and the second round and the counted Campaign both run on it.
   - **One limit, in the rehearsal and the counted Campaign alike:** an increment may have two repair cycles, where
     the first file's §7 allowed one. Every other limit stands, the counted Campaign's nine cycles and six hours
     included. The reason is the first round: with a worker that verifies each repair by a play, a change that
     wires new code into the game's start files met two different script errors in a row, and one repair cycle
     ends the Campaign at the second. The Spark lane ruled it under the grant, before either run it changes, and
     told the owner the same morning. It is the owner's to overrule before the counted Campaign.
   - **Recorded, not fixed before the counted run:** a script error raised inside an unchanged module by the
     change's own code isn't attributed to the candidate (SIP-0117 R5.38's conditions read the error's own file),
     so no in-run repair is tried for it; a plan that doesn't parse goes to the supervisor with a reading that
     says it names no file; and a re-plan is shown only the latest refusal, so it can repeat an earlier one.
4. **2026-12-08, after rehearsal 2's second round and before its third: the deploy, and the round's stop.**
   - **What the second round was.** It ran on `dep_38e4d946bd35` from 11:30 to 12:45 ET and accepted no increment:
     the Campaign ended in failure with its first item unaccepted after a build and two repair cycles.
   - **What ran live and clean:** R5.51 (three re-runs inside a run, each claimed and played); a return and its
     revision at the increment gate, in three minutes; planning in one framing run of 11 minutes, where the first
     round took four and 54; the author's calls, 5 of 5 ended by themselves; two repair cycles under amendment 3's
     limit.
   - **Why the item wasn't accepted.** Every candidate met the scenario's setup and failed its named assertion,
     for one cause in the candidate's own code, the same in the build and in both repairs. No play was refused.
   - **One framework finding, which misled each repair's diagnosis** (#3515, fixed by #3516, SIP-0117 R5.52). The
     failure analysis was shown the head of the play's stored reading: the play's provenance was inside its
     window and the play's status and script errors were past the cut. The analysis named a provenance field as
     the likely cause, and one run ended as a plan defect on it.
   - **The deploy.** The one that carries #3516 supersedes `dep_38e4d946bd35`: it is `dep_e4fd4ac1577c` at main
     `982ba5f2` (§3); the worker is restarted onto it, and the third round and the counted Campaign run on it.
   - **The third round's stop, stated before it.** It is the third of the four budgeted rounds, with the same two
     items and limits. If it passes whole, the counted Campaign follows on the same deploy. If its hard item
     fails again on the candidate's own defect, rehearsing ends there: no counted Campaign is launched on this
     file, the second attempt is recorded as not reached with the rounds' evidence, and the cut's decision is the
     owner's (the first file's §16). A round that fails on a seam is a framework finding and doesn't end
     rehearsing. The owner was told this before the round.
   - **Also filed from the two rounds:** #3513 (a plan that doesn't parse is read as naming no file, and goes to
     the supervisor), #3514 (a re-plan is shown only the latest refusal).
5. **2026-12-08, after rehearsal 2's third round: the stop is taken, and this file closes.**
   - **What the third round was.** It ran on `dep_e4fd4ac1577c` from 13:19 to 14:47 ET and accepted no increment:
     the Campaign ended in failure with its first item unaccepted after a build and two repair cycles.
   - **It was the candidate's defect, not a seam.** All nine plays were claimed and played. The proposal was
     approved on its first pass, planning took one framing run, and R5.51 and R5.52 both ran live. The build and
     both repairs failed the named assertion for one cause in the candidate's own code, which the candidate's own
     console line names.
   - **So amendment 4's stop applies.** Rehearsing ends at three of the four budgeted rounds. No counted Campaign
     is launched under this file, the counted goal set's second revision is not registered, and the third
     held-out scenario is not frozen. The seeded-defect and R5.38 diagnostics, the held-out plays and the
     independent review, which follow a counted Campaign, are not run.
   - **The cut's decision is the owner's** (the first file's §16), and was put to the owner the same afternoon
     with the lanes' recommendation.

