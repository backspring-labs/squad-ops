"""What the deploy's engine runs, as one gauge (#3356).

A call's metrics name the engine that served it (``llm_metrics``). Which of that engine's recipes,
and how many requests it serves at once, belong to the deploy: no agent is told either. So the
runtime sets one gauge from the deploy's record, always 1 for what serves now, and a query joins it
to any call metric by its engine:

    … * on (engine) group_left (recipe, streams) (squadops_inference_engine_info == 1)

A gauge keeps its last value for as long as the process runs. So when a switch changes the engine,
what was reported before it is set to 0.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from squadops.ports.telemetry.metrics import MetricsPort

if TYPE_CHECKING:
    from squadops.cycles.deploy_record import EngineIdentity

INFERENCE_ENGINE_INFO = "inference_engine_info"

#: What TensorFold serves at once on CUDA when its command line doesn't say (``auto``). It is the
#: one engine a deploy records the command line of.
_STREAMS_UNSAID = "1"


def _streams(command_line: Sequence[str]) -> str:
    given = dict(zip(command_line, command_line[1:], strict=False)).get("--parallel", "auto")
    return _STREAMS_UNSAID if given == "auto" else given


class EngineInfo:
    """The gauge, and what it last said."""

    def __init__(self, metrics: MetricsPort) -> None:
        self._metrics = metrics
        self._said: dict[str, str] | None = None

    def report(self, engine: EngineIdentity | None) -> None:
        """Say ``engine`` serves the deploy. ``None``, a deploy that records no engine, says
        nothing: its calls are labelled with their engine all the same."""
        now = (
            None
            if engine is None
            else {
                "engine": engine.engine,
                "recipe": engine.recipe or "none",
                "streams": _streams(engine.command_line),
            }
        )
        if self._said is not None and self._said != now:
            self._metrics.gauge(INFERENCE_ENGINE_INFO, 0, labels=self._said)
        if now is not None:
            self._metrics.gauge(INFERENCE_ENGINE_INFO, 1, labels=now)
        self._said = now
