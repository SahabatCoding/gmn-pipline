"""Rekonsiliasi seluruh staging outstanding, termasuk baris di luar transfer."""

import logging
from dataclasses import dataclass
from decimal import Decimal

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Destination:
    count: int
    total: Decimal | None
    invalid_rows: int


def validate_staging(db, batch_id, source):
    with db.transaction():
        db.execute("LOCK TABLE bronze_promas.staging_outstanding_gadai IN SHARE MODE")
        dest = Destination(*db.execute("""
            SELECT COUNT(*), SUM("pokokAwal"),
                   COUNT(*) FILTER (WHERE batch_id IS DISTINCT FROM %s
                                      OR as_of_date IS DISTINCT FROM %s)
            FROM bronze_promas.staging_outstanding_gadai
        """, (batch_id, source.day)).fetchone())
        difference = None
        if source.source_sum is not None and dest.total is not None:
            difference = source.source_sum - dest.total
        logger.info("Staging COUNT %d SUM %s | selisih COUNT %d SUM %s | metadata salah %d",
                    dest.count, dest.total, source.source_count - dest.count,
                    difference, dest.invalid_rows)
        if (dest.invalid_rows or dest.count != source.source_count
                or dest.total != source.source_sum):
            raise ValueError("COUNT, SUM atau metadata staging outstanding tidak sesuai")
        return dest
