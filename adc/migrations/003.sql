-- A grant generation controls both execution and visibility of each delegated result.
CREATE TABLE tool_grants (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
 agent_id TEXT NOT NULL REFERENCES agents, connection_id TEXT NOT NULL REFERENCES connections,
 operations TEXT NOT NULL, granted_by TEXT NOT NULL REFERENCES users,
 created_at INTEGER NOT NULL, revoked_at INTEGER
);
CREATE UNIQUE INDEX one_active_grant ON tool_grants(agent_id,connection_id) WHERE revoked_at IS NULL;
ALTER TABLE actions ADD COLUMN grant_id TEXT REFERENCES tool_grants(id);
CREATE INDEX delegated_actions ON actions(grant_id,status);
PRAGMA user_version=3;
