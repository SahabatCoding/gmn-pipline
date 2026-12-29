"""Pilih file ini secara eksplisit. Tanpa --send-test-telegram, hanya simulasi."""

import sys
from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock

import mysql.connector
import pytest

import staging
from etl.core.config import load_settings, notification_config
from etl.notifications import dispatcher, telegram
from etl.notifications.formatter import telegram_message
from tests.helpers import apply_schema

pytestmark = [pytest.mark.integration, pytest.mark.e2e]


def test_E2E_002_retry_exhausted_telegram(isolated, monkeypatch, pytestconfig):
    db, observer = isolated
    apply_schema(db)
    live = pytestconfig.getoption("--send-test-telegram")
    settings = dict(load_settings(), APP_ENV="SIMULASI", POSTGRES_DATABASE=db.info.dbname,
                    ETL_RETRY_ENABLED="true", ETL_RETRY_MAX_ATTEMPTS="3",
                    ETL_RETRY_INTERVAL_SECONDS="0", NOTIFICATION_MAX_ATTEMPTS="1")
    if live:
        # Abaikan penonaktifan dari fixture hanya untuk membaca pilihan di .env.
        with monkeypatch.context() as patch:
            patch.delenv("NOTIFICATION_ENABLED", raising=False)
            settings["NOTIFICATION_ENABLED"] = load_settings().get("NOTIFICATION_ENABLED", "false")
        config = notification_config(settings)
        if not config or config.channel != "TELEGRAM":
            pytest.fail("Aktifkan kanal Telegram di .env untuk tes ini.")
    else:
        settings.update(NOTIFICATION_ENABLED="true", NOTIFICATION_CHANNEL="TELEGRAM",
                        TELEGRAM_CHAT_ID="fake", TELEGRAM_BOT_TOKEN="fake")

    monkeypatch.setattr(sys, "argv", ["staging.py", "--as-of-date", date.today().isoformat()])
    monkeypatch.setattr(staging, "load_settings", lambda: settings)
    monkeypatch.setattr(staging, "connect_datamart", lambda _: nullcontext(db))
    monkeypatch.setattr(dispatcher, "connect_datamart", lambda _: nullcontext(observer))
    source = Mock(side_effect=lambda _: (_raise_disconnect()))
    monkeypatch.setattr(staging, "connect_mysql", source)
    messages = []
    delivery_errors = []
    transport = telegram.send

    def format_test(state, event, reason):
        assert event == "RETRY_EXHAUSTED" and state.retry == 3
        return telegram_message(state, event, "Simulasi koneksi MySQL gagal pada 4 percobaan.", test=True)

    def send_once(options, config, message):
        assert not messages and source.call_count == 4
        assert message.startswith("[TES]") and "Tidak perlu tindakan" in message
        assert "Percobaan ulang  3 kali" in message
        history = observer.execute(
            "SELECT retry_count, status FROM etl_monitoring.monitoring ORDER BY id"
        ).fetchall()
        assert history == [(i, "FAILED") for i in range(4)]
        messages.append(message)
        if live:
            try:
                transport(options, config, message)
            except Exception as error:
                # Dispatcher menangani error pengiriman. Tampilkan jenisnya di hasil tes.
                delivery_errors.append(type(error).__name__)
                raise

    monkeypatch.setattr(dispatcher, "telegram_message", format_test)
    monkeypatch.setattr(telegram, "send", send_once)
    assert staging.main() == 1
    assert source.call_count == 4 and len(messages) == 1
    assert not delivery_errors, (
        "Pengiriman Telegram gagal (" + ", ".join(delivery_errors)
        + "). Periksa koneksi jaringan dan konfigurasi Telegram di .env."
    )
    assert observer.execute(
        "SELECT event_type, status, attempt_count, message FROM etl_monitoring.notification_logs"
    ).fetchall() == [("RETRY_EXHAUSTED", "SENT", 1, messages[0])]
    print("Telegram menerima pesan [TES]." if live else "Simulasi selesai tanpa pengiriman.")


def _raise_disconnect():
    raise mysql.connector.Error("Simulasi MySQL tidak tersedia", errno=2003)
