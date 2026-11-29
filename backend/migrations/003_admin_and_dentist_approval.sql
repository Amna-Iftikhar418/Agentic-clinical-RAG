-- PostgreSQL migration for existing deployments.
ALTER TABLE auth_users ADD COLUMN IF NOT EXISTS display_name VARCHAR(120);
ALTER TABLE dentists ADD COLUMN IF NOT EXISTS approval_status VARCHAR(20) NOT NULL DEFAULT 'approved';
CREATE INDEX IF NOT EXISTS ix_dentists_approval_status ON dentists (approval_status);

-- Enforce exactly one Admin account at database level.
CREATE UNIQUE INDEX IF NOT EXISTS uq_auth_users_single_admin ON auth_users (role) WHERE role = 'admin';
