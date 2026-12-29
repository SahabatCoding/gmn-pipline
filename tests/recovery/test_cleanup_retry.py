"""Bukti retry memakai COMMIT nyata di database sementara dan sumber terkontrol."""

from contextlib import contextmanager, nullcontext
from unittest.mock import Mock

import mysql.connector
import psycopg
import pytest

from etl.core.advisory_lock import TransferBusy, advisory_lock
from etl.core.config import RetryConfig, database_config, load_settings
from etl.core.connections import connect_postgres
from etl.core.reconnect import managed_session
from etl.pipelines import transfer
from etl.recovery import cleanup, retry
from etl.recovery.startup import StartupBlocked
from tests.helpers import DAY, apply_schema, make_rows, source_cursor

pytestmark = [pytest.mark.integration, pytest.mark.critical]

POLICY = RetryConfig(True, 3, 0)


@pytest.fixture
def sessions(isolated, monkeypatch):
    db, observer = isolated
    apply_schema(db)
    apply_schema(db)
    monkeypatch.setattr(retry, "sleep", Mock())
    with advisory_lock(db):
        yield db, observer
    assert observer.execute("SELECT pg_try_advisory_lock(1001)").fetchone()[0]
    observer.execute("SELECT pg_advisory_unlock(1001)")


def snapshot(size=45, fail=False):
    rows = make_rows(size)
    source = source_cursor(rows)
    if fail:
        source.fetchmany.side_effect = [rows[:20], mysql.connector.Error(errno=2013)]
    return nullcontext(source)


def history(db):
    return db.execute(
        """SELECT id, batch_id, status, retry_count, retry_of_id, cleanup_status,
                  finalization_retry_count, current_stage FROM etl_monitoring.monitoring ORDER BY id"""
    ).fetchall()


def staged(db):
    return db.execute("SELECT count(*) FROM bronze_promas.staging_trans_gadai").fetchone()[0]


def partial_failure(db):
    with pytest.raises(mysql.connector.Error):
        retry.execute(db, DAY, 20, RetryConfig(False), lambda: snapshot(fail=True))


def test_CLN_001_full_retry_new_snapshot(sessions, monkeypatch):
    db, other = sessions
    first, second = snapshot(fail=True), snapshot(43)
    factory = Mock(side_effect=[first, second])
    copy = Mock(wraps=transfer.insert_details)
    monkeypatch.setattr(transfer, "insert_details", copy)
    uid, ok = retry.execute(db, DAY, 20, POLICY, factory)
    old, new = history(other)
    assert ok and old[1] != new[1] == uid and old[2:6] == ("FAILED", 0, None, "SUCCESS")
    assert new[2:6] == ("SUCCESS", 1, old[0], None)
    assert copy.call_count == 4 and factory.call_count == 2
    assert first.enter_result.execute.call_count == second.enter_result.execute.call_count == 2
    assert other.execute(
        "SELECT source_count,destination_count,source_sum=destination_sum FROM etl_monitoring.monitoring WHERE id=%s",
        (new[0],)
    ).fetchone() == (43, 43, True)
    assert other.execute(
        "SELECT status,row_count FROM etl_monitoring.batch_runs ORDER BY id"
    ).fetchall() == [("SUCCESS", 20), ("FAILED", 0), ("SUCCESS", 20), ("SUCCESS", 20), ("SUCCESS", 3)]
    assert other.execute("SELECT count(*),count(DISTINCT batch_id) FROM bronze_promas.trans_gadai").fetchone() == (43, 1)


@pytest.mark.parametrize("case", ["uuid", "date", "count", "oid", "missing", "attached", "disabled", "rollback"])
def test_CLN_002_protected_staging(sessions, case, monkeypatch):
    db, other = sessions
    partial_failure(db)
    changes = {
        "uuid": "UPDATE bronze_promas.staging_trans_gadai SET batch_id=gen_random_uuid()",
        "date": "UPDATE bronze_promas.staging_trans_gadai SET as_of_date=as_of_date+1",
        "count": 'DELETE FROM bronze_promas.staging_trans_gadai WHERE "idGadai"=0',
        "oid": "UPDATE etl_monitoring.monitoring SET staging_oid=1",
        "missing": "UPDATE etl_monitoring.monitoring SET staging_oid=NULL",
        "attached": "ALTER TABLE bronze_promas.trans_gadai ATTACH PARTITION "
                    "bronze_promas.staging_trans_gadai FOR VALUES IN ('2099-12-30')",
    }
    if case in changes:
        other.execute(changes[case])
    before = history(other), staged(other)
    if case == "rollback":
        other.execute("ALTER TABLE etl_monitoring.monitoring ADD CHECK (cleanup_status IS NULL)")
    reserve = Mock(wraps=cleanup.reserve_transfer)
    monkeypatch.setattr(retry, "reserve_transfer", reserve)
    factory = Mock()
    with pytest.raises(psycopg.errors.CheckViolation if case == "rollback" else StartupBlocked):
        retry.execute(db, DAY, 20, RetryConfig(case != "disabled"), factory)
    assert reserve.call_count == int(case == "rollback")
    assert before == (history(other), staged(other))
    factory.assert_not_called()


@pytest.mark.parametrize("known", [True, False])
def test_CLN_003_empty_staging_after_deadlock(sessions, monkeypatch, known):
    db, other = sessions
    original = transfer.insert_details
    copy = Mock(side_effect=psycopg.errors.DeadlockDetected())
    monkeypatch.setattr(transfer, "insert_details", copy)
    with pytest.raises(psycopg.errors.DeadlockDetected):
        retry.execute(db, DAY, 20, RetryConfig(False), snapshot)
    assert staged(other) == 0
    monkeypatch.setattr(transfer, "insert_details", original)
    if known:
        assert retry.execute(db, DAY, 20, POLICY, snapshot)[1]
        assert history(other)[0][5] == "SUCCESS"
    else:
        other.execute("UPDATE etl_monitoring.monitoring SET staging_oid=NULL")
        with pytest.raises(StartupBlocked):
            retry.execute(db, DAY, 20, POLICY, Mock())
        assert staged(other) == 0


@pytest.mark.parametrize("size", [0, 45])
def test_CLN_004_finalize_restart(sessions, monkeypatch, size):
    db, other = sessions
    with monkeypatch.context() as patch:
        def crash(*args):
            args[1].final_outcome_unknown = True
            raise RuntimeError("proses berhenti")
        patch.setattr(transfer, "finalize", crash)
        with pytest.raises(RuntimeError):
            retry.execute(db, DAY, 20, POLICY, lambda: snapshot(size))
    uid = history(other)[0][1]
    factory = Mock()
    monkeypatch.setattr(transfer, "insert_details", Mock(side_effect=AssertionError))
    attach = Mock(wraps=transfer.attach_partition)
    monkeypatch.setattr(transfer, "attach_partition", attach)
    assert retry.execute(db, DAY, 20, POLICY, factory) == (uid, True)
    factory.assert_not_called()
    attach.assert_called_once()
    assert len(history(other)) == 1 and history(other)[0][6] == 1
    assert other.execute("SELECT count(*) FROM bronze_promas.trans_gadai").fetchone()[0] == size


def test_CLN_005_finalization_limit(sessions, monkeypatch):
    db, other = sessions
    factory = Mock(side_effect=snapshot)
    attach = Mock(side_effect=psycopg.errors.DeadlockDetected())
    monkeypatch.setattr(transfer, "attach_partition", attach)
    for _ in range(2):
        with pytest.raises(StartupBlocked, match="Batas retry finalisasi"):
            retry.execute(db, DAY, 20, POLICY, factory)
        assert staged(other) == 45 and history(other)[0][6] == 3
    assert attach.call_count == 4
    factory.assert_called_once()


def test_CLN_006_full_limit_before_mysql(sessions):
    db, other = sessions
    factory = Mock(side_effect=mysql.connector.Error(errno=2003))
    for _ in range(2):
        with pytest.raises(StartupBlocked, match="Batas retry transfer"):
            retry.execute(db, DAY, 20, POLICY, factory)
    assert factory.call_count == 4
    assert [r[3] for r in history(other)] == [0, 1, 2, 3]
    assert all(r[5] is None for r in history(other))


def test_CLN_007_permanent(sessions):
    db, other = sessions
    factory = Mock(side_effect=mysql.connector.Error(errno=1045))
    with pytest.raises(mysql.connector.Error):
        retry.execute(db, DAY, 20, POLICY, factory)
    factory.assert_called_once()
    assert len(history(other)) == 1


def test_CLN_008_validation_failure(sessions):
    db, other = sessions
    source = snapshot()
    source.enter_result.fetchone.return_value = (45, 0)
    assert not retry.execute(db, DAY, 20, POLICY, lambda: source)[1]
    with pytest.raises(StartupBlocked):
        retry.execute(db, DAY, 20, POLICY, Mock())
    assert staged(other) == 45


def test_CLN_009_restart_during_wait(isolated, monkeypatch):
    db, other = isolated
    apply_schema(db)
    with advisory_lock(db):
        partial_failure(db)
        monkeypatch.setattr(retry, "sleep", Mock(side_effect=KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            retry.execute(db, DAY, 20, POLICY, Mock())
    db.close()
    reserved = history(other)[1]
    assert reserved[7] == "RETRY_WAIT"
    monkeypatch.setattr(retry, "sleep", Mock())
    with advisory_lock(other):
        assert retry.execute(other, DAY, 20, POLICY, snapshot) == (reserved[1], True)
    assert len(history(other)) == 2


def test_CLN_010_lost_lock(sessions, monkeypatch):
    db, other = sessions
    partial_failure(db)
    with pytest.raises(TransferBusy), advisory_lock(other):
        pytest.fail("Lock ganda")
    def lose_lock(_):
        with db.transaction():
            db.execute("SELECT pg_advisory_unlock(1001)")
        other.execute("SELECT pg_advisory_lock(1001)")
    monkeypatch.setattr(retry, "sleep", lose_lock)
    factory = Mock()
    try:
        with pytest.raises(StartupBlocked, match="lock 1001"):
            retry.execute(db, DAY, 20, POLICY, factory)
        factory.assert_not_called()
    finally:
        other.execute("SELECT pg_advisory_unlock(1001)")
        with db.transaction():
            db.execute("SELECT pg_advisory_lock(1001)")


@pytest.mark.parametrize("stored", [True, False])
def test_CLN_011_lost_cleanup_response(isolated, monkeypatch, stored):
    first, other = isolated
    apply_schema(first)
    with advisory_lock(first):
        partial_failure(first)
    settings = dict(POSTGRES_DATABASE=first.info.dbname, POSTGRES_RECONNECT_INTERVAL_SECONDS="0")
    options = database_config(load_settings(), "POSTGRES")
    options["database"] = first.info.dbname
    connections = []

    def connect(_):
        session = first if not connections else connect_postgres(options)
        connections.append(session.info.backend_pid)
        return session

    transaction = psycopg.Connection.transaction
    reserve = Mock(wraps=cleanup.reserve_transfer)

    @contextmanager
    def lost(connection, *args, **kwargs):
        with transaction(connection, *args, **kwargs) as tx:
            yield tx
            if connection is first and reserve.called and not stored:
                raise psycopg.errors.ConnectionFailure("gangguan sebelum COMMIT")
        if connection is first and reserve.called:
            raise psycopg.errors.ConnectionFailure("gangguan setelah COMMIT")

    monkeypatch.setattr(psycopg.Connection, "transaction", lost)
    monkeypatch.setattr(retry, "reserve_transfer", reserve)
    factory = Mock(side_effect=snapshot)
    with managed_session(settings, connect) as active:
        if stored:
            assert retry.execute(active, DAY, 20, POLICY, factory)[1]
            assert len(history(other)) == 2
            assert history(other)[0][5] == "SUCCESS"
            factory.assert_called_once()
        else:
            with pytest.raises(StartupBlocked):
                retry.execute(active, DAY, 20, POLICY, factory)
            assert len(history(other)) == 1 and staged(other) == 20
            factory.assert_not_called()
    assert len(set(connections)) == 2
    reserve.assert_called_once()


def test_CLN_012_other_day(sessions):
    from datetime import timedelta

    db, other = sessions
    partial_failure(db)
    before = history(other)
    with pytest.raises(StartupBlocked, match="tanggal"):
        retry.execute(db, DAY + timedelta(days=1), 20, POLICY, Mock())
    assert history(other) == before and staged(other) == 20


def test_CLN_013_reconnect_preserves_quota(isolated, monkeypatch):
    first, other = isolated
    apply_schema(first)
    settings = dict(POSTGRES_DATABASE=first.info.dbname, POSTGRES_RECONNECT_INTERVAL_SECONDS="0")
    options = database_config(load_settings(), "POSTGRES")
    options["database"] = first.info.dbname
    insert = transfer.insert_details
    factory = Mock(side_effect=snapshot)

    def disconnect(cursor, uid, day, rows):
        if rows[0][0] == 20 and not first.closed:
            first.close()
            raise psycopg.errors.ConnectionFailure("uji putus")
        insert(cursor, uid, day, rows)

    monkeypatch.setattr(transfer, "insert_details", disconnect)
    with managed_session(settings, lambda _: connect_postgres(options) if first.closed else first) as active:
        assert retry.execute(active, DAY, 20, POLICY, factory)[1]
        assert active.attempts == 1
    factory.assert_called_once()
    assert len(history(other)) == 1 and history(other)[0][3:7] == (0, None, None, 0)


def test_CLN_014_normal_transfer(sessions, monkeypatch):
    db, other = sessions
    factory = Mock(side_effect=snapshot)
    monkeypatch.setattr(retry, "reserve_transfer", Mock(side_effect=AssertionError))
    uid, ok = retry.execute(db, DAY, 20, POLICY, factory)
    assert ok and history(other)[0][1:7] == (uid, "SUCCESS", 0, None, None, 0)
    retry.sleep.assert_not_called()
    factory.assert_called_once()


def test_CLN_015_restart_partial_running(sessions):
    db, other = sessions
    partial_failure(db)
    other.execute("""UPDATE etl_monitoring.monitoring SET status='RUNNING', retryable=NULL,
                     error_message=NULL, finished_at=NULL WHERE status='FAILED'""")
    other.execute("""UPDATE etl_monitoring.batch_runs SET status='RUNNING', error_message=NULL,
                     finished_at=NULL WHERE status='FAILED'""")
    assert retry.execute(db, DAY, 20, POLICY, snapshot)[1]
    old, new = history(other)
    assert old[7] == "STARTUP_RECOVERY" and old[5] == "SUCCESS"
    assert new[4] == old[0]
    assert other.execute("SELECT status FROM etl_monitoring.batch_runs WHERE monitoring_id=%s ORDER BY id",
                         (old[0],)).fetchall() == [("SUCCESS",), ("FAILED",)]
