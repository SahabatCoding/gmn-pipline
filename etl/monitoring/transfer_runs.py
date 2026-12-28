"""Simpan hasil penghitungan sumber di tabel monitoring."""

def insert_monitoring(db, count, total):
    """Kembalikan pasangan ID numerik dan UUID transfer.

    ID numerik menghubungkan monitoring dengan batch_runs. UUID batch_id
    dipakai bersama oleh seluruh baris staging dalam satu transfer.
    """
    result = db.execute(
        """
        INSERT INTO etl_monitoring.monitoring (source_count, source_sum)
        VALUES (%s, %s)
        RETURNING id, batch_id
        """,
        (count, total),
    )
    return result.fetchone()
