"""Uji log CLI tanpa menulis ke direktori operator."""

import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from etl.core import logger
from etl.core.config import ConfigError, log_config
from tests.helpers import DAY

pytestmark = [pytest.mark.unit]

log = logging.getLogger("etl.test")


def test_LOG_001_repeat_and_safe_logs(tmp_path, capsys):
    settings = dict(LOG_DIRECTORY=str(tmp_path), TELEGRAM_BOT_TOKEN="token-uji", SMTP_PASSWORD="rahasia")
    with logger.configure_logging(settings, DAY) as first:
        log.info("mulai")
        with logger.configure_logging(settings, DAY) as second:
            logger.update(monitoring=15, retry=2)
            log.error("gagal token-uji https://api.telegram.org/bottoken-uji/sendMessage password=rahasia")
            logging.getLogger("etl.notifications.test").info("pengiriman")
    assert first.uid != second.uid and logger.current() is None
    assert len(list((tmp_path / "pipeline").glob("*.log"))) == 2
    assert len(list((tmp_path / "error").glob("*.log"))) == 1
    assert len(list((tmp_path / "notification").glob("*.log"))) == 1
    contents = "".join(p.read_text(encoding="utf8") for p in tmp_path.rglob("*.log"))
    terminal = capsys.readouterr().out
    for text in (contents, terminal):
        assert "rahasia" not in text and "token-uji" not in text and "api.telegram" not in text
        assert "monitoring_id=15" in text and "retry=2" in text
        assert first.uid in text and second.uid in text
    assert terminal.count("gagal") == 1


def test_LOG_002_rotation_retention(tmp_path, monkeypatch):
    stamp = datetime(2026, 12, 21, tzinfo=timezone.utc)
    folder = tmp_path / "pipeline"
    folder.mkdir()
    old = folder / ("pipeline_20260101_" + "a" * 32 + "_001.log")
    old.touch()
    other = folder / "operator_20260101.log"
    other.touch()
    config = replace(log_config({"LOG_DIRECTORY": str(tmp_path)}), max_bytes=300)
    monkeypatch.setattr(logger, "log_config", lambda _: config)
    monkeypatch.setattr(logger, "now", lambda: stamp)
    with logger.configure_logging({}, DAY):
        log.info("pertama")
        log.info("kedua")
        stamp += timedelta(days=1)
        log.info("ketiga")
    assert other.exists() and not old.exists()
    assert len(list(folder.glob("pipeline_20261221*"))) == 2
    assert len(list(folder.glob("pipeline_20261222*"))) == 1


def test_LOG_003_disk_error(tmp_path, capsys):
    file = tmp_path / "blocked"
    file.touch()
    with logger.configure_logging({"LOG_DIRECTORY": str(file)}, DAY):
        log.info("a")
        log.error("b")
    assert capsys.readouterr().err.count("WARNING") == 1


@pytest.mark.parametrize("key", ["LOG_LEVEL", "LOG_MAX_SIZE_MB", "LOG_RETENTION_DAYS"])
def test_LOG_004_invalid(key):
    with pytest.raises(ConfigError):
        log_config({key: "0"})
