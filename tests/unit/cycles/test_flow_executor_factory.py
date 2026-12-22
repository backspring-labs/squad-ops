"""Factory resolution for the flow executor.

DistributedFlowExecutor was renamed to DispatchedFlowExecutor; the provider
key is ``"dispatched"``.
"""

import ast
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from adapters.cycles.factory import create_flow_executor
from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence

pytestmark = pytest.mark.domain_cycles

# #1987: the dependencies the executor cannot be built without are required, with no default.
# These say what they are: an executor wired to nothing outside this test.
_UNWIRED = {
    "cycle_registry": None,
    "artifact_vault": None,
    "queue": None,
    "squad_profile": None,
    "project_registry": None,
    "campaign_registry": None,
    "campaign_progress": None,
    "box_verdict": None,
    # #1964: required, and inert in 2.1; it has no ``None`` meaning, so the fixture passes it.
    "failure_recall": NoOpFailurePatternRecall(),
    # SIP-0113 §10t: required with no ``None`` meaning, as the recall is.
    "proposal_evidence": NoOpProposalEvidence(),
    # #2178: the launcher's fill a held campaign cycle calls; ``None``, no launcher runs.
    "binding_fill": None,
    # SIP-0109 §24co: what renders a product's routes; ``None``, each one blocks.
    "route_renderer": None,
    # SIP-0115 §5.2: where a goal-set Campaign's proposal reads its goal set; ``None``, nowhere.
    "goal_set_registry": None,
    # SIP-0117 (#3053, #3044): how the runtime reaches a worker; ``None``, readings not executed.
    "remote_execution": None,
    "worker_registry": None,
    "agent_report": None,
}
_REQUIRED = (*_UNWIRED, "task_timeout")


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("dispatched", "DispatchedFlowExecutor"),
    ],
)
def test_provider_key_resolves_to_expected_executor(provider, expected):
    """Bug class: a regression in the factory's provider routing would send a
    valid key to the wrong executor (or fail to construct), breaking cycle
    execution wiring. ``"in_process"`` was removed with its executor (#1984), so it is now
    refused like any unknown provider (``test_unknown_provider_raises`` below)."""
    executor = create_flow_executor(provider, **_UNWIRED, task_timeout=300.0)
    assert type(executor).__name__ == expected


def test_the_dispatched_executor_is_refused_without_a_declared_task_timeout():
    """1.8.2 item 15. Bug this catches: the factory's old ``kwargs.get("task_timeout", 300.0)``
    — a hung-agent detector nobody chose, set by whichever composition root forgot it."""
    with pytest.raises(TypeError, match="task_timeout"):
        create_flow_executor("dispatched", **_UNWIRED)


@pytest.mark.parametrize("missing", list(_UNWIRED))
def test_each_dependency_is_refused_when_the_root_leaves_it_out(missing):
    """#1987. Bug this catches: a dependency with a default of ``None``. Leaving out
    ``box_verdict`` would build an executor that starts runs with no box read, and nothing
    would say so."""
    deps = {k: v for k, v in _UNWIRED.items() if k != missing}
    with pytest.raises(TypeError, match=missing):
        create_flow_executor("dispatched", **deps, task_timeout=60.0)


def test_a_misspelled_keyword_is_refused_at_construction():
    """#1987. Bug this catches: the factory's old ``**kwargs``, where ``box_verdcit=…`` was
    read by nothing and the box check was silently off."""
    with pytest.raises(TypeError, match="box_verdcit"):
        create_flow_executor("dispatched", **_UNWIRED, task_timeout=60.0, box_verdcit=AsyncMock())


def test_the_runtime_root_wires_every_required_dependency_to_an_object():
    """#1987's proof, entered at the runtime's own call (``api/runtime/main.py``). Bug this
    catches: the root passing ``None`` (or nothing) for a dependency whose absence turns a check
    off, while every executor test, built on its own fakes, stays green.

    The call's keywords are read from main.py, each bound to a distinct object, and passed
    through the factory; each must arrive on the executor as that same object."""
    main = Path(__file__).resolve().parents[3] / "src/squadops/api/runtime/main.py"
    [call] = [
        node
        for node in ast.walk(ast.parse(main.read_text()))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "create_flow_executor"
    ]
    passed = {k.arg: k.value for k in call.keywords}
    assert set(_REQUIRED) <= set(passed)
    for name in _UNWIRED:
        value = passed[name]
        assert not (isinstance(value, ast.Constant) and value.value is None), name

    wired = {name: MagicMock(name=name) for name in _UNWIRED}
    executor = create_flow_executor("dispatched", **wired, task_timeout=60.0)
    for name, obj in wired.items():
        assert getattr(executor, f"_{name}") is obj, name


def test_the_declared_task_timeout_reaches_the_dispatcher():
    """Wiring: the value the composition root declares is the one the dispatcher waits on."""
    executor = create_flow_executor("dispatched", **_UNWIRED, task_timeout=1234.0)
    assert executor._task_dispatcher._task_timeout == 1234.0


@pytest.mark.parametrize("provider", ["bogus", "in_process"])
def test_unknown_provider_raises(provider):
    with pytest.raises(ValueError, match="Unknown flow executor provider"):
        create_flow_executor(provider, **_UNWIRED, task_timeout=60.0)


class TestTheExecutorsWorkflowTracker:
    """The executor reports through the tracker its root hands it, and builds none itself. It could
    build one from a bare Prefect address, a path no root used and one with no key to send: the
    deploy's Prefect refuses that tracker, and its reports would have been lost quietly (#3642)."""

    def test_it_uses_the_tracker_it_is_given(self):
        from adapters.cycles.noop_workflow_tracker import NoOpWorkflowTracker

        given = NoOpWorkflowTracker()
        executor = create_flow_executor(
            "dispatched", **_UNWIRED, task_timeout=300.0, workflow_tracker=given
        )
        assert executor._workflow_tracker is given

    def test_given_none_it_has_none(self):
        executor = create_flow_executor("dispatched", **_UNWIRED, task_timeout=300.0)
        assert executor._workflow_tracker is None

    def test_a_bare_address_is_refused(self):
        """Bug caught: a root handing over an address, and losing every report to a refusal."""
        with pytest.raises(TypeError, match="prefect_api_url"):
            create_flow_executor(
                "dispatched",
                **_UNWIRED,
                task_timeout=300.0,
                prefect_api_url="http://prefect:4200/api",
            )
