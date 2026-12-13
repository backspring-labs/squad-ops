"""Tests for MetricsBridge subscriber."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from squadops.events.bridges.metrics import MetricsBridge
from squadops.events.models import CycleEvent
from squadops.events.types import EventType


def _make_event(**overrides) -> CycleEvent:
    defaults = {
        "event_id": "evt_test1",
        "occurred_at": datetime(2026, 3, 1, tzinfo=UTC),
        "source_service": "test",
        "source_version": "0.0.1",
        "event_type": EventType.RUN_COMPLETED,
        "entity_type": "run",
        "entity_id": "run_1",
        "context": {"cycle_id": "cyc_1"},
        "payload": {},
        "sequence": 1,
        "semantic_key": "cyc_1:run:run_1:completed:1",
    }
    defaults.update(overrides)
    return CycleEvent(**defaults)


@pytest.fixture
def mock_metrics():
    return MagicMock()


@pytest.fixture
def bridge(mock_metrics):
    return MetricsBridge(mock_metrics)


@pytest.mark.domain_events
class TestMetricsBridge:
    def test_run_completed_increments_counter(self, bridge, mock_metrics):
        bridge.on_event(_make_event(event_type=EventType.RUN_COMPLETED))
        mock_metrics.counter.assert_called_once_with(
            "runs_completed_total", labels={"entity_type": "run"}
        )

    def test_run_failed_increments_counter(self, bridge, mock_metrics):
        bridge.on_event(_make_event(event_type=EventType.RUN_FAILED))
        mock_metrics.counter.assert_called_once_with(
            "runs_failed_total", labels={"entity_type": "run"}
        )

    def test_cycle_created_increments_counter(self, bridge, mock_metrics):
        bridge.on_event(
            _make_event(
                event_type=EventType.CYCLE_CREATED,
                entity_type="cycle",
                entity_id="cyc_1",
            )
        )
        mock_metrics.counter.assert_called_once_with(
            "cycles_created_total", labels={"entity_type": "cycle"}
        )

    def test_task_succeeded_increments_counter(self, bridge, mock_metrics):
        bridge.on_event(
            _make_event(
                event_type=EventType.TASK_SUCCEEDED,
                entity_type="task",
                entity_id="t_1",
            )
        )
        mock_metrics.counter.assert_called_once_with(
            "tasks_succeeded_total", labels={"entity_type": "task"}
        )

    def test_task_failed_increments_counter(self, bridge, mock_metrics):
        bridge.on_event(
            _make_event(
                event_type=EventType.TASK_FAILED,
                entity_type="task",
                entity_id="t_1",
            )
        )
        mock_metrics.counter.assert_called_once_with(
            "tasks_failed_total", labels={"entity_type": "task"}
        )

    def test_task_succeeded_with_duration_records_histogram(self, bridge, mock_metrics):
        bridge.on_event(
            _make_event(
                event_type=EventType.TASK_SUCCEEDED,
                entity_type="task",
                entity_id="t_1",
                payload={"duration_ms": 3500},
            )
        )
        mock_metrics.histogram.assert_called_once_with(
            "task_duration_ms", value=3500.0, labels={"entity_type": "task"}
        )

    def test_task_succeeded_without_duration_no_histogram(self, bridge, mock_metrics):
        bridge.on_event(
            _make_event(
                event_type=EventType.TASK_SUCCEEDED,
                entity_type="task",
                entity_id="t_1",
            )
        )
        mock_metrics.histogram.assert_not_called()

    def test_unrelated_event_no_calls(self, bridge, mock_metrics):
        bridge.on_event(_make_event(event_type=EventType.GATE_DECIDED))
        mock_metrics.counter.assert_not_called()
        mock_metrics.histogram.assert_not_called()

    def test_all_five_counter_events_covered(self, bridge, mock_metrics):
        """All 5 mapped events produce counter increments."""
        events = [
            (EventType.CYCLE_CREATED, "cycle"),
            (EventType.RUN_COMPLETED, "run"),
            (EventType.RUN_FAILED, "run"),
            (EventType.TASK_SUCCEEDED, "task"),
            (EventType.TASK_FAILED, "task"),
        ]
        for event_type, entity_type in events:
            mock_metrics.reset_mock()
            bridge.on_event(_make_event(event_type=event_type, entity_type=entity_type))
            assert mock_metrics.counter.call_count == 1, f"Expected counter call for {event_type}"


# --- #950 (SIP-0093 PR 93.4): the plan's authoring metrics --------------------------------------


def _counted(mock_metrics) -> list[tuple]:
    return [
        (c.args[0], c.kwargs.get("value", 1), c.kwargs.get("labels"))
        for c in mock_metrics.counter.call_args_list
    ]


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"authoring_mode": "sole_author", "sole_author_reason": "all_proposals_failed",
          "proposal_completeness": "partial", "missing_roles": ["development", "qa"],
          "brief_conflicts": 0, "non_development_contribution": False},
         [("plan_authoring_total", 1, {"authoring_mode": "sole_author",
                                       "sole_author_reason": "all_proposals_failed",
                                       "proposal_completeness": "partial"}),
          ("plan_proposals_missing_total", 1, {"role": "development"}),
          ("plan_proposals_missing_total", 1, {"role": "qa"})]),
        ({"authoring_mode": "sole_author", "sole_author_reason": "no_contributors_configured",
          "proposal_completeness": "complete", "missing_roles": [], "brief_conflicts": 0,
          "non_development_contribution": False},
         [("plan_authoring_total", 1, {"authoring_mode": "sole_author",
                                       "sole_author_reason": "no_contributors_configured",
                                       "proposal_completeness": "complete"})]),
        ({"authoring_mode": "multi_role", "sole_author_reason": None,
          "proposal_completeness": "complete", "missing_roles": [], "brief_conflicts": 2,
          "non_development_contribution": True},
         [("plan_authoring_total", 1, {"authoring_mode": "multi_role", "sole_author_reason": "none",
                                       "proposal_completeness": "complete"}),
          ("plan_brief_conflicts_total", 2.0, None),
          ("plan_multi_role_total", 1, {"non_development_contribution": "true"})]),
        ({"authoring_mode": "unread", "why": "the framing run wrote no merge_decisions.yaml"},
         [("plan_authoring_total", 1, {"authoring_mode": "unread", "sole_author_reason": "none",
                                       "proposal_completeness": "unread"})]),
    ],
    ids=["degraded-sole-author", "configured-sole-author", "multi-role", "unread"],
)  # fmt: skip
def test_a_plan_authored_is_counted_by_how_it_was_authored(bridge, mock_metrics, facts, expected):
    """SIP-0093's M2→M3 gate criteria, from the plan gate's event. Bugs caught: the configured
    sole-author mode counted as the degraded one (C2's denominator excludes it, its numerator is
    the degraded one alone); a missing proposal not counted by its role; a plan whose merge
    decisions couldn't be read counted as either mode; C1's contribution read off a sole-author
    plan, which has no proposer to contribute."""
    bridge.on_event(
        _make_event(
            event_type=EventType.WORKLOAD_PLAN_AUTHORED,
            entity_type="workload",
            payload={"gate_name": "progress_plan_review", "review_packet": "art_1", **facts},
        )
    )

    assert _counted(mock_metrics) == expected


@pytest.mark.parametrize(
    ("task_type", "authoring"),
    [("governance.merge_plan", True), ("qa.propose_plan_tasks", True),
     ("development.develop", False)],
)  # fmt: skip
def test_a_plan_authoring_steps_duration_is_recorded_by_step(
    bridge, mock_metrics, task_type, authoring
):
    """SIP-0093 PR 93.4's authoring duration, per role (the total is their sum). Bugs caught: a
    build step's time counted as the plan's authoring; an authoring step's time recorded with
    nothing saying which step."""
    bridge.on_event(
        _make_event(
            event_type=EventType.TASK_SUCCEEDED,
            entity_type="task",
            entity_id="t_1",
            payload={"task_type": task_type, "duration_ms": 1200.0},
        )
    )

    recorded = [(c.args[0], c.kwargs["labels"]) for c in mock_metrics.histogram.call_args_list]
    authored = [labels for name, labels in recorded if name == "plan_authoring_duration_ms"]
    assert authored == ([{"task_type": task_type}] if authoring else [])
    assert ("task_duration_ms", {"entity_type": "task"}) in recorded
