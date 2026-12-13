BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE timesheet ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 1,
 ADD COLUMN IF NOT EXISTS deleted_at timestamptz,
 ADD COLUMN IF NOT EXISTS reason text;
CREATE TABLE IF NOT EXISTS sheet_requests (
 actor integer REFERENCES persons, token uuid, payload jsonb NOT NULL,
 entry_id bigint NOT NULL REFERENCES timesheet, PRIMARY KEY(actor,token));
CREATE TABLE IF NOT EXISTS sheet_policy (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton), closed date);
INSERT INTO sheet_policy DEFAULT VALUES ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS sheet_log (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 at_time timestamptz NOT NULL DEFAULT clock_timestamp(), actor integer NOT NULL REFERENCES persons,
 action text NOT NULL, before_data jsonb, after_data jsonb);
COMMIT;
