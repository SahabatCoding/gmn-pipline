"""Sediakan dua sesi di database sementara untuk tes dengan COMMIT nyata."""

from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from etl.core.config import database_config, load_settings
from etl.core.connections import connect_datamart
from tests.helpers import apply_schema


@pytest.fixture
def isolated(extract_record):
    name = "gmn_test_" + uuid4().hex
    options = database_config(load_settings(), "POSTGRES")
    with connect_datamart(load_settings()) as admin:
        admin.autocommit = True
        allowed = admin.execute(
            "SELECT rolcreatedb OR rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]
        if not allowed:
            pytest.skip("Uji terisolasi memerlukan hak CREATEDB")
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            options.pop("database")
            options["dbname"] = name
            with psycopg.connect(**options) as db, psycopg.connect(**options) as other:
                other.autocommit = True
                yield db, other
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
            assert not admin.execute("SELECT FROM pg_database WHERE datname=%s", (name,)).fetchone()
            extract_record("Cleanup PostgreSQL terverifikasi, database sementara sudah dihapus.")


@pytest.fixture
def outstanding_pg(request):
    """Periksa host sebelum meminta fixture yang membuat database."""
    if load_settings().get("POSTGRES_HOST") not in ("127.0.0.1", "localhost", "::1"):
        pytest.fail("Uji outstanding hanya boleh memakai PostgreSQL lokal")
    db, other = request.getfixturevalue("isolated")
    apply_schema(db)
    batch_id = db.execute(
        "INSERT INTO etl_monitoring.monitoring DEFAULT VALUES RETURNING batch_id"
    ).fetchone()[0]
    db.commit()
    return db, other, batch_id
