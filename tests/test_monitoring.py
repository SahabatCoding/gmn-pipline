from decimal import Decimal

import pytest

from etl.config import load_settings
from etl.monitoring.destination import connect_datamart, insert_monitoring
from etl.monitoring.source import read_source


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
        row_id = insert_monitoring(db, count, total)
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
        assert row[4:] == (None, None, None, None, None)
    finally:
        db.rollback()
        if row_id is not None:
            remaining = db.execute(
                "SELECT 1 FROM etl_monitoring.monitoring WHERE id = %s", (row_id,)
            ).fetchone()
            assert remaining is None


def test_mysql_to_monitoring(datamart):
    count, total = read_source(load_settings())
    check_insert(datamart, count, total)


@pytest.mark.parametrize("count,total", [(0, None), (2, Decimal("123456789012345.67"))])
def test_monitoring_values(datamart, count, total):
    check_insert(datamart, count, total)
