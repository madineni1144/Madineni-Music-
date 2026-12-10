-- MANUAL rollback for 003. Only removes what 003 added; it discards any values
-- stored in these columns, so run it only if PR #7's code is not deployed.
DROP INDEX IF EXISTS import_items_retry_due_idx;
ALTER TABLE import_items DROP COLUMN IF EXISTS next_retry_at;
ALTER TABLE import_items DROP COLUMN IF EXISTS retry_count;
ALTER TABLE import_items DROP COLUMN IF EXISTS error_category;
