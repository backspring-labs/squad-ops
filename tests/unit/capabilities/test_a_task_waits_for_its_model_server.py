"""A task whose model server is away (#3799, SIP-0111 §9zb), entered where the agent enters.

What bug would these catch? A handler that fails its task on the first refused connection, so that
the run's retry and its correction fail the same way and the run ends as the squad's failure within
a tenth of a second. And the opposite: a server that stays away left for the task's time to run out,
which reads as a slow model.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from adapters.prompts.filesystem_asset_adapter import FilesystemPromptAssetAdapter
from squadops.agents.base import PortsBundle
from squadops.bootstrap.handlers import create_handler_registry
from squadops.cycles.task_outcome import TaskOutcome
from squadops.llm import server_absence
from squadops.llm.exceptions import LLMCallCutError, LLMServerAwayError, LLMUnreachableError
from squadops.llm.models import ChatMessage
from squadops.orchestration.handler_executor import HandlerExecutor
from squadops.prompts.renderer import RequestTemplateRenderer
from squadops.tasks.models import TaskEnvelope, TaskResultStatus
from squadops.tasks.task_types import TaskType

pytestmark = [pytest.mark.domain_capabilities]

_PROMPTS = Path(__file__).resolve().parents[3] / "src" / "squadops" / "prompts"
_AWAY = LLMUnreachableError("Failed to connect")
_CUT = LLMCallCutError("the stream ended")


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(server_absence, "ASK_AGAIN_SECONDS", 0.001)


def _executor(meets: list) -> HandlerExecutor:
    """A strategy agent whose model server meets each ask with the next of ``meets``."""
    llm = MagicMock()
    llm.default_model = "qwen3.8-27b-tf-nvfp4"

    async def _asked(messages, **kwargs):
        met = meets.pop(0) if len(meets) > 1 else meets[0]
        if isinstance(met, Exception):
            raise met
        return ChatMessage(role="assistant", content=met, prompt_tokens=10, completion_tokens=20)

    llm.chat_stream_with_usage = _asked
    prompt_service = MagicMock()
    prompt_service.assemble.return_value = MagicMock(content="system", assembly_hash="h")
    ports = PortsBundle(
        llm=llm,
        prompt_service=prompt_service,
        queue=MagicMock(),
        metrics=MagicMock(),
        events=MagicMock(),
        filesystem=MagicMock(),
        request_renderer=RequestTemplateRenderer(
            FilesystemPromptAssetAdapter(_PROMPTS / "fragments", _PROMPTS / "request_templates")
        ),
    )
    return HandlerExecutor("agent", create_handler_registry(roles=["strat"]), ports, role="strat")


def _envelope() -> TaskEnvelope:
    return TaskEnvelope(
        task_id="task-1",
        agent_id="agent",
        cycle_id="cyc_away",
        pulse_id="pulse-1",
        project_id="group_run",
        task_type=TaskType.STRATEGY_ANALYZE_PRD,
        inputs={"prd": "Runs API"},
        correlation_id="corr",
        causation_id="cause",
        trace_id="trace",
        span_id="span",
    )


@pytest.mark.parametrize(
    ("meets", "failed_calls"),
    [([_AWAY, _AWAY, "# Analysis"], 1), ([_CUT, _AWAY, _AWAY, "# Analysis"], 2)],
    ids=["away before the call", "gone in the middle of it"],
)
async def test_the_task_goes_on_once_its_server_is_back(meets, failed_calls):
    result = await _executor(meets).execute(_envelope())

    assert result.status == TaskResultStatus.SUCCEEDED, result.error
    assert result.llm_usage["calls"] == failed_calls + 1
    assert result.llm_usage["failed_calls"] == failed_calls


async def test_a_server_that_stays_away_is_the_tasks_infrastructure_block(monkeypatch):
    monkeypatch.setattr("squadops.capabilities.handlers.cycle.base.GIVE_UP_SECONDS", 0.05)

    result = await _executor([_AWAY]).execute(_envelope())

    assert result.status == TaskResultStatus.FAILED
    assert result.outputs["outcome_class"] == TaskOutcome.BLOCKED
    assert result.outputs["infrastructure_block"]["reason"] == "model_server_away"


async def test_a_task_waits_out_one_absence_only(monkeypatch):
    """A handler that asks again after a failed call would wait the whole patience again, and its
    task's time would run out first. A server that is back by then ends the block."""
    from squadops.capabilities.handlers.context import ExecutionContext
    from squadops.capabilities.handlers.cycle.base import _CycleTaskHandler

    patience: list[float] = []

    async def _asked(ask, *, failed, who, patience: float, _seen=patience):
        _seen.append(patience)
        return await ask(), 1.0

    monkeypatch.setattr(
        "squadops.capabilities.handlers.cycle.base.asked_through_an_absence", _asked
    )
    context = ExecutionContext.create(
        agent_id="agent",
        role_id="strat",
        task_id="task-1",
        cycle_id="cyc_away",
        ports=_executor(["an answer"])._ports,
    )
    context.infrastructure_block = {"reason": "model_server_away"}

    for _ in range(2):
        await _CycleTaskHandler._answer(context, [], {}, label="t", self_eval_pass=False)

    assert patience == [0.0, 900.0]
    assert context.infrastructure_block is None


async def test_the_record_keeps_the_wait_of_the_call_that_waited(monkeypatch):
    """Bug caught (the MacBook lane's reading of PR #3802): the task's next call asks once and
    writes its own evidence, so a run ended by 15 minutes without a server says "away for 0 s"."""
    from squadops.capabilities.handlers.context import ExecutionContext
    from squadops.capabilities.handlers.cycle.base import _CycleTaskHandler

    monkeypatch.setattr("squadops.capabilities.handlers.cycle.base.GIVE_UP_SECONDS", 0.6)
    context = ExecutionContext.create(
        agent_id="agent",
        role_id="strat",
        task_id="task-1",
        cycle_id="cyc_away",
        ports=_executor([_AWAY])._ports,
    )
    for _ in range(2):
        with pytest.raises(LLMServerAwayError):
            await _CycleTaskHandler._answer(context, [], {}, label="t", self_eval_pass=False)

    assert context.infrastructure_block["waited_seconds"] == 1
    assert context.infrastructure_block["message"] == "Failed to connect, away for 1 s"


async def test_a_lost_call_of_a_self_evaluation_pass_is_booked_on_the_pass():
    """SIP-0086 §12a: what a pass spent is told from the task's own calls, a lost one included."""
    from squadops.capabilities.handlers.context import ExecutionContext
    from squadops.capabilities.handlers.cycle.base import _CycleTaskHandler

    context = ExecutionContext.create(
        agent_id="agent",
        role_id="strat",
        task_id="task-1",
        cycle_id="cyc_away",
        ports=_executor([_AWAY, "an answer"])._ports,
    )
    await _CycleTaskHandler._answer(context, [], {}, label="t", self_eval_pass=True)

    assert context.llm_usage.to_dict()["self_eval_passes"]["failed_calls"] == 1
