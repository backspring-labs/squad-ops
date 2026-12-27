# 3.0's context, and the backlog it inherits

**What this is.** The entry page for #3543, written by the development lanes on 2026-12-23 as the 2.11 plan asks
(`docs/plans/2-11-0-plan.md`, §11). It names the five context documents, lists everything 3.0 inherits with a disposition
for each item, and gathers the decisions that wait for the owner. **It isn't a plan:** it recommends no order, places
nothing in a release and ratifies no scope. The 3.0 plan is the work of the team that starts that line, and the owner
adopts it.

**How to read an item.** A line here is only a heading. An issue's own description opens with a section named *State*,
which says what is wrong, what shipped, what remains, what it waits for and when it returns. An issue with no such section
was filed on 2026-12-22 or later, and its text is its state. Nothing here needs a lane's private notes.

**When it is final.** At 2.11's last cut. Until then an item can leave the list by shipping, and §3 is settled only then.
It was read at main `0d5bfe029`, and the list of issues again on 2026-12-25: every issue open then is in §2 to §5 or in
§8. Three have shipped since and left it: #3631, the Node a product's build and tests run on, and #3734 and #3741, two
scripts that read a good answer as a bad one.

## 1. The five pillars' documents

The pillars are kept "as the review proposes them and not a ratified scope" (the plan's §11).

| pillar | document | the short of it |
|---|---|---|
| Squad profiles outside the repository | [3-0-context-squad-profiles.md](3-0-context-squad-profiles.md) | A deployment already keeps its profiles in its database and edits them there. The file in the repository is still the source, and four other things in the repository stand under a profile |
| Specialties outside the repository | [3-0-context-specialties.md](3-0-context-specialties.md) | The code's word is *skillset*: declarations and text, no code. All three are part of every image, and what each names is code. Packs and their loader are deferred to 3.x |
| More than one model provider, with outcome-aware routing | [3-0-context-model-providers.md](3-0-context-model-providers.md) | One port hides four engines, and a process uses one. Nothing routes a call, no outcome names its engine, and no hosted provider has an adapter |
| Persistent runtime modes | [3-0-context-runtime-modes.md](3-0-context-runtime-modes.md) | Modes, windows and leases are stored and enforced. Opening a window changes two fields, and no code gives an agent work because it is on duty or ambient |
| The Factory as a proving ground | [3-0-context-proving-ground.md](3-0-context-proving-ground.md) | No document says what the Factory includes. SquadOps measures itself in twelve ways already, and none compares models or engines by accepted increments |

**Their intake check** against `sips/PORTFOLIO.md` is section 7 of each document, and a row for each in the portfolio's
intake log. **Two documents meet at a point nobody has decided:** a development profile requires skillsets and a squad
profile carries them, so where each lives bears on the other (Specialties §8, squad profiles §8).

## 2. Deferred to 3.0 by name

By the owner's rulings of 2026-12-10 on the 2.11 plan (its D5, D6 and D11, and its §11).

| item | what it is | what the 3.0 plan meets |
|---|---|---|
| #3477 | A held-out suite for a played product: a surface kind in the suite model, evaluated at each cycle's end | It extends 2.11's minimum (#3535), which comes first. SIP-0113's ledger holds its row |
| #3462 | A client criterion kind, so that something asks a test task for a client spec | A numbered amendment to SIP-0118, with SIP-0109 and SIP-0117 at its edges. Best read with #3474 |
| The Execution Mechanics Port (`sips/proposed/SIP-Execution-Mechanics-Port.md`, PR #3386) | Dependency edges, a trial on Prefect 3, a port for the executor's mechanics, and development and QA on parallel tracks | Merged as proposed, so it needs acceptance first. Parts A to F are deferred. It meets SIP-0091's choice of engine (§7) |
| The Battle Training Squad Harness (`sips/proposed/SIP-Battle-Training-Squad-Harness.md`, PR #2872) | An offline harness, sealed comparisons and an experiment cycle for a product that is a simulation | Merged as proposed. The portfolio's Q49, Q50, Q69, Q70 and Q73 to Q75 are open, and Q71 is asked again |
| #2847, with draft PR #2848 | A product declares the services it runs against, and SquadOps provisions them; and the plan of the proving Project that needs it first | The two are placed together or returned to the owner. The plan exists only on that pull request's branch |
| The second game | The next independent Campaign after the certification (the 2.10 plan's D3). It has no issue | Three things wait for it: #3474, #3444, and the evidence that a skill works on another game (Specialties §4). A second *engine* is a different step, SIP-0118's row for Unity |

## 3. Placed in 2.11, and passed on if not done at its last cut

The plan's §11 passes on "every item of §3 not done at the line's last cut". None of these carries the
`commissioning-blocker` label.

| item | what is left | what it waits for |
|---|---|---|
| #2723 | A seventh revision of the sample applications' held-out suite, for two limits in reading a two-form page | It is written on the reviewing side, and moves the evaluator's tag |
| #2781 | A change request that adds a page whose path has a parameter: its seed | An outside review the owner arranges. The design is on the issue, and the build follows it. SIP-0109's ledger is re-placed with it |
| #3297 | A lesson tested on an item it wasn't drafted from, what its approval rests on, and its disposition at each cut | The 3.0 plan. The refusal of a literal answer shipped, and the owner placed the other three asks in the inherited backlog on 2026-12-24. The ruling of 2026-11-27 had put them in 2.10 |
| #3354 | The arms of a comparison start equal | A plan that places a comparison. The provider pillar is the likeliest |
| #3356 | The last of its live readings: a Campaign's scorecard with its wait for a ruling apart. Each call's first token and wait, and a run's two times, were read on 2026-12-25 | The next Campaign on the deploy |
| #3464 | The `dev-pc` bootstrap profile declares Lune | Somebody with such a box. SIP-0118's ledger is re-placed with it |
| #3473 | A page loader, a framework file, is left out of what a Campaign contributes to a web product | An outside review. Its inventory and its design are on the issue |
| #3474 | The Luau runner's contract says what a spec is given, so the QA skill stops teaching one product's functions | A ruling that moves it to the second game, which is the lanes' recommendation |
| #3488 | Why a dev repair's dispute of a QA spec names no failing row, and whether the development role should go first | A cycle that shows an unmatched dispute. The instrument has shipped |
| #3499 | Output budgets for each task type, from calls that weren't cut off | Cycles on the deploy. No call has been stored since the limits changed |
| #3859 | One live reading: a play on Studio 0.751 whose steps each carry a picture of the player's view | A play window on the Studio worker's Mac, on a deploy that holds the fix |

## 4. In no plan, each with its condition for returning

**Thirteen of these are in the inherited backlog by the owner's ruling of 2026-12-24,** which took what the 2.11 backlog
reconciliation proposed: #557, #950, #1469, #1965, #1978, #2421, #2826, #2834, #3137, #3138, #3444, #3613 and #3625,
with #3297's other asks (§3). A second ruling the same day added #3533's parts 4 to 6. The rulings place them in the line and order nothing. Each keeps the condition in its
row, and the decisions inside them stay the owner's (§9). #3274 and #3471 weren't part of it. #1039 left the list the
same day: the owner closed it as delivered in substance.

| item | what is left | when it returns |
|---|---|---|
| #557 | A sceptical review by the lead after a repair passes its retest. `sips/proposed/SIP-Post-Retest-Governance-Acceptance-Review.md` | The 3.0 plan places it on the evidence of repairs that later failed a held-out scenario, or proposes to deprecate the SIP |
| #950 | The plan gate's review packet as a PDF, with diagrams derived from the manifest | The next plan that reads SIP-0093's ledger places it or drops it by an amendment. It is what keeps that SIP open |
| #1469 | One signature element for each failing module of a frontend build | When a corpus of real failing builds exists, or is made on purpose |
| #1965 | What the framework's own tests are worth: a fault corpus and a deletion experiment (`SIP-Verification-Yield`) | The 3.0 plan schedules it or returns it to the owner, who ruled it that team's first optimization experiment |
| #1978 | A squad-authored test must fail against a stub before it earns credit (`SIP-Test-First-Verification`) | A feature line places it with a calibration, or the SIP is proposed for deprecation. Its 2.6 placement has lapsed |
| #2421 | An owner-approved evaluation secret, resolved into the disposable copy of a product | When a product declares one. #2847 would be the first |
| #2826 | A stack convention that a collection endpoint answers a bare list | A line that changes what the web stacks emit, or the case costing a counted Campaign again |
| #2834 | The console's missing commands: a Campaign's controls, the Project lifecycle, five for scenarios | The owner rules that the console may direct a Campaign, or a plan takes a console item |
| #3137 | The identity a Project declares for its contributions, checked before a push | A Campaign that pushes under an identity other than the caller's. SIP-0112 and SIP-0109 hold its rows |
| #3138 | The test reader validated on vitest 4 | A Campaign on a product that uses it. SIP-0112 holds its row |
| #3274 | A cycle with more than 50 runs reads differently on the list than on its own route | A cycle nears 50 runs. It is a contained fix with a test |
| #3444 | The squad drafts a place's states, and the owner approves them at a gate | The second game, or a route written by hand that holds a Campaign up. The design goes to the owner first |
| #3471 | A private product's name in recorded definitions, in the history and in the records | Three rulings of the owner's. The lanes recommend leaving all three as they are |
| #3533 | The Studio worker following a deploy by itself, Studio work refused while the two are on different commits, its readings on the Mac as it is used, and its service loaded. Parts 1 to 3 are built (SIP-0117 R5.62 to R5.65) | When the game development capability is built. The owner doesn't want Studio to start at login, which the approved design does, so that is settled with the owner first. Part 4 also needs the deploy route's signed decision (#3532) |
| #3613 | A later Campaign proposes an item an earlier one delivered | A series of Campaigns on one goal set. It is evidence for a row of SIP-0115 |
| #3625 | A plan-review prompt can't be replayed, because the lead's review isn't captured | A change to that prompt. First, a ruling on whether a task can be captured without being a memory seam |

## 5. Filed after the 2.11 plan was adopted, and placed by nobody

| item | what it is | what stands with it |
|---|---|---|
| #3627 | The artifact vault has no backup, and a database restore leaves it ahead of the rows | Recommended for 2.11 with the deploy route's build. Where an off-box copy lives is the owner's |
| #3651 | An unused console route to the workflow server | Nothing. The size of an early change on the engineering ladder (#3539) |
| #3652 | Prometheus and the telemetry collector answer any caller on the network | The owner's word: it changes `docker-compose.yml` |
| #3655 | A deploy script that always exits, which another one replaced long ago | Nothing. The size of an early change on the ladder |
| #3686 | Each run reads its squad profile again, so an edit reaches a cycle already running | With the squad profiles pillar. Until it is fixed, a profile isn't edited while a cycle runs |
| #3687 | A duty window that opens during a cycle takes the agent, and the run isn't told | With the runtime modes pillar. Nobody meets it today, since the deploy has no assignment |
| #3688 | An increment on a product with its own repository can't be replayed outside its Campaign | With the Factory pillar |
| #3689 | A skillset's declared prerequisites are never checked | With the Specialties pillar |
| #3693 | A squad profile can name an agent that isn't deployed, and a cycle finds out by waiting | With the squad profiles pillar. SIP-0075 asked for the check, and it was never built |
| #3699 | A product's page can't be read once its create requires another field, and no increment is accepted after it | With #2781, whose design clears it |
| #3706 | Three unit tests depend on the machine they run on | Nothing. Offered for the ladder's second rung |
| #3707 | Of the bootstrap's repair: an old test runner to remove, and two profiles that go on after a step fails | The first follows #3708. Of the two profiles, the MacBook lane has `dev-mac` and the Spark lane has `local-spark` |
| #3708 | `CONTRIBUTING.md`'s setup steps don't give a working checkout, and three old guides' commands fail | Nothing. Offered for the ladder's first rung |
| #3740 | Evaluating an increment installs the product again for every criterion: about nine seconds each, and an evaluation that needs the network a hundred times | Nothing. Recommended for after exercises B and C, since it changes how acceptance's evidence is made |
| #3755 | The `lab` and `cloud` realm files can't be imported, and nothing reads the identity settings of a profile | Nothing. Whoever first sets up such a deployment meets it. What the deploy's own sign-in server goes without is a risk on the handover record (its §5) |
| #3777 | On a deploy that runs on TensorFold, a start that names no service starts Ollama beside it | The owner's word: it changes a compose file. The pages that gave such a start now name their services |
| #3781 | The task queue starts empty each time RabbitMQ's container is made again, though it has a volume and every queue and message is kept on disk | The owner's word: one line in `docker-compose.yml`. A usual deploy, a restart and a reboot keep the queue |
| #3789 | Four of the deploy's service images get no fixes from their makers any more (RabbitMQ 3.12, LangFuse 2, Keycloak 24 and Prometheus 3.10), the workflow server's is almost three years old, and nothing watches for it | The owner's word for each: it changes `docker-compose.yml`. The workflow server's goes with part D of the Execution Mechanics Port |
| #3814 | A calibration cycle that ends for an infrastructure reason ends its Campaign as failed, where an increment is tried again | The owner's: which of the two a calibration should do |
| #3822 | Records of model calls that are lost while LangFuse is away are counted by nothing | Nothing. It bears on the provider pillar, which reads those records |
| #3835 | On a Mac the database backup's log prints an error, though the backup is good | Nothing. Offered for the ladder |
| #3836 | The container logs kept before #3666 have no rule for how long they stay | #3666's merge. Removing any of them is the owner's |
| #3837 | LangFuse gets no start or end for a model call, and the duration it shows counts from the start of the task | Nothing. Recommended with the provider pillar |

## 6. The SIPs' ledgers: every row still open

Read from each ledger on main. Rows that 2.11 holds are in the last column, and they aren't inherited unless they miss its
last cut.

| SIP | deferred to 3.x, by a ruling | unplaced, said deliberately | placed in 2.11 |
|---|---|---|---|
| 0088 Agent Runtime Modes | Embodiment, and duty on a durable engine (its children SIP-0090 and SIP-0091) | Patterns B, D and E, more than one embodiment, focus queueing | |
| 0090 Agent Embodiment Substrate | Budgets kept in the database, the wiring at the composition root, the Discord adapter, `requires_embodiment`, the browser adapter | | |
| 0091 Duty Durability | All four phases. **Its engine is chosen again at 3.0's plan** | | |
| 0093 Multi-Role Plan Authoring | #950's rendering addendum (ruled 2026-12-24) | | |
| 0101 Cycle Replay Harness | | Its view in the console; replaying past a correction | |
| 0102 Ephemeral Application Sandbox | #2421, waiting for a product that declares a secret (ruled 2026-12-24) | Steps 3, 5, 6 and 7, and three deferrals of its §5 | |
| 0105 Stack Blueprint Contract | | The `check_stack` split; typed checks on a stack's declared source language, met another way and not built as written | |
| 0109 Campaign Orchestration | The contribution identity (#3137; ruled 2026-12-24) | An increment that changes packaging, reading the GPU's processes, retiring a page, re-opening a contribution | #2781 |
| 0110 Cross-Cycle Memory | #3297's second to fourth asks (ruled 2026-12-24) | The next build-side experiment; consolidation and promotion, which waits for it | |
| 0111 TensorFold Provider Adapter | | The upgrade to 1.x. The owner, 2026-12-03: "we can revisit later" | |
| 0112 Project Lifecycle Management | The contribution identity (#3137) and vitest 4 (#3138), both ruled 2026-12-24 | Writing in place in an existing checkout | |
| 0113 Outcome Evaluation | A surface kind for a played product (#3477) | The objective's scenario measure, and quality gates, both held for evidence | #3534, #3535 |
| 0115 Project Goals and Backlog | | An item accepted in another Campaign (#3613), candidates the runtime records itself, the export to a repository | |
| 0117 Game Development Platform | | Godot, Unity, and one benchmark on more than one engine; the rest of the Studio worker's lifecycle (#3533; ruled 2026-12-24) | #3535 |
| 0118 Game Development Capability | The client criterion kind (#3462) | Unity, as the check that the contracts generalize | #3464 |
| 0104 Deterministic Verification Scaffolding (implemented) | | One reading its §13d describes, left out of the record | |

**Proposed SIPs that wait:**

| proposal | where it stands |
|---|---|
| Agent Embodiment Runtime, Duty Continuity and Handoff Ledger, Edge Deployment Profile, and the duty view of the Continuum Runtime Console | Deferred to 3.x with the duty cluster (the owner, 2026-10-04) |
| Capability-Backed Agents | Deferred to 3.x. **Its premise is corrected before 3.0's plan** (Q5): it extends a skills layer that was deleted (#400, #401) |
| Execution Mechanics Port, Battle Training Squad Harness | §2 |
| Agent Comms Delivery Guarantees | §5.1 to §5.3a shipped. §5.4, §5.5 and the duty-gated parts are read again at 3.0's plan |
| Post-Retest Governance Acceptance Review, Test-First Verification, Verification Yield | §4: #557, #1978, #1965 |
| Deploy Route | 2.11's (#3532). Two rows stay unplaced: a second deploy beside the first, and a standing delegation, which the owner sets at graduation |
| Campaign Self-Improvement and Test Bay | Partly absorbed, to be deprecated (Q6). Two pillars' documents cite its text |
| Design Decision Register | It folds into the design of #950, the plan gate's review packet, by its own note. The packet has shipped, so what is left of the register is to be read against it |
| LLM Emission Contracts | P1 and P2 are unplaced, deliberately. P3 was #567, and P4 is SIP-0107's |
| Fine-Grained Issue Enumeration, Planning Sequence Strategy-First | No placement. The portfolio keeps the first as a vision, and calls the second a candidate for an experiment on greenfield cycles |

## 7. What the records leave for the 3.0 plan itself

Each of these is written in a SIP, a ledger or a ruling, and is listed so that none is missed. None is a recommendation.

1. **Place the runtime-mode family and duty work,** which the owner moved to 3.x (SIP-0088's ledger). The roadmap's list
   of it has ten entries (`docs/ROADMAP.md`, "Horizon: 2.x and 3.x"). Nine are in §6, and the tenth is the cross-domain
   phase of an idea document.
2. **Choose duty's engine again** (SIP-0091's ledger). The Execution Mechanics Port says where its own Prefect trial meets
   that choice (its header).
3. **Find Capability-Backed Agents corrected,** or correct it first (its header; the portfolio's Q5).
4. **Read §5.4, §5.5 and the duty-gated parts** of Agent Comms Delivery Guarantees (its ledger).
5. **Place or drop #950's addendum,** which closes SIP-0093 (its §15j).
6. **Place, or propose to deprecate,** Test-First Verification (#1978) and the post-retest review (#557). Schedule or
   return the tests' experiment (#1965).
7. **Place #2847 with PR #2848,** or return both to the owner.
8. **Give every row it takes from §6 an open issue.** A deferred row needs none until its line's first plan places it
   (`CLAUDE.md`, "A SIP that ships in parts keeps a delivery ledger").

## 8. What 2.11 finishes itself

These are the commissioning's own items, and none is inherited: #2760, #3491, #3526, #3532, #3534, #3535, #3536,
#3538, #3539, #3540, #3541, #3543, #3544, #3545, #3547, #3554, #3578, #3601 and #3642. Three found on 2026-12-23 join
them, since the held-out acceptance waits for each: #3757, #3770 and #3775. One that is still open at the line's last cut
goes on the handover record (#3544), with who accepted it.

## 9. The decisions that are the owner's

Gathered from the issues and SIPs above, each with the recommendation on record where there is one.

| decision | recommendation on record |
|---|---|
| Whether #3474 moves from 2.11 to the second game | Yes: built now, its only proof would be that nothing changed |
| The three rulings of #3471 | Leave the recorded definitions, the history and the product's name in records as they are |
| Placement of #3627 | 2.11, with the deploy route's build |
| #3652's change to `docker-compose.yml`, #3777's to TensorFold's overlay, and #3781's to the first again | Yes to all three. The first in the shape PR #3650 used for Redis. The second is one line that keeps Ollama out of a start that doesn't name it, and the third is one that gives RabbitMQ a fixed host name |
| Where an off-box copy of the vault and the database lives (#3627) | None |
| Whether a task can be captured without being a memory seam (#3625) | Yes |
| Whether the console may direct a Campaign (#2834) | None. The ruling of 2026-11-03 keeps the controls off it |
| How an approved evaluation secret is recorded (#2421) | A design is on the issue, kept and not approved |
| Whether #2847 is a plan amendment or a SIP, and its host settings | A plan amendment, unless review says otherwise |
| The outside reviews of #2781 and #3473, and the design of #3444 | Each before its build |
| Acceptance of the proposed SIPs named in §2 and §4 | None |
| Whether SIP-0105 closes. Its stated conditions are met, and each of its two rows left needs an amendment that drops it | None |
| The open questions of the Battle Training Squad Harness (Q49, Q50, Q69, Q70, Q73 to Q75) | In the portfolio, beside each question |
| The open questions of the five pillars | Section 8 of each document. They are listed there and not answered |
