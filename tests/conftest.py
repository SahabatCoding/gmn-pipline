import pytest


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


@pytest.fixture(autouse=True)
def isolate_notifications(monkeypatch, tmp_path):
    """Tes tidak memakai kanal PIC atau log milik operator."""
    monkeypatch.setenv("NOTIFICATION_ENABLED", "false")
    monkeypatch.setenv("LOG_DIRECTORY", str(tmp_path / "logs"))
    monkeypatch.setattr("etl.notifications.queue.DIRECTORY", tmp_path / "queue")
