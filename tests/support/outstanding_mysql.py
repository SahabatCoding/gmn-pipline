"""MySQL loopback khusus pengujian. Jangan gunakan konfigurasi MYSQL_* pipeline."""

from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import mysql.connector
import pytest

from etl.core.config import load_settings

DAY = date(2026, 12, 27)
LATER = DAY + timedelta(days=1)


def local_options(settings):
    host = settings.get("TEST_MYSQL_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("TEST_MYSQL_HOST harus loopback")
    if not settings.get("TEST_MYSQL_USER") or settings.get("TEST_MYSQL_PASSWORD") is None:
        pytest.skip("Siapkan TEST_MYSQL_USER dan TEST_MYSQL_PASSWORD khusus MySQL lokal")
    return dict(host="127.0.0.1" if host == "localhost" else host,
                port=int(settings.get("TEST_MYSQL_PORT", 3306)),
                user=settings["TEST_MYSQL_USER"], password=settings["TEST_MYSQL_PASSWORD"],
                connection_timeout=5, allow_local_infile=False)


@contextmanager
def temporary_mysql(record):
    options = local_options(load_settings())
    name = "gmn_test_" + uuid4().hex
    with mysql.connector.connect(**options, autocommit=True) as admin, admin.cursor() as c:
        c.execute("SELECT VERSION(), @@SESSION.sql_mode")
        version, modes = c.fetchone()
        record(f"MySQL {version} · mode sesi admin = {modes} · tanggal {DAY}")
        c.execute(f"CREATE DATABASE {name} CHARACTER SET utf8mb4")
        try:
            def connect(*, reader=False):
                db = mysql.connector.connect(**options, database=name)
                if not reader:
                    return db
                # Hanya koneksi pembaca fixture lokal, sebelum membuka snapshot.
                try:
                    with db.cursor() as session:
                        session.execute("SELECT @@SESSION.sql_mode")
                        current = session.fetchone()[0].split(",")
                        keep = [mode for mode in current if mode != "ONLY_FULL_GROUP_BY"]
                        session.execute("SET SESSION sql_mode = %s", (",".join(keep),))
                        session.execute("SELECT @@SESSION.sql_mode")
                        actual = session.fetchone()[0]
                        assert actual == ",".join(keep)
                        record(f"Mode sesi pembaca = {actual}")
                except BaseException:
                    db.close()
                    raise
                return db

            with connect() as db, db.cursor() as setup:
                ddl = Path(__file__).with_name("outstanding_mysql.sql").read_text(encoding="utf-8")
                for statement in ddl.split(";"):
                    if statement.strip():
                        setup.execute(statement)
                setup.execute("SELECT COUNT(*) FROM information_schema.tables "
                              "WHERE table_schema=DATABASE() AND engine='InnoDB'")
                assert setup.fetchone() == (22,)
                seed_masters(setup)
                db.commit()
            yield connect
        finally:
            c.execute(f"DROP DATABASE {name}")
            c.execute("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name=%s",
                      (name,))
            assert c.fetchone() == (0,)
            record("Cleanup terverifikasi, database sementara tersisa 0.")


def seed_masters(c):
    c.execute("INSERT INTO tblwilayah(idWilayah) VALUES (1)")
    c.execute("INSERT INTO tblarea(idArea) VALUES (1)")
    c.execute("INSERT INTO tblcabang(idCabang,headCabang,idWilayah,idArea) VALUES (1,1,1,1)")
    c.execute("INSERT INTO tblproduk(idProduk,idJenisProduk,kodeProduk) VALUES (1,1,'A'),(2,2,'B')")
    c.execute("INSERT INTO tblcustomer(idCustomer,cif) VALUES (1,'00001')")
    c.execute("INSERT INTO tran_taksiran(idTaksiran,totalTaksiran) VALUES (1,10000)")


def loans(c, amounts, product=1):
    """Semua pinjaman aktif pada DAY. Tes batas mengubah baris tertentu sebelum commit."""
    c.executemany(
        "INSERT INTO trans_gadai(idGadai,idCabang,idProduk,idTaksiran,noSbg,nilaiPinjaman) "
        "VALUES (%s,1,%s,1,%s,%s)",
        [(i, product, f'TEST{i:06d}', amount) for i, amount in enumerate(amounts, 1)],
    )
    c.executemany(
        "INSERT INTO trans_payctrl(idGadai,idCustomer,tanggalPencairan,statusPinjaman) "
        "VALUES (%s,1,%s,'Aktif')", [(i, DAY) for i in range(1, len(amounts) + 1)],
    )
