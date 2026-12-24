import mysql.connector
import psycopg


def connect_mysql(options):
    return mysql.connector.connect(**options, connection_timeout=5)


def connect_postgres(options):
    return psycopg.connect(
        host=options["host"],
        port=options["port"],
        dbname=options["database"],
        user=options["user"],
        password=options["password"],
        connect_timeout=5,
    )
