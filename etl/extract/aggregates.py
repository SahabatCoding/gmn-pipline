"""Ambil jumlah baris dan total pinjaman sebagai acuan validasi."""

from etl.core.config import database_config
from etl.core.connections import connect_mysql


def read_aggregates(cursor):
    """Hitung semua baris, termasuk yang noSbg-nya NULL. SUM dapat bernilai NULL."""
    cursor.execute(
        """
        SELECT COUNT(*) AS source_count, SUM(nilaiPinjaman) AS source_sum
        FROM trans_gadai
        """
    )
    return cursor.fetchone()


def read_source(settings):
    """Buka koneksi tersendiri untuk monitoring mandiri, lalu kembalikan hasil agregasi."""
    with connect_mysql(database_config(settings, "MYSQL")) as db:
        with db.cursor() as cursor:
            return read_aggregates(cursor)
