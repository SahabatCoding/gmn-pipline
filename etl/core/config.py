"""Baca konfigurasi proyek dan periksa nilainya sebelum membuka koneksi."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_BATCH_SIZE = 20


class ConfigError(ValueError):
    """Kesalahan pengaturan yang perlu diperbaiki sebelum proses berjalan."""
    pass


def load_settings(path=Path(__file__).resolve().parents[2] / ".env"):
    """Gabungkan .env dan variabel sistem. Nilai sistem selalu diutamakan, termasuk string kosong."""
    local = dotenv_values(path, interpolate=False, encoding="utf-8-sig")
    return {**local, **os.environ}


def get_batch_size(settings):
    """Gunakan ukuran bawaan jika BATCH_SIZE tidak ada. Nilai yang diisi harus positif."""
    value = settings.get("BATCH_SIZE", str(DEFAULT_BATCH_SIZE))
    if not value or not re.fullmatch(r"[0-9]+", value) or int(value) < 1:
        raise ConfigError("BATCH_SIZE harus berupa bilangan bulat positif")
    return int(value)


def database_config(settings, prefix):
    """Susun parameter koneksi dari awalan MYSQL atau POSTGRES dan validasi port."""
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


@dataclass(frozen=True)
class ReconnectConfig:
    timeout: int = 5
    attempts: int = 5
    interval: int = 5


def reconnect_config(settings):
    """Batas pembukaan sesi dan percobaan pengganti per gangguan."""
    def number(name, minimum):
        value = settings.get(name, "5")
        if not value or not re.fullmatch(r"[0-9]+", value) or int(value) < minimum:
            raise ConfigError(f"{name} harus bilangan bulat minimal {minimum}")
        return int(value)

    return ReconnectConfig(
        number("POSTGRES_CONNECT_TIMEOUT", 1),
        number("POSTGRES_RECONNECT_MAX_ATTEMPTS", 1),
        number("POSTGRES_RECONNECT_INTERVAL_SECONDS", 0),
    )


@dataclass(frozen=True)
class RetryConfig:
    enabled: bool = True
    attempts: int = 3
    interval: int = 60


def retry_config(settings):
    enabled = settings.get("ETL_RETRY_ENABLED", "true")
    if not isinstance(enabled, str) or enabled.lower() not in ("true", "false"):
        raise ConfigError("ETL_RETRY_ENABLED harus true atau false")

    def number(name, default, minimum):
        value = settings.get(name, default)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value) or int(value) < minimum:
            raise ConfigError(f"{name} harus bilangan bulat minimal {minimum}")
        return int(value)

    return RetryConfig(enabled.lower() == "true", number("ETL_RETRY_MAX_ATTEMPTS", "3", 1),
                       number("ETL_RETRY_INTERVAL_SECONDS", "60", 0))


def _integer(settings, key, default, minimum=1):
    value = settings.get(key, str(default))
    if not value or not re.fullmatch(r"[0-9]{1,9}", value) or int(value) < minimum:
        raise ConfigError(f"{key} harus bilangan bulat minimal {minimum}")
    return int(value)


def _flag(settings, key, default=False):
    value = (settings.get(key, str(default)) or "").lower()
    if value not in ("true", "false"):
        raise ConfigError(f"{key} harus true atau false")
    return value == "true"


@dataclass(frozen=True)
class LogConfig:
    directory: Path
    level: str
    max_bytes: int
    retention: dict


def log_config(settings):
    level = (settings.get("LOG_LEVEL", "INFO") or "").upper()
    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ConfigError("LOG_LEVEL tidak valid")
    directory = settings.get("LOG_DIRECTORY", "logs")
    if not directory or not directory.strip():
        raise ConfigError("LOG_DIRECTORY wajib diisi")
    return LogConfig(Path(directory), level, _integer(settings, "LOG_MAX_SIZE_MB", 50) * 1024**2, {
        "pipeline": _integer(settings, "LOG_RETENTION_DAYS", 30),
        "error": _integer(settings, "ERROR_LOG_RETENTION_DAYS", 90),
        "notification": _integer(settings, "NOTIFICATION_LOG_RETENTION_DAYS", 90),
    })


@dataclass(frozen=True)
class NotificationConfig:
    channel: str
    timeout: int
    attempts: int
    cooldown: int
    success: bool
    recovery: bool
    port: int = 587


def notification_config(settings):
    if not _flag(settings, "NOTIFICATION_ENABLED"):
        return None
    channel = (settings.get("NOTIFICATION_CHANNEL", "TELEGRAM") or "").upper()
    port = 587
    if channel == "EMAIL":
        fields = ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "SMTP_TO")
        port = _integer(settings, "SMTP_PORT", 587)
        if port > 65535:
            raise ConfigError("SMTP_PORT tidak valid")
    elif channel == "TELEGRAM":
        fields = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
    else:
        raise ConfigError("NOTIFICATION_CHANNEL tidak valid")
    for key in fields:
        value = settings.get(key)
        if not value or not value.strip() or "\n" in value or "\r" in value:
            raise ConfigError(f"{key} wajib diisi dengan benar")
    return NotificationConfig(
        channel, _integer(settings, "NOTIFICATION_TIMEOUT_SECONDS", 10),
        _integer(settings, "NOTIFICATION_MAX_ATTEMPTS", 3),
        _integer(settings, "NOTIFICATION_COOLDOWN_MINUTES", 60, 0) * 60,
        _flag(settings, "NOTIFY_ON_SUCCESS"), _flag(settings, "NOTIFY_ON_RECOVERY", True), port,
    )
