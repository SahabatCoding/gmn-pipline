"""Amati publikasi melalui sesi kedua, tanpa membaca tabel yang sedang dikunci DDL."""

from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import DivisionByZero, LockNotAvailable

from etl.core.advisory_lock import TransferBusy, advisory_lock
from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.load.partition import partition_name
from etl.monitoring.transfer_runs import Run
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, apply_schema, make_rows, source_cursor

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.fixture(scope="module")
def evidence():
    directory = Path(__file__).resolve().parents[2] / "report"
    directory.mkdir(exist_ok=True)
    start = datetime.now().astimezone()
    path = directory / f"{start:%Y%m%d_%H%M%S_%f}_atomic_finalization.md"
    databases = []
    with path.open("x", encoding="utf-8") as report:
        report.write(
            f"# Finalisasi atomik PostgreSQL dua sesi\n\n{start:%Y-%m-%d %H:%M:%S %z}\n\n"
            "Sesi A memuat data simulasi. Sesi B memeriksa monitoring dan katalog partisi "
            "dalam satu snapshot. PASS berarti hasil sesuai skenario, termasuk kegagalan "
            "yang disengaja. Selama DDL, jumlah baris tidak dibaca.\n\n"
            "| Skenario | Status | Tahap | Validasi | Partisi | Terpasang | Baris induk | "
            "Baris staging | Hasil |\n| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |\n"
        )
        yield report, databases
        with connect_datamart(load_settings()) as db:
            remaining = db.execute(
                "SELECT count(*) FROM pg_database WHERE datname = ANY(%s)", (databases,)
            ).fetchone()[0]
        report.write(f"\nSisa database sementara setelah pembersihan {remaining}.\n")
        assert remaining == 0


def publication(other, uid):
    return other.execute("""
        SELECT m.status, m.current_stage, m.validation_status, m.partition_status,
               EXISTS (
                   SELECT FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                   WHERE i.inhparent = 'bronze_promas.trans_gadai'::regclass
                     AND c.relnamespace = 'bronze_promas'::regnamespace AND c.relname = %s
               )
        FROM etl_monitoring.monitoring m WHERE m.batch_id = %s
    """, (partition_name(DAY), uid)).fetchone()


@pytest.fixture
def scenario(isolated, evidence):
    db, other = isolated
    apply_schema(db)
    report, databases = evidence
    databases.append(db.info.dbname)
    uid = uuid4()
    assert db.info.backend_pid != other.info.backend_pid
    other.execute("SET statement_timeout = '3s'")

    def check(label, expected, rows=None):
        actual = publication(other, uid)
        counts = ("-", "-")
        if rows is not None:
            parent = other.execute(
                "SELECT count(*) FROM bronze_promas.trans_gadai WHERE batch_id = %s", (uid,)
            ).fetchone()[0]
            staging = other.execute(
                "SELECT to_regclass('bronze_promas.staging_trans_gadai') IS NOT NULL"
            ).fetchone()[0]
            staged = other.execute(
                "SELECT count(*) FROM bronze_promas.staging_trans_gadai"
            ).fetchone()[0] if staging else None
            counts = (parent, staged)
        passed = actual == expected and (rows is None or counts == rows)
        values = (label, *actual, *counts, "PASS" if passed else "FAIL")
        report.write("| " + " | ".join("NULL" if v is None else str(v) for v in values) + " |\n")
        report.flush()
        assert actual == expected
        if rows is not None:
            assert counts == rows

    yield db, other, uid, check
    with advisory_lock(other):
        pass
    assert other.execute("""
        SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'
        AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
    """).fetchone() == (0,)


SUCCESS = ("SUCCESS", "COMPLETED", "SUCCESS", "SUCCESS", True)


def test_TXF_001_one_publication(scenario, monkeypatch):
    db, other, uid, check = scenario
    finish = Run.finish
    attach = pipeline.attach_partition
    calls = []

    def before_attach(connection, day):
        with pytest.raises(LockNotAvailable), other.transaction():
            other.execute("LOCK TABLE bronze_promas.staging_trans_gadai IN ROW EXCLUSIVE MODE NOWAIT")
        attach(connection, day)

    def after_update(run, connection):
        finish(run, connection)
        calls.append(run.id)
        assert publication(connection, uid) == SUCCESS
        check("Sebelum COMMIT", ("RUNNING", "TRANSACTION", None, None, False))
        with pytest.raises(TransferBusy), advisory_lock(other):
            pytest.fail("Lock transfer sudah terlepas")

    monkeypatch.setattr(pipeline, "attach_partition", before_attach)
    monkeypatch.setattr(Run, "finish", after_update)
    assert pipeline.transfer(source_cursor(make_rows(45)), db, DAY, batch_id=uid) == (uid, True)
    assert len(calls) == 1
    check("Sesudah COMMIT", SUCCESS, (45, None))


@pytest.mark.parametrize("fault,change", [
    ("Batch kurang", "DELETE FROM etl_monitoring.batch_runs WHERE batch_number = 2"),
    ("Nomor terlewat", "UPDATE etl_monitoring.batch_runs SET batch_number = 4 WHERE batch_number = 2"),
    ("Batch FAILED", "UPDATE etl_monitoring.batch_runs SET status = 'FAILED' WHERE batch_number = 2"),
    ("Batch RUNNING", "UPDATE etl_monitoring.batch_runs SET status = 'RUNNING' WHERE batch_number = 2"),
    ("Total batch salah", "UPDATE etl_monitoring.batch_runs SET row_count = 4 WHERE batch_number = 3"),
    ("COUNT", 'DELETE FROM bronze_promas.staging_trans_gadai WHERE "idGadai" = 0'),
    ("SUM", 'UPDATE bronze_promas.staging_trans_gadai SET "nilaiPinjaman" = 7 WHERE "idGadai" = 1'),
    ("UUID", "UPDATE bronze_promas.staging_trans_gadai SET batch_id = gen_random_uuid()"),
    ("Tanggal", "UPDATE bronze_promas.staging_trans_gadai SET as_of_date = as_of_date + 1"),
])
def test_TXF_002_invalid_data(scenario, fault, change):
    db, other, uid, check = scenario

    def alter_last_batch(metrics):
        if metrics.row_count == 5:
            other.execute(change)

    _, matched = pipeline.transfer(source_cursor(make_rows(45)), db, DAY, alter_last_batch, batch_id=uid)
    assert not matched
    stage = "VALIDATE_BATCHES" if "batch_runs" in change else "VALIDATION"
    check(fault, ("FAILED", stage, "FAILED", None, False), (0, 44 if fault == "COUNT" else 45))
    count_diff, sum_diff, error = other.execute("""
        SELECT count_difference, sum_difference, error_message FROM etl_monitoring.monitoring
    """).fetchone()
    assert error
    if fault in ("UUID", "Tanggal"):
        assert (count_diff, sum_diff) == (0, 0)
    elif fault == "COUNT":
        assert count_diff == 1
    elif fault == "SUM":
        assert sum_diff != 0


@pytest.mark.parametrize("fault,stage", [
    ("query validasi", "VALIDATION"),
    ("attach", "ATTACH_PARTITION"),
    ("rename", "RENAME_PARTITION"),
    ("update", "FINALIZE_MONITORING"),
    ("nol baris", "FINALIZE_MONITORING"),
    ("sebelum COMMIT", "FINALIZE_MONITORING"),
])
def test_TXF_003_technical_rollback(scenario, monkeypatch, fault, stage):
    db, other, uid, check = scenario
    finish = Run.finish

    def fail_sql(connection, *args):
        connection.execute("SELECT 1/0")

    def update(run, connection):
        if not run.error:
            if fault == "update":
                fail_sql(connection)
            if fault == "nol baris":
                connection.execute("UPDATE etl_monitoring.monitoring SET status = 'FAILED'")
        finish(run, connection)
        if not run.error and fault == "sebelum COMMIT":
            raise RuntimeError("gagal sebelum commit")

    functions = {"query validasi": "validate_staging", "attach": "attach_partition",
                 "rename": "rename_partition"}
    if fault in functions:
        monkeypatch.setattr(pipeline, functions[fault], fail_sql)
    monkeypatch.setattr(Run, "finish", update)
    expected_error = RuntimeError if fault in ("nol baris", "sebelum COMMIT") else DivisionByZero
    with pytest.raises(expected_error):
        pipeline.transfer(source_cursor(make_rows(45)), db, DAY, batch_id=uid)
    results = (None, None) if fault == "query validasi" else ("SUCCESS", "FAILED")
    check(fault, ("FAILED", stage, *results, False), (0, 45))
    assert other.execute("""
        SELECT row_count FROM etl_monitoring.batch_runs WHERE status='SUCCESS' ORDER BY batch_number
    """).fetchall() == [(20,), (20,), (5,)]
    if fault != "query validasi":
        assert other.execute("""
            SELECT destination_count, count_difference, sum_difference FROM etl_monitoring.monitoring
        """).fetchone() == (45, 0, 0)


def test_TXF_004_empty_source(scenario):
    db, other, uid, check = scenario
    assert pipeline.transfer(source_cursor([]), db, DAY, batch_id=uid) == (uid, True)
    check("Sumber kosong", SUCCESS, (0, None))
    assert other.execute("""
        SELECT total_batches, source_sum, destination_sum FROM etl_monitoring.monitoring
    """).fetchone() == (0, None, None)


def test_TXF_005_duration_failure(scenario, monkeypatch, caplog):
    db, _, uid, check = scenario

    def fail_duration(run, connection):
        with connection.transaction():
            connection.execute("SELECT 1/0")

    monkeypatch.setattr(Run, "update_duration", fail_duration)
    assert pipeline.transfer(source_cursor(make_rows(45)), db, DAY, batch_id=uid) == (uid, True)
    check("Metrik gagal", SUCCESS, (45, None))
    assert "Durasi finalisasi" in caplog.text
