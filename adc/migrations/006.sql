-- MCP event subscriptions share the durable outbox with owner-created ADC webhooks.
-- For MCP the url column contains only the public origin. Paths and keys are sealed.
ALTER TABLE subscriptions ADD COLUMN protocol TEXT NOT NULL DEFAULT 'adc-events-v1';
ALTER TABLE subscriptions ADD COLUMN principal TEXT;
ALTER TABLE subscriptions ADD COLUMN endpoint_hash TEXT;
ALTER TABLE subscriptions ADD COLUMN verified_at INTEGER;
ALTER TABLE subscriptions ADD COLUMN task_filter TEXT;
ALTER TABLE subscriptions ADD COLUMN previous_encrypted TEXT;
ALTER TABLE subscriptions ADD COLUMN rotate_until INTEGER;
CREATE INDEX subscription_endpoint ON subscriptions(principal,endpoint_hash,verified_at)
    WHERE principal IS NOT NULL;
CREATE INDEX subscription_project_status ON subscriptions(project_id,status,expires_at);
CREATE INDEX mcp_live_principal ON credentials(coalesce(family,id),subject,project_id,expires_at)
    WHERE revoked_at IS NULL;
CREATE TRIGGER forget_mcp_keys AFTER UPDATE OF status ON subscriptions
WHEN NEW.protocol='mcp-events' AND NEW.status!='active'
BEGIN
 UPDATE subscriptions SET encrypted=NULL,previous_encrypted=NULL,rotate_until=NULL,verified_at=NULL
 WHERE id=NEW.id;
 UPDATE deliveries SET status='cancelled'
 WHERE subscription_id=NEW.id AND status IN ('pending','retry','sending');
END;
PRAGMA user_version=6;
