import pytest
from etl.load.partition import partition_name
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, make_rows, source_cursor
from tests.support.staging import relation_exists, validation_row

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.mark.parametrize("size,sizes", [(0, []), (7, [7]), (20, [20]), (45, [20, 20, 5])])
def test_TRF_001_transfer(db, size, sizes, caplog):
    caplog.set_level("INFO")
    rows = make_rows(size)
    source = source_cursor(rows)
    metrics = []
    batch_id, matches = pipeline.transfer(source, db, DAY, metrics.append)
    assert matches
    assert db.execute("""
        SELECT status, run_type, current_stage, validation_status, partition_status,
               batch_size, total_batches, as_of_date, finished_at >= started_at,
               updated_at >= started_at, duration_seconds >= 0
        FROM etl_monitoring.monitoring WHERE batch_id = %s
    """, (batch_id,)).fetchone() == (
        "SUCCESS", "TRANSFER", "COMPLETED", "SUCCESS", "SUCCESS",
        20, len(sizes), DAY, True, True, True,
    )
    logs = caplog.messages
    assert sum("SELECT detail mulai" in line for line in logs) == int(size > 0)
    assert sum("SAVEPOINT selesai" in line for line in logs) == len(sizes)
    assert not any("COMMIT berhasil" in line for line in logs)
    progress = [line for line in logs if "RAM " in line]
    if size == 45:
        assert len(progress) == 3
        for line, expected in zip(progress, ("20/45 baris | 44,44%", "40/45 baris | 88,89%",
                                             "45/45 baris | 100,00%")):
            assert expected in line
    if not size:
        assert "0 baris, tidak ada batch" in logs
        assert not progress
    assert [m.row_count for m in metrics] == sizes
    assert all(m.duration_seconds >= 0 and m.memory_mb > 0 for m in metrics)
    assert source.execute.call_count == (2 if size else 1)
    assert source.fetchmany.call_count == len(sizes)
    assert all(call.args == (20,) for call in source.fetchmany.call_args_list)
    count, total = source.fetchone.return_value
    assert count == size
    runs = db.execute(
        """
        SELECT batch_number, row_count, b.status, b.error_message, b.duration_seconds, b.memory_mb,
               b.current_stage, b.finished_at >= b.started_at, extract_duration_seconds,
               load_duration_seconds, transaction_duration_seconds, extract_memory_mb, load_memory_mb
        FROM etl_monitoring.batch_runs b JOIN etl_monitoring.monitoring m ON m.id = b.monitoring_id
        WHERE m.batch_id = %s ORDER BY batch_number
        """,
        (batch_id,),
    ).fetchall()
    assert [run[:4] for run in runs] == [
        (i, n, "SUCCESS", None) for i, n in enumerate(sizes, 1)
    ]
    for run, metric in zip(runs, metrics):
        assert run[6:8] == ("COMPLETED", True)
        assert all(value >= 0 for value in run[8:11]) and min(run[11:]) > 0
        assert float(run[4]) == pytest.approx(metric.duration_seconds, abs=0.00051)
        assert float(run[5]) == pytest.approx(metric.memory_mb, abs=0.0051)
    assert validation_row(db, batch_id) == (count, total, 0, None if total is None else 0)
    assert not relation_exists(db, "staging_trans_gadai")
    assert relation_exists(db, partition_name(DAY))
    actual = db.execute(
        """
        SELECT as_of_date, "idGadai", "noSbg", "nilaiPinjaman", "biayaAdmin", "tglJatuhTempo"
        FROM bronze_promas.trans_gadai WHERE batch_id = %s ORDER BY "idGadai"
        """,
        (batch_id,),
    ).fetchall()
    assert actual == [(DAY, *row) for row in rows]
