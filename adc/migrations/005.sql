-- An OAuth token may only be presented to its intended MCP resource.
ALTER TABLE credentials ADD COLUMN resource TEXT;
UPDATE credentials SET revoked_at=CAST(strftime('%s','now') AS INTEGER)
WHERE kind IN ('mcp','refresh') AND revoked_at IS NULL;
DELETE FROM oauth_states WHERE purpose IN ('code','consent');
CREATE INDEX credential_family ON credentials(family) WHERE family IS NOT NULL;
PRAGMA user_version=5;
