from dataclasses import dataclass
from time import perf_counter

import psutil

from etl.monitoring.destination import insert_monitoring
from etl.monitoring.source import read_aggregates
from etl.staging.destination import (
    attach_partition,
    create_staging,
    insert_details,
    validate_staging,
)


@dataclass(frozen=True)
class BatchMetrics:
    row_count: int
    extract_mib: float
    load_mib: float
    duration_seconds: float


def load_batches(source, db, batch_id, day):
    process = psutil.Process()
    source.execute(
        """
        SELECT idGadai, noSbg, nilaiPinjaman, biayaAdmin, tglJatuhTempo
        FROM trans_gadai
        """
    )
    with db.cursor() as destination:
        while True:
            start = perf_counter()
            rows = source.fetchmany(20)
            if not rows:
                return
            extract_mib = process.memory_info().rss / (1024 ** 2)
            insert_details(destination, batch_id, day, rows)
            load_mib = process.memory_info().rss / (1024 ** 2)
            duration = perf_counter() - start
            yield BatchMetrics(len(rows), extract_mib, load_mib, duration)


def transfer(source, db, day, on_batch=None):
    count, total = read_aggregates(source)
    with db.transaction():
        _, batch_id = insert_monitoring(db, count, total)
        create_staging(db, day)
        for metrics in load_batches(source, db, batch_id, day):
            if on_batch is not None:
                on_batch(metrics)
        matches = validate_staging(db, batch_id)
        if matches:
            attach_partition(db, day)
        # A mismatch is a completed validation. Keep the staging table for inspection.
    return batch_id, matches
