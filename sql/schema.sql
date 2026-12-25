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

CREATE UNIQUE INDEX IF NOT EXISTS monitoring_batch_id_uidx
    ON etl_monitoring.monitoring (batch_id);

CREATE SCHEMA IF NOT EXISTS bronze_promas;

CREATE TABLE IF NOT EXISTS bronze_promas.trans_gadai (
    batch_id UUID NOT NULL,
    as_of_date DATE NOT NULL,
    "idGadai" INTEGER NOT NULL,
    "noSbg" VARCHAR(20),
    "nilaiPinjaman" DOUBLE PRECISION,
    "biayaAdmin" DOUBLE PRECISION,
    "tglJatuhTempo" DATE,
    PRIMARY KEY (as_of_date, "idGadai"),
    UNIQUE (as_of_date, "noSbg"),
    FOREIGN KEY (batch_id)
        REFERENCES etl_monitoring.monitoring (batch_id)
) PARTITION BY LIST (as_of_date);

COMMIT;
