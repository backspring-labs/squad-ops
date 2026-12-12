-- 1053_squad_profile_seed_agents.sql
-- #3504: the agents the config file declared for a profile when the registry last took them from
-- it (at its seed, or when a later start applied the file's change). A start compares the
-- registered agents with these: the same means nobody edited the profile in the registry, so a
-- change in the file is applied; different means a person edited it, and the file's change is
-- left for a person. NULL is a profile seeded before this column, filled at the first start that
-- finds the registry and the file agreeing.
-- All DDL is idempotent.

ALTER TABLE squad_profiles_seed_log ADD COLUMN IF NOT EXISTS seeded_agents JSONB;
