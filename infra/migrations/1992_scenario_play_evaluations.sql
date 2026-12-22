-- 1992_scenario_play_evaluations.sql
-- SIP-0113 §10ak (#3535): a reviewer's held-out evaluation of a played product, and each of its
-- plays with its evidence. Tables of their own, never rows of scenario_evaluations: those are a
-- suite's readings of a cycle, and every package built from them would read a play as one.
-- The evidence holds what a scenario expected and observed, so it is held out like
-- scenario_evidence: read under scenarios:review, and purged at the line's cut.

CREATE TABLE IF NOT EXISTS scenario_play_evaluations (
    evaluation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('commissioning', 'standalone')),
    set_digest TEXT NOT NULL REFERENCES scenario_play_sets (digest),
    commit TEXT NOT NULL CHECK (commit ~ '^[0-9a-f]{40}$'),
    tree_identity TEXT NOT NULL,
    planned JSONB NOT NULL,
    requested_by TEXT NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL,
    campaign_id TEXT,
    increment_id TEXT,
    retry_of TEXT REFERENCES scenario_play_evaluations (evaluation_id),
    reason TEXT NOT NULL DEFAULT '',
    ended_at TIMESTAMPTZ,
    CHECK ((kind = 'commissioning') = (campaign_id IS NOT NULL AND increment_id IS NOT NULL)),
    CHECK (retry_of IS NULL OR (kind = 'commissioning' AND reason <> ''))
);

-- One evaluation of a Project runs at a time, so what a request was counted against stands.
CREATE UNIQUE INDEX IF NOT EXISTS uq_scenario_play_evaluations_running
    ON scenario_play_evaluations (project_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_scenario_play_evaluations_project
    ON scenario_play_evaluations (project_id, requested_at);

CREATE TABLE IF NOT EXISTS scenario_held_out_plays (
    evaluation_id TEXT NOT NULL REFERENCES scenario_play_evaluations (evaluation_id),
    scenario_id TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('passed', 'not_passed', 'incomplete', 'not_run')),
    not_run TEXT,
    ended_at TIMESTAMPTZ NOT NULL,
    evidence JSONB,
    PRIMARY KEY (evaluation_id, scenario_id),
    CHECK ((outcome = 'not_run') = (not_run IS NOT NULL))
);
