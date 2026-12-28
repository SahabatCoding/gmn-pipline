"""Jalankan transfer satu snapshot trans_gadai dari MySQL ke PostgreSQL."""

import argparse
from datetime import date

import mysql.connector
import psycopg

from etl.core.config import database_config, get_batch_size, load_settings
from etl.core.connections import connect_datamart, connect_mysql
from etl.core.logger import configure_logging
from etl.extract.snapshot import open_snapshot
from etl.pipelines.transfer import transfer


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
        with connect_mysql(database_config(settings, "MYSQL")) as mysql:
            source = open_snapshot(mysql)
            with connect_datamart(settings) as db:
                batch_id, matches = transfer(source, db, day, batch_size=batch_size)
    except (ValueError, RuntimeError) as error:
        print(f"Transfer gagal: {error}")
        return 1
    except (mysql.connector.Error, psycopg.Error) as error:
        print(f"Transfer gagal: {type(error).__name__}")
        return 1

    if not matches:
        print(f"Batch {batch_id}: agregat berbeda. Periksa staging dan monitoring.")
        return 1
    print(f"Batch {batch_id}: partisi {day} berhasil dipasang.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
