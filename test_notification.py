"""Kirim satu pesan uji langsung ke kanal PIC tanpa ETL, database, atau antrean."""

import argparse
from datetime import datetime

from etl.core.config import ConfigError, load_settings, notification_config
from etl.core.logger import Execution
from etl.notifications import email, telegram
from etl.notifications.formatter import format_message, telegram_message, telegram_time


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--failure", action="store_true",
                        help="Simulasikan kegagalan transfer setelah retry habis.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Periksa konfigurasi dan tampilkan pesan tanpa mengirim.")
    args = parser.parse_args(argv)
    settings = load_settings()
    try:
        config = notification_config(settings)
    except ConfigError as error:
        print(f"Konfigurasi tidak valid. {error}")
        return 1
    if config is None:
        print("Notifikasi nonaktif. Atur NOTIFICATION_ENABLED=true di .env untuk menguji.")
        return 1

    now = datetime.now().astimezone()
    if args.failure:
        state = Execution("SIMULASI", now.date(), stage="EXTRACT", batch="2/3",
                          count=45, loaded=20, retry=3)
        if config.channel == "TELEGRAM":
            message = telegram_message(state, "RETRY_EXHAUSTED", "Koneksi MySQL terputus.", test=True)
        else:
            example = format_message(state, "RETRY_EXHAUSTED", "Simulasi koneksi MySQL terputus")
            message = "[TES] Simulasi kegagalan ETL | Tidak perlu tindakan.\n\n" + example
    elif config.channel == "TELEGRAM":
        message = ("✅ TES NOTIFIKASI PIC\ntrans_gadai · TELEGRAM\n\n"
                   "Tes koneksi bot. Tidak perlu tindakan.\n\n" + telegram_time(now))
    else:
        message = (f"TES NOTIFIKASI PIC | {config.channel} | {now.isoformat(timespec='seconds')} "
                   "| Pesan uji saja. Tidak perlu tindakan.")
    if args.dry_run:
        print(f"Pratinjau tanpa pengiriman\n{message}")
        return 0

    # Jalur langsung agar tes tidak mengirim ulang alarm produksi yang tertunda.
    send = telegram.send if config.channel == "TELEGRAM" else email.send
    try:
        send(settings, config, message)
    except Exception as error:
        # Pesan exception dari penyedia dapat memuat token atau alamat penerima.
        print(f"Pengiriman {config.channel} gagal ({type(error).__name__}). "
              "Periksa jaringan, kredensial, dan tujuan di .env.")
        return 1
    print(f"{config.channel} menerima pesan uji. Cek pesan di sisi PIC.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
