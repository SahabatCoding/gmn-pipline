from datetime import date
from pathlib import Path
from unittest.mock import Mock

DAY = date(2099, 12, 30)


def make_rows(size):
    return [
        (i, f"test-{i}", i + 0.25, 2.5, DAY) if i % 2 else (i, None, None, None, None)
        for i in range(size)
    ]


def source_cursor(rows):
    cursor = Mock()
    amounts = [row[2] for row in rows if row[2] is not None]
    cursor.fetchone.return_value = (len(rows), sum(amounts) if amounts else None)
    cursor.fetchmany.side_effect = [rows[i:i + 20] for i in range(0, len(rows), 20)] + [[]]
    return cursor


SCHEMA = (Path(__file__).parents[1] / "sql/schema.sql").read_text(encoding="utf-8")


def apply_schema(db):
    db.autocommit = True
    db.execute(SCHEMA)
    db.autocommit = False
