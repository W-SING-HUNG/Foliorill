CREATE TABLE IF NOT EXISTS item_import_batches (
  owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  batch_id TEXT NOT NULL,
  digest TEXT NOT NULL,
  result_json TEXT NOT NULL,
  attempt TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(owner_id,batch_id)
);
