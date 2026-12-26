from psycopg import sql


def partition_name(day):
    return "trans_gadai_" + day.isoformat().replace("-", "")


def create_staging(db, day):
    occupied = db.execute(
        """
        SELECT to_regclass('bronze_promas.staging_trans_gadai') IS NOT NULL,
               to_regclass(%s) IS NOT NULL OR EXISTS (
                   SELECT 1 FROM pg_inherits i
                   JOIN pg_class c ON c.oid = i.inhrelid
                   WHERE i.inhparent = 'bronze_promas.trans_gadai'::regclass
                     AND strpos(pg_get_expr(c.relpartbound, c.oid), quote_literal(%s::date)) > 0
               )
        """,
        (f"bronze_promas.{partition_name(day)}", day),
    ).fetchone()
    if occupied[0]:
        raise ValueError("Staging masih ada. Periksa hasil transfer sebelumnya.")
    if occupied[1]:
        raise ValueError(f"Partisi tanggal {day} sudah ada.")
    db.execute(
        """
        CREATE TABLE bronze_promas.staging_trans_gadai (
            LIKE bronze_promas.trans_gadai INCLUDING ALL
        )
        """
    )


def insert_details(cursor, batch_id, day, rows):
    with cursor.copy(
        """
        COPY bronze_promas.staging_trans_gadai (
            batch_id, as_of_date, "idGadai", "noSbg",
            "nilaiPinjaman", "biayaAdmin", "tglJatuhTempo"
        ) FROM STDIN
        """
    ) as copy:
        for row in rows:
            copy.write_row((batch_id, day, *row))


def validate_staging(db, batch_id):
    result = db.execute(
        """
        WITH totals AS (
            SELECT COUNT("noSbg") AS n, SUM("nilaiPinjaman")::numeric AS total
            FROM bronze_promas.staging_trans_gadai
        )
        UPDATE etl_monitoring.monitoring AS m
        SET destination_count = totals.n,
            destination_sum = totals.total,
            count_difference = m.source_count - totals.n,
            sum_difference = m.source_sum - totals.total
        FROM totals
        WHERE m.batch_id = %s
        RETURNING m.source_count, m.destination_count, m.source_sum, m.destination_sum
        """,
        (batch_id,),
    )
    if result.rowcount != 1:
        raise RuntimeError("Validasi harus memperbarui tepat satu baris monitoring.")
    source_count, dest_count, source_sum, dest_sum = result.fetchone()
    return source_count == dest_count and source_sum == dest_sum


def attach_partition(db, day):
    db.execute(
        sql.SQL(
            "ALTER TABLE bronze_promas.trans_gadai "
            "ATTACH PARTITION bronze_promas.staging_trans_gadai FOR VALUES IN ({})"
        ).format(sql.Literal(day))
    )
    db.execute(
        sql.SQL("ALTER TABLE bronze_promas.staging_trans_gadai RENAME TO {}").format(
            sql.Identifier(partition_name(day))
        )
    )
