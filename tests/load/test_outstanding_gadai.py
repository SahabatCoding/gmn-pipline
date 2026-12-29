"""Kontrak PostgreSQL outstanding gadai. Seluruh DDL dan data ada di database sementara."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from tests.helpers import DAY, apply_schema

pytestmark = [pytest.mark.integration, pytest.mark.critical]

PARENT = "bronze_promas.outstanding_gadai"
STAGING = "bronze_promas.staging_outstanding_gadai"
REQUIRED = {"batch_id", "as_of_date", "idGadai", "tanggalCair", "statusPinjaman"}

# Urutan dan tipe dari mapping tahap 11, terpisah dari DDL yang diuji.
COLUMNS = [
    ("batch_id", "uuid"), ("as_of_date", "date"), ("idGadai", "integer"),
    ("produk", "character varying(20)"), ("kodeOutlet", "character varying(10)"),
    ("namaOutlet", "character varying(100)"), ("kodeCabang", "character varying(10)"),
    ("namaCabang", "character varying(100)"), ("kodeWilayah", "character varying(50)"),
    ("namaWilayah", "character varying(150)"), ("namaArea", "character varying(100)"),
    ("noSbg", "character varying(20)"), ("noCif", "character varying(25)"),
    ("namaCustomer", "character varying(200)"), ("noKtp", "character varying(20)"),
    ("tempatLahir", "character varying(60)"), ("tanggalLahir", "date"),
    ("jenisKelamin", "text"), ("statusPernikahan", "text"),
    ("pekerjaan", "character varying(250)"), ("sumberDana", "character varying(100)"),
    ("pekerjaanPasangan", "character varying(250)"), ("alamatKtp", "text"),
    ("rtKtp", "integer"), ("rwKtp", "integer"), ("namakelurahan", "character varying(150)"),
    ("namaKecamatan", "character varying(150)"), ("namaKabupaten", "character varying(150)"),
    ("namaProvinsi", "character varying(150)"), ("kodepos", "character varying(5)"),
    ("alamatDomisili", "text"), ("rtDomisili", "integer"), ("rwDomisili", "integer"),
    ("kelurahanDomisili", "character varying(150)"),
    ("kecamatanDomisili", "character varying(150)"),
    ("kabupatenDomisili", "character varying(150)"),
    ("provinsiDomisili", "character varying(150)"),
    ("kodePosDomisili", "character varying(5)"), ("noHp", "character varying(16)"),
    ("namaSektorEkonomi", "character varying(150)"), ("tanggalCair", "date"),
    ("tglJatuhTempo", "date"), ("tglJatuhTempoCicilan", "date"), ("angsuranKe", "integer"),
    ("ovd", "integer"), ("tenor", "integer"), ("rateFlat", "double precision"),
    ("ltv", "double precision"), ("pokokAwal", "numeric"), ("saldoPokok", "numeric"),
    ("bungaPinjaman", "numeric"), ("saldoBunga", "numeric"), ("biayaAdmin", "numeric"),
    ("bankFunding", "character varying(200)"), ("idJf", "integer"),
    ("namaPendana", "character varying(200)"), ("rateJf", "double precision"),
    ("porsiJf", "double precision"), ("statusPinjaman", "text"), ("totalTaksiran", "numeric"),
    ("sumBeratBersih", "double precision"), ("avgKarat", "double precision"),
    ("stle", "numeric"), ("namaTujuanTransaksi", "character varying(100)"),
    ("statusAplikasi", "character varying(50)"), ("idAsalJaminan", "integer"),
    ("telepon", "character varying(16)"), ("adminPenjualanHutang", "numeric"),
    ("jumlahBarang", "integer"), ("namaJaminan", "text"), ("karat", "character varying(255)"),
    ("beratKotor", "text"), ("beratBersih", "character varying(255)"),
    ("stleBuyback", "numeric"), ("noWhatsApp", "character varying(14)"),
    ("noEmergency", "character varying(14)"), ("PemilikNoEmergency", "character varying(50)"),
    ("titipanPokok", "numeric"), ("bungaAngsuran", "numeric"), ("saldoPokokReal", "numeric"),
]


@pytest.fixture
def snapshot(isolated):
    db, _ = isolated
    apply_schema(db)
    batch = db.execute(
        "INSERT INTO etl_monitoring.monitoring DEFAULT VALUES RETURNING batch_id"
    ).fetchone()[0]
    db.execute("""
        CREATE TABLE bronze_promas.staging_outstanding_gadai
        (LIKE bronze_promas.outstanding_gadai INCLUDING ALL)
    """)
    return db, batch


def attach(db, day=DAY):
    name = "outstanding_gadai_" + day.strftime("%Y%m%d")
    db.execute(sql.SQL("""
        ALTER TABLE bronze_promas.outstanding_gadai
        ATTACH PARTITION bronze_promas.staging_outstanding_gadai FOR VALUES IN ({})
    """).format(sql.Literal(day)))
    db.execute(sql.SQL("ALTER TABLE bronze_promas.staging_outstanding_gadai RENAME TO {}")
               .format(sql.Identifier(name)))
    return "bronze_promas." + name


def insert(db, table, batch, key, day=DAY, sbg=None):
    db.execute(sql.SQL("""
        INSERT INTO {} (batch_id, as_of_date, "idGadai", "tanggalCair", "statusPinjaman", "noSbg")
        VALUES (%s, %s, %s, %s, 'Aktif', %s)
    """).format(sql.Identifier(*table.split("."))), (batch, day, key, DAY, sbg))


def totals(db, table, batch):
    return db.execute(sql.SQL("""
        SELECT COUNT(*), SUM("pokokAwal") FROM {} WHERE batch_id = %s AND as_of_date = %s
    """).format(sql.Identifier(*table.split("."))), (batch, DAY)).fetchone()


def test_OSG_001_catalog(snapshot):
    db, _ = snapshot
    expected = [(name, kind, name in REQUIRED) for name, kind in COLUMNS]
    assert len(expected) == 80
    for table in (PARENT, STAGING):
        actual = db.execute("""
            SELECT attname, format_type(atttypid, atttypmod), attnotnull
            FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped
            ORDER BY attnum
        """, (table,)).fetchall()
        assert actual == expected
    assert db.execute("SELECT pg_get_partkeydef(%s::regclass)", (PARENT,)).fetchone() == (
        "LIST (as_of_date)",
    )
    keys = db.execute("""
        SELECT contype::text, pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid = %s::regclass AND contype IN ('p','f')
    """, (PARENT,)).fetchall()
    assert dict(keys) == {
        "p": 'PRIMARY KEY (as_of_date, "idGadai")',
        "f": "FOREIGN KEY (batch_id) REFERENCES etl_monitoring.monitoring(batch_id)",
    }


def test_OSG_002_reapply_schema(snapshot):
    db, batch = snapshot
    attach(db)
    insert(db, PARENT, batch, 10)
    db.execute(sql.SQL("""
        CREATE TABLE bronze_promas.trans_gadai_test PARTITION OF bronze_promas.trans_gadai
        FOR VALUES IN ({})
    """).format(sql.Literal(DAY)))
    db.execute('INSERT INTO bronze_promas.trans_gadai (batch_id, as_of_date, "idGadai") '
               'VALUES (%s, %s, 11)', (batch, DAY))
    db.commit()
    apply_schema(db)
    for table, key in [(PARENT, 10), ("bronze_promas.trans_gadai", 11)]:
        assert db.execute(sql.SQL('SELECT batch_id, as_of_date, "idGadai" FROM {}')
                          .format(sql.Identifier(*table.split(".")))).fetchall() == [(batch, DAY, key)]


def synthetic_row(batch, key, amount):
    values = {"integer": key, "numeric": Decimal("98765432109876543210.123456"),
              "date": DAY, "double precision": 1.25}
    row = {name: values.get(kind, str(key)) for name, kind in COLUMNS}
    row.update(batch_id=batch, as_of_date=DAY, idGadai=key, pokokAwal=Decimal(amount),
               statusPinjaman="Aktif", ovd=-5, alamatKtp="Alamat uji " * 500,
               noSbg=f"00{key}", noCif="00001", noKtp="00123", kodepos="00100",
               noHp="00876", tanggalLahir=None, saldoPokokReal=Decimal("32.125"))
    return tuple(row.values())


def test_OSG_003_attach_snapshot(snapshot):
    db, batch = snapshot
    rows = [synthetic_row(batch, 1, "1000000.25"), synthetic_row(batch, 2, "2500000.50")]
    with db.cursor().copy("COPY bronze_promas.staging_outstanding_gadai FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)
    before = totals(db, STAGING, batch)
    assert before == (2, Decimal("3500000.75"))
    partition = attach(db)
    assert db.execute("""
        SELECT EXISTS (SELECT FROM pg_inherits
                       WHERE inhparent = %s::regclass AND inhrelid = %s::regclass)
    """, (PARENT, partition)).fetchone() == (True,)
    after = totals(db, PARENT, batch)
    assert after == before
    assert db.execute("""
        SELECT * FROM bronze_promas.outstanding_gadai
        WHERE batch_id = %s AND as_of_date = %s ORDER BY "idGadai"
    """, (batch, DAY)).fetchall() == rows
    print(f"Staging {before}, induk {after}, partisi {partition}, 80 kolom cocok")


def test_OSG_004_null_sum(snapshot):
    db, batch = snapshot
    assert totals(db, STAGING, batch) == (0, None)
    for key in (1, 2):
        insert(db, STAGING, batch, key)
    assert totals(db, STAGING, batch) == (2, None)
    attach(db)
    assert totals(db, PARENT, batch) == (2, None)


@pytest.mark.parametrize("column", sorted(REQUIRED))
def test_OSG_005_required(snapshot, column):
    db, batch = snapshot
    insert(db, STAGING, batch, 1)
    with pytest.raises(psycopg.errors.NotNullViolation) as error, db.transaction():
        db.execute(sql.SQL("UPDATE bronze_promas.staging_outstanding_gadai SET {} = NULL")
                   .format(sql.Identifier(column)))
    assert error.value.diag.column_name == column


def test_OSG_006_duplicate_id(snapshot):
    db, batch = snapshot
    attach(db)
    insert(db, PARENT, batch, 1, sbg="001")
    with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
        insert(db, PARENT, batch, 1, sbg="002")
    assert totals(db, PARENT, batch) == (1, None)


def test_OSG_007_two_dates(snapshot):
    db, batch = snapshot
    tomorrow = DAY + timedelta(days=1)
    attach(db)
    db.execute(sql.SQL("""
        CREATE TABLE bronze_promas.outstanding_next PARTITION OF bronze_promas.outstanding_gadai
        FOR VALUES IN ({})
    """).format(sql.Literal(tomorrow)))
    for day in (DAY, tomorrow):
        insert(db, PARENT, batch, 1, day)
    assert db.execute('SELECT as_of_date, "idGadai" FROM bronze_promas.outstanding_gadai '
                      'ORDER BY as_of_date').fetchall() == [(DAY, 1), (tomorrow, 1)]


def test_OSG_008_sbg(snapshot):
    db, batch = snapshot
    attach(db)
    codes = ["A01", "A01", "a01", None, None]
    for key, code in enumerate(codes, 1):
        insert(db, PARENT, batch, key, sbg=code)
    assert db.execute('SELECT "noSbg" FROM bronze_promas.outstanding_gadai '
                      'ORDER BY "idGadai"').fetchall() == [(code,) for code in codes]
    print("noSbg berbeda menurut kolasi PostgreSQL:",
          db.execute('SELECT COUNT(DISTINCT "noSbg") FROM bronze_promas.outstanding_gadai').fetchone())


def test_OSG_009_unknown_batch(snapshot):
    db, _ = snapshot
    attach(db)
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
        insert(db, PARENT, uuid4(), 1)


def test_OSG_010_wrong_partition(snapshot):
    db, batch = snapshot
    insert(db, STAGING, batch, 1, DAY + timedelta(days=1))
    with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
        attach(db)
    assert db.execute("SELECT count(*) FROM bronze_promas.outstanding_gadai").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM bronze_promas.staging_outstanding_gadai").fetchone() == (1,)
