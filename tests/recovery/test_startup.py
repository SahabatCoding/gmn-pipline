"""Simulasikan sesi A mati, lalu periksa bukti dari sesi B tanpa konteks transfer lama."""

import sys
from contextlib import contextmanager, nullcontext
from datetime import timedelta
from unittest.mock import Mock
import psycopg
import pytest

import staging
from etl.core.advisory_lock import advisory_lock
from etl.core.config import load_settings
from etl.load.copy import insert_details
from etl.load.staging import create_staging
from etl.pipelines.transfer import transfer
from etl.recovery.startup import StartupBlocked
from tests.helpers import DAY, apply_schema, make_rows, source_cursor

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.fixture
def sessions(isolated, monkeypatch):
    first, second = isolated
    apply_schema(first)
    mysql = Mock(side_effect=AssertionError("Startup belum aman"))
    settings = dict(load_settings(), POSTGRES_DATABASE=second.info.dbname, BATCH_SIZE="20",
                    ETL_RETRY_ENABLED="false")
    monkeypatch.setattr(sys, "argv", ["staging.py", "--as-of-date", DAY.isoformat()])
    monkeypatch.setattr(staging, "load_settings", lambda: settings)
    monkeypatch.setattr(staging, "connect_datamart", lambda _: nullcontext(second))
    monkeypatch.setattr(staging, "connect_mysql", mysql)
    yield first, second
    mysql.assert_not_called()
    assert second.execute(
        """SELECT count(*) FROM pg_locks WHERE locktype='advisory'
           AND database=(SELECT oid FROM pg_database WHERE datname=current_database())"""
    ).fetchone() == (0,)


def seed(db, *, day=DAY, sizes=(), staged=True, stage="TRANSACTION"):
    with db.transaction():
        key, uid = db.execute(
            """INSERT INTO etl_monitoring.monitoring
               (run_type, source_table, destination_table, as_of_date, status, current_stage,
                source_count, source_sum, batch_size, total_batches)
               VALUES ('TRANSFER','trans_gadai','bronze_promas.trans_gadai',%s,'RUNNING',%s,
                       45,489.5,20,3) RETURNING id, batch_id""", (day, stage)
        ).fetchone()
        if staged:
            create_staging(db, day)
        for i, size in enumerate(sizes, 1):
            db.execute(
                """INSERT INTO etl_monitoring.batch_runs
                   (monitoring_id, batch_number, status, row_count) VALUES (%s,%s,%s,%s)""",
                (key, i, "SUCCESS" if size else "RUNNING", size),
            )
        if sum(sizes):
            with db.cursor() as cursor:
                insert_details(cursor, uid, day, make_rows(sum(sizes)))
    return uid


def evidence(db):
    return (
        db.execute("SELECT * FROM etl_monitoring.monitoring ORDER BY id").fetchall(),
        db.execute("SELECT * FROM etl_monitoring.batch_runs ORDER BY id").fetchall(),
        db.execute('SELECT * FROM bronze_promas.trans_gadai ORDER BY "idGadai"').fetchall(),
        db.execute('SELECT * FROM bronze_promas.staging_trans_gadai ORDER BY "idGadai"').fetchall()
        if db.execute("SELECT to_regclass('bronze_promas.staging_trans_gadai')").fetchone()[0] else None,
    )


def test_RST_001_busy(sessions):
    first, second = sessions
    with advisory_lock(first):
        assert staging.main() == 2
        assert evidence(second) == ([], [], [], None)


def test_RST_002_before_staging(sessions):
    first, second = sessions
    seed(first, staged=False, stage="SOURCE_AGGREGATION")
    first.execute("UPDATE etl_monitoring.monitoring SET source_count=NULL,source_sum=NULL,total_batches=NULL")
    first.commit()
    first.close()
    assert staging.main() == 1
    assert second.execute("SELECT status,current_stage FROM etl_monitoring.monitoring").fetchall() == [
        ("FAILED", "STARTUP_RECOVERY")
    ]
    assert evidence(second)[1:] == ([], [], None)


@pytest.mark.parametrize("case", ["copy", "committed", "older", "rollback"])
def test_RST_003_interrupted(sessions, case):
    first, second = sessions
    day = DAY - timedelta(days=1) if case == "older" else DAY
    committed = case == "committed"
    uid = seed(first, day=day, sizes=(20, 20) if committed else (20, 0),
               stage="TRANSACTION" if committed else "LOAD")
    if not committed:
        # COPY sudah mengirim baris, tetapi transaksi batch kedua belum COMMIT.
        with first.cursor() as cursor:
            insert_details(cursor, uid, day, make_rows(40)[20:])
    first.close()
    before = evidence(second)
    if case == "rollback":
        second.execute("""CREATE FUNCTION stop_update() RETURNS trigger LANGUAGE plpgsql AS $$
                          BEGIN RAISE EXCEPTION 'uji rollback'; END $$""")
        second.execute("""CREATE TRIGGER stop_update BEFORE UPDATE ON etl_monitoring.monitoring
                          FOR EACH ROW EXECUTE FUNCTION stop_update()""")
    assert staging.main() == 1
    after = evidence(second)
    if case == "rollback":
        assert after == before
        return
    assert len(after[0]) == 1 and len(after[1]) == 2 and after[2:] == before[2:]
    assert len(after[3]) == (40 if committed else 20)
    assert after[1][0] == before[1][0]
    assert second.execute("SELECT status,current_stage FROM etl_monitoring.monitoring").fetchone() == (
        "FAILED", "STARTUP_RECOVERY")
    if committed:
        assert after[1] == before[1]
    else:
        assert second.execute(
            "SELECT status,current_stage FROM etl_monitoring.batch_runs WHERE batch_number=2"
        ).fetchone() == ("FAILED", "STARTUP_RECOVERY")
    assert staging.main() == 1
    assert evidence(second) == after


@pytest.mark.parametrize("case", [
    "complete", "uuid", "date", "count", "sum", "gap", "failed", "multiple", "empty", "orphan",
])
def test_RST_004_block_without_writes(sessions, case, capsys):
    first, second = sessions
    if case == "orphan":
        with first.transaction():
            create_staging(first, DAY)
    else:
        seed(first, sizes=() if case == "empty" else (20, 20, 5))
    changes = {
        "uuid": "UPDATE bronze_promas.staging_trans_gadai SET batch_id=gen_random_uuid()",
        "date": "UPDATE bronze_promas.staging_trans_gadai SET as_of_date=as_of_date+1",
        "count": 'DELETE FROM bronze_promas.staging_trans_gadai WHERE "idGadai"=0',
        "sum": "UPDATE etl_monitoring.monitoring SET source_sum=0",
        "gap": "DELETE FROM etl_monitoring.batch_runs WHERE batch_number=2",
        "failed": "UPDATE etl_monitoring.monitoring SET status='FAILED'",
    }
    if case in changes:
        first.execute(changes[case])
        first.commit()
    if case == "multiple":
        seed(first, day=DAY - timedelta(days=1), staged=False, stage="SOURCE_AGGREGATION")
    first.close()
    before = evidence(second)
    assert staging.main() == 1
    if case == "complete":
        assert "siap finalisasi" in capsys.readouterr().out
    assert evidence(second) == before


@pytest.mark.parametrize("size", [0, 45])
def test_RST_005_published(sessions, size):
    first, second = sessions
    assert transfer(source_cursor(make_rows(size)), first, DAY)[1]
    first.close()
    before = evidence(second)
    assert staging.main() == 0
    assert evidence(second) == before
    assert len(before[2]) == size and before[3] is None


@pytest.mark.parametrize("wrong_date", [False, True])
def test_RST_006_wrong_partition(sessions, wrong_date):
    first, second = sessions
    with first.transaction():
        first.execute("CREATE TABLE bronze_promas.trans_gadai_20991230 "
                      "(LIKE bronze_promas.trans_gadai INCLUDING ALL)")
        if wrong_date:
            first.execute("ALTER TABLE bronze_promas.trans_gadai ATTACH PARTITION "
                          "bronze_promas.trans_gadai_20991230 FOR VALUES IN ('2099-12-31')")
    first.close()
    assert staging.main() == 1
    assert evidence(second) == ([], [], [], None)


def test_RST_007_direct_source_only_and_block(sessions):
    first, second = sessions
    second.execute("INSERT INTO etl_monitoring.monitoring (run_type,status) VALUES ('SOURCE_ONLY','RUNNING')")
    assert transfer(source_cursor(make_rows(2)), first, DAY)[1]
    first.close()
    source = source_cursor([])
    with pytest.raises(StartupBlocked):
        transfer(source, second, DAY)
    source.execute.assert_not_called()
    assert second.execute("SELECT status FROM etl_monitoring.monitoring ORDER BY id").fetchall() == [
        ("RUNNING",), ("SUCCESS",)
    ]


def test_RST_008_recovery_commit_response_lost(sessions, monkeypatch):
    first, second = sessions
    seed(first, sizes=(20, 0), stage="LOAD")
    first.close()
    transaction = psycopg.Connection.transaction
    lost = False

    @contextmanager
    def lose_response(connection, *args, **kwargs):
        nonlocal lost
        with transaction(connection, *args, **kwargs) as tx:
            yield tx
        if connection is second and not lost and second.execute(
            "SELECT status FROM etl_monitoring.monitoring"
        ).fetchone() == ("FAILED",):
            lost = True
            raise psycopg.errors.ConnectionFailure("Respons COMMIT hilang")

    monkeypatch.setattr(psycopg.Connection, "transaction", lose_response)
    assert staging.main() == 1
    assert lost
    before = evidence(second)
    assert staging.main() == 1
    assert evidence(second) == before
