BEGIN;

CREATE SCHEMA IF NOT EXISTS etl_monitoring;

CREATE TABLE IF NOT EXISTS etl_monitoring.monitoring (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id UUID NOT NULL DEFAULT gen_random_uuid(),
    source_sum NUMERIC,
    source_count BIGINT,
    destination_sum NUMERIC,
    destination_count BIGINT,
    count_difference BIGINT,
    sum_difference NUMERIC,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Upgrade existing tables without replacing previously assigned batch IDs.
ALTER TABLE etl_monitoring.monitoring
    ALTER COLUMN batch_id SET DEFAULT gen_random_uuid();

UPDATE etl_monitoring.monitoring
SET batch_id = gen_random_uuid()
WHERE batch_id IS NULL;

ALTER TABLE etl_monitoring.monitoring
    ALTER COLUMN batch_id SET NOT NULL;

COMMIT;
