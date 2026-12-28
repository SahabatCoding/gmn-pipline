"""Pasang staging yang lolos validasi sebagai partisi harian Bronze."""

from psycopg import sql


def partition_name(day):
    """Bentuk nama partisi dari tanggal potret, misalnya trans_gadai_20261225."""
    return "trans_gadai_" + day.isoformat().replace("-", "")


def attach_partition(db, day):
    """Hubungkan staging ke tabel induk dalam transaksi pemanggil."""
    db.execute(
        sql.SQL(
            "ALTER TABLE bronze_promas.trans_gadai "
            "ATTACH PARTITION bronze_promas.staging_trans_gadai FOR VALUES IN ({})"
        ).format(sql.Literal(day))
    )


def rename_partition(db, day):
    """Ganti nama staging yang sudah terpasang tanpa menutup transaksi."""
    db.execute(
        sql.SQL("ALTER TABLE bronze_promas.staging_trans_gadai RENAME TO {}").format(
            sql.Identifier(partition_name(day))
        )
    )
