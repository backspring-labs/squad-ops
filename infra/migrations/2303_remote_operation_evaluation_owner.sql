-- 2303_remote_operation_evaluation_owner.sql
-- SIP-0113 §10aj (#3535): a remote operation may be a reviewer's evaluation's, as it may be a
-- cycle's. Its origin names the evaluation. What it plays and finds is held out: its request's
-- scenario is replaced by its digest when it has a result, and the result by whether it ran once
-- the evaluation has recorded it.

CREATE INDEX IF NOT EXISTS ix_remote_operations_by_evaluation
    ON remote_operations ((origin ->> 'evaluation_id'), created_at)
    WHERE origin ? 'evaluation_id';

ALTER TABLE remote_operation_cancelled_owners
    DROP CONSTRAINT IF EXISTS remote_operation_cancelled_owners_owner_key_check;
ALTER TABLE remote_operation_cancelled_owners
    ADD CONSTRAINT remote_operation_cancelled_owners_owner_key_check
    CHECK (owner_key IN ('cycle_id', 'campaign_id', 'evaluation_id'));
