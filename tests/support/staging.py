from datetime import timedelta
from uuid import uuid4
import pytest
from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.load.partition import partition_name
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY


def relation_exists(db, name):
    return db.execute("SELECT to_regclass(%s) IS NOT NULL", ("bronze_promas." + name,)).fetchone()[0]


def row_counts(db):
    return db.execute(
        """
        SELECT (SELECT count(*) FROM etl_monitoring.monitoring),
               (SELECT count(*) FROM bronze_promas.trans_gadai)
        """
    ).fetchone()


@pytest.fixture
def db(monkeypatch):
    ids = []

    original = pipeline.monitor_run

    def track_run(connection, **kwargs):
        kwargs["batch_id"] = kwargs.get("batch_id") or uuid4()
        ids.append(kwargs["batch_id"])
        return original(connection, **kwargs)

    monkeypatch.setattr(pipeline, "monitor_run", track_run)
    with connect_datamart(load_settings()) as connection:
        # Buka transaksi luar agar semua perubahan dalam transfer() bisa dibatalkan setelah tes.
        before = row_counts(connection)
        names = ["staging_trans_gadai", partition_name(DAY), partition_name(DAY + timedelta(days=1))]
        assert not any(relation_exists(connection, name) for name in names)
        try:
            yield connection
        finally:
            connection.rollback()
            assert row_counts(connection) == before
            assert not any(relation_exists(connection, name) for name in names)
            for batch_id in ids:
                assert connection.execute(
                    """
                    SELECT batch_id FROM etl_monitoring.monitoring WHERE batch_id = %s
                    UNION ALL
                    SELECT batch_id FROM bronze_promas.trans_gadai WHERE batch_id = %s
                    """,
                    (batch_id, batch_id),
                ).fetchone() is None


def validation_row(db, batch_id):
    return db.execute(
        """
        SELECT destination_count, destination_sum, count_difference, sum_difference
        FROM etl_monitoring.monitoring WHERE batch_id = %s
        """,
        (batch_id,),
    ).fetchone()


def assert_failed(db, stage, validation=None, partition=None):
    assert db.execute("""
        SELECT status,current_stage,validation_status,partition_status,
               error_message IS NOT NULL,finished_at >= started_at
        FROM etl_monitoring.monitoring ORDER BY id DESC LIMIT 1
    """).fetchone() == ("FAILED", stage, validation, partition, True, True)
