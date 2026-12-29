from uuid import uuid4
import pytest
from etl.load.staging import create_staging
from etl.validation.batches import validate_batches
from etl.monitoring.transfer_runs import Run
from tests.helpers import DAY

pytestmark = [pytest.mark.integration, pytest.mark.critical]


def test_VBT_001_no_monitoring_row(db):
    create_staging(db, DAY)
    with pytest.raises(RuntimeError, match="tepat satu"):
        validate_batches(db, Run(-1, uuid4()), DAY)
