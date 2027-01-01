CREATE TABLE IF NOT EXISTS item_actions(
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    title TEXT NOT NULL,due_on TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN('open','completed','cancelled')),
    source_event_id TEXT REFERENCES item_events(id) ON DELETE SET NULL,
    completion_event_id TEXT REFERENCES item_events(id) ON DELETE SET NULL,
    completed_on TEXT,cancelled_on TEXT,created_at TEXT NOT NULL,
    CHECK((status='open' AND completed_on IS NULL AND cancelled_on IS NULL AND completion_event_id IS NULL)
       OR (status='completed' AND completed_on IS NOT NULL AND cancelled_on IS NULL)
       OR (status='cancelled' AND completed_on IS NULL AND cancelled_on IS NOT NULL AND completion_event_id IS NULL))
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_actions_by_item ON item_actions(item_id,status,due_on,id);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_actions_source ON item_actions(source_event_id) WHERE source_event_id IS NOT NULL;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_actions_completion ON item_actions(completion_event_id) WHERE completion_event_id IS NOT NULL;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_actions_event_parent_insert BEFORE INSERT ON item_actions
WHEN (NEW.source_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.source_event_id AND item_id=NEW.item_id))
 OR (NEW.completion_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.completion_event_id AND item_id=NEW.item_id))
BEGIN SELECT RAISE(ABORT,'Action history must belong to item'); END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_actions_event_parent_update BEFORE UPDATE OF item_id,source_event_id,completion_event_id ON item_actions
WHEN NEW.item_id<>OLD.item_id
 OR (NEW.source_event_id IS NOT OLD.source_event_id AND NEW.source_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.source_event_id AND item_id=NEW.item_id))
 OR (NEW.completion_event_id IS NOT OLD.completion_event_id AND NEW.completion_event_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM item_events WHERE id=NEW.completion_event_id AND item_id=NEW.item_id))
BEGIN SELECT RAISE(ABORT,'Action history must belong to item'); END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_actions_event_parent_fixed BEFORE UPDATE OF item_id ON item_events
WHEN NEW.item_id<>OLD.item_id AND EXISTS(SELECT 1 FROM item_actions WHERE source_event_id=OLD.id OR completion_event_id=OLD.id)
BEGIN SELECT RAISE(ABORT,'Action history must belong to item'); END;
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS item_action_receipts(
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    request_key TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN('create','complete','cancel','reopen')),
    action_id TEXT,digest TEXT NOT NULL,attempt TEXT NOT NULL,
    identity INTEGER NOT NULL DEFAULT 0 CHECK(identity IN(0,1)),
    committed_revision TEXT,expires_at INTEGER,result_event_id TEXT,
    PRIMARY KEY(item_id,request_key),
    CHECK((action_id IS NOT NULL AND digest<>'') OR (action_id IS NULL AND digest='' AND committed_revision IS NULL AND result_event_id IS NULL AND expires_at IS NOT NULL)),
    CHECK((identity=1 AND operation='create' AND expires_at IS NULL) OR (identity=0 AND expires_at IS NOT NULL))
) WITHOUT ROWID;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_action_receipts_expiry ON item_action_receipts(item_id,expires_at) WHERE expires_at IS NOT NULL;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_action_receipts_action ON item_action_receipts(item_id,action_id);
--> statement-breakpoint
CREATE UNIQUE INDEX IF NOT EXISTS item_action_receipts_identity ON item_action_receipts(item_id,action_id) WHERE identity=1;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_action_receipts_removed AFTER DELETE ON item_actions
BEGIN
    UPDATE item_action_receipts SET action_id=NULL,digest='',identity=0,committed_revision=NULL,result_event_id=NULL,expires_at=unixepoch()+172800
        WHERE item_id=OLD.item_id AND action_id=OLD.id;
END;
