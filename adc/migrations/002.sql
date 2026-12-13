-- Preserve the session for every attempt even after a task starts a new session.
ALTER TABLE runs ADD COLUMN session_id TEXT REFERENCES sessions(id);
UPDATE runs SET session_id = COALESCE(
 (SELECT e.session_id FROM events e WHERE e.task_id=runs.task_id AND e.type='task.dispatched'
  AND json_extract(e.data, '$.run_id')=runs.id LIMIT 1),
 (SELECT session_id FROM tasks WHERE tasks.id=runs.task_id)
);
CREATE INDEX run_sessions ON runs(session_id);
CREATE TRIGGER require_run_session BEFORE INSERT ON runs
WHEN NEW.session_id IS NULL
BEGIN
 SELECT RAISE(ABORT,'Missing execution session');
END;
PRAGMA user_version=2;
