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
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS etl_monitoring.batch_runs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    monitoring_id BIGINT NOT NULL REFERENCES etl_monitoring.monitoring(id),
    batch_number INTEGER NOT NULL CHECK (batch_number > 0),
    row_count INTEGER NOT NULL DEFAULT 0 CHECK (row_count >= 0),
    duration_seconds NUMERIC(12,3),
    memory_mb NUMERIC(12,2),
    status VARCHAR(20) NOT NULL DEFAULT 'RUNNING'
        CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (monitoring_id, batch_number)
);

-- Lengkapi UUID yang masih kosong tanpa mengganti UUID transfer yang sudah ada.
ALTER TABLE etl_monitoring.monitoring
    ALTER COLUMN batch_id SET DEFAULT gen_random_uuid();

UPDATE etl_monitoring.monitoring
SET batch_id = gen_random_uuid()
WHERE batch_id IS NULL;

ALTER TABLE etl_monitoring.monitoring
    ALTER COLUMN batch_id SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS monitoring_batch_id_uidx
    ON etl_monitoring.monitoring (batch_id);

-- Simpan hubungan antarpercobaan dan identitas staging sejak CREATE TABLE.
ALTER TABLE etl_monitoring.monitoring
    ADD COLUMN IF NOT EXISTS retry_of_id BIGINT REFERENCES etl_monitoring.monitoring(id),
    ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    ADD COLUMN IF NOT EXISTS finalization_retry_count INTEGER NOT NULL DEFAULT 0
        CHECK (finalization_retry_count >= 0),
    ADD COLUMN IF NOT EXISTS retry_type VARCHAR(30) CHECK (retry_type IN ('FULL_TRANSFER','FINALIZATION')),
    ADD COLUMN IF NOT EXISTS retryable BOOLEAN,
    ADD COLUMN IF NOT EXISTS cleanup_status VARCHAR(20) CHECK (cleanup_status = 'SUCCESS'),
    ADD COLUMN IF NOT EXISTS cleanup_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS staging_oid OID;

CREATE UNIQUE INDEX IF NOT EXISTS monitoring_retry_parent_uidx
    ON etl_monitoring.monitoring (retry_of_id) WHERE retry_of_id IS NOT NULL;

-- Kolom tambahan dibiarkan NULL untuk riwayat yang belum diukur.
ALTER TABLE etl_monitoring.monitoring
    ALTER COLUMN created_at SET DEFAULT clock_timestamp(),
    ADD COLUMN IF NOT EXISTS run_type VARCHAR(20) CHECK (run_type IN ('TRANSFER','SOURCE_ONLY')),
    ADD COLUMN IF NOT EXISTS as_of_date DATE,
    ADD COLUMN IF NOT EXISTS source_table VARCHAR(150),
    ADD COLUMN IF NOT EXISTS destination_table VARCHAR(150),
    ADD COLUMN IF NOT EXISTS batch_size INTEGER CHECK (batch_size > 0),
    ADD COLUMN IF NOT EXISTS total_batches INTEGER CHECK (total_batches >= 0),
    ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS finished_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS duration_seconds NUMERIC(14,3),
    ADD COLUMN IF NOT EXISTS current_stage VARCHAR(30),
    ADD COLUMN IF NOT EXISTS validation_status VARCHAR(20) CHECK (validation_status IN ('SUCCESS','FAILED')),
    ADD COLUMN IF NOT EXISTS partition_status VARCHAR(20) CHECK (partition_status IN ('SUCCESS','FAILED')),
    ADD COLUMN IF NOT EXISTS error_message TEXT;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint
                   WHERE conrelid = 'etl_monitoring.monitoring'::regclass
                     AND conname = 'monitoring_status_check') THEN
        ALTER TABLE etl_monitoring.monitoring ADD CONSTRAINT monitoring_status_check
            CHECK (status IN ('PENDING','RUNNING','SUCCESS','FAILED'));
    END IF;
END $$;

ALTER TABLE etl_monitoring.batch_runs
    ALTER COLUMN created_at SET DEFAULT clock_timestamp(),
    ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS finished_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS current_stage VARCHAR(30),
    ADD COLUMN IF NOT EXISTS extract_duration_seconds NUMERIC(12,3),
    ADD COLUMN IF NOT EXISTS load_duration_seconds NUMERIC(12,3),
    ADD COLUMN IF NOT EXISTS transaction_duration_seconds NUMERIC(12,3),
    ADD COLUMN IF NOT EXISTS extract_memory_mb NUMERIC(12,2),
    ADD COLUMN IF NOT EXISTS load_memory_mb NUMERIC(12,2);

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

-- Snapshot harian. noSbg boleh NULL dan belum menjadi kunci bisnis lintas sistem.
CREATE TABLE IF NOT EXISTS bronze_promas.outstanding_gadai (
    batch_id UUID NOT NULL,
    as_of_date DATE NOT NULL,
    "idGadai" INTEGER NOT NULL,
    "produk" VARCHAR(20),
    "kodeOutlet" VARCHAR(10),
    "namaOutlet" VARCHAR(100),
    "kodeCabang" VARCHAR(10),
    "namaCabang" VARCHAR(100),
    "kodeWilayah" VARCHAR(50),
    "namaWilayah" VARCHAR(150),
    "namaArea" VARCHAR(100),
    "noSbg" VARCHAR(20),
    "noCif" VARCHAR(25),
    "namaCustomer" VARCHAR(200),
    "noKtp" VARCHAR(20),
    "tempatLahir" VARCHAR(60),
    "tanggalLahir" DATE,
    "jenisKelamin" TEXT,
    "statusPernikahan" TEXT,
    "pekerjaan" VARCHAR(250),
    "sumberDana" VARCHAR(100),
    "pekerjaanPasangan" VARCHAR(250),
    "alamatKtp" TEXT,
    "rtKtp" INTEGER,
    "rwKtp" INTEGER,
    "namakelurahan" VARCHAR(150),
    "namaKecamatan" VARCHAR(150),
    "namaKabupaten" VARCHAR(150),
    "namaProvinsi" VARCHAR(150),
    "kodepos" VARCHAR(5),
    "alamatDomisili" TEXT,
    "rtDomisili" INTEGER,
    "rwDomisili" INTEGER,
    "kelurahanDomisili" VARCHAR(150),
    "kecamatanDomisili" VARCHAR(150),
    "kabupatenDomisili" VARCHAR(150),
    "provinsiDomisili" VARCHAR(150),
    "kodePosDomisili" VARCHAR(5),
    "noHp" VARCHAR(16),
    "namaSektorEkonomi" VARCHAR(150),
    "tanggalCair" DATE NOT NULL,
    "tglJatuhTempo" DATE,
    "tglJatuhTempoCicilan" DATE,
    "angsuranKe" INTEGER,
    "ovd" INTEGER,
    "tenor" INTEGER,
    "rateFlat" DOUBLE PRECISION,
    "ltv" DOUBLE PRECISION,
    "pokokAwal" NUMERIC,
    "saldoPokok" NUMERIC,
    "bungaPinjaman" NUMERIC,
    "saldoBunga" NUMERIC,
    "biayaAdmin" NUMERIC,
    "bankFunding" VARCHAR(200),
    "idJf" INTEGER,
    "namaPendana" VARCHAR(200),
    "rateJf" DOUBLE PRECISION,
    "porsiJf" DOUBLE PRECISION,
    "statusPinjaman" TEXT NOT NULL,
    "totalTaksiran" NUMERIC,
    "sumBeratBersih" DOUBLE PRECISION,
    "avgKarat" DOUBLE PRECISION,
    "stle" NUMERIC,
    "namaTujuanTransaksi" VARCHAR(100),
    "statusAplikasi" VARCHAR(50),
    "idAsalJaminan" INTEGER,
    "telepon" VARCHAR(16),
    "adminPenjualanHutang" NUMERIC,
    "jumlahBarang" INTEGER,
    "namaJaminan" TEXT,
    "karat" VARCHAR(255),
    "beratKotor" TEXT,
    "beratBersih" VARCHAR(255),
    "stleBuyback" NUMERIC,
    "noWhatsApp" VARCHAR(14),
    "noEmergency" VARCHAR(14),
    "PemilikNoEmergency" VARCHAR(50),
    "titipanPokok" NUMERIC,
    "bungaAngsuran" NUMERIC,
    "saldoPokokReal" NUMERIC,
    PRIMARY KEY (as_of_date, "idGadai"),
    FOREIGN KEY (batch_id) REFERENCES etl_monitoring.monitoring (batch_id)
) PARTITION BY LIST (as_of_date);

CREATE TABLE IF NOT EXISTS etl_monitoring.notification_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    delivery_id UUID NOT NULL UNIQUE,
    monitoring_id BIGINT REFERENCES etl_monitoring.monitoring(id),
    execution_id UUID NOT NULL,
    incident_key VARCHAR(255) NOT NULL,
    channel VARCHAR(30) NOT NULL CHECK (channel IN ('EMAIL','TELEGRAM')),
    severity VARCHAR(20) NOT NULL,
    event_type VARCHAR(50) NOT NULL,
    message TEXT NOT NULL,
    status VARCHAR(20) NOT NULL CHECK (status IN ('PENDING','SENT','FAILED')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    error_message TEXT,
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMIT;
