-- rollback: compatible
-- document: file:journal.jsonl ignores-705dc999dc04
--
-- The deploy service's journal (SIP-0119 §3.6) gives what a failed or interrupted step found on the
-- line of the record's state, where it was a note of its own (#3870). The service before this one ignores
-- the key. The database doesn't change.
SELECT 1;
