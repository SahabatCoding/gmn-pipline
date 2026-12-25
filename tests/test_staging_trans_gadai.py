from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation, NotNullViolation, UniqueViolation

from etl.config import load_settings
from etl.monitoring.destination import connect_datamart, insert_monitoring
from etl.staging import service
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
    cursor.fetchone.return_value = (
        sum(row[1] is not None for row in rows),
        sum(amounts) if amounts else None,
    )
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
def test_transfer(db, size, sizes):
    rows = make_rows(size)
    source = source_cursor(rows)
    metrics = []
    batch_id, matches = service.transfer(source, db, DAY, metrics.append)
    assert matches
    assert [m.row_count for m in metrics] == sizes
    assert all(m.duration_seconds >= 0 and m.extract_mib > 0 and m.load_mib > 0 for m in metrics)
    assert source.execute.call_count == 2
    assert source.fetchmany.call_count == len(sizes) + 1
    assert all(call.args == (20,) for call in source.fetchmany.call_args_list)
    count, total = source.fetchone.return_value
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


@pytest.mark.parametrize(
    "source_total,rows,expected",
    [
        ((2, 1.25), make_rows(2), (1, 1.25, 1, 0)),
        ((1, 3.25), make_rows(2), (1, 1.25, 0, 2)),
        ((1, None), make_rows(2), (1, 1.25, 0, None)),
        ((0, 5), make_rows(1), (0, None, 0, None)),
    ],
)
def test_mismatch_keeps_staging(db, source_total, rows, expected):
    source = source_cursor(rows)
    source.fetchone.return_value = source_total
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
    times = iter([1, 4, 10, 12, 13])
    samples = iter([32, 35, 36, 37])
    batches = iter([make_rows(20), make_rows(1), []])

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
    metrics = list(service.load_batches(source, MagicMock(), uuid4(), DAY))
    assert metrics == [
        service.BatchMetrics(20, 32, 35, 3),
        service.BatchMetrics(1, 36, 37, 2),
    ]
    cycle = ["time", "fetch", "rss", "insert", "rss", "time"]
    assert events == ["select"] + cycle * 2 + ["time", "fetch"]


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


def test_second_batch_failure(db):
    before = row_counts(db)
    rows = make_rows(20)
    metrics = []
    with pytest.raises(UniqueViolation):
        service.transfer(source_cursor(rows + [rows[0]]), db, DAY, metrics.append)
    assert [m.row_count for m in metrics] == [20]
    assert not relation_exists(db, "staging_trans_gadai")
    assert row_counts(db) == before


def test_missing_parent_fails_at_attach(db, monkeypatch):
    def insert_orphan(cursor, batch_id, day, rows):
        insert_details(cursor, uuid4(), day, rows)

    before = row_counts(db)
    monkeypatch.setattr(service, "insert_details", insert_orphan)
    with pytest.raises(ForeignKeyViolation):
        service.transfer(source_cursor(make_rows(2)), db, DAY)
    assert not relation_exists(db, "staging_trans_gadai")
    assert not relation_exists(db, partition_name(DAY))
    assert row_counts(db) == before
