import pytest
from etl.monitoring import batch_runs
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, make_rows, source_cursor
from tests.support.staging import assert_failed

pytestmark = [pytest.mark.integration, pytest.mark.critical]


def test_RDR_001_extract_failure(db, monkeypatch):
    source = source_cursor(make_rows(7))
    observed = []
    run_ids = []

    def start(connection, monitoring_id, number):
        run_id = batch_runs.start_batch(connection, monitoring_id, number)
        run_ids.append(run_id)
        return run_id

    monkeypatch.setattr(pipeline, "start_batch", start)

    def fail(size):
        observed.append(db.execute(
            "SELECT id, status, row_count FROM etl_monitoring.batch_runs WHERE id = %s",
            (run_ids[0],),
        ).fetchone())
        raise RuntimeError("extract gagal")

    source.fetchmany.side_effect = fail
    with pytest.raises(RuntimeError, match="extract gagal"):
        pipeline.transfer(source, db, DAY)
    run_id, status, rows = observed[0]
    assert (status, rows) == ("RUNNING", 0)
    result = db.execute(
        """SELECT status, row_count, error_message, duration_seconds, memory_mb
           FROM etl_monitoring.batch_runs WHERE id = %s""", (run_id,)
    ).fetchone()
    assert result[:2] == ("FAILED", 0)
    assert result[2] == "RuntimeError"
    assert_failed(db, "EXTRACT")
    assert result[3] >= 0 and result[4] > 0


def test_RDR_002_second_extract_failure(db):
    source = source_cursor(make_rows(21))
    source.fetchmany.side_effect = [make_rows(20), TimeoutError()]
    with pytest.raises(TimeoutError):
        pipeline.transfer(source, db, DAY)
    assert_failed(db, "EXTRACT")
    assert db.execute("""
        SELECT status, current_stage, row_count, extract_duration_seconds IS NOT NULL,
               load_memory_mb IS NULL, transaction_duration_seconds IS NULL
        FROM etl_monitoring.batch_runs
        WHERE monitoring_id = (SELECT max(id) FROM etl_monitoring.monitoring)
        ORDER BY batch_number
    """).fetchall() == [
        ("SUCCESS", "COMPLETED", 20, True, False, False),
        ("FAILED", "EXTRACT", 0, True, True, True),
    ]
