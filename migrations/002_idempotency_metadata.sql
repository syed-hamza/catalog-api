ALTER TABLE idempotency_keys
    ADD COLUMN IF NOT EXISTS request_hash STRING,
    ADD COLUMN IF NOT EXISTS subject STRING;

CREATE INDEX IF NOT EXISTS idx_idempotency_keys_expires_at ON idempotency_keys (expires_at);
