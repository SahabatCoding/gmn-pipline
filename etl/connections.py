import logging

import mysql.connector
import psycopg

from etl.staging.progress import stage

logger = logging.getLogger(__name__)


def connect_mysql(options):
    with stage(logger, "Koneksi MySQL"):
        return mysql.connector.connect(**options, connection_timeout=5)


def connect_postgres(options):
    with stage(logger, "Koneksi PostgreSQL"):
        return psycopg.connect(
            host=options["host"],
            port=options["port"],
            dbname=options["database"],
            user=options["user"],
            password=options["password"],
            connect_timeout=5,
        )
