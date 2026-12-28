"""Siapkan tabel sementara untuk menampung satu transfer sebelum validasi."""

from etl.load.partition import partition_name


def create_staging(db, day):
    """Hentikan transfer jika staging lama atau partisi tanggal ini masih ada.

    Semua tanggal memakai nama staging yang sama. Isinya bisa diperlukan
    untuk menelusuri transfer sebelumnya yang gagal.
    """
    occupied = db.execute(
        """
        SELECT to_regclass('bronze_promas.staging_trans_gadai') IS NOT NULL,
               to_regclass(%s) IS NOT NULL OR EXISTS (
                   SELECT 1 FROM pg_inherits i
                   JOIN pg_class c ON c.oid = i.inhrelid
                   WHERE i.inhparent = 'bronze_promas.trans_gadai'::regclass
                     AND strpos(pg_get_expr(c.relpartbound, c.oid), quote_literal(%s::date)) > 0
               )
        """,
        (f"bronze_promas.{partition_name(day)}", day),
    ).fetchone()
    # Urutan hasil SELECT adalah keberadaan staging, lalu keberadaan partisi tujuan.
    if occupied[0]:
        raise ValueError("Staging masih ada. Periksa hasil transfer sebelumnya.")
    if occupied[1]:
        raise ValueError(f"Partisi tanggal {day} sudah ada.")
    db.execute(
        """
        CREATE TABLE bronze_promas.staging_trans_gadai (
            LIKE bronze_promas.trans_gadai INCLUDING ALL
        )
        """
    )
