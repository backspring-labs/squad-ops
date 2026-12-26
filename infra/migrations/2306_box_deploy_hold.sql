-- 2306_box_deploy_hold.sql
-- rollback: compatible
-- SIP-0119 §3.2 and §3.5, SIP-0109 §24fu (#3532): a deploy's hold on the box, and a deploy
-- record's verifications.
--
-- The box's one lease row may now be held by a deploy: with the deploy service's own record id and
-- when the hold is overdue, and with no expiry and no campaign. The hold is provisional until
-- confirmed_at says when the runs were read again and none was left. The holder's CHECK list is
-- LeaseHolder's values, held equal by test_campaign_schema.py. Constraints are replaced by name, so
-- re-applying is a no-op.
--
-- Compatible: the columns are nullable and the tables are new, so the code before this file reads
-- every row it can write itself. It doesn't know a lease whose holder is 'deploy', and refuses to
-- read it, which starts nothing.

ALTER TABLE box_lease ADD COLUMN IF NOT EXISTS deploy_id TEXT;
ALTER TABLE box_lease ADD COLUMN IF NOT EXISTS overdue_at TIMESTAMPTZ;
ALTER TABLE box_lease ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMPTZ;

ALTER TABLE box_lease DROP CONSTRAINT IF EXISTS box_lease_holder_check;
ALTER TABLE box_lease ADD CONSTRAINT box_lease_holder_check
    CHECK (holder IN ('squad', 'supervisor', 'operator', 'deploy'));

-- 2005's: every lease but the squad's carried an expiry. A deploy's doesn't.
ALTER TABLE box_lease DROP CONSTRAINT IF EXISTS box_lease_expiry_check;
ALTER TABLE box_lease ADD CONSTRAINT box_lease_expiry_check
    CHECK ((holder IN ('supervisor', 'operator')) = (expires_at IS NOT NULL));

ALTER TABLE box_lease DROP CONSTRAINT IF EXISTS box_lease_operator_campaign_check;
ALTER TABLE box_lease ADD CONSTRAINT box_lease_operator_campaign_check
    CHECK (holder NOT IN ('operator', 'deploy') OR campaign_id IS NULL);

-- A deploy's hold, and only one, names its deploy and says when it is overdue.
ALTER TABLE box_lease DROP CONSTRAINT IF EXISTS box_lease_deploy_check;
ALTER TABLE box_lease ADD CONSTRAINT box_lease_deploy_check
    CHECK ((holder = 'deploy') = (deploy_id IS NOT NULL)
       AND (holder = 'deploy') = (overdue_at IS NOT NULL)
       AND (holder = 'deploy' OR confirmed_at IS NULL));

-- Every change the deploy service asks for, applied or refused, with what the refusal read. The
-- lists are DeployHoldOperation's, ControlOutcome's and DeployHoldRefusal's.
CREATE TABLE IF NOT EXISTS box_deploy_hold_log (
    seq             BIGINT PRIMARY KEY,
    operation       TEXT NOT NULL CHECK (operation IN ('acquire', 'confirm', 'release')),
    outcome         TEXT NOT NULL CHECK (outcome IN ('applied', 'refused')),
    deploy_id       TEXT NOT NULL,
    actor           TEXT NOT NULL,
    actor_role      TEXT NOT NULL,
    reason          TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    committed_at    TIMESTAMPTZ NOT NULL,
    overdue_at      TIMESTAMPTZ,
    supersedes      TEXT,
    held_since      TIMESTAMPTZ,
    refusal         TEXT CHECK (refusal IN (
        'run_in_flight', 'campaign_live', 'box_held', 'not_hold_holder',
        'conflicting_idempotency_key')),
    reasons         JSONB NOT NULL DEFAULT '[]'::jsonb,
    CHECK ((operation = 'acquire') = (overdue_at IS NOT NULL)),
    CHECK (operation = 'acquire' OR supersedes IS NULL),
    CHECK ((held_since IS NOT NULL) =
           (operation = 'confirm' OR (operation = 'acquire' AND outcome = 'applied'))),
    CHECK ((outcome = 'refused') = (refusal IS NOT NULL))
);

-- What a deploy verifier said of a deploy record: whether what runs is what the record says. The
-- newest row is the record's verification, and deploy_records itself is never rewritten. deploy_id
-- is the runtime's own (deploy_records.deploy_id), and record is the deploy service's record id. The
-- result list is VerificationResult's. No foreign key: 1051 keeps none on a deploy_id either.
CREATE TABLE IF NOT EXISTS deploy_verifications (
    seq             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    deploy_id       TEXT NOT NULL,
    result          TEXT NOT NULL CHECK (result IN ('matched', 'not_matched')),
    verifier        TEXT NOT NULL,
    verifier_role   TEXT NOT NULL,
    verified_at     TIMESTAMPTZ NOT NULL,
    record          TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    recorded_by     TEXT NOT NULL,
    recorded_at     TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS deploy_verifications_by_deploy
    ON deploy_verifications (deploy_id, seq DESC);
