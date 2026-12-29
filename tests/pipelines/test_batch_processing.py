from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from mysql.connector.errors import OperationalError

from etl.monitoring import metrics as batch_metrics
from etl.monitoring import progress
from etl.monitoring.transfer_runs import Run, safe_error
from etl.pipelines import transfer as pipeline
from tests.helpers import DAY, make_rows, source_cursor

pytestmark = [pytest.mark.unit]


def test_BAT_001_measurement_order(monkeypatch):
    events = []
    times = iter([1, 4, 10, 12])
    samples = iter([31, 33, 35, 32, 34, 37])
    ticks = iter(range(100))
    monkeypatch.setattr(progress, "perf_counter", lambda: next(ticks))
    batches = iter([make_rows(20), make_rows(1)])

    def clock():
        events.append("time")
        return next(times)

    def memory():
        events.append("rss")
        return SimpleNamespace(rss=next(samples) * 1024 ** 2)

    def fetch(size):
        events.append("fetch")
        return next(batches)

    source = Mock()
    source.fetchmany.side_effect = fetch
    source.execute.side_effect = lambda query: events.append("select")
    monkeypatch.setattr(pipeline, "perf_counter", clock)
    monkeypatch.setattr(batch_metrics, "perf_counter", clock)
    monkeypatch.setattr(pipeline.psutil, "Process", lambda: SimpleNamespace(memory_info=memory))
    monkeypatch.setattr(pipeline, "insert_details", lambda *args: events.append("insert"))
    monkeypatch.setattr(pipeline, "start_batch", lambda *args: events.append("running"))
    monkeypatch.setattr(pipeline, "mark_success", lambda *args: events.append("success"))
    monkeypatch.setattr(pipeline, "save_final_metrics", lambda *args: events.append("metrics"))
    metrics = list(pipeline.load_batches(source, MagicMock(), Run(1, uuid4()), DAY, 21))
    assert metrics == [
        batch_metrics.BatchMetrics(20, 35, 3, 2, 1, 1, 31, 33),
        batch_metrics.BatchMetrics(1, 37, 2, 1, 1, 1, 32, 34),
    ]
    end = ["fetch", "rss", "insert", "rss", "success", "time", "rss", "metrics"]
    assert events == ["running", "time", "select"] + end + ["running", "time"] + end


def test_BAT_002_custom_batch_size(monkeypatch, caplog):
    monkeypatch.setattr(pipeline, "check_startup", Mock())
    caplog.set_level("INFO")
    clock = iter(range(100))
    monkeypatch.setattr(progress, "perf_counter", lambda: next(clock))
    source = source_cursor(make_rows(7))
    source.fetchmany.side_effect = [make_rows(3), make_rows(3), make_rows(1)]
    start = Mock()
    monkeypatch.setattr(pipeline, "start_batch", start)
    for name in ("create_staging", "insert_details", "mark_success", "save_final_metrics", "attach_partition"):
        monkeypatch.setattr(pipeline, name, Mock())
    monkeypatch.setattr(pipeline, "monitor_run", Mock(return_value=nullcontext(Run(1, uuid4()))))
    monkeypatch.setattr(pipeline, "finalize", Mock(return_value=True))
    metrics = []
    db = MagicMock()
    db.closed = False
    db.execute.return_value.rowcount = 1
    pipeline.transfer(source, db, DAY, metrics.append, batch_size=3)
    assert [item.row_count for item in metrics] == [3, 3, 1]
    assert [c.args[0] for c in source.fetchmany.call_args_list] == [3, 3, 3]
    assert [c.args[2] for c in start.call_args_list] == [1, 2, 3]

    logs = caplog.messages
    assert logs.index("MySQL | COUNT dan SUM mulai") < logs.index(
        "MySQL | COUNT dan SUM selesai dalam 1,000 detik"
    ) < logs.index("Batch 1/3 | SELECT detail mulai") < logs.index(
        "Batch 1/3 | Extract MySQL mulai"
    )
    assert "Batch 1/3 | COMMIT berhasil dalam 1,000 detik" in logs
    assert "Akumulasi Extract MySQL | 3,000 detik" in logs
    assert "Akumulasi SELECT detail | 1,000 detik" in logs
    assert "Tahap terlama | batch_runs RUNNING | 3,000 detik" in logs


def test_BAT_003_safe_mysql_error():
    message = safe_error(OperationalError(msg="password=secret", errno=2013, sqlstate="HY000"))
    assert "2013" in message and "HY000" in message
    assert "Koneksi MySQL terputus" in message
    assert "secret" not in message


def test_BAT_004_unknown_commit_never_forces_batch_status(monkeypatch, caplog):
    db = MagicMock()
    db.closed = False
    commit = MagicMock()
    commit.__exit__.side_effect = ConnectionError("COMMIT tidak terkonfirmasi")
    db.transaction.return_value = commit
    for name in ("start_batch", "batch_stage", "mark_success", "insert_details",
                 "mark_failed", "save_final_metrics"):
        monkeypatch.setattr(pipeline, name, Mock())
    run = Mock()
    with pytest.raises(ConnectionError):
        list(pipeline.load_batches(source_cursor(make_rows(1)), db, run, DAY, 1))
    assert run.batch_outcome_unknown is True
    pipeline.insert_details.assert_called_once()
    pipeline.mark_success.assert_called_once()
    pipeline.mark_failed.assert_not_called()
    pipeline.save_final_metrics.assert_not_called()
    assert "belum terkonfirmasi" in caplog.text
    assert "100,00%" not in caplog.text
