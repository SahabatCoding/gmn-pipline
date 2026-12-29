"""Periksa bukti yang bertahan setelah restart selama advisory lock dipegang."""

import logging

from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from etl.core.logger import update
from etl.load.partition import partition_name
from etl.monitoring.resume import staging_oid
from etl.validation.aggregates import validate_staging

logger = logging.getLogger(__name__)


class StartupBlocked(ValueError):
    """Transfer baru tidak aman atau masih ada pekerjaan yang tertinggal."""


class AlreadyComplete(StartupBlocked):
    """Partisi tanggal tujuan sudah terbit dan terverifikasi."""


def require(ok, message):
    if not ok:
        raise StartupBlocked(message)


def _partition(db, day):
    """Periksa nama dan batas secara terpisah agar salah induk atau nama terdeteksi."""
    named, exact, occupied = db.execute(
        """SELECT to_regclass(%s)::oid,
                  ARRAY(SELECT c.oid FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid
                        WHERE i.inhparent='bronze_promas.trans_gadai'::regclass
                          AND pg_get_expr(c.relpartbound,c.oid) =
                              'FOR VALUES IN (' || quote_literal(%s::date) || ')'),
                  EXISTS (SELECT FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid
                          WHERE i.inhparent='bronze_promas.trans_gadai'::regclass
                            AND strpos(pg_get_expr(c.relpartbound,c.oid), quote_literal(%s::date)) > 0)""",
        ("bronze_promas." + partition_name(day), day, day),
    ).fetchone()
    logger.info("Startup | tanggal %s | nama partisi ada=%s | tanggal terpasang=%s",
                day, named is not None, occupied)
    require((named is None and not occupied) or (named is not None and exact == [named]),
            "Partisi tidak sesuai nama, induk, atau tanggal.")
    return named is not None


def _batches(db, run):
    rows = db.execute(
        """SELECT id, batch_number, status, row_count FROM etl_monitoring.batch_runs
           WHERE monitoring_id=%s ORDER BY batch_number FOR UPDATE""", (run["id"],)
    ).fetchall()
    logger.info("Startup | %s batch | %s SUCCESS | %s baris SUCCESS", len(rows),
                sum(r[2] == "SUCCESS" for r in rows), sum(r[3] for r in rows if r[2] == "SUCCESS"))
    return rows


def check_batches(run, rows):
    """Hanya terima deretan SUCCESS yang boleh diikuti satu RUNNING kosong."""
    count, size, planned = run["source_count"], run["batch_size"], run["total_batches"]
    require(count is not None and count >= 0 and size and size > 0
            and planned == (count + size - 1) // size and len(rows) <= planned,
            "Rencana batch tidak konsisten.")
    loaded = 0
    for number, (key, index, status, length) in enumerate(rows, 1):
        require(index == number, "Nomor batch tidak berurutan.")
        if status == "RUNNING" and number == len(rows) and length == 0:
            return loaded, key
        require(status == "SUCCESS" and length == min(size, count - loaded),
                "Status atau ukuran batch tidak konsisten.")
        loaded += length
    return loaded, None


def _published(db, run):
    count, pending = check_batches(run, _batches(db, run))
    require(pending is None and count == run["source_count"] == run["destination_count"]
            and run["validation_status"] == run["partition_status"] == "SUCCESS"
            and run["source_sum"] == run["destination_sum"]
            and run["count_difference"] == 0
            and run["sum_difference"] == (0 if run["source_sum"] is not None else None),
            "Partisi dan hasil monitoring belum konsisten.")
    actual = db.execute(sql.SQL(
        """SELECT COUNT(*), COUNT(*) FILTER (WHERE batch_id IS DISTINCT FROM %s
                                            OR as_of_date IS DISTINCT FROM %s)
           FROM bronze_promas.{}"""
    ).format(sql.Identifier(partition_name(run["as_of_date"]))),
        (run["batch_id"], run["as_of_date"])).fetchone()
    require(actual == (count, 0), "Partisi berbeda dari transfer yang tercatat.")


def _fail_interrupted(db, run, pending, *, retryable=False):
    """Kedua UPDATE harus berhasil bersama dalam transaksi pemeriksaan."""
    if pending is not None:
        result = db.execute(
            """UPDATE etl_monitoring.batch_runs
               SET status='FAILED', current_stage='STARTUP_RECOVERY', finished_at=now(),
                   error_message='Batch terhenti sebelum transaksi selesai'
               WHERE id=%s AND monitoring_id=%s AND status='RUNNING' AND row_count=0""",
            (pending, run["id"]),
        )
        require(result.rowcount == 1, "Batch berubah selama recovery.")
    result = db.execute(
        """UPDATE etl_monitoring.monitoring
           SET status='FAILED', current_stage='STARTUP_RECOVERY', retryable=%s, finished_at=now(), updated_at=now(),
               error_message='Proses sebelumnya terhenti sebelum transfer selesai'
           WHERE id=%s AND batch_id=%s AND as_of_date=%s AND status='RUNNING'""",
        (retryable, run["id"], run["batch_id"], run["as_of_date"]),
    )
    require(result.rowcount == 1, "Monitoring berubah selama recovery.")


def _interrupted(db, run, staged):
    rows = _batches(db, run)
    require(all(run[field] is None for field in (
        "validation_status", "partition_status", "destination_count", "destination_sum",
        "count_difference", "sum_difference", "finished_at", "error_message"
    )), "Hasil akhir bertentangan dengan status RUNNING.")
    if not staged:
        require(not rows and run["current_stage"] in ("SOURCE_AGGREGATION", "PREPARE_STAGING"),
                "Staging hilang atau tahap terakhir tidak sesuai.")
        if run["source_count"] is None:
            require(run["current_stage"] == "SOURCE_AGGREGATION"
                    and run["total_batches"] is None and run["source_sum"] is None,
                    "Agregat sumber tidak konsisten.")
        else:
            check_batches(run, rows)
        return None

    loaded, pending = check_batches(run, rows)
    totals = validate_staging(db, run["batch_id"], run["as_of_date"])
    logger.info("Startup | staging %s baris | batch SUCCESS %s baris", totals.count, loaded)
    require(totals.count > 0, "Staging kosong, kepemilikan belum dapat dibuktikan.")
    require(not totals.wrong_uuid and not totals.wrong_date and totals.count == loaded,
            "Staging berbeda dari UUID, tanggal, atau jumlah baris SUCCESS.")
    require(run["current_stage"] in ("EXTRACT", "LOAD", "TRANSACTION"),
            "Tahap terakhir tidak sesuai dengan isi staging.")
    if pending is not None:
        require(run["current_stage"] in ("EXTRACT", "LOAD"),
                "Tahap transaksi tidak sesuai dengan batch RUNNING.")
    if loaded == run["source_count"]:
        require(totals.total == run["source_sum"], "SUM staging berbeda dari sumber.")
        raise StartupBlocked("Staging lengkap dan siap finalisasi. Transfer baru dihentikan.")
    return pending


def _inspect(db, day):
    with db.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT * FROM etl_monitoring.monitoring
               WHERE run_type='TRANSFER' AND source_table='trans_gadai'
                 AND destination_table='bronze_promas.trans_gadai'
                 AND (status='RUNNING' OR as_of_date=%s) FOR UPDATE""", (day,)
        )
        history = cursor.fetchall()
    running = [r for r in history if r["status"] == "RUNNING"]
    published = [r for r in history if r["status"] == "SUCCESS"]
    oid = staging_oid(db)
    logger.info("Startup | tujuan %s | RUNNING %s | staging ada=%s", day, len(running), oid is not None)
    for r in running + published:
        logger.info("Startup | monitoring %s | UUID %s | tanggal %s | tahap %s",
                    r["id"], r["batch_id"], r["as_of_date"], r["current_stage"])
    require(len(running) <= 1 and len(published) <= 1 and not any(
        r["status"] == "PENDING" for r in history), "Riwayat transfer ambigu.")
    target = _partition(db, day)
    if oid is not None:
        require(not db.execute("SELECT 1 FROM pg_inherits WHERE inhrelid=%s", (oid,)).fetchone(),
                "Staging sudah terpasang sebagai partisi.")
        require(running, "Staging tersisa tanpa transfer RUNNING yang dapat dipulihkan.")
    if target or published:
        require(target and published and not running, "Partisi dan riwayat transfer bertentangan.")
        _published(db, published[0])
        raise AlreadyComplete(f"Partisi tanggal {day} sudah selesai dan terverifikasi.")
    if not running:
        require(not any(r["status"] == "FAILED" and r.get("retryable") is True
                        for r in history), "Transfer gagal masih memiliki riwayat retry.")
        return False

    run = running[0]
    require(run["current_stage"] not in ("RETRY_WAIT", "FINALIZATION_WAIT"),
            "Reservasi retry masih menunggu.")
    previous = run["as_of_date"]
    require(previous is not None, "Tanggal transfer lama hilang.")
    if previous != day:
        require(not _partition(db, previous), "Partisi transfer RUNNING sudah terpasang.")
        require(not db.execute(
            """SELECT 1 FROM etl_monitoring.monitoring WHERE run_type='TRANSFER'
               AND source_table='trans_gadai' AND destination_table='bronze_promas.trans_gadai'
               AND as_of_date=%s AND status IN ('SUCCESS','PENDING')""", (previous,)
        ).fetchone(), "Riwayat tanggal lama bertentangan.")
    pending = _interrupted(db, run, oid is not None)
    _fail_interrupted(db, run, pending)
    return True


def check_startup(db, day):
    """Pemanggil memegang lock 1001. Jangan buka sumber selama keputusan belum pasti."""
    nested = db.info.transaction_status == TransactionStatus.INTRANS
    try:
        with db.transaction():
            if nested:
                # Savepoint tidak dapat mengubah isolasi transaksi luar milik pemanggil.
                db.execute("LOCK TABLE etl_monitoring.monitoring, etl_monitoring.batch_runs, "
                           "ONLY bronze_promas.trans_gadai IN SHARE ROW EXCLUSIVE MODE")
            else:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            recovered = _inspect(db, day)
    except AlreadyComplete as error:
        logger.info("Startup | %s", error)
        raise
    except StartupBlocked as error:
        logger.warning("Startup dihentikan | %s", error)
        raise
    except Exception as error:
        logger.error("Startup gagal, hasil belum terkonfirmasi (%s)", type(error).__name__)
        raise

    # Keluar sesudah transaksi selesai agar perubahan status tidak ikut di-rollback.
    if recovered:
        message = "Transfer terhenti ditandai FAILED. Periksa monitoring sebelum melanjutkan."
        logger.warning("Startup | %s", message)
        raise StartupBlocked(message)
    logger.info("Startup | kondisi aman, lanjut transfer")


def retry_candidate(db, day):
    """Pilih ujung rantai percobaan di bawah lock, termasuk kegagalan tanpa staging."""
    require(db.execute(
        """SELECT EXISTS (SELECT FROM pg_locks WHERE locktype='advisory' AND granted
           AND pid=pg_backend_pid() AND classid=0 AND objid=1001 AND objsubid=1
           AND mode='ExclusiveLock' AND database=(SELECT oid FROM pg_database
                                                  WHERE datname=current_database()))"""
    ).fetchone()[0], "Sesi tidak memegang advisory lock 1001.")
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT * FROM etl_monitoring.monitoring
               WHERE run_type='TRANSFER' AND source_table='trans_gadai'
                 AND destination_table='bronze_promas.trans_gadai'
                 AND (status IN ('RUNNING','PENDING') OR as_of_date=%s
                      OR (status='FAILED' AND retryable AND NOT EXISTS (
                          SELECT FROM etl_monitoring.monitoring child
                          WHERE child.retry_of_id=monitoring.id)))
               FOR UPDATE""", (day,)
        )
        history = cur.fetchall()
    for row in history:
        require(row["as_of_date"] == day,
                f"Transfer tanggal {row['as_of_date']} belum selesai. Periksa tanggal tersebut.")
        require(row["status"] != "PENDING", "Monitoring masih PENDING.")
    records = {r["id"]: r for r in history}
    parents = set()
    for row in history:
        parent = row["retry_of_id"]
        if parent is None:
            require(row["retry_count"] == 0, "Rantai retry terputus.")
            continue
        old = records.get(parent)
        require(old and old["status"] == "FAILED" and old["retryable"]
                and row["retry_count"] == old["retry_count"] + 1
                and (old["staging_oid"] is None or old["cleanup_status"] == "SUCCESS"),
                "Riwayat retry tidak konsisten.")
        parents.add(parent)
    leaves = [r for r in history if r["id"] not in parents]
    target = _partition(db, day)
    oid = staging_oid(db)
    success = [r for r in leaves if r["status"] == "SUCCESS"]
    if target or success:
        require(target and len(success) == 1 and oid is None
                and not any(r["status"] == "RUNNING" for r in leaves),
                "Partisi dan monitoring bertentangan.")
        _published(db, success[0])
        raise AlreadyComplete(f"Partisi tanggal {day} sudah selesai dan terverifikasi.")
    require(len(leaves) <= 1, "Lebih dari satu rangkaian transfer untuk tanggal ini.")
    if not leaves:
        require(oid is None, "Staging tidak memiliki pemilik yang terverifikasi.")
        return None
    run = leaves[0]
    require(run["cleanup_status"] is None and run["cleanup_at"] is None,
            "Catatan pengganti cleanup tidak ditemukan.")
    root = run
    while root["retry_of_id"] is not None:
        root = records[root["retry_of_id"]]
    update(root=root["batch_id"], monitoring=run["id"], batch_id=run["batch_id"],
           count=run["source_count"], stage=run["current_stage"],
           retry=run["finalization_retry_count"] or run["retry_count"])
    logger.info("Startup retry | %s | %s | tahap %s | status %s | staging ada=%s",
                day, run["batch_id"], run["current_stage"], run["status"], oid is not None)
    require(run["staging_oid"] == oid, "OID staging berbeda dari monitoring.")
    if oid is not None:
        db.execute("LOCK TABLE bronze_promas.staging_trans_gadai IN ACCESS EXCLUSIVE MODE")
        require(staging_oid(db) == oid and db.execute(
            """SELECT relkind='r' AND NOT relispartition AND NOT EXISTS
                 (SELECT FROM pg_inherits WHERE inhrelid=%s OR inhparent=%s)
               FROM pg_class WHERE oid=%s""", (oid, oid, oid)
        ).fetchone() == (True,), "Staging bukan tabel mandiri.")
    return run


def retry_evidence(db, run):
    """Kembalikan kelengkapan sumber dan ID batch aktif, tanpa menebak isi RAM."""
    rows = _batches(db, run)
    if run["staging_oid"] is None:
        require(not rows and run["current_stage"] in (
            "SOURCE_AGGREGATION", "PREPARE_STAGING", "RETRY_WAIT", "STARTUP_RECOVERY"
        ), "Staging hilang atau tahap tidak konsisten.")
        if run["source_count"] is None:
            require(run["source_sum"] is None and run["total_batches"] is None,
                    "Agregat sumber tidak lengkap.")
        else:
            check_batches(run, rows)
        return False, None

    require(run["current_stage"] not in ("SOURCE_AGGREGATION", "RETRY_WAIT"),
            "Staging sudah ada sebelum transfer dimulai.")
    require(not rows or run["current_stage"] != "PREPARE_STAGING",
            "Batch tercatat sebelum staging siap.")
    # FAILED hanya boleh berada di ujung dengan nol baris setelah rollback.
    if rows and rows[-1][2] == "FAILED":
        key, index, _, size = rows[-1]
        require(run["status"] == "FAILED" and size == 0, "Batch gagal tidak konsisten.")
        rows[-1] = (key, index, "RUNNING", 0)
        loaded, _ = check_batches(run, rows)
        pending = None
    else:
        loaded, pending = check_batches(run, rows)
    require(not pending or (run["status"] == "RUNNING" and run["current_stage"] in ("EXTRACT", "LOAD")),
            "Batch RUNNING belum terkonfirmasi.")
    totals = validate_staging(db, run["batch_id"], run["as_of_date"])
    require(not totals.wrong_uuid and not totals.wrong_date and totals.count == loaded,
            "UUID, tanggal atau COUNT staging tidak cocok.")
    update(loaded=loaded)
    complete = loaded == run["source_count"]
    if complete:
        require(totals.total == run["source_sum"], "SUM akhir staging berbeda dari sumber.")
    return complete, pending
