"""Batasi akses ke staging trans_gadai untuk satu sesi PostgreSQL."""

import logging
from contextlib import contextmanager

from psycopg.pq import TransactionStatus

logger = logging.getLogger(__name__)

# Seluruh tanggal dan batch menggunakan tabel staging yang sama.
TRANS_GADAI_LOCK_ID = 1001


class TransferBusy(RuntimeError):
    """Sesi lain sedang menjalankan transfer trans_gadai."""


def _release(db):
    if db.closed:
        raise RuntimeError("Sesi PostgreSQL berakhir sebelum pelepasan lock dapat diverifikasi.")
    if db.info.transaction_status == TransactionStatus.INERROR:
        db.rollback()
    with db.transaction():
        released = db.execute(
            "SELECT pg_advisory_unlock(%s)", (TRANS_GADAI_LOCK_ID,)
        ).fetchone()[0]
    if not released:
        raise RuntimeError("Sesi PostgreSQL tidak memegang advisory lock trans_gadai.")
    logger.info("Advisory lock trans_gadai dilepas")


@contextmanager
def advisory_lock(db):
    """Ambil tanpa menunggu. Transaksi singkat mencegah SELECT membuka transaksi luar."""
    acquired = False
    failure = None
    try:
        with db.transaction():
            acquired = db.execute(
                "SELECT pg_try_advisory_lock(%s)", (TRANS_GADAI_LOCK_ID,)
            ).fetchone()[0]
        if not acquired:
            message = "Transfer trans_gadai sedang berjalan. Transfer kedua dibatalkan."
            logger.warning(message)
            raise TransferBusy(message)
        logger.info("Advisory lock trans_gadai diperoleh")
        yield
    except BaseException as error:
        failure = error
        raise
    finally:
        if acquired and not db.closed:
            try:
                _release(db)
            except Exception as error:
                logger.error("Pelepasan advisory lock trans_gadai gagal (%s)", type(error).__name__)
                if failure is None:
                    raise
                failure.add_note("Pelepasan advisory lock trans_gadai gagal.")
