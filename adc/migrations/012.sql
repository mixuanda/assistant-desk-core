-- Daily previews are local. A channel request carries its own immutable approved text.
CREATE TABLE channel_reports (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, connection_id TEXT NOT NULL REFERENCES connections,
 day TEXT NOT NULL, zone TEXT NOT NULL, boundary TEXT NOT NULL, channel TEXT NOT NULL,
 actor_identity TEXT NOT NULL, fingerprint TEXT NOT NULL, requested_by TEXT NOT NULL REFERENCES users,
 action_id TEXT NOT NULL UNIQUE REFERENCES actions, created_at INTEGER NOT NULL
);
CREATE INDEX channel_day ON channel_reports(project_id,connection_id,day);
CREATE INDEX readback_checks ON events(project_id,json_extract(data,'$.action_id'),seq)
 WHERE type='reply.checked';
PRAGMA user_version=12;
