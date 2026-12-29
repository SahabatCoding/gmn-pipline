"""Aturan urutan batch dan pemeriksaan sekali sebelum sumber dibaca."""

from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from etl.pipelines import transfer as pipeline
from etl.recovery.startup import StartupBlocked, check_batches
from tests.helpers import DAY

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize("tail", [
    [(2, 3, "SUCCESS", 20)], [(2, 2, "SUCCESS", 19)], [(2, 2, "FAILED", 0)],
    [(2, 2, "RUNNING", 1)], [(2, 2, "RUNNING", 0), (3, 3, "RUNNING", 0)],
    [(2, 2, "SUCCESS", 20), (3, 3, "SUCCESS", 20)],
])
def test_STA_001_invalid_history(tail):
    with pytest.raises(StartupBlocked):
        check_batches(dict(source_count=45, batch_size=20, total_batches=3),
                      [(1, 1, "SUCCESS", 20), *tail])


def test_STA_002_last_batch():
    run = dict(source_count=45, batch_size=20, total_batches=3)
    rows = [(1, 1, "SUCCESS", 20), (2, 2, "SUCCESS", 20)]
    assert check_batches(run, rows + [(3, 3, "RUNNING", 0)]) == (40, 3)
    assert check_batches(run, rows + [(3, 3, "SUCCESS", 5)]) == (45, None)


@pytest.mark.parametrize("cli", [True, False])
def test_STA_003_order(monkeypatch, cli):
    events = []
    monkeypatch.setattr(pipeline, "advisory_lock", lambda db: nullcontext())
    monkeypatch.setattr(pipeline, "check_startup", lambda db, day: events.append("startup"))
    monkeypatch.setattr(pipeline, "_transfer", lambda *a, **kw: events.append("transfer"))
    if cli:
        with pipeline.transfer_session(Mock(), DAY) as run:
            events.append("MySQL")
            run(Mock(), DAY)
        assert events == ["startup", "MySQL", "transfer"]
    else:
        pipeline.transfer(Mock(), Mock(), DAY)
        assert events == ["startup", "transfer"]
