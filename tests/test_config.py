from pathlib import Path

import pytest

from etl.config import ConfigError, database_config, load_settings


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


@pytest.mark.parametrize("port", ["0", "-1", "65536", "invalid", "1.5"])
def test_invalid_port(settings, port):
    settings["POSTGRES_PORT"] = port
    with pytest.raises(ConfigError, match="POSTGRES_PORT") as error:
        database_config(settings, "POSTGRES")
    assert str(error.value) == "POSTGRES_PORT harus berupa angka 1-65535"
