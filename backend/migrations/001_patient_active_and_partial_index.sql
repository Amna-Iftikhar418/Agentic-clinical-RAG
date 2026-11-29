-- PostgreSQL migration for databases created by the initial project version.
ALTER TABLE patients ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
DROP INDEX IF EXISTS ix_active_dentist_start;
CREATE INDEX ix_active_dentist_start
    ON appointments (dentist_id, start_at)
    WHERE status = 'booked';
