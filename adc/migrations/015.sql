-- A coordinated intake can be the integration task of a reviewed plan.
-- The first confirmation stays on the original task if integration is returned.
ALTER TABLE work_plans ADD COLUMN thread_task TEXT REFERENCES tasks;
CREATE UNIQUE INDEX pending_thread_plan ON work_plans(thread_task)
 WHERE thread_task IS NOT NULL AND status IN ('pending','approved');
ALTER TABLE coordination ADD COLUMN first_task TEXT REFERENCES tasks;
CREATE INDEX inherited_understanding ON coordination(first_task) WHERE first_task IS NOT NULL;
CREATE INDEX tasks_by_flow ON tasks(workflow_id) WHERE workflow_id IS NOT NULL;
PRAGMA user_version=15;
