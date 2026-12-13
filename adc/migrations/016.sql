-- Existing read receipts and native source links remain valid without a creation record.
ALTER TABLE source_links ADD COLUMN creation_action TEXT REFERENCES actions;
PRAGMA user_version=16;
