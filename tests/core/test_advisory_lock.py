"""Uji lock dengan dua sesi independen, termasuk ketika data uji dibatalkan."""

import sys
from contextlib import nullcontext
from datetime import timedelta
from unittest.mock import Mock

import psycopg
import pytest
from psycopg.pq import TransactionStatus

import staging
from etl.core.advisory_lock import TRANS_GADAI_LOCK_ID, TransferBusy, advisory_lock
from etl.pipelines import monitoring, transfer as pipeline
from tests.helpers import DAY, apply_schema, make_rows, source_cursor
from tests.e2e import test_transfer_database as direct

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.fixture
def sessions(isolated):
    db, other = isolated
    apply_schema(db)
    assert db.info.backend_pid != other.info.backend_pid
    other.execute("SET statement_timeout = '3s'")
    yield db, other
    # Kedua sesi masih terbuka. Lock yang bocor tidak boleh disamarkan oleh penutupan sesi.
    assert other.execute("""
        SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'
        AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
    """).fetchone() == (0,)


def assert_busy(other):
    with pytest.raises(TransferBusy), advisory_lock(other):
        pytest.fail("Sesi kedua berhasil masuk saat lock masih dipegang")


def assert_available(other):
    with advisory_lock(other):
        pass


def configure_cli(monkeypatch, db, day):
    monkeypatch.setattr(sys, "argv", ["staging.py", "--as-of-date", day.isoformat()])
    settings = staging.load_settings()
    settings["POSTGRES_DATABASE"] = db.info.dbname
    monkeypatch.setattr(staging, "load_settings", lambda: settings)
    monkeypatch.setattr(staging, "connect_datamart", lambda settings: nullcontext(db))
    mysql = Mock()
    monkeypatch.setattr(staging, "connect_mysql", mysql)
    return mysql


@pytest.mark.parametrize("day", [DAY, DAY + timedelta(days=1)])
def test_LCK_001_rejected_before_mysql(sessions, monkeypatch, caplog, day):
    db, other = sessions
    mysql = configure_cli(monkeypatch, other, day)
    caplog.set_level("WARNING")

    def during_batch(metrics):
        # Batch pertama harus sudah terlihat melalui COMMIT normal di sesi lain.
        assert other.execute("SELECT count(*) FROM bronze_promas.staging_trans_gadai").fetchone() == (2,)
        before = direct.database_state(other, "bronze_promas.trans_gadai_20991230")
        assert before[:4] == (1, 1, 0, True)
        assert staging.main() == 2
        mysql.assert_not_called()
        assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1
        assert direct.database_state(other, "bronze_promas.trans_gadai_20991230") == before
        assert_busy(other)

    _, matches = pipeline.transfer(source_cursor(make_rows(2)), db, DAY, during_batch)
    assert matches
    assert_available(other)


def test_LCK_002_commit_rollback_and_failed_transaction(sessions):
    db, other = sessions
    with advisory_lock(db):
        assert db.info.transaction_status == TransactionStatus.IDLE
        db.execute("SELECT 1")
        db.commit()
        assert_busy(other)
        db.execute("SELECT 1")
        db.rollback()
        assert_busy(other)
        with pytest.raises(psycopg.errors.DivisionByZero):
            db.execute("SELECT 1/0")
    assert db.info.transaction_status == TransactionStatus.IDLE
    assert_available(other)


def test_LCK_003_disconnect(sessions):
    db, other = sessions
    db.execute("SELECT pg_advisory_lock(%s)", (TRANS_GADAI_LOCK_ID,))
    assert_busy(other)
    db.close()
    assert_available(other)


@pytest.mark.parametrize("case", ["extract", "copy", "mismatch", "attach", "interrupt"])
def test_LCK_004_release_on_failure(sessions, monkeypatch, case):
    db, other = sessions
    source = source_cursor(make_rows(2))
    if case == "mismatch":
        source.fetchone.return_value = (2, 100)
        _, matches = pipeline.transfer(source, db, DAY)
        assert not matches
    else:
        error = KeyboardInterrupt() if case == "interrupt" else RuntimeError(case)
        if case in ("extract", "interrupt"):
            source.fetchmany.side_effect = error
        else:
            operation = "insert_details" if case == "copy" else "attach_partition"
            monkeypatch.setattr(pipeline, operation, Mock(side_effect=error))
        with pytest.raises(type(error)) as caught:
            pipeline.transfer(source, db, DAY)
        assert caught.value is error
    assert_available(other)


def test_LCK_005_mysql_connection_failure(sessions, monkeypatch):
    db, other = sessions
    mysql = configure_cli(monkeypatch, db, DAY)

    def fail(options):
        assert_busy(other)
        raise RuntimeError("Koneksi MySQL gagal")

    mysql.side_effect = fail
    assert staging.main() == 1
    mysql.assert_called_once()
    assert_available(other)


def test_LCK_006_source_only_allowed(sessions, monkeypatch):
    db, other = sessions
    monkeypatch.setattr(monitoring, "connect_datamart", lambda settings: nullcontext(other))
    monkeypatch.setattr(monitoring, "read_source", lambda settings: (2, 10))
    with advisory_lock(db):
        monitoring.main()
        assert other.execute("SELECT run_type,status FROM etl_monitoring.monitoring").fetchall() == [
            ("SOURCE_ONLY", "SUCCESS")
        ]
        assert_busy(other)


def test_LCK_007_lock_until_cleanup_check(sessions, monkeypatch, tmp_path):
    db, other = sessions
    state = direct.database_state
    checks = []

    def check_state(connection, partition):
        assert_busy(other)
        checks.append(state(connection, partition))
        return checks[-1]

    monkeypatch.setattr(direct, "database_state", check_state)
    monkeypatch.setattr(direct, "connect_datamart", lambda settings: nullcontext(db))
    monkeypatch.setattr(direct, "connect_mysql", lambda options: nullcontext(Mock()))
    monkeypatch.setattr(direct, "open_snapshot", lambda mysql: source_cursor(make_rows(2)))
    monkeypatch.setattr(direct, "get_batch_size", lambda settings: 20)
    path = tmp_path / "uji.md"
    path.touch()
    monkeypatch.setattr(direct, "write_report", lambda *args: path)
    direct.test_E2E_001_transfer_database()
    assert len(checks) == 2 and checks[0] == checks[1]
    assert "Pelepasan lock setelah pemeriksaan sisa data berhasil" in path.read_text(encoding="utf-8")
    assert_available(other)


def test_LCK_008_unlock_failure_preserves_original_error(sessions, caplog):
    db, _ = sessions
    with pytest.raises(ValueError, match="penyebab awal"), advisory_lock(db):
        with db.transaction():
            db.execute("SELECT pg_advisory_unlock(%s)", (TRANS_GADAI_LOCK_ID,))
        raise ValueError("penyebab awal")
    assert "Pelepasan advisory lock trans_gadai gagal" in caplog.text


def test_LCK_009_query_error_is_not_contention(sessions, monkeypatch):
    db, _ = sessions
    mysql = configure_cli(monkeypatch, db, DAY)
    # Paksa kegagalan parameter pada SQL pengambilan lock.
    monkeypatch.setattr("etl.core.advisory_lock.TRANS_GADAI_LOCK_ID", "invalid-lock-id")
    assert staging.main() == 1
    mysql.assert_not_called()
