"""Hapus staging dan cadangkan satu percobaan dalam transaksi pemeriksaan yang sama."""

from uuid import uuid4

from etl.recovery.startup import require


def reserve_transfer(db, run):
    """Pemanggil sudah mengunci monitoring dan memverifikasi tabel serta kuota."""
    require(run["status"] == "FAILED" and run["retryable"] is True,
            "Transfer belum terbukti gagal sementara.")
    if run["staging_oid"] is not None:
        db.execute("DROP TABLE bronze_promas.staging_trans_gadai")
        result = db.execute(
            """UPDATE etl_monitoring.monitoring SET cleanup_status='SUCCESS',
                      cleanup_at=clock_timestamp(), updated_at=clock_timestamp()
               WHERE id=%s AND batch_id=%s AND staging_oid=%s AND status='FAILED'
                 AND cleanup_status IS NULL AND retryable""",
            (run["id"], run["batch_id"], run["staging_oid"]),
        )
        require(result.rowcount == 1, "Pencatatan cleanup gagal.")
    uid = uuid4()
    inserted = db.execute(
        """INSERT INTO etl_monitoring.monitoring
           (batch_id, run_type, source_table, destination_table, as_of_date, batch_size,
            status, current_stage, retry_of_id, retry_count, retry_type, started_at, updated_at)
           VALUES (%s,'TRANSFER','trans_gadai','bronze_promas.trans_gadai',%s,%s,
                   'RUNNING','RETRY_WAIT',%s,%s,'FULL_TRANSFER',now(),now())""",
        (uid, run["as_of_date"], run["batch_size"], run["id"], run["retry_count"] + 1),
    )
    require(inserted.rowcount == 1, "Pencatatan reservasi gagal.")
    return uid
