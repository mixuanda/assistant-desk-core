-- A new consent can bind exactly two named agents to one rotating OAuth family.
-- No prior grant acquires another subject. Keep their contact evidence separate.
ALTER TABLE credentials ADD COLUMN alternate_subject TEXT REFERENCES agents(id)
  CHECK(alternate_subject IS NULL OR
        (kind IN ('mcp','refresh') AND family IS NOT NULL AND alternate_subject<>subject));
ALTER TABLE credentials ADD COLUMN alternate_last_used INTEGER;
CREATE INDEX credential_alternate ON credentials(alternate_subject) WHERE alternate_subject IS NOT NULL;

-- Bounded, owner-only continuation diagnostics, separate from task state and the inbox.
CREATE TABLE mcp_continuations (
 seq INTEGER PRIMARY KEY AUTOINCREMENT,
 project_id TEXT NOT NULL REFERENCES projects,
 receipt TEXT NOT NULL UNIQUE,
 at INTEGER NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN
   ('selection_required','identity_not_granted','insufficient_scope','invalid_arguments',
    'coordinator_mismatch','rejected','accepted'))
);
CREATE INDEX mcp_continuation_project ON mcp_continuations(project_id,seq);
CREATE INDEX mcp_continuation_time ON mcp_continuations(at);
PRAGMA user_version=18;
