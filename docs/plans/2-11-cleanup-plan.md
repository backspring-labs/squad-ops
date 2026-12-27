# Cleanup plan: what goes, what stays, and how the leftovers stop

The owner asked on 2026-12-27 for a thorough review of leftovers (temporary files, unneeded builds and tests, GitHub),
with a plan before anything is done, and for changes that stop the build-up. This page covers the two machines that
SquadOps is developed on, the Spark and the Mac, and the GitHub repository. Three other sessions checked it.

**Done on 2026-12-27,** after an outside review of this page and with the owner's approval of each group. Section 7 has the
result. Sections 1 to 6 are the plan as it was approved.

## 1. How it was read

1. Sizes and file counts by folder: project folders, temporary folders, caches.
2. Git worktrees and branches, each against its pull request. A squash merge hides that a branch is merged.
3. Docker's containers, images, volumes, networks and build cache; databases; GitHub's branches, pull requests, draft
   releases and Actions caches; processes that outlived their work.
4. For each candidate: does anything running use it, does any code or page name it, does anything point into it, does it
   hold work or records found nowhere else, does it hold private data, and can it be made again?

## 2. The Spark: about 160 GB can go

Free space goes from 448 GB to about 605 GB, an estimate. `df` before and after gives the real figure.

| What | Size | Why it's safe |
|---|---|---|
| The temporary folder of one ended session: 7.2 million files, mostly whole copies of the project made to test the tests | 130 GB | No container mounts it, and no process of the account that owns it has a file open in it. Its notes and scripts are saved first |
| Leftovers of tests and of rebuilt apps in the shared temporary folder, and the folder of the session before it | 4.4 GB | Made by tests and tools, which make them again |
| 129 worktrees: 94 merged, 28 inside the temporary folder above, 7 replaced or abandoned | 14 GB | All 90 merged ones with a pull request sit at the exact commit that was merged. The rest go into the backup |
| 33 local branches: 14 merged, 19 old backups and drafts | small | In the backup |
| Images, by name: `squadops/eve:test`, `squadops/neo:test`, `squadops-console:continuum-proof`, `squadops-sandbox-env:fastapi-react-1.4-dev` and `:py3.12-node20-1.4`, a Playwright image, `postgres:16`, three tags of the deploy tests | 5 GB | Neither the deployed commit nor the one before names them |
| 148 unnamed volumes, and one volume and one network of a test in October | under 1 MB | 146 are empty. The other two are read before they go |
| Caches: pip's downloads, one unused Python environment, 21 apps rebuilt for screenshots | 6 GB | Each is made again when it's needed |
| Three pairs of helper processes and one stuck command | none | Started from worktrees on this list; what started them has ended |
| Five old files in the home folder (`dom_*.html`, `mac-*.txt`) | small | Notes of June and October |

**Stays on the Spark:**
- The way back from the last deployment: eleven tags under `squadops-kept/`. No container uses them, so any `prune` with
  `--all` would take them.
- Every database backup, the stored results of Cycles, release evidence, deploy logs and session records.
- Work in progress: change control, exercise B's page, the final demonstration's draft, the 3.0 context documents and
  the verification driver's worktree. That last one was locked on 2026-12-27, before anything else: the hygiene tool
  marked it as removable.
- The sandbox's own folder, which its service mounts. The models of the fallback engine (52 GB). The build cache, which
  has a weekly cap of 20 GB.
- Other products' files, and the operator's: the operator has its own plan.

## 3. The Mac: about 13 GB can go

The Mac's session read and wrote this part. 443 GB are free.

| What | Size | Why it's safe |
|---|---|---|
| Three worktrees: `squad-ops-3466`, `squad-ops-3475` and one for a game Project | 1.6 GB | Clean and merged; no ignored files but caches; no process or container in them |
| 20 local branches | small | None has a commit that its merged pull request lacks |
| 94 old test images under 97 tags, most of them 10 to 14 months old | 7 GB | No container uses them, stopped ones included, and none shares an id with an image that stays. Pages under `docs/retro/` cite three of them, and only tell what happened then |
| Five evaluator tags (`-2`, `-5` to `-8`) and the sandbox tag `fastapi-react-1.4-dev` | under 4.4 GB | Neither the deployed commit nor the one before names them |
| Eight volumes of agent memory and three unnamed ones | 1 MB | #2735 took the eight out of compose. They are archived first |
| Helper processes of three deleted worktrees, and one old `tail` | none | Their folders are gone |
| One stash of 2026-03-01 | small | Saved as a patch first |
| Studio's logs older than 14 days | 0.6 GB | The worker keeps its own log |
| 210 empty temporary folders and old pytest folders | under 1.4 GB | Made by tests; removed by name, since some belong to other projects |

**Later:** the images `before-2026-12-24` (8 GB) and the evaluator tag `-9` that they name, once the owner is satisfied
with the Mac's deployment of that day.

**Stays on the Mac:** the main checkout with its `data/`, `var/`, settings and secrets; the working worktree
`squad-ops-3520`; the sandbox tag `py3.12-node20-1.4`, which the Mac's deployed commit names; the worker's private place
folder; the database dumps, session records and the worker's settings.

**Shared by every project on the Mac, and in this plan only:** Docker's build cache (32 GB), package caches (about
12 GB), Docker Desktop installers that were never applied (13 GB) and Ollama's models (44 GB). The installers can go: six
downloads, all newer than the installed version, that Docker Desktop made for its own updates. Unless the owner updates it
first, it downloads the newest again, and an update restarts every container on the Mac. The rest stays unless the owner
says otherwise.

## 4. GitHub: 22 branches go

Each goes only if its tip is still the commit read on 2026-12-27.

| Branches | State |
|---|---|
| `feature/3532-route-demonstration`, `fix/a-journal-test-without-proc`, `fix/deploy-kept-images-are-its-own`, `fix/deploy-record-names-what-it-found`, `fix/deployer-stop-reads-interrupted`, `fix/3848-…`, `fix/3849-…`, `fix/3850-…`, `fix/3851-…`, `fix/3852-…`, `test/campaign-outlasts-a-slow-runner`, `test/3532-acceptance-table` | Merged as parts of #3873 or #3874. Every line they add is on main |
| `docs/site-evidence-framing`, `docs/1-7-1-plan` | Each has one commit pushed after its merge. Both commits are on main as equal patches |
| `fix/the-row-that-escalated`, `feature/3532-the-stack` | Replaced by #3827, and by #3840 to #3843 and #3846. 19 of their lines never reached main: earlier versions that the review replaced. In the backup |
| `feat/nextjs-baseline-stylesheet`, `fix/thinking-budget-and-emission-capture`, `fix/1087-root-tables-react-store`, `feat/vllm-arm` | Closed or dropped, with content that isn't on main. In the backup |
| `deps/refresh-20261215`, `deps/refresh-20261221` | The weekly refresh makes a new one |

**Stays:** `experiment/1966-risk-first`, because `docs/plans/verification-sets/2-4-0-risk-first-qa-ab-preregistration.md`
cites its commit, and the draft #2848. Draft releases, Actions caches and expired artifacts are already clean.

**Nothing unique is gone for good.** `feat/vllm-arm` and `fix/1087-root-tables-react-store` never had a pull request, and
neither did the old local drafts and abandoned worktrees of section 2. They stay in a small permanent archive (section 5,
step 2). GitHub keeps the commits of a pull request, closed ones included, so the others stay readable there too.

**The owner's decision:** archive the private copy of a product whose last Cycle ran on 2026-11-10. No session uses it.
It is never deleted, since release packages cite it.

## 5. How it is done, once approved

1. **Read first.** The stack's health and `df` before, so that an old fault isn't taken for the cleanup's. Each list is
   read again just before its items go, and what changed stays.
2. **Save,** in three parts, outside every checkout and scanned for credentials. *Made and proved on 2026-12-27.*
   - **Commits:** a git bundle of every commit that main lacks, with a ref for each one that no branch names. A new clone
     was restored from it and each commit was found: 194 of 194.
   - **Files that were never committed.** A bundle doesn't hold them, so they are saved beside it, with each worktree's
     staged and unstaged changes as patches. Each copy was compared with its original byte for byte: 78 of 78. No
     settings file, credential or database copy is among them, and none goes into git history.
   - **Notes and scripts** of the ended sessions: 3,052 files, 64 MB.

   The first two are small, 8 MB, and they are the permanent archive. The notes are deleted at the 2.11.0 cut, so that
   the backup isn't the next leftover.
3. **Copies of databases and settings go first,** and never into the backup. Each database copy is read just before it
   goes, to confirm that it is a copy made for a test and not a backup.
4. **Worktrees** through `git worktree remove` without `--force`. That command deletes ignored files without a word, so
   each worktree's ignored files are listed first. On the Spark only the driver's worktree has any beyond caches.
5. **The temporary folder** after its worktrees, at low disk priority. Root owns some of its files; a throwaway container
   that sees only that folder removes them.
6. **Docker by name,** with the forms that refuse: no `--force`, no `prune`.
7. **GitHub's branches** each with the tip that was read: `git push --force-with-lease=<branch>:<commit> origin :<branch>`
   deletes nothing when somebody pushed in between.
8. **Never during a Campaign,** and the operator is told before it starts. On the Mac, the other projects' sessions are told
   before images, volumes or test folders go, since their containers share Docker and the temporary area. After each
   group: every container healthy, the API answering, `squadops doctor`, and `df`, so that the record on #3881 gives the
   space that each group freed.

**The order:** large folders whose contents are proved to be copies first, then worktrees, Docker and branches. What is in
doubt, or the only copy, stays. The owner approves each group.

## 6. What made the leftovers, and what changes

| Cause | Change |
|---|---|
| **A planted fault got its own copy of the whole project,** and nothing removed the copies. That is the 130 GB | One helper plants faults: a few copies, used in turn, in the run's own folder, and removed at the end. A run holds a lock on its folder, so the next one removes only what a killed run left |
| **A merge leaves the worktree.** `gh pr merge --delete-branch` can't delete a branch that a worktree holds. That is 94 worktrees | `safe_merge.sh` removes the merged branch's worktree itself, with the hygiene tool's code: only if it's clean, has no ignored files beyond caches, isn't locked, has no record under `var/` that the main checkout lacks, and no process or container uses it. Otherwise it says why and prints the command |
| **A pull request closed as replaced leaves its branch.** GitHub deletes a branch only when its own pull request merges | `gh pr close <n> --delete-branch`, once its replacement has merged. A line in `CLAUDE.md` |
| **The audit and screenshot tools keep every app they rebuild** | Each removes its app at the end, unless asked to keep it |
| **Tests leave files and volumes.** #3756 fixed the unit tests on 2026-12-23 | The same fixture for `tests/integration`; pytest keeps the files of failed tests only; the deploy tests remove the volumes they made, and are judged by those and never by the machine's count; `test_docker_build.py` removes the two images it builds |
| **The JSX parse helper outlives a killed parent.** Both machines have three pairs, the oldest 40 days old | The helper ends when its parent does |
| **The hygiene tool misses cases** | It fetches the pull request's head before it judges, knows branches fetched by number, keeps a worktree with ignored files beyond caches, with a process or container that uses it, or on which nothing has begun, and names why. It still copies the records under `var/` byte for byte first. Release step 8 already runs it |
| **Nobody sees it grow** | `squadops doctor` reports old worktrees, large temporary folders, unnamed volumes and helpers without a parent. It only reports |

**The rule for whoever works here, also for `CLAUDE.md`:** what you made for a task goes when the task ends, unless it's
the only copy; a record moves to its lasting place first. Something kept on purpose has a date when it goes.

**No timer.** Each check runs where the work already happens: at the merge, in the test, at the release, in the doctor.

**Order.** The first five rows stop the build-up and come first. The last three are smaller and follow.

## 7. What was done

| Group, on the Spark | Free space after it |
|---|---|
| Before | 447 GiB |
| The two ended sessions' temporary folders, with 28 worktrees in them | 577 GiB |
| 102 other worktrees, their branches, the old local branches and six helper processes | 591 GiB |
| Ten images, 146 empty volumes, a test's volume and network | 594 GiB |
| Caches, old test files and five stray files | 604 GiB |

- **GitHub:** the 22 branches are gone, each at the tip that was read, and the private copy of section 4 is archived.
- **The Mac:** 444 to 468 GiB free. Two corrections to section 3: its three unnamed volumes were 46 to 66 MB each, and most
  of the installers were disk images that failed updates had left mounted, which `rm` can't remove.
- **Every service was healthy after each group,** and at the end all 436 checks of the code in service passed. The way
  back, the backups and the stored results are untouched.
- **Kept, against the list:** the two unnamed volumes that hold something, a test broker's state and a test's metrics,
  under 1 MB together. The one stuck command, which waits for input and uses nothing.
- **One outage, which the cleanup didn't cause:** the Docker service crashed at 11:44 ET, before anything was removed, and
  the deploy was down for about three minutes (#3887).
- **What section 6 lists is built:** #3883 (the merge script, the hygiene tool, `CLAUDE.md`) and the pull request that adds
  this section (the doctor's report, the fault planter, and the tools and tests).
