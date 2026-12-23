# Night triage runbook — root cause, not narrative

How to take a failed measurement roll from terminal verdict to a fix on a branch, unattended,
without guessing. Written after the night of 2026-07-25/26, which produced two correct
diagnoses, two wrong ones I had to retract, and three idle hours.

The wrong ones are the reason this exists. Both came from the same move: **explaining a
symptom instead of tracing it.**

**It needs no shell on the box.** Each command below reads through the runtime API, so whoever may
read cycles can follow it from any machine, after `squadops login`. Until 2026-12-23 the steps were
written as SQL and as reads of the box's files. What no route serves is in `evidence_sources.md` §3.

---

## The standard

A diagnosis is finished when you can name the line that caused the failure and show the
evidence. Not "the agent hallucinated names." Not "the repair loop didn't converge." A file,
a line, and the artifact or log entry that proves it.

If you cannot get there, say so and stop — an honest "unresolved, here is what I ruled out"
is worth more than a plausible story. A plausible story gets acted on and wastes the next
roll.

---

## Step 1 — verdict, then immediately past it

```bash
squadops cycles show <project> <cycle>        # its status first: was it stopped, or did it fail?
squadops cycles assess <project> <cycle>      # the verdict, the failed checks, how each correction round moved
squadops runs list <project> <cycle>          # its runs: framing plans, implementation builds
squadops runs show <project> <cycle> <run>    # the failed run's reason, in its own words
squadops --format json artifacts list --project <project> --cycle <cycle> --run <run> --limit 500 > run.json
```

`run.json` is the run's artifacts, and steps 2, 3 and 6 read it. A page holds 50 unless a limit is
given, and only the table form says that there may be more. The run's `run_report.md` is among them,
and it gives each failed criterion with what was observed.

**A cancelled cycle has no failure of its own to trace.** Its assessment can read `blocked_unverified`
with nothing failed, and only `cycles show` says that it was `cancelled`.

Read the four outcome states as genuinely different things. Conflating them is how you get a
wrong answer fast:

| State | Means | Does **not** mean |
|---|---|---|
| `failed` | ran, and the answer was wrong | — |
| `unverified` | never ran (usually the app didn't boot) | passed |
| `skipped` | declined to run (unsupported file type) | passed |
| `error` | the checker itself broke | failed |

`unverified` is the trap. pf-40's probe came back unverified because the app never started —
which masked whether the API was correct at all. Reading that as "the probe was fine" would
have hidden the real defect.

Then read `criteria_coverage`, the criteria verified against all of them. **A build that falls short
has a gap to explain,** even an accepted one. This page said to ignore it: until #597 was fixed on
2026-07-30, a fully verified run could show three of six. A framing run builds nothing and verifies
none.

**A scenario criterion is explained by its play,** never by the build's own checks.
`GET /api/v1/projects/<project>/cycles/<cycle>/remote-operations` lists the cycle's plays, and
`…/remote-operations/<operation>` gives, for one, each assertion's expected and observed value and
each script error with its file and line. No CLI command reads them.

## Step 2 — rule out silent non-execution

```bash
mkdir -p checks
for id in $(python3 -c "
import json
for a in json.load(open('run.json')):
    if a['artifact_type'] == 'typed_check_evaluation': print(a['artifact_id'])"); do
  squadops artifacts download "$id" --out "checks/$id.json"
done
python3 -c "
import json,glob,collections
c=collections.Counter()
for p in glob.glob('checks/*.json'):
    for e in json.load(open(p)).get('evaluations',[]): c[e.get('status')]+=1
print(dict(c))"
```

Any `skipped` or `error` at `severity: error` is a check that contributed nothing. Find which
one and why before going further — a run can look thoroughly checked while a third of its
checks never executed.

## Step 3 — trace the file, do not sample it

**This is the step that finds the answer.** Every other step supports it.

Take the file the failure points at and read *every* stored version, oldest to newest:

```bash
python3 -c "
import json, sys
for a in sorted(json.load(open('run.json')), key=lambda a: a['created_at']):
    if a['filename'] == sys.argv[1]:
        m = a['metadata']
        print(a['created_at'][11:19], a['artifact_id'], a['content_hash'][:12],
              m.get('producing_task_type'), m.get('emission_status') or '')" backend/routes.py
squadops artifacts download <artifact_id> --out <file>    # each version, in that order
```

Two versions with one hash are the same file. A repair that changed nothing shows here, before
anything is opened.

Both real findings this week came from exactly this and nothing else:

- imports going `RunEventCreate, ParticipantName` (correct) → `Run, CreateRun` →
  `RunCreate` → a five-name invention, showing the **developer was right and the repairs
  degraded it**
- the router going `APIRouter()` → `APIRouter(prefix="/api")` → `prefix="/runs"` →
  `APIRouter()` → `APIRouter()`, showing the loop **held the correct fix twice and discarded
  it**

Neither is visible in a single artifact. Both are obvious in the sequence.

## Step 4 — separate what was stored from what actually ran

The artifact vault keeps **every** emission, including repairs that were rejected and never
applied. The newest artifact is frequently *not* what executed. `failed` in the list above marks the
files of an attempt that its own checks refused. A repair carries no such mark.

Before attributing a failure to a file's contents, establish which version the failing check
actually saw. Two reliable cross-checks:

- **Did the app boot?** An unimportable file cannot boot. If the probe returned a status
  code rather than a boot failure, whatever ran was importable — so a stored file with
  broken imports was not it.
- **Which task ran the check?** Probes execute inside the QA task against the artifacts
  threaded onto that envelope at dispatch, not against a final assembly.

I skipped this step and reported that broken repairs "landed". They had not: the executor
assembles patched artifacts in memory and applies them only on a pass. One `grep` of the
verification call site would have prevented a wrong report.

## Step 5 — read the code path before naming a mechanism

If the claim is "X happens because the system does Y", open Y. Every time. Open it at the revision
the cycle ran on, which `squadops --format json cycles show <project> <cycle>` names as
`framework_git_sha`.

Claims that turned out wrong because I asserted rather than read:
- "the unverified patch lands" — the executor returns `"continue"` and re-dispatches
- "the frozen-emission evidence proves the author was never told" — those tasks were
  explicitly assigned those files

Claims that held because I read first: the missing `success_status` field, the absent
extension guard on four of five checks, the manifest declaring persistence with nothing
emitting it.

## Step 6 — treat the analyzer's diagnosis as a hypothesis

The failure analysis is LLM output. It is often right and sometimes confidently wrong, and it
can be right in a way that gets ignored. pf-41's five attempts produced five different
diagnoses; the third one correctly identified the path prefix, and the loop spent its
remaining attempts elsewhere.

Read all of them, note which repeat, and verify the claim independently before acting. Each round's
are in `run.json`, as `failure_analysis.md` and `correction_decision.md`.

When the analysis was right and the repair still failed, the question is what the repair was shown.
`evidence_sources.md` says where a prompt is read.

## Step 7 — root cause, phrased structurally

Push past "the model did something wrong" to what let it. The recurring shape:

> **The system holds the authoritative answer and never puts it in front of the thing that
> needs it, so the model improvises.**

Five instances in one week: the required success status (contract knew, decorator omitted);
the real class names (`models.py` held them, repairs never saw them); the persistence file
(manifest declared it, scaffold emitted nothing); the route prefix (the proxy rewrite is
frozen and unread); the packaging.

When a diagnosis fits this shape, the fix is usually **materialise or inject the fact**, not
add a detector. A detector rejects the guess; it never supplies the answer, so the next
attempt guesses again.

## Step 8 — fix, and prove it against the real artifacts

Branch, implement, then replay the fix against the **stored artifacts of the roll that
failed** — never a synthetic fixture:

```python
seed    = open('<run>/<seed_artifact>/backend/routes.py').read()
emitted = open('<run>/<failing_artifact>/backend/routes.py').read()
corrected, notes = fix_under_test(seed, emitted)
# assert the defect is gone AND the surrounding work survived, and that it parses
```

That is what turns "this should help" into "this would have fixed that roll." It costs
seconds and needs no cycle.

Prefer **enforcement over instruction** where the target is body-independent — a status code
and a router prefix can be restored safely because no function body depends on them; a
signature or a response model cannot, because the code around it does. Where enforcement is
unsafe, report the divergence rather than rewriting it.

## The steps on one cycle

Followed on 2026-12-23 with the commands above and nothing else, on a rejected cycle of the example
product, `cyc_e7e75cf2da65` of 2026-10-25.

| Step | What it showed |
|---|---|
| 1 | Rejected, 18 of 19 criteria. The one that failed is the run list's order: 3 August came back before 1 August. Two correction rounds, the second a repeat of the first |
| 2 | 33 typed checks, all passed, none skipped. No check was missing: the order is only seen by asking the running app |
| 3 | `backend/routes.py` has three versions: the scaffold's, the developer's and the repair's. **The last two have one hash** |
| 4 | Both versions of the test file are marked `failed`, for the probe. Their own 12 tests passed, and none of them is about order |
| 5 | `get_runs` returns the store's rows as they were added. The defect is that line |
| 6 | Both analyses name the missing sort. The second adds that the repair had rewritten the test file, and step 3 says it hadn't |

- **The cause:** the first draft had no sort, and the repair returned the file as it was. Its prompt, read on the box, held
  the failure, the file and the decision to add the sort.
- **Not a fault to file:** 3 of the 238 repairs stored since October changed nothing.
- **What was:** step 1's reason points at a stored record, and that record came back as another run's (PR #3745).

---

## Unattended authority

**This is what the two maintainer sessions may do.** An operator's authority is
`ENGINEERING_RUNBOOK.md` §1. Standing unless a specific instruction says otherwise:

**Do without asking** — read anything; query the database; replay stored artifacts; write
code on a branch; open a PR; file an issue; run the full regression and the contract gates.

**Never without an explicit rule** — deploy, rebuild, restart a service, merge, or change
frozen seeds mid-baseline.

**A deploy freeze is not a work freeze.** After a roll failed I wrote *"do not implement
anything"* into my own watchdog and then sat idle for three hours while the diagnosis was
already complete. The constraint was only ever "nothing deploys". Building and PRing was
always allowed, and had been done mid-campaign the night before.

If the campaign is stopped and the box is idle, the correct default is: finish the
investigation, build the fix, open the PR, and have it waiting.

## Stack the fixes

Multiple fixes toward one green go in a **stack**, each branch based on the last, so
deploying the tip gets all of them and each stays individually reviewable:

```
main → #604 model names → #606 store → #607 check guards → #608 router prefix
```

Note in the PR whether a change moves the **frozen surface** — if it does, the contract must
be re-emitted, re-ingested, and the launcher refs updated before the next roll.

## The morning report

Plain English, deltas and anomalies only, no optimism. Lead with what happened and what it
means; the identifier goes second, for traceability. Never use an issue number as a noun.
Translate internal vocabulary on first use. If a claim was later retracted, say so plainly —
a correction costs a paragraph, a wrong diagnosis acted on costs a roll.
