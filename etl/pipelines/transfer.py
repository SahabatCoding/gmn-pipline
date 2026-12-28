"""Koordinasikan pembacaan snapshot, pemuatan per batch, validasi, dan pemasangan partisi."""

import logging
from contextlib import ExitStack
from functools import partial
from time import perf_counter

import psutil
from psycopg.pq import TransactionStatus

from etl.core.config import DEFAULT_BATCH_SIZE
from etl.extract.aggregates import read_aggregates
from etl.extract.reader import read_batch, select_details
from etl.load.copy import insert_details
from etl.load.partition import attach_partition
from etl.load.staging import create_staging
from etl.monitoring.batch_runs import finish_batch, mark_loaded, start_batch
from etl.monitoring.metrics import measure
from etl.monitoring.progress import number, seconds, stage, summarize
from etl.monitoring.transfer_runs import insert_monitoring
from etl.validation.aggregates import validate_staging

logger = logging.getLogger(__name__)


def load_batches(source, db, monitoring_id, batch_id, day, row_count,
                 batch_size=DEFAULT_BATCH_SIZE, *, totals=None):
    """Kirim metrik ke pemanggil setiap kali satu batch selesai dicatat.

    row_count berasal dari COUNT(*) pada snapshot yang sama. Jika sumber
    kosong, transfer langsung menuju validasi tanpa membuat catatan batch.
    """
    if not row_count:
        logger.info("0 baris, tidak ada batch")
        return
    # Bulatkan ke atas agar sisa baris tetap mendapat satu batch terakhir.
    batch_count = (row_count + batch_size - 1) // batch_size
    logger.info("Sumber %s baris | %s baris per batch | %s batch",
                number(row_count), number(batch_size), number(batch_count))
    process = psutil.Process()
    for index, offset in enumerate(range(0, row_count, batch_size), start=1):
        batch = f"Batch {index}/{batch_count}"
        timed = partial(stage, logger, batch=batch, totals=totals)
        with timed("batch_runs RUNNING"):
            run_id = start_batch(db, monitoring_id, index)
        start = perf_counter()
        try:
            # Batch berikutnya melanjutkan cursor yang sama agar pembacaan tidak kembali ke awal.
            if offset == 0:
                with timed("SELECT detail"):
                    select_details(source)
            with timed("Extract MySQL"):
                rows = read_batch(source, batch_size, row_count - offset)
            nested = db.info.transaction_status == TransactionStatus.INTRANS
            # Ukur waktu COPY terpisah dari COMMIT atau pelepasan savepoint saat pengujian.
            with ExitStack() as stack:
                with timed("COPY PostgreSQL"):
                    stack.enter_context(db.transaction())
                    with db.cursor() as destination:
                        insert_details(destination, batch_id, day, rows)
                with timed("SAVEPOINT" if nested else "COMMIT",
                           result="selesai" if nested else "berhasil"):
                    stack.close()
        except Exception as error:
            # Kegagalan menghentikan transfer. Batch yang sudah di-commit tetap ada di staging.
            metrics = measure(process, start, 0)
            with timed("batch_runs FAILED"):
                finish_batch(db, run_id, metrics, f"{type(error).__name__}: {error}")
            raise

        metrics = measure(process, start, len(rows))
        with timed("batch_runs SUCCESS"):
            mark_loaded(db, run_id, metrics, batch_id, day, rows)
        loaded = offset + metrics.row_count
        percent = f"{loaded * 100 / row_count:.2f}".replace(".", ",")
        logger.info("%s | %s baris | %s/%s baris | %s%% | RAM %.2f MiB | %s",
                    batch, number(metrics.row_count), number(loaded), number(row_count),
                    percent, metrics.memory_mb, seconds(metrics.duration_seconds))
        yield metrics


def transfer(source, db, day, on_batch=None, *, batch_size=DEFAULT_BATCH_SIZE):
    """Muat satu snapshot dan kembalikan UUID transfer serta hasil validasi.

    source adalah cursor MySQL dan db adalah koneksi PostgreSQL. Jika diberikan,
    on_batch menerima metrik setiap batch yang berhasil. Partisi hanya dipasang
    setelah jumlah baris dan total pinjaman cocok.
    """
    if batch_size < 1:
        raise ValueError("BATCH_SIZE harus berupa bilangan bulat positif")
    totals = {}
    timed = partial(stage, logger, totals=totals)
    logger.info("Transfer mulai")
    start = perf_counter()
    try:
        with timed("MySQL | COUNT dan SUM"):
            row_count, total = read_aggregates(source)
        # Jika staging tidak bisa dibuat, catatan monitoring baru juga dibatalkan.
        with db.transaction():
            with timed("Pembuatan monitoring"):
                monitoring_id, batch_id = insert_monitoring(db, row_count, total)
            with timed("Penyiapan staging"):
                create_staging(db, day)
        for metrics in load_batches(source, db, monitoring_id, batch_id, day, row_count,
                                    batch_size, totals=totals):
            if on_batch is not None:
                on_batch(metrics)
        with db.transaction():
            with timed("Validasi agregat staging"):
                matches = validate_staging(db, batch_id)
            if matches:
                logger.info("Validasi cocok")
                with timed("Pemasangan partisi"):
                    attach_partition(db, day)
            else:
                # Selisih adalah hasil validasi yang perlu disimpan bersama staging untuk diperiksa.
                logger.warning("Validasi berbeda, partisi tidak dipasang")
        return batch_id, matches
    finally:
        logger.info("Durasi total transfer | %s", seconds(perf_counter() - start))
        summarize(logger, totals)
