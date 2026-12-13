"""The ``qa.test`` system prompt names only the product's runner (#3147; the 2.8.1 plan's item 7).

Entered at ``QATestHandler._generation_request``, the step that assembles the system message a
suite's author is sent, with the real prompt assembler over the shipped fragments.

The task type's fragment stated its rules in pytest's and vitest's terms, with FastAPI, Next.js and
JSX examples. A Luau product's author was shown all of it beside the product's own runner, and a
Python stack's author was shown vitest's and Next.js's, a JavaScript stack's pytest's and FastAPI's.
2.8.1 gave a product that tests only with Luau runners a fragment written for its runner. 2.11
splits the rest: the task type's fragment keeps the rules that hold on every stack, and each
stack's idioms, discovery and examples go to its development profile's test supplement, which only
that stack's author is sent (entered at ``QATestHandler.handle`` for the user message).
"""

from __future__ import annotations

import hashlib
from unittest.mock import MagicMock

import pytest

from adapters.prompts.factory import create_prompt_repository
from squadops.capabilities.handlers.cycle.qa_test import QATestHandler
from squadops.prompts.assembler import PromptAssembler
from squadops.stacks.development_profiles import get_development_profile
from squadops.tasks.task_types import TaskType

pytestmark = [pytest.mark.domain_capabilities]

#: The task type's own fragment as 2.11 split it (#3147; its file's sha256, front matter
#: included). An edit to it moves every stack's ``qa.test`` prompt: make it with a replay that
#: reads those stacks, and move this pin in the same change.
_FRAGMENT_AS_SHIPPED = "8abc8f860cc84fe4b567ec7fd1236b7c1d66fcf19cd69b70e6ef4a692970eeed"
#: What the task type's fragment says of other stacks' runners and examples.
_OTHER_STACKS = (
    "pytest", "vitest", "FastAPI", "TestClient", "Next.js", "jsx", "MemoryRouter",
    "requirements.txt", "package.json", "```python", "```js", "__tests__", "jsdom",
)  # fmt: skip


def _repository(*runners: str) -> dict:
    """A product's repository as a task is handed it, testing with ``runners``."""
    patterns = {"luau": "*.spec.luau", "pytest": "test_*.py", "vitest": "*.test.ts"}
    return {
        "commit": "0beaac09c60662b41779f9b262dd3e6f18db1cdd",
        "map": "- `src/` (137 files)",
        "runners": [
            {"runner": r, "checks": [f"{r}_tests"], "roots": ["tests"], "file_pattern": patterns[r]}
            for r in runners
        ],
    }


async def _system_prompt(profile: str, inputs: dict) -> str:
    """The system message ``qa.test`` sends for ``inputs``, from the handler's own step."""
    context = MagicMock()
    context.role_id = "qa"
    context.ports.prompt_service = PromptAssembler(create_prompt_repository("filesystem"))
    context.ports.llm.default_model = "qwen2.5:7b"
    context.ports.request_renderer = None
    request = await QATestHandler()._generation_request(
        context,
        {"resolved_config": {"build_profile": profile}, **inputs},
        get_development_profile(profile),
        {},
        "Write the suite.",
        0.0,
    )
    [system, user] = request.messages
    assert (system.role, user.role, system.content) == ("system", "user", request.system_prompt)
    return system.content


def _as_shipped() -> str:
    """The task type's own fragment, as the assembler gives it with no variant."""
    return (
        PromptAssembler(create_prompt_repository("filesystem"))
        .assemble("qa", "agent_start", task_type=TaskType.QA_TEST)
        .content
    )


#: The rules that hold on every stack, which no split may drop.
_EVERY_STACKS_RULES = (
    "## Execution Environment (hard rule)",
    "nothing you write can",
    "## Discovery Contract (hard rule)",
    "## Dependency Constraint (hard rule)",
    "## Test Isolation (hard rule)",
    "**Each acceptance criterion your task carries still gets its test,**",
    "**A criterion's test asserts on something it has made sure is there.**",
)


@pytest.mark.parametrize(
    ("profile", "inputs"),
    [
        ("fullstack_fastapi_react", {}),
        ("nextjs_ts", {}),
        ("python_api", {}),
        ("node_vitest", {"source_repository": _repository("vitest")}),
        ("fullstack_fastapi_react", {"source_repository": _repository("pytest", "vitest")}),
        ("product_neutral", {"source_repository": _repository("pytest", "luau")}),
        ("product_neutral", {"source_repository": {**_repository(), "runners": []}}),
    ],
    ids=["fastapi-react", "nextjs", "python-api", "a-vitest-product", "a-pytest-and-vitest-product",
         "a-product-with-luau-and-pytest", "a-product-with-no-runner"],
)  # fmt: skip
async def test_no_stacks_system_prompt_names_a_runner(profile, inputs):
    """#3147: the system message every stack's suite author is sent holds the rules true on every
    stack and no stack's idiom. Bugs caught:
    - a Python stack's author told its suite runs under "pytest or vitest" and shown Next.js's
      route-handler import and a JSX router, or a JavaScript stack's shown FastAPI's TestClient
      and pytest's discovery;
    - the rules that hold on every stack lost with the idioms: no server, discovery by the runner's
      convention, declared dependencies only, isolation, a test per criterion, a guarded loop;
    - the fragment edited with no replay behind it (the pin)."""
    from pathlib import Path

    import squadops.prompts

    fragment = (
        Path(squadops.prompts.__file__).parent / "fragments/shared/task_type/task_type.qa.test.md"
    )

    sent = await _system_prompt(profile, inputs)

    assert sent == _as_shipped()
    assert [word for word in _OTHER_STACKS if word in sent] == []
    assert [rule for rule in _EVERY_STACKS_RULES if rule not in sent] == []
    assert hashlib.sha256(fragment.read_bytes()).hexdigest() == _FRAGMENT_AS_SHIPPED


@pytest.fixture
def _no_suite_run(monkeypatch):
    """The qa image's own run of the suite is not what is under test here."""

    async def _not_run(*_a, **_k):
        return MagicMock(executed=False, tests_passed=False, exit_code=None, summary="not run")

    monkeypatch.setattr(
        "squadops.capabilities.handlers.cycle.qa_test.run_build_validation", _not_run
    )


#: The file a plan's qa task names on each JavaScript stack: its runner's, as a plan names it.
_TASK_FILE = {"nextjs_ts": "__tests__/ledger.test.ts", "react_app": "src/__tests__/Ledger.test.jsx"}


async def _user_prompt(profile: str, focused: bool = False) -> str:
    """The user message a sample application's ``qa.test`` sends under ``profile``, from
    ``QATestHandler.handle`` with the shipped prompts. ``focused``: a plan's task, as every
    ``qa.test`` a plan dispatches is (``subtask_focus`` set), which takes the focused prompt."""
    from tests.unit.cycles.test_blueprint_conventions import _context, _first_call

    ctx = _context("```python:tests/test_x.py\ndef test_x():\n    assert True\n```\n")
    task = (
        {
            "subtask_focus": "the ledger's settle endpoint",
            "subtask_description": "Test that an entry can be settled.",
            "expected_artifacts": [_TASK_FILE.get(profile, "tests/test_ledger.py")],
            "acceptance_criteria": ["an entry settles"],
        }
        if focused
        else {}
    )
    await QATestHandler().handle(
        ctx,
        {
            "prd": "Readers can mark a ledger entry as settled.",
            "resolved_config": {"development_profile": profile, "output_validation": False},
            "artifact_contents": {"app/ledger.txt": "settle\n"},
            **task,
        },
    )
    messages, _ = _first_call(ctx)
    return messages[1].content


_PYTEST_IDIOMS = ("pytest", "test_*.py", "```python", 'assert orders, "the fixture yields orders"')
_VITEST_GUARD = "expect(orders.length).toBeGreaterThan(0)"
_JS_STACKS = ("vitest", "Next.js", "@/app/api", "```tsx", "```jsx", "MemoryRouter", _VITEST_GUARD)
_PY_STACKS = ("pytest", "FastAPI", "TestClient", "requirements.txt", "```python")


@pytest.mark.parametrize(
    ("profile", "own", "foreign"),
    [
        ("python_cli", _PYTEST_IDIOMS, (*_JS_STACKS, "FastAPI")),
        ("python_api", (*_PYTEST_IDIOMS, "TestClient"), _JS_STACKS),
        # #3610's replay: a page's tests written into the task's own .test.ts file, in node
        ("nextjs_ts", ("vitest", "@/app/api", _VITEST_GUARD,
                       "A page is rendered only in a `.test.tsx`"),
         (*_PY_STACKS, "MemoryRouter")),
        ("react_app", ("vitest", _VITEST_GUARD), (*_PY_STACKS, "Next.js", "@/app/api")),
        ("fullstack_fastapi_react", (*_PYTEST_IDIOMS, "TestClient", "MemoryRouter", "apiFetch"),
         ("Next.js", "@/app/api", "```tsx")),
    ],
)  # fmt: skip
@pytest.mark.parametrize("focused", [True, False], ids=["a-plans-task", "a-plan-less-task"])
@pytest.mark.usefixtures("_no_suite_run")
async def test_each_stacks_author_is_shown_its_own_runner_and_no_other(
    profile, own, foreign, focused
):
    """#3147's other half: what left the shared fragment reaches the stack it is true of, and only
    that stack. Bugs caught:
    - a stack's discovery rule or its guarded-loop example dropped in the move, so its author is
      told the rule and never shown it in its runner's terms;
    - the full-stack scaffold's frontend harness rules (the frozen ``harness.test.jsx``, the
      ``MemoryRouter`` mount of a routed view, the mocked ``apiFetch``) lost with the section that
      carried them;
    - one stack's idioms copied into another's supplement;
    - the scaffold's pytest harness block (a root ``conftest.py``, ``TestClient(app)``) shown to
      a vitest stack's author;
    - the notes shown on the plan-less prompt only: every task a plan dispatches takes the
      focused prompt, and #3610's replay found that path showed none of them, so the split took
      the stack's rules out of every live prompt and put them back in none."""
    sent = await _user_prompt(profile, focused)

    assert [word for word in own if word not in sent] == []
    assert [word for word in foreign if word in sent] == []


@pytest.mark.parametrize("profile", ["game_dev_roblox", "product_neutral"])
async def test_a_luau_products_prompt_names_no_other_stacks_runner(profile):
    """#3147, under the Roblox profile and under ``product_neutral``, which the skills replay
    captures its tasks under (SIP-0116 §17p): the two must render one prompt. Bugs caught:
    - a Luau product's suite author told its suite runs under "pytest or vitest", with FastAPI,
      Next.js and JSX examples, beside the product's own Luau runner;
    - the rules that hold on every stack lost with the idioms: no server, discovery by the
      runner's own pattern, declared dependencies only, isolation, and a test per criterion;
    - the task-type layer dropped, so the author gets no rule at all."""
    sent = await _system_prompt(profile, {"source_repository": _repository("luau")})

    assert [word for word in _OTHER_STACKS if word in sent] == []
    assert sent != _as_shipped() and sent.startswith(_as_shipped().split("# Task:")[0])
    for rule in (
        "## Execution Environment (hard rule)",
        "the product's own test runner",
        "nothing you write can start one",
        "## Discovery Contract (hard rule)",
        "## Dependency Constraint (hard rule)",
        "## Test Isolation (hard rule)",
        "**Each acceptance criterion your task carries still gets its test,**",
        "```luau",
    ):
        assert rule in sent, rule


def test_a_variant_no_fragment_is_registered_for_is_refused_by_name():
    """The owner's ruling against silent fallbacks. Bug caught: a product kind asked for by name
    and given the task type's own fragment, or no task-type rules at all, with nothing said."""
    assembler = PromptAssembler(create_prompt_repository("filesystem"))

    with pytest.raises(ValueError, match="no prompt fragment task_type.qa.test.godot"):
        assembler.assemble("qa", "agent_start", task_type=TaskType.QA_TEST, variant="godot")
