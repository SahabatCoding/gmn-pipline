"""Kelola satu eksekusi transfer atau agregasi mandiri."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from time import perf_counter
from uuid import UUID, uuid4

from etl.core.logger import update
from etl.core.reconnect import UnsafeResume, disconnected

from etl.recovery.retry_policy import retryable
from etl.validation.aggregates import StagingTotals


def insert_monitoring(db, count, total):
    """Kembalikan pasangan ID numerik dan UUID transfer.

    ID numerik menghubungkan monitoring dengan batch_runs. UUID batch_id
    dipakai bersama oleh seluruh baris staging dalam satu transfer.
    """
    result = db.execute(
        """
        INSERT INTO etl_monitoring.monitoring (source_count, source_sum)
        VALUES (%s, %s)
        RETURNING id, batch_id
        """,
        (count, total),
    )
    return result.fetchone()


def safe_error(error):
    """Gunakan kode dan keterangan tetap agar isi baris dan kredensial tidak tersimpan."""
    errno = getattr(error, "errno", None)
    state = getattr(error, "sqlstate", None)
    codes = ", ".join(str(code) for code in (errno, state) if code)
    name = type(error).__name__
    label = f"{name} ({codes})" if codes else name
    reasons = {
        2003: "Koneksi MySQL tidak dapat dibuka",
        2013: "Koneksi MySQL terputus saat membaca hasil query",
        "23505": "Nilai kunci unik berulang",
        "23503": "Referensi data induk tidak ditemukan",
        "23502": "Kolom wajib berisi NULL",
    }
    reason = reasons.get(errno) or reasons.get(state)
    return f"{label} - {reason}" if reason else label


@dataclass
class Run:
    id: int
    batch_id: UUID
    stage: str = "SOURCE_AGGREGATION"
    validation: str | None = None
    partition: str | None = None
    error: str | None = None
    batch_outcome_unknown: bool = False
    final_outcome_unknown: bool = False
    finalized: bool = False
    totals: StagingTotals | None = None
    started: float = field(default_factory=perf_counter)

    can_retry: bool = False
    recovery_pending: bool = False
    staging_oid: int | None = None
    source: tuple | None = None

    def recover(self, db, step, verify):
        # Jangan menulis FAILED bila lock atau bukti transaksi belum diperoleh.
        self.recovery_pending = True
        result = db.recover(step, verify)
        db.require_snapshot()
        self.recovery_pending = False
        return result

    def set_stage(self, db, stage):
        self.stage = stage
        update(stage=stage)
        with db.transaction():
            db.execute(
                """UPDATE etl_monitoring.monitoring
                   SET current_stage = %s, updated_at = clock_timestamp()
                   WHERE id = %s""", (stage, self.id)
            )

    def save_source(self, db, count, total, batch_size=None):
        batches = (count + batch_size - 1) // batch_size if batch_size else None
        with db.transaction():
            db.execute(
                """UPDATE etl_monitoring.monitoring
                   SET source_count = %s, source_sum = %s, total_batches = %s,
                       updated_at = clock_timestamp() WHERE id = %s""",
                (count, total, batches, self.id),
            )

    def finish(self, db):
        """Tulis hasil sekali dalam transaksi pemanggil, termasuk bukti setelah rollback."""
        count = self.totals.count if self.totals else None
        total = self.totals.total if self.totals else None
        result = db.execute(
            """UPDATE etl_monitoring.monitoring
               SET destination_count = %s, destination_sum = %s,
                   count_difference = source_count - %s, sum_difference = source_sum - %s,
                   retryable = %s, status = %s, current_stage = %s, validation_status = %s,
                   partition_status = %s, error_message = %s, duration_seconds = %s,
                   finished_at = clock_timestamp(), updated_at = clock_timestamp()
               WHERE id = %s AND batch_id = %s AND status = 'RUNNING'""",
            (count, total, count, total,
             self.can_retry, "FAILED" if self.error else "SUCCESS", self.stage if self.error else "COMPLETED",
             self.validation, self.partition, self.error, perf_counter() - self.started,
             self.id, self.batch_id),
        )
        if result.rowcount != 1:
            raise RuntimeError("Pembaruan akhir harus mengubah tepat satu transfer aktif.")

    def update_duration(self, db):
        """Sesudah COMMIT hanya waktu yang boleh diperbarui."""
        duration = perf_counter() - self.started
        with db.transaction():
            db.execute(
                """UPDATE etl_monitoring.monitoring
                   SET duration_seconds = %s, updated_at = clock_timestamp()
                   WHERE id = %s AND batch_id = %s AND status IN ('SUCCESS', 'FAILED')""",
                (duration, self.id, self.batch_id),
            )


@contextmanager
def monitor_run(db, *, day=None, batch_size=None, batch_id=None):
    """Commit awal hanya pada eksekusi normal. Transaksi luar tes tetap memakai savepoint."""
    start = perf_counter()
    if day and batch_id is None:
        batch_id = uuid4()
    try:
        with db.transaction():
            run = Run(*db.execute(
                """INSERT INTO etl_monitoring.monitoring
                   (batch_id, run_type, as_of_date, source_table, destination_table, batch_size,
                    status, current_stage, started_at, updated_at)
                   VALUES (COALESCE(%s, gen_random_uuid()), %s, %s, 'trans_gadai', %s, %s,
                           'RUNNING', 'SOURCE_AGGREGATION', clock_timestamp(), clock_timestamp())
                   RETURNING id, batch_id""",
                (batch_id, "TRANSFER" if day else "SOURCE_ONLY", day,
                 "bronze_promas.trans_gadai" if day else None, batch_size),
            ).fetchone(), started=start)
    except Exception as error:
        if not day or not disconnected(db, error):
            raise

        def identify(conn):
            row = conn.execute(
                """SELECT id, batch_id FROM etl_monitoring.monitoring
                   WHERE batch_id = %s AND run_type = 'TRANSFER' AND as_of_date = %s
                     AND batch_size = %s AND status = 'RUNNING' AND source_count IS NULL
                     AND current_stage = 'SOURCE_AGGREGATION'
                     AND source_table = 'trans_gadai' AND destination_table = 'bronze_promas.trans_gadai'
                     AND NOT EXISTS (SELECT FROM etl_monitoring.batch_runs WHERE monitoring_id = monitoring.id)""",
                (batch_id, day, batch_size),
            ).fetchone()
            if not row:
                raise UnsafeResume("Pembuatan monitoring belum terkonfirmasi.")
            return Run(*row, started=start)

        run = db.recover("INSERT monitoring", identify)
        db.require_snapshot()
    with track_run(db, run):
        yield run


@contextmanager
def track_run(db, run):
    """Catat kegagalan juga untuk reservasi yang sudah memiliki monitoring."""
    update(monitoring=run.id, batch_id=run.batch_id, stage=run.stage, batch="-", difference=None,
           count=run.source[0] if run.source else None, loaded=run.source[0] if run.source else 0)
    try:
        yield run
    except BaseException as error:
        if run.batch_outcome_unknown or run.final_outcome_unknown:
            update(event="OUTCOME_UNKNOWN")
        if run.recovery_pending or run.finalized or run.final_outcome_unknown or run.batch_outcome_unknown or db.closed:
            raise
        run.error = safe_error(error)
        run.can_retry = retryable(error, run.stage)
        if run.validation == "SUCCESS":
            run.partition = "FAILED"
        try:
            with db.transaction():
                run.finish(db)
        except Exception as recording_error:
            run.can_retry = False
            error.add_note(f"Gagal memperbarui monitoring ({safe_error(recording_error)})")
        raise
    else:
        if not run.finalized:
            # Monitoring mandiri tidak menjalankan finalisasi partisi.
            with db.transaction():
                run.finish(db)
