CREATE TABLE IF NOT EXISTS calendar_timezones(
    owner_id TEXT PRIMARY KEY REFERENCES calendar_links(owner_id) ON DELETE CASCADE,
    zone_name TEXT NOT NULL
);
