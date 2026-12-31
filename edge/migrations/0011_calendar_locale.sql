CREATE TABLE IF NOT EXISTS calendar_locales(
    owner_id TEXT PRIMARY KEY REFERENCES calendar_links(owner_id) ON DELETE CASCADE,
    locale TEXT NOT NULL CHECK(locale IN ('zh-CN','en')),
    changed_at TEXT NOT NULL
);
