import logging
import argparse
from datetime import date

import mysql.connector
import psycopg

from etl.config import database_config, get_batch_size, load_settings
from etl.connections import connect_mysql
from etl.monitoring.destination import connect_datamart
from etl.staging.progress import stage
from etl.staging.service import transfer

logger = logging.getLogger(__name__)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(description="Muat dan validasi partisi trans_gadai")
    parser.add_argument("--as-of-date", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    day = parser.parse_args().as_of_date
    settings = load_settings()
    try:
        batch_size = get_batch_size(settings)
        with connect_mysql(database_config(settings, "MYSQL")) as mysql:
            with stage(logger, "Pembukaan snapshot MySQL"):
                mysql.start_transaction(consistent_snapshot=True, isolation_level="REPEATABLE READ")
            source = mysql.cursor(buffered=False)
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
