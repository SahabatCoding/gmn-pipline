import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from etl.monitoring import batch_runs
from etl.monitoring.transfer_runs import insert_monitoring

pytestmark = [pytest.mark.integration]


@pytest.mark.parametrize("number,rows,status", [(0, 1, "SUCCESS"), (1, -1, "FAILED"), (1, 0, "OTHER")])
def test_MBR_001_batch_checks(db, number, rows, status):
    monitoring_id, _ = insert_monitoring(db, 0, None)
    with pytest.raises(CheckViolation):
        db.execute(
            """INSERT INTO etl_monitoring.batch_runs (monitoring_id, batch_number, row_count, status)
               VALUES (%s, %s, %s, %s)""",
            (monitoring_id, number, rows, status),
        )


def test_MBR_002_batch_keys(db):
    with pytest.raises(ForeignKeyViolation):
        batch_runs.start_batch(db, -1, 1)
    monitoring_id, _ = insert_monitoring(db, 0, None)
    batch_runs.start_batch(db, monitoring_id, 1)
    with pytest.raises(UniqueViolation):
        batch_runs.start_batch(db, monitoring_id, 1)
