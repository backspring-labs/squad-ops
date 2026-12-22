# 2.11 design: who may change this repository, and what checks them

**Status: PROPOSED, revision 1, 2026-12-21. For the owner's approval at the gap assessment's gate, as its item 3.**
Nothing in it is built before that, and no repository setting changes.

- **What it answers:** the owner's D10 on the 2.11 plan (`docs/plans/2-11-0-plan.md` §5), #3538, and the matrix's
  rows 17 and 25 (`docs/plans/2-11-commissioning-matrix.md`).
- **What it replaces:** the matrix's §7.1 table, after the outside review of 2026-12-21 (changes requested; the packet
  and its answer are on #3531).
- **Where it is recorded when approved:** a runbook under `docs/ops/`, in the pull request that builds its first part.
  This document is the gate's copy, and it is superseded at the cut.
- **What it isn't:** a release-management platform. It is one check, a few identities and five settings.
- **Intake:** it replaces the operator-branch check of #2975 (the 2.7 plan's R7) once it is required (§2.6). It
  conflicts with no SIP. The deploy's authorizations (`sips/proposed/SIP-Deploy-Route.md`) are apart from it, as D10
  asks.

## 1. What stands today

Read on 2026-12-21, from GitHub's API under the owner's account.

| what | read |
|---|---|
| Main's protection | A pull request and five checks, all pinned to GitHub Actions. No approval is required, a later push voids nothing, and **nobody is restricted from merging**. Admins are held to it |
| Who has merged | The last 100 merged pull requests were each written and merged under the owner's account. Both lanes use that account, so nothing on GitHub tells the owner from a lane |
| Who else could | Six Apps are installed on the organization, four of them the operator's. **Five hold write access to contents,** which is what merging a pull request needs. One of the five covers every repository, this one included. For the others the lanes' token can't read which repositories they cover |
| An operator's branch | A ruleset says who may push under each role's prefix. The check then holds a branch **with that prefix** to its paths and its author. A branch without the prefix passes at once (`scripts/dev/check_operator_branch_pr.py`) |
| A check's honesty | The workflows of a pull request's own branch are what run on it. So a pull request that edits a workflow, or a script one calls, can turn its own required checks green |
| What the box and the Mac hold | The owner's account, signed in, on the machines the lanes work on |

**So the review is right about the first draft.** It leaned on a code-owners file, a fork and a setting. None of those
tells the owner from a lane, and none reads who wrote what.

## 2. The design

### 2.1 Identities

| identity | what it is | may | may not |
|---|---|---|---|
| **The owner's account** | Used by the owner alone. No lane's machine is signed in as it | Approve, merge, change settings, tag | — |
| **Each lane, one identity each** | A GitHub App of its own, its key on that lane's machine | Push branches, open pull requests, comment and label. Merging is decision 3 below | Change a workflow file: it lacks GitHub's `workflows` permission |
| **The crew's implementing identities** | The Apps it has, one for each role | Push branches and open pull requests | Merge; change a workflow file |
| **The crew's reviewing identity** | An App with no write access to contents | Review | Push, merge |
| **The check** | An App with read access to contents and pull requests, and write access to checks | Post its result | Review, push, merge |

- **An identity is an account's numeric id,** and never a name, a branch's prefix or a commit's author line.
- **A lane that has its own identity can be reviewed on the record by the other lane.** Today it can't.

### 2.2 The check: `change control`

One required check, posted by its own App on the pull request's exact head commit. Main accepts it from that App and
from no other source, so another App or a workflow that posts the same name changes nothing.

It reads everything from GitHub itself, and takes nothing from the pull request but its number:

| it reads | and requires |
|---|---|
| The author | An identity in the policy. Anyone else's pull request needs the owner's approval |
| Every push to the branch | Made by the author's identity, read from the repository's activity record, which names who pushed. A commit that arrived any other way is refused. A fork's pushes can't be read that way, so a fork's pull request needs the owner's approval |
| Every path, a renamed file's old path included | Inside what the policy allows that identity |
| Whether a protected path is touched (§2.4) | The owner's approval on this commit |
| Reviews | By an identity the policy accepts for this author, never the author, **on this exact commit**, and its latest word |
| Other open pull requests on the same commit | None into main. A result belongs to a commit, so two pull requests could share one |

| whose pull request | needs |
|---|---|
| The crew's, through the ladder and exercise D | The reviewing identity's approval **and** the owner's, on the exact commit |
| A lane's, on no protected path | The other required checks, as today |
| A lane's, on a protected path | The owner's approval |
| The owner's own | Nothing more: the owner's account is the owner |
| Anyone else's | The owner's approval |

**It fails closed.** No result, an error, a policy it can't read, or more files than GitHub lists all block the merge.

### 2.3 Where it runs, and when it runs again

**Its code and its policy are in a repository only the owner can write to.** Its key is a secret there, and nowhere
else. No lane and no operator's identity has access to it. So what judges a change isn't in what is being changed.

- **This repository holds only a trigger:** a workflow on main that says "pull request N changed". Its credential can
  start that one repository's workflows and nothing else. The most it can do in the wrong hands is start a check, or
  stop one, which blocks.
- **When it is triggered:** a pull request opened, reopened, edited or pushed to; a review submitted, edited or
  dismissed; and by hand.
  - GitHub runs a review's own workflow on the pull request's merge commit, without what main's workflows can reach.
    So a review starts a small workflow with no secret, and its end starts the trigger on main.
- **A new commit has no result,** so a push after an approval blocks the merge by itself, with nothing re-run.
- **It runs again right before a merge.** `scripts/dev/safe_merge.sh` asks for a fresh result and waits for it.
- **When the policy or the check changes,** every open pull request is judged again.

### 2.4 Protected paths

A change to any of these needs the owner's approval on the exact commit, whoever wrote it:
- `.github/`, and the scripts the required checks run;
- `src/squadops/auth/`, and the identity provider's exports;
- the deploy service and its scripts;
- the compose files and the lock files' own tooling.

Of the 156 merges to main from 2026-12-01 to 2026-12-21, 13 touched a list much like this one, about one in twelve.
The exact list is the owner's to approve with the policy.

### 2.5 Main's settings

| setting | today | proposed |
|---|---|---|
| Who may push to or merge into main | Anyone with write access | The owner's account, and the lanes' identities if decision 3 says so. **No App of the operator's, no vendor's App and no workflow** |
| Required checks | Five | Those and `change control`, from its own App only |
| Admins held to the rules | Yes | Unchanged |
| Actions may create and approve pull requests | Off | **Stays off** |
| The other vendors' Apps | Write access to contents | Read access, or removed, unless the owner has a use for it |

**No approval is made a GitHub requirement for every pull request.** GitHub can't ask it of one author and not another.
The check reads the reviews itself, so the reviewing identity needs no write access for its approval to count.

### 2.6 The dependency refresh, and what the check replaces

- **The weekly refresh (#3526) needs no setting.** The workflow pushes its branch, as now, and also opens an issue that
  names it, so it no longer waits to be noticed. The crew's maintenance identity opens the pull request, and CI runs
  on it as on any other.
  - It is the one case where a workflow's push is accepted: on a `deps/refresh-` branch pushed by the workflow that
    runs on main, touching the lock files and nothing else.
- **The operator-branch check and its rulesets stay** until `change control` is required, and the check is removed then.

## 3. Shown on a scratch repository first

**Before any setting of this repository changes,** the whole of it is set up on a scratch repository in the same
organization. It has to be public, because GitHub doesn't offer protected branches on a private one under this plan. It
holds nothing of SquadOps.

**The effective permissions are read from GitHub, for each identity,** and not taken from what was asked for. Then each
of these is tried, and each is refused:

| who | tries |
|---|---|
| Each operator identity, the check's App and a workflow's own token | To merge a green pull request; to push to main |
| The check's App | To approve a pull request |
| Another App, and a workflow | To post a passing `change control` |
| An author | To approve their own pull request |
| An implementing identity | A path outside its list; the same by renaming a file; a branch without its usual prefix; a commit pushed by another identity; a commit whose author line names somebody else |
| A lane | A protected path without the owner's approval; a workflow file |
| Anyone | A pull request that makes the required checks always pass |
| Anyone | A push after the approval; an approval dismissed, or changed to a request for changes, on the same commit |
| Anyone | A second pull request on an approved commit |
| An unknown account | A pull request from a fork without the owner's approval |
| Nobody | The policy malformed, and the check's repository unreachable: the merge stays blocked |

And each of these goes through: a crew pull request with both approvals, a lane's ordinary one, the weekly refresh, and
the owner's own.

**Then on this repository,** the check runs without being required for ten pull requests, and its results are compared
with what was expected. The settings change after that, by the owner's hand, and rung 1 reads them live.

## 4. In what order

1. The identities, the check and its repository, on the scratch repository, with §3's record.
2. The lanes move to their own identities, and the owner's account is signed out of their machines, its tokens and
   keys there revoked.
3. The check on this repository, not required.
4. The owner restricts main, requires the check, and narrows the other Apps.
5. Rung 1.

**What only the owner can do:** create the Apps and their keys, create the check's repository and write its policy, and
every setting in step 4.

## 5. What the gate is asked to approve

| # | decision | recommended |
|---|---|---|
| 1 | Separate identities | One for each lane, those the crew has, and the owner's account for the owner alone |
| 2 | What decides | One check from its own App, on the exact commit, with §2.2's rules |
| 3 | **Whether a lane may merge its own pull requests, under its own identity, until the handover** | **Yes, on no protected path.** The owner told the lanes to merge their own on 2026-11-11, and this keeps it under a name that says a lane did it. The other choice is that the owner merges everything: 156 merges in the last three weeks. Either way the owner's own account merges only when the owner does |
| 4 | Where the check's code, policy and key are | A repository only the owner can write to, run by GitHub Actions there. The other choice is a hosted service, which reacts without the trigger and has to be run and kept up |
| 5 | The protected paths | §2.4's |
| 6 | Who may update main | §2.5's |
| 7 | The other vendors' Apps | Read access or removed |
| 8 | The dependency refresh | By an issue and the crew's identity. The Actions setting stays off |
| 9 | What is shown before anything changes here | §3, with its record read by the owner |
| 10 | Who may move a SIP's status | The owner. The maintainer flag enforces nothing (row 16), so `sips/registry.yaml` and a move into `sips/accepted/` or `sips/implemented/` are protected paths too |

## 6. What remains at risk

- **An approval that is withdrawn stands until the check has run again,** usually under a minute. The fresh result
  before a merge closes it for a merge made with the script, and not for one made on GitHub's page.
- **The owner's account is the root of all of it.** Whoever holds it can change any setting. It should have a hardware
  key or a passkey, and no lane's machine should be signed in as it.
- **A lane's App key is a file on a machine the lane uses.** Whoever has that machine is the lane until the key is
  revoked.
- **The other required checks still run the pull request's own code.** The protected paths cover the workflows and the
  scripts they call. A test that proves nothing is still a reviewer's to catch.
- **GitHub is trusted** for who pushed, who reviewed and which App posted.
- **There is no bypass.** If the check is broken when a fix is urgent, the owner takes it off the required list by hand,
  and the organization's audit log shows it.
