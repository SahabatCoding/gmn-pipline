"""Transfer outstanding ke staging dengan opsi publikasi partisi harian."""

import logging
from contextlib import closing
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

import psutil

from etl.extract.outstanding_gadai import Batch, Result, extract, position_day
from etl.load.outstanding_gadai import copy_batch, create_staging
from etl.pipelines.outstanding_finalization import Publication, finalize
from etl.validation.outstanding_gadai import Destination, validate_staging

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoadBatch:
    source: Batch
    copy_seconds: float
    commit_seconds: float
    rss_mb: float


@dataclass(frozen=True)
class TransferResult:
    source: Result
    destination: Destination | None
    batches: int
    fetch_seconds: float
    copy_seconds: float
    commit_seconds: float
    elapsed: float
    peak_rss_mb: float
    publication: Publication | None = None

    @property
    def rows_per_second(self):
        return self.source.source_count / self.elapsed if self.elapsed else 0.0


def transfer(connect_mysql, connect_postgres, batch_id, *, batch_size, as_of_date=None,
             zone=None, on_batch=None, publish=False):
    """Kedua factory harus menyediakan sesi baru milik transfer. on_batch menerima metrik saja."""
    if not isinstance(batch_id, UUID):
        raise ValueError("batch_id harus berupa UUID")
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("Ukuran batch harus bilangan bulat positif")
    day = position_day(as_of_date, zone)
    process = psutil.Process()
    started = perf_counter()
    batches = 0
    fetch_time = copy_time = commit_time = peak = 0.0
    stage = "persiapan staging"
    try:
        with closing(connect_postgres()) as db:
            create_staging(db, day)

            def consume(rows, info):
                nonlocal batches, fetch_time, copy_time, commit_time, peak, stage
                stage = f"load batch {info.number}"
                logger.info("Batch %d | COPY mulai", info.number)
                copied, committed = copy_batch(db, batch_id, day, rows)
                rss = process.memory_info().rss / 1024**2
                peak = max(peak, rss, info.rss_mb)
                batches += 1
                fetch_time += info.fetch_seconds
                copy_time += copied
                commit_time += committed
                logger.info("Batch %d tersimpan | %d baris, total %d | fetch %.4f s | COPY %.4f s "
                            "| COMMIT %.4f s | RSS extract %.2f MB, load %.2f MB",
                            info.number, info.count, info.cumulative, info.fetch_seconds,
                            copied, committed, info.rss_mb, rss)
                if on_batch:
                    on_batch(LoadBatch(info, copied, committed, rss))
                stage = "extract"

            stage = "extract"
            source = extract(connect_mysql, consume, batch_size=batch_size, as_of_date=day)
            publication = None
            if publish:
                stage = "finalisasi"
                publication = finalize(db, batch_id, source)
                dest = publication.destination
            else:
                stage = "validasi staging"
                dest = validate_staging(db, batch_id, source)
    except Exception as error:
        logger.error("Transfer outstanding dihentikan pada %s (%s) | total %.6f s",
                     stage, type(error).__name__, perf_counter() - started)
        raise

    result = TransferResult(source, dest, batches, fetch_time, copy_time, commit_time,
                            perf_counter() - started, max(peak, source.peak_rss_mb), publication)
    logger.info("%s | %d batch | fetch %.4f s | COPY %.4f s | COMMIT %.4f s "
                "| total %.4f s | %.1f baris/s | RSS maks %.2f MB",
                publication.status if publication else "Staging tervalidasi",
                batches, fetch_time, copy_time, commit_time, result.elapsed,
                result.rows_per_second, result.peak_rss_mb)
    return result
