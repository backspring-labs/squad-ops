# 2.11 inherited pages: the live two-Campaign demonstration, pre-registration

**Status: REGISTERED 2026-12-13 by the commit that fills §8,** before the first Campaign is created. Prepared
2026-12-12 (#3607). It answers #3605: the owner's outside review of PR #3591 (SIP-0109 §24fa, #2997) requires, for
2.11's certification, "a live two-Campaign demonstration showing inherited page awareness, rejection of a reused
anchor, and successful acceptance of a valid subsequent increment".

**Who runs it and who rules.** The Spark lane runs it and rules on its proposals. The owner's word, 2026-12-12, on
being asked for the rulings: the lane could have chosen that itself. Every ruling's row in the control log names the
lane's identity (`squadops-supervisor`), and the record lists each with its reason.

## 1. What it reads

Whether §24fa holds on the deploy, on the path a Campaign takes, with the production squad:

1. a Campaign started after another Campaign's page was merged into the product is told of that page;
2. a proposal that adds a page naming one of that page's ids is returned;
3. an increment that respects it is built, accepted and promoted.

It reads the machinery. It is not a measurement of how often a proposer reuses an anchor, and one demonstration says
nothing about a rate.

## 2. The fixture

- **The Project** is a demonstration copy, `prj-shelfnote-pages-2-11`: the private repository
  `z_shelfnote-pages-2-11`, holding `z_shelfnote` at its integrated commit, registered as its own Project,
  validated, configured and baselined as any registered product is. The name follows the owner's word of
  2026-12-13 (the products' `z_` pattern, as a derivative of the product's name) and the 2.10 copies' precedent. `z_shelfnote` is the one Project on the Spark's deploy whose start serves a frontend.
- **Why a copy.** The product's goal set rules its frontend and pages out of scope, and that is the product owner's
  direction. The demonstration needs an increment that adds a page, and a merge of it. Neither belongs in the
  product.
- **Its goal set** is written by the Spark lane for the copy: outcomes only, each with a page as its surface, the
  frontend in scope. It holds one backlog item per Campaign in §3. Its text stays in the deploy. This document and
  the record carry its revision and digest.
- **No page is judged before the demonstration.** The copy has no blueprint, so no approved manifest, and its
  derived profile names no client route. The first page acceptance reads on it is the one Campaign 1 adds.
- **No promotion on the deploy records an added page.** Read on 2026-12-12: 336 promotion rows in the control
  log, 58 with an `accepted_pages` record, none of them holding a page. An added page's route was held by its
  anchor once before, in a 2.5 demonstration's increment and its repair (#2780), before the inventory existed. So
  Campaign 1 is the first live run that has to end with an added page in a promotion's record.

## 3. The Campaigns

All three are on the copy, with the production squad and the proposal profile's defaults but where said. The
review's two Campaigns are 1 and 3. Campaign 2 is the diagnostic that the rejection leg needs.

| Campaign | Role | What it does |
|---|---|---|
| 1 | counted | The goal set's first item. Its increment adds a page, is accepted and promoted. It is closed, contributed, and its review request is merged into the copy's main by the Spark lane. The Project is then synced, validated, configured and baselined at the merge. |
| 2 | diagnostic | Created after the merge. Its proposal profile is `campaign-increment-source-reused-anchor`, which declares the fault `proposal_reuses_inherited_anchor` (#3606). It is aborted once its first proposal is submitted. Not counted, by construction. |
| 3 | counted | Created after Campaign 2 ends, on the goal set's second item. Its increment is accepted and promoted. |

Campaign 2 is a diagnostic because no roll is likely to produce the shape: a live proposer may never reuse an
anchor, and neither lane writes a hint that makes it (the rule #1251 produced). The fault changes one line of the
proposal's first answer, in the strategy agent's own container, and the rails, the revision and the submission run
as they would on a real defect.

## 4. The readings

| Leg | Passes when | Read from |
|---|---|---|
| 1. Awareness | Campaign 3's first proposal cycle is launched with Campaign 1's page in `inherited_pages`, and the request the proposer was sent carries the section "Pages other Campaigns added to this product" with that page | The cycle's resolved `campaign_proposal` block, and the task's first prompt in the observability store |
| 2. Rejection | In Campaign 2's proposal task the fault is logged as applied, the task's second prompt carries `anchor_not_unique` naming Campaign 1's page, and the proposal run completes | The strategy agent's log line, the task's second prompt, and the driver's seam readout for the fault |
| 3. Acceptance | Campaign 3's increment is promoted, and its promotion's `accepted_pages` is read: a page it adds carries no id of Campaign 1's page, or its change is to that page under that page's own anchor | The promotion row |

Also read, and reported whatever they say:
- **Which backlog item Campaigns 2 and 3 propose.** Predicted: the second. Each Campaign derives the backlog from its
  own log, and an item another Campaign had accepted, verified on this one's calibration tree, reads `accepted
  (carried)` and is not built (SIP-0115 §10b). A Campaign that proposes the first item again is a finding.
- Campaign 2's and Campaign 3's `inherited_pages_unrecorded`. Zero is expected: the copy has no promotion from
  before the inventory. So the incomplete-list notice is not shown here (§7).
- Whether Campaign 3's own first answer reused an inherited id and was returned. If it was, that round is leg 2's
  evidence from a real proposer, and it is reported beside the diagnostic's.
- Skips, by reason, beside failures, in every readout.

## 5. The shakeout and its exit rule

Campaign 1 is the first live run that has to end with an added page in a promotion's record (§2), so it may find
seam defects that are not §24fa's. Each attempt at Campaign 1 that ends without an accepted page is a shakeout round: its finding is filed,
fixed or named, and the next attempt runs on a deploy that carries the fix.

- **Exit rule:** one attempt at Campaign 1 that ends with its page accepted and promoted, with no new seam finding
  in that attempt.
- **Budget:** four rounds. If the fourth ends without the exit rule met, the demonstration stops, the record says so,
  and #3605 stays open with the findings.
- The record reports how many rounds it took.

## 6. What is recorded

- Each Campaign's id, role, outcome, cycles and rulings, with each ruling's reason.
- The three legs' readings, with the ids and digests they were read from.
- The deploy's id and commit for every Campaign, and every redeploy between them.
- Counts, ids and digests only for anything of the product's: no file path, route, test id or goal text.
- The line's records are attached to the release with the rest (release cut step 7).

## 7. What it doesn't cover

- **The incomplete-list notice** (`inherited_pages_unrecorded` above zero): the copy has no promotion from before
  the inventory. It is covered by the handler's tests only.
- **A rebase between a proposal's intent and its launch**, and **a failed read of the clone:** covered by the tests
  that enter at the launch service's drain, not here.
- **Three or more Campaigns' pages, and a later Campaign's record replacing an earlier one's.**
- **Any rate.** One accepted increment after one inherited page is one observation.
- **A proposer reusing an anchor unprompted,** unless Campaign 3 happens to.

## 8. Filled at launch

Filled 2026-12-13. Nothing of the demonstration had run when this was written.

| Item | Value |
|---|---|
| The copy's repository | `backspring-labs/z_shelfnote-pages-2-11`, private, created 2026-12-13 by the Spark lane on the owner's instruction of that day, pushed at `aa7fe4595d80` (the product's integrated commit) |
| The Project | `prj-shelfnote-pages-2-11`, READY, `review_request`, contribution delegated, as the product's own Project is registered |
| Baseline commit and Development Configuration | `aa7fe4595d80`, revision 1: the product's revision 14 in every field but the Project's id. Inherited baseline: 3 checks (boots, backend tests, frontend tests), each PASS `inherited`; the derived profile names no gap |
| The goal set | revision 1, 2 backlog items, 2 expected results, each with a page as its surface; request hash `de21940a2783adce` |
| The squad | `full-38-tf` version 1, `qwen3.8-27b-tf-nvfp4`, served by the deploy's TensorFold container |
| The deploy | `dep_13ea509541d7` at `49f3d962`, 363 loaded checks pass, `3605-the-proposal-fault-reuses-an-inherited-anchor` and `3605-the-diagnostic-profile-declares-the-fault` among them. Main has moved by documents only since (#3607, #3608 and this registration) |
| Campaign 1's definition | `2-11-0-inherited-pages-first-campaign.yaml`, sha256 `ccb39dcfe0d5a01d` |
| Campaign 2's definition | `2-11-0-inherited-pages-reused-anchor-diagnostic-campaign.yaml`, sha256 `c41f75b4ca364dba` |
| Campaign 3's definition | `2-11-0-inherited-pages-later-campaign.yaml`, sha256 `03806c1154ea4b58` |

**The definitions' bounds.** Each Campaign: one accepted increment as its target, attended, `plan_gate: tier`, one
repair and one retry per increment, a two-hour ruling bound and a four-hour limit. Campaigns 1 and 3 may run six
cycles, Campaign 2 two. Their allowed scope is the product's backend, frontend and tests.

## 9. Amendments

### Amendment 1, 2026-12-13, before Campaign 3 is created

Made by the Spark lane, which runs and rules this demonstration (the owner's word of 2026-12-12). Campaigns 1 and 2
had ended; Campaign 3 had not been created.

**What changed.**
- **The goal set is at revision 2** (request hash `9a2cff1e67195b21`): the first backlog item is removed as
  delivered. Campaign 1 accepted it and its work is merged in the copy.
- **Campaign 3's definition names revision 2.** Its file is otherwise as registered; its sha256 is now `bd94614c6080d5d7`.
- **The prediction in §4 is withdrawn** (that Campaigns 2 and 3 read the first item as `accepted (carried)` and
  propose the second).
- **Leg 2's registered reading was not met as written, and the record reports what was read instead.**

**The evidence.**
- **The prediction was wrong, and the mistake was the lane's.** SIP-0115's ledger lists `accepted (carried)` as
  unplaced and not built. A Campaign reads its backlog from the top, so under revision 1 a later Campaign proposes
  the delivered item again. Campaign 2 did: its submitted proposal names the first item, and its backlog view reads
  that item `proposed`. Removing a delivered item is the operator's step, as the product's own goal set shows.
- **Leg 2.** In Campaign 2's proposal task the proposer's own first answer added a page and named the anchor of
  Campaign 1's page. The rails returned it as `anchor_not_unique`, naming both pages. The declared fault had nothing
  to change and logged that it did not bite. The second answer was returned for another rule
  (`unplaceable_criterion`), and the third was taken and submitted. So the rejection is shown on a reuse no fault
  made. The fault's own bite is not shown live, and the record says so.

**What it doesn't change.** The legs, the exit rule, the squad, the deploy and Campaign 3's bounds. Campaign 2's
definition and its role are as registered; it was aborted after its proposal was submitted, unruled.
