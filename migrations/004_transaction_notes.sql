-- 004: a free-text note per transaction, written from the web app.
ALTER TABLE transactions ADD COLUMN note TEXT;

INSERT OR IGNORE INTO schema_version (version) VALUES (4);
