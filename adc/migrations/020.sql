-- Only the operator can pin a gateway. Registration alone grants no alert access.
CREATE TABLE gemini_bindings (
  agent_id TEXT PRIMARY KEY REFERENCES agents,
  project_id TEXT NOT NULL REFERENCES projects,
  executor_id TEXT NOT NULL REFERENCES agents,
  credential_id TEXT UNIQUE NOT NULL REFERENCES credentials(id),
  bound_at INTEGER NOT NULL,
  CHECK(agent_id<>executor_id)
);
PRAGMA user_version=20;
