"""Gangguan hanya pada sesi milik database sementara. Sesi B membaca hasil COMMIT."""

from contextlib import contextmanager, nullcontext
from datetime import datetime
import sys
from pathlib import Path
from unittest.mock import Mock

import psycopg
import pytest

import staging
from etl.core.advisory_lock import TransferBusy
from etl.core.config import database_config, load_settings
from etl.core.connections import connect_datamart, connect_postgres
from etl.core.reconnect import UnsafeResume, managed_session
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, apply_schema, make_rows, source_cursor

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.fixture(scope="module")
def evidence():
    directory = Path(__file__).resolve().parents[2] / "report"
    directory.mkdir(exist_ok=True)
    now = datetime.now().astimezone()
    names = []
    with (directory / f"{now:%Y%m%d_%H%M%S_%f}_reconnect.md").open("x", encoding="utf8") as report:
        print(f"# Uji reconnect PostgreSQL {now:%Y-%m-%d %H:%M:%S %z}\n", file=report)
        print("Cursor MySQL simulasi, 45 baris (kecuali uji kosong), batch 20. "
              "Sesi B mengamati monitoring, jumlah staging/partisi dan status tiap batch. "
              "Gangguan batch terjadi pada batch kedua. PASS termasuk berhenti sesuai harapan.\n",
              file=report)
        print("| Gangguan | PID sesi | Percobaan | Sebelum | Sesudah | COPY | Fetch | Hasil |",
              "|---|---|---:|---|---|---:|---:|---|", sep="\n", file=report)
        yield report, names
        with connect_datamart(load_settings()) as admin:
            remaining = admin.execute(
                """SELECT (SELECT count(*) FROM pg_database WHERE datname = ANY(%s)),
                          (SELECT count(*) FROM pg_stat_activity WHERE datname = ANY(%s)),
                          (SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'
                           AND database = ANY(%s::oid[]))""",
                ([n for n, _ in names], [n for n, _ in names], [oid for _, oid in names]),
            ).fetchone()
        print(f"\nSisa database beserta data, sesi dan lock uji berturut-turut {remaining}.", file=report)
        assert remaining == (0, 0, 0)


def observe(db):
    state = db.execute("SELECT status FROM etl_monitoring.monitoring").fetchall()
    batches = db.execute(
        "SELECT status, row_count FROM etl_monitoring.batch_runs ORDER BY batch_number"
    ).fetchall()
    exists = db.execute("SELECT to_regclass('bronze_promas.staging_trans_gadai')").fetchone()[0]
    staged = db.execute("SELECT count(*) FROM bronze_promas.staging_trans_gadai").fetchone()[0] if exists else "-"
    published = db.execute("SELECT count(*) FROM bronze_promas.trans_gadai").fetchone()[0]
    return f"{state[0][0] if state else '-'} {staged}/{published} " + ", ".join(
        f"{status} {count}" for status, count in batches
    )


STOP = ("lock sesi B", "UUID salah", "ID parsial", "RAM hilang", "MySQL putus", "konflik final")


@pytest.mark.parametrize("case", [
    "sesi tertutup", "sebelum COPY", "saat COPY", "sebelum COMMIT", "COMMIT tersimpan", "metrik",
    "INSERT monitoring", "INSERT batch", "final batal", "final tersimpan", "final kosong", *STOP,
])
def test_RCN_001_reconnect(case, isolated, evidence, monkeypatch):
    db, other = isolated
    apply_schema(db)
    report, names = evidence
    name = db.info.dbname
    names.append((name, other.execute("SELECT oid FROM pg_database WHERE datname=current_database()").fetchone()[0]))
    options = database_config(load_settings(), "POSTGRES")
    options["database"] = name
    settings = {"POSTGRES_DATABASE": name, "POSTGRES_RECONNECT_INTERVAL_SECONDS": "0"}
    pids = [db.info.backend_pid]
    source = source_cursor(make_rows(0 if case == "final kosong" else 45))
    finished, copies, before = [], [], []
    active = None
    initial = True
    ok = False

    def connect(_):
        nonlocal initial
        if initial:
            initial = False
            return nullcontext(db)
        new = connect_postgres(options)
        pids.append(new.info.backend_pid)
        return new

    def interrupt():
        db.close()
        if case == "lock sesi B":
            other.execute("SELECT pg_advisory_lock(1001)")
        if case == "UUID salah":
            other.execute("UPDATE bronze_promas.staging_trans_gadai SET batch_id = gen_random_uuid()")
        if case == "ID parsial":
            other.execute("""UPDATE bronze_promas.staging_trans_gadai SET "idGadai" = 999 WHERE "idGadai" = 22""")
        if case == "konflik final":
            other.execute("DELETE FROM bronze_promas.staging_trans_gadai")
        before.append(observe(other))
        raise psycopg.errors.ConnectionFailure("putus saat tes")

    insert = pipeline.insert_details
    start = pipeline.start_batch
    save = pipeline.save_final_metrics
    stage = pipeline.stage

    original_transaction = psycopg.Connection.transaction

    @contextmanager
    def transaction(connection, *args, **kwargs):
        with original_transaction(connection, *args, **kwargs) as tx:
            yield tx
        if (connection is db and case == "INSERT monitoring" and not before
                and other.execute("SELECT count(*) FROM etl_monitoring.monitoring").fetchone()[0]):
            interrupt()

    if case == "INSERT monitoring":
        monkeypatch.setattr(psycopg.Connection, "transaction", transaction)

    def copy(cursor, uid, day, rows):
        if len(finished) == 1 and not before:
            if case == "sesi tertutup":
                db.close()
                before.append(observe(other))
                cursor.execute("SELECT 1")
            if case == "RAM hilang":
                rows.clear()
            if case in (*STOP[:-1], "sebelum COPY") and case != "ID parsial":
                interrupt()
            if case == "saat COPY":
                copies.append(rows)
                insert(cursor, uid, day, rows[:10])
                interrupt()
        copies.append(rows)
        insert(cursor, uid, day, rows)

    def create(*args):
        key = start(*args)
        if case == "INSERT batch" and len(finished) == 1 and not before:
            interrupt()
        return key

    def metrics(*args):
        if case == "metrik" and len(finished) == 1 and not before:
            interrupt()
        save(*args)

    @contextmanager
    def timed(logger, label, **kwargs):
        with stage(logger, label, **kwargs):
            if not before:
                if label == "COMMIT" and len(finished) == 1 and case == "sebelum COMMIT":
                    interrupt()
                if label == "COMMIT finalisasi" and case in ("final batal", "konflik final"):
                    interrupt()
            yield
            if not before:
                if label == "COMMIT" and len(finished) == 1 and case in ("COMMIT tersimpan", "ID parsial"):
                    interrupt()
                if label == "COMMIT finalisasi" and case in ("final tersimpan", "final kosong"):
                    interrupt()

    monkeypatch.setattr(pipeline, "insert_details", copy)
    monkeypatch.setattr(pipeline, "start_batch", create)
    monkeypatch.setattr(pipeline, "save_final_metrics", metrics)
    monkeypatch.setattr(pipeline, "stage", timed)
    attach = Mock(wraps=pipeline.attach_partition)
    validate = Mock(wraps=pipeline.validate_batches)
    monkeypatch.setattr(pipeline, "attach_partition", attach)
    monkeypatch.setattr(pipeline, "validate_batches", validate)
    try:
        with managed_session(settings, connect) as active:
            active.snapshot_alive = lambda: case != "MySQL putus" or not before
            def run():
                return pipeline.transfer(source, active, DAY, lambda m: finished.append(m.row_count))
            if case in STOP:
                with pytest.raises(TransferBusy if case == "lock sesi B" else UnsafeResume):
                    run()
                assert observe(other) == before[0]
                assert len(copies) == (3 if case == "konflik final" else 2 if case == "ID parsial" else 1)
                assert source.fetchmany.call_count == (3 if case == "konflik final" else 2)
            else:
                assert run()[1]
                empty = case == "final kosong"
                assert finished == ([] if empty else [20, 20, 5])
                assert source.fetchmany.call_count == len(finished)
                assert source.execute.call_count == (1 if empty else 2)
                assert len(copies) == len(finished) + int(case in ("saat COPY", "sebelum COMMIT"))
                if len(copies) == 4:
                    assert copies[1] is copies[2]
                assert attach.call_count == validate.call_count == (2 if case == "final batal" else 1)
                assert other.execute(
                    """SELECT source_count, destination_count, source_sum, destination_sum, status
                       FROM etl_monitoring.monitoring"""
                ).fetchall() == [(*((0, 0, None, None) if empty else (45, 45, 489.5, 489.5)), "SUCCESS")]
                assert other.execute(
                    """SELECT status, row_count FROM etl_monitoring.batch_runs ORDER BY batch_number"""
                ).fetchall() == [("SUCCESS", n) for n in finished]
                assert other.execute(
                    """SELECT count(*), count(DISTINCT "idGadai") FROM bronze_promas.trans_gadai"""
                ).fetchone() == (sum(finished), sum(finished))
            assert active.attempts == 1 and len(set(pids)) == 2
        if case == "lock sesi B":
            assert other.execute("SELECT pg_advisory_unlock(1001)").fetchone()[0]
        assert other.execute("SELECT pg_try_advisory_lock(1001)").fetchone()[0]
        other.execute("SELECT pg_advisory_unlock(1001)")
        ok = True
    finally:
        print(f"| {case} | {pids} | {active.attempts if active else 0} | {before[0] if before else '-'} | "
              f"{observe(other)} | {len(copies)} | {source.fetchmany.call_count} | "
              f"{'PASS' if ok else 'FAIL'} |", file=report, flush=True)


def test_RCN_002_cli_initial_reconnect(isolated, monkeypatch, evidence):
    db, other = isolated
    apply_schema(db)
    report, names = evidence
    name = db.info.dbname
    names.append((name, other.execute("SELECT oid FROM pg_database WHERE datname=current_database()").fetchone()[0]))
    settings = dict(load_settings(), POSTGRES_DATABASE=name, BATCH_SIZE="20")
    connect = Mock(side_effect=[psycopg.errors.CannotConnectNow(), nullcontext(db)])
    source = source_cursor(make_rows(45))

    def mysql(_):
        assert not other.execute("SELECT pg_try_advisory_lock(1001)").fetchone()[0]
        return nullcontext(Mock())

    monkeypatch.setattr(sys, "argv", ["staging.py", "--as-of-date", DAY.isoformat()])
    monkeypatch.setattr(staging, "load_settings", lambda: settings)
    monkeypatch.setattr(staging, "connect_datamart", connect)
    monkeypatch.setattr(staging, "connect_mysql", mysql)
    monkeypatch.setattr(staging, "open_snapshot", lambda _: source)
    copy = Mock(wraps=pipeline.insert_details)
    monkeypatch.setattr(pipeline, "insert_details", copy)
    before = observe(other)
    ok = False
    try:
        assert staging.main() == 0
        assert connect.call_count == 2
        assert copy.call_count == source.fetchmany.call_count == 3
        assert other.execute("SELECT pg_try_advisory_lock(1001)").fetchone()[0]
        other.execute("SELECT pg_advisory_unlock(1001)")
        ok = True
    finally:
        print(f"| Koneksi awal | {db.info.backend_pid} | {connect.call_count - 1} | {before} | "
              f"{observe(other)} | {copy.call_count} | {source.fetchmany.call_count} | "
              f"{'PASS' if ok else 'FAIL'} |", file=report, flush=True)
