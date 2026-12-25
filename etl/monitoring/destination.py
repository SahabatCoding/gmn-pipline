from etl.config import ConfigError, database_config
from etl.connections import connect_postgres


def connect_datamart(settings):
    options = database_config(settings, "POSTGRES")
    if options["database"] != "datamart_dev":
        raise ConfigError("POSTGRES_DATABASE harus datamart_dev")
    return connect_postgres(options)


def insert_monitoring(db, count, total):
    result = db.execute(
        """
        INSERT INTO etl_monitoring.monitoring (source_count, source_sum)
        VALUES (%s, %s)
        RETURNING id, batch_id
        """,
        (count, total),
    )
    return result.fetchone()
