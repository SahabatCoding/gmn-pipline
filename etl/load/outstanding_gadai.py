"""Siapkan staging outstanding dan simpan satu transaksi mandiri per batch."""

import logging
from decimal import Decimal
from time import perf_counter

from psycopg import sql
from psycopg.pq import TransactionStatus

from etl.extract.outstanding_gadai import COLUMNS

logger = logging.getLogger(__name__)
FIELDS = ("batch_id", "as_of_date", *COLUMNS)
COPY = sql.SQL("COPY bronze_promas.staging_outstanding_gadai ({}) FROM STDIN").format(
    sql.SQL(", ").join(map(sql.Identifier, FIELDS))
)

# pg_catalog.format_type menyertakan panjang varchar serta presisi jika ditetapkan.
TYPES = {
    "uuid": "batch_id",
    "date": "as_of_date tanggalLahir tanggalCair tglJatuhTempo tglJatuhTempoCicilan",
    "integer": "idGadai rtKtp rwKtp rtDomisili rwDomisili angsuranKe ovd tenor idJf idAsalJaminan jumlahBarang",
    "character varying(20)": "produk noSbg noKtp",
    "character varying(10)": "kodeOutlet kodeCabang",
    "character varying(100)": "namaOutlet namaCabang namaArea sumberDana namaTujuanTransaksi",
    "character varying(50)": "kodeWilayah statusAplikasi PemilikNoEmergency",
    "character varying(150)": "namaWilayah namakelurahan namaKecamatan namaKabupaten namaProvinsi kelurahanDomisili kecamatanDomisili kabupatenDomisili provinsiDomisili namaSektorEkonomi",
    "character varying(25)": "noCif",
    "character varying(200)": "namaCustomer bankFunding namaPendana",
    "character varying(60)": "tempatLahir",
    "text": "jenisKelamin statusPernikahan alamatKtp alamatDomisili statusPinjaman namaJaminan beratKotor",
    "character varying(250)": "pekerjaan pekerjaanPasangan",
    "character varying(5)": "kodepos kodePosDomisili",
    "character varying(16)": "noHp telepon",
    "double precision": "rateFlat ltv rateJf porsiJf sumBeratBersih avgKarat",
    "numeric": "pokokAwal saldoPokok bungaPinjaman saldoBunga biayaAdmin totalTaksiran stle adminPenjualanHutang stleBuyback titipanPokok bungaAngsuran saldoPokokReal",
    "character varying(255)": "karat beratBersih",
    "character varying(14)": "noWhatsApp noEmergency",
}
BY_NAME = {name: kind for kind, names in TYPES.items() for name in names.split()}
REQUIRED = {"batch_id", "as_of_date", "idGadai", "tanggalCair", "statusPinjaman"}
NUMERIC = tuple(i for i, name in enumerate(COLUMNS) if BY_NAME[name] == "numeric")


class UnconfirmedBatch(RuntimeError):
    """Status akhir belum diketahui. Jangan ulangi COPY secara otomatis."""


def require_idle(db):
    if db.autocommit or db.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Load memerlukan koneksi tanpa transaksi luar dan autocommit nonaktif")


def create_staging(db, day):
    require_idle(db)
    with db.transaction():
        parent, staging, named = db.execute("""
            SELECT to_regclass('bronze_promas.outstanding_gadai'),
                   to_regclass('bronze_promas.staging_outstanding_gadai'),
                   to_regclass(%s)
        """, (f"bronze_promas.outstanding_gadai_{day:%Y%m%d}",)).fetchone()
        if not parent:
            raise ValueError("Induk outstanding_gadai tidak tersedia")
        if staging:
            raise ValueError("Staging outstanding_gadai masih ada")
        partition, occupied = db.execute("""
            SELECT pg_get_partkeydef('bronze_promas.outstanding_gadai'::regclass),
                   EXISTS (
                       SELECT FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                       WHERE i.inhparent = 'bronze_promas.outstanding_gadai'::regclass
                       AND strpos(pg_get_expr(c.relpartbound, c.oid), quote_literal(%s::date)) > 0
                   )
        """, (day,)).fetchone()
        if named or occupied:
            raise ValueError(f"Partisi outstanding_gadai tanggal {day} sudah ada")
        actual = db.execute("""
            SELECT attname, format_type(atttypid, atttypmod), attnotnull
            FROM pg_attribute WHERE attrelid = 'bronze_promas.outstanding_gadai'::regclass
              AND attnum > 0 AND NOT attisdropped ORDER BY attnum
        """).fetchall()
        expected = [(name, BY_NAME[name], name in REQUIRED) for name in FIELDS]
        if partition != "LIST (as_of_date)" or len(actual) != 80 or actual != expected:
            raise ValueError("Kontrak 80 kolom atau partisi outstanding_gadai tidak sesuai")
        db.execute("""
            CREATE TABLE bronze_promas.staging_outstanding_gadai
            (LIKE bronze_promas.outstanding_gadai INCLUDING ALL)
        """)


def copy_batch(db, batch_id, day, rows):
    """Kembalikan waktu COPY dan COMMIT hanya setelah transaksi terkonfirmasi."""
    require_idle(db)
    start = perf_counter()
    try:
        with db.cursor() as cursor, cursor.copy(COPY) as stream:
            for row in rows:
                if len(row) != len(COLUMNS):
                    raise ValueError("Baris outstanding harus memiliki 78 kolom")
                values = list(row)
                for i in NUMERIC:
                    if values[i] is not None:
                        values[i] = Decimal(str(values[i]))
                stream.write_row((batch_id, day, *values))
    except BaseException:
        try:
            db.rollback()
            if db.closed or db.info.transaction_status != TransactionStatus.IDLE:
                raise RuntimeError("Sesi tidak kembali idle")
        except BaseException as error:
            logger.error("ROLLBACK batch belum terkonfirmasi")
            raise UnconfirmedBatch("ROLLBACK belum terkonfirmasi") from error
        logger.warning("COPY gagal, ROLLBACK batch terkonfirmasi")
        raise

    copied = perf_counter()
    try:
        db.commit()
    except BaseException as error:
        logger.error("COMMIT batch belum terkonfirmasi")
        raise UnconfirmedBatch("COMMIT belum terkonfirmasi") from error
    return copied - start, perf_counter() - copied
