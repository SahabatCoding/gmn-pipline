"""Baca outstanding gadai per batch pada satu snapshot MySQL, tanpa menulis tujuan."""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import psutil

from etl.extract.snapshot import open_snapshot

logger = logging.getLogger(__name__)
SQL_PATH = Path(__file__).resolve().parents[2] / "sql/mysql/outstanding_gadai.sql"

# Kontrak independen dari metadata cursor, sesuai urutan bisnis tahap 11.
COLUMNS = tuple("""
idGadai produk kodeOutlet namaOutlet kodeCabang namaCabang kodeWilayah namaWilayah
namaArea noSbg noCif namaCustomer noKtp tempatLahir tanggalLahir jenisKelamin
statusPernikahan pekerjaan sumberDana pekerjaanPasangan alamatKtp rtKtp rwKtp
namakelurahan namaKecamatan namaKabupaten namaProvinsi kodepos alamatDomisili rtDomisili
rwDomisili kelurahanDomisili kecamatanDomisili kabupatenDomisili provinsiDomisili
kodePosDomisili noHp namaSektorEkonomi tanggalCair tglJatuhTempo tglJatuhTempoCicilan
angsuranKe ovd tenor rateFlat ltv pokokAwal saldoPokok bungaPinjaman saldoBunga
biayaAdmin bankFunding idJf namaPendana rateJf porsiJf statusPinjaman totalTaksiran
sumBeratBersih avgKarat stle namaTujuanTransaksi statusAplikasi idAsalJaminan telepon
adminPenjualanHutang jumlahBarang namaJaminan karat beratKotor beratBersih stleBuyback
noWhatsApp noEmergency PemilikNoEmergency titipanPokok bungaAngsuran saldoPokokReal
""".split())
POKOK = COLUMNS.index("pokokAwal")


@dataclass(frozen=True)
class Batch:
    number: int
    count: int
    cumulative: int
    fetch_seconds: float
    rss_mb: float


@dataclass(frozen=True)
class Result:
    day: date
    source_count: int
    source_sum: Decimal | None
    count: int
    total: Decimal | None
    aggregate_seconds: float
    execute_seconds: float
    first_row_seconds: float | None
    elapsed: float
    peak_rss_mb: float

    @property
    def rows_per_second(self):
        return self.count / self.elapsed if self.elapsed else 0.0


def position_day(value, zone=None):
    """Zona bisnis diberikan pemanggil. Tanggal manual tidak mengikuti jam server."""
    if value is None or value == "":
        if zone is None:
            raise ValueError("Zona waktu bisnis wajib untuk H-1")
        return datetime.now(zone).date() - timedelta(days=1)
    if type(value) is date:
        return value
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError("Tanggal harus YYYY-MM-DD")
    return date.fromisoformat(value)


def read_sql():
    return SQL_PATH.read_text(encoding="utf-8").strip().removesuffix(";")


def _stream(cursor, size, consume, started, expected):
    """Pertahankan baris pertama agar pengukuran latensi tidak mengubah isi batch."""
    process = psutil.Process()
    peak = process.memory_info().rss / 1024**2
    count = number = 0
    total = None
    fetch_start = perf_counter()
    first = cursor.fetchone()
    latency = None if first is None else perf_counter() - started
    logger.info("Waktu baris pertama (detik): %s", latency)
    while True:
        if first is not None:
            rows = [first]
            first = None
            if size > 1:
                rows.extend(cursor.fetchmany(size - 1))
        else:
            rows = cursor.fetchmany(size)
        duration = perf_counter() - fetch_start
        # Driver dapat mengembalikan sisa buffer setelah koneksi putus.
        # Jangan teruskan batch terpotong ke pemanggil yang melakukan COMMIT.
        if len(rows) != min(size, expected - count):
            raise ValueError("COUNT atau SUM berbeda: ukuran batch tidak sesuai snapshot")
        if not rows:
            break
        for row in rows:
            if len(row) != len(COLUMNS) or type(row[0]) is not int:
                raise ValueError("Struktur baris atau idGadai tidak valid")
            if row[POKOK] is not None:
                value = Decimal(str(row[POKOK]))
                total = value if total is None else total + value
        del row
        number += 1
        count += len(rows)
        rss = process.memory_info().rss / 1024**2
        peak = max(peak, rss)
        info = Batch(number, len(rows), count, duration, rss)
        logger.info("Batch %d | %d baris | total %d | fetch %.4f s | RSS %.2f MB",
                    number, len(rows), count, duration, rss)
        if consume(rows, info) is False:
            raise InterruptedError("Extract dihentikan pemanggil")
        del rows
        fetch_start = perf_counter()
    return count, total, latency, peak


def extract(connect, consume, *, batch_size, as_of_date=None, zone=None):
    """Miliki satu koneksi baru dari connect(). consume(rows, info) dapat berhenti dengan False."""
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("Ukuran batch harus bilangan bulat positif")
    day = position_day(as_of_date, zone)
    query = read_sql()
    stage = "koneksi"
    start = perf_counter()
    try:
        with connect() as db:
            stage = "snapshot"
            cursor = open_snapshot(db)
            try:
                cursor.execute("SET @tanggalNext := %s", (day,))
                stage = "agregasi"
                logger.info("Agregasi outstanding mulai | tanggal %s", day)
                mark = perf_counter()
                cursor.execute("SELECT COUNT(*) AS source_count, SUM(q.pokokAwal) AS source_sum "
                               f"FROM (\n{query}\n) AS q")
                expected, raw_sum = cursor.fetchone()
                if cursor.fetchone() is not None:
                    raise ValueError("Agregat harus menghasilkan satu baris")
                source_sum = None if raw_sum is None else Decimal(str(raw_sum))
                aggregate_time = perf_counter() - mark
                logger.info("Agregasi selesai %.4f s | COUNT %s | SUM %s",
                            aggregate_time, expected, source_sum)
                stage = "SELECT detail"
                logger.info("SELECT detail mulai")
                mark = perf_counter()
                cursor.execute(query)
                execute_time = perf_counter() - mark
                logger.info("SELECT detail selesai %.4f s", execute_time)
                if tuple(cursor.column_names) != COLUMNS:
                    raise ValueError("Alias atau urutan 78 kolom tidak sesuai")
                stage = "fetch"
                count, total, latency, peak = _stream(cursor, batch_size, consume, mark, expected)
                stage = "rekonsiliasi"
                delta = None if source_sum is None or total is None else source_sum - total
                logger.info("Detail COUNT %s SUM %s | selisih COUNT %s SUM %s",
                            count, total, expected - count, delta)
                if (expected, source_sum) != (count, total):
                    raise ValueError("COUNT atau SUM pokokAwal berbeda")
            except BaseException:
                # Penutupan sesi membatalkan snapshot jika koneksi sudah putus.
                # Jangan timpa penyebab awal dengan error hasil yang belum dibaca.
                for cleanup in (db.rollback, cursor.close):
                    try:
                        cleanup()
                    except Exception as error:
                        logger.warning("Pembersihan sesi MySQL gagal (%s)", type(error).__name__)
                raise
            else:
                cursor.close()
                db.rollback()
    except Exception as exc:
        logger.error("Extract gagal pada %s (%s, kode %s)", stage, type(exc).__name__,
                     getattr(exc, "errno", None))
        raise
    result = Result(day, expected, source_sum, count, total, aggregate_time,
                    execute_time, latency, perf_counter() - start, peak)
    logger.info("Extract selesai %.3f s | %.1f baris/s | RSS maks %.2f MB",
                result.elapsed, result.rows_per_second, peak)
    return result
