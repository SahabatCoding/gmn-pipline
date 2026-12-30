"""Uji perlindungan objek yang ada saat staging hendak dipublikasikan."""

from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest

from etl.load import outstanding_partition as part
from etl.load.outstanding_gadai import create_staging
from etl.pipelines.outstanding_finalization import finalize
from tests.support.outstanding_mysql import DAY

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.mark.parametrize("change,expected", [
    ("DROP TABLE bronze_promas.staging_outstanding_gadai", psycopg.errors.UndefinedTable),
    ("DROP TABLE bronze_promas.outstanding_gadai", psycopg.errors.UndefinedTable),
    ("CREATE TABLE bronze_promas.outstanding_gadai_20261227 (k int)", ValueError),
    ("""CREATE TABLE bronze_promas.lain PARTITION OF bronze_promas.outstanding_gadai
        FOR VALUES IN ('2026-12-27')""", ValueError),
    ("""ALTER TABLE bronze_promas.outstanding_gadai ATTACH PARTITION
        bronze_promas.staging_outstanding_gadai FOR VALUES IN ('2026-12-28')""", ValueError),
], ids=["staging", "induk", "nama", "tanggal", "terpasang"])
def test_OPA_001_conflict(outstanding_pg, change, expected, extract_record):
    db, other, batch = outstanding_pg
    create_staging(db, DAY)
    other.execute(change)

    def snapshot():
        return other.execute("""
            SELECT oid, relname, relispartition, pg_get_expr(relpartbound, oid)
            FROM pg_class WHERE relnamespace='bronze_promas'::regnamespace
            AND relkind IN ('p','r') ORDER BY oid
        """).fetchall()

    before = snapshot()
    with pytest.raises(expected) as failure:
        finalize(db, batch, SimpleNamespace(day=DAY, source_count=1, source_sum=1))
    assert snapshot() == before
    extract_record(f"Harapan dan hasil sesuai, katalog tetap {before}. {failure.value}")


def test_OPA_002_missing_reference(outstanding_pg, extract_record):
    db, other, _ = outstanding_pg
    create_staging(db, DAY)
    batch = uuid4()
    other.execute("""
        INSERT INTO bronze_promas.staging_outstanding_gadai
        (batch_id, as_of_date, "idGadai", "tanggalCair", "statusPinjaman", "pokokAwal")
        VALUES (%s,%s,1,%s,'Aktif',1)
    """, (batch, DAY, DAY))
    with pytest.raises(ValueError, match="monitoring"):
        finalize(db, batch, SimpleNamespace(day=DAY, source_count=1, source_sum=1))
    assert other.execute('SELECT batch_id FROM bronze_promas.staging_outstanding_gadai').fetchall() == [(batch,)]
    extract_record("UUID tanpa monitoring ditolak, satu baris tetap di staging.")


@pytest.mark.parametrize("wrong", ["oid", "bound"])
def test_OPA_003_verify(outstanding_pg, wrong):
    db, other, batch = outstanding_pg
    create_staging(db, DAY)
    with db.transaction(force_rollback=True):
        part.lock_tables(db)
        oid = part.inspect_staging(db, DAY, batch)
        part.attach(db, DAY if wrong == "oid" else DAY.replace(day=28))
        part.rename(db, DAY)
        with pytest.raises(ValueError, match="Verifikasi"):
            part.verify(db, DAY, oid + (wrong == "oid"))
    assert other.execute("SELECT COUNT(*) FROM bronze_promas.staging_outstanding_gadai").fetchone() == (0,)
