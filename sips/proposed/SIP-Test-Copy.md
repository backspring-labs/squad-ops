---
sip_uid: '17985724121368100'
sip_number: null
title: Test Copy
status: proposed
author: jladd
approver: null
created_at: '2026-12-29T00:00:00Z'
updated_at: '2026-12-29T00:00:00Z'
original_filename: SIP-Test-Copy.md
---

# SIP: Test Copy — a running SquadOps that a builder may break

**Status:** Proposed (revision 2, 2026-12-29). Revision 1 had an outside review the same day, which said "accept with
changes", and §10 says what became of each point. **Nothing in it is built or installed.** Accepting it would commit to the
design. Setting up anything on a host stays a separate decision of the owner's (§7).

**Authors:** jladd, drafted in a Claude Code session on the deploy's host.

**The owner's direction (2026-12-29).** On hearing that the only running SquadOps a change can be tried on is the real
one: "there's got to be a better way for the crew to test their squad ops fixes and new features?"

## Intake check

Checked against `sips/PORTFOLIO.md` before this draft was recorded (CLAUDE.md, "SIP System"), and widened for revision 2.

- **Overlaps, each with its boundary:**

  | who has it | what it owns | what a test copy does with it |
  |---|---|---|
  | **SIP-0119** Deploy Route | Everything that touches the real deploy: approval, backup, rollback, verification, the rehearsal on a copy of its data | Takes the row its ledger leaves unplaced, "a second deploy standing beside the first" (§3.8). Changes no approval |
  | **SIP-0109** Campaign Orchestration | The scripted squad (§24dt), and the engine reserved for one Campaign (§24fv) | Uses both. Phase 3 adds one rule to §24fv, by an amendment there (§3.7) |
  | **SIP-0111** TensorFold | The engine, its recipes, its clients' keys | Is one more client with one key. Never starts, loads or configures an engine |
  | **SIP-0081** Bootstrap, and the Edge profile (cluster 12) | How an environment that is meant to last is set up | Uses its scripts inside the copy. Adds no profile |
  | **SIP-0102** Application Sandbox | Running the applications the squad builds | Runs inside the copy, unchanged |
  | **SIP-0101** Replay | A cycle resumed from a recorded point | May be used inside a copy. No second replay is built |
  | **SIP-0113** Outcome Evaluation | Held-out scenarios and who may read them | Never holds any. A copy's result is no held-out evidence |
  | **SIP-0096** Evidence Integrity | Only what ran and passed counts | §3.8 follows it: a skipped or refused step is never a pass |
  | **SIP-0112** Project Lifecycle | A Project's source and identity | A copy holds test Projects only |
  | **SIP-0051, 0052, 0054, 0062** | Settings, secrets, sign-in | Used as they are, with passwords of the copy's own |
  | **SIP-0075** Squad Configuration | Squad profiles | The existing `machinery` and squad profiles, and none of its own |
  | **SIP-0026** Testing | The unit and integration suites | Adds what neither shows: SquadOps running as a whole |
  | **Verification Yield** (#1965) | What each unit test is worth, and the corpus of faults | Phase 1's planted faults are offered to that corpus. No second corpus |
  | **Test Bay** (cluster 6, its deprecation ruled) | A squad that improves itself | Nothing of it. A copy is a tool, and it decides nothing |

- **Conflicts:** none between documents. **One ruling needs the owner's word (§7):** the integration suite's result is read
  from this repository's CI, and an operator builds no test runner of its own (2026-12-25; #3601, and the operator's own record).

## Delivery ledger (current as of 2026-12-29)

| part | status | where |
|---|---|---|
| Phase 1: a complete copy on GitHub's runners (§6) | **unplaced**: the design waits for the owner's decision | none |
| Phase 2: engineering sessions on the deploy's host (§6) | **unplaced**: it also needs the owner's word on the setup | none |
| Phase 3: the real engine (§6) | **unplaced**: it also needs the owner's word on the engine | none |

**What closes this SIP:** every row shipped, or dropped by a numbered amendment.

## 1. Summary

A builder is anyone who changes SquadOps: a maintainer, or a member of an operator's crew. A builder can start a second,
complete SquadOps from any of its own commits, use it, break it, repair it and throw it away. Nobody has to approve that,
because it runs in **a throwaway virtual machine that can't reach the real deploy.**

It serves two uses with the same commands:

- **Developing a change.** Deploy a branch, try it, find out what is wrong, correct it, rebuild, and repeat, for a whole
  night if need be.
- **Trying a batch.** Deploy the whole of `next`, and see that SquadOps still builds an application, before anybody proposes
  it for `main`.

The deploy route (SIP-0119) then has one job: putting a finished, already tried batch in service.

## 2. The problem

| fact | where |
|---|---|
| A pull request is shown by unit tests and by a database suite on GitHub. No check starts SquadOps and runs a cycle on it | `.github/workflows/ci.yml` |
| So a change first runs in a real SquadOps when its whole batch is deployed, after it has merged | SIP-0119 §3.8 |
| Showing batch 1's changes took four throwaway squad profiles, a cycle cancelled by hand and a restart of the runtime, all on the real deploy | #3896, 2026-12-29 |
| On the deploy's host, a builder can't run the database suite: its ports are the deploy's | `docs/ops/ENGINEERING_RUNBOOK.md` §5 |
| Giving a builder Docker access there gives away the whole host, because Docker runs as its administrator | how the Docker daemon works |

**What it costs.** A fault that only shows in a running system is found late, together with three or four other changes.
Then it takes a fix, a review, a new deployment and a new full run.

## 3. Design

### 3.1 A throwaway virtual machine

A copy is **a fresh Ubuntu machine with ordinary Docker, a clone of SquadOps, and nothing else.** On GitHub that is what a
hosted runner already is. On the deploy's host it is a small virtual machine, started for one engineering session and
deleted at its end.

**Revision 1 proposed a separate account with rootless Docker, and kept the virtual machine as the fallback.** The review
asked for guarantees that turn the order round:

| what has to hold | rootless Docker | a throwaway machine |
|---|---|---|
| The code under test can't touch the cleanup | It controls the account's Docker, and so the account that would clean up | The cleanup is outside the machine, in an account the code never reaches |
| Nothing is left for the next session | Shown by removing each kind of thing: volumes, images, files, user services | The machine's disk is deleted. The next one starts from a clean image |
| A build can't fill the host's disk | Needs quotas that count the account's many user ids | The machine's disk has a fixed size |
| Ports, sign-in addresses and tests stay as they are | Every port has to move, and with it each address that names one (§3.2) | The machine has its own `localhost`, so `docker-compose.yml` runs unchanged |
| The sandbox behaves as in the real deploy | Not known: its network has never been tried there | The same ordinary Docker |
| Limits and an end that hold | Docker doesn't support rootless mode as a system service, so the account itself runs it | One program, started by a system service with fixed limits |
| Its cost | None beyond the services | A second Ubuntu to keep current, and its memory is taken while it runs |

**On the host it needs little.** Its processor already offers virtual machines to ordinary accounts (`/dev/kvm`), and QEMU is
in Ubuntu's own packages.

### 3.2 What runs in it

`docker-compose.yml` as it is, with only the services that a try needs, named one by one:

| service | in a copy |
|---|---|
| PostgreSQL, Redis, RabbitMQ, Keycloak, Prefect | Its own, empty, gone with the machine |
| Runtime API, the six squad agents, the sandbox service | Built from the commit under test |
| Console and its proxy | When the change concerns them |
| Grafana, Prometheus, LangFuse, the exporters, the two solo agents | Left out |
| TensorFold | Never. Recorded answers (§3.7), and in phase 3 the engine that already runs |

- **Its passwords are its own,** made by the script that makes the real deploy's (`scripts/dev/ops/deploy_credentials.py`).
- **Its data is invented.** A copy of production's data stays the rehearsal's alone (SIP-0119 §3.8).
- **What differs from the real deploy, and so what a try can't show:** no engine or recorded answers, less memory, no
  dashboards, an empty database, and none of the host's own services.
- **Why no second compose file.** The review found that moving the ports by an ordinary merge publishes both the old and the
  new, and we reproduced it: the database came out on 5432 and on 15432. Even with `!override`, the sign-in addresses still
  named the old ports (`docker-compose.yml:234-239`, `infra/auth/squadops-realm.json:123-139`), and so do the integration
  tests (`tests/integration/conftest.py:407-442`). In a machine of its own none of that has to change.
- **A missing service is a failure.** The integration suite runs there with `SQUADOPS_REQUIRE_SERVICES=1`, as CI runs it.

### 3.3 What a builder may do without asking

Inside the machine, **everything**. It has administrator rights there, and uses the repository's ordinary commands:
`rebuild_and_deploy.sh` for one service or all, `docker`, the `squadops` CLI, `pytest`, a migration, a planted fault, a kill
in the middle of a cycle.

Around it, a builder may open and close sessions, start again from a clean machine, send in any commit of its own, and take
out what it recorded. **None of this asks the owner or a maintainer,** by day or by night, inside limits the owner sets once
(§3.5).

**It can't,** because nothing in or around the machine has the means:

- change the host, the machine's limits or what it may connect to;
- read a production password, private data or held-out material;
- touch the engine's settings, its other clients or its key file;
- approve a review, pass a required check, merge, or deploy to the real SquadOps.

**Only commits by the operator's own builders run in it,** never an outside contributor's pull request.

### 3.4 What keeps it apart, and how that is shown

**On the host, the machine belongs to an account made for it, `squadops-test`.** That account has no administrator rights,
isn't in the `docker` group, and holds no credential. A builder's key opens one command there and nothing else. The command,
the clean disk image and the limits are installed by an administrator from `main`, and that account can't change them.

Each attempt below has to fail. They are made in a new machine before any code under test is in it, and the ones marked † also from the
account. The host's side writes the result down, so neither the machine nor its code can vouch for itself. They are repeated
after a change to the setup or to the host's network.

| it must not | what stops it | the attempt |
|---|---|---|
| Read the real deploy's files, secrets, backups, held-out scenarios † | They aren't in the machine, and belong to another account | List and read them |
| Use the real deploy's Docker † | The socket is another group's | `docker ps` against it |
| Reach the deploy's database, queue, cache, runtime, workflow server and sign-in | The host's firewall, for that account's traffic: no route to the host itself, to private networks or to Tailscale | Each port, on `127.0.0.1` as the machine sees the host, on the host's address, its IPv6 address and its Tailscale address |
| Reach the local network † | The same | The router, and another computer on it |
| Reach the engine, before phase 3 | The same | Its port |
| Push code or write anywhere outside | It has no credential | A push to GitHub |
| Use up the host | Fixed memory, no swap, a low share of the processor, a disk of fixed size | Take all of each, while the real deploy and the engine stay healthy |
| Leave something behind | The disk is deleted | Leave a file, a container, a changed image and a scheduled job. The next machine has none of them |

**What it may reach:** the public package and image registries, and GitHub to read. In phase 3, one address of the engine.

**What this doesn't protect against:** a fault in QEMU or in the kernel's virtual machines that lets a guest out. It would
arrive in an account that holds nothing, which is why that account exists.

### 3.5 An engineering session

| the owner sets once | proposed |
|---|---|
| Sessions at the same time | One. Work in separate checkouts goes on beside it as today |
| Longest session | 12 hours |
| Memory, processor, disk | 12 GiB without swap, 6 of 20 cores at a low share, 40 GB (§3.6) |

**Six commands on the host,** and everything else happens inside the machine:

| command | what it does |
|---|---|
| `open [--hours N]` | Starts a clean machine for this builder, and answers with the way in |
| `send <commit>` | Puts a commit from the builder's own checkout in the machine's clone, so a branch can be tried before it is on GitHub |
| `status` | See below |
| `reset` | A clean machine, in the same session and with the time that was left |
| `hand-over <builder>` | Lets another builder go on where this one stopped |
| `close` | Takes the evidence out, then deletes the machine |

- **Nothing is rebuilt that didn't change.** Inside a session a builder rebuilds one service, restarts it, and keeps the data
  that shows a fault. `reset` is for when a clean start matters.
- **An upgrade is tried as one.** Start at an earlier commit, run a cycle, then change to the new commit and rebuild.
- **A builder whose own session breaks off** finds the machine as it was, and `status` says where things stand.
- **`status` answers from the host's side:** whether a machine runs, who has it, since when and until when, which commits
  were sent, the last command and whether it ended. What runs inside, and which step was last completed, is what the machine
  says of itself, and is shown as that.
- **It always ends.** The time limit belongs to the running service, set when it starts, so nothing has to look for abandoned
  sessions. On a close, a failure or the end of the time, the host's side copies the evidence out and deletes the disk. After
  a restart of the host, the folder of such disks is emptied before anything can use it.
- **The operator decides the rest:** who holds a session, what is tried, what it may spend, who reviews, and what comes next.
  SquadOps supplies the commands. It adds no scheduler, no queue and no record of work.

### 3.6 What it takes from the host

Read on the Spark on 2026-12-29 with nothing running in the squad: 79 GiB of memory available of 121, 20 cores, 593 GB of disk
free above a floor of 150 GB.

- **12 GiB is a first guess, to be measured.** The services in §3.2 use about 5 GiB at rest on the real deploy, 3.5 of them
  Keycloak's, which takes a share of what the machine has and so should take less here.
- **`open` refuses** when less than 40 GiB is available. That is the machine's 12 and the 24 below which the memory watchdog
  begins to act on swap, with 4 to spare. Two days before this design, the watchdog stopped the engine because a test
  run used swap (#3900). A machine without swap can't cause that.
- **`open` refuses while a counted Campaign runs,** by the rule the host already has for test runs. An operator closes the
  session before it starts one.
- **If it doesn't fit, services are left out first,** then the work moves to another computer. Nothing here needs new
  hardware.
- **When no session is open, nothing runs.** The clean disk image stays, a few gigabytes.

### 3.7 Model answers

- **Recorded answers by default.** The scripted squad exists (#2495), and `scripts/dev/record_llm_script.py` makes a script
  from a finished cycle. The packaged ones replay one project's soak (#2892). Phase 1 records a short `group_run` build. Batch
  1's core build is a candidate: 27 accepted files, no retry.
- **Phase 3 uses the engine that already runs.** No second engine, and no second copy of the model. The machine gets one
  forwarded address, the engine's, and a key of its own that can be revoked. That key asks for answers and does nothing else.
- **The real deploy always goes first, and the engine enforces it,** by the means §24fv built. Today the runtime switches off
  every other key while a Campaign has the engine to itself. The added rule: **the copy's key is on only while no run of the
  real deploy is in flight.**

  | which way | what happens |
  |---|---|
  | The copy asks while the deploy works | Its key is refused, so it gets `401`. The try waits or ends |
  | The deploy starts work while the copy generates | The runtime switches the key off, and lets the engine finish the one answer it is giving, for 30 seconds at most, as §24fv does. Then the deploy's run starts |

  A try that was cut off is recorded as **interrupted**. It is neither a pass nor a failure of the change, and it is started
  again from its beginning.
- **§24fv has never been tried live** (#3541). A copy's key is what its live try needs: a client from outside, which the engine
  has to refuse. So that try comes first, and phase 3 doesn't rest on it untested.

### 3.8 What a try shows

| level | what is done | when |
|---|---|---|
| **1. It stands** | The images build, every service is healthy and names the commit, sign-in works | Always |
| **2. It works** | One scripted cycle from its start to its end, across the queue, the agents, the sandbox and the database. `framework_smoke.py`'s checks hold | A change to code that runs |
| **3. The change does what it says** | The fault is shown on the old commit and gone on the new one, or the feature's acceptance is met | A change of behaviour |
| **4. It still builds an application** | A `group_run` build with the real engine, and the application is tried | A batch, before it is proposed. A change to prompts or models |

- **A scripted cycle says nothing** about a model, a prompt, an application's quality or speed. Its record already says that
  it was scripted.
- **What is kept, in one folder that `close` takes out:** the commit and its images' ids, the settings, the scenario and what
  was expected, the script's version or the model, what was seen, the times, the most memory and disk used, what failed and was corrected, and
  whether the machine was **clean** or **upgraded from** a named commit. It is scanned for credentials, limited in size, and
  read as data from a machine that ran untested code.
- **A later commit makes it void** for what that commit touches. The last evidence for a change comes from a clean machine.
- **It isn't an independent evaluation.** A copy checks SquadOps. Whether an application is accepted is the Campaign's own
  verdict, and held-out judgement is SIP-0113's.

**A pull request says it in one line of its Evidence:** "Tried in a test copy at `<commit>`, clean, levels 1 to 3: `<what was
done and seen>`." It replaces no required check and no review.

### 3.9 The life of a change, and of a batch

| step | where | what changes |
|---|---|---|
| Find a fault or a need, say what is expected, write it on a branch, run the unit tests | The builder's checkout | Nothing |
| **Try it, correct it, try again** | **A test copy, levels 1 to 3** | **New.** Batch 1 did this on the real deploy, after merging |
| Independent review of the exact commit, then the merge into `next` | GitHub | Nothing. The reviewer also reads the evidence |
| **Try `next` as a whole** | **A test copy, level 4** | **New.** What fails goes back to a branch, with no deployment spent on it |
| The owner authorizes the batch's one deployment | SIP-0119 §6.7 | Nothing. The owner sees what was tried |
| Backup, migration of the real data, deployment, verification by another identity | The real deploy | Nothing. Only the real deploy can show these |
| The owner's own try of an application, then `main` | The real deploy | Nothing for now (§7) |

**What goes away:** test data and restarts on the real deploy, and a second deployment because the first showed a fault.
**No authorization changes.**

## 4. What this doesn't do

- It doesn't change how anything reaches the real deploy, or who approves it.
- It gives no builder a right on the real deploy, its data, its Docker or its host.
- It isn't a staging environment. No machine is kept, watched or upgraded.
- It adds no replay, evaluation, deployment or orchestration of its own, and no service that runs between sessions.
- It is no condition for the batches under way, which go on as they do.

## 5. Alternatives

| alternative | why not, or not first |
|---|---|
| **Only GitHub's runners** | Taken, as phase 1. Alone it isn't enough: a builder can't look around in it, each try builds everything again, and it has no engine |
| **A separate account with rootless Docker** | Revision 1's choice. §3.1 says why not: its cleanup, its disk limit and its ports would each need something built |
| Separate databases in the real PostgreSQL | The scripts that set up a database create and change roles for the whole server (`infra/00-create-databases.sh`), and a migration under test must not run there |
| Deploy each branch to the real SquadOps | One bad branch stops the squad, and each try would need an approval and a backup |
| Give the builders Docker access | It gives them the whole host (§2) |
| Let the deploy service start test copies | It runs with the real Docker and holds the deploy's secrets |
| A second computer | The cleanest separation, and a cost. Nothing here stands in its way: the commands only need an address |

## 6. Phases

| phase | what is built | done when |
|---|---|---|
| **1. On GitHub's runners** | The recorded `group_run` script. `scripts/dev/test_copy.py`, which takes a clean Ubuntu machine from a commit to levels 1 and 2 and writes the evidence. A workflow that runs it for each pull request into `next` that changes code and each push to `next`, **not required for merging** | A clean runner goes from a commit to one accepted scripted cycle with nothing prepared by hand. Two planted faults, one in the runtime's start and one in an agent's handling of a task, both pass the unit tests and fail here |
| **2. Sessions on the deploy's host** | The setup as a script that the owner reads and an administrator runs. §3.5's six commands. The clean disk image | Every attempt in §3.4 fails as it should. An operator's builder, alone and without administrator rights, takes a real change through §3.9's first four steps, a failure and its correction included. A session left alone ends by itself. The real deploy stays healthy and the engine keeps answering throughout, and time, memory and disk are on the record |
| **3. The real engine** | The forwarded address, the copy's key, and §3.7's rule as an amendment to SIP-0109 §24fv | A `group_run` build finishes in the copy. The copy's key is seen refused in both directions of §3.7, and a cut-off try reads as interrupted |

- **Phase 1 needs no new right.** The workflow starts by itself on a pull request, as CI does.
- **Phase 2 builds on it.** The machine runs the same script, so what phase 1 proves carries over.
- **One night follows phase 2 or 3:** an unattended session of 8 to 12 hours, with several rounds of building and trying, on
  real work. It may count as an operator's commissioning evidence where it meets what that asks.

**The smallest sequence that can start:**
1. The recorded script, by itself.
2. `test_copy.py`, run by hand on a clean machine until level 2 passes. What a clean start lacks is fixed on the way.
3. The workflow, and the two planted faults.

**The first real change to take through it, in phase 2: #3686.** A squad profile that is edited while a cycle runs changes what
the rest of that cycle runs on, though SIP-0075 and SIP-0095 say that a cycle keeps its own. It is a real fault, no unit test
shows it, recorded answers are enough, and showing it on the real deploy would mean editing a live squad.

## 7. What the owner decides

1. **Whether to accept this design,** with the virtual machine in place of rootless Docker.
2. **Whether it belongs in 2.11,** as operational and verification hardening under the exception for D7, or waits.
3. **The ruling of 2026-12-25 on the integration suite.** Proposed: CI's result stays the one that counts, and a builder may
   also run the suite inside a test copy. No operator builds a test runner of its own.
4. **At phase 2: the setup on the host.** One account, QEMU, a firewall rule, one service with its limits, a disk image, and a
   key for each builder. With it, the standing leave to use sessions inside §3.5's limits. Removing those things undoes it.
5. **At phase 3: whether a copy may use the engine,** when the real deploy isn't.
6. **After two batches: what becomes required.** The count decides: faults found before and after a deployment, deployments
   saved, how long a round takes, what it cost the host, how often somebody had to step in, and how many changes a builder finished alone. Until then a copy is a
   condition for nothing.

## 8. Not verified yet

Each is answered by the phase named, before that phase can be done.

- **Phase 1: whether a clean SquadOps runs the scripted squad with nothing prepared by hand,** and starts at all with no
  inference engine to ask.
- **Phase 1: whether it fits a hosted runner.** GitHub lists 4 processors, 16 GB of memory and 14 GB of disk for public
  repositories, on Arm too, which is the Spark's processor. The disk is the doubt.
- **Phase 1: whether Keycloak takes less memory** on a smaller machine without being told to.
- **Phase 2: the exact network rules.** QEMU's own network needs no administrator, and lets a machine reach its host unless told
  otherwise. So the firewall rule is tried from inside, for each address in §3.4.
- **Phase 2: whether 12 GiB and 40 GB are enough** while the sandbox builds a web application.
- **Phase 2: how long things take:** to a clean machine, to a first full build, and to one service rebuilt.
- **Phase 3: what a copy's work costs the engine** in memory and speed, even when the deploy is idle.

## 9. Open points for the next reader

1. Is the virtual machine the right choice over rootless Docker, by §3.1's table?
2. Which attempt is missing from §3.4's table?
3. What could still be left out of phase 2?

## 10. What the outside review of revision 1 changed (2026-12-29)

| the review's point | what became of it |
|---|---|
| 1, 2, 3, 12: a builder works alone, for hours, by repeated rounds. An interrupted supervisor can tell where things stand | Taken: §1, §3.3, §3.5, §3.9 |
| 4: what is separate and what is shared | Taken: §3.2 |
| 5: the engine that runs, the deploy first in both directions | Taken: §3.7. Its condition, a live try of the reservation, comes first |
| 6: enforced limits on memory, processor and disk, and a measured cost | Taken: §3.5, §3.6. The times and the latency are measured when a phase is shown, and each session records only its own time, memory and disk |
| 7: isolation shown from the account and from inside, vouched for from outside. "Evaluate a disposable VM" if that isn't simple | Taken, and it changed the design: §3.1, §3.4 |
| 8: it always ends, and leaves nothing | Taken: §3.5. It replaces revision 1's "no timer frees it" |
| 9: the ports, the sign-in addresses, the tests' fixed addresses | Each was reproduced. The machine makes the second compose file unnecessary: §3.2 |
| 10: levels of verification, and what a record holds | Taken: §3.8 |
| 11: more existing designs to reconcile, and an earlier ruling | Taken: the intake check, §7 |
| 13, 14: the order, and a real change as the proof | Taken: §6. Phases 2 and 3 stay apart, because 3 waits for #3541's live try and 2 needn't |
| 15: a small thing, in 2.11 | Put to the owner: §7 |
