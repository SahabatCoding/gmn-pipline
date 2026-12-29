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
