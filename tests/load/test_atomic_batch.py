"""Amati satu batch dari sesi lain sebelum dan sesudah transaksi PostgreSQL."""

from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.errors import DivisionByZero, UniqueViolation

from etl.core.advisory_lock import TransferBusy, advisory_lock
from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, apply_schema, batch_balance, make_rows, source_cursor

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.fixture(scope="module")
def evidence():
    directory = Path(__file__).resolve().parents[2] / "report"
    directory.mkdir(exist_ok=True)
    start = datetime.now().astimezone()
    path = directory / f"{start:%Y%m%d_%H%M%S_%f}_atomic_batch.md"
    databases = []
    with path.open("x", encoding="utf-8") as report:
        report.write(
            f"# Uji transaksi batch PostgreSQL dua sesi\n\n{start:%Y-%m-%d %H:%M:%S %z}\n\n"
            "Sumber simulasi 45 baris, ukuran batch 20. Sesi A menjalankan transfer. "
            "Sesi B membaca data yang sudah di-commit sebelum pemasangan partisi. "
            "PASS berarti kondisi yang terlihat sesuai skenario, termasuk kegagalan yang disengaja.\n\n"
            "| Skenario | Batch | Status | Baris batch | Staging | Total SUCCESS | Selisih | Hasil |\n"
            "| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |\n"
        )
        yield report, databases

        # Fixture isolated sudah menutup kedua sesi dan menghapus database setiap skenario.
        with connect_datamart(load_settings()) as admin:
            remaining = admin.execute(
                "SELECT count(*) FROM pg_database WHERE datname = ANY(%s)", (databases,)
            ).fetchone()[0]
        report.write(f"\nSisa database sementara beserta data dan lock uji setelah tes {remaining}.\n")
        assert remaining == 0


@pytest.fixture
def scenario(isolated, evidence):
    db, other = isolated
    report, names = evidence
    names.append(db.info.dbname)
    apply_schema(db)
    assert db.info.backend_pid != other.info.backend_pid
    other.execute("SET statement_timeout = '3s'")
    batch_id = uuid4()

    def check(label, number, status, count, expected):
        staged, successful = batch_balance(other, batch_id)
        row = other.execute(
            """SELECT b.status, b.row_count, b.finished_at, b.duration_seconds,
                      b.transaction_duration_seconds, b.memory_mb
               FROM etl_monitoring.batch_runs b
               JOIN etl_monitoring.monitoring m ON m.id=b.monitoring_id
               WHERE m.batch_id=%s AND b.batch_number=%s""", (batch_id, number)
        ).fetchone()
        actual = row[:2] if row else ("Tidak ada", None)
        ok = actual == (status, count) and staged == successful == expected
        report.write(f"| {label} | {number} | {actual[0]} | {actual[1]} | {staged} | "
                     f"{successful} | {staged - successful} | {'PASS' if ok else 'FAIL'} |\n")
        report.flush()
        assert ok
        return row[2:]

    yield db, other, batch_id, check
    # Sesi A masih hidup. Lock harus sudah dilepas tepat satu kali.
    with advisory_lock(other):
        pass


def check_locked(other):
    with pytest.raises(TransferBusy), advisory_lock(other):
        pytest.fail("Lock terlepas sebelum transfer selesai")


def test_TXB_001_commit_visibility_and_partial_batch(scenario, monkeypatch):
    db, other, uid, check = scenario
    success = pipeline.mark_success
    save = pipeline.save_final_metrics
    finished = []

    def update(connection, run_id, metrics):
        success(connection, run_id, metrics)
        if len(finished) == 1:
            check("Sebelum COMMIT", 2, "RUNNING", 0, 20)
            check_locked(other)

    def after_commit(connection, run_id, metrics):
        number = len(finished) + 1
        total = sum(finished) + metrics.row_count
        pending = check("Sesudah COMMIT", number, "SUCCESS", metrics.row_count, total)
        assert pending == (None, None, None, None)
        check_locked(other)
        save(connection, run_id, metrics)
        finished.append(metrics.row_count)

    monkeypatch.setattr(pipeline, "mark_success", update)
    monkeypatch.setattr(pipeline, "save_final_metrics", after_commit)
    _, matches = pipeline.transfer(source_cursor(make_rows(45)), db, DAY, batch_id=uid)
    assert matches and finished == [20, 20, 5]


@pytest.mark.parametrize("fault", [
    "extract", "copy", "update", "nol baris", "sebelum COMMIT", "COMMIT ditolak",
])
def test_TXB_002_rollback_preserves_previous_batches(scenario, monkeypatch, fault):
    db, other, uid, check = scenario
    progress = []
    rows = make_rows(45)
    if fault == "COMMIT ditolak":
        # PostgreSQL baru memeriksa duplikat ketika transaksi nyata ditutup.
        with db.transaction():
            db.execute("CREATE TEMP TABLE uji_commit (n INT UNIQUE DEFERRABLE INITIALLY DEFERRED)")
    if fault == "copy":
        rows[21] = rows[20]  # Pelanggaran primary key saat COPY batch kedua.
    source = source_cursor(rows)
    if fault == "extract":
        source.fetchmany.side_effect = [rows[:20], RuntimeError("extract gagal")]
    success = pipeline.mark_success
    failed = pipeline.mark_failed
    target = 3 if fault == "sebelum COMMIT" else 2

    def update(connection, run_id, metrics):
        if len(progress) + 1 == target:
            if fault == "COMMIT ditolak":
                connection.execute("INSERT INTO uji_commit VALUES (1), (1)")
            if fault == "update":
                connection.execute("SELECT 1/0")
            if fault == "nol baris":
                return success(connection, -1, metrics)
        success(connection, run_id, metrics)
        if fault == "sebelum COMMIT" and len(progress) == 2:
            raise RuntimeError("batalkan sebelum commit")

    def after_rollback(*args):
        check_locked(other)
        check(f"{fault} sebelum FAILED", target, "RUNNING", 0, 20 * (target - 1))
        failed(*args)

    monkeypatch.setattr(pipeline, "mark_success", update)
    monkeypatch.setattr(pipeline, "mark_failed", after_rollback)
    error = {"copy": UniqueViolation, "update": DivisionByZero,
             "COMMIT ditolak": UniqueViolation}.get(fault, RuntimeError)
    with pytest.raises(error):
        pipeline.transfer(source, db, DAY, progress.append, batch_id=uid)
    assert len(progress) == target - 1
    check(fault, target, "FAILED", 0, 20 * (target - 1))


def test_TXB_003_metrics_failure_is_nonfatal(scenario, monkeypatch, caplog):
    db, other, uid, check = scenario
    save = pipeline.save_final_metrics
    progress = []

    def fail_once(connection, run_id, metrics):
        if not progress:
            with connection.transaction():
                connection.execute("SELECT 1/0")
        save(connection, run_id, metrics)

    def inspect(metrics):
        progress.append(metrics.row_count)
        if len(progress) == 1:
            assert check("Metrik gagal", 1, "SUCCESS", 20, 20) == (None, None, None, None)
        if len(progress) == 3:
            check("Lanjut setelah peringatan", 3, "SUCCESS", 5, 45)

    monkeypatch.setattr(pipeline, "save_final_metrics", fail_once)
    _, matches = pipeline.transfer(source_cursor(make_rows(45)), db, DAY, inspect, batch_id=uid)
    assert matches and progress == [20, 20, 5]
    assert "status tetap SUCCESS" in caplog.text
