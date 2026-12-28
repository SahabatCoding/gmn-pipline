"""Kirim satu batch ke staging PostgreSQL melalui COPY FROM STDIN."""

def insert_details(cursor, batch_id, day, rows):
    """Tambahkan UUID transfer dan tanggal potret di depan kolom asli setiap baris."""
    with cursor.copy(
        """
        COPY bronze_promas.staging_trans_gadai (
            batch_id, as_of_date, "idGadai", "noSbg",
            "nilaiPinjaman", "biayaAdmin", "tglJatuhTempo"
        ) FROM STDIN
        """
    ) as copy:
        for row in rows:
            copy.write_row((batch_id, day, *row))
