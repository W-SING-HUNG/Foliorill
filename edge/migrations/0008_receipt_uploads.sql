CREATE TABLE IF NOT EXISTS item_receipt_uploads (
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    upload_key TEXT NOT NULL,
    attachment_id TEXT,
    upload_digest TEXT,
    expires_at INTEGER,
    PRIMARY KEY(item_id,upload_key),
    CHECK((attachment_id IS NOT NULL AND upload_digest IS NOT NULL AND expires_at IS NULL)
       OR (attachment_id IS NULL AND upload_digest IS NULL AND expires_at IS NOT NULL))
) WITHOUT ROWID;
--> statement-breakpoint
CREATE UNIQUE INDEX IF NOT EXISTS item_receipt_upload_attachment ON item_receipt_uploads(attachment_id) WHERE attachment_id IS NOT NULL;
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS item_receipt_upload_expiry ON item_receipt_uploads(expires_at) WHERE expires_at IS NOT NULL;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_remember_removed_upload
AFTER DELETE ON item_attachments
WHEN OLD.state='ready'
BEGIN
    DELETE FROM item_receipt_uploads WHERE expires_at<=unixepoch();
    UPDATE item_receipt_uploads SET attachment_id=NULL,upload_digest=NULL,expires_at=unixepoch()+86400
        WHERE attachment_id=OLD.id;
END;
--> statement-breakpoint
CREATE TRIGGER IF NOT EXISTS item_forget_unfinished_upload
AFTER DELETE ON item_attachments WHEN OLD.state='staging'
BEGIN
    DELETE FROM item_receipt_uploads WHERE attachment_id=OLD.id;
END;
