from decimal import Decimal
from uuid import UUID

import pytest
from psycopg.errors import NotNullViolation

from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.extract.aggregates import read_source
from etl.monitoring.transfer_runs import insert_monitoring

pytestmark = [pytest.mark.integration]


@pytest.fixture
def datamart():
    with connect_datamart(load_settings()) as db:
        assert db.execute(
            "SELECT to_regclass('etl_monitoring.monitoring')"
        ).fetchone()[0] is not None, "Jalankan sql/schema.sql di datamart_dev terlebih dahulu"
        db.rollback()
        yield db


def check_insert(db, count, total):
    row_id = None
    try:
        row_id, batch_id = insert_monitoring(db, count, total)
        row = db.execute(
            """
            SELECT source_count, source_sum, status, created_at,
                   batch_id, destination_sum, destination_count,
                   count_difference, sum_difference
            FROM etl_monitoring.monitoring WHERE id = %s
            """,
            (row_id,),
        ).fetchone()
        assert row is not None
        assert row[:3] == (count, total, "PENDING")
        assert row[3] is not None
        assert isinstance(row[4], UUID)
        assert row[4] == batch_id
        assert row[5:] == (None, None, None, None)
        return row[4]
    finally:
        db.rollback()
        if row_id is not None:
            remaining = db.execute(
                "SELECT 1 FROM etl_monitoring.monitoring WHERE id = %s", (row_id,)
            ).fetchone()
            assert remaining is None


def test_MON_001_mysql_to_monitoring(datamart):
    count, total = read_source(load_settings())
    check_insert(datamart, count, total)


def test_MON_002_each_insert_generates_a_new_batch_id(datamart):
    first = check_insert(datamart, 1, Decimal("10.00"))
    second = check_insert(datamart, 1, Decimal("10.00"))
    assert first != second


def test_MON_003_batch_id_cannot_be_null(datamart):
    try:
        assert datamart.execute(
            "SELECT 1 FROM etl_monitoring.monitoring WHERE batch_id IS NULL LIMIT 1"
        ).fetchone() is None
        with pytest.raises(NotNullViolation) as error:
            datamart.execute(
                "INSERT INTO etl_monitoring.monitoring (batch_id) VALUES (NULL)"
            )
        assert error.value.diag.column_name == "batch_id"
    finally:
        datamart.rollback()


@pytest.mark.parametrize("count,total", [(0, None), (2, Decimal("123456789012345.67"))])
def test_MON_004_monitoring_values(datamart, count, total):
    check_insert(datamart, count, total)


def test_MON_005_source_only(datamart, monkeypatch):
    from contextlib import nullcontext
    from etl.pipelines import monitoring

    datamart.execute("SELECT 1")
    monkeypatch.setattr(monitoring, "connect_datamart", lambda settings: nullcontext(datamart))
    monkeypatch.setattr(monitoring, "read_source", lambda settings: (7, 25))
    try:
        monitoring.main()
        assert datamart.execute("""
            SELECT run_type,status,current_stage,source_count,source_sum,validation_status,
                   partition_status,batch_size,total_batches,destination_table,
                   EXISTS (SELECT FROM etl_monitoring.batch_runs WHERE monitoring_id=m.id)
            FROM etl_monitoring.monitoring m ORDER BY id DESC LIMIT 1
        """).fetchone() == (
            "SOURCE_ONLY", "SUCCESS", "COMPLETED", 7, 25, None, None, None, None, None, False
        )
    finally:
        datamart.rollback()
