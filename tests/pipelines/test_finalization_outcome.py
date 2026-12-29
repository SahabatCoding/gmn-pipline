"""Simulasikan hilangnya konfirmasi saat transaksi finalisasi ditutup."""

from contextlib import nullcontext
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from psycopg.pq import TransactionStatus

from etl.monitoring.transfer_runs import Run, monitor_run
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY

pytestmark = [pytest.mark.unit, pytest.mark.critical]


@pytest.mark.parametrize("operation", ["COMMIT", "ROLLBACK"])
def test_FIN_001_unknown_outcome_does_not_rewrite_monitoring(monkeypatch, operation, caplog):
    db = MagicMock()
    db.closed = False
    db.info.transaction_status = TransactionStatus.IDLE
    db.execute.return_value.fetchone.return_value = (1, uuid4())
    transaction = MagicMock()
    db.transaction.side_effect = [nullcontext(), transaction]
    finish = Mock()
    monkeypatch.setattr(Run, "finish", finish)
    attach = Mock()
    monkeypatch.setattr(pipeline, "attach_partition", attach)
    monkeypatch.setattr(pipeline, "rename_partition", Mock())
    monkeypatch.setattr(pipeline, "validate_batches", Mock(return_value=Mock(error=None)))
    totals = Mock()
    totals.mismatch.return_value = None
    monkeypatch.setattr(pipeline, "validate_staging", Mock(return_value=totals))

    if operation == "COMMIT":
        transaction.__exit__.side_effect = ConnectionError("COMMIT")
        expected = ConnectionError
    else:
        attach.side_effect = ValueError("ATTACH")

        def lost_rollback(*args):
            db.info.transaction_status = TransactionStatus.UNKNOWN
            return False

        transaction.__exit__.side_effect = lost_rollback
        expected = ValueError

    with pytest.raises(expected), monitor_run(db, day=DAY, batch_size=20) as run:
        pipeline.finalize(db, run, DAY, lambda name: nullcontext())
    assert run.final_outcome_unknown
    assert "belum terkonfirmasi" in caplog.text
    attach.assert_called_once()
    assert finish.call_count == (1 if operation == "COMMIT" else 0)
    assert db.transaction.call_count == 2
