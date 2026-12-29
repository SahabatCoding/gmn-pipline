"""Koordinasikan retry dari CLI yang dapat membuka snapshot MySQL baru."""

import logging
from dataclasses import dataclass
from functools import partial
from time import sleep
from uuid import UUID

from etl.core.logger import update
from etl.core.reconnect import disconnected
from etl.monitoring.progress import stage
from etl.monitoring.resume import staging_oid
from etl.monitoring.transfer_runs import Run, monitor_run, track_run
from etl.pipelines import transfer
from etl.recovery.cleanup import reserve_transfer
from etl.recovery.retry_policy import FINAL_STAGES
from etl.recovery.startup import (
    StartupBlocked, _fail_interrupted, check_startup, require, retry_candidate, retry_evidence,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reservation:
    uid: UUID
    final: bool
    number: int


def _reserve(db, day, config):
    row = retry_candidate(db, day)
    if row is None:
        return None
    complete, pending = retry_evidence(db, row)
    uid = row["batch_id"]
    current = row["current_stage"]
    failed = row["status"] == "FAILED"
    require(not failed or row["retryable"] is True, "Kegagalan tidak memenuhi syarat retry.")
    require(row["validation_status"] != "FAILED" and row["partition_status"] != "SUCCESS",
            "Validasi gagal atau status partisi bertentangan.")
    require(row["batch_size"] and row["batch_size"] > 0, "Ukuran batch tidak valid.")
    if current != "FINALIZATION_WAIT" and not failed:
        require(row["finished_at"] is None and row["error_message"] is None
                and row["validation_status"] is None and row["partition_status"] is None
                and row["destination_count"] is None and row["destination_sum"] is None
                and row["count_difference"] is None and row["sum_difference"] is None,
                "Status RUNNING tidak konsisten.")
    if current in ("RETRY_WAIT", "FINALIZATION_WAIT"):
        final = current == "FINALIZATION_WAIT"
        number = row["finalization_retry_count"] if final else row["retry_count"]
        require(not failed and final == complete and 0 < number <= config.attempts
                and row["retry_type"] == ("FINALIZATION" if final else "FULL_TRANSFER"),
                "Reservasi tidak valid atau melebihi batas.")
        return Reservation(uid, final, number)

    if complete:
        allowed = FINAL_STAGES if failed else {"TRANSACTION", "PREPARE_STAGING", "RETRY_FINALIZATION"}
        require(current in allowed, "Tahap terakhir tidak cocok dengan staging lengkap.")
        number = row["finalization_retry_count"] + 1
        if number > config.attempts:
            update(event="FINALIZATION_EXHAUSTED")
        require(number <= config.attempts, "Batas retry finalisasi tercapai.")
        result = db.execute(
            """UPDATE etl_monitoring.monitoring SET status='RUNNING',
                      current_stage='FINALIZATION_WAIT', retry_type='FINALIZATION',
                      finalization_retry_count=%s, updated_at=clock_timestamp()
               WHERE id=%s AND batch_id=%s AND status=%s""",
            (number, row["id"], uid, row["status"]),
        )
        require(result.rowcount == 1, "Reservasi finalisasi gagal.")
        return Reservation(uid, True, number)

    require(current in ("SOURCE_AGGREGATION", "PREPARE_STAGING", "EXTRACT", "LOAD",
                        "TRANSACTION", "STARTUP_RECOVERY"), "Tahap transfer tidak sesuai.")
    require(all(row[key] is None for key in (
        "validation_status", "partition_status", "destination_count", "destination_sum",
        "count_difference", "sum_difference"
    )), "Transfer parsial memiliki hasil akhir yang bertentangan.")
    if not failed:
        _fail_interrupted(db, row, pending, retryable=True)
        row.update(status="FAILED", retryable=True)
    if row["retry_count"] >= config.attempts:
        return False  # Simpan hasil recovery, tanpa DROP.
    try:
        return Reservation(reserve_transfer(db, row), False, row["retry_count"] + 1)
    except Exception:
        update(event="CLEANUP_FAILED")
        raise


def _confirmed(db, reservation, day):
    """Baca bukti COMMIT yang responsnya hilang tanpa mengulang DROP atau INSERT."""
    result = db.execute(
        """SELECT m.staging_oid, m.current_stage, p.cleanup_status, p.staging_oid
           FROM etl_monitoring.monitoring m
           LEFT JOIN etl_monitoring.monitoring p ON p.id=m.retry_of_id
           WHERE m.batch_id=%s AND m.as_of_date=%s AND m.status='RUNNING'""",
        (reservation.uid, day),
    ).fetchone()
    require(result and result[0] == staging_oid(db), "COMMIT reservasi belum terkonfirmasi.")
    if reservation.final:
        require(result[1] == "FINALIZATION_WAIT", "Reservasi finalisasi tidak tersimpan.")
    else:
        require(result[1] == "RETRY_WAIT" and result[0] is None
                and (result[3] is None or result[2] == "SUCCESS"), "Cleanup belum terkonfirmasi.")
    return reservation


def _plan(db, day, config):
    reservation = None
    try:
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            reservation = _reserve(db, day, config)
    except Exception as error:
        if not reservation or not disconnected(db, error):
            raise
        reservation = db.recover("COMMIT reservasi retry",
                                 lambda conn: _confirmed(conn, reservation, day))
    if reservation is False:
        update(event="RETRY_EXHAUSTED")
        raise StartupBlocked("Batas retry transfer tercapai. Staging dipertahankan.")
    return reservation


def _activate(db, day, reservation):
    """Periksa ulang setelah jeda. Jangan memakai keputusan dari sesi yang kehilangan lock."""
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        row = retry_candidate(db, day)
        require(row and row["batch_id"] == reservation.uid and row["status"] == "RUNNING",
                "Pemilik reservasi berubah.")
        complete, pending = retry_evidence(db, row)
        final = reservation.final
        expected = "FINALIZATION_WAIT" if final else "RETRY_WAIT"
        counter = "finalization_retry_count" if final else "retry_count"
        require(row["validation_status"] != "FAILED" and row["partition_status"] != "SUCCESS"
                and row["retry_type"] == ("FINALIZATION" if final else "FULL_TRANSFER")
                and complete == final and not pending and row["current_stage"] == expected
                and row[counter] == reservation.number, "Reservasi berubah selama jeda.")
        current = "RETRY_FINALIZATION" if final else "SOURCE_AGGREGATION"
        result = db.execute(
            """UPDATE etl_monitoring.monitoring SET current_stage=%s, retryable=NULL,
                      validation_status=NULL, partition_status=NULL, destination_count=NULL,
                      destination_sum=NULL, count_difference=NULL, sum_difference=NULL,
                      error_message=NULL, finished_at=NULL, updated_at=clock_timestamp()
               WHERE id=%s AND batch_id=%s AND status='RUNNING' AND current_stage=%s""",
            (current, row["id"], reservation.uid, expected),
        )
        require(result.rowcount == 1, "Aktivasi retry gagal.")
        run = Run(row["id"], reservation.uid, stage=current, staging_oid=row["staging_oid"])
        if final:
            run.source = (row["source_count"], row["source_sum"], row["batch_size"], row["total_batches"])
        return run, row["batch_size"]


def execute(db, day, batch_size, config, snapshot):
    """Setiap putaran wajib memiliki monitoring sendiri atau reservasi terverifikasi."""
    while True:
        db.snapshot_alive = None
        if config.enabled:
            reservation = _plan(db, day, config)
        else:
            check_startup(db, day)
            reservation = None
        if reservation:
            update(retry=reservation.number, recovered=True, stage="RETRY_WAIT")
            logger.info("Retry %s %s/%s | %s | jeda %s detik",
                        "finalisasi" if reservation.final else "transfer", reservation.number,
                        config.attempts, reservation.uid, config.interval)
            sleep(config.interval)
            try:
                active, batch_size = _activate(db, day, reservation)
            except Exception as error:
                if not disconnected(db, error):
                    raise
                # Jangan ulangi aktivasi jika COMMIT ternyata sudah tersimpan.
                db.recover("Aktivasi retry", lambda conn: _confirmed(conn, reservation, day))
                active, batch_size = _activate(db, day, reservation)
            context = track_run(db, active)
        else:
            context = monitor_run(db, day=day, batch_size=batch_size)
        run = None
        try:
            with context as run:
                if not reservation:
                    update(root=run.batch_id)
                if reservation and reservation.final:
                    return run.batch_id, transfer.finalize(db, run, day, partial(stage, logger))
                with snapshot() as source:
                    return transfer.load_snapshot(source, db, day, run, batch_size)
        except Exception as error:
            if not config.enabled or not run or not run.can_retry or db.closed:
                raise
            logger.warning("Gangguan sementara | %s | %s | %s",
                           run.batch_id, run.stage, type(error).__name__)
