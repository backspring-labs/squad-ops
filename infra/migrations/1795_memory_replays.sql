-- 1795_memory_replays.sql
-- SIP-0110 §5au (#3205, the 2.10 plan's item 9): a replay an API client asked for, kept by the store
-- instead of a directory on the box that ran it. One row per replay: the manifest it was frozen with
-- (inside the body, never rewritten), who asked, how it ended and its records. `state` and
-- `settled_at` are columns so the startup sweep finds what a dead process left running, and so a
-- replay settles once: the settling UPDATE is guarded on `state = 'running'`. The body is `json`,
-- which keeps its keys as written.

CREATE TABLE IF NOT EXISTS memory_replays (
    replay_id      TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    requested_by   TEXT NOT NULL,
    requested_at   TIMESTAMPTZ NOT NULL,
    state          TEXT NOT NULL CHECK (state IN ('running', 'completed', 'interrupted', 'failed')),
    settled_at     TIMESTAMPTZ,
    replay_body    JSON NOT NULL,
    recorded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS memory_replays_project ON memory_replays (project_id, requested_at);
CREATE INDEX IF NOT EXISTS memory_replays_running ON memory_replays (state) WHERE state = 'running';
