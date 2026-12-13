-- The ledger, queue and delivery outbox share the caller's transaction.
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE users (
 id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL,
 admin INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
);
CREATE TABLE projects (
 id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, automation INTEGER NOT NULL DEFAULT 0,
 policy TEXT NOT NULL DEFAULT '{}', created_at INTEGER NOT NULL
);
CREATE TABLE members (
 project_id TEXT NOT NULL REFERENCES projects, user_id TEXT NOT NULL REFERENCES users,
 role TEXT NOT NULL, PRIMARY KEY(project_id,user_id)
);
CREATE TABLE credentials (
 hash TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL,
 project_id TEXT REFERENCES projects, scopes TEXT NOT NULL, label TEXT NOT NULL,
 expires_at INTEGER NOT NULL, created_at INTEGER NOT NULL, revoked_at INTEGER, last_used INTEGER,
 family TEXT, client_id TEXT
);
CREATE INDEX credential_actor ON credentials(subject,kind);
CREATE TABLE workers (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, name TEXT NOT NULL, kind TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 1, capacity INTEGER NOT NULL, labels TEXT NOT NULL,
 resources TEXT NOT NULL DEFAULT '{}', adapters TEXT NOT NULL DEFAULT '[]',
 created_at INTEGER NOT NULL, heartbeat INTEGER, UNIQUE(project_id,name)
);
CREATE TABLE connections (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, name TEXT NOT NULL, provider TEXT NOT NULL,
 boundary TEXT NOT NULL, auth TEXT NOT NULL, config TEXT NOT NULL, encrypted TEXT,
 status TEXT NOT NULL, identity TEXT, tested_at INTEGER, expires_at INTEGER,
 diagnostic TEXT, created_at INTEGER NOT NULL, UNIQUE(project_id,name)
);
CREATE TABLE agents (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, name TEXT NOT NULL,
 provider TEXT NOT NULL, role TEXT NOT NULL, boundary TEXT NOT NULL, account TEXT NOT NULL,
 capabilities TEXT NOT NULL, models TEXT NOT NULL, adapter TEXT NOT NULL,
 worker_id TEXT REFERENCES workers, connection_id TEXT REFERENCES connections,
 permissions TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
 last_seen INTEGER, created_at INTEGER NOT NULL, UNIQUE(project_id,name)
);
CREATE TABLE sessions (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, agent_id TEXT NOT NULL REFERENCES agents,
 worker_id TEXT REFERENCES workers, external_id TEXT, link TEXT, status TEXT NOT NULL,
 checkpoint TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX bind_session ON sessions(agent_id,external_id) WHERE external_id IS NOT NULL;
CREATE TABLE tasks (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, title TEXT NOT NULL, prompt TEXT NOT NULL,
 agent_id TEXT NOT NULL REFERENCES agents, worker_id TEXT REFERENCES workers,
 session_id TEXT NOT NULL REFERENCES sessions, model TEXT, priority INTEGER NOT NULL,
 status TEXT NOT NULL, timeout INTEGER NOT NULL, requester TEXT NOT NULL, workflow_id TEXT, stage INTEGER,
 source_json TEXT, writeback INTEGER NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 current_run TEXT, result TEXT, reason TEXT, evidence TEXT NOT NULL DEFAULT '[]',
 ownership TEXT NOT NULL DEFAULT 'local', external_key TEXT, UNIQUE(project_id,external_key)
);
CREATE INDEX work_queue ON tasks(project_id,status,agent_id,priority DESC,created_at);
CREATE UNIQUE INDEX session_mutex ON tasks(session_id) WHERE status IN
 ('blocked','awaiting_approval','queued','dispatched','accepted','running','cancelling');
CREATE TABLE dependencies (
 task_id TEXT NOT NULL REFERENCES tasks, depends_on TEXT NOT NULL REFERENCES tasks,
 PRIMARY KEY(task_id,depends_on), CHECK(task_id != depends_on)
);
CREATE INDEX dependents ON dependencies(depends_on);
CREATE TABLE runs (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, task_id TEXT NOT NULL REFERENCES tasks,
 actor TEXT NOT NULL, status TEXT NOT NULL, attempt INTEGER NOT NULL, dispatched_at INTEGER NOT NULL,
 accepted_at INTEGER, started_at INTEGER, ended_at INTEGER, deadline INTEGER NOT NULL, lease_until INTEGER NOT NULL,
 usage TEXT, reason TEXT, evidence TEXT NOT NULL DEFAULT '[]', UNIQUE(task_id,attempt)
);
CREATE INDEX lease ON runs(status,lease_until);
CREATE TABLE logs (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL REFERENCES projects, run_id TEXT NOT NULL REFERENCES runs,
 at INTEGER NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL
);
CREATE INDEX log_tail ON logs(run_id,seq);
CREATE TABLE approvals (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, task_id TEXT REFERENCES tasks,
 action_id TEXT, kind TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL,
 requested_by TEXT NOT NULL, decided_by TEXT, decision TEXT, created_at INTEGER NOT NULL, decided_at INTEGER
);
CREATE INDEX pending ON approvals(project_id,status);
CREATE TABLE events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, project_id TEXT NOT NULL REFERENCES projects,
 type TEXT NOT NULL, task_id TEXT, session_id TEXT, source TEXT NOT NULL,
 recipients TEXT NOT NULL, at INTEGER NOT NULL, data TEXT NOT NULL
);
CREATE INDEX project_events ON events(project_id,seq);
CREATE INDEX task_events ON events(task_id,seq);
CREATE TABLE receipts (
 event_id TEXT NOT NULL REFERENCES events(id), recipient TEXT NOT NULL, at INTEGER NOT NULL,
 PRIMARY KEY(event_id,recipient)
);
CREATE TABLE subscriptions (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, agent_id TEXT NOT NULL REFERENCES agents,
 url TEXT NOT NULL, encrypted TEXT, types TEXT NOT NULL, status TEXT NOT NULL, expires_at INTEGER NOT NULL,
 created_at INTEGER NOT NULL, last_success INTEGER, last_error TEXT
);
CREATE TABLE deliveries (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects,
 subscription_id TEXT NOT NULL REFERENCES subscriptions, event_id TEXT NOT NULL REFERENCES events(id),
 status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_at INTEGER NOT NULL,
 last_error TEXT, delivered_at INTEGER, UNIQUE(subscription_id,event_id)
);
CREATE INDEX deliver_next ON deliveries(status,next_at);
CREATE TABLE incoming (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, connection_id TEXT NOT NULL REFERENCES connections,
 external_id TEXT NOT NULL, kind TEXT NOT NULL, source_json TEXT NOT NULL, summary TEXT NOT NULL, status TEXT NOT NULL,
 task_id TEXT REFERENCES tasks, at INTEGER NOT NULL, UNIQUE(connection_id,external_id)
);
CREATE TABLE actions (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, connection_id TEXT NOT NULL REFERENCES connections,
 task_id TEXT REFERENCES tasks, operation TEXT NOT NULL, params TEXT NOT NULL, status TEXT NOT NULL,
 requester TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, result TEXT,
 error TEXT, UNIQUE(task_id,connection_id,operation)
);
CREATE INDEX action_queue ON actions(status,created_at);
CREATE TABLE idempotency (
 project_id TEXT NOT NULL REFERENCES projects, actor TEXT NOT NULL, key TEXT NOT NULL,
 fingerprint TEXT NOT NULL, response TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(project_id,actor,key)
);
CREATE TABLE oauth_states (
 hash TEXT PRIMARY KEY, purpose TEXT NOT NULL, payload TEXT NOT NULL, expires_at INTEGER NOT NULL
);
CREATE TABLE oauth_clients (id TEXT PRIMARY KEY, name TEXT NOT NULL, redirects TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE imports (
 project_id TEXT NOT NULL REFERENCES projects, external_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
 snapshot TEXT NOT NULL, owner TEXT NOT NULL, task_id TEXT REFERENCES tasks, updated_at INTEGER NOT NULL,
 PRIMARY KEY(project_id,external_key)
);
PRAGMA user_version=1;
