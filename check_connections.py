from contextlib import closing

import mysql.connector
import psycopg

from config import ConfigError, database_config, load_settings


def connect_mysql(options):
    return mysql.connector.connect(**options, connection_timeout=5)


def connect_postgres(options):
    return psycopg.connect(
        host=options["host"],
        port=options["port"],
        dbname=options["database"],
        user=options["user"],
        password=options["password"],
        connect_timeout=5,
    )


def check_database(settings, name, prefix, connect):
    try:
        options = database_config(settings, prefix)
    except ConfigError as error:
        print(f"{name}: GAGAL - {error}")
        return False

    reason = "koneksi gagal, periksa alamat server, database, dan kredensial"
    try:
        with closing(connect(options)) as connection:
            reason = "pemeriksaan SELECT 1 gagal"
            with closing(connection.cursor()) as cursor:
                cursor.execute("SELECT 1")
                if cursor.fetchone() != (1,):
                    print(f"{name}: GAGAL - hasil SELECT 1 tidak sesuai")
                    return False
                reason = "gagal menutup koneksi"
    except Exception:
        # Keep driver details private and continue with the other database.
        print(f"{name}: GAGAL - {reason}")
        return False
    print(f"{name}: OK")
    return True


def main():
    settings = load_settings()
    mysql_ok = check_database(settings, "MySQL", "MYSQL", connect_mysql)
    postgres_ok = check_database(settings, "PostgreSQL", "POSTGRES", connect_postgres)
    return 0 if mysql_ok and postgres_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
