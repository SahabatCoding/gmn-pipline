"""Koordinasikan pembacaan snapshot, pemuatan per batch, validasi, dan pemasangan partisi."""

import logging
from contextlib import ExitStack, contextmanager
from functools import partial
from time import perf_counter

import psutil
from psycopg import IntegrityError
from psycopg.errors import DeadlockDetected, SerializationFailure
from psycopg.pq import TransactionStatus

from etl.core.advisory_lock import advisory_lock
from etl.core.config import DEFAULT_BATCH_SIZE
from etl.extract.aggregates import read_aggregates
from etl.extract.reader import read_batch, select_details
from etl.load.copy import insert_details
from etl.load.partition import attach_partition, rename_partition
from etl.load.staging import create_staging
from etl.monitoring.batch_runs import (
    batch_stage, mark_failed, mark_success, save_final_metrics, start_batch,
)
from etl.monitoring.metrics import batch_metrics, complete_metrics, rss
from etl.monitoring.progress import number, seconds, stage, summarize
from etl.monitoring.transfer_runs import monitor_run, safe_error
from etl.validation.aggregates import validate_staging
from etl.validation.batches import validate_batches

logger = logging.getLogger(__name__)


def load_batches(source, db, run, day, row_count,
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
        timings = {}
        extract_memory = load_memory = None
        timed = partial(stage, logger, batch=batch, totals=totals, timings=timings)
        with timed("batch_runs RUNNING"):
            run.set_stage(db, "EXTRACT")
            run_id = start_batch(db, run.id, index)
        initial_state = db.info.transaction_status
        closing = False
        start = perf_counter()
        try:
            # Batch berikutnya melanjutkan cursor yang sama agar pembacaan tidak kembali ke awal.
            if offset == 0:
                with timed("SELECT detail"):
                    select_details(source)
            with timed("Extract MySQL"):
                rows = read_batch(source, batch_size, row_count - offset)
            extract_memory = rss(process)
            batch_stage(db, run, run_id, "LOAD")
            nested = initial_state == TransactionStatus.INTRANS
            # Ukur waktu COPY terpisah dari COMMIT atau pelepasan savepoint saat pengujian.
            with ExitStack() as stack:
                with timed("COPY PostgreSQL"):
                    stack.enter_context(db.transaction())
                    with db.cursor() as destination:
                        insert_details(destination, run.batch_id, day, rows)
                load_memory = rss(process)
                batch_stage(db, run, run_id, "TRANSACTION")
                metrics = batch_metrics(len(rows), timings, extract_memory, load_memory)
                with timed("UPDATE batch_runs SUCCESS"):
                    mark_success(db, run_id, metrics)
                with timed("SAVEPOINT" if nested else "COMMIT",
                           result="selesai" if nested else "berhasil"):
                    closing = True
                    stack.close()
        except BaseException as error:
            # Koneksi putus saat COMMIT tidak membuktikan bahwa PostgreSQL membatalkan batch.
            rejected = isinstance(error, (IntegrityError, SerializationFailure, DeadlockDetected))
            if (db.closed or db.info.transaction_status != initial_state
                    or (closing and not rejected)):
                run.batch_outcome_unknown = True
                logger.error("%s | Hasil transaksi belum terkonfirmasi, status batch tidak diubah", batch)
                raise
            try:
                metrics = batch_metrics(0, timings, extract_memory, load_memory)
                metrics = complete_metrics(metrics, process, start, timings)
                with timed("batch_runs FAILED"):
                    mark_failed(db, run_id, metrics, safe_error(error), run.stage)
            except Exception as recording_error:
                error.add_note(f"Gagal memperbarui batch ({safe_error(recording_error)})")
            raise

        # COPY dan SUCCESS sudah selesai. Jangan masuk lagi ke jalur FAILED.
        try:
            metrics = complete_metrics(metrics, process, start, timings)
            save_final_metrics(db, run_id, metrics)
        except Exception as error:
            logger.warning("%s | Metrik akhir tidak lengkap (%s), status tetap SUCCESS",
                           batch, safe_error(error))
            if db.closed or db.info.transaction_status != initial_state:
                raise

        loaded = offset + metrics.row_count
        percent = f"{loaded * 100 / row_count:.2f}".replace(".", ",")
        memory = f"{metrics.memory_mb:.2f} MiB" if metrics.memory_mb is not None else "N/A"
        duration = seconds(metrics.duration_seconds) if metrics.duration_seconds is not None else "N/A"
        logger.info("%s | %s baris | %s/%s baris | %s%% | RAM %s | %s",
                    batch, number(metrics.row_count), number(loaded), number(row_count),
                    percent, memory, duration)
        yield metrics


@contextmanager
def transfer_session(db):
    """Ambil lock sebelum membuka MySQL. Pemanggil menentukan kapan pemeriksaan uji selesai."""
    with advisory_lock(db):
        yield partial(_transfer, db)


def transfer(source, db, day, on_batch=None, *, batch_size=DEFAULT_BATCH_SIZE, batch_id=None):
    """Lindungi juga pemanggil yang sudah memiliki cursor sumber."""
    with transfer_session(db) as run:
        return run(source, day, on_batch, batch_size=batch_size, batch_id=batch_id)


def _transfer(db, source, day, on_batch=None, *, batch_size=DEFAULT_BATCH_SIZE, batch_id=None):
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
        with monitor_run(db, day=day, batch_size=batch_size, batch_id=batch_id) as run:
            with timed("MySQL | COUNT dan SUM"):
                row_count, total = read_aggregates(source)
            run.save_source(db, row_count, total, batch_size)
            run.set_stage(db, "PREPARE_STAGING")
            with timed("Penyiapan staging"), db.transaction():
                create_staging(db, day)
            for metrics in load_batches(source, db, run, day, row_count, batch_size, totals=totals):
                if on_batch is not None:
                    on_batch(metrics)
            matches = finalize(db, run, day, timed)
            return run.batch_id, matches
    finally:
        logger.info("Durasi total transfer | %s", seconds(perf_counter() - start))
        summarize(logger, totals)


def _publish(db, run, day, timed):
    """Tahap internal dicatat di Python agar lokasi kegagalan bertahan sesudah rollback."""
    run.stage = "VALIDATE_BATCHES"
    with timed("Validasi batch_runs"):
        batches = validate_batches(db, run, day)
    run.error = batches.error
    if not run.error:
        run.stage = "VALIDATION"
        with timed("Validasi agregat staging"):
            run.totals = validate_staging(db, run.batch_id, day)
            run.error = run.totals.mismatch(batches)
    if run.error:
        run.validation = "FAILED"
        logger.warning("%s, partisi tidak dipasang", run.error)
    else:
        run.validation = "SUCCESS"
        run.stage = "ATTACH_PARTITION"
        with timed("Pemasangan partisi"):
            attach_partition(db, day)
        run.stage = "RENAME_PARTITION"
        with timed("Perubahan nama partisi"):
            rename_partition(db, day)
        run.partition = "SUCCESS"
        run.stage = "FINALIZE_MONITORING"
    with timed("Pembaruan akhir monitoring"):
        run.finish(db)


def finalize(db, run, day, timed):
    """Publikasikan partisi dan status akhir bersama dalam satu COMMIT atau SAVEPOINT."""
    initial = db.info.transaction_status
    nested = initial == TransactionStatus.INTRANS
    closing = False
    try:
        with ExitStack() as stack:
            stack.enter_context(db.transaction())
            _publish(db, run, day, timed)
            with timed("SAVEPOINT finalisasi" if nested else "COMMIT finalisasi"):
                closing = True
                stack.close()
                run.finalized = True
    except BaseException as error:
        rejected = isinstance(error, (IntegrityError, SerializationFailure, DeadlockDetected))
        if db.closed or db.info.transaction_status != initial or (closing and not rejected):
            run.final_outcome_unknown = True
            logger.error("Hasil transaksi finalisasi belum terkonfirmasi, status tidak ditulis ulang")
        raise

    try:
        run.update_duration(db)
    except Exception as error:
        logger.warning("Durasi finalisasi tidak diperbarui (%s), status tetap tersimpan", safe_error(error))
    return run.validation == "SUCCESS"
