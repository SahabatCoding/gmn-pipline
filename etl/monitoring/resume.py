"""Baca bukti transaksi dalam satu snapshot setelah sesi lama berakhir dan lock kembali."""

from psycopg import sql

from etl.core.reconnect import UnsafeResume
from etl.load.partition import partition_name
from etl.monitoring.batch_runs import batch_history


def require(condition):
    if not condition:
        raise UnsafeResume("Bukti transfer tidak konsisten. Proses dihentikan.")


def staging_oid(db):
    return db.execute("SELECT to_regclass('bronze_promas.staging_trans_gadai')::oid").fetchone()[0]


def inspect_run(db, run, day, *, preparing=False, final=False):
    row = db.execute(
        """SELECT status, validation_status, partition_status, source_count, source_sum,
                  batch_size, total_batches, destination_count, destination_sum,
                  count_difference, sum_difference, source_sum IS NOT DISTINCT FROM %s::numeric
           FROM etl_monitoring.monitoring
           WHERE id = %s AND batch_id = %s AND as_of_date = %s AND run_type = 'TRANSFER'
             AND source_table = 'trans_gadai' AND destination_table = 'bronze_promas.trans_gadai'""",
        (run.source[1], run.id, run.batch_id, day),
    ).fetchone()
    require(row is not None)
    missing = preparing and row[3:7] == (None, None, run.source[2], None)
    require(missing or (row[3] == run.source[0] and row[5:7] == run.source[2:] and row[11]))
    oid = staging_oid(db)
    child, attached, staging_attached = db.execute(
        """SELECT to_regclass(%s)::oid,
                  ARRAY(SELECT c.oid FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                        WHERE i.inhparent = 'bronze_promas.trans_gadai'::regclass
                          AND pg_get_expr(c.relpartbound, c.oid) =
                              'FOR VALUES IN (' || quote_literal(%s::date) || ')'),
                  EXISTS (SELECT FROM pg_inherits WHERE inhrelid = %s)""",
        ("bronze_promas." + partition_name(day), day, oid),
    ).fetchone()
    if final and row[:3] == ("SUCCESS", "SUCCESS", "SUCCESS"):
        require(oid is None and child is not None and child == run.staging_oid and attached == [child])
        require(row[7:11] == (*row[3:5], 0, 0 if row[4] is not None else None))
        return "SUCCESS"
    require(row[:3] == ("RUNNING", None, None) and row[7:11] == (None,) * 4)
    require(not child and not attached and not staging_attached)
    if preparing:
        require(not db.execute("SELECT FROM etl_monitoring.batch_runs WHERE monitoring_id = %s",
                               (run.id,)).fetchone())
        if oid is None:
            return "SOURCE" if missing else "CREATE"
        require(not missing and not db.execute("SELECT FROM bronze_promas.staging_trans_gadai LIMIT 1").fetchone())
    require(oid is not None and oid == run.staging_oid)
    return "RUNNING"


def verify_batch(db, run, day, number, run_id=None, rows=None, *, committed=False):
    inspect_run(db, run, day)
    key, status, loaded = batch_history(db, run, number, run_id)
    if run_id is None:
        # Respons INSERT hilang sebelum extract. Hanya catatan RUNNING yang sah.
        require(status == "RUNNING")
        ids = []
    else:
        count, _, size, _ = run.source
        require(rows is not None and len(rows) == min(size, count - (number - 1) * size))
        require(all(len(row) == 5 and isinstance(row[0], int) for row in rows))
        ids = [row[0] for row in rows]
        require(len(set(ids)) == len(ids))
    evidence = db.execute(
        """SELECT COUNT(*), COUNT(*) FILTER (WHERE batch_id IS DISTINCT FROM %s
                                            OR as_of_date IS DISTINCT FROM %s),
                  COUNT(*) FILTER (WHERE "idGadai" = ANY(%s::integer[]))
           FROM bronze_promas.staging_trans_gadai""", (run.batch_id, day, ids),
    ).fetchone()
    require(evidence == (loaded, 0, len(ids) if status == "SUCCESS" else 0))
    require(not committed or status == "SUCCESS")
    return key, status


def verify_final(db, run, day):
    status = inspect_run(db, run, day, final=True)
    require(not run.finalized or status == "SUCCESS")
    _, _, loaded = batch_history(db, run)
    name = partition_name(day) if status == "SUCCESS" else "staging_trans_gadai"
    result = db.execute(sql.SQL(
        """SELECT COUNT(*), COUNT(*) FILTER (WHERE batch_id IS DISTINCT FROM %s
                                            OR as_of_date IS DISTINCT FROM %s)
           FROM bronze_promas.{}"""
    ).format(sql.Identifier(name)), (run.batch_id, day)).fetchone()
    require(result == (loaded, 0) and loaded == run.source[0])
    return status
