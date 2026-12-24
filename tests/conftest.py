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
