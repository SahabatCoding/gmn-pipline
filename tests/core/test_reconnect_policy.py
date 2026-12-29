"""Uji batas reconnect tanpa tidur dan tanpa membuka koneksi jaringan."""

from unittest.mock import MagicMock, Mock, call

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from etl.core import reconnect
from etl.core.config import ConfigError, ReconnectConfig, reconnect_config

pytestmark = [pytest.mark.unit]


def test_RCP_001_config():
    assert reconnect_config({}) == ReconnectConfig(5, 5, 5)
    assert reconnect_config({
        "POSTGRES_CONNECT_TIMEOUT": "3",
        "POSTGRES_RECONNECT_MAX_ATTEMPTS": "2",
        "POSTGRES_RECONNECT_INTERVAL_SECONDS": "0",
    }) == ReconnectConfig(3, 2, 0)


@pytest.mark.parametrize("key,value", [
    ("CONNECT_TIMEOUT", "0"), ("CONNECT_TIMEOUT", "x"), ("RECONNECT_MAX_ATTEMPTS", "0"),
    ("RECONNECT_MAX_ATTEMPTS", "1.2"), ("RECONNECT_INTERVAL_SECONDS", "-1"),
    ("RECONNECT_INTERVAL_SECONDS", ""),
])
def test_RCP_002_invalid_config(key, value):
    with pytest.raises(ConfigError):
        reconnect_config({"POSTGRES_" + key: value})


@pytest.mark.parametrize("error,expected", [
    (psycopg.errors.AdminShutdown(), True), (psycopg.errors.CannotConnectNow(), True),
    (psycopg.OperationalError("connection refused"), True),
    (psycopg.OperationalError("FATAL: the database system is starting up"), True),
    (psycopg.OperationalError("FATAL: password authentication failed"), False),
    (psycopg.errors.InvalidPassword(), False), (psycopg.errors.UniqueViolation(), False),
    (psycopg.errors.InsufficientPrivilege(), False), (psycopg.errors.SyntaxError(), False),
    (psycopg.errors.SerializationFailure(), False), (psycopg.OperationalError(), False),
    (ConnectionError(), False),
])
def test_RCP_003_transient(error, expected):
    assert reconnect.transient(error) is expected


def test_RCP_004_broken_connection():
    db = Mock(closed=False, broken=True)
    assert reconnect.transient(psycopg.OperationalError(), db)
    assert not reconnect.transient(psycopg.errors.QueryCanceled(), db)


def test_RCP_005_limit_including_health_checks(monkeypatch):
    delay = Mock()
    monkeypatch.setattr(reconnect, "sleep", delay)
    sessions = [MagicMock() for _ in range(3)]
    for db in sessions:
        db.__enter__.return_value = db
        db.info.transaction_status = TransactionStatus.IDLE
        db.execute.side_effect = psycopg.errors.ConnectionFailure()
    factory = Mock(side_effect=[psycopg.errors.CannotConnectNow(), *sessions])
    with pytest.raises(psycopg.errors.ConnectionFailure), reconnect.managed_session(
        {"POSTGRES_RECONNECT_MAX_ATTEMPTS": "3", "POSTGRES_RECONNECT_INTERVAL_SECONDS": "2"},
        factory,
    ):
        pytest.fail("Pemeriksaan gagal")
    assert factory.call_count == 4
    assert delay.call_args_list == [call(2), call(2)]
    for db in sessions:
        db.__exit__.assert_called_once()


@pytest.mark.parametrize("error", [psycopg.errors.InvalidPassword(), psycopg.errors.SyntaxError()])
def test_RCP_006_permanent_failure(error):
    factory = Mock(side_effect=error)
    with pytest.raises(type(error)), reconnect.managed_session({}, factory):
        pytest.fail("Tidak boleh lanjut")
    factory.assert_called_once()
