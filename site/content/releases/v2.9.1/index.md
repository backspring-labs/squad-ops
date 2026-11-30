---
title: v2.9.1
---

# v2.9.1

**Released 2026-11-29** · [tag `v2.9.1`](https://github.com/backspring-labs/squad-ops/releases/tag/v2.9.1)

### Fixed
- **A setup-failure correction that fixes its error is kept** (#3312; SIP-0117 R5.38): R5.32 sends a play whose
  setup failed to correction, for the error it named. When the repaired tree's re-run establishes the setup, executes
  every assertion and no longer raises that error, the repair is kept, and what the newly executed assertions show is
  the next round's failure. Before, any assertion that then failed refused the repair, and the run replayed the
  unrepaired tree for the same error (the 2.9 certification window's case 1). An executed failure's repair is judged
  as before.
- **The Studio worker logs each front reading** (#3303; SIP-0117 R5.37): every play that acts through Studio's
  input writes one line saying whether its input was permitted, whether Studio was brought forward, what was in
  front and why a play was refused, in the record's own words. Before, an activation could be read only from the
  play's result.
- **A Studio play's `environment` names the console reader** (#3313; SIP-0117 R5.32, amended): the digest now holds
  the console reader's own source digest, so two worker checkouts that read consoles differently no longer name one
  environment. **On upgrading:** every play names a new `environment` once the worker moves to 2.9.1, so move it
  between cycles, never during one. A cycle whose baseline was read before the move and whose candidate after it
  fails R5.32's condition 2, and nothing is attributed.
- **A Studio scenario's `move_to` can arrive** (#3298; SIP-0117 R5.8): the harness walked `@player.Character` as a
  child of the player, but a player's character is its property, so the path never resolved and every `move_to`
  waited out its deadline and read `setup_failed`, on any place. The path now reads the property. Read live: the
  character's position reads a value, a walk across flat ground arrives, and a walk to a portal arrives and the
  next screen opens.

## Merged pull requests (8)

| PR | Title | Closes |
|---|---|---|
| [#3323](https://github.com/backspring-labs/squad-ops/pull/3323) | chore(release): 2.9.1 — what the 2.9 certification window met, fixed small | — |
| [#3322](https://github.com/backspring-labs/squad-ops/pull/3322) | docs(verification-sets): the 2.9.1 cut record, each item's done-when read | — |
| [#3321](https://github.com/backspring-labs/squad-ops/pull/3321) | fix(remote-execution): a Studio play's environment names the console reader (SIP-0117 R5.32) | [#3313](https://github.com/backspring-labs/squad-ops/issues/3313) |
| [#3320](https://github.com/backspring-labs/squad-ops/pull/3320) | fix(remote-execution): the Studio worker logs each front reading (SIP-0117 R5.37) | [#3303](https://github.com/backspring-labs/squad-ops/issues/3303) |
| [#3319](https://github.com/backspring-labs/squad-ops/pull/3319) | fix(remote-execution): a Studio scenario's move_to can arrive (SIP-0117 R5.8) | [#3298](https://github.com/backspring-labs/squad-ops/issues/3298) |
| [#3318](https://github.com/backspring-labs/squad-ops/pull/3318) | fix(execution): a setup-failure correction that fixes its error is kept (SIP-0117 R5.38) | [#3312](https://github.com/backspring-labs/squad-ops/issues/3312) |
| [#3317](https://github.com/backspring-labs/squad-ops/pull/3317) | docs(plans): the 2.9.1 plan — what the 2.9 certification window met, fixed small | — |
| [#3316](https://github.com/backspring-labs/squad-ops/pull/3316) | docs(release): the v2.9.0 package — the cut's evidence, a screenshot, the records on the Release, and the cut's housekeeping | — |

## Improvement proposals amended in place

No lifecycle change — each was edited under the status it already had (a post-acceptance amendment, CLAUDE.md step 5a).

| Proposal | Status |
|---|---|
| [SIP-0088-Agent-Runtime-Modes](../../design/sips/SIP-0088-Agent-Runtime-Modes.md) | accepted |
| [SIP-0090-Agent-Embodiment-Substrate](../../design/sips/SIP-0090-Agent-Embodiment-Substrate.md) | accepted |
| [SIP-0091-Duty-Durability-via-Temporal](../../design/sips/SIP-0091-Duty-Durability-via-Temporal.md) | accepted |
| [SIP-0092-Implementation-Plan-Improvement](../../design/sips/SIP-0092-Implementation-Plan-Improvement.md) | accepted |
| [SIP-0093-Multi-Role-Plan-Authoring](../../design/sips/SIP-0093-Multi-Role-Plan-Authoring.md) | accepted |
| [SIP-0101-Cycle-Replay-Harness](../../design/sips/SIP-0101-Cycle-Replay-Harness.md) | accepted |
| [SIP-0102-Ephemeral-Application-Sandbox](../../design/sips/SIP-0102-Ephemeral-Application-Sandbox.md) | accepted |
| [SIP-0105-Stack-Blueprint-Contract](../../design/sips/SIP-0105-Stack-Blueprint-Contract.md) | accepted |
| [SIP-0109-Campaign-Orchestration](../../design/sips/SIP-0109-Campaign-Orchestration.md) | accepted |
| [SIP-0110-Cross-Cycle-Memory](../../design/sips/SIP-0110-Cross-Cycle-Memory.md) | accepted |
| [SIP-0111-TensorFold-Provider-Adapter](../../design/sips/SIP-0111-TensorFold-Provider-Adapter.md) | accepted |
| [SIP-0112-Project-Lifecycle-Management](../../design/sips/SIP-0112-Project-Lifecycle-Management.md) | accepted |
| [SIP-0113-Outcome-Evaluation](../../design/sips/SIP-0113-Outcome-Evaluation.md) | accepted |
| [SIP-0115-Project-Goals-Backlog](../../design/sips/SIP-0115-Project-Goals-Backlog.md) | accepted |
| [SIP-0117-Game-Development-Platform](../../design/sips/SIP-0117-Game-Development-Platform.md) | accepted |
| [SIP-0118-Game-Development-Capability](../../design/sips/SIP-0118-Game-Development-Capability.md) | accepted |
| [SIP-Agent-Comms-Delivery-Guarantees](../../design/sips/SIP-Agent-Comms-Delivery-Guarantees.md) | proposed |

## Cycle evidence

### `cyc_6714a9b3e405`

**Verdict:** `accepted` · **Runs:** 2 · **Role:** shakeout — non-counting: the deploy's shakeout, read for seam findings

| | Checks |
|---|---|
| Verified | acceptance:additive_containment, acceptance:assertion_kinds_match, acceptance:client_mock_surface, acceptance:command_exit_zero, acceptance:contract_assertions_match, acceptance:declared_imports, acceptance:dom_anchor_queries, acceptance:endpoint_defined, acceptance:fill_slot_signature, acceptance:frontend_compiles, acceptance:function_defined, acceptance:harness_boundary, acceptance:import_present, acceptance:module_imports, acceptance:regex_match, acceptance:undefined_names, acceptance:unterminated_source, acceptance_criteria_prose, expected_artifacts, frontend_build, no_self_mocking_tests, no_stub_fallback_tests, non_stub_files, required_files, tests_pass, vc-probe-runs, vc-probe-runs-join, vc-probe-runs-join-duplicate, vc-probe-runs-leave, vc-probe-runs-rejects-blank |
| Failed | — |
| Required unmet | — |
| Never executed | — |

### `cyc_a52a58ed17aa`

**Verdict:** `accepted` · **Runs:** 2 · **Role:** shakeout — non-counting: the deploy's shakeout, read for seam findings

| | Checks |
|---|---|
| Verified | acceptance:additive_containment, acceptance:assertion_kinds_match, acceptance:client_mock_surface, acceptance:declared_imports, acceptance:dom_anchor_queries, acceptance:frontend_compiles, acceptance:undefined_names, acceptance:unterminated_source, acceptance_criteria_prose, expected_artifacts, frontend_build, no_self_mocking_tests, no_stub_fallback_tests, non_stub_files, required_files, tests_pass, vc-probe-api-runs, vc-probe-api-runs-participants, vc-probe-api-runs-participants-duplicate, vc-probe-api-runs-rejects-blank |
| Failed | — |
| Required unmet | — |
| Never executed | — |

## Screenshots

Of cycle `cyc_6714a9b3e405` (shakeout) — the FastAPI + React regression shakeout on the deploy built from the v2.9.1 tag, accepted 21 of 21 on its first pass; 2.9.1's fixes are to the Roblox line's correction rule and its Studio worker, which no web cycle reaches, so the picture is this cycle's Prefect timeline, read for the regression pair.

![prefect flow run fastapi react shakeout on the tag accepted 21 of 21 first pass](assets/prefect-flow-run-fastapi-react-shakeout-on-the-tag-accepted-21-of-21-first-pass.png)
*prefect flow run fastapi react shakeout on the tag accepted 21 of 21 first pass*
