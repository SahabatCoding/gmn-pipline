import logging
from contextlib import ExitStack
from functools import partial
from dataclasses import dataclass
from time import perf_counter

import psutil
from psycopg.pq import TransactionStatus

from etl.config import DEFAULT_BATCH_SIZE
from etl.monitoring.destination import insert_monitoring
from etl.monitoring.source import read_aggregates
from etl.staging.batch_runs import finish_batch, mark_loaded, start_batch
from etl.staging.destination import (
    attach_partition,
    create_staging,
    insert_details,
    validate_staging,
)
from etl.staging.progress import number, seconds, stage, summarize

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BatchMetrics:
    row_count: int
    memory_mb: float
    duration_seconds: float


def measure(process, start, row_count):
    duration = perf_counter() - start
    memory = process.memory_info().rss / (1024 ** 2)
    return BatchMetrics(row_count, memory, duration)


def load_batches(source, db, monitoring_id, batch_id, day, row_count,
                 batch_size=DEFAULT_BATCH_SIZE, *, totals=None):
    if not row_count:
        logger.info("0 baris, tidak ada batch")
        return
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
            if offset == 0:
                with timed("SELECT detail"):
                    source.execute(
                        """
                        SELECT idGadai, noSbg, nilaiPinjaman, biayaAdmin, tglJatuhTempo
                        FROM trans_gadai
                        """
                    )
            with timed("Extract MySQL"):
                rows = source.fetchmany(batch_size)
                if len(rows) != min(batch_size, row_count - offset):
                    raise RuntimeError("Jumlah baris yang dibaca berbeda dari snapshot MySQL.")
            nested = db.info.transaction_status == TransactionStatus.INTRANS
            # Close the transaction separately to measure only the release/commit.
            with ExitStack() as stack:
                with timed("COPY PostgreSQL"):
                    stack.enter_context(db.transaction())
                    with db.cursor() as destination:
                        insert_details(destination, batch_id, day, rows)
                with timed("SAVEPOINT" if nested else "COMMIT",
                           result="selesai" if nested else "berhasil"):
                    stack.close()
        except Exception as error:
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
    if batch_size < 1:
        raise ValueError("BATCH_SIZE harus berupa bilangan bulat positif")
    totals = {}
    timed = partial(stage, logger, totals=totals)
    logger.info("Transfer mulai")
    start = perf_counter()
    try:
        with timed("MySQL | COUNT dan SUM"):
            count, total, row_count = read_aggregates(source)
        with db.transaction():
            with timed("Pembuatan monitoring"):
                monitoring_id, batch_id = insert_monitoring(db, count, total)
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
                logger.warning("Validasi berbeda, partisi tidak dipasang")
        return batch_id, matches
    finally:
        logger.info("Durasi total transfer | %s", seconds(perf_counter() - start))
        summarize(logger, totals)
