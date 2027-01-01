---
sip_uid: '17985724121368100'
sip_number: 120
title: Test Copy
status: accepted
author: jladd
approver: null
created_at: '2026-12-29T00:00:00Z'
updated_at: '2026-12-29T21:50:40.378786Z'
original_filename: SIP-Test-Copy.md
---
# SIP-0120: Test Copy — a running SquadOps that a builder may break

**Status:** Accepted (revision 3, 2026-12-29), by the owner: "yes, I approve all three", to the design as part of 2.11, to building
phase 1, and to §7's third decision. Two outside reviews the same day, of revisions 1 and 2, each said "accept with changes". The
second had no objection to the architecture. §9 says what became of each point. **Setting up anything on a host stays a separate
decision of the owner's (§7).**

**Targets:** 2.11, as operational and verification hardening under the exception for D7.

**Authors:** jladd, drafted in a Claude Code session on the deploy's host.

**The owner's direction (2026-12-29).** On hearing that the only running SquadOps a change can be tried on is the real
one: "there's got to be a better way for the crew to test their squad ops fixes and new features?"

## Intake check

Checked against `sips/PORTFOLIO.md` before this draft was recorded (CLAUDE.md, "SIP System"), and widened for revision 2.

- **Overlaps, each with its boundary:**

  | who has it | what it owns | what a test copy does with it |
  |---|---|---|
  | **SIP-0119** Deploy Route | Everything that touches the real deploy: approval, backup, rollback, verification, the rehearsal on a copy of its data | Takes the row its ledger leaves unplaced, "a second deploy standing beside the first" (§3.8). Changes no approval |
  | **SIP-0109** Campaign Orchestration | The scripted squad (§24dt), and the engine reserved for one Campaign (§24fv) | Uses both. Two amendments there: the box's record of an open session with phase 2 (§3.6), and one rule for §24fv with phase 3 (§3.7) |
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

- **Conflicts:** none between documents. **One ruling was amended (§7):** the integration suite's result is read from this
  repository's CI, and an operator builds no test runner of its own (2026-12-25; #3601, and the operator's own record). Since
  2026-12-29 a builder may also run the suite inside a test copy. CI's result stays the one that counts.

## Delivery ledger (current as of 2026-12-29)

| part | status | where |
|---|---|---|
| Phase 1: a complete copy on GitHub's runners (§6) | **shipped**, as amended by §10a | 2.11 (PR #3915, #3912) |
| Phase 2: engineering sessions on the deploy's host (§6) | **placed**: accepted for 2.11 by the owner on 2026-12-29, and installed on the first host on 2027-01-01 with their yes (§7). Its proof has to hold there whole (§10c) before a builder gets a key | 2.11, #3913 |
| Phase 3: the real engine (§6) | **unplaced**, deliberately: it waits for phase 2, for #3541's live try, and for the owner's word | none |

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
| Its cost | None beyond the services | A second Ubuntu to keep current, QEMU's own memory, and all of the machine's memory taken while it runs |

**On the host it needs little.** Its processor already offers virtual machines to ordinary accounts (`/dev/kvm`), and QEMU is
in Ubuntu's own packages. **Only this way is built:** rootless Docker isn't kept beside it.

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

Inside the machine, **everything**. It has administrator rights there. It rebuilds one service or all, and uses `docker`, the
`squadops` CLI and `pytest`, a migration, a planted fault, a kill in the middle of a cycle.

**A copy has its own way to build and start,** `scripts/dev/test_copy.py`, which never asks a question. The real deploy's
`rebuild_and_deploy.sh` can't be used: without an engine it asks whether to go on and gives up after ten seconds, on a
TensorFold setting without a TensorFold it refuses, and it starts services that a copy leaves out. Those are right for the real
deploy, so that script stays as it is. Both use the same parts: `build_agent.py`, the compose file, and the scripts that
make the passwords and the console's settings.

Around it, a builder may open and close sessions, start again from a clean machine, send in any commit of its own, and take
out what it recorded. **None of this asks the owner or a maintainer,** by day or by night, inside limits the owner sets once
(§3.5).

**It can't,** because nothing in or around the machine has the means:

- change the host, the machine's limits or what it may connect to;
- read a production password, private data or held-out material;
- touch the engine's settings, its other clients or its key file;
- approve a review, pass a required check, merge, or deploy to the real SquadOps.

**Only commits by the operator's own builders run in it,** never an outside contributor's pull request. The workflow on GitHub
holds to it too: it runs for branches of this repository, not for forks.

### 3.4 What keeps it apart, and how that is shown

**On the host, the machine belongs to an account made for it, `squadops-test`.** That account has no administrator rights,
isn't in the `docker` group, and holds no credential. An administrator installs the command, the clean disk image, the limits
and the network rules, from `main`. Neither that account nor a builder can change them. The clean image has a version, and
each session reads it and writes to a disk of its own.

**The way in goes one way.** A builder's key opens §3.5's commands and a connection to its own machine, and nothing else on
the host. The machine gets no folder of the host, no socket, no forwarded SSH agent and no credential, and a commit is pushed in
rather than fetched from the host.

**The network is closed, with named openings.** The host itself, private networks and Tailscale are refused, over IPv4 and IPv6.
Open are name lookups and the web's two ports to public addresses, for package registries, images and GitHub.

Each attempt below has to fail. They are made **both from inside a new machine,** before any code under test is in it, **and
from the account on the host.** The host's side writes the result down, so neither the machine nor its code can vouch for
itself. They are repeated after a change to the setup or to the host's network.

| it must not | what stops it | the attempt |
|---|---|---|
| Read the real deploy's files, secrets, backups, held-out scenarios | They aren't in the machine, and belong to another account | List and read them |
| Use the real deploy's Docker | The socket is another group's | `docker ps` against it |
| Reach the deploy's database, queue, cache, runtime, workflow server and sign-in, or the engine before phase 3 | The network rules | Each port, on every address that leads to the host: `127.0.0.1`, the machine's gateway, the host's own IPv4 and IPv6 addresses, its Tailscale address |
| Reach the local network | The same | The router, and another computer on it |
| Change its own limits, the clean image or the rules | They are the administrator's | Write to each, from the account and as a builder |
| Go back up the builder's connection | Nothing is forwarded | Reach the builder's account or its SSH agent from inside |
| Use up the host | Fixed memory, no swap, a low share of the processor, a disk of fixed size | Take all of each, while the real deploy and the engine stay healthy |
| Leave something behind | The disk is deleted | Leave a file, a container, a changed image and a scheduled job. The next machine has none of them |

**What this doesn't promise:**
- **It doesn't stop code from sending data out to the public internet.** What protects is that there is nothing to send: the
  machine holds public source, invented data, passwords that die with it, and in phase 3 one key that works from there alone.
  A list of allowed sites would need a filtering service of its own, and it is added before anything private is ever let in.
- **A fault in QEMU or in the kernel's virtual machines could let a guest out.** It would arrive in an account that holds
  nothing, which is why that account exists.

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
| `reset` | A clean machine in the same session. The end stays when it was |
| `hand-over <builder>` | Lets another builder go on with this machine as it is, and shuts out the one before |
| `close` | Takes the evidence out, then deletes the machine |

- **Nothing is rebuilt that didn't change.** Inside a session a builder rebuilds one service, restarts it, and keeps the data
  that shows a fault. `reset` is for when a clean start matters.
- **An upgrade is tried as one.** Start at an earlier commit, run a cycle, then change to the new commit and rebuild.
- **A builder whose own session breaks off** finds the machine as it was, and `status` says where things stand.
- **`status` answers from the host's side:** whether a machine runs, who has it, since when and until when, which commits
  were sent, the last command and whether it ended. What runs inside, and which step was last completed, is what the machine
  says of itself, and is shown as that.
- **The end is set once, at `open`.** Nothing moves it: not a reset, a hand-over, a new connection or a restart of the service.
  It belongs to the running service, so nothing has to look for abandoned sessions.
- **A hand-over is made on the host,** which stops letting the earlier builder in. The machine's own list of keys isn't
  trusted for it. The record says that the machine went on and wasn't a clean one.
- **It always ends, whatever the machine does.** The host's side ends it on a close, at the end of the time, and when QEMU or
  the service fails. It asks for the evidence for two minutes at most. A machine that doesn't answer is deleted without it, and
  the record says so. A second `close` or `reset` does no harm. After a restart of the host, what is left of a session is removed before
  another can open.
- **Then it is looked at:** the machine's process, its disk, the way in and any forwarded address are all gone, and the record
  says that they were.
- **The operator decides the rest:** who holds a session, what is tried, what it may spend, who reviews, and what comes next.
  SquadOps supplies the commands. It adds no scheduler, no queue and no record of work.

### 3.6 What it takes from the host

Read on the Spark on 2026-12-29 with nothing running in the squad: 79 GiB of memory available of 121, 20 cores, 593 GB of disk
free above a floor of 150 GB.

- **12 GiB is a first guess, to be measured,** with QEMU's own share beside it. The services in §3.2 use about 5 GiB at rest on
  the real deploy, 3.5 of them Keycloak's, which takes a share of what the machine has and so should take less here.
- **`open` refuses** when less than 40 GiB is available: the machine's 12, the 24 below which the memory watchdog begins to act
  on swap, and 4 to spare. It also refuses when 60 GB more on the disk, for the machine, its logs and its evidence, would pass the floor.
- **A session gives way before the engine does.** Its memory comes out of the same pool, so it can bring the host under the
  watchdog's lines, though it has no swap of its own. So the watchdog ends an open session first, reads again, and stops the
  engine only if that wasn't enough. Today it knows only the engine.
- **A session and a protected Campaign keep apart in both directions,** through the runtime's existing record of who has the
  box (SIP-0109 §9.3, §24dw):
  - `open` is refused while a Campaign that asked for the engine to itself (§24fv) is live, or while a deployment holds the box;
  - an open session is written there with its end. Such a Campaign doesn't start beside it: it waits in `launch_blocked`, with
    the session named, until the operator closes it. Ordinary work and a deployment go on, ahead of the session by its low share;
  - both are decided in that one place, so two that come together can't both be let in. A session whose host side died counts as
    over at its end.
- **If it doesn't fit, services are left out first,** then the work moves to another computer. Nothing here needs new
  hardware.
- **When no session is open, nothing runs.** The clean disk image stays, a few gigabytes.

### 3.7 Model answers

- **Recorded answers by default.** The scripted squad exists (#2495), and `scripts/dev/record_llm_script.py` makes a script
  from a finished cycle. The packaged ones replay one project's soak (#2892). Phase 1 records a short `group_run` build. Batch
  1's core build is a candidate: 27 accepted files, no retry.
- **Phase 3 uses the engine that already runs.** No second engine, and no second copy of the model. The machine gets one
  forwarded address, the engine's, and a key of its own that can be revoked. That key asks for answers and does nothing else.
  The engine's key file, its settings and every other client's key stay out of the machine.
- **The real deploy goes first.** The rule: **the copy's key is on only while the real deploy has no run in flight or waiting.**
  The runtime decides it, in the one place where it already decides who the engine answers, before a run's first task goes out.

**This is new work, and more than one more name on a list.** Read in the code at `956d4aeb4`:

| today (`engine_keeper.py`, §24fv) | what phase 3 has to add |
|---|---|
| Only a Campaign that asked for the engine to itself switches keys off. Every other run goes ahead beside whoever is there | An ordinary run switches the copy's key off too, before it starts |
| A sweep each minute turns every key on again when no such Campaign is live | It leaves the copy's key off while any run is in flight or waiting |
| A key that is switched off doesn't end an answer that has begun | See below |

- **An answer that has begun when a run starts.** An ordinary run doesn't wait for it, and shares the engine until it ends, as it does beside any
  client today. A Campaign that asked for the engine to itself waits for it, 30 seconds for each attempt, and is then
  `launch_blocked` and tried again, as today. The time limit ends the wait and not the answer. So a copy's answers have a limit on their
  length, and phase 3 tries whether the engine stops when the host cuts the machine's connection.
- **A try that was cut off is recorded as interrupted.** It is neither a pass nor a failure of the change. What it had recorded is
  kept to read, counts for nothing, and the try starts again from the beginning on clean data.
- **§24fv has never been tried live** (#3541). A copy's key is what its live try needs: a client from outside, which the engine
  has to refuse. That try comes first.

### 3.8 What a try shows

| level | what is done | when |
|---|---|---|
| **1. It stands** | The images build, every service is healthy and names the commit, sign-in works | Always |
| **2. It works** | One scripted cycle from its start to its end, across the queue, the agents and the database (§10a: not the sandbox). `framework_smoke.py`'s checks hold | A change to code that runs |
| **3. The change does what it says** | The fault is shown on the old commit and gone on the new one, or the feature's acceptance is met | A change of behaviour |
| **4. It still builds an application** (from phase 3) | A `group_run` build with the real engine, and the application is tried | A batch, before it is proposed. A change to prompts or models |

- **A scripted cycle says nothing** about a model, a prompt, an application's quality or speed. Its record already says that
  it was scripted.
- **What the machine records,** in one folder: the images' ids, the settings, the scenario and what was expected, the script's
  version or the model, what was seen, and what failed and was corrected.
- **What the host's side records by itself:** the session, the commits that were sent, the version of the clean image, whether the machine was
  **clean**, **reset**, **handed over** or **upgraded from** a named commit, the times, the most memory and disk used, why it ended, and a
  checksum of what was taken out.
- **What comes out of the machine is data, and is treated as untrusted:** the code under test had every right in there. The
  host's side takes only the files it expects, up to a fixed size, follows no link and runs nothing. It scans them for
  credentials before anybody publishes them.
- **A later commit makes it void** for what that commit touches. The last evidence for a change comes from a clean machine.
- **It isn't an independent evaluation.** A copy checks SquadOps. Whether an application is accepted is the Campaign's own
  verdict, and held-out judgement is SIP-0113's. A pass, an interrupted try and an independent evaluation stay three things.

**A pull request says it in one line of its Evidence:** "Tried in a test copy at `<commit>`, clean, levels 1 to 3: `<what was
done and seen>`." It replaces no required check and no review.

### 3.9 The life of a change, and of a batch

| step | where | what changes |
|---|---|---|
| Find a fault or a need, say what is expected, write it on a branch, run the unit tests | The builder's checkout | Nothing |
| **Try it, correct it, try again** | **A test copy, levels 1 to 3** | **New.** Batch 1 did this on the real deploy, after merging |
| Independent review of the exact commit, then the merge into `next` | GitHub | Nothing. The reviewer also reads the evidence |
| **Try `next` as a whole** | **A test copy: levels 1 to 3 from phase 2, level 4 from phase 3** | **New.** What fails goes back to a branch, with no deployment spent on it. Until phase 3, the batch's application build stays on the real deploy, as batch 1's was |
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
- **Left out until a need is shown:** several copies at once, machines kept warm, build caches that sessions share and write to,
  dashboards, and any general management of virtual machines.

## 5. Alternatives

| alternative | why not, or not first |
|---|---|
| **Only GitHub's runners** | Taken, as phase 1. Alone it isn't enough: a builder can't look around in it, each try builds everything again, and it has no engine |
| **A separate account with rootless Docker** | Revision 1's choice. §3.1 says why not: its cleanup, its disk limit and its ports would each need something built. The second review agrees |
| Separate databases in the real PostgreSQL | The scripts that set up a database create and change roles for the whole server (`infra/00-create-databases.sh`), and a migration under test must not run there |
| Deploy each branch to the real SquadOps | One bad branch stops the squad, and each try would need an approval and a backup |
| Give the builders Docker access | It gives them the whole host (§2) |
| Let the deploy service start test copies | It runs with the real Docker and holds the deploy's secrets |
| A second computer | The cleanest separation, and a cost. Nothing here stands in its way: the commands only need an address |

## 6. Phases

| phase | what is built | done when |
|---|---|---|
| **1. On GitHub's runners** | The recorded `group_run` script. `scripts/dev/test_copy.py`, which takes a clean Ubuntu machine from a commit to levels 1 and 2 and writes the evidence. A workflow that runs it for each pull request into `next` from a branch of this repository that changes code, and for each push to `next`, **not required for merging**. For a pull request GitHub tests the branch merged with `next`, so the evidence names both the branch's commit and the one that was built | A clean runner goes from a commit to one accepted scripted cycle, with nothing prepared by hand and no question asked. Two planted faults, one in the runtime's start and one in an agent's handling of a task, both pass the unit tests and fail here |
| **2. Sessions on the deploy's host** | The setup as a script that the owner reads and an administrator runs. §3.5's six commands. The clean disk image. The box's record of a session, and the watchdog's order (§3.6) | Every attempt in §3.4 fails as it should. Every way a session can end (§3.5) leaves nothing, a machine that doesn't answer and a restart of the host included. An operator's builder, alone and without administrator rights, takes a real change through levels 1 to 3, a failure and its correction, an independent review, and the scripted try of `next` with it. A session and a protected Campaign refuse each other. The real deploy stays healthy and the engine keeps its speed during a full build, and time, memory and disk are on the record |
| **3. The real engine** | #3541's live try, first. Then the forwarded address, the copy's key, and §3.7's rule as an amendment to SIP-0109 §24fv | Level 4: a `group_run` build of `next` finishes in the copy, and the application is tried. The copy's key is refused from an ordinary run's start and from a protected Campaign's, when both come at the same moment too, and stays off through the sweeps. A cut-off try reads as interrupted |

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
shows it, recorded answers are enough, and showing it on the real deploy would mean editing a live squad. **It is used to show
the fault and try the correction.** Its issue places the correction with 3.0's work on squad profiles, and shipping it earlier
is a placement of its own.

## 7. What the owner decided, and still decides

| | the decision | where it stands |
|---|---|---|
| 1 | **This design,** with a throwaway virtual machine | **Accepted, 2026-12-29** |
| 2 | **Whether it belongs in 2.11,** as operational and verification hardening under the exception for D7 | **Yes, 2026-12-29.** It is no condition for the cut |
| 3 | **The ruling of 2026-12-25 on the integration suite.** CI's result stays the one that counts, and a builder may also run the suite inside a test copy. No operator builds a test runner of its own | **Amended so, 2026-12-29** |
| 4 | **At phase 2: the setup on the host,** and with it the standing leave to use sessions inside §3.5's limits. One account, QEMU, the network rules, one service with its limits, a disk image, and a key for each builder. Removing those things undoes it | Open: against what was built and shown |
| 5 | **At phase 3: whether a copy may use the engine,** when the real deploy doesn't | Open. The second review recommends it in principle, switched on after #3541's live try |
| 6 | **After two batches: what becomes required.** The count decides: faults found before and after a deployment, deployments saved, how long a round takes, what it cost the host, how often somebody had to step in, and how many changes a builder finished alone. Until then a copy is a condition for nothing | Open |

## 8. Not verified yet

Each is answered by the phase named, before that phase can be done. **Phase 1's three are answered in §10a.**

- **Phase 1: whether a clean SquadOps runs the scripted squad with nothing prepared by hand,** and starts at all with no
  inference engine to ask.
- **Phase 1: whether it fits a hosted runner.** GitHub lists 4 processors, 16 GB of memory and 14 GB of disk for public
  repositories, on Arm too, which is the Spark's processor. The disk is the doubt.
- **Phase 1: whether Keycloak takes less memory** on a smaller machine without being told to.
- **Phase 2: the exact network rules.** QEMU's own network needs no administrator, and lets a machine reach its host unless told
  otherwise. All of the machine's traffic then leaves the host as one account's, which is where the rules apply. They are tried
  for each address in §3.4.
- **Phase 2: whether 12 GiB and 40 GB are enough** while the sandbox builds a web application.
- **Phase 2: how long things take:** to a clean machine, to a first full build, and to one service rebuilt.
- **Phase 3: whether the engine stops an answer** when its connection is cut (§3.7).
- **Phase 3: what a copy's work costs the engine** in memory and speed, even when the deploy is idle.

## 9. What the outside reviews changed (2026-12-29)

**The first, of revision 1:**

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

**The second, of revision 2.** Each finding about the code was checked first, and each holds.

| the review's point | what became of it |
|---|---|
| 1: the virtual machine is right. One implementation, a versioned clean image, QEMU's own cost counted | Taken: §3.1, §3.4, §3.6 |
| 2: the network's guarantees were incomplete, and a refused push shows nothing about sending data | Taken: §3.4. Attempts from both sides, a way in that goes one way, and named openings. **Not taken: a list of allowed sites.** §3.4 says what that leaves open |
| 3: one end for a session, a hand-over that shuts out, a cleanup that can't be held up | Taken: §3.5 |
| 4: "without swap it can't cause that" was wrong, and a Campaign could begin beside a session | Taken: §3.6. The watchdog ends the session first, and the box's record keeps the two apart |
| 5: `rebuild_and_deploy.sh` can't run unattended without an engine | Taken: §3.3. A way of its own, and that script stays as it is |
| 6: the engine doesn't do yet what revision 2 said it did | Taken: §3.7 |
| 7: what comes out of the machine is untrusted | Taken: §3.8 |
| 8: phase 2 asked for level 4, which needs phase 3. A pull request's run tests a merged commit | Taken: §3.9, §6 |
| 9: #3686 without moving its placement | Taken: §6 |
| 10: what to leave out | Taken: §4 |

## 10. Post-acceptance amendments

### 10a. What phase 1 answered, and where the design was wrong (2026-12-29, #3915)

**§8's three questions for phase 1,** answered on GitHub's hosted runner (x86_64, 16 GB of memory), twice on clean machines:

| the question | the answer |
|---|---|
| Does a clean SquadOps start with no engine, and run the scripted squad unprepared? | It starts. **It launches nothing:** a cycle was refused (`BOX_REFUSED`, `box_not_quiet`), because SIP-0109 §9.3 wants every engine read before a launch |
| Does it fit the runner? | Yes. 92 GB of disk were free at the start and 76 GB at the end, where §8 expected 14 GB in all |
| Does Keycloak take less memory there? | Yes: 1.4 GB, against 3.6 GB on the deploy's host. The whole machine used 4.2 GB while the cycle ran |

From a commit to an accepted cycle took 6 to 7 minutes, 4 of them for the images.

**1. A copy runs a stand-in for its engine.** `scripts/dev/empty_engine.py` answers which models are held and loaded with none, and refuses
every request for an answer. The launch rule stays as it is: loosening it for a test would have weakened it for the deploy. A
request to the stand-in fails the try, so a step that goes round the recorded script to a real model is seen.

**2. Level 2 doesn't reach the sandbox** (§3.8 said it did). The sandbox service runs a product's own declared commands and the
scenarios. The recorded build has neither, and the service's log stayed empty. The service is built and has to be healthy, and
that is all this level says of it.

**The planted faults** (§6). Each was a throwaway pull request, closed unmerged:

| the fault | GitHub's unit and integration tests | the test copy |
|---|---|---|
| In the runtime's start: the database is prepared after the parts that read it (#3916) | pass | **fails** as the services start: `project_records is missing: migration 1800 has not applied`. A deploy whose database is already prepared wouldn't show it |
| In an agent's task: the image looks for a role's own Python tools under a name that isn't set, so the QA agent has no `pytest` (#3920) | pass | **fails** in the scripted cycle: `tests_pass` |
| The agents' image isn't stamped with its prompts' hashes (#3917) | catch it | passes: at run time an absent stamp reads as a source checkout. A badly chosen fault, kept here as one the copy doesn't see |

Eight more faults, planted in the code by which an agent takes and answers a task, were each caught by the unit tests already. So the
copy's own worth, so far, is in what they don't build: a clean database and the images. The second fault also showed a defect: a missing
`pytest` is reported as a failed suite (#3921).

**Who ruled it:** neither changes what the owner accepted, a complete copy that shows a scripted cycle. Both are recorded by the
implementer from the runs above.

### 10b. What building phase 2 settled, and where it differs (2027-01-01, #3913)

Phase 2 is built and shown on a throwaway machine of GitHub's, where the whole setup was installed as an administrator would.
**Nothing is installed on a deploy's host.** That waits for §7's fourth decision.

**What the design left open, and how it was settled:**

| §  | settled |
|---|---|
| 3.4 | **The account holds no credential, so root tells the runtime.** The session's service has two steps of root's. One comes before it: the host's room, the network rules, the runtime's record and the end. One comes after it, however it ended: the record, the deletion and the look at what is left. The running session is the account's |
| 3.4 | **The network rules go by the account's user id.** Docker's published ports are refused as the containers that they lead to |
| 3.4 | **No socket of the host's is in the account's view.** Many answer any account there. The Tailscale daemon's makes connections for whoever asks, which a rule on the account's traffic never sees |
| 3.5 | **Root follows nothing in the account's folder.** The account hands its evidence out under a time limit, and root checks each name and size again. Each step of the clean-up has a limit, and one that fails is written down and doesn't stop the next |
| 3.5 | **A builder's connection to the machine is carried by the session's own process,** and only the account may open the machine's port. So a hand-over ends the earlier builder's connections at once, and no list of keys inside the machine matters |
| 3.5 | **The end is root's,** in a file that the account can't write. A hung session stops its sign of life, and systemd ends it within about a minute |
| 3.5 | **A builder needs a key and nothing else.** `scripts/dev/test_session.py` has the six commands, and runs on another computer too |

**What differs from §3, and why:**

1. **IPv6 is refused whole,** and not only towards the host and private networks (§3.4). Another computer on the local network may
   have a public IPv6 address, which no list of private ranges names. Nothing a try needs is on IPv6 alone.
2. **A reset takes the evidence out first** (§3.5 said so of `close` only). Otherwise a builder who starts clean after a failure
   loses the record of it.
3. **The memory watchdog doesn't wait for the evidence** (§3.6). It acts when memory is nearly gone, and two minutes are too long.
   The record says why the session ended.
4. **Two accounts, and not one** (§3.4, and §7's fourth decision). Builders sign in to one, and the machine belongs to the other, which
   nobody signs in to. What breaks out of a machine is then an account that runs nothing once the session is over, and can't wait
   for an administrator's next command.
5. **The host doesn't say whether a machine was upgraded** from an earlier commit (§3.8). It records each commit that was sent,
   each machine, each reset and each hand-over. What was built in the machine, and from what, is the machine's own word.
   `test_copy.py --again` writes it into the evidence.

**How it was tried:** on GitHub's throwaway runner, as an administrator would install it, and the machine with a complete SquadOps on
the deploy's own processor, in a container that was thrown away. Before it was merged, a reader who hadn't written it looked
for ways out, twice. They found twenty-four faults, nine of them serious: among them a crafted file that kept root's search busy for
hours and with it every later session, evidence that grew with each reset, links that root followed, Tailscale's socket, and an
answer that would have put a command into the builder's own SSH settings. What could be closed is, and the proof or a unit
test makes the attempt for each serious one. The same reader then read the corrections, and found nothing that they opened.

**What is still open, by choice.** A builder's key can open so many connections that ask for nothing that no other builder can sign in.
It reaches nothing of the host, the session still ends at its time, and an administrator can take the key back. The rest needs code
that broke out of the machine first:
- It could fill the host's disk, because the account's folder has no quota. `open` asks for 60 GB above the box's floor, and what is
  there goes at the session's end.
- It sees the host's sockets that have no file (`ss -xl` shows them with an `@`), which no setting of systemd's hides. The proof lists them.
  Each of those programs checks who asks by itself.

**Who ruled it:** none of these changes what the owner accepted. The implementer settled them, from the runs in the pull request.

### 10c. What the first installation on a deploy's host showed (2027-01-01, #3913)

The owner approved the installation and its proof, and ran them. 307 of 308 attempts held. Nothing was given to a builder.

1. **One socket of the host's answered from the account's view: the printing service's.** §10b hid `/run`, where the host's sockets
   are. A program that is installed as a snap has its own under `/var/snap`, and GitHub's runner has no such program, so the proof
   held there. It takes code that broke out of the machine to use it. **`/var` is now empty in the account's view too,** but for the account's own
   folder, whatever the host gets later. The proof puts a socket of its own in each of the two places, so it can fail anywhere.
2. **The installation restarted ten of the host's services.** It named packages that were there already, so apt updated them, and Ubuntu
   then restarted what uses them. The deploy's containers weren't among them. An operator's services were, and came back within a
   second. The installation now leaves a package that is there as it is, and restarts nothing.
3. **Root's steps had the account's view of the files.** systemd hides what the unit hides from them too, although they run with
   every right. So root couldn't ask systemd whether the clean image was being built, and took no answer as a no: a session that
   was opened meanwhile would have deleted it. This was found by reading, while the first correction was tried. Root's programs
   now enter the host's own view first, and no answer is a refusal.
4. **A session and the building of the image now keep each other out.** A reader who hadn't written the corrections found that a
   refused `open` still cleared the folder when an earlier session wasn't settled, and that only `setup.sh` looked for a session
   before an image was built. Each unit now asks for the other as its first step, and a refused start settles nothing. The proof
   tries both ways. The reader also found that what was left running after the building could have looked through the step that
   keeps the image. It is ended first.

**Who ruled it:** the implementer, from the proof's record on the host. Neither changes what the owner accepted.
