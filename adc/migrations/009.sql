-- One reviewed proposal, one originating app, at most one submission.
CREATE TABLE issue_drafts (
 id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects,
 connection_id TEXT NOT NULL REFERENCES connections,grant_id TEXT NOT NULL REFERENCES tool_grants,
 author_id TEXT NOT NULL REFERENCES agents,lead_id TEXT NOT NULL REFERENCES agents,
 search_id TEXT NOT NULL UNIQUE REFERENCES actions,
 approval_id TEXT NOT NULL UNIQUE REFERENCES approvals,action_id TEXT UNIQUE REFERENCES actions,
 title TEXT NOT NULL,revision TEXT NOT NULL UNIQUE,material TEXT NOT NULL,
 status TEXT NOT NULL,linked_issue TEXT,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL
);
CREATE INDEX draft_by_author ON issue_drafts(project_id,author_id,created_at);
CREATE INDEX draft_by_grant ON issue_drafts(grant_id,status);
PRAGMA user_version=9;
