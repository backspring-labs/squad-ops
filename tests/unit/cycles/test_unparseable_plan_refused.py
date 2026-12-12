"""#3513's framing half: a plan that doesn't parse is refused at the framing gate, with the
parser's message, so the framing re-rolls told what broke."""

from __future__ import annotations

import yaml

from squadops.cycles.models import Run
from tests.unit.cycles.test_blocking_gaps import (
    _NPM,
    _cycle,
    _executor,
    _plan,
    _profile,
    _Registry,
)


def _forward_dependency_plan() -> str:
    """Two tasks, the first depending on the second: ``from_yaml`` refuses it (#578)."""
    plan = yaml.safe_load(_plan("src/a.py", "src/b.py"))
    plan["tasks"][0]["depends_on"] = [1]
    return yaml.safe_dump(plan)


async def _gate_errors(plan: str) -> list[str]:
    run = Run(
        "run_f", "cyc_gap", 1, "completed", "system", "cfg",
        workload_type="framing", artifact_refs=("art_plan",),
    )  # fmt: skip
    executor = _executor(plan, _Registry(_profile(_NPM)))
    return await executor._reject_invalid_plan_before_workload_gate(
        run, _cycle(), "progress_plan_review"
    )


async def test_a_plan_that_doesnt_parse_is_refused_with_the_parsers_message():
    """Entered at the inter-workload gate, where a refusal re-rolls the framing (#522, #669).
    Bug caught: the parse failure deferred to the dispatch net, so the gate promoted a plan that
    can't run and a Campaign's plan-review tier read it as naming no file, escalating to the
    supervisor a ruling that could only restate the parser (the 2.10 certification's second
    rehearsal, round 1)."""
    errors = await _gate_errors(_forward_dependency_plan())

    refused = [e for e in errors if e.startswith("implementation_plan_unparseable")]
    assert len(refused) == 1
    assert "Task 0 depends on task_index 1, which is listed after it" in refused[0]


async def test_a_plan_that_parses_is_not_refused_for_parsing():
    """The control: the same plan without the forward dependency raises no such refusal."""
    errors = await _gate_errors(_plan("src/a.py", "src/b.py"))

    assert not [e for e in errors if e.startswith("implementation_plan_unparseable")]
