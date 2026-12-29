from unittest.mock import Mock
import pytest
from psycopg.errors import UniqueViolation
from etl.load.copy import insert_details
from etl.load.partition import partition_name
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, make_rows, source_cursor
from tests.support.staging import relation_exists, row_counts, assert_failed

pytestmark = [pytest.mark.integration, pytest.mark.critical]


def test_CPY_001_second_batch_failure(db, caplog):
    caplog.set_level("INFO")
    before = row_counts(db)
    rows = make_rows(20)
    metrics = []
    with pytest.raises(UniqueViolation):
        pipeline.transfer(source_cursor(rows + [make_rows(21)[20], rows[0]]), db, DAY, metrics.append)
    assert_failed(db, "LOAD")
    assert [m.row_count for m in metrics] == [20]
    assert any(record.levelname == "ERROR" and "Batch 2/2 | COPY PostgreSQL gagal" in record.message
               and "UniqueViolation" in record.message for record in caplog.records)
    assert len([line for line in caplog.messages if "RAM " in line]) == 1
    assert "20/22 baris" in caplog.text
    assert db.execute("SELECT count(*) FROM bronze_promas.staging_trans_gadai").fetchone() == (20,)
    assert row_counts(db) == (before[0] + 1, before[1])
    assert not relation_exists(db, partition_name(DAY))
    assert db.execute(
        """
        SELECT b.status, b.row_count, b.error_message IS NOT NULL
        FROM etl_monitoring.batch_runs b JOIN etl_monitoring.monitoring m ON b.monitoring_id = m.id
        WHERE m.batch_id IN (SELECT batch_id FROM bronze_promas.staging_trans_gadai)
        ORDER BY b.batch_number
        """
    ).fetchall() == [("SUCCESS", 20, False), ("FAILED", 0, True)]


def test_CPY_002_status_failure_rolls_back_copy(db, monkeypatch):
    failure = Mock(side_effect=UniqueViolation("update gagal"))
    monkeypatch.setattr(pipeline, "mark_success", failure)
    copy = Mock(wraps=insert_details)
    monkeypatch.setattr(pipeline, "insert_details", copy)
    with pytest.raises(UniqueViolation):
        pipeline.transfer(source_cursor(make_rows(7)), db, DAY)
    failure.assert_called_once()
    copy.assert_called_once()
    assert db.execute("SELECT COUNT(*) FROM bronze_promas.staging_trans_gadai").fetchone() == (0,)
    assert_failed(db, "TRANSACTION")
