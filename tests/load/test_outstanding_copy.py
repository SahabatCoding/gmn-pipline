"""Kontrak staging dan batas transaksi COPY untuk outstanding gadai."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from etl.load.outstanding_gadai import (
    FIELDS, UnconfirmedBatch, copy_batch, create_staging,
)
from etl.validation.outstanding_gadai import validate_staging
from tests.support.outstanding_mysql import DAY

pytestmark = pytest.mark.critical


def example(key, amount=12.125):
    data = dict(idGadai=key, tanggalCair=DAY, statusPinjaman="Aktif", noSbg=f"00{key}",
                ovd=-8, noKtp="00123", saldoPokokReal=72.12345, pokokAwal=amount,
                alamatKtp="Kota 日本\t\\N\n" * 500, rateFlat=0.5)
    return tuple(data.get(name) for name in FIELDS[2:])


@pytest.mark.integration
def test_OCP_001_mapping(outstanding_pg):
    db, other, batch = outstanding_pg
    create_staging(db, DAY)
    row = example(1)
    copy_batch(db, batch, DAY, [row])
    cur = other.execute("SELECT * FROM bronze_promas.staging_outstanding_gadai")
    assert len(cur.description) == 80
    assert tuple(col.name for col in cur.description) == FIELDS
    expected = [batch, DAY, *row]
    expected[48] = Decimal("12.125")
    expected[79] = Decimal("72.12345")
    assert cur.fetchall() == [tuple(expected)]


@pytest.mark.integration
@pytest.mark.parametrize("change", [
    "DROP TABLE bronze_promas.outstanding_gadai",
    'ALTER TABLE bronze_promas.outstanding_gadai ALTER COLUMN "noSbg" TYPE varchar(19)',
    'ALTER TABLE bronze_promas.outstanding_gadai ALTER COLUMN "noSbg" SET NOT NULL',
    'ALTER TABLE bronze_promas.outstanding_gadai RENAME COLUMN "produk" TO salah',
])
def test_OCP_002_invalid_parent(outstanding_pg, change):
    db, other, _ = outstanding_pg
    other.execute(change)
    with pytest.raises(ValueError, match="Induk|Kontrak"):
        create_staging(db, DAY)
    assert other.execute("SELECT to_regclass('bronze_promas.staging_outstanding_gadai')").fetchone() == (None,)


@pytest.mark.integration
@pytest.mark.parametrize("conflict", ["staging", "partition"])
def test_OCP_003_occupied(outstanding_pg, conflict):
    db, other, batch = outstanding_pg
    if conflict == "staging":
        create_staging(db, DAY)
        copy_batch(db, batch, DAY, [example(1)])
    else:
        other.execute("""CREATE TABLE bronze_promas.nama_lain
            PARTITION OF bronze_promas.outstanding_gadai FOR VALUES IN ('2026-12-27')""")
    with pytest.raises(ValueError, match="masih ada|sudah ada"):
        create_staging(db, DAY)
    if conflict == "staging":
        assert other.execute('SELECT "idGadai" FROM bronze_promas.staging_outstanding_gadai').fetchall() == [(1,)]
    else:
        assert other.execute("SELECT to_regclass('bronze_promas.nama_lain')").fetchone()[0]


@pytest.mark.integration
@pytest.mark.parametrize("key,error", [(2, psycopg.errors.UniqueViolation),
                                       (None, psycopg.errors.NotNullViolation)])
def test_OCP_004_atomic_copy(outstanding_pg, key, error):
    db, other, batch = outstanding_pg
    create_staging(db, DAY)
    copy_batch(db, batch, DAY, [example(1)])
    with pytest.raises(error):
        copy_batch(db, batch, DAY, [example(2), example(key), example(3)])
    assert db.info.transaction_status == TransactionStatus.IDLE
    assert other.execute('SELECT "idGadai" FROM bronze_promas.staging_outstanding_gadai').fetchall() == [(1,)]


@pytest.mark.unit
@pytest.mark.parametrize("phase", ["COMMIT", "ROLLBACK"])
def test_OCP_005_unconfirmed(phase, caplog):
    db = MagicMock(autocommit=False)
    db.info.transaction_status = TransactionStatus.IDLE
    copy = db.cursor.return_value.__enter__.return_value.copy
    if phase == "ROLLBACK":
        copy.return_value.__enter__.return_value.write_row.side_effect = ValueError("baris rusak")
    getattr(db, phase.lower()).side_effect = psycopg.OperationalError("koneksi putus")
    with pytest.raises(UnconfirmedBatch, match=phase):
        copy_batch(db, uuid4(), DAY, [example(1)])
    copy.assert_called_once()
    assert "belum terkonfirmasi" in caplog.text
    assert db.commit.call_count == int(phase == "COMMIT")


@pytest.mark.integration
@pytest.mark.parametrize("change", [
    "DELETE FROM bronze_promas.staging_outstanding_gadai WHERE \"idGadai\" = 2",
    'UPDATE bronze_promas.staging_outstanding_gadai SET "pokokAwal" = 99',
    'UPDATE bronze_promas.staging_outstanding_gadai SET "pokokAwal" = NULL',
    "UPDATE bronze_promas.staging_outstanding_gadai SET batch_id = gen_random_uuid()",
    "UPDATE bronze_promas.staging_outstanding_gadai SET as_of_date = as_of_date + 1",
], ids=["count", "sum", "sum-null", "uuid", "date"])
def test_OCP_006_mismatch(outstanding_pg, change):
    db, other, batch = outstanding_pg
    create_staging(db, DAY)
    copy_batch(db, batch, DAY, [example(1), example(2, None)])
    control = SimpleNamespace(day=DAY, source_count=2, source_sum=Decimal("12.125"))
    other.execute(change)
    with pytest.raises(ValueError, match="tidak sesuai"):
        validate_staging(db, batch, control)


@pytest.mark.integration
def test_OCP_007_nested_transaction(outstanding_pg):
    db, _, batch = outstanding_pg
    create_staging(db, DAY)
    with db.transaction(), pytest.raises(ValueError, match="transaksi luar"):
        copy_batch(db, batch, DAY, [example(1)])
