from dataclasses import dataclass
from time import perf_counter

import psutil

from etl.monitoring.destination import insert_monitoring
from etl.monitoring.source import read_aggregates
from etl.staging.batch_runs import finish_batch, mark_loaded, start_batch
from etl.staging.destination import (
    attach_partition,
    create_staging,
    insert_details,
    validate_staging,
)


@dataclass(frozen=True)
class BatchMetrics:
    row_count: int
    memory_mb: float
    duration_seconds: float


def measure(process, start, row_count):
    duration = perf_counter() - start
    memory = process.memory_info().rss / (1024 ** 2)
    return BatchMetrics(row_count, memory, duration)


def load_batches(source, db, monitoring_id, batch_id, day, row_count):
    process = psutil.Process()
    for offset in range(0, row_count, 20):
        run_id = start_batch(db, monitoring_id, offset // 20 + 1)
        start = perf_counter()
        try:
            if offset == 0:
                source.execute(
                    """
                    SELECT idGadai, noSbg, nilaiPinjaman, biayaAdmin, tglJatuhTempo
                    FROM trans_gadai
                    """
                )
            rows = source.fetchmany(20)
            if len(rows) != min(20, row_count - offset):
                raise RuntimeError("Jumlah baris yang dibaca berbeda dari snapshot MySQL.")
            with db.transaction(), db.cursor() as destination:
                insert_details(destination, batch_id, day, rows)
        except Exception as error:
            metrics = measure(process, start, 0)
            finish_batch(db, run_id, metrics, f"{type(error).__name__}: {error}")
            raise

        metrics = measure(process, start, len(rows))
        mark_loaded(db, run_id, metrics, batch_id, day, rows)
        yield metrics


def transfer(source, db, day, on_batch=None):
    count, total, row_count = read_aggregates(source)
    with db.transaction():
        monitoring_id, batch_id = insert_monitoring(db, count, total)
        create_staging(db, day)
    for metrics in load_batches(source, db, monitoring_id, batch_id, day, row_count):
        if on_batch is not None:
            on_batch(metrics)
    with db.transaction():
        matches = validate_staging(db, batch_id)
        if matches:
            attach_partition(db, day)
        # A mismatch is a completed validation. Keep the staging table for inspection.
    return batch_id, matches
