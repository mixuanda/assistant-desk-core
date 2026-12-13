-- The plan is signed before any of its jobs are created.
CREATE TABLE work_plans (
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects, title TEXT NOT NULL,
 boundary TEXT NOT NULL, requester TEXT NOT NULL, lead_id TEXT NOT NULL REFERENCES agents,
 approval_id TEXT NOT NULL UNIQUE REFERENCES approvals, revision TEXT NOT NULL, material TEXT NOT NULL,
 previous TEXT REFERENCES work_plans, successor TEXT REFERENCES work_plans,
 status TEXT NOT NULL, created_at INTEGER NOT NULL, launched_at INTEGER
);
CREATE INDEX plans_by_author ON work_plans(project_id,requester,status);
CREATE UNIQUE INDEX one_successor ON work_plans(previous) WHERE status IN ('pending','approved','launched');
CREATE TABLE plan_steps (
 project_id TEXT NOT NULL REFERENCES projects, plan_id TEXT NOT NULL REFERENCES work_plans,
 ref TEXT NOT NULL, task_id TEXT NOT NULL REFERENCES tasks, retained INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(plan_id,ref), UNIQUE(plan_id,task_id)
);
CREATE INDEX step_job ON plan_steps(task_id,retained);
ALTER TABLE tasks ADD COLUMN superseded_by TEXT REFERENCES tasks;
PRAGMA user_version=14;
