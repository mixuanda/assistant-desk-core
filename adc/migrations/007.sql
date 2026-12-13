-- Preserve existing jobs. A delivery revision is immutable across retries.
ALTER TABLE tasks ADD COLUMN review_level TEXT NOT NULL DEFAULT 'none';
ALTER TABLE tasks ADD COLUMN criteria TEXT;
ALTER TABLE tasks ADD COLUMN lead_id TEXT REFERENCES agents;
ALTER TABLE tasks ADD COLUMN composite INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tasks ADD COLUMN revision TEXT;
ALTER TABLE approvals ADD COLUMN revision TEXT;
ALTER TABLE approvals ADD COLUMN service TEXT;
ALTER TABLE agents ADD COLUMN service_id TEXT;
CREATE TABLE submissions (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
 task_id TEXT NOT NULL REFERENCES tasks, run_id TEXT NOT NULL UNIQUE REFERENCES runs,
 artifact TEXT NOT NULL, material TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX task_submissions ON submissions(task_id, created_at);
CREATE UNIQUE INDEX independent_votes ON approvals(task_id,revision,service)
 WHERE kind='delivery' AND status='approved';
DROP INDEX session_mutex;
CREATE UNIQUE INDEX session_mutex ON tasks(session_id) WHERE status IN
 ('blocked','awaiting_approval','queued','dispatched','accepted','running','cancelling','awaiting_review');
PRAGMA user_version=7;
