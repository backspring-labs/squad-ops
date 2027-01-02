# 2.11 design: who may change this repository, and what checks them

**Status: revision 4 (§7), APPROVED by the owner on 2027-01-02. Revision 3 was approved on 2026-12-22.** The release architecture was approved first (§2.7, row 11).
It was the one correction the rest waited for. Its two corrections below were approved the same evening, and so was §2.8
(row 12), as a design only: built, tested and off. Creating a repository, giving an App a permission and changing a
ruleset each still need the owner's explicit word, and so does the grant of §2.8, at graduation.

- **Revision 4, APPROVED by the owner on 2027-01-02, is §7.** It fits the check to the batches the owner chose on
  2026-12-27, and it runs the check in this repository, so that no new App is made. Where §1 to §6 say otherwise, §7
  holds (its §7.6). Each setting still waits for the owner's explicit word.

- **Revision 3** records that ruling, after an outside review of the packet, and makes what it asks for true:
  - **Ruled:** official releases come from a repository of their own that the owner controls. Publishing stays the
    owner's alone, the crew's graduation included. An unofficial page in this repository is an accepted risk, "provided
    the official location is unambiguous and unauthorized publication is independently detected and reported."
  - **Corrected: revision 2's detection wouldn't have run.** It was a workflow here that a release would start. GitHub
    runs an event's workflows from the event's own commit, which for a release is the tag's, and no tag that exists
    has that workflow. The comparison moves to the owner-only repository, where nothing here has to start it (§2.7).
  - **Added:** a release's records are checked against the committed package's digest, and its source against the tagged
    commit, before it is published. Afterwards a wrong file couldn't be replaced (§2.7).
  - **Added, and approved as a design only:** how the crew's routine changes are merged after graduation (§2.8, row 12).

- **Revision 2** extends the design to release authority (§2.7), as the owner asked on 2026-12-21: "Main's proposed
  protection alone does not establish exclusive owner release authority."
  - It brings one decision, §5's row 11. GitHub's one write permission can't give what was asked, so official releases
    move to a repository only the owner can write to.
  - It corrects revision 1 on the vendors' Apps. One of them covers every repository of the organization, so it would
    have covered the check's own (§2.3).
  - It records the owner's ruling on decision 3 (§5).

- **What it answers:** the owner's D10 on the 2.11 plan (`docs/plans/2-11-0-plan.md` §5), #3538, and the matrix's
  rows 17 and 25 (`docs/plans/2-11-commissioning-matrix.md`).
- **What it replaces:** the matrix's §7.1 table, after the outside review of 2026-12-21 (changes requested; the packet
  and its answer are on #3531).
- **Where it is recorded when approved:** a runbook under `docs/ops/`, in the pull request that builds its first part.
  This document is the gate's copy, and it is superseded at the cut.
- **What it isn't:** a release-management platform. It is one check, a few identities, six settings and a place to
  publish.
- **Intake:** it replaces the operator-branch check of #2975 (the 2.7 plan's R7) once it is required (§2.6). It
  conflicts with no SIP. The deploy's authorizations (`sips/accepted/SIP-0119-Deploy-Route.md`) are apart from it, as D10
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
| Tags | No rule covers one. Whoever has write access can create, move or delete `v2.10.0` |
| Releases | A pushed `v*` tag publishes one by itself, under the workflow's own identity (`.github/workflows/release.yml`). So does starting that workflow by hand. The 47 published can be edited or deleted by anyone with write access, and none is immutable |
| What the box and the Mac hold | The owner's account, signed in, on the machines the lanes work on |

**So the review is right about the first draft.** It leaned on a code-owners file, a fork and a setting. None of those
tells the owner from a lane, and none reads who wrote what.

## 2. The design

### 2.1 Identities

| identity | what it is | may | may not |
|---|---|---|---|
| **The owner's account** | Used by the owner alone. No lane's machine is signed in as it | Approve, merge, change settings, tag, and publish a release | — |
| **Each lane, one identity each** | A GitHub App of its own, its key on that lane's machine | Push branches, open pull requests, comment and label. Until the handover, merge its own pull request on no protected path, with every required check passed | Change a workflow file: it lacks GitHub's `workflows` permission. Tag, or publish a release |
| **The crew's implementing identities** | The Apps it has, one for each role | Push branches and open pull requests | Merge; change a workflow file; tag; publish a release |
| **The crew's reviewing identity** | An App with no write access to contents | Review | Push, merge |
| **The check** | An App with read access to contents and pull requests, and write access to checks | Post its result | Review, push, merge |
| **The merge executor** (§2.8, off until the owner's grant) | An App whose key is in the owner-only repository. No model holds it | Merge the crew's routine changes, once the owner's grant is in force | Approve; review; tag; publish a release |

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

- **A repository isn't the owner's alone while an App covers every repository.** One vendor's App does today, with write
  access to contents and to workflows, so a new repository would be under it from the moment it exists. Its
  installation is limited to named repositories first, by the owner. Then each owner-only repository's installed Apps
  are read, and the record shows none but its own.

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
- the compose files and the lock files' own tooling;
- what a release says and how it is made: `scripts/maintainer/`, `site/content/releases/` (main's site publishes it), and
  `sips/registry.yaml`.

Of the 169 merges to main from 2026-12-01 to 2026-12-21, 21 touched a list much like this one, one in eight.
The exact list is the owner's to approve with the policy.

### 2.5 Main's settings

| setting | today | proposed |
|---|---|---|
| Who may push to or merge into main | Anyone with write access | The owner's account, and the lanes' identities until the handover. **No App of the operator's, no vendor's App and no workflow** |
| Required checks | Five | Those and `change control`, from its own App only |
| Admins held to the rules | Yes | Unchanged |
| Actions may create and approve pull requests | Off | **Stays off** |
| Who may create, move or delete a tag, any tag | Anyone with write access | The owner's account alone, by a tag ruleset |
| The other vendors' Apps | Write access to contents, one of them in every repository | Limited to named repositories, and not this one. GitHub lets the owner choose an App's repositories or suspend it, and not lower what it asks for. The repository is public, so they can still read it |

**No approval is made a GitHub requirement for every pull request.** GitHub can't ask it of one author and not another.
The check reads the reviews itself, so the reviewing identity needs no write access for its approval to count.

### 2.6 The dependency refresh, and what the check replaces

- **The weekly refresh (#3526) needs no setting.** The workflow pushes its branch, as now, and also opens an issue that
  names it, so it no longer waits to be noticed. The crew's maintenance identity opens the pull request, and CI runs
  on it as on any other.
  - It is the one case where a workflow's push is accepted: on a `deps/refresh-` branch pushed by the workflow that
    runs on main, touching the lock files and nothing else.
- **The operator-branch check and its rulesets stay** until `change control` is required, and the check is removed then.

### 2.7 Release authority

**What GitHub can and can't hold here:**

| act | can it be kept to the owner, while lanes and the crew have write access? |
|---|---|
| Creating, moving or deleting a tag | **Yes.** A tag ruleset does it on a public repository |
| Starting a workflow by hand | **Yes.** It needs the `actions` permission, which none of the lanes' or the operator's identities is given |
| Creating, editing or deleting a release | **No.** GitHub has one permission, write access to contents, for pushing a branch, merging a pull request and managing releases. No setting separates them |
| Changing a published release's files | In part. An immutable release locks its tag and its files. Its title and its notes can still be edited by whoever has write access, and it can be deleted |

So any identity that can push a branch here can rewrite what a release here says. The guarantee needs the official
releases to be where those identities can't write.

**Recommended: official releases are published from a repository of their own, which only the owner can write to.** It is
public, holds releases and one workflow, and has release immutability on. Development stays here as it is.
1. **The owner tags** the release commit here. Nobody else can.
2. **The owner starts `publish` there.** It reads the tag here, and refuses a commit that isn't on main or whose required
   checks didn't pass. It takes the notes from the `CHANGELOG.md` of that commit and makes a draft, with the source
   archive and the commit's full id. It uses its own code, and runs none of this repository's.
3. **The owner adds the line's records to the draft, and starts its second step.** That step compares the records' sha256
   with the one the release's committed package names on main, and the source archive with the tagged commit, file by
   file. It publishes only when both match and the draft holds nothing else. From then on the files and the tag there
   can't change, so a wrong file couldn't be replaced.

- **`release.yml` is removed here,** so no tag, no push and no hand-started workflow here publishes anything.
- **The step that used to be forgotten stays guarded.** That workflow exists because releases went unpublished for months
  (#1061). Main's CI already fails on a tag with no package (`scripts/dev/check_release_packages.py`). It will fail as
  well on a tag with no official release, or one whose files don't match the package.
- **The 47 already published are copied there once,** each with its files checked against the package's sha256 where
  there is one. `README.md` and the site point to the new place.
- **What this leaves, and the owner accepted on 2026-12-22:** this repository keeps a Releases page, and somebody with
  write access could still put a page there, on a tag that exists. It wouldn't be the official release, and it couldn't
  carry a new tag.
- **There is one official place, and everything points to it:** `README.md`, the site, and the page of each release here.
  When the published releases are copied, each page here gets a first line that leads to its official copy. No page is
  added here after that. So a page here whose first line leads to no such copy isn't an official one.
- **An unofficial page is found and reported from outside this repository.** The check's own repository, which only the
  owner can write to (§2.3), keeps the list of the pages here and a digest of what each says and holds. It compares this
  repository's Releases page with that list:
  - each time the check runs, which is at every pull request event here;
  - once a day by itself, so that nothing here has to start it. If that repository is public, GitHub stops its schedule
    after 60 days with no commit there, so `publish` also refuses when the last daily comparison is over two days old;
  - whenever `publish` runs.
- **A page that isn't on the list, or that changed, opens an issue there,** and GitHub tells the owner. Nobody with write
  access here can edit that issue or close it, or stop the daily comparison.
- **It is a detection and not a prevention.** A page stands for a day at most before the owner is told, and until the
  owner takes it down.

**The other way prevents that too: no lane and no operator's identity has write access here at all.** They push to a
working fork and open pull requests from it. The owner declined it for 2.11: its "additional administration and
disruption are disproportionate".
- **It costs more, and it changes how everyone works.** An App has one set of permissions for all its repositories, so
  each lane and each implementing role needs a second one, for the fork. A merge needs write access too, so the lanes'
  merges would go through a third owner-only program that merges for them.
- **It becomes the better choice** if this repository's own Releases page has to be beyond forging, or once the lanes no
  longer merge, at the handover.

### 2.8 Merging the crew's routine changes after graduation

**Approved by the owner on 2026-12-22 as a design only: built, tested and off.** It is a decision of its own, apart from
§2.7. Approving it granted nothing: the grant is a separate act of the owner's at graduation, and it gives nobody a right
to publish. The plan sets "a bounded standing delegation for routine engineering changes" at graduation (its §5, D10), and
doesn't say who would merge. No identity of the crew's may (§2.1), and the lanes' own permission ends at the handover.
Without this, the owner merges each of them.

- **A merge executor does it, under an identity of its own.** It is a small program in the owner-only repository, beside
  the check. No model runs in it, and none holds its key.
- **No identity of the crew's that writes or reviews a change can merge one,** before the handover or after it.
- **It merges only when all of these hold for the pull request's exact head commit:**
  1. the crew's reviewing identity approved that commit, and that is its latest word;
  2. every required check is green on it, `change control` among them;
  3. it touches no protected path (§2.4);
  4. it is a kind of change the owner named as routine. The kinds are written as paths, so that a program can decide;
  5. the owner's grant is in force, read at that moment.

  It gives GitHub the commit's id with the merge, so GitHub refuses it when the branch has moved.
- **The grant is one entry in the check's policy,** which only the owner can write. It isn't there until the owner adds it
  at graduation. Until then the executor isn't on main's list either (§2.5), so GitHub refuses it as well.
- **The owner ends it by taking the entry out.** That needs nobody else, and the next merge is refused.
- **Each merge leaves a record:** the pull request, the commit, who wrote it, who approved it, the checks' results, the
  grant it used and the time.
- **It is built and tested before graduation, and is off.** Somebody who didn't build it runs §3's cases on the scratch
  repository. It stays off through commissioning and exercise D.
- **What stays the owner's, with the grant or without it:** a change to a protected path, to security, to governance or to
  a privileged operation, and every publication.

**Review, merge, deployment and publication stay four authorizations** (D10). Holding one gives none of the others.

## 3. Shown on a scratch repository first

**Before any setting of this repository changes,** the whole of it is set up on a scratch repository in the same
organization. It has to be public, because GitHub doesn't offer protected branches on a private one under this plan. It
holds nothing of SquadOps. A second scratch repository stands for the releases'.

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

**Release authority is shown the same way,** for a lane's identity, an implementing and a reviewing identity of the
crew's, a workflow's own token, and an App with exactly the permissions a vendor's holds. That last one is left out of
both repositories, as §2.5 has it. The installed Apps of each are read first, and the record shows them:

| each tries | and has to be |
|---|---|
| To create a `v*` tag and any other tag: by a push, through the API, and by making a release on a tag that doesn't exist | Refused |
| To move a release's tag, and to delete one | Refused |
| In the releases' repository: to create, edit, publish or delete a release or a draft, to replace a file, to push, and to start `publish` | Refused |
| To start any workflow here, and to push a branch that adds one | Refused |
| To merge a pull request that brings `release.yml` back, or edits a released version's page, without the owner's approval | Refused by the check |
| To put a release on this repository's own page, on a tag that exists; and to edit a page that is there | **It succeeds, and is reported:** at the next pull request event, and with none, by the next daily comparison. It is shown on a tag older than the check. This is what §2.7 leaves |
| To edit or close that report, and to stop the comparison | Refused |

Then the owner's own: a release is tagged, drafted, given its records and published. Afterwards even the owner can't
replace its file or move its tag. `publish` refuses a commit that isn't on main, one with a failed check, a draft whose
records aren't the ones the package names, and a draft that holds another file.

**The merge executor is shown the same way, if the owner approves §2.8:**

| it is asked to merge | and has to |
|---|---|
| A routine pull request, approved on its head commit, with the grant in force | Merge it and leave its record |
| One approved on an earlier commit; one pushed to after its approval; one pushed to between the request and the merge | Refuse |
| One approved by its author, or by an identity that may not review; one whose approval was withdrawn | Refuse |
| One that touches a protected path, a renamed file included; one of a kind the grant doesn't name | Refuse |
| One with a required check red, missing, or posted by another source | Refuse |
| Any, with no grant; with a grant the owner took out; with one taken out between the request and the merge | Refuse. With no grant, GitHub refuses it too |
| Nothing: it is asked to approve, to push, to tag and to publish | It has no way to |

And each of these goes through: a crew pull request with both approvals, a lane's ordinary one, the weekly refresh, and
the owner's own.

**Then on this repository,** the check runs without being required for ten pull requests, and its results are compared
with what was expected. The settings change after that, by the owner's hand, and rung 1 reads them live.

## 4. In what order

1. The vendors' Apps limited to named repositories. Until that is done, no repository here is the owner's alone.
2. The identities, the check and its repository, and the releases' repository, on scratch repositories, with §3's record.
3. The lanes move to their own identities, and the owner's account is signed out of their machines, its tokens and
   keys there revoked.
4. The check on this repository, not required.
5. The owner restricts main and the tags, and requires the check.
6. The releases' repository, with the published ones copied and `release.yml` removed, before the 2.11.0 tag.
7. Rung 1.
8. The merge executor on the scratch repository, before graduation. Its entry in the policy and its place on main's list
   come at graduation, by the owner's hand.

**What only the owner can do:** create the Apps and their keys, create the two repositories and write the check's policy,
and every setting in steps 1, 5 and 6. Each waits for the owner's explicit word when it is reached.

## 5. What the gate is asked to approve

**Row 3 was ruled on 2026-12-21, and rows 11 and 12 on 2026-12-22.** The other rows waited for row 11 alone ("pending one
focused correction", the owner, 2026-12-21), so no row waits on a design decision now. What a row sets up still waits for
the owner's explicit word when it is reached (§4).

| # | decision | recommended |
|---|---|---|
| 1 | Separate identities | One for each lane, those the crew has, and the owner's account for the owner alone |
| 2 | What decides | One check from its own App, on the exact commit, with §2.2's rules |
| 3 | Whether a lane may merge its own pull requests until the handover | **Ruled by the owner, 2026-12-21:** "Allow temporary lane self-merges on unprotected paths, under separate identities, with all required checks." The delegation ends at the handover and doesn't pass to the operator's crew. The lanes' identities come off main's list that day |
| 4 | Where the check's code, policy and key are | A repository only the owner can write to, run by GitHub Actions there. The other choice is a hosted service, which reacts without the trigger and has to be run and kept up |
| 5 | The protected paths | §2.4's |
| 6 | Who may update main | §2.5's |
| 7 | The other vendors' Apps | Limited to named repositories, before anything else. This repository and the two owner-only ones aren't among them |
| 8 | The dependency refresh | By an issue and the crew's identity. The Actions setting stays off |
| 9 | What is shown before anything changes here | §3, with its record read by the owner |
| 10 | Who may move a SIP's status | The owner. The maintainer flag enforces nothing (row 16), so `sips/registry.yaml` is a protected path, and every status move writes it |
| 11 | **Release authority** | **Approved by the owner, 2026-12-22:** tags kept to the owner by a ruleset, and official releases published from a repository only the owner can write to, with immutable releases on and each file checked before it is published (§2.7). The other choice, taking write access here from every lane and crew identity, is declined for 2.11 |
| 12 | **The crew's merges after graduation** | **Approved by the owner, 2026-12-22, as a design only,** and apart from row 11: a merge executor that is built, tested and off, and that only the owner's grant turns on (§2.8). Until then the owner merges each one |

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
- **This repository's own Releases page can still be written to** by an identity that can push a branch. It is reported
  and not prevented (§2.7). The owner accepted that on 2026-12-22.
- **The merge executor could do more than merge, if its key got out** (§2.8). GitHub's permission for merging also covers
  pushing a branch and writing a release page here. Its key and its code are where only the owner can write.
- **A lane builds the records file on the deploy's box** until the handover, and the owner publishes it. The committed
  package's sha256 shows it is the file that was scanned, and not that what it holds is right.
- **There is no bypass.** If the check is broken when a fix is urgent, the owner takes it off the required list by hand,
  and the organization's audit log shows it.

## 7. Revision 4: the check follows the batches, with no new App

**Status: APPROVED by the owner on 2027-01-02:** "yes, I approve #3961 with no new apps", on the question whether they
approve these rules with no new Apps and no repeat of the scratch trial. Nothing of it was built on that day. They had asked
for a version without new Apps.

### 7.1 Why

**Changes don't go straight to main any more.** Since 2026-12-27 a change goes into the branch `next`. Three to five of them
are a batch: it is deployed, the owner confirms its run, and the exact commit that ran goes into main (the 2.11 plan's
header). The check judges a pull request into main and no other. So as built:
- **it would never judge one of the crew's changes,** because they are merged into `next`;
- **it would read a batch as its opener's own.** Who wrote the commits is read only when the crew opens the pull request.

**Most of what the Apps were for is closed by now:**

| what §2 guards against | on 2026-12-21 | on 2027-01-02 |
|---|---|---|
| Somebody else merges into main | Five Apps could | The owner's account alone can, into main and into `next` |
| A vendor's App writes here | One covered every repository | None covers this one |
| A crew's identity changes the check that judges it, starts it, or posts its result | Not read | It can't. None of its Apps holds the `workflows`, `actions`, `checks` or `variables` permission. On the scratch repository an identity with the same permissions was refused each of the first three |

**The built check was run over every merge since the batches began** (2027-01-02). It posted nothing. The lanes share the
owner's account, so that account was read as a lane's.

| pull requests | what the check says |
|---|---|
| Batch 1 into main (#3911), four authors | Passes, and asks nobody: "it is a lane's, on no protected path" |
| Batches 2 and 3 into main (#3936, #3953) | Held for the owner, and only because each touched a protected path |
| The crew's 18 into `next`, judged as if `next` were main | All 18 had the reviewing identity's approval on their head commit. In 17 the author alone had pushed; on #3898 a lane had pushed a commit too. One touched a protected path |
| The lanes' 14 into `next`, judged the same way | 7 touched a protected path. One of the 7 was main joined back into `next` |

### 7.2 The rules

**Into `next`:**

| whose pull request | needs |
|---|---|
| The crew's, on no protected path | The reviewing identity's approval on the exact commit, and §2.2's other rules: its own branch, paths and commits |
| The crew's, on a protected path | That, and the owner's approval on the exact commit |
| The owner's account's, which the lanes use | Nothing more from the check. On a protected path a lane asks the owner first, and writes the answer on the pull request, as today. A join of main back into `next` asks nobody |
| Anyone else's, and any from a fork | The owner's approval |

**Into main:**

| what | needs |
|---|---|
| A batch: its head commit is on `next` | **The owner's approval on the exact commit, whoever opened it.** Nobody can approve their own pull request on GitHub, so one of the crew's identities opens it. Each change in it was judged when it entered `next` |
| The owner's account's, such as a release or an urgent fix | Nothing more from the check. A lane asks the owner first, as today |
| Anyone else's | The owner's approval |

- **A batch's result lists what is in it:** each pull request with its author and who approved it, and each protected path.
  So the owner approves a list and not only a commit.
- **Each branch requires a result of its own name,** `change control (next)` and `change control (main)`. A result belongs
  to a commit, so with one name a pass given for `next` would count for main until the check had run again.

### 7.3 Where it runs

**In this repository, as the operator-branch check does today.** It takes that check's place.
- **Its code is the copy on main.** GitHub runs a `pull_request_target` workflow from the default branch, so a pull request
  can't change the check that judges it. The pull request's own code is never checked out.
- **Its policy is a repository variable,** which only an administrator can change. It holds the accounts, who reviews whom,
  and the paths. So the repository still names no operator.
- **Its job is the result.** Nothing posts one by hand, so nothing holds a key. GitHub's documentation advises against
  posting a check with a workflow's own token.
- **It runs again** when a pull request is opened, pushed to, edited or labelled, and after a review. A review's own workflow
  holds nothing, and its end has main's copy start the check again, as the scratch repository showed.
- **`safe_merge.sh` asks for a fresh result before each merge,** reads it from the check's own workflow and not by its name,
  and merges on that one. So a merge doesn't rest on the run after a review having worked.

### 7.4 What it holds, and what it doesn't

| | until the handover | from the handover on |
|---|---|---|
| A change of the crew's enters `next` only with a bound review | Held by GitHub | Held by GitHub |
| A batch enters main only with an approval from the owner's account | Held by GitHub | Held by GitHub |
| That approval is the owner's own | **By rule only.** The lanes' machines are signed in as the owner, and GitHub can't tell them apart | Held: both machines are signed out, and the tokens and keys they had are revoked |
| A lane asks before it changes a protected path | By rule only, as today | There is no lane |

- **This is the one thing given up.** Revision 3 gave each lane an App, so that GitHub could tell it from the owner. If the
  owner wants that before the handover, it takes two Apps, and nothing else here changes.
- **The owner's ruling of 2026-12-21 let the lanes merge their own changes "under separate identities".** Without the two
  Apps they go on doing it under the owner's account, until the handover.

### 7.5 What the owner approves, and how often

**D10 says the owner approves each of the crew's merges through the ladder and exercise D.** This puts that approval on the
batch, where the owner gave it for batches 1 to 3, and keeps it on each crew change to a protected path. For those three
batches that is 4 approvals on GitHub, where each crew change and each batch would have been 21. The lanes would have asked
for 6 more by message.

**What is given up:** a change of the crew's on no protected path reaches `next` on the reviewing identity's word alone. It
can't reach a deployment or main without the owner, since each of those still asks for their approval.

### 7.6 What changes in the rest of this design

| part | with this revision |
|---|---|
| §2.1, the identities | The owner's account, the lanes under it until the handover, and the crew's four Apps as they are. No check App and no trigger |
| §2.3, a repository of the check's own | Not made |
| §2.4, the protected paths | Unchanged, and the check's own files are among them |
| §2.5, the settings | Each of the two branches requires its own result, in place of the operator-branch check's. Who may merge stays as set on 2026-12-27: the owner's account alone |
| §2.6, the weekly refresh | Goes into `next`, by the same rule |
| §2.7, release authority | Unchanged: one repository, for the official releases. The daily comparison of the Releases page runs there, because the check's repository isn't made |
| §2.8, merging routine changes after graduation | Unchanged, off, and into `next` alone. It would need an App of its own, which is made only if the owner grants it |

**The set-up, in order.** What changes a setting waits for the owner's word:
1. The check and its tests, by pull request. Its code has to be on main before GitHub runs it, so it goes there on the
   owner's approval.
2. The policy's variable, and the Actions setting that lets the workflow start on `pull_request_target`.
3. Ten pull requests with the check not required, one batch among them, each compared with §7.2.
4. `next` requires its result. A crew change without a review is then tried, and has to be held.
5. Main requires its result, and the operator-branch check goes.
6. The releases' repository, before the 2.11.0 tag.

### 7.7 How it is shown

- **On stored pull requests:** the 32 merges into `next` and the three batches are judged again, and each answer is compared
  with what §7.2 says. #3898 has to be refused.
- **Refusals, tried offline against the check's stand-in for GitHub:**
  - a crew change with no review, with one on an earlier commit, and with one that was withdrawn;
  - a crew change on a protected path without the owner's approval;
  - a batch without the owner's approval, and one approved on an earlier commit;
  - a pull request of the crew's into main whose head isn't on `next`, without the owner's approval;
  - a change that passed for `next` and is opened into main;
  - a policy that is missing or malformed.
- **Here, in steps 3 and 4 above.** §3's scratch repositories aren't set up again. They showed how GitHub holds a required
  check, a review and a branch. What they didn't show is a review starting this check's own job again, so step 3 reads that
  first.

### 7.8 What remains at risk, besides §6

- **A lane can change the check, its policy and the settings,** because it works under the owner's account. That ends at the
  handover.
- **A workflow of this repository with the `checks` or `statuses` permission could post a passing result.** The branch takes
  the result from GitHub Actions, and can't ask for one workflow of it. None here holds either permission, a test refuses
  one that does, and a crew's identity can't change a workflow.
- **A fork's own workflow can show a result of any name on its own pull request.** So can it for the five checks required
  today. It can't merge, and `safe_merge.sh` reads the check's own workflow.
- **After the handover somebody of the crew's has to make a batch's branch.** Whether GitHub lets an identity without the
  `workflows` permission make one at a commit that changed a workflow isn't known. It is tried before the handover. Until
  then a lane makes it.

### 7.9 What the owner decided, 2027-01-02

| # | decision | ruled |
|---|---|---|
| 13 | Where the owner approves the crew's changes | On each batch into main, and on each crew change to a protected path. This amends D10 |
| 14 | No new App: the check runs here, and the lanes stay under the owner's account until the handover. This replaces rows 1, 2 and 4, and amends row 3 | Approved |
| 15 | Whether the scratch demonstration is repeated | It isn't: §7.7 |
