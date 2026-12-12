-- 2204_cycle_ends_cycle_cancelled.sql
-- #3265 (SIP-0109 §24ey): a cycle cancelled while none of its runs is queued or running ends
-- `cycle_cancelled`, recorded by the cancel path. 1670's CHECK list is CycleStopReason's values, and
-- a table it already created keeps its old list (1696, 2003, 2202 and 2203 each replaced it), so the
-- list is replaced again here. Held equal to CycleStopReason by tests/unit/cycles/test_cycle_ends.py,
-- which reads the latest list. Idempotent DDL.

ALTER TABLE cycle_ends DROP CONSTRAINT IF EXISTS cycle_ends_stopped_because_check;
ALTER TABLE cycle_ends ADD CONSTRAINT cycle_ends_stopped_because_check CHECK (stopped_because IN ('sequence_completed', 'single_workload_ended', 'run_failed', 'run_cancelled', 'run_paused', 'run_not_terminal', 'plan_rejected', 'gate_rejected', 'revision_unavailable', 'gate_decision_unrecognized', 'gate_failed', 'gate_input_unavailable', 'criteria_not_checkable', 'skill_stopped', 'cycle_cancelled'));
