"""Extract outstanding. Unit memakai cursor tiruan, integrasi hanya MySQL loopback."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import mysql.connector
import pytest

from etl.extract import outstanding_gadai as source
from tests.support.outstanding_mysql import DAY, LATER, loans, local_options, temporary_mysql

pytestmark = pytest.mark.critical
unit = pytest.mark.unit
integration = pytest.mark.integration


def fake_source(values, *, expected=None, columns=source.COLUMNS):
    db = MagicMock()
    db.__enter__.return_value = db
    cursor = db.cursor.return_value
    cursor.column_names = columns
    rows = []
    for key, value in enumerate(values, 1):
        row = [None] * 78
        row[0], row[46] = key, value
        rows.append(tuple(row))
    if expected is None:
        amounts = [Decimal(str(v)) for v in values if v is not None]
        expected = (len(rows), sum(amounts) if amounts else None)
    cursor.fetchone.side_effect = [expected, None, rows.pop(0) if rows else None]

    def take(size):
        batch = rows[:size]
        del rows[:size]
        return batch

    cursor.fetchmany.side_effect = take
    return db, cursor


@unit
def test_OSX_001_sql(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    query = source.read_sql()
    assert query.startswith("SELECT\n    trans_payctrl.idGadai AS idGadai,")
    assert query.endswith("GROUP BY trans_payctrl.idGadai")
    assert "SET @tanggalNext" not in query
    assert len(source.COLUMNS) == len(set(source.COLUMNS)) == 78
    assert source.COLUMNS[1] == "produk" and source.COLUMNS[46] == "pokokAwal"
    assert source.COLUMNS[-1] == "saldoPokokReal"
    db, cursor = fake_source([1000, 2500])
    result = source.extract(lambda: db, lambda *_: None, batch_size=2, as_of_date=DAY.isoformat())
    assert (result.count, result.total) == (2, Decimal("3500"))
    db.start_transaction.assert_called_once_with(consistent_snapshot=True, isolation_level="REPEATABLE READ")
    db.cursor.assert_called_once_with(buffered=False)
    setting, aggregate, detail = cursor.execute.call_args_list
    assert setting.args == ("SET @tanggalNext := %s", (DAY,))
    assert "SUM(q.pokokAwal)" in aggregate.args[0] and query in aggregate.args[0]
    assert detail.args == (query,)
    cursor.fetchall.assert_not_called()
    cursor.close.assert_called_once()
    db.rollback.assert_called_once()
    db.__exit__.assert_called_once()


@unit
@pytest.mark.parametrize("today,previous", [(date(2027, 1, 1), date(2026, 12, 31)),
                                            (date(2028, 3, 1), date(2028, 2, 29))])
def test_OSX_002_day(monkeypatch, today, previous):
    zone = timezone(timedelta(hours=7))
    clock = MagicMock()
    clock.now.return_value = datetime.combine(today, datetime.min.time(), zone)
    monkeypatch.setattr(source, "datetime", clock)
    assert source.position_day(None, zone) == previous
    clock.now.assert_called_once_with(zone)


@unit
@pytest.mark.parametrize("value", ["2026-02-29", "20261227", "2026-W52-7", None])
def test_OSX_003_bad_day(value):
    with pytest.raises(ValueError):
        source.position_day(value)


@unit
@pytest.mark.parametrize("change", ["missing", "duplicate", "swapped"])
def test_OSX_004_alias(change):
    names = list(source.COLUMNS)
    if change == "missing":
        names.pop()
    elif change == "duplicate":
        names[-1] = names[1]
    else:
        names[1], names[2] = names[2], names[1]
    db, cursor = fake_source([], columns=names)
    with pytest.raises(ValueError, match="Alias"):
        source.extract(lambda: db, None, batch_size=1, as_of_date=DAY)
    cursor.fetchmany.assert_not_called()
    cursor.close.assert_called_once()


@unit
@pytest.mark.parametrize("size,n,counts", [(300, 1000, [300, 300, 300, 100]),
                                          (10, 4, [4]), (2, 4, [2, 2]), (1, 2, [1, 1]),
                                          (1000, 10000, [1000] * 10)])
def test_OSX_005_batches(size, n, counts):
    db, _ = fake_source([1] * n)
    ids, batches = [], []

    def consume(rows, info):
        ids.extend(r[0] for r in rows)
        batches.append(info.count)
        assert info.number == len(batches) and info.cumulative == len(ids)
        assert info.rss_mb > 0 and info.fetch_seconds >= 0

    result = source.extract(lambda: db, consume, batch_size=size, as_of_date=DAY)
    assert ids == list(range(1, n + 1)) and batches == counts
    assert result.count == result.total == n
    assert result.first_row_seconds >= result.execute_seconds >= 0
    assert result.aggregate_seconds >= 0 and result.rows_per_second > 0


@unit
@pytest.mark.parametrize("values,total", [([], None), ([None, None], None), ([None, 0], 0),
                                          ([1.25, None, 0.5], Decimal("1.75"))])
def test_OSX_006_null(values, total):
    db, _ = fake_source(values)
    result = source.extract(lambda: db, lambda *_: None, batch_size=5, as_of_date=DAY)
    assert (result.count, result.total) == (len(values), total)
    assert (result.first_row_seconds is None) == (not values)


@unit
@pytest.mark.parametrize("expected", [(3, 2), (2, 3), (2, None)])
def test_OSX_007_mismatch(expected):
    db, _ = fake_source([1, 1], expected=expected)
    with pytest.raises(ValueError, match="COUNT atau SUM"):
        source.extract(lambda: db, lambda *_: None, batch_size=2, as_of_date=DAY)


@unit
def test_OSX_008_disconnect(caplog):
    db, cursor = fake_source([1, 2])
    cursor.fetchmany.side_effect = mysql.connector.OperationalError("rahasia", errno=2013)
    with pytest.raises(mysql.connector.OperationalError):
        source.extract(lambda: db, lambda *_: None, batch_size=2, as_of_date=DAY)
    assert "2013" in caplog.text and "rahasia" not in caplog.text
    cursor.close.assert_called_once()
    db.__exit__.assert_called_once()


@unit
def test_OSX_009_stop():
    db, cursor = fake_source([1, 2])
    with pytest.raises(InterruptedError):
        source.extract(lambda: db, lambda *_: False, batch_size=1, as_of_date=DAY)
    cursor.close.assert_called_once()
    db.rollback.assert_called_once()
    db.__exit__.assert_called_once()


@unit
def test_OSX_010_loopback():
    with pytest.raises(ValueError, match="loopback"):
        local_options({"TEST_MYSQL_HOST": "example.invalid"})


@unit
def test_OSX_011_precision(caplog):
    db, _ = fake_source([0.1, 0.2], expected=(2, 0.30000000000000004))
    with pytest.raises(ValueError, match="SUM"):
        source.extract(lambda: db, lambda *_: None, batch_size=2, as_of_date=DAY)
    assert "0.30000000000000004" in caplog.text and "4E-17" in caplog.text


@pytest.fixture
def record(extract_record):
    return extract_record


@pytest.fixture
def local_db(record):
    with temporary_mysql(record) as connect:
        yield connect


def verify(connect, record, control, size, *, inspect=None, after_sum=None):
    """Kontrol berasal dari generator data, bukan hasil SELECT yang sedang diuji."""
    ids, counts = set(), []
    amounts = [Decimal(str(v)) for v in control.values() if v is not None]
    expected = (len(control), sum(amounts) if amounts else None)
    record(f"Kontrol COUNT dan SUM {expected}, ukuran batch {size}.")

    def open_reader():
        db = connect(reader=True)
        if after_sum:
            original = db.cursor

            def observing_cursor(**kwargs):
                reader = original(**kwargs)
                execute = reader.execute

                def observe(query, *args, **options):
                    if query.startswith("SELECT\n"):
                        after_sum()
                    return execute(query, *args, **options)

                reader.execute = observe
                return reader

            db.cursor = observing_cursor
        return db

    def consume(rows, info):
        counts.append(info.count)
        record(f"Batch {info.number}, {info.count} baris, kumulatif {info.cumulative}, "
               f"fetch {info.fetch_seconds:.6f} s, RSS {info.rss_mb:.2f} MB.")
        for row in rows:
            assert row[0] not in ids and row[0] in control
            ids.add(row[0])
            assert row[46] == control[row[0]]
            if inspect:
                inspect(dict(zip(source.COLUMNS, row)))

    try:
        result = source.extract(open_reader, consume, batch_size=size, as_of_date=DAY)
    except mysql.connector.Error as exc:
        reason = ("kolom nonagregat tidak memenuhi ONLY_FULL_GROUP_BY"
                  if exc.errno == 1055 else type(exc).__name__)
        record(f"MySQL {exc.errno} · {reason}. Rekonsiliasi belum tersedia.")
        raise
    record(f"Sumber ({result.source_count}, {result.source_sum}), "
           f"detail ({result.count}, {result.total}), selisih COUNT 0, "
           f"SUM {'NULL' if result.total is None else 0}. "
           f"Agregasi {result.aggregate_seconds:.6f} s, SELECT {result.execute_seconds:.6f} s, "
           f"baris pertama (s) {result.first_row_seconds}, total {result.elapsed:.6f} s, "
           f"{result.rows_per_second:.1f} baris/s, RSS maks {result.peak_rss_mb:.2f} MB.")
    assert ids == control.keys()
    assert (result.count, result.total) == expected
    assert counts == [min(size, len(control) - i) for i in range(0, len(control), size)]


def seed(connect, amounts):
    with connect() as db, db.cursor() as c:
        loans(c, amounts)
        db.commit()
    return dict(enumerate(amounts, 1))


@integration
@pytest.mark.parametrize("n,size", [(100, 100), (1000, 300)])
def test_OSX_012_extract(local_db, record, n, size):
    control = seed(local_db, list(range(1, n + 1)))
    verify(local_db, record, control, size)


@integration
def test_OSX_013_dates(local_db, record):
    with local_db() as db, db.cursor() as c:
        loans(c, [1000, 2500, 10, 20, 30, 40])
        c.execute("UPDATE trans_payctrl SET tanggalPelunasan=%s WHERE idGadai=2", (LATER,))
        c.execute("UPDATE trans_payctrl SET tanggalPelunasan=%s WHERE idGadai=3", (DAY,))
        c.execute("UPDATE trans_payctrl SET tanggalPencairan=%s WHERE idGadai=4", (LATER,))
        c.execute("UPDATE trans_payctrl SET statusPinjaman='WO' WHERE idGadai=5")
        c.execute("UPDATE trans_payctrl SET statusPinjaman=NULL WHERE idGadai=6")
        db.commit()
    verify(local_db, record, {1: 1000, 2: 2500}, 10)


@integration
def test_OSX_014_schedule(local_db, record):
    with local_db() as db, db.cursor() as c:
        loans(c, [1000], product=2)
        c.execute("""INSERT INTO trans_payment_schedule
            (idPaySchedule,idGadai,angsuranKe,pokokAngsuran,tglLunas,tglJatuhTempo) VALUES
            (1,1,1,100,NULL,'2027-01-10'),(2,1,2,40,%s,'2027-01-10'),
            (3,1,3,20,%s,'2027-01-10')""", (LATER, DAY))
        c.execute("INSERT INTO trans_pembayarancicilan VALUES (1,1,2,%s),(2,1,3,%s)", (LATER, DAY))
        c.execute("INSERT INTO trans_fundingdetail (idFundingDetail,idGadai,idFunding) "
                  "VALUES (1,1,1),(2,1,2)")
        db.commit()

    def check(row):
        # Dua pendanaan mengulang 100 + 40. TCicilan memasukkan 40 lagi serta 20.
        assert row["saldoPokok"] == 280 and row["titipanPokok"] == 60
        assert row["saldoPokokReal"] == 340 and row["pekerjaan"] is None

    verify(local_db, record, {1: 1000}, 10, inspect=check)


@integration
@pytest.mark.parametrize("amounts", [[], [None, None], [None, 0], [0.25, 1.5]])
def test_OSX_015_amounts(local_db, record, amounts):
    control = seed(local_db, amounts) if amounts else {}
    verify(local_db, record, control, 2)


@integration
def test_OSX_016_snapshot(local_db, record):
    control = seed(local_db, [1000, 2500])

    def update():
        with local_db() as second, second.cursor() as c:
            c.execute("UPDATE trans_gadai SET nilaiPinjaman=2000 WHERE idGadai=1")
            second.commit()

    verify(local_db, record, control, 1, after_sum=update)
    verify(local_db, record, {1: 2000, 2: 2500}, 1)


@integration
@pytest.mark.performance
@pytest.mark.parametrize("size", [1000, 5000, 10000])
def test_OSX_017_performance(local_db, record, size):
    control = seed(local_db, list(range(1, 10001)))
    verify(local_db, record, control, size)


@integration
def test_OSX_018_cleanup(record):
    with pytest.raises(RuntimeError, match="simulasi"):
        with temporary_mysql(record):
            raise RuntimeError("simulasi kegagalan setelah setup")


@integration
def test_OSX_019_reader_mode_is_local(local_db):
    def modes(db):
        with db.cursor() as cursor:
            cursor.execute("SELECT @@GLOBAL.sql_mode, @@SESSION.sql_mode")
            return tuple(set(value.split(",")) - {""} for value in cursor.fetchone())

    with local_db() as control:
        before = modes(control)
        with local_db(reader=True) as reader:
            assert modes(reader) == (before[0], before[1] - {"ONLY_FULL_GROUP_BY"})
            assert modes(control) == before
        with local_db() as fresh:
            assert modes(fresh) == before
