"""Architecture test: no enum-shadow string-literal comparisons (#380).

A comparison against a bare string literal that matches an existing ``StrEnum``
value is latent drift — an untyped shadow of a type that already exists (the
``terminal_status == "COMPLETED"`` class that propagated across three SIPs
before review caught it). It never fails at runtime because the two vocabularies
don't collide, so tests stay green and only human review — the least reliable
gate — can catch it. This test makes it fail CI instead.

Off-the-shelf ruff ``PLR2004`` (magic-value-comparison) is numeric-only and does
not flag string literals, hence this custom AST rule (same vehicle as
``test_forbidden_imports.py``).

The rule: in ``src/squadops`` domain code, a variable must not be compared
against a raw string literal that equals a domain enum's value (case-insensitive,
to catch upper/lower shadows). Compare against the enum member (or ``.value``),
or — at an adapter boundary translating an external vocabulary — add a justified
allowlist entry.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SRC = REPO_ROOT / "src" / "squadops"
#: #381: the adapters are scanned too — the eleven ``result.status == "SUCCEEDED"`` sites
#: that motivated the reconciliation lived there, outside the guard's original root.
ADAPTERS = REPO_ROOT / "adapters"

# Reviewed, justified exceptions: {(repo_relative_path, literal_lower)}.
# Each entry MUST carry a comment explaining why the raw literal is correct here
# (a genuine boundary-translation point, or a word that coincidentally matches an
# enum value but is not that concept). A shared status WORD ("failed", "active")
# is defined by several enums AND by non-enum vocabularies, so value-matching
# flags coincidences — those are triaged here, not silently swept.
_ALLOWLIST: set[tuple[str, str]] = {
    # CheckOutcome.status vocabulary (passed/failed/skipped/error) — CheckOutcome
    # is a dataclass, not a StrEnum (SIP-0092); "failed" coincides with
    # RunStatus/TaskStatus but is a different concept. The evaluation loop was
    # hoisted from develop.py to the shared cycle-handler base (#419); develop
    # keeps its summary-line filter over the same vocabulary.
    ("src/squadops/capabilities/handlers/cycle/base.py", "failed"),
    ("src/squadops/capabilities/handlers/cycle/develop.py", "failed"),
    # The loop's check row and RC-9's blocking matrix, moved beside the evaluator (#1994):
    # the same CheckOutcome.status comparisons, in their new file.
    ("src/squadops/cycles/acceptance_evaluation.py", "failed"),
    # Same CheckOutcome.status vocabulary, evaluated executor-side for patch
    # verification (#389).
    ("src/squadops/cycles/patch_verification.py", "failed"),
    ("src/squadops/cycles/patch_verification.py", "error"),
    # SIP-0113's ScenarioResult (#2415) made "passed" an enum value. These two are not scenario
    # results: the first counts CheckOutcome.status rows (a dataclass's vocabulary, as "failed"
    # above), and the second tests for an acceptance row's "passed" KEY, not a status value.
    ("src/squadops/execution/patch_acceptance.py", "passed"),
    ("src/squadops/cycles/verification_normalize.py", "passed"),
    # SIP-0116 §17p's replay arm (``memory.replay.Arm.SKILLS``) made "skills" an enum value. This
    # tests for a stored exposure record's "skills" KEY (the skill digests a task was handed),
    # not for an arm.
    ("src/squadops/memory/exposures.py", "skills"),
    # SIP-0116's VerificationMode (#3011) made "build" an enum value. This is the name of an npm
    # script, looked up in a product's package.json to choose its build command.
    ("src/squadops/capabilities/handlers/test_runner.py", "build"),
    # Same CheckOutcome.status vocabulary again, evaluated at plan-authoring time to
    # prove a frozen-file check can pass before the run is dispatched (pf-42).
    ("src/squadops/cycles/frozen_check_validation.py", "failed"),
    # ActivityState is a Literal vocabulary (runtime/models.py — pending/running/paused/
    # completed/aborted/failed), not an enum; "paused"/"running" are its own values,
    # coincidental with RunStatus — the same class as coordinator.py's RuntimeMode above.
    ("adapters/persistence/runtime/activity_postgres.py", "paused"),
    ("adapters/persistence/runtime/activity_postgres.py", "running"),
    # CheckOutcome / PatchCheckRecord status vocabulary (passed/failed/skipped/error)
    # evaluated by the accepted-patch path and by the correction runner — same
    # coincidence as the src/ patch_verification entries above. The executor held these
    # until #1152 step 2 moved the path to `patch_acceptance.py`; the entries moved with
    # the code, and the executor's `"error"` entry went with them rather than staying
    # behind as a rule about a comparison that is no longer there. (Its `"failed"` entry for
    # #971's `emission_status` marker went too, once the marker became
    # `emission_integrity.EmissionStatus.FAILED`.)
    ("src/squadops/execution/patch_acceptance.py", "failed"),
    ("src/squadops/execution/patch_acceptance.py", "error"),
    # The repair half of the protocol left the runner with #1152 step 5; the entry moved
    # with the code, and the runner's own went with it — verified dead by deleting it and
    # re-running, rather than left as a rule about a comparison that is no longer there.
    ("src/squadops/execution/correction_repair.py", "failed"),
    # External Ollama model-pull job status — a vendor vocabulary, not a domain enum.
    ("src/squadops/cli/commands/models.py", "failed"),
    # window_state() returns a duty-window lifecycle token ("active"/
    # "in_reserve_before"/...), not a CycleStatus/FlowState.
    ("src/squadops/runtime/recruitment.py", "active"),
    ("src/squadops/runtime/scheduler.py", "active"),
    # RuntimeMode is a Literal["duty","cycle","ambient"] (models.py:24), not an
    # enum; "cycle"/"duty" are its own values, coincidental with LifecycleScope.
    ("src/squadops/runtime/coordinator.py", "cycle"),
    # workload_statuses is a DTO-derived progress-token Sequence[str] that mixes
    # gate states ("gate_awaiting"/"rejected") with WorkloadStatus values; a
    # broader ad-hoc vocabulary, not a single enum (enum-ifying it is a follow-up).
    ("src/squadops/cycles/lifecycle.py", "rejected"),
    ("src/squadops/cycles/lifecycle.py", "pending"),
    # SIP-0109's campaign vocabularies (#1799) share four common words with older, unrelated
    # ones. None of these sites is about a campaign:
    # - the Next.js test generator's probe kind ("create" is a probe that mints a resource);
    ("src/squadops/stacks/stack_nextjs_ts_tests.py", "create"),
    # - the correction protocol's declared step name ("decide" is a correction step);
    ("src/squadops/cycles/task_plan.py", "decide"),
    # - a planning handler's outcome-dict status ("failure" is its own token);
    ("src/squadops/capabilities/handlers/planning/merge.py", "failure"),
    # - the correction protocol's decided path ("abort" ends the run, not a campaign).
    ("src/squadops/execution/dispatched_flow_executor.py", "abort"),
    # SIP-0109 step 2's change-request vocabularies (#1706) share three more words, none about a
    # change request:
    # - an anchored edit's verb ("REMOVE" deletes the anchored span);
    ("src/squadops/capabilities/anchored_edits.py", "remove"),
    # - a Dockerfile instruction ("ADD" copies into the image);
    ("src/squadops/cycles/container_packaging.py", "add"),
    # - a plan proposer's parse-error text ("malformed" names the YAML failure).
    ("src/squadops/capabilities/handlers/planning/propose.py", "malformed"),
    # SIP-0109 §24bv point 5 made "command" and "package" criterion surfaces (SurfaceKind). These
    # three use the words for something else:
    # - a pulse check's ``command`` key in its raw dict;
    ("src/squadops/cycles/pulse_models.py", "command"),
    # - a runner error's text, read for "command not found";
    ("src/squadops/cycles/verification_normalize.py", "command"),
    # - a campaign evidence artifact's ``part`` metadata (the package, §14).
    ("src/squadops/campaigns/progress.py", "package"),
    # #3044's scenario vocabulary made "text" and "number" ArgumentKind values, and "equals" and
    # "contains" ExpectOp values. These are other vocabularies' words: a JSON-schema type name
    # (scaffold_contract, capabilities/models), SIP-0113's page-scenario check keys and target
    # field (scenarios/steps), and an A2A message part's kind (a2a_client).
    ("src/squadops/stacks/scaffold_contract.py", "number"),
    ("src/squadops/capabilities/models.py", "number"),
    ("src/squadops/scenarios/steps.py", "equals"),
    ("src/squadops/scenarios/steps.py", "contains"),
    ("src/squadops/scenarios/steps.py", "text"),
    ("adapters/comms/a2a_client.py", "text"),
    # #3044 made "scenario" a SurfaceKind value. These test for a criterion's ``scenario`` KEY in
    # its authored mapping, the declaration's field name, not a surface kind.
    ("src/squadops/campaigns/change_request.py", "scenario"),
    # #3039: an MCP tool result's content part type (the Model Context Protocol's own ``"text"``),
    # read from Studio's MCP server; not a scenario argument kind.
    ("adapters/remote_execution/game_dev_roblox_studio/session.py", "text"),
    # #3040: a KEY of the harness's observe program's JSON answer, which the executor maps to
    # AssertionOutcome.WRONG_CONTEXT itself; not an outcome compared as a string.
    ("adapters/remote_execution/game_dev_roblox_studio/play.py", "wrong_context"),
    # #3913 made "open" an EngineeringSessionOperation value. This is a pull request's state, as
    # GitHub's API names it.
    ("adapters/tools/github_review_request.py", "open"),
}

# Enum values this short/common that they produce coincidental matches are not
# worth guarding — matching them would flag unrelated string handling. (None today;
# kept as the escape hatch if a future enum defines e.g. "r"/"a".)
_IGNORED_VALUES: set[str] = set()


def _enum_base_names(node: ast.ClassDef) -> set[str]:
    names: set[str] = set()
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def _discover_enum_values(root: Path) -> dict[str, set[str]]:
    """Map each StrEnum/Enum string value (lowercased) -> the enum class(es) that own it."""
    values: dict[str, set[str]] = {}
    for py in root.rglob("*.py"):
        tree = ast.parse(py.read_text(), filename=str(py))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if not ({"StrEnum", "Enum"} & _enum_base_names(node)):
                continue
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)
                    and stmt.value.value
                ):
                    values.setdefault(stmt.value.value.lower(), set()).add(node.name)
    return values


def _string_literals_in_comparator(node: ast.expr):
    """Yield str-literal values directly in a comparator (incl. tuple/list/set members)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                yield elt.value


def _find_violations(root: Path, enum_values: dict[str, set[str]]) -> list[str]:
    violations: list[str] = []
    for py in root.rglob("*.py"):
        rel = str(py.relative_to(REPO_ROOT))
        tree = ast.parse(py.read_text(), filename=str(py))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            for comparator in [node.left, *node.comparators]:
                for literal in _string_literals_in_comparator(comparator):
                    key = literal.lower()
                    if key in _IGNORED_VALUES or key not in enum_values:
                        continue
                    if (rel, key) in _ALLOWLIST:
                        continue
                    owners = ", ".join(sorted(enum_values[key]))
                    violations.append(f'  {rel}:{node.lineno}  == "{literal}"  shadows {owners}')
    return violations


def test_no_enum_shadow_string_comparisons() -> None:
    enum_values = _discover_enum_values(SRC)
    assert enum_values, "no StrEnum vocabularies discovered — discovery is broken"
    violations = _find_violations(SRC, enum_values) + _find_violations(ADAPTERS, enum_values)
    assert not violations, (
        f"{len(violations)} enum-shadow string comparison(s) — compare against the enum "
        f"member (or .value), not a raw literal (#380):\n" + "\n".join(violations)
    )
