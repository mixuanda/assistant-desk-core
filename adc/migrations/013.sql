-- Optional coordinated replies use the original connector. Multiple phases may share an operation.
CREATE TABLE coordination (
 project_id TEXT NOT NULL REFERENCES projects, task_id TEXT PRIMARY KEY REFERENCES tasks,
 connection_id TEXT NOT NULL REFERENCES connections, identity TEXT NOT NULL, boundary TEXT NOT NULL,
 ready INTEGER NOT NULL DEFAULT 0, stopped INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
);
ALTER TABLE actions ADD COLUMN update_task_id TEXT REFERENCES tasks;
ALTER TABLE actions ADD COLUMN phase TEXT CHECK(phase IN ('understanding','plan','delivery'));
CREATE INDEX updates_by_task ON actions(update_task_id,phase);
CREATE UNIQUE INDEX unique_sent_phase ON actions(update_task_id,phase)
 WHERE update_task_id IS NOT NULL AND status NOT IN ('rejected','cancelled','not_applied','failed');
PRAGMA user_version=13;
