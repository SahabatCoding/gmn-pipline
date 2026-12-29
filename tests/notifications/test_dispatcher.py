"""Pengiriman disimulasikan. Sesi kedua memeriksa lock dan riwayat setelah ETL."""

import sys
from contextlib import nullcontext
from unittest.mock import Mock

import mysql.connector
import psycopg
import pytest

import staging
from etl.core.config import load_settings
from etl.notifications import dispatcher, queue, telegram
from tests.helpers import DAY, apply_schema, make_rows, source_cursor

pytestmark = [pytest.mark.integration]


@pytest.fixture
def cli(isolated, monkeypatch):
    db, other = isolated
    apply_schema(db)
    apply_schema(db)
    settings = dict(load_settings(), APP_ENV="DEVELOPMENT", POSTGRES_DATABASE=db.info.dbname, BATCH_SIZE="20",
                    ETL_RETRY_ENABLED="true", ETL_RETRY_INTERVAL_SECONDS="0",
                    ETL_RETRY_MAX_ATTEMPTS="1", NOTIFICATION_ENABLED="true",
                    NOTIFICATION_CHANNEL="TELEGRAM", TELEGRAM_BOT_TOKEN="private-token",
                    TELEGRAM_CHAT_ID="fake", NOTIFICATION_MAX_ATTEMPTS="3",
                    NOTIFY_ON_SUCCESS="true", NOTIFY_ON_RECOVERY="true")
    monkeypatch.setattr(sys, "argv", ["staging.py", "--as-of-date", DAY.isoformat()])
    monkeypatch.setattr(staging, "load_settings", lambda: settings)
    monkeypatch.setattr(staging, "connect_datamart", lambda _: nullcontext(db))
    monkeypatch.setattr(dispatcher, "connect_datamart", lambda _: nullcontext(other))
    monkeypatch.setattr(staging, "connect_mysql", lambda _: nullcontext(Mock()))
    source = Mock(side_effect=lambda _: source_cursor(make_rows(45)))
    monkeypatch.setattr(staging, "open_snapshot", source)
    locks = []

    def send(*args):
        locks.append(other.execute("SELECT pg_try_advisory_lock(1001)").fetchone()[0])
        if locks[-1]:
            other.execute("SELECT pg_advisory_unlock(1001)")

    sender = Mock(side_effect=send)
    monkeypatch.setattr(telegram, "send", sender)
    yield other, settings, sender
    assert all(locks)


@pytest.mark.parametrize("case,code,event", [
    ("normal", 0, "SUCCESS"), ("retry", 0, "RECOVERED"), ("exhausted", 1, "RETRY_EXHAUSTED"),
    ("validation", 1, "VALIDATION_FAILED"), ("alarm_failed", 0, "SUCCESS"),
])
def test_EVT_001_cli(cli, monkeypatch, case, code, event):
    other, settings, sender = cli
    if case == "validation":
        cursor = source_cursor(make_rows(45))
        # Ubah SUM saja agar seluruh extract selesai sebelum validasi.
        cursor.fetchone.return_value = (45, 500)
        monkeypatch.setattr(staging, "open_snapshot", lambda _: cursor)
    if case in ("retry", "exhausted"):
        failure = mysql.connector.Error("private-token", errno=2013)
        monkeypatch.setattr(staging, "open_snapshot", Mock(side_effect=[
            failure, failure if case == "exhausted" else source_cursor(make_rows(45))
        ]))
    if case == "alarm_failed":
        sender.side_effect = TimeoutError("private-token")
    assert staging.main() == code
    assert sender.call_count == (3 if case == "alarm_failed" else 1)
    row, = other.execute("""SELECT event_type,status,message,attempt_count,monitoring_id
                            FROM etl_monitoring.notification_logs""").fetchall()
    assert row[0] == event and row[1] == ("FAILED" if case == "alarm_failed" else "SENT")
    assert "private-token" not in row[2] and row[3] == sender.call_count
    assert row[4] is not None
    if case == "validation":
        assert "Selisih jumlah baris  0" in row[2] and "489.5" not in row[2]
    results = other.execute("SELECT status FROM etl_monitoring.monitoring ORDER BY id").fetchall()
    assert len(results) == (2 if case in ("retry", "exhausted") else 1)
    assert results[-1][0] == ("SUCCESS" if code == 0 else "FAILED")


def test_EVT_002_offline_sync(cli, monkeypatch):
    other, settings, sender = cli
    settings["POSTGRES_RECONNECT_MAX_ATTEMPTS"] = "1"
    settings["POSTGRES_RECONNECT_INTERVAL_SECONDS"] = "0"
    with monkeypatch.context() as patch:
        offline = Mock(side_effect=psycopg.errors.CannotConnectNow())
        patch.setattr(staging, "connect_datamart", offline)
        patch.setattr(dispatcher, "connect_datamart", offline)
        assert staging.main() == 1
        sender.assert_called_once()
    with queue.open_queue() as local:
        assert len(queue.unsynced(local, "DEVELOPMENT")) == 1
        dispatcher._sync(local, settings, "DEVELOPMENT")
        local.execute("UPDATE deliveries SET dirty=1")
        local.commit()
        dispatcher._sync(local, settings, "DEVELOPMENT")
        assert not queue.unsynced(local, "DEVELOPMENT")
    assert other.execute("""SELECT monitoring_id,status,event_type FROM etl_monitoring.notification_logs"""
                         ).fetchall() == [(None, "SENT", "DATABASE_UNAVAILABLE")]
    sender.assert_called_once()
