-- A coordinator verifies clearance evidence separately from the founder's retry gate.
CREATE TABLE followups (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, task_id TEXT NOT NULL REFERENCES tasks,
 kind TEXT NOT NULL CHECK(kind IN ('internal','owner_action','owner_review')),
 lead_id TEXT REFERENCES agents, owner_id TEXT REFERENCES users,
 reason TEXT NOT NULL, impact TEXT NOT NULL, attempted TEXT NOT NULL, resolver TEXT NOT NULL,
 entry TEXT NOT NULL, clear_when TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
 original_session TEXT NOT NULL REFERENCES sessions, original_run TEXT REFERENCES runs,
 revision TEXT REFERENCES submissions,
 created_by TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 CHECK((kind='internal' AND owner_id IS NULL AND lead_id IS NOT NULL)
 OR (kind<>'internal' AND owner_id IS NOT NULL AND lead_id IS NULL))
);
CREATE UNIQUE INDEX open_internal ON followups(task_id) WHERE kind='internal' AND status NOT IN ('closed','withdrawn');
CREATE UNIQUE INDEX open_personal ON followups(task_id,kind,owner_id) WHERE owner_id IS NOT NULL AND status NOT IN ('closed','withdrawn');
CREATE INDEX project_followups ON followups(project_id,status,owner_id,lead_id);
CREATE TABLE followup_steps (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, item_id TEXT NOT NULL REFERENCES followups,
 version INTEGER NOT NULL, kind TEXT NOT NULL, recorded_by TEXT NOT NULL, note TEXT NOT NULL,
 at INTEGER NOT NULL, snapshot TEXT NOT NULL, UNIQUE(item_id,version)
);
CREATE TABLE release_decisions (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, task_id TEXT NOT NULL REFERENCES tasks,
 revision TEXT NOT NULL REFERENCES submissions, purpose TEXT NOT NULL CHECK(purpose IN ('merge','publish','send')),
 target TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision IN ('allow','deny','revoke')),
 decided_by TEXT NOT NULL REFERENCES users, decided_at INTEGER NOT NULL, note TEXT NOT NULL,
 previous TEXT REFERENCES release_decisions
);
CREATE INDEX task_release_decisions ON release_decisions(project_id,task_id,revision,purpose);
PRAGMA user_version=11;
