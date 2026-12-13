-- Materialize only recipient keys. Payloads and acknowledgments remain in the ledger.
CREATE TABLE event_targets (
 project_id TEXT NOT NULL REFERENCES projects,
 recipient TEXT NOT NULL,
 seq INTEGER NOT NULL REFERENCES events(seq) ON DELETE CASCADE,
 PRIMARY KEY(project_id,recipient,seq)
) WITHOUT ROWID;
INSERT INTO event_targets(project_id,recipient,seq)
SELECT e.project_id, j.value, e.seq FROM events e, json_each(e.recipients) j;
CREATE TRIGGER index_event_recipients AFTER INSERT ON events
BEGIN
 INSERT INTO event_targets(project_id,recipient,seq)
 SELECT NEW.project_id, value, NEW.seq FROM json_each(NEW.recipients);
END;
CREATE INDEX receipts_by_recipient ON receipts(recipient);
PRAGMA user_version=4;
