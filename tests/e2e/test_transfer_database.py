import pytest
import logging
from uuid import uuid4
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from psycopg.rows import dict_row

from etl.core.config import database_config, get_batch_size, load_settings
from etl.core.connections import connect_datamart, connect_mysql
from etl.extract.snapshot import open_snapshot
from etl.load.partition import partition_name
from etl.monitoring.progress import stage
from etl.monitoring.transfer_runs import safe_error
from etl.pipelines import transfer as pipeline
from etl.pipelines.transfer import transfer_session
from tests.helpers import batch_balance

pytestmark = [pytest.mark.integration, pytest.mark.e2e, pytest.mark.critical]

logger = logging.getLogger(__name__)


def database_state(db, partition):
    return db.execute(
        """
        SELECT (SELECT COUNT(*) FROM etl_monitoring.monitoring),
               (SELECT COUNT(*) FROM etl_monitoring.batch_runs),
               (SELECT COUNT(*) FROM bronze_promas.trans_gadai),
               to_regclass('bronze_promas.staging_trans_gadai') IS NOT NULL,
               to_regclass(%s) IS NOT NULL
        """,
        (partition,),
    ).fetchone()


def partition_result(db, partition, batch_id):
    return db.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_inherits
            WHERE inhparent = 'bronze_promas.trans_gadai'::regclass
              AND inhrelid = to_regclass(%s)
        ), COUNT(*), SUM("nilaiPinjaman")::numeric
        FROM bronze_promas.trans_gadai
        WHERE batch_id = %s AND tableoid = to_regclass(%s)
        """,
        (partition, batch_id, partition),
    ).fetchone()


def display(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "Ada" if value else "Tidak ada"
    return str(value).replace("|", r"\|").replace("\n", "<br>")


def write_report(start, day, row, batches, partition, attached, rows, source_name, balance):
    directory = Path(__file__).resolve().parents[2] / "report"
    directory.mkdir(exist_ok=True)
    path = directory / f"{start:%Y%m%d_%H%M%S_%f}_transfer_trans_gadai.md"
    lines = [
        "# Transfer langsung MySQL ke PostgreSQL",
        "",
        f"Pengujian {start:%Y-%m-%d %H:%M:%S %z} · Tanggal data {day}",
        "",
        f"UUID transfer `{row['batch_id']}`",
        "",
        "## Perbandingan agregat",
        "",
        f"Sumber MySQL `{source_name}.trans_gadai` dan tujuan PostgreSQL "
        "`datamart_dev.bronze_promas.staging_trans_gadai` sebelum pemasangan partisi.",
        "",
        "| Metrik | MySQL | PostgreSQL | Selisih sumber − tujuan |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, label in (("count", "COUNT(*)"), ("sum", "SUM(nilaiPinjaman)")):
        lines.append(
            f"| {label} | {display(row['source_' + key])} | "
            f"{display(row['destination_' + key])} | {display(row[key + '_difference'])} |"
        )
    lines.extend([
        "",
        "## Baris aktual etl_monitoring.monitoring" if row["id"] is not None
        else "## Gagal sebelum baris monitoring tersedia",
        "",
        "| Kolom | Nilai |",
        "| --- | --- |",
        *(f"| {key} | {display(value)} |" for key, value in row.items()),
        "",
        "## Hasil aktual etl_monitoring.batch_runs",
        "",
        "RSS proses Python dalam MiB diukur setelah extract, setelah COPY, dan di akhir batch. "
        "Tes ini menggunakan SAVEPOINT di dalam transaksi uji.",
        "",
    ])
    lines.extend(batch_summary(row, batches))
    expected = row.get("total_batches")
    valid_batches = (
        expected == len(batches)
        and all(b["batch_number"] == n and b["status"] == "SUCCESS"
                for n, b in enumerate(batches, 1))
        and sum(b["row_count"] for b in batches) == row["source_count"]
    )
    lines.extend([
        "",
        "### Finalisasi transfer",
        "",
        "| Batch aktual / rencana | Pemeriksaan batch | Validasi | Partisi | Status akhir | Tahap |",
        "| --- | --- | --- | --- | --- | --- |",
        f"| {len(batches)} / {display(expected)} | {'PASS' if valid_batches else 'FAIL'} | "
        f"{display(row.get('validation_status'))} | {display(row.get('partition_status'))} | "
        f"{row['status']} | {row['current_stage']} |",
    ])
    lines.extend(["", "### Konsistensi batch sebelum pemasangan partisi", ""])
    if balance is None:
        lines.append("Staging untuk transfer ini belum tersedia.")
    else:
        staged, successful = balance
        lines.extend([
            "| COUNT staging | SUM baris SUCCESS | Selisih | Hasil |",
            "| ---: | ---: | ---: | --- |",
            f"| {staged} | {successful} | {staged - successful} | "
            f"{'PASS' if staged == successful else 'FAIL'} |",
        ])
    if batches:
        lines.extend(["", "| " + " | ".join(batches[0]) + " |",
                      "| " + " | ".join(["---"] * len(batches[0])) + " |"])
    for batch in batches:
        lines.append("| " + " | ".join(map(display, batch.values())) + " |")
    lines.extend([
        "",
        "## Pemasangan partisi sebelum rollback",
        "",
        "| Tabel induk | Partisi | Terpasang | Baris terbaca dari induk |",
        "| --- | --- | --- | ---: |",
        f"| bronze_promas.trans_gadai | {partition} | {'Ya' if attached else 'Tidak'} | {rows} |",
        "",
    ])
    with path.open("x", encoding="utf-8") as report:
        report.write("\n".join(lines))
    return path


def batch_summary(row, batches):
    counts = {status: sum(b["status"] == status for b in batches)
              for status in ("SUCCESS", "RUNNING", "FAILED")}
    loaded = sum(b["row_count"] for b in batches if b["status"] == "SUCCESS")
    total = row["source_count"]
    progress = f"{loaded}/{total} ({loaded / total:.2%})" if total else "Tidak berlaku"
    duration = row["duration_seconds"]
    rate = f"{loaded / duration:.2f} baris/detik" if duration else "Tidak tersedia"
    lines = [
        f"- Progres {progress}",
        "- " + ", ".join(f"{n} batch {status}" for status, n in counts.items()),
        f"- Durasi transfer {display(duration)} detik, kecepatan {rate}",
    ]
    measured = [b for b in batches if b["duration_seconds"] is not None]
    if measured:
        times = [b["duration_seconds"] for b in measured]
        slow = max(measured, key=lambda b: b["duration_seconds"])
        parts = {k: slow[k + "_duration_seconds"] for k in ("extract", "load", "transaction")}
        known = {k: v for k, v in parts.items() if v is not None}
        lines.extend([
            f"- Akumulasi durasi batch {sum(times)} detik, minimum {min(times)}, "
            f"maksimum {max(times)}, rata-rata {sum(times)/len(times):.3f} detik",
            f"- Batch terlama #{slow['batch_number']} ({max(times)} detik)",
            "- " + ", ".join(f"{k} {display(v)} detik" for k, v in parts.items()),
        ])
        if known:
            lines.append(f"- Tahap terlama pada batch tersebut {max(known, key=known.get)}")
    return lines


def test_E2E_001_transfer_database():
    settings = load_settings()
    batch_size = get_batch_size(settings)
    start = datetime.now().astimezone()
    with connect_datamart(settings) as db:
        path = None
        released = False
        try:
            with transfer_session(db) as run:
                path, success, failure = exercise_transfer(db, run, settings, batch_size, start)
            released = True
        finally:
            if path is not None:
                with path.open("a", encoding="utf-8") as report:
                    report.write("\n## Advisory lock trans_gadai\n\n")
                    report.write("- Pengambilan lock berhasil sebelum membuka MySQL.\n")
                    result = "berhasil" if released else "gagal"
                    report.write(f"- Pelepasan lock setelah pemeriksaan sisa data {result}.\n")
                    outcome = "PASS" if success and released else "FAIL"
                    report.write(f"\n**Hasil transfer dan pembersihan - {outcome}**\n")
        if failure is not None:
            raise failure
        assert success, f"Periksa hasil transfer dan rollback di {path}"


def exercise_transfer(db, run, settings, batch_size, start):
    """Jaga lock selama pengambilan bukti, rollback, dan pemeriksaan sisa data."""
    with stage(logger, "Pemeriksaan awal PostgreSQL"):
        day = db.execute("SELECT CURRENT_DATE").fetchone()[0]
        partition = "bronze_promas." + partition_name(day)
        before = database_state(db, partition)
    # SELECT awal membuka transaksi luar. Setiap transaksi di transfer() memakai savepoint.
    batch_id = uuid4()
    failure = None
    matches = False
    balance = None
    finalize = pipeline.finalize

    def check_before_finalize(connection, transfer_run, date, timed):
        nonlocal balance
        balance = batch_balance(connection, batch_id)
        return finalize(connection, transfer_run, date, timed)

    try:
        try:
            preparation = "Koneksi MySQL"
            with connect_mysql(database_config(settings, "MYSQL")) as mysql:
                preparation = "Snapshot MySQL"
                source = open_snapshot(mysql)
                preparation = "Pembuatan monitoring"
                with patch.object(pipeline, "finalize", check_before_finalize):
                    _, matches = run(source, day, batch_size=batch_size, batch_id=batch_id)
        except Exception as error:
            # Ambil bukti sebelum rollback, lalu teruskan kesalahan asli setelah laporan ditutup.
            failure = error
        with stage(logger, "Pembacaan hasil transfer"):
            with db.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    "SELECT * FROM etl_monitoring.monitoring WHERE batch_id = %s", (batch_id,)
                )
                row = cursor.fetchone()
                if row is None and failure is not None:
                    row = dict(id=None, batch_id=batch_id, status="FAILED", current_stage=preparation,
                               error_message=safe_error(failure), duration_seconds=None,
                               source_count=None, source_sum=None, destination_count=None,
                               destination_sum=None, count_difference=None, sum_difference=None)
                cursor.execute(
                    """
                    SELECT *
                    FROM etl_monitoring.batch_runs
                    WHERE monitoring_id = %s ORDER BY batch_number
                    """,
                    (row["id"],),
                )
                batches = cursor.fetchall()
            if balance is None and batches:
                balance = batch_balance(db, batch_id)
            attached, rows, total = partition_result(db, partition, batch_id)
        with stage(logger, "Penulisan laporan"):
            path = write_report(start, day, row, batches, partition, attached, rows,
                                settings["MYSQL_DATABASE"], balance)
    finally:
        with stage(logger, "Rollback"):
            db.rollback()

    with stage(logger, "Pemeriksaan sisa data uji"):
        after = database_state(db, partition)
        remaining = db.execute(
            """
            SELECT (SELECT COUNT(*) FROM etl_monitoring.monitoring WHERE batch_id = %s),
                   (SELECT COUNT(*) FROM bronze_promas.trans_gadai WHERE batch_id = %s),
                   (SELECT COUNT(*) FROM etl_monitoring.batch_runs WHERE monitoring_id = %s)
            """,
            (batch_id, batch_id, row["id"]),
        ).fetchone()
        cleaned = before == after and remaining == (0, 0, 0)
    logger.log(logging.INFO if cleaned else logging.ERROR,
               "Pembersihan %s | Sisa monitoring %s, trans_gadai %s, batch_runs %s",
               "berhasil" if cleaned else "gagal", *remaining)
    success = (
        failure is None and matches and attached
        and row["status"] == row["validation_status"] == row["partition_status"] == "SUCCESS"
        and row["current_stage"] == "COMPLETED" and row["finished_at"] >= row["started_at"]
        and row["total_batches"] == len(batches) and row["batch_size"] == batch_size
        and balance == (rows, rows)
        and rows == sum(batch["row_count"] for batch in batches)
        and all(
            batch["monitoring_id"] == row["id"] and batch["batch_number"] == number
            and batch["status"] == "SUCCESS" and batch["error_message"] is None
            and batch["current_stage"] == "COMPLETED"
            and (batch["finished_at"] is None or batch["finished_at"] >= batch["started_at"])
            and 1 <= batch["row_count"] <= batch_size
            for number, batch in enumerate(batches, 1)
        )
        and rows == row["source_count"] == row["destination_count"]
        and total == row["source_sum"] == row["destination_sum"]
        and cleaned
    )
    with stage(logger, "Penulisan hasil pembersihan"):
        with path.open("a", encoding="utf-8") as report:
            report.write("\n## Kondisi database setelah rollback\n\n")
            report.write("| Objek | Sebelum tes | Sesudah rollback |\n| --- | --- | --- |\n")
            labels = ("Baris monitoring", "Baris batch_runs", "Baris tabel induk", "Tabel staging", partition)
            for label, old, new in zip(labels, before, after):
                report.write(f"| {label} | {display(old)} | {display(new)} |\n")
            report.write(f"\nSisa baris UUID uji di monitoring {remaining[0]}, di tabel induk {remaining[1]}.\n")
            report.write(f"\nSisa baris batch_runs untuk monitoring_id {row['id']} — {remaining[2]}.\n")
    return path, success, failure
