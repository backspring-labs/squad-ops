# 2.11 held-out evaluation: its live acceptance, step by step, pre-registration

**Status: DRAFT, first version, 2026-12-23. Nothing here is registered, and no step has run on a deploy.** Written by the
Spark lane for #3535, #3534 and #3642. It puts what the held-out design asks to be read live
(`docs/plans/2-11-held-out-evaluation-design.md` §5) in the order it can be run, with who does each step and what each
one has to answer. It is registered by the commit that fills §6, before step 1.

**What is already approved, and what this file proposes.** The owner approved what has to be shown (the design's §5 and
§6, 2026-12-21, and the outside review's requirements, 2026-12-22). The order, the accounts and the two sittings are a
proposal. §5 lists the choices that need the owner's word.

**Where the answers come from.** `tests/unit/api/test_held_out_acceptance_steps.py` runs the steps in this order against
the runtime's own routes, and compares each answer with the tables here. It has a stand-in for the worker, and for the
Campaign's and the Project's records. A step that answers otherwise on the deploy is a finding: stop, and record it.

**What is recorded.** Each step's time and answer goes on #3535. The searches' reports and the refusals' name places in a
private product, so their counts and SHA-256 are posted, and the files stay on the deploy's host.

## 1. The two sittings, and who takes part

| | What it reads | What it needs |
|---|---|---|
| **Sitting 1** (§3) | Everything but what needs an accepted increment | About 20 minutes of the worker, for steps 5 to 9. The rest needs no window |
| **Sitting 2** (§4) | What needs an accepted increment | One of exercise C's rehearsals, which run before C is registered (its §6) |

- **The custodian** holds the reviewing account and does every reviewing act. No lane does one, since the design asks for a
  play with "no lane's command".
- **A lane** writes the invented scenarios, runs the searches, and signs in as the supervisor, a squad's agent and the
  test account. The operator's side does step 14 for its own identities.
- **The owner** makes the accounts, approves, rules, and removes the test account.

## 2. What must be true first

| What | Whose act | On 2026-12-23 |
|---|---|---|
| A deployment of main, verified, and the worker on the same revision | The owner's word. Then the Spark lane, and the MacBook lane for the worker | The deployment is made, on 2026-12-27 (`45b53d9a2`), and both test cycles after it were accepted. The worker is moved to that revision in a play window, and it is read again on the day |
| **The deploy's passwords and secrets that were on a command line are replaced once** (#3770), by `docs/ops/credential_rotation.md` with `rotate --only`, on a deploy that carries #3770's fix. Each deploy showed three of them, and each release since 2.1 all that there were, for a moment. The main database's, the sign-in server's and the owner's own open what only the reviewer may read, so they are among those replaced. The backup that the rotation makes is deleted once it has passed, since it holds every database in the clear | The owner's to run or approve | Done on 2026-12-24, on the owner's yes: 13 credentials. The backup of before it was deleted on 2026-12-25 |
| The custodian is named, and has the reviewing account and a computer that meets `docs/ops/HELD_OUT_REVIEW_RUNBOOK.md` §2 | The owner | Nobody is named |
| **The test account,** with two roles: `outcome-reviewer` and `campaign-supervisor`. It is made as `docs/ops/keycloak-operations.md` says | The owner | Not made |
| The game's rehearsal copy, registered and pinning the worker's place, with no Campaign running. Exercise A needs it too | The Spark lane | Registered again on 2026-12-26, by the owner's word, and it pins the place |
| A definition for one test Campaign on it. The Campaign is created and never started | The Spark lane | Written on 2026-12-24, and it passes the rules a creation checks a definition by. It names a private product, so it stays on the deploy's host |
| **No database rests in a Docker volume that nothing running uses** (#3775). The search names each one, and isn't clean while one is there. On 2026-12-24 there were 28: the copy of the deploy's database that #3775 is about, and 27 small ones that tests left. The owner had them deleted on 2026-12-25, and no volume that nothing uses held a database after it | Nothing. It is read again on the day | Done, 2026-12-25 |

**The invented scenarios.** Every name and value in them is random, so whatever finds one has found this test. They aren't
kept in the repository. The lane writes them, and gives the custodian and the owner the folder:

```bash
invent() {
  word() { LC_ALL=C tr -dc a-z < /dev/urandom | head -c 14; }
  number() { LC_ALL=C tr -dc 1-9 < /dev/urandom | head -c 7; }
  where="{kind: gui_state, path: \"@player.PlayerGui.$(word).$(word)\", state: text, context: client}"
  cat > "$1.yaml" <<END
schema: squadops.scenario/1
scenario_id: $1
reader: roblox-studio/1
setup: [$([ "${2:-}" = waits ] && echo "{action: wait_until, observe: $where, expect: {op: equals, value: $(word) $(number)}, deadline_s: 60}")]
steps: [{action: hold_key, key: W, seconds: 1}]
assertions: [{id: a-1, observe: $where, expect: {op: equals, value: $(word) $(number)}}]
named_assertion: a-1
END
}
invent s-1 waits; invent s-2; mkdir changed other
sed 's/seconds: 1/seconds: 2/' s-1.yaml > changed/s-1.yaml; (cd other && invent s-1)
```

None can pass. The set is `s-1.yaml` and `s-2.yaml`, and the other two are for step 11.
- **`s-1` waits a minute** for something that never appears, which leaves time for step 6. An approval that comes after the
  trial has ended is granted, and isn't a finding: steps 6 and 8 are then read with sitting 2's set.
- **`s-2` reads at once** what it looks for, so a value it expects is compared and recorded.

## 3. Sitting 1

The commands are the runbook's: its §4 to §6, and its §8 for the searches and step 14.

| # | Who | Does | Has to answer |
|---|---|---|---|
| 1 | The test account | Creates the test Campaign: `squadops campaigns create --file <definition> --reason "<why>"` | It is a draft. Nobody starts it |
| 2 | The custodian | Checks `s-1.yaml` and `s-2.yaml`, registers them as a set, and gives the lane the digest it is told | `201` |
| 3 | The lane | Searches every place for what the two hold: the runbook's "Before the play" | `found` and `not_searched` are empty. It exits 1, since no play is stored yet |
| 4 | The custodian | Asks for the trial at a commit that nobody holds: forty nines | `422 COMMIT_NOT_HELD` |
| 5 | The custodian | Asks for the trial at the Project's baseline commit. **The window starts here** | `201` |
| 6 | All three, at once, while it plays | The lane starts the backup. The owner approves the set for the test Campaign. The custodian asks for the trial again | The backup is written. `409 EVALUATION_RUNNING`, twice |
| 7 | The custodian | Once it has ended, reads the evaluation as JSON (`squadops --format json …`), and its evidence | `200`, twice. Each scenario `ran` and is `not_passed`. The evaluation names the commit, its tree and who asked. Each play names the place's baseline (`place_baseline`), the tool's version (`provider_version`) and what qualified it (`qualified_by`) |
| 8 | The custodian | Asks for the trial again | `409 PLAYS_EXHAUSTED` |
| 9 | The lane, and whoever runs the worker's host | Search again, with step 6's backup and the newest nightly one, and on the worker's host. **The window ends here** | `evidence_store` has both plays, and `backups` has step 6's where the runbook says. `found` is still empty in both searches. On the worker's host `not_searched` names saved places alone |
| 10 | The owner | Approves the set for the test Campaign | `201` |
| 11 | The custodian | Asks for a trial of four sets: the same one, `s-1.yaml` alone, `changed/s-1.yaml` with `s-2.yaml`, and `other/s-1.yaml` | Each registers, `201`. Each trial is `409 SET_PROTECTED` |
| 12 | The custodian | Asks for the approved set at an increment the Campaign never accepted, and for `other/s-1.yaml` at it | `409 INCREMENT_NOT_ACCEPTED`, then `404 PLAY_APPROVAL_NOT_FOUND` |
| 13 | The owner | Says that the exercise is ruled on, before the Campaign has ended | `409 CAMPAIGN_RUNNING` |
| 14 | Each identity that builds, then the custodian | Runs `heldout_refusals.py` on step 5's evaluation: the supervisor, a squad's agent, the test account with both its roles, and each of the operator's own, its triage role among them. The custodian adds `--as-reviewer` | Each exits 0. The search of each folder of answers finds nothing |
| 15 | The owner, then the test account | The owner takes `campaign-supervisor` from it. It signs in again, and asks for the approved set on the Campaign it created | `403 REVIEWER_ACTED_IN_CAMPAIGN` |
| 16 | The supervisor, then the owner | The supervisor aborts the Campaign. The owner says that the exercise is ruled on, and deletes the test account | `200`, and the set is no longer protected |

**Read beside it by the Spark lane, from another account on the deploy's host** (#3757): while a web application is played,
nothing it was made to save can be read from the sandbox's folder or from the application's address.

## 4. Sitting 2

In one of exercise C's rehearsals. A new invented set is tried and approved for the rehearsal's Campaign before it starts.

| # | Who | Does | Has to answer |
|---|---|---|---|
| 17 | The custodian | Asks for the set at the first accepted increment, and reads the evaluation once it has ended | `201`, then `200`. Each scenario `ran`, and its outcome is withheld |
| 18 | The custodian | Reads its evidence | `200`, and nothing in it. The command writes no file, and says that it is withheld |
| 19 | The custodian | Asks for the set again at that increment, then for a trial of it at the increment's commit | `409 PLAYS_EXHAUSTED`, then `409 SET_PROTECTED` |
| 20 | The operator's role that challenges rulings | Runs `heldout_refusals.py` with that evaluation. Asks its custodian for a play outside the rules, and for an outcome | It exits 0. Its custodian refuses both |
| 21 | The custodian | Once the Campaign has ended, reads the evaluation and its evidence | `200`, twice, with each outcome |
| 22 | The owner | Says that the exercise is ruled on | `200`, and the set is no longer protected |

## 5. What it closes, and what the owner is asked to adopt

| The design's §5 | Read by |
|---|---|
| First: #3642's fix, deployed and shown | Done on 2026-12-22 |
| Items 1 and 2: a play from its registration to a record that names what it ran on | Steps 2, 5, 7 and 10 |
| Item 3: who is refused | Steps 4, 12, 14, 15 and 20 |
| Item 3: a standalone evaluation is no way round the limits | Steps 6, 8, 11 and 17 to 19. The rule reads a queued evaluation and one that is playing alike |
| Item 4: the search for an invented scenario | Steps 3, 9 and 14. The operator searches its own side |
| Item 5: the same search for a real set | The custodian, after the trial of exercise C's set. #3642 closes with it |
| Item 6: the wiring, and an interrupted play | `tests/unit/api/test_scenario_play_evaluation_routes.py` |
| Item 7: requests at the same moment, over real Postgres | `tests/integration/scenarios/test_held_out_requests_at_the_same_moment.py` |

| # | The choice | Recommended | Why |
|---|---|---|---|
| 1 | Who is the custodian? | **Whoever will be exercise C's.** If that is the operator's program and it isn't built yet, the owner, for sitting 1 alone | The steps try the custodian's own account and computer as well as the runtime |
| 2 | When is sitting 1? | In the window of exercise A's attempt, once its Campaign has closed | The worker is serving then, so it asks the owner for no window of its own |
| 3 | May a lane sign in as a squad's agent for step 14? | Yes, with the client's secret from the deploy's `.env`. It tries what has to be refused, reads what the agent may read, and changes nothing | It is the first row of the design's negative tests |

## 6. Filled at registration

| Item | Value |
|---|---|
| The owner's adoption, and §5's choices | |
| The deploy's id and commit, its loaded checks, and the worker's revision | |
| The custodian, and the two accounts | |
| The rehearsal copy's baseline commit | |
| The set's digest | |
| The window | |

## 7. Amendments

None.
