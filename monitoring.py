from check_connections import connect_mysql, connect_postgres
from config import ConfigError, database_config, load_settings


def connect_datamart(settings):
    options = database_config(settings, "POSTGRES")
    if options["database"] != "datamart_dev":
        raise ConfigError("POSTGRES_DATABASE harus datamart_dev")
    return connect_postgres(options)


def read_source(settings):
    with connect_mysql(database_config(settings, "MYSQL")) as db:
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(noSbg) AS source_count, SUM(nilaiPinjaman) AS source_sum
                FROM trans_gadai
                """
            )
            return cursor.fetchone()


def insert_monitoring(db, count, total):
    result = db.execute(
        """
        INSERT INTO etl_monitoring.monitoring (source_count, source_sum)
        VALUES (%s, %s)
        RETURNING id
        """,
        (count, total),
    )
    return result.fetchone()[0]


def main():
    settings = load_settings()
    count, total = read_source(settings)
    with connect_datamart(settings) as db:
        row_id = insert_monitoring(db, count, total)
    print(f"Monitoring tersimpan dengan id {row_id}")


if __name__ == "__main__":
    main()
