-- 2304_remote_worker_reports.sql
-- SIP-0117 R5.62 (#3533, part 1): what a worker reports beside its status.
--
-- A session's row gains what its worker registers (the window its owner declared, and the
-- commit it runs from) and what its heartbeats say (why its status isn't simply ready, the
-- last connection gap, and that it is stopping). Field semantics mirror
-- src/squadops/remote_execution/workers.py (WorkerSession).
--
-- Every column is nullable and none has a default: a session written before this, and one
-- written by a runtime built before it, says none of these, and reads as saying none.
-- Enum-shaped columns carry CHECK constraints matching the vocabularies in code (D3;
-- tests/unit/remote_execution/test_migration_vocabularies.py):
--   status_reason  StatusReason
--   stopping       StopReason

-- The window as the worker registered it: its four settings as written, and whether the worker
-- applies them. "window" is a reserved word, so the column says whose it is.
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS declared_window JSONB;

-- The full commit the worker runs from, as whatever started it stated it.
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS revision TEXT;

ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS status_reason TEXT;
ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_status_reason_check;
ALTER TABLE remote_worker_sessions ADD CONSTRAINT remote_worker_sessions_status_reason_check
    CHECK (status_reason IN ('tool_unreachable', 'tool_not_ready', 'tool_not_reset'));

-- The last connection gap a heartbeat carried, and when the runtime received it. The runtime's
-- log keeps each one (remote_worker_connection_gap).
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS last_gap JSONB;
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS last_gap_reported_at TIMESTAMPTZ;

-- The worker said it was stopping, why, and when the runtime received that.
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS stopping TEXT;
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS stopping_reported_at TIMESTAMPTZ;
ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_stopping_check;
ALTER TABLE remote_worker_sessions ADD CONSTRAINT remote_worker_sessions_stopping_check
    CHECK (stopping IN ('drained', 'signal'));

-- A gap and a stop each come with when they were received, or not at all.
ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_last_gap_reported_check;
ALTER TABLE remote_worker_sessions ADD CONSTRAINT remote_worker_sessions_last_gap_reported_check
    CHECK ((last_gap IS NULL) = (last_gap_reported_at IS NULL));
ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_stopping_reported_check;
ALTER TABLE remote_worker_sessions ADD CONSTRAINT remote_worker_sessions_stopping_reported_check
    CHECK ((stopping IS NULL) = (stopping_reported_at IS NULL));
