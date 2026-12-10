-- Retry/error bookkeeping that PR #7's pipeline code reads and writes on
-- import_items. ADDITIVE ONLY: three columns and one index. It never changes
-- or removes existing columns, rows, songs, albums, artists, audio or
-- artwork. Idempotent (safe to run twice). REVIEW BEFORE APPLYING; it is never
-- applied automatically. Written for PostgreSQL 18; plain ADD COLUMN IF NOT
-- EXISTS, so older versions behave the same.
--
-- Apply inside a transaction on a backed-up database:
--   psql -v ON_ERROR_STOP=1 -1 -f 003_pipeline_reliability_columns.sql

ALTER TABLE import_items ADD COLUMN IF NOT EXISTS error_category TEXT;
ALTER TABLE import_items ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE import_items ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS import_items_retry_due_idx
  ON import_items (next_retry_at)
  WHERE status = 'retry_pending';

-- PR #7 also writes the statuses 'retry_pending' and 'manual_review'. If a
-- CHECK constraint limits import_items.status, report it (changes nothing) so
-- it can be reviewed separately.
DO $$
DECLARE c RECORD;
BEGIN
  FOR c IN
    SELECT conname, pg_get_constraintdef(oid) AS def
    FROM pg_constraint
    WHERE conrelid = 'import_items'::regclass AND contype = 'c'
  LOOP
    RAISE NOTICE 'REVIEW: CHECK constraint % on import_items: %', c.conname, c.def;
  END LOOP;
END $$;
