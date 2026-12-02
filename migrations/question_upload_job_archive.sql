-- Run before deploying ZIP upload support. Replace prod if APP_SCHEMA differs.
ALTER TABLE prod.question_upload_job ADD COLUMN IF NOT EXISTS archive BYTEA;
