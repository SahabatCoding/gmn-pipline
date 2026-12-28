"""Jalankan alur monitoring mandiri untuk mencatat agregat MySQL."""

from etl.core.config import load_settings
from etl.core.connections import connect_datamart
from etl.extract.aggregates import read_source
from etl.monitoring.transfer_runs import insert_monitoring


def main():
    """Simpan satu catatan baru. Transfer harian akan membuat catatannya sendiri."""
    settings = load_settings()
    count, total = read_source(settings)
    with connect_datamart(settings) as db:
        row_id, _ = insert_monitoring(db, count, total)
    print(f"Monitoring tersimpan dengan id {row_id}")
