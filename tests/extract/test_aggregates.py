import pytest
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, source_cursor
from tests.support.staging import assert_failed

pytestmark = [pytest.mark.integration, pytest.mark.critical]


def test_AGG_001_aggregation_failed(db):
    source = source_cursor([])
    source.execute.side_effect = RuntimeError("password=secret")
    with pytest.raises(RuntimeError):
        pipeline.transfer(source, db, DAY)
    assert_failed(db, "SOURCE_AGGREGATION")
    assert db.execute("""
        SELECT error_message, total_batches FROM etl_monitoring.monitoring ORDER BY id DESC LIMIT 1
    """).fetchone() == ("RuntimeError", None)
