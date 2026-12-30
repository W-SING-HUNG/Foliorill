ALTER TABLE item_attachments ADD COLUMN content_sha256 TEXT;
--> statement-breakpoint
UPDATE item_attachments AS a SET content_sha256=u.upload_digest
FROM item_receipt_uploads AS u WHERE u.attachment_id=a.id AND u.item_id=a.item_id;
