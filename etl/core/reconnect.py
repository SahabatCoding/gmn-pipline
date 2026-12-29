"""Buka sesi transfer pengganti tanpa memutar ulang operasi SQL secara otomatis."""

import logging
from contextlib import ExitStack, contextmanager
from time import sleep

import psycopg
from psycopg.pq import TransactionStatus

from etl.core.advisory_lock import advisory_lock
from etl.core.logger import update
from etl.core.config import reconnect_config

logger = logging.getLogger(__name__)


class UnsafeResume(RuntimeError):
    """Bukti transaksi tidak cukup untuk melanjutkan transfer."""


def transient(error, db=None):
    """Klasifikasikan hanya kesalahan koneksi PostgreSQL, bukan error SQL biasa."""
    if not isinstance(error, psycopg.Error):
        return False
    if error.sqlstate:
        return error.sqlstate in {"08000", "08001", "08003", "08006", "08007",
                                  "57P01", "57P02", "57P03"}
    if not isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError)):
        return False
    # libpq bisa mengembalikan kegagalan saat membuka koneksi tanpa SQLSTATE.
    message = str(error).lower()
    if any(word in message for word in (
        "database system is starting up", "database system is shutting down",
        "database system is in recovery mode",
    )):
        return True
    if any(token in message for token in ("authentication", "password", "pg_hba",
                                         "does not exist", "permission denied", "fatal:")):
        return False
    if db is not None and (db.closed or db.broken):
        return True
    return any(token in message for token in (
        "connection timeout", "timeout expired", "timed out", "connection refused", "connection reset", "connection lost",
        "connection closed", "server closed", "network is unreachable", "no route to host",
        "10060", "10061", "10054",
    ))


class TransferSession:
    """Pemilik koneksi dan lock. Cursor serta transaksi selalu dibuat pada sesi aktif."""

    def __init__(self, factory, database, config):
        self.factory = factory
        self.database = database
        self.config = config
        self.resources = ExitStack()
        self.connection = None
        self.attempts = 0
        self.snapshot_alive = None

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def _open(self, verify=None):
        with ExitStack() as resources:
            db = resources.enter_context(self.factory())
            if db.info.transaction_status != TransactionStatus.IDLE:
                raise UnsafeResume("Koneksi transfer harus bebas dari transaksi luar.")
            with db.transaction():
                if db.execute("SELECT 1, current_database()").fetchone() != (1, self.database):
                    raise UnsafeResume("Pemeriksaan database tujuan gagal.")
            logger.info("Pemeriksaan PostgreSQL berhasil")
            resources.enter_context(advisory_lock(db))
            if verify is not None:
                with db.transaction():
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    result = verify(db)
            self.connection = db
            self.resources = resources.pop_all()
            return result if verify is not None else None

    def recover(self, step, verify):
        """Buang sesi lama. Hanya hasil verifikasi setelah memperoleh lock yang boleh dipakai."""
        logger.warning("Koneksi PostgreSQL terputus | %s", step)
        if self.connection is not None and not self.connection.closed:
            self.connection.close()
        self.resources.close()
        for attempt in range(1, self.config.attempts + 1):
            if attempt > 1:
                sleep(self.config.interval)
            self.attempts += 1
            logger.info("Reconnect PostgreSQL %s/%s | %s", attempt, self.config.attempts, step)
            try:
                result = self._open(verify)
            except psycopg.Error as error:
                if not transient(error) or attempt == self.config.attempts:
                    logger.error("Reconnect dihentikan | %s (%s)", step, type(error).__name__)
                    raise
                logger.warning("Percobaan reconnect gagal (%s)", type(error).__name__)
            except RuntimeError:
                logger.error("Verifikasi gagal, transfer dihentikan | %s", step)
                raise
            else:
                update(recovered=True)
                logger.info("Reconnect dan pemeriksaan berhasil | %s", step)
                return result

    def require_snapshot(self):
        if self.snapshot_alive is not None and not self.snapshot_alive():
            logger.error("Transfer dihentikan karena snapshot MySQL hilang")
            raise UnsafeResume("Snapshot MySQL tidak lagi tersedia.")


def disconnected(db, error):
    return isinstance(db, TransferSession) and transient(error, db.connection)


@contextmanager
def managed_session(settings, connect):
    """Koneksi milik CLI. Jangan mengganti transaksi luar yang dipinjam dari pemanggil."""
    session = TransferSession(lambda: connect(settings), settings.get("POSTGRES_DATABASE"),
                              reconnect_config(settings))
    try:
        try:
            session._open()
        except psycopg.Error as error:
            if not transient(error):
                raise
            session.recover("koneksi awal", None)
        yield session
    finally:
        session.resources.close()
