from unittest.mock import MagicMock

import mysql.connector
import pytest

import check_connections
from etl.core import connections
from etl.core.config import database_config

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize("value", [None, "", "   ", "fake-secret"])
def test_CON_001_optional_postgres_password(settings, monkeypatch, value):
    if value is None:
        del settings["POSTGRES_PASSWORD"]
    else:
        settings["POSTGRES_PASSWORD"] = value
    connect = MagicMock()
    monkeypatch.setattr(connections.psycopg, "connect", connect)
    connections.connect_postgres(database_config(settings, "POSTGRES"))
    assert connect.call_args.kwargs["password"] == (value if value and value.strip() else None)


@pytest.mark.parametrize("failure", ["config", "connection", "query", None])
def test_CON_002_checks_are_independent(settings, monkeypatch, capsys, failure):
    monkeypatch.setattr(check_connections, "load_settings", lambda: settings)
    mysql_connect = MagicMock()
    pg_connect = MagicMock()
    monkeypatch.setattr(check_connections, "connect_mysql", mysql_connect)
    monkeypatch.setattr(check_connections, "connect_postgres", pg_connect)
    for connect in (mysql_connect, pg_connect):
        connect.return_value.cursor.return_value.fetchone.return_value = (1,)

    error = mysql.connector.Error("fake-secret")
    if failure == "config":
        del settings["MYSQL_HOST"]
    elif failure == "connection":
        mysql_connect.side_effect = error
    elif failure == "query":
        mysql_connect.return_value.cursor.return_value.execute.side_effect = error

    assert check_connections.main() == (1 if failure else 0)
    output = capsys.readouterr().out
    assert "fake-secret" not in output
    assert ("MySQL: GAGAL" if failure else "MySQL: OK") in output
    assert "PostgreSQL: OK" in output
    pg_connect.return_value.cursor.return_value.execute.assert_called_once_with("SELECT 1")
    pg_connect.return_value.close.assert_called_once()
    if failure == "config":
        mysql_connect.assert_not_called()
    if failure in ("query", None):
        mysql_connect.return_value.cursor.return_value.close.assert_called_once()
        mysql_connect.return_value.close.assert_called_once()
