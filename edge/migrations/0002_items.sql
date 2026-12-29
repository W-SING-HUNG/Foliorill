CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '',
  brand TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  purchased_on TEXT,
  return_until TEXT,
  warranty_until TEXT,
  merchant TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  currency TEXT NOT NULL DEFAULT 'CNY',
  price TEXT,
  serial TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS items_owner_updated ON items(owner_id,updated_at DESC,id);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS item_events (
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, title TEXT NOT NULL, date TEXT NOT NULL, notes TEXT NOT NULL,
  created_at TEXT NOT NULL
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_events_by_item ON item_events(item_id,date DESC,created_at DESC);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS item_attachments (
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL CHECK (size>0),
  created_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'ready'
    CHECK (state IN ('staging','ready'))
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_attachments_by_item ON item_attachments(item_id,created_at);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_attachments_staging ON item_attachments(state,created_at);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS item_discard_queue (
  id TEXT PRIMARY KEY
);
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_remove_document
AFTER DELETE ON item_attachments
BEGIN
  INSERT OR IGNORE INTO item_discard_queue(id) VALUES(OLD.id);
END;
