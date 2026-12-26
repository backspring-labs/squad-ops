# 2.11 final demonstration: one Campaign on the revision that is handed over, pre-registration

**Status: DRAFT, third version, 2026-12-24. Nothing here is registered.** Written by the Spark lane for #3540. The
MacBook lane and the lane that writes the operator's programs have read it, and their points are in it. It is registered
once exercises A to D have passed and §2 holds.

**What is already approved, and what this file proposes.** The plan's §9: after the remediation that the four exercises
leave, the operator runs one bounded Campaign by itself on the resulting revision. It passes when it "ends with complete
evidence and no lane action, on the final deployed baseline". The rest is a proposal, and §6 lists the choices that need
the owner's word.

**Exercise A's file holds everything not said here** (`2-11-0-exercise-a-preregistration.md`): the words used, the
classes of an outside act, how each reading is taken, and what is never written in a record.

## 1. What it reads

**Whether everything works together, on one revision, with nobody preparing it.** A to D each ran on a revision of its
own, and in each a lane prepared something. Every preparation has evidence of its own by then. This is the one run in
which they all happen at once and none of them is a lane's:

| In exercise A a lane | Here |
|---|---|
| deployed the revision and verified it | The owner authorizes the revision by name, and the operator deploys it and verifies it by the route, each with a client of its own (#3532) |
| wrote the goal, and registered it | The operator adds it as a candidate, and the owner promotes it. Both routes exist |
| played the goal's way to its outcome on the baseline | Nobody does: only an agent's role may ask for a play. SquadOps plays each criterion on the baseline before it counts one, so a goal already delivered, or one no play can reach, shows in the first cycle and costs that cycle |
| started the Studio worker, and stopped it | A person the owner names, who isn't a lane, from `docs/ops/STUDIO_WORKER_RUNBOOK.md`, for the window the owner declares (the owner's ruling of 2026-12-24, SIP-0117 R5.65). They leave its machine free for it, unlocked. §6, choice 6 |
| took the opening checks | The operator, by routes, as before exercise C (the matrix's row 4) |
| ran a guided rehearsal | There is none |

**It isn't evidence for** a rate, a long window (B), an outcome evaluated by a reviewer (C), or a change to SquadOps (D).

## 2. What must be true first

| What | Whose act |
|---|---|
| The records of A, B, C and D are in, and each passed | Both sides |
| Every fault they showed is fixed on main, or placed by the owner's word. The lists that the lanes kept are filed whole (exercise D's §3) | The lanes, the operator, the owner |
| Every row of the matrix that blocks graduation is shown at its independent stage | The matrix says it row by row |
| The operator has given its dry reading of the three runbooks that nothing else reaches (`docs/plans/2-11-handover-record.md` §4) | The operator |
| Main holds the revision that is to be handed over, and its CI is green | The owner names it |
| A play window, if the product is played | The owner names it |
| If the product is played: the person who starts the worker has done it once from its runbook alone, onto a deploy's commit, and stopped it | That person. Nothing starts it at login or after a reboot, and no rule refuses a play when its commit isn't the deploy's (R5.65). So the operator compares the two in `GET /api/v1/workers` before the first launch |

**What the operator's program can't do yet** (reported): deploy and verify; add a goal as a candidate; put a definition to
SquadOps's check; write a definition for a played product from its goal set; read the worker, the box's lease, and the
runtime's own commit. Its roles hold the rights for all of it but the deploy route's, which is not built.

**The final deployed baseline is that revision.** From its deployment on, main takes nothing that alters what runs. The
line's last tag is the same tree with the release's own commit on top: version markers, changelog and records. The release
says so, and names any other difference.

## 3. The Campaign

One, with no test Campaign before it: exercise A's counted one again, on the certification's product, with one accepted
increment as its target and exercise A's bounds, as its record left them. The refusal tests aren't repeated, and neither
is the planned pause. Which scope each route asks for is held to the code by a test on every merge
(`docs/architecture/route-access.md`), and reading 3 covers what was asked for.

## 4. The readings

| # | Reading | Passes when | Read from |
|---|---|---|---|
| 1 | The ending | As A's first: `completed`, with an outcome its own records explain | The Campaign and its control log |
| 2 | Complete evidence | As A's second | The evidence package, against the registry |
| 3 | No lane acted, and none was meant to | As A's third, and from the deploy's authorization on, not only from the Campaign's creation. An act listed as planned assistance fails it too | A's sources, and the deploy's record |
| 4 | The preparations were the operator's | Each row of §1 has its record, made by the operator, by the owner, or by a program that nobody started for the run | The deploy's record, the goal set's revisions, the definition's check, the opening readings |
| 5 | One revision | The runtime, every agent and the worker report the authorized commit before the first launch and at the close | The health routes and the worker's reading. No route gives the runtime's own commit today: `GET /health/deploy` comes with #3532, and the whole commit in the runtime's image with #3533 |
| 6 | The closing report | As A's sixth | The report, then the registry |

**It passes when all six pass.** Measured beside them: the time from the authorization to the first launch and to the
close, the hours of the box, the squad's tokens, the operator's consumption, and the owner's own acts by number and kind.
That last one says what running SquadOps asks of the owner after the handover.

## 5. Attempts

An attempt runs from the deploy's authorization to the closing report, by exercise A's rules (its §9). A failed one stays
on the record. What failed is fixed and deployed, and the next attempt runs on that revision, which is then the one handed
over.

## 6. What the owner is asked to adopt with this file

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | Is planned assistance allowed at all? | No | The claim is that no routine operation needs a lane, and this is the only run that shows it whole |
| 2 | Which product? | The certification's | It needs the most of what the line built: the worker, a window, and a play. A web product would leave the worker out of the last evidence |
| 3 | Who writes the goal? | The operator, and the owner promotes it | After the handover no lane will be there to write one |
| 4 | If something that alters what runs has to change afterwards, does it run again? | Yes, on the new revision | Otherwise what is handed over is again a revision nobody ran |
| 5 | How many attempts before the owner decides? | Three, as in A | Each costs about an hour of the box |
| 6 | Is a person's start and stop of the Studio worker allowed, now that it doesn't come back by itself (added 2026-12-24)? | **Ruled yes** by the owner, 2026-12-25: as the owner's act or a named person's, never a lane's. It is counted with the owner's own acts, and the record says that a played product still needs it | The alternative is a web product, which leaves the worker, the window and the play out of the last evidence. What the demonstration shows is unchanged for everything on the deploy's box. For the worker it shows that the operator reads its state right, not that it runs unattended |

## 7. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §6's choices | |
| The records of A, B, C and D | |
| The revision to be handed over, and the one it would be taken back to | |
| The operator's repository's revision | |
| The bounds, where exercise A's record changed them | |
| The window | |
| The lane that watches | |

## 8. Amendments

None.
