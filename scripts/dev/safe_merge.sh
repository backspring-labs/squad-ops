#!/usr/bin/env bash
# Merge a pull request only when the merge can't hurt the other lane's work.
#
# Two lanes merge to main, and main's CI group cancels a run in progress when a newer commit
# lands. So a merge made on a reading of main taken a moment earlier cancels the other lane's
# run (2026-10-23 and 2026-10-24), and a PR whose own CI run is still queued shows no failing
# check yet (2026-11-04). This check reads all of it in the command that merges:
#
#   1. the PR is open, isn't a draft, and its head is the full sha given;
#   2. the head's own `CI` run has completed with success, and no check on the PR is pending
#      or failed. A head can have two runs, when it is pushed and its base changed at once: CI's
#      group cancels one of them, and the other one counts (#3852);
#   3. main's newest `CI` run is on main's current tip, and has completed with success;
#   4. it holds the merge lock, and 3 still holds under it;
#   5. then: gh pr merge --squash --delete-branch --match-head-commit <sha>.
#
# After the merge it removes the branch's worktree here, or says why it stays (#3881:
# worktree_hygiene.py --retire). gh can't delete a branch that a worktree holds, so each merge
# left both: 94 by 2026-12-27. Run this from another folder than that worktree. A shell whose
# working directory is in it counts as using it.
#
# The lock is the branch `safe-merge-lock`, created at main's tip through the API. GitHub creates
# a ref atomically and refuses one that exists, so of two waiters released by the same run on
# main, one merges and the other waits for the run that merge starts. Without it both merged
# within seconds of each other, and the second cancelled the first's run (found 2026-11-26).
# No workflow runs on a push to that branch. It is held only for the last reading of main and the
# merge, and released on any exit. A lock left behind by a process that was killed:
#   - whose commit is no longer main's tip is cleared by the next waiter: its holder merged;
#   - at main's tip is never cleared by a waiter, which can't tell it from a merge in flight. The
#     waiter refuses at its deadline, naming it. A lane clears it with --clear-lock once the other
#     lane confirms it has no merge out.
#
# Usage:
#   scripts/dev/safe_merge.sh <pr-number> <full-head-sha> [--wait] [--fixes-red-main] [--dry-run]
#   scripts/dev/safe_merge.sh --clear-lock
#
#   --wait            poll until 2 and 3 settle: every SAFE_MERGE_POLL_SECONDS (default 30),
#                     for up to SAFE_MERGE_WAIT_SECONDS (default 3600). A failure still refuses
#                     at once. A reading that couldn't be taken (main's fetch, a CI run's, the
#                     checks' or the PR's API call) is taken again at the next poll. Only the PR's
#                     first one refuses: its number may be wrong. Behind a queue longer
#                     than an hour of main's CI, set SAFE_MERGE_WAIT_SECONDS: at the deadline a
#                     waiter refuses and exits, and nothing re-arms it.
#   --fixes-red-main  this PR is the fix for main's red. Main's newest CI run may have failed.
#                     It must still be on main's tip and completed (the 2.9 plan's D11).
#   --dry-run         run every check, and print the merge command without running it.
#   --clear-lock      delete the merge lock, and do nothing else.
#
# Exit: 0 merged (or would merge); 1 refused, with the reason on stderr; 2 usage.
#
# After a merge, read every job of main's run on the merge commit (CLAUDE.md, Required checks).
# bash 3.2 and the flags BSD and GNU share (CLAUDE.md, Structure; #2402).
set -euo pipefail

# The header above, to its last line.
usage() {
    awk 'NR > 1 { if (!/^#/) exit; sub(/^# ?/, ""); print }' "$0" >&2
    exit 2
}

pr=""
sha=""
wait_mode=0
fixes_red=0
dry_run=0
clear_lock=0
LOCK="heads/safe-merge-lock"
while [ $# -gt 0 ]; do
    case "$1" in
        --wait) wait_mode=1 ;;
        --fixes-red-main) fixes_red=1 ;;
        --dry-run) dry_run=1 ;;
        --clear-lock) clear_lock=1 ;;
        -h | --help) usage ;;
        -*)
            echo "safe_merge: unknown option '$1'" >&2
            exit 2
            ;;
        *)
            if [ -z "$pr" ]; then
                pr="$1"
            elif [ -z "$sha" ]; then
                sha="$1"
            else
                echo "safe_merge: too many arguments" >&2
                exit 2
            fi
            ;;
    esac
    shift
done
if [ "$clear_lock" -eq 1 ]; then
    if [ -n "$pr" ] || [ "$wait_mode" -eq 1 ] || [ "$fixes_red" -eq 1 ] || [ "$dry_run" -eq 1 ]; then
        echo "safe_merge: --clear-lock is given alone" >&2
        exit 2
    fi
    if ! left=$(gh api "repos/{owner}/{repo}/git/ref/$LOCK" --jq '.object.sha' 2>/dev/null); then
        echo "safe_merge: there is no merge lock to clear"
        exit 0
    fi
    if ! gh api -X DELETE "repos/{owner}/{repo}/git/refs/$LOCK" >/dev/null 2>&1; then
        echo "safe_merge: the merge lock at $left couldn't be deleted" >&2
        exit 1
    fi
    echo "safe_merge: cleared the merge lock left at $left"
    exit 0
fi
if [ -z "$pr" ] || [ -z "$sha" ]; then
    usage
fi
case "$pr" in
    *[!0-9]*)
        echo "safe_merge: the PR number is digits, and got '$pr'" >&2
        exit 2
        ;;
esac
if ! grep -Eq '^[0-9a-f]{40}$' <<<"$sha"; then
    echo "safe_merge: give the head's full 40-character sha, and got '$sha'. A short one matches no CI run." >&2
    exit 2
fi

# What a check returns: 0 it holds; 1 it fails, and waiting won't change that; 3 not yet.
REASON=""
NOTE=""

field() {
    printf '%s' "$1" | cut -f"$2"
}

PR_READ=0

check_pr() {
    local view state draft head
    if ! view=$(gh pr view "$pr" --json state,isDraft,headRefOid \
        --jq '[.state, (.isDraft | tostring), .headRefOid] | @tsv'); then
        REASON="PR #$pr couldn't be read"
        # Once it has been read the PR is there, and this is a call that failed.
        if [ "$PR_READ" -eq 1 ]; then
            return 4
        fi
        return 1
    fi
    PR_READ=1
    state=$(field "$view" 1)
    draft=$(field "$view" 2)
    head=$(field "$view" 3)
    if [ "$state" != "OPEN" ]; then
        REASON="PR #$pr is $state"
        return 1
    fi
    if [ "$draft" != "false" ]; then
        REASON="PR #$pr is a draft"
        return 1
    fi
    if [ "$head" != "$sha" ]; then
        REASON="PR #$pr's head is $head, and you gave $sha: it moved after you read it"
        return 1
    fi
    return 0
}

check_head() {
    local run status conclusion checks pending failed
    if ! run=$(gh run list --workflow CI --commit "$sha" --limit 20 --json status,conclusion \
        --jq '([.[] | select(.conclusion != "cancelled")][0] // .[0])
              | [(.status // "none"), (.conclusion // "")] | @tsv'); then
        REASON="the head's CI run couldn't be read"
        return 4
    fi
    status=$(field "$run" 1)
    conclusion=$(field "$run" 2)
    if [ "$status" != "completed" ]; then
        REASON="the head's CI run is '$status', so the PR isn't proved yet"
        return 3
    fi
    if [ "$conclusion" != "success" ]; then
        REASON="the head's CI run concluded '$conclusion'"
        return 1
    fi
    # Every other check on the PR: a check run has a status and a conclusion, a commit status a state.
    # A cancelled run's checks stay on the head. CI's are passed over: its run was read above, and a
    # matrix job that never started has a name there that the other run doesn't have. Another
    # workflow's are passed over when the same check wasn't cancelled in its other run.
    if ! checks=$(gh pr view "$pr" --json statusCheckRollup --jq '
        [.statusCheckRollup[] | select(.conclusion != "CANCELLED") | [.workflowName, .name]] as $ran
        | .statusCheckRollup |= map(select(
            .conclusion != "CANCELLED"
            or (.workflowName != "CI" and ([.workflowName, .name] | IN($ran[]) | not))))
        | [
          ([.statusCheckRollup[]
            | select(((.status // "COMPLETED") != "COMPLETED")
                     or ((.state // "SUCCESS") | test("^(PENDING|EXPECTED)$")))]
           | length | tostring),
          ([.statusCheckRollup[]
            | select(((.conclusion // "") | test("^(FAILURE|CANCELLED|TIMED_OUT|ACTION_REQUIRED|STARTUP_FAILURE)$"))
                     or ((.state // "") | test("^(FAILURE|ERROR)$")))
            | (.name // .context // "a check")]
           | join(", "))
        ] | @tsv'); then
        REASON="PR #$pr's checks couldn't be read"
        return 4
    fi
    pending=$(field "$checks" 1)
    failed=$(field "$checks" 2)
    if [ -n "$failed" ]; then
        REASON="PR #$pr has failed checks: $failed"
        return 1
    fi
    if [ "$pending" != "0" ]; then
        REASON="PR #$pr has $pending check(s) still running"
        return 3
    fi
    return 0
}

MAIN_TIP=""

check_main() {
    local tip run run_sha status conclusion
    if ! git fetch -q origin main; then
        REASON="origin/main couldn't be fetched"
        return 4
    fi
    tip=$(git rev-parse origin/main)
    MAIN_TIP="$tip"
    if ! run=$(gh run list --branch main --workflow CI --limit 1 --json headSha,status,conclusion \
        --jq '.[0] | [(.headSha // "none"), (.status // "none"), (.conclusion // "")] | @tsv'); then
        REASON="main's CI run couldn't be read"
        return 4
    fi
    run_sha=$(field "$run" 1)
    status=$(field "$run" 2)
    conclusion=$(field "$run" 3)
    if [ "$run_sha" != "$tip" ]; then
        REASON="main's newest CI run is on $run_sha and main's tip is $tip: the tip's run hasn't started"
        return 3
    fi
    if [ "$status" != "completed" ]; then
        REASON="main's CI run on its tip is '$status': a merge now would cancel it"
        return 3
    fi
    if [ "$conclusion" != "success" ]; then
        if [ "$fixes_red" -eq 1 ]; then
            NOTE="main's CI on $tip concluded '$conclusion', and this merge is given as its fix (--fixes-red-main)"
            return 0
        fi
        REASON="main's CI on its tip concluded '$conclusion'. Fix main first, or pass --fixes-red-main when this PR is the fix"
        return 1
    fi
    return 0
}

check_all() {
    local rc=0
    check_pr || rc=$?
    if [ "$rc" -ne 0 ]; then
        return "$rc"
    fi
    check_head || rc=$?
    if [ "$rc" -ne 0 ]; then
        return "$rc"
    fi
    check_main || rc=$?
    return "$rc"
}

HOLDS_LOCK=0

lock_commit() {
    gh api "repos/{owner}/{repo}/git/ref/$LOCK" --jq '.object.sha' 2>/dev/null
}

release_lock() {
    if [ "$HOLDS_LOCK" -eq 1 ]; then
        HOLDS_LOCK=0
        if ! gh api -X DELETE "repos/{owner}/{repo}/git/refs/$LOCK" >/dev/null 2>&1; then
            # Gone already is fine: a waiter cleared it once main's tip had moved past it.
            if left=$(lock_commit); then
                echo "safe_merge: the merge lock at $left couldn't be deleted. Clear it with --clear-lock" >&2
            fi
        fi
    fi
}
trap release_lock EXIT

# Take the lock at main's tip. 0 held; 3 another merge holds it, and waiting may change that.
take_lock() {
    local held refused
    if refused=$(gh api -X POST "repos/{owner}/{repo}/git/refs" -f "ref=refs/$LOCK" \
        -f "sha=$MAIN_TIP" 2>&1 >/dev/null); then
        HOLDS_LOCK=1
        return 0
    fi
    if ! held=$(lock_commit); then
        # No lock is out, so it wasn't another merge that refused this one. Either its holder
        # finished between the two calls, or GitHub refused the creation for a reason of its
        # own (a 403, the network). The creation's own words say which.
        REASON="the merge lock couldn't be taken, and no lock is out: $refused"
        return 3
    fi
    if [ "$held" != "$MAIN_TIP" ]; then
        # Its holder merged, since main's tip moved past it, and didn't delete it.
        echo "safe_merge: clearing a merge lock left at $held, which main has moved past" >&2
        gh api -X DELETE "repos/{owner}/{repo}/git/refs/$LOCK" >/dev/null 2>&1 || true
        REASON="a merge lock left behind was cleared"
        return 3
    fi
    REASON="another merge holds the lock: the branch safe-merge-lock is at main's tip, $held. If neither lane has a merge out, a stopped one left it: clear it with --clear-lock"
    return 3
}

deadline=$(($(date +%s) + ${SAFE_MERGE_WAIT_SECONDS:-3600}))
while :; do
    rc=0
    check_all || rc=$?
    if [ "$rc" -eq 0 ] && [ "$dry_run" -eq 0 ]; then
        # The checks hold. Take the lock, and read main again under it: another waiter may have
        # merged between that reading and this one.
        take_lock || rc=$?
        if [ "$rc" -eq 0 ]; then
            check_main || rc=$?
            if [ "$rc" -ne 0 ]; then
                release_lock
            fi
        fi
    fi
    if [ "$rc" -eq 0 ]; then
        break
    fi
    # 3 is a state that hasn't settled, and 4 a reading that couldn't be taken (a fetch or an API
    # call that failed). A waiter takes both again: on 2026-12-10 one of eleven waiters in one
    # checkout exited on a single failed fetch of main, an hour into its queue.
    if { [ "$rc" -eq 3 ] || [ "$rc" -eq 4 ]; } && [ "$wait_mode" -eq 1 ] \
        && [ "$(date +%s)" -lt "$deadline" ]; then
        sleep "${SAFE_MERGE_POLL_SECONDS:-30}"
        continue
    fi
    echo "safe_merge: refused: $REASON" >&2
    exit 1
done

if [ -n "$NOTE" ]; then
    echo "safe_merge: $NOTE" >&2
fi
if [ "$dry_run" -eq 1 ]; then
    echo "safe_merge: every check holds. Would run: gh pr merge $pr --squash --delete-branch --match-head-commit $sha"
    exit 0
fi

# gh also tries to delete the local branch, and reports a failure when another worktree holds it.
# The merge itself is what counts, so read the PR's state afterwards.
merge_rc=0
gh pr merge "$pr" --squash --delete-branch --match-head-commit "$sha" || merge_rc=$?
release_lock
if ! merged=$(gh pr view "$pr" --json state,mergeCommit \
    --jq '[.state, (.mergeCommit.oid // "")] | @tsv'); then
    echo "safe_merge: the merge was asked for (gh exit $merge_rc), and PR #$pr's state couldn't be read after it" >&2
    exit 1
fi
if [ "$(field "$merged" 1)" != "MERGED" ]; then
    echo "safe_merge: refused by GitHub: PR #$pr is $(field "$merged" 1) after the merge was asked for (gh exit $merge_rc)" >&2
    exit 1
fi
echo "safe_merge: merged PR #$pr as $(field "$merged" 2). Read every job of main's run on that commit."

# Whatever happens from here on, the merge is made, so the exit is 0.
if ! branch=$(gh pr view "$pr" --json headRefName --jq .headRefName) \
    || ! common=$(git rev-parse --path-format=absolute --git-common-dir); then
    echo "safe_merge: PR #$pr's worktree wasn't looked for: its branch or this repository couldn't be read" >&2
    exit 0
fi
hygiene="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/worktree_hygiene.py"
main="$(dirname "$common")"
python="$main/.venv/bin/python"
[ -x "$python" ] || python=python3
# This file may lie in the worktree that goes, and bash keeps it open to its end: exec lets go of it.
cd "$main"
exec sh -c '"$@" || echo "safe_merge: the merge is made, and the worktree of its branch stays" >&2; exit 0' \
    sh "$python" "$hygiene" --retire "$branch"
