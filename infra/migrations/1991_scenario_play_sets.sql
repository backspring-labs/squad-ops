-- 1991_scenario_play_sets.sql
-- SIP-0113 §10ai (#3535): the held-out play sets a reviewer registers by digest, and the owner's
-- approval of one for a Campaign. No scenario's content is here: a set holds opaque ids and
-- digests. A set never changes, a Campaign has one approval, and an approval changes once, when
-- the owner has ruled on the exercise.

CREATE TABLE IF NOT EXISTS scenario_play_sets (
    digest TEXT PRIMARY KEY CHECK (digest ~ '^[0-9a-f]{64}$'),
    project_id TEXT NOT NULL,
    scenarios JSONB NOT NULL,
    registered_by TEXT NOT NULL,
    registered_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS scenario_play_approvals (
    campaign_id TEXT PRIMARY KEY,
    set_digest TEXT NOT NULL REFERENCES scenario_play_sets (digest),
    project_id TEXT NOT NULL,
    exercise TEXT NOT NULL CHECK (exercise <> ''),
    per_increment INTEGER NOT NULL CHECK (per_increment >= 1),
    repeats INTEGER NOT NULL CHECK (repeats >= 0),
    machine_plays INTEGER NOT NULL CHECK (machine_plays >= 0),
    approved_by TEXT NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL,
    ruled_by TEXT,
    ruled_at TIMESTAMPTZ,
    CHECK ((ruled_by IS NULL) = (ruled_at IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_scenario_play_approvals_project
    ON scenario_play_approvals (project_id, approved_at);
