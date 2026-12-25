from etl.config import database_config
from etl.connections import connect_mysql


def read_aggregates(cursor):
    cursor.execute(
        """
        SELECT COUNT(noSbg) AS source_count, SUM(nilaiPinjaman) AS source_sum
        FROM trans_gadai
        """
    )
    return cursor.fetchone()


def read_source(settings):
    with connect_mysql(database_config(settings, "MYSQL")) as db:
        with db.cursor() as cursor:
            return read_aggregates(cursor)
