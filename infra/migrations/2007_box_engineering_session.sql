-- 2007_box_engineering_session.sql
-- rollback: compatible
-- document: box_engineering_session_log.reasons no-shape
-- SIP-0120 §3.6, SIP-0109 §24fx (#3913): the engineering sessions on the box, as the host's side of them
-- reports their opening and closing.
--
-- Every change asked for, applied or refused, with what the refusal read. The session that is open is
-- read from the last applied row, so there is no second table to disagree with this one. The lists are
-- EngineeringSessionOperation's, ControlOutcome's and EngineeringSessionRefusal's, held equal by
-- test_campaign_schema.py.
--
-- Compatible: the table is new, and the code before this file never reads it.

CREATE TABLE IF NOT EXISTS box_engineering_session_log (
    seq             BIGINT PRIMARY KEY,
    operation       TEXT NOT NULL CHECK (operation IN ('open', 'close')),
    outcome         TEXT NOT NULL CHECK (outcome IN ('applied', 'refused')),
    session_id      TEXT NOT NULL,
    actor           TEXT NOT NULL,
    actor_role      TEXT NOT NULL,
    reason          TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    committed_at    TIMESTAMPTZ NOT NULL,
    holder          TEXT,
    ends_at         TIMESTAMPTZ,
    refusal         TEXT CHECK (refusal IN (
        'session_open', 'session_over', 'reserved_campaign_live', 'deploy_holds_the_box',
        'not_session_holder', 'conflicting_idempotency_key')),
    reasons         JSONB NOT NULL DEFAULT '[]'::jsonb,
    CHECK ((operation = 'open') = (holder IS NOT NULL)),
    CHECK ((operation = 'open') = (ends_at IS NOT NULL)),
    CHECK ((outcome = 'refused') = (refusal IS NOT NULL))
);

-- A session is opened once: its end never moves, and one that is over isn't opened again.
CREATE UNIQUE INDEX IF NOT EXISTS box_engineering_session_opened_once
    ON box_engineering_session_log (session_id)
    WHERE operation = 'open' AND outcome = 'applied';
