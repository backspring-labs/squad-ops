# 2.11 handover record (DRAFT)

**Status: a draft, 2026-12-23. Nothing in it is in force.** The record is written at the line's last cut
(`2-11-0-plan.md` §12, #3544). Until then this page does two things:
- **§2 recommends the bounds of the two delegations,** merging and deploying. The plan asks for them here (its §5), and
  the owner sets them at graduation.
- **The rest says what fills each part,** and names what can't be filled the way the plan words it, while there is still
  time to change that.

What the owner is asked is in one place, §7. None of it is needed before the exercises, and what they show may change it.

**The operator's side has read this draft** (2026-12-23). It found the first bounds too wide in five places, and each was
checked here before §2 changed. What it found, and what became of it, is in §8.

## 1. What the record holds, and what fills it

| part (the plan's §12) | filled from | today |
|---|---|---|
| The final deployed revision, and the one to go back to | The deploy records, and the deploy service's journal (#3532) | The deployed revision is on record. There is no known-good one until #3532: nothing keeps an earlier deploy's images |
| The commissioning evidence | Each exercise's record under `verification-sets/`, the failed attempts included, and the scorecard | No exercise has run |
| The runtime's configuration and dependencies | The last deploy record (the engine, its recipe and digest, the models, the squad profiles), `config/`, the compose files, `requirements/` | On the deploy record |
| The procedures and runbooks | §4 | Nothing planned reaches three of the 14 pages |
| The authority and delegation matrix | §2 | Recommended, not set |
| The escalation boundaries, as exercised | The control logs of the exercises: each row that waited for the owner | None yet |
| Outstanding defects and accepted risks | The issues open at the cut, and §5 | The risks so far are in §5 |
| The inherited SIPs and backlog | The delivery ledgers, `sips/PORTFOLIO.md`, each open issue's State, and `3-0-context.md` (#3543) | Each open issue's description was brought up to date on 2026-12-22 |
| The resource and performance baselines | The commissioning matrix's §5, and the exercises' own readings | Read to 2026-12-23 |
| Release governance | `2-11-change-control-design.md` §2.7, `docs/ops/ENGINEERING_RUNBOOK.md` §8 | Approved. The releases' repository doesn't exist yet |
| The graduation decision | The owner, with its date and its scope | None |
| What the evidence doesn't cover | §6 | What is known so far |

**The lanes' private notes:** `docs/ops/ENGINEERING_RUNBOOK.md` §11 holds the reading of 2026-12-11. Both lanes read
their notes against it again at the last cut, and what is dropped is named there.

## 2. The authority and delegation matrix

### 2.1 Who may do what, from graduation

| act | who | what holds it |
|---|---|---|
| Review a change, on its exact commit | The operator's reviewing identity, never the change's author | The `change control` check |
| Merge a routine change | The merge program, on the owner's grant (§2.2) | The check, the program, and main's list of who may merge |
| Merge any other change | The owner | The check |
| Deploy a revision | The operator's deploying identity, once the owner has authorized that revision (§2.4) | The deploy service |
| Verify a deploy | An identity that isn't the deployer | The deploy service |
| Go back to a verified revision, the database left alone | The deploying identity, with no fresh authorization (the owner, 2026-12-21) | The deploy service |
| Go back by restoring a backup | The deploying identity, on the owner's authorization each time | The deploy service |
| Prepare a release and its evidence | The operator | The release checks on main |
| Tag, and publish a release | The owner | The tag ruleset, and the releases' own repository |
| Accept, promote or retire a SIP | The owner | `sips/registry.yaml` is a protected path |
| Define, launch, rule on, pause and close a Campaign | The operator's supervising identity | Its role's scopes, and the Campaign's definition (`docs/ops/CAMPAIGN_RUNBOOK.md` §10). SquadOps asks nobody to approve a definition. The operator's own side asks for the owner's approval of each one and its budget, and whether that stays is asked in §7 |
| Resume what a limit or an escalation stopped; lend a goal set's curation; accept an equipment change | The owner, except the escalation classes a definition delegates | `campaigns:control` |
| Approve a scenario suite, a held-out set or a lesson; purge evaluation evidence; change a Project's registration | The owner | `scenarios:approve`, `memory:approve`, `admin:write` |
| Run a held-out evaluation | The operator's reviewing side, through its custodian program | `scenarios:review`, kept apart from the supervising identity |
| A host, a credential, the realm, the repository's settings, the policy itself | The owner | Only the owner's accounts can |
| Spend on outside providers | The operator, inside the owner's ceiling | The operator's repository |
| Write 3.0's plan | The operator. The owner adopts it | The plan's §11 |

`docs/architecture/route-access.md` lists the scope each route asks for, and the roles that hold it (#3719).

### 2.2 Merging: the recommended bound

The merge program reads a change's paths (`2-11-change-control-design.md` §2.8). The owner's grant names whole directories and can't leave
out part of one. So what the owner keeps inside a granted directory goes on the protected list, which wins. At
graduation, the owner's edit of the policy would be:

```toml
# Added to `protected`:
#   the contracts between the parts
"src/squadops/ports/**",
#   security
"src/squadops/api/middleware/**", "src/squadops/sandbox/**", "adapters/sandbox/**",
"adapters/auth/**", "adapters/secrets/**", "adapters/audit/**",
#   what runs with a host administrator's rights, or on GitHub with write access here
"src/squadops/bootstrap/**", "scripts/dev/moderate_comment.py", "tests/requirements.txt",
#   the tests that hold every change to the architecture, and who may call each route
"tests/unit/architecture/**", "tests/unit/api/test_route_lanes.py",
#   the tests that hold what the operator may not do without the owner
"tests/unit/api/test_campaign_owner_word.py", "tests/unit/api/test_increment_gate_route.py",
"tests/unit/api/test_goal_delegation_routes.py", "tests/unit/campaigns/test_continuation.py",
"tests/unit/projects/test_goal_set_actions.py", "tests/unit/campaigns/test_unattended_resume.py",
"tests/unit/api/test_campaign_routes.py", "tests/unit/campaigns/test_box_lease.py",
"tests/unit/api/test_scenario_review_routes.py",
#   the two pages here that say who decides
"docs/plans/2-11-handover-record.md", "docs/plans/2-11-change-control-design.md",

[grant]
routine = [
  "src/**", "adapters/**", "console/**", "examples/**", "scripts/dev/**", "sips/**", "tests/**",
  "docs/plans/**", "docs/ideas/**", "docs/diagrams/**", "docs/ROADMAP.md", "CHANGELOG.md",
]
```

**Whatever the grant doesn't name is the owner's:**

| not granted | what it is |
|---|---|
| `infra/`, `agents/`, `requirements/`, `ci-constraints.txt`, `pyproject.toml`, `scripts/bootstrap/` | Migrations, images, the realm, host units and dependencies. A revision's build runs on the box with the deploy account's rights (`sips/accepted/SIP-0119-Deploy-Route.md` §5) |
| `config/` | The models and the squads |
| `CLAUDE.md`, and all of `docs/` but the four named above | The architecture, the standards, and the pages that say who decides |
| `README.md`, `site/` | What the project says in public, and where an official release is found. The site's build runs the code in `site/hooks/` |
| Any new top-level directory | Nobody has ruled on it |

- **Two kinds of change reach the owner through `docs/architecture/`,** because a test fails until a page there changes:
  a new package (`overview.md`), and a change to who may call a route (`route-access.md`).
- **Nine test files hold the operator's own limits, as far as anybody has tried.** On 2026-12-23 twenty rules were
  loosened, one at a time, each in a copy of main:
  - what a pause, an escalation or a limit stops, and who may lift it;
  - what a delegated class allows, and how far;
  - who may curate a goal set, where, and for how long;
  - who may answer a plan gate;
  - when the box may be taken, and for how long;
  - who may review held-out material.

  `tests/unit/architecture` and the route-access page noticed none of the twenty. At least one of the nine files failed
  each time. **They hold the rules that were tried, and nobody has tried every one.** The third line of §2.3 is what
  covers the rest.
- **Read on the lanes' own merges, 2026-12-01 to 2026-12-22:** 111 of 192 would have been routine, and 81 the owner's.
  From 2026-11-01 it is 343 of 539. The operator's mix of changes isn't known.
- **A SIP amendment is routine.** 55 of those 111 add a numbered section to a SIP. If writing the amendment were what sent
  a change to the owner, leaving it out would be the easy way through, and the SIP would go stale. What an amendment
  can't do without the owner is the first line of §2.3.
- **A routine merge does republish the project's site.** Its SIP pages are generated from `sips/`, and
  `.github/workflows/pages.yml` runs when that changes: after 69 of those 111. **Recommended: that isn't a publication the
  owner keeps.** The repository is public, so the merge itself has already published the same text. Keeping `sips/` would
  send the owner those 69 as well.

### 2.3 What a path can't tell, and the reviewer holds

The reviewing identity doesn't approve any of these before the owner has approved the commit, whatever its paths:
- a change to anything the owner ruled, approved or adopted: a SIP's text, a pre-registration, a plan. 13 of those 111
  routine merges touched a pre-registration, and no path tells one that changes it from one that fills in its record;
- a change to the material architecture, which the plan keeps with the owner (D10): how the parts divide, or a contract
  between two of them, where no path above names it;
- a change to what the operator's own identities may do without the owner;
- a test, a check or a guard taken out or weakened;
- a change to what keeps held-out material apart. The code that names it is in 27 directories, so no list of paths
  holds it;
- a new credential, a new outside service, or a new place that data is sent;
- anything new that runs with an administrator's rights.

**When the reviewer isn't sure, it is one of these.** Its approval says that it looked for each and found none.

**Nothing enforces this list.** The program can't read it. Each merge the program makes leaves a record, and the owner's
reading of those records is the check on it.

### 2.4 Deploying: the recommended bound

**Recommended: no standing delegation at graduation.** The owner authorizes each revision by name, which is one call,
until the operator has made five deploys in a row with no rollback and no failed verification. They are counted from
graduation. Five is a judgement: nothing measured gives it.
- **It would save the owner less than half the calls.** The plan says the deploy delegation is never wider than the merge
  delegation. So a revision is covered only when every merge since the known-good one was routine. Of the lanes' 42 full
  deploys from 2026-12-01 to 2026-12-22, 18 were.
- **It would reach the owner's Mac once the Studio worker follows a deploy.** That left 2.11 on 2026-12-24 (SIP-0117 R5.65):
  a person starts the worker. When it returns, a deploy the owner didn't name would run its code under the owner's own
  login (`2-11-worker-lifecycle-design.md` §3).
- **It isn't built.** The deploy route's ledger leaves it unplaced until the owner sets it.

**When it is set, a revision is covered when all of these hold:**
- the merge program made every merge between the known-good revision and it;
- it was rehearsed on the isolated copy, and the rehearsal passed;
- the last deploy ended verified. After a failed deploy, a rollback or a verification that didn't match, the next deploy
  needs the owner's word.

### 2.5 Ending one

The owner takes the entry out, and the next merge or deploy is refused. The policy has no key for an end date, so a
delegation lasts until the owner ends it.

**There is a second stop for merges,** which doesn't depend on the program reading its policy: the owner suspends the
program's App, or takes it off main's list of who may merge. GitHub then refuses it.

### 2.6 Two rules of timing that the lanes keep by hand

No program holds either one today.

| rule | from graduation |
|---|---|
| Nothing merges between opening a release's pull request and merging it (`CLAUDE.md`, the release cut) | **Recommended: the merge program refuses while a release pull request is open.** It is one more condition for its design's §2.8, and one more read of GitHub. The owner's own merges stay the owner's to hold |
| Nothing merges and nothing is rebuilt during a counted set (`docs/ops/CAMPAIGN_RUNBOOK.md` §10) | The deploy service holds the second half: it refuses a deploy while a Campaign is live (`sips/accepted/SIP-0119-Deploy-Route.md` §3.5). **Recommended: the first half ends at graduation.** A merge changes nothing that is running, and a set is judged on the revision it ran on. An exercise whose pre-registration forbids merges still does |

## 3. What only the owner can do, once the lanes are gone

A lane does most of these today, from a shell or under an account it shares with the owner. After the handover nobody
else can.

| act | how often, in the lanes' record |
|---|---|
| Approve a merge the grant doesn't cover | 80 in the 22 days above |
| Authorize a deploy | 42 full deploys in the same days |
| Tag and publish a release | 9 from 2026-11-01 to 2026-12-22 |
| Resume an escalated Campaign | 4 times, in 82 Campaigns since 2026-11-01 |
| Approve a suite, a held-out set or a lesson; register or change a Project | Not counted |
| Reboot the box, restart or switch its engine, restore a backup by hand, install a host unit, rotate a credential, move the deploy service's own checkout | Rare, and each needs the box's administrator or the deploy's account |
| Log in to the worker's host after it restarts | Each restart |

- **The operator's pace isn't known,** so the first two are readings of the lanes and not a forecast.
- **The last two rows are what the matrix's rows 14 and 20 leave with a person.** The scorecard asks for no routine
  operation that needs a lane. These don't: they need the owner. The graduation decision should say so by name.

## 4. The runbooks, and who exercises each

The plan asks that the operator exercise each one at least once.

| page under `docs/ops/` | first exercised by |
|---|---|
| `CAMPAIGN_RUNBOOK.md`, `evidence_sources.md` | Exercise A, its closing report included |
| `ENGINEERING_RUNBOOK.md` | The ladder; its release half, by the release candidate the scorecard asks for |
| `NIGHT_TRIAGE_RUNBOOK.md` | Exercise D, or the first failed cycle before it |
| `credential_lifetimes.md` | The matrix's row 21: a token left to lapse in a guided run |
| `HELD_OUT_REVIEW_RUNBOOK.md` | Exercise C, by the reviewer. A trial of a set before then shows the page works |
| `host_reboot.md` | The matrix's row 14: a planned reboot, the owner's act, followed from the page (#3545) |
| `STUDIO_WORKER_RUNBOOK.md` | The matrix's row 20: a person starts the worker for a named window and stops it, from the page alone (SIP-0117 R5.65) |
| `credential_rotation.md`, `keycloak-operations.md` | The owner's to run. The operator's part is to name the credential that failed |
| `database_restore.md`, `inference_engine.md`, `host_disk.md` | **Nothing planned reaches these** |
| `project_registry_cutover.md` | Done on this deploy. It is for a new one |

**Recommended for the three that nothing reaches: a dry reading,** before the final demonstration. From the page alone,
the operator writes the request it would send the owner, with the readings it can take, and changes nothing. For
the two that are the owner's to run, the record says so in place of "exercised".

**The operator's accounts on the box don't have the deploy account's rights there:** its container engine, and its home
directory. They do have shells, and read on 2026-12-23 none of them could use either. So each of the three pages says
which reading the operator takes, by which route, and which it asks the owner for.

## 5. Risks, and who accepted each

| risk | standing | where |
|---|---|---|
| Somebody with write access can put an unofficial release page in this repository. It is found and reported within a day, and not prevented | **Accepted by the owner,** 2026-12-22 | `2-11-change-control-design.md` §2.7 |
| For up to ten seconds after a signed answer, a worker that was just superseded can still start. It can claim nothing | **Accepted by the owner,** 2026-12-22, for 2.11 | `2-11-worker-lifecycle-design.md` §2.2 |
| One agent's container can reach the workflow server and Redis with the deploy's own credential, so it could read another agent's log lines | **Kept for 2.11 by the outside review of #3650,** which asks for the refusals and the search before exercise C | `2-11-held-out-evaluation-design.md` §5 |
| The operator's accounts are on the deploy's box, and reach every port the deploy publishes there. So what those ports offer is held by its credential alone, a held-out answer included | In a design the owner approved, 2026-12-21 | `SIP-0119-Deploy-Route.md` §5 |
| The deploy service's account controls the box's container engine. A revision written to attack that service isn't caught by its verification | In a design the owner approved, 2026-12-21 | `SIP-0119-Deploy-Route.md` §5 |
| The database's backups hold evaluation evidence. A held-out scenario passes through the worker's host while it is played | The same | `2-11-held-out-evaluation-design.md` §5 |
| The key that signs a worker's decision is on the deploy's box, and the worker runs as the owner's user on the Mac | The same | `2-11-worker-lifecycle-design.md` §3 |
| The merge program's key could also push a branch and write a release page here. The required checks run the change's own code. The owner's account is the root of all of it | In a design the owner approved, 2026-12-22 | `2-11-change-control-design.md` §6 |
| The nightly backup copies one database. The artifact vault isn't in it, and neither is the sign-in server's database, which alone holds the accounts and clients made by hand | **Open. Nobody has accepted it** | #3627 |
| The deploy's sign-in server asks for no second factor, uses no TLS and sets no limit on the addresses it answers. A settings file says otherwise, and nothing reads it | **Open. Nobody has accepted it** | #3755 |
| LangFuse's image gives a program its database's password at each start, where any account on the box can read it for a moment. That database holds the traces of the model calls | **Open. Nobody has accepted it** | #3770 |
| The deploy's queue, its sign-in server, its trace store and its metrics store run versions that their makers no longer fix. A hole found in one of them stays open here until its version is raised, and nothing says when a version runs out | **Open. Nobody has accepted it** | #3789 |

**A risk stated in an approved design isn't the same as one accepted by name.** The last cut asks the owner about each
row that still stands.

## 6. What the evidence won't cover, known so far

- **One box, one engine at one setting, one local model family.** Nothing here says how another would do.
- **A restore into the deploy in service.** It has been rehearsed against a scratch deploy only.
- **A new machine set up from nothing on real hardware,** for the Spark, the Mac and a Windows PC (#3707 names each).
- **§2's readings are of the lanes' merges and deploys,** made under one account with no recorded review.

## 7. What the owner is asked

| # | decision | recommended |
|---|---|---|
| 1 | The paths of the merge delegation | §2.2's |
| 2 | Whether the site's SIP pages, rebuilt after a merge, are a publication the owner keeps | No. The text is public once it is merged |
| 3 | What the reviewer sends to the owner whatever its paths | §2.3's seven |
| 4 | The deploy delegation. It would run code the owner didn't name on the owner's Mac | None at graduation. After five clean deploys, on §2.4's bound |
| 5 | The two rules of timing | §2.6's: the merge program holds the release's, and the counted set's ends for merges |
| 6 | The owner's approval of each Campaign's definition and budget, which the operator's side asks for today | Keep it at graduation, and look at it again with the deploy delegation. A definition sets what a Campaign may spend, and what it may do without asking |
| 7 | The three runbooks nothing reaches | A dry reading by the operator, before the final demonstration |
| 8 | The acts of §3 that need a person with the box's administrator rights | The owner's by name, said in the graduation decision |

## 8. The operator side's readings, 2026-12-23

A message between lanes isn't a record, so what it said is written here, with what was checked. It read the draft as it was
first merged:

| it said | checked | became |
|---|---|---|
| Five of six rules that hold the operator itself could be loosened by a routine merge | Yes, and so could the sixth, the plan gate's, when it is loosened in the verdict. Only `test_increment_gate_route.py` fails then | §2.2's first four test files, and a line in §2.3 |
| A routine merge could change the public site, what points to the official releases, and a script that runs with write access here | Yes. `tests/requirements.txt` as well: the weekly dependency job installs it, and that job can write here | §2.2 grants none of them |
| 77 of the first draft's 124 routine merges would have republished the site | Yes, all through `sips/` | §7's second question |
| The pages that say who decides were routine, this one among them | Yes. Eleven merges in those 22 days | §2.2 |
| The deploy delegation would reach the owner's Mac | Yes | §2.4, and §7's fourth question |
| The material architecture had no line of its own, and nothing said what to do in doubt | Yes | §2.3 |
| Two rules of timing would have no holder | Yes | §2.6 |
| It can't take some readings the runbooks ask for, without the deploy account's rights on the box | Yes | §4, those three pages, and `CAMPAIGN_RUNBOOK.md` §1 and §10 |

Then it read the corrections, before they merged:

| it said | checked | became |
|---|---|---|
| This page said no account of the operator's has a shell on the box. Several have | Yes. The page had misread the point above | §4, §5's row on the box's ports, and the same words in the pages under `docs/ops/` and in `SIP-0119-Deploy-Route.md` §2 |
| Fourteen more rules, loosened: ten pass every protected test | Yes, all ten. Each fails in the file it named | Five more test files in §2.2, and what the nine can't say |
| A pre-registration was routine, while `CAMPAIGN_RUNBOOK.md` §10 keeps one for the owner | Yes, 13 merges | §2.3's first line |
| Whether the runbook's check that the box is idle can ever pass | It couldn't. 33 cycles from April to October still list as active, because a later stage of each never started | `CAMPAIGN_RUNBOOK.md` §1 |
