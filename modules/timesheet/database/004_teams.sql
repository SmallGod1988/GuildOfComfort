CREATE TABLE crew_members (
 site int REFERENCES objects, worker int REFERENCES persons,
 lead boolean NOT NULL DEFAULT false, PRIMARY KEY(site,worker)
);
INSERT INTO crew_members SELECT object_id,person_id,true FROM object_responsibles;
INSERT INTO crew_members SELECT DISTINCT object_id,person_id,false FROM timesheet WHERE deleted_at IS NULL ON CONFLICT DO NOTHING;
CREATE TABLE crew_sites(site int PRIMARY KEY REFERENCES objects, closed boolean NOT NULL DEFAULT false,
 lat double precision, lon double precision);
CREATE TABLE crew_visibility(worker int PRIMARY KEY REFERENCES persons, lvl int NOT NULL CHECK(lvl BETWEEN 0 AND 3));
CREATE TABLE crew_grants(site int REFERENCES objects, issuer int REFERENCES persons, worker int REFERENCES persons,
 rights text[] NOT NULL, until_at timestamptz NOT NULL, PRIMARY KEY(site,issuer,worker));
CREATE TABLE crew_duty(site int REFERENCES objects, day date, worker int REFERENCES persons, PRIMARY KEY(site,day));
CREATE TABLE crew_runs(worker int PRIMARY KEY REFERENCES persons, site int REFERENCES objects NOT NULL,
 starter int REFERENCES persons NOT NULL, started timestamptz NOT NULL DEFAULT clock_timestamp(), acknowledged boolean DEFAULT false);
CREATE TABLE crew_details(entry bigint PRIMARY KEY REFERENCES timesheet, started timestamptz, ended timestamptz,
 pause int, starter int REFERENCES persons, reviewer int REFERENCES persons, note text);
CREATE TABLE crew_disputes(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 site int REFERENCES objects, worker int REFERENCES persons, started timestamptz NOT NULL,
 stopped timestamptz NOT NULL DEFAULT clock_timestamp(), reason text NOT NULL, resolved text);
