-- Triage is local. It grants no permission to post or start a task.
ALTER TABLE incoming ADD COLUMN decision TEXT;
ALTER TABLE incoming ADD COLUMN decision_note TEXT;
ALTER TABLE incoming ADD COLUMN decided_by TEXT;
ALTER TABLE incoming ADD COLUMN decided_at INTEGER;
ALTER TABLE incoming ADD COLUMN first_action TEXT REFERENCES actions;
ALTER TABLE incoming ADD COLUMN reply_action TEXT REFERENCES actions;
CREATE INDEX first_activity ON incoming(first_action) WHERE first_action IS NOT NULL;
CREATE INDEX inbox_by_status ON incoming(project_id,status);
CREATE INDEX question_reply ON incoming(reply_action) WHERE reply_action IS NOT NULL;
-- A definitely unsent reply can be rewritten. An ambiguous send stays linked.
CREATE TRIGGER reopen_question AFTER UPDATE OF status ON actions
 WHEN NEW.status IN ('rejected','cancelled','not_applied')
 BEGIN
  UPDATE incoming SET status='pending',reply_action=NULL
   WHERE reply_action=NEW.id AND status='reply_pending';
 END;
PRAGMA user_version=8;
