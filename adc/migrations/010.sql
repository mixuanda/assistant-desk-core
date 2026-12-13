-- Human planning is independent of execution timeouts and lease expiry.
ALTER TABLE tasks ADD COLUMN due_at INTEGER;
ALTER TABLE tasks ADD COLUMN eta_at INTEGER;
ALTER TABLE tasks ADD COLUMN estimate TEXT;
ALTER TABLE tasks ADD COLUMN goal TEXT;
ALTER TABLE tasks ADD COLUMN goal_key TEXT;
ALTER TABLE tasks ADD COLUMN scope TEXT;
ALTER TABLE tasks ADD COLUMN plan_version INTEGER NOT NULL DEFAULT 1;
CREATE INDEX task_titles ON tasks(project_id,title COLLATE NOCASE);
CREATE INDEX task_goals ON tasks(project_id,goal_key) WHERE goal_key IS NOT NULL;
CREATE INDEX business_deadlines ON tasks(project_id,ownership,due_at);

CREATE TABLE task_watches (
 project_id TEXT NOT NULL REFERENCES projects, user_id TEXT NOT NULL REFERENCES users,
 task_id TEXT NOT NULL REFERENCES tasks, last_seq INTEGER NOT NULL,
 watched_at INTEGER NOT NULL, seen_at INTEGER NOT NULL, PRIMARY KEY(project_id,user_id,task_id)
);
CREATE TABLE quota_samples (
 id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects, agent_id TEXT NOT NULL REFERENCES agents,
 observed_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,unit TEXT NOT NULL,remaining REAL,consumed REAL,
 reference TEXT NOT NULL, recorded_by TEXT NOT NULL,created_at INTEGER NOT NULL
);
CREATE INDEX recent_quota ON quota_samples(project_id,agent_id,observed_at DESC);
CREATE TABLE source_links (
 project_id TEXT NOT NULL REFERENCES projects,task_id TEXT PRIMARY KEY REFERENCES tasks,
 connection_id TEXT NOT NULL REFERENCES connections,issue TEXT NOT NULL, linked_by TEXT NOT NULL,
 created_at INTEGER NOT NULL
);
CREATE INDEX observed_issues ON incoming(connection_id,json_extract(source_json,'$.issue'),at)
 WHERE kind LIKE 'issue.%';
CREATE INDEX upstream_reads ON actions(connection_id,operation,status,updated_at);
PRAGMA user_version=10;
