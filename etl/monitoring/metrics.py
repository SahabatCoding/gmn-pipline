"""Ukur durasi dan penggunaan memori proses Python untuk satu batch."""

from dataclasses import dataclass
from time import perf_counter


@dataclass(frozen=True)
class BatchMetrics:
    """Hasil pengukuran satu batch. Kolom memory_mb memakai satuan MiB."""
    row_count: int
    memory_mb: float
    duration_seconds: float


def measure(process, start, row_count):
    """Hitung waktu sejak start dan baca RAM fisik proses (RSS) pada saat pengukuran."""
    duration = perf_counter() - start
    # Angka ini bisa lebih rendah dari puncak penggunaan RAM selama COPY.
    memory = process.memory_info().rss / (1024 ** 2)
    return BatchMetrics(row_count, memory, duration)
