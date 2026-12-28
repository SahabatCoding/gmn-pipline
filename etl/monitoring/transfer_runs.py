"""Kelola satu eksekusi transfer atau agregasi mandiri."""

from contextlib import contextmanager
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID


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

    def set_stage(self, db, stage):
        self.stage = stage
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

    def finish(self, db, duration):
        with db.transaction():
            db.execute(
                """UPDATE etl_monitoring.monitoring
                   SET status = %s, current_stage = %s, validation_status = %s,
                       partition_status = %s, error_message = %s, duration_seconds = %s,
                       finished_at = clock_timestamp(), updated_at = clock_timestamp()
                   WHERE id = %s""",
                ("FAILED" if self.error else "SUCCESS", self.stage if self.error else "COMPLETED",
                 self.validation, self.partition, self.error, duration, self.id),
            )


@contextmanager
def monitor_run(db, *, day=None, batch_size=None, batch_id=None):
    """Commit awal hanya pada eksekusi normal. Transaksi luar tes tetap memakai savepoint."""
    start = perf_counter()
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
        ).fetchone())
    try:
        yield run
    except BaseException as error:
        run.error = safe_error(error)
        if run.stage == "VALIDATION":
            run.validation = "FAILED"
        elif run.stage == "ATTACH_PARTITION":
            run.partition = "FAILED"
        if not db.closed and not run.batch_outcome_unknown:
            try:
                run.finish(db, perf_counter() - start)
            except Exception as recording_error:
                error.add_note(f"Gagal memperbarui monitoring ({safe_error(recording_error)})")
        raise
    else:
        run.finish(db, perf_counter() - start)
