CREATE TABLE accounts (person_id integer PRIMARY KEY REFERENCES persons(id), username text UNIQUE NOT NULL, salt text NOT NULL, password_hash text NOT NULL);
CREATE TABLE sessions (token_hash text PRIMARY KEY, person_id integer NOT NULL REFERENCES persons(id), expires_at timestamptz NOT NULL);
