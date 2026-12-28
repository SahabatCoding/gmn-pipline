"""Atur tampilan log pada terminal saat perintah transfer dijalankan."""

import logging


def configure_logging():
    """Tampilkan waktu, tingkat pesan, dan aktivitas mulai dari tingkat INFO."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
