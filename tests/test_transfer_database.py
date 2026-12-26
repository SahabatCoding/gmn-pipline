import logging
from datetime import datetime
from pathlib import Path

from psycopg.rows import dict_row

from etl.config import database_config, get_batch_size, load_settings
from etl.connections import connect_mysql
from etl.monitoring.destination import connect_datamart
from etl.staging.destination import partition_name
from etl.staging.progress import stage
from etl.staging.service import transfer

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
        ), COUNT(*), COUNT("noSbg"), SUM("nilaiPinjaman")::numeric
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


def write_report(start, day, row, batches, partition, attached, rows):
    directory = Path(__file__).resolve().parents[1] / "report"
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
        "Sumber MySQL `trans_gadai` dan tujuan PostgreSQL "
        "`datamart_dev.bronze_promas.staging_trans_gadai` sebelum pemasangan partisi.",
        "",
        "| Metrik | MySQL | PostgreSQL | Selisih sumber − tujuan |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, label in (("count", "COUNT(noSbg)"), ("sum", "SUM(nilaiPinjaman)")):
        lines.append(
            f"| {label} | {display(row['source_' + key])} | "
            f"{display(row['destination_' + key])} | {display(row[key + '_difference'])} |"
        )
    lines.extend([
        "",
        "## Baris aktual etl_monitoring.monitoring",
        "",
        "| " + " | ".join(row) + " |",
        "| " + " | ".join(["---"] * len(row)) + " |",
        "| " + " | ".join(map(display, row.values())) + " |",
        "",
        "Kolom status di atas adalah nilai tersimpan di tabel monitoring.",
        "",
        "## Hasil aktual etl_monitoring.batch_runs",
        "",
        "memory_mb adalah RSS proses Python dalam MiB. Durasi mencakup extract dan COPY "
        "hingga transaksi batch selesai. Tes ini menggunakan savepoint di dalam transaksi uji.",
        "",
        "| id | monitoring_id | batch_number | row_count | duration_seconds | memory_mb | status | error_message | created_at |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |",
    ])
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


def test_transfer_database():
    settings = load_settings()
    batch_size = get_batch_size(settings)
    start = datetime.now().astimezone()
    with connect_datamart(settings) as db:
        with stage(logger, "Pemeriksaan awal PostgreSQL"):
            day = db.execute("SELECT CURRENT_DATE").fetchone()[0]
            partition = "bronze_promas." + partition_name(day)
            before = database_state(db, partition)
        # The initial SELECT starts an outer transaction. transfer() uses a savepoint.
        try:
            with connect_mysql(database_config(settings, "MYSQL")) as mysql:
                with stage(logger, "Pembukaan snapshot MySQL"):
                    mysql.start_transaction(consistent_snapshot=True, isolation_level="REPEATABLE READ")
                source = mysql.cursor(buffered=False)
                batch_id, matches = transfer(source, db, day, batch_size=batch_size)
            with stage(logger, "Pembacaan hasil transfer"):
                with db.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(
                        "SELECT * FROM etl_monitoring.monitoring WHERE batch_id = %s", (batch_id,)
                    )
                    row = cursor.fetchone()
                    cursor.execute(
                        """
                        SELECT id, monitoring_id, batch_number, row_count, duration_seconds,
                               memory_mb, status, error_message, created_at
                        FROM etl_monitoring.batch_runs
                        WHERE monitoring_id = %s ORDER BY batch_number
                        """,
                        (row["id"],),
                    )
                    batches = cursor.fetchall()
                attached, rows, count, total = partition_result(db, partition, batch_id)
            with stage(logger, "Penulisan laporan"):
                path = write_report(start, day, row, batches, partition, attached, rows)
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
            matches and attached and rows == sum(batch["row_count"] for batch in batches)
            and all(
                batch["monitoring_id"] == row["id"] and batch["batch_number"] == number
                and batch["status"] == "SUCCESS" and batch["error_message"] is None
                and 1 <= batch["row_count"] <= batch_size
                for number, batch in enumerate(batches, 1)
            )
            and count == row["source_count"] == row["destination_count"]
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
                report.write(f"\n**Hasil transfer dan pembersihan — {'PASS' if success else 'FAIL'}**\n")
        assert success, f"Periksa hasil transfer dan rollback di {path}"
