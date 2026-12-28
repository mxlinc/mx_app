-- Guided GP steps allow three tries per answer (two hints, then the answer is shown).
-- Run before deploying guided steps. Replace prod if APP_SCHEMA differs. Safe to run again.
BEGIN;

ALTER TABLE prod.gp_responses DROP CONSTRAINT IF EXISTS ck_gp_responses_try;
ALTER TABLE prod.gp_responses ADD CONSTRAINT ck_gp_responses_try CHECK (try_number IN (1, 2, 3));

COMMIT;
