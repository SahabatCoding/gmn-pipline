"""DDL partisi outstanding. Transaksi dimiliki pengatur finalisasi."""

from psycopg import sql


def partition_name(day):
    return "outstanding_gadai_" + day.strftime("%Y%m%d")


def lock_tables(db):
    # Urutan induk lalu staging mencegah dua finalisasi saling menunggu upgrade lock.
    db.execute("LOCK TABLE ONLY bronze_promas.outstanding_gadai IN SHARE UPDATE EXCLUSIVE MODE")
    db.execute("LOCK TABLE ONLY bronze_promas.staging_outstanding_gadai IN ACCESS EXCLUSIVE MODE")


def inspect_staging(db, day, batch_id):
    oid, standalone, correct_key, named, occupied = db.execute("""
        SELECT s.oid, s.relkind = 'r' AND NOT s.relispartition
                   AND NOT EXISTS (SELECT FROM pg_inherits WHERE inhrelid = s.oid),
               pg_get_partkeydef('bronze_promas.outstanding_gadai'::regclass) = 'LIST (as_of_date)',
               to_regclass(%s) IS NOT NULL,
               EXISTS (
                   SELECT FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                   WHERE i.inhparent = 'bronze_promas.outstanding_gadai'::regclass
                   AND strpos(pg_get_expr(c.relpartbound, c.oid), quote_literal(%s::date)) > 0
               )
        FROM pg_class s WHERE s.oid = 'bronze_promas.staging_outstanding_gadai'::regclass
    """, ("bronze_promas." + partition_name(day), day)).fetchone()
    if not standalone or not correct_key:
        raise ValueError("Staging atau induk outstanding tidak sesuai")
    if named or occupied:
        raise ValueError(f"Nama partisi atau tanggal {day} sudah digunakan")
    if not db.execute("""
        SELECT 1 FROM etl_monitoring.monitoring WHERE batch_id = %s FOR KEY SHARE
    """, (batch_id,)).fetchone():
        raise ValueError("UUID transfer tidak ditemukan di monitoring")
    return oid


def attach(db, day):
    db.execute(sql.SQL("""
        ALTER TABLE bronze_promas.outstanding_gadai
        ATTACH PARTITION bronze_promas.staging_outstanding_gadai FOR VALUES IN ({})
    """).format(sql.Literal(day)))


def rename(db, day):
    db.execute(sql.SQL("""
        ALTER TABLE bronze_promas.staging_outstanding_gadai RENAME TO {}
    """).format(sql.Identifier(partition_name(day))))


def verify(db, day, oid):
    valid = db.execute("""
        SELECT EXISTS (
            SELECT FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
            WHERE i.inhparent = 'bronze_promas.outstanding_gadai'::regclass
              AND c.oid = %s AND c.oid = to_regclass(%s) AND c.relispartition
              AND pg_get_expr(c.relpartbound, c.oid) = 'FOR VALUES IN (' || quote_literal(%s::date) || ')'
              AND to_regclass('bronze_promas.staging_outstanding_gadai') IS NULL
        )
    """, (oid, "bronze_promas." + partition_name(day), day)).fetchone()[0]
    if not valid:
        raise ValueError("Verifikasi identitas atau batas partisi outstanding gagal")
