CREATE SCHEMA IF NOT EXISTS etl_monitoring;

CREATE TABLE IF NOT EXISTS etl_monitoring.monitoring (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id UUID,
    source_sum NUMERIC,
    source_count BIGINT,
    destination_sum NUMERIC,
    destination_count BIGINT,
    count_difference BIGINT,
    sum_difference NUMERIC,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
