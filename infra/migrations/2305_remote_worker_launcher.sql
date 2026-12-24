-- 2305_remote_worker_launcher.sql
-- SIP-0117 R5.64 (#3533, part 3): what a worker run by its launcher adds to its reports.
--
-- A worker outside the window its owner lends the machine in says so, and a worker says for its
-- launcher which revision the launcher was given and doesn't run. Field semantics mirror
-- src/squadops/remote_execution/workers.py (WorkerSession, RefusedRevision).
--
-- Both columns are nullable and have no default, as 2304's are. The CHECK list below replaces
-- 2304's and is the vocabulary in code (D3;
-- tests/unit/remote_execution/test_migration_vocabularies.py):
--   status_reason  StatusReason

ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_status_reason_check;
ALTER TABLE remote_worker_sessions ADD CONSTRAINT remote_worker_sessions_status_reason_check
    CHECK (status_reason IN (
        'tool_unreachable', 'tool_not_ready', 'tool_not_reset', 'outside_window'));

-- The last revision the worker's launcher refused: its commit, why, at which step and when. The
-- runtime's log keeps each one (remote_worker_refused_revision).
ALTER TABLE remote_worker_sessions ADD COLUMN IF NOT EXISTS refused_revision JSONB;
ALTER TABLE remote_worker_sessions
    ADD COLUMN IF NOT EXISTS refused_revision_reported_at TIMESTAMPTZ;
ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_refused_revision_reason_check;
ALTER TABLE remote_worker_sessions
    ADD CONSTRAINT remote_worker_sessions_refused_revision_reason_check
    CHECK (refused_revision->>'reason' IN ('not_on_main', 'failed_to_prepare', 'failed_to_start'));

-- A refused revision comes with when it was received, or not at all.
ALTER TABLE remote_worker_sessions
    DROP CONSTRAINT IF EXISTS remote_worker_sessions_refused_revision_reported_check;
ALTER TABLE remote_worker_sessions
    ADD CONSTRAINT remote_worker_sessions_refused_revision_reported_check
    CHECK ((refused_revision IS NULL) = (refused_revision_reported_at IS NULL));
