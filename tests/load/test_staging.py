from uuid import uuid4
import pytest
from psycopg.errors import NotNullViolation, UniqueViolation
from etl.load.copy import insert_details
from etl.load.staging import create_staging
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, source_cursor
from tests.support.staging import row_counts

pytestmark = [pytest.mark.integration, pytest.mark.critical]


@pytest.mark.parametrize("column", ["batch_id", "as_of_date", "idGadai"])
def test_STG_001_required_columns(db, column):
    create_staging(db, DAY)
    values = {"batch_id": uuid4(), "as_of_date": DAY, "idGadai": 1}
    values[column] = None
    rows = [(values["idGadai"], None, None, None, None)]
    with db.cursor() as cursor, pytest.raises(NotNullViolation) as error:
        insert_details(cursor, values["batch_id"], values["as_of_date"], rows)
    assert error.value.diag.column_name == column


@pytest.mark.parametrize("duplicate", [(1, "other"), (2, "same")])
def test_STG_002_unique_per_date(db, duplicate):
    create_staging(db, DAY)
    with db.cursor() as cursor:
        insert_details(cursor, uuid4(), DAY, [(1, "same", None, None, None)])
        with pytest.raises(UniqueViolation):
            insert_details(cursor, uuid4(), DAY, [(*duplicate, None, None, None)])


def test_STG_003_staging_failure(db):
    create_staging(db, DAY)
    before = row_counts(db)
    source = source_cursor([])
    with pytest.raises(ValueError, match="Staging"):
        pipeline.transfer(source, db, DAY)
    source.execute.assert_not_called()
    assert row_counts(db) == before
