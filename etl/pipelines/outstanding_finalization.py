"""Publikasi atomik setelah semua transaksi COPY selesai."""

import logging
from dataclasses import dataclass
from time import perf_counter

from etl.load import outstanding_partition as partition
from etl.load.outstanding_gadai import require_idle
from etl.validation.outstanding_gadai import Destination, validate_staging

logger = logging.getLogger(__name__)


class UnconfirmedPublication(RuntimeError):
    """Jangan ulangi publikasi tanpa mengetahui hasil transaksi sebelumnya."""


@dataclass(frozen=True)
class Publication:
    status: str
    destination: Destination | None
    name: str | None = None
    oid: int | None = None


def finalize(db, batch_id, source):
    require_idle(db)
    day = source.day
    if source.source_count == 0:
        logger.warning("EMPTY | sumber kosong %s UUID %s | staging dipertahankan", day, batch_id)
        return Publication("EMPTY", None)

    start = perf_counter()
    stage = "LOCK"

    def run(label, action, *args):
        nonlocal stage
        stage = label
        before = perf_counter()
        try:
            return action(*args)
        finally:
            logger.info("Finalisasi %s %.6f s", label, perf_counter() - before)

    def finish(label, action):
        previous = stage
        try:
            run(label, action)
            require_idle(db)
            if db.closed:
                raise RuntimeError("Koneksi tertutup")
        except BaseException as error:
            message = f"UNCONFIRMED | {label} setelah {previous} belum terkonfirmasi"
            logger.error("%s | %s UUID %s", message, day, batch_id)
            raise UnconfirmedPublication(message) from error

    try:
        try:
            run("LOCK", partition.lock_tables, db)
            oid = run("katalog", partition.inspect_staging, db, day, batch_id)
            logger.info("Staging OID %d | %s UUID %s", oid, day, batch_id)
            dest = run("validasi", validate_staging, db, batch_id, source)
            run("ATTACH", partition.attach, db, day)
            run("RENAME", partition.rename, db, day)
            run("verifikasi", partition.verify, db, day, oid)
        except BaseException:
            failed = stage
            finish("ROLLBACK", db.rollback)
            logger.error("FAILED | %s | ROLLBACK terkonfirmasi | %s UUID %s", failed, day, batch_id)
            raise
        finish("COMMIT", db.commit)
        name = partition.partition_name(day)
        logger.info("PUBLISHED | %s OID %d | COMMIT terkonfirmasi", name, oid)
        return Publication("PUBLISHED", dest, name, oid)
    finally:
        logger.info("Total finalisasi %.6f s", perf_counter() - start)
