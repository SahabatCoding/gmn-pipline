"""Jalankan transfer satu snapshot trans_gadai dari MySQL ke PostgreSQL."""

import argparse
from contextlib import contextmanager
from datetime import date

import mysql.connector
import psycopg

from etl.core.advisory_lock import TransferBusy
from etl.core.config import database_config, get_batch_size, load_settings, retry_config
from etl.core.connections import connect_datamart, connect_mysql
from etl.core.logger import configure_logging
from etl.core.reconnect import managed_session
from etl.extract.snapshot import open_snapshot
from etl.recovery.retry import execute
from etl.recovery.startup import AlreadyComplete


def main():
    """Gunakan --as-of-date sebagai tanggal potret untuk seluruh baris.

    Tanggal ini menentukan partisi tujuan. Kueri MySQL tetap membaca seluruh
    tabel, termasuk transaksi dengan tanggal jatuh tempo yang berbeda.
    """
    configure_logging()
    parser = argparse.ArgumentParser(description="Muat dan validasi partisi trans_gadai")
    parser.add_argument("--as-of-date", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    day = parser.parse_args().as_of_date
    settings = load_settings()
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
            batch_id, matches = execute(db, day, batch_size, config, snapshot)
    except AlreadyComplete as result:
        print(result)
        return 0
    except TransferBusy:
        return 2
    except (ValueError, RuntimeError) as error:
        print(f"Transfer gagal: {error}")
        return 1
    except (mysql.connector.Error, psycopg.Error) as error:
        print(f"Transfer gagal: {type(error).__name__}")
        return 1

    if not matches:
        print(f"Batch {batch_id}: validasi gagal. Periksa batch, staging, dan monitoring.")
        return 1
    print(f"Batch {batch_id}: partisi {day} berhasil dipasang.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
