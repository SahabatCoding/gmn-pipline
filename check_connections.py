"""Uji akses MySQL dan PostgreSQL secara terpisah sebelum menjalankan ETL."""

from contextlib import closing

from etl.core.config import ConfigError, database_config, load_settings
from etl.core.connections import connect_mysql, connect_postgres


def check_database(settings, name, prefix, connect):
    """Kembalikan True jika koneksi, SELECT 1, dan penutupan koneksi berhasil."""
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
        # Tampilkan tahap yang gagal tanpa membocorkan rincian koneksi dari driver.
        print(f"{name}: GAGAL - {reason}")
        return False
    print(f"{name}: OK")
    return True


def main():
    """Periksa kedua server meskipun server pertama gagal. Kode 0 berarti keduanya siap."""
    settings = load_settings()
    mysql_ok = check_database(settings, "MySQL", "MYSQL", connect_mysql)
    postgres_ok = check_database(settings, "PostgreSQL", "POSTGRES", connect_postgres)
    return 0 if mysql_ok and postgres_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
