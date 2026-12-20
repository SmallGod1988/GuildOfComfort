-- Additive migration. Existing shifts remain unpriced until explicitly corrected.
CREATE TABLE IF NOT EXISTS rate_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 person_id integer NOT NULL REFERENCES persons(id),
 object_id integer REFERENCES objects(id),
 effective_on date NOT NULL,
 scope text NOT NULL CHECK(scope IN ('default','site','day')),
 rate numeric(12,2) NOT NULL CHECK(rate > 0),
 actor integer NOT NULL REFERENCES persons(id),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((scope='default')=(object_id IS NULL))
);
CREATE INDEX IF NOT EXISTS rate_events_resolve ON rate_events(person_id,object_id,scope,effective_on DESC,id DESC);
CREATE TABLE IF NOT EXISTS shift_rate_snapshots (
 entry_id bigint PRIMARY KEY REFERENCES timesheet(id),
 event_id bigint REFERENCES rate_events(id),
 rate numeric(12,2) CHECK(rate > 0),
 CHECK((event_id IS NULL)=(rate IS NULL))
);
CREATE OR REPLACE FUNCTION effective_shift_rate(pid integer,oid integer,dy date)
RETURNS TABLE(event_id bigint,rate numeric) LANGUAGE sql STABLE AS $$
 SELECT e.id,e.rate FROM rate_events e
 WHERE e.person_id=pid AND (
 (e.scope='day' AND e.object_id=oid AND e.effective_on=dy) OR
 (e.scope='site' AND e.object_id=oid AND e.effective_on<=dy) OR
 (e.scope='default' AND e.effective_on<=dy))
 ORDER BY CASE e.scope WHEN 'day' THEN 3 WHEN 'site' THEN 2 ELSE 1 END DESC,
 e.effective_on DESC,e.id DESC LIMIT 1
$$;
CREATE OR REPLACE FUNCTION snapshot_shift_rate() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE resolved record;
BEGIN
 IF TG_OP='UPDATE' AND NEW.person_id=OLD.person_id AND NEW.object_id=OLD.object_id AND NEW.work_date=OLD.work_date THEN
  RETURN NEW;
 END IF;
 SELECT * INTO resolved FROM effective_shift_rate(NEW.person_id,NEW.object_id,NEW.work_date);
 INSERT INTO shift_rate_snapshots(entry_id,event_id,rate) VALUES(NEW.id,resolved.event_id,resolved.rate)
 ON CONFLICT(entry_id) DO UPDATE SET event_id=excluded.event_id,rate=excluded.rate;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS snapshot_shift_rate_trigger ON timesheet;
CREATE TRIGGER snapshot_shift_rate_trigger AFTER INSERT OR UPDATE OF person_id,object_id,work_date ON timesheet
 FOR EACH ROW EXECUTE FUNCTION snapshot_shift_rate();
