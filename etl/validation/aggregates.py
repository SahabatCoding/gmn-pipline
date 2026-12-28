"""Periksa seluruh staging dalam satu pemindaian tanpa menyaring baris yang salah."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class StagingTotals:
    count: int
    total: Decimal | None
    wrong_uuid: int
    wrong_date: int

    def mismatch(self, batches):
        if self.wrong_uuid or self.wrong_date:
            return f"Staging tidak sesuai (UUID salah {self.wrong_uuid}, tanggal salah {self.wrong_date})"
        if self.count != batches.source_count or self.total != batches.source_sum:
            return "COUNT atau SUM staging berbeda dari sumber"
        return None


def validate_staging(db, batch_id, day):
    """Tahan penulisan dari sesi lain sampai transaksi finalisasi selesai."""
    db.execute("LOCK TABLE bronze_promas.staging_trans_gadai IN SHARE ROW EXCLUSIVE MODE")
    row = db.execute(
        """SELECT COUNT(*), SUM("nilaiPinjaman")::numeric,
                  COUNT(*) FILTER (WHERE batch_id IS DISTINCT FROM %s),
                  COUNT(*) FILTER (WHERE as_of_date IS DISTINCT FROM %s)
           FROM bronze_promas.staging_trans_gadai""", (batch_id, day),
    ).fetchone()
    return StagingTotals(*row)
