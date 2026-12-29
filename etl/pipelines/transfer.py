"""Koordinasikan pembacaan snapshot, pemuatan per batch, validasi, dan pemasangan partisi."""

import logging
from contextlib import ExitStack, contextmanager, nullcontext
from functools import partial
from time import perf_counter

import psutil
from psycopg import IntegrityError
from psycopg.errors import DeadlockDetected, SerializationFailure
from psycopg.pq import TransactionStatus

from etl.core.advisory_lock import advisory_lock
from etl.core.logger import current, update
from etl.core.config import DEFAULT_BATCH_SIZE
from etl.core.reconnect import TransferSession, UnsafeResume, disconnected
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
from etl.monitoring.resume import inspect_run, staging_oid, verify_batch, verify_final
from etl.monitoring.transfer_runs import monitor_run, safe_error
from etl.recovery.startup import check_startup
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
        update(batch=f"{index}/{batch_count}", stage="EXTRACT")
        batch = f"Batch {index}/{batch_count}"
        timings = {}
        extract_memory = load_memory = None
        timed = partial(stage, logger, batch=batch, totals=totals, timings=timings)
        with timed("batch_runs RUNNING"):
            try:
                run.set_stage(db, "EXTRACT")
                run_id = start_batch(db, run.id, index)
            except Exception as error:
                if not disconnected(db, error):
                    raise
                run_id, _ = run.recover(db, batch + " INSERT", lambda conn:
                                        verify_batch(conn, run, day, index))
                logger.info("%s | Catatan RUNNING ditemukan, lanjut extract", batch)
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

            def check(conn, *, committed=False):
                return verify_batch(conn, run, day, index, run_id, rows, committed=committed)

            for attempt in range(2):
                closing = False
                metrics = None
                try:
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
                    break
                except Exception as error:
                    if not disconnected(db, error):
                        raise
                    run.batch_outcome_unknown = True
                    _, status = run.recover(db, batch + " " + run.stage, check)
                    if status == "SUCCESS" and closing and metrics is not None:
                        run.batch_outcome_unknown = False
                        logger.info("%s | SUCCESS terkonfirmasi, lewati COPY", batch)
                        break
                    if status != "RUNNING" or attempt:
                        raise UnsafeResume("Pengiriman ulang batch dihentikan.") from None
                    run.batch_outcome_unknown = False
                    logger.info("%s | RUNNING tanpa baris aktif, kirim ulang dari RAM", batch)
        except BaseException as error:
            if run.batch_outcome_unknown is True or run.recovery_pending is True:
                raise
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
            if disconnected(db, error):
                run.recover(db, batch + " metrik", partial(check, committed=True))
                logger.info("%s | SUCCESS terkonfirmasi, lanjut tanpa mengulang COPY", batch)
            elif db.closed or db.info.transaction_status != initial_state:
                raise

        loaded = offset + metrics.row_count
        update(loaded=loaded)
        percent = f"{loaded * 100 / row_count:.2f}".replace(".", ",")
        memory = f"{metrics.memory_mb:.2f} MiB" if metrics.memory_mb is not None else "N/A"
        duration = seconds(metrics.duration_seconds) if metrics.duration_seconds is not None else "N/A"
        logger.info("%s | %s baris | %s/%s baris | %s%% | RAM %s | %s",
                    batch, number(metrics.row_count), number(loaded), number(row_count),
                    percent, memory, duration)
        yield metrics


@contextmanager
def transfer_session(db, startup_day=None):
    """Ambil lock sebelum membuka MySQL. Pemanggil menentukan kapan pemeriksaan uji selesai."""
    with nullcontext() if isinstance(db, TransferSession) else advisory_lock(db):
        if startup_day is not None:
            check_startup(db, startup_day)
        checked = startup_day

        def run(source, day, *args, **kwargs):
            nonlocal checked
            if checked != day or checked is None:
                check_startup(db, day)
            checked = None
            return _transfer(db, source, day, *args, **kwargs)

        yield run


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
    with monitor_run(db, day=day, batch_size=batch_size, batch_id=batch_id) as run:
        return load_snapshot(source, db, day, run, batch_size, on_batch)


def load_snapshot(source, db, day, run, batch_size, on_batch=None):
    """Gunakan monitoring yang sudah dicatat sebelum koneksi sumber dibuka."""
    totals = {}
    timed = partial(stage, logger, totals=totals)
    logger.info("Transfer mulai")
    start = perf_counter()
    try:
        with timed("MySQL | COUNT dan SUM"):
            row_count, total = read_aggregates(source)
        update(count=row_count)
        run.source = (row_count, total, batch_size, (row_count + batch_size - 1) // batch_size)
        _prepare(db, run, day, timed)
        for metrics in load_batches(source, db, run, day, row_count, batch_size, totals=totals):
            if on_batch is not None:
                on_batch(metrics)
        matches = finalize(db, run, day, timed)
        return run.batch_id, matches
    finally:
        logger.info("Durasi total transfer | %s", seconds(perf_counter() - start))
        summarize(logger, totals)


def _prepare(db, run, day, timed):
    action = "SOURCE"
    for attempt in range(2):
        try:
            if action == "SOURCE":
                run.save_source(db, *run.source[:3])
            run.set_stage(db, "PREPARE_STAGING")
            with timed("Penyiapan staging"), db.transaction():
                create_staging(db, day)
                run.staging_oid = staging_oid(db)
                recorded = db.execute(
                    """UPDATE etl_monitoring.monitoring SET staging_oid=%s
                       WHERE id=%s AND batch_id=%s AND status='RUNNING' AND staging_oid IS NULL""",
                    (run.staging_oid, run.id, run.batch_id),
                )
                if recorded.rowcount != 1 or not run.staging_oid:
                    raise RuntimeError("Identitas staging gagal disimpan.")
            return
        except Exception as error:
            if not disconnected(db, error):
                raise
            action = run.recover(db, run.stage, lambda conn: inspect_run(conn, run, day, preparing=True))
            if action == "RUNNING":
                logger.info("Staging transfer terkonfirmasi, lanjut ke batch")
                return
            if attempt:
                run.recovery_pending = True
                raise UnsafeResume("Penyiapan staging tidak selesai.") from None


def _publish(db, run, day, timed):
    """Tahap internal dicatat di Python agar lokasi kegagalan bertahan sesudah rollback."""
    run.stage = "VALIDATE_BATCHES"
    update(stage=run.stage)
    with timed("Validasi batch_runs"):
        batches = validate_batches(db, run, day)
    run.error = batches.error
    if not run.error:
        run.stage = "VALIDATION"
        update(stage=run.stage)
        with timed("Validasi agregat staging"):
            run.totals = validate_staging(db, run.batch_id, day)
            if current() is not None and isinstance(batches.source_count, int):
                update(difference=batches.source_count - run.totals.count)
            run.error = run.totals.mismatch(batches)
    if run.error:
        run.validation = "FAILED"
        logger.warning("%s, partisi tidak dipasang", run.error)
    else:
        run.validation = "SUCCESS"
        run.stage = "ATTACH_PARTITION"
        update(stage=run.stage)
        with timed("Pemasangan partisi"):
            attach_partition(db, day)
        run.stage = "RENAME_PARTITION"
        update(stage=run.stage)
        with timed("Perubahan nama partisi"):
            rename_partition(db, day)
        run.partition = "SUCCESS"
        run.stage = "FINALIZE_MONITORING"
        update(stage=run.stage)
    with timed("Pembaruan akhir monitoring"):
        run.finish(db)


def finalize(db, run, day, timed):
    for attempt in range(2):
        try:
            return _finalize_once(db, run, day, timed)
        except Exception as error:
            if not disconnected(db, error):
                raise
            run.final_outcome_unknown = True
            status = run.recover(db, "finalisasi " + run.stage,
                                 lambda conn: verify_final(conn, run, day))
            if status == "SUCCESS":
                run.finalized = True
                run.final_outcome_unknown = False
                logger.info("Partisi dan monitoring SUCCESS terkonfirmasi, lewati publikasi")
                return True
            if attempt:
                raise UnsafeResume("Batas pengulangan finalisasi tercapai.") from None
            run.final_outcome_unknown = False
            run.error = run.totals = run.validation = run.partition = None
            logger.info("Finalisasi dibatalkan, ulangi validasi lengkap")


def _finalize_once(db, run, day, timed):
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
        if disconnected(db, error):
            raise
        logger.warning("Durasi finalisasi tidak diperbarui (%s), status tetap tersimpan", safe_error(error))
    return run.validation == "SUCCESS"
