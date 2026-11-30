-- 1052_deploy_record_engine.sql
-- #3340 (SIP-0113 §10af): a deploy record names the inference engine as it runs. Its image, its
-- whole command line (TensorFold 0.6.6 reports no configuration of its own, so the command line
-- is what it serves), the recipe that command line is exactly, and the ids it lists.
--
-- Production's single-stream recipe and its `--parallel 2` candidate share a served id and an
-- image, so a record of images alone couldn't tell them apart.
--
-- NULL is a deploy on no switched engine (Ollama's compose service), or a record written before.

ALTER TABLE IF EXISTS deploy_records ADD COLUMN IF NOT EXISTS engine JSONB;
