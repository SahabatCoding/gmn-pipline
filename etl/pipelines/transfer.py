"""Koordinasikan pembacaan snapshot, pemuatan per batch, validasi, dan pemasangan partisi."""

import logging
from contextlib import ExitStack, contextmanager
from functools import partial
from time import perf_counter

import psutil
from psycopg.pq import TransactionStatus

from etl.core.advisory_lock import advisory_lock
from etl.core.config import DEFAULT_BATCH_SIZE
from etl.extract.aggregates import read_aggregates
from etl.extract.reader import read_batch, select_details
from etl.load.copy import insert_details
from etl.load.partition import attach_partition
from etl.load.staging import create_staging
from etl.monitoring.batch_runs import batch_stage, finish_batch, mark_loaded, start_batch
from etl.monitoring.metrics import measure, rss
from etl.monitoring.progress import number, seconds, stage, summarize
from etl.monitoring.transfer_runs import monitor_run, safe_error
from etl.validation.aggregates import validate_staging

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
            nested = db.info.transaction_status == TransactionStatus.INTRANS
            # Ukur waktu COPY terpisah dari COMMIT atau pelepasan savepoint saat pengujian.
            with ExitStack() as stack:
                with timed("COPY PostgreSQL"):
                    stack.enter_context(db.transaction())
                    with db.cursor() as destination:
                        insert_details(destination, run.batch_id, day, rows)
                load_memory = rss(process)
                batch_stage(db, run, run_id, "TRANSACTION")
                with timed("SAVEPOINT" if nested else "COMMIT",
                           result="selesai" if nested else "berhasil"):
                    stack.close()
            metrics = measure(process, start, len(rows), timings, extract_memory, load_memory)
            with timed("batch_runs SUCCESS"):
                mark_loaded(db, run_id, metrics, run.batch_id, day, rows)
        except BaseException as error:
            # Kegagalan menghentikan transfer. Batch yang sudah di-commit tetap ada di staging.
            metrics = measure(process, start, 0, timings, extract_memory, load_memory)
            if not db.closed:
                try:
                    with timed("batch_runs FAILED"):
                        finish_batch(db, run_id, metrics, safe_error(error), run.stage)
                except Exception as recording_error:
                    error.add_note(f"Gagal memperbarui batch ({safe_error(recording_error)})")
            raise

        loaded = offset + metrics.row_count
        percent = f"{loaded * 100 / row_count:.2f}".replace(".", ",")
        logger.info("%s | %s baris | %s/%s baris | %s%% | RAM %.2f MiB | %s",
                    batch, number(metrics.row_count), number(loaded), number(row_count),
                    percent, metrics.memory_mb, seconds(metrics.duration_seconds))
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


def finalize(db, run, day, timed):
    """Pertahankan hasil validasi bila pemasangan gagal di dalam savepoint."""
    run.set_stage(db, "VALIDATION")
    failure = None
    with db.transaction():
        with timed("Validasi agregat staging"):
            matches = validate_staging(db, run.batch_id)
        if not matches:
            run.validation = "FAILED"
            run.error = "COUNT atau SUM staging berbeda dari sumber"
            logger.warning("Validasi berbeda, partisi tidak dipasang")
            return False
        run.validation = "SUCCESS"
        logger.info("Validasi cocok")
        run.set_stage(db, "ATTACH_PARTITION")
        try:
            with timed("Pemasangan partisi"), db.transaction():
                attach_partition(db, day)
        except Exception as error:
            failure = error
    if failure is not None:
        raise failure
    run.partition = "SUCCESS"
    return True
