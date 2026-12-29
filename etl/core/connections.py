"""Buka koneksi database dan catat waktu yang diperlukan untuk terhubung."""

import logging

import mysql.connector
import psycopg

from etl.core.config import ConfigError, database_config, reconnect_config
from etl.monitoring.progress import stage

logger = logging.getLogger(__name__)


def connect_mysql(options):
    """Buka koneksi sumber dengan batas waktu koneksi lima detik."""
    with stage(logger, "Koneksi MySQL"):
        return mysql.connector.connect(**options, connection_timeout=5)


def connect_postgres(options, *, timeout=5):
    """Petakan opsi database ke parameter dbname yang digunakan psycopg."""
    with stage(logger, "Koneksi PostgreSQL"):
        return psycopg.connect(
            host=options["host"],
            port=options["port"],
            dbname=options["database"],
            user=options["user"],
            password=options["password"],
            connect_timeout=timeout,
        )


def connect_datamart(settings):
    """Tolak database selain datamart_dev agar transfer tidak salah tujuan."""
    options = database_config(settings, "POSTGRES")
    if options["database"] != "datamart_dev":
        raise ConfigError("POSTGRES_DATABASE harus datamart_dev")
    return connect_postgres(options, timeout=reconnect_config(settings).timeout)
