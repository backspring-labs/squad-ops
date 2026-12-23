// What the squad profile form opens with, and the body it sends (#3681), apart from the component
// so a test can run them: tests/unit/console/test_squad_profile_form.py sends the body to the
// runtime's own profile routes.

// One agent as the routes take it. A field the API answers and the routes don't take
// (`role_label`, `display_name`) is left out: they refuse a body that holds one.
function agentEntry(agent = {}) {
  return {
    agent_id: agent.agent_id ?? '',
    role: agent.role ?? '',
    model: agent.model ?? '',
    enabled: agent.enabled ?? true,
    config_overrides: { ...agent.config_overrides },
    serves_roles: [...(agent.serves_roles ?? [])],
    skillsets: [...(agent.skillsets ?? [])],
  };
}

/** The agents the form opens with: the profile's own, or one blank. */
export function agentsFrom(profile) {
  return profile?.agents ? profile.agents.map(agentEntry) : [agentEntry()];
}

/** The body of a create or an update. It names no id: a create makes it from the name, and an
 * update has it in its path. */
export function profileRequest({ name, description, agents }) {
  return { name, description, agents: agents.map(agentEntry) };
}

/** Whether an agent's entry is complete. An enabled one says which roles it serves (SIP-0108
 * §10i): one that serves only its own names that. */
export function agentIsComplete(agent) {
  return Boolean(
    agent.agent_id && agent.role && agent.model && (!agent.enabled || agent.serves_roles.length > 0)
  );
}
