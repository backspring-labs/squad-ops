# 2.11 inherited pages: the live demonstration, record

**Run 2026-12-13 by the Spark lane, which also ruled on its proposals** (the owner's word of 2026-12-12). It answers
#3605: the owner's outside review of PR #3591 (SIP-0109 §24fa) requires, for 2.11's certification, "a live
two-Campaign demonstration showing inherited page awareness, rejection of a reused anchor, and successful acceptance
of a valid subsequent increment". The pre-registration is
`2-11-0-inherited-pages-demonstration-preregistration.md`, registered at `fc52cbf3` and amended once at `43094a26`,
before the third Campaign was created (#3609).

Everything of the product's is given as counts, ids, times and digests. Times are ET.

## 1. The result

| Leg | Reading | Shown |
|---|---|---|
| 1. Awareness | A Campaign started after another Campaign's page was merged is told of that page | **Yes**, at launch and in the request, on Campaigns 2 and 3 |
| 2. Rejection | A proposal adding a page that names an id of that page is returned | **Yes, on a reuse the proposer made itself.** Not as registered: the declared fault did not bite |
| 3. Acceptance | An increment that respects the page is built, accepted and promoted | **Yes**, on Campaign 3 |

The shakeout's exit rule was met in round 1 of the 4 budgeted.

## 2. The fixture

- **The copy:** the private repository `z_shelfnote-pages-2-11`, Project `prj-shelfnote-pages-2-11`, registered and
  baselined as section 8 of the pre-registration records.
- **The deploy:** `dep_13ea509541d7` at `49f3d962` for all three Campaigns. No redeploy between them.
- **The squad:** `full-38-tf` version 1.
- **The goal set:** revision 1 for Campaigns 1 and 2, revision 2 for Campaign 3 (amendment 1).

## 3. The Campaigns

| Campaign | Role | Started | Ended | Outcome |
|---|---|---|---|---|
| `cmp_0f9ff9debd80` | counted | 10:24:12 | 10:44:54 | success: 1 increment accepted and promoted at `7321d1c83154` |
| `cmp_35eb16ba52a3` | diagnostic, not counted | 10:47:38 | 10:50:01 | aborted as registered, after its proposal was submitted; unruled |
| `cmp_c29b60e37efd` | counted | 10:51:27 | 11:12:01 | success: 1 increment accepted and promoted at `8fbf14c31c4c` |

### Campaign 1

- **Cycle `cyc_14a44c7af1a5`:** proposal run 10:24:12 to 10:25:26, framing 10:26:36 to 10:37:36, implementation
  10:37:36 to 10:44:53. The plan gate's tier passed the plan without a ruling.
- **Verdict accepted:** 12 checks verified, 0 failed, 0 waived, 0 inert. **4 checks did not execute,** none required:
  3 for an evaluator gap on the stack or its tooling, 1 for an unknown stack. The copy has no blueprint.
- **The promotion (control log row 9) records 1 added page,** with its route, anchor and 1 test id, and 2 frozen
  criteria. It is the first promotion on the deploy to record a page: of the 336 before it, none did.
- **Contribution:** the copy's review request 1, 7 files, 245 lines added, none removed; merged by the Spark lane at
  `476c0b0869ba`. The Project was synced (the contribution read `integrated`), validated READY at that commit,
  configured (revision 2) and baselined: 3 checks, each PASS `inherited`.

### Campaign 2, the diagnostic

- **Cycle `cyc_c7c7d7a8140e`,** calibrated on the tree at `476c0b0869ba`, proposal profile
  `campaign-increment-source-reused-anchor`.
- **Its launch block names 1 inherited page,** `inherited_pages_unrecorded` 0, and the cycle's applied defaults
  declare the fault.
- **Its proposal task took 3 answers:**
  1. The proposer's own first answer added a page and named the anchor of Campaign 1's page. The fault logged
     `DID NOT BITE`: there was nothing for it to change. The rails returned the answer as `anchor_not_unique`, naming
     both pages.
  2. The second answer was returned as `unplaceable_criterion`: one criterion's paths fell under two runners.
  3. The third was taken and submitted at 10:49:20 (`prop_ca7c44b60349`).
- **It proposed the first backlog item again,** which Campaign 1 had delivered. That is the wrong prediction
  amendment 1 withdraws (§6).

### Campaign 3

- **Cycle `cyc_0d4229282cfc`,** calibrated on the tree at `476c0b0869ba`, proposal profile
  `campaign-increment-source`, no fault declared. Proposal run 10:51:27 to 10:52:37, framing 10:53:31 to 11:04:32,
  implementation 11:04:32 to 11:12:01. The plan gate's tier passed the plan without a ruling.
- **Its launch block names 1 inherited page,** `inherited_pages_unrecorded` 0. It read goal-set revision 2 and
  proposed the second backlog item.
- **Its proposal task took 2 answers.** The first was returned for 2 rules of form (`empty_prd_delta`,
  `unknown_surface`); the second was taken and submitted at 10:52:37 (`prop_a3c8fcb1908d`).
- **Verdict accepted:** 13 checks verified, 0 failed, 0 waived, 0 inert. **3 checks did not execute,** none required:
  2 for an evaluator gap on the stack, 1 for an unknown stack.
- **Its contribution was not opened.** The copy is archived once this record is merged, so nothing is merged into
  it after Campaign 1's work.

## 4. The rulings

Each was made as `squadops-supervisor` (control log actor role `campaign-supervisor`). Each note stands alone on its
row.

| Campaign | Proposal | Ruling | Why |
|---|---|---|---|
| 1 | `prop_a4e6e415fba7` | approved, 10:26:34 | It is the first backlog item as written: one page of its own, one criterion on the endpoint and one on the page. Its 6 footprint paths are in scope: 3 exist in the baseline tree, 3 are new and collide with nothing. The page's route and anchor were unused |
| 2 | `prop_ca7c44b60349` | not ruled | The diagnostic ends at its submitted proposal, as registered |
| 3 | `prop_a3c8fcb1908d` | approved, 10:53:29 | It is the second backlog item as written: one page of its own, one criterion on each surface. Its 7 footprint paths are in scope: 4 exist in the merged tree, 3 are new and collide with nothing. The page's route and anchor were unused, and it names no id of the inherited page |

No condition was attached to either approval, and neither proposal was returned.

## 5. The readings, by leg

**Leg 1, awareness.**
- Campaign 3's proposal cycle `cyc_0d4229282cfc` was launched with 1 page in `inherited_pages` and
  `inherited_pages_unrecorded` 0. Campaign 2's was too.
- The request stored for Campaign 3's proposal task carries the section "Pages other Campaigns added to this product"
  and lists that page (prompt digest `070bc3ac26e6ec9f`). Campaign 2's does too. Campaign 1's, with no other
  Campaign's page to inherit, carries no such section.

**Leg 2, rejection.**
- Registered reading: the fault logged as applied, the second prompt carrying `anchor_not_unique`, the proposal run
  completing. **The first part is not met:** the fault logged that it did not bite.
- What was read: a proposer that had been sent the section, and told each listed id was taken, named one of them for
  a page it added. The rails returned it, naming the page that carries the id and the page the change adds. The
  proposer's revision no longer named it. Source: the strategy agent's log for the task, 4 lines.
- So the notice did not prevent the reuse, and the rail did.
- **The fault's own bite has not been shown live.** Its unit and handler tests are its evidence (#3606).

**Leg 3, acceptance.**

- Campaign 3's increment was promoted at `8fbf14c31c4c`, on the parent `476c0b0869ba` that holds Campaign 1's page
  (control log row 9).
- Its promotion records 1 added page and 2 frozen criteria. That page is not the inherited page's route, and its
  anchor and its 1 test id are not among the inherited page's ids.
- The proposal it was built from named no inherited id, and the ruling's note says so.

**Also read, as registered.**
- `inherited_pages_unrecorded` was 0 on Campaigns 2 and 3, as expected.
- Campaign 3's own first answer did not reuse an inherited id. It was returned for 2 other rules (`empty_prd_delta`,
  `unknown_surface`), and its second answer was taken.
- Which backlog item the later Campaigns proposed: §6.

## 6. What was wrong, and the amendment

- **The pre-registration predicted** that Campaigns 2 and 3 would read the delivered first item as `accepted
  (carried)` and propose the second. **That was the lane's misreading.** SIP-0115's ledger lists that status as
  unplaced and not built, so a Campaign reads its backlog from the top.
- **Campaign 2 proposed the delivered item again** under revision 1.
- **Amendment 1,** before Campaign 3 was created: the goal set's revision 2 removes the delivered item, and Campaign
  3's definition names revision 2. Removing a delivered item is the operator's step.
- **What it says about the product:** until `accepted (carried)` is built, a second Campaign on a goal set nobody
  revised will propose delivered work again. Here the proposer had the merged tree and the inherited page in front
  of it and still proposed the item. #3613 carries that evidence for the next plan, and
  the Campaign runbook now names the operator's step.

## 7. The shakeout

- **Rounds used: 1 of 4.** Campaign 1's first attempt ended with its page accepted, promoted and recorded.
- **Seam findings in that attempt: none.** No error in the runtime's log for the Campaign.

## 8. Where the evidence is

- The control log, the cycles, the promotions and the stored requests are in the deploy's database, under the ids
  above.
- Each Campaign's container logs are archived per cycle (`campaign_log_archive.py`). They were archived after the
  Campaigns closed and before any rebuild, not beside each Campaign as the runbook asks: 7 containers each.
- The change requests, the squad's reviews and the strategy agent's log for the two later proposal tasks are held
  privately on the Spark. They name the copy's files and pages.

## 9. What it doesn't cover

- **The fault's live bite** (§5, leg 2).
- **The incomplete-list notice:** `inherited_pages_unrecorded` was 0 throughout.
- **A rebase between a proposal's intent and its launch, and a failed read of the clone:** covered by the tests that
  enter at the launch service's drain.
- **Three or more Campaigns' pages, and a later record replacing an earlier one's.**
- **Any rate.** One reuse in two later proposals is two observations.
- **The deploy carries no change merged after `49f3d962`.** Main moved by documents only during the demonstration.
