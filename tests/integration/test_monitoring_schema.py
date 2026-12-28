"""Uji migrasi dan visibilitas commit hanya pada database sementara milik tes."""

from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from etl.core.config import database_config, load_settings
from etl.core.connections import connect_datamart
from etl.pipelines.transfer import transfer
from tests.helpers import DAY, make_rows, source_cursor


@pytest.fixture
def isolated():
    name = "gmn_test_" + uuid4().hex
    options = database_config(load_settings(), "POSTGRES")
    with connect_datamart(load_settings()) as admin:
        admin.autocommit = True
        allowed = admin.execute(
            "SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]
        if not allowed:
            pytest.skip("Uji terisolasi memerlukan hak CREATEDB")
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            options.pop("database")
            options["dbname"] = name
            with psycopg.connect(**options) as db, psycopg.connect(**options) as other:
                other.autocommit = True
                yield db, other
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


SCHEMA = (Path(__file__).parents[2] / "sql/schema.sql").read_text(encoding="utf-8")


def apply_schema(db):
    db.autocommit = True
    db.execute(SCHEMA)
    db.autocommit = False


def test_upgrade(isolated):
    db, _ = isolated
    # Buat tabel versi sebelumnya dengan satu pasangan monitoring dan batch.
    db.execute("""
        CREATE SCHEMA etl_monitoring;
        CREATE TABLE etl_monitoring.monitoring (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            batch_id UUID NOT NULL DEFAULT gen_random_uuid(),
            source_sum NUMERIC, source_count BIGINT, destination_sum NUMERIC,
            destination_count BIGINT, count_difference BIGINT, sum_difference NUMERIC,
            status VARCHAR(20) NOT NULL DEFAULT 'PENDING', created_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE etl_monitoring.batch_runs (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            monitoring_id BIGINT NOT NULL REFERENCES etl_monitoring.monitoring(id),
            batch_number INTEGER NOT NULL, row_count INTEGER DEFAULT 0,
            duration_seconds NUMERIC(12,3), memory_mb NUMERIC(12,2),
            status VARCHAR(20) DEFAULT 'RUNNING', error_message TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW(), UNIQUE(monitoring_id, batch_number)
        )
    """)
    key, uid = db.execute(
        "INSERT INTO etl_monitoring.monitoring(source_count) VALUES (7) RETURNING id,batch_id"
    ).fetchone()
    db.execute("INSERT INTO etl_monitoring.batch_runs(monitoring_id,batch_number) VALUES (%s,1)", (key,))
    db.commit()
    apply_schema(db)
    apply_schema(db)
    assert db.execute("""
        SELECT m.batch_id, m.source_count, m.started_at, b.batch_number, b.load_memory_mb
        FROM etl_monitoring.monitoring m JOIN etl_monitoring.batch_runs b ON m.id=b.monitoring_id
    """).fetchall() == [(uid, 7, None, 1, None)]
    with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
        db.execute("UPDATE etl_monitoring.monitoring SET status='OTHER'")


def test_visible_before_query(isolated):
    db, other = isolated
    apply_schema(db)
    apply_schema(db)
    source = source_cursor(make_rows(2))

    def inspect(query):
        if "COUNT(*)" in query:
            assert other.execute("""
                SELECT status,current_stage,source_count FROM etl_monitoring.monitoring
            """).fetchall() == [("RUNNING", "SOURCE_AGGREGATION", None)]

    source.execute.side_effect = inspect
    _, matched = transfer(source, db, DAY)
    assert matched
    assert other.execute("""
        SELECT status,validation_status,partition_status FROM etl_monitoring.monitoring
    """).fetchall() == [("SUCCESS", "SUCCESS", "SUCCESS")]
