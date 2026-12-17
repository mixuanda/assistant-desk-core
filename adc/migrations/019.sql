-- Every route is an explicit, prospective opt-in for one registered agent.
CREATE TABLE alert_routes (
 agent_id TEXT PRIMARY KEY REFERENCES agents, project_id TEXT NOT NULL REFERENCES projects,
 enabled INTEGER NOT NULL, peers INTEGER NOT NULL, decisions INTEGER NOT NULL,
 blockers INTEGER NOT NULL, completions INTEGER NOT NULL, push INTEGER NOT NULL,
 updated_at INTEGER NOT NULL, last_checked INTEGER, requested_host TEXT, requested_at INTEGER
);
CREATE INDEX route_project ON alert_routes(project_id,enabled);
-- The generic event is only a hint. Neither the message nor the source task is in it.
CREATE TABLE alerts (
 event_id TEXT PRIMARY KEY REFERENCES events(id), project_id TEXT NOT NULL REFERENCES projects,
 recipient TEXT NOT NULL REFERENCES agents, sender TEXT NOT NULL, created_at INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('message','decision','blocker','completion')),
 encrypted TEXT, code TEXT NOT NULL, task_id TEXT REFERENCES tasks,
 origin_event TEXT REFERENCES events(id), approval_id TEXT REFERENCES approvals,
 followup_id TEXT REFERENCES followups, fetched_at INTEGER, retired_at INTEGER,
 UNIQUE(recipient,origin_event),
 CHECK ((kind='message' AND encrypted IS NOT NULL AND origin_event IS NULL AND task_id IS NULL)
     OR (kind<>'message' AND encrypted IS NULL AND origin_event IS NOT NULL AND task_id IS NOT NULL))
);
CREATE INDEX alert_inbox ON alerts(project_id,recipient,retired_at);
CREATE INDEX alert_activity ON alerts(project_id,created_at);
CREATE INDEX alert_task ON alerts(task_id) WHERE retired_at IS NULL;
CREATE INDEX alert_gate ON alerts(approval_id) WHERE retired_at IS NULL;
CREATE INDEX alert_blocker ON alerts(followup_id) WHERE retired_at IS NULL;
ALTER TABLE subscriptions ADD COLUMN alert_provider TEXT;

-- Closed decisions, resolved incidents and superseded work cannot wake a client later.
-- Refer to the exact gate or incident. A second review may target the same task.
CREATE TRIGGER retire_gate_alert AFTER UPDATE OF status ON approvals
WHEN OLD.status='pending' AND NEW.status<>'pending'
BEGIN
 UPDATE alerts SET retired_at=CAST(strftime('%s','now') AS INTEGER) WHERE approval_id=NEW.id AND retired_at IS NULL;
END;
CREATE TRIGGER retire_incident_alert AFTER UPDATE OF status ON followups
WHEN NEW.status IN ('verified','closed','withdrawn','recovery_requested')
BEGIN
 UPDATE alerts SET retired_at=CAST(strftime('%s','now') AS INTEGER) WHERE followup_id=NEW.id AND retired_at IS NULL;
END;
CREATE TRIGGER retire_task_alert AFTER UPDATE OF status,ownership,superseded_by ON tasks
WHEN OLD.status<>NEW.status OR NEW.ownership<>'local' OR NEW.superseded_by IS NOT NULL
BEGIN
 UPDATE alerts SET retired_at=CAST(strftime('%s','now') AS INTEGER) WHERE task_id=NEW.id AND retired_at IS NULL
 AND (NEW.ownership<>'local' OR NEW.superseded_by IS NOT NULL
      OR (approval_id IS NULL AND followup_id IS NULL)
      OR NEW.status IN ('cancelled','rejected','succeeded'));
END;
CREATE TRIGGER retire_alert_delivery AFTER UPDATE OF retired_at ON alerts
WHEN NEW.retired_at IS NOT NULL
BEGIN
 UPDATE deliveries SET status='cancelled' WHERE event_id=NEW.event_id
 AND status IN ('pending','retry','sending');
END;
CREATE INDEX alert_delivery ON deliveries(event_id);
CREATE TRIGGER received_alert_delivery AFTER INSERT ON receipts
WHEN EXISTS (SELECT 1 FROM alerts WHERE event_id=NEW.event_id AND recipient=NEW.recipient)
BEGIN
 UPDATE deliveries SET status='cancelled' WHERE event_id=NEW.event_id
 AND status IN ('pending','retry','sending');
END;
PRAGMA user_version=19;
