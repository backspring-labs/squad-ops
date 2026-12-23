#!/usr/bin/env bash
# PR closure-reference guard (#1113). Reads a PR body on stdin, exits non-zero
# unless it carries a closing reference to an OPEN issue or an explicit opt-out.
#
# CLAUDE.md: "Every PR body must include `Closes #NNN` (or `Fixes #NNN`) for each
# issue it fully resolves". GitHub auto-closes only on those keywords; `**#N**`
# headings and `Refs #N` do not. Six 1.6.4 fix PRs shipped without one and the
# issues were still open at the cut — the second recurrence of #133/#205.
#
# Passes when the body contains at least one of:
#   Closes #N | Fixes #N | Resolves #N   (any tense; N must be an OPEN issue, not a PR)
#   Refs #N … remaining: …               (partial fix — says what is left)
#   No issue: …                          (deliberately no issue behind the PR)
#
# Quoting the syntax in prose is safe inside backticks or a fenced block.
#
# #1621: a squash merge closes what its TITLE and COMMIT MESSAGES say too, whatever the body
# says. With PR_TITLE and PR_NUMBER set, the check also fails on a title that carries a
# closing keyword (however negated) and on a commit that closes an issue the body does not.
#
# Local use:  gh pr view 1234 --json body -q .body \
#               | PR_NUMBER=1234 PR_TITLE="$(gh pr view 1234 --json title -q .title)" \
#                 scripts/dev/check_pr_closure.sh
# CI use:     .github/workflows/pr-closure.yml pipes the event body in and sets both.
# Needs `gh` authenticated (GH_TOKEN in CI) and GH_REPO or a git remote.
set -euo pipefail

# Quoted syntax is not a reference: fenced blocks, inline code spans and HTML comments
# (the template's own instructions live in one) are stripped before scanning. The guard's
# first live run failed on its own PR, whose Evidence section quoted `Closes #1096` as a
# test case.
#
# Both the stripping and the keyword set now live in closing_refs.py (#1135), shared with
# the release-package capture, which had its own narrower regex over the RAW body and so
# credited quoted text as closure — the v1.6.5 package claimed PR #1114 closed #1096,
# #1106 and #999999, all lifted out of that PR's own test log. One home, so the guard and
# the permanent record cannot drift apart again. Stdlib-only and python3 is preinstalled
# on ubuntu-latest, so this adds no setup step to the workflow.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
raw="$(cat)"
body="$(printf '%s' "$raw" | python3 "$here/closing_refs.py" --strip)"
repo="${GH_REPO:-$(gh repo view --json nameWithOwner -q .nameWithOwner)}"

closing_numbers="$(printf '%s' "$raw" | python3 "$here/closing_refs.py" --refs)"
optout_count="$(
  printf '%s' "$body" \
    | grep -ciE '(refs?[[:space:]]+#[0-9]+.*remaining:[[:space:]]*[^[:space:]]|^[[:space:]]*no issue:[[:space:]]*[^[:space:]])' || true
)"

# #1151: cut step 5 (the SIP promotion sweep) is unguarded — CLAUDE.md says so. A release
# PR (branch release/*) must record the sweep in its body as a `SIP sweep:` line saying
# what was promoted or that nothing was and why; the closure workflow passes the head ref.
head_ref="${PR_HEAD_REF:-}"
if [[ "$head_ref" == release/* ]] && ! grep -qiE '^[[:space:]]*SIP sweep:[[:space:]]*[^[:space:]]' <<<"$body"; then
  cat >&2 <<'MSG'
pr-closure: FAIL — a release PR must record cut step 5 in its body:
  SIP sweep: <what was promoted to implemented, or "nothing — <why>">
  (CLAUDE.md "Release cut", step 5; the sweep is the unguarded step this line enforces — #1151)
MSG
  exit 1
fi
# #1980: the line names everything the ledgers say is outstanding at this cut: each promotable
# SIP, each part placed in this release and not shipped, each placed row whose issue has closed.
if [[ "$head_ref" == release/* ]]; then
  version="${head_ref#release/}"
  sweep_line="$(grep -m1 -iE '^[[:space:]]*SIP sweep:' <<<"$body")"
  outstanding="$(cd "$here/../maintainer" && python3 sip_sweep.py "$version" --outstanding)" || {
    echo "pr-closure: FAIL — scripts/maintainer/sip_sweep.py could not read the ledgers" >&2; exit 1; }
  missing=""
  for id in $outstanding; do
    grep -qF -- "$id" <<<"$sweep_line" || missing="$missing $id"
  done
  if [ -n "$missing" ]; then
    echo "pr-closure: FAIL — the SIP sweep: line does not name what the ledgers say is outstanding:${missing}" >&2
    echo "  (python scripts/maintainer/sip_sweep.py ${version} reports each one; #1980)" >&2
    exit 1
  fi
fi

# #1621: what the squash merge itself will close. The commit messages are fetched only for a
# numbered PR; a failed read refuses, because the merge closes what they say either way.
commits_file="$(mktemp)"
trap 'rm -f "$commits_file"' EXIT
if [ -n "${PR_NUMBER:-}" ]; then
  if ! gh api "repos/${repo}/pulls/${PR_NUMBER}/commits" --paginate -q '.[].commit.message' \
      > "$commits_file"; then
    echo "pr-closure: FAIL — could not read PR #${PR_NUMBER}'s commit messages; the squash merge closes what they say (#1621)" >&2
    exit 1
  fi
fi
contradictions="$(
  printf '%s' "$raw" \
    | python3 "$here/closing_refs.py" --contradictions --title "${PR_TITLE:-}" --commits-file "$commits_file"
)"
if [ -n "$contradictions" ]; then
  printf '%s\n' "$contradictions" | sed 's/^/pr-closure: FAIL — /' >&2
  exit 1
fi

if [ -z "$closing_numbers" ] && [ "$optout_count" -eq 0 ]; then
  cat >&2 <<'MSG'
pr-closure: FAIL — the PR body carries no closing reference and no opt-out.
  Add one line per issue this PR fully resolves:   Closes #NNN
  Partial fix (say what remains):                  Refs #NNN — remaining: …
  No issue behind this PR (say why):               No issue: …
  (CLAUDE.md "Close issues from PRs"; bold headings and bare #NNN do not close — #1113)
MSG
  exit 1
fi

status=0
for n in $closing_numbers; do
  json="$(gh api "repos/${repo}/issues/${n}" 2>/dev/null || true)"
  # For an issue that isn't there `gh api` prints GitHub's own answer, which holds no state.
  state="$(python3 -c 'import json, sys; print(json.loads(sys.stdin.read().strip() or "{}").get("state", ""))' <<<"$json")"
  if [ -z "$state" ]; then
    echo "pr-closure: FAIL — Closes #${n}: no such issue in ${repo}" >&2; status=1; continue
  fi
  if grep -q '"pull_request"' <<<"$json"; then
    echo "pr-closure: FAIL — Closes #${n} is a pull request, not an issue" >&2; status=1; continue
  fi
  if [ "$state" != "open" ]; then
    echo "pr-closure: FAIL — Closes #${n} is already ${state} (typo, duplicate, or stale reference?)" >&2; status=1; continue
  fi
  echo "pr-closure: ok — Closes #${n} (open issue)"
  # #1979: an issue carrying a SIP part (label sip:NNNN) closes only with that SIP's ledger
  # changed in the same PR, or a stated reason. A ledger left "placed" on a closed issue is the
  # drift the label exists to stop.
  for sip in $(printf '%s' "$json" | python3 -c 'import json,sys; print(" ".join(l["name"][4:] for l in json.load(sys.stdin).get("labels", []) if l["name"].startswith("sip:")))'); do
    if [ -z "${changed_files+x}" ]; then
      if [ -n "${PR_NUMBER:-}" ]; then
        changed_files="$(gh api "repos/${repo}/pulls/${PR_NUMBER}/files" --paginate -q '.[].filename' 2>/dev/null || true)"
      else
        changed_files="$(git diff --name-only origin/main...HEAD 2>/dev/null || true)"
      fi
    fi
    if grep -qE "^sips/[a-z]+/SIP-${sip}-" <<<"$changed_files"; then
      echo "pr-closure: ok — Closes #${n} (sip:${sip}): SIP-${sip}'s ledger changes in this PR"
    elif grep -qiE '^[[:space:]]*SIP ledger: n/a[[:space:]]*[—-][[:space:]]*[^[:space:]]' <<<"$body"; then
      echo "pr-closure: ok — Closes #${n} (sip:${sip}): 'SIP ledger: n/a' with a reason"
    else
      echo "pr-closure: FAIL — Closes #${n} carries sip:${sip}, but this PR changes no SIP-${sip} file: update its delivery ledger row, or add 'SIP ledger: n/a — <reason>' (#1979)" >&2
      status=1
    fi
  done
done
[ "$status" -eq 0 ] && [ -z "$closing_numbers" ] && echo "pr-closure: ok — explicit opt-out present, no closing reference"
exit "$status"
