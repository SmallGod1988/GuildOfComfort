CREATE TABLE IF NOT EXISTS worker_cash(
 token uuid PRIMARY KEY,
 worker integer NOT NULL REFERENCES persons(id),
 actor integer NOT NULL REFERENCES persons(id),
 day date NOT NULL,
 kind text NOT NULL CHECK(kind IN ('opening','payment','advance','bonus','adjust')),
 amount numeric(14,2) NOT NULL,
 note text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_opening ON worker_cash(worker) WHERE kind='opening';
CREATE INDEX IF NOT EXISTS cash_history ON worker_cash(worker,day);