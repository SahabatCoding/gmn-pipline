from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, NotNullViolation, UniqueViolation

from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.load.copy import insert_details
from etl.load.partition import partition_name
from etl.load.staging import create_staging
from etl.monitoring import batch_runs
from etl.monitoring.transfer_runs import insert_monitoring
from etl.pipelines import transfer as pipeline
from etl.validation.batches import validate_batches
from etl.monitoring.transfer_runs import Run
from tests.helpers import DAY, make_rows, source_cursor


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


@pytest.mark.parametrize("size,sizes", [(0, []), (7, [7]), (20, [20]), (45, [20, 20, 5])])
def test_transfer(db, size, sizes, caplog):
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


def test_missing_null_nosbg_row_prevents_attach(db, monkeypatch):
    def skip_first_row(cursor, batch_id, day, rows):
        insert_details(cursor, batch_id, day, rows[1:])

    monkeypatch.setattr(pipeline, "insert_details", skip_first_row)
    batch_id, matches = pipeline.transfer(source_cursor(make_rows(2)), db, DAY)
    assert not matches
    assert validation_row(db, batch_id) == (1, 1.25, 1, 0)
    assert not relation_exists(db, partition_name(DAY))


@pytest.mark.parametrize(
    "source_total,rows,expected",
    [
        (3.25, make_rows(2), (2, 1.25, 0, 2)),
        (None, make_rows(2), (2, 1.25, 0, None)),
        (5, make_rows(1), (1, None, 0, None)),
    ],
)
def test_mismatch_keeps_staging(db, source_total, rows, expected):
    source = source_cursor(rows)
    source.fetchone.return_value = (len(rows), source_total)
    batch_id, matches = pipeline.transfer(source, db, DAY)
    assert not matches
    assert validation_row(db, batch_id) == expected
    assert_failed(db, "VALIDATION", "FAILED")
    assert not relation_exists(db, partition_name(DAY))
    with pytest.raises(ValueError, match="Staging"):
        pipeline.transfer(source_cursor([]), db, DAY)
    assert db.execute(
        "SELECT count(*) FROM bronze_promas.staging_trans_gadai WHERE batch_id = %s",
        (batch_id,),
    ).fetchone() == (len(rows),)


@pytest.mark.parametrize("column", ["batch_id", "as_of_date", "idGadai"])
def test_required_columns(db, column):
    create_staging(db, DAY)
    values = {"batch_id": uuid4(), "as_of_date": DAY, "idGadai": 1}
    values[column] = None
    rows = [(values["idGadai"], None, None, None, None)]
    with db.cursor() as cursor, pytest.raises(NotNullViolation) as error:
        insert_details(cursor, values["batch_id"], values["as_of_date"], rows)
    assert error.value.diag.column_name == column


@pytest.mark.parametrize("duplicate", [(1, "other"), (2, "same")])
def test_unique_per_date(db, duplicate):
    create_staging(db, DAY)
    with db.cursor() as cursor:
        insert_details(cursor, uuid4(), DAY, [(1, "same", None, None, None)])
        with pytest.raises(UniqueViolation):
            insert_details(cursor, uuid4(), DAY, [(*duplicate, None, None, None)])


def test_same_rows_different_dates(db):
    for day in (DAY, DAY + timedelta(days=1)):
        _, matches = pipeline.transfer(source_cursor(make_rows(2)), db, day)
        assert matches
    with pytest.raises(ValueError, match="Partisi"):
        pipeline.transfer(source_cursor([]), db, DAY)


def test_no_monitoring_row(db):
    create_staging(db, DAY)
    with pytest.raises(RuntimeError, match="tepat satu"):
        validate_batches(db, Run(-1, uuid4()), DAY)


def test_second_batch_failure(db, caplog):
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


def test_wrong_uuid_fails_validation(db, monkeypatch):
    def insert_orphan(cursor, batch_id, day, rows):
        insert_details(cursor, uuid4(), day, rows)

    before = row_counts(db)
    monkeypatch.setattr(pipeline, "insert_details", insert_orphan)
    _, matches = pipeline.transfer(source_cursor(make_rows(2)), db, DAY)
    assert not matches
    assert_failed(db, "VALIDATION", "FAILED")
    assert relation_exists(db, "staging_trans_gadai")
    assert not relation_exists(db, partition_name(DAY))
    assert row_counts(db) == (before[0] + 1, before[1])


@pytest.mark.parametrize("number,rows,status", [(0, 1, "SUCCESS"), (1, -1, "FAILED"), (1, 0, "OTHER")])
def test_batch_checks(db, number, rows, status):
    monitoring_id, _ = insert_monitoring(db, 0, None)
    with pytest.raises(CheckViolation):
        db.execute(
            """INSERT INTO etl_monitoring.batch_runs (monitoring_id, batch_number, row_count, status)
               VALUES (%s, %s, %s, %s)""",
            (monitoring_id, number, rows, status),
        )


def test_batch_keys(db):
    with pytest.raises(ForeignKeyViolation):
        batch_runs.start_batch(db, -1, 1)
    monitoring_id, _ = insert_monitoring(db, 0, None)
    batch_runs.start_batch(db, monitoring_id, 1)
    with pytest.raises(UniqueViolation):
        batch_runs.start_batch(db, monitoring_id, 1)


def test_extract_failure(db, monkeypatch):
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


def test_status_failure_rolls_back_copy(db, monkeypatch):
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


def assert_failed(db, stage, validation=None, partition=None):
    assert db.execute("""
        SELECT status,current_stage,validation_status,partition_status,
               error_message IS NOT NULL,finished_at >= started_at
        FROM etl_monitoring.monitoring ORDER BY id DESC LIMIT 1
    """).fetchone() == ("FAILED", stage, validation, partition, True, True)


def test_aggregation_failed(db):
    source = source_cursor([])
    source.execute.side_effect = RuntimeError("password=secret")
    with pytest.raises(RuntimeError):
        pipeline.transfer(source, db, DAY)
    assert_failed(db, "SOURCE_AGGREGATION")
    assert db.execute("""
        SELECT error_message, total_batches FROM etl_monitoring.monitoring ORDER BY id DESC LIMIT 1
    """).fetchone() == ("RuntimeError", None)


def test_staging_failure(db):
    create_staging(db, DAY)
    before = row_counts(db)
    source = source_cursor([])
    with pytest.raises(ValueError, match="Staging"):
        pipeline.transfer(source, db, DAY)
    source.execute.assert_not_called()
    assert row_counts(db) == before


def test_second_extract_failure(db):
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
