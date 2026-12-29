# Framework-smoke corpus

`cyc_02682aa4efa2/artifact_refs.json` — the 14 artifact references a real cycle stored,
copied verbatim from the deployment vault
(`data/artifacts/play_game/cyc_02682aa4efa2/run_19bf26169588/*/metadata.json`).

It is the cycle #176 documents: `lite`/7b, `builder-assemble`, `play_game`, 2026-06-14.
The run ended **FAILED** — a 7b builder under-produced (194 completion tokens) and the
output validator correctly rejected it — and **every framework invariant held anyway**.
That is exactly why it is the corpus: it is the case the smoke assertions must call PASS,
and a harness keyed on terminal status calls it FAIL.

Captured rather than read live because the vault is a live directory that gets pruned, and
a test that silently skips when its corpus is absent is a test that has gone vacuous.
Refs only — no artifact bodies; the invariants are about what was produced, by whom, not
about content.

## The second cycle

`cyc_31657c8fbfa3/artifact_refs.json` — the 62 references of a two-run `group_run` cycle
(`validated-fullstack`, 2026-12-29), copied from the vault with the fields that hold nothing left out.
It ended **accepted**, after one correction, and the smoke called it broken (#3914): the first cycle is
of the one-run sequence, so nothing here had a framing run's steps, the scaffold's files, the
verification contract or the accepted tree. The scripted `group_run` build (`group-run-core`) was
recorded from the same cycle.
