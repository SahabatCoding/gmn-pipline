"""Uji alur outstanding sampai staging menggunakan dua database sementara lokal."""

from decimal import Decimal

import mysql.connector as mysql_connector
import psycopg
import pytest

from etl.pipelines import outstanding_gadai as pipeline
from tests.support.outstanding_mysql import DAY, LATER, loans, temporary_mysql

pytestmark = [pytest.mark.integration, pytest.mark.critical, pytest.mark.e2e]
CUSTOMER = "Uji Ω\tbaris\nIndonesia"
ADDRESS = "Jalan uji " * 20


@pytest.fixture
def mysql(extract_record):
    with temporary_mysql(extract_record) as connect:
        yield connect


def seed(connect, amounts):
    if not amounts:
        return
    with connect() as db, db.cursor() as cursor:
        loans(cursor, amounts)
        cursor.execute("UPDATE tblcustomer SET namaCustomer=%s, alamatKtp=%s, noKtp='00123'",
                       (CUSTOMER, ADDRESS))
        cursor.execute("UPDATE trans_gadai SET tglJatuhTempo=%s, rateFlat=1.25", (LATER,))
        db.commit()


def check_rows(other, batch, amounts):
    """Gunakan cursor server dan satu baris kontrol per ID, tanpa menumpuk hasil."""
    with other.transaction(), other.cursor(name="control_rows") as reader:
        reader.itersize = 200
        reader.execute('SELECT * FROM bronze_promas.staging_outstanding_gadai ORDER BY "idGadai"')
        names = [col.name for col in reader.description]
        assert len(names) == 80
        for key, (actual, amount) in enumerate(zip(reader, amounts, strict=True), 1):
            nominal = None if amount is None else Decimal(str(amount))
            expected = dict.fromkeys(names)
            expected.update(
                batch_id=batch, as_of_date=DAY, idGadai=key, produk="A", noSbg=f"TEST{key:06d}",
                noCif="00001", namaCustomer=CUSTOMER, noKtp="00123", alamatKtp=ADDRESS,
                alamatDomisili=ADDRESS, tanggalCair=DAY, tglJatuhTempo=LATER,
                tglJatuhTempoCicilan=LATER, angsuranKe=1, ovd=-1, rateFlat=1.25,
                ltv=None if nominal is None else round(float(nominal) / 100, 2),
                pokokAwal=nominal, saldoPokok=nominal, saldoPokokReal=nominal,
                totalTaksiran=Decimal(10000), statusPinjaman="Aktif", bungaAngsuran=Decimal(0),
            )
            assert dict(zip(names, actual)) == expected


def run_transfer(mysql, pg, record, amounts, size):
    db, other, batch = pg
    seed(mysql, amounts)
    total = sum((Decimal(str(x)) for x in amounts if x is not None), Decimal(0))
    if all(x is None for x in amounts):
        total = None
    record(f"Kontrol COUNT {len(amounts)}, SUM {total}, ukuran batch {size}.")
    sizes = []

    def observe(info):
        item = info.source
        sizes.append(item.count)
        assert item.number == len(sizes)
        assert info.copy_seconds >= 0 and info.commit_seconds >= 0
        assert info.rss_mb > 0 and item.rss_mb > 0
        record(f"Batch {item.number} · {item.count} baris, kumulatif {item.cumulative} · "
               f"fetch {item.fetch_seconds:.6f} s · COPY {info.copy_seconds:.6f} s · "
               f"COMMIT {info.commit_seconds:.6f} s · RSS extract {item.rss_mb:.2f} MB · "
               f"RSS load {info.rss_mb:.2f} MB.")
        if len(amounts) == 1000:
            assert other.execute("SELECT COUNT(*) FROM bronze_promas.staging_outstanding_gadai"
                                 ).fetchone() == (item.cumulative,)

    result = pipeline.transfer(lambda: mysql(reader=True), lambda: db, batch,
                               batch_size=size, as_of_date=DAY, on_batch=observe)
    src, dest = result.source, result.destination
    delta = None if src.source_sum is None or dest.total is None else src.source_sum - dest.total
    record(f"MySQL ({src.source_count}, {src.source_sum}), staging ({dest.count}, {dest.total}), "
           f"selisih COUNT {src.source_count - dest.count}, SUM {delta}, metadata salah {dest.invalid_rows}.")
    record(f"Agregasi {src.aggregate_seconds:.6f} s · SELECT {src.execute_seconds:.6f} s · "
           f"fetch {result.fetch_seconds:.6f} s · COPY {result.copy_seconds:.6f} s · "
           f"COMMIT {result.commit_seconds:.6f} s · total {result.elapsed:.6f} s · "
           f"{result.rows_per_second:.1f} baris/s · RSS maks {result.peak_rss_mb:.2f} MB.")
    assert db.closed
    assert src.day == DAY
    assert (src.source_count, src.source_sum) == (dest.count, dest.total) == (len(amounts), total)
    assert dest.invalid_rows == 0
    assert sizes == [min(size, len(amounts) - offset) for offset in range(0, len(amounts), size)]
    assert result.batches == len(sizes)
    assert result.elapsed >= result.fetch_seconds + result.copy_seconds + result.commit_seconds
    assert other.execute("SELECT count(*) FROM bronze_promas.outstanding_gadai").fetchone() == (0,)
    check_rows(other, batch, amounts)
    record(f"Seluruh 80 kolom cocok untuk {len(amounts)} baris. Induk kosong.")


@pytest.mark.parametrize("count,size", [(100, 100), (1000, 300)])
def test_OST_001_transfer(mysql, outstanding_pg, extract_record, count, size):
    run_transfer(mysql, outstanding_pg, extract_record, range(1, count + 1), size)


@pytest.mark.parametrize("amounts", [[], [None, None], [None, 0], [None, 12.125, 1.25, 0]])
def test_OST_002_amounts(mysql, outstanding_pg, extract_record, amounts):
    run_transfer(mysql, outstanding_pg, extract_record, amounts, 2)


@pytest.mark.performance
@pytest.mark.parametrize("size", [1000, 5000, 10000])
def test_OST_003_performance(mysql, outstanding_pg, extract_record, size):
    run_transfer(mysql, outstanding_pg, extract_record, range(1, 10001), size)


def test_OST_004_fourth_copy_fails(mysql, outstanding_pg, extract_record, caplog):
    db, other, batch = outstanding_pg
    seed(mysql, range(1, 5001))
    commits = []

    def after_commit(info):
        commits.append(info.source.number)
        if len(commits) == 3:
            # Tolak penambahan berikutnya tanpa mengubah tiga batch yang sudah commit.
            other.execute("""ALTER TABLE bronze_promas.staging_outstanding_gadai
                             ADD CONSTRAINT reject_new CHECK (false) NOT VALID""")

    with pytest.raises(psycopg.errors.CheckViolation):
        pipeline.transfer(lambda: mysql(reader=True), lambda: db, batch,
                          batch_size=1000, as_of_date=DAY, on_batch=after_commit)
    assert commits == [1, 2, 3]
    assert "ROLLBACK batch terkonfirmasi" in caplog.text
    assert "Staging tervalidasi" not in caplog.text
    assert other.execute("SELECT COUNT(*) FROM bronze_promas.staging_outstanding_gadai").fetchone() == (3000,)
    extract_record("COPY keempat gagal. Rollback terkonfirmasi dan 3.000 baris tetap terlihat.")


def test_OST_005_extract_interrupted(mysql, outstanding_pg, extract_record, caplog):
    db, other, batch = outstanding_pg
    seed(mysql, [1, 2, 3, 4])
    readers = []

    def connect():
        reader = mysql(reader=True)
        readers.append(reader)
        return reader

    def interrupt(info):
        assert info.source.number == 1
        readers[0].close()

    with pytest.raises((mysql_connector.Error, ValueError)) as failure:
        pipeline.transfer(connect, lambda: db, batch, batch_size=2, as_of_date=DAY, on_batch=interrupt)
    if isinstance(failure.value, ValueError):
        assert "ukuran batch" in str(failure.value)
    assert db.closed and len(readers) == 1
    assert "Staging tervalidasi" not in caplog.text
    assert other.execute("SELECT COUNT(*) FROM bronze_promas.staging_outstanding_gadai").fetchone() == (2,)
    extract_record("Sesi MySQL terputus setelah commit pertama. Dua baris tetap terlihat.")
