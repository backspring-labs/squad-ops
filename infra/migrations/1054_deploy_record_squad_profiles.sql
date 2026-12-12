-- 1054_deploy_record_squad_profiles.sql
-- #3504: a deploy record names each registered squad profile's version and snapshot ref, as the
-- registry held it when the deploy was recorded. A profile is seeded from the config file and may
-- be edited in the registry, so the file a deploy was built from doesn't say which version ran.
-- The snapshot ref is the one a cycle stores (`squad_profile_snapshot_ref`), so a cycle's squad
-- can be matched to the deploy's.
--
-- NULL is a record written before this column.

ALTER TABLE IF EXISTS deploy_records ADD COLUMN IF NOT EXISTS squad_profiles JSONB;
