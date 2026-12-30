"""Bukti publikasi outstanding melalui koneksi pengamat terpisah."""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from etl.load import outstanding_partition as part
from etl.load.outstanding_gadai import UnconfirmedBatch, create_staging
from etl.pipelines import outstanding_finalization as pub
from etl.pipelines import outstanding_gadai as pipeline
from tests.support.outstanding_mysql import DAY, LATER, temporary_mysql
from tests.support.outstanding_rows import check_rows, seed

pytestmark = pytest.mark.critical


@pytest.fixture(autouse=True)
def evidence(caplog, extract_record):
    caplog.set_level(logging.INFO, logger="etl")
    yield
    for entry in caplog.get_records("call"):
        if entry.name in (pub.__name__, "etl.validation.outstanding_gadai") or " | total " in entry.message:
            extract_record(entry.message)


def source(day=DAY, total=12):
    return SimpleNamespace(day=day, source_count=1, source_sum=total)


def prepare(db, other, batch, day=DAY, amount=12):
    create_staging(db, day)
    other.execute("""
        INSERT INTO bronze_promas.staging_outstanding_gadai
        (batch_id, as_of_date, "idGadai", "tanggalCair", "statusPinjaman", "pokokAwal")
        VALUES (%s,%s,1,%s,'Aktif',%s)
    """, (batch, day, DAY, amount))


def staging(other):
    return other.execute("""
        SELECT 'bronze_promas.staging_outstanding_gadai'::regclass::oid,
               count(*), sum("pokokAwal") FROM bronze_promas.staging_outstanding_gadai
    """).fetchone()


def catalog(other):
    return other.execute("""
        SELECT c.relname, c.oid, pg_get_expr(c.relpartbound,c.oid)
        FROM pg_class c JOIN pg_inherits i ON i.inhrelid=c.oid
        WHERE i.inhparent='bronze_promas.outstanding_gadai'::regclass ORDER BY c.relname
    """).fetchall()


@pytest.mark.integration
@pytest.mark.parametrize("failure", [None, "attach", "rename", "verify"])
def test_OPF_001_visibility(outstanding_pg, monkeypatch, failure, extract_record):
    db, other, batch = outstanding_pg
    other.execute("SET lock_timeout='350ms'")
    prepare(db, other, batch, LATER, 7)
    pub.finalize(db, batch, source(LATER, 7))
    old = catalog(other)
    prepare(db, other, batch)
    before = staging(other)
    extract_record(f"Sebelum publikasi, staging (OID, COUNT, SUM) {before}, partisi lama {old}.")
    seen = []
    validate = pub.validate_staging

    def locked(*args):
        with pytest.raises(psycopg.errors.LockNotAvailable):
            other.execute("DELETE FROM bronze_promas.staging_outstanding_gadai")
        extract_record("Penulisan B terhalang saat validasi.")
        seen.append("lock")
        return validate(*args)

    monkeypatch.setattr(pub, "validate_staging", locked)

    def observe(label, action):
        def step(*args):
            seen.append(label)
            if failure == label:
                db.execute("SELECT 1/0")
            action(*args)
            if label in ("attach", "rename"):
                assert catalog(other) == old
                assert other.execute("""
                    SELECT relname, relispartition FROM pg_class WHERE oid=%s
                """, (before[0],)).fetchone() == ("staging_outstanding_gadai", False)
                extract_record(f"B setelah {label} hanya melihat partisi lama dan staging OID {before[0]}.")
        return step

    for label in ("attach", "rename", "verify"):
        monkeypatch.setattr(part, label, observe(label, getattr(part, label)))
    if failure:
        with pytest.raises(psycopg.errors.DivisionByZero):
            pub.finalize(db, batch, source())
        assert seen[-1] == failure
        assert catalog(other) == old
        assert staging(other) == before
        extract_record(f"Simulasi error SQL saat {failure}, staging utuh setelah rollback {before}.")
        expected = [(LATER, 1, 7)]
    else:
        result = pub.finalize(db, batch, source())
        assert seen == ["lock", "attach", "rename", "verify"]
        assert result.status == "PUBLISHED" and result.oid == before[0]
        assert catalog(other) == [("outstanding_gadai_20261227", before[0],
                                   "FOR VALUES IN ('2026-12-27')"), *old]
        assert other.execute("SELECT to_regclass('bronze_promas.staging_outstanding_gadai')").fetchone() == (None,)
        with pytest.raises(ValueError, match="sudah ada"):
            create_staging(db, DAY)
        expected = [(DAY, 1, 12), (LATER, 1, 7)]
    actual = other.execute('SELECT as_of_date, "idGadai", "pokokAwal" '
                           'FROM bronze_promas.outstanding_gadai ORDER BY 1').fetchall()
    assert actual == expected
    extract_record(f"B melihat data induk sesuai kontrol {actual}, katalog {catalog(other)}.")


@pytest.mark.integration
@pytest.mark.parametrize("change", [
    "DELETE FROM bronze_promas.staging_outstanding_gadai",
    'UPDATE bronze_promas.staging_outstanding_gadai SET "pokokAwal"=13',
    "UPDATE bronze_promas.staging_outstanding_gadai SET batch_id=gen_random_uuid()",
    "UPDATE bronze_promas.staging_outstanding_gadai SET as_of_date=as_of_date+1",
    """INSERT INTO bronze_promas.staging_outstanding_gadai
       (batch_id,as_of_date,"idGadai","tanggalCair","statusPinjaman")
       SELECT batch_id,as_of_date,2,"tanggalCair","statusPinjaman"
       FROM bronze_promas.staging_outstanding_gadai""",
], ids=["kosong", "sum", "uuid", "tanggal", "count"])
def test_OPF_002_invalid(outstanding_pg, change, extract_record):
    db, other, batch = outstanding_pg
    prepare(db, other, batch)
    other.execute(change)
    before = staging(other)
    with pytest.raises(ValueError, match="COUNT"):
        pub.finalize(db, batch, source())
    assert staging(other) == before and not catalog(other)
    extract_record(f"Ditolak sesuai harapan. Staging sebelum dan sesudah (OID, COUNT, SUM) {before}.")


@pytest.mark.integration
@pytest.mark.e2e
@pytest.mark.parametrize("amounts", [[], [0], [None], pytest.param(range(1, 10001), marks=pytest.mark.performance)],
                         ids=["kosong", "nol", "null", "10000"])
def test_OPF_003_publish(outstanding_pg, extract_record, amounts, caplog):
    db, other, batch = outstanding_pg
    with temporary_mysql(extract_record) as mysql:
        seed(mysql, amounts)
        assert not catalog(other)
        extract_record("Induk kosong sebelum transfer.")
        result = pipeline.transfer(lambda: mysql(reader=True), lambda: db, batch,
                                   batch_size=1000, as_of_date=DAY, publish=True)
        if not amounts:
            assert result.publication.status == "EMPTY" and result.destination is None
            assert str(batch) in caplog.text and str(DAY) in caplog.text
            assert "PUBLISHED" not in caplog.text and not catalog(other)
            assert staging(other)[1:] == (0, None)
            extract_record(f"Tanpa publikasi, staging kosong dipertahankan {staging(other)}.")
            return
        assert result.publication.status == "PUBLISHED"
        assert result.batches == (len(amounts) + 999) // 1000
        expected = len(amounts), None if amounts[0] is None else sum(amounts)
        actual = other.execute("""
            SELECT count(*), sum("pokokAwal") FROM bronze_promas.outstanding_gadai
            WHERE batch_id=%s AND as_of_date=%s
        """, (batch, DAY)).fetchone()
        assert actual == expected == (result.source.source_count, result.source.source_sum)
        assert actual == (result.destination.count, result.destination.total)
        check_rows(other, batch, amounts, published=True)
        extract_record(f"Kontrol dan MySQL {expected}, induk {actual}, cocok untuk 80 kolom per ID. "
                       f"Partisi {catalog(other)}. Transfer {result.elapsed:.6f} s.")


@pytest.mark.unit
@pytest.mark.parametrize("operation", ["commit", "rollback"])
def test_OPF_004_uncertain(monkeypatch, operation, caplog):
    db = MagicMock(autocommit=False, closed=False)
    db.info.transaction_status = TransactionStatus.IDLE
    getattr(db, operation).side_effect = ConnectionError()
    attach = MagicMock()
    monkeypatch.setattr(part, "inspect_staging", MagicMock(return_value=1))
    monkeypatch.setattr(pub, "validate_staging", MagicMock())
    monkeypatch.setattr(part, "attach", attach)
    monkeypatch.setattr(part, "verify", MagicMock(side_effect=ValueError if operation == "rollback" else None))
    with pytest.raises(pub.UnconfirmedPublication, match=operation.upper()):
        pub.finalize(db, uuid4(), source())
    attach.assert_called_once()
    getattr(db, operation).assert_called_once()
    assert db.commit.call_count + db.rollback.call_count == 1
    assert "PUBLISHED" not in caplog.text and "UNCONFIRMED" in caplog.text


@pytest.mark.unit
@pytest.mark.parametrize("cause", ["extract", "copy", "commit"])
def test_OPF_005_interrupted(monkeypatch, cause):
    publish = MagicMock()
    db = MagicMock()
    error = UnconfirmedBatch if cause == "commit" else ValueError

    def interrupted(connect, consume, **kwargs):
        if cause == "extract":
            raise error(cause)
        consume([], SimpleNamespace(number=1))

    monkeypatch.setattr(pipeline, "create_staging", MagicMock())
    monkeypatch.setattr(pipeline, "extract", interrupted)
    monkeypatch.setattr(pipeline, "copy_batch", MagicMock(side_effect=error(cause)))
    monkeypatch.setattr(pipeline, "finalize", publish)
    with pytest.raises(error, match=cause):
        pipeline.transfer(None, lambda: db, uuid4(), batch_size=1, as_of_date=DAY, publish=True)
    publish.assert_not_called()
    db.close.assert_called_once()


@pytest.mark.integration
def test_OPF_006_outer_transaction(outstanding_pg):
    db, other, batch = outstanding_pg
    prepare(db, other, batch)
    with db.transaction():
        with pytest.raises(ValueError, match="transaksi luar"):
            pub.finalize(db, batch, source())
        assert db.info.transaction_status == TransactionStatus.INTRANS
    assert not catalog(other) and staging(other)[1:] == (1, 12)
