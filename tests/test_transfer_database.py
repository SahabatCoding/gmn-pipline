from datetime import datetime
from pathlib import Path

from psycopg.rows import dict_row

from etl.config import database_config, load_settings
from etl.connections import connect_mysql
from etl.monitoring.destination import connect_datamart
from etl.staging.destination import partition_name
from etl.staging.service import transfer


def database_state(db, partition):
    return db.execute(
        """
        SELECT (SELECT COUNT(*) FROM etl_monitoring.monitoring),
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
        "## Performa per batch",
        "",
        "> Tabel `batch_run` belum dibuat. Laporan dari tabel tersebut akan ditambahkan "
        "setelah tahap implementasinya selesai. Angka di bawah ini diukur langsung oleh Python.",
        "",
        "RAM menunjukkan RSS proses Python sesudah pembacaan dan sesudah insert.",
        "",
        "| Batch | Baris | RAM extract (MiB) | RAM load (MiB) | Durasi (detik) |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ])
    for number, batch in enumerate(batches, 1):
        lines.append(
            f"| {number} | {batch.row_count} | {batch.extract_mib:.3f} | "
            f"{batch.load_mib:.3f} | {batch.duration_seconds:.6f} |"
        )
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
    start = datetime.now().astimezone()
    batches = []
    with connect_datamart(settings) as db:
        day = db.execute("SELECT CURRENT_DATE").fetchone()[0]
        partition = "bronze_promas." + partition_name(day)
        before = database_state(db, partition)
        # The initial SELECT starts an outer transaction. transfer() uses a savepoint.
        try:
            with connect_mysql(database_config(settings, "MYSQL")) as mysql:
                mysql.start_transaction(consistent_snapshot=True, isolation_level="REPEATABLE READ")
                source = mysql.cursor(buffered=False)
                batch_id, matches = transfer(source, db, day, batches.append)
            with db.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    "SELECT * FROM etl_monitoring.monitoring WHERE batch_id = %s", (batch_id,)
                )
                row = cursor.fetchone()
            attached, rows, count, total = partition_result(db, partition, batch_id)
            path = write_report(start, day, row, batches, partition, attached, rows)
        finally:
            db.rollback()

        after = database_state(db, partition)
        remaining = db.execute(
            """
            SELECT (SELECT COUNT(*) FROM etl_monitoring.monitoring WHERE batch_id = %s),
                   (SELECT COUNT(*) FROM bronze_promas.trans_gadai WHERE batch_id = %s)
            """,
            (batch_id, batch_id),
        ).fetchone()
        cleaned = before == after and remaining == (0, 0)
        success = (
            matches and attached and rows == sum(batch.row_count for batch in batches)
            and count == row["source_count"] == row["destination_count"]
            and total == row["source_sum"] == row["destination_sum"]
            and cleaned
        )
        with path.open("a", encoding="utf-8") as report:
            report.write("\n## Kondisi database setelah rollback\n\n")
            report.write("| Objek | Sebelum tes | Sesudah rollback |\n| --- | --- | --- |\n")
            labels = ("Baris monitoring", "Baris tabel induk", "Tabel staging", partition)
            for label, old, new in zip(labels, before, after):
                report.write(f"| {label} | {display(old)} | {display(new)} |\n")
            report.write(f"\nSisa baris UUID uji di monitoring {remaining[0]}, di tabel induk {remaining[1]}.\n")
            report.write(f"\n**Hasil transfer dan pembersihan — {'PASS' if success else 'FAIL'}**\n")
        assert success, f"Periksa hasil transfer dan rollback di {path}"
