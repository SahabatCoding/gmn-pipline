from etl.config import load_settings
from etl.monitoring.destination import connect_datamart, insert_monitoring
from etl.monitoring.source import read_source


def main():
    settings = load_settings()
    count, total = read_source(settings)
    with connect_datamart(settings) as db:
        row_id, _ = insert_monitoring(db, count, total)
    print(f"Monitoring tersimpan dengan id {row_id}")
