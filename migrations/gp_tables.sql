-- Guided Practice (GP) tables. Run before deploying. Replace prod if APP_SCHEMA differs.
BEGIN;

CREATE TABLE IF NOT EXISTS prod.gp_exercises (
    id SERIAL PRIMARY KEY,
    code VARCHAR(20) UNIQUE,
    title VARCHAR(200) NOT NULL,
    draft_json JSONB,
    draft_updated_at TIMESTAMP WITHOUT TIME ZONE,
    published_version_id INTEGER,
    created_by INTEGER REFERENCES prod.user_table(id) ON DELETE SET NULL,
    upload_submission_id VARCHAR(36),
    upload_hash VARCHAR(64),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_gp_exercises_upload UNIQUE (created_by, upload_submission_id)
);

CREATE TABLE IF NOT EXISTS prod.gp_versions (
    id SERIAL PRIMARY KEY,
    exercise_id INTEGER NOT NULL REFERENCES prod.gp_exercises(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL,
    document JSONB NOT NULL,
    published_by INTEGER REFERENCES prod.user_table(id) ON DELETE SET NULL,
    published_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_gp_versions_exercise_version UNIQUE (exercise_id, version)
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_gp_exercises_published_version') THEN
        ALTER TABLE prod.gp_exercises
            ADD CONSTRAINT fk_gp_exercises_published_version
            FOREIGN KEY (published_version_id) REFERENCES prod.gp_versions(id) ON DELETE RESTRICT;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS prod.gp_attempts (
    id SERIAL PRIMARY KEY,
    exercise_id INTEGER NOT NULL REFERENCES prod.gp_exercises(id) ON DELETE RESTRICT,
    version_id INTEGER NOT NULL REFERENCES prod.gp_versions(id) ON DELETE RESTRICT,
    user_id INTEGER NOT NULL REFERENCES prod.user_table(id) ON DELETE CASCADE,
    work_item_id INTEGER REFERENCES prod.my_work_list(id) ON DELETE SET NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'in_progress',
    state JSONB NOT NULL,
    started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_activity_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITHOUT TIME ZONE,
    closed_at TIMESTAMP WITHOUT TIME ZONE,
    CONSTRAINT ck_gp_attempts_status CHECK (status IN ('in_progress', 'completed', 'closed'))
);
CREATE INDEX IF NOT EXISTS ix_prod_gp_attempts_user_exercise
    ON prod.gp_attempts(user_id, exercise_id);
-- At most one current (not closed) attempt per student and GP.
CREATE UNIQUE INDEX IF NOT EXISTS uq_gp_attempts_current
    ON prod.gp_attempts(user_id, exercise_id) WHERE status <> 'closed';

CREATE TABLE IF NOT EXISTS prod.gp_responses (
    id SERIAL PRIMARY KEY,
    attempt_id INTEGER NOT NULL REFERENCES prod.gp_attempts(id) ON DELETE CASCADE,
    submission_id VARCHAR(36) NOT NULL,
    question_id VARCHAR(32) NOT NULL,
    input_id VARCHAR(32) NOT NULL,
    try_number SMALLINT NOT NULL,
    submitted JSONB NOT NULL,
    normalized VARCHAR(100),
    is_correct BOOLEAN NOT NULL,
    outcome VARCHAR(20),
    mistake_code VARCHAR(32),
    feedback_shown TEXT,
    revealed_answer JSONB,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_gp_responses_submission UNIQUE (attempt_id, submission_id),
    CONSTRAINT uq_gp_responses_try UNIQUE (attempt_id, question_id, input_id, try_number),
    CONSTRAINT ck_gp_responses_try CHECK (try_number IN (1, 2, 3)),
    CONSTRAINT ck_gp_responses_outcome CHECK (outcome IS NULL OR outcome IN ('independent', 'assisted', 'incorrect'))
);
CREATE INDEX IF NOT EXISTS ix_prod_gp_responses_attempt
    ON prod.gp_responses(attempt_id);

COMMIT;
