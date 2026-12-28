"""Ukur durasi dan penggunaan memori proses Python untuk satu batch."""

from dataclasses import dataclass, replace
from time import perf_counter


@dataclass(frozen=True)
class BatchMetrics:
    """Hasil pengukuran satu batch. Kolom memory_mb memakai satuan MiB."""
    row_count: int
    memory_mb: float | None
    duration_seconds: float | None
    extract_duration_seconds: float | None = None
    load_duration_seconds: float | None = None
    transaction_duration_seconds: float | None = None
    extract_memory_mb: float | None = None
    load_memory_mb: float | None = None


def rss(process):
    """Baca RSS sesaat dalam MiB."""
    return process.memory_info().rss / (1024 ** 2)


def batch_metrics(row_count, timings, extract_memory, load_memory):
    """Metrik yang tersedia sebelum transaksi ditutup."""
    extract = None
    if "SELECT detail" in timings or "Extract MySQL" in timings:
        extract = timings.get("SELECT detail", 0) + timings.get("Extract MySQL", 0)
    return BatchMetrics(
        row_count, None, None, extract, timings.get("COPY PostgreSQL"),
        extract_memory_mb=extract_memory, load_memory_mb=load_memory,
    )


def complete_metrics(metrics, process, start, timings):
    """Lengkapi metrik hanya setelah COMMIT, pelepasan savepoint, atau kegagalan."""
    return replace(
        metrics, duration_seconds=perf_counter() - start, memory_mb=rss(process),
        transaction_duration_seconds=timings.get("COMMIT", timings.get("SAVEPOINT")),
    )
