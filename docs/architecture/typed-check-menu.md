# Typed-Check Menu (generated — do not edit)

Generated from `CHECK_SPECS` / `DECLARED_UNBUILT_CHECKS` in
`src/squadops/cycles/acceptance_check_spec.py` (1.5 A5, #730; design:
`docs/plans/1-5-typed-check-governance-design.md`).
Regenerate: `UPDATE_CHECK_MENU=1 pytest tests/unit/cycles/test_check_governance.py`

## Evaluable checks

| check | origin | ownership | qa | signature | outcome | replayable | blocking default |
|---|---|---|---|---|---|---|---|
| `additive_containment` | injected | suite | yes | yes | yes | yes | error |
| `assertion_kinds_match` | injected | suite | yes | yes | yes | yes | error |
| `client_mock_surface` | injected | suite | yes | no | no | yes | warning |
| `command_exit_zero` | authored | product | yes | no | yes | no | error |
| `container_packaging` | injected | product | no | no | no | yes | warning |
| `contract_assertions_match` | injected | suite | yes | yes | yes | yes | error |
| `count_at_least` | authored | product | yes | yes | yes | yes | error |
| `declared_imports` | injected | product | yes | yes | yes | yes | error |
| `dom_anchor_queries` | injected | suite | yes | yes | yes | yes | error |
| `endpoint_defined` | authored | product | yes | yes | yes | yes | error |
| `field_present` | authored | product | yes | yes | yes | yes | error |
| `fill_slot_signature` | injected | product | no | yes | yes | yes | error |
| `frontend_compiles` | authored | product | no | no | yes | no | error |
| `function_defined` | authored | product | yes | yes | yes | yes | error |
| `harness_boundary` | injected | suite | yes | yes | yes | yes | error |
| `import_present` | authored | product | yes | yes | yes | yes | error |
| `luau_compiles` | injected | product | yes | yes | yes | yes | error |
| `module_imports` | authored | product | yes | yes | yes | yes | error |
| `page_links_declared` | injected | product | yes | yes | yes | yes | error |
| `regex_match` | authored | product | yes | yes | yes | yes | error |
| `undefined_names` | injected | product | yes | yes | yes | yes | error |
| `unterminated_source` | injected | product | yes | yes | yes | yes | error |

## Declared coverage gaps

Framework-injected checks that do not cover a language the framework emits,
with the reason (#1216). A gap here is disclosure, not suppression: an emission
in that language is checked less than an identical one elsewhere, and this is
where a reader finds out. An undeclared gap fails
`test_every_coverage_gap_is_declared`.

| check | language | reason |
|---|---|---|
| `additive_containment` | `.py` | A pytest suite runs the application in-process through TestClient, so a live-server fetch is not its failure mode, and its containment is the harness boundary, the contract-assertion gate and the assertion-kind gate. The JS/TS rules would misread every Python suite as invoking nothing. |
| `declared_imports` | `.py` | Python declares dependencies in requirements files, not a manifest beside the source, and resolution is environment-wide rather than per-directory. The equivalent check is a different check, not this one with another extension — no Python emission is silently less checked as a result, since undefined_names and the syntax gate both cover .py. |
| `luau_compiles` | `.js` | It compiles Luau, with Luau's own compiler, and reads Luau's requires. Each of these languages has its own gates for the same faults: undefined_names and unterminated_source on all five, module_imports on Python and frontend_compiles on the frontend's four. No emission in them is checked less for this check's not reading it. |
| `luau_compiles` | `.jsx` | It compiles Luau, with Luau's own compiler, and reads Luau's requires. Each of these languages has its own gates for the same faults: undefined_names and unterminated_source on all five, module_imports on Python and frontend_compiles on the frontend's four. No emission in them is checked less for this check's not reading it. |
| `luau_compiles` | `.py` | It compiles Luau, with Luau's own compiler, and reads Luau's requires. Each of these languages has its own gates for the same faults: undefined_names and unterminated_source on all five, module_imports on Python and frontend_compiles on the frontend's four. No emission in them is checked less for this check's not reading it. |
| `luau_compiles` | `.ts` | It compiles Luau, with Luau's own compiler, and reads Luau's requires. Each of these languages has its own gates for the same faults: undefined_names and unterminated_source on all five, module_imports on Python and frontend_compiles on the frontend's four. No emission in them is checked less for this check's not reading it. |
| `luau_compiles` | `.tsx` | It compiles Luau, with Luau's own compiler, and reads Luau's requires. Each of these languages has its own gates for the same faults: undefined_names and unterminated_source on all five, module_imports on Python and frontend_compiles on the frontend's four. No emission in them is checked less for this check's not reading it. |
| `page_links_declared` | `.py` | A Python file draws no page and holds no link a browser follows; the pages of both stacks are .jsx, .tsx, .js or .ts. |

## Tooling each check needs, and where it is declared absent

A typed check executes in the producing role's agent container (#1229, rule B),
so a role whose handlers evaluate typed checks provisions each tool below as data
(`agents/instances/<role>/pinned-tools.txt`, `npm-global-packages.txt`) or
declares the gap with its reason. Both sides are held by
`test_typed_check_tooling_is_provisioned_where_checks_run`. A check whose tool is
absent where it runs skips as `missing_tooling` and says so; it never fails the
emission, and it never reads as a pass.

| check | tools |
|---|---|
| `frontend_compiles` | `npm` |
| `luau_compiles` | `lune` |
| `undefined_names` | `tsc` |

| role | tool | why absent |
|---|---|---|
| `builder` | `lune` | The builder assembles packaging and emits no Luau, and a game squad has no builder (SIP-0118 R4.3), so luau_compiles never applies to its artifacts. The day an assemble emits a .luau file this entry must go and the role must provision it. |
| `builder` | `npm` | The builder assembles packaging (Dockerfile, nginx, requirements) and emits no frontend source, so frontend_compiles never applies to its artifacts; its image declares no Node.js. Verified absent 2026-09-01 after the rebuild. The day an assemble emits a .js/.ts file this entry must go and the role must provision it. |
| `builder` | `tsc` | Same as npm: no frontend emission from the builder, so undefined_names' tsc half never runs there. Declared rather than provisioned so the image stays what the role needs. |

`command_exit_zero` ownership is per-command in truth. The forms it may take
are inventoried below — this replaces the standing caveat that called the
surface untrustworthy pending #707's allowlist inventory.

## Authorable `command_exit_zero` forms

One list, not two (#707): a form is authorable exactly when the tool it needs is
provisioned, and `acceptance_check_spec` refuses to import if that stops being true.
Entries are measured in the agent images, never assumed.

| form | tool needed |
|---|---|
| `python -m py_compile <file>` | `python` |
| `node --check <file>` | `node` |
| `pyflakes <file>` | `pyflakes` |

### Languages no form reaches

Declared, not omitted — a list that simply fails to mention a language reads as
complete. What carries the claim instead is named, because an empty command
surface is only acceptable while something else verifies the code.

| language | why no form | verified instead by |
|---|---|---|
| TypeScript (.ts/.tsx) | the command safelist carries no TypeScript checker. `tsc` is provisioned globally in the dev and qa images since #939 (npm-global-packages.txt) for the undefined_names check, but a safelist entry is a separate decision: runtime-api has no node, so an authored `tsc` criterion would be #707's passes-the-allowlist-but-cannot-run class there until #1229. `node --check` reads plain JavaScript only: it refuses `.tsx` before parsing, and answers for a `.ts` by its package, passing a broken one where the package is an ES module (node v24.24.0, measured 2026-12-23) | frontend_compiles / frontend_build — `next build` runs tsc itself and next.config.mjs declines to ignore type errors, so the bundler check IS the type check (#822 bend register entry 6) |

## Declared-unbuilt (visible, not evaluable, not authorable)

| check | why not yet | trigger |
|---|---|---|
| `package_builds` | 'the emitted container builds and runs' requires docker-in-verification (sandbox territory, SIP-0102 steps 3-7) and blueprint-owned packaging facts (Generalized Build). The static half — pf-38's three recipe defects as findings — is `container_packaging`, reporting-only (#598, 1.7.1), and since #598 the scaffolded stacks' packaging is rendered from the environment contract and gated on those findings in CI; building and starting it is what remains | Stack Blueprint lands (1.6) |
