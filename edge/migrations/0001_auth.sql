CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 password_hash TEXT NOT NULL, recovery_hash TEXT UNIQUE NOT NULL, auth_epoch TEXT NOT NULL, created_at INTEGER NOT NULL
);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS auth_sessions(
 id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, epoch TEXT NOT NULL,
 created_at INTEGER NOT NULL, last_seen INTEGER NOT NULL, expires_at INTEGER NOT NULL, device TEXT NOT NULL
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS auth_sessions_owner ON auth_sessions(user_id,last_seen);
--> statement-breakpoint
CREATE TABLE IF NOT EXISTS auth_limits(bucket TEXT PRIMARY KEY, hits INTEGER NOT NULL, expires_at INTEGER NOT NULL);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS auth_limits_expiry ON auth_limits(expires_at);
