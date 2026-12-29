"""Simpan SUCCESS bersama COPY dan lengkapi metrik setelah transaksi selesai."""


from etl.core.reconnect import UnsafeResume


def batch_stage(db, run, run_id, stage):
    """Perbarui kedua tabel dalam lingkup transaksi pemanggil."""
    with db.transaction():
        run.set_stage(db, stage)
        db.execute(
            "UPDATE etl_monitoring.batch_runs SET current_stage = %s WHERE id = %s",
            (stage, run_id),
        )


def start_batch(db, monitoring_id, number):
    """Buat catatan RUNNING dan kembalikan ID yang dipakai saat batch selesai."""
    with db.transaction():
        return db.execute(
            """
            INSERT INTO etl_monitoring.batch_runs (monitoring_id, batch_number, started_at, current_stage)
            VALUES (%s, %s, clock_timestamp(), 'EXTRACT') RETURNING id
            """,
            (monitoring_id, number),
        ).fetchone()[0]


def mark_success(db, run_id, metrics):
    """Gunakan transaksi COPY milik pemanggil agar data dan status terlihat bersamaan."""
    result = db.execute(
        """
        UPDATE etl_monitoring.batch_runs
        SET status = 'SUCCESS', current_stage = 'COMPLETED', row_count = %s,
            extract_duration_seconds = %s, load_duration_seconds = %s,
            extract_memory_mb = %s, load_memory_mb = %s
        WHERE id = %s AND status = 'RUNNING'
        """,
        (metrics.row_count, metrics.extract_duration_seconds, metrics.load_duration_seconds,
         metrics.extract_memory_mb, metrics.load_memory_mb, run_id),
    )
    if result.rowcount != 1:
        raise RuntimeError(f"Batch {run_id} tidak berstatus RUNNING.")


def save_final_metrics(db, run_id, metrics):
    """Kegagalan di sini hanya membatalkan pembaruan metrik tambahan."""
    with db.transaction():
        result = db.execute(
            """
            UPDATE etl_monitoring.batch_runs
            SET duration_seconds = %s, memory_mb = %s, transaction_duration_seconds = %s,
                finished_at = clock_timestamp()
            WHERE id = %s AND status = 'SUCCESS'
            """,
            (metrics.duration_seconds, metrics.memory_mb, metrics.transaction_duration_seconds, run_id),
        )
        if result.rowcount != 1:
            raise RuntimeError(f"Batch {run_id} tidak berstatus SUCCESS.")


def mark_failed(db, run_id, metrics, error, stage):
    """Catat kegagalan extract atau transaksi yang sudah dibatalkan."""
    with db.transaction():
        result = db.execute(
            """
            UPDATE etl_monitoring.batch_runs
            SET status = 'FAILED', row_count = 0, duration_seconds = %s,
                memory_mb = %s, error_message = %s, current_stage = %s,
                finished_at = clock_timestamp(), extract_duration_seconds = %s,
                load_duration_seconds = %s, transaction_duration_seconds = %s,
                extract_memory_mb = %s, load_memory_mb = %s
            WHERE id = %s AND status = 'RUNNING'
            """,
            (metrics.duration_seconds, metrics.memory_mb, error, stage,
             metrics.extract_duration_seconds, metrics.load_duration_seconds,
             metrics.transaction_duration_seconds, metrics.extract_memory_mb,
             metrics.load_memory_mb, run_id),
        )
        if result.rowcount != 1:
            raise RuntimeError(f"Batch {run_id} tidak berstatus RUNNING.")


def batch_history(db, run, number=None, run_id=None):
    """Pastikan urutan, ukuran dan identitas setiap batch hingga posisi cursor."""
    count, _, size, batches = run.source
    history = db.execute(
        """SELECT id, batch_number, status, row_count FROM etl_monitoring.batch_runs
           WHERE monitoring_id = %s ORDER BY batch_number""", (run.id,),
    ).fetchall()
    if len(history) != (number or batches):
        raise UnsafeResume("Jumlah batch tidak sesuai.")
    loaded = 0
    for i, (key, index, status, rows) in enumerate(history, 1):
        if index != i or (i == number and run_id is not None and key != run_id):
            raise UnsafeResume("Identitas batch berbeda.")
        if i == number and status == "RUNNING" and rows == 0:
            return key, status, loaded
        if status != "SUCCESS" or rows != min(size, count - loaded):
            raise UnsafeResume("Status atau jumlah baris batch tidak sesuai.")
        loaded += rows
    return run_id, "SUCCESS", loaded
