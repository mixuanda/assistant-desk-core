-- Organization inventory stays outside task, inbox, event and execution tables.
CREATE TABLE shadow_sources (
 project_id TEXT NOT NULL REFERENCES projects,
 source TEXT NOT NULL, issuer TEXT NOT NULL, captured_at INTEGER NOT NULL,
 received_at INTEGER NOT NULL, fingerprint TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
 PRIMARY KEY(project_id,source)
);
CREATE TABLE shadow_items (
 project_id TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL, kind TEXT NOT NULL,
 state TEXT NOT NULL, case_ref TEXT, session_ref TEXT, parent_ref TEXT, bindings TEXT NOT NULL,
 present INTEGER NOT NULL CHECK(present IN (0,1)),
 last_change INTEGER NOT NULL, change TEXT NOT NULL, prior_state TEXT,
 PRIMARY KEY(project_id,source,ref),
 FOREIGN KEY(project_id,source) REFERENCES shadow_sources(project_id,source)
);
CREATE INDEX shadow_changes ON shadow_items(project_id,source,last_change,ref);
CREATE INDEX shadow_cases ON shadow_items(project_id,case_ref,source,ref);
CREATE TABLE shadow_history (
 project_id TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL, revision INTEGER NOT NULL,
 change TEXT NOT NULL, captured_at INTEGER NOT NULL, data TEXT NOT NULL,
 PRIMARY KEY(project_id,source,ref,revision),
 FOREIGN KEY(project_id,source) REFERENCES shadow_sources(project_id,source)
);
CREATE TABLE shadow_checks (
 project_id TEXT NOT NULL, source TEXT NOT NULL, revision INTEGER NOT NULL,
 captured_at INTEGER NOT NULL, received_at INTEGER NOT NULL, fingerprint TEXT NOT NULL,
 data TEXT NOT NULL,
 PRIMARY KEY(project_id,source,revision),
 FOREIGN KEY(project_id,source) REFERENCES shadow_sources(project_id,source)
);

-- An explicitly stopped source can hand over one new item. A reference cannot
-- be reused across projects or after release, even with a different generation.
CREATE TABLE pilots (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
 source TEXT NOT NULL, source_ref TEXT NOT NULL UNIQUE, generation TEXT NOT NULL UNIQUE,
 fingerprint TEXT NOT NULL, snapshot TEXT NOT NULL, expires_at INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('reserved','active','released','returned')),
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, return_hash TEXT, data TEXT, paused_at INTEGER
);
CREATE INDEX project_pilots ON pilots(project_id,created_at);
ALTER TABLE tasks ADD COLUMN pilot_id TEXT REFERENCES pilots;
CREATE INDEX pilot_tasks ON tasks(pilot_id) WHERE pilot_id IS NOT NULL;
PRAGMA user_version=21;
