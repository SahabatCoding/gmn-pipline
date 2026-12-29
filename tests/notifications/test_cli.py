"""Jalankan CLI manual dengan konfigurasi buatan dan kedua kanal disimulasikan."""

from unittest.mock import Mock

import pytest

import test_notification
from etl.notifications import email, telegram

pytestmark = [pytest.mark.unit]


@pytest.fixture
def cli(monkeypatch):
    settings = dict(NOTIFICATION_ENABLED="true", TELEGRAM_BOT_TOKEN="token-test",
                    TELEGRAM_CHAT_ID="123", SMTP_HOST="smtp.invalid", SMTP_USER="test",
                    SMTP_PASSWORD="secret-test", SMTP_FROM="a@example.invalid",
                    SMTP_TO="b@example.invalid")
    monkeypatch.setattr(test_notification, "load_settings", lambda: settings)
    monkeypatch.setattr(telegram, "send", Mock())
    monkeypatch.setattr(email, "send", Mock())
    return test_notification.main, settings


@pytest.mark.parametrize("channel", ["TELEGRAM", "EMAIL"])
def test_CLI_001_one_message(cli, channel):
    main, settings = cli
    settings["NOTIFICATION_CHANNEL"] = channel
    sender, other = (telegram, email) if channel == "TELEGRAM" else (email, telegram)
    assert main([]) == 0
    sender.send.assert_called_once()
    assert "TES NOTIFIKASI PIC" in sender.send.call_args.args[2]
    other.send.assert_not_called()


def test_CLI_002_no_delivery(cli):
    main, settings = cli
    assert main(["--dry-run"]) == 0
    settings["NOTIFICATION_ENABLED"] = "false"
    assert main([]) == 1
    settings["NOTIFICATION_ENABLED"] = "true"
    del settings["TELEGRAM_CHAT_ID"]
    assert main([]) == 1
    telegram.send.assert_not_called()
    email.send.assert_not_called()


def test_CLI_003_safe_failure(cli, capsys):
    main, _ = cli
    telegram.send.side_effect = TimeoutError("token-test")
    assert main([]) == 1
    telegram.send.assert_called_once()
    assert "token-test" not in capsys.readouterr().out


def test_CLI_004_failure_example(cli, capsys):
    main, _ = cli
    assert main(["--failure", "--dry-run"]) == 0
    assert "Transfer gagal" in capsys.readouterr().out
    telegram.send.assert_not_called()
    assert main(["--failure"]) == 0
    telegram.send.assert_called_once()
    message = telegram.send.call_args.args[2]
    assert message.startswith("[TES]") and "Tidak perlu tindakan" in message
    assert "Koneksi MySQL terputus." in message and "20 dari 45 baris · 44,4%" in message
    assert "Periksa monitoring" not in message and "|" not in message
    email.send.assert_not_called()
