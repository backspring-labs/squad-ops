-- 1810_project_update.sql
-- SIP-0112 E.4.5 (#2709): a version-preconditioned update of a Project Record's descriptive fields,
-- an event of its record. The operation CHECK list on project_record_events is replaced whole once
-- more (1809 last), with `update` added. Held to what the registry writes by
-- tests/unit/projects/test_project_registry_schema.py, which reads the last list. Idempotent DDL.

ALTER TABLE project_record_events DROP CONSTRAINT IF EXISTS project_record_events_operation_check;
ALTER TABLE project_record_events ADD CONSTRAINT project_record_events_operation_check
    CHECK (operation IN (
        'seed', 'register', 'validate', 'configure', 'baseline', 'owner_decision', 'contribute',
        'sync', 'contribution_state', 'initialize', 'archive', 'restore', 'update'
    ));
