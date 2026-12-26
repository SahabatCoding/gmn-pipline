import os
import re
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_BATCH_SIZE = 20


class ConfigError(ValueError):
    pass


def load_settings(path=Path(__file__).resolve().parents[1] / ".env"):
    local = dotenv_values(path, interpolate=False, encoding="utf-8-sig")
    return {**local, **os.environ}


def get_batch_size(settings):
    value = settings.get("BATCH_SIZE", str(DEFAULT_BATCH_SIZE))
    if not value or not re.fullmatch(r"[0-9]+", value) or int(value) < 1:
        raise ConfigError("BATCH_SIZE harus berupa bilangan bulat positif")
    return int(value)


def database_config(settings, prefix):
    options = {}
    for field in ("host", "port", "database", "user", "password"):
        name = f"{prefix}_{field.upper()}"
        value = settings.get(name)
        if not value or not value.strip():
            if name == "POSTGRES_PASSWORD":
                options[field] = None
                continue
            raise ConfigError(f"{name} wajib diisi")
        if field == "port":
            if not re.fullmatch(r"[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
                raise ConfigError(f"{name} harus berupa angka 1-65535")
            value = int(value)
        options[field] = value
    return options
