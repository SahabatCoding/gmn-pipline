"""Catat status setiap batch secara terpisah dari transaksi penulisan data."""

from psycopg import Error


def start_batch(db, monitoring_id, number):
    """Buat catatan RUNNING dan kembalikan ID yang dipakai saat batch selesai."""
    with db.transaction():
        return db.execute(
            """
            INSERT INTO etl_monitoring.batch_runs (monitoring_id, batch_number)
            VALUES (%s, %s) RETURNING id
            """,
            (monitoring_id, number),
        ).fetchone()[0]


def finish_batch(db, run_id, metrics, error=None):
    """Simpan metrik dan ubah tepat satu batch RUNNING menjadi SUCCESS atau FAILED."""
    with db.transaction():
        result = db.execute(
            """
            UPDATE etl_monitoring.batch_runs
            SET status = %s, row_count = %s, duration_seconds = %s,
                memory_mb = %s, error_message = %s
            WHERE id = %s AND status = 'RUNNING'
            """,
            (
                "SUCCESS" if error is None else "FAILED",
                metrics.row_count, metrics.duration_seconds, metrics.memory_mb,
                error, run_id,
            ),
        )
        if result.rowcount != 1:
            raise RuntimeError(f"Batch {run_id} tidak berstatus RUNNING.")


def mark_loaded(db, run_id, metrics, batch_id, day, rows):
    """Tandai batch berhasil setelah transaksi COPY selesai.

    Jika pembaruan status bermasalah, periksa status dan keberadaan baris
    sebelum mencoba lagi. Mengulang COPY dapat menggandakan data.
    """
    try:
        finish_batch(db, run_id, metrics)
    except Error:
        # Jika koneksi sudah tertutup, status dan isi staging tidak bisa diperiksa.
        if db.closed:
            raise
        with db.transaction():
            # FOR UPDATE mengunci catatan ini selama proses pemeriksaan dan pembaruan status.
            status = db.execute(
                "SELECT status FROM etl_monitoring.batch_runs WHERE id = %s FOR UPDATE",
                (run_id,),
            ).fetchone()[0]
            if status == "SUCCESS":
                return
            saved = db.execute(
                """
                SELECT COUNT(*) FROM bronze_promas.staging_trans_gadai
                WHERE batch_id = %s AND as_of_date = %s AND "idGadai" = ANY(%s)
                """,
                (batch_id, day, [row[0] for row in rows]),
            ).fetchone()[0]
            if saved != len(rows) or status != "RUNNING":
                raise
            finish_batch(db, run_id, metrics)
