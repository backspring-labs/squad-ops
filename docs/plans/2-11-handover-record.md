# 2.11 handover record (DRAFT)

**Status: a draft, 2026-12-23. Nothing in it is in force.** The record is written at the line's last cut
(`2-11-0-plan.md` §12, #3544). Until then this page does two things:
- **§2 recommends the bounds of the two delegations,** merging and deploying. The plan asks for them here (its §5), and
  the owner sets them at graduation.
- **The rest says what fills each part,** and names what can't be filled the way the plan words it, while there is still
  time to change that.

What the owner is asked is in one place, §7. None of it is needed before the exercises, and what they show may change it.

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
| Define, launch, rule on, pause and close a Campaign | The operator's supervising identity | Its role's scopes, and the Campaign's definition (`docs/ops/CAMPAIGN_RUNBOOK.md` §10) |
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
#   the architecture, and who may call each route
"src/squadops/ports/**", "docs/architecture/**",
#   security
"src/squadops/api/middleware/**", "src/squadops/sandbox/**", "adapters/sandbox/**",
"adapters/auth/**", "adapters/secrets/**", "adapters/audit/**",
#   what runs with a host administrator's rights
"src/squadops/bootstrap/**",
#   the rules a change is held to, and the tests that hold them
"docs/ops/ENGINEERING_RUNBOOK.md", "docs/TEST_QUALITY_STANDARD.md", "docs/PROMPT_AUTHORING_STANDARD.md",
"tests/unit/architecture/**", "tests/unit/api/test_route_lanes.py",

[grant]
routine = [
  "src/**", "adapters/**", "console/**", "docs/**", "examples/**", "scripts/dev/**",
  "sips/**", "site/**", "tests/**", "CHANGELOG.md", "README.md",
]
```

- **Whatever the grant doesn't name is the owner's.** That is `infra/` (migrations, images, the realm, host units),
  `agents/`, `requirements/`, `ci-constraints.txt`, `pyproject.toml`, `config/` (the models and the squads),
  `scripts/bootstrap/`, `CLAUDE.md`, and any new top-level directory.
- **Why images and dependencies are there:** a revision's build runs on the box with the deploy account's rights
  (`sips/proposed/SIP-Deploy-Route.md` §5).
- **Two kinds of change reach the owner through `docs/architecture/`,** because a test fails until a page there changes:
  a new package (`overview.md`), and a change to who may call a route (`route-access.md`).
- **Read on the lanes' own merges, 2026-12-01 to 2026-12-22:** 124 of 192 would have been routine, and 68 the owner's.
  From 2026-11-01 it is 367 of 539. The operator's mix of changes isn't known.
- **A SIP amendment is routine.** 60 of those 124 add a numbered section to a SIP. If writing the amendment were what sent
  a change to the owner, leaving it out would be the easy way through, and the SIP would go stale. What an amendment
  can't do without the owner is the first line of §2.3.

### 2.3 What a path can't tell, and the reviewer holds

The reviewing identity doesn't approve any of these before the owner has approved the commit, whatever its paths:
- an amendment that changes or narrows something the owner ruled;
- a test, a check or a guard taken out or weakened;
- a change to what keeps held-out material apart. The code that names it is in 27 directories, so no list of paths
  holds it;
- a new credential, a new outside service, or a new place that data is sent;
- anything new that runs with an administrator's rights.

**Nothing enforces this list.** The program can't read it. Each merge the program makes leaves a record, and the owner's
reading of those records is the check on it.

### 2.4 Deploying: the recommended bound

**Recommended: no standing delegation at graduation.** The owner authorizes each revision by name, which is one call,
until the operator has made five deploys in a row with no rollback and no failed verification. Five is a judgement:
nothing measured gives it.
- **It would save the owner less than half the calls.** The plan says the deploy delegation is never wider than the merge
  delegation. So a revision is covered only when every merge since the known-good one was routine. Of the lanes' 42 full
  deploys from 2026-12-01 to 2026-12-22, 20 were.
- **It isn't built.** The deploy route's ledger leaves it unplaced until the owner sets it.

**When it is set, a revision is covered when all of these hold:**
- the merge program made every merge between the known-good revision and it;
- it was rehearsed on the isolated copy, and the rehearsal passed;
- the last deploy ended verified. After a failed deploy, a rollback or a verification that didn't match, the next deploy
  needs the owner's word.

### 2.5 Ending one

The owner takes the entry out, and the next merge or deploy is refused. The policy has no key for an end date, so a
delegation lasts until the owner ends it.

## 3. What only the owner can do, once the lanes are gone

A lane does most of these today, from a shell or under an account it shares with the owner. After the handover nobody
else can.

| act | how often, in the lanes' record |
|---|---|
| Approve a merge the grant doesn't cover | 68 in the 22 days above |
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
| `STUDIO_WORKER_RUNBOOK.md` | The matrix's row 20: the worker back after its host's restart (#3533) |
| `credential_rotation.md`, `keycloak-operations.md` | The owner's to run. The operator's part is to name the credential that failed |
| `database_restore.md`, `inference_engine.md`, `host_disk.md` | **Nothing planned reaches these** |
| `project_registry_cutover.md` | Done on this deploy. It is for a new one |

**Recommended for the three that nothing reaches: a dry reading,** before the final demonstration. From the page alone,
the operator writes the request it would send the owner, with the readings the page asks for, and changes nothing. For
the two that are the owner's to run, the record says so in place of "exercised".

## 5. Risks, and who accepted each

| risk | standing | where |
|---|---|---|
| Somebody with write access can put an unofficial release page in this repository. It is found and reported within a day, and not prevented | **Accepted by the owner,** 2026-12-22 | `2-11-change-control-design.md` §2.7 |
| For up to ten seconds after a signed answer, a worker that was just superseded can still start. It can claim nothing | **Accepted by the owner,** 2026-12-22, for 2.11 | `2-11-worker-lifecycle-design.md` §2.2 |
| One agent's container can reach the workflow server and Redis with the deploy's own credential, so it could read another agent's log lines | **Kept for 2.11 by the outside review of #3650,** which asks for the refusals and the search before exercise C | `2-11-held-out-evaluation-design.md` §5 |
| The deploy service's account controls the box's container engine. A revision written to attack that service isn't caught by its verification | In a design the owner approved, 2026-12-21 | `SIP-Deploy-Route.md` §5 |
| The database's backups hold evaluation evidence. A held-out scenario passes through the worker's host while it is played | The same | `2-11-held-out-evaluation-design.md` §5 |
| The key that signs a worker's decision is on the deploy's box, and the worker runs as the owner's user on the Mac | The same | `2-11-worker-lifecycle-design.md` §3 |
| The merge program's key could also push a branch and write a release page here. The required checks run the change's own code. The owner's account is the root of all of it | In a design the owner approved, 2026-12-22 | `2-11-change-control-design.md` §6 |
| The artifact vault has no backup | **Open. Nobody has accepted it** | #3627 |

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
| 2 | What the reviewer sends to the owner whatever its paths | §2.3's five |
| 3 | The deploy delegation | None at graduation. After five clean deploys, on §2.4's bound |
| 4 | The three runbooks nothing reaches | A dry reading by the operator, before the final demonstration |
| 5 | The acts of §3 that need a person with the box's administrator rights | The owner's by name, said in the graduation decision |
