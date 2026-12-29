"""Klasifikasi gangguan dan validasi konfigurasi tanpa database."""

from unittest.mock import Mock

import mysql.connector
import psycopg
import pytest

from etl.core.config import ConfigError, RetryConfig, retry_config
from etl.recovery import retry
from etl.recovery.retry_policy import retryable
from tests.helpers import DAY

pytestmark = [pytest.mark.unit]


def test_RTY_001_defaults():
    assert retry_config({}) == RetryConfig(True, 3, 60)
    assert retry_config(dict(ETL_RETRY_ENABLED="False", ETL_RETRY_MAX_ATTEMPTS="2",
                             ETL_RETRY_INTERVAL_SECONDS="0")) == RetryConfig(False, 2, 0)


@pytest.mark.parametrize("name,value", [
    ("ENABLED", "yes"), ("ENABLED", ""), ("MAX_ATTEMPTS", "0"), ("MAX_ATTEMPTS", "-1"),
    ("INTERVAL_SECONDS", "-1"), ("INTERVAL_SECONDS", "1.5"),
])
def test_RTY_002_invalid(name, value):
    with pytest.raises(ConfigError):
        retry_config({"ETL_RETRY_" + name: value})


@pytest.mark.parametrize("error,stage,expected", [
    (mysql.connector.Error(errno=2013), "EXTRACT", True),
    (mysql.connector.Error(errno=2003), "SOURCE_AGGREGATION", True),
    (mysql.connector.Error(errno=1045), "SOURCE_AGGREGATION", False),
    (mysql.connector.Error(errno=1064), "EXTRACT", False),
    (mysql.connector.Error(errno=2013), "LOAD", False),
    (psycopg.errors.DeadlockDetected(), "LOAD", True),
    (psycopg.errors.SerializationFailure(), "ATTACH_PARTITION", True),
    (psycopg.errors.InsufficientPrivilege(), "LOAD", False),
    (psycopg.errors.SyntaxError(), "LOAD", False),
    (psycopg.errors.UniqueViolation(), "LOAD", False),
    (psycopg.errors.ConnectionFailure(), "LOAD", False),
    (RuntimeError(), "EXTRACT", False),
])
def test_RTY_003_classifier(error, stage, expected):
    assert retryable(error, stage) is expected


def test_RTY_004_delay_before_activation(monkeypatch):
    order = []
    monkeypatch.setattr(retry, "_plan", lambda *args: retry.Reservation(Mock(), True, 1))
    monkeypatch.setattr(retry, "sleep", order.append)

    def activate(*args):
        order.append("activate")
        raise RuntimeError

    monkeypatch.setattr(retry, "_activate", activate)
    with pytest.raises(RuntimeError):
        retry.execute(Mock(), DAY, 20, RetryConfig(), Mock())
    assert order == [60, "activate"]
