"""Bandingkan agregat sumber dengan seluruh isi staging sebelum pemasangan partisi."""

def validate_staging(db, batch_id):
    """Simpan selisih sumber dikurangi tujuan untuk UUID transfer ini.

    Kembalikan True jika jumlah baris dan total pinjaman sama persis.
    Dua nilai SUM yang sama-sama NULL terbaca sebagai None dan dianggap cocok.
    """
    result = db.execute(
        """
        WITH totals AS (
            SELECT COUNT(*) AS n, SUM("nilaiPinjaman")::numeric AS total
            FROM bronze_promas.staging_trans_gadai
        )
        UPDATE etl_monitoring.monitoring AS m
        SET updated_at = clock_timestamp(),
            destination_count = totals.n,
            destination_sum = totals.total,
            count_difference = m.source_count - totals.n,
            sum_difference = m.source_sum - totals.total
        FROM totals
        WHERE m.batch_id = %s
        RETURNING m.source_count, m.destination_count, m.source_sum, m.destination_sum
        """,
        (batch_id,),
    )
    if result.rowcount != 1:
        raise RuntimeError("Validasi harus memperbarui tepat satu baris monitoring.")
    source_count, dest_count, source_sum, dest_sum = result.fetchone()
    return source_count == dest_count and source_sum == dest_sum
