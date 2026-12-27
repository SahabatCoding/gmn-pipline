from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, NotNullViolation, UniqueViolation

from etl.config import load_settings
from etl.monitoring.destination import connect_datamart, insert_monitoring
from etl.staging import batch_runs, service
from etl.staging.destination import (
    create_staging,
    insert_details,
    partition_name,
    validate_staging,
)

DAY = date(2099, 12, 30)


def make_rows(size):
    return [
        (i, f"test-{i}", i + 0.25, 2.5, DAY) if i % 2 else (i, None, None, None, None)
        for i in range(size)
    ]


def source_cursor(rows):
    cursor = Mock()
    amounts = [row[2] for row in rows if row[2] is not None]
    cursor.fetchone.return_value = (len(rows), sum(amounts) if amounts else None)
    cursor.fetchmany.side_effect = [rows[i:i + 20] for i in range(0, len(rows), 20)] + [[]]
    return cursor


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

    def track_insert(connection, count, total):
        row_id, batch_id = insert_monitoring(connection, count, total)
        ids.append(batch_id)
        return row_id, batch_id

    monkeypatch.setattr(service, "insert_monitoring", track_insert)
    with connect_datamart(load_settings()) as connection:
        # Start an outer transaction so transfer() uses a savepoint, never a real commit.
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
    rows = make_rows(size)
    source = source_cursor(rows)
    metrics = []
    batch_id, matches = service.transfer(source, db, DAY, metrics.append)
    assert matches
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
        SELECT batch_number, row_count, b.status, error_message, duration_seconds, memory_mb
        FROM etl_monitoring.batch_runs b JOIN etl_monitoring.monitoring m ON m.id = b.monitoring_id
        WHERE m.batch_id = %s ORDER BY batch_number
        """,
        (batch_id,),
    ).fetchall()
    assert [run[:4] for run in runs] == [
        (i, n, "SUCCESS", None) for i, n in enumerate(sizes, 1)
    ]
    for run, metric in zip(runs, metrics):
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

    monkeypatch.setattr(service, "insert_details", skip_first_row)
    batch_id, matches = service.transfer(source_cursor(make_rows(2)), db, DAY)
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
    batch_id, matches = service.transfer(source, db, DAY)
    assert not matches
    assert validation_row(db, batch_id) == expected
    assert not relation_exists(db, partition_name(DAY))
    with pytest.raises(ValueError, match="Staging"):
        service.transfer(source_cursor([]), db, DAY)
    assert db.execute(
        "SELECT count(*) FROM bronze_promas.staging_trans_gadai WHERE batch_id = %s",
        (batch_id,),
    ).fetchone() == (len(rows),)


def test_measurement_order(monkeypatch):
    events = []
    times = iter([1, 4, 10, 12])
    samples = iter([35, 37])
    batches = iter([make_rows(20), make_rows(1)])

    def clock():
        events.append("time")
        return next(times)

    def memory():
        events.append("rss")
        return SimpleNamespace(rss=next(samples) * 1024 ** 2)

    def fetch(size):
        events.append("fetch")
        return next(batches)

    source = Mock()
    source.fetchmany.side_effect = fetch
    source.execute.side_effect = lambda query: events.append("select")
    monkeypatch.setattr(service, "perf_counter", clock)
    monkeypatch.setattr(service.psutil, "Process", lambda: SimpleNamespace(memory_info=memory))
    monkeypatch.setattr(service, "insert_details", lambda *args: events.append("insert"))
    monkeypatch.setattr(service, "start_batch", lambda *args: events.append("running"))
    monkeypatch.setattr(service, "mark_loaded", lambda *args: events.append("success"))
    metrics = list(service.load_batches(source, MagicMock(), 1, uuid4(), DAY, 21))
    assert metrics == [
        service.BatchMetrics(20, 35, 3),
        service.BatchMetrics(1, 37, 2),
    ]
    end = ["fetch", "insert", "time", "rss", "success"]
    assert events == ["running", "time", "select"] + end + ["running", "time"] + end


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
        _, matches = service.transfer(source_cursor(make_rows(2)), db, day)
        assert matches
    with pytest.raises(ValueError, match="Partisi"):
        service.transfer(source_cursor([]), db, DAY)


def test_no_monitoring_row(db):
    create_staging(db, DAY)
    with pytest.raises(RuntimeError, match="tepat satu"):
        validate_staging(db, uuid4())


def test_second_batch_failure(db, caplog):
    before = row_counts(db)
    rows = make_rows(20)
    metrics = []
    with pytest.raises(UniqueViolation):
        service.transfer(source_cursor(rows + [make_rows(21)[20], rows[0]]), db, DAY, metrics.append)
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


def test_missing_parent_fails_at_attach(db, monkeypatch):
    def insert_orphan(cursor, batch_id, day, rows):
        insert_details(cursor, uuid4(), day, rows)

    before = row_counts(db)
    monkeypatch.setattr(service, "insert_details", insert_orphan)
    with pytest.raises(ForeignKeyViolation):
        service.transfer(source_cursor(make_rows(2)), db, DAY)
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

    monkeypatch.setattr(service, "start_batch", start)

    def fail(size):
        observed.append(db.execute(
            "SELECT id, status, row_count FROM etl_monitoring.batch_runs WHERE id = %s",
            (run_ids[0],),
        ).fetchone())
        raise RuntimeError("extract gagal")

    source.fetchmany.side_effect = fail
    with pytest.raises(RuntimeError, match="extract gagal"):
        service.transfer(source, db, DAY)
    run_id, status, rows = observed[0]
    assert (status, rows) == ("RUNNING", 0)
    result = db.execute(
        """SELECT status, row_count, error_message, duration_seconds, memory_mb
           FROM etl_monitoring.batch_runs WHERE id = %s""", (run_id,)
    ).fetchone()
    assert result[:2] == ("FAILED", 0)
    assert "extract gagal" in result[2]
    assert result[3] >= 0 and result[4] > 0


def test_retry_status_without_copy(db, monkeypatch):
    finish = batch_runs.finish_batch
    calls = []

    def fail_once(connection, run_id, metrics):
        calls.append(run_id)
        if len(calls) == 1:
            raise UniqueViolation("update gagal")
        finish(connection, run_id, metrics)

    monkeypatch.setattr(batch_runs, "finish_batch", fail_once)
    copy = Mock(wraps=insert_details)
    monkeypatch.setattr(service, "insert_details", copy)
    _, matches = service.transfer(source_cursor(make_rows(7)), db, DAY)
    assert matches
    assert len(calls) == 2 and calls[0] == calls[1]
    copy.assert_called_once()


def test_custom_batch_size(monkeypatch, caplog):
    from etl.staging import progress

    clock = iter(range(100))
    monkeypatch.setattr(progress, "perf_counter", lambda: next(clock))
    source = source_cursor(make_rows(7))
    source.fetchmany.side_effect = [make_rows(3), make_rows(3), make_rows(1)]
    start = Mock()
    monkeypatch.setattr(service, "start_batch", start)
    for name in ("create_staging", "insert_details", "mark_loaded", "attach_partition"):
        monkeypatch.setattr(service, name, Mock())
    monkeypatch.setattr(service, "insert_monitoring", Mock(return_value=(1, uuid4())))
    monkeypatch.setattr(service, "validate_staging", Mock(return_value=True))
    metrics = []
    service.transfer(source, MagicMock(), DAY, metrics.append, batch_size=3)
    assert [item.row_count for item in metrics] == [3, 3, 1]
    assert [c.args[0] for c in source.fetchmany.call_args_list] == [3, 3, 3]
    assert [c.args[2] for c in start.call_args_list] == [1, 2, 3]

    logs = caplog.messages
    assert logs.index("MySQL | COUNT dan SUM mulai") < logs.index(
        "MySQL | COUNT dan SUM selesai dalam 1,000 detik"
    ) < logs.index("Batch 1/3 | SELECT detail mulai") < logs.index(
        "Batch 1/3 | Extract MySQL mulai"
    )
    assert "Batch 1/3 | COMMIT berhasil dalam 1,000 detik" in logs
    assert "Akumulasi Extract MySQL | 3,000 detik" in logs
    assert "Akumulasi SELECT detail | 1,000 detik" in logs
    assert "Tahap terlama | batch_runs RUNNING | 3,000 detik" in logs
