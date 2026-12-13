CREATE TABLE IF NOT EXISTS view_key (
 owner_id integer PRIMARY KEY REFERENCES persons(id),
 salt text, digest text, failures integer NOT NULL DEFAULT 0, retry_after timestamptz);
CREATE TABLE IF NOT EXISTS view_grants (
 token_hash text PRIMARY KEY, session_hash text NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
 target integer NOT NULL REFERENCES persons(id), until_at timestamptz NOT NULL);
