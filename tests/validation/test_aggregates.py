from uuid import uuid4
import pytest
from etl.load.copy import insert_details
from etl.load.partition import partition_name
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, make_rows, source_cursor
from tests.support.staging import relation_exists, row_counts, validation_row, assert_failed

pytestmark = [pytest.mark.integration, pytest.mark.critical]


def test_VAL_001_missing_null_nosbg_row_prevents_attach(db, monkeypatch):
    def skip_first_row(cursor, batch_id, day, rows):
        insert_details(cursor, batch_id, day, rows[1:])

    monkeypatch.setattr(pipeline, "insert_details", skip_first_row)
    batch_id, matches = pipeline.transfer(source_cursor(make_rows(2)), db, DAY)
    assert not matches
    assert validation_row(db, batch_id) == (1, 1.25, 1, 0)
    assert not relation_exists(db, partition_name(DAY))


@pytest.mark.parametrize(
    "source_total,rows,expected",
    [
        (3.25, make_rows(2), (2, 1.25, 0, 2)),
        (None, make_rows(2), (2, 1.25, 0, None)),
        (5, make_rows(1), (1, None, 0, None)),
    ],
)
def test_VAL_002_mismatch_keeps_staging(db, source_total, rows, expected):
    source = source_cursor(rows)
    source.fetchone.return_value = (len(rows), source_total)
    batch_id, matches = pipeline.transfer(source, db, DAY)
    assert not matches
    assert validation_row(db, batch_id) == expected
    assert_failed(db, "VALIDATION", "FAILED")
    assert not relation_exists(db, partition_name(DAY))
    with pytest.raises(ValueError, match="Staging"):
        pipeline.transfer(source_cursor([]), db, DAY)
    assert db.execute(
        "SELECT count(*) FROM bronze_promas.staging_trans_gadai WHERE batch_id = %s",
        (batch_id,),
    ).fetchone() == (len(rows),)


def test_VAL_003_wrong_uuid_fails_validation(db, monkeypatch):
    def insert_orphan(cursor, batch_id, day, rows):
        insert_details(cursor, uuid4(), day, rows)

    before = row_counts(db)
    monkeypatch.setattr(pipeline, "insert_details", insert_orphan)
    _, matches = pipeline.transfer(source_cursor(make_rows(2)), db, DAY)
    assert not matches
    assert_failed(db, "VALIDATION", "FAILED")
    assert relation_exists(db, "staging_trans_gadai")
    assert not relation_exists(db, partition_name(DAY))
    assert row_counts(db) == (before[0] + 1, before[1])
