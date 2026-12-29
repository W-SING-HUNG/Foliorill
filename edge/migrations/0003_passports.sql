CREATE TABLE passports (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE, token TEXT UNIQUE NOT NULL, fields TEXT NOT NULL, snapshot TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
--> statement-breakpoint
CREATE INDEX pass_item_idx ON passports(item_id,created_at);
