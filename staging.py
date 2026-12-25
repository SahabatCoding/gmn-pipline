import argparse
from datetime import date

import mysql.connector
import psycopg

from etl.config import database_config, load_settings
from etl.connections import connect_mysql
from etl.monitoring.destination import connect_datamart
from etl.staging.service import transfer


def print_metrics(metrics):
    print(
        f"{metrics.row_count} baris | RAM extract {metrics.extract_mib:.2f} MiB | "
        f"RAM load {metrics.load_mib:.2f} MiB | {metrics.duration_seconds:.6f} detik"
    )


def main():
    parser = argparse.ArgumentParser(description="Muat dan validasi partisi trans_gadai")
    parser.add_argument("--as-of-date", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    day = parser.parse_args().as_of_date
    settings = load_settings()
    try:
        with connect_mysql(database_config(settings, "MYSQL")) as mysql:
            mysql.start_transaction(consistent_snapshot=True, isolation_level="REPEATABLE READ")
            source = mysql.cursor(buffered=False)
            with connect_datamart(settings) as db:
                batch_id, matches = transfer(source, db, day, print_metrics)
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
