-- Upgrade existing episodic memory to support patient and doctor accounts.
-- Run once against the existing PostgreSQL database before deploying this version.
ALTER TABLE agent_episodes
    ADD COLUMN IF NOT EXISTS user_id INTEGER,
    ADD COLUMN IF NOT EXISTS role VARCHAR(20);

-- Backfill legacy patient episodes to the corresponding authenticated patient account.
UPDATE agent_episodes AS episode
SET user_id = auth_user.id,
    role = auth_user.role
FROM auth_users AS auth_user
WHERE episode.patient_id IS NOT NULL
  AND auth_user.patient_id = episode.patient_id
  AND episode.user_id IS NULL;

-- Legacy rows without a matching account are retained but remain unscoped;
-- application retrieval filters by authenticated user_id and role, so these
-- legacy rows are never exposed to a user. New application writes always set both.
ALTER TABLE agent_episodes
    ALTER COLUMN patient_id DROP NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_agent_episodes_user_id_auth_users'
    ) THEN
        ALTER TABLE agent_episodes
            ADD CONSTRAINT fk_agent_episodes_user_id_auth_users
            FOREIGN KEY (user_id) REFERENCES auth_users(id) ON DELETE CASCADE;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_agent_episodes_user_id ON agent_episodes(user_id);
CREATE INDEX IF NOT EXISTS ix_agent_episodes_role ON agent_episodes(role);
