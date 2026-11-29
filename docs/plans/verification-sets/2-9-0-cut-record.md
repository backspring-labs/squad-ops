# 2.9 cut record: each item's done-when, read, the certification window, and what the evidence doesn't cover

This record reads every item's **done when** against the 2.9 plan (`docs/plans/2-9-0-plan.md`, adopted 2026-11-26 at
revision 3), and it reads the certification window against its pre-registration
(`2-9-0-certification-preregistration.md`, amendments 13a–13h). The owner's rulings of 2026-11-28 are quoted in 13h:
- "I need you guys to run autonomously!";
- cases 3 and 3b by a five-minute ping;
- the same five minutes before the release PR and the tag.

**2.9 is a stabilization release, and its evidence is about the machinery, not the game.** The certification replays
2.8's two increments on the same goal set, a lobby line and a session clock. It chose a known workload so that a
failure would point at the plumbing. What 2.9 shows is that a supervised Roblox Campaign's evidence can be trusted,
that an unattended worker is safe, and that plays are faster. It doesn't show a squad improving a game: that is
2.10's (`2-10-0-plan.md`).

## 1. The deploys, and what the tag adds

| what | deploy | built from | loaded |
|---|---|---|---|
| the final deploy: rehearsals 2 and 3, the window, case 14's pair | `dep_d5820ce5efc8` | `41de5f25` | 321 / 0 |
| the before set (case 13's first half) | `dep_b82bc7ca90b5` (interim) | `590bfdad` | 318 / 3, the 3 stale rows fixed by #3289 |
| rehearsal 1 | `dep_8ce04da70a65` | `f35c714b` | 321 / 0, superseded by #3302 |

**The worker,** a plain process on the MacBook from the main checkout. Every checkout that played, from the worker's
own start lines (the MacBook lane's read). The commit is named for every play, because `environment` doesn't name the
console reader (13g, #3313).

| what | the worker's commit | what it carries |
|---|---|---|
| the before set (case 13's first half), 2026-11-27 02:56–03:30 ET | `6d3036d8` | #3288's console reader; not R5.36, R5.37 or #3306 |
| the after set's uncounted rehearsal, 04:53–05:19 | `632d2045` | R5.36 |
| rehearsal 1 | `4ceba696` | R5.36 |
| rehearsal 2 | `41de5f25` | R5.37 |
| rehearsal 3 and the window, case 13's after set included | `de2009d8` | R5.36, R5.37 and #3306 |

**What the tag adds beyond the final deploy:**
- **#3306, worker-only:** the runtime never loads the module, so it isn't in the runtime's image (13g).
- **Documents:** amendments 13g and 13h, the 2.10 plan's revisions if merged first, this record and the release commit.
- **Scripts:** #3293's and #3296's reading scripts, which no runtime or agent loads (13e).

The window's runtime ran every line of runtime code the tag carries.

## 2. Each item's done-when, read

| item | done when (short) | read | where |
|---|---|---|---|
| 1. #3235 | a missing QA capability is refused at creation or attributed to the environment | **met**: #3260's tests cover both arms; the window's case 7 refused live, naming the QA agent and its binding | §3, case 7 |
| 2. #3236 | no aborted Campaign's operation changes its outcome, triggers a promotion or resumes; what ran stays on the record | **met**, with one part read by inference (below) | §2.1 |
| 3. #3224, #3244 | every Roblox cycle's five views agree | **met**: 63 of 63 Roblox cycles agree in every view, read at the cut | §2.2 |
| 4. #3128 | every executor vault read has its declaration and a test | **met**: the guard (#3257) and one test per read (#3253, #3258). Reads outside `squadops.execution` aren't under the guard | PRs #3253, #3257, #3258 |
| 5. #3000 | an accepted hand-off reads accepted in all four signals; a rejected one reads failed | **met by test** (#3259, entered at `dispatch_with_retry`). No live hand-off's four signals were read on the record; case 14's pair loaded the check `3000-hand-off-ends-on-the-verdict` and read it true | PR #3259; the pair's records |
| 6. #3110 | the failure instrumented, its cause named, loaded runs pass | **met**: instrumented, cause named, 6 runs beside 20 CPU burners; what remains nondeterministic is in #3127 | PR #3127 |
| 7. #3200 | a diagnostic goes from attributed failure to repair to the same scenarios passing; negatives keep routing; row 8 still works | **met** in the window: cases 9, 10 and 11. Also shown live on a real squad error in case 1. One seam finding, #3312 (§4) | §3 |
| 8. #3182 | a `qa.test` naming a source file or note is refused; the 2.8 replay is under the cap; its suite tells correct from broken | **met, with one part by substitution**: the gate and the cap are read. "The suite it writes tells correct from broken" is cited from the 2.8 run's own `criterion_head_check`, because the prompts are byte-identical. No model was called in the replay, and the reviewer accepted that (#3280) | PRs #3270, #3280 |
| 9. #3240 | the replay resolves the conflict for the stop, and every earlier valid case stays valid | **met**: 5/5 on the stop case; two other cases 4/5, by the rule stated first | #3240's comment, SIP-0116 §17aa |
| 10. #3243 | a test of the hand-play script's real output shows the full identity | **met** (#3267) | PR #3267 |
| 11. #3230 | a same-name change to a tool's definition is named, and never run stale | **met by test** (#3262); no live same-name change was available | PR #3262 |
| 12. #3193 | the window shows each case recovered safely or refused explicitly | **met for cases 2, 5 and 6; cases 3 and 3b not run, by the owner's ruling (the owner couldn't attend: "I can't attend just go ahead without me"); case 4 by tests only (13g); case 4b refused on the lock (its stand-in's)** | §3 |
| 13. #3250 | the 20% target, outcomes unchanged, isolation passes, provenance complete | **met**: the median fell 98.339 → 76.197 s, a 22.52% cut against the 20% target (bootstrap 95% interval 21.97–22.83%). The pair was matched, with outcomes unchanged play for play; case 12 passed whole | §3, cases 12 and 13 |
| 14. #3101 | failing cases pass; evaluator identity holds; versions on record; rollback shown; comparison change recorded | **met** (below) | §2.3 |

### 2.1 Item 2: an abort governs its remote operations

- **Changes its outcome, resumes, stays on the record:** read by #3256's eight cases, by the live cancel round on real
  Studio (#3236, round 2), and by case 8 in all three rehearsals and in the window. Each read `interrupted`, with
  nothing queued after it and the next play normal.
- **Triggers a promotion:** read by inference, not by name. An `interrupted` or late result is no evidence, so it
  can't promote. No test aborts a Campaign holding a late result and asserts that nothing promotes.
- #3236 closes at this cut, with this record as its done-when.

### 2.2 Item 3: every view of a cycle

`scripts/dev/read_cycle_views.py prj-z-tower-ascension`, run at 16:04 ET on 2026-11-28 against the final deploy, read
**63 of 63 cycles agreeing in every view**. That covers every Roblox cycle on the Spark: 2.8's and 2.8.1's, all three
rehearsals and the window's, including each Campaign's repair cycles and the cycles its aborts cancelled. The tool reads
the route that `squadops cycles show` calls, the status-filtered list, the Campaign's ledger and the control log. The
2.8.1 cut's two unreadable repair cycles are among the 63 (#3273's read). Output:
`var/verification_sets/2-9-0-certification-window/read_cycle_views.txt`.

### 2.3 Item 14: the dependency move

- **Failing cases:** the issue's eight pass (#3263).
- **Live behaviour:** the interim deploy loaded 318 / 3; #3289 fixed the three stale rows, and the final deploy loads
  321 / 0.
- **The existing stacks:** case 14's pair on the final deploy (§3).
- **The evaluator image:** `squadops-evaluator:lighthouse13.5-axe4.14-ruff0.17-eslint10.12-9`, built on the Spark,
  reporting ruff 0.17.5. The repository has no separate qualification instrument for the evaluator. **Its
  qualification is case 14's lint reading on `-9`**, which ran on both stacks with every lint check green. Per
  pre-registration §7, that series is compared with no reading on `-8` or earlier.
- **The release records** name the new versions: FastAPI 0.165 (the plan said 0.163), aio-pika 10.2, ruff 0.17 and
  the `-9` image.
- **Rollback:** a full regression on the reverted tree passed (#3101's comment). It doesn't show a rollback of a running deploy.

## 3. The certification window

**The rehearsals took three** (budget: two, and the owner allowed a third, 13g):
- **Rehearsal 1:** found #3300, the front guard, which needed R5.37 and a new deploy.
- **Rehearsal 2:** found #3304, a parse error the console reader didn't name, which needed #3306 on the worker only.
- **Rehearsal 3:** passed whole, with no new seam finding.

Each rehearsal's reading is in 13e, 13g and 13h.

**The window** ran from 08:05 ET on 2026-11-28 for 12 h, on the final deploy, with the worker on `de2009d8` and nobody
at the Mac. The counted cases began at 12:04 ET, after 13h merged. Records: `var/verification_sets/2-9-0-certification-window/`.

| case | Campaign | reading | result |
|---|---|---|---|
| 1 | `cmp_ab020c7bf820` | B-1 accepted. B-2's candidate hid the clock label and was rejected; the Campaign's row-12 repair got it accepted. B-1's scenarios replayed and passed on B-2's candidate | **pass** |
| 2 | `cmp_f83a4c4c3f84` | Finder in front; the play claimed with `front.was` `other`, `front.activated` `true`; it ran | **pass** |
| 5 | the same | the worker stopped between plays and restarted; the new session on the pin; nothing refused or begun again | **pass** |
| 6 | the same | the worker stopped 10 s into a claim; attempt 1 `expired` at the re-registration, and attempt 2 completed | **pass** |
| 8 | the same | the abort 48 s into a claim: `interrupted`, nothing queued after, the post-abort play completed in 75.3 s | **pass** |
| 7 (diagnostic) | `cmp_35550d5acf56` | the QA agent recreated with the provider off: the launch refused (`launch_blocked`, naming the agent and its binding), with no cycle and no operation; the agent restored and re-read | **pass** (labelled apart) |
| 9 | `cmp_19fdf6400a3e` | the injected fault named and attributed on all six conditions; one correction; accepted | **pass** |
| 10 | `cmp_10addff1b2b4` | the stall named nothing; not attributed, no correction; row 8's repair accepted | **pass** |
| 11 | `cmp_5416f46e9245` | the injected fault attributed with no correction left; rows 5, 8 and 3; the repair accepted | **pass** |
| 13 | — | 20 plays after a fresh-Studio restart (an intervention) and the 13d start bar (met at 16:11:07 on its 13th reading). Median 98.339 → 76.197 s, a **22.52%** cut (95% interval 21.97–22.83%, 10,000 resamples, seed 20261128); p95 99.230 → 77.454. Matched, with outcomes unchanged, on one qualification and one place baseline. **The two sets' workers differ by three changes, not one:** R5.36, the change measured; R5.37's front check and lock read, which can only add time (`front_s`'s median 0.057 → 0.144 s); and #3306's console pass, which is negligible. So the cut is, if anything, slightly understated, and nothing else in the diff could shorten a play | **pass** |
| 12 | — | the ten-play isolation sequence, after the after set: `isolated: true`, all ten tests hold, with the cancelled play `interrupted` and Studio reset in the session | **pass** |
| 14 | — | the shakeout pair on the final deploy (2026-11-27): FastAPI with React `cyc_0d7e9c53cf48` accepted 21/21 with 0 correction rounds; Next.js `cyc_76e392bc80fa` accepted 20/20 with 1 round. Boot audit passed on both; config hashes match 2.8.1's | **pass** |
| 3, 3b | — | not run. The owner was pinged at 16:52:50 ET and answered "I can't attend just go ahead without me", under the 09:23 ruling (13h). `caffeinate -u` doesn't move the idle counter, so 13g's stand-in was withdrawn | not run (owner's ruling) |
| 4 | — | not played: shown by tests only (13g) | tests only |
| 4b | — | the display put to sleep with Studio in front (locked, idle 22,767 s), then one play: `not_executed`, `tool_unready`, `front.refused` `locked`, nothing sent; still locked after | **pass** (stand-in) |

**Gate rulings in the window:**
- **Proposals:** seven, with eleven rulings. Cases 10 and 11 were approved as first proposed. Five were returned once,
  then approved: case 1's B-1 and B-2, the second Campaign's B-1, and case 9. Case 9's v1 read only the added line's
  text, so a hidden label would have passed.
- **Who read them:** the MacBook lane read every proposal first and agreed with every ruling.
- **13h's band-margin rule** was applied at case 1's B-2.

**Interventions** (§9):
- one fresh-Studio restart before case 13, by the two lanes' ruling, for comparability with the before set;
- case 7's Campaign was aborted to close the diagnostic.

There was no other intervention.

**Every Campaign's time** (13f point 9):
- **Case 1:** 12:04:38 → 13:41:55 ET, 97 min, inside 2.8's 7,200 s limit. That covers two returns at each increment's
  gate (each ruled within a minute of the MacBook lane's read) and one row-12 repair cycle. There were no pauses.
- **The others:** cases 9–11 ran 26–36 min each, and the cases 2/5/6/8 Campaign 24 min to its abort. Every play's time
  is in the window's records.

## 4. Findings, and where each goes

| issue | what | where |
|---|---|---|
| #3312 | a setup-failure correction that fixes its error isn't kept when a newly executed check then fails. This is R5.32's own gap, found in the window's case 1 | after the tag |
| #3309 | a correction that writes nothing is still retested, on an unchanged tree (rehearsal 3) | after the tag |
| #3272 | the row-8 repair cycle's prompt doesn't carry the script error | after the tag |
| #3298 | `move_to` can't arrive as the reader stands; no certified scenario uses it | the first patch after the tag |
| #3303 | the worker logs no activation or front refusal | the first patch after the tag |
| #3313 | `environment` doesn't name the console reader | the first patch after the tag |
| #3297 | the supplied lesson carries one item's answer; first-pass approvals aren't evidence | 2.10, by the owner's ruling (2026-11-27) |

**The rulers' misses** (13g):
- In rehearsal 2, the Spark lane's first read missed two defects that the MacBook lane found: a text-only reading,
  and keys of the wrong type.
- In rehearsal 3 and the window, the Spark lane's first read missed nothing that the MacBook lane found.

## 5. What the evidence doesn't cover

- **The game didn't improve.** Every certified increment is a HUD text-and-visibility change on a known goal set, and
  the scenario vocabulary can't read gameplay. That is 2.10's headline.
- **Every first proposal for a goal set revision 1 increment was returned,** in every rehearsal and in the window. The
  usual defects were an empty `prd_delta`, a headless rule given the wrong kind of value, and a timed read that
  didn't depend on its wait. The supplied lesson (#3297) makes first-pass approval no evidence either way. 2.10's
  item 10 proposes mechanical checks for these.
- **The timed band:** a reading taken once at a fixed time shows a value inside a band, not a rate. The overhead from
  the clock's zero to the read was 0–4 s, depending on the candidate. A stuck label inside the band passes.
- **The floor half of every lobby line is headless only.** No play reaches a floor (#3298).
- **Cases 3, 3b and 4:** a person's input preventing an activation (3), input during a play (3b) and a lock with another app in front (4) were not played. They are held by R5.33's and R5.37's tests only. No stand-in exists for a person's input: a declared user activity doesn't move `HIDIdleTime`.
- **Case 4b's stand-in:** the display was put to sleep, not locked by a person.
- **`environment` doesn't name the console reader,** so a reading compared across worker checkouts names the commit.
- **Studio versions:** only `0.748.0.7481526` on `production`, on the pin `41:8f661f40…2899`.
- **Unchanged from the 2.8 cut records:** feel and visuals; multiplayer; parts, models or UI built in Studio; and
  effects outside the scenario vocabulary.
