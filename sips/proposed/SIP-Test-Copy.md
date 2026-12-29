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

**Status:** Proposed (revision 1, 2026-12-29), for the owner's review and an outside review. **Nothing in it is built or
installed.** Accepting it would commit to the design. Setting up an account on a host stays a separate decision of the
owner's (§7).

**Authors:** jladd, drafted in a Claude Code session on the deploy's host.

**The owner's direction (2026-12-29).** On hearing that the only running SquadOps a change can be tried on is the real
one: "there's got to be a better way for the crew to test their squad ops fixes and new features?"

## Intake check

Checked against `sips/PORTFOLIO.md` before this draft was recorded (CLAUDE.md, "SIP System").

- **Overlaps, each with its boundary:**
  - **SIP-0119 Deploy Route.** Its ledger leaves "a second deploy standing beside the first" unplaced (§3.8), because the
    compose file fixes 27 container names and every host port. This SIP takes that part. SIP-0119 keeps everything that
    touches the real deploy: the approval, the rollback, the verification, and the rehearsal on a copy of its data.
  - **SIP-0081 Profile-Driven Bootstrap, and the Edge Deployment Profile** (cluster 12). They say how an environment
    that is meant to last is set up. A test copy is thrown away, and adds no bootstrap profile.
  - **SIP-0102 Ephemeral Application Sandbox.** It runs the applications that the squad builds. Here the whole of
    SquadOps runs apart, its sandbox service included, unchanged.
  - **SIP-0109 §24fv.** While a counted Campaign has the engine to itself, every other client's key is refused. A test
    copy that may use the engine is one more such client (§3.5).
  - **Test Bay** (cluster 6; its deprecation is ruled). It was a proving ground for a squad that improves itself. This is
    a tool for whoever changes SquadOps, and it decides nothing.
- **Conflicts:** none found.

## Delivery ledger (current as of 2026-12-29)

| part | status | where |
|---|---|---|
| Phase 1: the copy itself, shown on GitHub's runners (§6) | **unplaced**: the design waits for its review | none |
| Phase 2: the account on the deploy's host (§6) | **unplaced**: it also needs the owner's word on the setup | none |
| Phase 3: the real engine (§6) | **unplaced**: it also needs the owner's word on the engine | none |

**What closes this SIP:** every row shipped, or dropped by a numbered amendment.

## 1. Summary

A builder is anyone who changes SquadOps: a maintainer, or a member of an operator's crew. A builder can start a second,
complete SquadOps from any commit, use it, break it and throw it away. Nobody has to approve that, because the copy can't
reach the real deploy's data, passwords or containers. It answers with recorded model answers by default, so it costs
nothing and doesn't touch the inference engine.

The deploy route (SIP-0119) then has one job: putting a finished, already tried batch in service.

## 2. The problem

| fact | where |
|---|---|
| A pull request is shown by unit tests and by a database suite on GitHub. No check starts SquadOps and runs a cycle on it | `.github/workflows/ci.yml` |
| So a change first runs in a real SquadOps when its whole batch is deployed, after it has merged | SIP-0119 §3.8: "A change is tried after it merges and before it is in service" |
| On the deploy's host, a builder can't run the database suite either: its ports are the deploy's. #3907's author was refused at the database's sign-in, and waited for GitHub | `docs/ops/ENGINEERING_RUNBOOK.md` §5 |
| Giving a builder Docker access there gives away the whole host. An account that can start containers can mount the host's disk and act as its administrator | how the Docker daemon works: it runs as root |

**What it costs.** A fault that only shows in a running system is found late, together with three or four other changes.
Then it takes a fix, a review, a new deployment and a new full run.

## 3. Design

### 3.1 Where it runs

**On the deploy's host, under an account of its own, `squadops-test`, with a Docker daemon of its own that has no
administrator rights** (Docker's rootless mode).

- Everything that daemon starts belongs to that account. It can't mount what the account can't read, and it doesn't see
  the real deploy's containers, images, volumes or networks.
- Container names can't clash, because they belong to another daemon. That removes one of SIP-0119's two obstacles without
  touching `docker-compose.yml`. The other, the ports, is §3.2's.
- **It is no builder's own account, on purpose.** Two services in the copy hold the Docker socket (`neo` and the sandbox
  service), so the code under test controls the account it runs in. That account therefore holds nothing worth taking: no
  GitHub credential, no model key, no private product.
- **A builder reaches it over SSH, from this host only:** one key for each builder account, limited to the host's own
  address and without forwarding. A `sudo` rule wouldn't do, because a crew member's service may forbid gaining any
  right (`NoNewPrivileges`).
- **Source goes in and nothing comes back by itself.** A builder pushes a commit into a repository in that account
  (`git push` over the same SSH), so a branch can be tried before it is on GitHub.
- **It runs as a user service that starts with the host** (`loginctl enable-linger`). Docker doesn't support rootless mode
  as a system-wide service.

### 3.2 What it runs

The ordinary `docker-compose.yml`, plus one new file, `docker-compose.test-copy.yml`, as the engines' files are added today.
The new file changes only what has to differ:

| what | in the copy |
|---|---|
| Ports | Published on `127.0.0.1` only, each at the real one plus 10000: the runtime at 18001, the sign-in service at 18180, the database at 15432 |
| The Docker socket, in the two services that mount it | The copy's own daemon's |
| The sandbox's folders | In the account's home, and never the shared `/tmp/squadops-sandbox` |
| Services started | The database, cache, queue, sign-in service, workflow server, runtime, the six agents, the sandbox service and the console. Not the dashboards, the exporters or the model tracing |
| Model answers | Recorded ones (§3.5) |
| Memory | A limit for the sign-in service, which uses 3.5 GiB on the real deploy and needs far less here |

**A guard keeps the two files in step.** A test fails when `docker-compose.yml` publishes a port, or mounts a Docker
socket, that the new file neither moves nor drops. Otherwise a service added later would reach for the real deploy's port.

**Its passwords are its own,** made at each fresh start by the script that makes the real deploy's
(`scripts/dev/ops/deploy_credentials.py`). None is copied.

### 3.3 What keeps it apart, and how that is shown

Each line is tried when the account is set up, and again by `status --isolation` (§3.4). An attempt that succeeds is a
failure, and the copy doesn't start until it is explained.

| it must not | what stops it | the attempt that must fail |
|---|---|---|
| Read the real deploy's files: `.env`, secrets, backups, held-out scenarios | File permissions: another account's home | A container of the copy mounts the deploy's folder and lists it |
| Control the real deploy's containers | The socket belongs to root and the `docker` group, which the account isn't in | `docker ps` against the real socket |
| Reach the real deploy's ports. The host publishes the database, the queue, the runtime and the sign-in service on every address | A firewall rule for this one account: no route to the host's own addresses or the local network. If the rule were lost, the passwords still differ | From a container, a connection to the real database and to the real runtime |
| Reach what the host serves to itself, the engine included | Rootless Docker's default, which refuses the host's `127.0.0.1` | From a container, the engine's address |
| Use up the host's memory | A limit on everything the account runs: 12 GiB and no swap (§3.6) | A container that allocates past it is stopped, and the engine and the deploy aren't |
| Carry work or a credential out | It has no credential | A push to GitHub from the account |

**What this doesn't protect against:** a fault in the Linux kernel that lets a container leave its account. Rootless mode
makes more of the kernel reachable than an ordinary account does. The builders already run their own branches' tests on
this host as ordinary accounts, so the code isn't new to it, only that wider reach. **So only commits by the operator's
own builders are run in it,** never an outside contributor's pull request.

### 3.4 How a builder uses it

One command, `scripts/dev/ops/test_copy.py`, run in the builder's own checkout:

| command | what it does |
|---|---|
| `up <commit>` | Pushes the commit in, builds what changed, starts it, and answers once every service is healthy and says it runs that commit |
| `up <commit> --onto <base>` | Starts `<base>` first, with its data, and then moves to the commit, so that a migration and an upgrade are really exercised |
| `check` | Runs one scripted cycle to its end, and prints what it came to |
| `tests` | Runs the database suite against the copy's own database, cache and queue |
| `logs`, `status`, `restart <service>` | As they say. `status` names the commit, who started it and when. `--isolation` repeats §3.3's attempts |
| `reset`, `down` | Throws the data away. `down` also removes the containers |

- **There is one copy at a time.** A second `up` is refused and names who has it. `up --take-over` ends the other one, and
  the record says who did. No timer frees it: the state is read when somebody asks.
- **It writes one line for each start,** with the commit, the account and how it ended, and keeps it in the account.
- **It holds nothing that has to survive.** Anybody may remove all of it at any moment.

### 3.5 Model answers

- **Recorded answers by default.** The scripted squad exists (#2495): the `machinery` profile, whose agents are answered
  from a recorded script, with the same outcome every run.
- **It needs one new script.** The recorded ones were made for a soak of one project's Campaigns (#2892), and they replay
  that soak's delays, up to 25 minutes for one answer. Phase 1 records a short `group_run` build, without delays.
- **A scripted run is never evidence about a model or a prompt.** Its cycle record already says that it was scripted.
- **The real engine is a later phase, with its own approval (§6, phase 3).** The copy would get a key of its own at the
  engine. During a counted Campaign that has the engine to itself, that key is refused without anybody remembering to
  (SIP-0109 §24fv). At other times the copy would slow the squad's own work, so it would start only when no run is going.

### 3.6 What it takes from the host

Read on the Spark on 2026-12-29, with nothing running in the squad:

| what | reading | what is proposed |
|---|---|---|
| Memory | 79 GiB available of 121. The services in §3.2 use about 5 GiB at rest on the real deploy, 3.5 of it the sign-in service's | A limit of 12 GiB for the account, and no swap. The memory watchdog stops the engine below 12 GiB available, or below 24 while swap climbs |
| Processor | 20 cores | A low share for the account, so that the deploy goes first |
| Disk | 593 GB free, above a floor of 150 GB | `up` clears the copy's unused images, and refuses above 60 GB in the account |
| Packages | Not installed: `docker-ce-rootless-extras`, `uidmap`, `slirp4netns` | Installed once by an administrator |

**A builder doesn't start or build a copy while a counted Campaign runs,** because a build takes processor time from it.
It is the rule the host already has for test runs. `up` reads it as they do, and refuses.

### 3.7 What a try in the copy shows

| it shows | it doesn't show |
|---|---|
| The images build, and every service starts and becomes healthy | How the change does with a real model, until phase 3 |
| A cycle runs from its start to its end, across the queue, the agents, the sandbox and the database | The engine, its recipes and its memory |
| A migration applies to a SquadOps that already holds data | A migration on the real deploy's data. That stays the rehearsal's (SIP-0119 §3.8) |
| A restart, a cancel or a failure in the middle does what the change says | Anything on a Mac or in Roblox Studio |

**A pull request says it in one line of its Evidence:** "Tried in a test copy at `<commit>`: `<what was done and seen>`,
scripted answers." It replaces no required check, no review and no batch run.

## 4. What this doesn't do

- It doesn't change how anything reaches the real deploy, or who approves it.
- It gives no builder a right on the real deploy, its data or its Docker.
- It isn't a staging environment. No copy is kept, watched or upgraded.
- It adds no service. The command is a script, and the only thing that keeps running is the account's Docker daemon.

## 5. Alternatives

| alternative | why not, or not first |
|---|---|
| **A full SquadOps on GitHub's own runners, for each pull request** | Taken, as phase 1. It needs no host, no account and no owner's step, and it proves the compose file and the command. Alone it isn't enough: a builder can't look around in it, it has no engine, and each try waits for a queue and a full build |
| Deploy each branch to the real SquadOps | One bad branch stops the squad, and each try would need an approval and a backup |
| Give the builders Docker access | It gives them the whole host (§2) |
| Let the deploy service start test copies | It runs with the real daemon and holds the deploy's secrets. Code under test should be nowhere near either |
| A virtual machine | It separates more strongly, down to the kernel. It also takes a fixed share of memory from the engine, and a second operating system to maintain. **It is the fallback if phase 2's attempts don't all fail as they should** |
| Podman in place of rootless Docker | It also runs without administrator rights. SquadOps speaks to Docker's own interface in its sandbox and its scripts, so a copy on Podman would differ from the real deploy in the part that is hardest to test |
| A second computer | The cleanest separation, and a cost. Nothing here stands in its way: the command only needs an address |

## 6. Phases

| phase | what is built | done when |
|---|---|---|
| **1. The copy itself, on GitHub** | `docker-compose.test-copy.yml`, its guard, and `test_copy.py` with `up`, `check` and `down`. A workflow that a builder starts for a branch | A clean runner starts SquadOps from a branch and one scripted cycle ends `accepted`. A branch with a planted fault in the runtime's start and one with a fault in an agent's task handling both fail there, where the unit tests pass |
| **2. The account on the deploy's host** | The one-time setup as a script the owner reads and runs, §3.3's attempts, and the rest of the commands | Every attempt in §3.3 fails as it should. A builder without administrator rights takes a branch from `up` to `down` alone. A full copy, building, leaves the real deploy healthy and its engine answering |
| **3. The real engine** | A key of the copy's own, a way to reach the engine and nothing else on the host, and the check that no run is going | A build of `group_run` finishes in the copy, and the copy's key is refused while a Campaign has the engine to itself |

**Phases 1 and 2 are worth having without 3.** If phase 1 finds that SquadOps can't start from a clean checkout with
recorded answers, that is a defect to fix first, and it is known before anything is installed on the host.

## 7. What the owner decides

1. **Whether to accept this design,** after the outside review.
2. **At phase 2: the setup on the host.** One new account, three packages, a firewall rule, a memory limit and an SSH key
   for each builder. It is the owner's word, as every change to the host is. Undoing it is removing the
   same five things, and nothing of the real deploy depends on them.
3. **At phase 3: whether the copy may use the engine.**
4. **Whether a try in the copy becomes a condition for merging into `next`.** Recommended: not at first. Count for two
   batches what it catches and what it costs in time, then decide.

## 8. Not verified yet

Phase 1 or 2 answers each of these. None is assumed in the phases' "done when".

- **Whether the sandbox works under rootless Docker.** It puts the applications it starts on a network that gives the host
  no address (`gateway_mode_ipv4: isolated`), which hasn't been tried in that mode. Docker's own list of what rootless mode
  lacks names AppArmor, checkpoints and overlay networks, and SquadOps asks for none of the three.
- **Whether a clean SquadOps runs the scripted squad without anything prepared by hand.**
- **Whether a full copy fits on GitHub's standard runner,** in its disk and in the time a build takes there.
- **How long `up` takes,** from nothing and after a small change.
- **How the firewall rule is best written,** so that containers keep the package registries and lose the host's own
  addresses.
- **Whether 12 GiB is enough** while the sandbox builds a web application.

## 9. Questions for the outside review

1. Is a separate account with rootless Docker enough separation for code written by the operator's own agents, given what
   §3.3 says it doesn't protect against? If not, is the virtual machine the right next step?
2. Which attempt is missing from §3.3's table?
3. Phase 1 runs on GitHub before anything is installed on the host. Is that the right order, or does it delay what helps
   most?
4. The copy's account holds the code under test and is shared by all builders. Does one builder's branch being able to
   disturb another's copy matter, if only one copy runs at a time and nothing in it is kept?
5. What in §3 could be left out of the first version without losing the point?
