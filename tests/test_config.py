from pathlib import Path
from unittest.mock import MagicMock

import mysql.connector
import pytest

import check_connections
from config import ConfigError, database_config, load_settings


@pytest.fixture
def settings():
    return {
        f"{prefix}_{field}": value
        for prefix, port in (("MYSQL", "3306"), ("POSTGRES", "5432"))
        for field, value in {
            "HOST": "localhost",
            "PORT": port,
            "DATABASE": prefix.lower(),
            "USER": "test",
            "PASSWORD": "fake-secret",
        }.items()
    }


@pytest.mark.parametrize("prefix,port", [("MYSQL", 3306), ("POSTGRES", 5432)])
def test_database_config(settings, prefix, port):
    assert database_config(settings, prefix) == {
        "host": "localhost",
        "port": port,
        "database": prefix.lower(),
        "user": "test",
        "password": "fake-secret",
    }


def test_environment_overrides_file(monkeypatch):
    path = Path(__file__).resolve().parents[1] / ".env.example"
    monkeypatch.setenv("MYSQL_PORT", "3307")
    monkeypatch.delenv("POSTGRES_PORT", raising=False)
    values = load_settings(path)
    assert values["MYSQL_PORT"] == "3307"
    assert values["POSTGRES_PORT"] == "5432"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_required_mysql_password(settings, value):
    if value is None:
        del settings["MYSQL_PASSWORD"]
    else:
        settings["MYSQL_PASSWORD"] = value
    with pytest.raises(ConfigError, match="MYSQL_PASSWORD"):
        database_config(settings, "MYSQL")


@pytest.mark.parametrize("value", [None, "", "   ", "fake-secret"])
def test_optional_postgres_password(settings, monkeypatch, value):
    if value is None:
        del settings["POSTGRES_PASSWORD"]
    else:
        settings["POSTGRES_PASSWORD"] = value
    connect = MagicMock()
    monkeypatch.setattr(check_connections.psycopg, "connect", connect)
    check_connections.connect_postgres(database_config(settings, "POSTGRES"))
    assert connect.call_args.kwargs["password"] == (value if value and value.strip() else None)


@pytest.mark.parametrize("port", ["0", "-1", "65536", "invalid", "1.5"])
def test_invalid_port(settings, port):
    settings["POSTGRES_PORT"] = port
    with pytest.raises(ConfigError, match="POSTGRES_PORT") as error:
        database_config(settings, "POSTGRES")
    assert str(error.value) == "POSTGRES_PORT harus berupa angka 1-65535"


@pytest.mark.parametrize("failure", ["config", "connection", "query", None])
def test_checks_are_independent(settings, monkeypatch, capsys, failure):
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
