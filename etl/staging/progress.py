from contextlib import contextmanager
from time import perf_counter


def seconds(value):
    return f"{value:.3f}".replace(".", ",") + " detik"


def number(value):
    return f"{value:,}".replace(",", ".")


@contextmanager
def stage(logger, name, batch="", *, totals=None, result="selesai"):
    label = f"{batch} | {name}" if batch else name
    logger.info("%s mulai", label)
    start = perf_counter()
    try:
        yield
    except Exception as error:
        # Database messages can contain connection details or transaction rows.
        logger.error("%s gagal setelah %s | %s", label, seconds(perf_counter() - start),
                     type(error).__name__)
        raise
    else:
        elapsed = perf_counter() - start
        if totals is not None:
            totals[name] = totals.get(name, 0) + elapsed
        logger.info("%s %s dalam %s", label, result, seconds(elapsed))


def summarize(logger, totals):
    for name, elapsed in totals.items():
        logger.info("Akumulasi %s | %s", name, seconds(elapsed))
    if totals:
        longest = max(totals, key=totals.get)
        logger.info("Tahap terlama | %s | %s", longest, seconds(totals[longest]))
