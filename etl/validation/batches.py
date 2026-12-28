"""Periksa seluruh batch milik satu transfer sebelum publikasi."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class BatchCheck:
    source_count: int
    source_sum: Decimal | None
    error: str | None


def validate_batches(db, run, day):
    """Kunci induk dan baris batch selama finalisasi, termasuk ketika sumber kosong."""
    row = db.execute(
        """SELECT source_count, source_sum, total_batches, batch_size
           FROM etl_monitoring.monitoring
           WHERE id = %s AND batch_id = %s AND as_of_date = %s
             AND run_type = 'TRANSFER' AND status = 'RUNNING'
           FOR UPDATE""", (run.id, run.batch_id, day),
    ).fetchone()
    if row is None:
        raise RuntimeError("Finalisasi membutuhkan tepat satu transfer aktif.")
    count, total, expected, size = row
    actual, success, loaded, invalid = db.execute(
        """WITH batches AS (
               SELECT batch_number, status, row_count
               FROM etl_monitoring.batch_runs WHERE monitoring_id = %s FOR SHARE
           )
           SELECT COUNT(*), COUNT(*) FILTER (WHERE status = 'SUCCESS'),
                  COALESCE(SUM(row_count) FILTER (WHERE status = 'SUCCESS'), 0),
                  COUNT(*) FILTER (WHERE batch_number > %s OR row_count <> LEAST(
                      %s, %s - (batch_number::bigint - 1) * %s))
           FROM batches""", (run.id, expected, size, count, size),
    ).fetchone()
    # Nomor batch sudah positif dan unik per monitoring_id menurut skema.
    error = None
    if expected != (count + size - 1) // size or actual != expected:
        error = f"Jumlah batch tidak sesuai (aktual {actual}, rencana {expected})"
    elif success != expected:
        error = f"Hanya {success} dari {expected} batch berstatus SUCCESS"
    elif invalid or loaded != count:
        error = "Nomor atau jumlah baris batch tidak sesuai dengan sumber"
    return BatchCheck(count, total, error)
