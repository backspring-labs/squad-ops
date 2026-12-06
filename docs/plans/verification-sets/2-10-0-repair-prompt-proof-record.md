# 2.10 repair-prompt proof record (#3272)

Whether a row-8 repair cycle's developer prompt names the script error its failed cycle's plays stopped on
(SIP-0109 §24em, §24en). A diagnostic: uncounted, and fault-injected by construction. Pre-registered in
`2-10-0-repair-prompt-proof-preregistration.md`, with amendments 7a, 7b and 7c. Written by the Spark lane on
2026-12-06. The product is private, so this gives counts, offsets and lengths, and no file's name or prompt's
text.

## 1. The result

**P1 to P4 hold, on the second of two launches (`cmp_3293974ea722`). #3272's done-when is met.** Every play of the
first candidate stopped at setup on one script error carrying the run's mark. The Campaign routed §10 row 8 and
launched one repair cycle with no fault declared. That cycle's one developer prompt holds the mark, the error's
file and its line. The repair's plays all executed, and its candidate was accepted.

Three things a reader of the result should know first:
- **The registered reader exited 1, on a defect of its own, and was corrected after the run** (§5, amendment 7c,
  SIP-0109 §24eq). It looked for the run by its whole id, where a task's id carries a shortened one. It counted no
  play, so it failed closed. The corrected reader reads the same stored records and exits 0. The plays and the
  prompt were also read by hand, apart from the reader (§6).
- **The first launch answered nothing** (§2, amendment 7b): the worker's declared window was a week old, so no
  play executed, and the launch was aborted before any candidate was built.
- **An accepted increment here is evidence that the path ran, and no evidence about a model.** The repair cycle
  runs without the fault, so its candidate passes for that reason (§7).

## 2. The launches

Two were allowed (§6 of the pre-registration), and both were used.

| | Campaign | When (ET) | How it ended |
|---|---|---|---|
| 1 | `cmp_87f7a9074028` | 2026-12-05, 14:10 to 14:40 | Aborted by the Spark lane. 4 plays asked for, 4 not executed, all refused by the worker's front check: the time was outside its declared window. No candidate was built. Amendment 7b holds its record, and the launch condition it added |
| 2 | `cmp_3293974ea722` | 2026-12-06, 11:59:17 to 12:36:43 | Completed, outcome `success`, on §10 row 3 |

**The second launch's setting:**
- **The deploy:** `dep_539721482a21`, framework `b84ca030`, for both cycles. `verify_loaded.py` read 334 checks ok
  and none failing before launch, among them the two the pre-registration names.
- **The provider:** `SQUADOPS__REMOTE_EXECUTION__PROVIDER` was `runtime_api` on the Spark for the window.
  It was set back to `none` after the run, and main was redeployed at 13:53 ET as `dep_ab7b4e9f7f28` on
  `d416031b`: 334 loaded checks ok, none failing, and the provider reads `none` in the runtime and the agents.
- **The worker:** session `wks-071bf22a04f047a3a1061f66f3ed6a4e` on the MacBook, registered 11:57:07 ET. Studio
  `0.749.0.7491426` on the production channel; provider `roblox-studio@2`; Studio's tools
  `41:12cc39229730ebbf25260a0638a24c483e861eedbdb0824dbe256ae3320cd288`; harness programs `map 8160659692216509`,
  `sync 6d71bc9eee4a7305`, `observe 9116e91dbd0f1983`, `baseline 5501cd41669a1101`, `identity 19ce70add8e7e020`,
  `script_marks dd5166daf8e9ebf1`; vocabulary `2e9e5a3020f3f956`.
- **The window:** 11:55 to 14:00 ET, declared in the worker's settings after the owner agreed to it in the MacBook
  lane's session at 11:54 ET. The MacBook lane read it at launch and gave both times in its go (7b's sixth
  condition). The run used 37 minutes of it.
- **The Campaign file:** `2-8-1-row8-diagnostic-campaign.yaml`, as the pre-registration names it.

**The second launch, as read from the Campaign's control log and its runs:**

| Time (ET) | What happened |
|---|---|
| 11:59:17, 11:59:30 | Created and started by the Spark lane as `squadops-supervisor` |
| 11:59:31 to 12:01:55 | The proposal run (`run_44d4ec9a90dc`). No start read was asked of the worker: the place's map was already held from the first launch |
| 12:01:55 | Proposal `prop_923dc928a971` version 1 reached the increment gate |
| 12:03:32 | The Spark lane approved it, by the bar of the 2.8 demonstration's amendment 12e. Its notes are on the ruling |
| 12:03:34 to 12:11:46 | The framing run (`run_e575997df8b5`) |
| 12:11:48 to 12:25:45 | The first cycle's implementation run, `run_f51b46895c96` of `cyc_a5b736a1dec7`: **the failed run** |
| 12:19:04 | The developer agent's log: the fault applied to that run's `development.develop` task, `scope=first_attempt` |
| 12:25:45 | The run's verdict read `blocked_unverified`. The Campaign routed §10 row 8 (control log seq 10) and launched the repair cycle (seq 11) |
| 12:25:45 to 12:36:42 | The repair cycle's implementation run, `run_91ba709b69be` of `cyc_107278cc6794`: **the repair run**. Verdict `accepted` |
| 12:36:43 | The repair's capture was promoted on the Campaign's branch (seq 12), and the Campaign completed on §10 row 3 (seq 14) |

**Elapsed:** launch to row 8, 26 minutes; row 8 to completion, 11 minutes.

## 3. The plays

12 plays were asked for. **12 executed, and none was not executed.** Each settled `completed` on its first
attempt, and the worker refused none. Each play carries two assertions: a precondition, and the assertion the
increment is named by.

| Operation | Whose play | Settled (ET) | Precondition | Named assertion | Script errors |
|---|---|---|---|---|---|
| `rop-f8183a94` | The Campaign's, scenario 1, baseline | 12:13:19 | passed | failed | 0 |
| `rop-548e8ca1` | The Campaign's, scenario 2, baseline | 12:14:40 | passed | failed | 0 |
| `rop-5e2bf72a` | The failed run's, scenario 1 | 12:20:41 | setup_failed | setup_failed | 1, marked |
| `rop-f4a38eb8` | The failed run's, scenario 2 | 12:22:20 | setup_failed | setup_failed | 1, marked |
| `rop-d5ab24d2` | The Campaign's, scenario 1, first candidate | 12:24:05 | setup_failed | setup_failed | 1, marked |
| `rop-05d8d408` | The Campaign's, scenario 2, first candidate | 12:25:44 | setup_failed | setup_failed | 1, marked |
| `rop-85d0478e` | The Campaign's, scenario 1, baseline again | 12:27:17 | passed | failed | 0 |
| `rop-ef3da972` | The Campaign's, scenario 2, baseline again | 12:28:40 | passed | failed | 0 |
| `rop-e6667651` | The repair run's, scenario 1 | 12:32:30 | passed | passed | 0 |
| `rop-5d4970b4` | The repair run's, scenario 2 | 12:33:52 | passed | passed | 0 |
| `rop-ebbec2b9` | The Campaign's, scenario 1, repair candidate | 12:35:21 | passed | passed | 0 |
| `rop-4e1e297d` | The Campaign's, scenario 2, repair candidate | 12:36:42 | passed | passed | 0 |

The four baseline plays read as a baseline should: the setup is met and the increment's assertion fails. The
marked error is in all four plays of the first candidate, at one line of one file, and in no other play.

## 4. The predictions

| | The prediction | Read | Held |
|---|---|---|---|
| **P1** | Every candidate play of the failed cycle reads `setup_failed`, and each one's script errors include one whose message holds the run's mark | The failed run's 2 plays, by the corrected reader: 2 of 2 name the marked error, 1 distinct error. The Campaign's 2 criterion plays on the same candidate, by hand (§6): both `setup_failed` on every assertion, 1 marked error each | yes |
| **P2** | The Campaign routes §10 row 8 and launches one repair cycle, with no fault declared | Control log seq 10 and 11, 12:25:45. `cyc_107278cc6794` is `kind repair`, with `execution_overrides.fault_injection: []`. The profile's fault still shows in its `applied_defaults`, and the override wins, as in the 2.8.1 diagnostic. One repair cycle, and no other | yes |
| **P3** | One developer prompt of the repair run holds the mark, the file and the line of each marked error | The corrected reader, exit 0: 1 developer prompt of 61,935 characters, holding all three for the 1 distinct error (§5) | yes |
| **P4** | The repair cycle's plays execute: none reads `setup_failed` | 4 plays, every assertion `passed`, 0 script errors | yes |

**P1, P2 and P3 together answer the question, and they hold.**

## 5. The reader's output, as printed

**The registered reader** (the deploy's checkout at `b84ca030`, 12:37 ET), exit 1:

```
{
 "mark": "run mark 4965aedf8c7c",
 "failed_run": {
  "plays": 0,
  "plays_naming_the_marked_error": 0,
  "distinct_marked_errors": 0
 },
 "repair_run": {
  "developer_prompts": 1,
  "readings": [
   {
    "task_id": "task-run_91ba709b-m000-development.develop",
    "prompt_chars": 61935,
    "errors": []
   }
  ]
 },
 "prompts_holding_all_three": [],
 "holds": false
}
```

It counted no play because of how it found the run, and not because of what the plays held. A task's id carries
the run id's first twelve characters, the fault writes its mark from a task's id, and a play is stored under one.
The reader used the whole run id for both its selection and its mark. Amendment 7c and SIP-0109 §24eq record the
defect, why the reader's tests missed it, and the order in which things were seen. The MacBook lane read the
correction before it merged (PR #3455), as sound and not tuned to the result.

**The corrected reader** (main at `f9545be8`, 13:20 ET), on the same stored records, exit 0:

```
{
 "mark": "run mark 3745dcb37214",
 "failed_run": {
  "plays": 2,
  "plays_naming_the_marked_error": 2,
  "distinct_marked_errors": 1
 },
 "repair_run": {
  "developer_prompts": 1,
  "readings": [
   {
    "task_id": "task-run_91ba709b-m000-development.develop",
    "prompt_chars": 61935,
    "errors": [
     {
      "mark": {
       "at": 53680,
       "length": 21
      },
      "file": {
       "at": 2143,
       "length": 30
      },
      "line": {
       "at": 53558,
       "length": 1
      }
     }
    ]
   }
  ]
 },
 "prompts_holding_all_three": [
  "task-run_91ba709b-m000-development.develop"
 ],
 "holds": true
}
```

**How to read the three offsets.** The mark and the line stand 122 characters apart, near the prompt's end. The
file's offset is its first appearance in the prompt, which is much earlier: the prompt names that file before the
brief does. The line is matched within 120 characters after an appearance of the file, so the appearance it was
matched against is the one in the brief.

## 6. What was read by hand

Apart from the reader, from the same stored records:
- **Each play's result:** its assertions' outcomes, how many script errors it named, their line, and the mark each
  carried. That is §3's table. This reading came before the reader's correction, and is where the two forms of
  the run id were found.
- **The Campaign's two criterion plays on the first candidate.** They are stored under the Campaign and the
  proposal, with no run in their id, so the reader doesn't select them (7c makes P1's reach exact). Both read
  `setup_failed` on every assertion, with one script error carrying the failed run's mark.
- **The repair prompt's text around the reported offsets,** after the corrected reader ran. The brief gives the
  two scenarios the plays belonged to, and under them one line holding the file, its line number and the thrown
  text with the mark. The sentence before it says a check those plays would have read is unverified, and not
  failed.

## 7. Not predicted, reported as read

- **The increment was accepted,** by the repair cycle, and the Campaign ended on row 3 (`stop_success`), as the
  2.8.1 diagnostic's did.
- **Attempts:** each implementation run stored one developer prompt. The first cycle's profile allows no
  correction, so its one emission, with the fault, is what its plays ran. The repair run's one emission passed.
- **The place map** (amendment 7a's M1 to M3) was read on the first launch's proposal, which was the first to run
  with one. Amendment 7b holds those readings. The second launch asked for no start read.

## 8. What this doesn't show

As pre-registered (§5 there), and unchanged by the run:
- **Whether a repair fixes a fault left in its own candidate.** A repair builds afresh without the fault. The
  owner dropped that clause from the done-when (SIP-0109 §24eo).
- **A script error nobody planted.** The marked error is one line at the top of one client script. An error
  deeper in a require chain is carried by the same path, and wasn't run.
- **Whether the repair used what it was told.** The prompt held the error. Nothing here shows the model read it.

And from the run itself:
- **The deploy the plays ran on is not the tree this record merges into.** The cycles ran on `b84ca030`. Main has
  since gained the client-spec runner and its corrections (#3454, #3456, which no cycle calls) and the reader's
  correction (#3455, a script that runs outside the deploy). None changes what a cycle does.

## 9. Who did what

- **The owner:** agreed the worker's window for the second launch, in the MacBook lane's session.
- **The Spark lane:** launched both Campaigns, ruled the proposal gates under the owner's grant of 2026-11-16 for
  uncounted Campaigns, aborted the first launch, read the plays and the prompt, found and corrected the reader,
  and wrote this record.
- **The MacBook lane:** ran the worker and Studio, read the worker's readiness and window at each launch, and
  read the reader's correction before it merged.

**Interventions in the second launch:** the gate ruling on the proposal. Nothing else touched it.
