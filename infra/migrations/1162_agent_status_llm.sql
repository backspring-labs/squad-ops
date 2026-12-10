-- 1162_agent_status_llm.sql
-- #3261: an agent says, in its heartbeat, which LLM its own port binds and which models it lists.
--
-- Each agent binds its LLM adapter itself when its process starts, from its own container's
-- configuration. A cycle's model check read only the runtime's own port, so an agent built or
-- recreated with another endpoint, or left on an old one after an engine switch, passed creation
-- and failed at its first generation. A cycle's creation now reads this column for each agent its
-- squad profile names.
--
-- The object is {provider, endpoint, models, listing_error}; models is null when the agent
-- couldn't list them. NULL is an agent that has not said: one built before agents reported it.
-- Both warn at creation, never block: only a listing blocks (SIP-0095 §6.2, §15a).

ALTER TABLE IF EXISTS agent_status ADD COLUMN IF NOT EXISTS llm JSONB;
