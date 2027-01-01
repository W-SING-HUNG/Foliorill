CREATE UNIQUE INDEX IF NOT EXISTS item_events_parent_id ON item_events(item_id,id);
--> statement-breakpoint
CREATE UNIQUE INDEX IF NOT EXISTS item_attachments_parent_id ON item_attachments(item_id,id);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS item_event_attachments(
    item_id TEXT NOT NULL,event_id TEXT NOT NULL,attachment_id TEXT NOT NULL,
    PRIMARY KEY(item_id,event_id,attachment_id),
    FOREIGN KEY(item_id,event_id) REFERENCES item_events(item_id,id) ON DELETE CASCADE,
    FOREIGN KEY(item_id,attachment_id) REFERENCES item_attachments(item_id,id) ON DELETE CASCADE
) WITHOUT ROWID;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_event_attachments_reverse ON item_event_attachments(item_id,attachment_id,event_id);
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_event_attachments_ready BEFORE INSERT ON item_event_attachments
WHEN NOT EXISTS(SELECT 1 FROM item_attachments WHERE item_id=NEW.item_id AND id=NEW.attachment_id AND state='ready')
BEGIN SELECT RAISE(ABORT,'Original must be saved'); END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_event_attachments_ready_update BEFORE UPDATE OF item_id,attachment_id ON item_event_attachments
WHEN NOT EXISTS(SELECT 1 FROM item_attachments WHERE item_id=NEW.item_id AND id=NEW.attachment_id AND state='ready')
BEGIN SELECT RAISE(ABORT,'Original must be saved'); END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_linked_attachment_ready BEFORE UPDATE OF state ON item_attachments
WHEN NEW.state<>'ready' AND EXISTS(SELECT 1 FROM item_event_attachments WHERE item_id=OLD.item_id AND attachment_id=OLD.id)
BEGIN SELECT RAISE(ABORT,'Linked original must remain saved'); END;
--> statement-breakpoint
ALTER TABLE item_receipt_uploads ADD COLUMN identity_token TEXT;
--> statement-breakpoint
ALTER TABLE item_receipt_uploads ADD COLUMN identity_abandoned INTEGER NOT NULL DEFAULT 0 CHECK(identity_abandoned IN(0,1));
--> statement-breakpoint
ALTER TABLE item_receipt_uploads ADD COLUMN identity_committed_revision TEXT;
--> statement-breakpoint
DROP TRIGGER IF EXISTS item_forget_unfinished_upload;
--> statement-breakpoint
CREATE TRIGGER item_forget_unfinished_upload AFTER DELETE ON item_attachments WHEN OLD.state='staging'
BEGIN
    DELETE FROM item_receipt_uploads WHERE attachment_id=OLD.id AND identity_token IS NULL;
    UPDATE item_receipt_uploads SET attachment_id=NULL,upload_digest=NULL,expires_at=unixepoch()+86400,
        identity_abandoned=1,identity_committed_revision=NULL WHERE attachment_id=OLD.id AND identity_token IS NOT NULL;
END;
--> statement-breakpoint
DROP TRIGGER IF EXISTS item_remember_removed_upload;
--> statement-breakpoint
CREATE TRIGGER item_remember_removed_upload AFTER DELETE ON item_attachments WHEN OLD.state='ready'
BEGIN
    DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch();
    UPDATE item_receipt_uploads SET attachment_id=NULL,upload_digest=NULL,expires_at=unixepoch()+86400,
        identity_abandoned=0,identity_committed_revision=NULL WHERE attachment_id=OLD.id;
END;
