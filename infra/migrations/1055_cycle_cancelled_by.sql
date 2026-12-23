-- 1055_cycle_cancelled_by.sql
-- #3568 (SIP-0109 §24fg): who cancelled a cycle, written in one statement with its cancel flag, as
-- a gate decision names who decided it. The flag alone said only that somebody had. NULL on a cycle
-- nobody cancelled, and on one cancelled before this column existed. Idempotent DDL.

ALTER TABLE cycle_registry ADD COLUMN IF NOT EXISTS cancelled_by TEXT;
