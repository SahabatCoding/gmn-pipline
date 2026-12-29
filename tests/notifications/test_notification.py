"""Seluruh transport menggunakan mock. Koneksi sinkronisasi disimulasikan gagal."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import MagicMock, Mock

import pytest

from etl.core.config import ConfigError, notification_config
from etl.core.logger import Execution
from etl.notifications import dispatcher, email, queue, telegram
from etl.notifications.policy import decide
from tests.helpers import DAY

pytestmark = [pytest.mark.unit]


@pytest.fixture
def options(monkeypatch):
    monkeypatch.setattr(dispatcher, "connect_datamart", Mock(side_effect=ConnectionError))
    return dict(NOTIFICATION_ENABLED="true", TELEGRAM_BOT_TOKEN="test-secret", TELEGRAM_CHAT_ID="fake",
                SMTP_HOST="smtp.invalid", SMTP_PASSWORD="test-password", SMTP_USER="test",
                SMTP_FROM="from@example.invalid", SMTP_TO="to@example.invalid")


def test_NTF_001_options(options):
    assert notification_config({}) is None
    for key in ["TELEGRAM_BOT_TOKEN", "NOTIFICATION_TIMEOUT_SECONDS", "NOTIFICATION_MAX_ATTEMPTS",
                "NOTIFY_ON_SUCCESS", "NOTIFICATION_CHANNEL", "NOTIFICATION_COOLDOWN_MINUTES"]:
        with pytest.raises(ConfigError):
            notification_config(dict(options, **{key: ""}))
    with pytest.raises(ConfigError):
        notification_config(dict(options, NOTIFICATION_CHANNEL="EMAIL", SMTP_PORT="70000"))


def test_NTF_002_policy(options):
    state = Execution("TEST", DAY)
    config = notification_config(options)
    for outcome in ("SUCCESS", "COMPLETE", "BUSY"):
        assert not decide(state, outcome, config)
    assert decide(state, "SUCCESS", notification_config(dict(options, NOTIFY_ON_SUCCESS="true"))) == "SUCCESS"
    state.recovered = True
    assert decide(state, "SUCCESS", config) == "RECOVERED"
    assert not decide(state, "SUCCESS", notification_config(dict(options, NOTIFY_ON_RECOVERY="false")))


@pytest.mark.parametrize("channel,transport", [("EMAIL", email), ("TELEGRAM", telegram)])
def test_NTF_003_failure_retry_restart(options, monkeypatch, channel, transport):
    options["NOTIFICATION_CHANNEL"] = channel
    sender = Mock(side_effect=TimeoutError("test-secret"))
    monkeypatch.setattr(transport, "send", sender)
    state = Execution("TEST", DAY, secrets=("test-secret", "test-password"))
    dispatcher.dispatch(options, state, "FAILED", "test-password test-secret")
    assert sender.call_count == 3
    with queue.open_queue() as local:
        row, = queue.unsynced(local, "TEST")
        assert row["attempt_count"] == 3 and row["status"] == "FAILED"
        assert "test-secret" not in str(dict(row)) and "test-password" not in str(dict(row))
    sender.side_effect = None
    dispatcher.dispatch(dict(options, NOTIFICATION_ENABLED="false"), state, "FAILED")
    assert sender.call_count == 3
    dispatcher.dispatch(options, Execution("TEST", DAY), "FAILED")
    dispatcher.dispatch(options, Execution("TEST", DAY), "FAILED")
    assert sender.call_count == 4
    with queue.open_queue() as local:
        row, = queue.unsynced(local, "TEST")
        assert row["status"] == "SENT" and row["attempt_count"] == 4


def test_NTF_004_concurrent_claim_and_cooldown(monkeypatch, options):
    sender = Mock()
    monkeypatch.setattr(telegram, "send", sender)
    monkeypatch.setattr(queue, "time", lambda: 10000)
    barrier = Barrier(2)

    def worker(_):
        barrier.wait()
        dispatcher.dispatch(options, Execution("TEST", DAY), "FAILED")

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(worker, range(2)))
    sender.assert_called_once()
    dispatcher.dispatch(options, Execution("TEST", DAY, event="VALIDATION_FAILED"), "FAILED")
    assert sender.call_count == 2
    monkeypatch.setattr(queue, "time", lambda: 13601)
    dispatcher.dispatch(options, Execution("TEST", DAY), "FAILED")
    assert sender.call_count == 3


def test_NTF_005_unknown_delivery(options, monkeypatch):
    sender = Mock(side_effect=KeyboardInterrupt)
    monkeypatch.setattr(telegram, "send", sender)
    with pytest.raises(KeyboardInterrupt):
        dispatcher.dispatch(options, Execution("TEST", DAY), "FAILED")
    dispatcher.dispatch(options, Execution("TEST", DAY), "FAILED")
    sender.assert_called_once()
    with queue.open_queue() as local:
        row, = queue.unsynced(local, "TEST")
        assert row["claimed"] and row["status"] == "PENDING"


def test_NTF_006_transport_security(monkeypatch, options):
    smtp = MagicMock()
    monkeypatch.setattr(email.smtplib, "SMTP", smtp)
    server = smtp.return_value.__enter__.return_value
    server.send_message.return_value = {}
    config = notification_config(dict(options, NOTIFICATION_CHANNEL="EMAIL"))
    email.send(options, config, "pesan")
    smtp.assert_called_once_with("smtp.invalid", 587, timeout=10)
    assert [c[0] for c in server.method_calls] == ["starttls", "login", "send_message"]
    https = Mock()
    monkeypatch.setattr(telegram, "HTTPSConnection", https)
    response = https.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"ok":true}'
    telegram.send(options, notification_config(options), "pesan")
    https.assert_called_once_with("api.telegram.org", timeout=10)
    https.return_value.close.assert_called_once()


def _process_claim(directory, barrier, results):
    queue.DIRECTORY = directory
    state = Execution("TEST", DAY)
    with queue.open_queue() as db:
        item, = queue.pending(db, state, "TELEGRAM")
        barrier.wait(timeout=20)
        results.put(queue.claim(db, item, state.uid))


def test_NTF_007_two_processes(options):
    from multiprocessing import get_context

    ctx = get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    with queue.open_queue() as db:
        queue.enqueue(db, Execution("TEST", DAY), notification_config(options),
                      "TRANSFER_FAILED", "uji", False)
    workers = [ctx.Process(target=_process_claim, args=(queue.DIRECTORY, barrier, results))
               for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
        assert worker.exitcode == 0
    assert sorted(results.get(timeout=5) for _ in workers) == [False, True]
    results.close()
