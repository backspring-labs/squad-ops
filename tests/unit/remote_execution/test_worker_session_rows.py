"""A session's row, read by a version other than the one that wrote it (SIP-0117 R5.62).

Every call to the registry reads the live sessions. A deploy's way back leaves the database as
a later revision migrated it, so this version's reader meets what a later one accepted. The
scenario itself runs over real Postgres in
``tests/integration/remote_execution/test_postgres_worker_registry_integration.py``.

What bugs would these catch?
- One word a later version accepted from one worker stopping every registration, claim and
  reading on a runtime that was rolled back, until the row is repaired by hand.
- A stored document that lacks what this version shows read with that value guessed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from adapters.remote_execution import postgres_worker_registry_store as store
from squadops.remote_execution import leasing
from squadops.remote_execution.workers import ConnectionGap, RefusedRevision, WorkerWindow

NOW = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)
WINDOW = {
    "start": "2026-12-24T09:00:00-05:00",
    "end": None,
    "daily": None,
    "idle_threshold_s": "300",
    "applied": "yes",
}
GAP = {
    "first_failure_at": "2026-12-24T14:50:00+00:00",
    "last_failure_at": "2026-12-24T14:58:00+00:00",
    "failures": 3,
    "last_error": "runtime_no_answer",
}


def _row(**said):
    """A live session's row as the driver returns it, with nothing said beside its status."""
    row = {
        "session_id": "wks-1",
        "worker_id": "macbook",
        "platform": "darwin-arm64",
        "tool_versions": {"fixture-editor": "1.0"},
        "operations": [{"provider": "fixture-editor", "operation": "play_scenario"}],
        "runtime_status": "online",
        "registered_at": NOW - timedelta(minutes=5),
        "last_heartbeat_at": NOW,
        "ended_at": None,
        "declared_window": None,
        "revision": None,
        "status_reason": None,
        "last_gap": None,
        "last_gap_reported_at": None,
        "stopping": None,
        "stopping_reported_at": None,
        "refused_revision": None,
        "refused_revision_reported_at": None,
    }
    assert set(said) <= set(row), sorted(set(said) - set(row))
    return {**row, **said}


def test_a_row_a_later_version_wrote_is_read_as_stored_and_its_worker_still_ruled_on():
    """Bug caught: the row read through this version's closed lists, so the read itself raises
    on a word a later version accepted."""
    session = store._session(
        _row(
            declared_window={**WINDOW, "applied": "a_later_refusal", "a_later_key": True},
            status_reason="a_later_reason",
            last_gap={**GAP, "last_error": "a_later_kind", "a_later_key": 1},
            last_gap_reported_at=NOW,
            stopping="a_later_stop",
            stopping_reported_at=NOW,
            refused_revision={
                "commit": "0" * 40,
                "reason": "a_later_refusal",
                "step": "a_later_step",
                "refused_at": "2026-12-24T14:55:00+00:00",
                "a_later_key": 1,
            },
            refused_revision_reported_at=NOW,
        )
    )

    nobody = leasing.no_worker_for("fixture-editor", "play_scenario", [session], NOW)

    assert session.window == WorkerWindow(
        "2026-12-24T09:00:00-05:00", None, None, "300", "a_later_refusal"
    )
    assert session.last_gap == ConnectionGap(
        datetime(2026, 12, 24, 14, 50, tzinfo=UTC),
        datetime(2026, 12, 24, 14, 58, tzinfo=UTC),
        3,
        "a_later_kind",
    )
    assert (session.status_reason, session.stopping) == ("a_later_reason", "a_later_stop")
    assert session.refused_revision == RefusedRevision(
        "0" * 40, "a_later_refusal", "a_later_step", datetime(2026, 12, 24, 14, 55, tzinfo=UTC)
    )
    assert leasing.health(session, NOW) == "offline"
    assert nobody.reason == (
        "macbook serves fixture-editor/play_scenario and is offline (last heard from at "
        "2026-12-24T15:00:00+00:00; macbook said it was stopping: a_later_stop)"
    )


@pytest.mark.parametrize(
    ("said", "refused"),
    [
        (
            {"declared_window": {k: v for k, v in WINDOW.items() if k != "applied"}},
            "session wks-1: its stored window lacks applied: ",
        ),
        (
            {"declared_window": {"applied": "yes"}},
            "session wks-1: its stored window lacks daily, end, idle_threshold_s, start: ",
        ),
        (
            {"declared_window": "09:00-17:00"},
            "session wks-1: its stored window is '09:00-17:00', and an object is read",
        ),
        (
            {"last_gap": {k: v for k, v in GAP.items() if k != "failures"}},
            "session wks-1: its stored connection gap lacks failures: ",
        ),
        (
            {"last_gap": [GAP]},
            "session wks-1: its stored connection gap is [",
        ),
    ],
    ids=[
        "a-window-without-whether-it-applies",
        "a-window-with-no-setting",
        "a-window-that-is-no-object",
        "a-gap-without-its-count",
        "a-gap-that-is-no-object",
    ],
)
def test_a_stored_document_without_what_this_version_reads_is_refused_by_name(said, refused):
    """Bug caught: a window shown as applied, or a gap shown with no failures, because the
    reader filled in what the row doesn't hold."""
    with pytest.raises(ValueError) as raised:
        store._session(_row(**said))

    assert str(raised.value).startswith(refused), str(raised.value)
