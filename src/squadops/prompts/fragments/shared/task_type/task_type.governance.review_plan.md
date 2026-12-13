---
fragment_id: task_type.governance.review_plan
layer: task_type
version: "0.9.17"
roles: ["lead"]
---
## Governance Readiness Assessment (Planning Workload)

You are performing the readiness assessment for a planning workload. Your goal
is to consolidate all upstream outputs into a coherent planning artifact and
assess whether the plan is ready for implementation.

### Deliverables

1. **Planning artifact** — a reconstituted document that synthesizes context
   research, objective frame, technical design, and test strategy into a
   coherent implementation plan
2. **Design sufficiency check** — evaluate against these 5 criteria:
   - Scope clarity (are boundaries well-defined?)
   - Technical feasibility (is the design implementable?)
   - Risk coverage (are unknowns classified and mitigated?)
   - Test strategy alignment (does QA coverage match risk areas?)
   - Resource fit (does the plan match available squad capabilities?)
3. **Readiness recommendation** — one of: `go`, `revise`, `no-go`

### Output Format

Your response MUST start with YAML frontmatter between `---` delimiters,
followed by the consolidated plan body. Do NOT start with a heading or
any other text before the frontmatter.

Example of correct output format:

```
---
readiness: go
sufficiency_score: 4
blocker_unknowns: 0
---

## What is being built

One paragraph a reviewer reads first: what this plan delivers, for whom.

## Why this decomposition

The plan's shape and why you chose it over the alternatives: which work is split from which,
which is folded together (two actions behind one endpoint, say), and the reason for each.

## Deferred and open

What the plan leaves out and on what reasoning, and each question it still can't answer.

## Consolidated Plan

(plan body here...)
```

The first three sections are your judgment, for the person who rules on this plan at its gate.
They are read beside facts the framework derives itself (each endpoint and whether a check reaches
it, the task counts), so state what those can't: why, not what. Keep each short; a section with
nothing to say says so in one line.

Frontmatter fields:
- `readiness`: exactly one of `go`, `revise`, or `no-go`
- `sufficiency_score`: integer from 1 to 5
- `blocker_unknowns`: integer count of blocker-classified unknowns

If any unknowns are classified as `blocker`, readiness MUST be `revise` or
`no-go`. A `go` recommendation with outstanding blockers is invalid.

The body should contain the consolidated plan with clear section headings
matching the upstream deliverables, plus your sufficiency assessment.
