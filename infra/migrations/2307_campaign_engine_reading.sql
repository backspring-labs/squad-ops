-- 2307_campaign_engine_reading.sql
-- rollback: restore
-- document: campaigns.policy refuses-84cfaf0890f8
-- SIP-0109 §24fv (#3541): a Campaign whose policy keeps the inference engine to itself has the
-- engine's own counts on its record. One record-only control-log operation, 'engine_reading'. The
-- CHECK list is the Python enum's values (ControlOperation), held equal by test_campaign_schema.py;
-- it is replaced whole, by name, so re-applying is a no-op.
--
-- Restore: the schema would do, since the list only gets longer. The rows wouldn't. The code before
-- this file can't read a campaign that asked for the engine, in its policy or its log, and a revision
-- that was verified can be found bad after such a campaign has run. So a rollback over this file puts
-- the backup back, by the owner's word.

ALTER TABLE campaign_control_log DROP CONSTRAINT IF EXISTS campaign_control_log_operation_check;
ALTER TABLE campaign_control_log ADD CONSTRAINT campaign_control_log_operation_check
    CHECK (operation IN (
        'create', 'start', 'pause', 'resume', 'abort', 'submit', 'rule', 'decide', 'promote',
        'mark_launched', 'classify', 'ruling_overdue', 'lease_acquire', 'lease_release',
        'launch_blocked', 'launch_unblocked', 'launch_refused', 'escalation_opened',
        'escalation_closed', 'escalation_answered', 'rebind', 'instruct', 'branch_rebased',
        'review_pushed', 'contribution_failed', 'goal_delegation_granted',
        'contribution_dismissed', 'equipment_pinned', 'equipment_changed',
        'equipment_transition', 'engine_reading'));
