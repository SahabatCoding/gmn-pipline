"""Ukur durasi dan penggunaan memori proses Python untuk satu batch."""

from dataclasses import dataclass
from time import perf_counter


@dataclass(frozen=True)
class BatchMetrics:
    """Hasil pengukuran satu batch. Kolom memory_mb memakai satuan MiB."""
    row_count: int
    memory_mb: float
    duration_seconds: float
    extract_duration_seconds: float | None = None
    load_duration_seconds: float | None = None
    transaction_duration_seconds: float | None = None
    extract_memory_mb: float | None = None
    load_memory_mb: float | None = None


def rss(process):
    """Baca RSS sesaat dalam MiB."""
    return process.memory_info().rss / (1024 ** 2)


def measure(process, start, row_count, timings, extract_memory, load_memory):
    extract = None
    if "SELECT detail" in timings or "Extract MySQL" in timings:
        extract = timings.get("SELECT detail", 0) + timings.get("Extract MySQL", 0)
    duration = perf_counter() - start
    return BatchMetrics(
        row_count, rss(process), duration, extract,
        timings.get("COPY PostgreSQL"), timings.get("COMMIT", timings.get("SAVEPOINT")),
        extract_memory, load_memory,
    )
