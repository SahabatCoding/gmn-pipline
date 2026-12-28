"""Catat durasi tiap tahap dan rangkum waktu yang dihabiskan selama transfer."""

from contextlib import contextmanager
from time import perf_counter


def seconds(value):
    return f"{value:.3f}".replace(".", ",") + " detik"


def number(value):
    return f"{value:,}".replace(",", ".")


@contextmanager
def stage(logger, name, batch="", *, totals=None, timings=None, result="selesai"):
    """Ukur blok with dan tambahkan durasinya ke totals jika tahap berhasil.

    Jika terjadi kesalahan, catat jenisnya lalu teruskan ke pemanggil
    agar alur penanganan kegagalan tetap berjalan.
    """
    label = f"{batch} | {name}" if batch else name
    logger.info("%s mulai", label)
    start = perf_counter()
    try:
        yield
    except BaseException as error:
        elapsed = perf_counter() - start
        if timings is not None:
            timings[name] = elapsed
        # Pesan asli database dapat memuat rincian koneksi atau isi transaksi.
        logger.error("%s gagal setelah %s | %s", label, seconds(elapsed),
                     type(error).__name__)
        raise
    else:
        elapsed = perf_counter() - start
        if timings is not None:
            timings[name] = elapsed
        if totals is not None:
            totals[name] = totals.get(name, 0) + elapsed
        logger.info("%s %s dalam %s", label, result, seconds(elapsed))


def summarize(logger, totals):
    """Tampilkan akumulasi waktu tiap tahap dan tandai tahap yang paling lama."""
    for name, elapsed in totals.items():
        logger.info("Akumulasi %s | %s", name, seconds(elapsed))
    if totals:
        longest = max(totals, key=totals.get)
        logger.info("Tahap terlama | %s | %s", longest, seconds(totals[longest]))
