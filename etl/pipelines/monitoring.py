"""Jalankan alur monitoring mandiri untuk mencatat agregat MySQL."""

from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.extract.aggregates import read_source
from etl.monitoring.transfer_runs import monitor_run


def main():
    """Simpan satu catatan baru. Transfer harian akan membuat catatannya sendiri."""
    settings = load_settings()
    with connect_datamart(settings) as db:
        with monitor_run(db) as run:
            run.save_source(db, *read_source(settings))
    print(f"Monitoring tersimpan dengan id {run.id}")
