-- Run before deploying the Fine Tune parked-unit visibility changes.
-- Uses APP_SCHEMA=prod; replace prod when deploying another schema.
BEGIN;

ALTER TABLE prod.parked_units
    ADD COLUMN IF NOT EXISTS is_hidden BOOLEAN NOT NULL DEFAULT FALSE;

COMMIT;
