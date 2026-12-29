from datetime import timedelta
import pytest
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, make_rows, source_cursor

pytestmark = [pytest.mark.integration, pytest.mark.critical]


def test_PRT_001_same_rows_different_dates(db):
    for day in (DAY, DAY + timedelta(days=1)):
        _, matches = pipeline.transfer(source_cursor(make_rows(2)), db, day)
        assert matches
    with pytest.raises(ValueError, match="Partisi"):
        pipeline.transfer(source_cursor([]), db, DAY)
