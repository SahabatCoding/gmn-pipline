"""Jalankan transfer satu snapshot trans_gadai dari MySQL ke PostgreSQL."""

import argparse
import logging
from contextlib import contextmanager
from datetime import date

import mysql.connector
import psycopg

from etl.core.advisory_lock import TransferBusy
from etl.core.config import ConfigError, database_config, get_batch_size, load_settings, retry_config
from etl.core.connections import connect_datamart, connect_mysql
from etl.core.logger import configure_logging
from etl.core.reconnect import UnsafeResume, managed_session
from etl.monitoring.transfer_runs import safe_error
from etl.notifications.dispatcher import dispatch
from etl.extract.snapshot import open_snapshot
from etl.recovery.retry import execute
from etl.recovery.startup import AlreadyComplete, StartupBlocked

logger = logging.getLogger("etl.cli")


def main():
    """Gunakan --as-of-date sebagai tanggal potret untuk seluruh baris.

    Tanggal ini menentukan partisi tujuan. Kueri MySQL tetap membaca seluruh
    tabel, termasuk transaksi dengan tanggal jatuh tempo yang berbeda.
    """
    parser = argparse.ArgumentParser(description="Muat dan validasi partisi trans_gadai")
    parser.add_argument("--as-of-date", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    day = parser.parse_args().as_of_date
    settings = load_settings()
    with configure_logging(settings, day) as state:
        logger.info("Eksekusi dimulai")
        code, outcome, reason = _run(settings, state, day)
        level = logging.CRITICAL if code == 1 else logging.INFO
        logger.log(level, "Hasil akhir %s | kode %s | %s", outcome, code, reason, extra={"summary": True})
        # Sesi ETL dan lock sudah ditutup. Alarm tidak boleh mengubah kode keluar.
        dispatch(settings, state, outcome, reason)
        return code


def _run(settings, state, day):
    try:
        batch_size = get_batch_size(settings)
        config = retry_config(settings)

        @contextmanager
        def snapshot():
            with connect_mysql(database_config(settings, "MYSQL")) as mysql_db:
                source = open_snapshot(mysql_db)
                # Ping saat hasil SELECT masih dibaca dapat mengganggu cursor tanpa buffer.
                source_id = mysql_db.connection_id
                db.snapshot_alive = lambda: (
                    source_id is not None and mysql_db.connection_id == source_id
                    and mysql_db.in_transaction
                )
                yield source

        with managed_session(settings, connect_datamart) as db:
            state.stage = "STARTUP_RECOVERY"
            batch_id, matches = execute(db, day, batch_size, config, snapshot)
    except AlreadyComplete as result:
        return 0, "COMPLETE", str(result)
    except TransferBusy:
        return 2, "BUSY", "Lock sedang digunakan"
    except Exception as error:
        reason = safe_error(error)
        if isinstance(error, (ConfigError, StartupBlocked, UnsafeResume)):
            reason = str(error)
        if not state.event:
            if isinstance(error, StartupBlocked):
                state.event = "STARTUP_BLOCKED"
            elif isinstance(error, UnsafeResume):
                state.event = "OUTCOME_UNKNOWN"
            elif getattr(error, "errno", None) in (1044, 1045) or getattr(error, "sqlstate", "") in (
                "28000", "28P01", "42501"
            ):
                state.event = "AUTH_FAILED"
            elif isinstance(error, (mysql.connector.Error, psycopg.OperationalError)):
                state.event = "DATABASE_UNAVAILABLE"
        return 1, "FAILED", reason

    if not matches:
        state.event = "VALIDATION_FAILED"
        return 1, "FAILED", "Validasi gagal. Periksa batch, staging, dan monitoring."
    return 0, "SUCCESS", f"Batch {batch_id} partisi {day} berhasil dipasang."


if __name__ == "__main__":
    raise SystemExit(main())
