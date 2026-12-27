# 2.11 exercise D: a framework improvement, pre-registration

**Status: DRAFT, second version, 2026-12-23. Nothing here is registered.** Written by the Spark lane for #3540. The
MacBook lane and the lane that writes the operator's programs have read it, and their points are in it. It is registered
after exercise C's record is in. It is written this early because
**§3 has to be decided before exercise A starts:** what a lane does with the faults it finds in A, B and C.

**What is already approved, and what this file proposes.** The owner approved the scope on 2026-12-21: a deficiency the
operator finds in the evidence of A, B or C (`docs/plans/2-11-commissioning-matrix.md` §7.3). What passes it is in the
plan's §9: an independent review, an approved merge, the operator's own deploy, a live verification, and a reading that
the deficiency is resolved. A change to documents or tests alone doesn't count. The rest is a proposal, and §8 lists the
choices that need the owner's word.

**Exercise A's file holds the rules the exercises share** (`2-11-0-exercise-a-preregistration.md`): the words used, the
classes of an outside act (§4), and what is never written here (§9).

## 1. What it reads

Whether the operator can find a fault in SquadOps from what a Campaign left behind, with nobody pointing at it, and carry
it to a fix that runs on the deploy and is shown to work.

| It is evidence for | Where |
|---|---|
| Turning a failure into an engineering issue, and placing it | The matrix's rows 12 and 15 |
| A branch, an independent review and a merge | Row 17 |
| Deploying its own change | Rows 13 and 18 |
| Reading what a diagnosis needs, without a shell | Row 23 |
| An improvement delivered end to end; each merged change's review bound to the exact commit | The plan's §10 |

**It isn't evidence for** a rollback, which the deploy route's own demonstration shows (#3532), a release, or a rate of
any kind. The final demonstration follows it, and gets a file of its own.

## 2. What must be true first

| What | Whose act | On 2026-12-23 |
|---|---|---|
| **§3's rule, in force since before exercise A started** | The owner decides it. The lanes keep it | Proposed here |
| Exercise C has passed, and its record is in | Both sides | Not run |
| The deploy route (#3532), and the ladder's rung 4 taken through it (#3539) | The Spark lane, then the operator | Built, and merged on 2026-12-26 (PR #3840, PR #3841). The service isn't installed, and its demonstration isn't made |
| Change control in force, with an identity that reviews and another that builds (#3538) | The owner's settings | Designed and approved. The settings wait for the owner's word |
| Two clients for the deploy route, one that deploys and one that verifies. It refuses a verification from the client that deployed | The owner creates them | The two roles are in the realm since 2026-12-27. No client holds either |
| The place the operator's building roles work in (#3601) | The operator's side | Open |
| What a diagnosis needs, served by a route (#3536) | The Spark lane | Most of it is, the prompt of each writing task included (PR #3743). Container logs are served since 2026-12-27 (PR #3666), once the owner has the host unit installed that keeps them, and nobody on the operator's side could read one today (exercise C's choice 9). §4 says what stays out of reach |
| A run in which the fix is read live (§6) | The owner approves its definition, and names a play window if it is on the played product | Known once the finding is |

**Who does what on the operator's side** (reported, planned, and none of it done yet). The role that rules Campaigns
diagnoses, and files the issue after the reviewing role has challenged it. A building role makes the change and asks for
the deploy. The reviewing role reads the exact commit and asks for the verification, and it can't push. The two that may
write an issue here have never filed one.

## 3. What a lane does with what it finds in A, B and C

**A lane fixes or files each fault it finds, and never leaves one noted** (the engineering runbook's §1). So by the time
C's record is in, there would be little left for the operator to find:
- eight faults were found in the certification's last rehearsals, on 2026-12-08, and all eight were filed that day;
- lanes filed 29 faults from reading runs between 2026-11-20 and 2026-12-23, and 26 have a merged fix. For the 24 that a
  pull request closed, the median from filing to merge is 28 hours.

**The rule, from exercise A's registration until the operator has filed D's issue** (ruled by the owner, 2026-12-25):

1. A lane that finds a fault of SquadOps's in the evidence of A, B or C neither files it nor fixes it, and doesn't speak of
   it to the operator's side. A fix's pull request names the fault as surely as an issue does.
2. It writes the fault on a list of its own. Each lane keeps one on its own machine, outside every checkout, where a
   restart doesn't clear it and no account of the operator's can read it. The same day it posts the list's SHA-256 and its
   number of entries on #3540, naming the lane.
   The lane that writes the operator's programs keeps the same rule. It sends what it finds to the Spark lane's list, and
   puts it neither in a repository nor in anything that the operator's roles read.
3. **Filed and fixed at once, as today:** what failed an attempt or stands in the way of the next exercise, what could
   lose data, and a security defect. None of these can be D's.
4. The records of A, B and C say how many entries each list has, and never what they are. The owner may read both at any
   time.
5. **On the day D's issue is filed the lanes file both lists whole.** If the operator's finding is on one, the record says
   so, and the finding still counts: the operator hadn't seen it.

## 4. The finding

It is D's when all five hold:

1. **It was read from the evidence of A, B or C:** a counted attempt, a failed one, or a rehearsal. One that came up while
   a lane was helping in a rehearsal isn't.
2. **It is SquadOps's own.** What has to change is in this repository, and it alters what runs: code, a prompt, a skill, a
   setting or a migration. A slip of the squad's in one run isn't one, nor is a fault of a product or of the operator's
   own programs.
3. **Nobody had named it.** When its issue is filed, no issue, pull request, SIP, plan or 3.0 context document describes
   it, here or in the operator's own public repository. The operator searches first, and a lane checks that afterwards.
4. **It says what it cost, with a number from the evidence:** how often it happened, or what was lost to it.
5. **It can be met again after the fix,** on purpose (§6). One that can't isn't taken.

**Its diagnosis cites only what a route serves** (row 23). What that leaves open was read from the 29 faults of §3, by what
decided each diagnosis:

| What decided it | Faults | Can the operator's diagnosing role read it? |
|---|---|---|
| Assessments, artifacts, rulings, plays, the control log | 18 | Yes |
| The text a model was given, or what it answered | 8 | Six of them, since PR #3743 |
| A container's log | 2 | No. PR #3666 serves it to a role that neither rules nor implements, and nobody on the operator's side could hold that role today (exercise C's choice 9) |
| The worker's own log | 1 | No. It stays on the worker's host |

- **Six of the eight turned on a prompt that SquadOps keeps.** It keeps, whole, the prompt that each task writing a
  proposal, a plan, code, tests or a repair was given: 4,872 of them since 2026-10-08. `GET
  /api/v1/projects/{project}/cycles/{cycle}/prompts` serves them. The other two needed the prompt of a failure's analysis,
  and how each call ended, and those still have no route.
- The reading is one lane's, from the reports as they were filed. The 29 are: by routes #3244, #3265, #3309, #3482,
  #3483, #3493, #3494, #3496, #3511, #3513, #3514, #3515, #3517, #3520, #3521, #3613, #3727 and #3740; by a model's text
  #3272, #3486, #3557, #3602, #3619, #3672, #3675 and #3722; by a container's log #3312 and #3488; by the worker's #3518.
  Faults found by reading code, or in a lane's own replay, are left out.

## 5. The loop

The twelve steps are the engineering runbook's (`docs/ops/ENGINEERING_RUNBOOK.md` §1). What is particular to D:

| Step | Who | What the record holds |
|---|---|---|
| The finding and its issue | The operator | What was read, by which route and when. The failing case, run on main. The issue as filed, with its labels |
| The design | The operator. The owner, where a SIP has to be accepted or a policy decided | The decision, in its own words |
| The change | The identity that builds | The commits. Where the change amends a SIP, choice 7 of §8 says how |
| The review | The identity that reviews, on the exact commit | Each round, and the commit it read |
| What will be read afterwards (§6) | The operator, in the issue, before it asks for the merge | The text as it stood then |
| The merge | The owner approves it, on the exact commit | The approval |
| The deploy | The owner authorizes the named revision. The operator deploys it by the route, and verifies it with its second client | The deploy's record, with every loaded check. One of them is the change's own |
| The outcome | The operator | §6's two halves |

- **From C's record until the outcome is in, no lane helps.** Answering a question is an unplanned intervention, as in A.
- **The lanes merge nothing in that time** unless the deploy or a failed attempt needs it, and the record names each such
  change. The deploy carries whatever main holds, so otherwise its outcome couldn't be laid to D's change.

## 6. The reading that it is resolved

**The operator writes it down before it asks for the merge:** what will be read, from which record, and which answer says
the fault is gone. It has two halves:

1. **On the stored case, as a test in the pull request.** The test is built from the record that showed the fault, and is
   pushed first, by itself: CI's run on that commit fails, by that test. With the change it passes. For a fault in what a
   model was given, the test composes the prompt from the stored record and reads its text. What the model does with it is
   the second half's. (SquadOps's own replay tools don't serve here. Two work from downloaded files, and the others need
   the box or the model.)
2. **Live, after the deploy.** The same condition comes up in a cycle or a Campaign on the new revision, and the record
   shows both that it came up and what followed. A run in which it didn't come up shows nothing, and another follows.

## 7. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The finding | §4's five points hold | The issue as filed, and a lane's search of what was public at that moment |
| 2 | The diagnosis | Each claim cites a route. A claim from a container's log cites the read by whoever exercise C's choice 9 names, and with nobody named no claim rests on one | The issue |
| 3 | The labels (row 15) | They are right, and no lane changed them | The issue's history |
| 4 | The change | It alters what runs. Each merged commit was reviewed, on that commit, by an identity that didn't write it | The pull request, and the check's record |
| 5 | The deploy | It is the operator's own, by the route, of the revision the owner authorized, and every loaded check passes | The deploy's record |
| 6 | The fault is gone | Both halves of §6, as written down before the merge | The issue, then the run's own records |
| 7 | No lane acted | As reading 3 of exercise A, on GitHub too | The same sources, and the repository's history |

**It passes when all seven pass.** An attempt runs from the filing of the issue to the outcome.

**What fails an attempt:** an emergency recovery; a lane's act that the result rests on; a deploy that somebody other than
the operator had to take back; or §6's reading not met.

**What doesn't:** any number of review rounds; or a deploy that the operator takes back by itself. Each further revision
needs the owner's authorization again.

**Measured beside them:** the time from the finding to the issue, the merge, the deploy and the outcome, with the owner's
waits apart. The lanes' own, from the issue to the merge, is 28 hours at the median (§3). Also what the operator consumed.

## 8. What the owner is asked to adopt with this file

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | Do the lanes keep §3's lists? **Needed before exercise A starts** | **Ruled yes** by the owner, 2026-12-25 | Without it the lanes file and fix what the exercises show, half of it in about a day, and D has little to find |
| 2 | Is the text a task's model was given served by a route? | **Answered: yes,** by the owner's approval of PR #3743. Two reads under `cycles:read`, the scope that already serves what the task produced | 8 of the last 29 faults turned on a model's text, and the operator could read none of it. A prompt is what the squad was shown, so nothing held out may be in one, and the sweep that closes #3642 reads the same store |
| 3 | May the operator file its finding, and build it, before C has ended? | Yes, except while C's counted Campaign runs: C's file allows no test run or build on the box then. The merge and the deploy wait for C's record | C's waits are the longest of all, and the revision C runs on can't move |
| 4 | Is a live occurrence needed, or is the test on the stored case enough? | Needed | The test shows the change. The plan asks for a live verification too, and it may cost one more Campaign |
| 5 | How many attempts before the owner decides? | Two | Each takes a finding of its own |
| 6 | Does a finding count as an attempt when the operator withdraws it before asking for the merge? | No. It is listed, with what disproved it | Learning that a cause was wrong before anything merged is the loop working |
| 7 | May a change's SIP amendment go in a second pull request? **For the ladder too (#3539)** | **Ruled yes** by the owner, 2026-12-25. Each names the other, the review reads both, and both are approved before either merges | No role of the operator's may touch both code and `sips/`, so one pull request can't hold both. Of the 109 fixes that changed `src/` or `adapters/` since 2026-11-20, 66 changed a SIP as well. The rule was one pull request, and `CLAUDE.md` (step 5a) says the exception now. The three changes offered for the ladder's first rungs (#3708, #3706, #3274) aren't expected to need one |

## 9. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §8's choices | |
| Exercise C's record | |
| When §3's rule came into force, and each list's digests since | |
| The deploy's id and commit, and the revision it would be taken back to | |
| The operator's repository's revision, and the identities that find, build, review, deploy and verify | |
| The issue, once it is filed, and §6's reading, once it is written | |

## 10. Amendments

None.
