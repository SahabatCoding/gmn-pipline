"""Siapkan satu potret data MySQL untuk pembacaan agregat dan detail."""

import logging

from etl.monitoring.progress import stage

logger = logging.getLogger(__name__)


def open_snapshot(mysql):
    """Kembalikan cursor yang membaca hasil secara bertahap.

    Gunakan cursor ini hingga seluruh batch selesai agar agregat dan detail
    berasal dari snapshot yang sama meskipun data sumber berubah.
    """
    with stage(logger, "Pembukaan snapshot MySQL"):
        mysql.start_transaction(consistent_snapshot=True, isolation_level="REPEATABLE READ")
    return mysql.cursor(buffered=False)
