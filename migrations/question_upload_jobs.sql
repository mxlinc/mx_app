-- Run before deploying. Replace prod if APP_SCHEMA differs.
BEGIN;

CREATE TABLE IF NOT EXISTS prod.question_upload_token (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES prod.user_table(id),
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    label VARCHAR(100) NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMP WITHOUT TIME ZONE
);
CREATE INDEX IF NOT EXISTS ix_prod_question_upload_token_user_id
    ON prod.question_upload_token(user_id);

CREATE TABLE IF NOT EXISTS prod.question_upload_job (
    id VARCHAR(36) PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES prod.user_table(id),
    submission_id VARCHAR(36) NOT NULL,
    file_hash VARCHAR(64) NOT NULL,
    filename VARCHAR(255) NOT NULL,
    content TEXT NOT NULL,
    archive BYTEA,
    status VARCHAR(20) NOT NULL,
    error TEXT,
    total INTEGER NOT NULL,
    results JSON NOT NULL,
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_question_upload_submission UNIQUE (user_id, submission_id)
);
CREATE INDEX IF NOT EXISTS ix_prod_question_upload_job_user_id
    ON prod.question_upload_job(user_id);

COMMIT;
